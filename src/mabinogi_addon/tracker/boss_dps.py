"""보스 DPS(파티 평균 추정, docs/boss-dps-spec.md) — 화면과 무관한 순수 로직. 캡처·판독은 하지 않는다.

DPS = 보스 본체 체력 ÷ 처음 깎인 순간(99.99% 이하)부터 잡을 때까지의 시간.
- 첫 판독이 100·99인 전투만 잰다(98 이하부터 읽혔으면 도중부터 본 전투라 시작을 모름).
- 100%로 돌아오거나 다른 보스가 나오면 버리고 새로. 보스바가 안 보이는 동안에도 시간은 간다.
- 끝은 공용 처치 규칙(boss_gone.BossKill) — 시각은 판정된 때가 아니라 보스바가 사라진 때.
- 판독이 UNSEEN_SEC 넘게 끊긴 사이(일시정지·다른 창) 보스바가 사라졌으면 언제 죽었는지 모르므로 처치로 치지 않는다.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass

from .boss_gone import BOSS_DEAD_HP, BOSS_DEAD_RESET_SEC, BossGone, BossKill

_log = logging.getLogger(__name__)
FIRST_HP = 99          # 이 값 이상에서 처음 읽혀야 잼
SHOW_REMOVED = 5       # %p — 이만큼 깎은 뒤부터 전투 중 값을 보임
UPDATE_SEC = 1.0       # 전투 중 값 갱신 간격
RESULT_SEC = 10.0      # 처치 결과를 보이는 시간
UNSEEN_SEC = 3.0       # 판독이 이보다 오래 끊기면 그사이 일은 못 본 것
HIDE_SEC = 1.8         # 못 읽는 값은 흐리게 두었다가 숨김(boss_bar_value.GONE_SECONDS와 같음)
RISE = 5               # 판독이 끊긴 뒤 이보다 많이 올라 있으면 다른 전투
RECENT = 20            # 보스마다 남기는 최근 기록 수


def removed_hp(parts, percent: float) -> float:
    """100%에서 percent까지 깎은 체력. parts = [(위%, 아래%, 체력)] — 구간마다 1%의 무게가 다르다(페타크)."""
    return sum(hp * (top - min(top, max(bottom, percent))) / (top - bottom) for top, bottom, hp in parts)


def total_hp(parts) -> float:
    return removed_hp(parts, 0)


# ---- 글자 ----
def dps_text(dps: float) -> str:
    """만 단위 정수 — 추정이라 그 아래는 적지 않는다."""
    return f"{round(dps / 10000):,}만/초"


def clock_text(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def time_text(seconds: float) -> str:
    seconds = round(seconds)
    return f"{seconds // 60}분 {seconds % 60}초" if seconds >= 60 else f"{seconds}초"


def compare_text(seconds: float, before: float | None) -> str:
    """지난번과 견준 말(첫 기록이면 빈 글자). 보이는 초끼리 빼서 적은 시간과 어긋나지 않게."""
    if before is None:
        return ""
    gap = round(seconds) - round(before)
    if gap == 0:
        return "지난번과 같음"
    return f"지난번보다 {time_text(abs(gap))} {'느림' if gap > 0 else '빠름'}"


# ---- 재기 ----
@dataclass(frozen=True)
class Live:
    dps: float
    seconds: float
    stale: bool = False


@dataclass(frozen=True)
class Kill:
    boss: str
    seconds: float
    dps: float


class BossDps:
    """판독 한 번마다 step, 그사이에는 live(now)로 그릴 값을 읽는다."""

    def __init__(self, hp_of) -> None:
        self._hp_of = hp_of   # 보스 id → 체력 구간(없으면 빈 것)
        self.reset()

    def reset(self) -> None:
        self.boss: str | None = None
        self.started: float | None = None   # 처음 깎인 시각
        self._valid = False                 # 100·99에서 처음 읽힌 전투인가
        self._whole: int | None = None
        self._percent = 100.0
        self._seen_at: float | None = None  # 마지막 판독(보스바가 있든 없든)
        self._fresh_at: float | None = None  # 값을 제대로 읽은 마지막 때
        self._stale = False
        self._live: Live | None = None
        self._live_at = 0.0
        self._watch()

    def _watch(self) -> None:
        self._kill, self._gone = BossKill(), BossGone()

    def _begin(self, boss: str, whole: int) -> None:
        """새 전투."""
        self.reset()
        self.boss = boss
        self._valid = whole >= FIRST_HP and bool(self._hp_of(boss))

    def step(self, present: bool | None, boss: str | None, whole: int | None, frac: str | None, now: float,
             stale: bool = False) -> Kill | None:
        """present = 보스바가 보이나, whole·frac = 확정 HP 정수와 확실할 때의 소수 두 자리. 잡았으면 Kill(한 번)."""
        cut = self._seen_at is not None and now - self._seen_at > UNSEEN_SEC
        self._seen_at = now
        if present and (boss is None or whole is None):
            self._stale = True  # 바는 있는데 이름이나 값을 못 읽음 — 살았는지 사라졌는지 지금 상태를 그대로 둔다
            return None
        if present and not stale:
            self._read(boss, int(whole), frac, now, cut)
        elif self.boss is None:
            return None
        else:
            self._stale = True
        if cut and not present and self._gone.since is None:
            self._watch()       # 못 본 사이 사라짐 — 마지막 HP를 잊어 처치로 치지 않는다(45초 뒤 비움)
        killed = self._kill.step(present, whole, now)
        if not self._gone.step(present, whole, now):
            return None
        kill = self._result(self._gone.since) if killed else None   # since = 보스바가 사라진 때
        self.reset()
        return kill

    def _read(self, boss: str, whole: int, frac: str | None, now: float, cut: bool) -> None:
        restart = (self.boss != boss or whole == 100
                   or self._whole is not None and whole >= FIRST_HP > self._whole       # 99로 돌아옴(100을 못 본 재시도)
                   or cut and self._whole is not None and whole > self._whole + RISE)   # 못 본 사이 다른 전투
        if restart:
            self._begin(boss, whole)
            self._seen_at = now
        if self._valid and self.started is None and whole < 100:
            self.started = now  # 게임 표시가 99.99라 소수를 못 읽어도 정수 99로 안다
        if frac is not None and len(frac) == 2 and frac.isdigit():
            self._percent = whole + int(frac) / 100
        elif whole != self._whole:
            self._percent = float(whole)
        self._whole, self._fresh_at, self._stale = whole, now, False

    def _result(self, gone_at: float) -> Kill | None:
        if self.started is None or gone_at - self.started < 1:
            return None
        seconds = gone_at - self.started
        return Kill(self.boss, seconds, total_hp(self._hp_of(self.boss)) / seconds)

    def live(self, now: float) -> Live | None:
        """전투 중에 그릴 값. 1초에 한 번만 바뀌고, 못 읽는 동안은 마지막 값을 흐리게 두었다가 숨긴다
        (거의 잡은 보스가 사라졌으면 결과가 나올 때까지 흐리게 둔다)."""
        if self.started is None or self._whole is None or 100 - self._percent < SHOW_REMOVED:
            return None
        late = now - self._fresh_at
        if self._stale or late > UPDATE_SEC:
            if late > (BOSS_DEAD_RESET_SEC + UNSEEN_SEC if self._whole <= BOSS_DEAD_HP else HIDE_SEC):
                return None
            return None if self._live is None else Live(self._live.dps, self._live.seconds, True)
        if self._live is None or now - self._live_at >= UPDATE_SEC:
            seconds = max(1.0, now - self.started)
            self._live = Live(removed_hp(self._hp_of(self.boss), self._percent) / seconds, seconds)
            self._live_at = now
        return self._live


# ---- 기록(이 컴퓨터에만) ----
class Records:
    """보스마다 최근 RECENT개와 가장 빠른 것 — 걸린 초만 적는다(DPS는 지금 체력 값으로 계산해 기준이 늘 하나).

    {보스 id: {"recent": [{"sec", "at"}], "best": {"sec", "at"}}}. 설정 파일이 아니라 따로 두어 동기화로 서버에 올라가지 않는다."""

    def __init__(self, path) -> None:
        self._path = path
        self._data: dict[str, dict] = {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        for boss, entry in (data.items() if isinstance(data, dict) else ()):
            entry = entry if isinstance(entry, dict) else {}
            recent = entry.get("recent")
            recent = [r for r in recent if self._good(r)] if isinstance(recent, list) else []
            best = entry.get("best") if self._good(entry.get("best")) else None
            if recent or best:
                best = min([*recent, *([best] if best else [])], key=lambda r: r["sec"])
                self._data[boss] = {"recent": recent[-RECENT:], "best": best}

    @staticmethod
    def _good(record) -> bool:
        return isinstance(record, dict) and type(record.get("sec")) in (int, float) and 0 < record["sec"] < 86400

    def bosses(self) -> list[str]:
        return list(self._data)

    def last(self, boss: str) -> float | None:
        recent = self._data.get(boss, {}).get("recent")
        return recent[-1]["sec"] if recent else None

    def best(self, boss: str) -> float | None:
        entry = self._data.get(boss)
        return entry["best"]["sec"] if entry else None

    def add(self, boss: str, seconds: float, at: float) -> None:
        record = {"sec": round(seconds, 1), "at": int(at)}
        entry = self._data.setdefault(boss, {"recent": [], "best": record})
        entry["recent"] = [*entry["recent"], record][-RECENT:]
        if record["sec"] < entry["best"]["sec"]:
            entry["best"] = record
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_name(self._path.name + ".tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            _log.warning("보스 DPS 기록 저장 실패", exc_info=True)
