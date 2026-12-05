"""入力バックエンド.

- KeyboardMouseBackend : Windows の SendInput でキーボード/マウス入力を送る (追加ドライバ不要)
- GamepadBackend       : vgamepad (ViGEmBus) で仮想 Xbox 360 コントローラーを作る
- DummyBackend         : 何もしない (動作確認・Windows 以外での開発用)

どのバックエンドも同じインターフェースを持つ:
    press(action) / release(action) / move(x, y) / camera(dx, dy) / tick() / release_all()
"""

from __future__ import annotations

import logging
import math
import sys
import time

log = logging.getLogger("zzz.backend")


# ---------------------------------------------------------------------------
# 共通
# ---------------------------------------------------------------------------
class Backend:
    name = "base"

    def __init__(self, config: dict):
        self.config = config
        self.held: set[str] = set()

    def press(self, action: str) -> None:
        raise NotImplementedError

    def release(self, action: str) -> None:
        raise NotImplementedError

    def move(self, x: float, y: float) -> None:
        """左スティック. x: -1(左)..1(右), y: -1(下)..1(上)."""
        raise NotImplementedError

    def camera(self, dx: float, dy: float) -> None:
        """カメラ操作. 画面ドラッグ量 (CSS px)."""
        raise NotImplementedError

    def tick(self) -> None:
        """定期処理 (約 60Hz)."""

    def release_all(self) -> None:
        for a in list(self.held):
            self.release(a)
        self.move(0.0, 0.0)


class DummyBackend(Backend):
    name = "dummy"

    def press(self, action):
        self.held.add(action)
        log.info("press   %s", action)

    def release(self, action):
        self.held.discard(action)
        log.info("release %s", action)

    def move(self, x, y):
        log.debug("move %.2f %.2f", x, y)

    def camera(self, dx, dy):
        log.debug("camera %.1f %.1f", dx, dy)


# ---------------------------------------------------------------------------
# キーボード / マウス (Windows SendInput)
# ---------------------------------------------------------------------------
# DirectInput スキャンコード. ゲームは仮想キーコードより
# スキャンコードの方が確実に受け付けることが多い.
SCANCODES: dict[str, tuple[int, bool]] = {
    # name: (scancode, extended)
    "esc": (0x01, False), "1": (0x02, False), "2": (0x03, False), "3": (0x04, False),
    "4": (0x05, False), "5": (0x06, False), "6": (0x07, False), "7": (0x08, False),
    "8": (0x09, False), "9": (0x0A, False), "0": (0x0B, False), "minus": (0x0C, False),
    "equals": (0x0D, False), "backspace": (0x0E, False), "tab": (0x0F, False),
    "q": (0x10, False), "w": (0x11, False), "e": (0x12, False), "r": (0x13, False),
    "t": (0x14, False), "y": (0x15, False), "u": (0x16, False), "i": (0x17, False),
    "o": (0x18, False), "p": (0x19, False), "enter": (0x1C, False), "ctrl": (0x1D, False),
    "a": (0x1E, False), "s": (0x1F, False), "d": (0x20, False), "f": (0x21, False),
    "g": (0x22, False), "h": (0x23, False), "j": (0x24, False), "k": (0x25, False),
    "l": (0x26, False), "shift": (0x2A, False), "z": (0x2C, False), "x": (0x2D, False),
    "c": (0x2E, False), "v": (0x2F, False), "b": (0x30, False), "n": (0x31, False),
    "m": (0x32, False), "rshift": (0x36, False), "alt": (0x38, False), "space": (0x39, False),
    "capslock": (0x3A, False), "f1": (0x3B, False), "f2": (0x3C, False), "f3": (0x3D, False),
    "f4": (0x3E, False), "f5": (0x3F, False), "f6": (0x40, False), "f7": (0x41, False),
    "f8": (0x42, False), "f9": (0x43, False), "f10": (0x44, False), "f11": (0x57, False),
    "f12": (0x58, False), "up": (0x48, True), "left": (0x4B, True), "right": (0x4D, True),
    "down": (0x50, True), "rctrl": (0x1D, True), "ralt": (0x38, True),
}

MOUSE_BUTTONS = {
    # name: (down flag, up flag, mouseData)
    "mouse_left": (0x0002, 0x0004, 0),
    "mouse_right": (0x0008, 0x0010, 0),
    "mouse_middle": (0x0020, 0x0040, 0),
    "mouse_x1": (0x0080, 0x0100, 1),
    "mouse_x2": (0x0080, 0x0100, 2),
}
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_WHEEL = 0x0800


