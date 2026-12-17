"""버프 트래커 안 '파티원 빠짐 알림' — 제작자 전용(docs/party-buff-check-spec.md 12-17)."""

from pathlib import Path

import cv2
import numpy as np
import pytest
from test_navigation import window

from mabinogi_addon import catalog, config, feature_access, image_io
from mabinogi_addon.detect import party_buffs as pb
from mabinogi_addon.tracker.party_buffs import (
    MARCH,
    OVERTURE,
    PAIR_LABEL,
    VIVACE,
    PartyWatch,
    WatchItem,
    default_item,
    load_item,
    slots_for,
    wants_sound,
    warning_text,
)

DATA = Path(__file__).resolve().parent / "data"
SHARP = "sharp"  # 상태지원
CHECK_YS = (200, 222, 244, 266, 288)  # 1080p 파티 목록 체크 표시 위(왼쪽 위 x 132)


def screen():
    return image_io.imread(DATA / "image.png")


def icons(*ids):
    cat = {b.id: b for b in catalog.available_catalog()}
    return {bid: pb.load_icon(cat[bid].match_icon) for bid in ids}


def party_area():
    (x, y, w, h), rows = pb.find_party_list(screen())
    return screen()[y:y + h, x:x + w].copy(), rows


def erase(area, rows, row, bid):
    """row(1부터) 줄의 그 버프 아이콘을 같은 줄 빈 바탕으로 덮음(빠진 것처럼)."""
    out = area.copy()
    icon = icons(bid)[bid]
    y0 = rows.ys[row - 1] + pb.STRIP_TOP
    band = out[y0:y0 + pb.STRIP_HEIGHT]
    _, _, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(band, icon, cv2.TM_CCOEFF_NORMED))
    blank = out[y0 + y:y0 + y + 16, 250:266].copy()  # 아이콘 띠 오른쪽 끝(이 줄은 아이콘이 없는 자리)
    band[y:y + 16, x:x + 16] = blank
    return out


# ---- 탐지(실제 1080p 스크린샷) ----

def test_auto_find_five_rows_and_area():
    (x, y, w, h), rows = pb.find_party_list(screen())
    assert rows.count == 5
    assert tuple(y + r for r in rows.ys) == CHECK_YS and x + rows.x == 132
    assert x <= 0 + 5 and x + w >= 280 and y < CHECK_YS[0] and y + h > CHECK_YS[-1] + 13


def test_each_row_has_overture_and_march_and_only_row2_lacks_sharp():
    area, rows = party_area()
    found = pb.read_buffs(area, rows, icons(OVERTURE, VIVACE, MARCH, SHARP))
    assert [OVERTURE in f and MARCH in f for f in found] == [True] * 5
    assert [SHARP in f for f in found] == [True, False, True, True, True]
    assert not any(VIVACE in f for f in found)  # 이 화면엔 비바체 받은 사람 없음(0.64 이하)
    scores = pb.best_scores(area, rows, icons(OVERTURE, MARCH, VIVACE))
    assert min(s[OVERTURE] for s in scores) > 0.95 and min(s[MARCH] for s in scores) > 0.9
    assert max(s[VIVACE] for s in scores) < 0.7


def test_rows_near_known_column_and_none_without_list():
    area, rows = party_area()
    assert pb.find_rows(area) == rows == pb.find_rows(area, near_x=rows.x + 3)
    assert pb.find_rows(screen()[600:800, 600:900]) is None and pb.find_party_list(screen()[600:900, 600:1200]) is None


def test_detect_once_is_fast():
    import time
    area, rows = party_area()
    ic = icons(OVERTURE, VIVACE, MARCH)
    times = []
    for _ in range(30):
        start = time.perf_counter()
        pb.read_buffs(area, pb.find_rows(area, near_x=rows.x), ic)
        times.append(time.perf_counter() - start)
    assert min(times) < 0.005  # 1회 5ms 이하(CLAUDE.md 성능 목표 — 병렬 테스트 부하를 빼려고 가장 빠른 회)


