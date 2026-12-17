"""파티원 빠짐 알림 상태 머신(docs/party-buff-check-spec.md — 12-17 '목적과 결정'·'12-17 개편').

화면·Qt 없는 순수 계산. 판독 한 번 = 파티 목록 줄마다 '있는 버프 id 집합'(위에서부터, detect.party_buffs.read_buffs).
- 칸: 켠 버프마다 한 칸, 전장의 서곡·비바체를 둘 다 켜면 한 칸(둘 중 하나만 있어도 받은 것).
- 그 줄에서 '있던' 칸이 연속 CONFIRM_MISSES번 없으면 빠짐 확정 → 한 번 알림. 다시 받으면 또 빠질 때 다시 알림.
- 처음부터 없던 칸은 안 알림. 줄(체크 표시)이 한꺼번에 다 없어지면(목록 닫힘·가림) 알리지 않고 비움.
  줄 수가 바뀌면(들어오고 나감 — 줄 번호가 밀림) 알리지 않고 그 판독부터 다시 셈.
설정(config partyBuffAlert): items = 버프 id → on·sound, region(파티 목록 영역), warnPos(경고 창 자리).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

OVERTURE, VIVACE, MARCH, SHARP = "overture_of_the_battlefield", "vivace", "march", "sharp"
# 파티 목록 줄에 보이는 버프 — 음악 버프 셋과 상태지원(예리)뿐(사용자 12-17 — 다른 버프는 파티원 칸에 안 나와 볼 수 없음)
PARTY_VISIBLE = (OVERTURE, VIVACE, MARCH, SHARP)
DEFAULT_ON = (OVERTURE, VIVACE, MARCH)  # 기본 켬(12-17 결정) — 상태지원은 꺼짐, 켜면 같은 방식
PAIR_LABEL = "전장/비바체"
CONFIRM_MISSES = 2  # 연속 이만큼 판독에서 없어야 빠짐(깜빡임·가림 한 번 거름 — 판독 0.25초 간격이면 0.5초)


@dataclass(frozen=True)
class WatchItem:
    buff: str
    label: str
    on: bool = False
    sound: bool = True


def default_item(buff: str, label: str | None = None) -> WatchItem:
    return WatchItem(buff, buff if label is None else label, on=buff in DEFAULT_ON)


def load_item(section: dict | None, buff: str, label: str | None = None) -> WatchItem:
    """저장값을 입힌 항목. 잘못된 값은 기본값. 파티 목록에 안 보이는 버프는 저장값이 있어도 늘 꺼짐."""
    item = default_item(buff, label)
    if buff not in PARTY_VISIBLE:
        return replace(item, on=False)
    items = section.get("items") if isinstance(section, dict) else None
    raw = items.get(buff) if isinstance(items, dict) else None
    if not isinstance(raw, dict):
        return item
    on, sound = raw.get("on"), raw.get("sound")
    return replace(item, on=on if type(on) is bool else item.on, sound=sound if type(sound) is bool else item.sound)


@dataclass(frozen=True)
class Slot:
    key: str
    label: str
    buffs: frozenset[str]
    sound: bool


def slots_for(items: list[WatchItem]) -> list[Slot]:
    """켠 항목 → 칸(목록 순서). 전장의 서곡·비바체가 둘 다 켜져 있으면 앞 것 자리에 한 칸."""
    on = [item for item in items if item.on]
    ids = {item.buff for item in on}
    paired = {OVERTURE, VIVACE} <= ids
    out: list[Slot] = []
    for item in on:
        if paired and item.buff in (OVERTURE, VIVACE):
            if any(slot.key == PAIR_LABEL for slot in out):
                continue
            pair = [i for i in on if i.buff in (OVERTURE, VIVACE)]
            out.append(Slot(PAIR_LABEL, PAIR_LABEL, frozenset({OVERTURE, VIVACE}), any(i.sound for i in pair)))
        else:
            out.append(Slot(item.buff, item.label, frozenset({item.buff}), item.sound))
    return out


@dataclass(frozen=True)
class Drop:
    row: int  # 1부터(파티 목록 위에서부터)
    slot: Slot


class PartyWatch:
    def __init__(self, items: list[WatchItem] | None = None) -> None:
        self.slots: list[Slot] = []
        self._count = 0
        self._had: dict[tuple[int, str], bool] = {}
        self._misses: dict[tuple[int, str], int] = {}
        self.set_items(items or [])

    def set_items(self, items: list[WatchItem]) -> None:
        self.slots = slots_for(items)
        self.reset()

    def reset(self) -> None:
        self._count = 0
        self._had.clear()
        self._misses.clear()

    @property
    def rows(self) -> int:
        """지금 보고 있는 줄 수(0 = 목록 안 보임)."""
        return self._count

    def observe(self, rows: list[frozenset[str]] | None) -> list[Drop]:
        """판독 한 번 → 이번에 확정된 빠짐(줄·칸 순)."""
        if not rows:
            self.reset()
            return []
        if len(rows) != self._count:
            self.reset()
            self._count = len(rows)
        drops = []
        for index, present_ids in enumerate(rows):
            for slot in self.slots:
                key = (index, slot.key)
                if present_ids & slot.buffs:
                    self._had[key] = True
                    self._misses[key] = 0
                elif self._had.get(key):
                    misses = self._misses.get(key, 0) + 1
                    if misses >= CONFIRM_MISSES:
                        drops.append(Drop(index + 1, slot))
                        self._had[key] = False
                        misses = 0
                    self._misses[key] = misses
        return drops


def warning_text(drops: list[Drop]) -> str:
    """'2번 · 행진곡 빠짐', 같은 칸 여럿이면 '2번·4번 · 전장/비바체 빠짐', 칸이 여럿이면 ' / '로 잇는다."""
    groups: dict[str, list[Drop]] = {}
    for drop in drops:
        groups.setdefault(drop.slot.key, []).append(drop)
    parts = []
    for group in groups.values():
        rows = "·".join(f"{d.row}번" for d in sorted(group, key=lambda d: d.row))
        parts.append(f"{rows} · {group[0].slot.label} 빠짐")
    return " / ".join(parts)


def wants_sound(drops: list[Drop]) -> bool:
    return any(drop.slot.sound for drop in drops)
