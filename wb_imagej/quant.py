"""定量流程：图片 → 每个泳道的灰度值 → 目标/内参比值。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .detect import Detection, detect_auto, detect_bands, membrane_rect
from .imagej import (GrayImage, Rect, background_level, measure, net_intden,
                     read_image, rolling_ball_background)


@dataclass
class BandResult:
    lane: int
    group: str
    repeat: int
    roi: Rect
    area: float
    mean: float
    min: float
    max: float
    intden: float
    bg_mean: float
    net_intden: float
    gray: int                 # 报告里的"条带灰度值"（取整的净积分密度）
    image_index: int = 0      # 这条带来自第几张图（多图时用）


@dataclass
class ImageResult:
    images: list[GrayImage] = field(default_factory=list)
    detections: list[Detection] = field(default_factory=list)
    bands: list[BandResult] = field(default_factory=list)
    roi_shape: str = "rect"
    bg_mode: str = "rolling"
    bg_radius: int = 50

    # 单图时仍然可以当一张图用
    @property
    def image(self) -> GrayImage:
        return self.images[0]

    @property
    def detection(self) -> Detection:
        return self.detections[0]

    def by_group(self) -> dict[tuple[int, str], BandResult]:
        return {(b.repeat, b.group): b for b in self.bands}

    def bands_of(self, idx: int) -> list[BandResult]:
        return [b for b in self.bands if b.image_index == idx]


def _split_lanes(total: int, weights: list[int]) -> list[int]:
    """把 total 条带按各图检出的条数比例分到每张图（最大余数法），和严格等于 total。

    典型场景：15 个泳道拍成两张图（10 + 5），第一张检出 10 条、第二张 5 条，
    直接按比例分就还原成 10/5；某张图检漏了也会按比例补回来。
    """
    n = len(weights)
    if n == 0:
        return []
    w = [max(0, int(x)) for x in weights]
    if sum(w) <= 0:
        w = [1] * n
    s = float(sum(w))
    raw = [total * x / s for x in w]
    base = [int(np.floor(r)) for r in raw]
    rest = total - sum(base)
    order = sorted(range(n), key=lambda i: raw[i] - base[i], reverse=True)
    for i in order[:max(0, rest)]:
        base[i] += 1
    return base


def analyse(paths, groups: list[str], repeats: int,
            bit_mode: str = "imagej8",
            band_row: int | None = None,
            rois: dict[int, Rect] | None = None,
            rel_height: float = 0.10,
            roi_shape: str = "rect",
            bg_mode: str = "rolling",
            bg_radius: int = 50,
            roi_fit: str = "global",
            lane_counts: list[int] | None = None) -> ImageResult:
    """paths 可以是一张图，也可以是同一条蛋白分在多张膜上的图片列表。

    多图时**不要求每张图的泳道数相同**（10 条 + 5 条完全合法）：
    - `lane_counts` 给定时按它逐图取条数（和为 分组×重复）；
    - 不给时先让每张图自己说有几条，再按比例分配合计条数。
    泳道序号按图片上传顺序从左到右连续编号，分组/重复照旧按序号取。
    """
    if isinstance(paths, (str, bytes)):
        paths = [paths]
    paths = [str(x) for x in paths]
    expected = repeats * len(groups)
    manual = dict(rois or {})

    per: list[int] | None = None
    if lane_counts is not None:
        per = [int(x) for x in lane_counts]
        if len(per) != len(paths):
            raise RuntimeError(f"给了 {len(per)} 张图的条数，但实际有 {len(paths)} 张图")
        if sum(per) != expected:
            raise RuntimeError(
                f"各图条数之和 {sum(per)} 与 分组数×重复次数 = {expected} 不一致；"
                f"请调整每张图的条数，或改分组/重复次数。")

    images = [read_image(p, bit_mode=bit_mode) for p in paths]

    if per is None:
        probe = [detect_auto(img, expected_lanes=None, band_row=band_row,
                             roi_fit=roi_fit) for img in images]
        found = [len(d.lanes) for d in probe]
        if sum(found) == expected:
            per = found
        else:
            per = _split_lanes(expected, found)
            print(f"[提示] 各图自动检出 {found} 条（合计 {sum(found)}），"
                  f"与设置的 {expected} 条不一致，已按比例分配为 {per}；"
                  f"如不对请在网页里拖动/增删取样框。")

    detections, bands = [], []
    lane_offset = 0
    for k, img in enumerate(images):
        cnt = per[k]
        given = [manual.get(lane_offset + i) for i in range(cnt)]
        if cnt and all(r is not None for r in given):
            ys = [r.y + r.h / 2 for r in given]
            hs = [float(r.h) for r in given]
            det = Detection(
                band_rect=membrane_rect(img),
                row_center=int(round(float(np.mean(ys)))),
                band_height=float(np.mean(hs)) / 1.85,
                lanes=[], markers_removed=0,
                debug=dict(manual=True, origin=(0, 0)),
            )
        elif cnt == 0:
            det = Detection(
                band_rect=membrane_rect(img),
                row_center=img.height // 2,
                band_height=max(8.0, img.height * 0.05),
                lanes=[], markers_removed=0, debug=dict(empty=True),
            )
        else:
            det = detect_auto(img, expected_lanes=cnt, band_row=band_row,
                              roi_fit=roi_fit)
            n_all = int(det.debug.get("n_all") or len(det.lanes))
            padded = int(det.debug.get("padded") or 0)
            if padded:
                print(f"[提示] {Path(paths[k]).name}: 这张膜只认出 {cnt - padded} 条，"
                      f"已补 {padded} 个空泳道凑够 {cnt} 条；补出来的位置是空白，"
                      f"测到的是背景（数值很低），请核对取样框，"
                      f"或把每张图的实际条数写进设置后重跑。")
            if n_all > cnt:
                print(f"[提示] {Path(paths[k]).name}: 这条膜上检出 {n_all} 个条带位置，"
                      f"当前按 {cnt} 条计算。若实际就是 {n_all} 条，"
                      f"请把分组/重复次数改成对应数量后重跑。")
            elif len(det.lanes) < cnt:
                print(f"[提示] {Path(paths[k]).name}: 只检出 {len(det.lanes)} 条，少于设置的 "
                      f"{cnt} 条（空泳道太多？），已按检出位置补齐。")

        membrane = det.band_rect
        bg_plane = (rolling_ball_background(img, bg_radius)
                    if bg_mode == "rolling" else None)

        for i in range(cnt):
            gi = lane_offset + i
            roi = manual.get(gi)
            if roi is None:
                roi = det.lanes[i].box
            m = measure(img, roi, shape=roi_shape)
            if bg_plane is not None:
                r = roi.clipped(img.width, img.height)
                bg = float(bg_plane[r.y:r.y2, r.x:r.x2].mean())
            else:
                bg = background_level(img, roi, membrane)
            net = net_intden(m, bg)
            bands.append(BandResult(
                lane=gi, group=groups[gi % len(groups)], repeat=gi // len(groups) + 1,
                roi=roi, area=m["Area"], mean=m["Mean"], min=m["Min"], max=m["Max"],
                intden=m["IntDen"], bg_mean=bg, net_intden=net,
                gray=int(round(net)), image_index=k,
            ))
        detections.append(det)
        lane_offset += cnt

    return ImageResult(images=images, detections=detections, bands=bands,
                       roi_shape=roi_shape, bg_mode=bg_mode, bg_radius=bg_radius)


def ratios(target: ImageResult, reference: ImageResult,
           groups: list[str], repeats: int) -> dict[tuple[int, str], float]:
    t = target.by_group()
    r = reference.by_group()
    out = {}
    for rep in range(1, repeats + 1):
        for g in groups:
            rv = r[(rep, g)].net_intden
            out[(rep, g)] = t[(rep, g)].net_intden / rv if rv else float("nan")
    return out


def summary(ratio: dict[tuple[int, str], float], groups: list[str],
            repeats: int) -> dict[str, dict[str, float]]:
    """按组汇总 mean / SD / SEM / n / 相对表达量（以第一组为 1.0）。"""
    stats = {}
    for g in groups:
        vals = np.array([ratio[(rep, g)] for rep in range(1, repeats + 1)], dtype=float)
        stats[g] = dict(
            mean=float(np.mean(vals)),
            sd=float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0,
            sem=float(np.std(vals, ddof=1) / np.sqrt(len(vals))) if len(vals) > 1 else 0.0,
            n=int(len(vals)),
        )
    base = stats[groups[0]]["mean"]
    for g in groups:
        stats[g]["relative"] = stats[g]["mean"] / base if base else float("nan")
    return stats
