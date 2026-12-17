"""报告配图：
1. 条带拼图（膜上条带的展示图，带 con/mod、蛋白名、分子量标注）
2. 柱状图（各组比值的 mean ± SD + 散点 + 显著性标记，GraphPad 风格）
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image as PILImage, ImageDraw, ImageFont
from scipy import ndimage as ndi
from scipy import stats as sstats

from .quant import ImageResult


# --------------------------------------------------------------------------- #
def _mw_text(mw: str) -> str:
    """50kDa → 50 kD（与厂家截图一致）。"""
    if not mw:
        return ""
    t = str(mw).strip()
    low = t.lower()
    if low.endswith("kda"):
        return f"{t[:-3].strip()} kD"
    return t


# --------------------------------------------------------------------------- #
def _font(size: int, serif: bool = True, cjk: bool = False, bold: bool = False):
    if cjk:
        names = (("simhei.ttf", "msyhbd.ttc", "msyh.ttc") if bold else
                 ("simsun.ttc", "msyh.ttc", "simhei.ttf"))
    elif serif:
        names = ("timesbd.ttf", "times.ttf") if bold else ("times.ttf", "timesbd.ttf")
    else:
        names = ("arialbd.ttf", "arial.ttf") if bold else ("arial.ttf", "arialbd.ttf")
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except Exception:
            continue
    try:
        return ImageFont.truetype("msyh.ttc", size)
    except Exception:
        return ImageFont.load_default()


def _text_font(text: str, size: int, serif: bool = True):
    """文本含中文就用中文字体（宋体/雅黑），纯英文仍用 Times/ Arial。"""
    if any(ord(ch) > 127 for ch in str(text)):
        return _font(size, serif=serif, cjk=True, bold=False)
    return _font(size, serif=serif)


def _crop_band(res: ImageResult, repeat: int, group: str, aspect: float) -> np.ndarray:
    """按 ROI 中心取一块宽高比 = aspect 的膜区域（宽度受相邻泳道间距限制）。"""
    b = res.by_group()[(repeat, group)]
    img = res.images[b.image_index]
    det = res.detections[b.image_index]
    r = b.roi
    cx0 = r.x + r.w / 2.0
    dists = [abs(l.x - cx0) for l in det.lanes if abs(l.x - cx0) > 1]
    half = r.w * 0.65
    if dists:
        half = min(half, min(dists) * 0.5)
    w = int(round(max(half * 2, r.w * 0.9)))
    h = int(round(w / max(aspect, 1e-6)))
    cx, cy = r.x + r.w / 2.0, r.y + r.h / 2.0
    x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
    x0 = max(0, min(x0, img.width - w))
    y0 = max(0, min(y0, img.height - h))
    return img.data[y0:y0 + h, x0:x0 + w].astype(np.float64)


def _row_strip(res: ImageResult, repeat: int, groups: list[str],
               strip_w: int, strip_h: int) -> tuple[PILImage.Image | None, dict[int, float]]:
    """把一个蛋白在某次重复里的所有泳道，取成**一条连续**的膜片（不切开）。

    返回 (膜片, {组序号: 该组在膜片上的相对位置 0~1})。
    一个蛋白分在多张图时，按图的顺序把各段横向接起来（接缝处不留白）。
    """
    by = res.by_group()
    items = [(j, by.get((repeat, g))) for j, g in enumerate(groups)]
    items = [(j, b) for j, b in items if b is not None]
    if not items:
        return None, {}

    # 先按图片分组算横向范围，再按"目标宽高比"定裁切高度（避免拉伸变形）
    def _cell(idx: int, b) -> tuple[float, float]:
        """这条泳道自己的横向格子：到左右相邻泳道中点为止（没有邻居就用 ROI 边界）。"""
        det = res.detections[idx]
        xs = sorted(l.x for l in det.lanes)
        cx = b.roi.x + b.roi.w / 2.0
        k = min(range(len(xs)), key=lambda t: abs(xs[t] - cx)) if xs else -1
        left = (xs[k - 1] + xs[k]) / 2.0 if k > 0 else b.roi.x - 6
        right = (xs[k] + xs[k + 1]) / 2.0 if 0 <= k < len(xs) - 1 else b.roi.x + b.roi.w + 6
        left = min(left, b.roi.x - 2)
        right = max(right, b.roi.x + b.roi.w + 2)
        return left, right

    raw = []
    for idx in sorted({b.image_index for _j, b in items}):
        lbs = [(j, b) for j, b in items if b.image_index == idx]
        im = res.images[idx]
        cells = [(j, b) + _cell(idx, b) for j, b in lbs]
        x0 = int(max(0, min(c[2] for c in cells)))
        x1 = int(min(im.width, max(c[3] for c in cells)))
        if x1 - x0 < 4:
            continue
        cy = float(np.median([b.roi.y + b.roi.h / 2 for _j, b in lbs]))
        hh = float(max(b.roi.h for _j, b in lbs))
        raw.append((idx, x0, x1, cy, hh, im))
    if not raw:
        return None, {}

    total_x = float(sum(x1 - x0 for _i, x0, x1, _c, _h, _m in raw))
    # 裁切宽高比必须等于槽位宽高比（strip_w : strip_h），否则贴上去会被拉伸变形
    crop_h = max(16, int(round(total_x * strip_h / max(strip_w, 1))))

    segs = []
    for idx, x0, x1, cy, _hh, im in raw:
        y0 = max(0, int(round(cy - crop_h / 2)))
        y1 = min(im.height, int(round(cy + crop_h / 2)))
        if y1 - y0 < 4:
            continue
        arr = im.data[y0:y1, x0:x1].astype(np.float64)

        # 每张膜独立标定：膜面 → 80 灰、条带 → 近黑，抹平亮度不均
        m = res.detections[idx].band_rect
        patch = im.data[m.y:m.y2, m.x:m.x2].astype(np.float64)
        lo = float(np.percentile(patch, 0.3))
        hi = max(float(np.percentile(patch, 60)), lo + 1.0)
        arr = ndi.median_filter(arr, size=3)
        kk = max(9, int(min(arr.shape) / 2) | 1)
        bg = ndi.uniform_filter(arr, size=kk)
        arr = arr * (hi / np.maximum(bg, 1e-6))
        arr = np.clip((arr - lo) * 80.0 / (hi - lo), 0, 80)
        segs.append((idx, x0, x1, arr.astype(np.uint8)))
    if not segs:
        return None, {}

    total = float(sum(x1 - x0 for _i, x0, x1, _a in segs))
    frac: dict[int, float] = {}
    off = 0.0
    for idx, x0, x1, _a in segs:
        for j, b in items:
            if b.image_index == idx:
                frac[j] = (off + (b.roi.x + b.roi.w / 2 - x0)) / total
        off += x1 - x0

    parts = []
    for _idx, _x0, _x1, arr in segs:
        im = PILImage.fromarray(arr).convert("RGB")
        w = max(1, int(round(im.width * strip_h / max(im.height, 1))))
        parts.append(im.resize((w, strip_h), PILImage.LANCZOS))
    strip = PILImage.new("RGB", (max(1, sum(p.width for p in parts)), strip_h), "white")
    x = 0
    for part in parts:
        strip.paste(part, (x, 0))
        x += part.width
    return strip.resize((strip_w, strip_h), PILImage.LANCZOS), frac


def band_panel_all(rows: list[tuple[str, ImageResult, str]],
                   groups: list[str], repeat: int,
                   out_path: str | Path) -> Path:
    """条带展示图：一行一个蛋白，每行是**一整条**连续膜片（不切成一格一格）。

    rows = [(蛋白名, 结果, 分子量文字), ...]，最后一行放内参。
    """
    k = 2                                # 2 倍画布：贴进 Excel(560px)/PPT(~1250px) 都清晰
    tile_h = 48 * k
    gap_y = 20 * k
    lane_w = 100 * k
    ncol = max(2, len(groups))
    strip_x0 = 116 * k
    strip_w = ncol * lane_w - 8 * k
    W = int(strip_x0 + strip_w + 116 * k)
    probe = ImageDraw.Draw(PILImage.new("RGB", (8, 8)))

    # 分组名做成 45° 倾斜的小图（组名长也不会互相压住）
    labels = []
    for g in groups:
        f = _text_font(g, int(15 * k))
        tw = int(probe.textlength(g, font=f))
        th = int(15 * k * 1.45)
        tmp = PILImage.new("RGBA", (tw + 8 * k, th + 4 * k), (255, 255, 255, 0))
        ImageDraw.Draw(tmp).text((4 * k, 1 * k), g, font=f, fill="black")
        labels.append(tmp.rotate(45, expand=True, resample=PILImage.BICUBIC))
    max_lh = max((r.height for r in labels), default=0)

    n = max(1, len(rows))
    top = max(58 * k, max_lh + 16 * k)
    row_y = [int(top + i * (tile_h + gap_y)) for i in range(n)]
    H = int(row_y[-1] + tile_h + 10 * k)
    mw_x = int(W - 96 * k)

    canvas = PILImage.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(canvas)

    # 顶部各分组名：45° 倾斜、沿膜片等分位置居中
    for j, rot in enumerate(labels):
        cx = strip_x0 + strip_w * (j + 0.5) / ncol
        canvas.paste(rot, (int(cx - rot.width / 2), int(top - 8 * k - rot.height)), rot)

    for i, (name, res, mw) in enumerate(rows):
        y = row_y[i]
        f_side = _text_font(name, int(19 * k))
        tw = dr.textlength(name, font=f_side)
        dr.text((int(108 * k) - tw, y + tile_h / 2 - 11 * k), name, fill="black", font=f_side)
        if mw:
            f_mw = _text_font(mw, int(19 * k))
            dr.text((mw_x, y + tile_h / 2 - 11 * k), mw, fill="black", font=f_mw)
        strip, _frac = _row_strip(res, repeat, groups, strip_w, tile_h)
        if strip is not None:
            canvas.paste(strip, (strip_x0, y))

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, dpi=(300, 300))
    return out


def band_panel(target: ImageResult, reference: ImageResult,
               target_name: str, reference_name: str,
               groups: list[str], repeat: int,
               out_path: str | Path,
               target_mw: str = "", ref_mw: str = "") -> Path:
    """单个蛋白的条带图（目标 + 内参两行）。多蛋白请用 band_panel_all。"""
    return band_panel_all(
        [(target_name, target, _mw_text(target_mw)),
         (reference_name, reference, _mw_text(ref_mw))],
        groups, repeat, out_path)


# --------------------------------------------------------------------------- #
def _stars(p: float) -> str:
    if p < 0.001:
        return "***"
    if p < 0.01:
        return "**"
    if p < 0.05:
        return "*"
    return "ns"


def _nice_step(ymax: float) -> float:
    for step in (0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0):
        if ymax / step <= 7.0:
            return step
    return 20.0


def _fmt_tick(v: float, step: float) -> str:
    if step >= 1:
        return f"{v:.0f}"
    dec = max(1, len(f"{step:.6f}".rstrip("0").split(".")[1]))
    return f"{v:.{dec}f}"


def bar_chart(ratio: dict, groups: list[str], repeats: int,
              target_name: str, reference_name: str,
              out_path: str | Path, dpi: int = 300, show_points: bool = False,
              engine: str = "pil") -> Path:
    """各组比值的柱状图：柱=mean，误差线=±SD，组间标显著性（GraphPad Prism 风格）。

    默认用 PIL 直接绘制（不依赖 matplotlib，任何环境都出得来图）；
    engine="mpl" 时改用 matplotlib 渲染。
    """
    if engine == "mpl":
        try:
            return _bar_chart_mpl(ratio, groups, repeats,
                                  f"{target_name}/{reference_name}",
                                  out_path, dpi, show_points)
        except Exception:
            pass                      # 退回 PIL
    return _bar_chart_pil(ratio, groups, repeats, f"{target_name}/{reference_name}",
                          out_path, show_points)


# --------------------------------------------------------------------------- #
def _bar_chart_pil(ratio: dict, groups: list[str], repeats: int,
                   y_label: str, out_path: str | Path,
                   show_points: bool = False) -> Path:
    """按 Prism 默认版式逐像素绘制柱状图。

    版面参数取自厂家 Prism 导出的样图（751×863）：Y 轴在 x=210、X 轴在 y=730、
    刻度朝外 18px、轴线 6px、条形边框 7px……按 2 倍超采样绘制。
    """
    S = 2
    W, H = 751, 863
    AX_X, AX_Y = 210, 730          # 坐标轴原点
    PLOT_R, PLOT_T = 690, 120      # 绘图区右/上边界
    AX_W = 6                        # 轴线/刻度粗细
    TICK = 18                       # 刻度长度

    data = {g: np.array([ratio[(r, g)] for r in range(1, repeats + 1)], float)
            for g in groups}
    means = [float(np.nanmean(data[g])) for g in groups]
    sds = [float(np.nanstd(data[g], ddof=1)) if repeats > 1 else 0.0 for g in groups]
    top = max(m + s for m, s in zip(means, sds)) if means else 1.0

    npairs = max(0, len(groups) - 1)
    need = top * (1.20 + 0.11 * max(0, npairs - 1)) if top else 1.0
    step = _nice_step(need)
    n_ticks = max(3, int(np.ceil(need / step)))
    ymax = step * n_ticks

    img = PILImage.new("RGB", (W * S, H * S), "white")
    dr = ImageDraw.Draw(img)

    f_tick = _font(40 * S, serif=False, bold=True)
    f_xlab = _font(44 * S, serif=False, bold=True)
    f_axis = _font(44 * S, serif=False, bold=True)
    f_star = _font(62 * S, serif=False, bold=True)

    plot_w = PLOT_R - AX_X
    n = len(groups)
    if n <= 2:                                   # 与厂家样图一致的两组版式
        px = plot_w * 0.365
        first_cx = AX_X + (plot_w - px * (n - 1)) / 2
        bar_w = px * 0.66
    else:                                        # 3 组以上：等距铺开，柱子收窄
        left = AX_X + plot_w * 0.09
        right = PLOT_R - plot_w * 0.05
        px = (right - left) / max(1, n - 1)
        first_cx = left
        bar_w = min(px * 0.62, 95)

    # 组名太长就缩字号，别互相压住
    for fs in range(44, 18, -2):
        f_xlab = _font(fs * S, serif=False, bold=True)
        if all(dr.textlength(g, font=f_xlab) <= px * 0.92 * S for g in groups):
            break

    py = (AX_Y - PLOT_T) / ymax

    def Y(v):
        return (AX_Y - v * py) * S

    def X(v):
        return v * S

    # ---- 坐标轴 ----
    dr.rectangle([X(AX_X) - AX_W * S // 2, Y(ymax), X(AX_X) + AX_W * S // 2, Y(0)], fill="black")
    dr.rectangle([X(AX_X) - AX_W * S // 2, Y(0) - AX_W * S // 2,
                  X(PLOT_R), Y(0) + AX_W * S // 2], fill="black")

    # ---- y 轴刻度 ----
    for i in range(int(round(ymax / step)) + 1):
        v = i * step
        y = Y(v)
        dr.rectangle([X(AX_X - TICK), y - AX_W * S // 2, X(AX_X), y + AX_W * S // 2], fill="black")
        dr.text((X(AX_X - TICK - 8), y), _fmt_tick(v, step), font=f_tick,
                fill="black", anchor="rm")

    # ---- 柱子 + 误差线 ----
    bar_w = px * 0.66
    centers = []
    for i, g in enumerate(groups):
        cx = first_cx + px * i
        centers.append(cx)
        x0, x1 = cx - bar_w / 2, cx + bar_w / 2
        fill = "black" if i == 0 else "#a0a0a0"
        dr.rectangle([X(x0), Y(means[i]), X(x1), Y(0)], fill=fill,
                     outline="black", width=int(7 * S))
        if sds[i] > 0:
            yt, yb = Y(means[i] + sds[i]), Y(means[i] - sds[i])
            dr.rectangle([X(cx) - 3 * S, yt, X(cx) + 3 * S, yb], fill="black")
            for yy in (yt, yb):
                dr.rectangle([X(cx) - 30, yy - 3 * S, X(cx) + 30, yy + 3 * S], fill="black")
        if show_points:
            vals = data[g]
            offs = np.linspace(-bar_w * 0.25, bar_w * 0.25, len(vals)) if len(vals) > 1 else [0]
            for off, v in zip(offs, vals):
                rr = 5 * S
                dr.ellipse([X(cx + off) - rr, Y(v) - rr, X(cx + off) + rr, Y(v) + rr],
                           fill="#2f2f2f", outline="white", width=1)
        dr.text((X(cx), Y(0) + 26 * S), g, font=f_xlab, fill="black", anchor="ma")

    # ---- 显著性括号：相邻两组两两比较（与厂家图一致，逐级升高） ----
    if len(groups) >= 2 and repeats > 1:
        leg = 40 * S
        for i in range(len(groups) - 1):
            try:
                _, p = sstats.ttest_ind(data[groups[i + 1]], data[groups[i]],
                                        equal_var=False)
            except Exception:
                p = 1.0
            v = top * 1.10 + i * top * 0.11
            yb = max(Y(min(v, ymax * 0.97)), Y(ymax) + 70 * S)
            x1, x2 = X(centers[i]), X(centers[i + 1])
            dr.rectangle([x1 - 3 * S, yb, x1 + 3 * S, yb + leg], fill="black")
            dr.rectangle([x2 - 3 * S, yb, x2 + 3 * S, yb + leg], fill="black")
            dr.rectangle([x1 - 3 * S, yb - 3 * S, x2 + 3 * S, yb + 3 * S], fill="black")
            dr.text(((x1 + x2) / 2, yb - 8 * S), _stars(p), font=f_star,
                    fill="black", anchor="ms")

    # ---- y 轴标题（竖排）：目的蛋白/内参 ----
    # 刻度数字已经贴到画布左缘，所以先按标签实际宽度加一条左边距，再把标题放进去，
    # 否则长名字（如 p-MLC2/GAPDH）会被裁掉、还会压住刻度。
    label = y_label
    for fs in range(44, 18, -2):
        f_axis = _font(fs * S, serif=False, bold=True)
        if dr.textlength(label, font=f_axis) <= (AX_Y - PLOT_T - 30) * S:
            break
    tw = int(dr.textlength(label, font=f_axis))
    tmp = PILImage.new("RGBA", (tw + 20 * S, 60 * S), (255, 255, 255, 0))
    ImageDraw.Draw(tmp).text((10 * S, 6 * S), label, font=f_axis, fill="black")
    rot = tmp.rotate(90, expand=True)

    pad = rot.width + 14 * S
    final = PILImage.new("RGB", (W * S + pad, H * S), "white")
    final.paste(img, (pad, 0))
    final.paste(rot, (8 * S, int((Y(0) + Y(ymax)) / 2 - rot.height / 2)), rot)
    img = final

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, dpi=(300, 300))
    return out


# --------------------------------------------------------------------------- #
def _bar_chart_mpl(ratio: dict, groups: list[str], repeats: int,
                   y_label: str, out_path: str | Path,
                   dpi: int = 300, show_points: bool = False) -> Path:
    """matplotlib 版本（风格同上，供 --chart-engine mpl 使用）。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = ["Arial", "Helvetica", "DejaVu Sans"]
    plt.rcParams["axes.linewidth"] = 2.2

    data = {g: np.array([ratio[(r, g)] for r in range(1, repeats + 1)], float)
            for g in groups}
    means = [data[g].mean() for g in groups]
    sds = [data[g].std(ddof=1) if repeats > 1 else 0.0 for g in groups]

    fig, ax = plt.subplots(figsize=(2.9, 3.3), dpi=dpi)
    xs = np.arange(len(groups))
    colors = ["black"] + ["#9a9a9a"] * (len(groups) - 1)

    for i, g in enumerate(groups):
        ax.bar(xs[i], means[i], width=0.56, color=colors[i],
               edgecolor="black", linewidth=2.0, zorder=2)
        ax.errorbar(xs[i], means[i], yerr=sds[i], color="black",
                    capsize=7, capthick=2.0, linewidth=2.0, zorder=3)
        if show_points:
            jitter = np.linspace(-0.12, 0.12, repeats) if repeats > 1 else [0]
            ax.scatter(xs[i] + np.array(jitter), data[g], s=34, color="#2f2f2f",
                       edgecolor="white", linewidth=0.6, zorder=4)

    top = max((m + s) for m, s in zip(means, sds)) if means else 1.0
    ymax = top * 1.55 if top > 0 else 1.0
    ax.set_ylim(0, ymax)
    ax.set_xlim(-0.6, len(groups) - 0.4)

    if len(groups) >= 2 and repeats > 1:
        _, p = sstats.ttest_ind(data[groups[1]], data[groups[0]], equal_var=False)
        y = top * 1.12 if top > 0 else 1.0
        h = ymax * 0.05
        ax.plot([xs[0], xs[0], xs[1], xs[1]], [y, y + h, y + h, y], color="black", lw=2.0)
        ax.text((xs[0] + xs[1]) / 2, y + h * 1.05, _stars(p),
                ha="center", va="bottom", fontsize=15, fontweight="bold")

    ax.set_xticks(xs)
    ax.set_xticklabels(groups, fontsize=13, fontweight="bold")
    ax.set_ylabel(y_label, fontsize=13, fontweight="bold", labelpad=8)
    ax.tick_params(axis="both", which="major", labelsize=11.5, width=2.2, length=6)
    for lbl in ax.get_yticklabels():
        lbl.set_fontweight("bold")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.tight_layout(pad=0.6)

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=dpi, facecolor="white")
    plt.close(fig)
    return out


