"""보스바가 오래 안 보이면 '전투 끝'으로 보고 기억을 비우는 공용 규칙(사용자 12-18 쿨다운 추적 → 12-21 파티원 빠짐도 같게).

- 패턴으로 잠깐 사라지는 건 30초 안쪽 → BOSS_GONE_RESET_SEC(45초) 넘게 계속 없을 때만 비움.
- 사라지기 직전 확정 HP가 BOSS_DEAD_HP 이하(죽은 보스)면 BOSS_DEAD_RESET_SEC(5초) 뒤 비움.
"""
from __future__ import annotations

BOSS_GONE_RESET_SEC = 45.0
BOSS_DEAD_HP = 3
BOSS_DEAD_RESET_SEC = 5.0


def expired(gone_sec: float, last_hp) -> bool:
    """보스바가 gone_sec초째 안 보임 — 비울 때인가."""
    dead = last_hp is not None and last_hp <= BOSS_DEAD_HP
    return gone_sec > BOSS_GONE_RESET_SEC or (dead and gone_sec >= BOSS_DEAD_RESET_SEC)


class BossGone:
    """보스바 보임/안 보임·HP를 받아 '비울 때'를 알려 줌(보이면 지금 보스 HP로 새로 판단)."""

    def __init__(self) -> None:
        self.since: float | None = None
        self.last_hp: int | None = None

    def step(self, present: bool | None, hp, now: float) -> bool:
        """present None(판정 불가)은 상태 그대로. 비울 때면 True(그 뒤 다시 보일 때까지 계속 True)."""
        if present:
            if self.since is not None:
                self.last_hp = None  # 다시 보임 → 지난 보스 값 안 씀
            if hp is not None:
                self.last_hp = hp
            self.since = None
            return False
        if present is None:
            return False
        if self.since is None:
            self.since = now
        return expired(now - self.since, self.last_hp)

    @property
    def dead(self) -> bool:
        """사라지기 직전 보스가 죽은 것으로 볼 HP였나."""
        return self.last_hp is not None and self.last_hp <= BOSS_DEAD_HP


class BossKill:
    """보스 처치 신호(기획 12-23 — 동행 기쁨): 죽은 보스가 BOSS_DEAD_RESET_SEC 계속 없으면 처치 한 번에 한 번만 True.
    HP가 남은 채 45초로 비워진 것(도망·HP 못 읽는 보스)은 처치가 아님."""

    def __init__(self) -> None:
        self._gone, self._told = BossGone(), False

    def step(self, present: bool | None, hp, now: float) -> bool:
        gone = self._gone.step(present, hp, now)
        if present:
            self._told = False
        if not gone or self._told or not self._gone.dead:
            return False
        self._told = True
        return True
