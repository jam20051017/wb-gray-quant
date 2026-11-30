"""构建「免安装」运行时：把官方 embeddable Python + 依赖一起塞进包里的 runtime\。

产物：运行时目录（默认 %TEMP%\wb_build\runtime\），由 tools/package.py --portable 收进压缩包。

用法：python tools/build_portable.py
"""
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

PY_VER = "3.12.8"
EMBED_URL = f"https://www.python.org/ftp/python/{PY_VER}/python-{PY_VER}-embed-amd64.zip"
GETPIP_URL = "https://bootstrap.pypa.io/get-pip.py"
ROOT = Path(__file__).resolve().parents[1]
BUILD = Path(os.environ.get("TEMP", ".")) / "wb_build"
RUNTIME = BUILD / "runtime"


def dl(url: str, dst: Path) -> Path:
    if dst.exists() and dst.stat().st_size > 1024:
        print(f"  缓存命中 {dst.name}")
        return dst
    print(f"  下载 {url}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as r, open(dst, "wb") as f:
        shutil.copyfileobj(r, f)
    print(f"    -> {dst.stat().st_size/1048576:.1f} MB")
    return dst


def main() -> int:
    BUILD.mkdir(parents=True, exist_ok=True)
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    RUNTIME.mkdir()

    z = dl(EMBED_URL, BUILD / f"python-{PY_VER}-embed-amd64.zip")
    with zipfile.ZipFile(z) as zf:
        zf.extractall(RUNTIME)
    print(f"  解压完成，文件数 {len(list(RUNTIME.iterdir()))}")

    # 打开 site-packages，并把 Lib\site-packages 加进搜索路径
    pth = next(RUNTIME.glob("python*._pth"))
    txt = pth.read_text(encoding="utf-8")
    lines = [ln for ln in txt.splitlines() if ln.strip() and ln.strip() != "import site"]
    lines.append("Lib\\site-packages")
    lines.append("..")            # 让 -m wb_imagej 找到上层目录的程序
    lines.append("import site")
    pth.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"  已修改 {pth.name}")

    # 引导 pip
    getpip = dl(GETPIP_URL, BUILD / "get-pip.py")
    py = RUNTIME / "python.exe"
    subprocess.run([str(py), str(getpip), "--no-warn-script-location"], check=True,
                   cwd=str(BUILD))

    # 装依赖（cp312 的 wheel，装进 runtime）
    subprocess.run([str(py), "-m", "pip", "install", "--no-warn-script-location",
                    "-r", str(ROOT / "requirements.txt")], check=True, cwd=str(BUILD))

    # 精简：去掉安装器/测试/缓存（不影响运行，省 ~85 MB）
    for name in ("pip", "setuptools", "pkg_resources", "_distutils_hack"):
        for d in RUNTIME.glob(f"Lib/site-packages/{name}*"):
            shutil.rmtree(d, ignore_errors=True) if d.is_dir() else d.unlink()
    for d in list(RUNTIME.rglob("tests")):
        if "site-packages" in str(d) and d.is_dir():
            shutil.rmtree(d, ignore_errors=True)
    for d in list(RUNTIME.rglob("__pycache__")):
        shutil.rmtree(d, ignore_errors=True)
    for f in list(RUNTIME.rglob("*.pyc")):
        f.unlink()
    shutil.rmtree(RUNTIME / "Scripts", ignore_errors=True)
    for f in RUNTIME.glob("LICENSE.txt"):
        pass

    # 自检
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    out = subprocess.run([str(py), "-c",
                          "import numpy, scipy, PIL, openpyxl;"
                          "print('numpy', numpy.__version__, '| scipy', scipy.__version__,"
                          "'| PIL', PIL.__version__, '| openpyxl', openpyxl.__version__)"],
                         capture_output=True, text=True, env=env)
    print("  自检:", out.stdout.strip() or out.stderr.strip())

    # 自检会重新生成 __pycache__（里面带本机绝对路径），最后再清一次
    for d in list(RUNTIME.rglob("__pycache__")):
        shutil.rmtree(d, ignore_errors=True)
    for f in list(RUNTIME.rglob("*.pyc")):
        f.unlink()

    size = sum(p.stat().st_size for p in RUNTIME.rglob("*") if p.is_file())
    print(f"运行时目录 {RUNTIME}  共 {size/1048576:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
