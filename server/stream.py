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
# H.264 (PyAV). GPU エンコーダー (NVIDIA / AMD / Intel) を優先し, 無ければ x264
# ---------------------------------------------------------------------------
H264_ENCODERS = {
    # name: (pix_fmt, options)
    "h264_nvenc": ("nv12", {"preset": "p1", "tune": "ull", "zerolatency": "1",
                            "rc": "cbr", "delay": "0", "forced-idr": "1"}),
    "h264_amf": ("nv12", {"usage": "ultralowlatency", "quality": "speed", "rc": "cbr"}),
    "h264_qsv": ("nv12", {"preset": "veryfast", "async_depth": "1", "forced_idr": "1"}),
    "libx264": ("yuv420p", {"preset": "ultrafast", "tune": "zerolatency", "profile": "baseline"}),
}


def _force_key(frame) -> None:
    try:
        from av.video.frame import PictureType
        frame.pict_type = PictureType.I
    except Exception:
        frame.pict_type = "I"


class H264Encoder:
    def __init__(self, prefer: str = "auto"):
        import av  # noqa: F401
        self.prefer = prefer
        self.ctx = None
        self.name = ""
        self.size = (0, 0)
        self.bitrate = 0
        self.fps = 60
        self.t0 = time.perf_counter()

    def _open(self, name: str, w: int, h: int):
        import av
        from fractions import Fraction
        pix_fmt, opts = H264_ENCODERS[name]
        cc = av.CodecContext.create(name, "w")
        cc.width, cc.height, cc.pix_fmt = w, h, pix_fmt
        cc.time_base = Fraction(1, 1000)
        cc.framerate = Fraction(self.fps, 1)
        cc.bit_rate = self.bitrate
        cc.gop_size = self.fps * 2
        cc.max_b_frames = 0
        cc.options = dict(opts)
        cc.open()
        # 実際にエンコードできるか試す (ドライバが無い GPU エンコーダーはここで失敗する)
        test = av.VideoFrame(w, h, pix_fmt)
        for plane in test.planes:
            plane.update(bytes(plane.buffer_size))
        test.pts = 0
        cc.encode(test)
        return cc, pix_fmt

    def configure(self, w: int, h: int, bitrate: int, fps: int) -> None:
        w, h = w & ~1, h & ~1
        if self.ctx and (w, h) == self.size and bitrate == self.bitrate and fps == self.fps:
            return
        self.bitrate, self.fps = bitrate, fps
        names = [self.prefer] if self.prefer in H264_ENCODERS else list(H264_ENCODERS)
        if self.name in names:  # 前回動いたものを優先
            names.remove(self.name)
            names.insert(0, self.name)
        errors = []
        for name in names:
            try:
                self.ctx, self.pix_fmt = self._open(name, w, h)
                log.info("H.264 エンコーダー: %s (%dx%d, %.1f Mbps)", name, w, h, bitrate / 1e6)
                self.name, self.size = name, (w, h)
                self.t0 = time.perf_counter()
                return
            except Exception as e:
                errors.append(f"{name}: {e}")
        self.ctx = None
        raise StreamUnavailable("H.264 エンコーダーを開けません (" + " / ".join(errors) + ")")

    def encode(self, frame, out_w: int, out_h: int, key: bool) -> list[tuple[bytes, bool]]:
        """frame: PIL.Image か BGRA の numpy 配列. 戻り値: [(Annex-B データ, キーフレームか)]"""
        import av
        from PIL import Image
        if isinstance(frame, Image.Image):
            vf = av.VideoFrame.from_image(frame)
        else:
            vf = av.VideoFrame.from_ndarray(frame, format="bgra")
        vf = vf.reformat(width=out_w, height=out_h, format=self.pix_fmt)
        vf.pts = int((time.perf_counter() - self.t0) * 1000)
        if key:
            _force_key(vf)
        return [(bytes(p), bool(p.is_keyframe)) for p in self.ctx.encode(vf)]


def h264_available() -> bool:
    try:
        import av  # noqa: F401
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 配信スレッド
# ---------------------------------------------------------------------------
H264_BITRATE = {540: 4_000_000, 720: 8_000_000, 1080: 16_000_000}


class Viewer:
    """映像を見ている 1 台. 送信待ち/未確認フレーム数で流量を制御する."""

    def __init__(self, loop, queue, codec="jpeg"):
        self.loop = loop
        self.queue = queue
        self.codec = codec
        self.inflight = 0
        self.need_key = True
        self.last_ack = time.monotonic()


