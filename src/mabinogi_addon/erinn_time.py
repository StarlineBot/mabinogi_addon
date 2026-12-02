"""에린 시각(기획 12-02 — docs/pet-game-awareness-spec.md 1절, 알파: 화면을 읽지 않고 계산만).

에린 하루 = 현실 36분(2160초), 현실 하루 86400초 = 에린 40일. 기준은 한국 시각(UTC+9 고정 — PC 시간대와 무관하게 UTC에서 계산)
자정부터 지난 초 s: 에린 초 = (s mod 2160) × 40. 검증(기획): 시각이 파일 이름에 있는 스크린샷 6장의 화면 시계(10분 단위 내림)와 일치.
"""
from __future__ import annotations

import time

KST_OFFSET = 9 * 3600
REAL_DAY = 86400
ERINN_DAY_REAL = 2160            # 에린 하루 = 현실 2160초
ERINN_SCALE = REAL_DAY // ERINN_DAY_REAL   # 40 — 현실 1초 = 에린 40초
NIGHT_START, NIGHT_END = 18, 6   # 에린 밤 18:00 ~ 06:00
# 게임 쪽 기준이 현실 시계보다 앞선 만큼(현실 초) — 계산 때 now + 이 값. 사용자 실측(12-02): 앱이 게임보다 에린 30분(현실 45초) 늦음
# (앱 8:30일 때 게임 9:00, 현실 09:54:18에 게임 12:40·앱 12:12). 10-30 스크린샷 6장은 0에서 맞았음 — 그 사이 게임 기준이 45초
# 밀림(조금씩인지 한 번에인지는 자료 없음). 게임 시계 화면 읽기 자동 보정은 하지 않음(사용자: 시계 위치가 사람마다 달라). 바뀌면 이 값만.
ERINN_OFFSET_SECONDS = 45


def erinn_hm(utc_epoch: float | None = None, offset: float = ERINN_OFFSET_SECONDS) -> tuple[int, int]:
    """그 순간(UTC 초, 없으면 지금)의 에린 (시, 분) — 현실 시각 + offset(게임 기준 보정)으로 계산."""
    now = (time.time() if utc_epoch is None else utc_epoch) + offset
    kst_seconds = int(now + KST_OFFSET) % REAL_DAY
    erinn = (kst_seconds % ERINN_DAY_REAL) * ERINN_SCALE
    return erinn // 3600, (erinn % 3600) // 60


def is_night(hour: int) -> bool:
    """에린 밤(18:00~06:00) — 이번엔 표시에 쓰지 않음(대사용)."""
    return hour >= NIGHT_START or hour < NIGHT_END


def erinn_text(utc_epoch: float | None = None) -> str:
    """'HH:MM'(24시간, 분까지 — 10분 내림 하지 않음: 사용자가 게임 시계와 비교)."""
    hour, minute = erinn_hm(utc_epoch)
    return f"{hour:02d}:{minute:02d}"
