"""알바 도우미(docs/part-time-job-helper-spec.md 12-18, 기획 → DEV): 코스 자료·보상 시세 계산·알바 탭·게임 위 표시.
네트워크 없음 — 경매장은 가짜 fetch."""
from __future__ import annotations

import re

import pytest
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config, feature_access
from mabinogi_addon import part_time_jobs as jobs
from mabinogi_addon.part_time_jobs import NotListed, Reward, buy_cost, drop_spoofs, price_reward, rank

EXPECTED = (
    ("가볍게 — 마을 하나", (
        ("5회 · 던바튼 아침", "07→12시 · 7분 30초", "마누스 에반 발터 스튜어트 시몬"),
        ("5회 · 이멘 마하 아침", "07→12시 · 7분 30초", "아그네스 갈빈 델 네일 엘레노아"),
        ("5회 · 던바튼 오후", "12시 넘어 · 8분쯤", "글리니스 아이라 크리스텔 네리스 발터"),
        ("9회 · 던바튼 한 바퀴", "07→17시 · 15분", "마누스 에반 발터 스튜어트 시몬 글리니스 아이라 크리스텔 네리스"),
    )),
    ("부지런히 — 티르코네일·던바튼", (
        ("10회 · 빠르게", "07→16시 · 13분 30초", "피르아스 데이안 마누스 에반 발터 스튜어트 시몬 글리니스 아이라 크리스텔"),
        ("10회 · 여유 있게", "07→17시 · 15분", "피르아스 마누스 에반 발터 스튜어트 시몬 글리니스 아이라 크리스텔 네리스"),
    )),
    ("알바왕 — 여러 마을", (
        ("15회 · 티르코네일 출발", "여섯 마을",
         "피르아스 데이안 발터 에반 스튜어트 델 네일 코렌틴 시몬 글리니스 아이라 네리스 아이바 콜헨 아스콘"),
        ("15회 · 타라 출발", "여섯 마을",
         "한스 데이안 피르아스 마누스 발터 시몬 스튜어트 글리니스 아이라 델 레리 코렌틴 아이바 콜헨 아스콘"),
        ("23회 · 여덟 마을", "여덟 마을",
         "한스 발터 마누스 에반 몬트 스튜어트 시몬 피르아스 퍼거스 데이안 네일 델 레리 아이바 "
         "글리니스 아이라 크리스텔 네리스 숀 코렌틴 리리스 베리 아스콘"),
    )),
)


# ---- 코스 자료 ----
def test_groups_names_order_and_steps_as_planned():
    got = tuple((title, tuple((c.name, c.detail, " ".join(s.job.npc for s in c.steps)) for c in courses))
                for title, courses in jobs.COURSE_GROUPS)
    assert got == EXPECTED


@pytest.mark.parametrize("course", list(jobs.COURSES.values()), ids=lambda c: c.name)
def test_each_course_count_matches_name_and_no_kind_twice(course):
    assert len(course.steps) == int(re.match(r"(\d+)회", course.name).group(1))
    kinds = [s.job.kind for s in course.steps]
    assert len(kinds) == len(set(kinds)), kinds  # 같은 종류는 에린 하루 한 번(의류점 = 옷가게)


def test_clothing_shop_and_clothes_store_are_same_kind():
    assert jobs.JOBS["시몬"].kind == jobs.JOBS["엘레노아"].kind


def test_timetable_values_follow_korean_wiki():
    j = jobs.JOBS
    assert (j["스튜어트"].report, j["시몬"].take_end, j["네일"].take_end, j["몬트"].take_end) == (11, 16, 15, 14)
    assert all(npc in j for c in jobs.COURSES.values() for npc in (s.job.npc for s in c.steps))


def test_tight_take_deadlines_marked_as_planned():
    marked = {c.name: [s.job.npc for s in c.steps if s.take_note] for c in jobs.COURSES.values()}
    assert marked["5회 · 이멘 마하 아침"] == ["네일"] and marked["5회 · 던바튼 오후"] == ["발터"]
    assert marked["15회 · 티르코네일 출발"] == ["네일"] and marked["23회 · 여덟 마을"] == ["몬트", "네일", "델"]


