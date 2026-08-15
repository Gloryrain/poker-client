import json
from typing import List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from game.bot import Bot
    from room import Room


class _MockWS:
    """Bot 专用的假 WebSocket，丢弃所有发出的消息"""
    async def send(self, _data: str):
        pass


class Player:
    _counter = 0

    def __init__(self, ws, name: str, chips: int):
        Player._counter += 1
        self.player_id: str     = f"p{Player._counter}"
        self.ws                 = ws
        self.name: str          = name
        self.chips: int         = chips

        # 每手牌重置
        self.hole_cards: List[str] = []
        self.current_bet: int   = 0   # 本轮已下注额
        self.total_bet: int     = 0   # 本手总下注额
        self.folded: bool       = False
        self.all_in: bool       = False

        # 关联
        self.room: Optional['Room'] = None
        self.is_bot: bool           = False
        self.bot: Optional['Bot']   = None
        self.is_spectator: bool     = False  # 是否为观战者

    # ── 网络 ──────────────────────────────────────────────────────

    async def send(self, data: dict):
        if self.is_bot:
            return
        try:
            await self.ws.send(json.dumps(data, ensure_ascii=False))
        except Exception:
            pass

    async def send_error(self, msg: str):
        from protocol import s_error
        await self.send(s_error(msg))

    # ── 状态重置 ─────────────────────────────────────────────────

    def reset_for_hand(self):
        self.hole_cards  = []
        self.current_bet = 0
        self.total_bet   = 0
        self.folded      = False
        self.all_in      = False

    def reset_for_round(self):
        """每轮下注前清零本轮下注额"""
        self.current_bet = 0

    # ── 序列化 ───────────────────────────────────────────────────

    def to_dict(self, reveal: bool = False) -> dict:
        return {
            "id":          self.player_id,
            "name":        self.name,
            "chips":       self.chips,
            "current_bet": self.current_bet,
            "folded":      self.folded,
            "all_in":      self.all_in,
            "is_bot":      self.is_bot,
            "cards":       self.hole_cards if reveal else (
                ["??", "??"] if self.hole_cards else []
            ),
        }

    # ── 工厂方法 ─────────────────────────────────────────────────

    @classmethod
    def create_bot(cls, name: str, difficulty: str, chips: int) -> 'Player':
        from game.bot import Bot
        p = cls(_MockWS(), name, chips)
        p.is_bot = True
        p.bot    = Bot(difficulty)
        return p

    def __repr__(self):
        return f"Player({self.name}, chips={self.chips}, folded={self.folded})"