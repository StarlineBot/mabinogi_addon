"""미니게임을 얼마나 했는지(docs/minigame-spec.md 15-4절) — 설정 `character.minigamePlays.<게임>` = {start, done, seconds, asked}.

봇 `!현황`이 이 이름 그대로 읽는다. 설정은 바뀔 때마다 동기화가 올리므로 한 창에서 한 것을 `Tally`에 모았다가
한 판을 끝내거나 창을 닫을 때만 쓴다(칸마다·1초마다 쓰지 않음).
"""
from __future__ import annotations

import logging

from .. import config

_log = logging.getLogger(__name__)
FIELDS = ("start", "done", "seconds", "asked")


def load(key: str) -> dict:
    """그 게임의 지금까지 합 — 없거나 깨진 값은 0."""
    raw = config.load_minigame_plays().get(key)
    raw = raw if isinstance(raw, dict) else {}
    return {f: raw[f] if type(raw.get(f)) is int and raw[f] >= 0 else 0 for f in FIELDS}


def length(seconds: int) -> str:
    minutes = seconds // 60
    if minutes < 1:
        return "1분 미만"
    hours, rest = divmod(minutes, 60)
    return " ".join(([f"{hours}시간"] if hours else []) + ([f"{rest}분"] if rest else []))


def text(key: str) -> str:
    """미니게임 탭 한 줄. 한 번도 안 했으면 ""."""
    now = load(key)
    return f"{now['start']}판 했어요 · 모두 {length(now['seconds'])}" if now["start"] else ""


class Tally:
    """창 하나를 여는 동안 한 것. counted=False(제작자 시험)면 아무것도 안 셈."""

    def __init__(self, key: str, *, asked: bool = False, counted: bool = True) -> None:
        self._key, self._asked, self._counted = key, asked, counted
        self._start = self._done = 0
        self._seconds = 0.0

    def start(self) -> None:
        self._start += 1

    def done(self) -> None:
        self._done += 1

    def play(self, seconds: float) -> None:
        self._seconds += seconds

    def write(self) -> None:
        """모은 것을 설정에 더함(1초가 안 되는 나머지는 다음 번에)."""
        whole = round(self._seconds)
        if not self._counted or not (self._start or self._done or whole):
            return
        now = load(self._key)
        more = {"start": self._start, "done": self._done, "seconds": whole, "asked": self._start if self._asked else 0}
        try:
            config.save_character(minigamePlays={**config.load_minigame_plays(), self._key: {f: now[f] + more[f] for f in FIELDS}})
        except OSError:
            _log.warning("미니게임 한 판 수 저장 실패", exc_info=True)
            return
        self._start = self._done = 0
        self._seconds -= whole
