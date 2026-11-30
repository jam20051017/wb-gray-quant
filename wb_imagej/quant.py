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


def analyse(paths, groups: list[str], repeats: int,
            bit_mode: str = "imagej8",
            band_row: int | None = None,
            rois: dict[int, Rect] | None = None,
            rel_height: float = 0.10,
            roi_shape: str = "rect",
            bg_mode: str = "rolling",
            bg_radius: int = 50,
            roi_fit: str = "global") -> ImageResult:
    """paths 可以是一张图，也可以是同一条蛋白分在多张膜上的图片列表。"""
    if isinstance(paths, (str, bytes)):
        paths = [paths]
    paths = [str(x) for x in paths]
    expected = repeats * len(groups)
    if expected % len(paths):
        raise RuntimeError(
            f"共 {expected} 条带，无法平均分到 {len(paths)} 张图片上；"
            f"请让每条图片上的泳道数一致，或用配置逐个指定。")
    per_image = expected // len(paths)

    images, detections, bands = [], [], []
    lane_offset = 0
    manual = dict(rois or {})
    for k, path in enumerate(paths):
        img = read_image(path, bit_mode=bit_mode)

        # 该图的所有泳道都给了手工框 → 完全跳过自动识别
        given = [manual.get(lane_offset + i) for i in range(per_image)]
        if all(r is not None for r in given):
            ys = [r.y + r.h / 2 for r in given]
            hs = [float(r.h) for r in given]
            det = Detection(
                band_rect=membrane_rect(img),
                row_center=int(round(float(np.mean(ys)))),
                band_height=float(np.mean(hs)) / 1.85,
                lanes=[], markers_removed=0,
                debug=dict(manual=True, origin=(0, 0)),
            )
        else:
            det = detect_auto(img, expected_lanes=per_image, band_row=band_row,
                              roi_fit=roi_fit)
            n_all = int(det.debug.get("n_all") or len(det.lanes))
            if n_all > per_image:
                print(f"[提示] {Path(path).name}: 这条膜上检出 {n_all} 个条带位置，"
                      f"当前按 {per_image} 条计算（分组 × 重复）。"
                      f"若实际就是 {n_all} 条，请把分组/重复次数改成对应数量后重跑。")
            elif len(det.lanes) < per_image:
                print(f"[提示] {Path(path).name}: 只检出 {len(det.lanes)} 条，少于设置的 "
                      f"{per_image} 条（空泳道太多？），已按检出位置补齐。")

        membrane = det.band_rect
        bg_plane = (rolling_ball_background(img, bg_radius)
                    if bg_mode == "rolling" else None)

        for i in range(per_image):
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
        images.append(img)
        detections.append(det)
        lane_offset += per_image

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
