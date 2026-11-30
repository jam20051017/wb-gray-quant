"""窗口截图 + 布局溢出检查。"""
import ctypes
import sys
import time
import tkinter as tk
from pathlib import Path

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import ImageGrab  # noqa: E402

from wb_imagej.gui import App  # noqa: E402

root = tk.Tk()
app = App(root)
root.update()
root.lift()
root.attributes("-topmost", True)
time.sleep(1.0)
root.update()

print("win", root.winfo_width(), root.winfo_height(),
      "req", root.winfo_reqwidth(), root.winfo_reqheight())

# 溢出检查：最外层 Frame 里每个子控件的右边界
frame = root.winfo_children()[0]
fw, fh = frame.winfo_width(), frame.winfo_height()
for child in frame.winfo_children():
    right = child.winfo_x() + child.winfo_width()
    bottom = child.winfo_y() + child.winfo_height()
    flag = "  <== 超出" if right > fw + 1 or bottom > fh + 1 else ""
    print(f"  {child.winfo_class():12s} x={child.winfo_x():4d} w={child.winfo_width():4d} "
          f"right={right:4d} bottom={bottom:4d}{flag}")

x, y = root.winfo_rootx(), root.winfo_rooty()
w, h = root.winfo_width(), root.winfo_height()
img = ImageGrab.grab(bbox=(x - 10, y - 34, x + w + 10, y + h + 10))
out = Path(r"D:/code/WB/output/gui_shot.png")
img.save(out)
print("saved", out, img.size)
root.destroy()
