"""오버레이 공용 부품 2단계 D(docs/overlay-host-spec.md 6절) — 메모·알람 목록·알바 메모·요리 게이지·사용자 오버레이·FPS.

보이기 표는 test_overlay_table.py, 순수 판단·모양·경계는 test_overlay_host.py.
"""

import copy

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QGuiApplication

from mabinogi_addon import config
from mabinogi_addon.ui.overlay_host import host
from overlay_rig import GAME, OTHER, OWN_OTHER, OWN_PAGE, Rig, open_page
from test_navigation import window  # noqa: F401
from test_screen_edit import lock_all, set_creator, start

GROUPS = ("memo", "alarm", "part_time", "cooking", "custom", "fps")


def _windows(group):
    return [s.widget for s in host().slots() if s.edit_group == group]


def _key(group):
    return next(s.key for s in host().slots() if s.edit_group == group)


def _saved_locked(w, group):
    return {"memo": lambda: config.load_memo()["locked"],
            "alarm": lambda: config.load_alarms()["overlay"]["locked"],
            "part_time": lambda: config.load_part_time_job()["overlay"]["locked"],
            "cooking": lambda: config.load_cooking_overlay()["locked"],
            "custom": lambda: all(o["locked"] for o in w.custom_overlay_tab._mgr.to_dicts()),
            "fps": lambda: config.load_overlay_state("frameMeter")["locked"]}[group]()


def _save(w, group):
    """창을 옮기지 않는 저장(글자·크기 등 다른 설정을 바꿀 때 도는 길)."""
    {"memo": lambda: w._on_memo_text("바꾼 메모"),
     "alarm": lambda: w.alarm_tab._on_scale(120),
     "part_time": lambda: w.part_time_tab._on_font(18),
     "cooking": lambda: w.cooking_tab._set_opacity(70),
     "custom": lambda: w.custom_overlay_tab._mgr.changed.emit(),
     "fps": lambda: w.optimization_tools._save_overlay()}[group]()


def test_overlay_tick_does_not_read_config_file(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    rig.front = GAME
    rig.settle()
    reads = []
    real = config._read_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: reads.append(1) or real(*a, **k))
    keys = [s.key for s in host().slots() if s.edit_group in GROUPS]
    assert len(keys) == 6
    for _ in range(4):
        host().refresh(*keys)
    assert reads == []


@pytest.mark.parametrize("group", GROUPS)
def test_unlocked_while_hidden_saves_unlocked(window, monkeypatch, group):
    """풀어 둔 창이 숨은 동안 저장해도 저장된 잠금은 풀림 그대로(6-5)."""
    rig = Rig(*window, monkeypatch)
    rig.lock_all(True)
    rig.lock_all(False)
    rig.settle()
    rig.front = OTHER
    rig.settle()
    assert not any(ov.isVisible() for ov in _windows(group) if ov is not None)
    for ov in _windows(group):
        ov.set_locked(True)
    _save(rig.w, group)
    assert not _saved_locked(rig.w, group) and not host().locked(_key(group))


@pytest.mark.parametrize("tab_locked", [True, False])
@pytest.mark.parametrize("group", GROUPS)
def test_edit_check_shows_and_finish_locks(window, monkeypatch, group, tab_locked):
    """편집 체크 = 견본이 뜨고 탭 잠금은 안 건드림, 끝내면 늘 잠김. 편집이 끝난 뒤 남는 창 없음."""
    rig = Rig(*window, monkeypatch)
    w = rig.w
    set_creator(monkeypatch, w)
    lock_all(w)
    rig.lock_all(not tab_locked)
    rig.lock_all(tab_locked)
    rig.front = OTHER
    ed = start(w, rig.app)
    try:
        ed.panel.show_off.setChecked(True)
        ed.panel.boxes[group].setChecked(True)
        shown = _windows(group)
        assert shown and all(ov.isVisible() and not ov.locked for ov in shown)
        assert _saved_locked(w, group) is tab_locked
    finally:
        ed.finish()
    assert _saved_locked(w, group) and host().locked(_key(group))
    assert not any(ov.isVisible() for ov in _windows(group))