# ---- 상태 머신 ----

def watch(*extra):
    return PartyWatch([default_item(OVERTURE, "전장의 서곡"), default_item(VIVACE, "비바체"),
                       default_item(MARCH, "행진곡"), *extra])


FULL = frozenset({OVERTURE, MARCH})


def test_defaults_and_pair_slot():
    assert [default_item(b).on for b in (OVERTURE, VIVACE, MARCH, SHARP)] == [True, True, True, False]
    assert [s.label for s in watch().slots] == [PAIR_LABEL, "행진곡"]
    only = slots_for([default_item(OVERTURE, "전장의 서곡"), WatchItem(VIVACE, "비바체", on=False)])
    assert [s.label for s in only] == ["전장의 서곡"]
    item = load_item({"items": {SHARP: {"on": True, "sound": "x"}}}, SHARP, "상태지원")
    assert (item.on, item.sound) == (True, True)


def test_had_then_missing_twice_alerts_once():
    w = watch()
    assert w.observe([FULL, FULL]) == []
    assert w.observe([FULL, frozenset({OVERTURE})]) == []  # 한 번 없음 — 아직
    drops = w.observe([FULL, frozenset({OVERTURE})])
    assert [(d.row, d.slot.label) for d in drops] == [(2, "행진곡")] and warning_text(drops) == "2번 · 행진곡 빠짐"
    assert w.observe([FULL, frozenset({OVERTURE})]) == []  # 계속 없음 — 다시 안 알림


def test_single_miss_is_ignored():
    w = watch()
    w.observe([FULL])
    w.observe([frozenset({OVERTURE})])
    assert w.observe([FULL]) == [] and w.observe([frozenset({OVERTURE})]) == []


def test_never_had_is_not_alerted():
    w = watch()
    for _ in range(5):
        assert w.observe([FULL, frozenset({OVERTURE})]) == []


def test_overture_vivace_swap_is_not_a_drop():
    w = watch()
    w.observe([FULL])
    for _ in range(3):
        assert w.observe([frozenset({VIVACE, MARCH})]) == []
    w.observe([frozenset({MARCH})])
    drops = w.observe([frozenset({MARCH})])
    assert warning_text(drops) == f"1번 · {PAIR_LABEL} 빠짐"


def test_whole_list_gone_resets_without_alert():
    w = watch()
    w.observe([FULL, FULL])
    assert w.observe(None) == [] and w.observe([]) == [] and w.rows == 0
    # 다시 보였을 때 없는 사람은 '처음부터 없음'
    for _ in range(3):
        assert w.observe([FULL, frozenset({OVERTURE})]) == []


def test_reacquire_then_drop_again_alerts_again():
    w = watch()
    w.observe([FULL])
    w.observe([frozenset({OVERTURE})])
    assert w.observe([frozenset({OVERTURE})])
    w.observe([FULL])
    w.observe([frozenset({OVERTURE})])
    assert warning_text(w.observe([frozenset({OVERTURE})])) == "1번 · 행진곡 빠짐"


def test_many_rows_same_moment_one_text():
    w = watch()
    w.observe([FULL] * 4)
    lost = [FULL, frozenset({MARCH}), FULL, frozenset({MARCH})]
    w.observe(lost)
    drops = w.observe(lost)
    assert warning_text(drops) == f"2번·4번 · {PAIR_LABEL} 빠짐"
    w2 = watch()
    w2.observe([FULL] * 4)
    mixed = [FULL, frozenset({OVERTURE}), FULL, frozenset({MARCH})]
    w2.observe(mixed)
    assert warning_text(w2.observe(mixed)) == f"2번 · 행진곡 빠짐 / 4번 · {PAIR_LABEL} 빠짐"


