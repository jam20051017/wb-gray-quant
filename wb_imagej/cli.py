"""命令行入口。

用法示例
--------
# 最简：一张目标图 + 一张内参图
python -m wb_imagej --target ETS1.tiff --reference GAPDH.tiff -o out/WB-结果分析.xlsx

# 用配置文件（可写全客户信息、电泳条件、手工 ROI 等）
python -m wb_imagej --init-config wb.json     # 生成模板
python -m wb_imagej --config wb.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .detect import detect_bands
from .imagej import Rect, read_image
from .overlay import draw
from .quant import analyse, ratios, summary
from .report import build_report


def _parse_rois(raw: dict | None) -> dict[int, Rect] | None:
    if not raw:
        return None
    return {int(k): Rect(int(v["x"]), int(v["y"]), int(v["w"]), int(v["h"]))
            for k, v in raw.items()}


def _write_config(path: Path) -> None:
    cfg = {
        "report": {
            "客户姓名": "",
            "标本来源": "",
            "标本类型": "",
            "标本数量": "",
            "指标数量": 1,
            "报告日期": "",
            "检测指标": "",
            "上样体积": 10,
        },
        "groups": ["con", "mod"],
        "repeats": 3,
        "bit_mode": "imagej8",
        "bg_mode": "rolling",
        "rolling_radius": 50,
        "roi_shape": "rect",
        "target": {
            "name": "ETS1",
            "image": "ETS1.tiff",
            "band_row": None,
            "rois": {},
            "condition": {"mw": "50kDa", "gel": 0.1, "stack_v": 80,
                          "sep_v": 120, "transfer": "40min"},
        },
        "reference": {
            "name": "GAPDH",
            "image": "GAPDH.tiff",
            "band_row": None,
            "rois": {},
            "condition": {"mw": "36kDa", "gel": 0.1, "stack_v": 80,
                          "sep_v": 120, "transfer": "40min"},
        },
    }
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成配置模板：{path}")


def _ask(prompt: str, default: str = "") -> str:
    tip = f"{prompt}" + (f"（默认 {default}）" if default else "")
    val = input(f"{tip}：").strip().strip('"').strip("'")
    return val or default


def _interactive(args):
    print("=" * 60)
    print(" Western Blot 灰度定量（ImageJ 算法）—— 交互模式")
    print("=" * 60)
    t = _ask("目标蛋白图片路径（TIFF/PNG/JPG）", args.target or "")
    r = _ask("内参蛋白图片路径", args.reference or "")
    if not t or not r:
        print("图片路径不能为空。")
        return None
    args.target, args.reference = t, r
    args.target_name = _ask("目标蛋白名称", args.target_name)
    args.reference_name = _ask("内参蛋白名称", args.reference_name)
    args.groups = _ask("分组（逗号分隔，顺序=泳道顺序）", args.groups)
    try:
        args.repeats = int(_ask("重复次数", str(args.repeats)))
    except ValueError:
        args.repeats = 3
    args.target_mw = _ask("目标蛋白分子量（可留空）", "")
    args.ref_mw = _ask("内参分子量（可留空）", "")
    out = _ask("输出表格路径", "output/WB-结果分析.xlsx")
    args.out = out
    if not Path(t).exists():
        print(f"找不到文件：{t}")
        return None
    if not Path(r).exists():
        print(f"找不到文件：{r}")
        return None
    return args


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="wb_imagej",
        description="按 ImageJ 的灰度测量算法，从 Western Blot 原始图片生成灰度值/比值表格")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--init-config", metavar="FILE", help="生成配置文件模板后退出")
    ap.add_argument("--config", help="从 JSON 配置运行")
    ap.add_argument("--target", action="append",
                    help="目标蛋白原图（TIFF/PNG/JPG）；多条带分在多张图上时可重复给，或用逗号分隔")
    ap.add_argument("--reference", "--ref", dest="reference", action="append",
                    help="内参蛋白原图；同样支持多张")
    ap.add_argument("--target-name", default="ETS1")
    ap.add_argument("--reference-name", default="GAPDH")
    ap.add_argument("--groups", default="con,mod", help="样品分组，逗号分隔，顺序即泳道顺序")
    ap.add_argument("--repeats", type=int, default=3, help="重复次数（默认 3）")
    ap.add_argument("--bit-mode", default="imagej8", choices=["imagej8", "raw8"])
    ap.add_argument("--band-row", type=int, default=None,
                    help="手工指定条带行（原图 y 坐标），自动识别失败时使用")
    ap.add_argument("--target-band-row", type=int, default=None)
    ap.add_argument("--ref-band-row", type=int, default=None)
    ap.add_argument("--bg-mode", default="rolling", choices=["rolling", "patch"],
                    help="背景模型：rolling=Process>Subtract Background 滚动球（默认），patch=同尺寸空白框")
    ap.add_argument("--rolling-radius", type=int, default=50, help="滚动球半径（默认 50，与 SOP 一致）")
    ap.add_argument("--roi-shape", default="rect", choices=["rect", "ellipse"], help="取样框形状")
    ap.add_argument("--rois", default=None,
                    help="手工取样框 JSON：{\"target\":{\"0\":{\"x\":..,\"y\":..,\"w\":..,\"h\":..}}, \"reference\":{...}}；"
                         "给全了就不再自动识别")
    ap.add_argument("--roi-fit", default="global", choices=["global", "band"],
                    help="global=所有条带同尺寸框（默认，可比性最好）；band=每条带按自身大小")
    ap.add_argument("--no-figure", action="store_true", help="不生成条带展示图与柱状图")
    ap.add_argument("--panel-repeat", type=int, default=1, help="条带展示图用第几次重复（默认 1）")
    ap.add_argument("--chart-points", action="store_true", help="柱状图上叠加每次重复的散点")
    ap.add_argument("--chart-image", default=None,
                    help="用外部（如 Prism 导出）的柱状图替换 D16 的图，例如 --chart-image 柱状图.png")
    ap.add_argument("--chart-mode", default="preview", choices=["preview", "prism"],
                    help="preview=先用同款预览图占位；prism=只留占位框，等你在 Prism 里导出后替换")
    ap.add_argument("--no-prism", action="store_true", help="不生成 GraphPad Prism 工程文件")
    ap.add_argument("--prism-template", default=None,
                    help="用作样式的 .pzfx（会带出其 <Template> 块），默认自动找 样例.pzfx")
    ap.add_argument("--target-mw", default="", help="目标蛋白分子量，如 50kDa")
    ap.add_argument("--ref-mw", default="", help="内参蛋白分子量，如 36kDa")
    ap.add_argument("-o", "--out", default="output/WB-结果分析.xlsx")
    ap.add_argument("--qc-dir", default=None, help="QC 叠加图输出目录（默认与 -o 同目录）")
    ap.add_argument("--no-qc", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="只打印检测结果，不出表格")
    ap.add_argument("--detail", action="store_true",
                    help="额外输出 ImageJ测量明细 / 分组汇总 / 测量参数 三个附页（默认只出主表）")
    ap.add_argument("-i", "--interactive", action="store_true", help="交互式：逐项询问参数")
    args = ap.parse_args(argv)

    if args.init_config:
        _write_config(Path(args.init_config))
        return 0

    if args.interactive:
        args = _interactive(args)
        if args is None:
            return 1

    meta: dict = {}
    cfg: dict = {}
    if args.config:
        cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
        base = Path(args.config).resolve().parent
        meta = dict(cfg.get("report") or {})
        t_cfg, r_cfg = cfg.get("target", {}), cfg.get("reference", {})

        def _imgs(node):
            val = node.get("images", node.get("image"))
            if val is None:
                return []
            val = [val] if isinstance(val, str) else list(val)
            out = []
            for v in val:
                out.append(str(v) if Path(v).is_absolute() else str((base / v).resolve()))
            return out

        target_img, ref_img = _imgs(t_cfg), _imgs(r_cfg)
        t_name, r_name = t_cfg.get("name", "ETS1"), r_cfg.get("name", "GAPDH")
        groups = cfg.get("groups", ["con", "mod"])
        repeats = int(cfg.get("repeats", 3))
        bit_mode = cfg.get("bit_mode", args.bit_mode)
        t_row, r_row = t_cfg.get("band_row"), r_cfg.get("band_row")
        t_rois, r_rois = _parse_rois(t_cfg.get("rois")), _parse_rois(r_cfg.get("rois"))
        meta["target_cond"] = t_cfg.get("condition", {})
        meta["reference_cond"] = r_cfg.get("condition", {})
        bg_mode = cfg.get("bg_mode", args.bg_mode)
        bg_radius = int(cfg.get("rolling_radius", args.rolling_radius))
        roi_shape = cfg.get("roi_shape", args.roi_shape)
        roi_fit = cfg.get("roi_fit", args.roi_fit)
    else:
        if not args.target or not args.reference:
            ap.error("需要 --target 与 --reference（或使用 --config）")
        def _split(items):
            out = []
            for it in items:
                out += [x.strip() for x in str(it).split(",") if x.strip()]
            return out

        target_img, ref_img = _split(args.target), _split(args.reference)
        t_name, r_name = args.target_name, args.reference_name
        groups = [g.strip() for g in args.groups.split(",") if g.strip()]
        repeats = args.repeats
        bit_mode = args.bit_mode
        t_row = args.target_band_row if args.target_band_row is not None else args.band_row
        r_row = args.ref_band_row if args.ref_band_row is not None else args.band_row
        t_rois = r_rois = None
        meta["target_cond"] = {"mw": args.target_mw, "gel": 0.1, "stack_v": 80,
                               "sep_v": 120, "transfer": "40min"}
        meta["reference_cond"] = {"mw": args.ref_mw, "gel": 0.1, "stack_v": 80,
                                  "sep_v": 120, "transfer": "40min"}
        bg_mode, bg_radius, roi_shape = args.bg_mode, args.rolling_radius, args.roi_shape
        roi_fit = args.roi_fit
        if args.rois:
            raw = Path(args.rois)
            txt = raw.read_text(encoding="utf-8") if raw.exists() else args.rois
            data = json.loads(txt)
            t_rois = _parse_rois(data.get("target"))
            r_rois = _parse_rois(data.get("reference"))

    if meta.get("检测指标") in ("", None):
        meta["检测指标"] = f"{t_name}、{r_name}"

    target = analyse(target_img, groups, repeats, bit_mode=bit_mode, band_row=t_row, rois=t_rois,
                     bg_mode=bg_mode, bg_radius=bg_radius, roi_shape=roi_shape, roi_fit=roi_fit)
    reference = analyse(ref_img, groups, repeats, bit_mode=bit_mode, band_row=r_row, rois=r_rois,
                        bg_mode=bg_mode, bg_radius=bg_radius, roi_shape=roi_shape, roi_fit=roi_fit)
    ratio = ratios(target, reference, groups, repeats)
    stats = summary(ratio, groups, repeats)

    # 控制台摘要
    print(f"\n=== {t_name} ===")
    for b in target.bands:
        print(f"  {b.repeat} {b.group:<4} ROI=({b.roi.x},{b.roi.y},{b.roi.w},{b.roi.h}) "
              f"Area={b.area:.0f} Mean={b.mean:.2f} IntDen={b.intden:.0f} "
              f"Bg={b.bg_mean:.2f} 净={b.net_intden:.0f}")
    print(f"=== {r_name} ===")
    for b in reference.bands:
        print(f"  {b.repeat} {b.group:<4} ROI=({b.roi.x},{b.roi.y},{b.roi.w},{b.roi.h}) "
              f"Area={b.area:.0f} Mean={b.mean:.2f} IntDen={b.intden:.0f} "
              f"Bg={b.bg_mean:.2f} 净={b.net_intden:.0f}")
    print("\n=== 比值 ===")
    for (rep, g), v in sorted(ratio.items()):
        print(f"  {rep} {g:<4} {v:.4f}")
    for g in groups:
        s = stats[g]
        print(f"  {g}: mean={s['mean']:.4f} SD={s['sd']:.4f} n={s['n']} relative={s['relative']:.3f}")

    if args.dry_run:
        return 0

    params = {
        "算法版本": f"wb_imagej {__version__}",
        "位深处理": ("ImageJ 语义：16/32-bit 按显示范围线性映射到 0-255" if bit_mode == "imagej8"
                     else "按位深上限归一"),
        "背景模型": (f"Process > Subtract Background，滚动球半径 {bg_radius}px" if bg_mode == "rolling"
                     else "条带上下同尺寸空白框的中位数"),
        "取样框形状": "矩形" if roi_shape == "rect" else "椭圆",
        "灰度值定义": "净积分密度 = Σ(背景Mean − 像素值) = Area × Mean_bg − IntDen",
        "比值定义": f"{t_name} 净IntDen / {r_name} 净IntDen（同一次重复、同一分组）",
        "目标图": "、".join(Path(p).name for p in target_img),
        "内参图": "、".join(Path(p).name for p in ref_img),
        f"{t_name} 膜区域": str(target.detection.band_rect),
        f"{r_name} 膜区域": str(reference.detection.band_rect),
        f"{t_name} 条带行": target.detection.row_center,
        f"{r_name} 条带行": reference.detection.row_center,
        f"{t_name} 顶帽核": target.detection.debug.get("ksize"),
        f"{r_name} 顶帽核": reference.detection.debug.get("ksize"),
        f"{t_name} 剔除 marker 泳道": target.detection.markers_removed,
        f"{r_name} 剔除 marker 泳道": reference.detection.markers_removed,
    }

    # ---------- 配图 ----------
    figures: dict = {}
    out_dir = Path(args.out).parent
    if not args.no_figure:
        try:
            from .figures import band_panel, bar_chart, chart_placeholder
            figures["panel"] = band_panel(
                target, reference, t_name, r_name, groups,
                repeat=max(1, min(args.panel_repeat, repeats)),
                out_path=out_dir / f"图_条带_{t_name}.png",
                target_mw=(meta.get("target_cond") or {}).get("mw", ""),
                ref_mw=(meta.get("reference_cond") or {}).get("mw", ""))
            if getattr(args, "chart_image", None):
                p = Path(args.chart_image)
                if not p.exists():
                    raise FileNotFoundError(f"找不到柱状图：{p}")
                figures["chart"] = p
            elif getattr(args, "chart_mode", "preview") == "prism":
                figures["chart"] = chart_placeholder(
                    out_dir / f"图_柱状_{t_name}_占位.png", t_name,
                    f"Prism_{t_name}.pzfx")
            else:
                figures["chart"] = bar_chart(ratio, groups, repeats, t_name, r_name,
                                             out_dir / f"图_柱状_{t_name}.png",
                                             show_points=args.chart_points)
        except Exception as exc:                      # 配图失败不影响主表
            print(f"[提示] 配图生成失败（{exc}），表格照常输出")

    # ---------- GraphPad Prism 工程（原始数据，供出图） ----------
    prism_path = None
    if not args.no_prism:
        try:
            from .prism import build_tables, write_pzfx
            tpl = args.prism_template
            if not tpl:
                pkg = Path(__file__).resolve().parent
                for cand in ("样例.pzfx", "prism_style.pzfx", "sample.pzfx",
                             pkg / "prism_style.pzfx"):
                    if Path(cand).exists():
                        tpl = cand
                        break
            tables = build_tables(ratio, groups, repeats, target, reference,
                                  t_name, r_name)
            prism_path = write_pzfx(out_dir / f"Prism_{t_name}.pzfx", tables,
                                    project=f"{t_name}/{r_name}",
                                    date=str(meta.get("报告日期") or ""),
                                    template_source=tpl)
        except Exception as exc:
            print(f"[提示] Prism 工程生成失败（{exc}）")

    out = build_report(args.out, target=target, reference=reference, ratio=ratio,
                       target_name=t_name, reference_name=r_name,
                       groups=groups, repeats=repeats, meta=meta, params=params,
                       stats=stats, extra_sheets=args.detail, figures=figures)
    print(f"\n表格已生成：{out}")
    if figures:
        print("表格内配图：" + "，".join(Path(p).name for p in figures.values()))
    if prism_path:
        print(f"Prism 工程：{prism_path}（打开后 Graphs > Create New Graph 即出图）")

    if not args.no_qc:
        qc_dir = Path(args.qc_dir) if args.qc_dir else Path(out).parent
        made = []
        for res in (target, reference):
            for k, im in enumerate(res.images):
                made.append(draw(res, qc_dir / f"QC_{Path(im.path).stem}.png", image_index=k))
        print("QC 叠加图：")
        for _p in made:
            print('   ', _p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
