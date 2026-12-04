"""打包发布版。

用法：
  python tools/package.py                # 轻量版（~100 KB，首次运行自动装 Python）
  python tools/package.py --portable     # 免安装版（内含 Python 运行时，约 60 MB）
"""
import os
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wb_imagej import __version__ as VERSION  # noqa: E402

NAME = "WB灰度定量工具"
TOP_FILES = ["使用说明.txt", "README.md", "run.bat", "run_gui.bat",
             "install_python.ps1", "requirements.txt"]
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".venv", "*.pyo")
RUNTIME_SRC = Path(os.environ.get("TEMP", ".")) / "wb_build" / "runtime"


def main() -> int:
    portable = "--portable" in sys.argv
    if portable and not (RUNTIME_SRC / "python.exe").exists():
        print(f"找不到运行时：{RUNTIME_SRC}\n请先运行 python tools/build_portable.py")
        return 1

    suffix = "_免安装版" if portable else ""
    tmp = Path(os.environ["TEMP"]) / "wb_pkg"
    if tmp.exists():
        shutil.rmtree(tmp)
    pkg = tmp / NAME
    pkg.mkdir(parents=True)

    for f in TOP_FILES:
        src = ROOT / f
        if src.exists():
            shutil.copy2(src, pkg / f)

    shutil.copytree(ROOT / "wb_imagej", pkg / "wb_imagej", ignore=IGNORE)
    (pkg / "tests").mkdir()
    for t in ("selfcheck.py", "ij_verify.py", "bench_detect.py",
              "multi_image_check.py"):
        src_t = ROOT / "tests" / t
        if src_t.exists():
            shutil.copy2(src_t, pkg / "tests" / t)

    if portable:
        print("复制运行时（160 MB 左右，稍等）...")
        shutil.copytree(RUNTIME_SRC, pkg / "runtime")

    zip_path = ROOT / f"{NAME}{suffix}_v{VERSION}.zip"
    if zip_path.exists():
        zip_path.unlink()
    level = 6 if portable else 9
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=level) as z:
        for p in sorted(pkg.rglob("*")):
            if p.is_file():
                z.write(p, Path(NAME) / p.relative_to(pkg))

    print(f"打包完成：{zip_path.name}  {zip_path.stat().st_size/1048576:.1f} MB"
          if portable else
          f"打包完成：{zip_path.name}  {zip_path.stat().st_size/1024:.1f} KB")
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
