"""条带自动定位（v2）：先用二维证据找"像条带的东西"，再按行/列聚类。

与 v1（先定一行、再在该行投影上找峰）的区别，也是修掉"框跑偏"的原因：

1. **不再依赖单行投影**。v1 用一条基准行切横带，抗不住胶跑歪（smile）、
   也抗不住一行里混着 marker 的横档。v2 先把整张膜上所有"横向暗斑"都找出来，
   每个斑都有自己的中心和包围盒，行是这些斑聚出来的。
2. **marker 泳道在聚类前剔除**。同一列上出现 ≥3 个高度不同的斑 → 判定为 ladder，
   整列丢弃，不会再被当成样品泳道，也不会把相邻样品泳道的中心往里拉。
3. **泳道中心 = 斑块质心**，不是列投影重心。列投影会被旁边更亮的 ladder 拉偏，
   这正是 v1 里整排框系统性右移 40~50 px 的来源。
4. 斑块用**滞回阈值**（高阈值取种子、低阈值生长），弱条带不会被强条带"淹没"。

公共 API 与 v1 一致（Band / Detection / detect_bands），其余模块无需改动。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage as ndi
from scipy.signal import find_peaks

from .imagej import GrayImage, Rect


# --------------------------------------------------------------------------- #
@dataclass
class Band:
    index: int
    x: int                 # 条带中心 x（全图坐标）
    y: int                 # 条带中心 y（全图坐标）
    box: Rect              # ROI（全图坐标）
    peak: float            # 斑块峰值信号
    width50: float         # 斑块宽
    vext: int              # 斑块高
    peaks_y: int = 1       # 该列竖直方向的峰个数（>1 视作 marker）
    contrast: float = 0.0  # 峰値 / 噪声（信噪比）


@dataclass
class Detection:
    band_rect: Rect                     # 膜区域（全图坐标）
    row_center: int                     # 条带行中心（全图 y）
    band_height: float                  # 条带高度中位数
    lanes: list[Band] = field(default_factory=list)
    markers_removed: int = 0
    debug: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- #
def _otsu(values: np.ndarray) -> int:
    hist, _ = np.histogram(values, bins=256, range=(0, 255))
    p = hist.astype(float)
    p /= max(p.sum(), 1.0)
    omega = np.cumsum(p)
    mu = np.cumsum(p * np.arange(256))
    denom = omega * (1.0 - omega)
    denom[denom == 0] = np.nan
    sigma_b = (mu[-1] * omega - mu) ** 2 / denom
    return int(np.nanargmax(sigma_b))


def _box_erode(mask: np.ndarray, r: int) -> np.ndarray:
    return ndi.uniform_filter(mask.astype(np.float32), size=2 * r + 1) > 0.999


def _box_dilate(mask: np.ndarray, r: int) -> np.ndarray:
    return ndi.uniform_filter(mask.astype(np.float32), size=2 * r + 1) > 0.001


def membrane_rect(img: GrayImage) -> Rect:
    """最大亮区（膜）外接矩形。"""
    a = img.data.astype(np.float64)
    r = max(9, int(round(min(a.shape) * 0.04)))
    smooth = ndi.uniform_filter(a, size=2 * r + 1)
    mask = _box_erode(smooth > _otsu(smooth), r)
    lab, n = ndi.label(mask)
    if n == 0:
        return Rect(0, 0, img.width, img.height)
    sizes = ndi.sum(mask, lab, range(1, n + 1))
    keep = int(np.argmax(sizes)) + 1
    full = _box_dilate(lab == keep, r)
    ys, xs = np.where(full)
    return Rect(int(xs.min()), int(ys.min()),
                int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))


def white_tophat(sub: np.ndarray, ksize: int) -> np.ndarray:
    """白顶帽：把"比局部背景暗的目标"统一成正值响应。

    用 size= 而不是 footprint=，让 scipy 走可分离实现（大约快 20 倍）。
    """
    k = int(ksize) | 1
    closed = ndi.grey_closing(sub, size=(k, k), mode="nearest")
    return np.clip(closed - sub, 0.0, None)


# 行剖面上"峰高不到中位数的这个比例"就当作噪声峰丢掉
WEAK_PEAK_FRAC = 0.25
# 取样框相对条带半高宽的倍数（横向 / 纵向）
ROI_W_FRAC = 2.8
ROI_H_FRAC = 2.7


def _robust_sigma(a: np.ndarray) -> float:
    med = float(np.median(a))
    return float(1.4826 * np.median(np.abs(a - med)))


def _hysteresis(sig: np.ndarray, hi: float, lo: float) -> np.ndarray:
    """高低双阈值：低阈值连成片，只保留含高阈值种子（真条带核心）的片。"""
    grow = sig >= lo
    seeds = sig >= hi
    if not seeds.any():
        return np.zeros_like(grow)
    lab, n = ndi.label(grow)
    if n == 0:
        return np.zeros_like(grow)
    keep = np.zeros(n + 1, dtype=bool)
    keep[np.unique(lab[seeds])] = True
    keep[0] = False
    return keep[lab]


def _candidates(sig: np.ndarray, ksize: int,
                hi_f: float = 0.18, lo_f: float = 0.38) -> list[dict]:
    """在信号图上找"条带形状"的连通块，返回质心/包围盒/对比度。

    hi_f / lo_f 是滞回阈值的两个系数（相对 99.9 分位），由上层做多组假设搜索时传进来。
    """
    h, w = sig.shape
    noise = _robust_sigma(sig)
    pmax = float(np.percentile(sig, 99.9))
    if pmax <= 0:
        return []
    hi = max(pmax * hi_f, noise * 5.0, 1.0)
    lo = max(hi * lo_f / hi_f, noise * 2.0)
    mask = _hysteresis(sig, hi, lo)
    if not mask.any():
        return []
    # 横向 3 px 闭运算：把被 JPEG 噪声切断的条带接回来（纵向不做，免得粘连两层）
    mask = ndi.binary_closing(mask, structure=np.ones((1, 3), bool))
    lab, n = ndi.label(mask)
    if n == 0:
        return []

    out: list[dict] = []
    objs = ndi.find_objects(lab)
    min_area = max(20.0, 4.0 * ksize * 0.1)
    for i, sl in enumerate(objs, start=1):
        if sl is None:
            continue
        ys, xs = sl
        bh, bw = ys.stop - ys.start, xs.stop - xs.start
        if bh < 3 or bw < 6:
            continue
        if bw > 0.60 * w or bh > 0.45 * h:      # 大片背景/整条膜
            continue
        if bw < 0.85 * bh:                       # 竖着的细条：ladder 立柱、刮痕
            continue
        comp = lab[sl] == i
        area = float(comp.sum())
        if area < min_area or area < 0.15 * bw * bh:
            continue
        patch = sig[sl]
        wgt = patch * comp
        tot = float(wgt.sum())
        if tot <= 0:
            continue
        yy, xx = np.mgrid[ys.start:ys.stop, xs.start:xs.stop]
        cy = float((yy * wgt).sum() / tot)
        cx = float((xx * wgt).sum() / tot)
        peak = float(patch.max())
        out.append(dict(x=cx, y=cy, x0=xs.start, x1=xs.stop, y0=ys.start, y1=ys.stop,
                        w=bw, h=bh, area=area, peak=peak,
                        snr=peak / max(noise, 1e-6)))
    return out


def _marker_columns(cands: list[dict], band_h: float) -> list[float]:
    """同一列上有 ≥3 个高度分散的斑 → marker 梯形泳道，返回这些列的 x 中心。"""
    if len(cands) < 3:
        return []
    xs = np.array([c["x"] for c in cands], float)
    tol = max(8.0, float(np.median([c["w"] for c in cands])) * 0.75)
    cols: list[float] = []
    for i in range(len(cands)):
        near = np.abs(xs - xs[i]) <= tol
        if near.sum() < 3:
            continue
        ys = np.array([c["y"] for c in cands])
        if ys[near].max() - ys[near].min() > 2.2 * band_h:
            cols.append(float(np.median(xs[near])))
    cols.sort()
    merged: list[float] = []
    for c in cols:
        if merged and abs(c - merged[-1]) <= tol:
            continue
        merged.append(c)
    return merged


def _marker_columns_by_profile(sig: np.ndarray, noise: float) -> list[float]:
    """不依赖阈值化：数每一列竖直方向有几个"局部极大"（用导数变号判断，不怕平台）。

    ladder（marker 梯形泳道）一列上有 6~10 个横档，样品泳道通常只有 1 个。
    这条判据和候选斑块的阈值无关，弱 ladder 也能抓到。
    """
    h, w = sig.shape
    if h < 20:
        return []
    sm = ndi.gaussian_filter1d(sig, 2.0, axis=0)     # 先平滑，免得噪声造出一堆假极值
    d = np.diff(sm, axis=0)
    peak = (d[:-1] > 0) & (d[1:] <= 0)               # 由升转降 = 局部极大
    peak &= sm[1:-1] > max(noise * 8.0, 1.0)         # 只算有实际信号的
    cnt = peak.sum(axis=0).astype(float)
    cnt = ndi.gaussian_filter1d(cnt, 2.0)
    hot = cnt >= 4.0
    if not hot.any():
        return []
    lab, n = ndi.label(hot)
    cols = []
    for i in range(1, n + 1):
        idx = np.where(lab == i)[0]
        if idx.size < 3:
            continue
        rows = np.where(peak[:, idx].any(axis=1))[0]
        # ladder 是"很多个横档、从膜顶铺到膜底"；一条样品带 + 底下一点污渍不算
        if rows.size < 5 or (rows.max() - rows.min()) < 0.40 * h:
            continue
        cols.append(float(np.average(idx, weights=cnt[idx])))
    return cols


def _cluster_rows(cands: list[dict], tol: float) -> list[dict]:
    """把斑块按 y 聚成"行"。"""
    rows: list[dict] = []
    for c in sorted(cands, key=lambda t: t["y"]):
        if rows and abs(c["y"] - rows[-1]["y"]) <= tol:
            rows[-1]["items"].append(c)
            rows[-1]["y"] = float(np.mean([t["y"] for t in rows[-1]["items"]]))
        else:
            rows.append(dict(y=float(c["y"]), items=[c]))
    return rows


def _row_score(row: dict, width: int) -> float:
    """一行有多像"样品行"：条带数、总对比度、横向铺开程度、间距规整度。"""
    items = row["items"]
    n = len(items)
    if n == 0:
        return -1e9
    xs = np.sort(np.array([c["x"] for c in items], float))
    span = (xs[-1] - xs[0]) / max(width, 1)
    strength = float(np.sum([c["snr"] for c in items]))
    score = n * 2.0 + np.log1p(strength) + 3.0 * span
    if n >= 3:
        d = np.diff(xs)
        cv = float(np.std(d) / max(np.mean(d), 1e-6))
        score -= 2.5 * max(0.0, cv - 0.35)      # 间距太乱扣分
    return score


def _dedupe(cands: list[dict], pitch: float) -> list[dict]:
    """同一泳道被阈值切成几块时，合并成一个（取对比度最高那块的位置）。"""
    if not cands:
        return []
    tol = max(6.0, pitch * 0.45)
    cands = sorted(cands, key=lambda c: c["x"])
    groups: list[list[dict]] = [[cands[0]]]
    for c in cands[1:]:
        if c["x"] - groups[-1][-1]["x"] <= tol:
            groups[-1].append(c)
        else:
            groups.append([c])
    out = []
    for g in groups:
        if len(g) == 1:
            out.append(g[0])
            continue
        best = max(g, key=lambda c: c["snr"])
        # 相邻的被切块若几乎同一 y，合并包围盒，取加权中心
        out.append(best)
    return out


def _shear(sig: np.ndarray, a: float, b: float) -> np.ndarray:
    """按倾斜 y = a·x + b 把这一行"扶平"到 y = b。

    flat[y, x] = sig[y + a·x, x]，即 original_y = flat_y + a·x。
    """
    h, w = sig.shape
    yy = np.arange(h, dtype=np.float64)[:, None]
    shift = a * np.arange(w, dtype=np.float64)[None, :]
    idx = np.rint(yy + shift).astype(np.int32)
    np.clip(idx, 0, h - 1, out=idx)
    return np.take_along_axis(sig, idx, axis=0)


def _lane_peaks(prof: np.ndarray, expected: int | None, span: int,
                exclude: list[float] | None = None,
                exclude_tol: float = 0.0) -> list[tuple[int, float]]:
    """行剖面上的候选泳道峰，返回 [(x, 峰高), ...]（排序交给 _resolve_lanes）。

    exclude 是 marker 列的 x 位置：ladder 的横档在行剖面上同样是个峰，
    位置又常常正好落在两条样品带之间，必须先剔掉。
    """
    if prof.size == 0 or prof.max() <= 0:
        return []
    p = ndi.gaussian_filter1d(prof.astype(np.float64), max(1.0, prof.size / 400.0))
    pmax = float(p.max())
    excl = list(exclude or [])
    tol = max(4.0, exclude_tol)

    if expected and expected >= 1:
        span_px = max(int(span), expected * 6)
        base = max(4.0, span_px / (expected * 2.2))
    else:
        base = max(4.0, prof.size * 0.02)

    dist = base
    best: list[tuple[int, float]] = []
    for _ in range(6):
        idx, _ = find_peaks(p, distance=int(round(dist)), prominence=pmax * 0.04)
        keep = [(int(i), float(p[i])) for i in idx
                if not any(abs(int(i) - e) <= tol for e in excl)]
        if len(keep) >= len(best):
            best = keep
        if not expected or len(keep) >= expected:
            return keep
        dist = max(3.0, dist * 0.78)
    return best


def _resolve_lanes(peaks: list[tuple[int, float]], expected: int | None,
                   avoid: list[float] | None = None,
                   stats: dict | None = None) -> list[int]:
    """把候选峰整理成最终泳道位置：

    1. 合并过近的峰（同一条带被切成两半 / 噪声双峰），保留峰高较大者；
    2. 多于期望值时按峰高取前 N（多出来的通常是拖尾、杂带）；
    3. 少于期望值时说明有空泳道，在最像"一个正常间距"的间隙里补一个位置
       （不会补到 marker 列所在的间隙里）。
    """
    if not peaks:
        return []
    items = sorted(peaks, key=lambda t: t[0])
    d0 = np.diff([x for x, _ in items])
    d0 = d0[d0 > 4]                       # 忽略"同一泳道被切成两个峰"的极小间隔
    pit = float(np.median(d0)) if d0.size else 0.0

    merged: list[tuple[int, float]] = []
    for x, h in items:
        if merged and x - merged[-1][0] < max(4.0, pit * 0.45):
            if h > merged[-1][1]:
                merged[-1] = (x, h)
            continue
        merged.append((x, h))

    # 先把明显是噪声的弱峰丢掉（峰高不到中位数一定比例），否则它会顶掉一条真条带
    if len(merged) > 2:
        hs = np.array([h for _, h in merged], float)
        cut = WEAK_PEAK_FRAC * float(np.median(hs))
        strong = [t for t in merged if t[1] >= cut]
        if len(strong) >= 2:
            merged = strong

    if expected and len(merged) > expected:
        keep = sorted(sorted(merged, key=lambda t: -t[1])[:expected], key=lambda t: t[0])
        merged = keep

    pos = [float(x) for x, _ in merged]
    av = [float(v) for v in (avoid or [])]

    def _free(i: int) -> bool:
        return not any(pos[i] - 2 <= a <= pos[i + 1] + 2 for a in av)

    before_pad = len(pos)
    if expected and 2 <= len(pos) < expected and pit > 0:
        for _ in range(expected - len(pos)):
            d = np.diff(pos)
            cand = [i for i in range(len(d)) if 1.3 * pit <= d[i] <= 2.6 * pit and _free(i)]
            if not cand:
                cand = [i for i in range(len(d)) if d[i] <= 3.0 * pit and _free(i)]
            if not cand:
                break
            i = max(cand, key=lambda k: d[k])
            pos.insert(i + 1, (pos[i] + pos[i + 1]) / 2)
    if stats is not None:
        stats["padded"] = len(pos) - before_pad
        stats["found"] = before_pad
    return [int(round(v)) for v in pos]


def _fwhm(prof: np.ndarray) -> float:
    """一维剖面的半高全宽（px），线性插值到半高位置。

    这是"条带看起来有多宽/多高"的直接量度：阈值法量出来的包围盒会被拖尾、弥散、
    相邻带粘连撑大 2~5 倍，而半高宽基本不受影响。
    """
    p1 = ndi.gaussian_filter1d(np.asarray(prof, dtype=np.float64), 1.0)
    if p1.size < 3:
        return 0.0
    base = float(np.percentile(p1, 10))
    pk = float(p1.max())
    if pk - base <= 1e-6:
        return 0.0
    half = base + (pk - base) * 0.5
    i = int(np.argmax(p1))
    l, r = i, i
    while l > 0 and p1[l] > half:
        l -= 1
    while r < p1.size - 1 and p1[r] > half:
        r += 1

    def _interp(a: int, b: int) -> float:
        # a 在半高之外、b 在之内（或相反），线性插值找交点
        ya, yb = p1[a] - half, p1[b] - half
        if abs(yb - ya) < 1e-9:
            return float(b)
        return a + (0 - ya) / (yb - ya) * (b - a)

    left = _interp(l, l + 1) if l < i else float(i)
    right = _interp(r, r - 1) if r > i else float(i)
    return max(0.0, right - left)


def _fit_line(xs: np.ndarray, ys: np.ndarray) -> tuple[float, float]:
    """稳健直线 y = a·x + b（剔除 2.5σ 以外的点后重拟合）。"""
    if len(xs) < 3:
        if len(xs) == 2:
            a = (ys[1] - ys[0]) / max(xs[1] - xs[0], 1e-6)
            return float(a), float(ys[0] - a * xs[0])
        return 0.0, float(np.mean(ys)) if len(ys) else 0.0
    a, b = np.polyfit(xs, ys, 1)
    resid = ys - (a * xs + b)
    s = float(np.std(resid)) or 1.0
    good = np.abs(resid) <= max(2.5, 2.5 * s)
    if good.sum() >= 3 and (~good).any():
        a, b = np.polyfit(xs[good], ys[good], 1)
    return float(a), float(b)


# --------------------------------------------------------------------------- #
def _detect_once(img: GrayImage,
                 expected_lanes: int | None,
                 band_row: int | None,
                 roi_fit: str,
                 ksize_frac: float = 0.10,
                 hi_f: float = 0.18,
                 lo_f: float = 0.38,
                 mrect: Rect | None = None) -> Detection:
    """跑一次完整的检测流程（参数由上层给定）。"""
    mrect = mrect or membrane_rect(img)
    mx = max(2, int(round(mrect.w * 0.02)))
    my = max(2, int(round(mrect.h * 0.04)))
    x0 = mrect.x + mx
    y0 = mrect.y + my
    x1 = max(x0 + 8, mrect.x2 - mx)
    y1 = max(y0 + 8, mrect.y2 - my)
    sub = img.data[y0:y1, x0:x1].astype(np.float64)
    h, w = sub.shape

    ksize = int(max(31, round(min(h, w) * ksize_frac)) // 2 * 2 + 1)
    sig = white_tophat(sub, ksize)
    edge = ksize // 2
    if edge * 2 < h and edge * 2 < w:
        sig[:edge, :] = 0.0
        sig[-edge:, :] = 0.0
        sig[:, :edge] = 0.0
        sig[:, -edge:] = 0.0

    cands = _candidates(sig, ksize, hi_f=hi_f, lo_f=lo_f)
    total = len(cands)

    # ---------- 1) 剔除 marker（ladder）列 ----------
    band_h_hint = float(np.median([c["h"] for c in cands])) if cands else max(8.0, h * 0.04)
    markers = _marker_columns(cands, band_h_hint)
    markers += _marker_columns_by_profile(sig, _robust_sigma(sig))
    if markers:
        markers.sort()
        merged_m: list[float] = []
        for m in markers:
            if merged_m and abs(m - merged_m[-1]) <= max(6.0, band_h_hint * 0.9):
                continue
            merged_m.append(m)
        markers = merged_m
    mtol = max(8.0, band_h_hint * 0.9)
    kept = [c for c in cands if not any(abs(c["x"] - mcx) <= mtol for mcx in markers)]
    removed = total - len(kept)

    if not kept:
        kept = cands            # 全是 ladder 的极端情况：不剔除，避免空结果
        removed = 0

    # ---------- 2) 选行 ----------
    row_tol = max(5.0, band_h_hint * 0.55)
    rows = _cluster_rows(kept, row_tol)

    if band_row is not None:
        target = float(band_row) - y0
        row = min(rows, key=lambda r: abs(r["y"] - target))
    else:
        scored = [(_row_score(r, w), r) for r in rows]
        if not scored:
            raise RuntimeError("这张图上没找到条带行（可能过曝/空白，或膜区域没框对）；"
                               "可以指定条带行 y 坐标，或在网页里手动加框")
        scored.sort(key=lambda t: -t[0])
        row = scored[0][1]
        if expected_lanes:
            # 有条数正好对上的行，优先（比如同时存在 marker 横档行）
            exact = [(s, r) for s, r in scored if len(r["items"]) == expected_lanes]
            if exact:
                row = exact[0][1]

    items = row["items"]

    # ---------- 3) 泳道去重 + 拟合倾斜 ----------
    items = _dedupe(row["items"], max(8.0, band_h_hint * 0.9))
    items.sort(key=lambda c: c["x"])

    xs = np.array([c["x"] for c in items], float)
    ys = np.array([c["y"] for c in items], float)
    tilt_a, tilt_b = _fit_line(xs, ys)
    row_tilt = float(np.degrees(np.arctan(tilt_a)))

    # ---------- 4) 把这一行扶平，在扶平后的图上取泳道峰 ----------
    flat = _shear(sig, tilt_a, tilt_b)
    half_win = max(4, int(round(band_h_hint * 1.15)))
    lo_y = int(max(0, round(tilt_b - half_win)))
    hi_y = int(min(h, round(tilt_b + half_win + 1)))
    prof = flat[lo_y:hi_y].sum(axis=0)

    lane_stats: dict = {}
    centers = _resolve_lanes(
        _lane_peaks(prof, expected_lanes,
                    int(xs.max() - xs.min()) if len(xs) else w,
                    exclude=markers, exclude_tol=max(8.0, band_h_hint * 0.75)),
        expected_lanes, avoid=markers, stats=lane_stats)
    tol_m = max(8.0, band_h_hint * 0.9)
    centers = [c for c in centers if not any(abs(c - m) <= tol_m for m in markers)]
    if expected_lanes and 2 <= len(centers) < expected_lanes:
        centers = _resolve_lanes([(c, 0.0) for c in centers], expected_lanes,
                                 avoid=markers)

    if not centers:                       # 极端情况：退回斑块中心
        centers = [int(round(v)) for v in np.sort(xs)]

    # ---------- 5) 每条泳道在扶平图上重新取包围盒 ----------
    # 每条泳道的横向范围用"与相邻峰的中点"划分，避免固定窗口把条带切掉半边、
    # 导致重心被拉向窗口中心（这会让框系统性偏移十几个像素）。
    sensors = np.array(centers, dtype=float)
    pitch = (float(np.median(np.diff(np.sort(sensors)))) if sensors.size >= 2
             else float(band_h_hint) * 2.0)
    pitch = max(pitch, 6.0)
    if sensors.size >= 2:
        edges = np.concatenate([[sensors[0] - (sensors[1] - sensors[0]) / 2],
                                (sensors[:-1] + sensors[1:]) / 2,
                                [sensors[-1] + (sensors[-1] - sensors[-2]) / 2]])
    else:
        edges = np.array([sensors[0] - 40, sensors[0] + 40]) if sensors.size else np.array([])
    noise = _robust_sigma(flat)

    # 中心：仍用"阈值分割出的连通块"的加权重心（比 LoG 峰值稳，不受长拖尾牵引）
    # 尺寸：用水平/竖直剖面的半高全宽 —— 阈值包围盒会被拖尾、粘连撑大 2~5 倍
    blobs = []
    for i, cx in enumerate(centers):
        pad = max(4, int((edges[i + 1] - edges[i]) * 0.12))
        xa = int(max(0, edges[i] - pad))
        xb = int(min(w, edges[i + 1] + pad))
        win = flat[lo_y:hi_y, xa:xb]
        if win.size == 0:
            continue
        pk = float(win.max())
        thr = max(pk * 0.22, noise * 3.0)
        m = win >= thr
        lab, n = ndi.label(m)
        if n == 0:
            blobs.append(dict(x=float(cx), y=float(tilt_b), peak=0.0,
                              w=int(band_h_hint * 2), h=int(band_h_hint), snr=0.0))
            continue
        px = int(np.clip(round(cx) - xa, 0, win.shape[1] - 1))
        seed_lab = int(lab[int(np.argmax(win[:, px])), px])
        if seed_lab == 0:
            seed_lab = int(np.argmax(ndi.sum(win * m, lab, range(1, n + 1)))) + 1
        mm = lab == seed_lab
        yy, xx = np.where(mm)
        wgt = win[mm]
        tot = float(wgt.sum())
        cy = lo_y + float((yy * wgt).sum() / tot)
        cxx = xa + float((xx * wgt).sum() / tot)

        # 空泳道（补位出来的位置）不要"借"隔壁条带的连通块：那样两条泳道会得到
        # 同一个重心、同一个框，量出来数值完全一样。偏离超过 1/3 间距就当空泳道。
        if abs(cxx - cx) > max(6.0, pitch * 0.35):
            blobs.append(dict(x=float(cx), y=float(tilt_b), peak=0.0,
                              w=int(band_h_hint * 2), h=int(band_h_hint), snr=0.0))
            continue

        # 尺寸：水平/竖直剖面的半高全宽（比阈值包围盒稳得多）
        cx_i = int(np.clip(round(cxx) - xa, 0, win.shape[1] - 1))
        cy_i = int(np.clip(round(cy) - lo_y, 0, win.shape[0] - 1))
        bw_h = max(3, int(round(band_h_hint * 0.6)))
        horiz = win[max(0, cy_i - 2):cy_i + 3, :].mean(axis=0)
        vert = win[:, max(0, cx_i - bw_h):cx_i + bw_h + 1].mean(axis=1)
        fw = _fwhm(horiz)
        fh = _fwhm(vert)
        if fw < 4:                              # 半高宽量不出来，退回连通块尺寸
            fw = float(xx.max() - xx.min() + 1)
        if fh < 3:
            fh = float(yy.max() - yy.min() + 1)
        blobs.append(dict(x=cxx, y=cy, peak=pk,
                          w=int(max(6, round(fw))), h=int(max(3, round(fh))),
                          snr=pk / max(noise, 1e-6), fwhm=(fw, fh)))

    # ---------- 5.5) 局部吸附：把每个框小幅挪到对比度最强处（只修残差，不重排队形） ----------
    # 自动识别难免差十几个像素；这一步用"框内平均信号"做局部最优，把残差吃掉。
    if blobs:
        bw_s = max(5, int(np.median([b["w"] for b in blobs])))
        bh_s = max(4, int(np.median([b["h"] for b in blobs])))
        # 响应窗口比条带略小，避免把相邻泳道一起平均进来
        resp = ndi.uniform_filter(flat, size=(max(4, int(bh_s * 0.7)),
                                              max(5, int(bw_s * 0.8))), mode="nearest")
        for m in markers:                      # ladder 列不参与吸附
            lo = int(max(0, m - mtol))
            hi = int(min(w, m + mtol + 1))
            if hi > lo:
                resp[:, lo:hi] = -1.0
        ry = int(max(2, bh_s * 0.45))
        for b in blobs:
            if b.get("snr", 99) < 8.0:      # 空泳道：别把它吸到隔壁条带上
                continue
            # 每个框的横向搜索范围不超过"到最近邻距离"的 1/3，否则会跳到隔壁条带
            others = [abs(bb["x"] - b["x"]) for bb in blobs if bb is not b]
            gap = min(others) if others else bw_s * 2
            rx = int(max(2, min(bw_s * 0.35, gap * 0.33)))
            cx, cy = int(round(b["x"])), int(round(b["y"]))
            xa, xb2 = max(0, cx - rx), min(w, cx + rx + 1)
            ya, yb2 = max(0, cy - ry), min(h, cy + ry + 1)
            win = resp[ya:yb2, xa:xb2]
            if win.size == 0:
                continue
            dyi, dxi = np.unravel_index(int(np.argmax(win)), win.shape)
            b["x"] = float(xa + dxi)
            b["y"] = float(ya + dyi)

    if not blobs:
        blobs = [dict(x=float(cx), y=float(tilt_b), peak=0.0,
                      w=int(band_h_hint * 2), h=int(band_h_hint),
                      snr=0.0) for cx in centers]

    # 同一张膜上的条带尺寸应该相仿：把离群的小/大尺寸拉回中位数的 0.45~2.0 倍，
    # 免得某个"肩峰"被量成 8 px 宽的假条带（那样既框不住带，也躲不过重叠合并）
    if len(blobs) >= 3:
        wm = float(np.percentile([b["w"] for b in blobs], 65))   # 以"多数条带"为基准，避开被量小的离群值
        hm = float(np.percentile([b["h"] for b in blobs], 65))
        for b in blobs:
            b["w"] = int(min(max(b["w"], 0.45 * wm), 2.0 * wm))
            b["h"] = int(min(max(b["h"], 0.45 * hm), 2.0 * hm))

    # ---------- 5.6) 同一个条带被切成两个"泳道"时合并（框重叠超过 45% 就只留信号强的） ----------
    if len(blobs) > 1:
        def _iou(u, v) -> float:
            uw, uh = u["w"] * ROI_W_FRAC, u["h"] * ROI_H_FRAC
            vw, vh = v["w"] * ROI_W_FRAC, v["h"] * ROI_H_FRAC
            ix = max(0.0, min(u["x"] + uw / 2, v["x"] + vw / 2)
                     - max(u["x"] - uw / 2, v["x"] - vw / 2))
            iy = max(0.0, min(u["y"] + uh / 2, v["y"] + vh / 2)
                     - max(u["y"] - uh / 2, v["y"] - vh / 2))
            inter = ix * iy
            union = uw * uh + vw * vh - inter
            return inter / union if union > 0 else 0.0

        xs_ = sorted(b["x"] for b in blobs)
        gaps_ = [d for d in np.diff(xs_) if d > 4]
        pitch_ = float(np.median(gaps_)) if gaps_ else 0.0
        order = sorted(range(len(blobs)), key=lambda i: -blobs[i].get("snr", 0.0))
        keep: list[int] = []
        for i in order:
            ok = True
            for k in keep:
                near = pitch_ <= 0 or abs(blobs[i]["x"] - blobs[k]["x"]) < 0.55 * pitch_
                if near and _iou(blobs[i], blobs[k]) > 0.45:
                    ok = False
                    break
            if ok:
                keep.append(i)
        blobs = [blobs[i] for i in sorted(keep)]

    # flat 坐标 → 原图坐标：original_y = flat_y + a·x
    for b in blobs:
        b["y"] = b["y"] + tilt_a * b["x"]

    # ---------- 6) ROI 尺寸 ----------
    bws = np.array([b["w"] for b in blobs], float)
    bhs = np.array([b["h"] for b in blobs], float)
    bw_med = float(np.median(bws))
    bh_med = float(np.median(bhs))

    if roi_fit == "band":
        roi_w = roi_h = None
    else:
        # 尺寸按"半高宽的倍数"给：横向 2.4×、纵向 2.7×，等于把条带的尾巴也框进来，
        # 与 ImageJ 里手动画的框（约 2~3 倍条带可见尺寸）一致；纯 FWHM 会漏掉尾部信号。
        roi_w = int(round(max(bw_med * ROI_W_FRAC, bh_med * 1.15, 6)))
        roi_h = int(round(max(bh_med * ROI_H_FRAC, bh_med * 1.6, 8)))
        pitchs = np.diff(np.sort([b["x"] for b in blobs]))
        if pitchs.size:
            roi_w = int(min(roi_w, max(6, float(np.median(pitchs)) * 0.92)))
        else:
            pitchs = np.array([], float)

    lanes: list[Band] = []
    for i, b in enumerate(blobs):
        if roi_fit == "band":
            w_i = max(5, int(round(b["w"] * 1.30)))
            h_i = max(5, int(round(b["h"] * 1.85)))
        else:
            # 逐条带再按"与最近邻的间距"收一次，避免宽框压到隔壁泳道
            xs_all = sorted(bb["x"] for bb in blobs)
            k = xs_all.index(b["x"]) if b["x"] in xs_all else -1
            gaps = []
            if k > 0:
                gaps.append(b["x"] - xs_all[k - 1])
            if 0 <= k < len(xs_all) - 1:
                gaps.append(xs_all[k + 1] - b["x"])
            w_i = roi_w
            if gaps:
                w_i = int(min(w_i, max(5, min(gaps) * 0.95)))
            h_i = roi_h
        cx, cy = b["x"], b["y"]
        # 空泳道 / 明显偏离条带行的位置，一律回到拟合出来的那一行上，
        # 免得空框跑到膜中间或偏上偏下（这些位置本来就没有条带可对）
        line_y = tilt_a * cx + tilt_b
        med_snr = float(np.median([bb.get("snr", 0.0) for bb in blobs])) if blobs else 0.0
        if (b.get("snr", 99) < max(8.0, 0.6 * med_snr)
                or abs(cy - line_y) > max(6.0, bh_med * 1.0)):
            cy = line_y
        roi = Rect(int(round(cx - w_i / 2)), int(round(cy - h_i / 2)), w_i, h_i)
        roi = roi.clipped(w, h)
        lanes.append(Band(
            index=i,
            x=int(round(cx)) + x0,
            y=int(round(cy)) + y0,
            box=Rect(roi.x + x0, roi.y + y0, roi.w, roi.h),
            peak=float(b["peak"]),
            width50=float(b["w"]),
            vext=int(b["h"]),
            peaks_y=1,
            contrast=float(b["snr"]),
        ))

    return Detection(
        band_rect=mrect,
        row_center=int(round(np.median([b["y"] for b in blobs]))) + y0,
        band_height=bh_med,
        lanes=lanes,
        markers_removed=removed,
        debug=dict(sig=sig, origin=(x0, y0), ksize=ksize,
                   markers=[round(m + x0, 1) for m in markers],
                   row_y=[round(b["y"] + y0, 1) for b in blobs],
                   row_tilt_deg=round(row_tilt, 2),
                   lanes_found=len(lanes), candidates=total,
                   padded=int(lane_stats.get("padded", 0)),
                   peaks=int(lane_stats.get("found", len(lanes))),
                   flat=flat, tilt=(tilt_a, tilt_b)),
    )



# --------------------------------------------------------------------------- #
def suggest_row(img: GrayImage, expected_lanes: int | None = None) -> int:
    """只跑一遍检测，返回建议的条带行（给 --band-row 做参考）。"""
    det = detect_bands(img, expected_lanes=expected_lanes)
    return det.row_center


# --------------------------------------------------------------------------- #
def _quality(det: Detection, expected: int | None, img_w: int, img_h: int) -> float:
    """给一次检测结果打分：数量对不对、有多少条真有信号、对比度、间距是否离谱。"""
    n = len(det.lanes)
    if n == 0:
        return -1e9
    snr = np.array([l.contrast for l in det.lanes], float)
    cover = float(np.mean(snr > 6.0))
    med = float(np.median(snr))
    score = 2.4 * cover + 1.0 * float(np.log1p(max(med, 0.0)))
    if expected:
        score -= 3.0 * abs(n - expected)
    xs = np.array(sorted(l.x for l in det.lanes), float)
    if n >= 3:
        d = np.diff(xs)
        cv = float(np.std(d) / max(np.mean(d), 1e-6))
        score -= 0.6 * max(0.0, cv - 0.45)      # 间距太乱扣分（多面板时本身就不齐，权重放低）
    if det.band_height > 0.30 * img_h or det.band_height < 2:
        score -= 2.0                             # 条带高得离谱 = 把整块背景当成条带
    if n and (xs[-1] - xs[0]) < 0.25 * img_w:
        score -= 1.5                             # 全挤在一边
    return float(score)


def detect_bands(img: GrayImage,
                 expected_lanes: int | None = None,
                 band_row: int | None = None,
                 rel_height: float = 0.06,
                 roi_fit: str = "global") -> Detection:
    """自动识别条带。会自己试几组参数，挑打分最高的那组（不需要人工调参）。

    思路：不同膜的最佳顶帽尺度/阈值并不一样，与其写死一组，不如多跑几组、
    用一个可解释的打分函数选——数量对不对、多少条真有信号、对比度、间距是否离谱。
    第一组（默认参数）能对上就直接返回，常见图只要跑一次。
    """
    mrect = membrane_rect(img)
    variants = [dict(ksize_frac=0.10, hi_f=0.18, lo_f=0.38)]
    if expected_lanes:
        variants += [
            dict(ksize_frac=0.075, hi_f=0.12, lo_f=0.30),   # 弱条带 / 小图
            dict(ksize_frac=0.13, hi_f=0.24, lo_f=0.45),    # 弥散 / 大条带
            dict(ksize_frac=0.10, hi_f=0.09, lo_f=0.28),    # 极弱条带
        ]
    else:
        # 不给期望条数时（"这膜到底有几条"由图像自己说），多试一组更灵敏的
        variants.append(dict(ksize_frac=0.085, hi_f=0.12, lo_f=0.30))

    best: Detection | None = None
    best_score = -1e18
    full = Rect(0, 0, img.width, img.height)

    def _once(**kw):
        """膜区域框错时（比如窄图只框到条带本身）永久退回整张图再试。"""
        nonlocal mrect
        try:
            return _detect_once(img, expected_lanes, band_row, roi_fit, mrect=mrect, **kw)
        except Exception:
            if mrect == full:
                raise
            mrect = full
            return _detect_once(img, expected_lanes, band_row, roi_fit, mrect=mrect, **kw)

    for v in variants:
        det = _once(**v)
        sc = _quality(det, expected_lanes, img.width, img.height)
        det.debug.update(variant=v, quality=round(sc, 2))
        if sc > best_score:
            best, best_score = det, sc
        if expected_lanes and len(det.lanes) == expected_lanes:
            snr = [l.contrast for l in det.lanes]
            if snr and float(np.median(snr)) > 6.0:
                return det          # 数量对、信号足，不再试
    return best if best is not None else _once()


def detect_auto(img: GrayImage,
                expected_lanes: int | None = None,
                band_row: int | None = None,
                roi_fit: str = "global") -> Detection:
    """先让图像自己说"有几条"，再和期望值核对。

    给了期望条数时，结果仍按期望条数输出（否则报告的行列对不上），但会把
    **图像实际检出多少条**记在 `debug["n_all"]` / `debug["extras"]` 里，
    上层据此提示"这条膜上其实还有 K 个位置"——不再静默地把多出来的泳道藏掉。
    """
    if not expected_lanes:
        det = detect_bands(img, expected_lanes=None, band_row=band_row, roi_fit=roi_fit)
        det.debug["n_all"] = len(det.lanes)
        det.debug["extras"] = 0
        return det

    full = detect_bands(img, expected_lanes=None, band_row=band_row, roi_fit=roi_fit)
    n_all = len(full.lanes)
    det = detect_bands(img, expected_lanes=expected_lanes, band_row=band_row, roi_fit=roi_fit)
    det.debug["n_all"] = n_all
    det.debug["extras"] = max(0, n_all - len(det.lanes))
    return det
