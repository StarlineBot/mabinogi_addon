"""켜 둔 버프가 안 나올 때 이유 보여 주기(docs/screen-edit-mode-spec.md 4부) — 판단 한 곳, 게임 위 카드·홈·기능 화면이 같은 말."""
from __future__ import annotations

import datetime
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from PySide6.QtCore import QPoint, QRect, QSize, Qt

from mabinogi_addon import autofind_regions, blocked, cloud_sync, config
from mabinogi_addon.blocked import MISSING, REASONS, REFIND, UNREAD, BlockedWatch, buff_reason
from mabinogi_addon.ui import screen_edit_targets
from mabinogi_addon.ui.blocked_card import HowToDialog, card_pos
from mabinogi_addon.ui.overlay_host import host
from overlay_rig import GAME, OTHER, OWN_PAGE, Rig
from test_navigation import window  # noqa: F401

pytestmark = pytest.mark.autofind_default


def engine(**kw):
    return NS(**{"favorites": None, "anchor_seen": True, "time_unreadable": False, "size_unreadable": False, **kw})


# ---- 판단 ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("state,want", [
    (dict(engine=engine()), None),                                                    # 정상(걸린 버프가 없는 것 포함)
    (dict(engine=None), None),
    (dict(missing=True, engine=None), MISSING),
    (dict(engine=engine(anchor_seen=False)), None),                                   # 아직 못 봤을 뿐
    (dict(engine=engine(anchor_seen=False, size_unreadable=True)), UNREAD),
    (dict(auto=False, engine=engine(anchor_seen=False, size_unreadable=True)), None),  # 자리를 확인한 적 없음
    (dict(engine=engine(time_unreadable=True)), UNREAD),
    (dict(engine=engine(favorites=NS(lost=True, top_cut=False))), REFIND),
    (dict(engine=engine(favorites=NS(lost=False, top_cut=True))), REFIND),
    (dict(engine=engine(favorites=NS(lost=False, top_cut=False))), None),
])
def test_reason(state, want):
    assert buff_reason(**{"missing": False, "auto": True, **state}) == want


def test_words_never_ask_to_change_game_settings():
    for r in REASONS.values():
        words = r.title + r.todo + r.button
        assert not any(bad in words for bad in ("100%", "인터페이스", "글꼴", "해상도", "크기"))


def test_watch_counts_only_time_in_game_and_keeps_last_reason():
    w, t = BlockedWatch(), 100.0
    w.update(t, UNREAD)
    for _ in range(29):
        t += 1
        w.update(t, UNREAD)
    assert w.reason == UNREAD and w.confirmed is None
    w.hold()                       # 게임이 뒤 — 5분이 지나도 세지 않고, 이유는 그대로
    t += 300
    w.update(t, UNREAD)
    assert w.confirmed is None
    w.update(t + 1, UNREAD)
    assert w.confirmed == UNREAD
    w.hold()
    assert w.confirmed == UNREAD   # 홈을 보는 동안
    w.update(t + 2, REFIND)
    assert w.reason == REFIND and w.confirmed is None   # 이유가 바뀌면 처음부터
    w.update(t + 3, None)
    assert w.reason is None


def test_card_position():
    size, area = QSize(280, 100), QRect(0, 0, 1920, 1080)
    assert card_pos(size, QRect(300, 200, 150, 60), False, area) == QPoint(300, 200)      # 버프 창이 나올 자리
    assert card_pos(size, QRect(300, 200, 150, 60), True, area) == QPoint(300, 266)       # 떠 있으면 아래
    assert card_pos(size, QRect(300, 1000, 150, 60), True, area) == QPoint(300, 894)      # 아래 자리가 없으면 위
    assert card_pos(size, QRect(1800, 1050, 100, 20), False, area) == QPoint(1640, 980)   # 화면 밖으로 안 나감


# ---- 앱 -------------------------------------------------------------------------------------------
@pytest.fixture
def app_state(window, monkeypatch):
    w, app = window
    rig = Rig(w, app, monkeypatch, enabled=False)
    state = NS(w=w, app=app, rig=rig, reason=UNREAD, boss=False, hidden=False, t=1000.0)
    monkeypatch.setattr(w, "_buff_blocked", lambda: state.reason)
    monkeypatch.setattr(w, "_buff_used", lambda: not w._paused)
    monkeypatch.setattr(w, "_game_ui_hidden", lambda: state.hidden)
    monkeypatch.setattr(w.boss_tab, "has_region", lambda: True)
    monkeypatch.setattr(w.boss_tab, "is_boss_present", lambda: state.boss)

    def run(seconds):
        for _ in range(seconds):
            state.t += 1
            w._update_blocked(state.t)
        ov = host().slot("blocked").widget
        return ov is not None and ov.isVisible()
    state.run = run
    w._blocked.clear()
    return state


