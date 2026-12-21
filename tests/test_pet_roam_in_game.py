"""보스가 없으면 게임 중에도 돌아다니기(기획 12-02 — docs/pet-game-awareness-spec.md 2절, 사용자 '바로 넣어도 될 듯').

게임이 앞이어도 보스 체력바가 없으면 돌아다님(끌기·클릭 그대로), 보이면 구석으로 가 앉음, 사라지면 일어나 다시 돌아다님.
보스를 모르면(영역 없음·감지 꺼짐) 예전처럼 늘 구석. 게임 시작·끝 대사는 진짜 게임 전환에, 호감도 '같이 게임하기'는 돌아다닐 때도.
"""
from __future__ import annotations

import os
import random

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from mabinogi_addon.character import brain as br
from test_navigation import window  # noqa: F401 — 공용 메인 창 fixture


def _brain(seed=1, x=500.0):
    b = br.Brain(br.Floor(0, 1600, 900), rng=random.Random(seed), profile=br.IAN)
    b.pos = (x, 900.0)
    return b


def _run(b, t, until, front, boss, step=0.1, stop=None):
    events = []
    while t < until:
        t += step
        b.boss = boss
        events += b.tick(t, front)
        if stop and stop(b):
            break
    return t, events


def test_game_without_boss_keeps_roaming():
    b = _brain()
    t, events = _run(b, 0.0, 40.0, True, False)
    assert b._goal == "roam" and b.state not in b.profile.sitting
    assert ("say", "game_enter") in events                         # 진짜 게임 시작 대사는 그대로
    states = set()
    for _ in range(300):
        t += 0.1
        b.boss = False
        b.tick(t, True)
        states.add(b.state)
    assert "walk" in states and not states & set(b.profile.sitting)


def test_boss_appears_goes_to_corner_then_roams_again():
    b = _brain()
    t, _ = _run(b, 0.0, 5.0, True, False)
    t, _ = _run(b, t, t + 40, True, True, stop=lambda x: x.state == "sit_loop")
    assert b._goal == "corner" and b.state == "sit_loop" and b._near(b.home())
    t, events = _run(b, t, t + 30, True, False, stop=lambda x: x.state not in x.profile.sitting and x.state != "rise")
    assert b._goal == "roam" and b.state not in b.profile.sitting
    assert ("say", "game_exit") not in events                        # 보스만 끝남 — 게임은 계속


def test_unknown_boss_keeps_old_corner_behaviour():
    b = _brain()
    t, events = _run(b, 0.0, 40.0, True, None, stop=lambda x: x.state == "sit_loop")
    assert b._goal == "corner" and b.state == "sit_loop"
    assert ("say", "game_enter") in events


def test_game_exit_line_when_leaving_game_while_roaming():
    b = _brain()
    t, events = _run(b, 0.0, 5.0, True, False)
    assert events.count(("say", "game_enter")) == 1
    t, events = _run(b, t, t + 5.0, False, None)
    assert events.count(("say", "game_exit")) == 1 and not b._in_game


def test_drop_in_game_without_boss_lands_and_roams():
    b = _brain()
    t, _ = _run(b, 0.0, 5.0, True, False)
    b.press(t, 500, 820)
    b.move(t + 0.1, 600, 600)
    b.boss = False
    events = b.release(t + 0.2)
    assert b.state == "fall" and b._goal == "roam" and events == []   # 공중에서 놓음 — 구석 아님, 착지 뒤 '놓았을 때' 대사
    t, _ = _run(b, t + 0.2, t + 10, True, False, stop=lambda x: x.state == "stand")
    assert b.state == "stand" and b._goal == "roam" and b.pos[1] == 900.0


def test_drop_in_game_with_boss_goes_to_nearest_corner():
    b = _brain()
    t, _ = _run(b, 0.0, 40.0, True, True, stop=lambda x: x.state == "sit_loop")
    b.press(t, b.pos[0], 820)
    b.move(t + 0.1, 700, 600)
    b.boss = True
    b.release(t + 0.2)
    assert b._goal == "corner" and b.corner is None


def test_affinity_minutes_count_while_roaming_in_game():
    b = _brain()
    _t, events = _run(b, 0.0, 130.0, True, False, step=0.25)
    assert events.count(("corner_minute",)) == 2


def test_pet_window_floor_uses_skillbar_only_when_roaming_in_game():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from mabinogi_addon.ui import pet_window as pw

    frames = pw.load_frames("이안", br.IAN)
    state = {"boss": False, "front": True}
    b = br.Brain(br.Floor(0, 1600, 900), profile=br.IAN)
    clock = [0.0]
    w = pw.PetWindow(b, frames, "#3B5B9A", game_front=lambda: state["front"], clock=lambda: clock[0],
                     blocked=lambda: [(0.0, 1600.0)], boss=lambda: state["boss"], game_blocked=lambda: [(700.0, 900.0)])
    try:
        w.step()
        assert b.boss is False and w._blocked == ((700.0, 900.0),)       # 게임 창 전체가 아니라 단축바 자리만
        state["boss"] = True
        clock[0] += 2
        w.step()
        assert b.boss is True and w._blocked == ()                       # 보스 보임 — 구석(창 영역 계산 안 함)
        state["front"] = False
        clock[0] += 2
        w._front_checked = -1e9
        w.step()
        assert b.boss is None and w._blocked == ((0.0, 1600.0),)        # 게임 밖은 예전처럼 보이는 게임 창
    finally:
        w.close()


