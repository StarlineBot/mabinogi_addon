"""화면 편집 목록(docs/screen-edit-mode-spec.md 2부) — 줄 차례만 정한다.

창은 모두 공용 부품(overlay_host)의 등록부에서 가져온다. 편집 풀기는 부품의 별도 상태라 탭 잠금 값·버튼을 건드리지 않는다
(docs/overlay-host-spec.md). 기본 자리로는 1부(가운데 알림 정리) 기본 자리가 있는 창만 — 보스 체력 바 → 패턴 경고 → 헤일로 → 쿨다운 추적.
"""

from __future__ import annotations

from .screen_edit import GROUPS, Target

# 차례를 정하고 싶을 때만 적는다. 없는 키도 자기 묶음(전투 보조·편의 기능) 끝에 등록한 차례로 나온다.
ORDER = (
    # 전투 보조 — 파티원 빠짐은 1-3(12-19)부터 게임 파티창 그 줄에 붙어 다녀 목록에 없음
    "buff", "debuff", "boss_bar", "boss_warn", "boss_upcoming", "halo", "cooldown",
    "dorcha", "stat_bars", "skillbar", "skill_cooldown",
    # 편의 기능
    "memo", "alarm", "part_time", "cooking", "custom", "fps",
)


def build(_mw) -> list[Target]:
    """등록한 창이 없는 기능(등록한 스킬이 없는 쿨다운, 켠 적 없는 요리 바, 추가한 적 없는 사용자 오버레이)은 줄도 없다."""
    from .overlay_host import host
    groups = {group: i for i, group in enumerate(GROUPS)}
    order = {key: i for i, key in enumerate(ORDER)}
    return sorted(host().edit_targets(),
                  key=lambda t: (groups.get(t.group, len(groups)), order.get(t.key, len(order))))
