"""미니게임을 동행의 부탁으로 해 보기 — 제작자 시험(docs/minigame-spec.md 15-2절)."""
from __future__ import annotations

import datetime

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config
from mabinogi_addon.character import roster
from mabinogi_addon.minigame.games import GAMES
from mabinogi_addon.minigame.light import LIGHT
from mabinogi_addon.minigame.requests import SAYS
from mabinogi_addon.ui.minigame_request import MinigameRequest
from mabinogi_addon.ui.minigame_tab import MinigameTab
from test_autofind_default_window import make_window  # noqa: F401  (픽스처)
from test_minigame_window import GAME, play, solve, start, wait  # noqa: F401  (픽스처)

ARIA = SAYS["아리아"]


@pytest.fixture
def trial(play, tmp_path, monkeypatch):  # noqa: F811
    """아리아가 화면에 서 있고 게임 창은 없음(바탕화면을 누르는 중)."""
    from mabinogi_addon.ui import character_controller as cc
    path = tmp_path / "config.json"
    real_read, real_write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: real_write(data, path))
    config.save_voice_pack("부드러운 여성")
    config.save_character(pet=True)
    clock = [1000.0]
    ctrl = cc.CharacterController(clock=lambda: clock[0])
    ctrl.set_enabled(True)
    ctrl.start(datetime.datetime(2026, 12, 23, 13))
    quiet(ctrl)
    play.front[0], play.area[0] = (False, False), None
    req = MinigameRequest(play, ctrl)
    req.clock, req.pet = clock, ctrl
    yield req
    ctrl.shutdown()


def quiet(ctrl):
    w = ctrl.window
    w._timer.stop()
    w.hush()
    w.brain.state, w.brain._goal = "stand", "roam"


def snapshot(ctrl):
    return ctrl.affinity.to_dict()


def press(ctrl, point):
    QTest.mouseClick(ctrl.window, Qt.MouseButton.LeftButton, pos=QPoint(round(point.x()), round(point.y())))


def ask(req, key="num"):
    """탭 버튼 → ! 누름 → 부탁 말풍선."""
    req.start(key)
    req.pet.window.grab()
    press(req.pet, req.pet.window._mark_rect.center())
    req.pet.window.grab()


def choose(req, key):
    press(req.pet, dict(req.pet.window._button_rects)[key].center())


def test_every_companion_has_lines():
    for c in roster.ROSTER:
        if c.has_pet and not c.coming_soon:
            says = SAYS[roster.folder(c)]
            assert set(says.ask) == {*GAMES, *LIGHT} and says.later and says.thanks and says.closed
            assert says.help == ("해 볼게" if c.name == "Starline" else "도와줄게")


def test_mark_then_bubble_with_three_buttons(trial):
    trial.start("sea")
    w = trial.pet.window
    assert w.mark() == "offer" and w.bubble() is None and trial.play.window is None
    ask(trial, "sea")
    assert w.bubble() == ARIA.ask["sea"] and [k for k, _r in w._button_rects] == ["help", "later", "skip"]
    text = w.bubble()
    trial.pet._say(trial.pet._pick("click_stand"))   # 혼잣말·쓰다듬기 대사가 덮지 않음
    trial.pet.quest_click()                          # 한 번 더 눌러도 그대로
    assert w.bubble() == text and len(w._button_rects) == 3
    trial.clock[0] += 60                             # 안 고르고 두면 말풍선만 사라지고 !는 남음
    w.step()
    assert w.bubble() is None and w.mark() == "offer" and not w.asking()


def test_later_keeps_mark_and_skip_ends(trial):
    w = trial.pet.window
    ask(trial)
    choose(trial, "later")
    assert w.bubble() == ARIA.later and w.mark() == "offer" and trial.state == "mark"
    w.hush()
    ask(trial)
    choose(trial, "skip")
    assert w.bubble() == ARIA.closed and w.mark() is None and trial.state == "" and trial.play.window is None


