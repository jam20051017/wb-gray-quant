"""命令行入口。

用法示例
--------
# 最简：一张目标蛋白图 + 一张内参图
python -m wb_imagej --target ETS1.tiff --reference GAPDH.tiff -o out/WB-结果分析.xlsx

# 多个目标蛋白（NAME=图片，可重复；一个蛋白分在多张膜上用逗号分隔）
python -m wb_imagej --target ETS1=ETS1.tiff --target ZDHHC7=ZDHHC7.tiff \\
    --reference GAPDH.tiff --target-mw ETS1=50kDa --target-mw ZDHHC7=28kDa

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
from .imagej import Rect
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
        "targets": [
            {
                "name": "ETS1",
                "image": "ETS1.tiff",
                "band_row": None,
                "rois": {},
                "condition": {"mw": "50kDa", "gel": 0.1, "stack_v": 80,
                              "sep_v": 120, "transfer": "40min"},
            }
        ],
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
                    help="目标蛋白原图。可写 NAME=图片 以指定多个目标蛋白；"
                         "一个蛋白分在多张膜上用逗号分隔，可重复给")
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
                    help="手工取样框 JSON：{\"target\":{\"0\":{...}}, \"reference\":{...}}；"
                         "多目标时用 target0/target1…；给全了就不再自动识别")
    ap.add_argument("--lanes", default=None,
                    help="每张图的泳道数 JSON：{\"target\":[10,5], \"reference\":[15]}；"
                         "不给则每张图各自自动识别（各图条数可以不同）")
    ap.add_argument("--roi-fit", default="global", choices=["global", "band"],
                    help="global=所有条带同尺寸框（默认，可比性最好）；band=每条带按自身大小")
    ap.add_argument("--no-figure", action="store_true", help="不生成条带展示图与柱状图")
    ap.add_argument("--panel-repeat", type=int, default=1, help="条带展示图用第几次重复（默认 1）")
    ap.add_argument("--chart-points", action="store_true", help="柱状图上叠加每次重复的散点")
    ap.add_argument("--chart-image", default=None,
                    help="用外部（如 Prism 导出）的柱状图替换表格里的图")
    ap.add_argument("--chart-mode", default="preview", choices=["preview", "prism"],
                    help="preview=先用同款预览图占位；prism=只留占位框")
    ap.add_argument("--no-prism", action="store_true", help="不生成 GraphPad Prism 工程文件")
    ap.add_argument("--prism-template", default=None,
                    help="用作样式的 .pzfx（会带出其 <Template> 块）")
    ap.add_argument("--target-mw", action="append", default=[],
                    help="目标蛋白分子量：单个目标可写 50kDa；多目标写 NAME=50kDa")
    ap.add_argument("--ref-mw", default="", help="内参蛋白分子量，如 36kDa")
    ap.add_argument("-o", "--out", default="output/WB-结果分析.xlsx")
    ap.add_argument("--qc-dir", default=None, help="QC 叠加图输出目录（默认与 -o 同目录）")
    ap.add_argument("--no-qc", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="只打印检测结果，不出表格")
    ap.add_argument("--detail", action="store_true",
                    help="额外输出 ImageJ测量明细 / 分组汇总 / 测量参数 三个附页")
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
    bg_mode, bg_radius, roi_shape, roi_fit = (args.bg_mode, args.rolling_radius,
                                              args.roi_shape, args.roi_fit)

    def _abs(base: Path, v: str) -> str:
        return str(v) if Path(v).is_absolute() else str((base / v).resolve())

    def _as_list(v) -> list:
        if v is None:
            return []
        return [v] if isinstance(v, str) else list(v)

    if args.config:
        cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
        base = Path(args.config).resolve().parent
        meta = dict(cfg.get("report") or {})
        groups = cfg.get("groups", ["con", "mod"])
        repeats = int(cfg.get("repeats", 3))
        bit_mode = cfg.get("bit_mode", args.bit_mode)
        bg_mode = cfg.get("bg_mode", bg_mode)
        bg_radius = int(cfg.get("rolling_radius", bg_radius))
        roi_shape = cfg.get("roi_shape", roi_shape)
        roi_fit = cfg.get("roi_fit", roi_fit)

        r_cfg = cfg.get("reference", {})
        ref = dict(name=r_cfg.get("name", "GAPDH"),
                   images=[_abs(base, v) for v in _as_list(r_cfg.get("images", r_cfg.get("image")))],
                   band_row=r_cfg.get("band_row"),
                   rois=_parse_rois(r_cfg.get("rois")),
                   lanes=r_cfg.get("lanes"),
                   mw=(r_cfg.get("condition") or {}).get("mw", ""),
                   cond=r_cfg.get("condition", {}))

        t_cfgs = cfg.get("targets") or [cfg.get("target") or {}]
        targets = []
        for t_cfg in t_cfgs:
            targets.append(dict(
                name=t_cfg.get("name", "Target"),
                images=[_abs(base, v) for v in _as_list(t_cfg.get("images", t_cfg.get("image")))],
                band_row=t_cfg.get("band_row"),
                rois=_parse_rois(t_cfg.get("rois")),
                lanes=t_cfg.get("lanes"),
                mw=(t_cfg.get("condition") or {}).get("mw", ""),
                cond=t_cfg.get("condition", {})))
    else:
        if not args.target or not args.reference:
            ap.error("需要 --target 与 --reference（或使用 --config）")

        def _split(items):
            out = []
            for it in items:
                out += [x.strip() for x in str(it).split(",") if x.strip()]
            return out

        # --target 可写成 "ETS1=a.tif"（多目标）或 "a.tif"（单目标）
        mws = {}
        for spec in _as_list(args.target_mw):
            if "=" in str(spec):
                nm, mv = str(spec).split("=", 1)
                mws[nm.strip()] = mv.strip()
        specs = _as_list(args.target)
        single = not any("=" in str(s) for s in specs)
        targets = []
        for spec in specs:
            if "=" in str(spec):
                nm, paths = str(spec).split("=", 1)
                nm = nm.strip()
                imgs = _split([paths])
            else:
                nm, imgs = args.target_name, _split([spec])
            t_row = args.target_band_row if args.target_band_row is not None else args.band_row
            targets.append(dict(name=nm, images=imgs, band_row=t_row, rois=None,
                                lanes=None,
                                mw=mws.get(nm, (args.target_mw[0] if single and args.target_mw else "")),
                                cond={}))
        ref = dict(name=args.reference_name, images=_split(args.reference),
                   band_row=(args.ref_band_row if args.ref_band_row is not None else args.band_row),
                   rois=None, lanes=None, mw=args.ref_mw, cond={})
        groups = [g.strip() for g in args.groups.split(",") if g.strip()]
        repeats = args.repeats
        bit_mode = args.bit_mode
        if args.rois:
            raw = Path(args.rois)
            txt = raw.read_text(encoding="utf-8") if raw.exists() else args.rois
            data = json.loads(txt)
            if data.get("reference"):
                ref["rois"] = _parse_rois(data.get("reference"))
            if data.get("target"):
                targets[0]["rois"] = _parse_rois(data.get("target"))
            for i in range(len(targets)):
                if data.get(f"target{i}"):
                    targets[i]["rois"] = _parse_rois(data.get(f"target{i}"))

        if args.lanes:
            lraw = Path(args.lanes)
            ltxt = lraw.read_text(encoding="utf-8") if lraw.exists() else args.lanes
            ldata = json.loads(ltxt)

            def _ints(v):
                return [int(x) for x in v] if isinstance(v, (list, tuple)) else None

            if ldata.get("reference"):
                ref["lanes"] = _ints(ldata["reference"])
            if ldata.get("target"):
                targets[0]["lanes"] = _ints(ldata["target"])
            for i in range(len(targets)):
                if ldata.get(f"target{i}"):
                    targets[i]["lanes"] = _ints(ldata[f"target{i}"])

    # 条件（分子量等）：没给就用默认
    for t in targets:
        cond = dict(t.get("cond") or {})
        cond.setdefault("mw", t.get("mw", ""))
        cond.setdefault("gel", 0.1)
        cond.setdefault("stack_v", 80)
        cond.setdefault("sep_v", 120)
        cond.setdefault("transfer", "40min")
        t["cond"] = cond
    ref_cond = dict(ref.get("cond") or {})
    ref_cond.setdefault("mw", ref.get("mw", ""))
    ref_cond.setdefault("gel", 0.1)
    ref_cond.setdefault("stack_v", 80)
    ref_cond.setdefault("sep_v", 120)
    ref_cond.setdefault("transfer", "40min")
    ref["cond"] = ref_cond

    if not meta.get("检测指标"):
        meta["检测指标"] = "、".join([t["name"] for t in targets] + [ref["name"]])
    meta["reference_cond"] = ref["cond"]

    # 同一侧上传了重复的图片（同一个文件选了两次/复制了一份）= 必然量出重复数值
    def _same_image_check(name, images):
        import hashlib
        seen = {}
        for p in images:
            try:
                h = hashlib.md5(Path(p).read_bytes()).hexdigest()
            except OSError:
                continue
            if h in seen:
                print(f"[警告] {name}：{Path(p).name} 与 {Path(seen[h]).name} 是同一张图，"
                      f"同一位置的条带会被量两遍，数值必然完全相同。请去掉重复的那张。")
            else:
                seen[h] = p

    _same_image_check(ref["name"], ref["images"])
    for t in targets:
        _same_image_check(t["name"], t["images"])

    # ---------- 逐目标蛋白分析 ----------
    common = dict(bit_mode=bit_mode, bg_mode=bg_mode, bg_radius=bg_radius,
                  roi_shape=roi_shape, roi_fit=roi_fit)
    reference = analyse(ref["images"], groups, repeats, band_row=ref["band_row"],
                        rois=ref["rois"], lane_counts=ref.get("lanes"), **common)
    results = []
    for t in targets:
        res = analyse(t["images"], groups, repeats, band_row=t["band_row"],
                      rois=t["rois"], lane_counts=t.get("lanes"), **common)
        rt = ratios(res, reference, groups, repeats)
        results.append(dict(name=t["name"], result=res, ratio=rt,
                            stats=summary(rt, groups, repeats),
                            cond=t["cond"], images=t["images"]))

    # 同一组内灰度值完全相同 = 取样框很可能落在同一个位置（或都是空泳道）
    def _dup_check(name, bands):
        for g in groups:
            vals = [b.gray for b in bands if b.group == g]
            if len(vals) > 1 and len(set(vals)) == 1:
                print(f"[提示] {name} 的 {g} 组 {len(vals)} 个灰度值完全相同（{vals[0]}），"
                      f"可能是取样框落在了同一位置或都是空泳道，请核对框。")

    _dup_check(ref["name"], reference.bands)
    for item in results:
        _dup_check(item["name"], item["result"].bands)

    # 两个框坐标完全一样 = 同一个位置被量了两次（框重叠/重复补位），数值必然相同
    def _dup_roi_check(name, bands):
        seen = {}
        for b in bands:
            key = (b.image_index, b.roi.x, b.roi.y, b.roi.w, b.roi.h)
            seen.setdefault(key, []).append(b)
        for key, group in seen.items():
            if len(group) > 1:
                where = "、".join(f"第 {b.lane + 1} 条({b.group}/{b.repeat})" for b in group)
                print(f"[警告] {name}：{where} 的取样框完全重合，灰度值会一模一样；"
                      f"请在网页第 2 步把重复的框拖开或删掉后重跑。")

    _dup_roi_check(ref["name"], reference.bands)
    for item in results:
        _dup_roi_check(item["name"], item["result"].bands)

    # 两条带的净灰度连小数位都完全相同 = 量的是同一块像素（图重复/框重合/裁切重叠）
    def _dup_value_check(name, res):
        seen = {}
        for b in res.bands:
            seen.setdefault(round(b.net_intden, 6), []).append(b)
        for _v, group in seen.items():
            if len(group) < 2:
                continue
            where = "、".join(
                f"第 {b.lane + 1} 条({b.group}/{b.repeat}，第 {b.image_index + 1} 张图"
                f"，框 {b.roi.x},{b.roi.y},{b.roi.w},{b.roi.h})"
                for b in group)
            same_img = len({b.image_index for b in group}) == 1
            same_roi = len({(b.roi.x, b.roi.y, b.roi.w, b.roi.h) for b in group}) == 1
            if same_img and same_roi:
                why = "同一个位置被框了两次（框叠在一起）"
            elif same_img:
                why = "同一张图上两个不同的框量到了同一块条带"
            else:
                why = "不同图片在对应位置的像素完全相同（两张图是同一份内容，或有重叠）"
            print(f"[警告] {name}：{where} 的净灰度完全相同——{why}。")

    _dup_value_check(ref["name"], reference)
    for item in results:
        _dup_value_check(item["name"], item["result"])

    # 一条带上几乎没有信号 = 空泳道，测出来的是背景，数值会彼此很像
    def _empty_check(name, res):
        for k, im in enumerate(res.images):
            bs = [b for b in res.bands if b.image_index == k]
            if len(bs) < 2:
                continue
            mx = max(b.gray for b in bs)
            weak = [b for b in bs if mx and b.gray < mx * 0.05]
            if len(weak) >= 2:
                lanes = "、".join(str(b.lane + 1) for b in weak)
                print(f"[警告] {name} 第 {k + 1} 张图：第 {lanes} 条几乎没有信号"
                      f"（空泳道，或框没压住条带），这些位置测到的是背景、数值会彼此相近。"
                      f"请拖一下框，或把这张图的条数改对。")

    _empty_check(ref["name"], reference)
    for item in results:
        _empty_check(item["name"], item["result"])

    # 控制台摘要
    for item in results:
        print(f"\n=== {item['name']} ===")
        for b in item["result"].bands:
            print(f"  {b.repeat} {b.group:<4} ROI=({b.roi.x},{b.roi.y},{b.roi.w},{b.roi.h}) "
                  f"Area={b.area:.0f} Mean={b.mean:.2f} IntDen={b.intden:.0f} "
                  f"Bg={b.bg_mean:.2f} 净={b.net_intden:.0f}")
    print(f"=== {ref['name']} ===")
    for b in reference.bands:
        print(f"  {b.repeat} {b.group:<4} ROI=({b.roi.x},{b.roi.y},{b.roi.w},{b.roi.h}) "
              f"Area={b.area:.0f} Mean={b.mean:.2f} IntDen={b.intden:.0f} "
              f"Bg={b.bg_mean:.2f} 净={b.net_intden:.0f}")
    for item in results:
        print(f"\n=== {item['name']}/{ref['name']} 比值 ===")
        for (rep, g), v in sorted(item["ratio"].items()):
            print(f"  {rep} {g:<4} {v:.4f}")
        for g in groups:
            s = item["stats"][g]
            print(f"  {g}: mean={s['mean']:.4f} SD={s['sd']:.4f} n={s['n']} "
                  f"relative={s['relative']:.3f}")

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
        "目标蛋白": "、".join(t["name"] for t in targets),
        "内参图": "、".join(Path(p).name for p in ref["images"]),
    }
    for item in results:
        nm = item["name"]
        params[f"{nm} 目标图"] = "、".join(Path(p).name for p in item["images"])
        params[f"{nm} 膜区域"] = str(item["result"].detection.band_rect)
        params[f"{nm} 条带行"] = item["result"].detection.row_center
        params[f"{nm} 剔除 marker 泳道"] = item["result"].detection.markers_removed
    params[f"{ref['name']} 膜区域"] = str(reference.detection.band_rect)
    params[f"{ref['name']} 条带行"] = reference.detection.row_center
    params[f"{ref['name']} 剔除 marker 泳道"] = reference.detection.markers_removed

    # ---------- 配图（每个目标蛋白一套） ----------
    figures: dict = {}
    out_dir = Path(args.out).parent
    if not args.no_figure:
        try:
            from .figures import band_panel_all, bar_chart, chart_placeholder, _mw_text
            rep_n = max(1, min(args.panel_repeat, repeats))
            rows = [(item["name"], item["result"], _mw_text(item["cond"].get("mw", "")))
                    for item in results]
            rows.append((ref["name"], reference, _mw_text(ref["cond"].get("mw", ""))))
            figures["panel"] = band_panel_all(
                rows, groups, rep_n, out_dir / "图_条带.png")

            charts = []
            for item in results:
                nm = item["name"]
                if getattr(args, "chart_image", None):
                    p = Path(args.chart_image)
                    if not p.exists():
                        raise FileNotFoundError(f"找不到柱状图：{p}")
                    charts.append(p)
                elif getattr(args, "chart_mode", "preview") == "prism":
                    charts.append(chart_placeholder(
                        out_dir / f"图_柱状_{nm}_占位.png", nm, "Prism_结果.pzfx"))
                else:
                    charts.append(bar_chart(
                        item["ratio"], groups, repeats, nm, ref["name"],
                        out_dir / f"图_柱状_{nm}.png", show_points=args.chart_points))
            figures["charts"] = charts
        except Exception as exc:                      # 配图失败不影响主表
            print(f"[提示] 配图生成失败（{exc}），表格照常输出")

    # ---------- GraphPad Prism 工程（原始数据，供出图） ----------
    prism_paths: list = []
    if not args.no_prism:
        try:
            from .prism import build_tables, write_pzfx
            # 默认**不带**模板：模板里的图形会引用它自己的数据表（如样例里的 P21），
            # 打开时 Prism 会把这些表一起恢复出来。只写数据表最干净。
            tpl = args.prism_template
            tables: list = []
            for item in results:
                tables += build_tables(item["ratio"], groups, repeats, item["result"],
                                       reference, item["name"], ref["name"])
            prism_paths.append(write_pzfx(
                out_dir / "Prism_结果.pzfx", tables,
                project="、".join(t["name"] for t in results) + "/" + ref["name"],
                date=str(meta.get("报告日期") or ""), template_source=tpl))
        except Exception as exc:
            print(f"[提示] Prism 工程生成失败（{exc}）")

    out = build_report(args.out, targets=results, reference=reference,
                       reference_name=ref["name"], groups=groups, repeats=repeats,
                       meta=meta, params=params, extra_sheets=args.detail,
                       figures=figures)
    print(f"\n表格已生成：{out}")
    if figures:
        if isinstance(figures, dict):
            paths = [figures.get("panel")] + list(figures.get("charts") or [])
        else:
            paths = [v for fig in figures for v in fig.values()]
        names = [Path(v).name for v in paths if v]
        if names:
            print("表格内配图：" + "，".join(dict.fromkeys(names)))
    if prism_paths:
        print("Prism 工程：" + "，".join(str(p) for p in prism_paths))

    if not args.no_qc:
        qc_dir = Path(args.qc_dir) if args.qc_dir else Path(out).parent
        made, used = [], set()

        def qc(name, res, im, k):
            stem = f"QC_{Path(im.path).stem}.png"
            if stem in used:                     # 同一张图被两个蛋白共用时别互相覆盖
                stem = f"QC_{name}_{Path(im.path).stem}.png"
            used.add(stem)
            return draw(res, qc_dir / stem, image_index=k)

        for item in results:
            res = item["result"]
            for k, im in enumerate(res.images):
                made.append(qc(item["name"], res, im, k))
        for k, im in enumerate(reference.images):
            made.append(qc(ref["name"], reference, im, k))
        print("QC 叠加图：")
        for _p in made:
            print("   ", _p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
