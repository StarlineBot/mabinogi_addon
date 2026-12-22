"""미니게임 게임 위 창·탭(docs/minigame-spec.md 4·5·6·11절)."""
from __future__ import annotations

import json
import time

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QImage, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from mabinogi_addon.minigame import seats
from mabinogi_addon.minigame.games import GAMES
from mabinogi_addon.minigame.store import Store
from mabinogi_addon.ui import overlay_capture
from mabinogi_addon.ui.minigame_play import MinigamePlay
from test_autofind_default_window import make_window  # noqa: F401  (픽스처)

GAME = QRect(100, 50, 1200, 900)


@pytest.fixture
def play(tmp_path):
    app = QApplication.instance() or QApplication([])
    now, front, area = [100.0], [(True, False)], [QRect(GAME)]
    p = MinigamePlay(front=lambda: front[0], game_area=lambda: area[0], home_area=lambda: QRect(0, 0, 1000, 800),
                     store=Store(tmp_path / "mg.json"), clock_fn=lambda: now[0], seed=4)
    p.now, p.front, p.area = now, front, area
    p.ended = []
    p.finished.connect(lambda *a: p.ended.append(a))
    yield p
    p.shutdown()
    p.deleteLater()
    app.processEvents()


def wait(p, view="play"):
    end = time.monotonic() + 20
    while p.view != view:
        assert time.monotonic() < end, p.view
        QTest.qWait(10)


def start(p, key, level=1):
    p.store.set_known(key)
    p.open(key, level)
    wait(p)


def solve(p, leave=0):
    """leave개 남기고 힌트로 채운다."""
    rules = p.game.rules
    while True:
        h = rules.hint(p.board, p.state)
        before = json.dumps(p.state)
        rules.apply(p.board, p.state, h)
        if rules.done(p.board, p.state):
            if leave:
                p.state = json.loads(before)
                return h
            p._after_move()
            return h


def click(p, i, button=Qt.MouseButton.LeftButton):
    QTest.mouseClick(p.panel.view, button, pos=p.panel.view.point(i).toPoint())


