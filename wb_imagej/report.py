"""生成与"WB-结果分析.xlsx"版式一致的报告工作簿。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .quant import ImageResult

FONT = "宋体"
THIN = Side(style="thin", color="FF000000")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
FILL_LABEL = PatternFill("solid", fgColor="FFBCF1FE")
FILL_DATA = PatternFill("solid", fgColor="FFFFFF00")
RED = "FFFF0000"

COL_W = {"A": 20.38, "B": 13.37, "C": 13.14, "D": 13.91,
         "E": 13.26, "F": 12.06, "G": 14.03, "H": 8.05}


def _style(cell, *, size=11, bold=False, color=None, fill=None,
           align="center", valign="center", border=True, wrap=False, fmt=None):
    cell.font = Font(name=FONT, size=size, bold=bold, color=color)
    cell.alignment = Alignment(horizontal=align, vertical=valign, wrap_text=wrap)
    if fill is not None:
        cell.fill = fill
    if border:
        cell.border = BORDER
    if fmt:
        cell.number_format = fmt
    return cell


def _merge(ws, rng, value, **kw):
    if ":" in rng and rng.split(":")[0] != rng.split(":")[1]:
        ws.merge_cells(rng)
    first = rng.split(":")[0]
    cell = _style(ws[first], **kw)
    cell.value = value
    # 合并区域的其余单元格也要套上边框
    if kw.get("border", True):
        for row in ws[rng]:
            for c in row:
                c.border = BORDER
    return cell


def build_report(out_path: str | Path, *,
                 target: ImageResult,
                 reference: ImageResult,
                 ratio: dict,
                 target_name: str,
                 reference_name: str,
                 groups: list[str],
                 repeats: int,
                 meta: dict | None = None,
                 params: dict | None = None,
                 stats: dict | None = None,
                 extra_sheets: bool = False,
                 figures: dict | None = None) -> Path:
    meta = meta or {}
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.sheet_view.showGridLines = False
    for k, v in COL_W.items():
        ws.column_dimensions[k].width = v
    ws.row_dimensions[1].height = 28.2
    for r in (6, 7, 11, 12):
        ws.row_dimensions[r].height = 25.8
    for r in (8, 13):
        ws.row_dimensions[r].height = 19.0
    ws.row_dimensions[37].height = 43.2

    ncol = 2 * repeats                      # con/mod × repeats
    last_col = get_column_letter(1 + ncol)  # 1=A 标签列

    # ---------- 抬头 ----------
    _merge(ws, "A1:H1", "WB检测报告", size=22, bold=True, color=RED)

    # r2
    _merge(ws, "A2:A2", "*客户姓名", bold=True, fill=FILL_LABEL)
    _merge(ws, "B2:C2", meta.get("客户姓名", ""), fill=FILL_DATA)
    _merge(ws, "D2:D2", "标本来源", bold=True, fill=FILL_LABEL)
    _merge(ws, "E2:E2", meta.get("标本来源", ""), fill=FILL_DATA)
    _merge(ws, "F2:F2", "标本类型", bold=True, fill=FILL_LABEL)
    _merge(ws, "G2:H2", meta.get("标本类型", ""), fill=FILL_DATA)

    # r3
    _merge(ws, "A3:A3", "*标本数量", bold=True, fill=FILL_LABEL)
    _merge(ws, "B3:C3", meta.get("标本数量", ""), fill=FILL_DATA)
    _merge(ws, "D3:D3", "*指标数量", bold=True, fill=FILL_LABEL)
    _merge(ws, "E3:E3", meta.get("指标数量", 1), fill=FILL_DATA)
    _merge(ws, "F3:F3", "报告日期", bold=True, fill=FILL_LABEL)
    _merge(ws, "G3:H3", meta.get("报告日期") or date.today().strftime("%Y-%m-%d"), fill=FILL_DATA)

    # r4 检测指标
    _merge(ws, "A4:A4", "*检测指标", bold=True, fill=FILL_LABEL)
    _merge(ws, "B4:H4", meta.get("检测指标", f"{target_name}、{reference_name}"), fill=FILL_DATA)

    # r5 说明
    _merge(ws, "A5:H5",
           "*标本灰度值（以ImageJ软件取值。灰度值取值误差较大，以下数据仅供参考！）",
           size=11, bold=False, color=RED, align="left", fill=None)

    # ---------- 区块标题 ----------
    def block_title(row, rng, text):
        ws.merge_cells(rng)
        c = ws[rng.split(":")[0]]
        c.value = text
        _style(c, size=20, bold=True, fill=FILL_DATA, border=False)

    block_title(6, "A6:H6", "条带灰度值")

    ngroups = len(groups)

    def header_rows(r_title, r_lane):
        # 重复标题行：每个重复占 ngroups 列
        for rep in range(1, repeats + 1):
            c1 = 2 + (rep - 1) * ngroups
            c2 = c1 + ngroups - 1
            rng = f"{get_column_letter(c1)}{r_title}:{get_column_letter(c2)}{r_title}"
            if c2 > c1:
                ws.merge_cells(rng)
            cell = ws[f"{get_column_letter(c1)}{r_title}"]
            cell.value = f"第{'一二三四五六七八九十'[rep - 1]}次重复"
            _style(cell, size=10, bold=True, fill=FILL_DATA, fmt="@")
            for row in ws[rng]:
                for cc in row:
                    cc.border = BORDER
                    cc.fill = FILL_DATA
        # 泳道标题行
        _style(ws[f"A{r_lane}"], bold=True, fill=FILL_DATA)
        ws[f"A{r_lane}"] = "检测指标/样品编号"
        for i, g in enumerate(groups * repeats):
            c = ws.cell(row=r_lane, column=2 + i)
            c.value = g
            _style(c, size=10, bold=True, fill=FILL_DATA, fmt="@")

    header_rows(7, 8)

    # ---------- 灰度值 ----------
    def gray_row(row, name, result: ImageResult):
        _style(ws.cell(row=row, column=1), bold=True, fill=FILL_DATA).value = name
        by = {(b.repeat, b.group): b for b in result.bands}
        for i, g in enumerate(groups * repeats):
            rep = i // len(groups) + 1
            c = ws.cell(row=row, column=2 + i)
            c.value = by[(rep, g)].gray
            _style(c, fill=FILL_DATA, fmt="General")

    gray_row(9, target_name, target)
    gray_row(10, reference_name, reference)

    # ---------- 比值 ----------
    block_title(11, "A11:E11", "目的条带和内参条带比值")
    header_rows(12, 13)
    _style(ws.cell(row=14, column=1), bold=True, fill=FILL_DATA)
    ws.cell(row=14, column=1).value = f"{target_name}/{reference_name}"
    for i in range(ncol):
        col = get_column_letter(2 + i)
        c = ws.cell(row=14, column=2 + i)
        c.value = f"={col}9/{col}10"
        _style(c, fill=FILL_DATA, fmt="0.000_")

    # ---------- 上样量 ----------
    block_title(31, "A31:F31", "上样量")
    _style(ws["A32"], bold=True, fill=FILL_DATA).value = "样品编号"
    _style(ws["A33"], bold=True, fill=FILL_DATA).value = "体积（uL)"
    for i, g in enumerate(groups):
        _style(ws.cell(row=32, column=2 + i), bold=True, fill=FILL_DATA, fmt="@").value = g
        _style(ws.cell(row=33, column=2 + i), fill=FILL_DATA).value = meta.get("上样体积", 10)

    # ---------- 电泳及转膜条件 ----------
    block_title(36, "A36:F36", "电泳及转膜条件")
    heads = ["一抗名称", "分子量（kDa）", "分离胶浓度", "浓缩胶\n电泳电压（V）",
             "分离胶\n电泳电压（V）", "转膜时间\n（恒流400mA）"]
    for i, h in enumerate(heads):
        _style(ws.cell(row=37, column=1 + i), fill=FILL_DATA, wrap=True, fmt="@").value = h

    def cond_row(row, name, info: dict):
        _style(ws.cell(row=row, column=1), bold=False).value = name
        vals = [info.get("mw", ""), info.get("gel", 0.1), info.get("stack_v", 80),
                info.get("sep_v", 120), info.get("transfer", "40min")]
        for i, v in enumerate(vals):
            _style(ws.cell(row=row, column=2 + i), bold=False).value = v

    cond_row(38, target_name, (meta.get("target_cond") or {}))
    cond_row(39, reference_name, (meta.get("reference_cond") or {}))

    # ---------- 配图：条带展示图（左）+ 柱状图（右），位置与厂家模板一致 ----------
    if figures:
        from openpyxl.drawing.image import Image as XLImage

        def _place(path, anchor, width_px):
            if not path or not Path(path).exists():
                return
            im = XLImage(str(path))
            w0, h0 = im.width, im.height
            im.width = width_px
            im.height = int(h0 * width_px / max(w0, 1))
            ws.add_image(im, anchor)

        _place(figures.get("panel"), "A20", 300)
        _place(figures.get("chart"), "D16", 250)

    # ---------- 附加明细页（默认不生成，--detail 才输出） ----------
    if extra_sheets:
        # ---------- 明细页 ----------
        detail = wb.create_sheet("ImageJ测量明细")
        cols = ["图片", "指标", "泳道", "分组", "重复", "Selection X", "Selection Y",
                "Width", "Height", "Area", "Mean", "Min", "Max",
                "IntDen", "RawIntDen", "背景Mean", "净IntDen(灰度值)", "比值"]
        detail.append(cols)
        for c in detail[1]:
            c.font = Font(name=FONT, bold=True)
            c.fill = FILL_LABEL
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for label, res, name in ((Path(target.image.path).name, target, target_name),
                                 (Path(reference.image.path).name, reference, reference_name)):
            for b in res.bands:
                detail.append([
                    label, name, b.lane + 1, b.group, b.repeat,
                    b.roi.x, b.roi.y, b.roi.w, b.roi.h,
                    b.area, round(b.mean, 3), b.min, b.max,
                    round(b.intden, 1), int(b.intden),
                    round(b.bg_mean, 3), round(b.net_intden, 1),
                    round(ratio.get((b.repeat, b.group), float("nan")), 6) if name == target_name else None,
                ])
        widths = [16, 9, 6, 6, 6, 10, 10, 7, 7, 8, 9, 6, 6, 12, 12, 10, 15, 9]
        for i, w in enumerate(widths, start=1):
            detail.column_dimensions[get_column_letter(i)].width = w
        detail.freeze_panes = "A2"

        # ---------- 分组汇总页 ----------
        if stats:
            sm = wb.create_sheet("分组汇总")
            heads = ["分组", "n", "平均比值", "SD", "SEM", "相对表达量"]
            sm.append(heads)
            for c in sm[1]:
                c.font = Font(name=FONT, bold=True)
                c.fill = FILL_LABEL
                c.alignment = Alignment(horizontal="center", vertical="center")
            for g in groups:
                st = stats[g]
                sm.append([g, st["n"], round(st["mean"], 4), round(st["sd"], 4),
                           round(st["sem"], 4), round(st["relative"], 3)])
            for row in sm.iter_rows(min_row=2, max_row=sm.max_row, max_col=len(heads)):
                for c in row:
                    c.font = Font(name=FONT)
                    c.alignment = Alignment(horizontal="center", vertical="center")
                    if isinstance(c.value, float):
                        c.number_format = "0.0000"
            for i, w in enumerate([12, 6, 12, 12, 12, 12], start=1):
                sm.column_dimensions[get_column_letter(i)].width = w
            sm.cell(row=len(heads) + 3, column=1,
                    value=f"相对表达量 = 各组平均比值 / {groups[0]} 组平均比值").font = Font(name=FONT, size=9, italic=True)

        # ---------- 参数页 ----------
        par = wb.create_sheet("测量参数")
        par.append(["项目", "值"])
        for c in par[1]:
            c.font = Font(name=FONT, bold=True)
            c.fill = FILL_LABEL
        for k, v in (params or {}).items():
            par.append([k, str(v)])
        par.column_dimensions["A"].width = 34
        par.column_dimensions["B"].width = 70


    try:
        wb.calculation.fullCalcOnLoad = True
    except Exception:
        pass

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return out_path
