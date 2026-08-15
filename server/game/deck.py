import random
from typing import List

RANKS = ['2', '3', '4', '5', '6', '7', '8', '9', 'T', 'J', 'Q', 'K', 'A']
SUITS = ['s', 'h', 'd', 'c']

_RANK_DISPLAY = {
    '2': '2', '3': '3', '4': '4', '5': '5', '6': '6',
    '7': '7', '8': '8', '9': '9', 'T': '10',
    'J': 'J', 'Q': 'Q', 'K': 'K', 'A': 'A',
}
_SUIT_DISPLAY = {'s': '♠', 'h': '♥', 'd': '♦', 'c': '♣'}


class Deck:
    def __init__(self):
        self.cards: List[str] = [r + s for r in RANKS for s in SUITS]
        self.index: int = 0

    def shuffle(self):
        random.shuffle(self.cards)
        self.index = 0

    def deal(self, n: int = 1) -> List[str]:
        if self.index + n > len(self.cards):
            raise RuntimeError("牌堆已空，无法继续发牌")
        cards = self.cards[self.index: self.index + n]
        self.index += n
        return cards

    @staticmethod
    def card_str(card: str) -> str:
        """'As' → 'A♠'"""
        return f"{_RANK_DISPLAY.get(card[:-1], card[:-1])}{_SUIT_DISPLAY.get(card[-1], card[-1])}"

    @staticmethod
    def cards_str(cards: List[str]) -> str:
        return ' '.join(Deck.card_str(c) for c in cards)