"""퀘스트는 머리 위 표시·말풍선을 눌러서만, 몸 클릭은 언제나 평소 클릭(사용자 12-29) — 실제 창·컨트롤러 클릭."""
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
    """글자가 다 나온 뒤 몸(배)이나 말풍선을 누름. 누른 뒤 상태."""
    w = ctrl.window
    ctrl.clock[0] += 2
    w.grab()
    body = QPointF(w._sprite.center().x(), w._sprite.top() + w._sprite.height() * .6)
    point = {"body": body, "bubble": QPointF(w._bubble_rect.center().x(), w._bubble_rect.top() + 12),   # 버튼 위 글 자리
              "mark": w._mark_rect.center()}[where]
    assert where != "body" or w._on_figure(point)
    w.brain.state = "stand"
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=QPoint(round(point.x()), round(point.y())))
    w.grab()
    return w.brain.state


def ready(ctrl):
    """조건을 다 채워 노란 ?."""
    ctrl.affinity.take()
    ctrl.affinity.progress = {"corner_30m": 3, "late_night": 2}
    ctrl._save_affinity()
    ctrl._refresh_quest()
    ctrl.window.grab()


def run(ctrl, seconds):
    for _ in range(int(seconds * 10)):
        ctrl.clock[0] += .1
        ctrl.window.step()
    ctrl.window.grab()


@pytest.mark.parametrize("mark", ["offer", "progress", "done"])
def test_body_click_is_always_ordinary_and_mark_opens(pet, mark):
    ctrl = pet()
    w = ctrl.window
    if mark == "progress":
        ctrl.affinity.take()
        ctrl._refresh_quest()
        w.grab()
    elif mark == "done":
        ready(ctrl)
    plain = {line.text for line in ctrl.picker().data.lines["click_stand"]}
    poked, real = [], ctrl.affinity.poked
    ctrl.affinity.poked = lambda *a: (poked.append(1), real(*a))
    for n in range(1, 4):                                                     # 몇 번을 눌러도 매번 클릭 모션 + 평소 대사 + 셈
        assert w.mark() == mark and click(ctrl, "body") == "surprise" and w.bubble() in plain and len(poked) == n
        assert quests.state(ctrl.affinity, "모나") == mark and not ctrl.talk.busy()
        w.hush()
    w.grab()
    opened = {"offer": {OFFER}, "done": {THANKS1}, "progress": {
        x.text for x in ctrl.picker().data.lines["quest_progress"] if x.stage == 200}}[mark]
    assert click(ctrl, "mark") != "surprise" and w.bubble() in opened and len(poked) == 3


def test_one_line_offer_stays_on_body_and_closes_on_bubble(pet):
    ctrl = pet()
    w = ctrl.window
    click(ctrl, "mark")
    assert click(ctrl, "body") == "surprise" and w.bubble() == OFFER          # 모션만, 말풍선 그대로
    stopped = []
    ctrl.voice.stop = lambda: stopped.append(1)
    before = ctrl.affinity.to_dict()
    assert click(ctrl, "bubble") != "surprise" and w.bubble() is None and stopped and ctrl.affinity.to_dict() == before
    assert w.mark() == "progress"


def test_two_thanks_lines_only_move_by_the_bubble(pet):
    ctrl = pet()
    ready(ctrl)
    click(ctrl, "mark")
    assert click(ctrl, "body") == "surprise" and ctrl.window.bubble() == THANKS1 and ctrl.talk.queue
    click(ctrl, "bubble")
    w = ctrl.window                                                           # 옷을 갈아입어 창이 바뀜
    w._timer.stop()
    last = w.bubble()
    assert last and last != THANKS1 and not ctrl.talk.busy()
    assert click(ctrl, "body") == "surprise" and w.bubble() == last           # 마지막 줄도 '왜 때려!'로 안 바뀜
    click(ctrl, "bubble")
    assert w.bubble() is None and ctrl.affinity.stage == 200


@pytest.mark.parametrize("how", ["time", "drag"])
def test_lines_left_can_be_continued_from_the_mark(pet, how):
    ctrl = pet()
    ready(ctrl)
    w = ctrl.window
    click(ctrl, "mark")
    assert w.bubble() == THANKS1
    if how == "time":
        run(ctrl, 40)
    else:
        b, t = w.brain, ctrl.clock[0]
        b.press(t, 500, 600)
        b.move(t + .1, 560, 540)
        w.hush()
        b.release(t + .2)
        calm(ctrl)
    if w.bubble():                                                            # 혼잣말이 떠 있으면 사라진 뒤
        calm(ctrl)
    assert ctrl.talk.queue and w.mark() == "done" and not w._mark_rect.isEmpty()
    click(ctrl, "mark")
    assert ctrl.window.bubble() not in (None, THANKS1) and not ctrl.talk.queue


