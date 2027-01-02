"""오버레이 '지금 동작 표'(docs/overlay-host-spec.md 6-2) — 공용 부품으로 옮기기 전·후가 같아야 한다.

칸 = 게임 앞 · 우리 앱 앞(그 화면) · 우리 앱 앞(딴 화면) · 다른 프로그램 앞. O = 보임.
열 = 잠김 · 풀림 · 잠김+일시정지 · 풀림+일시정지.
바뀌어도 되는 칸은 명세 6-4에 적힌 것뿐 — 바꿀 때 그 줄에 번호와 예전 값을 적는다.
"""

import pytest

from overlay_rig import GAME, OTHER, OWN_OTHER, OWN_PAGE, Rig
from test_navigation import window  # noqa: F401

# 기능을 켰고 실제로 보여 줄 내용이 있음(버프 있음·보스바 있음·판독 값 있음·울릴 알람 있음·요리창 열림)
WITH_CONTENT = {
    "버프 목록": ("O---", "OOO-", "----", "----"),
    "디버프 목록": ("O---", "OOO-", "----", "----"),
    "보스 체력 바": ("OO--", "OOO-", "----", "----"),
    "보스 DPS": ("OO--", "OOO-", "----", "----"),
    "보스 패턴 경고": ("OOO-", "OOO-", "----", "----"),   # 6-4의 2: 풀림 OOOO → OOO-
    "다음 패턴 목록": ("OOO-", "OOO-", "----", "----"),
    "헤일로 카운트다운": ("O---", "OOO-", "----", "----"),   # 6-4의 2: 풀림 OOOO → OOO-
    "헤일로 경고": ("O---", "OOO-", "----", "----"),   # 6-4의 2: 풀림 OOOO → OOO-
    "도르카": ("OO--", "OO--", "----", "----"),
    "생명·마나·스태미나 바": ("OO--", "OO--", "----", "----"),
    "단축바 조각": ("OO--", "OO--", "----", "----"),
    "스킬 쿨다운": ("OO--", "OOO-", "----", "----"),
    "메모": ("O---", "OOO-", "----", "----"),
    "알람 목록": ("O---", "OOO-", "O---", "OOO-"),
    "알바 메모": ("O---", "OOO-", "O---", "OOO-"),
    "요리 게이지": ("OO--", "OO--", "OO--", "OO--"),
    "사용자 오버레이": ("OO--", "OO--", "----", "----"),
    "FPS 표시": ("O---", "OOO-", "----", "----"),   # 6-4의 3: 풀림 O--- → OOO-(자리 잡기 견본)
}
# 기능은 켰는데 보여 줄 내용이 없음(버프 없음·보스 없음·판독 실패·알람 없음·요리창 꺼짐)
NO_CONTENT = {
    "버프 목록": ("----", "OOO-", "----", "----"),
    "디버프 목록": ("----", "OOO-", "----", "----"),
    "보스 체력 바": ("----", "OOO-", "----", "----"),
    "보스 DPS": ("----", "OOO-", "----", "----"),
    "보스 패턴 경고": ("----", "OOO-", "----", "----"),   # 6-4의 2: 풀림 OOOO → OOO-
    "다음 패턴 목록": ("----", "OOO-", "----", "----"),
    "헤일로 카운트다운": ("----", "OOO-", "----", "----"),   # 6-4의 2: 풀림 OOOO → OOO-
    "헤일로 경고": ("----", "OOO-", "----", "----"),   # 6-4의 2: 풀림 OOOO → OOO-
    "도르카": ("OO--", "OO--", "----", "----"),
    "생명·마나·스태미나 바": ("----", "----", "----", "----"),
    "단축바 조각": ("OO--", "OO--", "----", "----"),
    "스킬 쿨다운": ("----", "OOO-", "----", "----"),
    "메모": ("O---", "OOO-", "----", "----"),
    "알람 목록": ("----", "OOO-", "----", "OOO-"),   # 6-4의 3: 풀림 -OO- → OOO-
    "알바 메모": ("O---", "OOO-", "O---", "OOO-"),
    "요리 게이지": ("----", "----", "----", "----"),
    "사용자 오버레이": ("OO--", "OO--", "----", "----"),
    "FPS 표시": ("----", "OOO-", "----", "----"),   # 측정값 없음(예전 표는 값이 늘 있는 것으로 재 O---), 6-4의 3: 풀림이면 견본
}
# 기능이 꺼진 채 탭 '위치 잠금'만 풂
TURNED_OFF = {name: "----" for name in WITH_CONTENT}   # 6-4의 1: 보스 패턴 경고·헤일로 2개 OOOO → ----
# 버프·디버프도 OOOO → ----(6-4의 1과 같은 규칙, 묶음 B — 예전엔 꺼진 채 잠갔다 풀면 뜨고 계속 남음)


