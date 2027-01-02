"""오버레이 공용 부품 2단계 A(docs/overlay-host-spec.md 6절) — 보스 패턴 경고·다음 패턴 목록·헤일로 2개·쿨다운 미리듣기.

보이기 표는 test_overlay_table.py, 순수 판단·모양·경계는 test_overlay_host.py.
"""

import pytest
from PySide6.QtCore import QPoint, QRect

from mabinogi_addon import autofind_regions, config, setup_state
from mabinogi_addon.ui.overlay_host import host
from overlay_rig import GAME, OTHER, OWN_OTHER, Rig
from test_navigation import window  # noqa: F401
from test_overlay_host import _Screen, game_on
from test_screen_edit import expand, lock_all, put, set_creator, start

GROUP_A = ("boss_warn", "boss_upcoming", "halo_countdown", "halo_warning")


def _widgets(w):
    boss, halo = w.boss_tab, w.boss_tab.halo_capture
    return {"boss_warn": boss._overlay, "boss_upcoming": boss._upcoming,
            "halo_countdown": halo._countdown, "halo_warning": halo._warning}


def _buttons(w):
    boss, halo = w.boss_tab, w.boss_tab.halo_capture
    return {"boss_warn": boss.warn_lock_btn, "boss_upcoming": boss.upcoming_lock_btn,
            "halo_countdown": halo.countdown_lock, "halo_warning": halo.warn_lock}


# ---- 켜짐 기준 ----
@pytest.mark.parametrize("auto", [False, True])
@pytest.mark.parametrize("on", [False, True])
def test_enabled_now_equals_edit_list_rule(monkeypatch, auto, on):
    box = {"x": 1, "y": 2, "w": 120, "h": 36}
    monkeypatch.setattr(autofind_regions, "active", lambda: auto)
    monkeypatch.setattr(autofind_regions, "use_on", lambda key: on)
    region = box if on or auto else None   # 자동 찾기에서는 영역이 있어도 사용 값이 기준
    raw = {"bossPattern": {"box": region}, "haloTimer": {"box": region}}
    for key in ("boss", "halo_timer"):
        assert setup_state.enabled_now(key, region) == setup_state.enabled(key, raw) == on, key


def test_overlay_tick_does_not_read_config_file(window, monkeypatch):
    """0.25초 판단이 설정 파일을 읽지 않음(풀림·잠김 모두)."""
    rig = Rig(*window, monkeypatch)
    rig.front = GAME
    rig.settle()
    # 저장 자리가 없는 창은 기본 자리를 계산하는데 그 길도 읽지 않아야 함
    reads = []
    real = config._read_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: reads.append(1) or real(*a, **k))
    for _ in range(4):
        host().refresh(*GROUP_A)
    assert reads == []


# ---- 꺼진 기능 ----
def test_turned_off_tab_unlock_changes_button_and_saving_but_shows_nothing(window, monkeypatch):
    rig = Rig(*window, monkeypatch, enabled=False)
    rig.front = OWN_OTHER
    w = rig.w
    lock_all(w)
    for key, button in _buttons(w).items():
        assert button.text() == "위치 잠금됨", key
        button.click()
        assert button.text() == "위치 잠금", key
    rig.settle()
    assert not any(ov.isVisible() for ov in _widgets(w).values())
    saved = config.load_boss_pattern()
    assert saved["warnLocked"] is False and saved["upcomingLocked"] is False


def test_preview_works_when_off_and_unlocked_in_tab(window, monkeypatch):
    """기능이 꺼져 견본이 안 뜨는 상태에서는 탭 잠금이 풀려 있어도 '알림 미리보기'가 잠긴 모양으로 뜬다."""
    rig = Rig(*window, monkeypatch, enabled=False)
    rig.lock_all(False)
    rig.front = OWN_OTHER
    rig.settle()
    boss, halo = rig.w.boss_tab, rig.w.boss_tab.halo_capture
    boss._preview_warning()
    halo.preview_alert.click()
    rig.settle(600, expire=False)
    for ov in (boss._overlay, halo._warning):
        assert ov.isVisible() and ov.locked and ov.previewing()
    halo._preview_until = float("-inf")
    rig.settle()
    assert not boss._overlay.isVisible() and not halo._warning.isVisible()


