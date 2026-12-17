# -*- coding: utf-8 -*-
"""无头浏览器封装（仅用于前端渲染型站点：CST / Invitrogen / abcam 搜索页）。"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from .config import BROWSER_WAIT_MS, UA

# 免安装版把 chromium 内核放在 <项目根>/runtime/ms-playwright 里：
# 不覆盖用户自己设置过的路径，只有存在随包内核时才指过去。
_BUNDLED = Path(__file__).resolve().parents[2] / "runtime" / "ms-playwright"
if _BUNDLED.exists() and "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_BUNDLED)

try:
    from playwright.sync_api import sync_playwright
    PLAYWRIGHT_OK = True
except Exception:  # noqa: BLE001
    PLAYWRIGHT_OK = False


class Browser:
    """惰性启动、可复用的 Chromium 实例。"""

    _lock = threading.Lock()

    def __init__(self):
        self._pw = None
        self._browser = None
        self._ctx = None

    def _ensure(self):
        if not PLAYWRIGHT_OK:
            raise RuntimeError("未安装 playwright，无法检索需要浏览器渲染的站点")
        if self._browser is None:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=True)
            self._ctx = self._browser.new_context(
                user_agent=UA,
                viewport={"width": 1440, "height": 1000},
                locale="zh-CN",
            )
            self._ctx.set_default_timeout(45000)

    def fetch(self, url: str, wait_ms: int = BROWSER_WAIT_MS) -> tuple[str, str]:
        """打开页面，返回 (渲染后的 HTML, 可见文本)。超时不报错，取已渲染内容。"""
        with Browser._lock:
            self._ensure()
            page = self._ctx.new_page()
            try:
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=45000)
                except Exception:  # noqa: BLE001
                    # 站点较慢时放弃等待导航完成，继续读取已渲染的内容
                    pass
                page.wait_for_timeout(wait_ms)
                try:
                    html = page.content()
                except Exception:  # noqa: BLE001  页面仍在跳转时偶发，稍等后重取
                    page.wait_for_timeout(2500)
                    html = page.content()
                try:
                    text = page.inner_text("body")
                except Exception:  # noqa: BLE001
                    text = ""
                return html, text
            finally:
                page.close()

    def close(self):
        with Browser._lock:
            try:
                if self._ctx:
                    self._ctx.close()
                if self._browser:
                    self._browser.close()
                if self._pw:
                    self._pw.stop()
            except Exception:  # noqa: BLE001
                pass
            self._browser = self._ctx = self._pw = None


_shared = None


def browser() -> Browser:
    global _shared
    if _shared is None:
        _shared = Browser()
    return _shared


def shutdown():
    global _shared
    if _shared:
        _shared.close()
        _shared = None