class ScreenStreamer:
    def __init__(self, cfg: dict):
        self.fps = max(5, min(120, int(cfg.get("fps", 60))))
        self.monitor = int(cfg.get("monitor", 0))
        self.region = cfg.get("region") or None
        self.prefer = cfg.get("capture", "auto")
        self.max_inflight = max(1, int(cfg.get("max_inflight", 3)))
        self.encoder = _Encoder(int(cfg.get("max_height", 720)), int(cfg.get("quality", 70)))
        self.h264_bitrate = int(cfg.get("h264_bitrate", 0))  # 0 = 画質設定に合わせて自動
        self.h264 = None
        self.h264_error = ""
        if h264_available():
            try:
                self.h264 = H264Encoder(cfg.get("h264_encoder", "auto"))
            except Exception as e:
                self.h264_error = str(e)
        else:
            self.h264_error = "PyAV (av) がインストールされていません"
        self.grabber = None
        self.viewers: list[Viewer] = []
        self._cond = threading.Condition()
        self._stop = False
        self._thread = threading.Thread(target=self._run, name="capture", daemon=True)
        self._frame_id = 0
        self._last_raw = None
        self.stats = {"fps": 0.0, "kbps": 0.0, "enc_ms": 0.0}

    def describe(self) -> str:
        cap = self.grabber.name if self.grabber else "?"
        h = f"H.264 対応 ({self.h264.name or '初回接続時に選択'})" if self.h264 else \
            f"H.264 なし ({self.h264_error})"
        return f"{cap} + JPEG({self.encoder.name}) / {h}, {self.fps}fps"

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

    # ---- 設定 (スマホから) ------------------------------------------------
    def set_quality(self, quality=None, max_height=None):
        if quality is not None:
            self.encoder.quality = max(20, min(95, int(quality)))
        if max_height is not None:
            self.encoder.max_height = max(240, min(2160, int(max_height)))

    def set_codec(self, viewer: Viewer, codec: str) -> str:
        codec = "h264" if codec == "h264" and self.h264 else "jpeg"
        with self._cond:
            viewer.codec = codec
            viewer.need_key = True
        return codec

    # ---- 視聴者 -------------------------------------------------------------
    def add_viewer(self, viewer: Viewer):
        with self._cond:
            self.viewers.append(viewer)
            self._cond.notify_all()

    def remove_viewer(self, viewer: Viewer):
        with self._cond:
            if viewer in self.viewers:
                self.viewers.remove(viewer)

    def ack(self, viewer: Viewer):
        with self._cond:
            viewer.inflight = max(0, viewer.inflight - 1)
            viewer.last_ack = time.monotonic()
            self._cond.notify_all()

    def request_key(self, viewer: Viewer):
        with self._cond:
            viewer.need_key = True

    def _ready(self) -> list[Viewer]:
        now = time.monotonic()
        ready = []
        for v in self.viewers:
            if v.inflight and now - v.last_ack > 1.0:
                # 1 秒応答なし: 詰まりを解消 (H.264 はキーフレームから再開)
                v.inflight = 0
                v.need_key = True
            if v.inflight < self.max_inflight:
                ready.append(v)
        return ready

    def _deliver(self, v: Viewer, item) -> None:
        v.inflight += 1
        if v.inflight == 1:
            v.last_ack = time.monotonic()
        try:
            v.loop.call_soon_threadsafe(v.queue.put_nowait, item)
        except RuntimeError:
            pass

    # ---- キャプチャ + エンコード -------------------------------------------
    def _run(self):
        interval = 1.0 / self.fps
        next_t = time.perf_counter()
        n_frames, n_bytes, enc_t, t_stat = 0, 0, 0.0, time.perf_counter()
        last_warn = 0.0
        fails = 0
        while True:
            with self._cond:
                # 受け取れる人が来るまで待つ (送りすぎて遅延が溜まらないように)
                while not self._stop and not self._ready():
                    self._cond.wait(0.05)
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
            with self._cond:
                ready = self._ready()
                need_key = any(v.need_key for v in ready)
            if frame is None:
                # 画面に変化なし. キーフレームが必要な人がいれば前の画面で送る
                if not need_key or self._last_raw is None:
                    time.sleep(0.002)
                    continue
                frame = self._last_raw
            else:
                self._last_raw = frame
            t0 = time.perf_counter()
            jpeg_viewers = [v for v in ready if v.codec == "jpeg"]
            h264_viewers = [v for v in ready if v.codec == "h264"]
            try:
                if jpeg_viewers:
                    data, w, h = self.encoder.encode(frame)
                    self._frame_id += 1
                    for v in jpeg_viewers:
                        v.need_key = False
                        self._deliver(v, (self._frame_id, 0, data))
                    n_bytes += len(data)
                if h264_viewers:
                    n_bytes += self._encode_h264(frame, h264_viewers)
            except StreamUnavailable as e:
                log.warning("%s → JPEG に切り替えます", e)
                self.h264 = None
                self.h264_error = str(e)
                with self._cond:
                    for v in h264_viewers:
                        v.codec = "jpeg"
                continue
            except Exception:
                log.exception("エンコード失敗")
                time.sleep(0.5)
                continue
            enc_t += time.perf_counter() - t0
            n_frames += 1
            dt = time.perf_counter() - t_stat
            if dt >= 2.0:
                self.stats = {"fps": n_frames / dt, "kbps": n_bytes * 8 / dt / 1000,
                              "enc_ms": enc_t / max(1, n_frames) * 1000}
                n_frames, n_bytes, enc_t, t_stat = 0, 0, 0.0, time.perf_counter()
        if self.grabber:
            self.grabber.close()

    def _encode_h264(self, frame, viewers) -> int:
        from PIL import Image
        w, h = frame.size if isinstance(frame, Image.Image) else (frame.shape[1], frame.shape[0])
        mh = self.encoder.max_height
        if mh and h > mh:
            w, h = round(w * mh / h), mh
        w, h = w & ~1, h & ~1
        rate = self.h264_bitrate or H264_BITRATE.get(mh) or int(w * h * self.fps * 0.12)
        self.h264.configure(w, h, rate, self.fps)
        with self._cond:
            key = any(v.need_key for v in viewers)
        packets = self.h264.encode(frame, w, h, key)
        total = 0
        for data, is_key in packets:
            self._frame_id += 1
            flags = 2 | (1 if is_key else 0)
            with self._cond:
                targets = [v for v in viewers if is_key or not v.need_key]
                if is_key:
                    for v in viewers:
                        v.need_key = False
            for v in targets:
                self._deliver(v, (self._frame_id, flags, data))
            total += len(data)
        with self._cond:
            # この回に受け取れなかった人 (= 途中のフレームが抜けた) は次はキーフレームから
            for v in self.viewers:
                if v.codec == "h264" and v not in viewers:
                    v.need_key = True
        return total