@pytest.mark.autofind_default
@pytest.mark.parametrize("enabled", [True, False])
def test_tab_unlock_and_edit_check_show_same_windows(window, monkeypatch, enabled):
    """켠 기능: 탭에서 푼 창 = 편집에서 체크한 창. 꺼진 기능: 탭은 0개, 편집('끈 기능도')은 그대로 뜸. 끝나면 남는 창 0개."""
    rig = Rig(*window, monkeypatch, enabled=enabled)
    w, app = rig.w, rig.app
    set_creator(monkeypatch, w)
    if not enabled:
        setup_state.save_enabled("boss", False)   # 새 설치에서는 켜진 채 시작
    w.boss_tab.show_upcoming.setChecked(True)   # 목록은 '표시'를 켰을 때만 경고와 같이
    rig.content = False
    rig.front = OWN_OTHER
    lock_all(w)
    for button in _buttons(w).values():
        button.click()
    rig.settle()
    from_tab = {k for k, ov in _widgets(w).items() if ov.isVisible()}
    for button in _buttons(w).values():
        button.click()
    rig.settle()
    assert not any(ov.isVisible() for ov in _widgets(w).values())   # 다시 잠금 = 0개
    ed = start(w, app)
    try:
        expand(ed)
        for key in ("boss", "halo"):
            put(ed, key)
        from_edit = {k for k, ov in _widgets(w).items() if ov.isVisible()}
    finally:
        ed.finish()
    assert from_edit == set(GROUP_A)
    assert from_tab == (from_edit if enabled else set())
    rig.settle()
    assert not any(ov.isVisible() for ov in _widgets(w).values())


# ---- 잠금 저장 ----
def test_unlocked_while_hidden_saves_and_restarts_unlocked(window, monkeypatch):
    """풀어 둔 창은 숨은 동안 부품이 잠금 모양으로 둔다 — 그때 저장해도 설정은 풀림 그대로."""
    from mabinogi_addon.ui.boss_tab import BossTab
    rig = Rig(*window, monkeypatch)
    boss = rig.w.boss_tab
    rig.lock_all(False)
    rig.front = OTHER
    rig.settle()
    assert not boss._overlay.isVisible() and not boss._upcoming.isVisible()
    boss._save()
    saved = config.load_boss_pattern()
    assert saved["warnLocked"] is False and saved["upcomingLocked"] is False
    again = BossTab(rig.w._watcher)
    try:
        assert not again.warn_lock_btn.isChecked() and not again.upcoming_lock_btn.isChecked()
        assert not host().locked("boss_warn") and not host().locked("boss_upcoming")
        # 헤일로 잠금은 저장하지 않는 값 — 켜면 늘 잠김
        assert again.halo_capture.warn_lock.isChecked() and again.halo_capture.countdown_lock.isChecked()
        assert host().locked("halo_warning") and host().locked("halo_countdown")
    finally:
        again.shutdown()


def test_halo_sound_follows_lock_setting_not_hidden_window(window, monkeypatch, sounds):
    """풀어 두면(위치 맞추는 중) 실제 경고 소리는 안 남 — 창이 숨어 잠금 모양이어도 설정값으로 판단."""
    rig = Rig(*window, monkeypatch)
    halo = rig.w.boss_tab.halo_capture
    rig.lock_all(True)
    halo.warn_lock.click()
    halo._warning.set_locked(True)   # 숨은 동안의 모양
    rig.front = GAME
    halo.sound.setChecked(True)
    sounds.clear()
    halo._play_warning()
    assert sounds == []
    halo.warn_lock.click()
    halo._play_warning()
    assert sounds == ["play"]


# ---- 옛 설정 ----
def test_old_config_keeps_positions_and_locks(window, monkeypatch):
    from mabinogi_addon.ui.boss_tab import BossTab
    w, _app = window
    raw = config._read_local_config()
    raw["haloTimer"] = {"box": {"x": 9, "y": 9, "w": 119, "h": 42}, "warnPos": {"x": 310, "y": 320},
                        "countdownPos": {"x": 410, "y": 420}}
    config._write_local_config(raw)
    config.save_boss_pattern({"warnPos": {"x": 110, "y": 120}, "upcomingPos": {"x": 210, "y": 220},
                              "warnLocked": True, "upcomingLocked": False})
    before = config._read_local_config()
    tab = BossTab(w._watcher)
    try:
        spots = [(ov.x(), ov.y()) for ov in (tab._overlay, tab._upcoming, tab.halo_capture._warning,
                                             tab.halo_capture._countdown)]
        assert spots == [(110, 120), (210, 220), (310, 320), (410, 420)]
        host().refresh()
    finally:
        tab.shutdown()
    after = config._read_local_config()
    assert after["haloTimer"] == before["haloTimer"] and after["bossPattern"] == before["bossPattern"]


