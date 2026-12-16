"""디버프 기준 긴 쿨다운 알림(docs/collapse-cooldown-spec.md) — 화면·Qt 없는 순수 시계.

보스 디버프 줄에서 그 디버프가 '새로 걸린' 순간(DebuffEngine.onset)을 기술을 쓴 순간으로 보고,
쿨다운이 다 찰 때까지 남은 시간을 센다. 누가 썼든 새로 걸리면 다시 센다(마지막 걸림 기준).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

COLLAPSE = "붕괴의 파동"


@dataclass(frozen=True)
class CooldownItem:
    debuff: str  # 디버프 이름(디버프 목록의 id)
    label: str  # 화면 문구에 쓰는 짧은 이름(예: 붕괴)
    cooldown: int = 180  # 재사용 대기(초)
    lead: int = 10  # 미리 알림(초 전)
    offset: int = 0  # 시간 보정(초): 표시가 늦으면 +(시작을 앞당김), 빠르면 −


# 범용 틀: 항목 = (디버프, 쿨다운, 미리 알림, 보정). 처음엔 붕괴의 파동 한 줄만.
DEFAULT_ITEMS = (CooldownItem(COLLAPSE, "붕괴"),)
COOLDOWN_RANGE, LEAD_RANGE, OFFSET_RANGE = (10, 900), (1, 60), (-10, 10)


def clamp_item(item: CooldownItem, raw: dict | None) -> CooldownItem:
    """저장값(dict)을 범위 안으로 맞춰 항목에 입힌다. 잘못된 값은 기본값."""
    raw = raw if isinstance(raw, dict) else {}

    def pick(key, default, lo, hi):
        value = raw.get(key)
        return value if type(value) is int and lo <= value <= hi else default

    return CooldownItem(item.debuff, item.label,
                        pick("cooldown", item.cooldown, *COOLDOWN_RANGE),
                        pick("lead", item.lead, *LEAD_RANGE),
                        pick("offset", item.offset, *OFFSET_RANGE))


@dataclass(frozen=True)
class CooldownState:
    phase: str  # idle(아직 안 걸림) / running / warning(미리 알림 구간) / ready(다 참)
    remaining: float | None
    warn_now: bool = False  # 이번 관찰에서 처음 미리 알림 구간에 들어감(소리 한 번)


def time_text(seconds: float) -> str:
    value = max(0, math.ceil(seconds))
    return f"{value // 60:02}:{value % 60:02}"


class CooldownClock:
    def __init__(self, item: CooldownItem) -> None:
        self.item = item
        self.start: float | None = None
        self._onset: float | None = None
        self._warned: float | None = None

    def set_item(self, item: CooldownItem) -> None:
        """설정이 바뀌면 지금 세는 것도 새 값(쿨다운·보정)으로 다시 계산한다."""
        self.item = item
        if self.start is not None:
            self.start = self._onset - item.offset

    def reset(self) -> None:
        """세던 것을 비운다. 마지막으로 본 걸림은 기억해, 그 걸림으로 다시 세지 않는다(다음 새 걸림부터)."""
        self.start = self._warned = None

    def observe(self, onset: float | None, now: float) -> CooldownState:
        if onset is not None and onset != self._onset:
            self._onset = onset
            self.start = onset - self.item.offset
            self._warned = None
        if self.start is None:
            return CooldownState("idle", None)
        remaining = self.item.cooldown - (now - self.start)
        if remaining <= 0:
            return CooldownState("ready", 0.0)
        if remaining <= self.item.lead:
            first = self._warned != self.start
            self._warned = self.start
            return CooldownState("warning", remaining, warn_now=first)
        return CooldownState("running", remaining)

    def countdown_text(self, state: CooldownState) -> str | None:
        if state.phase in ("running", "warning"):
            return f"다음 {self.item.label} {time_text(state.remaining)}"
        return None

    def warning_text(self, state: CooldownState) -> str | None:
        if state.phase == "warning":
            return f"{self.item.label} 가능 {self.item.lead}초 전"
        if state.phase == "ready":
            return f"{self.item.label} 가능"
        return None
