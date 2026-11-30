"""自检脚本：验证测量原语与 ImageJ 定义一致，并对示例图跑一次端到端。

运行：
    python tests/selfcheck.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image as PILImage

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wb_imagej.imagej import (GrayImage, Rect, measure, net_intden,  # noqa: E402
                              read_image, rolling_ball_background)
from wb_imagej.detect import detect_bands  # noqa: E402

OK, FAIL = "  [ok] ", "  [FAIL] "
results = []


def check(name: str, cond: bool, detail: str = "") -> None:
    results.append(cond)
    print((OK if cond else FAIL) + name + (f"   {detail}" if detail and not cond else ""))


# --------------------------------------------------------------------------- #
print("1) ImageJ Measure 语义")
arr = np.full((100, 100), 200, dtype=np.uint8)
arr[10:20, 10:30] = 50                     # 20 宽 × 10 高 的暗条带
img = GrayImage("synthetic", arr, "uint8", 50, 200, "imagej8")
m = measure(img, Rect(10, 10, 20, 10))
check("Area = w×h", m["Area"] == 200, str(m["Area"]))
check("Mean = 50", abs(m["Mean"] - 50) < 1e-9, str(m["Mean"]))
check("Min/Max = 50/50", m["Min"] == 50 and m["Max"] == 50)
check("IntDen = Area×Mean = 10000", abs(m["IntDen"] - 10000) < 1e-9, str(m["IntDen"]))
check("RawIntDen = Σ像素 = 10000", m["RawIntDen"] == 10000, str(m["RawIntDen"]))
net = net_intden(m, 200.0)
check("NetIntDen = Σ(bg−px) = 30000", abs(net - 30000) < 1e-9, str(net))

print("2) 16-bit → 8-bit 映射（ImageJ Image > Type > 8-bit 语义）")
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "t16.tif"
    a16 = np.array([[0, 32768], [65535, 16384]], dtype=np.uint16)
    PILImage.fromarray(a16).save(p)
    g = read_image(str(p))
    check("原始位深记录为 16-bit", g.original_max == 65535, str(g.original_max))
    check("最大值映射到 255", int(g.data.max()) == 255, str(g.data.tolist()))
    check("最小值映射到 0", int(g.data.min()) == 0, str(g.data.tolist()))

print("3) 滚动球背景（Process > Subtract Background, r=50）")
arr2 = np.full((200, 200), 180, dtype=np.uint8)
arr2[90:110, 60:140] = 40                  # 80×20 的暗条带
img2 = GrayImage("synthetic2", arr2, "uint8", 40, 180, "imagej8")
B = rolling_ball_background(img2, 50)
check("背景平面尺寸一致", B.shape == arr2.shape, str(B.shape))
check("背景平面≈膜面亮度", abs(float(B[150:170, 20:50].mean()) - 180) < 3,
      f"{float(B[150:170, 20:50].mean()):.1f}")
band_net = float(B[95:105, 80:120].mean() - arr2[95:105, 80:120].mean())
check("条带处 B−像素 > 0（背景被正确抬高）", band_net > 50, f"{band_net:.1f}")

print("4) 椭圆 ROI（SOP 里的椭圆形选框）")
me = measure(img2, Rect(60, 90, 80, 20), shape="ellipse")
check("椭圆 Area < 矩形 Area", me["Area"] < 80 * 20, f"{me['Area']:.0f}")
check("椭圆 Mean 与矩形接近", abs(me["Mean"] - 40) < 1e-6, f"{me['Mean']:.1f}")

print("5) 示例图片端到端")
base = Path(__file__).resolve().parents[1] / "原始图片"   # 把你的两张示例图放这里即可
ets, gap = base / "ETS1.tiff", base / "GAPDH.tiff"
if ets.exists() and gap.exists():
    for f, exp in ((ets, 6), (gap, 6)):
        det = detect_bands(read_image(str(f)), expected_lanes=exp)
        check(f"{f.name} 检出 {exp} 条泳道", len(det.lanes) == exp, str(len(det.lanes)))
        check(f"{f.name} ROI 均在膜内",
              all(det.band_rect.x <= l.box.x and l.box.x2 <= det.band_rect.x2
                  for l in det.lanes))
else:
    print(f"  (跳过：没有找到示例图片，放到 {base} 下再跑)")

print(f"\n通过 {sum(results)}/{len(results)}")
sys.exit(0 if all(results) else 1)
