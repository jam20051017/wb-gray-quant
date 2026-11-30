"""用 ImageJ 本体复核本工具的测量值（同一批 ROI，比较 Mean / RawIntDen）。

用法：
    python tests/ij_verify.py 图片路径 [ImageJ目录]

ImageJ 目录里应有 ij.jar 与 jre\\bin\\java.exe（便携版 ImageJ 解压后的 ImageJ 文件夹）。
不填时依次找：项目下的 ImageJ\\、%TEMP%\\ij\\ImageJ\\。
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wb_imagej.quant import analyse  # noqa: E402

CANDIDATES = [Path("ImageJ"), Path(os.environ.get("TEMP", ".")) / "ij" / "ImageJ"]
TAB = "\\t"          # ImageJ 宏里的制表符转义


def find_imagej(arg):
    roots = [Path(arg)] if arg else []
    roots += CANDIDATES
    roots.append(Path(__file__).resolve().parents[1] / "ImageJ")
    for r in roots:
        if (r / "ij.jar").exists() and (r / "jre" / "bin" / "java.exe").exists():
            return r
    return None


def measure_with_imagej(ij, image, rois):
    """所有 ROI 一次性 measure，再把 Results 表写进文件（batch 模式下 print 会丢）。"""
    tmp = Path(tempfile.mkdtemp(prefix="ij_verify_"))
    res_txt = tmp / "res.txt"
    lines = [
        'open("%s");' % image.as_posix(),
        'run("8-bit");',
        'run("Set Measurements...", "area mean min integrated decimal=4");',
        'roiManager("reset");',
    ]
    for x, y, w, h in rois:
        lines.append("makeRectangle(%d,%d,%d,%d);" % (x, y, w, h))
        lines.append('roiManager("add");')
    lines += [
        'roiManager("deselect");',
        'roiManager("Multi Measure");',
        "n = nResults;",
        "for (i = 0; i < n; i++) {",
        '  File.append("ROW' + TAB + '" + i + "' + TAB + '" + getResult("Mean", i) + "'
        + TAB + '" + getResult("RawIntDen", i), "%s");' % res_txt.as_posix(),
        "}",
        'run("Quit");',
    ]
    macro = tmp / "m.ijm"
    macro.write_text("\n".join(lines), encoding="utf-8")
    proc = subprocess.run(
        [str(ij / "jre" / "bin" / "java.exe"), "-Xmx512m", "-jar", str(ij / "ij.jar"),
         "--headless", "--console", "-batch", str(macro)],
        capture_output=True, text=True, cwd=str(ij), timeout=180)
    src = res_txt.read_text(encoding="utf-8", errors="replace") if res_txt.exists() else proc.stdout
    rows = []
    for ln in src.splitlines():
        if ln.startswith("ROW"):
            parts = ln.split("\t")
            if len(parts) >= 4:
                try:
                    rows.append((float(parts[2]), float(parts[3])))
                except ValueError:
                    pass
    if not rows:
        print(proc.stdout[-600:] or proc.stderr[-600:])
    return rows


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    image = Path(sys.argv[1])
    ij = find_imagej(sys.argv[2] if len(sys.argv) > 2 else None)
    if not ij:
        print("没找到 ImageJ（需要 ij.jar + jre/bin/java.exe）")
        return 2

    res = analyse(str(image), ["con", "mod"], 3)
    rois = [(b.roi.x, b.roi.y, b.roi.w, b.roi.h) for b in res.bands]
    mine = [(b.mean, b.intden) for b in res.bands]

    theirs = measure_with_imagej(ij, image, rois)
    if len(theirs) != len(mine):
        print("ImageJ 返回 %d 行，本工具 %d 行，无法比较" % (len(theirs), len(mine)))
        return 3

    print("%s  ROI 数 %d" % (image.name, len(mine)))
    print("%2s %11s %11s %7s %13s %16s %8s"
          % ("#", "本工具Mean", "ImageJ", "Δ", "本工具IntDen", "ImageJRawIntDen", "Δ"))
    worst_mean = worst_int = 0.0
    for i, ((m1, d1), (m2, d2)) in enumerate(zip(mine, theirs), 1):
        dm, dd = m1 - m2, d1 - d2
        worst_mean = max(worst_mean, abs(dm))
        worst_int = max(worst_int, abs(dd))
        print("%2d %11.3f %11.3f %+7.3f %13.0f %16.0f %+8.0f"
              % (i, m1, m2, dm, d1, d2, dd))
    print("\n最大偏差：Mean %.4f   IntDen %.1f" % (worst_mean, worst_int))
    print("→ 完全一致" if worst_mean < 0.01 and worst_int < 1 else "→ 有差异，请检查位深 / ROI")
    return 0


if __name__ == "__main__":
    sys.exit(main())
