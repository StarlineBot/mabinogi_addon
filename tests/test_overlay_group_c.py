"""오버레이 공용 부품 2단계 C(docs/overlay-host-spec.md 6절) — 도르카·생명바 3개·단축바 조각 12개·스킬 쿨다운.

보이기 표는 test_overlay_table.py, 순수 판단·모양·경계는 test_overlay_host.py.
"""

import pytest
from PySide6.QtCore import QPoint, QRect

from mabinogi_addon import config, setup_state
from mabinogi_addon.ui.overlay_host import host
from overlay_rig import GAME, OTHER, Rig
from test_navigation import window  # noqa: F401
from test_screen_edit import expand, lock_all, put, set_creator, start

GROUPS = ("dorcha", "stat_bars", "skillbar", "skill_cooldown")
ONE = {"dorcha": "dorcha", "stat_bars": "stat_hp", "skillbar": "skillbar_b0r0c0", "skill_cooldown": "skill_cooldown_1"}


def _button(w, group):
    return {"dorcha": w.dorcha_tab.lock_chk, "stat_bars": w.stat_bars_tab.lock_btn,
            "skillbar": w.skillbar_tab.lock_all_btn, "skill_cooldown": w.skillbar_tab.cooldown.lock_btn}[group]


def _saved_locked(group):
    return {"dorcha": lambda: config.load_dorcha()["locked"],
            "stat_bars": lambda: all(b["locked"] for b in config.load_stat_bars()["bars"].values()),
            "skillbar": lambda: all(c["locked"] for c in config.load_skillbar()["chunks"].values()),
            "skill_cooldown": lambda: config.load_cooldown()["locked"]}[group]()


def _save(w, group):
    """창을 옮기지 않는 저장(크기·정렬 등 설정을 바꿀 때 도는 길)."""
    if group == "skill_cooldown":
        w.skillbar_tab.cooldown._save(scale=110)
    else:
        {"dorcha": w.dorcha_tab, "stat_bars": w.stat_bars_tab, "skillbar": w.skillbar_tab}[group]._save()


def _windows(group):
    return [s.widget for s in host().slots() if s.edit_group == group]


def test_overlay_tick_does_not_read_config_file(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    rig.front = GAME
    rig.settle()
    reads = []
    real = config._read_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: reads.append(1) or real(*a, **k))
    keys = [s.key for s in host().slots() if s.edit_group in GROUPS]
    assert len(keys) == 1 + 3 + 12 + 1
    for _ in range(4):
        host().refresh(*keys)
    assert reads == []


@pytest.mark.parametrize("group", GROUPS)
def test_unlocked_while_hidden_saves_unlocked(window, monkeypatch, group):
    """풀어 둔 창이 숨은 동안 저장해도 저장된 잠금은 풀림 그대로(6-5) — 다시 켜도 풀림."""
    rig = Rig(*window, monkeypatch)
    rig.lock_all(True)
    rig.lock_all(False)
    rig.settle()
    rig.front = OTHER
    rig.settle()
    assert not any(ov.isVisible() for ov in _windows(group))
    for ov in _windows(group):
        ov.set_locked(True)  # 숨은 창 모양이 무엇이든 저장값과 상관없어야
    _save(rig.w, group)
    assert not _saved_locked(group) and not host().locked(ONE[group])


@pytest.mark.autofind_default
@pytest.mark.parametrize("group", GROUPS)
def test_edit_check_shows_without_touching_tab_lock(window, monkeypatch, group):
    rig = Rig(*window, monkeypatch)
    w = rig.w
    set_creator(monkeypatch, w)
    lock_all(w)
    rig.lock_all(True)
    ed = start(w, rig.app)
    try:
        expand(ed)
        put(ed, group)
        shown = _windows(group)
        assert shown and all(ov.isVisible() and not ov.locked for ov in shown)
        assert _button(w, group).isChecked() and _saved_locked(group)
    finally:
        ed.finish()
    assert all(ov.locked for ov in _windows(group))
    assert _button(w, group).isChecked() and _saved_locked(group)


