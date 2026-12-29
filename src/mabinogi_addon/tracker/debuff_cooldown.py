"""디버프 기준 긴 쿨다운 알림(docs/collapse-cooldown-spec.md — 12-17 개편: 디버프 트래커 안 '쿨다운 알림').

화면·Qt 없는 순수 계산. 보스 디버프 줄에서 그 디버프가 '새로 걸린' 순간(DebuffEngine.onset)을
기술을 쓴 순간으로 보고, 쿨다운이 다 찰 때까지 남은 시간을 센다. 누가 썼든 새로 걸리면 다시 센다.
설정(config debuffCooldown, version 2): items = 디버프 id → on·cooldown·lead·offset·sound, listPos·warnPos.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

COLLAPSE = "붕괴의 파동"
# 쿨다운 알림을 쓸 수 있는 디버프(사용자 12-17 — 다른 건 의미 있게 추적할 게 없어 붕괴 하나만, 늘릴 땐 여기에)
COOLDOWN_TARGETS = (COLLAPSE,)
# 버프 쪽(12-19 사용자 — 세바 스킬 '수호의 축복'): 버프 상자에 '새로 나타난' 순간부터 센다(BuffEngine.onset).
# 같은 설정 items(버프 id 키)·같은 목록/경고 창·같은 초기화 규칙(투아림 100%·보스 끝).
GUARDIAN = "guardian_blessing"
BUFF_COOLDOWN_TARGETS = (GUARDIAN,)
VERSION = 2
COOLDOWN_RANGE, LEAD_RANGE, OFFSET_RANGE = (10, 900), (1, 60), (-10, 10)
WARN_SHOW_SEC = 3.0  # 경고 한 개를 띄우는 시간 — 겹치면 먼저 온 것부터 차례로


@dataclass(frozen=True)
class CooldownItem:
    debuff: str  # 디버프 id
    label: str  # 화면 이름(디버프 목록의 이름)
    on: bool = False  # 쿨다운 추적
    cooldown: int = 60  # 재사용 대기(초)
    lead: int = 5  # 미리 알림(초 전)
    offset: int = 0  # 시간 보정(초): 표시가 늦으면 +(시작을 앞당김), 빠르면 −
    sound: bool = False


def default_item(debuff: str, label: str | None = None) -> CooldownItem:
    """붕괴의 파동은 켜짐 180초·10초 전, 수호의 축복은 켜짐 120초·10초 전(12-19), 둘 다 소리 알림 켬(사용자 12-21 —
    전용 알림음이 들어감), 그 밖(사용자 추가 포함)은 꺼짐 60초·5초 전·소리 꺼짐(12-17 결정)."""
    label = debuff if label is None else label
    if debuff == COLLAPSE:
        return CooldownItem(debuff, label, on=True, cooldown=180, lead=10, sound=True)
    if debuff == GUARDIAN:
        return CooldownItem(debuff, label, on=True, cooldown=120, lead=10, sound=True)
    return CooldownItem(debuff, label)


def clamp_item(item: CooldownItem, raw: dict | None) -> CooldownItem:
    """저장값(dict)을 범위 안으로 맞춰 항목에 입힌다. 잘못된 값은 그 항목의 기본값."""
    raw = raw if isinstance(raw, dict) else {}

    def pick(key, default, lo, hi):
        value = raw.get(key)
        return value if type(value) is int and lo <= value <= hi else default

    def flag(key, default):
        value = raw.get(key)
        return value if type(value) is bool else default

    return replace(item, on=flag("on", item.on), sound=flag("sound", item.sound),
                   cooldown=pick("cooldown", item.cooldown, *COOLDOWN_RANGE),
                   lead=pick("lead", item.lead, *LEAD_RANGE),
                   offset=pick("offset", item.offset, *OFFSET_RANGE))


def item_values(item: CooldownItem) -> dict:
    return dict(on=item.on, cooldown=item.cooldown, lead=item.lead, offset=item.offset, sound=item.sound)


def migrate(raw) -> tuple[dict, bool]:
    """0.74.0 저장값(보스 패턴 알림 '붕괴의 파동' 탭)을 새 자리로 한 번 옮긴다. (새 설정, 바뀜 여부).

    0.74.0: items[붕괴] = cooldown·lead·offset, 최상위 sound, countdownPos(다음 붕괴 창), warnPos.
    새: items[붕괴] = on·…·sound(항목별), listPos(쿨다운 목록 창), warnPos(쿨다운 경고 창).
    """
    raw = dict(raw) if isinstance(raw, dict) else {}
    if raw.get("version") == VERSION:
        return raw, False
    old_items = raw.get("items") if isinstance(raw.get("items"), dict) else {}
    items = {}
    for did, values in old_items.items():
        if isinstance(values, dict):
            item = clamp_item(default_item(did), values)
            if did == COLLAPSE and raw.get("sound") is True:
                item = replace(item, sound=True)
            items[did] = item_values(item)
    if COLLAPSE not in items and raw.get("sound") is True:
        items[COLLAPSE] = item_values(replace(default_item(COLLAPSE), sound=True))
    new = {"version": VERSION, "items": items}
    if isinstance(raw.get("countdownPos"), dict):
        new["listPos"] = raw["countdownPos"]
    for key in ("listPos", "warnPos"):
        if isinstance(raw.get(key), dict):
            new[key] = raw[key]
    return new, True


def load_item(section: dict, debuff: str, label: str | None = None) -> CooldownItem:
    items = section.get("items") if isinstance(section.get("items"), dict) else {}
    return clamp_item(default_item(debuff, label), items.get(debuff))


def tracked_ids(section: dict, ids) -> list[str]:
    """쿨다운 추적을 켠 디버프(ids 순서)."""
    return [did for did in ids if load_item(section, did).on]


@dataclass(frozen=True)
class CooldownState:
    phase: str  # idle(아직 안 걸림) / running / warning(미리 알림 구간) / ready(다 참)
    remaining: float | None
    warn_now: bool = False  # 이번 관찰에서 처음 미리 알림 구간에 들어감


def time_text(seconds: float) -> str:
    value = max(0, math.ceil(seconds))
    return f"{value // 60:02}:{value % 60:02}"


def seconds_text(seconds: float) -> str:
    """목록 창 남은 시간 — '120초 전'(사용자 12-17 '붕괴의 파동 120초 전 · 스노우스톰 25초 전')."""
    return f"{max(0, math.ceil(seconds))}초 전"


def warning_text(item: CooldownItem) -> str:
    return f"{item.label} 가능 {item.lead}초 전"


def ready_text(item: CooldownItem) -> str:
    """투아림 100%로 쿨타임이 바로 끝났을 때 경고 줄."""
    return f"{item.label} 가능"


class CooldownClock:
    def __init__(self, item: CooldownItem) -> None:
        self.item = item
        self.start: float | None = None
        self._onset: float | None = None
        self._warned: float | None = None
        self._forced = False  # 투아림 100%로 바로 '가능'이 됨(다음 새 걸림 전까지)

    def set_item(self, item: CooldownItem) -> None:
        """설정이 바뀌면 지금 세는 것도 새 값(쿨다운·보정)으로 다시 계산한다."""
        self.item = item
        if self.start is not None and not self._forced:
            self.start = self._onset - item.offset

    def reset(self) -> None:
        """세던 것을 비운다. 마지막으로 본 걸림은 기억해, 그 걸림으로 다시 세지 않는다(다음 새 걸림부터)."""
        self.start = self._warned = None
        self._forced = False

    def make_ready(self, now: float) -> bool:
        """도는 중이면 지금 바로 '가능'으로(남은 시간 0, 미리 알림 없음). 도는 중이었으면 True."""
        if self.start is None or self.item.cooldown - (now - self.start) <= 0:
            return False
        self.start = now - self.item.cooldown
        self._warned = self.start
        self._forced = True
        return True

    def observe(self, onset: float | None, now: float) -> CooldownState:
        if onset is not None and onset != self._onset:
            self._onset = onset
            self.start = onset - self.item.offset
            self._warned = None
            self._forced = False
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


@dataclass(frozen=True)
class CooldownRow:
    item: CooldownItem
    state: CooldownState

    @property
    def ready(self) -> bool:
        return self.state.phase == "ready"

    @property
    def soon(self) -> bool:
        """미리 알림 구간(기본 10초 전부터) — 목록 창에서 주황 띠로 강조(docs/screen-edit-mode-spec.md 1-1)."""
        return self.state.phase == "warning"

    @property
    def mark(self):
        """목록 창 줄 표시: True = 가능(초록), 'soon' = 곧 가능(주황), False = 보통."""
        return True if self.ready else ("soon" if self.soon else False)

    @property
    def text(self) -> str:
        if self.ready:
            return "가능"
        if self.soon:  # 곧 가능 줄은 큰 글자로 '8초'(가운데 알림 정리 12-19 시안)
            return f"{max(0, math.ceil(self.state.remaining))}초"
        return seconds_text(self.state.remaining)


class CooldownBoard:
    """여러 항목의 시계 + 경고 줄(먼저 온 것부터 WARN_SHOW_SEC씩 차례로)."""

    def __init__(self) -> None:
        self.clocks: dict[str, CooldownClock] = {}
        self._order: list[str] = []
        self._queue: list[tuple[CooldownItem, str]] = []
        self._current: tuple[CooldownItem, float] | None = None
        self.text = ""  # 지금 띄울 경고 문구(warning()이 고른 것)

    def set_items(self, items: list[CooldownItem]) -> None:
        """켠 항목만 순서대로. 이미 세던 항목은 시계를 이어 쓴다(이름·값만 바뀜)."""
        clocks = {}
        for item in items:
            clock = self.clocks.get(item.debuff)
            if clock is None:
                clock = CooldownClock(item)
            else:
                clock.set_item(item)
            clocks[item.debuff] = clock
        self.clocks = clocks
        self._order = [item.debuff for item in items]
        self._queue = [q for q in self._queue if q[0].debuff in clocks]
        if self._current is not None and self._current[0].debuff not in clocks:
            self._current = None

    @property
    def ids(self) -> list[str]:
        return list(self._order)

    def reset(self) -> None:
        for clock in self.clocks.values():
            clock.reset()
        self._queue.clear()
        self._current = None

    def observe(self, onset, now: float) -> tuple[list[CooldownRow], list[CooldownItem]]:
        """onset(did) → 새로 걸린 순간. (보일 줄 — 아직 안 걸린 항목은 뺌, 이번에 새로 들어온 경고)."""
        rows, fresh = [], []
        for did in self._order:
            clock = self.clocks[did]
            state = clock.observe(onset(did), now)
            if state.phase == "idle":
                continue
            rows.append(CooldownRow(clock.item, state))
            if state.warn_now:
                fresh.append(clock.item)
                self._queue.append((clock.item, warning_text(clock.item)))
        return rows, fresh

    def make_ready(self, now: float) -> list[CooldownItem]:
        """투아림 100%: 도는 줄을 모두 '가능'으로, 그 항목의 미리 알림 대기는 지우고 '가능' 경고를 넣는다.

        이미 '가능'이거나 아직 안 걸린 항목은 그대로(알림 없음). 돌려주는 값 = 바로 가능해진 항목.
        """
        done = [self.clocks[did].item for did in self._order if self.clocks[did].make_ready(now)]
        ids = {item.debuff for item in done}
        self._queue = [q for q in self._queue if q[0].debuff not in ids]
        if self._current is not None and self._current[0].debuff in ids:
            self._current = None
        self._queue[:0] = [(item, ready_text(item)) for item in done]
        return done

    def drop_warnings(self) -> None:
        """쌓인·떠 있는 경고를 버린다(목록이 숨은 동안 — 다시 보일 때 지난 경고가 늦게 뜨지 않게, 12-21)."""
        self._queue.clear()
        self._current = None

    def warning(self, now: float) -> tuple[CooldownItem | None, bool]:
        """지금 띄울 경고(없으면 None), 이번에 막 띄우기 시작했는지(소리용)."""
        if self._current is not None and now < self._current[1]:
            return self._current[0], False
        self._current = None
        if not self._queue:
            return None, False
        item, self.text = self._queue.pop(0)
        self._current = (item, now + WARN_SHOW_SEC)
        return item, True
