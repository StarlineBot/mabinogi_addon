"""파티원 빠짐 알림 상태 머신(docs/party-buff-check-spec.md — 12-17 '목적과 결정'·'12-17 개편').

화면·Qt 없는 순수 계산. 판독 한 번 = 파티 목록 줄마다 '있는 버프 id 집합'(위에서부터, detect.party_buffs.read_buffs).
- 칸: 켠 버프마다 한 칸, 전장의 서곡·비바체를 둘 다 켜면 한 칸(둘 중 하나만 있어도 받은 것).
- 그 줄에서 '있던' 칸이 STEADY_MISS_SEC(깜빡이는 중이면 BLINK_MISS_SEC) 계속 없으면 빠짐 확정 → 한 번 알림. 다시 받으면 또 빠질 때 다시 알림.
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
# 빠짐 확정 — 마지막으로 보인 뒤 계속 없는 시간(사용자 12-18 '연장할 때 깜빡거리는 걸로 빠졌다고 인식').
# 만료 임박 아이콘은 깜빡인다(실측 비바체 2.4초 주기 — 꺼진 쪽 ~1.2초, detect/favorites.py 주석).
# 꾸준히 보이던 칸의 첫 깜빡임도 거르려면 꺼진 반 주기(최대 ~1.2초)보다 길어야 한다 → 1.5초.
# 최근 BLINK_WINDOW_SEC 안에 '없음 → 다시 있음'을 본 칸(깜빡이는 중)은 한 주기보다 넉넉히 BLINK_MISS_SEC.
STEADY_MISS_SEC = 1.5
BLINK_MISS_SEC = 3.0
BLINK_WINDOW_SEC = 6.0
READ_SEC = 0.25  # 판독 간격(시각을 안 주면 판독 한 번 = 이만큼 지난 것으로 셈)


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
        self._seen: dict[tuple[int, str], float] = {}  # 마지막으로 보인 시각
        self._missing: set[tuple[int, str]] = set()  # 지금 없는 중
        self._returned: dict[tuple[int, str], float] = {}  # 마지막 '없음 → 다시 있음' 시각(깜빡임)
        self._dropped: dict[tuple[int, str], float] = {}  # 빠짐을 확정한 시각(곧바로 다시 보이면 잘못 확정한 것)
        self._marked: dict[tuple[int, str], Slot] = {}  # 빠짐 표시 중(다시 받거나 줄이 바뀔 때까지, 1-3 제자리 표시)
        self._clock = 0.0
        self._last_read: float | None = None
        self.set_items(items or [])

    def set_items(self, items: list[WatchItem]) -> None:
        self.slots = slots_for(items)
        self.reset()

    def reset(self) -> None:
        self._count = 0
        self._had.clear()
        self._seen.clear()
        self._missing.clear()
        self._returned.clear()
        self._dropped.clear()
        self._marked.clear()

    def marks(self) -> dict[int, list[Slot]]:
        """지금 빠짐 표시할 줄(1부터) → 칸(목록 순). 다시 받으면·줄 수가 바뀌거나 목록이 사라지면 지워진다."""
        out: dict[int, list[Slot]] = {}
        for slot in self.slots:
            for (index, key), marked in sorted(self._marked.items()):
                if key == slot.key:
                    out.setdefault(index + 1, []).append(marked)
        return dict(sorted(out.items()))

    @property
    def rows(self) -> int:
        """지금 보고 있는 줄 수(0 = 목록 안 보임)."""
        return self._count

    def observe(self, rows: list[frozenset[str]] | None, now: float | None = None) -> list[Drop]:
        """판독 한 번 → 이번에 확정된 빠짐(줄·칸 순). now = 판독 시각(초), 없으면 READ_SEC씩 지난 것으로."""
        self._clock = self._clock + READ_SEC if now is None else now
        now = self._clock
        # 읽지 않은 동안(보스바 안 보임·게임 비활성 등)은 '없는 시간'으로 세지 않는다 — 그만큼 기록을 미룸.
        gap = 0.0 if self._last_read is None else now - self._last_read - READ_SEC
        self._last_read = now
        if gap > READ_SEC:
            for table in (self._seen, self._returned, self._dropped):
                for key in table:
                    table[key] += gap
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
                    if key in self._missing and self._had.get(key):
                        self._returned[key] = now  # 없다가 다시 보임 = 깜빡임
                    elif now - self._dropped.pop(key, float("-inf")) <= BLINK_WINDOW_SEC:
                        self._returned[key] = now  # 확정하자마자 다시 보임 = 잘못 확정한 것 → 다음엔 BLINK_MISS_SEC(12-23)
                    self._missing.discard(key)
                    self._marked.pop(key, None)  # 다시 받음 → 표시 지움
                    self._had[key] = True
                    self._seen[key] = now
                elif self._had.get(key):
                    self._missing.add(key)
                    blinking = now - self._returned.get(key, float("-inf")) <= BLINK_WINDOW_SEC
                    need = BLINK_MISS_SEC if blinking else STEADY_MISS_SEC
                    if now - self._seen[key] >= need - 1e-9:
                        drops.append(Drop(index + 1, slot))
                        self._marked[key] = slot
                        self._had[key] = False
                        self._missing.discard(key)
                        self._returned.pop(key, None)
                        self._dropped[key] = now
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


def mark_text(slots: list[Slot]) -> str:
    """파티창 그 줄 알약 글자 — '행진곡 빠짐!', 칸 여럿이면 '행진곡/전장/비바체 빠짐!'(1-3)."""
    return "/".join(slot.label for slot in slots) + " 빠짐!"


def wants_sound(drops: list[Drop]) -> bool:
    return any(drop.slot.sound for drop in drops)
