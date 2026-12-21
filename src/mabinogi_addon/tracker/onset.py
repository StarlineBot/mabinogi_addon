"""'새로 나타남(걸림)' 공용 규칙 — 쿨다운 알림의 시작 시각(버프 엔진·디버프 엔진이 같이 씀, QA 반려 12-21).

엔진은 아이콘마다 '판정 가능한 화면에서 못 본 시간'(missing)을 들고 있다.
- 처음엔 기록 없음 = 엔진이 켜진 뒤 아직 '없음'을 본 적 없음.
- 판정 가능한 화면에서 없음 → 기록 없으면 '없음을 봄'(무한대), 있으면 빈틈 += dt.
- 보임 확정 → 빈틈이 ONSET_GAP_SEC 이상이었을 때만 '새로 나타남'. 기록이 없었으면(켜질 때 이미 떠 있던 것) 새로 나타남이 아니다
  — 앱을 다시 켜면 이미 걸려 있던 효과를 '방금 걸림'으로 보고 쿨다운을 재시작 시각부터 세던 것(사용자 실측 12-21).
판정 불가 화면(버프: 상태창 가림, 디버프: 줄 안 보임·보스 없음)은 엔진이 absent를 부르지 않는다 — 없음을 본 것이 아님.
"""

from __future__ import annotations

import math

# 이만큼(초) 넘게 안 보이다가 다시 나타나야 '새 시작' — 한두 프레임 놓침·갱신은 같은 것으로 본다.
ONSET_GAP_SEC = 3.0
# 틱 사이가 이보다 길면(멈춤·캡처 끊김) 이만큼만 빈틈으로 센다.
ONSET_TICK_MAX_SEC = 2.0


def absent(missing: dict[str, float], bid: str, dt: float) -> None:
    """판정 가능한 화면에서 못 봄 — 처음이면 '없음을 봄'(무한대), 아니면 빈틈을 늘린다."""
    missing[bid] = missing.get(bid, math.inf) + dt


def present(missing: dict[str, float], bid: str) -> bool:
    """보임 확정 — 새로 나타났으면 True(없음을 본 적 있고 그 빈틈이 ONSET_GAP_SEC 이상). 빈틈은 0으로."""
    gap = missing.get(bid)
    missing[bid] = 0.0
    return gap is not None and gap >= ONSET_GAP_SEC
