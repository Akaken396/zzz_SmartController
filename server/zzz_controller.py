"""ZZZ Smart Controller - PC 側サーバー.

スマートフォンのブラウザでタッチコントローラー画面を開き,
WebSocket 経由で受け取った操作を PC のキーボード/マウス入力
(または仮想 Xbox コントローラー) に変換する.

    python server/zzz_controller.py              # config.json の設定で起動
    python server/zzz_controller.py --backend dummy   # 入力を送らず動作確認だけ
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import secrets
import socket
import sys
import time
from pathlib import Path

from aiohttp import WSMsgType, web

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backends import Backend, create_backend  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DEFAULT_CONFIG = ROOT / "config.json"

log = logging.getLogger("zzz")

# 通信が途絶えたとみなすまでの秒数 (押しっぱなし防止)
STALE_SECONDS = 1.5


class Session:
    def __init__(self, ws: web.WebSocketResponse, peer: str):
        self.ws = ws
        self.peer = peer
        self.held: set[str] = set()
        self.moving = False
        self.last_seen = time.monotonic()


class ControllerServer:
    def __init__(self, backend: Backend, config: dict, token: str | None):
        self.backend = backend
        self.config = config
        self.token = token
        self.sessions: set[Session] = set()

    # ------------------------------------------------------------------ http
    def make_app(self) -> web.Application:
        app = web.Application(middlewares=[self._no_cache])
        app.router.add_get("/", self.index)
        app.router.add_get("/ws", self.websocket)
        app.router.add_get("/api/info", self.info)
        app.router.add_static("/", WEB_DIR, show_index=False)
        app.on_startup.append(self._start_ticker)
        app.on_cleanup.append(self._stop_ticker)
        return app

    @web.middleware
    async def _no_cache(self, request, handler):
        resp = await handler(request)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    async def index(self, request: web.Request):
        return web.FileResponse(WEB_DIR / "index.html")

    async def info(self, request: web.Request):
        return web.json_response({
            "backend": self.backend.name,
            "actions": sorted(self._known_actions()),
        })

    def _known_actions(self) -> set[str]:
        key = "keyboard" if self.backend.name != "gamepad" else "gamepad"
        return set(self.config[key]["actions"])

    # ------------------------------------------------------------- websocket
    async def websocket(self, request: web.Request):
        if self.token and request.query.get("token") != self.token:
            log.warning("トークン不一致の接続を拒否しました: %s", request.remote)
            raise web.HTTPForbidden(text="invalid token")

        ws = web.WebSocketResponse(heartbeat=5.0, max_msg_size=64 * 1024)
        await ws.prepare(request)
        s = Session(ws, request.remote or "?")
        self.sessions.add(s)
        log.info("接続: %s (%d 台)", s.peer, len(self.sessions))
        await ws.send_json({"t": "hello", "backend": self.backend.name,
                            "actions": sorted(self._known_actions())})
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    s.last_seen = time.monotonic()
                    try:
                        self._handle(s, json.loads(msg.data))
                    except Exception:  # 1 メッセージの失敗で切断しない
                        log.exception("メッセージ処理に失敗: %r", msg.data[:200])
                elif msg.type == WSMsgType.ERROR:
                    break
        finally:
            self._release_session(s)
            self.sessions.discard(s)
            log.info("切断: %s (%d 台)", s.peer, len(self.sessions))
        return ws

    def _handle(self, s: Session, m) -> None:
        # 1 つの WebSocket フレームに複数メッセージをまとめて送れる
        if isinstance(m, list):
            for item in m:
                self._handle(s, item)
            return
        t = m.get("t")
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
            if not s.ws.closed:
                asyncio.ensure_future(s.ws.send_json({"t": "p", "n": m.get("n")}))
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
    async def _start_ticker(self, app):
        app["ticker"] = asyncio.create_task(self._ticker())

    async def _stop_ticker(self, app):
        app["ticker"].cancel()
        self.backend.release_all()

    async def _ticker(self):
        while True:
            await asyncio.sleep(1 / 60)
            try:
                self.backend.tick()
                now = time.monotonic()
                for s in list(self.sessions):
                    if (s.held or s.moving) and now - s.last_seen > STALE_SECONDS:
                        log.warning("%s からの通信が途絶えたため入力を解除しました", s.peer)
                        self._release_session(s)
            except Exception:
                log.exception("tick error")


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
        import qrcode  # 任意依存
    except ImportError:
        print("  (pip install qrcode で QR コードを表示できます)")
        return
    qr = qrcode.QRCode(border=1)
    qr.add_data(url)
    qr.make(fit=True)
    qr.print_ascii(invert=True)


def load_config(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="ZZZ Smart Controller server")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    ap.add_argument("--backend", choices=["keyboard", "gamepad", "dummy"])
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--no-token", action="store_true",
                    help="接続トークンを無効化する (信頼できるネットワークのみ)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)

    config = load_config(args.config)
    backend_name = args.backend or config.get("backend", "keyboard")
    host = args.host or config.get("host", "0.0.0.0")
    port = args.port or int(config.get("port", 8765))

    try:
        backend = create_backend(backend_name, config)
    except Exception as e:
        log.error("バックエンド %s を初期化できません: %s", backend_name, e)
        sys.exit(1)

    use_token = config.get("require_token", True) and not args.no_token
    token = (config.get("token") or secrets.token_urlsafe(6)) if use_token else None

    server = ControllerServer(backend, config, token)
    print()
    print("=" * 60)
    print(f" ZZZ Smart Controller  (backend: {backend.name})")
    print(" スマホを PC と同じ Wi-Fi に接続し, 下の URL を開いてください")
    urls = []
    for ip in lan_addresses():
        url = f"http://{ip}:{port}/" + (f"?token={token}" if token else "")
        urls.append(url)
        print("   ", url)
    print("=" * 60)
    if urls:
        print_qr(urls[0])
    print(" Ctrl+C で終了")
    print()

    web.run_app(server.make_app(), host=host, port=port, print=None)


if __name__ == "__main__":
    main()
