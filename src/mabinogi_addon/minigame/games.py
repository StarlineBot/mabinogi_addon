"""세 게임 목록 — 이름·설명·난이도 줄·연습 판·탭 견본. 창과 탭은 여기만 본다."""
from __future__ import annotations

from dataclasses import dataclass

from . import fence, number_fill, seats

TITLE = "미니게임"


@dataclass(frozen=True)
class Game:
    key: str
    name: str
    about: str
    sizes: tuple
    rules: object        # init·done·hint·apply·make
    practice: dict       # 고정된 연습 판
    preview: dict        # 탭 견본(쉬움 한 판)
    preview_steps: int   # 견본에 힌트로 채워 둘 만큼
    practice_steps: int | None = 4   # None = 끝까지


NUM = Game("num", "숫자 채우기", "가로줄·세로줄·상자에 같은 숫자가 겹치지 않게 빈칸을 채우는 퍼즐이에요. 매번 새 판이 나와요.",
           ("6×6", "9×9", "9×9"), number_fill,
           {"n": 6, "bh": 2, "bw": 3, "g": "400500000003610254000106045620200300", "s": "436512152463613254524136345621261345"},
           {"n": 9, "bh": 3, "bw": 3,
            "g": "491807063720069080586134070050041007007280000004076000005000098100750020638000015",
            "s": "491827563723569184586134279852941637367285941914376852275613498149758326638492715"}, 8)
FEN = Game("fen", "울타리 잇기", "숫자를 보고 점 사이를 이어 울타리 하나를 만드는 퍼즐이에요. 매번 새 판이 나와요.",
           ("5×5", "7×7", "7×7"), fence,
           {"n": 5, "c": ".2..2.3..3.22.1.3.3.32320", "s": "1111110001111001011010100"},
           {"n": 7, "c": "1.32.2321.1.22..0..103.00..0..01.0.2.10.1.3222.00",
            "s": "0010011111111011110000111100111100010111001011000"}, 999)
SEA = Game("sea", "동행 자리 찾기", "색 구역마다 동행이 한 명씩, 줄이 겹치거나 서로 붙지 않게 자리를 찾는 퍼즐이에요. 매번 새 판이 나와요.",
           ("6×6 · 동행 6명", "8×8 · 동행 8명", "8×8 · 동행 8명"), seats,
           {"n": 4, "R": "0011211121113331", "p": "1302", "w": "4506"},
           {"n": 8, "R": "2001111121111111211111112111131144113311545577765557777657777777", "p": "26051374", "w": "20543167"},
           6, None)
GAMES = {g.key: g for g in (NUM, FEN, SEA)}


def preview_state(game: Game) -> dict:
    state = game.rules.init(game.preview)
    for _ in range(game.preview_steps):
        if game.rules.done(game.preview, state):
            break
        game.rules.apply(game.preview, state, game.rules.hint(game.preview, state))
    return state


def practice_total(game: Game) -> int:
    if game.practice_steps is not None:
        return game.practice_steps
    state, steps = game.rules.init(game.practice), 0
    while not game.rules.done(game.practice, state):
        game.rules.apply(game.practice, state, game.rules.hint(game.practice, state))
        steps += 1
    return steps
