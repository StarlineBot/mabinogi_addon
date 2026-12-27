"""가벼운 미니게임 셋 — 쏟은 것 담기·짝 맞추기·비눗방울(docs/minigame-spec.md 15절)."""
from __future__ import annotations

import random

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from mabinogi_addon.minigame.light import BASKET_Y, ITEMS, LIGHT, Bubble, Catch, Item, Pairs, Pop, W
from mabinogi_addon.minigame.requests import SAYS, say_for
from mabinogi_addon.ui import minigame_light as ui
from mabinogi_addon.ui.minigame_tab import LightPage, MinigameTab
from test_autofind_default_window import make_window  # noqa: F401  (픽스처)
from test_minigame_request import ask, choose, snapshot, trial  # noqa: F401  (픽스처)
from test_minigame_window import GAME, play, start  # noqa: F401  (픽스처)


def rng():
    return random.Random(3)


# ---- 규칙(화면 없음) -----------------------------------------------------------------------------
@pytest.mark.parametrize("off,caught", [(0, True), (55, True), (-55, True), (58, False), (-200, False)])
def test_catch_only_inside_the_basket(off, caught):
    g = Catch(rng())
    g._next = 99
    g.items = [Item(g.x + off, 200, 0, 0, y=BASKET_Y - 20)]
    for _ in range(12):
        g.step(.025)
    assert g.count == (1 if caught else 0) and bool(g.items) != caught
    if not caught:   # 놓친 것은 바닥에서 잠깐 뒤 사라짐 — 벌 없음, 바닥에 있는 동안은 지나가도 안 담김
        for _ in range(16):
            g.step(.025)
        assert g.items and g.items[0].rest
        g.target = g.items[0].x
        for _ in range(60):
            g.step(.025)
        assert not g.items and g.count == 0


def test_catch_follows_the_mouse_and_ends_at_forty_seconds():
    g = Catch(rng())
    g.point(-500)
    for _ in range(40):
        g.step(.025)
    assert g.x == 58 and g.facing == -1
    g.point(W + 500)
    g.step(.025)
    assert g.x == pytest.approx(58 + 900 * .025) and g.phase > 0   # 순간이동하지 않고 걸음
    while not g.done:
        g.step(.025)
    assert 36 <= g.t <= 40.1 and g.out == Catch.ALL


def test_every_item_can_be_caught():
    """떨어지는 자리가 늘 걸어서 닿는 거리 — 잘 따라가면 가득."""
    for seed in range(20):
        g = Catch(random.Random(seed))
        while not g.done:
            falling = [i for i in g.items if not i.rest]
            if falling:
                g.point(max(falling, key=lambda i: i.y).x)
            g.step(.025)
        assert g.count == Catch.ALL and g.pile() == 13
        assert g.result("별") == "바구니가 가득 찼어요. 별 28개!"


def test_basket_fills_by_ratio():
    g, seen = Catch(rng()), []
    for g.count in range(29):
        seen.append(g.pile())
    assert seen[:4] == [0, 1, 2, 3] and seen == sorted(seen) and seen[24] == 13 and max(seen) == 13
    assert len(ui.SPOTS) == len(ui.TILTS) == 13


def pair(g, who):
    return [i for i, c in enumerate(g.cards) if c.who == who]


def test_pairs_match_cover_and_finish():
    g = Pairs(rng())
    assert len(g.cards) == 16 and all(len(pair(g, who)) in (0, 2) for who in ITEMS)
    everyone = {c.who for seed in range(30) for c in Pairs(random.Random(seed)).cards}
    assert len({c.who for c in g.cards}) == 8 and everyone == set(ITEMS)   # 판마다 여덟 명, 여러 판 하면 모두 나옴
    here = [w for w in ITEMS if pair(g, w)]
    a, b = pair(g, here[0]), pair(g, here[1])
    assert g.press(a[0]) and not g.press(a[0]) and g.press(b[0])   # 같은 카드 두 번은 무시
    assert g.cards[a[0]].up and g.cards[b[0]].up and g.count == 0
    for _ in range(19):
        g.step(.05)
    assert not g.open and not g.cards[a[0]].up and not g.cards[b[0]].up   # 틀리면 0.9초 뒤 덮임
    g.press(a[0])
    g.press(b[0])
    assert g.press(b[1]) and g.open == [b[1]] and not g.cards[a[0]].up    # 안 기다리고 다음 카드를 눌러도 됨
    g._cover()
    for who in here:
        assert not g.done
        for i in pair(g, who):
            assert g.press(i)
        assert not g.press(pair(g, who)[0])   # 찾은 카드는 안 눌림
    assert g.count == 8 and not g.done and g.moving
    for _ in range(21):
        g.step(.05)
    assert g.done and not g.moving


