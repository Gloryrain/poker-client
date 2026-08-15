import random
from typing import List, Tuple
from .evaluator import evaluate_best


class Bot:
    """
    三档难度 AI Bot。

    decide() 返回 (action, amount)
      action : 'fold' | 'check' | 'call' | 'raise' | 'all_in'
      amount : raise 时表示本轮希望达到的总下注额（服务器会强制 min/max）
    """

    EASY   = 'easy'
    MEDIUM = 'medium'
    HARD   = 'hard'

    def __init__(self, difficulty: str = EASY):
        self.difficulty = difficulty

    # ── 公开接口 ──────────────────────────────────────────────────

    def decide(
        self,
        hole_cards: List[str],
        community_cards: List[str],
        pot: int,
        to_call: int,       # 跟注需要追加的筹码
        min_raise: int,     # 合法加注的最低总下注额
        chips: int,         # 玩家剩余筹码
        phase: str,
    ) -> Tuple[str, int]:

        if chips == 0:
            return 'check', 0

        score, _ = evaluate_best(hole_cards, community_cards)
        hr = score[0]   # 0–9

        if self.difficulty == self.EASY:
            return self._easy(hr, to_call, min_raise, chips, pot)
        if self.difficulty == self.MEDIUM:
            return self._medium(hr, to_call, min_raise, chips, pot)
        return self._hard(hr, to_call, min_raise, chips, pot, phase)

    # ── 内部策略 ──────────────────────────────────────────────────

    def _call_or_allin(self, to_call: int, chips: int) -> Tuple[str, int]:
        return ('all_in', 0) if to_call >= chips else ('call', 0)

    def _easy(self, hr, to_call, min_raise, chips, pot):
        if to_call == 0:
            if hr >= 3:
                return 'raise', min_raise
            return 'check', 0
        if hr >= 2 or random.random() < 0.25:
            return self._call_or_allin(to_call, chips)
        return 'fold', 0

    def _medium(self, hr, to_call, min_raise, chips, pot):
        if to_call == 0:
            if hr >= 4:
                return 'raise', int(min_raise + pot * 0.5)
            return 'check', 0

        pot_odds  = to_call / (pot + to_call + 1)
        strength  = hr / 9.0

        if strength > pot_odds + 0.1:
            if hr >= 5 and random.random() < 0.4:
                return 'raise', int(min_raise + pot * 0.6)
            return self._call_or_allin(to_call, chips)
        if strength > pot_odds - 0.05 or random.random() < 0.12:
            return self._call_or_allin(to_call, chips)
        return 'fold', 0

    def _hard(self, hr, to_call, min_raise, chips, pot, phase):
        if to_call == 0:
            if hr >= 6:
                return 'raise', int(min_raise + pot * 0.85)
            if hr >= 3 and random.random() < 0.65:
                return 'raise', int(min_raise + pot * 0.55)
            if random.random() < 0.20:            # 虚张声势
                return 'raise', int(min_raise + pot * 0.45)
            return 'check', 0

        pot_odds = to_call / (pot + to_call + 1)
        strength = hr / 9.0

        if hr >= 7:
            return 'raise', int(min_raise + pot * 0.9)
        if strength > pot_odds + 0.05:
            return self._call_or_allin(to_call, chips)
        if random.random() < 0.18:                # hero call
            return self._call_or_allin(to_call, chips)
        return 'fold', 0