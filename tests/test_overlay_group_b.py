"""오버레이 공용 부품 2단계 B(docs/overlay-host-spec.md 6절) — 버프·디버프 목록.

보이기 표는 test_overlay_table.py, 순수 판단·모양·경계는 test_overlay_host.py, 디버프 게이트는 test_debuff_boss_gate.py.
"""

import pytest
from PySide6.QtCore import QPoint

from mabinogi_addon import autofind_regions, config
from mabinogi_addon.ui.buff_controller import BuffController
from mabinogi_addon.ui.overlay_host import host
from overlay_rig import GAME, OTHER, Rig
from test_navigation import window  # noqa: F401
from test_screen_edit import lock_all, set_creator, start

NAMES = {"buff": "buffTracker", "debuff": "debuffTracker"}


def _parts(w, key):
    return getattr(w, key + "_overlay"), getattr(w, key + "_tab"), getattr(w, key + "_controller")


def test_overlay_tick_does_not_read_config_file(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    rig.front = GAME
    rig.settle()
    reads = []
    real = config._read_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: reads.append(1) or real(*a, **k))
    for _ in range(4):
        host().refresh(*NAMES)
    assert reads == []


@pytest.mark.parametrize("key", NAMES)
def test_turned_off_tab_unlock_saves_but_shows_nothing(window, monkeypatch, key):
    rig = Rig(*window, monkeypatch, enabled=False)
    overlay, tab, _ = _parts(rig.w, key)
    rig.lock_all(True)
    assert config.load_overlay_state(NAMES[key])["locked"] is True
    tab.lock_btn.click()
    host().refresh()
    assert not overlay.isVisible() and overlay.locked
    assert not tab.lock_btn.isChecked() and config.load_overlay_state(NAMES[key])["locked"] is False


@pytest.mark.parametrize("key", NAMES)
@pytest.mark.parametrize("saved_box,use,want", [(True, False, False), (False, True, True)])
def test_enabled_follows_autofind_use_value(window, monkeypatch, key, saved_box, use, want):
    """자동 찾기가 켜져 있으면 저장 영역이 아니라 사용 값이 기준."""
    w, _app = window
    monkeypatch.setattr(autofind_regions, "active", lambda: True)
    monkeypatch.setattr(autofind_regions, "use_on", lambda _k: use)
    if saved_box:
        w._buff_regions[key] = {"x": 1, "y": 2, "w": 300, "h": 80}
    assert host().view(host().slot(key)).active is want


@pytest.mark.parametrize("key", NAMES)
def test_unlocked_while_hidden_saves_and_restarts_unlocked(window, monkeypatch, key):
    """풀어 둔 창은 숨은 동안 부품이 잠금 모양으로 둔다 — 그때(끌기 저장·종료 저장) 저장해도 설정은 풀림 그대로."""
    rig = Rig(*window, monkeypatch)
    w = rig.w
    overlay, tab, _ = _parts(w, key)
    rig.lock_all(False)
    rig.front = OTHER
    tab.window_check.setChecked(False)  # 켜 둔 창을 숨김 → 잠금 모양
    rig.settle()
    assert not overlay.isVisible() and overlay.locked
    w._save_overlay_state()
    w._save_debuff_overlay_state()
    assert config.load_overlay_state(NAMES[key])["locked"] is False
    w._buff_locks[key] = True   # 다시 켠 것처럼 저장값에서 되살림
    w._restore_overlay(key, tab)
    assert not tab.lock_btn.isChecked() and not host().locked(key)


@pytest.mark.parametrize("key", NAMES)
def test_new_controller_is_used_without_registering_again(window, monkeypatch, key):
    """추적을 다시 시작해 컨트롤러가 바뀌어도 등록은 하나 — 내용·앞 창은 지금 컨트롤러에서."""
    rig = Rig(*window, monkeypatch)
    w = rig.w
    overlay, _tab, _ = _parts(w, key)
    rig.lock_all(True)
    rig.settle()
    slot = host().slot(key)
    assert overlay.isVisible()
    setattr(w, key + "_controller", None)
    w._refresh_buff_overlay(key)
    assert not overlay.isVisible()  # 추적 멈춤
    new = BuffController(overlay, {}, {}, watcher=w._watcher, on_change=lambda: w._refresh_buff_overlay(key))
    setattr(w, key + "_controller", new)
    new._on_foreground_changed(True, False)
    assert not overlay.isVisible()  # 아직 내용 없음
    new._items = [object()]
    new._on_foreground_changed(True, False)
    assert overlay.isVisible() and host().slot(key) is slot and slot.widget is overlay


@pytest.mark.parametrize("key", NAMES)
def test_old_config_keeps_position_and_lock_and_drag_saves_same_format(window, key):
    w, _app = window
    overlay, tab, _ = _parts(w, key)
    config.save_overlay_state(-1500, 240, True, NAMES[key])  # 보조 모니터 자리도 그대로
    w._restore_overlay(key, tab)
    assert (overlay.x(), overlay.y()) == (-1500, 240) and tab.lock_btn.isChecked() and host().locked(key)
    host().refresh()
    assert config.load_overlay_state(NAMES[key]) == {"x": -1500, "y": 240, "locked": True}
    overlay.move(QPoint(33, 44))
    overlay.moved.emit()  # 끌어 놓음
    assert config.load_overlay_state(NAMES[key]) == {"x": 33, "y": 44, "locked": True}


@pytest.mark.parametrize("key", NAMES)
def test_edit_check_shows_without_touching_tab_lock(window, monkeypatch, key):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    overlay, tab, _ = _parts(w, key)
    ed = start(w, app)
    try:
        ed.panel.show_off.setChecked(True)
        ed.panel.boxes[key].setChecked(True)
        assert overlay.isVisible() and not overlay.locked and tab.lock_btn.isChecked()
    finally:
        ed.finish()
    assert not overlay.isVisible() and overlay.locked and tab.lock_btn.isChecked()
    assert config.load_overlay_state(NAMES[key])["locked"] is True


def test_edit_finish_locks_window_left_unlocked_in_tab(window, monkeypatch):
    """탭에서 풀어 둔 채 편집 → 끝내면 잠금으로 저장하고 버튼도 맞춤(예전과 같음)."""
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    w.buff_tab.lock_btn.click()
    ed = start(w, app)
    ed.panel.show_off.setChecked(True)
    ed.panel.boxes["buff"].setChecked(True)
    ed.finish()
    assert w.buff_tab.lock_btn.isChecked() and config.load_overlay_state("buffTracker")["locked"] is True