def chart_placeholder(out_path: str | Path, target_name: str = "",
                      prism_name: str = "") -> Path:
    """Prism 出图前的占位框：白底 + 虚线框 + 提示文字（尺寸同 Prism 导出的图）。"""
    W, H = 751, 863
    img = PILImage.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(img)
    step = 14
    for x in range(0, W, step * 2):
        dr.line([(x, 24), (min(x + step, W - 24), 24)], fill=(170, 170, 170), width=2)
        dr.line([(x, H - 24), (min(x + step, W - 24), H - 24)], fill=(170, 170, 170), width=2)
    for y in range(24, H - 24, step * 2):
        dr.line([(24, y), (24, min(y + step, H - 24))], fill=(170, 170, 170), width=2)
        dr.line([(W - 24, y), (W - 24, min(y + step, H - 24))], fill=(170, 170, 170), width=2)

    f1 = _font(30, cjk=True)
    f2 = _font(22, cjk=True)
    lines = [
        ("请在此粘贴 Prism 导出图", f1, (90, 90, 90)),
        (f"数据：{prism_name}" if prism_name else "", f2, (140, 140, 140)),
        ("Prism 打开 → Create New Graph → Export", f2, (150, 150, 150)),
    ]
    y = H / 2 - 90
    for text, font, color in lines:
        if not text:
            continue
        try:
            tw = dr.textlength(text, font=font)
        except Exception:
            tw = 0
        dr.text(((W - tw) / 2, y), text, fill=color, font=font)
        y += 46

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, dpi=(300, 300))
    return out
