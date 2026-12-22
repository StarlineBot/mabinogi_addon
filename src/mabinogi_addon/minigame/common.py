"""세 게임이 같이 쓰는 것 — 힌트 모양·조사·시간 글자."""
from __future__ import annotations

from dataclasses import dataclass, field

LEVELS = ("짧은 판", "쉬움", "보통")
SHORT, EASY, NORMAL = 0, 1, 2


class Cancelled(Exception):
    """판을 만드는 중에 창을 닫음."""


@dataclass
class Hint:
    """이유 한 줄 + 채울 칸. action: num(value) · line · x · seat · clear."""
    text: str
    cells: list
    action: str
    value: int = 0
    zone: list = field(default_factory=list)   # 밝게 보여 줄 칸
    dots: list = field(default_factory=list)   # 울타리: 짚어 줄 점
    guess: bool = False   # 힌트 규칙으로 설명할 수 없어 답을 알려 줌('여러 수를 내다봐야')


def _batchim(text: str) -> bool:
    last = text[-1:]
    if "가" <= last <= "힣":
        return (ord(last) - 0xAC00) % 28 > 0
    return last in "013678" or text.endswith(("n", "ne"))   # 숫자 읽기(영·일·삼·육·칠·팔)와 Starline


def josa(text, with_batchim: str, without: str) -> str:
    text = str(text)
    return text + (with_batchim if _batchim(text) else without)


def clock(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60:02d}:{s % 60:02d}"


def solve_with_hints(game, board, limit: int = 2000) -> bool:
    """힌트 규칙만으로 끝까지 가는 판인지(짧은 판·쉬움은 이런 판만 내보냄)."""
    state = game.init(board)
    for _ in range(limit):
        if game.done(board, state):
            return True
        hint = game.hint(board, state)
        if hint.guess:
            return False
        game.apply(board, state, hint)
    return False
