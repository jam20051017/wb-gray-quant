"""多图 = 一条膜拍成多张（各图泳道数不同）的自检。

场景：15 个泳道（5 组 × 3 次）拍成两张图，第一张 10 条、第二张 5 条。
以前代码要求"平均分"，15 不能被 2 整除就直接报错；现在按各图实际条数处理。
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wb_imagej.quant import analyse  # noqa: E402


def make_membrane(n_lanes=15, seed=0):
    rng = np.random.default_rng(seed)
    lane_gap, margin = 92, 70
    W = margin * 2 + lane_gap * (n_lanes - 1)
    H = 420
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    img = np.full((H, W), 215.0)
    cy = H / 2
    for i in range(n_lanes):
        cx = margin + i * lane_gap
        amp = 90 + 12 * (i % 3)
        band = amp * np.exp(-((xx - cx) ** 2) / (2 * 20.0 ** 2)
                            - ((yy - cy) ** 2) / (2 * 11.0 ** 2))
        img -= band
    img += rng.normal(0, 2.0, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8), margin, lane_gap, H, W


def main():
    arr, margin, gap, H, W = make_membrane()
    cut = margin + 9.5 * gap                # 第 10 与第 11 条之间切开
    out = Path(__file__).resolve().parent / "_tmp_multi"
    out.mkdir(exist_ok=True)
    p1, p2 = out / "part1.tif", out / "part2.tif"
    Image.fromarray(arr[:, :int(cut)]).save(p1)
    Image.fromarray(arr[:, int(cut):]).save(p2)

    groups = ["con", "mod", "si", "veh", "dose"]
    res = analyse([p1, p2], groups, 3)
    n1 = len(res.bands_of(0))
    n2 = len(res.bands_of(1))
    ok = True
    print(f"检出：图1 {n1} 条，图2 {n2} 条，合计 {len(res.bands)}")
    ok &= n1 == 10 and n2 == 5 and len(res.bands) == 15
    print(f"分组映射：{[b.group for b in res.bands[:6]]} … {[b.group for b in res.bands[-2:]]}")
    ok &= [b.group for b in res.bands] == groups * 3

    # 显式给条数也要一致
    res2 = analyse([p1, p2], groups, 3, lane_counts=[10, 5])
    ok &= [b.roi.x for b in res2.bands] == [b.roi.x for b in res.bands]
    print("显式 lane_counts=[10,5] 结果一致：", [b.roi.x for b in res2.bands] == [b.roi.x for b in res.bands])

    # 三张图（6 + 8 + 7）也要能跑：7 组 × 3 次 = 21 条
    arr21, margin, gap, H, W = make_membrane(n_lanes=21, seed=7)
    cut2 = margin + 5.5 * gap
    cut3 = margin + 13.5 * gap
    p3, p4, p5 = out / "q1.tif", out / "q2.tif", out / "q3.tif"
    Image.fromarray(arr21[:, :int(cut2)]).save(p3)
    Image.fromarray(arr21[:, int(cut2):int(cut3)]).save(p4)
    Image.fromarray(arr21[:, int(cut3):]).save(p5)
    res3 = analyse([p3, p4, p5], ["g1", "g2", "g3", "g4", "g5", "g6", "g7"], 3)
    got3 = [len(res3.bands_of(i)) for i in range(3)]
    print(f"三张图：{got3}，合计 {len(res3.bands)}")
    ok &= got3 == [6, 8, 7] and len(res3.bands) == 21

    # 图上只有 5 条，却按 6 条算：补出来的空泳道不能"借"隔壁条带的框
    arr5, margin, gap, H, W = make_membrane(n_lanes=5, seed=3)
    p6 = out / "five.tif"
    Image.fromarray(arr5).save(p6)
    res5 = analyse([p6], ["con", "mod"], 3)
    rois = [(b.roi.x, b.roi.y, b.roi.w, b.roi.h) for b in res5.bands]
    vals = [round(b.net_intden, 6) for b in res5.bands]
    dup_roi = len(rois) != len(set(rois))
    dup_val = len(vals) != len(set(vals))
    print(f"5 条图按 6 条算：框重合={dup_roi}，数值重复={dup_val}")
    ok &= not dup_roi and not dup_val

    print("通过" if ok else "失败")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
