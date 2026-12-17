# -*- coding: utf-8 -*-
"""Excel 导出。

- build_workbook：与用户示例《抗体信息表》版式一致（默认导出）
- build_detail_workbook：多工作表详细版（汇总/候选/说明/日志），备用
"""

from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .config import FIELD_KEYS, FIELD_LABELS, MISSING, OUTPUT_DIR, SITE_MAP, SITE_SHORT, SITES

TITLE_FILL = PatternFill("solid", fgColor="1F4E79")
HEAD_FILL = PatternFill("solid", fgColor="DCE6F1")
ZEBRA_FILL = PatternFill("solid", fgColor="F5F8FC")
MISS_FONT = Font(name="微软雅黑", size=10, italic=True, color="9A9A9A")
BODY_FONT = Font(name="微软雅黑", size=10)
HEAD_FONT = Font(name="微软雅黑", size=10, bold=True, color="1F3864")
LINK_FONT = Font(name="微软雅黑", size=9, color="0563C1", underline="single")

_thin = Side(style="thin", color="BFBFBF")
BORDER = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)

SUMMARY_HEAD = ["序号", "靶标", "生产商", "一抗名称", "货号",
                FIELD_LABELS["host"], FIELD_LABELS["reactivity"], FIELD_LABELS["applications"],
                FIELD_LABELS["mw"], FIELD_LABELS["dilution"], "来源链接", "检索状态", "备注"]
SUMMARY_WIDTH = [6, 14, 22, 42, 16, 14, 22, 30, 22, 34, 46, 11, 30]


def _style_header(ws, row, ncol):
    for c in range(1, ncol + 1):
        cell = ws.cell(row=row, column=c)
        cell.font = HEAD_FONT
        cell.fill = HEAD_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    ws.row_dimensions[row].height = 28


def _title(ws, row, ncol, text, sub=None):
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncol)
    cell = ws.cell(row=row, column=1, value=text)
    cell.font = Font(name="微软雅黑", size=14, bold=True, color="FFFFFF")
    cell.fill = TITLE_FILL
    cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[row].height = 32
    if sub:
        ws.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=ncol)
        c2 = ws.cell(row=row + 1, column=1, value=sub)
        c2.font = Font(name="微软雅黑", size=9, color="595959")
        c2.alignment = Alignment(horizontal="left", vertical="center", indent=1, wrap_text=True)
        ws.row_dimensions[row + 1].height = 30


def _note(r):
    parts = []
    if r.get("message"):
        parts.append(r["message"])
    used = r.get("query_used")
    if used and used != r["target"]:
        parts.append(f"实际查询词：{used}")
    return "；".join(parts) or None


