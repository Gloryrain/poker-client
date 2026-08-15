import asyncio
from typing import Dict, Optional

from room    import Room
from player  import Player
from protocol import s_room_info, s_error
import config


class RoomManager:
    """全局房间管理器（单例），线程安全（asyncio 锁）"""

    def __init__(self):
        self.rooms: Dict[str, Room] = {}
        self._lock = asyncio.Lock()

    # ── 房间操作 ───────────────────────────────────────────────────

    async def get_or_create(self, room_id: str) -> Room:
        async with self._lock:
            if room_id not in self.rooms:
                self.rooms[room_id] = Room(room_id)
            return self.rooms[room_id]

    async def join(self, ws, room_id: str, player_name: str, chips: int = 0) -> Optional[Player]:
        chips  = chips if chips >= 100 else config.DEFAULT_CHIPS
        room   = await self.get_or_create(room_id)

        # 检测是否需要刷新房间（全是机器人）
        humans = [p for p in room.players if not p.is_bot]
        if not humans and room.player_count() > 0:
            # 房间里全是机器人，刷新房间
            async with self._lock:
                self.rooms.pop(room.room_id, None)
            room = await self.get_or_create(room_id)

        player = Player(ws, player_name, chips)

        # 检查房间是否已满且有游戏进行中
        from room import Phase
        if room.player_count() >= room.max_players and room.phase not in (Phase.WAITING, Phase.SHOWDOWN):
            # 作为观战者加入
            player.is_spectator = True
            room.spectators.append(player)
            player.room = room
            try:
                await player.send(s_room_info(
                    room_id      = room.room_id,
                    players      = [p.to_dict() for p in room.players],
                    phase        = room.phase.value,
                    max_players  = room.max_players,
                    small_blind  = room.small_blind,
                    big_blind    = room.big_blind,
                ))
                from protocol import s_spectator
                await player.send(s_spectator(
                    game_in_progress=True,
                    phase=room.phase.value,
                    community_cards=room.community_cards,
                    pot=room.pot,
                ))
                await room.log(f"👀 {player.name} 作为观战者加入房间")
            except Exception as e:
                print(f"[错误] 观战者加入失败: {e}")
                room.spectators.remove(player)
                return None
            return player

        if not room.add_player(player):
            await player.send(s_error("房间已满"))
            return None

        # 私发房间信息
        await player.send(s_room_info(
            room_id      = room.room_id,
            players      = [p.to_dict() for p in room.players],
            phase        = room.phase.value,
            max_players  = room.max_players,
            small_blind  = room.small_blind,
            big_blind    = room.big_blind,
        ))
        await room.log(
            f"👤 {player.name} 加入房间 {room_id}"
            f"（{room.player_count()}/{room.max_players} 人）"
        )
        return player

    async def leave(self, player: Player):
        room = player.room
        if not room:
            return

        if player.is_spectator:
            if player in room.spectators:
                room.spectators.remove(player)
                await room.log(f"👀 {player.name} 停止观战")
        else:
            room.remove_player(player)
            await room.log(f"👤 {player.name} 离开了房间")

        # 如果房间没有人了，清除房间
        if room.player_count() == 0 and len(room.spectators) == 0:
            async with self._lock:
                self.rooms.pop(room.room_id, None)

    async def add_bot(self, room_id: str, difficulty: str = "easy") -> bool:
        room    = await self.get_or_create(room_id)
        bot_num = sum(1 for p in room.players if p.is_bot) + 1
        name    = f"Bot{bot_num}·{difficulty}"
        bot     = Player.create_bot(name, difficulty, config.DEFAULT_CHIPS)

        if not room.add_player(bot):
            return False
        await room.log(f"🤖 {name} 加入房间（难度: {difficulty}）")
        return True

    # ── 查询 ───────────────────────────────────────────────────────

    def all_rooms(self) -> list:
        return [r.to_dict() for r in self.rooms.values()]