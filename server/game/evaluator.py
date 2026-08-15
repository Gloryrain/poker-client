from itertools import combinations
from collections import Counter
from typing import List, Tuple, Any

RANK_VALUES = {
    '2': 2,  '3': 3,  '4': 4,  '5': 5,  '6': 6,
    '7': 7,  '8': 8,  '9': 9,  'T': 10,
    'J': 11, 'Q': 12, 'K': 13, 'A': 14,
}

HAND_NAMES = {
    9: '皇家同花顺 Royal Flush',
    8: '同花顺 Straight Flush',
    7: '四条 Four of a Kind',
    6: '葫芦 Full House',
    5: '同花 Flush',
    4: '顺子 Straight',
    3: '三条 Three of a Kind',
    2: '两对 Two Pair',
    1: '一对 One Pair',
    0: '高牌 High Card',
}


def _rv(card: str) -> int:
    return RANK_VALUES[card[:-1]]

def _suit(card: str) -> str:
    return card[-1]


def _eval5(cards: List[str]) -> Tuple[int, tuple]:
    """
    评估恰好 5 张牌。
    返回 (hand_rank, tiebreaker)，越大越好。
    hand_rank: 0=高牌 … 9=皇家同花顺
    """
    ranks = sorted([_rv(c) for c in cards], reverse=True)
    suits = [_suit(c) for c in cards]

    is_flush    = len(set(suits)) == 1
    is_straight = False
    straight_hi = 0

    if len(set(ranks)) == 5:
        if ranks[0] - ranks[4] == 4:
            is_straight = True
            straight_hi = ranks[0]
        elif ranks == [14, 5, 4, 3, 2]:   # 轮 A-2-3-4-5
            is_straight = True
            straight_hi = 5
            ranks = [5, 4, 3, 2, 1]

    cnt    = Counter(ranks)
    # 按 (出现次数 desc, 牌面值 desc) 排序，用于比牌
    groups = sorted(cnt.keys(), key=lambda r: (cnt[r], r), reverse=True)
    freqs  = sorted(cnt.values(), reverse=True)

    if is_flush and is_straight:
        if straight_hi == 14:
            return (9, (14, 13, 12, 11, 10))   # 皇家同花顺
        return (8, (straight_hi,))              # 普通同花顺

    if freqs[0] == 4:
        return (7, tuple(groups))              # 四条

    if freqs[0] == 3 and len(freqs) > 1 and freqs[1] == 2:
        return (6, tuple(groups))              # 葫芦

    if is_flush:
        return (5, tuple(ranks))               # 同花

    if is_straight:
        return (4, (straight_hi,))             # 顺子

    if freqs[0] == 3:
        return (3, tuple(groups))              # 三条

    if freqs[0] == 2 and len(freqs) > 1 and freqs[1] == 2:
        return (2, tuple(groups))              # 两对

    if freqs[0] == 2:
        return (1, tuple(groups))              # 一对

    return (0, tuple(ranks))                   # 高牌


def evaluate_best(hole: List[str], community: List[str]) -> Tuple[Tuple, str]:
    """
    从 hole + community 中找出最优 5 张牌。
    返回 (score_tuple, hand_name)，score 越高越好。
    """
    all_cards = hole + community
    if len(all_cards) < 5:
        rv = tuple(sorted([_rv(c) for c in all_cards], reverse=True))
        return (0, rv), HAND_NAMES[0]

    best: Tuple | None = None
    for combo in combinations(all_cards, 5):
        s = _eval5(list(combo))
        if best is None or s > best:
            best = s

    return best, HAND_NAMES[best[0]]


def compare_hands(
    players_and_cards: List[Tuple[Any, List[str], List[str]]]
) -> List[Tuple]:
    """
    players_and_cards: [(player, hole_cards, community_cards), ...]
    返回 [(player, score, hand_name), ...] 仅包含赢家（split pot 时多个）。
    """
    results = []
    for player, hole, community in players_and_cards:
        score, name = evaluate_best(hole, community)
        results.append((player, score, name))

    best = max(r[1] for r in results)
    return [r for r in results if r[1] == best]