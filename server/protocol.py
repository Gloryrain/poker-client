"""
消息协议定义
参考 ainilili/ratel PROTOCO_CN.md，改为 JSON + type 字段驱动

上行 (Client → Server):
  join      加入/创建房间
  start     请求开始游戏
  add_bot   向房间添加机器人
  action    玩家操作 fold/check/call/raise/all_in
  chat      聊天

下行 (Server → Client):
  room_info   房间当前信息（加入后私发）
  hole_cards  底牌（私发给当事人）
  state       牌局全局状态（广播）
  your_turn   轮到你了（私发）
  showdown    摊牌结果（广播）
  game_over   游戏结束
  log         文字日志（广播）
  chat        聊天转发
  error       错误提示
"""

# ── 下行消息构造函数 ─────────────────────────────────────────────

def s_room_info(room_id, players, phase, max_players, small_blind, big_blind) -> dict:
    return {
        "type": "room_info",
        "room_id": room_id,
        "players": players,
        "phase": phase,
        "max_players": max_players,
        "small_blind": small_blind,
        "big_blind": big_blind,
    }

def s_hole_cards(cards: list) -> dict:
    return {"type": "hole_cards", "cards": cards}

def s_state(
    phase, community_cards, pot, current_player,
    players, dealer, sb_player, bb_player, hand_number
) -> dict:
    return {
        "type": "state",
        "phase": phase,
        "community_cards": community_cards,
        "pot": pot,
        "current_player": current_player,
        "dealer": dealer,
        "sb": sb_player,
        "bb": bb_player,
        "hand_number": hand_number,
        "players": players,
    }

def s_your_turn(valid_actions: list, min_raise: int, to_call: int, pot: int) -> dict:
    return {
        "type": "your_turn",
        "valid_actions": valid_actions,
        "min_raise": min_raise,
        "to_call": to_call,
        "pot": pot,
    }

def s_showdown(winners: list, all_hands: dict, pot_total: int) -> dict:
    return {
        "type": "showdown",
        "winners": winners,
        "all_hands": all_hands,
        "pot_total": pot_total,
    }

def s_game_over(reason: str) -> dict:
    return {"type": "game_over", "reason": reason}

def s_log(text: str) -> dict:
    return {"type": "log", "text": text}

def s_error(message: str) -> dict:
    return {"type": "error", "message": message}

def s_chat(player_name: str, message: str) -> dict:
    return {"type": "chat", "player": player_name, "message": message}

def s_ready_wait(ready: list, waiting: list) -> dict:
    return {"type": "ready_wait", "ready": ready, "waiting": waiting}

def s_spectator(game_in_progress: bool, phase: str = "", community_cards: list = None, pot: int = 0) -> dict:
    return {
        "type": "spectator",
        "game_in_progress": game_in_progress,
        "phase": phase,
        "community_cards": community_cards or [],
        "pot": pot,
    }