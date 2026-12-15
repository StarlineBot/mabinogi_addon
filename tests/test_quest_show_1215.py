"""퀘스트 대화가 보여 주는 것(그림·구간 모션·♥125 이벤트 모션)은 끝까지 나온 뒤 다음으로, 퀘스트 대화 중 캐릭터 누름 = 말풍선 누름
(QA 12-15 반려 — 사용자 0.73.0 후보 실측)."""
from __future__ import annotations

import pytest

from mabinogi_addon import config
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import motions as mo
from mabinogi_addon.character.lines import Line
from tests.test_affinity_deep import KEY, play_out
from tests.test_affinity_quests import _controller


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", path)
    real_read, real_write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: real_write(data, path))
    return path


def _ready(ctrl, fake, frames=True):
    fake.frames = {n for m in mo.of("다래") for n in m.names()} if frames else set()
    fake.brain.pos, fake.brain.state, fake.brain._goal = (500.0, 700.0), "stand", "roam"


def _mash(ctrl, fake, times=5):
    """말풍선·캐릭터·머리 위 표시를 마구 누름(창이 내는 사건 그대로)."""
    for i in range(times):
        ctrl._on_events([("quest_click", "bubble")] if i % 2 else [("quest_click",)])


# ---- ♥125 이벤트 ----------------------------------------------------------------------------
def test_event_motion_plays_to_the_end_before_line_3(app, cfg, monkeypatch):
    ctrl, fake = _controller(monkeypatch, value=124, cleared=3)
    try:
        _ready(ctrl, fake)
        ctrl._on_events([("quest_click",)])
        ctrl._on_events([("quest_click",)])          # ①② 말함
        said = list(fake.said)
        ctrl._on_events([("quest_click",)])          # ② 뒤 → 모션(말풍선 없이)
        assert fake.brain.state == "motion" and fake.brain.motion_key == "motion_key_door"
        assert ctrl.talk.motion_wait and ctrl.talk.busy() and fake.brain.quest_talking and fake.brain.quest_motion
        queue, before = list(ctrl.talk.queue), ctrl.affinity.to_dict()
        t0 = fake.brain._t0
        _mash(ctrl, fake)                             # 모션 중 누름 — 아무 일 없음
        assert fake.said == said and ctrl.talk.queue == queue and ctrl.affinity.to_dict() == before
        assert fake.brain.state == "motion" and fake.brain._t0 == t0   # 모션이 끊기거나 처음부터 다시 하지 않음
        play_out(ctrl, fake)                          # 모션 끝 → ③
        assert len(fake.said) == len(said) + 1 and not ctrl.talk.motion_wait
        while ctrl.talk.busy():
            ctrl._on_events([("quest_click", "bubble")])
        assert ctrl.affinity.value == 125 and ctrl.affinity.event_seen
    finally:
        ctrl.window = None
        ctrl.shutdown()


def test_event_without_motion_pictures_goes_straight_to_line_3(app, cfg, monkeypatch):
    ctrl, fake = _controller(monkeypatch, value=124, cleared=3)
    try:
        _ready(ctrl, fake, frames=False)              # 입은 옷에 모션 그림이 없음
        for _ in range(3):
            ctrl._on_events([("quest_click",)])
        assert len(fake.said) == 3 and not ctrl.talk.motion_wait and fake.brain.quest_motion is None
    finally:
        ctrl.window = None
        ctrl.shutdown()


def test_replay_event_waits_for_motion_too(app, cfg, monkeypatch):
    ctrl, fake = _controller(monkeypatch, value=125, cleared=3, eventSeen=True)
    try:
        _ready(ctrl, fake)
        monkeypatch.setattr(ctrl, "pet_visible", lambda: True)
        assert ctrl.card_memory(KEY["다래"], None)    # 추억 칸 — 이벤트 다시 보기
        ctrl._on_events([("quest_click", "bubble")])  # ①에서 ②
        assert not ctrl.talk.motion_wait
        ctrl._on_events([("quest_click", "bubble")])  # ② 뒤 → 모션
        n = len(fake.said)
        assert n == 2
        assert ctrl.talk.motion_wait and fake.brain.state == "motion"
        _mash(ctrl, fake)
        assert len(fake.said) == n
        play_out(ctrl, fake)
        assert len(fake.said) == n + 1
    finally:
        ctrl.window = None
        ctrl.shutdown()


