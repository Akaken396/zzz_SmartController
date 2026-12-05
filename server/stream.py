"""PC 画面のキャプチャと JPEG エンコード (映像配信用).

キャプチャ:  dxcam (DXGI Desktop Duplication, 高速) → 無ければ mss (GDI)
エンコード:  simplejpeg (libjpeg-turbo, 高速) → 無ければ Pillow

どれも任意の依存ライブラリ. 入っていなければ映像配信だけが無効になり,
コントローラーとしては普通に使える. (install_stream.bat で入る)

キャプチャとエンコードは別スレッドで行い, 最新の 1 フレームだけを保持する.
見ている人がいない間はキャプチャしない.
"""

from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("zzz.stream")


class StreamUnavailable(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# キャプチャ
# ---------------------------------------------------------------------------
class _DxcamGrabber:
    name = "dxcam"

    def __init__(self, monitor: int, region):
        import dxcam  # noqa: F401
        # "BGRA" はキャプチャそのままの形式. RGB などを指定すると
        # dxcam が色変換に OpenCV (cv2) を要求するので使わない.
        self.cam = dxcam.create(output_idx=monitor, output_color="BGRA")
        if self.cam is None:
            raise StreamUnavailable("dxcam: モニターを取得できません")
        self.region = tuple(region) if region else None

    def grab(self):
        """numpy 配列 (H, W, 4) BGRA. 画面に変化が無ければ None."""
        return self.cam.grab(region=self.region)

    def close(self):
        try:
            self.cam.release()
        except Exception:
            pass


class _MssGrabber:
    name = "mss"

    def __init__(self, monitor: int, region):
        import mss
        self.sct = mss.mss()
        mons = self.sct.monitors  # [0] は全画面の結合, [1..] が各モニター
        mon = mons[min(monitor + 1, len(mons) - 1)]
        if region:
            l, t, r, b = region
            mon = {"left": mon["left"] + l, "top": mon["top"] + t,
                   "width": r - l, "height": b - t}
        self.mon = mon

    def grab(self):
        from PIL import Image
        shot = self.sct.grab(self.mon)
        return Image.frombuffer("RGB", shot.size, shot.bgra, "raw", "BGRX", 0, 1)

    def close(self):
        try:
            self.sct.close()
        except Exception:
            pass


class _TestPatternGrabber:
    """動作確認用: 動くテスト画像を生成する (capture: "test")."""
    name = "test"

    def __init__(self, monitor: int, region):
        from PIL import Image, ImageDraw  # noqa: F401
        self.t0 = time.perf_counter()

    def grab(self):
        from PIL import Image, ImageDraw
        t = time.perf_counter() - self.t0
        img = Image.new("RGB", (1920, 1080), (30, 34, 40))
        d = ImageDraw.Draw(img)
        for i in range(0, 1920, 120):
            d.line([(i, 0), (i, 1080)], fill=(60, 66, 76), width=2)
        x = int((t * 400) % 1920)
        d.ellipse([x - 80, 460, x + 80, 620], fill=(214, 255, 58))
        d.rectangle([0, 0, 1919, 1079], outline=(255, 138, 61), width=8)
        d.text((40, 40), f"TEST {t:7.2f}s", fill=(255, 255, 255))
        return img

    def close(self):
        pass


def _make_grabber(monitor: int, region, prefer: str):
    if prefer == "test":
        return _TestPatternGrabber(monitor, region)
    order = ["dxcam", "mss"] if prefer != "mss" else ["mss", "dxcam"]
    errors = []
    for name in order:
        try:
            return (_DxcamGrabber if name == "dxcam" else _MssGrabber)(monitor, region)
        except Exception as e:
            errors.append(f"{name}: {e}")
    raise StreamUnavailable("画面キャプチャを開始できません (" + " / ".join(errors) + ")")


# ---------------------------------------------------------------------------
# 縮小 + JPEG
# ---------------------------------------------------------------------------
class _Encoder:
    def __init__(self, max_height: int, quality: int):
        self.max_height = max_height
        self.quality = quality
        try:
            import simplejpeg  # noqa: F401
            import numpy  # noqa: F401
            self.fast = True
        except ImportError:
            self.fast = False
        try:
            from PIL import Image  # noqa: F401
        except ImportError:
            raise StreamUnavailable("Pillow がインストールされていません")
        self.name = "simplejpeg" if self.fast else "Pillow"

    @staticmethod
    def _bgra_to_pil(arr):
        from PIL import Image
        h, w = arr.shape[:2]
        return Image.frombuffer("RGB", (w, h), arr.tobytes() if not arr.flags["C_CONTIGUOUS"]
                                else arr, "raw", "BGRX", 0, 1)

    def encode(self, frame) -> tuple[bytes, int, int]:
        """frame: PIL.Image (RGB) か numpy 配列 (H, W, 4) BGRA."""
        from PIL import Image
        is_pil = isinstance(frame, Image.Image)
        w, h = frame.size if is_pil else (frame.shape[1], frame.shape[0])
        if self.max_height and h > self.max_height:
            nh = self.max_height
            nw = round(w * nh / h) & ~1
            img = frame if is_pil else self._bgra_to_pil(frame)
            frame = img.resize((nw, nh), Image.BILINEAR)
            is_pil = True
            w, h = nw, nh
        if self.fast:
            import numpy as np
            import simplejpeg
            arr = np.asarray(frame) if is_pil else frame
            if not arr.flags["C_CONTIGUOUS"]:
                arr = np.ascontiguousarray(arr)
            data = simplejpeg.encode_jpeg(arr, quality=self.quality,
                                          colorspace="RGB" if is_pil else "BGRA",
                                          colorsubsampling="420", fastdct=True)
        else:
            if not is_pil:
                frame = self._bgra_to_pil(frame)
                is_pil = True
            import io
            img = frame if is_pil else Image.fromarray(frame)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=self.quality)
            data = buf.getvalue()
        return data, w, h


