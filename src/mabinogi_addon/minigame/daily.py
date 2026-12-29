"""저절로 뜨는 동행 부탁의 하루 규칙(docs/minigame-spec.md 15-3절) — 때·무슨 게임·그날 상태(Qt 없음).

저장(config `character.minigameAskDay`, 동기화 대상): {"day": 날짜, "state": "up"|"done", "game": 게임, "count": 뜬 날 수, "last": 바로 앞 게임}.
날짜는 호감도의 하루와 같다. day가 오늘이 아니면 오늘은 아직 안 뜬 것 — count·last만 이어진다.
"""
from __future__ import annotations

import random
from dataclasses import asdict, dataclass

from .games import GAMES
from .light import LIGHT

PLAY_MINUTES = 30      # 오늘 함께 게임한 분
QUIET_SECONDS = 180.0  # 보스 체력바가 이만큼 넘게 안 보임
LIGHT_FIRST = 3        # 처음 세 번은 가벼운 게임
PUZZLE_EVERY = 4       # 그 뒤 네 번에 한 번은 퍼즐
REWARD = 3             # 끝까지 도와주면 호감도(하루 상한과 별도)


def pick(count: int, last: str, rng=random) -> str:
    """count번째(1부터) 부탁의 게임 — 바로 앞에 부탁한 게임은 빼고."""
    pool = GAMES if count > LIGHT_FIRST and count % PUZZLE_EVERY == 0 else LIGHT
    return rng.choice([k for k in pool if k != last])


@dataclass
class Day:
    day: str = ""
    state: str = ""     # "" 없음 · up !가 떠 있음 · done 그날 끝
    game: str = ""
    count: int = 0
    last: str = ""

    @classmethod
    def load(cls, raw) -> Day:
        raw = raw if isinstance(raw, dict) else {}

        def text(key: str) -> str:
            return raw[key] if isinstance(raw.get(key), str) else ""

        count, state, game = raw.get("count"), text("state"), text("game")
        if state not in ("up", "done") or (state == "up" and game not in GAMES and game not in LIGHT):
            state = ""
        return cls(text("day"), state, game, count if type(count) is int and count >= 0 else 0, text("last"))

    def to_dict(self) -> dict:
        return asdict(self)

    def on(self, today: str) -> str:
        """오늘 상태."""
        return self.state if self.day == today else ""

    def rise(self, today: str, rng=random) -> str:
        """오늘 !가 뜸 → 게임."""
        self.count += 1
        self.game = self.last = pick(self.count, self.last, rng)
        self.day, self.state = today, "up"
        return self.game


class Quiet:
    """보스 체력바가 안 보인 시간 — 게임이 앞인 동안만 잰다(뒤에 있는 동안엔 볼 수 없음).
    아직 한 번도 못 봤고 읽지도 않으면(None — 영역 없음·전투 보조 정지) 전투를 알 수 없으니 기다리지 않는다."""

    def __init__(self) -> None:
        self._seconds, self._seen, self._last = 0.0, False, None

    def step(self, front: bool, present: bool | None, now: float) -> bool:
        """지금 !를 띄워도 되는 때인가."""
        before, self._last = self._last, now if front else None
        if not front:
            return False
        if present:
            self._seconds, self._seen = 0.0, True
            return False
        if before is not None:
            self._seconds += max(0.0, min(2.0, now - before))   # PC가 잠들었다 깨어난 시간은 안 셈
        return self._seconds > QUIET_SECONDS or (present is None and not self._seen)