def test_motion_cut_by_drag_continues_talk(app, cfg, monkeypatch):
    """모션이 끌기로 끊겨도 기다림은 풀리고 다음 말로."""
    ctrl, fake = _controller(monkeypatch, value=124, cleared=3)
    try:
        _ready(ctrl, fake)
        for _ in range(3):
            ctrl._on_events([("quest_click",)])
        assert ctrl.talk.motion_wait
        b, n = fake.brain, len(fake.said)
        t = ctrl._clock() + 0.1
        b.quest_talking = False                       # 창 밖에서 들어온 끌기(테스트용 — 실제 창은 퀘스트 대화 중 끌기를 막음)
        b.press(t, 500.0, 650.0)
        b.move(t + 0.05, 600.0, 600.0)
        assert b._dragging
        ctrl._on_events(b.tick(t + 0.1, False))
        assert not ctrl.talk.motion_wait and len(fake.said) == n + 1
    finally:
        ctrl.window = None
        ctrl.shutdown()


# ---- 끝내기(그림 → 구간 모션) ------------------------------------------------------------------
def test_claim_picture_then_stage_motion_play_to_the_end(app, cfg, monkeypatch):
    from mabinogi_addon.ui import quest_picture as qp

    ctrl, fake = _controller(monkeypatch, value=149, cleared=0, clearedStage=125, eventSeen=True, taken=True,
                             questProgress={"erinn_night": 10})
    clock = [0.0]
    real = qp.QuestPicture
    monkeypatch.setattr(qp, "QuestPicture", lambda pixmap: real(pixmap, clock=lambda: clock[0]))
    try:
        _ready(ctrl, fake)
        ctrl._apply_motions(fake)
        assert fake.marks[-1] == "done"
        ctrl._on_events([("quest_click",)])           # 노란 ? → 첫 줄
        ctrl._on_events([("quest_click", "bubble")])  # → 옷 + 그림
        picture = ctrl._picture
        assert picture is not None and ctrl.talk.waiting()
        n = len(fake.said)
        _mash(ctrl, fake)
        picture.mouseReleaseEvent(_left_release())    # 그림을 눌러도 닫히지 않음
        clock[0] = 2.5
        picture.step()
        assert ctrl._picture is picture and len(fake.said) == n
        clock[0] = 3.0 + 0.36                         # 3초 + 사라짐 → 다음 줄
        picture.step()
        assert ctrl._picture is None and len(fake.said) == n + 1
        fake.brain.state, fake.brain._goal = "stand", "roam"   # 옷 갈아입기로 창이 다시 서는 것과 같게
        while ctrl.talk.queue:
            ctrl._on_events([("quest_click", "bubble")])
        assert fake.brain.state == "motion" and fake.brain.motion_key == "motion_sunshade"   # 마지막 줄 뒤 구간 모션
        assert ctrl.talk.motion_wait and ctrl.talk.busy() and fake.marks[-1] is None
        t0, before, said = fake.brain._t0, ctrl.affinity.to_dict(), len(fake.said)
        _mash(ctrl, fake)                             # 모션 중 누름 — 클릭 반응·찔러 보기·대사 없음
        assert fake.brain.state == "motion" and fake.brain._t0 == t0
        assert ctrl.affinity.to_dict() == before and len(fake.said) == said
        play_out(ctrl, fake)
        assert not ctrl.talk.busy() and not fake.brain.quest_talking   # 모션이 끝나야 대화 끝
    finally:
        ctrl.window = None
        ctrl.shutdown()


def _left_release():
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    pos = QPointF(10, 10)
    return QMouseEvent(QMouseEvent.Type.MouseButtonRelease, pos, pos, Qt.MouseButton.LeftButton,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)


