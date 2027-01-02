"""보스 처치 재기(docs/boss-dps-spec.md 7절) — 모든 사용자, 화면에는 아무것도 그리지 않는다.

흐름(코드 → 동작): 보스 탭이 다른 기능 때문에 읽은 보스바 값을 그대로 받아 시간을 잰다(보스바를 읽는 기능이 모두 꺼져 있으면 아무 일도
안 함 — 이것 때문에 판독을 켜지 않는다) → 0.00%가 확정되면 구역('보스 DPS', 제작자)과 서버 보내기(on_kill)에 알린다.
"""
from __future__ import annotations

import logging
import time

from ..tracker import boss_dps
from ..tracker.boss_bar_value import BossBarValue

_log = logging.getLogger(__name__)
PARTY_AREA = (1 / 3, 1 / 2)   # 게임 창 왼쪽 위 — 파티 목록이 있는 곳(party_buff_alert.SCAN_FRACTION과 같음)


class BossKillLog:
    def __init__(self, hp_of, *, now=time.monotonic) -> None:
        self._now = now
        self.hp_of = hp_of
        self.meter = boss_dps.BossDps(hp_of)
        self.value = BossBarValue()
        self.on_kill: list = []   # fn(Kill) — 화면 스레드

    def reset(self) -> None:
        self.value = BossBarValue()
        self.meter.reset()

    def feed(self, reading: dict) -> None:
        """틱마다(화면 스레드). reading = 보스 탭 판독 {"value", "frac", "boss", "seen"}."""
        now = self._now()
        seen = bool(reading.get("seen"))
        value, boss = (reading.get("value") if seen else None), reading.get("boss")
        shown = self.value.update(value, boss, now)
        fresh = value is not None and shown.value == value and not shown.stale
        kill = self.meter.step(seen, boss, None if seen and value is None else shown.value,
                               reading.get("frac") if fresh else None, now, stale=not fresh)
        for fn in self.on_kill if kill is not None else ():
            try:
                fn(kill)
            except Exception:  # noqa: BLE001 — 하나가 실패해도 나머지는 받게
                _log.exception("보스 처치 알림 실패")

    # ---- 파티 인원 ----
    def party_area(self, window) -> tuple[int, int, int, int] | None:
        """이번 틱에 인원을 셀 자리(물리 px) — 셀 때가 아니거나 게임 창을 모르면 None. window = (왼쪽, 위, 오른쪽, 아래)."""
        if window is None or not self.meter.party_due(self._now()):
            return None
        left, top, right, bottom = (int(v) for v in window)
        width, height = int((right - left) * PARTY_AREA[0]), int((bottom - top) * PARTY_AREA[1])
        return (left, top, width, height) if width >= 200 and height >= 200 else None

    def add_party(self, count: int | None) -> None:
        self.meter.add_party(count, self._now())


def count_party(frame) -> int | None:
    """파티 목록의 사람 수(작업 스레드). 목록이 안 보이면 None — 혼자인지 숨긴 것인지는 구별할 수 없다."""
    if frame is None:
        return None
    import numpy as np

    from ..detect.party_buffs import find_party_list
    found = find_party_list(np.ascontiguousarray(frame))
    return None if found is None else found[1].count
