"""本地网页版：双击 run.bat → 浏览器打开操作页面。

只监听 127.0.0.1，不对外网开放。前端把两张图用 base64 传上来，
后端落成临时文件后调用同一套 cli 流程，生成的 xlsx/图/pzfx 通过 /files/ 下载。
"""

from __future__ import annotations

import base64
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__

ROOT = Path(__file__).resolve().parents[1]
WEBUI = Path(__file__).resolve().parent / "webui"

STATE = {"out_dir": ROOT / "output"}


def _safe_name(name: str) -> str:
    keep = "".join(c for c in Path(name).name if c.isalnum() or c in "._- （）()")
    return keep or "image"


class Handler(BaseHTTPRequestHandler):
    server_version = f"wb_imagej/{__version__}"

    # ---------------- 基础 ----------------
    def log_message(self, fmt, *args):          # 安静一点
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _html(self, text: str, code=200):
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---------------- GET ----------------
    def _send_raw(self, code, body: bytes, ctype: str, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _antibody(self, method: str, path: str, parsed):
        """第二板块：抗体检索（wb_imagej/antibody）。"""
        from .antibody import server as ab
        sub = path[len("/ab"):] or "/"
        if method == "GET":
            code, body, ctype, extra = ab.api_get(sub, parse_qs(parsed.query))
            return self._send_raw(code, body, ctype, extra)
        try:
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b"{}"
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            payload = {}
        code, obj = ab.api_post(sub, payload)
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        return self._send_raw(code, body, "application/json; charset=utf-8")

    def do_GET(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if path == "/ab":
            self.send_response(302)
            self.send_header("Location", "/ab/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path.startswith("/ab/"):
            return self._antibody("GET", path, parsed)
        if path in ("/", "/index.html"):
            f = WEBUI / "index.html"
            if not f.exists():
                return self._html("<h3>缺少 webui/index.html</h3>", 500)
            return self._html(f.read_text(encoding="utf-8"))
        if path.startswith("/files/"):
            name = path[len("/files/"):]
            return self._send_file(name, inline=False)
        if path == "/api/info":
            return self._json({"ok": True, "out_dir": str(STATE["out_dir"]),
                               "version": __version__})
        self._json({"ok": False, "error": "not found"}, 404)

    def _send_file(self, name: str, inline: bool = False):
        out = Path(STATE["out_dir"])
        target = (out / Path(name).name).resolve()
        try:
            target.relative_to(out.resolve())
        except ValueError:
            return self._json({"ok": False, "error": "bad path"}, 403)
        if not target.exists():
            return self._json({"ok": False, "error": "文件不存在"}, 404)
        data = target.read_bytes()
        ctype = {
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ".png": "image/png", ".pzfx": "application/xml", ".zip": "application/zip",
        }.get(target.suffix.lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        disp = "inline" if inline else "attachment"
        self.send_header("Content-Disposition",
                         f'{disp}; filename="{target.name.encode("utf-8").decode("latin-1")}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---------------- POST ----------------
    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/ab/"):
            return self._antibody("POST", path, parsed)
        try:
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b"{}"
            payload = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            return self._json({"ok": False, "error": f"请求解析失败：{exc}"}, 400)

        if path == "/api/run":
            return self._run(payload)
        if path == "/api/detect":
            return self._detect(payload)
        if path == "/api/open":
            out = Path(payload.get("out_dir") or STATE["out_dir"])
            try:
                out.mkdir(parents=True, exist_ok=True)
                os.startfile(out)            # noqa: S606 (Windows)
            except Exception:
                return self._json({"ok": False, "error": "打开目录失败"})
            return self._json({"ok": True})
        self._json({"ok": False, "error": "not found"}, 404)

    # ---------------- 条带识别（给前端画可拖动取样框） ----------------
    def _detect(self, payload: dict):
        import numpy as _np
        from PIL import Image as _Image

        from .detect import detect_bands
        from .imagej import read_image

        item = payload.get("image") or {}
        if not item.get("b64"):
            return self._json({"ok": False, "error": "没有图片"}, 400)
        tmpdir = Path(tempfile.mkdtemp(prefix="wbdet_"))
        try:
            name = _safe_name(item.get("name") or "image.tif")
            if not Path(name).suffix:
                name += ".tif"
            p = tmpdir / name
            p.write_bytes(base64.b64decode(item["b64"]))

            img = read_image(str(p))
            expected = payload.get("expected")
            expected = int(expected) if expected else None
            row = payload.get("band_row")
            row = int(row) if row else None
            # 不按"期望条数"裁剪：先让图像自己说有几条，数量对不上时前端会提示用户改设置
            det = detect_bands(img, expected_lanes=None, band_row=row)

            m = det.band_rect
            pad_x = int(m.w * 0.05)
            pad_y = int(m.h * 0.09)
            x0 = max(0, m.x - pad_x)
            y0 = max(0, m.y - pad_y)
            x1 = min(img.width, m.x2 + pad_x)
            y1 = min(img.height, m.y2 + pad_y)
            crop = img.data[y0:y1, x0:x1].astype(_np.float64)
            lo, hi = _np.percentile(crop, [0.5, 99.5])
            if hi > lo:
                crop = _np.clip((crop - lo) * 255.0 / (hi - lo), 0, 255)
            im = _Image.fromarray(crop.astype(_np.uint8)).convert("RGB")
            scale = min(1.0, 1150.0 / max(im.size))
            if scale < 1.0:
                im = im.resize((max(1, int(im.width * scale)),
                                max(1, int(im.height * scale))), _Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, "PNG", optimize=True)
            png = base64.b64encode(buf.getvalue()).decode()

            return self._json({
                "ok": True,
                "png": png,
                "origin": [x0, y0],
                "scale": scale,
                "img_w": img.width, "img_h": img.height,
                "crop_w": x1 - x0, "crop_h": y1 - y0,
                "rois": [[b.box.x, b.box.y, b.box.w, b.box.h] for b in det.lanes],
                "snr": [round(float(b.contrast), 1) for b in det.lanes],
                "lanes": len(det.lanes),
                "expected": expected,
                "row": det.row_center,
                "band_h": round(float(det.band_height), 1),
                "markers": det.markers_removed,
                "tilt": det.debug.get("row_tilt_deg"),
            })
        except Exception as exc:
            return self._json({"ok": False, "error": f"{exc}",
                               "log": traceback.format_exc()})
        finally:
            try:
                for f in tmpdir.iterdir():
                    f.unlink()
                tmpdir.rmdir()
            except Exception:
                pass

    def _run(self, payload: dict):
        from . import cli

        # 新格式：targets=[{name, mw, images:[{name,b64}]}, ...]
        # 旧格式：target=[{name,b64}, ...] + params.target_name / target_mw
        def _norm_side(raw, fallback_name):
            if isinstance(raw, dict) and "images" in raw:
                imgs = raw.get("images") or []
                return {"name": raw.get("name") or fallback_name,
                        "mw": raw.get("mw") or raw.get("target_mw") or "",
                        "images": [x for x in imgs if x.get("b64")]}
            imgs = raw if isinstance(raw, list) else [raw or {}]
            imgs = [x for x in imgs if x.get("b64")]
            return {"name": fallback_name, "mw": "", "images": imgs}

        params = payload.get("params") or {}
        if payload.get("targets"):
            t_sides = [_norm_side(x, f"Target{i + 1}")
                       for i, x in enumerate(payload["targets"])]
        else:
            t_sides = [_norm_side(payload.get("target"),
                                  (params.get("target_name") or "Target").strip())]
        r_side = _norm_side(payload.get("reference"),
                            (params.get("reference_name") or "Reference").strip())

        t_sides = [t for t in t_sides if t["images"]]
        if not t_sides or not r_side["images"]:
            return self._json({"ok": False, "error": "请先选择目标蛋白图和内参蛋白图"}, 400)

        params = payload.get("params") or {}
        out_dir = Path(params.get("out_dir") or STATE["out_dir"]).expanduser()
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            return self._json({"ok": False, "error": f"输出目录不可写：{exc}"}, 400)

        tmpdir = Path(tempfile.mkdtemp(prefix="wb_"))
        try:
            def save(item, fallback):
                name = _safe_name(item.get("name") or fallback)
                if not Path(name).suffix:
                    name += ".tif"
                p = tmpdir / name
                p.write_bytes(base64.b64decode(item["b64"]))
                return p

            rp = [save(x, f"reference{i}.tif") for i, x in enumerate(r_side["images"])]

            argv = [
                "--reference", ",".join(str(p) for p in rp),
                "--reference-name", r_side["name"],
                "--ref-mw", r_side.get("mw") or (params.get("ref_mw") or ""),
                "--groups", (params.get("groups") or "con,mod").strip(),
                "--repeats", str(params.get("repeats") or 3),
                "-o", str(out_dir / "WB-结果分析_自动生成.xlsx"),
            ]
            for i, side in enumerate(t_sides):
                paths = [save(x, f"target{i}_{j}.tif") for j, x in enumerate(side["images"])]
                argv += ["--target", f"{side['name']}=" + ",".join(str(p) for p in paths)]
                if side.get("mw"):
                    argv += ["--target-mw", f"{side['name']}={side['mw']}"]
                elif params.get("target_mw") and len(t_sides) == 1:
                    argv += ["--target-mw", str(params["target_mw"]).strip()]
            if params.get("detail"):
                argv.append("--detail")
            if params.get("no_prism"):
                argv.append("--no-prism")

            rois = params.get("rois") or {}
            if rois.get("target") or rois.get("reference") or rois:
                rj = tmpdir / "rois.json"
                rj.write_text(json.dumps(rois, ensure_ascii=False), encoding="utf-8")
                argv += ["--rois", str(rj)]

            lanes = params.get("lanes") or {}
            if lanes:
                lj = tmpdir / "lanes.json"
                lj.write_text(json.dumps(lanes, ensure_ascii=False), encoding="utf-8")
                argv += ["--lanes", str(lj)]

            t0 = time.time()
            buf = io.StringIO()
            code = 1
            with redirect_stdout(buf):
                try:
                    code = cli.main(argv)
                except Exception:
                    buf.write(traceback.format_exc())
            log = buf.getvalue()

            if code != 0:
                return self._json({"ok": False, "log": log, "error": "计算失败，详见日志"})

            STATE["out_dir"] = out_dir
            files = sorted(
                ({"name": p.name, "size": p.stat().st_size}
                 for p in out_dir.iterdir()
                 if p.is_file() and p.stat().st_mtime >= t0 - 2),
                key=lambda x: (x["name"] != "WB-结果分析_自动生成.xlsx", x["name"]))
            return self._json({"ok": True, "log": log, "files": files,
                               "out_dir": str(out_dir)})
        except Exception as exc:
            return self._json({"ok": False, "error": str(exc),
                               "log": traceback.format_exc()})
        finally:
            try:
                for p in tmpdir.iterdir():
                    p.unlink()
                tmpdir.rmdir()
            except Exception:
                pass


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    port = _free_port()
    if "--port" in argv:
        try:
            port = int(argv[argv.index("--port") + 1])
        except Exception:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print("=" * 62)
    print("  实验室工具 · 网页版（两个板块：WB 灰度定量 / 抗体检索）")
    print(f"  已启动：{url}")
    print("  用完后关闭这个黑窗口即可停止服务。")
    print("=" * 62)

    if "--no-browser" not in argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