def test_row_count_change_restarts_without_alert_and_sound_flag():
    w = watch()
    w.observe([FULL, FULL, FULL])
    assert w.observe([FULL, frozenset()]) == [] and w.observe([FULL, frozenset()]) == []  # 한 사람 나감 → 처음부터
    quiet = PartyWatch([WatchItem(MARCH, "행진곡", on=True, sound=False)])
    quiet.observe([FULL])
    quiet.observe([frozenset()])
    drops = quiet.observe([frozenset()])
    assert drops and not wants_sound(drops)


# ---- 화면(버프 탭, 제작자 전용) ----

def set_creator(monkeypatch, on=True):
    user = ({'id': feature_access.CREATOR_DISCORD_ID, 'tier': 'creator', 'name': 'c'} if on
            else {'id': '1', 'tier': 'user', 'name': 'u'})
    monkeypatch.setattr(config, 'load_discord_user', lambda: user)


def alert(window, monkeypatch, *, creator=True, frames=None):
    w, app = window
    set_creator(monkeypatch, creator)
    a = w.buff_tab.party_alert
    calls = []
    feed = frames if frames is not None else [party_area()[0]]

    def grab():
        calls.append(1)
        return feed[0]
    a._grab_fn = grab
    a.login_refresh()
    return w, app, a, feed, calls


def select(w, bid):
    tab = w.buff_tab
    tab.buff_list.setCurrentRow(tab._rows().index(bid))


def save_region():
    raw = config._read_local_config()
    raw["partyBuffAlert"] = {"region": {"x": 0, "y": 192, "w": 295, "h": 183}}
    config._write_local_config(raw)


def test_non_creator_buff_tab_unchanged(window, monkeypatch):
    save_region()
    w, app, a, feed, calls = alert(window, monkeypatch, creator=False)
    select(w, MARCH)
    a._tick()
    assert not a.display_box.isVisibleTo(w.buff_tab) and not a.item_box.isVisibleTo(w.buff_tab)
    assert calls == [] and not a._warning.isVisible()


def test_creator_boxes_defaults_and_save(window, monkeypatch):
    w, app, a, feed, calls = alert(window, monkeypatch)
    select(w, MARCH)
    assert a.display_box.isVisibleTo(w.buff_tab) and a.item_box.isVisibleTo(w.buff_tab)
    assert a.count_label.text() == "○ 지정 안 됨" and not a.view_btn.isEnabled()
    assert a.on_check.isChecked() and a.sound.isChecked() and a.sound.isEnabled()
    select(w, SHARP)
    assert not a.on_check.isChecked() and not a.sound.isEnabled()
    a.on_check.setChecked(True)
    assert config._read_local_config()["partyBuffAlert"]["items"][SHARP] == {"on": True, "sound": True}
    assert w.buff_tab._display_name(SHARP) in [s.label for s in a.watch.slots]
    a._tick()
    assert calls == []  # 영역이 없으면 판독 안 함


def test_live_drop_shows_center_warning(window, monkeypatch, tmp_path):
    save_region()
    area, rows = party_area()
    w, app, a, feed, calls = alert(window, monkeypatch, frames=[area])
    monkeypatch.setattr(a, '_sound_path', lambda: tmp_path / "파티 버프 알림.mp3")  # 파일 없음 → 소리 없이
    a._tick()
    assert calls and a.count_label.text() == "● 5명" and not a._warning.isVisible()
    feed[0] = erase(area, rows, 2, MARCH)
    a._tick()
    assert not a._warning.isVisible()
    a._tick()
    assert a._warning.isVisible() and a._warning._text == "2번 · 행진곡 빠짐" and a._notifier is None
    feed[0] = screen()[600:783, 600:895].copy()  # 목록 안 보임
    a._now = lambda: 1e9
    a._tick()
    assert a.count_label.text() == "● 안 보임" and a.watch.rows == 0


def test_preview_and_paused(window, monkeypatch, tmp_path):
    w, app, a, feed, calls = alert(window, monkeypatch)
    monkeypatch.setattr(a, '_sound_path', lambda: tmp_path / "파티 버프 알림.mp3")
    a._preview()
    assert a._warning._text == "2번 · 행진곡 빠짐" and a._notifier is None
    save_region()
    w._paused = True
    a._tick()
    assert calls == []


