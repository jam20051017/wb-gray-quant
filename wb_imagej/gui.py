"""图形界面：双击 run.bat 后直接开窗，选两张图 → 出表格。

界面只是把 cli.main 的参数攒成 argv 再调用，逻辑与命令行完全一致。
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import traceback
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

ROOT = Path(__file__).resolve().parents[1]


class _Writer:
    """把 print 输出塞进队列，由主线程定时取出写进日志框。"""

    def __init__(self, q: "queue.Queue"):
        self.q = q

    def write(self, text: str):
        if text:
            self.q.put(("log", text))

    def flush(self):
        pass


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.busy = False
        self.queue: "queue.Queue" = queue.Queue()

        root.title("WB 灰度定量（ImageJ 算法）")
        root.resizable(True, True)

        f = ttk.Frame(root, padding=12)
        f.pack(fill="both", expand=True)

        # ---------------- 1. 图片 ----------------
        lf1 = ttk.LabelFrame(f, text=" 1. 原始图片 ", padding=(10, 8))
        lf1.pack(fill="x", pady=(0, 8))
        lf1.columnconfigure(1, weight=1)
        self.t_img = tk.StringVar()
        self.r_img = tk.StringVar()
        self._file_row(lf1, 0, "目标蛋白图", self.t_img)
        self._file_row(lf1, 1, "内参蛋白图", self.r_img)

        # ---------------- 2. 参数 ----------------
        lf2 = ttk.LabelFrame(f, text=" 2. 参数 ", padding=(10, 8))
        lf2.pack(fill="x", pady=(0, 8))
        self.t_name = tk.StringVar(value="ETS1")
        self.r_name = tk.StringVar(value="GAPDH")
        self.t_mw = tk.StringVar(value="50kDa")
        self.r_mw = tk.StringVar(value="36kDa")
        self.groups = tk.StringVar(value="con,mod")
        self.repeats = tk.IntVar(value=3)
        self.out_dir = tk.StringVar(value=str(ROOT / "output"))

        def cell(r, c, label, widget):
            ttk.Label(lf2, text=label).grid(row=r, column=c, sticky="e", padx=(0, 6), pady=4)
            widget.grid(row=r, column=c + 1, sticky="w", pady=4)

        cell(0, 0, "目标蛋白", ttk.Entry(lf2, textvariable=self.t_name, width=14))
        cell(0, 2, "分子量", ttk.Entry(lf2, textvariable=self.t_mw, width=10))
        cell(1, 0, "内参蛋白", ttk.Entry(lf2, textvariable=self.r_name, width=14))
        cell(1, 2, "内参分子量", ttk.Entry(lf2, textvariable=self.r_mw, width=10))
        cell(2, 0, "分组", ttk.Entry(lf2, textvariable=self.groups, width=14))
        cell(2, 2, "重复次数", ttk.Spinbox(lf2, from_=1, to=10, textvariable=self.repeats, width=6))

        ttk.Label(lf2, text="输出目录").grid(row=3, column=0, sticky="e", padx=(0, 6), pady=4)
        ttk.Entry(lf2, textvariable=self.out_dir, width=34).grid(
            row=3, column=1, columnspan=2, sticky="we", pady=4)
        ttk.Button(lf2, text="浏览…", width=8, command=self.pick_out).grid(
            row=3, column=3, sticky="w", padx=(6, 0))
        lf2.columnconfigure(1, weight=1)
        lf2.columnconfigure(3, weight=0)

        # ---------------- 3. 输出 ----------------
        lf3 = ttk.LabelFrame(f, text=" 3. 输出内容 ", padding=(10, 8))
        lf3.pack(fill="x", pady=(0, 8))
        self.do_panel = tk.BooleanVar(value=True)
        self.do_chart = tk.BooleanVar(value=True)
        self.do_prism = tk.BooleanVar(value=True)
        self.do_detail = tk.BooleanVar(value=False)
        self.open_after = tk.BooleanVar(value=True)
        items = [
            ("条带展示图（表格左）", self.do_panel),
            ("柱状图（表格右）", self.do_chart),
            ("Prism 工程 .pzfx", self.do_prism),
            ("明细附页", self.do_detail),
            ("完成后打开目录", self.open_after),
        ]
        for i, (text, var) in enumerate(items):
            ttk.Checkbutton(lf3, text=text, variable=var).grid(
                row=i // 3, column=i % 3, sticky="w", padx=(0, 18), pady=2)

        # ---------------- 按钮 ----------------
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 8))
        self.btn = ttk.Button(bar, text="开始生成", command=self.start, width=14)
        self.btn.pack(side="left")
        ttk.Button(bar, text="打开输出目录", command=self.open_out, width=14).pack(
            side="left", padx=8)
        ttk.Button(bar, text="清空日志", command=self.clear_log, width=10).pack(side="left")

        # ---------------- 日志 ----------------
        ttk.Label(f, text="运行日志").pack(anchor="w")
        self.log = ScrolledText(f, height=9, width=1, state="disabled",
                                font=("Consolas", 9), wrap="word")
        self.log.pack(fill="both", expand=True, pady=(2, 0))

        self.root.after(120, self._poll)
        self._fit()

    # ------------------------------------------------------------------ #
    def _fit(self):
        """按内容自适应大小，并居中。"""
        self.root.update_idletasks()
        w = max(720, self.root.winfo_reqwidth() + 8)
        h = max(600, self.root.winfo_reqheight() + 8)
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        w, h = min(w, sw - 80), min(h, sh - 120)
        x = (sw - w) // 2
        y = max(20, (sh - h) // 2 - 40)
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.minsize(680, 560)

    def _file_row(self, parent, row, label, var):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="e", padx=(0, 6), pady=4)
        ttk.Entry(parent, textvariable=var, width=40).grid(row=row, column=1, sticky="we", pady=4)
        ttk.Button(parent, text="浏览…", width=8,
                   command=lambda: self.pick_file(var)).grid(row=row, column=2, padx=(6, 0))

    def pick_file(self, var: tk.StringVar):
        path = filedialog.askopenfilename(
            title="选择图片",
            filetypes=[("图像", "*.tif *.tiff *.png *.jpg *.jpeg *.bmp"), ("全部", "*.*")])
        if path:
            var.set(path)

    def pick_out(self):
        path = filedialog.askdirectory(title="选择输出目录")
        if path:
            self.out_dir.set(path)

    def clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def open_out(self):
        d = Path(self.out_dir.get())
        d.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(d)          # noqa: S606  (Windows)
        except Exception:
            subprocess.Popen(["explorer", str(d)])

    # ------------------------------------------------------------------ #
    def start(self):
        if self.busy:
            return
        t, r = self.t_img.get().strip(), self.r_img.get().strip()
        if not t or not r:
            messagebox.showwarning("缺少图片", "请先选择目标蛋白图和内参蛋白图。")
            return
        if not Path(t).exists() or not Path(r).exists():
            messagebox.showerror("文件不存在", "图片路径不对，请重新选择。")
            return

        out_dir = Path(self.out_dir.get().strip() or (ROOT / "output"))
        out_dir.mkdir(parents=True, exist_ok=True)
        xlsx = out_dir / "WB-结果分析_自动生成.xlsx"

        argv = [
            "--target", t, "--reference", r,
            "--target-name", self.t_name.get().strip() or "Target",
            "--reference-name", self.r_name.get().strip() or "Reference",
            "--target-mw", self.t_mw.get().strip(),
            "--ref-mw", self.r_mw.get().strip(),
            "--groups", self.groups.get().strip() or "con,mod",
            "--repeats", str(self.repeats.get()),
            "-o", str(xlsx),
        ]
        if not (self.do_panel.get() or self.do_chart.get()):
            argv.append("--no-figure")
        if not self.do_prism.get():
            argv.append("--no-prism")
        if self.do_detail.get():
            argv.append("--detail")

        self.busy = True
        self.btn.configure(state="disabled", text="正在计算…")
        self.clear_log()
        threading.Thread(target=self._run, args=(argv, out_dir), daemon=True).start()

    def _run(self, argv, out_dir):
        from . import cli

        old = sys.stdout
        sys.stdout = _Writer(self.queue)
        code = 1
        try:
            code = cli.main(argv)
        except Exception:
            traceback.print_exc()
        finally:
            sys.stdout = old
            self.queue.put(("done", code, out_dir))

    def _poll(self):
        """主线程里消费队列：写日志 / 收尾。"""
        try:
            while True:
                item = self.queue.get_nowait()
                if item[0] == "log":
                    self._append_log(item[1])
                elif item[0] == "done":
                    self._done(item[1], item[2])
        except queue.Empty:
            pass
        try:
            self.root.after(120, self._poll)
        except Exception:
            pass

    def _done(self, code: int, out_dir: Path):
        self.busy = False
        self.btn.configure(state="normal", text="开始生成")
        if code == 0:
            self._append_log("\n✔ 完成。\n")
            if self.open_after.get():
                try:
                    os.startfile(out_dir)      # noqa: S606
                except Exception:
                    pass
        else:
            self._append_log("\n✘ 出错了，详见上面的提示。\n")
            messagebox.showerror("运行失败", "计算过程出错，请看日志窗口的提示。")

    def _append_log(self, text: str):
        self.log.configure(state="normal")
        self.log.insert("end", text)
        self.log.see("end")
        self.log.configure(state="disabled")


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    root = tk.Tk()
    try:
        # Windows 高 DPI：让系统缩放生效（不强制改 tk scaling，否则控件与字号会错位）
        if sys.platform == "win32":
            from ctypes import windll
            windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    app = App(root)
    if "--selftest" in argv or os.environ.get("WB_GUI_SELFTEST"):
        root.update()
        root.destroy()
        print("gui selftest ok")
        return 0
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
