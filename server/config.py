import os

# ── 服务器配置 ──────────────────────────────
HOST            = "0.0.0.0"
# Render 等云平台通过 PORT 环境变量分配端口；本地默认 8766
PORT            = int(os.environ.get('PORT', 8766))
HTTP_PORT       = int(os.environ.get('HTTP_PORT', 8080))

# 云端部署时前端已在 GitHub Pages，将此设为 false 跳过本地 HTTP 文件服务
# 本地运行保持 true（或不设该环境变量）
SERVE_FRONTEND  = os.environ.get('SERVE_FRONTEND', 'true').lower() != 'false'

# 设为 True 并在 server/ 目录下放置 cert.pem/key.pem 才启用 WSS
# Render / FRP SSL 终止场景保持 False
USE_SSL         = False

# ── 游戏默认参数 ────────────────────────────
DEFAULT_CHIPS       = 1000
DEFAULT_SMALL_BLIND = 50
DEFAULT_BIG_BLIND   = 100
DEFAULT_MAX_PLAYERS = 6

# ── 节奏控制 ────────────────────────────────
BOT_THINK_TIME      = 0.8   # Bot 思考延迟（秒）
SHOWDOWN_DELAY      = 2.5   # 摊牌展示时间（秒）
NEXT_HAND_DELAY     = 2.0   # 下一局开始延迟（秒）