def test_every_course_job_maps_to_exchange_shop():
    shops = {r.shop for r in jobs.REWARDS}
    for course in jobs.COURSES.values():
        for step in course.steps:
            assert jobs.SHOP_OF_JOB[step.job.job] in shops, step.job.job
    assert jobs.shop_rewards("무기점")[0].names == ()  # 시세 없는 가게도 대응은 있음
    assert jobs.course_shops(jobs.COURSES["10회 · 빠르게"])[:3] == ["여관", "일반(양치기)", "힐러의 집"]


def test_exchange_table_copied_from_plan_data():
    assert len(jobs.REWARDS) == 104  # 기획 rewards.py.txt 그대로(교환표 그림)
    assert jobs.Reward("의류점", "튼튼한 고리", ("튼튼한 고리",), 1, 400) in jobs.REWARDS


def test_overlay_markdown_town_only_when_it_changes():
    md = jobs.overlay_markdown(jobs.COURSES["23회 · 여덟 마을"])
    lines = md.splitlines()
    assert lines[0] == "### 알바도우미 · 23회 · 여덟 마을" and lines[2] == "| # | 마을 | NPC | 알바 | 보고 |"
    assert lines[4] == "| 1 | 타라 | 한스 | 거리의 화가 | 09 |"
    assert lines[5] == "| 2 | 던바튼 | 발터 | 잡화점 | 09 |" and lines[6] == "| 3 |  | 마누스 | 힐러의 집 | 09 |"
    assert "| 5 | 벨바스트 | 몬트 | 은행 (받기 14까지) | 10 |" in lines
    assert "| 6 | 던바튼 | 스튜어트 | 도서관 | 11 (책 2권↑ 13) |" in lines
    assert lines[-1] == "한 번에 하나 · 마감 23:00" and len([x for x in lines if x.startswith("| ") and x[2].isdigit()]) == 23


# ---- 시세 계산 ----
def item(name, unit, count=1):
    return {"item_display_name": name, "auction_price_per_unit": unit, "item_count": count}


def fetcher(table):
    calls = []

    def fetch(name):
        calls.append(name)
        got = table.get(name)
        if got == 400:
            raise NotListed(name)
        if isinstance(got, Exception):
            raise got
        return got or []
    fetch.calls = calls
    return fetch


def test_spoof_listing_dropped():
    # 동봉 9골드 같은 장난 매물: 가장 싼 3건(9·15,000·16,000)의 가운데 15,000보다 5배 넘게 쌈 → 뺌
    assert drop_spoofs([(9, 1), (15000, 2), (16000, 5)]) == [(15000, 2), (16000, 5)]
    assert drop_spoofs([(3000, 1), (15000, 2), (16000, 5)]) == [(3000, 1), (15000, 2), (16000, 5)]  # 5배 이내는 둠
    assert drop_spoofs([]) == []


def test_buy_cost_cheapest_first_and_short():
    assert buy_cost([(100, 3), (200, 10)], 5) == 3 * 100 + 2 * 200
    assert buy_cost([(100, 3)], 5) is None


def test_price_per_point_and_thin_stock_note():
    reward = Reward("의류점", "차가운 실", ("차가운 실",), 1, 360)
    p = price_reward(reward, fetcher({"차가운 실": [item("차가운 실", 24000, 17), item("다른 실", 1)]}))
    assert (p.per_point, p.stock, p.note) == (67, 17, "매물 17개 — 팔면 값이 내려가요")
    many = price_reward(reward, fetcher({"차가운 실": [item("차가운 실", 24000, 150)]}))
    assert many.note == ""


def test_candidates_in_order_400_and_empty_skip():
    reward = Reward("여관", "캠프킷", ("캠프 키트", "캠프킷"), 1, 180)
    fetch = fetcher({"캠프 키트": 400, "캠프킷": [item("캠프킷", 5000, 200)]})
    p = price_reward(reward, fetch)
    assert fetch.calls == ["캠프 키트", "캠프킷"] and (p.name, p.per_point) == ("캠프킷", 28)
    nothing = price_reward(reward, fetcher({"캠프 키트": [], "캠프킷": 400}))
    assert nothing.per_point is None and not nothing.failed and nothing.name == "캠프 키트"