# ---- 보스 체력바가 보일 때만(사용자 12-17) ----

def boss_alert(window, monkeypatch, tmp_path, boss):
    save_region()
    area, rows = party_area()
    w, app, a, feed, calls = alert(window, monkeypatch, frames=[area])
    monkeypatch.setattr(a, '_sound_path', lambda: tmp_path / "파티 버프 알림.mp3")
    a._boss_fn = lambda: boss[0]
    a._boss_open = False  # 준비 중 첫 틱(보스 영역 없음 = 늘 봄)은 지움
    a.watch.reset()
    calls.clear()
    return a, feed, calls, area, rows


def test_no_boss_bar_no_matching_no_alert(window, monkeypatch, tmp_path):
    boss = [(True, False)]
    a, feed, calls, area, rows = boss_alert(window, monkeypatch, tmp_path, boss)
    a._tick()
    feed[0] = erase(area, rows, 2, MARCH)
    a._tick()
    a._tick()
    assert calls == [] and not a._warning.isVisible() and a.count_label.text() == "● 보스 체력바 기다림"
    assert a.wants_boss_presence()


def test_boss_bar_visible_drop_alerts(window, monkeypatch, tmp_path):
    boss = [(True, True)]
    a, feed, calls, area, rows = boss_alert(window, monkeypatch, tmp_path, boss)
    a._tick()
    feed[0] = erase(area, rows, 2, MARCH)
    a._tick()
    a._tick()
    assert a._warning.isVisible() and a._warning._text == "2번 · 행진곡 빠짐"


def test_boss_bar_gone_keeps_memory_and_alerts_when_back(window, monkeypatch, tmp_path):
    """보스바가 잠깐 안 보인 사이(페이즈 전환) 빠진 칸은 다시 보일 때 바로 알림(기획 12-17 고침)."""
    boss = [(True, True)]
    a, feed, calls, area, rows = boss_alert(window, monkeypatch, tmp_path, boss)
    a._tick()
    assert a.watch.rows == 5
    boss[0] = (True, False)
    feed[0] = erase(area, rows, 2, MARCH)  # 보스바 없는 동안 빠짐
    n = len(calls)
    for _ in range(4):
        a._tick()
    assert len(calls) == n and not a._warning.isVisible() and a.watch.rows == 5  # 읽지 않고 기억 그대로
    boss[0] = (True, True)
    a._tick()
    assert not a._warning.isVisible()
    a._tick()  # 평소처럼 연속 2회 확정
    assert a._warning.isVisible() and a._warning._text == "2번 · 행진곡 빠짐"


def test_row_count_change_still_resets_after_boss_pause(window, monkeypatch, tmp_path):
    boss = [(True, True)]
    a, feed, calls, area, rows = boss_alert(window, monkeypatch, tmp_path, boss)
    a._tick()
    boss[0] = (True, False)
    a._tick()
    four = area.copy()
    four[rows.ys[4] - 2:, :] = four[rows.ys[4] - 2:, 250:251]  # 5번 줄 지움(나감) → 4줄
    four = erase(four, rows, 2, MARCH)
    feed[0] = four
    boss[0] = (True, True)
    for _ in range(4):
        a._tick()
    assert a.watch.rows == 4 and not a._warning.isVisible()  # 줄 수 바뀜 → 처음부터(무알림)


def test_no_boss_region_always_reads(window, monkeypatch, tmp_path):
    boss = [(False, None)]
    a, feed, calls, area, rows = boss_alert(window, monkeypatch, tmp_path, boss)
    a._tick()
    assert calls and a.count_label.text() == "● 5명"