# ---- 창 --------------------------------------------------------------------------------------------
def test_covers_game_takes_clicks_never_focus(play):
    start(play, "num")
    w = play.window
    assert w.isVisible() and w.geometry() == GAME and w.dimmed
    assert w.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert not w.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert not w.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert play.panel.geometry().center() == w.rect().center() and play.panel.width() == 820 and play.panel.height() == 580
    image = QImage(w.size(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    w.render(image, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    for spot in (QPoint(0, 0), QPoint(w.width() - 1, w.height() - 1), QPoint(5, 400)):
        assert image.pixelColor(spot).alpha() == round(255 * .65)   # 투명한 곳이 없어야 클릭이 새지 않는다
    before = json.dumps(play.state)
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=QPoint(4, 4))
    assert play.view == "play" and json.dumps(play.state) == before   # 어두운 곳을 눌러도 닫히지 않음


def test_small_game_window_and_no_game(play):
    play.area[0] = QRect(100, 50, 640, 480)
    start(play, "fen", 0)
    assert play.window.geometry().contains(QRect(100, 50, 640, 480)) and play.window.rect().contains(play.panel.geometry())
    play.area[0] = None   # 게임이 없으면 판만, 어둡게 하지 않음
    play.window.tick()
    assert not play.window.dimmed and play.window.size() == play.panel.size()
    assert play.window.geometry().center() == QRect(0, 0, 1000, 800).center()


def test_hides_and_time_stops_when_game_is_behind(play):
    start(play, "num")
    for _ in range(4):
        play.now[0] += .5
        play.window.tick()
    at = play.time
    assert 1.4 < at <= 2.0
    play.front[0] = (False, False)
    play.window.tick()
    assert not play.window.isVisible()
    play.now[0] += 60
    play.window.tick()
    assert play.time == at and Store(play.store._path).saved("num")["time"] == pytest.approx(at, abs=.1)
    play.front[0] = (False, True)   # 우리 앱이 앞이면 보임
    play.window.tick()
    assert play.window.isVisible() and play.time == at


def test_captured_out_and_under_combat_warnings(play, monkeypatch):
    from mabinogi_addon.system import zorder
    from mabinogi_addon.ui.game_notice import GameNotice
    from mabinogi_addon.ui.pattern_overlay import PatternWarningOverlay
    assert "PlayWindow" in overlay_capture.OVERLAYS
    order = []
    monkeypatch.setattr(zorder, "bring_to_front", lambda w: order.append(w))
    warning, notice, other = PatternWarningOverlay(on_change=lambda: None), GameNotice(), PatternWarningOverlay(on_change=lambda: None)
    try:
        start(play, "num")
        QApplication.processEvents()
        order.clear()
        warning.hide()
        warning.show_message("곧 패턴!")
        warning.show()   # 앱에서는 공용 부품이 띄움
        QApplication.processEvents()
        assert order.index(play.window) < order.index(warning) and other not in order   # 숨은 창은 건드리지 않음
        play.close()
        QApplication.processEvents()
        order.clear()
        warning.hide()
        warning.show_message("곧 패턴!")
        warning.show()   # 앱에서는 공용 부품이 띄움
        QApplication.processEvents()
        assert play.window not in order and warning not in order   # 놀이 창이 없으면 예전과 같음
    finally:
        for w in (warning, notice, other):
            w.close()
            w.deleteLater()


# ---- 흐름 -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", GAMES)
def test_first_time_rule_practice_then_easy(play, key):
    play.open(key, 0)
    assert play.view == "rule" and all(c.title.text() for c in play.panel.cards)
    play.practice()
    steps = 0
    while play.view == "practice":
        assert not play.panel.next_btn.isEnabled() and play.panel.say.text()
        h = play.shown
        for i in h.cells:
            if key == "num":
                click(play, i)
                play.number(h.value)
            elif key == "fen":
                click(play, i, Qt.MouseButton.LeftButton if h.action == "line" else Qt.MouseButton.RightButton)
            else:
                for _ in range(2 if h.action == "seat" else 1):
                    if play.state["x"][i] != seats.SEAT:
                        click(play, i)
        assert play.step_done() and play.panel.next_btn.isEnabled()
        steps += 1
        play.panel.next_btn.click()
    assert steps == {"num": 4, "fen": 4, "sea": 5}[key]
    wait(play)
    assert play.level == 1 and play.store.known(key)


def test_practice_says_what_to_press(play):
    play.open("num", 1)
    play.practice()
    play.number(1)
    assert "이미 다른 칸에 있어요" in play.panel.say.text()
    click(play, 0)
    assert "점선으로 표시한 곳" in play.panel.say.text() and not play.step_done()


def test_hint_explains_then_fills_and_undo(play):
    start(play, "num")
    before = json.dumps(play.state)
    play.panel.hint_btn.click()
    assert json.dumps(play.state) == before and play.panel.say.isVisible() and play.panel.hint_btn.text() == "대신 채우기"
    play.panel.hint_btn.click()
    assert json.dumps(play.state) != before and play.panel.hint_btn.text() == "힌트"
    play.panel.undo_btn.click()
    assert json.dumps(play.state) == before and not play.panel.undo_btn.isEnabled()


def test_seat_drag_marks_and_one_undo(play):
    start(play, "sea")
    view = play.panel.view
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=view.point(0).toPoint())
    for i in (1, 2, 3):
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QMouseEvent
        at = QPointF(view.point(i))
        QApplication.sendEvent(view, QMouseEvent(QEvent.Type.MouseMove, at, view.mapToGlobal(at), Qt.MouseButton.NoButton,
                                                 Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=view.point(3).toPoint())
    assert play.state["x"][:5] == [1, 1, 1, 1, 0]
    play.undo()
    assert not any(play.state["x"])


def test_finish_record_unlock_and_signal(play):
    start(play, "sea")
    last = solve(play, leave=1)
    play._draw()
    play.time = 80.0
    for _ in range(3):
        if play.view == "play":
            click(play, last.cells[0])
    assert play.view == "clear" and play.store.opened("sea") and play.store.best("sea", 1) == 80 and play.store.saved("sea") is None
    p = play.panel
    assert not p.unlocked.isHidden() and "가장 빠른 기록" in p.stats.text() and p.up_btn.text() == "보통 풀기"
    assert p.joy.isVisible() and p.joy._frames
    p.close_btn.click()
    assert play.ended == [("sea", True)] and not play.window.isVisible()


def test_normal_locked_until_easy_done(play):
    start(play, "num", 2)
    assert play.level == 1


def test_resume_after_close_and_restart(play, tmp_path):
    start(play, "fen", 0)
    play.hint()
    play.hint()
    board, state = play.board, json.dumps(play.state)
    play.time = 42.0
    play.close()
    assert play.ended == [("fen", False)]
    again = MinigamePlay(front=lambda: (True, False), store=Store(tmp_path / "mg.json"))
    try:
        again.open("fen")
        assert again.view == "play" and again.board == board and json.dumps(again.state) == state
        assert again.time == 42 and again.level == 0
    finally:
        again.shutdown()


def test_close_while_making_keeps_old_board(play):
    start(play, "num", 0)
    old = play.board
    play.new_board()
    assert play.view == "loading"
    play.close()
    QTest.qWait(150)
    assert play.view == "" and play.store.saved("num")["board"] == old


def test_broken_save_is_ignored(tmp_path):
    path = tmp_path / "x.json"
    for text in ("{", "[]", '{"games": {"num": {"save": {"level": 1, "board": {}, "state": {}, "time": 1}}, "fen": 3}}'):
        path.write_text(text, encoding="utf-8")
        s = Store(path)
        assert all(s.saved(k) is None and not s.known(k) for k in GAMES)


def test_joy_only_when_companion_has_one():
    from mabinogi_addon.character.brain import profile_for
    from mabinogi_addon.ui.companion_joy import joy_state
    assert joy_state(profile_for("아리아", None)) == "talk_happy"
    assert {joy_state(profile_for(n, None)) for n in ("다래", "레나", "이안", "Starline", "시엘", "베르타", "비요른")} == {"stand"}


# ---- 탭 --------------------------------------------------------------------------------------------
def labels(w):
    return [w._tabs.tabText(i) for i in range(w._tabs.count())]


def test_tab_only_for_creator_and_rejudged_on_login(make_window, monkeypatch):  # noqa: F811
    from mabinogi_addon import feature_access
    creator = [False]
    monkeypatch.setattr(feature_access, "is_creator", lambda: creator[0])
    w = make_window()
    assert "미니게임" not in labels(w) and w.minigame is None and "min-width: 96px" in w._tabs.styleSheet()
    creator[0] = True
    w._refresh_character_access()
    names = labels(w)
    assert names[names.index("동행"):] == ["동행", "미니게임", "설정"] and "min-width: 86px" in w._tabs.styleSheet()
    assert [w.minigame_tab.tabText(i) for i in range(3)] == ["숫자 채우기", "울타리 잇기", "동행 자리 찾기"]
    creator[0] = False
    w._refresh_character_access()
    assert "미니게임" not in labels(w) and w.minigame is None and "min-width: 96px" in w._tabs.styleSheet()


def test_eight_tabs_fit_default_window(make_window, monkeypatch):  # noqa: F811
    from mabinogi_addon import feature_access
    monkeypatch.setattr(feature_access, "is_creator", lambda: True)
    w = make_window()
    assert w._tabs.count() == 8 and w._tabs.tabBar().sizeHint().width() <= 790


def test_tab_buttons_open_the_window(play):
    from mabinogi_addon.ui.minigame_tab import MinigameTab
    tab = MinigameTab(play)
    page = tab.pages["num"]
    assert not page.levels[2].isEnabled() and "쉬움을 한 판 풀면" in page.notes[2].text() and page.resume.isHidden()
    play.store.set_known("num")
    page.levels[0].click()
    wait(play)
    assert play.level == 0
    play.close()
    assert not page.resume.isHidden() and page.resume_note.text() == "짧은 판 · 00:00까지 풀었어요"
    page.rule.click()
    assert play.view == "rule"
    tab.deleteLater()