@pytest.mark.parametrize("anchor_y,blocked", [(840, True), (20, False)], ids=["아래 단축바", "위 단축바"])
def test_skillbar_span_from_saved_anchor(monkeypatch, anchor_y, blocked):
    from mabinogi_addon import config
    from mabinogi_addon.ui.character_controller import CharacterController

    monkeypatch.setattr(config, "load_skillbar", lambda *a, **k: {"anchor": {"x": 400, "y": anchor_y}})
    fn = CharacterController._skillbar_blocked_fn(None, br.Floor(0, 1600, 900), br.IAN)
    spans = fn()
    assert (spans == [(400, 400 + 1168)]) if blocked else spans == []
    monkeypatch.setattr(config, "load_skillbar", lambda *a, **k: {"anchor": None})
    assert fn() == ()


def test_boss_source_wiring_in_main_window_source():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "src/mabinogi_addon/ui/main_window.py").read_text(encoding="utf-8")
    assert "self.boss_tab.is_boss_present() if self.boss_tab.presence_known() else None" in text
    assert "wants_boss_presence" in text


def test_paused_app_lets_companion_roam_even_with_boss(window, monkeypatch):  # noqa: F811
    """0.77.0 후보 반려(사용자 12-21): 정지하고 게임에 들어가면 보스전처럼 구석으로 가던 것 — 정지 중엔 False(돌아다님),
    다시 켜면 판독값, 보스 영역이 없으면 None(예전처럼 구석) 그대로."""
    w, app = window
    source = w.character_tools._boss_source
    boss = w.boss_tab
    present = [True]
    monkeypatch.setattr(boss, "is_boss_present", lambda: present[0])
    boss._region = {"x": 0, "y": 0, "w": 100, "h": 10}
    assert source() is True  # 보스 보임
    w._set_paused(True, quiet=True)
    assert source() is False  # 보스가 보이던 상태에서 정지해도 돌아다님
    w._set_paused(False, quiet=True)
    assert source() is True
    present[0] = False
    assert source() is False
    boss._region = None
    assert source() is None
    w._set_paused(True, quiet=True)
    assert source() is None  # 영역 없음은 정지와 상관없이 예전 구석
    w._set_paused(False, quiet=True)


def _window(state, full_floor=((0.0, 1600.0),)):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from mabinogi_addon.ui import pet_window as pw

    b = br.Brain(br.Floor(0, 1600, 900), rng=random.Random(2), profile=br.DARE)
    b.pos = (800.0, 900.0)
    clock = [0.0]
    w = pw.PetWindow(b, pw.load_frames("다래", br.DARE), "#B48CE6", game_front=lambda: state["front"],
                     clock=lambda: clock[0], blocked=lambda: list(state["visible"]), boss=lambda: state["boss"],
                     game_blocked=lambda: [])
    return w, b, clock


def _steps(w, clock, seconds):
    seen = set()
    end = clock[0] + seconds
    while clock[0] < end:
        clock[0] += 0.1
        w.step()
        seen.add(w.brain.state)
    return seen


@pytest.mark.parametrize("seen_boss,corner", [(False, False), (True, True)], ids=["보스 없음 기억", "보스 있음 기억"])
def test_game_visible_on_other_monitor_click_follows_last_boss(seen_boss, corner):
    """QA 12-02 후보 실측: 게임을 맨 위에 띄운 채 다른 모니터를 조작(게임이 앞이 아님)하면 게임 창이 바닥을 다 덮어 '빈 바닥 없음'
    → 구석으로 가던 것. 게임이 앞일 때 마지막으로 본 보스가 없었으면 계속 돌아다니고, 있었으면 예전처럼 구석."""
    state = {"front": True, "boss": seen_boss, "visible": [(0.0, 1600.0)]}
    w, b, clock = _window(state)
    try:
        _steps(w, clock, 3.0)
        state.update(front=False, boss=False)     # 다른 모니터 클릭 — 보스 탭은 게임이 앞이 아니면 '없음'(판정 안 함)
        seen = _steps(w, clock, 30.0)
        sat = bool(seen & {"crouch", "sit_loop", "sit_doze", "sit_drowsy", "sit_half"})
        assert sat == corner, sorted(seen)
    finally:
        w.close()


def test_game_minimized_keeps_desktop_behaviour():
    state = {"front": True, "boss": False, "visible": [(0.0, 1600.0)]}
    w, b, clock = _window(state)
    try:
        _steps(w, clock, 3.0)
        state.update(front=False, visible=[])      # 게임 최소화 — 바닥 막힘 없음(예전 바탕화면)
        seen = _steps(w, clock, 20.0)
        assert not seen & {"crouch", "sit_loop"} and b._goal == "roam" and b._spans is None
    finally:
        w.close()