def _measure(rig):
    out = {}
    for paused in (False, True):
        for locked in (True, False):
            rig.lock_all(locked)
            rig.w._set_paused(paused, quiet=True)
            for name, cells in rig.table().items():
                out.setdefault(name, []).append(cells)
    return {name: tuple(cells) for name, cells in out.items()}


def test_enabled_features_with_content(window, monkeypatch):
    assert _measure(Rig(*window, monkeypatch)) == WITH_CONTENT


def test_enabled_features_without_content(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    rig.content = False
    assert _measure(rig) == NO_CONTENT


def test_turned_off_features_unlocked_in_tab(window, monkeypatch):
    rig = Rig(*window, monkeypatch, enabled=False)
    rig.lock_all(True)    # 잠금 기본값이 풀림인 창도 버튼을 실제로 눌러 풀게(안 누르면 재지 못함)
    rig.lock_all(False)
    assert rig.table() == TURNED_OFF


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("front", [GAME, OWN_PAGE, OWN_OTHER, OTHER])
def test_alert_preview_shows_anywhere_for_its_time(window, monkeypatch, enabled, front):
    """'알림 미리보기'(사용자가 누름): 기능이 꺼져 있어도, 어느 창이 앞이어도 정해진 시간 동안 보이고 시간이 지나면 사라짐."""
    rig = Rig(*window, monkeypatch, enabled=enabled)
    rig.content = False
    rig.lock_all(True)
    rig.front = front
    rig.settle()
    boss, halo = rig.w.boss_tab, rig.w.boss_tab.halo_capture
    boss._preview_warning()
    halo.preview_alert.click()
    windows = {"보스 패턴 경고": (boss._overlay, "미리보기"), "헤일로 경고": (halo._warning, "헤일로 5초 전")}
    rig.settle(1200, expire=False)   # 미리보기 시간(2.5초) 안의 틱들
    for name, (ov, text) in windows.items():
        assert ov.isVisible() and text in ov._text and ov.locked, name
    assert not halo._countdown.isVisible()   # 미리보기는 그 창만
    halo._preview_until = float("-inf")
    rig.settle()
    assert not any(ov.isVisible() for ov, _ in windows.values())


def test_alert_preview_not_while_paused_and_keeps_sample(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    rig.content = False
    boss, halo = rig.w.boss_tab, rig.w.boss_tab.halo_capture
    rig.front = OWN_PAGE
    rig.lock_all(True)
    rig.w._set_paused(True, quiet=True)
    boss._preview_warning()
    halo.preview_alert.click()
    rig.settle(600, expire=False)
    assert not boss._overlay.isVisible() and not halo._warning.isVisible()
    rig.w._set_paused(False, quiet=True)
    rig.settle(600, expire=False)
    assert not boss._overlay.isVisible() and not halo._warning.isVisible()   # 멈춘 동안 누른 것이 나중에 뜨지 않음
    rig.lock_all(False)
    boss._preview_warning()
    halo.preview_alert.click()
    rig.settle(600, expire=False)
    for ov in (boss._overlay, halo._warning):   # 풀려 있으면 견본 그대로
        assert ov.isVisible() and not ov.locked and ov._text == ov._sample