def test_pairs_rests_when_nothing_moves():
    g = Pairs(rng())
    assert not g.moving
    g.press(0)
    assert g.moving
    for _ in range(6):
        g.step(.05)
    assert not g.moving and g.left is None


def test_bubbles_pop_and_big_ones_split():
    g = Pop(rng())
    g.bubbles = [Bubble(200, 200, 58, True, 50, 0, "#ffffff"), Bubble(600, 200, 25, False, 50, 0, "#ffffff")]
    assert not g.press(400, 400) and g.count == 0
    assert g.press(600, 230) and g.count == 1 and len(g.bubbles) == 1
    assert g.press(230, 200) and g.count == 2
    assert len(g.bubbles) == 4 and all(not b.big and 20 <= b.r <= 28 for b in g.bubbles)
    while not g.done:
        g.step(.05)
        assert len(g.bubbles) <= Pop.MOST + 4
    assert 30 < g.t < 30.1 and g.result("") == "방울 2개를 터뜨렸어요."


def test_big_bubbles_do_come():
    g = Pop(rng())
    big = 0
    while not g.done:
        g.step(.05)
        big += any(b.big for b in g.bubbles)
    assert big


# ---- 창 --------------------------------------------------------------------------------------------
@pytest.fixture
def light(play):  # noqa: F811
    p = play.light
    p.now, p.at = play.now, [W / 2]
    p.pointer = lambda: p.at[0]
    return p


def run(p, seconds):
    for _ in range(round(seconds / .025)):
        p.now[0] += .025
        p.frame()


def test_window_is_the_same_play_window(play, light):  # noqa: F811
    play.open("catch")
    w = light.window
    assert w.isVisible() and w.geometry() == GAME and w.dimmed and light.timer.isActive()
    assert w.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus and w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert (light.panel.width(), light.panel.height()) == (820, 580) and light.panel.request_skip.isHidden()
    assert light.panel.grab().size().width() == 820
    start(play, "num")   # 퍼즐을 열면 이 창은 닫힘
    assert not w.isVisible() and light.rules is None and not light.timer.isActive() and play.window.isVisible()
    play.open("pop")     # 거꾸로도
    assert play.view == "" and not play.window.isVisible() and w.isVisible()
    play.close()
    assert not w.isVisible()


@pytest.mark.parametrize("key", ["catch", "pop"])
def test_timer_stops_when_hidden_or_closed(play, light, key):  # noqa: F811
    play.open(key)
    run(light, 1)
    at = light.rules.t
    play.front[0] = (False, False)
    light.window.tick()
    assert not light.window.isVisible() and not light.timer.isActive()
    play.now[0] += 60
    play.front[0] = (True, False)
    light.window.tick()
    assert light.window.isVisible() and light.timer.isActive() and light.rules.t == at
    light.frame()
    assert light.rules.t - at <= .05   # 숨은 동안의 시간은 세지 않음
    light.close()
    assert not light.timer.isActive() and play.ended == [(key, False)]


def test_pairs_timer_runs_only_while_turning(play, light):  # noqa: F811
    play.open("pairs")
    light.frame()
    assert not light.timer.isActive()
    QTest.mouseClick(light.panel.view, Qt.MouseButton.LeftButton, pos=ui.card_rect(5).center().toPoint())
    assert light.rules.open == [5] and light.timer.isActive()
    run(light, .5)
    assert not light.timer.isActive()
    QTest.mouseClick(light.panel.view, Qt.MouseButton.LeftButton, pos=QPoint(3, 3))   # 카드 밖
    assert light.rules.open == [5]


