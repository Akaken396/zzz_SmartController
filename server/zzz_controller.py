"""ZZZ Smart Controller - PC 側サーバー.

スマートフォンのブラウザでタッチコントローラー画面を開き,
WebSocket 経由で受け取った操作を PC のキーボード/マウス入力
(または仮想 Xbox コントローラー) に変換する.

Python 標準ライブラリだけで動く (pip install 不要).

    python server/zzz_controller.py                  # config.json の設定で起動
    python server/zzz_controller.py --backend dummy  # 入力を送らず動作確認だけ
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import logging
import mimetypes
import secrets
import socket
import struct
import sys
import time
import traceback
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backends import Backend, create_backend  # noqa: E402
from winutil import GameWindow, is_admin  # noqa: E402

try:
    from stream import ScreenStreamer, StreamUnavailable, Viewer  # noqa: E402
except Exception:  # pragma: no cover
    ScreenStreamer = None
    StreamUnavailable = RuntimeError
    Viewer = None

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = (ROOT / "web").resolve()
DEFAULT_CONFIG = ROOT / "config.json"

log = logging.getLogger("zzz")

# 通信が途絶えたとみなすまでの秒数 (押しっぱなし防止)
STALE_SECONDS = 1.5
# この秒数なにも受信しなければ接続を切る (クライアントは 0.5 秒ごとに ping を送る)
READ_TIMEOUT = 10.0
MAX_MESSAGE = 64 * 1024
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


# ---------------------------------------------------------------------------
# 最小限の WebSocket (RFC 6455) 実装
# ---------------------------------------------------------------------------
class WebSocketClosed(Exception):
    pass


class WebSocket:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader = reader
        self.writer = writer
        self.closed = False
        self._lock = asyncio.Lock()

    async def recv_text(self) -> str:
        """テキストメッセージを 1 つ受信する. ping/pong/close は内部で処理."""
        chunks: list[bytes] = []
        while True:
            fin, opcode, payload = await self._read_frame()
            if opcode == 0x8:  # close
                await self._send_frame(0x8, payload[:2])
                raise WebSocketClosed()
            if opcode == 0x9:  # ping
                await self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # pong
                continue
            if opcode in (0x1, 0x2, 0x0):
                chunks.append(payload)
                if sum(map(len, chunks)) > MAX_MESSAGE:
                    raise WebSocketClosed("message too large")
                if fin:
                    return b"".join(chunks).decode("utf-8", "replace")
                continue
            raise WebSocketClosed(f"unknown opcode {opcode}")

    async def _read_frame(self) -> tuple[bool, int, bytes]:
        try:
            head = await asyncio.wait_for(self.reader.readexactly(2), READ_TIMEOUT)
            b1, b2 = head
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", await self.reader.readexactly(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", await self.reader.readexactly(8))[0]
            if n > MAX_MESSAGE:
                raise WebSocketClosed("frame too large")
            mask = await self.reader.readexactly(4) if b2 & 0x80 else None
            data = await self.reader.readexactly(n)
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, OSError):
            raise WebSocketClosed()
        if mask:
            data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
        return bool(b1 & 0x80), b1 & 0x0F, data

    async def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self.closed:
            return
        n = len(payload)
        if n < 126:
            header = struct.pack("!BB", 0x80 | opcode, n)
        elif n < 65536:
            header = struct.pack("!BBH", 0x80 | opcode, 126, n)
        else:
            header = struct.pack("!BBQ", 0x80 | opcode, 127, n)
        async with self._lock:
            try:
                self.writer.write(header + payload)
                await self.writer.drain()
            except (ConnectionError, OSError):
                self.closed = True

    async def send_json(self, obj) -> None:
        await self._send_frame(0x1, json.dumps(obj, ensure_ascii=False).encode("utf-8"))


# ---------------------------------------------------------------------------
# コントローラーサーバー
# ---------------------------------------------------------------------------
class Session:
    def __init__(self, ws: WebSocket, peer: str):
        self.ws = ws
        self.peer = peer
        self.held: set[str] = set()
        self.moving = False
        self.last_seen = time.monotonic()


class ControllerServer:
    def __init__(self, backend: Backend, config: dict, token: str | None, streamer=None,
                 stream_error: str = ""):
        self.backend = backend
        self.config = config
        self.token = token
        self.sessions: set[Session] = set()
        self.streamer = streamer
        self.stream_error = stream_error
        self.admin = is_admin()
        self.win = GameWindow(
            config.get("game_window_titles",
                       ["ZenlessZoneZero", "ゼンレスゾーンゼロ", "Zenless Zone Zero", "绝区零"]),
            auto_focus=config.get("auto_focus", True) and backend.name != "dummy")
        self._status_t = 0.0

    def _known_actions(self) -> list[str]:
        key = "gamepad" if self.backend.name == "gamepad" else "keyboard"
        return sorted(self.config[key]["actions"])

    # ------------------------------------------------------------------ http
    async def handle_conn(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        peer = writer.get_extra_info("peername")
        peer = peer[0] if peer else "?"
        sock = writer.get_extra_info("socket")
        if sock is not None:
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
        try:
            try:
                raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
            except (asyncio.IncompleteReadError, asyncio.LimitOverrunError,
                    asyncio.TimeoutError, ConnectionError, OSError):
                return
            lines = raw.decode("latin-1").split("\r\n")
            parts = lines[0].split(" ")
            if len(parts) < 2:
                return
            method, target = parts[0], parts[1]
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            url = urlsplit(target)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}

            is_ws = "websocket" in headers.get("upgrade", "").lower()
            if url.path == "/ws" and is_ws:
                await self._websocket(reader, writer, headers, query, peer)
            elif url.path == "/video" and is_ws:
                await self._video(reader, writer, headers, query, peer)
            elif url.path == "/api/check":
                ok = not self.token or query.get("token") == self.token
                await self._respond(writer, 200 if ok else 403, b"ok" if ok else b"invalid token")
            elif method in ("GET", "HEAD"):
                await self._static(writer, url.path, method == "HEAD")
            else:
                await self._respond(writer, 405, b"method not allowed")
        except Exception:
            log.exception("接続処理でエラー")
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def _respond(self, writer, status: int, body: bytes,
                       ctype: str = "text/plain; charset=utf-8", head_only=False):
        reason = {200: "OK", 403: "Forbidden", 404: "Not Found",
                  405: "Method Not Allowed"}.get(status, "OK")
        hdr = (f"HTTP/1.1 {status} {reason}\r\nContent-Type: {ctype}\r\n"
               f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\n"
               "Connection: close\r\n\r\n").encode()
        writer.write(hdr + (b"" if head_only else body))
        try:
            await writer.drain()
        except (ConnectionError, OSError):
            pass

    async def _static(self, writer, path: str, head_only: bool):
        path = unquote(path)
        if path in ("", "/"):
            path = "/index.html"
        try:
            f = (WEB_DIR / path.lstrip("/")).resolve()
            f.relative_to(WEB_DIR)  # web/ の外は見せない
            if not f.is_file():
                raise FileNotFoundError
            body = f.read_bytes()
        except (ValueError, OSError):
            await self._respond(writer, 404, b"not found")
            return
        ctype = CONTENT_TYPES.get(f.suffix.lower()) or \
            mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        await self._respond(writer, 200, body, ctype, head_only)

    # ------------------------------------------------------------- websocket
    async def _accept_ws(self, reader, writer, headers, query, peer) -> WebSocket | None:
        if self.token and query.get("token") != self.token:
            log.warning("トークン不一致の接続を拒否しました: %s", peer)
            await self._respond(writer, 403, b"invalid token")
            return None
        key = headers.get("sec-websocket-key", "")
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
        writer.write((
            "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        await writer.drain()
        return WebSocket(reader, writer)

    async def _websocket(self, reader, writer, headers, query, peer):
        ws = await self._accept_ws(reader, writer, headers, query, peer)
        if ws is None:
            return
        s = Session(ws, peer)
        self.sessions.add(s)
        log.info("接続: %s (%d 台)", peer, len(self.sessions))
        await ws.send_json({"t": "hello", "backend": self.backend.name,
                            "actions": self._known_actions(),
                            "stream": self.streamer is not None,
                            "stream_error": self.stream_error})
        try:
            while True:
                text = await ws.recv_text()
                s.last_seen = time.monotonic()
                try:
                    await self._handle(s, json.loads(text))
                except Exception:  # 1 メッセージの失敗で切断しない
                    log.exception("メッセージ処理に失敗: %r", text[:200])
        except WebSocketClosed:
            pass
        finally:
            ws.closed = True
            self._release_session(s)
            self.sessions.discard(s)
            log.info("切断: %s (%d 台)", peer, len(self.sessions))

    # ----------------------------------------------------------------- video
    async def _video(self, reader, writer, headers, query, peer):
        ws = await self._accept_ws(reader, writer, headers, query, peer)
        if ws is None:
            return
        st = self.streamer
        if st is None:
            await ws.send_json({"t": "err", "msg": self.stream_error or "映像配信は無効です"})
            await ws._send_frame(0x8, b"")
            return
        queue: asyncio.Queue = asyncio.Queue()
        viewer = Viewer(asyncio.get_running_loop(), queue)
        log.info("映像の視聴開始: %s", peer)

        async def receiver():
            while True:
                try:
                    m = json.loads(await ws.recv_text())
                except (WebSocketClosed, ValueError):
                    return
                t = m.get("t")
                if t == "a":
                    st.ack(viewer)
                elif t == "q":
                    st.set_quality(m.get("quality"), m.get("height"))
                    codec = st.set_codec(viewer, m.get("codec", "jpeg"))
                    await ws.send_json({"t": "codec", "codec": codec,
                                        "encoder": st.h264.name if codec == "h264" and st.h264 else "jpeg"})
                elif t == "key":
                    st.request_key(viewer)

        async def stats():
            while True:
                await asyncio.sleep(2)
                await ws.send_json({"t": "stats", **{k: round(v, 1) for k, v in st.stats.items()}})

        await ws.send_json({"t": "info", "desc": st.describe(), "h264": st.h264 is not None})
        st.add_viewer(viewer)
        tasks = [asyncio.create_task(receiver()), asyncio.create_task(stats())]
        try:
            while not tasks[0].done() and not ws.closed:
                try:
                    fid, flags, data = await asyncio.wait_for(queue.get(), 1.0)
                except asyncio.TimeoutError:
                    continue
                if not (flags & 2):
                    # JPEG: 溜まっていたら最新だけ送る (捨てた分は確認済みにする)
                    while not queue.empty():
                        st.ack(viewer)
                        fid, flags, data = queue.get_nowait()
                await ws._send_frame(0x2, struct.pack("!IB", fid, flags) + data)
        except WebSocketClosed:
            pass
        finally:
            for t in tasks:
                t.cancel()
            st.remove_viewer(viewer)
            log.info("映像の視聴終了: %s", peer)

    async def _handle(self, s: Session, m) -> None:
        # 1 つのメッセージに複数の操作をまとめて送れる
        if isinstance(m, list):
            for item in m:
                await self._handle(s, item)
            return
        t = m.get("t")
        if t in ("d", "m", "c"):
            # 入力の前にゲームを前面に出す (前面に無いとキーが別のウィンドウに行く)
            self.win.ensure_focus()
        if t == "d":  # button down
            a = str(m["a"])
            s.held.add(a)
            self.backend.press(a)
        elif t == "u":  # button up
            a = str(m["a"])
            s.held.discard(a)
            self.backend.release(a)
        elif t == "m":  # move stick
            x, y = float(m["x"]), float(m["y"])
            s.moving = abs(x) > 1e-3 or abs(y) > 1e-3
            self.backend.move(_clamp(x), _clamp(y))
        elif t == "c":  # camera drag
            dx, dy = float(m["x"]), float(m["y"])
            if abs(dx) < 2000 and abs(dy) < 2000:
                self.backend.camera(dx, dy)
        elif t == "p":  # ping
            await s.ws.send_json({"t": "p", "n": m.get("n")})
        elif t == "r":  # release all (画面が非表示になった時など)
            self._release_session(s)

    def _release_session(self, s: Session) -> None:
        for a in list(s.held):
            self.backend.release(a)
        s.held.clear()
        if s.moving:
            self.backend.move(0.0, 0.0)
            s.moving = False

    # ---------------------------------------------------------------- ticker
    async def ticker(self):
        while True:
            await asyncio.sleep(1 / 60)
            try:
                self.backend.tick()
                now = time.monotonic()
                if self.sessions and now - self._status_t > 1.0:
                    self._status_t = now
                    st = {"t": "st", "admin": self.admin, **self.win.status()}
                    for s in list(self.sessions):
                        if not s.ws.closed:
                            asyncio.ensure_future(s.ws.send_json(st))
                for s in list(self.sessions):
                    if (s.held or s.moving) and now - s.last_seen > STALE_SECONDS:
                        log.warning("%s からの通信が途絶えたため入力を解除しました", s.peer)
                        self._release_session(s)
            except Exception:
                log.exception("tick error")

    async def serve(self, host: str, port: int):
        server = await asyncio.start_server(self.handle_conn, host, port)
        tick = asyncio.create_task(self.ticker())
        try:
            async with server:
                await server.serve_forever()
        finally:
            tick.cancel()
            self.backend.release_all()


def _clamp(v: float) -> float:
    return max(-1.0, min(1.0, v))


def lan_addresses() -> list[str]:
    addrs: list[str] = []
    try:  # 既定ルートの送信元アドレス (実際にパケットは送らない)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect(("10.255.255.255", 1))
            addrs.append(sk.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in addrs:
                addrs.append(ip)
    except OSError:
        pass
    return addrs or ["127.0.0.1"]


def print_qr(url: str) -> None:
    try:
        import qrcode  # 任意 (pip install qrcode)
        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.make(fit=True)
        qr.print_ascii(invert=True)
    except Exception:
        pass  # QR コードは無くても動く


TOKEN_FILE = ROOT / ".token"


def load_or_create_token() -> str:
    """トークンを .token ファイルに保存して使い回す.
    (起動のたびに変わるとスマホのブックマークやホーム画面から開けなくなるため)
    変えたいときは .token を削除する."""
    try:
        t = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if t:
            return t
    except OSError:
        pass
    t = secrets.token_urlsafe(6)
    try:
        TOKEN_FILE.write_text(t, encoding="utf-8")
    except OSError as e:
        log.warning("トークンを保存できません (%s)。起動のたびに URL が変わります", e)
    return t


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ZZZ Smart Controller server")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    ap.add_argument("--backend", choices=["keyboard", "gamepad", "dummy"])
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--no-token", action="store_true",
                    help="接続トークンを無効化する (信頼できるネットワークのみ)")
    ap.add_argument("--no-stream", action="store_true", help="映像配信を使わない")
    ap.add_argument("--test-pattern", action="store_true",
                    help="画面の代わりにテスト映像を配信する (動作確認用)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("asyncio").setLevel(logging.WARNING)

    if sys.version_info < (3, 8):
        log.error("Python 3.8 以上が必要です (現在: %s)", sys.version.split()[0])
        return 1

    try:
        with open(args.config, encoding="utf-8-sig") as f:
            config = json.load(f)
    except FileNotFoundError:
        log.error("設定ファイルが見つかりません: %s", args.config)
        return 1
    except json.JSONDecodeError as e:
        log.error("config.json の書き方に誤りがあります (%d 行目 %d 文字目): %s",
                  e.lineno, e.colno, e.msg)
        return 1

    backend_name = args.backend or config.get("backend", "keyboard")
    host = args.host or config.get("host", "0.0.0.0")
    port = args.port or int(config.get("port", 8765))

    try:
        backend = create_backend(backend_name, config)
    except Exception as e:
        log.error("バックエンド %s を初期化できません: %s", backend_name, e)
        return 1

    use_token = config.get("require_token", True) and not args.no_token
    token = (config.get("token") or load_or_create_token()) if use_token else None

    streamer, stream_error = None, ""
    scfg = config.get("stream", {})
    if args.no_stream:
        scfg = {**scfg, "enabled": False}
    if args.test_pattern:
        scfg = {**scfg, "enabled": True, "capture": "test"}
    if scfg.get("enabled", True):
        if ScreenStreamer is None:
            stream_error = "stream.py を読み込めません"
        else:
            try:
                streamer = ScreenStreamer(scfg)
                streamer.start()
                log.info("映像配信: 有効 (%s)", streamer.describe())
            except Exception as e:
                streamer = None
                stream_error = str(e)
                missing = isinstance(e, StreamUnavailable) or isinstance(e, ImportError)
                log.warning("映像配信は無効です: %s", e)
                if missing:
                    log.warning("  → 映像を映すには install_stream.bat を実行してください "
                                "(コントローラーはこのまま使えます)")
    else:
        stream_error = "config.json で映像配信が無効になっています"

    server = ControllerServer(backend, config, token, streamer, stream_error)
    if not server.admin:
        log.warning("!" * 50)
        log.warning("管理者として実行されていません。ゲームに操作が届きません。")
        log.warning("start.bat を右クリック →「管理者として実行」で起動し直してください。")
        log.warning("!" * 50)
    print()
    print("=" * 60)
    print(f" ZZZ Smart Controller  (backend: {backend.name})")
    print(" スマホを PC と同じ Wi-Fi に接続し, 下の URL を開いてください")
    urls = []
    q = f"?token={token}" if token else ""
    for ip in lan_addresses():
        url = f"http://{ip}:{port}/{q}"
        urls.append(url)
        print("   ", url)
    print(" USB 接続 (Android, usb_android.bat 実行後):")
    print(f"    http://localhost:{port}/{q}")
    print("=" * 60)
    if urls:
        print_qr(urls[0])
    print(" このウィンドウを閉じるか Ctrl+C で終了")
    print(flush=True)

    try:
        asyncio.run(server.serve(host, port))
    except KeyboardInterrupt:
        pass
    except OSError as e:
        if getattr(e, "errno", None) in (98, 10048) or getattr(e, "winerror", None) == 10048:
            log.error("ポート %d は既に使われています。サーバーを二重に起動していないか確認するか, "
                      "config.json の port を変更してください。", port)
        else:
            log.error("サーバーを起動できません: %s", e)
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc()
        sys.exit(1)
