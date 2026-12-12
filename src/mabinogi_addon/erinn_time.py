"""에린 시각(기획 12-02 — docs/pet-game-awareness-spec.md 1절, 알파: 화면을 읽지 않고 계산만).

에린 하루 = 현실 36분(2160초), 현실 하루 86400초 = 에린 40일. 기준은 한국 시각(UTC+9 고정 — PC 시간대와 무관하게 UTC에서 계산)
자정부터 지난 초 s: 에린 초 = (s mod 2160) × 40. 검증(기획): 시각이 파일 이름에 있는 스크린샷 6장의 화면 시계(10분 단위 내림)와 일치.
"""
from __future__ import annotations

import math
import time

KST_OFFSET = 9 * 3600
REAL_DAY = 86400
ERINN_DAY_REAL = 2160            # 에린 하루 = 현실 2160초
ERINN_SCALE = REAL_DAY // ERINN_DAY_REAL   # 40 — 현실 1초 = 에린 40초
NIGHT_START, NIGHT_END = 19, 7   # 에린 밤 19:00 ~ 07:00(사용자 12-12 — 전엔 18~6)
# 게임 쪽 기준이 현실 시계보다 앞선 만큼(현실 초) — 계산 때 now + 이 값. 사용자 실측(12-02): 앱이 게임보다 에린 30분(현실 45초) 늦음
# (앱 8:30일 때 게임 9:00, 현실 09:54:18에 게임 12:40·앱 12:12). 10-30 스크린샷 6장은 0에서 맞았음 — 그 사이 게임 기준이 45초
# 밀림(조금씩인지 한 번에인지는 자료 없음). 게임 시계 화면 읽기 자동 보정은 하지 않음(사용자: 시계 위치가 사람마다 달라). 바뀌면 이 값만.
# 실측 흐름: 10-30 0초 · 11-04 −5~−20초 · 12-02 +45초 · 12-12 0초(0.72.1 후보에서 제작자 보정 −30분이 맞음 = 기본 45초를 빼면 맞음).
ERINN_OFFSET_SECONDS = 0
REAL_PER_ERINN_MIN = ERINN_DAY_REAL / (24 * 60)   # 에린 1분 = 현실 1.5초
OFFSET_MIN_RANGE = (-180, 180)   # 사용자 보정(에린 분, 알람 탭 — docs/alarm-spec.md 6절)
_user_minutes = 0   # 알람 탭이 config alarms.erinnOffsetMinutes를 읽어 넣음(set_user_minutes) — 여기선 설정을 읽지 않음


def set_user_minutes(minutes: int) -> None:
    """사용자 보정(에린 분) — 앱의 모든 에린 시각(알람·캐릭터 밤 대사·게임 위 에린 시각)에 더해짐."""
    global _user_minutes
    lo, hi = OFFSET_MIN_RANGE
    _user_minutes = max(lo, min(hi, int(minutes)))


def user_minutes() -> int:
    return _user_minutes


def offset_seconds() -> float:
    """계산에 더할 현실 초 = 기본(ERINN_OFFSET_SECONDS) + 사용자 보정 분 × 1.5초."""
    return ERINN_OFFSET_SECONDS + _user_minutes * REAL_PER_ERINN_MIN


def erinn_hm(utc_epoch: float | None = None, offset: float | None = None) -> tuple[int, int]:
    """그 순간(UTC 초, 없으면 지금)의 에린 (시, 분) — 현실 시각 + offset(없으면 offset_seconds(): 기본 + 사용자 보정)으로 계산."""
    now = (time.time() if utc_epoch is None else utc_epoch) + (offset_seconds() if offset is None else offset)
    erinn = int(((now + KST_OFFSET) % ERINN_DAY_REAL) * ERINN_SCALE)   # 보정이 1.5초 단위라 소수 초까지
    return erinn // 3600, (erinn % 3600) // 60


def is_night(hour: int) -> bool:
    """에린 밤(19:00~07:00) — 이번엔 표시에 쓰지 않음(대사용)."""
    return hour >= NIGHT_START or hour < NIGHT_END


def erinn_text(utc_epoch: float | None = None) -> str:
    """'HH:MM'(24시간, 분까지 — 10분 내림 하지 않음: 사용자가 게임 시계와 비교)."""
    hour, minute = erinn_hm(utc_epoch)
    return f"{hour:02d}:{minute:02d}"


def real_times(erinn_minute: int, start: float, end: float, offset: float | None = None) -> list[float]:
    """(start, end] 안에서 에린 시각이 erinn_minute(0시부터 분)이 되는 현실 시각(UTC 초)들 — 현실 36분마다 되풀이.
    (t + offset + KST) mod 2160 = 에린 초 / 40 을 푼 것."""
    off = offset_seconds() if offset is None else offset
    phase = (erinn_minute % (24 * 60)) * REAL_PER_ERINN_MIN - off - KST_OFFSET
    k = math.floor((start - phase) / ERINN_DAY_REAL) + 1
    out = []
    t = phase + k * ERINN_DAY_REAL
    while t <= end:
        if t > start:
            out.append(t)
        t += ERINN_DAY_REAL
    return out


def next_real_time(erinn_minute: int, now: float, offset: float | None = None) -> float:
    """now 뒤 처음으로 그 에린 시각이 되는 현실 시각."""
    return real_times(erinn_minute, now, now + ERINN_DAY_REAL, offset)[0]
