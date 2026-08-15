import asyncio
import json
import os
import threading
import ssl
from http import HTTPStatus
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

import websockets

from room_manager import RoomManager
from protocol     import s_error
import config

# ── Static file server (frontend/) on port 8080 ───────────────
_FRONTEND_DIR = os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'frontend')
)


class _StaticHandler(SimpleHTTPRequestHandler):
    # HTTP/1.1：FRP 代理 keep-alive 兼容，响应含 Content-Length，不会挂起
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=_FRONTEND_DIR, **kwargs)

    def log_message(self, fmt, *args):
        pass  # suppress access logs

    def end_headers(self):
        self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
        self.send_header('Pragma', 'no-cache')
        self.send_header('Expires', '0')
        super().end_headers()

    def do_GET(self):
        if self.path == '/':
            self.path = '/index.html'
        return super().do_GET()


class _ReuseHTTPServer(ThreadingHTTPServer):
    # 多线程：FRP 健康探测与实际请求并发处理，不阻塞
    # allow_reuse_address：快速重启不报 WSAEADDRINUSE
    allow_reuse_address = True


def _start_http(ready_event: threading.Event):
    if not os.path.isdir(_FRONTEND_DIR):
        print(f"✗ HTTP 服务器错误: 前端目录不存在 → {_FRONTEND_DIR}")
        ready_event.set()
        return
    try:
        httpd = _ReuseHTTPServer(('0.0.0.0', config.HTTP_PORT), _StaticHandler)
        ready_event.set()   # 绑定成功，通知主线程
        print(f"✓ HTTP 服务器启动在 0.0.0.0:{config.HTTP_PORT}  →  {_FRONTEND_DIR}")
        httpd.serve_forever()
    except Exception as e:
        print(f"✗ HTTP 服务器启动失败（端口 {config.HTTP_PORT} 被占用？）: {e}")
        ready_event.set()


# ── WebSocket 健康检查（供 Render 等云平台探活）───────────────
async def _health_check(connection, request):
    """HTTP 健康检查（Render 探活）；WebSocket 升级请求直接放行"""
    # WebSocket 升级请求带 Upgrade: websocket 头，不能拦截，必须返回 None
    if request.headers.get('Upgrade', '').lower() == 'websocket':
        return None
    # 普通 HTTP GET → 返回 200，让 Render 健康检查通过
    if request.path in ('/', '/health', '/healthz'):
        return connection.respond(
            HTTPStatus.OK,
            "Texas Hold'em Server OK\n"
        )


manager = RoomManager()


async def handle_client(websocket):
    player = None
    addr   = websocket.remote_address
    print(f"[连接] {addr}")

    try:
        async for raw in websocket:
            # 解析 JSON
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send(json.dumps(
                    s_error("消息格式错误，请发送 JSON"), ensure_ascii=False
                ))
                continue

            t = msg.get("type", "")

            # ── join ──────────────────────────────────────────────
            if t == "join":
                if player:
                    await player.send(s_error("你已在房间中，无需重复加入"))
                    continue
                try:
                    chips_val = int(msg.get("chips", 0))
                except (ValueError, TypeError):
                    chips_val = 0
                player = await manager.join(
                    websocket,
                    msg.get("room_id", "1"),
                    msg.get("player_name", "匿名"),
                    chips_val,
                )

            # ── add_bot ───────────────────────────────────────────
            elif t == "add_bot":
                if player and player.room:
                    difficulty = msg.get("difficulty", "easy")
                    if difficulty not in ("easy", "medium", "hard"):
                        await player.send(s_error("难度只能是 easy / medium / hard"))
                    else:
                        ok = await manager.add_bot(player.room.room_id, difficulty)
                        if not ok:
                            await player.send(s_error("添加 Bot 失败（房间已满？）"))
                else:
                    await websocket.send(json.dumps(s_error("请先加入房间"), ensure_ascii=False))

            # ── start ─────────────────────────────────────────────
            elif t == "start":
                if player and player.room:
                    asyncio.create_task(player.room.start_game())
                else:
                    await websocket.send(json.dumps(s_error("请先加入房间"), ensure_ascii=False))

            # ── action ────────────────────────────────────────────
            elif t == "action":
                if player and player.room:
                    try:
                        amount_val = int(msg.get("amount", 0))
                    except (ValueError, TypeError):
                        amount_val = 0
                    asyncio.create_task(
                        player.room.handle_action(
                            player,
                            msg.get("action", ""),
                            amount_val,
                        )
                    )
                else:
                    await websocket.send(json.dumps(s_error("请先加入房间"), ensure_ascii=False))

            # ── ready ─────────────────────────────────────────────
            elif t == "ready":
                if player and player.room:
                    asyncio.create_task(player.room.handle_ready(player))
                else:
                    await websocket.send(json.dumps(s_error("请先加入房间"), ensure_ascii=False))

            # ── chat ──────────────────────────────────────────────
            elif t == "chat":
                if player and player.room:
                    from protocol import s_chat
                    text = str(msg.get("message", ""))[:200]
                    await player.room.broadcast(s_chat(player.name, text))

            else:
                await websocket.send(json.dumps(
                    s_error(f"未知消息类型: {t}"), ensure_ascii=False
                ))

    except websockets.exceptions.ConnectionClosed:
        pass
    except Exception as e:
        print(f"[错误] {addr}: {e}")
    finally:
        name = player.name if player else str(addr)
        print(f"[断开] {name}")
        if player:
            if player.room and not player.is_spectator:
                asyncio.create_task(
                    player.room.handle_action(player, "fold")
                )
            await manager.leave(player)


async def main():
    # ── HTTP 文件服务（本地运行时提供前端页面）──────────────────
    if config.SERVE_FRONTEND:
        http_ready = threading.Event()
        t = threading.Thread(target=_start_http, args=(http_ready,), daemon=True)
        t.start()
        http_ready.wait(timeout=3)
    else:
        print("ℹ️  HTTP 文件服务已禁用（前端在 GitHub Pages）")

    # ── SSL（本地/FRP 场景通常不需要，云平台在边缘终止 SSL）──────
    ssl_context = None
    ws_proto = "ws"

    if config.USE_SSL:
        cert_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cert.pem')
        key_path  = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'key.pem')
        if os.path.exists(cert_path) and os.path.exists(key_path):
            try:
                ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ssl_context.load_cert_chain(cert_path, key_path)
                ws_proto = "wss"
                print("✓ WebSocket SSL 已启用")
            except Exception as e:
                print(f"⚠ WebSocket SSL 启用失败: {e}")
        else:
            print("⚠ USE_SSL=True 但未找到 cert.pem/key.pem，使用普通 ws://")

    print("╔══════════════════════════════════════════╗")
    print("║  🃏  Texas Hold'em Server  (Python)       ║")
    print(f"║  WebSocket : {ws_proto}://0.0.0.0:{config.PORT:<5}              ║")
    if config.SERVE_FRONTEND:
        print(f"║  网页前端  : http://localhost:{config.HTTP_PORT}              ║")
    print("║  Ctrl+C 停止服务                         ║")
    print("╚══════════════════════════════════════════╝\n")

    # 云平台部署时加入 process_request 以响应健康检查
    serve_kwargs = dict(ssl=ssl_context)
    if not config.SERVE_FRONTEND:
        serve_kwargs['process_request'] = _health_check

    async with websockets.serve(handle_client, config.HOST, config.PORT, **serve_kwargs):
        await asyncio.Future()   # 永久运行


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n服务器已停止")