def test_queued_stage_motion_waits_until_talk_ends():
    """구간 모션을 말 끝에 하려고 미뤘으면(말하는 중) 그 모션이 끝날 때까지 기다림, 말이 끝나 서지 못하면 버리고 끝."""
    b = br.Brain(br.Floor(0, 1000, 700), profile=br.PROFILES["다래"])
    spec = next(m for m in mo.of("다래") if m.stage == 100)
    b.motions = {spec.key: spec}
    b.pos, b._goal = (500.0, 700.0), "roam"
    b._go("talk", 1.0)
    b.show_motion(spec.key, 1.0)
    assert b._queued_motion == spec.key
    b.quest_motion = spec.key
    assert ("quest_motion_done",) not in b.tick(1.1, False)   # 말하는 중 — 아직
    b._go("drag", 1.2)                                        # 말이 끝나지 못하고 끌림
    assert ("quest_motion_done",) in b.tick(1.3, False) and b._queued_motion is None and b.quest_motion is None


# ---- 창: 퀘스트 대화 중 캐릭터 누름 = 말풍선 누름 ---------------------------------------------------
def test_figure_press_during_quest_talk_is_bubble_press(app):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from mabinogi_addon.ui import pet_window

    clock = [10.0]
    profile = br.PROFILES["다래"]
    b = br.Brain(br.Floor(0, 1000, 700), profile=profile)
    b.pos = (300.0, 700.0)
    w = pet_window.PetWindow(b, pet_window.load_frames("다래", profile), "#888888", clock=lambda: clock[0])
    got = []
    w.events.connect(got.extend)

    def press(pos):
        glob = QPointF(w.x() + pos.x(), w.y() + pos.y())
        w.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, pos, glob, Qt.MouseButton.LeftButton,
                                      Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))

    try:
        w.grab()
        body = QPointF(w._sprite.center())
        assert w._on_figure(body)
        w.say(Line("…저기, 잠깐 시간 괜찮아?"), more=True)
        clock[0] += 5.0
        w.grab()
        b.quest_click = b.quest_talking = True
        press(body)                                   # 말풍선이 떠 있는 퀘스트 대화 중 몸 누름 → 말풍선 누름과 같음
        assert got == [("quest_click", "bubble")] and b._press is None and b.state != "surprise"
        got.clear()
        b.quest_talking = False                       # 퀘스트 대화가 아니면 예전대로 brain.press(끌기·클릭 반응)
        press(body)
        assert got == [] and b._press is not None
        b._press = None
        w._bubble = None
        b.quest_talking, b.quest_motion = True, "motion_key_door"   # 말풍선 없이 보여 주는 모션을 기다리는 중
        press(body)
        assert got == [("quest_click", "bubble")] and b._press is None
        got.clear()
        b.quest_motion = None                         # 대화가 끝나 말풍선도 기다림도 없음 → 예전대로
        press(body)
        assert got == [] and b._press is not None
    finally:
        w.close()


# ---- 기다리는 중 창이 새로 만들어지거나 닫힘(QA 12-15 반려) ---------------------------------------------
@pytest.mark.parametrize("how", ["remake", "close"])
def test_window_change_during_motion_wait_does_not_freeze(app, cfg, monkeypatch, how):
    from mabinogi_addon.ui import character_controller as cc
    from tests.test_affinity_quests import _Window

    ctrl, fake = _controller(monkeypatch, value=124, cleared=3)
    try:
        _ready(ctrl, fake)
        for _ in range(3):
            ctrl._on_events([("quest_click",)])
        assert ctrl.talk.motion_wait and len(fake.said) == 2
        new = _Window()
        new.start = lambda: None
        _ready(ctrl, new)
        monkeypatch.setattr(ctrl, "_make_window", lambda: new)
        monkeypatch.setattr(config, "load_pet_on", lambda: how == "remake")
        ctrl._window_for = None
        cc.CharacterController.sync_window(ctrl)     # 옷 갈아입기 = 창 다시 만듦 / 캐릭터 띄우기 끔 = 창 닫음
        assert not ctrl.talk.motion_wait and not ctrl.talk.waiting()
        if how == "remake":
            assert ctrl.window is new and len(new.said) == 1          # 다음 말(③)은 새 창에
        else:
            assert ctrl.window is None
            ctrl.window = new                                          # 다시 켬
            ctrl._refresh_quest()
            ctrl._on_events([("quest_click", "bubble")])               # 남은 말(③)부터
            assert len(new.said) == 1
        while ctrl.talk.busy():
            ctrl._on_events([("quest_click", "bubble")])
        assert ctrl.affinity.value == 125 and ctrl.affinity.event_seen
    finally:
        ctrl.window = None
        ctrl.shutdown()
