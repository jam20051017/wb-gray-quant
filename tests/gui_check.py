"""GUI 全流程自测：模拟点"开始生成"，跑完检查输出。"""
import sys
import time
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wb_imagej.gui import App  # noqa: E402

BASE = Path(r"C:/Users/33797/Documents/WXWork/1688854544892837/Cache/File/2026-11/wb结果(1)/wb结果/原始图片")
OUT = Path(r"D:/code/WB/output/gui_test")

root = tk.Tk()
app = App(root)
app.t_img.set(str(BASE / "ETS1.tiff"))
app.r_img.set(str(BASE / "GAPDH.tiff"))
app.out_dir.set(str(OUT))
app.open_after.set(False)
app.do_prism.set(True)
root.update()

app.start()
t0 = time.time()
while app.busy and time.time() - t0 < 240:
    root.update()
    time.sleep(0.05)
root.update()

print("\n--- log tail ---")
print(app.log.get("1.0", "end")[-800:])
xlsx = OUT / "WB-结果分析_自动生成.xlsx"
print("xlsx exists:", xlsx.exists(), "size", xlsx.stat().st_size if xlsx.exists() else 0)
print("files:", sorted(p.name for p in OUT.iterdir()) if OUT.exists() else None)
root.destroy()
sys.exit(0 if xlsx.exists() else 1)