def test_short_stock_and_untradeable_and_failure():
    short = price_reward(Reward("잡화점", "양털", ("양털",), 10, 30), fetcher({"양털": [item("양털", 100, 4)]}))
    assert short.per_point is None
    erg = price_reward(Reward("무기점", "에르그 경험치 15000", (), 1, 300), fetcher({}))
    assert erg.per_point is None and erg.name == "에르그 경험치 15000"
    failed = price_reward(Reward("잡화점", "양털", ("양털",), 10, 30), fetcher({"양털": TimeoutError()}))
    assert failed.failed and failed.per_point is None


def test_rank_highest_first_no_price_last_in_order():
    a, b, c, d = (Reward("s", n, (n,), 1, 10) for n in "abcd")
    prices = [jobs.Price(a, "a", None), jobs.Price(b, "b", 5), jobs.Price(c, "c", 9), jobs.Price(d, "d", None)]
    assert [p.name for p in rank(prices)] == ["c", "b", "a", "d"]
    assert jobs.Price(Reward("s", "x", ("x",), 10, 1), "양털", 3).label == "양털 x10"


# ---- 탭 ----
def fake_market():
    """가짜 경매장: 이름마다 개당 값 = 이름 길이 × 1,000(차가운 실만 17개)."""
    def factory(key, deadline):
        def fetch(name):
            if name == "에르그 경험치 15000":
                raise NotListed(name)
            return [item(name, len(name) * 1000, 17 if name == "차가운 실" else 500)]
        return fetch
    return factory