@pytest.mark.parametrize("end", ["solved", "x", "skip"])
def test_help_opens_short_board_and_companion_answers(trial, end):
    p, w = trial.play, trial.pet.window
    p.store.set_known("num")
    before = snapshot(trial.pet)
    ask(trial)
    choose(trial, "help")
    wait(p)
    assert p.level == 0 and w.mark() is None and w.bubble() is None
    assert not p.panel.request_skip.isHidden() and "풀던 판은 남아요" not in p.panel.how.text()
    if end == "solved":
        solve(p)
        assert p.panel.request_skip.isHidden() and p.panel.up_btn.isHidden() and p.panel.again_btn.isHidden()
        p.panel.done_btn.click()
    else:
        (p.panel.close_btn if end == "x" else p.panel.request_skip).click()
    assert not p.window.isVisible() and p.ended == [("num", end == "solved")]
    assert w.bubble() == (ARIA.thanks if end == "solved" else ARIA.closed)
    assert (w.brain.state == "talk_happy") == (end == "solved")
    assert trial.state == "" and w.mark() is None and snapshot(trial.pet) == before


def test_thanks_plays_joy_motion_under_the_bubble(trial):
    """joy가 있는 동행(12-23): 고마워 말풍선은 그대로 두고 말하기 그림 대신 기쁨 모션."""
    from mabinogi_addon.character.brain import profile_for
    pet = trial.pet
    pet.window.brain.profile = profile_for("다래")
    pet.window.frames = {n: None for n in pet.window.brain.profile.anims["joy"][0]}
    pet.request_say(ARIA.thanks, joy=3.0)
    assert pet.window.bubble() == ARIA.thanks and pet.window.brain.state == "motion"
    assert pet.window.brain.frame(trial.clock[0]) == "joy_0"


def test_first_time_shows_rule_then_short_board(trial):
    p = trial.play
    ask(trial, "fen")
    choose(trial, "help")
    assert p.view == "rule"
    p.practice()
    assert p.panel.skip_btn.text() == "연습 넘기기"
    p.skip()
    wait(p)
    assert p.level == 0
    board = p.board
    p.rule_again()      # 규칙을 보고 와도 부탁 판 그대로
    p.skip()
    assert p.view == "play" and p.board == board


@pytest.mark.parametrize("solved", [True, False])
def test_board_left_in_tab_is_untouched(trial, solved):
    p = trial.play
    p.front[0] = (False, True)
    start(p, "num", 1)
    solve(p, leave=3)
    p.close()
    saved = p.store.saved("num")
    ask(trial)
    choose(trial, "help")
    wait(p)
    if solved:
        solve(p)
    p.close()
    assert saved is not None and p.store.saved("num") == saved
    p.open("num")       # 탭으로 돌아오면 이어서 풀기·저장 그대로
    assert p.board == saved["board"] and p.panel.request_skip.isHidden() and p.window.cover is None


def test_quest_mark_comes_back(trial):
    ctrl = trial.pet
    ctrl.quest_state = lambda: "progress"
    ctrl._refresh_quest()
    assert ctrl.window.mark() == "progress"
    before = snapshot(ctrl)
    ask(trial)
    assert ctrl.window.mark() == "offer"
    choose(trial, "skip")
    assert ctrl.window.mark() == "progress" and snapshot(ctrl) == before


def test_waits_for_running_quest_talk(trial):
    ctrl = trial.pet
    ctrl.talk.queue = [object()]
    trial.start("num")
    assert ctrl.window.mark() is None and not trial.active()
    ctrl.talk.queue = []
    ctrl._refresh_quest()
    assert ctrl.window.mark() == "offer"


def test_without_game_covers_whole_monitor_and_stays(trial):
    p = trial.play
    p.store.set_known("num")
    ask(trial)
    choose(trial, "help")
    screen = QApplication.primaryScreen().geometry()
    assert p.window.geometry().contains(screen) and p.window.dimmed   # 시험 화면(800)은 판(820)보다 좁음
    p.window.tick()                      # 게임도 우리 앱도 앞이 아님 — 그래도 남음
    assert p.window.isVisible()
    p.area[0] = QRect(GAME)              # 게임 창이 생겨도 앞에 온 적이 없으면 그대로
    p.window.tick()
    assert p.window.isVisible() and p.window.geometry().contains(screen)
    p.front[0] = (True, False)
    p.window.tick()
    assert p.window.isVisible() and p.window.geometry() == GAME


