"""Windows 用の補助機能: 管理者権限の確認, ゲームウィンドウの検出と前面化.

Windows 以外では何もしない (すべて「問題なし」扱い).
"""

from __future__ import annotations

import logging
import sys
import time

log = logging.getLogger("zzz.win")

IS_WINDOWS = sys.platform == "win32"


def is_admin() -> bool:
    if not IS_WINDOWS:
        return True
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


class GameWindow:
    """ゲームウィンドウを探して, 入力の前に前面に出す."""

    def __init__(self, titles: list[str], auto_focus: bool = True):
        self.titles = [t.lower() for t in titles if t]
        self.auto_focus = auto_focus and IS_WINDOWS
        self._hwnd = 0
        self._last_try = 0.0
        self._last_warn = 0.0
        if IS_WINDOWS:
            import ctypes
            from ctypes import wintypes
            self.ctypes = ctypes
            self.wintypes = wintypes
            self.user32 = ctypes.WinDLL("user32", use_last_error=True)
            self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self.user32.GetForegroundWindow.restype = wintypes.HWND
            self.user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
            self.user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
            self.user32.IsWindow.argtypes = (wintypes.HWND,)
            self.user32.IsWindowVisible.argtypes = (wintypes.HWND,)
            self.user32.IsIconic.argtypes = (wintypes.HWND,)
            self.user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
            self.user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
            self.user32.BringWindowToTop.argtypes = (wintypes.HWND,)
            self.user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
            self.user32.GetWindowThreadProcessId.restype = wintypes.DWORD
            self.user32.AttachThreadInput.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)

    # ------------------------------------------------------------------
    def _title(self, hwnd) -> str:
        n = self.user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return ""
        buf = self.ctypes.create_unicode_buffer(n + 1)
        self.user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value

    def _matches(self, hwnd) -> bool:
        t = self._title(hwnd).lower()
        return bool(t) and any(k in t for k in self.titles)

    def find(self):
        if not IS_WINDOWS:
            return 0
        if self._hwnd and self.user32.IsWindow(self._hwnd) and self._matches(self._hwnd):
            return self._hwnd
        found = []
        WNDENUMPROC = self.ctypes.WINFUNCTYPE(self.wintypes.BOOL, self.wintypes.HWND,
                                              self.wintypes.LPARAM)

        def cb(hwnd, _):
            if self.user32.IsWindowVisible(hwnd) and self._matches(hwnd):
                found.append(hwnd)
                return False
            return True

        self.user32.EnumWindows(WNDENUMPROC(cb), 0)
        self._hwnd = found[0] if found else 0
        return self._hwnd

    def foreground_title(self) -> str:
        if not IS_WINDOWS:
            return ""
        return self._title(self.user32.GetForegroundWindow())

    def is_focused(self) -> bool:
        if not IS_WINDOWS:
            return True
        hwnd = self.user32.GetForegroundWindow()
        return bool(hwnd) and self._matches(hwnd)

    def status(self) -> dict:
        if not IS_WINDOWS:
            return {"game": True, "focus": True}
        return {"game": bool(self.find()), "focus": self.is_focused()}

    def ensure_focus(self) -> None:
        """ゲームが前面に無ければ前面に出す (1 秒に 1 回まで)."""
        if not self.auto_focus or self.is_focused():
            return
        now = time.monotonic()
        if now - self._last_try < 1.0:
            return
        self._last_try = now
        hwnd = self.find()
        if not hwnd:
            if now - self._last_warn > 15:
                log.warning("ゲームのウィンドウが見つかりません (探している名前: %s)",
                            ", ".join(self.titles))
                self._last_warn = now
            return
        u = self.user32
        fg = u.GetForegroundWindow()
        cur_tid = self.kernel32.GetCurrentThreadId()
        fg_tid = u.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = False
        try:
            if fg_tid and fg_tid != cur_tid:
                attached = bool(u.AttachThreadInput(cur_tid, fg_tid, True))
            if u.IsIconic(hwnd):
                u.ShowWindow(hwnd, 9)  # SW_RESTORE
            u.BringWindowToTop(hwnd)
            ok = u.SetForegroundWindow(hwnd)
        finally:
            if attached:
                u.AttachThreadInput(cur_tid, fg_tid, False)
        if ok:
            log.info("ゲームのウィンドウを前面に出しました: %s", self._title(hwnd))
        elif now - self._last_warn > 15:
            log.warning("ゲームのウィンドウを前面に出せませんでした。PC でゲーム画面を一度クリックしてください")
            self._last_warn = now