def test_game_inactive_keeps_last_boss_state(window, monkeypatch, tmp_path):
    boss = [(True, True)]
    a, feed, calls, area, rows = boss_alert(window, monkeypatch, tmp_path, boss)
    a._tick()
    boss[0] = (True, None)  # 판정 불가 — 직전(보임) 그대로 읽음
    feed[0] = erase(area, rows, 2, MARCH)
    a._tick()
    a._tick()
    assert a._warning._text == "2번 · 행진곡 빠짐"
    boss[0] = (True, False)
    a._tick()
    boss[0] = (True, None)  # 직전(안 보임) 그대로 — 안 읽음
    n = len(calls)
    a._tick()
    assert len(calls) == n


def test_presence_consumer_asks_when_party_alert_on(window, monkeypatch):
    save_region()
    w, app, a, feed, calls = alert(window, monkeypatch)
    assert w.boss_tab._presence_wanted()
    set_creator(monkeypatch, False)
    a.login_refresh()
    assert not a.wants_boss_presence()


# ---- 파티 목록에 보이는 버프만(사용자 12-17 — 음악 버프 셋·상태지원) ----

def test_box_only_for_party_visible_buffs(window, monkeypatch):
    w, app, a, feed, calls = alert(window, monkeypatch)
    select(w, SHARP)
    assert a.item_box.isVisibleTo(w.buff_tab)
    other = next(b for b in w.buff_tab._rows() if b not in (OVERTURE, VIVACE, MARCH, SHARP, "premium_battle"))
    select(w, other)
    assert not a.item_box.isVisibleTo(w.buff_tab) and a._current is None
    select(w, MARCH)
    assert a.item_box.isVisibleTo(w.buff_tab) and a.on_check.isChecked()


def test_saved_other_buff_is_ignored(window, monkeypatch):
    w, app, a, feed, calls = alert(window, monkeypatch)
    other = next(b for b in w.buff_tab._rows() if b not in (OVERTURE, VIVACE, MARCH, SHARP, "premium_battle"))
    raw = config._read_local_config()
    raw["partyBuffAlert"] = {"items": {other: {"on": True, "sound": True}, SHARP: {"on": True, "sound": True}}}
    config._write_local_config(raw)
    a.refresh_items()
    buffs = set().union(*(s.buffs for s in a.watch.slots))
    assert other not in buffs and other not in a._icons and SHARP in buffs
    assert not load_item(raw["partyBuffAlert"], other).on


# ---- '이 버프 추적' 꺼짐이면 상자 흐림·감시 제외(QA 반려 12-17) ----

def watched(a):
    return set().union(*(s.buffs for s in a.watch.slots)) if a.watch.slots else set()


def test_untracked_buff_box_disabled_and_not_watched(window, monkeypatch):
    w, app, a, feed, calls = alert(window, monkeypatch)
    tab = w.buff_tab
    select(w, MARCH)
    assert a.item_box.isEnabled() and MARCH in watched(a)
    tab.display_check.setChecked(False)  # '이 버프 추적' 끔
    assert tab._settings[MARCH].hidden
    assert not a.item_box.isEnabled() and a.item_box.isVisibleTo(tab) and a.on_check.isChecked()  # 값 보존·표시
    assert MARCH not in watched(a) and MARCH not in a._icons
    select(w, OVERTURE)
    assert a.item_box.isEnabled()
    select(w, MARCH)
    assert not a.item_box.isEnabled()
    tab.display_check.setChecked(True)
    assert a.item_box.isEnabled() and MARCH in watched(a) and a.on_check.isChecked()


def test_pair_slot_uses_only_tracked_one(window, monkeypatch):
    w, app, a, feed, calls = alert(window, monkeypatch)
    tab = w.buff_tab
    assert {OVERTURE, VIVACE} <= watched(a)
    select(w, OVERTURE)
    tab.display_check.setChecked(False)
    assert OVERTURE not in watched(a) and VIVACE in watched(a)
    assert [s.buffs for s in a.watch.slots if VIVACE in s.buffs] == [frozenset({VIVACE})]