def build_detail_workbook(records, logs, targets, out_path=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "检索汇总"

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    sub = (f"检索时间：{now}　|　检索靶标：{'、'.join(targets)}　|　检索站点："
           f"{'、'.join(s['label'] for s in SITES)}\n"
           "说明：表中每一项均来自对应官网产品页的实际检索结果，来源链接可逐条核对；"
           f"官网未列出的信息统一标注为“{MISSING}”，未做任何推断或补全。")
    _title(ws, 1, len(SUMMARY_HEAD), "抗体信息检索结果（官网实检）", sub)

    head_row = 3
    for i, h in enumerate(SUMMARY_HEAD, start=1):
        ws.cell(row=head_row, column=i, value=h)
    _style_header(ws, head_row, len(SUMMARY_HEAD))

    order = {s["key"]: i for i, s in enumerate(SITES)}
    records = sorted(records, key=lambda r: (targets.index(r["target"]) if r["target"] in targets else 99,
                                             order.get(r["site"], 99)))
    row = head_row + 1
    zebra = False
    last_target = None
    for idx, r in enumerate(records, start=1):
        if r["target"] != last_target:
            zebra = not zebra
            last_target = r["target"]
        vals = [idx, r["target"], r["site_label"], r.get("name"), r.get("catalog"),
                r.get("host"), r.get("reactivity"), r.get("applications"),
                r.get("mw"), r.get("dilution"), r.get("url"), r.get("status"), _note(r)]
        for c, v in enumerate(vals, start=1):
            if c == 13:                      # 备注允许为空
                cell = ws.cell(row=row, column=c, value=v or "")
            else:
                cell = ws.cell(row=row, column=c, value=v if v not in (None, "") else MISSING)
            cell.border = BORDER
            cell.font = MISS_FONT if cell.value == MISSING else BODY_FONT
            cell.alignment = Alignment(vertical="top", wrap_text=True,
                                       horizontal="center" if c in (1, 12) else "left")
            if zebra:
                cell.fill = ZEBRA_FILL
        link = ws.cell(row=row, column=11)
        if r.get("url"):
            link.hyperlink = r["url"]
            link.font = LINK_FONT
        ws.row_dimensions[row].height = 30
        row += 1

    for i, w in enumerate(SUMMARY_WIDTH, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(row=head_row + 1, column=4)
    ws.auto_filter.ref = f"A{head_row}:{get_column_letter(len(SUMMARY_HEAD))}{row - 1}"
    ws.sheet_view.zoomScale = 100

    # ---------- 候选清单 ----------
    ws2 = wb.create_sheet("候选抗体清单")
    _title(ws2, 1, 7, "候选抗体清单（同一靶标在各站点的全部命中，供人工复核选择）",
           "按相关性排序，第 1 条即汇总表中采用的抗体；磷酸化、偶联物、试剂盒等已在检索阶段排除。")
    head2 = ["靶标", "生产商", "候选抗体名称", "货号", "是否磷酸化", "引用数", "来源链接"]
    for i, h in enumerate(head2, start=1):
        ws2.cell(row=3, column=i, value=h)
    _style_header(ws2, 3, len(head2))
    r2 = 4
    for rec in records:
        alts = rec.get("alternatives") or []
        if not alts:
            continue
        for a in alts:
            vals = [rec["target"], rec["site_label"], a["name"], a["catalog"],
                    "是" if a.get("phospho") else "否", a.get("citation") or 0, a["url"]]
            for c, v in enumerate(vals, start=1):
                cell = ws2.cell(row=r2, column=c, value=v)
                cell.border = BORDER
                cell.font = BODY_FONT
                cell.alignment = Alignment(vertical="top", wrap_text=True,
                                           horizontal="center" if c in (5, 6) else "left")
            lk = ws2.cell(row=r2, column=7)
            lk.hyperlink = a["url"]
            lk.font = LINK_FONT
            r2 += 1
    for i, w in enumerate([14, 22, 46, 16, 12, 10, 46], start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w
    ws2.freeze_panes = "A4"
    ws2.auto_filter.ref = f"A3:G{r2 - 1}"

    # ---------- 字段与来源说明 ----------
    ws3 = wb.create_sheet("字段与来源说明")
    _title(ws3, 1, 3, "字段定义、取值位置与采集方式",
           "所有字段均按“页面实际展示内容”原样记录，仅做单位/大小写等书写规范，不改写含义。")
    for i, h in enumerate(["字段", "含义", "在各官网页面的取值位置"], start=1):
        ws3.cell(row=3, column=i, value=h)
    _style_header(ws3, 3, 3)

    field_rows = [
        ("一抗名称", "厂商给出的产品名称（含克隆号等信息）", "产品详情页标题 / 产品名"),
        ("货号", "厂商目录编号（Catalog No.）", "产品详情页“货号 / Cat No.”"),
        ("一抗来源种属", "宿主种属（抗体由何种动物产生）", "“宿主/亚型”“Source/Isotype”“抗体来源”"),
        ("种属反应性", "已验证/标注可反应的物种", "“种属反应性”“Reactivity”“反应种属”“交叉反应”"),
        ("应用", "官网标注可用的实验应用", "“应用”“Applications”“Product Usage Information”"),
        ("分子量", "目标条带分子量", "“观测/计算分子量”“MW (kDa)”“理论/实测分子量”“Predicted band size”"),
        ("稀释比例", "各应用的推荐稀释比", "“推荐稀释比”“建议稀释比”“稀释范围”"),
    ]
    r3 = 4
    for f, mean, where in field_rows:
        for c, v in enumerate([f, mean, where], start=1):
            cell = ws3.cell(row=r3, column=c, value=v)
            cell.border = BORDER
            cell.font = BODY_FONT
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        r3 += 1

    r3 += 1
    ws3.cell(row=r3, column=1, value="站点采集方式").font = Font(name="微软雅黑", size=11, bold=True, color="1F3864")
    r3 += 1
    for i, h in enumerate(["站点", "检索入口", "采集方式"], start=1):
        ws3.cell(row=r3, column=i, value=h)
    _style_header(ws3, r3, 3)
    r3 += 1
    engine_desc = {"http": "直读官网检索接口 / 结果页（HTTP）", "browser": "无头浏览器渲染后读取（页面由前端动态生成）"}
    entry = {
        "ptg": "站内关键词检索",
        "aff": "站内关键词检索",
        "bioss": "站内关键词检索",
        "cst": "站内关键词检索",
        "thermo": "站内关键词检索",
        "abcam": "站内关键词检索",
    }
    for s in SITES:
        vals = [s["label"], f"{s['home']}　（{entry[s['key']]}）", engine_desc[s["engine"]]]
        for c, v in enumerate(vals, start=1):
            cell = ws3.cell(row=r3, column=c, value=v)
            cell.border = BORDER
            cell.font = BODY_FONT
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        r3 += 1

    r3 += 1
    notes = [
        "使用与核对说明：",
        "1. 本表不含任何推测、补全或跨站拼接的数据；每个单元格内容都能在“来源链接”页面上找到对应文字。",
        "2. 标注“未检索到”表示该官网当次检索未展示该项信息（或该站无对应字段），不代表该抗体不具备该性能。",
        "3. 同一靶标在不同厂商的宿主、反应性、稀释比差异较大，请按实验种属与实验类型（WB/IHC/IF/IP）选择。",
        "4. 数据随官网更新而变化，正式订货或撰写论文前请以来源链接页面当日信息为准。",
        "5. 检索得到的页面原文已保存在工具目录的“证据快照”文件夹，可逐条溯源。",
    ]
    for n in notes:
        ws3.merge_cells(start_row=r3, start_column=1, end_row=r3, end_column=3)
        cell = ws3.cell(row=r3, column=1, value=n)
        cell.font = Font(name="微软雅黑", size=10, bold=(n.endswith("：")), color="404040")
        cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
        ws3.row_dimensions[r3].height = 26 if len(n) < 40 else 40
        r3 += 1

    for i, w in enumerate([22, 52, 62], start=1):
        ws3.column_dimensions[get_column_letter(i)].width = w

    # ---------- 检索日志 ----------
    ws4 = wb.create_sheet("检索日志")
    _title(ws4, 1, 8, "检索日志（逐站点留痕）",
           "记录每次检索实际使用的关键词、命中数量、耗时与异常说明，便于定位“未检索到”的原因。")
    head4 = ["靶标", "站点", "实际查询词", "状态", "候选数", "耗时(秒)", "说明", "证据快照"]
    for i, h in enumerate(head4, start=1):
        ws4.cell(row=3, column=i, value=h)
    _style_header(ws4, 3, len(head4))
    r4 = 4
    for lg in logs:
        vals = [lg["靶标"], lg["站点"], lg["查询词"], lg["状态"], lg["候选数"], lg["耗时(秒)"],
                lg["说明"], lg["证据快照"]]
        for c, v in enumerate(vals, start=1):
            cell = ws4.cell(row=r4, column=c, value=v)
            cell.border = BORDER
            cell.font = BODY_FONT
            cell.alignment = Alignment(vertical="top", wrap_text=True,
                                       horizontal="center" if c in (4, 5, 6) else "left")
        r4 += 1
    for i, w in enumerate([14, 22, 16, 12, 10, 10, 40, 40], start=1):
        ws4.column_dimensions[get_column_letter(i)].width = w
    ws4.freeze_panes = "A4"

    for sheet in (ws, ws2, ws3, ws4):
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.print_options.horizontalCentered = True

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if not out_path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        out_path = OUTPUT_DIR / f"抗体信息检索结果_{stamp}.xlsx"
    wb.save(out_path)
    return str(out_path)
