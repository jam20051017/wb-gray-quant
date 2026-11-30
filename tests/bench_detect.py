"""条带定位精度基准：合成图（已知真值）→ 量"框得准不准"。

用法：
    python tests/bench_detect.py            # 跑 12 张合成图，输出平均定位误差 / IoU
    python tests/bench_detect.py --save     # 顺便把合成图存到 %TEMP%/wb_bench
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wb_imagej.imagej import GrayImage, Rect          # noqa: E402
from wb_imagej.detect import detect_bands            # noqa: E402


@dataclass
class Truth:
    cx: float
    cy: float
    w: float          # FWHM
    h: float


def synth(seed: int, n_lanes: int = 6, with_ladder: bool = True,
          empty_ratio: float = 0.0) -> tuple[GrayImage, list[Truth]]:
    """造一张"像膜"的图：倾斜 + 背景梯度 + 噪声 + 可选 ladder + 可选空泳道。"""
    rng = np.random.default_rng(seed)
    H, W = int(rng.integers(380, 620)), int(rng.integers(1000, 1650))
    img = np.full((H, W), float(rng.uniform(220, 245)))
    yy, xx = np.mgrid[0:H, 0:W]
    # 背景：左右/上下缓变 + 一点点斜向
    img += rng.uniform(-12, 12) * (xx / W) + rng.uniform(-8, 8) * (yy / H)

    slope = rng.uniform(-0.05, 0.05)
    row0 = H * rng.uniform(0.42, 0.58)
    row = lambda x: row0 + slope * (x - W / 2)      # noqa: E731

    margin = int(W * rng.uniform(0.06, 0.10))
    span = W - 2 * margin
    pitch = span / (n_lanes + (1.2 if with_ladder else 0) * 0)
    # 泳道位置：随机扰动 ±15%，不要等间距（真实胶就是这样）
    base = margin + pitch * 0.6 + np.arange(n_lanes) * (span - pitch * 1.2) / max(n_lanes - 1, 1)
    xs = base + rng.uniform(-pitch * 0.12, pitch * 0.12, n_lanes)

    truth: list[Truth] = []
    for i, cx in enumerate(xs):
        if rng.random() < empty_ratio:
            truth.append(Truth(float(cx), float(row(cx)), 0, 0))   # 空泳道
            continue
        sx = rng.uniform(7, 16)                       # 横向 sigma
        sy = rng.uniform(2.6, 6.5)                    # 纵向 sigma
        amp = rng.uniform(25, 130)
        cy = row(cx) + rng.normal(0, 2.0)             # 条带不完全在一条线上
        img -= amp * np.exp(-((xx - cx) ** 2) / (2 * sx ** 2)
                            - ((yy - cy) ** 2) / (2 * sy ** 2))
        truth.append(Truth(float(cx), float(cy), 2.355 * sx, 2.355 * sy))

    if with_ladder:
        lx = margin * 0.45 if rng.random() < 0.5 else W - margin * 0.45
        for k in range(8):
            ly = row(lx) + (k - 3.5) * rng.uniform(34, 46)
            if 20 <= ly < H - 20:
                img[int(ly - 5):int(ly + 5), int(lx - 15):int(lx + 15)] -= rng.uniform(60, 120)

    # ---- 让它更像真实扫描件 ----
    # 1) 暗角（镜头/扫描仪衰减）
    cxv, cyv = W / 2, H / 2
    vig = 1.0 - 0.16 * (((xx - cxv) / W) ** 2 + ((yy - cyv) / H) ** 2) * 4
    img *= np.clip(vig, 0.75, 1.0)

    # 2) 条带行上的横向拖尾（上样量大 / 弥散时很常见）
    if rng.random() < 0.6:
        y0 = int(row(W / 2))
        tail = np.exp(-((yy - y0) ** 2) / (2 * (rng.uniform(8, 16)) ** 2))
        img -= rng.uniform(6, 16) * tail

    # 3) 灰尘 / 污点
    for _ in range(int(rng.integers(0, 4))):
        px, py = rng.integers(20, W - 20), rng.integers(20, H - 20)
        r = rng.uniform(2, 5)
        img -= rng.uniform(50, 140) * np.exp(-(((xx - px) ** 2 + (yy - py) ** 2) / (2 * r ** 2)))

    # 4) 极少数情况有饱和条带（过曝，中心被削平）
    if rng.random() < 0.35:
        k = int(rng.integers(0, n_lanes))
        band = truth[k]
        if band.w > 0:
            centre = (xx - band.cx) ** 2 / (2 * (band.w / 2.355) ** 2) +                      (yy - band.cy) ** 2 / (2 * (band.h / 2.355) ** 2)
            img = np.where(centre < 1.2, np.minimum(img, 12), img)

    img += rng.normal(0, rng.uniform(2.0, 6.0), img.shape)
    # 膜边缘外更暗
    m = np.zeros((H, W), bool)
    m[int(H * 0.05):int(H * 0.95), int(W * 0.03):int(W * 0.97)] = True
    img[~m] -= rng.uniform(40, 70)
    img = ndi.gaussian_filter(np.clip(img, 0, 255), 1.1)

    img8 = np.clip(img, 0, 255).astype(np.uint8)
    g = GrayImage(path=f"synth{seed}.png", data=img8, original_dtype="uint8",
                  original_min=float(img8.min()), original_max=float(img8.max()),
                  bit_mode="imagej8")
    return g, truth


def match(truth: list[Truth], boxes: list[Rect]) -> tuple[int, float, float, float, float]:
    """一对一匹配（贪心按中心距离）。

    返回 (匹配数, 平均中心误差, 平均 IoU, 宽/高 相对真值的倍数中位数)。
    """
    used = set()
    errs, ious, wr, hr = [], [], [], []
    for t in truth:
        if t.w <= 0:
            continue
        best, bd = None, 1e9
        for j, b in enumerate(boxes):
            if j in used:
                continue
            d = np.hypot(b.x + b.w / 2 - t.cx, b.y + b.h / 2 - t.cy)
            if d < bd:
                best, bd = j, d
        if best is None or bd > 40:
            continue
        used.add(best)
        b = boxes[best]
        errs.append(bd)
        ix = max(0, min(b.x + b.w, t.cx + t.w / 2) - max(b.x, t.cx - t.w / 2))
        iy = max(0, min(b.y + b.h, t.cy + t.h / 2) - max(b.y, t.cy - t.h / 2))
        inter = ix * iy
        union = b.w * b.h + t.w * t.h - inter
        ious.append(inter / union if union > 0 else 0.0)
        wr.append(b.w / t.w if t.w else float("nan"))
        hr.append(b.h / t.h if t.h else float("nan"))
    return (len(errs),
            float(np.mean(errs)) if errs else float("nan"),
            float(np.mean(ious)) if ious else float("nan"),
            float(np.nanmedian(wr)) if wr else float("nan"),
            float(np.nanmedian(hr)) if hr else float("nan"))


def main() -> int:
    save = "--save" in sys.argv
    outdir = Path(__import__("os").environ.get("TEMP", ".")) / "wb_bench"
    if save:
        outdir.mkdir(exist_ok=True)

    rows = []
    for seed in range(12):
        img, truth = synth(seed, n_lanes=6, with_ladder=(seed % 3 != 2),
                           empty_ratio=0.0)
        det = detect_bands(img, expected_lanes=6)
        boxes = [b.box for b in det.lanes]
        n, err, iou, wr, hr = match(truth, boxes)
        rows.append((seed, len(truth), len(boxes), n, err, iou, wr, hr))
        if save:
            Image.fromarray(img.data).save(outdir / f"synth{seed:02d}.png")
        print(f"  seed {seed:2d}: 真值 {len(truth)}  检出 {len(boxes)}  匹配 {n}  "
              f"中心误差 {err:5.1f}px  框宽×{wr:.1f} 框高×{hr:.1f}")

    arr = np.array([(r[4], r[6], r[7]) for r in rows], float)
    print(f"\n平均：中心误差 {np.nanmean(arr[:,0]):.1f} px   "
          f"框宽 {np.nanmedian(arr[:,1]):.1f}×半高宽  框高 {np.nanmedian(arr[:,2]):.1f}×半高宽"
          f"   检出/真值 {sum(r[3] for r in rows)}/{sum(r[1] for r in rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