@pytest.mark.parametrize("key", ["num", "catch"])
def test_accepted_while_alt_tabbed_shows_at_once(trial, key):
    """게임 창은 있는데 앞은 다른 창 — 게임으로 돌아가야 뜨던 것(사용자 01-02)."""
    p = trial.play
    p.store.set_known("num")
    p.area[0] = QRect(GAME)
    ask(trial, key)
    choose(trial, "help")
    w = (p.light if key == "catch" else p).window
    shown = []
    w.ticked.connect(shown.append)           # 한 시간·남은 시간은 이 신호로 잰다
    screen = QApplication.primaryScreen().geometry()
    assert w.isVisible() and w.dimmed and w.geometry().contains(screen)
    w.tick()
    assert w.isVisible() and shown == [True]
    p.front[0] = (True, False)               # 게임으로 돌아오면 게임 창 위로
    w.tick()
    assert w.isVisible() and w.geometry() == GAME
    p.front[0] = (False, False)              # 그 뒤로는 탭에서 연 판과 같음
    w.tick()
    assert not w.isVisible() and shown[-1] is False
    p.front[0] = (True, False)
    w.tick()
    assert w.isVisible() and w.geometry() == GAME
    p.front[0] = (False, False)
    (p.light if key == "catch" else p).close()
    assert not w.isVisible() and trial.state == ""
    p.open("num", 0) if key == "num" else p.light.open(key)   # 탭에서 열면 예전 규칙
    assert not w.isVisible()
    p.close()
    trial.pet.window.hush()
    ask(trial, key)                          # 다음 부탁은 다시 바로 보임
    choose(trial, "help")
    assert w.isVisible()


@pytest.mark.parametrize("key", ["num", "catch"])
def test_minimized_game_hides_the_request(trial, key):
    """게임을 최소화하면 게임 창이 없는 것으로 보여 모니터 전체를 덮던 것(QA 01-02)."""
    p = trial.play
    p.store.set_known("num")
    p.area[0], p.front[0] = QRect(GAME), (True, False)
    ask(trial, key)
    choose(trial, "help")
    if key == "num":
        wait(p)
    w = (p.light if key == "catch" else p).window
    shown = []
    w.ticked.connect(shown.append)
    w.tick()
    assert w.isVisible() and w.geometry() == GAME
    p.front[0], p.area[0] = (False, False), None
    w.tick()
    at = p.time
    p.now[0] += 30
    w.tick()
    assert not w.isVisible() and shown[-2:] == [False, False] and p.time == at
    p.front[0] = (False, True)               # 우리 앱이 앞이면 보임
    w.tick()
    assert w.isVisible()
    p.front[0], p.area[0] = (True, False), QRect(GAME)
    w.tick()
    assert w.isVisible() and w.geometry() == GAME


def test_hidden_request_stays_hidden_when_the_game_is_minimized(trial):
    """게임 창이 있을 때 우리 앱만 앞에 왔다가 둘 다 뒤로 간 판 — 게임을 최소화해도 다시 튀어나오지 않음."""
    p = trial.play
    p.store.set_known("num")
    p.area[0], p.front[0] = QRect(GAME), (False, True)
    ask(trial)
    choose(trial, "help")
    assert p.window.isVisible()
    p.front[0] = (False, False)
    p.window.tick()
    assert not p.window.isVisible()
    p.area[0] = None
    p.window.tick()
    assert not p.window.isVisible()


def test_own_app_in_front_without_game_does_not_end_the_cover(trial):
    p = trial.play
    p.store.set_known("num")
    p.front[0] = (False, True)
    ask(trial)
    choose(trial, "help")
    p.front[0] = (False, False)              # 게임 없이 바탕화면으로
    p.window.tick()
    assert p.window.isVisible()


@pytest.mark.parametrize("button", ["close_btn", "request_skip"])
def test_alt_tabbed_board_closes(trial, button):
    p = trial.play
    p.store.set_known("num")
    p.area[0] = QRect(GAME)
    ask(trial)
    choose(trial, "help")
    getattr(p.panel, button).click()
    assert not p.window.isVisible() and trial.state == "" and p.ended == [("num", False)]