def test_rubbing_keeps_the_quest_line(pet):
    ctrl = pet()
    w = ctrl.window
    click(ctrl, "mark")
    y = w._sprite.top() + w._sprite.height() * .2
    for i in range(12):
        ctrl.clock[0] += .08
        w.grab()
        w.brain.talk_until = 0
        QTest.mouseMove(w, QPoint(round(w._sprite.center().x() + (30 if i % 2 else -30)), round(y)))
        QApplication.processEvents()
    run(ctrl, 1.5)
    assert w.brain.state.startswith("pet") and w.bubble() == OFFER


def test_event_125_by_bubble_with_body_clicks_between(pet):
    """몸을 눌러 놀란 직후 말풍선을 눌러도 이벤트 모션을 건너뛰지 않음, 모션 중 몸 누름은 무시(12-15)."""
    ctrl = pet(124, 3, "다래")
    w = ctrl.window
    w.brain.pos = (500.0, w.brain.floor.y)
    assert w.mark() == "event"
    click(ctrl, "mark")
    said, held = {w.bubble()}, 0
    for _ in range(3000):
        if not ctrl.talk.busy() and w.bubble() is None:
            break
        if ctrl.talk.waiting():
            held += 1
            state = w.brain.state
            if held == 5:
                body = QPoint(round(w._sprite.center().x()), round(w._sprite.top() + w._sprite.height() * .6))
                QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=body)
                assert w.brain.state == state == "motion"
        elif w.bubble():
            said.add(w.bubble())
            assert click(ctrl, "body") == "surprise"
            click(ctrl, "bubble")
        ctrl.clock[0] += .1
        w.step()
    assert held > 5 and len(said) == 4 and ctrl.affinity.stage == 125 and ctrl.affinity.event_seen


def test_quest_line_waiting_for_a_motion_is_not_reopened_or_lost(pet):
    ctrl = pet()
    w = ctrl.window
    w._waiting = [(OFFER, "normal", False, "", None, (), True), ("혼잣말", "normal", False, "", None, (), False)]
    got = []
    w.events.connect(got.extend)
    click(ctrl, "mark")
    assert got == []
    w.hush()                                                                  # 끌기 — 아직 못 본 퀘스트 말만 남음
    assert [x[0] for x in w._waiting] == [OFFER]


def test_mark_has_room_around_it_but_the_body_wins(pet):
    ctrl = pet()
    w = ctrl.window
    rect = QPointF(w._mark_rect.left() - 5, w._mark_rect.center().y())
    assert not w._mark_rect.contains(rect) and w._mark_hit().contains(rect)
    image = w.grab().toImage()
    ratio = image.width() / w.width()
    assert image.pixelColor(round(rect.x() * ratio), round(rect.y() * ratio)).alpha() > 0   # 투명하면 Windows가 뒤 창으로 넘김
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=rect.toPoint())
    assert w.bubble() == OFFER


def test_ordinary_bubble_stays_ordinary(pet):
    ctrl = pet(10, 0)
    w = ctrl.window
    assert w.mark() is None
    w.say("안녕")
    click(ctrl, "bubble")
    assert w.bubble() == "안녕"                                               # 평소 말풍선은 눌러도 그대로
    assert click(ctrl, "body") == "surprise" and w.bubble() != "안녕"


def test_minigame_ask_opens_by_mark_and_keeps_buttons_on_body(trial):  # noqa: F811
    ctrl = trial.pet
    ctrl.clock = trial.clock
    trial.start("sea")
    ctrl.window.grab()
    assert click(ctrl, "body") == "surprise" and not ctrl.window.asking()
    ctrl.window.hush()
    ctrl.window.grab()
    click(ctrl, "mark")
    text = ctrl.window.bubble()
    assert ctrl.window.asking()
    for where, state in (("body", True), ("bubble", False)):
        assert (click(ctrl, where) == "surprise") or not state
        assert ctrl.window.bubble() == text and len(ctrl.window._button_rects) == 3
    trial.answer("later")
    ctrl.window.grab()
    said = ctrl.window.bubble()
    assert click(ctrl, "body") == "surprise" and ctrl.window.bubble() == said != text
    click(ctrl, "bubble")
    assert ctrl.window.bubble() is None and ctrl.window.mark() == "offer"
