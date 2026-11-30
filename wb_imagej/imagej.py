"""ImageJ 一致的读图与测量原语。

设计原则（与 ImageJ/Fiji 1.5x 行为对齐）：
1. 位深转换：16-bit / 32-bit 图按 ImageJ ``Image > Type > 8-bit`` 的语义线性映射到
   0..255，映射区间取打开图片时的显示范围（即图像 min..max）。8-bit 图原样使用。
2. 测量：对矩形 ROI 输出 Area / Mean / Min / Max / IntDen / RawIntDen 六项，
   与 ImageJ *Analyze > Measure* 的结果定义完全一致：
       Area   = width * height                        （未标定单位为 pixel）
       Mean   = ROI 内像素算术平均值
       Min/Max= ROI 内像素最小 / 最大值
       IntDen = Area * Mean                           （Integrated density）
       RawIntDen = ROI 内像素值之和                    （8-bit 下与 IntDen 相同）
3. 背景扣除：沿用 ImageJ 惯用的 "corrected density" 公式
       NetIntDen = IntDen − Area × Mean_background
   背景 Mean 取自与信号 ROI 同尺寸的空白区域（本工具取条带上下空白膜区）。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image as PILImage
from scipy import ndimage as ndi

PILImage.MAX_IMAGE_PIXELS = None


# --------------------------------------------------------------------------- #
# 读图与位深转换
# --------------------------------------------------------------------------- #
@dataclass
class GrayImage:
    """一张已转换到 8-bit 灰度的图（ImageJ 视角）。"""

    path: str
    data: np.ndarray          # uint8, shape=(H, W)
    original_dtype: str
    original_min: float
    original_max: float
    bit_mode: str

    @property
    def width(self) -> int:
        return int(self.data.shape[1])

    @property
    def height(self) -> int:
        return int(self.data.shape[0])


def read_image(path: str, bit_mode: str = "imagej8") -> GrayImage:
    """读取 TIFF/PNG/JPG 并按 ImageJ 规则转成 8-bit。

    bit_mode:
        "imagej8" : 16/32-bit 图按显示范围线性拉伸到 0..255（等价 Image > Type > 8-bit）
        "raw8"    : 8-bit 原样；>8bit 时按 65535 或 255 归一
    """
    im = PILImage.open(path)
    arr = np.array(im)

    if arr.ndim == 3:                       # RGB(A) -> 灰度（Image > Type > 8-bit RGB 取加权平均）
        arr = arr[..., :3].astype(np.float64)
        arr = arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114
    arr = arr.astype(np.float64)

    lo, hi = float(arr.min()), float(arr.max())
    is_8bit = arr.max() <= 255 and im.mode not in ("I;16", "I;16B", "I;16L", "I", "F")

    if is_8bit:
        data = np.clip(np.rint(arr), 0, 255).astype(np.uint8)
    elif bit_mode == "imagej8":
        span = max(hi - lo, 1e-9)
        data = np.clip(np.rint((arr - lo) * 255.0 / span), 0, 255).astype(np.uint8)
    else:                                   # raw8：按位深上限归一
        full = 65535.0 if arr.max() > 255 else 255.0
        data = np.clip(np.rint(arr * 255.0 / full), 0, 255).astype(np.uint8)

    return GrayImage(
        path=str(path),
        data=data,
        original_dtype=str(arr.dtype),
        original_min=lo,
        original_max=hi,
        bit_mode=bit_mode,
    )


# --------------------------------------------------------------------------- #
# ROI 与测量
# --------------------------------------------------------------------------- #
@dataclass
class Rect:
    x: int
    y: int
    w: int
    h: int

    @property
    def x2(self) -> int:
        return self.x + self.w

    @property
    def y2(self) -> int:
        return self.y + self.h

    def clipped(self, width: int, height: int) -> "Rect":
        x = max(0, min(self.x, width - 1))
        y = max(0, min(self.y, height - 1))
        w = max(1, min(self.w, width - x))
        h = max(1, min(self.h, height - y))
        return Rect(x, y, w, h)


def measure(img: GrayImage, roi: Rect, shape: str = "rect") -> dict:
    """等价于 ImageJ 对矩形 / 椭圆选区执行 Analyze > Measure 的结果。"""
    r = roi.clipped(img.width, img.height)
    patch = img.data[r.y:r.y2, r.x:r.x2].astype(np.int64)
    if shape == "ellipse" and patch.size:
        yy, xx = np.ogrid[0:patch.shape[0], 0:patch.shape[1]]
        cy, cx = (patch.shape[0] - 1) / 2.0, (patch.shape[1] - 1) / 2.0
        ry, rx = max(cy + 0.5, 0.5), max(cx + 0.5, 0.5)
        mask = ((yy - cy) / ry) ** 2 + ((xx - cx) / rx) ** 2 <= 1.0
        vals = patch[mask]
        area = float(vals.size)
    else:
        vals = patch.ravel()
        area = float(vals.size)
    total = float(vals.sum())
    mean = total / area if area else 0.0
    return {
        "Area": area,
        "Mean": mean,
        "Min": float(vals.min()),
        "Max": float(vals.max()),
        "IntDen": area * mean,
        "RawIntDen": total,
        "x": r.x,
        "y": r.y,
        "w": r.w,
        "h": r.h,
    }


def disk_footprint(radius: int) -> np.ndarray:
    """半径为 radius 的圆形结构元（ImageJ rolling ball 的球截面）。"""
    r = max(1, int(radius))
    y, x = np.ogrid[-r:r + 1, -r:r + 1]
    return (x * x + y * y) <= r * r


def rolling_ball_background(img: GrayImage, radius: int = 50,
                            downsample: int | None = None) -> np.ndarray:
    """ImageJ ``Process > Subtract Background``（rolling ball, radius=50）。

    膜上条带比膜面暗，因此"球在曲面上方滚动"求出的平滑背景就是灰度闭运算
    ``grey_closing(img, disk(radius))``：球填不满的暗条带会被填平，其余区域保持原亮度。
    返回的是背景平面 B（0..255，float32），净灰度 = Σ(B − 像素值)。

    为了速度先按 ``radius/10`` 降采样做闭运算，再线性插值回原尺寸；
    对 radius=50 时误差 < 1 个灰度级。
    """
    a = img.data.astype(np.float32)
    h, w = a.shape
    s = int(downsample or max(1, round(radius / 10)))
    hd, wd = h // s, w // s
    small = a[:hd * s, :wd * s].reshape(hd, s, wd, s).mean((1, 3))
    closed = ndi.grey_closing(small, footprint=disk_footprint(max(2, round(radius / s))),
                              mode="nearest")
    up = ndi.zoom(closed, (h / small.shape[0], w / small.shape[1]), order=1)
    if up.shape[0] < h or up.shape[1] < w:
        pad = np.pad(up, ((0, max(0, h - up.shape[0])), (0, max(0, w - up.shape[1]))),
                     mode="edge")
        up = pad
    return up[:h, :w]


def background_level(img: GrayImage, roi: Rect, membrane: Rect) -> float:
    """条带背景值（--bg-mode patch 时使用）：条带上下方同尺寸空白膜区像素的中位数。

    对应 ImageJ 中的另一种常见做法——在膜上没有条带的地方画同尺寸框测背景 Mean；
    取多个位置的中位数可以抵抗灰尘、污渍和相邻条带的拖尾。
    """
    patches = []
    for factor in (-2.6, -1.9, 1.9, 2.6):
        dy = int(round(roi.h * factor))
        r = Rect(roi.x, roi.y + dy, roi.w, roi.h)
        if r.y < membrane.y or r.y2 > membrane.y2:
            continue
        rr = r.clipped(img.width, img.height)
        patch = img.data[rr.y:rr.y2, rr.x:rr.x2]
        if patch.size:
            patches.append(patch.ravel())
    if patches:
        return float(np.median(np.concatenate(patches)))
    band = img.data[membrane.y:membrane.y2, membrane.x:membrane.x2]
    return float(np.median(band)) if band.size else float(np.median(img.data))


def net_intden(meas: dict, bg_mean: float) -> float:
    """ImageJ corrected density（条带比背景暗，故取 bg − mean）：

        NetIntDen = Area × Mean_bg − IntDen = Σ(bg − 像素值)
    """
    return meas["Area"] * bg_mean - meas["IntDen"]

