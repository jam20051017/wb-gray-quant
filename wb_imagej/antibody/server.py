# -*- coding: utf-8 -*-
"""抗体检索接口逻辑（挂载到主程序 wb_imagej/web.py 的第二个板块）。

api_get / api_post 两个函数被 wb_imagej/web.py 的 Handler 调用（path 已去掉 "/ab" 前缀）；
文件末尾保留独立运行入口（python -m wb_imagej.antibody.server），方便单独调试。
"""

import json
import threading
import traceback
import urllib.parse
import uuid
from pathlib import Path

from .config import available_sites
from .engine import Engine
from .excel_template import build_workbook

WEB_DIR = Path(__file__).resolve().parent / "web"
JOBS = {}


def _new_job(targets, site_keys, species=None, apps=None, with_detail=False):
    jid = uuid.uuid4().hex[:8]
    JOBS[jid] = {"id": jid, "state": "running", "done": 0, "total": len(targets) * len(site_keys),
                 "current": "", "rows": [], "logs": [], "targets": targets,
                 "sites": site_keys, "species": species or [], "apps": apps or [],
                 "with_detail": bool(with_detail),
                 "error": "", "file": ""}
    return jid


def _worker(jid, targets, site_keys, species=None, apps=None, with_detail=False):
    job = JOBS[jid]

    def on_progress(p):
        job["done"] = p["done"]
        job["total"] = p["total"]
        job["current"] = p["current"]
        job["rows"].append(p["record"])

    try:
        eng = Engine(site_keys=site_keys)
        recs, logs = eng.run(targets, on_progress=on_progress, species=species, apps=apps)
        job["rows"] = recs
        job["logs"] = logs
        job["file"] = build_workbook(recs, logs, targets,
                                     filters={"species": species or [], "apps": apps or []},
                                     with_detail=with_detail)
        job["state"] = "done"
    except Exception as e:  # noqa: BLE001
        job["state"] = "error"
        job["error"] = f"{e}"
        traceback.print_exc()


# --------------------------------------------------------------------------- #
def api_get(path: str, qs: dict):
    """返回 (status_code, body_bytes, content_type, extra_headers)。"""
    def js(obj, code=200):
        return (code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8", {})

    if path in ("/", "/index.html"):
        return 200, (WEB_DIR / "index.html").read_bytes(), "text/html; charset=utf-8", {}

    if path == "/api/ping":
        return js({"ok": True, "sites": len(available_sites())})

    if path == "/api/sites":
        return js([{"key": s["key"], "label": s["label"]} for s in available_sites()])

    if path == "/api/status":
        jid = (qs.get("job") or [""])[0]
        job = JOBS.get(jid)
        if not job:
            return js({"error": "任务不存在"}, 404)
        return js({k: job[k] for k in
                   ("id", "state", "done", "total", "current", "rows", "error", "file")})

    if path == "/api/export":
        jid = (qs.get("job") or [""])[0]
        job = JOBS.get(jid)
        if not job or job["state"] != "done" or not job["file"]:
            return js({"error": "结果尚未生成"}, 400)
        data = Path(job["file"]).read_bytes()
        name = urllib.parse.quote(Path(job["file"]).name)
        return (200, data,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                {"Content-Disposition": f"attachment; filename*=UTF-8''{name}"})

    return js({"error": "not found"}, 404)


def api_post(path: str, payload: dict):
    """返回 (status_code, json_obj)。"""
    if path == "/api/run":
        targets = [str(t).strip() for t in (payload.get("targets") or []) if str(t).strip()]
        keys = {x["key"] for x in available_sites()}
        sites = [k for k in (payload.get("sites") or []) if k in keys] or [x["key"] for x in available_sites()]
        species = [str(x).strip() for x in (payload.get("species") or []) if str(x).strip()]
        apps = [str(x).strip() for x in (payload.get("apps") or []) if str(x).strip()]
        with_detail = bool(payload.get("with_detail"))
        if not targets:
            return 400, {"error": "请至少输入一个靶标"}
        jid = _new_job(targets, sites, species, apps, with_detail)
        threading.Thread(target=_worker, args=(jid, targets, sites, species, apps, with_detail),
                         daemon=True).start()
        return 200, {"job": jid}

    return 404, {"error": "未知接口"}


# --------------------------------------------------------------------------- #
def _occupied(port: int) -> bool:
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.3)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def serve(port=8765, open_browser=True):
    import webbrowser
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code, body, ctype, extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            if path.startswith("/ab"):
                path = path[3:] or "/"
            code, body, ctype, extra = api_get(path, qs)
            self._send(code, body, ctype, extra)

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if path.startswith("/ab"):
                path = path[3:] or "/"
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except Exception:  # noqa: BLE001
                payload = {}
            code, obj = api_post(path, payload)
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send(code, body, "application/json; charset=utf-8")

    httpd = None
    for p in range(port, port + 12):
        if _occupied(p):
            continue
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            port = p
            break
        except OSError:
            continue
    if httpd is None:
        raise RuntimeError("端口被占用，请关闭其他程序后重试")
    url = f"http://127.0.0.1:{port}/"
    print(f"抗体信息快速检索 已启动：{url}")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    serve()