# ---------------------------------------------------------------------------
# 配信スレッド
# ---------------------------------------------------------------------------
class ScreenStreamer:
    def __init__(self, cfg: dict):
        self.fps = max(5, min(120, int(cfg.get("fps", 60))))
        self.monitor = int(cfg.get("monitor", 0))
        self.region = cfg.get("region") or None
        self.prefer = cfg.get("capture", "auto")
        self.encoder = _Encoder(int(cfg.get("max_height", 720)), int(cfg.get("quality", 70)))
        self.grabber = None
        # 最新フレーム
        self.frame_id = 0
        self.frame: bytes | None = None
        self.size = (0, 0)
        self._cond = threading.Condition()
        self._viewers = 0
        self._stop = False
        self._thread = threading.Thread(target=self._run, name="capture", daemon=True)
        self._listeners: list = []  # (loop, asyncio.Event)
        self.stats_fps = 0.0

    def describe(self) -> str:  # noqa: D401
        cap = self.grabber.name if self.grabber else "?"
        return f"{cap} + {self.encoder.name}, 最大 {self.encoder.max_height}p / {self.fps}fps"

    def start(self):
        # キャプチャが使えるかここで確認しておく
        self.grabber = _make_grabber(self.monitor, self.region, self.prefer)
        try:
            self.grabber.grab()
        except Exception as e:
            self._fallback(e)
        self._thread.start()

    def _fallback(self, err) -> bool:
        """今のキャプチャ方式が動かないとき, もう一方に切り替える."""
        other = "mss" if self.grabber and self.grabber.name == "dxcam" else None
        if other is None or self.prefer == "test":
            return False
        log.warning("%s でキャプチャできません (%s)。%s に切り替えます", self.grabber.name, err, other)
        try:
            new = _make_grabber(self.monitor, self.region, other)
            new.grab()
        except Exception as e:
            log.warning("%s でもキャプチャできません: %s", other, e)
            return False
        self.grabber.close()
        self.grabber = new
        return True

    def stop(self):
        with self._cond:
            self._stop = True
            self._cond.notify_all()

    def set_quality(self, quality=None, max_height=None):
        if quality is not None:
            self.encoder.quality = max(20, min(95, int(quality)))
        if max_height is not None:
            self.encoder.max_height = max(240, min(2160, int(max_height)))

    # 視聴者の増減 (0 人の間はキャプチャを止める)
    def add_viewer(self, loop, event):
        with self._cond:
            self._viewers += 1
            self._listeners.append((loop, event))
            self._cond.notify_all()

    def remove_viewer(self, loop, event):
        with self._cond:
            self._viewers -= 1
            self._listeners = [x for x in self._listeners if x[1] is not event]

    def latest(self):
        with self._cond:
            return self.frame_id, self.frame, self.size

    def _publish(self, data: bytes, size):
        with self._cond:
            self.frame_id += 1
            self.frame = data
            self.size = size
            listeners = list(self._listeners)
        for loop, ev in listeners:
            try:
                loop.call_soon_threadsafe(ev.set)
            except RuntimeError:
                pass

    def _run(self):
        interval = 1.0 / self.fps
        next_t = time.perf_counter()
        count, t_count = 0, time.perf_counter()
        last_sent = 0.0
        last_warn = 0.0
        fails = 0
        while True:
            with self._cond:
                while self._viewers <= 0 and not self._stop:
                    self._cond.wait()
                if self._stop:
                    break
            now = time.perf_counter()
            if now < next_t:
                time.sleep(next_t - now)
            next_t = max(next_t + interval, time.perf_counter())
            try:
                frame = self.grabber.grab()
                fails = 0
            except Exception as e:
                fails += 1
                if fails >= 3 and self._fallback(e):
                    fails = 0
                    continue
                if time.perf_counter() - last_warn > 10:  # ログが流れすぎないように
                    log.warning("キャプチャ失敗 (%s): %s", self.grabber.name, e)
                    last_warn = time.perf_counter()
                time.sleep(0.5)
                continue
            if frame is None:
                # 画面に変化なし. 新しく接続した人のために 1 秒に 1 回は送り直す
                if self.frame is not None and time.perf_counter() - last_sent > 1.0:
                    self._publish(self.frame, self.size)
                    last_sent = time.perf_counter()
                continue
            try:
                data, w, h = self.encoder.encode(frame)
            except Exception:
                log.exception("エンコード失敗")
                time.sleep(0.5)
                continue
            self._publish(data, (w, h))
            last_sent = time.perf_counter()
            count += 1
            if time.perf_counter() - t_count >= 2.0:
                self.stats_fps = count / (time.perf_counter() - t_count)
                count, t_count = 0, time.perf_counter()
        if self.grabber:
            self.grabber.close()