def test_play_to_the_end_then_once_more(play, light):  # noqa: F811
    play.open("catch")
    run(light, 41)
    p = light.panel
    assert light.end >= 0 and p.result.isVisible() and p.bar.isHidden() and p.again_btn.isVisible() and p.done_btn.isHidden()
    assert "꽃송이" in p.message.text() or "담았어요" in p.message.text()
    assert p.grab().width() == 820
    p.again_btn.click()
    assert light.end == -1 and light.rules.t == 0 and p.result.isHidden() and light.timer.isActive()
    run(light, 41)
    p.close_btn.click()
    assert play.ended == [("catch", True)]


def test_bubbles_by_click_and_rub(play, light):  # noqa: F811
    play.open("pop")
    light.rules.bubbles = [Bubble(x, 200, 25, False, 0, 0, "#9fe8ff") for x in (100, 300, 500)]
    view = light.panel.view
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=QPoint(100, 200))
    assert light.rules.count == 1
    light.rub(QPointF(300, 200))
    assert light.rules.count == 2
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=QPoint(300, 200))
    QTest.mouseMove(view, QPoint(500, 200))   # 누르지 않고 지나가면 그대로
    assert light.rules.count == 2


def test_art_for_every_companion():
    QApplication.instance() or QApplication([])
    assert set(ITEMS) == set(SAYS)
    for name in (*ITEMS, "basket_back", "basket_front"):
        assert not ui.art(name).isNull(), name


# ---- 탭 --------------------------------------------------------------------------------------------
def test_tab_has_simple_pages(play, monkeypatch):  # noqa: F811
    opened = []
    tab = MinigameTab(play)
    assert [tab.tabText(i) for i in range(tab.count())][3:] == [g.name for g in LIGHT.values()]
    monkeypatch.setattr(play, "open", lambda *a: opened.append(a))
    for key in LIGHT:
        page = tab.pages[key]
        assert isinstance(page, LightPage) and page.ask is None
        page.start.click()
        tab.setCurrentIndex(list(tab.pages).index(key))
        tab.show()
        assert page.preview.pixmap().deviceIndependentSize().width() == 300
    assert opened == [("catch",), ("pairs",), ("pop",)]
    tab.deleteLater()


# ---- 동행의 부탁 ------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", list(LIGHT))
def test_request_done_says_thanks(trial, play, light, key):  # noqa: F811
    before, w = snapshot(trial.pet), trial.pet.window
    ask(trial, key)
    assert w.bubble() == SAYS["아리아"].ask[key]
    choose(trial, "help")
    assert light.key == key and light.window.geometry().contains(w.screen().geometry()) and light.window.dimmed
    assert light.panel.request_skip.isVisible()
    if key == "pairs":
        for who in ITEMS:   # 이 판에 없는 한 명은 빈 짝
            for i in pair(light.rules, who):
                light.rules.press(i)
    run(light, 41)
    assert light.panel.again_btn.isHidden() and light.panel.done_btn.isVisible() and light.panel.request_skip.isHidden()
    light.panel.done_btn.click()
    assert w.bubble() == SAYS["아리아"].thanks and trial.state == "" and snapshot(trial.pet) == before


def test_request_skipped_in_the_window(trial, light):  # noqa: F811
    ask(trial, "pop")
    choose(trial, "help")
    run(light, 2)
    light.panel.request_skip.click()
    assert trial.pet.window.bubble() == SAYS["아리아"].closed and trial.state == "" and not light.window.isVisible()


def test_pet_gone_closes_the_light_window(trial, light):  # noqa: F811
    ask(trial, "catch")
    choose(trial, "help")
    trial.pet.set_enabled(False)
    assert trial.state == "" and not light.window.isVisible() and not light.timer.isActive()


def test_starline_boasts_only_about_puzzles():
    for key in LIGHT:
        assert say_for("Starline", key).help == "도와줄게" and say_for("Starline", key).closed == "그래, 나머진 마법으로 치우지 뭐."
    assert say_for("Starline", "num").help == "해 볼게"
    assert say_for("레나", "pop") is SAYS["레나"]


def test_only_the_creator_gets_it(make_window):  # noqa: F811
    window = make_window()
    assert window.minigame is None and window.minigame_tab is None
    window._refresh_minigame_access(True)
    assert set(LIGHT) <= set(window.minigame_tab.pages)
    window.minigame.open("catch")
    panel_window = window.minigame.light.window
    window._refresh_minigame_access(False)
    assert window.minigame is None and not panel_window.isVisible()