def card():
    return host().slot("blocked").widget


def test_card_after_30s_takes_clicks_and_goes_away_when_solved(app_state):
    s = app_state
    s.w._apply_lock("buff", True)      # 버프 창이 안 떠 있음(풀려 있으면 견본 아래로)
    host().overlay("buff").move(300, 200)
    assert not s.run(30)
    assert s.run(1)
    c = card()
    assert (c.title.text(), c.body.text().replace("\n", " "), c.button.text()) == (
        "버프를 읽지 못하고 있어요", REASONS[UNREAD].todo, "화면 보내기")
    assert not c.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert c.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert c.pos() == QPoint(300, 200)
    s.reason = None
    assert not s.run(1)


def test_locked_card_is_not_click_through(app_state, monkeypatch):
    calls = []
    monkeypatch.setattr("mabinogi_addon.system.clickthrough.set_click_through", lambda w, on: calls.append((type(w).__name__, on)))
    assert app_state.run(31)
    assert ("BlockedCard", True) not in calls


def test_card_hidden_in_boss_fight_other_window_pause_and_loading(app_state):
    s = app_state
    assert s.run(31)
    s.boss = True
    assert not s.run(1)
    s.boss = False
    assert s.run(1)
    s.rig.front = OTHER
    assert not s.run(1)
    s.rig.front = OWN_PAGE
    assert not s.run(1)
    s.rig.front = GAME
    assert s.run(1)
    s.hidden = True                 # 로딩·접속 전
    assert not s.run(1)
    s.hidden = False
    assert s.run(1)
    s.w._paused = True
    assert not s.run(1)
    s.w._paused = False
    assert not s.run(30) and s.run(1)   # 다시 켜면 처음부터 30초


def test_boss_presence_is_asked_only_while_blocked(app_state):
    s = app_state
    asked = s.w.boss_tab._presence_wanted_fn
    before = bool(asked())
    s.run(31)
    assert asked()
    s.reason = None
    s.run(1)
    assert bool(asked()) == before


def test_close_is_for_today_and_same_reason_only(app_state):
    s = app_state
    assert s.run(31)
    card().close_btn.click()
    assert not card().isVisible() and not s.run(40)
    today = datetime.date.today()
    assert config.load_blocked_closed() == {UNREAD: today.isoformat()}
    assert "blockedClosed" not in cloud_sync.strip_for_sync(config._read_local_config()).get("general", {})   # PC마다 다름
    assert s.w._home_state()["blocked"] is REASONS[UNREAD]    # 홈에는 막힌 동안 계속
    s.reason = REFIND
    assert not s.run(30) and s.run(1)                         # 다른 이유는 뜸
    s.reason = UNREAD
    s.w._blocked_closed[UNREAD] = (today - datetime.timedelta(days=1)).isoformat()
    assert not s.run(30) and s.run(1)                         # 다음 날


def test_not_in_screen_edit_list_and_hidden_while_editing(app_state):
    s = app_state
    assert s.run(31)
    assert "blocked" not in [t.key for t in screen_edit_targets.build(s.w)]
    s.w.start_screen_edit()
    try:
        assert "blocked" not in s.w.screen_edit.panel.rows
        host().refresh()
        assert not card().isVisible()
    finally:
        s.w.screen_edit.finish()


def test_buttons(app_state, monkeypatch):
    s = app_state
    asked, refound, returned = [], [], []
    monkeypatch.setattr(s.w, "open_inquiry_for", asked.append)
    monkeypatch.setattr(s.w, "_home_refind", lambda: refound.append(1))
    monkeypatch.setattr(autofind_regions, "active", lambda: True)
    monkeypatch.setattr(autofind_regions, "auto_return", returned.append)
    s.run(31)
    card().button.click()
    assert asked == ["buff"] and not s.run(5)      # 보내기로 했으니 게임 위에서는 오늘 그만
    s.reason = REFIND
    assert s.run(31)
    card().button.click()
    assert returned == ["buff"] and refound == [1] and not card().isVisible()
    assert not s.run(30) and s.run(1)              # 다시 찾아도 그대로면 30초 뒤 다시
    s.reason = MISSING
    assert s.run(31) and card().button.text() == "방법 보기"
    card().button.click()
    dialog = s.w._how_to
    assert isinstance(dialog, HowToDialog) and dialog.isVisible()
    dialog.ask.click()
    assert asked == ["buff", "buff"] and not dialog.isVisible()