def test_time_runs_while_alt_tabbed_board_is_visible(trial):
    p = trial.play
    p.store.set_known("num")
    p.area[0] = QRect(GAME)
    ask(trial)
    choose(trial, "help")
    wait(p)
    p.window.tick()
    before = p.time
    p.now[0] += 1
    p.window.tick()
    assert p.time == pytest.approx(before + 1)
    p.front[0] = (True, False)
    p.window.tick()
    p.front[0] = (False, False)              # 게임에 갔다가 다시 나오면 숨고 멈춤
    p.window.tick()
    at = p.time
    p.now[0] += 30
    p.window.tick()
    assert not p.window.isVisible() and p.time == at


def test_opening_another_board_ends_request(trial):
    p = trial.play
    p.store.set_known("num")
    ask(trial)
    choose(trial, "help")
    p.open("num", 1)
    assert p.ended == [("num", False)] and trial.state == "" and not p.requested and p.view == "loading"


def test_tab_button_needs_companion(trial):
    tab = MinigameTab(trial.play, trial)
    page = tab.pages["sea"]
    assert page.ask.isEnabled()
    page.ask.click()
    assert trial.pet.window.mark() == "offer" and trial.game == "sea"
    config.save_character(pet=False)
    trial.pet.sync_window()
    assert not page.ask.isEnabled() and page.ask_note.text() == "동행을 화면에 꺼내면 해 볼 수 있어요" and trial.state == ""
    tab.deleteLater()


@pytest.mark.parametrize("how", ["character", "pet_off", "logout", "exit"])
@pytest.mark.parametrize("stage", ["mark", "ask", "play"])
def test_nothing_left_when_interrupted(trial, how, stage):
    p, ctrl = trial.play, trial.pet
    ask(trial) if stage != "mark" else trial.start("num")
    if stage == "play":
        choose(trial, "help")
        assert p.window.isVisible()
    if how == "character":
        ctrl.character = roster.by_pack("조용한 여성")
        ctrl.sync_window()
        assert ctrl.window is not None
    elif how == "pet_off":
        ctrl.set_enabled(False)
    else:
        trial.shutdown()
        assert ctrl.request is None
        if how == "exit":
            p.shutdown()
    assert trial.state == "" and p.view == "" and (p.window is None or not p.window.isVisible())
    if ctrl.window is not None:
        assert ctrl.window.mark() != "offer" or ctrl.quest_state() == "offer"
        assert not ctrl.window.asking() and ctrl.window.bubble() not in (ARIA.closed, ARIA.ask["num"])


def test_outfit_change_keeps_request(trial):
    ask(trial)
    trial.pet.outfit_changed(trial.pet.character.key)
    assert trial.state == "mark" and trial.pet.window.mark() == "offer"


def test_buttons_stay_on_screen_in_corner(trial):
    w = trial.pet.window
    area = QApplication.primaryScreen().availableGeometry()
    for x in (area.left(), area.right()):
        w.hush()
        w.brain.pos = (w.brain.floor.clamp_x(x), w.brain.floor.y)
        w._place()
        ask(trial)
        for _key, r in w._button_rects:
            assert area.left() <= w.x() + r.left() and w.x() + r.right() <= area.right() + 1


def test_only_creator_sees_the_trial_button(make_window, monkeypatch):  # noqa: F811
    from mabinogi_addon import feature_access
    creator = [False]
    monkeypatch.setattr(feature_access, "is_creator", lambda: creator[0])
    w = make_window()

    def shown():
        return {page.ask.isVisibleTo(page) for page in w.minigame_tab.pages.values()}

    assert shown() == {False} and w.character_tools.request is w.minigame_request
    creator[0] = True
    w._refresh_character_access()
    assert shown() == {True}
    w.minigame.store.set_known("num")
    w.minigame.open("num", 0)
    request, view = w.minigame_request, w.minigame.view
    request.state, request.trial = "mark", True
    creator[0] = False
    w._refresh_character_access()
    assert shown() == {False} and w.minigame_request is request and w.minigame.view == view   # 풀던 창은 그대로
    assert request.state == ""                                                               # 떠 있던 시험 !는 거둠
    w.minigame.close()
