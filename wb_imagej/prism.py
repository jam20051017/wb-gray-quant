"""生成 GraphPad Prism 工程文件（.pzfx）。

Prism 没有自动化接口，但它的工程文件是公开的 XML（PrismXML v5）。这里按
"数据表（Column / OneWay）→ 打开即成图" 的方式写文件：把每个比值/灰度值放进
一张 Column 表（列=分组，行=重复），用户在 Prism 里点一下 Create New Graph 即可
得到 mean±SD 柱状图。

若手边有现成的 .pzfx（例如厂家的 样例.pzfx），会把其中的 <Template> 二进制块
原样带上，Prism 打开时就能套用同样的默认样式。
"""

from __future__ import annotations

import re
from pathlib import Path

HEAD = """<?xml version="1.0" encoding="UTF-8"?>
<GraphPadPrismFile xmlns="http://graphpad.com/prism/Prism.htm" PrismXMLVersion="5.00">
<Created>
<OriginalVersion CreatedByProgram="GraphPad Prism" CreatedByVersion="9.5.0.730" Login="Administrator" DateTime="{now}"/>
<MostRecentVersion CreatedByProgram="GraphPad Prism" CreatedByVersion="9.5.1.733" Login="wb_imagej" DateTime="{now}"/>
</Created>
<InfoSequence>
<Ref ID="Info0" Selected="1"/>
</InfoSequence>
<Info ID="Info0">
<Title>Project info 1</Title>
<Notes>由 wb_imagej 生成。数据表可直接作图：Graphs → Create New Graph。</Notes>
<Constant><Name>Experiment Date</Name><Value>{date}</Value></Constant>
<Constant><Name>Experiment ID</Name><Value/></Constant>
<Constant><Name>Notebook ID</Name><Value/></Constant>
<Constant><Name>Project</Name><Value>{project}</Value></Constant>
<Constant><Name>Experimenter</Name><Value/></Constant>
<Constant><Name>Protocol</Name><Value/></Constant>
</Info>

"""

TAIL_NO_TEMPLATE = """</GraphPadPrismFile>
"""


def _table_xml(idx: int, title: str, columns: list[tuple[str, list[float]]],
               decimals: int = 2) -> str:
    out = [f'<Table ID="Table{idx}" XFormat="none" TableType="OneWay" '
           f'EVFormat="AsteriskAfterNumber">',
           f"<Title>{_esc(title)}</Title>"]
    for name, vals in columns:
        out.append(f'<YColumn Width="81" Decimals="{decimals}" Subcolumns="1">')
        out.append(f"<Title>{_esc(name)}</Title>")
        out.append("<Subcolumn>")
        for v in vals:
            out.append(f"<d>{_fmt(v, decimals)}</d>")
        out.append("</Subcolumn>")
        out.append("</YColumn>")
    out.append("</Table>")
    return "\n".join(out) + "\n"


def _esc(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _fmt(v: float, decimals: int) -> str:
    """固定小数位（默认两位），不剥掉末尾的 0。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "0." + "0" * decimals
    if f != f:                      # NaN
        return ""
    return f"{f:.{decimals}f}"


def _extract_template(sample: str | Path | None) -> str:
    if not sample:
        return ""
    try:
        text = Path(sample).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""
    m = re.search(r"<Template[\s\S]*?</Template>", text)
    return "\n\n<!--分析、 图形和布局为压缩的二进制文件。不要编辑此文件的一部分。-->\n\n" + m.group(0) + "\n" if m else ""


def write_pzfx(out_path: str | Path,
               tables: list[dict],
               project: str = "WB",
               date: str = "",
               template_source: str | Path | None = None) -> Path:
    """tables: [{"title": str, "columns": [(名称, [值...]), ...]}, ...]"""
    from datetime import datetime

    now = datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")
    now = now[:-2] + ":" + now[-2:] if now[-5] in "+-" else now
    date = date or datetime.now().strftime("%Y-%m-%d")

    parts = [HEAD.format(now=now, date=date, project=_esc(project))]
    parts.append("<TableSequence>\n")
    for i in range(len(tables)):
        parts.append(f'<Ref ID="Table{i}"{" Selected=\"1\"" if i == 0 else ""}/>\n')
    parts.append("</TableSequence>\n")

    for i, t in enumerate(tables):
        parts.append(_table_xml(i, t["title"], t["columns"]))
        parts.append("\n")

    parts.append(_extract_template(template_source).lstrip("\n"))
    if not parts[-1].strip():
        parts.append(TAIL_NO_TEMPLATE)
    else:
        parts.append("</GraphPadPrismFile>\n")

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(parts), encoding="utf-8")
    return out


def build_tables(ratio: dict, groups: list[str], repeats: int,
                 target: "ImageResult", reference: "ImageResult",
                 target_name: str, reference_name: str) -> list[dict]:
    """每个目标蛋白一张表（比值），表名 = 目标蛋白/内参。

    条带灰度值不再单独建表：那属于原始测量数据，Excel 里已经有明细页，
    放进 Prism 只会让工程多出一张用不上的表。
    """
    ratio_cols = [(g, [float(ratio[(rep, g)]) for rep in range(1, repeats + 1)])
                  for g in groups]
    return [{"title": f"{target_name}/{reference_name}", "columns": ratio_cols}]
