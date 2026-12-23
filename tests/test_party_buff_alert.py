"""버프 트래커 안 '파티원 빠짐 알림' — 제작자 전용(docs/party-buff-check-spec.md 12-17)."""

from pathlib import Path

import cv2
import numpy as np
import pytest
from test_navigation import window

from mabinogi_addon import catalog, config, feature_access, image_io
from mabinogi_addon.detect import party_buffs as pb
from mabinogi_addon.tracker.party_buffs import (
    BLINK_MISS_SEC, READ_SEC, STEADY_MISS_SEC,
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


STEADY_N = round(STEADY_MISS_SEC / READ_SEC)  # 꾸준히 보이던 칸: 이만큼 판독(0.25초 간격) 계속 없으면 빠짐


def miss(w, rows, n):
    """같은 판독 n번 — 마지막 판독의 빠짐(그 전엔 없어야 함)."""
    for _ in range(n - 1):
        assert w.observe(rows) == []
    return w.observe(rows)


def test_had_then_missing_alerts_once_after_steady_time():
    w = watch()
    assert w.observe([FULL, FULL]) == []
    drops = miss(w, [FULL, frozenset({OVERTURE})], STEADY_N)  # 1.5초 — 그 전엔 아직
    assert [(d.row, d.slot.label) for d in drops] == [(2, "행진곡")] and warning_text(drops) == "2번 · 행진곡 빠짐"
    assert w.observe([FULL, frozenset({OVERTURE})]) == []  # 계속 없음 — 다시 안 알림


def test_single_miss_is_ignored():
    w = watch()
    w.observe([FULL])
    w.observe([frozenset({OVERTURE})])
    assert w.observe([FULL]) == [] and w.observe([frozenset({OVERTURE})]) == []


def test_never_had_is_not_alerted():
    w = watch()
    for _ in range(20):
        assert w.observe([FULL, frozenset({OVERTURE})]) == []


def test_overture_vivace_swap_is_not_a_drop():
    w = watch()
    w.observe([FULL])
    for _ in range(10):
        assert w.observe([frozenset({VIVACE, MARCH})]) == []
    drops = miss(w, [frozenset({MARCH})], STEADY_N)
    assert warning_text(drops) == f"1번 · {PAIR_LABEL} 빠짐"


def test_whole_list_gone_resets_without_alert():
    w = watch()
    w.observe([FULL, FULL])
    assert w.observe(None) == [] and w.observe([]) == [] and w.rows == 0
    # 다시 보였을 때 없는 사람은 '처음부터 없음'
    for _ in range(20):
        assert w.observe([FULL, frozenset({OVERTURE})]) == []


def test_reacquire_then_drop_again_alerts_again():
    w = watch()
    w.observe([FULL])
    assert miss(w, [frozenset({OVERTURE})], STEADY_N)
    w.observe([FULL])
    assert warning_text(miss(w, [frozenset({OVERTURE})], STEADY_N)) == "1번 · 행진곡 빠짐"  # 빠짐 뒤 다시 받음 = 새로 꾸준히


def test_many_rows_same_moment_one_text():
    w = watch()
    w.observe([FULL] * 4)
    lost = [FULL, frozenset({MARCH}), FULL, frozenset({MARCH})]
    assert warning_text(miss(w, lost, STEADY_N)) == f"2번·4번 · {PAIR_LABEL} 빠짐"
    w2 = watch()
    w2.observe([FULL] * 4)
    mixed = [FULL, frozenset({OVERTURE}), FULL, frozenset({MARCH})]
    assert warning_text(miss(w2, mixed, STEADY_N)) == f"2번 · 행진곡 빠짐 / 4번 · {PAIR_LABEL} 빠짐"


def test_row_count_change_restarts_without_alert_and_sound_flag():
    w = watch()
    w.observe([FULL, FULL, FULL])
    for _ in range(20):  # 한 사람 나감 → 처음부터
        assert w.observe([FULL, frozenset()]) == []
    quiet = PartyWatch([WatchItem(MARCH, "행진곡", on=True, sound=False)])
    quiet.observe([FULL])
    drops = miss(quiet, [frozenset()], STEADY_N)
    assert drops and not wants_sound(drops)


# 사용자 12-18 '연장할 때 깜빡거리는 걸로 빠졌다고 인식': 만료 임박 아이콘 깜빡임(실측 비바체 2.4초 주기)

def blink(w, period, seconds, *, other=None, t0=0.0):
    """2번 줄 행진곡이 period초 주기(켜짐/꺼짐 반반)로 깜빡이는 판독을 seconds초 동안(0.25초 간격) — 빠짐 목록."""
    drops = []
    steps = int(seconds / READ_SEC)
    for i in range(steps):
        t = t0 + i * READ_SEC
        on = (t % period) < period / 2
        row2 = FULL if on else frozenset({OVERTURE})
        row1 = FULL if other is None else other(t)
        drops += w.observe([row1, row2], t)
    return drops


@pytest.mark.parametrize("period", [1.0, 1.6, 2.4])
def test_blinking_icon_is_not_a_drop(period):
    w = watch()
    w.observe([FULL, FULL], -1.0)
    assert blink(w, period, 10.0) == []


@pytest.mark.parametrize("period", [1.0, 1.6, 2.4])
def test_blinking_then_gone_alerts_once_about_3s_later(period):
    w = watch()
    w.observe([FULL, FULL], -1.0)
    assert blink(w, period, 10.0) == []
    last_on = max(i * READ_SEC for i in range(40) if (i * READ_SEC % period) < period / 2)
    drops, when = [], []
    for i in range(41, 80):
        t = i * READ_SEC
        got = w.observe([FULL, frozenset({OVERTURE})], t)
        if got:
            drops += got
            when.append(t)
    assert [(d.row, d.slot.label) for d in drops] == [(2, "행진곡")]
    assert abs(when[0] - last_on - BLINK_MISS_SEC) <= READ_SEC


def test_steady_then_gone_alerts_at_steady_time():
    w = watch()
    for i in range(20):
        w.observe([FULL, FULL], i * READ_SEC)
    seen = 19 * READ_SEC
    hits = [t for t in (seen + k * READ_SEC for k in range(1, 20)) if w.observe([FULL, frozenset({OVERTURE})], t)]
    assert hits == [seen + STEADY_MISS_SEC]


def test_other_row_blinking_does_not_slow_this_row():
    """1번 줄 행진곡이 깜빡여도 2번 줄(꾸준히 있다 사라짐) 판정은 1.5초 그대로."""
    w = watch()
    w.observe([FULL, FULL], -1.0)
    flick = lambda t: FULL if (t % 2.4) < 1.2 else frozenset({OVERTURE})  # noqa: E731
    for i in range(20):
        t = i * READ_SEC
        assert w.observe([flick(t), FULL], t) == []
    seen = 19 * READ_SEC
    hits = []
    for k in range(1, 9):
        t = seen + k * READ_SEC
        hits += [(t, d.row) for d in w.observe([flick(t), frozenset({OVERTURE})], t)]
    assert hits == [(seen + STEADY_MISS_SEC, 2)]


# ---- 화면(버프 탭, 제작자 전용) ----

def set_creator(monkeypatch, on=True):
    user = ({'id': feature_access.CREATOR_DISCORD_ID, 'tier': 'creator', 'name': 'c'} if on
            else {'id': '1', 'tier': 'user', 'name': 'u'})
    monkeypatch.setattr(config, 'load_discord_user', lambda: user)


FOUND = (0, 192, 295, 183)  # image.png에서 찾은 파티 목록 자리


def alert(window, monkeypatch, *, creator=True, frames=None, found=False):
    """found: 파티 목록을 이미 찾은 상태로(게임 화면 찾기는 테스트마다 _screen_fn으로)."""
    w, app = window
    set_creator(monkeypatch, creator)
    a = w.buff_tab.party_alert
    calls = []
    feed = frames if frames is not None else [party_area()[0]]

    def grab():
        calls.append(1)
        return feed[0]
    a._grab_fn = grab
    a._screen_fn = lambda fx, fy: (None, 0, 0)  # 기본: 게임 화면 없음
    clock = [1000.0]
    a._now = lambda: clock[0]
    a._test_clock = clock
    w.buff_tab.set_lock_state(True)  # 탭 위치 잠금 = 경고 고정(풀려 있으면 견본만 보임)
    a.login_refresh()
    if found:
        a._region, a._found_rows = FOUND, 5
    return w, app, a, feed, calls


def step(a, n=1):
    """판독 간격(0.25초)씩 시계를 넘기며 틱 n번."""
    for _ in range(n):
        a._test_clock[0] += READ_SEC
        a._tick()


def shown(a):
    """보이는 빠짐 표시 {줄: 알약 글자}(1-3 제자리 표시)."""
    if not a._marks.isVisible():
        return {}
    return {row: text for row, (_, _, text) in zip(a.watch.marks(), a._marks.marks)}


def select(w, bid):
    tab = w.buff_tab
    tab.buff_list.setCurrentRow(tab._rows().index(bid))


def test_non_creator_buff_tab_unchanged(window, monkeypatch):
    w, app, a, feed, calls = alert(window, monkeypatch, creator=False, found=True)
    select(w, MARCH)
    a._tick()
    assert not a.item_box.isVisibleTo(w.buff_tab) and not a.status_label.isVisibleTo(w.buff_tab)
    assert calls == [] and shown(a) == {}


def test_creator_boxes_defaults_and_save(window, monkeypatch):
    w, app, a, feed, calls = alert(window, monkeypatch)
    select(w, MARCH)
    assert a.item_box.isVisibleTo(w.buff_tab) and a.status_label.isVisibleTo(w.buff_tab)
    assert a.status_label.text() == "○ 파티 목록 안 보임"
    # 사용자 12-18: 공용 줄·영역 버튼·항목별 잠금/미리보기 없음 — 상태는 '영역 지정' 상태 줄 아래 한 줄
    for attr in ("display_box", "auto_btn", "pick_btn", "view_btn", "warn_lock", "preview_btn", "count_label"):
        assert not hasattr(a, attr)
    assert w.buff_tab.region_section.isAncestorOf(a.status_label)
    assert "partyBuffAlert" not in config._read_local_config() or "region" not in config._read_local_config()["partyBuffAlert"]
    assert a.on_check.isChecked() and a.sound.isChecked() and a.sound.isEnabled()
    select(w, SHARP)
    assert not a.on_check.isChecked() and not a.sound.isEnabled()
    a.on_check.setChecked(True)
    assert config._read_local_config()["partyBuffAlert"]["items"][SHARP] == {"on": True, "sound": True}
    assert w.buff_tab._display_name(SHARP) in [s.label for s in a.watch.slots]
    a._tick()
    assert calls == []  # 목록을 못 찾았으면 판독 안 함


def test_live_drop_marks_row_in_place(window, monkeypatch, tmp_path):
    area, rows = party_area()
    w, app, a, feed, calls = alert(window, monkeypatch, frames=[area], found=True)
    monkeypatch.setattr(a, '_sound_path', lambda: tmp_path / "파티 버프 알림.mp3")  # 파일 없음 → 소리 없이
    a._tick()
    assert calls and a.status_label.text().startswith("● 파티 목록 5명 보는 중") and shown(a) == {}
    feed[0] = erase(area, rows, 2, MARCH)
    step(a, STEADY_N - 1)
    assert shown(a) == {}
    step(a)
    assert shown(a) == {2: "행진곡 빠짐!"} and a._notifier is None
    step(a, 20)
    assert shown(a) == {2: "행진곡 빠짐!"}  # 다시 받을 때까지 그대로(가운데 3초 경고 없음 — 1-3)
    feed[0] = screen()[600:783, 600:895].copy()  # 목록 안 보임
    a._now = lambda: 1e9
    a._tick()
    assert a.status_label.text() == "○ 파티 목록 안 보임" and a.watch.rows == 0 and shown(a) == {}


def test_paused_does_not_read(window, monkeypatch):
    w, app, a, feed, calls = alert(window, monkeypatch, found=True)
    w._paused = True
    a._tick()
    assert calls == []


def test_no_center_warning_or_lock_sample(window, monkeypatch):
    """1-3(12-19): 가운데 경고·위치 잠금 견본이 없어짐 — 탭 잠금을 풀어도 아무것도 안 뜨고, 예전 저장 자리는 지움."""
    raw = config._read_local_config()
    raw["partyBuffAlert"] = {"warnPos": {"x": 10, "y": 20}}
    config._write_local_config(raw)
    w, app, a, feed, calls = alert(window, monkeypatch)
    assert not hasattr(a, "_warning")
    w.buff_tab.set_lock_state(False)
    assert shown(a) == {}
    from mabinogi_addon.ui.party_buff_alert import PartyBuffAlert
    fresh = PartyBuffAlert(w.buff_tab)
    assert "warnPos" not in config._read_local_config().get("partyBuffAlert", {})
    fresh.shutdown()
    w.buff_tab.set_lock_state(True)


def test_mark_clears_when_buff_received_again_and_sound_once(window, monkeypatch, tmp_path):
    area, rows = party_area()
    w, app, a, feed, calls = alert(window, monkeypatch, frames=[area], found=True)
    played = []
    monkeypatch.setattr(a, '_play', lambda *, preview=False: played.append(preview))
    a._tick()
    feed[0] = erase(erase(area, rows, 2, MARCH), rows, 4, MARCH)
    step(a, STEADY_N + 8)
    assert shown(a) == {2: "행진곡 빠짐!", 4: "행진곡 빠짐!"} and played == [False]  # 두 줄 같은 순간 → 소리 한 번
    feed[0] = erase(area, rows, 4, MARCH)  # 2번 다시 받음
    step(a)
    assert shown(a) == {4: "행진곡 빠짐!"} and played == [False]
    w._paused = True
    a._tick()
    assert shown(a) == {}  # 일시정지 중엔 숨김
    w._paused = False


def test_mark_box_and_pill_positions():
    """한 열(체크): 테두리 = 판독 띠 앞쪽 6칸, 알약은 바로 옆 / 두 열: 알약은 오른쪽 열 바깥."""
    area, rows = party_area()
    assert rows.split_xs is None
    box = pb.mark_box(rows, 2)
    assert box[1] == rows.ys[1] + pb.STRIP_TOP and box[2:] == (pb.MARK_ICONS * pb.MARK_PITCH + 2, pb.STRIP_HEIGHT)
    assert pb.mark_pill_x(rows, box) == box[0] + box[2] + pb.MARK_GAP
    split = pb.PartyRows(x=0, ys=(10, 10, 40), split_xs=(100, 250, 100))
    left, right = pb.mark_box(split, 1), pb.mark_box(split, 2)
    assert left[0] == 100 + pb.SPLIT_STRIP_LEFT and right[0] == 250 + pb.SPLIT_STRIP_LEFT
    assert left[1] == 10 + pb.SPLIT_STRIP_TOP
    assert pb.mark_pill_x(split, left) == pb.mark_pill_x(split, right) == 250 + pb.SPLIT_STRIP_LEFT + pb.SPLIT_STRIP_WIDTH + pb.MARK_GAP


def test_sound_on_plays_once(window, monkeypatch, tmp_path):
    w, app, a, feed, calls = alert(window, monkeypatch)
    played = []
    monkeypatch.setattr(a, '_play', lambda *, preview=False: played.append(preview))
    select(w, MARCH)
    assert played == []  # 고를 때는 안 울림
    a.sound.setChecked(False)
    assert played == []
    a.sound.setChecked(True)
    assert played == [True]


# ---- 보스 체력바가 보일 때만(사용자 12-17) ----

def boss_alert(window, monkeypatch, tmp_path, boss):
    area, rows = party_area()
    w, app, a, feed, calls = alert(window, monkeypatch, frames=[area], found=True)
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
    assert calls == [] and shown(a) == {} and a.status_label.text() == "○ 보스 체력바 기다림"
    assert a.wants_boss_presence()


def test_boss_bar_visible_drop_alerts(window, monkeypatch, tmp_path):
    boss = [(True, True)]
    a, feed, calls, area, rows = boss_alert(window, monkeypatch, tmp_path, boss)
    step(a)
    feed[0] = erase(area, rows, 2, MARCH)
    step(a, STEADY_N)
    assert shown(a) == {2: "행진곡 빠짐!"}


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
        a._test_clock[0] += 5.0  # 보스바 없는 20초(그동안 안 읽음 — 없는 시간으로 안 셈)
        a._tick()
    assert len(calls) == n and shown(a) == {} and a.watch.rows == 5  # 읽지 않고 기억 그대로
    boss[0] = (True, True)
    step(a)
    assert shown(a) == {}
    step(a, STEADY_N - 1)  # 평소처럼 1.5초 확정(안 읽은 동안의 시간은 세지 않음)
    assert shown(a) == {2: "행진곡 빠짐!"}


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
    assert a.watch.rows == 4 and shown(a) == {}  # 줄 수 바뀜 → 처음부터(무알림)


def test_no_boss_region_always_reads(window, monkeypatch, tmp_path):
    boss = [(False, None)]
    a, feed, calls, area, rows = boss_alert(window, monkeypatch, tmp_path, boss)
    a._tick()
    assert calls and a.status_label.text().startswith("● 파티 목록 5명 보는 중")


def test_game_inactive_keeps_last_boss_state(window, monkeypatch, tmp_path):
    boss = [(True, True)]
    a, feed, calls, area, rows = boss_alert(window, monkeypatch, tmp_path, boss)
    a._tick()
    boss[0] = (True, None)  # 판정 불가 — 직전(보임) 그대로 읽음
    feed[0] = erase(area, rows, 2, MARCH)
    step(a, STEADY_N)
    assert shown(a) == {2: "행진곡 빠짐!"}
    boss[0] = (True, False)
    step(a)  # 시계가 흘러야 '안 보임'(같은 순간이면 방금 본 것 — 공용 게이트 DebuffOverlayGate)
    boss[0] = (True, None)  # 직전(안 보임) 그대로 — 안 읽음
    n = len(calls)
    a._tick()
    assert len(calls) == n


def test_presence_consumer_asks_when_party_alert_on(window, monkeypatch):
    w, app, a, feed, calls = alert(window, monkeypatch, found=True)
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


# ---- 늘 스스로 찾기(사용자 12-18 — 영역 지정 없음, 게임 화면 왼쪽 위) ----

BIG = {"스크린샷 2026-12-17 224200.png": 2,  # 2560×1440, 펫 줄('P …')이 끼어 줄 간격 44 — 두 줄 다 행진곡
       "스크린샷 2026-12-17 231000.png": 1}  # 줄 간격 22 — 행진곡은 1번 줄에만


def screen_alert(window, monkeypatch, shot, now):
    """게임 화면(왼쪽 위 부분)과 파티 목록 캡처를 같은 스크린샷으로 흉내."""
    w, app, a, feed, calls = alert(window, monkeypatch)
    frame = [shot]
    scans = []

    def screen(fx, fy):
        scans.append(1)
        h, wd = frame[0].shape[:2]
        return frame[0][:int(h * fy), :int(wd * fx)].copy(), 0, 0

    def grab():
        calls.append(1)
        x, y, wd, h = a._region
        return frame[0][y:y + h, x:x + wd].copy()
    a._screen_fn, a._grab_fn = screen, grab
    a._now = lambda: now[0]
    a._last_scan = float("-inf")
    return w, app, a, frame, scans, calls


@pytest.mark.parametrize("name", list(BIG))
def test_finds_party_list_itself_and_alerts(window, monkeypatch, name):
    shot = image_io.imread(DATA / name)
    now = [100.0]
    w, app, a, frame, scans, calls = screen_alert(window, monkeypatch, shot, now)
    a._tick()
    assert scans == [1] and a._region is not None and a._region[:2] == (0, 161)
    assert a.watch.rows == 2 and a.status_label.text().startswith("● 파티 목록 2명 보는 중")
    assert "partyBuffAlert" not in config._read_local_config() or "region" not in config._read_local_config()["partyBuffAlert"]
    row = BIG[name]
    x, y, wd, h = a._region
    _, rows = pb.find_party_list(shot[:720, :853])
    missing = shot.copy()
    missing[y:y + h, x:x + wd] = erase(shot[y:y + h, x:x + wd], rows, row, MARCH)
    frame[0] = missing
    for k in range(1, STEADY_N + 1):
        now[0] = 100.0 + k * READ_SEC
        a._tick()
    assert shown(a) == {row: "행진곡 빠짐!"}


def test_not_found_retries_every_two_seconds_and_no_read(window, monkeypatch):
    now = [100.0]
    w, app, a, frame, scans, calls = screen_alert(window, monkeypatch, np.zeros((1440, 2560, 3), np.uint8), now)
    a._tick()
    now[0] = 101.0
    a._tick()
    assert scans == [1] and a._region is None and calls == [] and a.status_label.text() == "○ 파티 목록 안 보임"
    now[0] = 102.1
    a._tick()
    assert scans == [1, 1]


def test_list_gone_or_rows_changed_finds_again(window, monkeypatch):
    shot = image_io.imread(DATA / "스크린샷 2026-12-17 231000.png")
    now = [100.0]
    w, app, a, frame, scans, calls = screen_alert(window, monkeypatch, shot, now)
    a._tick()
    first = a._region
    # 창이 옮겨진 것처럼 목록이 아래로 300px(먼저 찾은 자리를 벗어남)
    moved = np.zeros_like(shot)
    moved[300:] = shot[:-300]
    frame[0] = moved
    now[0] = 103.0
    a._tick()
    assert a._region == (first[0], first[1] + 300, first[2], first[3])
    # 목록을 닫음 → 다시 찾아도 없으면 자리 그대로
    frame[0] = np.zeros_like(shot)
    now[0] = 106.0
    a._tick()
    assert a._region == (first[0], first[1] + 300, first[2], first[3]) and a.watch.rows == 0


def test_no_scan_without_on_items_or_for_non_creator(window, monkeypatch):
    shot = image_io.imread(DATA / "스크린샷 2026-12-17 231000.png")
    now = [100.0]
    set_creator(monkeypatch, False)
    w, app, a, frame, scans, calls = screen_alert(window, monkeypatch, shot, now)
    set_creator(monkeypatch, False)
    a.login_refresh()
    assert scans == [] and not a.status_label.isVisibleTo(w.buff_tab)
    set_creator(monkeypatch, True)
    a.login_refresh()
    assert scans == [1]
    raw = config._read_local_config()
    raw["partyBuffAlert"] = {"items": {b: {"on": False, "sound": True} for b in (OVERTURE, VIVACE, MARCH, SHARP)}}
    config._write_local_config(raw)
    a.refresh_items()
    scans.clear()
    a._last_scan = float("-inf")
    a._region = None
    a._tick()
    assert scans == [] and not a.status_label.isVisibleTo(w.buff_tab)


def test_find_speed():
    import time
    cv2.setNumThreads(1)
    part = image_io.imread(DATA / "스크린샷 2026-12-17 224200.png")[:720, :853]
    times = []
    for _ in range(5):
        t0 = time.perf_counter()
        assert pb.find_party_list(part) is not None
        times.append(time.perf_counter() - t0)
    assert min(times) < 0.05


# ---- 두 열 배치(필드를 나눠 사냥하는 던전 — 사용자 12-19, 체크 표시·번호 없음) ----

SPLIT8 = "mabinogi_2026_01_16_220220.png"  # 8명: 왼쪽 열 x 100, 오른쪽 열 x 275, 줄 y 231·283·335·387 — 버프는 오른쪽 넷째 줄만
SPLIT3 = "mabinogi_2026_07_24_230523.png"  # 3명: 왼쪽 1줄, 오른쪽 2줄(둘 다 상태지원 등 버프)


def split_area(name):
    shot = image_io.imread(DATA / name)[:720, :853]
    (x, y, w, h), rows = pb.find_party_list(shot)
    return shot[y:y + h, x:x + w].copy(), rows, (x, y)


@pytest.mark.parametrize("name,expected", [
    (SPLIT8, [(100, y) for y in (231, 283, 335, 387)] + [(275, y) for y in (231, 283, 335, 387)]),
    (SPLIT3, [(100, 231), (275, 231), (275, 283)]),
])
def test_split_layout_finds_rows_in_both_columns(name, expected):
    area, rows, (x0, y0) = split_area(name)
    assert [(x + x0, y + y0) for x, y in zip(rows.split_xs, rows.ys)] == expected
    assert pb.find_rows(area) == rows == pb.find_rows(area, near_x=rows.x)


def test_split_layout_reads_buffs_only_where_shown():
    area, rows, _ = split_area(SPLIT8)
    found = pb.read_buffs(area, rows, icons(OVERTURE, VIVACE, MARCH, SHARP))
    assert found == [frozenset()] * 7 + [frozenset({VIVACE, MARCH, SHARP})]  # 내가 속한 쪽 줄만 버프가 보임
    area, rows, _ = split_area(SPLIT3)
    assert pb.read_buffs(area, rows, icons(OVERTURE, VIVACE, MARCH, SHARP)) == [frozenset(), frozenset({SHARP}),
                                                                                frozenset({SHARP})]


def test_check_layout_unchanged_and_not_split():
    for name in ("image.png", "스크린샷 2026-12-17 224200.png", "스크린샷 2026-12-17 231000.png"):
        shot = image_io.imread(DATA / name)
        assert pb.find_split_rows(shot[:720, :853]) is None
        _, rows = pb.find_party_list(shot[:720, :853])
        assert rows.split_xs is None


def erase_split(area, rows, row, bid):
    out = area.copy()
    x, y = rows.split_xs[row - 1] + pb.SPLIT_STRIP_LEFT, rows.ys[row - 1] + pb.SPLIT_STRIP_TOP
    band = out[y:y + pb.STRIP_HEIGHT, x:x + pb.SPLIT_STRIP_WIDTH]
    _, _, _, (ix, iy) = cv2.minMaxLoc(cv2.matchTemplate(band, icons(bid)[bid], cv2.TM_CCOEFF_NORMED))
    band[iy:iy + 16, ix:ix + 16] = band[iy:iy + 16, 140:156].copy()  # 띠 오른쪽 빈 바탕
    return out


def test_split_layout_drop_alerts_only_for_shown_column():
    """반대쪽 열은 버프가 한 번도 안 보이니 '없음'이 이어져도 알림 0, 보이던 줄에서 빠지면 알림(사용자 12-19 '넣기')."""
    area, rows, _ = split_area(SPLIT8)
    ic = icons(OVERTURE, VIVACE, MARCH)
    w = watch()
    for _ in range(STEADY_N * 3):
        assert w.observe(pb.read_buffs(area, rows, ic)) == []
    gone = erase_split(area, rows, 8, MARCH)
    assert pb.read_buffs(gone, rows, ic)[7] == frozenset({VIVACE})
    drops = miss(w, pb.read_buffs(gone, rows, ic), STEADY_N)
    assert [(d.row, d.slot.label) for d in drops] == [(8, "행진곡")]


# ---- 두 열: 만났다 떨어지면 아이콘 줄이 통째로 안 보임(사용자 12-23 '양쪽이 버프가 보일 때 오알림이 계속 뜸') ----
SPLIT2 = ("스크린샷 2026-12-23 211531.png", "스크린샷 2026-12-23 211900.png")  # 2명: 왼쪽 안 보임, 오른쪽 아이콘 6개
MISS_N = round(BLINK_MISS_SEC / READ_SEC) + 2


def slot_box(rows, row, k):
    """row 줄 k번째(0부터) 아이콘 자리."""
    x, y = rows.split_xs[row - 1] + pb.SPLIT_STRIP_LEFT + 2, rows.ys[row - 1] + pb.SPLIT_STRIP_TOP + 2
    return np.s_[y:y + 16, x + k * pb.MARK_PITCH:x + k * pb.MARK_PITCH + 16]


def met(area, rows):
    """둘 다 보임 — 오른쪽 줄 아이콘 띠를 왼쪽 줄에 그대로 옮긴 장면."""
    out = area.copy()
    for k in range(6):
        out[slot_box(rows, 1, k)] = area[slot_box(rows, 2, k)]
    return out


def keep_only(area, rows, row, *ks):
    out = area.copy()
    for k in range(6):
        if k not in ks:
            out[slot_box(rows, row, k)] = area[slot_box(rows, row, 7)]   # 아이콘이 없는 바탕
    return out


def split_read(w, image, rows, n=1):
    drops = []
    ic = icons(OVERTURE, VIVACE, MARCH)
    found, seen = pb.read_buffs(image, rows, ic), pb.rows_with_icons(image, rows)
    for _ in range(n):
        drops += w.observe(found, None, seen)
    return drops


@pytest.mark.parametrize("name,expected", [
    (SPLIT2[0], [False, True]), (SPLIT2[1], [False, True]), (SPLIT8, [False] * 7 + [True]), (SPLIT3, [False, True, True])])
def test_rows_with_icons_on_real_screens(name, expected):
    area, rows, _ = split_area(name)
    assert pb.rows_with_icons(area, rows) == expected
    if name == SPLIT2[0]:   # 켜지 않은 버프 하나만, 그것도 첫 칸이 아닌 자리에 남아도 '있음'
        for k in range(6):
            assert pb.rows_with_icons(keep_only(area, rows, 2, k), rows) == [False, True]
        assert pb.rows_with_icons(keep_only(area, rows, 2), rows) == [False, False]


def test_rows_with_icons_is_only_for_two_columns():
    area, rows = party_area()
    assert pb.rows_with_icons(area, rows) is None


@pytest.mark.parametrize("name", SPLIT2)
def test_meeting_and_parting_is_not_a_drop(name):
    apart, rows, _ = split_area(name)
    together, w = met(apart, rows), watch()
    assert pb.read_buffs(together, rows, icons(OVERTURE, VIVACE, MARCH)) == [frozenset({VIVACE, MARCH})] * 2
    for _ in range(3):
        assert split_read(w, together, rows, 20) == [] == split_read(w, apart, rows, 20) and w.marks() == {}
    split_read(w, together, rows, 8)   # 다시 만난 뒤 행진곡만 사라지면 진짜 빠짐 — 한 번
    gone = erase_split(together, rows, 1, MARCH)
    assert [(d.row, d.slot.label) for d in split_read(w, gone, rows, 20)] == [(1, "행진곡")]
    assert list(w.marks()) == [1]
    split_read(w, apart, rows, STEADY_N)   # 표시가 떠 있는데 줄이 통째로 비면 지움
    assert w.marks() == {}


def test_parting_while_an_icon_blinks_is_not_a_drop():
    """행진곡이 깜빡여 꺼진 순간(1초)에 멀어짐 — 줄이 비어 있는 동안에는 확정하지 않음."""
    apart, rows, _ = split_area(SPLIT2[0])
    together, w = met(apart, rows), watch()
    split_read(w, together, rows, 8)
    assert split_read(w, erase_split(together, rows, 1, MARCH), rows, 4) == []
    assert split_read(w, apart, rows, MISS_N) == [] and w.marks() == {}


def test_drop_alerts_when_only_unwatched_icons_remain():
    area, rows, _ = split_area(SPLIT2[0])
    w = watch()
    split_read(w, area, rows, 4)
    drops = split_read(w, keep_only(area, rows, 2, 3), rows, MISS_N)
    assert sorted((d.row, d.slot.label) for d in drops) == sorted([(2, PAIR_LABEL), (2, "행진곡")])


def test_drop_alerts_when_only_a_blinking_icon_remains():
    """남은 아이콘 하나가 2.4초 주기로 깜빡여도 꺼진 순간에 기억을 잃지 않음."""
    area, rows, _ = split_area(SPLIT2[0])
    w = watch(WatchItem(SHARP, "상태지원", on=False))
    split_read(w, area, rows, 4)
    on, off = keep_only(area, rows, 2, 5), keep_only(area, rows, 2)
    drops = []
    for i in range(40):
        drops += split_read(w, off if i % 10 < 5 else on, rows)
    assert sorted(d.slot.label for d in drops) == sorted([PAIR_LABEL, "행진곡"])


def test_meeting_and_parting_through_the_live_reader(window, monkeypatch):
    shot = image_io.imread(DATA / SPLIT2[0])
    now = [100.0]
    w, app, a, frame, scans, calls = screen_alert(window, monkeypatch, shot, now)
    plays = []
    monkeypatch.setattr(a, "_play", lambda **k: plays.append(k))
    (x, y, wd, h), rows = pb.find_party_list(shot[:720, :853])
    together = shot.copy()
    together[y:y + h, x:x + wd] = met(shot[y:y + h, x:x + wd], rows)
    for image in (together, shot) * 3:
        frame[0] = image
        for _ in range(16):
            now[0] += READ_SEC
            a._tick()
        assert a.watch.rows == 2 and shown(a) == {} and plays == []


def test_split_layout_live_scan(window, monkeypatch):
    shot = image_io.imread(DATA / SPLIT8)
    now = [100.0]
    w, app, a, frame, scans, calls = screen_alert(window, monkeypatch, shot, now)
    a._tick()
    assert a.watch.rows == 8 and a.status_label.text().startswith("● 파티 목록 8명 보는 중")


def test_split_find_speed():
    import time
    cv2.setNumThreads(1)
    area, rows, _ = split_area(SPLIT8)
    ic = icons(OVERTURE, VIVACE, MARCH)
    times = []
    for _ in range(60):
        t0 = time.perf_counter()
        found = pb.find_rows(area, near_x=rows.x)
        pb.read_buffs(area, found, ic)
        pb.rows_with_icons(area, found)
        times.append(time.perf_counter() - t0)
    print(f"split find+read min {min(times) * 1000:.2f}ms")
    assert min(times) < 0.005


def test_split_bands_inside_area_no_duplicate_peaks():
    """왼쪽 열 near_x면 그 왼쪽 띠(영역 밖)는 버림 — 음수 끝 슬라이스로 영역 전체를 보며 같은 자리를 두 번 잡던 버그(12-19 QA)."""
    area, rows, _ = split_area(SPLIT8)
    gray = pb._gray(np.ascontiguousarray(area[..., :3]))
    for template in pb.field_templates():
        peaks = pb._field_peaks(np.ascontiguousarray(area[..., :3]), gray, template, rows.x)
        spots = [(x, y) for x, y, _v in peaks]
        assert len(spots) == len(set(spots)) == 4


def test_bundled_party_sound_exists_and_plays_once_on_drop(window, monkeypatch):
    """사용자 12-20 '지금 추가한 소리를 버프 빠짐 알림음으로' — 기본 경로에 '파티 버프 알림.mp3'가 있고, 빠지는 순간 한 번 울린다."""
    from mabinogi_addon import config
    from mabinogi_addon.ui import party_buff_alert as pba
    from mabinogi_addon.ui.notifier import SOUND_DIR, sound_path
    monkeypatch.setattr(config, "load_voice_pack", lambda: "")
    assert sound_path(pba.SOUND_FILE) == SOUND_DIR / pba.SOUND_FILE and sound_path(pba.SOUND_FILE).stat().st_size > 10_000
    area, rows = party_area()
    w, app, a, feed, calls = alert(window, monkeypatch, frames=[area], found=True)
    plays = []
    monkeypatch.setattr(a, "_play", lambda **k: plays.append(k))
    a._tick()
    feed[0] = erase(area, rows, 2, MARCH)
    step(a, STEADY_N)
    step(a, 20)
    assert shown(a) == {2: "행진곡 빠짐!"} and plays == [{}]


def test_long_boss_absence_clears_memory_no_false_drop_next_fight(window, monkeypatch, tmp_path):
    """QA 반려 12-21(사용자 '시작할 때 버프 빠짐 알림음이 한 번'): 지난 보스전의 '있었음'이 보스바 없는 긴 시간 뒤
    다음 보스전 시작에 빠짐·소리가 되던 것 — 보스바가 45초 넘게 계속 안 보이면 기억 비움(쿨다운 추적과 같은 기준)."""
    boss = [(True, True)]
    a, feed, calls, area, rows = boss_alert(window, monkeypatch, tmp_path, boss)
    played = []
    monkeypatch.setattr(a, '_play', lambda *a_, **k: played.append(1))
    step(a, 8)  # 1번째 보스전: 다 받은 상태
    assert a.watch.rows == 5
    boss[0] = (True, False)
    for _ in range(24):  # 보스바 없는 120초(그동안 버프 끝남)
        a._test_clock[0] += 5.0
        a._tick()
    feed[0] = erase(area, rows, 2, MARCH)  # 다음 보스전: 2번 줄 행진곡 없이 시작
    boss[0] = (True, True)
    step(a, STEADY_N * 3)
    assert shown(a) == {} and played == []


def test_dead_boss_clears_memory_after_five_seconds(window, monkeypatch, tmp_path):
    boss = [(True, True)]
    a, feed, calls, area, rows = boss_alert(window, monkeypatch, tmp_path, boss)
    hp = [2]  # 죽기 직전 확정 HP 2%
    a._boss_hp_fn = lambda: hp[0]
    step(a, 4)
    boss[0] = (True, False)
    step(a)  # 보스바 사라짐을 처음 본 때부터 셈
    a._test_clock[0] += 4.0
    a._tick()
    assert a.watch._had  # 4초: 아직 기억
    a._test_clock[0] += 1.5
    a._tick()
    assert not a.watch._had  # 죽은 보스 5초 뒤 비움


# ---- 빠짐 확정 진단(QA 12-21 — 실측 '빠진 게 아닌데 빠짐' 원인을 남기려고) ----

def test_drop_logs_one_line_and_saves_two_pngs(window, monkeypatch, tmp_path, caplog):
    import logging
    area, rows = party_area()
    w, app, a, feed, calls = alert(window, monkeypatch, frames=[area], found=True)
    monkeypatch.setattr(a, '_sound_path', lambda: tmp_path / "없음.mp3")
    a.drop_png_dir = tmp_path / "drop"
    a._tick()
    step(a, 8)
    feed[0] = erase(area, rows, 2, MARCH)
    with caplog.at_level(logging.INFO, logger="mabinogi_addon.party_drop"):
        step(a, STEADY_N + 4)
    lines = [r.getMessage() for r in caplog.records if "[파티 빠짐]" in r.getMessage()]
    assert len(lines) == 1  # 확정 한 번에 한 줄
    line = lines[0]
    assert line.startswith("[파티 빠짐] 2번 행진곡(march): 마지막으로 보인 뒤 1.50초")
    assert "(기준 0.80)" in line and "보스 영역 없음(늘 봄)" in line and "줄 5개" in line
    history = line.split("최고 점수 [")[1].split("]")[0].split()
    # 직전 14판독(3.5초): 있던 판독(기준 이상) 뒤 없는 6판독(1.5초)
    assert len(history) == 14 and [float(v) >= pb.ICON_THRESHOLD for v in history] == [True] * 8 + [False] * 6
    pngs = sorted(p.name for p in (tmp_path / "drop").glob("*.png"))
    assert len(pngs) == 2 and pngs[0].endswith("_2번_march_before.png") and pngs[1].endswith("_2번_march_drop.png")
    assert pngs[0][:-len("before.png")] == pngs[1][:-len("drop.png")]  # 같은 시각·줄·버프
    before = image_io.imread(tmp_path / "drop" / pngs[0])
    after = image_io.imread(tmp_path / "drop" / pngs[1])
    assert np.array_equal(before, area) and np.array_equal(after, feed[0])  # 원본 그대로(직전 있음·확정 순간)
    assert all(p in line for p in pngs)


def test_drop_pngs_keep_latest_ten(window, monkeypatch, tmp_path):
    area, rows = party_area()
    w, app, a, feed, calls = alert(window, monkeypatch, frames=[area], found=True)
    monkeypatch.setattr(a, '_sound_path', lambda: tmp_path / "없음.mp3")
    folder = a.drop_png_dir = tmp_path / "drop"
    folder.mkdir()
    for i in range(12):  # 예전 기록 12번(쌍)
        for suffix in ("before", "drop"):
            (folder / f"20000101_0000{i:02d}_000000_1번_march_{suffix}.png").write_bytes(b"x")
    a._tick()
    feed[0] = erase(area, rows, 2, MARCH)
    step(a, STEADY_N)
    names = sorted(p.name for p in folder.glob("*.png"))
    assert len(names) == 20  # 최근 10번만(번마다 2장)
    assert not any(n.startswith("20000101_000000_") or n.startswith("20000101_000002_") for n in names)
    assert names[-1].endswith("_2번_march_drop.png")


def test_non_creator_saves_no_drop_png(window, monkeypatch, tmp_path):
    area, rows = party_area()
    w, app, a, feed, calls = alert(window, monkeypatch, creator=False, frames=[area], found=True)
    a.drop_png_dir = tmp_path / "drop"
    a._tick()
    feed[0] = erase(area, rows, 2, MARCH)
    step(a, STEADY_N + 4)
    assert calls == [] and not (tmp_path / "drop").exists()  # 판독 자체를 안 함
    # 판독이 불려도(직접) 저장은 제작자만
    a.read(area)
    drops = []
    for _ in range(STEADY_N + 1):
        a._test_clock[0] += READ_SEC
        drops += a.read(feed[0])
    assert drops and not (tmp_path / "drop").exists()


def test_inquiry_buff_card_attaches_party_drop(tmp_path):
    from mabinogi_addon import inquiry_session as inq, paths
    folder = inq.party_drop_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "20261221_100000_000000_2번_march_drop.png").write_bytes(b"x")
    log = paths.user_data_dir() / "logs" / "app.log"
    log.write_text("10:00 INFO a: [파티 빠짐] 2번 행진곡\n10:00 INFO b: 다른 줄\n", encoding="utf-8")
    s = inq.Session(inq.CARD_BY_KEY["buff"], root=tmp_path / "s")
    inq.attach_buff_gone(s)
    names = [x.name for x in s.attachments]
    assert "party_drop_20261221_100000_000000_2번_march_drop.png" in names
    item = next(x for x in s.attachments if x.name == "buff_gone_log.txt")
    assert item.path.read_text(encoding="utf-8") == "10:00 INFO a: [파티 빠짐] 2번 행진곡\n"
