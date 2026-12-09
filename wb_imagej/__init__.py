"""wb_imagej —— 按 ImageJ 灰度测量算法做 Western Blot 定量。

对外只暴露最常用的几个函数/类，方便脚本化调用：

    from wb_imagej import analyse, ratios, build_report
"""

__version__ = "1.10.2"

from .imagej import GrayImage, Rect, measure, read_image, background_level, net_intden
from .detect import detect_bands, Detection, Band
from .quant import analyse, ratios, summary, ImageResult, BandResult
from .report import build_report

__all__ = [
    "GrayImage", "Rect", "measure", "read_image", "background_level", "net_intden",
    "detect_bands", "Detection", "Band",
    "analyse", "ratios", "summary", "ImageResult", "BandResult",
    "build_report", "__version__",
]