def test_edit_row_order_unchanged(window, monkeypatch):
    from mabinogi_addon.ui.screen_edit_targets import build
    Rig(*window, monkeypatch)
    rows = build(window[0])
    assert [t.label for t in rows][-6:] == ["메모", "알람 목록", "알바 메모", "요리 게이지", "사용자 오버레이", "FPS 표시"]
    assert {t.group for t in rows[-6:]} == {"편의 기능"}
    assert {t.key for t in rows if t.reset is not None} == {"boss_bar", "boss_warn", "halo", "cooldown"}


def test_no_window_means_no_edit_row(window):
    from mabinogi_addon.ui.screen_edit_targets import build
    assert not {"cooking", "custom"} & {t.key for t in build(window[0])}


# ---- 자리 ----
def _default_spots(w):
    w.alarm_tab._cfg["overlay"]["pos"] = None
    w.part_time_tab._cfg["overlay"]["pos"] = None
    for name in ("x", "y"):
        w.optimization_tools._overlay_state.pop(name, None)
    config.save_cooking_overlay(pos=None)
    keys = ("alarm", "part_time", "cooking", "fps")
    for key in keys:
        host().overlay(key)
        host().reload_position(key)
    return {key: host().overlay(key).pos() for key in keys}


def test_default_spots_follow_game_monitor_and_match_old_numbers(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    monkeypatch.setattr(host(), "game_area", lambda full=False: QRect(0, 0, 1920, 1080))
    one = _default_spots(rig.w)
    assert one == {"alarm": QPoint(40, 270), "part_time": QPoint(40, 216), "fps": QPoint(30, 90),
                   "cooking": QPoint((1920 - rig.w.cooking_tab.overlay.width()) // 2, 648)}
    monkeypatch.setattr(host(), "game_area", lambda full=False: QRect(1920, 0, 1920, 1080))
    assert _default_spots(rig.w) == {k: p + QPoint(1920, 0) for k, p in one.items()}


def test_drag_saves_same_format(window, monkeypatch):
    """끌어 놓은 자리는 예전 설정 형식 그대로(메모는 폭·높이, 알바는 폭도)."""
    rig = Rig(*window, monkeypatch)
    w = rig.w
    rig.settle()
    spots = {}
    for i, group in enumerate(GROUPS):
        ov = _windows(group)[0]
        spots[group] = QPoint(100 + 10 * i, 120 + 10 * i)
        ov.move(spots[group])
        ov.moved.emit()
    memo = w.memo_overlay
    assert config.load_capture_region("memoTracker") == {"x": 100, "y": 120, "w": memo.width(), "h": memo.height()}
    assert config.load_alarms()["overlay"]["pos"] == {"x": 110, "y": 130}
    assert config.load_part_time_job()["overlay"]["pos"] == {"x": 120, "y": 140, "w": w.part_time_tab._overlay.width()}
    assert config.load_cooking_overlay()["pos"] == {"x": 130, "y": 150}
    custom = w.custom_overlay_tab._mgr.to_dicts()[0]
    assert (custom["posX"], custom["posY"]) == (140, 160)
    state = config.load_overlay_state("frameMeter")
    assert (state["x"], state["y"], type(state["locked"])) == (150, 170, bool)
    host().refresh()
    host().reload_position(*[_key(g) for g in GROUPS])
    assert {g: _windows(g)[0].pos() for g in GROUPS} == spots


def test_old_config_keeps_positions_and_locks(window, monkeypatch):
    """옮기기 전 형식 설정으로 켜고 끈 뒤 자리·잠금이 그대로."""
    from mabinogi_addon.ui.alarm_tab import AlarmTab
    from mabinogi_addon.ui.cooking_tab import CookingTab
    from mabinogi_addon.ui.part_time_tab import PartTimeTab
    w, _app = window
    config.save_alarms(overlay={"show": True, "pos": {"x": 5, "y": 6}, "locked": False})
    config.save_part_time_job(overlay={"show": True, "pos": {"x": 7, "y": 8, "w": 333}, "locked": False})
    dish = next(iter(w.cooking_tab._by_name))
    config.save_cooking_last_dish(dish)
    config.save_cooking_overlay(on=True, pos={"x": 9, "y": 10}, scale=1.2, locked=True)
    before = copy.deepcopy(config._read_local_config())
    tabs = [AlarmTab(w._watcher), PartTimeTab(w._watcher), CookingTab(w._watcher)]
    try:
        for key, spot, locked in (("alarm", QPoint(5, 6), False), ("part_time", QPoint(7, 8), False), ("cooking", QPoint(9, 10), True)):
            assert host().overlay(key).pos() == spot and host().locked(key) is locked
        assert host().overlay("part_time").width() == 333 and host().overlay("cooking").scale == 1.2
        host().refresh()
    finally:
        for tab in tabs:
            tab.shutdown()
    assert config._read_local_config() == before


def test_memo_region_set_again_moves_and_resizes(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    w = rig.w
    rig.settle()
    config.save_capture_region(333, 222, 410, 90, "memoTracker")
    w.memo_tab.region_changed.emit()
    assert (w.memo_overlay.x(), w.memo_overlay.y(), w.memo_overlay.width()) == (333, 222, 410) and w.memo_overlay.isVisible()


# ---- 요리 바 ----
class _Screen:
    def __init__(self, *rect):
        self.rect = QRect(*rect)

    def availableGeometry(self):
        return self.rect

    geometry = availableGeometry

    def devicePixelRatio(self):
        return 1.0


@pytest.mark.parametrize("saved,spot", [
    ((900, 500), (900, 500)),          # 게임 모니터(보조) 안 — 예전엔 기본 모니터 x -246으로 끌려옴
    ((-1000, 500), (-1000, 500)),      # 기본 모니터 안
    ((5000, 500), None),               # 아무 모니터에도 없음 → 게임 모니터 안으로
])
def test_cooking_bar_keeps_saved_spot_on_any_monitor(window, monkeypatch, saved, spot):
    main, game = _Screen(-1920, 0, 1920, 1080), _Screen(0, 0, 1920, 1080)
    monkeypatch.setattr(QGuiApplication, "screens", staticmethod(lambda: [game, main]))
    monkeypatch.setattr(QGuiApplication, "primaryScreen", staticmethod(lambda: main))
    monkeypatch.setattr(host(), "game_area", lambda full=False: game.rect)
    config.save_cooking_overlay(pos={"x": saved[0], "y": saved[1]})
    tab = window[0].cooking_tab
    tab.select(next(iter(tab._by_name)))
    tab.set_overlay(True)
    ov = tab.overlay
    if spot is None:
        assert game.rect.contains(ov.geometry())
    else:
        assert (ov.x(), ov.y()) == spot
    tab.set_overlay(False)


def test_cooking_found_spot_is_never_reset_saved_or_unlocked(window, monkeypatch):
    """자동으로 찾은 자리: 부품이 기본 자리로 되돌리거나 저장하지 않고, 설정·화면 편집과 상관없이 클릭 통과."""
    rig = Rig(*window, monkeypatch)
    w = rig.w
    tab, ov = w.cooking_tab, w.cooking_tab.overlay
    config.save_cooking_overlay(pos=None)
    host().reload_position("cooking")
    tab._set_locked(False)
    tab.auto_state = "found"
    ov.move(77, 88)
    host().refresh("cooking")
    assert ov.isVisible() and ov.locked and ov.pos() == QPoint(77, 88)
    ov.moved.emit()
    assert config.load_cooking_overlay()["pos"] is None
    set_creator(monkeypatch, w)
    lock_all(w)
    ed = start(w, rig.app)
    try:
        ed.panel.show_off.setChecked(True)
        ed.panel.boxes["cooking"].setChecked(True)
        assert ov.isVisible() and ov.locked and ov.pos() == QPoint(77, 88)
    finally:
        ed.finish()


# ---- 사용자 오버레이 ----
def test_custom_attaches_game_window_after_each_show(window, monkeypatch):
    """썸네일은 창이 뜬 뒤에만 연결하고, 숨은 동안엔 캡처·연결을 쉰다."""
    from mabinogi_addon.ui import mirror_overlay
    rig = Rig(*window, monkeypatch)
    mgr = rig.w.custom_overlay_tab._mgr
    got = []
    monkeypatch.setattr(mirror_overlay.MirrorOverlay, "attach_thumbnail", lambda self, hwnd: got.append(self.isVisible()))
    monkeypatch.setattr(mgr, "_source_hwnd", lambda: 77)
    monkeypatch.setattr(mgr, "_dwm_cap", True)
    rig.front = OTHER
    mgr._rebuild_overlays(True)
    mgr._tick()
    assert got == [] and not mgr._shown
    rig.front = GAME
    mgr._tick()
    assert got and all(got) and mgr._shown


def test_custom_remove_and_shutdown_release_slots(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    mgr = rig.w.custom_overlay_tab._mgr
    keys = lambda: [s.key for s in host().slots() if s.edit_group == "custom"]  # noqa: E731
    mgr.add({"x": 1, "y": 1, "w": 20, "h": 20})
    assert len(keys()) == 2
    mgr.remove_indices([0])
    assert keys() == [mgr.overlays()[0].host_key]
    mgr.load([{"x": 1, "y": 1, "w": 20, "h": 20, "posX": 44, "posY": 55, "locked": True}] * 3)
    assert len(keys()) == 3 and all(host().locked(k) and host().slot(k).widget.pos() == QPoint(44, 55) for k in keys())
    mgr.clear()
    assert keys() == []


# ---- FPS ----
def test_fps_unlocked_without_value_shows_full_sample(window, monkeypatch):
    """6-4의 3: 직접 풀어 둔 FPS는 측정값이 없어도 꽉 찬 견본, 값이 있으면 그 값. 측정을 끄면 안 보임."""
    rig = Rig(*window, monkeypatch)
    fps = rig.w.optimization_tools
    rig.lock_all(True)
    rig.lock_all(False)
    rig.front = OWN_OTHER
    rig.settle()
    assert fps._overlay.isVisible() and all(i[1] != "—" for i in fps._overlay.items())
    rig.front = GAME
    rig.settle()
    assert fps._overlay.items()[0][1] == "60"
    fps.frames = False
    host().refresh("fps")
    assert not fps._overlay.isVisible()


def test_fps_setting_change_does_not_pin_default_spot(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    fps = rig.w.optimization_tools
    rig.settle()
    fps._save_overlay()
    assert "x" not in (config.load_overlay_state("frameMeter") or {})


def test_tab_unlock_and_edit_show_same_windows(window, monkeypatch):
    """켠 기능은 탭에서 풀 때와 편집에서 체크할 때 뜨는 창이 같다."""
    rig = Rig(*window, monkeypatch)
    w = rig.w
    set_creator(monkeypatch, w)
    lock_all(w)
    rig.lock_all(True)
    rig.lock_all(False)
    rig.front = OWN_PAGE
    pages = {"memo": w.memo_tab, "alarm": w.alarm_tab, "part_time": w.part_time_tab, "cooking": w.cooking_tab,
             "custom": w.custom_overlay_tab, "fps": w.optimization_tools.panel}
    for group in GROUPS:
        open_page(pages[group])
        rig.settle(700)
        assert all(ov.isVisible() and not ov.locked for ov in _windows(group)), group
    rig.lock_all(True)
    rig.front = OTHER
    rig.settle()
    assert not any(ov.isVisible() for group in GROUPS for ov in _windows(group))


def test_shutdown_releases_windows(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    w = rig.w
    rig.settle()
    for tab in (w.alarm_tab, w.part_time_tab, w.cooking_tab, w.custom_overlay_tab):
        tab.shutdown()
    assert {s.key for s in host().slots() if s.edit_group in GROUPS} == {"memo", "fps"}