# ---- 자리 ----
def test_default_spots_on_secondary_game_monitor_saved_spot_stays(window, monkeypatch):
    """게임이 기본 모니터가 아닌 곳(왼쪽 -1920)이면 저장 자리 없는 네 창 모두 그 모니터에. 저장 자리는 그대로."""
    w, _app = window
    left = QRect(-1920, 0, 1920, 1080)
    game_on(monkeypatch, w, (-1800, 100, -200, 1000), [_Screen(0, 0, 1707, 960, 1.5), _Screen(-1920, 0, 1920, 1080)])
    w.boss_tab.halo_capture.follow_default()
    host().follow_default("boss_upcoming")
    for key, ov in _widgets(w).items():
        geo = ov.frameGeometry()
        assert left.contains(geo.topLeft()) and left.contains(geo.bottomRight()), (key, geo)
    up = w.boss_tab._upcoming
    assert (up.x(), up.y()) == (-1920 + 480, 432)
    up.move(700, 300)
    up.moved.emit()   # 끌어 놓음 = 저장
    host().follow_default("boss_upcoming")
    host().refresh("boss_upcoming")
    assert (up.x(), up.y()) == (700, 300) and config.load_boss_pattern()["upcomingPos"] == {"x": 700, "y": 300}


def test_upcoming_default_spot_unchanged_on_one_monitor(window, monkeypatch):
    monkeypatch.setattr(host(), "game_area", lambda full=False: QRect(0, 0, 1920, 1080))
    boss = window[0].boss_tab
    assert boss._upcoming_default(boss._upcoming) == QPoint(480, 432)


def test_reset_button_targets_unchanged(window, monkeypatch):
    """'체크한 창 기본 자리로' 대상 = 보스 체력 바·보스 패턴 경고·헤일로·쿨다운 추적(다음 패턴 목록은 아님)."""
    set_creator(monkeypatch, window[0])
    assert {t.key for t in host().edit_targets() if t.reset is not None} == {"boss_bar", "boss_dps", "boss", "halo", "cooldown"}


# ---- 미리듣기 ----
@pytest.fixture
def sounds(monkeypatch):
    """소리 재생기 대신 기록: 만든 것마다 'play'·'stop'."""
    from PySide6.QtCore import QObject

    from mabinogi_addon.ui import notifier
    log = []

    class Fake(QObject):
        def __init__(self, _paths, parent=None, volume=1.0):
            super().__init__(parent)

        def play(self, *_a, **_k):
            log.append("play")

        def stop(self):
            log.append("stop")

    monkeypatch.setattr(notifier, "SoundNotifier", Fake)
    return log


@pytest.fixture
def cooldown(window, monkeypatch, sounds):
    w, _app = window
    set_creator(monkeypatch, w)
    section = w.debuff_tab.cooldown
    section.sound.setChecked(False)
    sounds.clear()
    section.sound.setChecked(True)
    assert sounds == ["play"]
    return w, section, sounds


def test_cooldown_sound_preview_plays_to_the_end(cooldown):
    """고칠 것 6: 세는 줄이 없어도 0.25초 틱이 미리듣기(1.85초)를 끊지 않음."""
    _w, section, log = cooldown
    for _ in range(12):   # 3초
        section._tick()
    assert log == ["play"]


@pytest.mark.parametrize("how", ["sound_off", "pause", "shutdown"])
def test_cooldown_sound_preview_stops_at_once(cooldown, how):
    w, section, log = cooldown
    section._tick()
    if how == "sound_off":
        section.sound.setChecked(False)
    elif how == "pause":
        w._set_paused(True, quiet=True)
        section._tick()
    else:
        section.shutdown()
    assert log == ["play", "stop"]


def test_halo_sound_preview_is_not_cut_by_ticks(window, monkeypatch, sounds):
    """헤일로 미리듣기(1.08초)는 미리보기 2.5초 동안 틱이 끊지 않음 — 쿨다운 같은 문제 없음(확인용)."""
    import mabinogi_addon.ui.halo_capture_section as module
    rig = Rig(*window, monkeypatch)
    halo = rig.w.boss_tab.halo_capture
    halo.sound.setChecked(True)
    rig.front = OWN_OTHER
    now = [100.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    sounds.clear()
    halo.preview_alert.click()
    for _ in range(4):   # 0.5초씩 2초
        now[0] += .5
        halo._tick()
    assert sounds == ["play"]
    rig.w._set_paused(True, quiet=True)
    assert sounds == ["play", "stop"]