def test_home_card_and_row_say_the_same_and_are_kept_while_app_is_in_front(app_state):
    s = app_state
    page = s.w.home_page
    s.run(1)
    state = s.w._home_state()
    assert state["rows"]["buff"][:2] == (blocked.HOME_ROW, "warn") and "blocked" not in state
    s.run(30)
    s.rig.front = OWN_PAGE                          # 게임을 내리고 홈을 봄
    s.run(3)
    page.update_state(s.w._home_state())
    assert not page.blocked_box.isHidden()
    assert (page.blocked_title.text(), page.blocked_todo.text(), page.blocked_btn.text()) == (
        REASONS[UNREAD].title, REASONS[UNREAD].todo, REASONS[UNREAD].button)
    assert page.rows["buff"]._last == (blocked.HOME_ROW, "warn")
    s.w.buff_controller = NS(item_count=0)
    try:
        assert s.w._buff_status()[0] == REASONS[UNREAD].todo      # 기능 화면도
    finally:
        s.w.buff_controller = None
    pressed = []
    s.w._blocked_action = pressed.append
    page.blocked_btn.click()
    assert pressed == [UNREAD]
    s.w._paused = True
    page.update_state(s.w._home_state())
    assert page.blocked_box.isHidden() and page.rows["buff"]._last[0] != blocked.HOME_ROW


def test_new_game_forgets_the_reason(app_state):
    s = app_state
    s.run(31)
    s.w._reset_for_new_game("restart")
    assert s.w._blocked.reason is None


def test_no_text_tells_users_to_change_game_ui_settings():
    ui = Path(blocked.__file__).parent
    for path in (ui / "ui/main_window.py", ui / "blocked.py", ui / "ui/blocked_card.py"):
        text = path.read_text(encoding="utf-8")
        assert "100%로 바꿔" not in text and "글꼴 설정을 확인" not in text


def test_real_judgment_path_used_by_every_screen(window, monkeypatch):
    """판단을 바꿔 끼우지 않고: 자동 찾기 상태·엔진 값 → 상태 줄·홈 줄·콕 집어 묻기."""
    w, _app = window
    place = {"buff": "found"}
    monkeypatch.setattr(autofind_regions, "active", lambda: True)
    monkeypatch.setattr(autofind_regions, "place", lambda key: place.get(key, "wait"))
    monkeypatch.setattr(autofind_regions, "wanted", lambda key: True)
    monkeypatch.setattr(autofind_regions, "source", lambda key: "auto")
    monkeypatch.setattr("mabinogi_addon.ui.main_window._feature_region",
                        lambda key: {"x": 0, "y": 0, "w": 9, "h": 9} if place.get(key) == "found" else None)
    monkeypatch.setattr(w, "_home_feature_on", lambda key: key == "buff")
    monkeypatch.setattr(w, "_game_ui_hidden", lambda: False)
    monkeypatch.setattr(w._watcher, "is_game_active", lambda: True)
    w.buff_controller, w._engine = NS(item_count=0), engine(anchor_seen=False, size_unreadable=True)
    try:
        for now, change, want in ((0, {}, UNREAD), (10, {"buff": "missing"}, MISSING)):
            place.update(change)
            w._blocked.clear()
            for t in range(32):
                w._update_blocked(5000.0 + now * 100 + t)
            assert w._blocked.confirmed == want
            assert w._buff_status()[0] == REASONS[want].todo
            state = w._home_state()
            assert state["blocked"] is REASONS[want] and state["rows"]["buff"][:2] == (blocked.HOME_ROW, "warn")
            assert "buff" in w._failing_now()
        place["buff"] = "hidden"        # 접속 전
        w._update_blocked(9000.0)
        assert w._blocked.reason is None and "blocked" not in w._home_state()
    finally:
        w.buff_controller = w._engine = None