class _SendInput:
    """ctypes による SendInput の薄いラッパー."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        ULONG_PTR = ctypes.c_size_t

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                        ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ULONG_PTR)]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                        ("wParamH", wintypes.WORD)]

        class _U(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("u",)
            _fields_ = [("type", wintypes.DWORD), ("u", _U)]

        self.MOUSEINPUT, self.KEYBDINPUT, self.INPUT = MOUSEINPUT, KEYBDINPUT, INPUT
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
        self.user32.SendInput.restype = wintypes.UINT

    def _send(self, inp) -> None:
        n = self.user32.SendInput(1, self.ctypes.byref(inp), self.ctypes.sizeof(inp))
        if n != 1:
            err = self.ctypes.get_last_error()
            log.warning("SendInput failed (error %s). ゲームが管理者権限で動いている場合は"
                        "このサーバーも管理者として実行してください。", err)

    def key(self, scan: int, extended: bool, down: bool) -> None:
        flags = 0x0008  # KEYEVENTF_SCANCODE
        if extended:
            flags |= 0x0001  # KEYEVENTF_EXTENDEDKEY
        if not down:
            flags |= 0x0002  # KEYEVENTF_KEYUP
        inp = self.INPUT(type=1, ki=self.KEYBDINPUT(0, scan, flags, 0, 0))
        self._send(inp)

    def mouse(self, flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> None:
        inp = self.INPUT(type=0, mi=self.MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0))
        self._send(inp)


class KeyboardMouseBackend(Backend):
    name = "keyboard"

    def __init__(self, config: dict):
        super().__init__(config)
        if sys.platform != "win32":
            raise RuntimeError("keyboard バックエンドは Windows 専用です (--backend dummy で動作確認できます)")
        self.si = _SendInput()
        kb = config["keyboard"]
        self.actions: dict[str, str] = kb["actions"]
        self.move_keys: dict[str, str] = kb["move"]
        self.threshold: float = kb.get("move_threshold", 0.35)
        self.sens: float = config["camera"].get("mouse_sensitivity", 1.0)
        self.invert_y: bool = config["camera"].get("invert_y", False)
        self.dir_held: set[str] = set()
        self._frac_x = 0.0
        self._frac_y = 0.0
        for name in list(self.actions.values()) + list(self.move_keys.values()):
            self._check(name)

    @staticmethod
    def _check(name: str) -> None:
        if name and name not in SCANCODES and name not in MOUSE_BUTTONS and \
                name not in ("wheel_up", "wheel_down"):
            raise ValueError(f"未対応のキー名です: {name!r}")

    def _input(self, name: str, down: bool) -> None:
        if not name:
            return
        if name in MOUSE_BUTTONS:
            dflag, uflag, data = MOUSE_BUTTONS[name]
            self.si.mouse(dflag if down else uflag, data=data)
        elif name in ("wheel_up", "wheel_down"):
            if down:
                self.si.mouse(MOUSEEVENTF_WHEEL, data=120 if name == "wheel_up" else -120)
        else:
            scan, ext = SCANCODES[name]
            self.si.key(scan, ext, down)

    def press(self, action):
        key = self.actions.get(action)
        if key is None or action in self.held:
            return
        self.held.add(action)
        self._input(key, True)

    def release(self, action):
        key = self.actions.get(action)
        if key is None or action not in self.held:
            return
        self.held.discard(action)
        self._input(key, False)

    def move(self, x, y):
        t = self.threshold
        want = set()
        if math.hypot(x, y) >= t:
            # 8 方向: 角度で判定するとななめ入力が安定する
            ang = math.degrees(math.atan2(y, x)) % 360
            sector = int(((ang + 22.5) % 360) // 45)  # 0=右, 2=上, 4=左, 6=下
            want = [{"right"}, {"right", "up"}, {"up"}, {"up", "left"},
                    {"left"}, {"left", "down"}, {"down"}, {"down", "right"}][sector]
        for d in self.dir_held - want:
            self._input(self.move_keys[d], False)
        for d in want - self.dir_held:
            self._input(self.move_keys[d], True)
        self.dir_held = set(want)

    def camera(self, dx, dy):
        # 小数点以下を持ち越して, ゆっくりしたドラッグでも動くようにする
        self._frac_x += dx * self.sens
        self._frac_y += (-dy if self.invert_y else dy) * self.sens
        ix, iy = int(self._frac_x), int(self._frac_y)
        self._frac_x -= ix
        self._frac_y -= iy
        if ix or iy:
            self.si.mouse(MOUSEEVENTF_MOVE, ix, iy)


# ---------------------------------------------------------------------------
# 仮想 Xbox 360 コントローラー (vgamepad)
# ---------------------------------------------------------------------------
class GamepadBackend(Backend):
    name = "gamepad"

    def __init__(self, config: dict):
        super().__init__(config)
        try:
            import vgamepad as vg
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("gamepad バックエンドには `pip install vgamepad` が必要です "
                               "(ViGEmBus ドライバも同時にインストールされます)") from e
        self.vg = vg
        self.pad = vg.VX360Gamepad()
        B = vg.XUSB_BUTTON
        self.button_map = {
            "A": B.XUSB_GAMEPAD_A, "B": B.XUSB_GAMEPAD_B, "X": B.XUSB_GAMEPAD_X,
            "Y": B.XUSB_GAMEPAD_Y, "LB": B.XUSB_GAMEPAD_LEFT_SHOULDER,
            "RB": B.XUSB_GAMEPAD_RIGHT_SHOULDER, "LS": B.XUSB_GAMEPAD_LEFT_THUMB,
            "RS": B.XUSB_GAMEPAD_RIGHT_THUMB, "START": B.XUSB_GAMEPAD_START,
            "BACK": B.XUSB_GAMEPAD_BACK, "UP": B.XUSB_GAMEPAD_DPAD_UP,
            "DOWN": B.XUSB_GAMEPAD_DPAD_DOWN, "LEFT": B.XUSB_GAMEPAD_DPAD_LEFT,
            "RIGHT": B.XUSB_GAMEPAD_DPAD_RIGHT,
        }
        self.actions: dict[str, str] = config["gamepad"]["actions"]
        for name in self.actions.values():
            if name and name not in self.button_map and name not in ("LT", "RT"):
                raise ValueError(f"未対応のボタン名です: {name!r}")
        cam = config["camera"]
        self.stick_sens: float = cam.get("stick_sensitivity", 1.0)
        self.invert_y: bool = cam.get("invert_y", False)
        self.cam_vx = 0.0
        self.cam_vy = 0.0
        self._last_tick = time.monotonic()
        self._dirty = False

    def _set(self, name: str, down: bool) -> None:
        if name == "LT":
            self.pad.left_trigger(value=255 if down else 0)
        elif name == "RT":
            self.pad.right_trigger(value=255 if down else 0)
        elif name:
            btn = self.button_map[name]
            (self.pad.press_button if down else self.pad.release_button)(button=btn)
        self.pad.update()

    def press(self, action):
        btn = self.actions.get(action)
        if btn is None or action in self.held:
            return
        self.held.add(action)
        self._set(btn, True)

    def release(self, action):
        btn = self.actions.get(action)
        if btn is None or action not in self.held:
            return
        self.held.discard(action)
        self._set(btn, False)

    def move(self, x, y):
        self.pad.left_joystick_float(x_value_float=_clamp(x), y_value_float=_clamp(y))
        self.pad.update()

    def camera(self, dx, dy):
        # ドラッグ速度を右スティックの倒し量に変換 (tick で減衰)
        k = 0.06 * self.stick_sens
        self.cam_vx += dx * k
        self.cam_vy += (dy if self.invert_y else -dy) * k
        self._dirty = True

    def tick(self):
        now = time.monotonic()
        dt = now - self._last_tick
        self._last_tick = now
        if not self._dirty and self.cam_vx == 0 and self.cam_vy == 0:
            return
        self._dirty = False
        sx, sy = _clamp(self.cam_vx), _clamp(self.cam_vy)
        # 次フレームに向けて減衰. 十分小さくなったら 0 に戻す.
        decay = math.exp(-dt * 12)
        self.cam_vx *= decay
        self.cam_vy *= decay
        if abs(self.cam_vx) < 0.02 and abs(self.cam_vy) < 0.02:
            self.cam_vx = self.cam_vy = 0.0
            self._dirty = True  # 次 tick で 0 を送る
            if abs(sx) < 0.02 and abs(sy) < 0.02:
                sx = sy = 0.0
                self._dirty = False
        self.pad.right_joystick_float(x_value_float=sx, y_value_float=sy)
        self.pad.update()

    def release_all(self):
        super().release_all()
        self.cam_vx = self.cam_vy = 0.0
        self.pad.reset()
        self.pad.update()


def _clamp(v: float) -> float:
    return max(-1.0, min(1.0, float(v)))


BACKENDS = {
    "keyboard": KeyboardMouseBackend,
    "gamepad": GamepadBackend,
    "dummy": DummyBackend,
}


def create_backend(name: str, config: dict) -> Backend:
    try:
        cls = BACKENDS[name]
    except KeyError:
        raise ValueError(f"unknown backend {name!r} (choose from {', '.join(BACKENDS)})")
    return cls(config)
