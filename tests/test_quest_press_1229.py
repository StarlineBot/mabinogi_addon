"""퀘스트 말풍선이 떠 있는 동안 몸 누름 = 말풍선 누름(사용자 12-29 '몸을 클릭하면 클릭 모션 나옴') — 실제 창·컨트롤러 클릭."""
from __future__ import annotations

import datetime

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config
from mabinogi_addon.character import quests, roster
from test_autofind_default_window import make_window  # noqa: F401  (픽스처)
from test_minigame_request import ask, trial  # noqa: F401  (픽스처)
from test_minigame_window import play  # noqa: F401  (픽스처)
from test_quests_more import cfg  # noqa: F401  (픽스처)

OFFER, THANKS1 = "나 지금 연승 중~ 특별석 줄 테니까 구경해, 허접!", "다 봤지? 이게 실력 차이야~"
WHERE = ["body", "bubble"]


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def pet(app, cfg):  # noqa: F811
    made = []

    def make(value=199, cleared=6, key="모나", **extra):
        from mabinogi_addon.ui import character_controller as cc
        who = next(c for c in roster.playable() if roster.folder(c) == key)
        config.save_voice_pack(who.pack)
        config.save_character(pet=True, affinity=(who.key, {"rules": 2, "value": value, "cleared": cleared, **extra}))
        clock = [1000.0]
        ctrl = cc.CharacterController(clock=lambda: clock[0])
        ctrl.set_enabled(True)
        ctrl.start(datetime.datetime(2026, 12, 29, 13))
        ctrl.clock = clock
        calm(ctrl)
        ctrl._refresh_quest()
        made.append(ctrl)
        return ctrl
    yield make
    for ctrl in made:
        ctrl.shutdown()


def calm(ctrl):
    w = ctrl.window
    w._timer.stop()
    w.hush()
    w.brain.state, w.brain._goal = "stand", "roam"
    w.grab()


def click(ctrl, where):
    """글자가 다 나온 뒤 몸(배)이나 말풍선을 누름. 누른 뒤 클릭 모션이 아닌지."""
    w = ctrl.window
    ctrl.clock[0] += 2
    w.grab()
    body = QPointF(w._sprite.center().x(), w._sprite.top() + w._sprite.height() * .6)
    point = {"body": body, "bubble": QPointF(w._bubble_rect.center().x(), w._bubble_rect.top() + 12),   # 버튼 위 글 자리
              "mark": w._mark_rect.center()}[where]
    assert where != "body" or w._on_figure(point)
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=QPoint(round(point.x()), round(point.y())))
    w.grab()
    return w.brain.state


@pytest.mark.parametrize("where", WHERE)
def test_one_line_offer_closes_without_click_motion(pet, where):
    ctrl = pet()
    w = ctrl.window
    assert w.mark() == "offer" and click(ctrl, "mark") != "surprise" and w.bubble() == OFFER
    before = ctrl.affinity.to_dict()
    stopped = []
    ctrl.voice.stop = lambda: stopped.append(1)
    assert click(ctrl, where) != "surprise" and w.bubble() is None and stopped
    assert ctrl.affinity.to_dict() == before and w.brain._press is None       # 찔러 보기·점수 없음
    assert w.mark() == "progress"
    w.brain.state = "stand"
    assert click(ctrl, "body") == "surprise"                                  # 닫힌 뒤 회색 ?만 — 평소 반응 그대로


@pytest.mark.parametrize("where", WHERE)
def test_two_thanks_lines_then_close(pet, where):
    ctrl = pet()
    w = ctrl.window
    ctrl.affinity.take()
    ctrl.affinity.progress = {"corner_30m": 3, "late_night": 2}
    ctrl._save_affinity()
    ctrl._refresh_quest()
    w.grab()
    assert w.mark() == "done" and click(ctrl, "body") != "surprise" and w.bubble() == THANKS1   # 노란 ? — 몸을 눌러도 시작
    assert click(ctrl, where) != "surprise"
    w = ctrl.window                                                           # 옷을 갈아입어 창이 바뀜
    w._timer.stop()
    last = w.bubble()
    assert last and last != THANKS1 and not ctrl.talk.busy()
    assert click(ctrl, where) != "surprise" and w.bubble() is None and ctrl.affinity.stage == 200


def test_yellow_mark_body_press_starts_talk_and_drag_still_works(pet):
    ctrl = pet()
    b = ctrl.window.brain
    assert click(ctrl, "body") != "surprise" and ctrl.window.bubble() == OFFER and ctrl.affinity.taken
    other = pet()
    calm(other)
    b = other.window.brain
    b.press(5000.0, 500, 600)
    b.move(5000.1, 560, 540)
    assert b.dragging() and ("quest_click",) not in b.release(5000.2)


@pytest.mark.parametrize("where", WHERE)
def test_event_125_runs_through_presses_without_click_motion(pet, where):
    ctrl = pet(124, 3, "다래")
    w = ctrl.window
    w.brain.pos = (500.0, w.brain.floor.y)
    assert w.mark() == "event" and click(ctrl, "body") != "surprise" and w.bubble()
    said = {w.bubble()}
    for _ in range(3000):
        if not ctrl.talk.busy() and w.bubble() is None:
            break
        if w.bubble():
            said.add(w.bubble())
            assert click(ctrl, where) != "surprise"
        ctrl.clock[0] += .1
        w.step()
        assert w.brain.state != "surprise"
    assert len(said) == 4 and ctrl.affinity.value == 125 and ctrl.affinity.event_seen


def test_quest_line_waiting_for_a_motion_swallows_body_press(pet):
    """동작이 끝나길 기다리는 퀘스트 말 — 그동안 몸을 눌러도 클릭 모션이 끼어들지 않음."""
    ctrl = pet()
    w = ctrl.window
    w.say("부탁이 있어", quest=True)
    w._waiting, w._bubble = [("부탁이 있어", "normal", False, "", None, (), True)], None
    assert w.quest_up() and click(ctrl, "body") != "surprise" and w.quest_up()


def test_ordinary_press_and_ordinary_bubble_stay(pet):
    ctrl = pet(10, 0)
    w = ctrl.window
    assert quests.state(ctrl.affinity, "모나") is None
    w.say("안녕")
    assert click(ctrl, "bubble") != "surprise" and w.bubble() == "안녕"       # 평소 말풍선은 눌러도 그대로
    assert click(ctrl, "body") == "surprise"


def test_minigame_ask_keeps_buttons_when_body_is_pressed(trial):  # noqa: F811
    ctrl = trial.pet
    ctrl.clock = trial.clock
    trial.start("sea")
    ctrl.window.grab()
    assert click(ctrl, "body") != "surprise" and ctrl.window.asking()          # !만 — 몸을 눌러도 부탁 시작
    text = ctrl.window.bubble()
    for where in WHERE:
        assert click(ctrl, where) != "surprise"
        assert ctrl.window.bubble() == text and len(ctrl.window._button_rects) == 3
    trial.answer("later")
    ctrl.window.grab()
    said = ctrl.window.bubble()
    assert said and said != text
    assert click(ctrl, "body") != "surprise" and ctrl.window.bubble() is None and ctrl.window.mark() == "offer"