@pytest.mark.autofind_default
@pytest.mark.parametrize("group", GROUPS)
def test_edit_finish_locks_window_left_unlocked_in_tab(window, monkeypatch, group):
    rig = Rig(*window, monkeypatch)
    w = rig.w
    set_creator(monkeypatch, w)
    lock_all(w)
    if group in ("stat_bars", "skillbar"):
        setup_state.save_enabled(group, True)   # 꺼진 동안은 잠금 버튼이 흐림
    rig.lock_all(True)
    _button(w, group).click()
    assert not _saved_locked(group)
    ed = start(w, rig.app)
    expand(ed)
    put(ed, group)
    ed.finish()
    assert _button(w, group).isChecked() and _saved_locked(group)


@pytest.mark.autofind_default
def test_edit_does_not_show_bars_or_chunks_turned_off(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    w = rig.w
    set_creator(monkeypatch, w)
    lock_all(w)
    w.stat_bars_tab._bars_cfg["mp"]["show"] = False
    w.skillbar_tab._chunks_cfg.setdefault("b0r1c1", {})["show"] = False
    ed = start(w, rig.app)
    try:
        expand(ed)
        for group in ("stat_bars", "skillbar"):
            put(ed, group)
        assert {s for s, ov in w.stat_bars_tab._overlays.items() if ov.isVisible()} == {"hp", "sta"}
        shown = {k for k, ov in w.skillbar_tab._overlays.items() if ov.isVisible()}
        assert len(shown) == 11 and "b0r1c1" not in shown
    finally:
        ed.finish()


def test_reset_button_targets_unchanged(window, monkeypatch):
    """기본 자리가 생겼어도 '체크한 창 기본 자리로' 대상은 그대로."""
    Rig(*window, monkeypatch)
    set_creator(monkeypatch, window[0])
    targets = host().edit_targets()
    assert set(GROUPS) <= {t.key for t in targets}
    assert {t.key for t in targets if t.reset is not None} == {"boss_bar", "boss_dps", "boss", "halo", "cooldown"}


# ---- 자리 ----
def _default_spots(w):
    dorcha = host().overlay("dorcha")
    w.dorcha_tab._cfg["pos"] = None  # 준비 중 떠 있는 채 켜서 저장된 자리 비우기
    host().reload_position("dorcha")
    cd = w.skillbar_tab.cooldown._overlays[1]
    for key in ("stat_hp", "stat_sta", "skillbar_b0r0c0", "skillbar_b1r1c2", "skill_cooldown_1"):
        host().follow_default(key)
    stat, chunks = w.stat_bars_tab._overlays, w.skillbar_tab._overlays
    return {"dorcha": dorcha.pos() + QPoint(dorcha.width(), dorcha.height() // 2), "hp": stat["hp"].base_position,
            "sta": stat["sta"].base_position, "first": chunks["b0r0c0"].pos(), "last": chunks["b1r1c2"].pos(), "cd": cd.pos()}


def test_default_spots_follow_game_monitor_and_match_old_numbers(window, monkeypatch):
    """기본 자리 = 게임 모니터. 한 모니터일 때 숫자는 예전 식 그대로, 오른쪽 모니터면 그만큼 옮겨진 자리."""
    rig = Rig(*window, monkeypatch)
    monkeypatch.setattr(host(), "game_area", lambda full=False: QRect(0, 0, 1920, 1080))
    one = _default_spots(rig.w)
    assert one["dorcha"] == QPoint(959 - 40, 539)
    assert one["hp"] == QPoint(480, 360) and one["sta"] == QPoint(480, 420)
    assert one["cd"] == QPoint(900, 669)
    monkeypatch.setattr(host(), "game_area", lambda full=False: QRect(1920, 0, 1920, 1080))
    right = _default_spots(rig.w)
    assert right == {k: p + QPoint(1920, 0) for k, p in one.items()}


def test_hidden_default_is_not_saved_but_shown_default_is_kept(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    w = rig.w
    rig.front = OTHER
    rig.settle()
    for cfg in w.stat_bars_tab._bars_cfg.values():
        cfg["pos"] = None
    for cfg in w.skillbar_tab._chunks_cfg.values():
        cfg["pos"] = None
    w.dorcha_tab._cfg["pos"] = None
    for group in ("dorcha", "stat_bars", "skillbar"):
        _save(w, group)
    assert config.load_dorcha()["pos"] is None
    assert all(b["pos"] is None for b in config.load_stat_bars()["bars"].values())
    assert all(not c.get("pos") for c in config.load_skillbar()["chunks"].values())
    rig.front = GAME
    rig.settle()
    spot = w.stat_bars_tab._overlays["hp"].base_position
    for group in ("dorcha", "stat_bars", "skillbar"):
        _save(w, group)
    assert config.load_stat_bars()["bars"]["hp"]["pos"] == {"x": spot.x(), "y": spot.y()}
    monkeypatch.setattr(host(), "game_area", lambda full=False: QRect(-1920, 0, 1920, 1080))
    host().refresh()
    assert w.stat_bars_tab._overlays["hp"].base_position == spot  # 저장한 뒤엔 안 따라감


def test_drag_saves_same_format_and_position_survives(window, monkeypatch):
    """끌어 놓은 자리는 예전 설정 형식 그대로. 생명바는 흔들림 여백을 뺀 자리, 스킬 쿨다운은 세트별."""
    rig = Rig(*window, monkeypatch)
    w = rig.w
    rig.settle()
    dorcha = host().overlay("dorcha")
    dorcha.move(-700, 210)
    dorcha.moved.emit()
    assert config.load_dorcha()["pos"] == {"x": -700, "y": 210}
    hp = w.stat_bars_tab._overlays["hp"]
    hp.move_base(QPoint(311, 322))
    hp.moved.emit()
    assert config.load_stat_bars()["bars"]["hp"]["pos"] == {"x": 311, "y": 322}
    chunk = w.skillbar_tab._overlays["b0r0c0"]
    chunk.move(55, 66)
    chunk.moved.emit()
    assert config.load_skillbar()["chunks"]["b0r0c0"]["pos"] == {"x": 55, "y": 66}
    cd = w.skillbar_tab.cooldown._overlays[1]
    cd.move(77, 88)
    cd.moved.emit()
    assert config.load_cooldown()["positions"][1] == {"x": 77, "y": 88}
    host().refresh()
    host().reload_position(*ONE.values())  # 설정에서 다시 읽어도 같은 자리
    assert (dorcha.pos(), hp.base_position, chunk.pos(), cd.pos()) == (
        QPoint(-700, 210), QPoint(311, 322), QPoint(55, 66), QPoint(77, 88))


def test_old_config_keeps_positions_and_locks(window, monkeypatch):
    """옮기기 전 형식 설정으로 켜고 끈 뒤 자리·잠금이 그대로."""
    from mabinogi_addon.ui.dorcha_tab import DorchaTab
    from mabinogi_addon.ui.skillbar_tab import SkillbarTab
    from mabinogi_addon.ui.stat_bars_tab import StatBarsTab
    w, _app = window
    dorcha = config.load_dorcha()
    config.save_dorcha({**dorcha, "pos": {"x": -500, "y": 60}, "locked": False})
    stat = config.load_stat_bars()["bars"]
    for i, cfg in enumerate(stat.values()):
        cfg.update(pos={"x": 100 + i, "y": 200 + i}, locked=i == 1)
    config.save_stat_bars({"bars": stat})
    config.save_skillbar({"chunks": {"b0r0c0": {"pos": {"x": 9, "y": 8}, "locked": True, "show": True}}})
    config.save_cooldown({"locked": False, "setPos": {"2": {"x": 70, "y": 80}},
                          "slots": [{"id": "a", "label": "a", "rect": [1, 1, 40, 40], "set": 2}]})
    before = {k: v for k, v in config._read_local_config().items()}
    tabs = [DorchaTab(w._watcher), StatBarsTab(w._watcher), SkillbarTab(w._watcher)]
    try:
        assert host().overlay("dorcha").pos() == QPoint(-500, 60) and not host().locked("dorcha")
        assert [(host().slot("stat_" + s).widget.base_position, host().locked("stat_" + s)) for s in ("hp", "mp", "sta")] == [
            (QPoint(100, 200), False), (QPoint(101, 201), True), (QPoint(102, 202), False)]
        assert host().slot("skillbar_b0r0c0").widget.pos() == QPoint(9, 8) and host().locked("skillbar_b0r0c0")
        assert host().slot("skill_cooldown_2").widget.pos() == QPoint(70, 80) and not host().locked("skill_cooldown_2")
        host().refresh()
    finally:
        for tab in tabs:
            tab.shutdown()
    assert config._read_local_config() == before


def test_skillbar_preset_moves_windows_and_saves(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    tab = rig.w.skillbar_tab
    tab._preset_two_tier()
    host().refresh()
    saved = config.load_skillbar()["chunks"]
    assert all(saved[k]["pos"] == {"x": ov.x(), "y": ov.y()} for k, ov in tab._overlays.items())
    assert len({(ov.x(), ov.y()) for ov in tab._overlays.values()}) == 12


# ---- 스킬 쿨다운: 세트마다 창 하나 ----
def test_cooldown_sets_register_and_release(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    cd = rig.w.skillbar_tab.cooldown
    keys = lambda: {s.key for s in host().slots() if s.edit_group == "skill_cooldown"}  # noqa: E731
    assert keys() == {"skill_cooldown_1"}
    cd._cfg["slots"] = cd._cfg["slots"] + [{"id": "s3", "label": "3", "rect": [60, 10, 40, 40], "set": 3}]
    cd._show_row()
    assert keys() == {"skill_cooldown_1", "skill_cooldown_3"}
    third = cd._overlays[3]
    third.move(123, 234)
    third.moved.emit()
    cd._remove("s3")
    assert keys() == {"skill_cooldown_1"} and 3 not in cd._overlays
    cd._cfg["slots"] = cd._cfg["slots"] + [{"id": "s4", "label": "4", "rect": [60, 10, 40, 40], "set": 3}]
    cd._show_row()
    assert cd._overlays[3].pos() == QPoint(123, 234)  # 다시 생겨도 그 세트 자리
    cd._remove("s4")
    cd._remove("s1")
    assert keys() == set() and "skill_cooldown" not in {t.key for t in host().edit_targets()}  # 칸이 없으면 줄도 없음


def test_cooldown_attaches_game_window_each_time_it_appears(window, monkeypatch):
    """썸네일 연결은 창이 뜬 직후 한 번(주기마다가 아님)."""
    rig = Rig(*window, monkeypatch)
    cd = rig.w.skillbar_tab.cooldown
    got = []
    monkeypatch.setattr(cd._overlays[1], "set_game_window", lambda hwnd: got.append(cd._overlays[1].isVisible()))
    rig.lock_all(True)
    rig.lock_all(False)
    rig.front = GAME
    rig.settle()
    assert got == [True]
    rig.front = OTHER
    rig.settle()
    rig.front = GAME
    rig.settle()
    assert got == [True, True]


def test_tab_shutdown_releases_windows(window, monkeypatch):
    rig = Rig(*window, monkeypatch)
    w = rig.w
    rig.settle()
    for tab in (w.dorcha_tab, w.stat_bars_tab, w.skillbar_tab, w.skillbar_tab.cooldown):
        tab.shutdown()
    assert not [s.key for s in host().slots() if s.edit_group in GROUPS]