@pytest.fixture
def tab(monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(config, "get_nexon_api_key", lambda: "dummy")
    from mabinogi_addon.ui.part_time_tab import PartTimeTab
    t = PartTimeTab(fetch_factory=fake_market(), now=lambda: 0.0)
    yield t
    t.shutdown()


def wait_prices(t):
    import time as _t
    end = _t.monotonic() + 5
    while t._pending is not None and _t.monotonic() < end:
        t._receive()
        _t.sleep(0.01)
    assert t._pending is None


def test_tab_default_course_and_course_saved(tab):
    assert tab.course.name == "9회 · 던바튼 한 바퀴" and tab.radios["9회 · 던바튼 한 바퀴"].isChecked()
    assert tab.course_table.rowCount() == 9 and tab.course_table.item(4, 1).text() == "시몬"
    assert [tab.course_table.horizontalHeaderItem(i).text() for i in range(6)] == list(
        ("#", "NPC", "알바", "보고", "추천 보상", "pt당 골드"))
    assert tab.course_table.item(0, 4).text() == "" and tab.course_table.item(0, 5).text() == ""  # 시세 보기 전엔 빈칸
    tab.radios["23회 · 여덟 마을"].setChecked(True)
    assert tab.title.text() == "23회 · 여덟 마을" and tab.course_table.rowCount() == 23
    assert config.load_part_time_job()["course"] == "23회 · 여덟 마을"


def test_course_row_shows_that_shop_rewards(tab):
    tab.course_table.selectRow(4)  # 시몬
    assert tab.shop_title.text() == "의류점(시몬) 보상 — pt당 골드 높은 순"
    assert tab.shop_table.rowCount() == len(jobs.shop_rewards("의류점"))
    tab.course_table.selectRow(3)  # 스튜어트 = 마법학교
    assert tab.shop_title.text().startswith("마법학교(스튜어트)")


def test_price_button_fills_best_and_ranks_shop(tab):
    tab.request_prices()
    assert not tab.price_btn.isEnabled()
    wait_prices(tab)
    assert tab.price_btn.isEnabled() and "경매장 " in tab.hint.text() and "기준" in tab.hint.text()
    assert set(tab._prices) == set(jobs.course_shops(tab.course))  # 고른 코스의 가게만
    assert tab.course_table.item(8, 4).text() == "시세 없음"  # 네리스 무기점
    tab.course_table.selectRow(4)
    golds = [int(tab.shop_table.item(r, 3).text().replace(",", "")) for r in range(tab.shop_table.rowCount())]
    assert golds == sorted(golds, reverse=True)
    best = tab.shop_table.item(0, 0).text()
    assert tab.course_table.item(4, 4).text().startswith(best) and tab.course_table.item(4, 5).text() == f"{golds[0]:,}"
    notes = {tab.shop_table.item(r, 0).text(): tab.shop_table.item(r, 4).text() for r in range(tab.shop_table.rowCount())}
    assert notes["차가운 실"] == "매물 17개 — 팔면 값이 내려가요" and notes["튼튼한 고리"] == ""


def test_no_api_key_says_so(tab, monkeypatch):
    monkeypatch.setattr(config, "get_nexon_api_key", lambda: None)
    tab.request_prices()
    assert tab._pending is None and "API 키" in tab.hint.text()


class Watcher:
    def __init__(self):
        self.game = False
        self.own = False

    def is_game_active(self):
        return self.game

    def is_self_active(self):
        return self.own


def test_overlay_toggle_saved_and_only_over_game(monkeypatch):
    QApplication.instance() or QApplication([])
    from mabinogi_addon.ui.part_time_tab import PartTimeTab
    w = Watcher()
    t = PartTimeTab(w)
    try:
        assert not t.overlay_row.isVisible() and t._overlay is None
        t.show_btn.setChecked(True)
        assert config.load_part_time_job()["overlay"]["show"] is True
        assert t._overlay is None or not t._overlay.isVisible()  # 게임이 앞이 아니면 안 보임
        w.game = True
        t._refresh_overlay()
        assert t._overlay.isVisible() and t._overlay.text() == jobs.overlay_markdown(t.course)
        t.radios["5회 · 던바튼 아침"].setChecked(True)
        assert t._overlay.text().startswith("### 알바도우미 · 5회 · 던바튼 아침")  # 코스 바꾸면 바로
        t.font_spin.setValue(20)
        t.lock_btn.setChecked(True)
        saved = config.load_part_time_job()["overlay"]
        assert (saved["fontSize"], saved["locked"]) == (20, True) and t._overlay.locked
        w.game, w.own = False, True
        t._refresh_overlay()
        assert not t._overlay.isVisible()  # 잠금이면 앱이 앞일 때 숨김
        t.lock_btn.setChecked(False)
        assert t._overlay.isVisible()      # 풀면 옮기려고 보임
        t.show_btn.setChecked(False)
        w.game = True
        t._refresh_overlay()
        assert not t._overlay.isVisible()
    finally:
        t.shutdown()


def test_tab_for_everyone_alarm_last(monkeypatch):
    from PySide6.QtCore import QRect
    from mabinogi_addon.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QApplication, 'quit', lambda: None)
    user = {"value": {"id": "1", "tier": "user", "name": "u"}}
    monkeypatch.setattr(config, "load_discord_user", lambda: user["value"])
    screen = type(app.primaryScreen())
    monkeypatch.setattr(screen, 'availableGeometry', lambda self: QRect(0, 0, 1600, 1100))
    win = MainWindow()
    try:
        titles = lambda: [win._convenience_tabs.tabText(i) for i in range(win._convenience_tabs.count())]  # noqa: E731
        # 사용자 12-19: 알람이 늘 마지막, 이름 '알바도우미', 모두 공개(제작자 아니어도)
        four = ["계산기", "그림대화 만들기", "알바도우미", "알람"]
        assert titles() == four and win._convenience_tabs.indexOf(win._alarm_scroll) == 3
        user["value"] = {"id": feature_access.CREATOR_DISCORD_ID, "tier": "creator", "name": "c"}
        win.settings_tab.login_changed.emit()
        assert titles() == four
        user["value"] = {"id": "1", "tier": "user", "name": "u"}
        win.settings_tab.login_changed.emit()
        assert titles() == four
        # 게임 위 표시도 누구나(비제작자)
        win.part_time_tab.show_btn.setChecked(True)
        monkeypatch.setattr(win._watcher, "is_game_active", lambda: True)
        win.part_time_tab._refresh_overlay()
        assert win.part_time_tab._overlay is not None and win.part_time_tab._overlay.isVisible()
        win.part_time_tab.show_btn.setChecked(False)
        # 제작자 전용은 그대로: 파티원 빠짐 알림·쿨다운 알림 상자는 비제작자에게 안 보임
        win.buff_tab.party_alert.login_refresh()
        win.debuff_tab.cooldown.login_refresh()
        assert not win.buff_tab.party_alert._allowed() and not win.debuff_tab.cooldown._allowed()
    finally:
        win._force_quit = True
        win.close()
        app.processEvents()
