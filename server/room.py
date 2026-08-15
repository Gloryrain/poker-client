import asyncio
from enum import Enum
from typing import List, Optional, TYPE_CHECKING

from game.deck     import Deck
from game.evaluator import compare_hands, evaluate_best
from protocol      import (
    s_log, s_state, s_your_turn, s_hole_cards,
    s_showdown, s_game_over, s_room_info, s_error, s_ready_wait,
)
import config

if TYPE_CHECKING:
    from player import Player


class Phase(Enum):
    WAITING  = "waiting"
    PREFLOP  = "preflop"
    FLOP     = "flop"
    TURN     = "turn"
    RIVER    = "river"
    SHOWDOWN = "showdown"

_PHASE_ORDER = [Phase.PREFLOP, Phase.FLOP, Phase.TURN, Phase.RIVER, Phase.SHOWDOWN]


class Room:
    """
    核心状态机。

    action_queue : 当前轮次还需行动的玩家下标列表（有序）。
    加注后调用 _requeue_after_raise() 重建队列。
    队列耗尽 → 进入下一阶段。
    """

    def __init__(
        self,
        room_id: str,
        small_blind: int = config.DEFAULT_SMALL_BLIND,
        big_blind:   int = config.DEFAULT_BIG_BLIND,
        max_players: int = config.DEFAULT_MAX_PLAYERS,
    ):
        self.room_id      = room_id
        self.small_blind  = small_blind
        self.big_blind    = big_blind
        self.max_players  = max_players

        self.players:          List['Player'] = []
        self.phase:            Phase          = Phase.WAITING
        self.deck:             Optional[Deck] = None
        self.community_cards:  List[str]      = []
        self.pot:              int            = 0
        self.current_bet:      int            = 0   # 本轮桌面最高下注额
        self.hand_number:      int            = 0
        self.dealer_idx:       int            = 0
        self.sb_idx:           int            = 0
        self.bb_idx:           int            = 0

        self.action_queue:     List[int]      = []  # players 列表中的下标
        self.current_player_idx: int          = 0

        self.spectators:    List['Player']  = []  # 观战者列表

        self._lock         = asyncio.Lock()
        self._ready_set:   set              = set()   # 已投票"准备"的 player_id
        self._ready_event: asyncio.Event    = asyncio.Event()
        self._ready_event.set()   # 初始置位，不阻塞

    # ═══════════════════════════════════════════════════════════════
    # 玩家管理
    # ═══════════════════════════════════════════════════════════════

    def add_player(self, player: 'Player') -> bool:
        if len(self.players) >= self.max_players:
            return False
        self.players.append(player)
        player.room = self
        return True

    def remove_player(self, player: 'Player'):
        if player in self.players:
            # 若正在牌局中，自动弃牌
            if self.phase not in (Phase.WAITING, Phase.SHOWDOWN):
                player.folded = True
            self.players.remove(player)
            player.room = None
            # 若正在等待准备投票，检查剩余人类是否全部已就绪
            humans = [p for p in self.players if not p.is_bot]
            if not humans or all(p.player_id in self._ready_set for p in humans):
                self._ready_event.set()

    def player_count(self) -> int:
        return len(self.players)

    # ═══════════════════════════════════════════════════════════════
    # 广播
    # ═══════════════════════════════════════════════════════════════

    async def broadcast(self, data: dict, exclude: Optional['Player'] = None):
        for p in self.players:
            if p != exclude:
                await p.send(data)
        # 也广播给观战者
        dead_spectators = []
        for s in self.spectators:
            if s != exclude:
                try:
                    await s.send(data)
                except Exception:
                    # 如果观战者的连接已断开，标记待移除
                    dead_spectators.append(s)
        # 清理断开连接的观战者
        for s in dead_spectators:
            if s in self.spectators:
                self.spectators.remove(s)

    async def log(self, text: str):
        await self.broadcast(s_log(text))

    async def broadcast_state(self):
        cur_name = ""
        if self.action_queue:
            idx = self.action_queue[0]
            if 0 <= idx < len(self.players):
                cur_name = self.players[idx].name

        n = len(self.players)
        dealer_name = self.players[self.dealer_idx].name if n else ""
        sb_name     = self.players[self.sb_idx].name     if n else ""
        bb_name     = self.players[self.bb_idx].name     if n else ""

        await self.broadcast(s_state(
            phase            = self.phase.value,
            community_cards  = self.community_cards,
            pot              = self.pot,
            current_player   = cur_name,
            players          = [p.to_dict(reveal=False) for p in self.players],
            dealer           = dealer_name,
            sb_player        = sb_name,
            bb_player        = bb_name,
            hand_number      = self.hand_number,
        ))

    # ═══════════════════════════════════════════════════════════════
    # 游戏主流程
    # ═══════════════════════════════════════════════════════════════

    async def start_game(self):
        if len(self.players) < 2:
            await self.broadcast(s_error("至少需要 2 名玩家才能开始"))
            return
        if self.phase != Phase.WAITING:
            await self.broadcast(s_error("牌局正在进行中，请等待本局结束"))
            return

        self.hand_number += 1
        n = len(self.players)

        # 重置玩家
        for p in self.players:
            p.reset_for_hand()

        # 洗牌
        self.deck = Deck()
        self.deck.shuffle()
        self.community_cards = []
        self.pot         = 0
        self.current_bet = 0

        # 旋转庄家
        if self.hand_number > 1:
            self.dealer_idx = (self.dealer_idx + 1) % n

        # 盲注位
        if n == 2:   # heads-up: 庄家 = SB
            self.sb_idx = self.dealer_idx
            self.bb_idx = (self.dealer_idx + 1) % n
        else:
            self.sb_idx = (self.dealer_idx + 1) % n
            self.bb_idx = (self.dealer_idx + 2) % n

        dealer = self.players[self.dealer_idx]
        sb_p   = self.players[self.sb_idx]
        bb_p   = self.players[self.bb_idx]

        await self.log(f"\n{'═' * 46}")
        await self.log(
            f"🃏  第 {self.hand_number} 局 "
            f"| 庄家: {dealer.name} "
            f"| SB: {sb_p.name} "
            f"| BB: {bb_p.name}"
        )

        # 下盲注
        await self._post_blind(sb_p, self.small_blind, "小盲")
        await self._post_blind(bb_p, self.big_blind,   "大盲")
        self.current_bet = self.big_blind

        # 发底牌
        for p in self.players:
            p.hole_cards = self.deck.deal(2)
            if not p.is_bot:
                await p.send(s_hole_cards(p.hole_cards))
        await self.log("✉️   底牌已发出")

        # 翻牌前行动：从 UTG 开始（BB 之后），BB 最后行动（享有权利）
        self.phase = Phase.PREFLOP
        if n == 2:
            first_idx = self.sb_idx      # heads-up: SB/BTN 先行动
        else:
            first_idx = (self.bb_idx + 1) % n

        self._build_queue(first_idx)
        await self.broadcast_state()
        await self._do_prompt()

    async def _post_blind(self, player: 'Player', amount: int, label: str):
        actual = min(amount, player.chips)
        player.chips       -= actual
        player.current_bet  = actual
        player.total_bet   += actual
        self.pot           += actual
        if player.chips == 0:
            player.all_in = True
        await self.log(f"💰 {player.name} 下{label} {actual}")

    # ═══════════════════════════════════════════════════════════════
    # action_queue 管理
    # ═══════════════════════════════════════════════════════════════

    def _build_queue(self, first_idx: int):
        """
        从 first_idx 顺时针将所有可行动玩家加入队列（跳过弃牌/全押）。
        """
        n = len(self.players)
        self.action_queue = []
        for i in range(n):
            idx = (first_idx + i) % n
            p   = self.players[idx]
            if not p.folded and not p.all_in:
                self.action_queue.append(idx)

    def _requeue_after_raise(self, raiser_idx: int):
        """
        有人加注后，加注者之后所有可行动玩家重新入队。
        """
        n = len(self.players)
        self.action_queue = []
        for i in range(1, n):
            idx = (raiser_idx + i) % n
            p   = self.players[idx]
            if not p.folded and not p.all_in:
                self.action_queue.append(idx)

    # ═══════════════════════════════════════════════════════════════
    # 行动处理
    # ═══════════════════════════════════════════════════════════════

    async def _do_prompt(self):
        """提示队首玩家行动，或进入下一阶段"""
        # 跳过队列里已弃牌/全押的玩家（防御性处理）
        while self.action_queue:
            idx = self.action_queue[0]
            p   = self.players[idx]
            if p.folded or p.all_in:
                self.action_queue.pop(0)
            else:
                break

        if not self.action_queue:
            await self._next_phase()
            return

        idx    = self.action_queue[0]
        player = self.players[idx]
        self.current_player_idx = idx

        to_call   = max(0, self.current_bet - player.current_bet)
        to_call   = min(to_call, player.chips)
        min_raise = self.current_bet + self.big_blind   # 本轮最低加注总额

        valid = ["fold"]
        valid += ["check"] if to_call == 0 else ["call"]
        if player.chips > to_call:
            valid.append("raise")
        valid.append("all_in")

        if player.is_bot:
            await asyncio.sleep(config.BOT_THINK_TIME)
            action, amount = player.bot.decide(
                player.hole_cards,
                self.community_cards,
                self.pot,
                to_call,
                min_raise,
                player.chips,
                self.phase.value,
            )
            await self.handle_action(player, action, amount)
        else:
            await player.send(s_your_turn(valid, min_raise, to_call, self.pot))

    async def handle_action(self, player: 'Player', action: str, amount: int = 0):
        """
        处理来自客户端的玩家操作。
        amount 语义：raise 时为本轮希望达到的总下注额（服务器自动修正）。

        _follow 在锁内确定后续动作，锁释放后再执行，避免锁重入死锁：
          'prompt'        → 继续提示下一位玩家
          ('award', p)    → 无竞争直接结算
        """
        _follow = None

        async with self._lock:
            if self.phase in (Phase.WAITING, Phase.SHOWDOWN):
                return

            # 观战者不能行动
            if player.is_spectator:
                return

            # 验证是否轮到该玩家
            try:
                p_idx = self.players.index(player)
            except ValueError:
                return

            if not self.action_queue or self.action_queue[0] != p_idx:
                await player.send_error("还没轮到你")
                return

            to_call   = max(0, self.current_bet - player.current_bet)
            to_call   = min(to_call, player.chips)
            min_raise = self.current_bet + self.big_blind

            aggressive = False   # 是否发生了加注（需要重建队列）

            # ── fold ─────────────────────────────────────────────
            if action == "fold":
                player.folded = True
                await self.log(f"🗑️  {player.name} 弃牌")

            # ── check ────────────────────────────────────────────
            elif action == "check":
                if to_call > 0:
                    await player.send_error(f"不能过牌，需要跟注 {to_call}")
                    if player.is_bot:
                        action = "call"   # bot 回退为跟注，继续向下处理
                    else:
                        _follow = 'prompt'   # 重新提示同一玩家，不出队
                else:
                    await self.log(f"✅ {player.name} 过牌")

            # ── call / raise / all_in / unknown ──────────────────
            # 用独立 if（非 elif），使 check→call 变形能到达此分支
            if _follow is None and action == "call":
                call_amt = min(to_call, player.chips)
                player.chips       -= call_amt
                player.current_bet += call_amt
                player.total_bet   += call_amt
                self.pot           += call_amt
                if player.chips == 0:
                    player.all_in = True
                    await self.log(f"💥 {player.name} ALL-IN 跟注 {call_amt}")
                else:
                    await self.log(f"📞 {player.name} 跟注 {call_amt}")

            elif _follow is None and action == "raise":
                target = max(amount, min_raise)
                target = min(target, player.current_bet + player.chips)
                add    = target - player.current_bet

                if add <= 0:
                    call_amt = min(to_call, player.chips)
                    player.chips       -= call_amt
                    player.current_bet += call_amt
                    player.total_bet   += call_amt
                    self.pot           += call_amt
                    await self.log(f"📞 {player.name} 跟注 {call_amt}（加注额不足自动改为跟注）")
                else:
                    player.chips       -= add
                    player.current_bet  = target
                    player.total_bet   += add
                    self.pot           += add
                    self.current_bet    = target
                    aggressive          = True
                    if player.chips == 0:
                        player.all_in = True
                        await self.log(f"💥 {player.name} ALL-IN 加注至 {target}")
                    else:
                        await self.log(f"🔼 {player.name} 加注至 {target}（+{add}）")

            elif _follow is None and action == "all_in":
                add = player.chips
                player.current_bet += add
                player.total_bet   += add
                self.pot           += add
                player.chips        = 0
                player.all_in       = True
                if player.current_bet > self.current_bet:
                    self.current_bet = player.current_bet
                    aggressive       = True
                await self.log(f"💥 {player.name} ALL-IN {add}")

            elif _follow is None and action not in ("fold", "check"):
                await player.send_error(f"未知操作: {action}")
                _follow = 'prompt'   # 重新提示同一玩家

            # ── 出队 & 重建队列（仅合法行动后）────────────────────
            if _follow is None:
                acted_idx = self.action_queue.pop(0)
                if aggressive:
                    self._requeue_after_raise(acted_idx)

                await self.broadcast_state()

                active = [p for p in self.players if not p.folded]
                if len(active) == 1:
                    _follow = ('award', active[0])
                else:
                    _follow = 'prompt'

        # ── 锁外执行后续流程（避免锁重入死锁）──────────────────────
        if _follow == 'prompt':
            await self._do_prompt()
        elif _follow and _follow[0] == 'award':
            await self._award_uncontested(_follow[1])

    # ═══════════════════════════════════════════════════════════════
    # 阶段推进
    # ═══════════════════════════════════════════════════════════════

    async def _next_phase(self):
        # 重置本轮下注
        for p in self.players:
            p.reset_for_round()
        self.current_bet = 0

        cur = _PHASE_ORDER.index(self.phase)
        self.phase = _PHASE_ORDER[cur + 1]

        if self.phase == Phase.FLOP:
            self.community_cards = self.deck.deal(3)
            await self.log(f"\n🌊 翻牌: {Deck.cards_str(self.community_cards)}")

        elif self.phase == Phase.TURN:
            self.community_cards += self.deck.deal(1)
            await self.log(f"\n🔄 转牌: {Deck.card_str(self.community_cards[3])}")

        elif self.phase == Phase.RIVER:
            self.community_cards += self.deck.deal(1)
            await self.log(f"\n🌊 河牌: {Deck.card_str(self.community_cards[4])}")

        elif self.phase == Phase.SHOWDOWN:
            await self._showdown()
            return

        # 发完公共牌，确定行动顺序（庄家左边第一个活跃玩家）
        n     = len(self.players)
        first = None
        for i in range(1, n + 1):
            idx = (self.dealer_idx + i) % n
            if not self.players[idx].folded and not self.players[idx].all_in:
                first = idx
                break

        if first is None:
            # 所有人全押，发完剩余公共牌直接摊牌
            await self._run_out_board()
            return

        self._build_queue(first)
        await self.broadcast_state()
        await self._do_prompt()

    async def _run_out_board(self):
        """全员全押，快速发完公共牌"""
        while len(self.community_cards) < 5:
            card = self.deck.deal(1)
            self.community_cards += card
            if len(self.community_cards) == 3:
                await self.log(f"🌊 翻牌: {Deck.cards_str(self.community_cards)}")
            elif len(self.community_cards) == 4:
                await self.log(f"🔄 转牌: {Deck.card_str(self.community_cards[3])}")
            elif len(self.community_cards) == 5:
                await self.log(f"🌊 河牌: {Deck.card_str(self.community_cards[4])}")
        self.phase = Phase.RIVER   # 保证 _next_phase 走 SHOWDOWN
        await self._next_phase()

    # ═══════════════════════════════════════════════════════════════
    # 结算
    # ═══════════════════════════════════════════════════════════════

    async def _award_uncontested(self, winner: 'Player'):
        """只剩一人，无需摊牌直接赢底池"""
        winner.chips += self.pot
        await self.log(f"🏆 {winner.name} 赢得底池 {self.pot}（其余玩家均弃牌）")
        await self._end_hand()

    async def _showdown(self):
        active = [p for p in self.players if not p.folded]
        await self.log("\n🎰 ── 摊牌 ──")

        # 展示所有手牌
        all_hands: dict = {}
        for p in active:
            score, hand_name = evaluate_best(p.hole_cards, self.community_cards)
            all_hands[p.name] = {
                "cards":         p.hole_cards,
                "cards_display": Deck.cards_str(p.hole_cards),
                "hand_name":     hand_name,
            }
            await self.log(f"  {p.name}: {Deck.cards_str(p.hole_cards)} → {hand_name}")

        # 判定赢家
        players_data = [(p, p.hole_cards, self.community_cards) for p in active]
        winners      = compare_hands(players_data)
        split        = self.pot // len(winners)

        winner_info = []
        for w_player, _, w_hand in winners:
            w_player.chips += split
            winner_info.append({
                "name":    w_player.name,
                "hand":    w_hand,
                "pot_won": split,
            })
            await self.log(f"🏆 {w_player.name} 赢得 {split} 筹码（{w_hand}）")

        await self.broadcast(s_showdown(winner_info, all_hands, self.pot))
        await self._end_hand()

    async def _end_hand(self):
        self.phase = Phase.SHOWDOWN
        await self.broadcast_state()
        await asyncio.sleep(config.SHOWDOWN_DELAY)

        # 淘汰无筹码玩家
        broke = [p for p in list(self.players) if p.chips <= 0]
        for p in broke:
            await self.log(f"💸 {p.name} 筹码耗尽，退出游戏")
            self.remove_player(p)

        # 修正庄家下标越界
        if self.players:
            self.dealer_idx = self.dealer_idx % len(self.players)

        remaining = [p for p in self.players if p.chips > 0]
        if len(remaining) < 2:
            await self.log("🎮 游戏结束！")
            await self.broadcast(s_game_over("筹码耗尽，游戏结束"))
            self.phase = Phase.WAITING
            return

        # 等待所有人类玩家确认"准备"
        humans = [p for p in self.players if not p.is_bot]
        if humans:
            self._ready_set = set()
            self._ready_event.clear()
            await self._broadcast_ready_status()
            await self._ready_event.wait()
            # 等待结束后再检查一次是否还够人
            remaining = [p for p in self.players if p.chips > 0]
            if len(remaining) < 2:
                await self.log("🎮 游戏结束！")
                await self.broadcast(s_game_over("玩家不足，游戏结束"))
                self.phase = Phase.WAITING
                return
        else:
            await asyncio.sleep(config.NEXT_HAND_DELAY)

        self.phase = Phase.WAITING
        await self.start_game()

    async def _broadcast_ready_status(self):
        humans  = [p for p in self.players if not p.is_bot]
        ready   = [p.name for p in humans if p.player_id in self._ready_set]
        waiting = [p.name for p in humans if p.player_id not in self._ready_set]
        await self.broadcast(s_ready_wait(ready, waiting))

    async def handle_ready(self, player: 'Player'):
        """玩家确认准备好开始下一局"""
        if self.phase != Phase.SHOWDOWN:
            return
        self._ready_set.add(player.player_id)
        await self._broadcast_ready_status()
        humans = [p for p in self.players if not p.is_bot]
        if humans and all(p.player_id in self._ready_set for p in humans):
            self._ready_event.set()

    # ═══════════════════════════════════════════════════════════════
    # 工具
    # ═══════════════════════════════════════════════════════════════

    def to_dict(self) -> dict:
        return {
            "room_id":     self.room_id,
            "phase":       self.phase.value,
            "players":     [p.to_dict() for p in self.players],
            "max_players": self.max_players,
            "small_blind": self.small_blind,
            "big_blind":   self.big_blind,
            "pot":         self.pot,
            "hand_number": self.hand_number,
        }