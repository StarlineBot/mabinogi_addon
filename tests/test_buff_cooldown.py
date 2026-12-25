"""버프 트래커 '수호의 축복' 쿨다운 알림 — 제작자 전용(12-19 사용자, 붕괴의 파동과 같은 목록·경고 창)."""

from pathlib import Path

import numpy as np
import pytest

from mabinogi_addon import catalog, config, image_io
from mabinogi_addon.detect import detect_buffs
from mabinogi_addon.tracker.debuff_cooldown import COLLAPSE, GUARDIAN, default_item
from mabinogi_addon.tracker.engine import BuffEngine
from test_debuff_cooldown import FakeEngine, select, set_creator
from test_navigation import window

DATA = Path(__file__).resolve().parent / "data"
SHOT = "스크린샷 2026-12-19 175828.png"  # 버프 상자 y≈592 '수호의 축복'(빨간 남은 시간) — 사용자 12-19
BLINK = "스크린샷 2026-10-15 213734.png"  # 끝나 가며 흐려진 '수호의 축복' 줄(y≈615)


def templates(ids=None):
    cat = catalog.load_catalog(icon_dirs=(catalog.DEFAULT_ICON_DIR,), image_dirs=(catalog.DEFAULT_IMAGE_DIR,))
    return catalog.build_templates([b for b in cat if ids is None or b.id in ids])


def region():
    return image_io.imread(DATA / SHOT)[380:720, 0:320]


def without_guardian():
    r = region().copy()
    r[200:226, 10:40] = r[230:256, 60:90]  # 아이콘 칸을 줄 밖 빈 상자 배경으로 덮음
    return r


# ---- 탐지(실제 스크린샷) ----

def test_guardian_icon_found_in_real_buff_box():
    found = {d.buff_id: d.y for d in detect_buffs(region(), templates(), (0, 50))}
    assert found.get(GUARDIAN) == 205 and found.get("premium_battle") == 301
    assert GUARDIAN not in {d.buff_id for d in detect_buffs(without_guardian(), templates(), (0, 50))}


def test_guardian_icon_found_when_dimmed_near_end():
    shot = image_io.imread(DATA / BLINK)[400:820, 0:320]
    found = {d.buff_id: d.y + 400 for d in detect_buffs(shot, templates(), (0, 50))}
    assert found.get(GUARDIAN) == 607


def engine():
    return BuffEngine(templates({GUARDIAN, "premium_battle"}), [GUARDIAN], anchor_id="premium_battle")


def run(e, frame, start, end, step=0.05):
    t = start
    while t < end - 1e-9:
        e.tick(frame, t)
        t += step
    return t


def test_onset_is_first_detection_and_needs_two_frames():
    e = engine()
    run(e, without_guardian(), 0.0, 1.0)
    e.tick(region(), 1.0)  # 한 프레임만 — 아직 아님
    assert e.onset(GUARDIAN) is None
    run(e, without_guardian(), 1.05, 2.0)
    e.tick(region(), 2.0)
    e.tick(region(), 2.05)
    assert e.onset(GUARDIAN) == 2.0  # 확정 뒤에도 첫 검출 시각
    run(e, region(), 2.1, 20.0)  # 계속 보임 → 새 시작 아님
    assert e.onset(GUARDIAN) == 2.0


def test_short_miss_same_onset_long_gap_restarts():
    e = engine()
    e.tick(without_guardian(), -0.05)  # 시작 뒤 판정 가능한 화면에서 없음을 한 번 봄(12-21)
    run(e, region(), 0.0, 1.0)
    run(e, without_guardian(), 1.0, 3.0)  # 2초 놓침(깜빡임 등) — 같은 것
    run(e, region(), 3.0, 4.0)
    assert e.onset(GUARDIAN) == 0.0
    run(e, without_guardian(), 4.0, 8.0)  # 4초 넘게 없다가
    run(e, region(), 8.0, 9.0)  # 다시 나타남 → 마지막 나타남 기준
    assert e.onset(GUARDIAN) == pytest.approx(8.0)


def test_status_box_hidden_is_not_a_gap():
    """버프 쪽 차이: 보스바 대신 기준 버프(앵커)가 안 보이는 프레임(상태창 가림)은 빈틈으로 세지 않는다."""
    e = engine()
    e.tick(without_guardian(), -0.05)  # 시작 뒤 판정 가능한 화면에서 없음을 한 번 봄(12-21)
    run(e, region(), 0.0, 1.0)
    run(e, np.zeros_like(region()), 1.0, 30.0)  # 상태창이 통째로 안 보임(판정 불가)
    run(e, region(), 30.0, 31.0)
    assert e.onset(GUARDIAN) == 0.0


# ---- 앱을 켤 때 이미 떠 있던 것(QA 반려 12-21) ----

def test_present_from_start_is_not_an_onset():
    e = engine()
    run(e, region(), 0.0, 20.0)
    assert e.onset(GUARDIAN) is None


def test_absent_then_present_after_start_is_an_onset():
    e = engine()
    run(e, without_guardian(), 0.0, 1.0)
    run(e, region(), 1.0, 2.0)
    assert e.onset(GUARDIAN) == pytest.approx(1.0)


def test_present_from_start_then_long_gap_then_back_is_an_onset():
    e = engine()
    run(e, region(), 0.0, 5.0)
    assert e.onset(GUARDIAN) is None
    run(e, without_guardian(), 5.0, 9.0)
    run(e, region(), 9.0, 10.0)
    assert e.onset(GUARDIAN) == pytest.approx(9.0)


def test_only_hidden_status_box_before_present_is_not_an_onset():
    """상태창이 통째로 안 보이는 프레임(판정 불가)만 지나고 떠 있으면 '없음'을 본 게 아님."""
    e = engine()
    run(e, np.zeros_like(region()), 0.0, 10.0)
    run(e, region(), 10.0, 12.0)
    assert e.onset(GUARDIAN) is None


def test_restart_repro_note_onset_without_seen_absent():
    from types import SimpleNamespace as S
    o = S(_onset_streak={}, _missing_visible={}, _onsets={})
    for t in (5.0, 5.25, 5.5):
        BuffEngine._note_onset(o, GUARDIAN, True, True, 0.25, t)
    assert o._onsets == {}


# ---- 카탈로그(0.78.0부터 모두) ----

def test_guardian_in_everyones_catalog(monkeypatch):
    for creator in (False, True):
        set_creator(monkeypatch, creator)
        assert GUARDIAN in {b.id for b in catalog.available_catalog()}
    monkeypatch.setattr(config, 'load_discord_user', lambda: None)  # 비로그인
    assert GUARDIAN in {b.id for b in catalog.available_catalog()}
    assert catalog.DEFAULT_BUFF_NAMES[GUARDIAN] == "수호의 축복"


def test_default_item_120s():
    item = default_item(GUARDIAN, "수호의 축복")
    assert (item.on, item.cooldown, item.lead, item.offset, item.sound) == (True, 120, 10, 0, True)  # 소리 기본 켬(12-21)


def test_default_sound_on_only_for_collapse_and_guardian_saved_off_kept():
    """사용자 12-21 '소리가 들어갔으니 기본 소리 알림 체크': 붕괴·수호의 축복만 기본 켬, 저장값 끔은 그대로."""
    from mabinogi_addon.tracker.debuff_cooldown import clamp_item
    assert default_item(COLLAPSE).sound and default_item(GUARDIAN).sound
    assert not default_item("debuff_1", "스노우스톰").sound
    assert clamp_item(default_item(COLLAPSE), {"sound": False}).sound is False
    assert clamp_item(default_item(GUARDIAN), {"sound": False}).sound is False


def test_guardian_duration_shown_by_default_others_off_saved_kept(window, monkeypatch):
    """사용자 12-21 '수호의 축복 기본 사양도 지속시간 표시까지': 저장 설정 없으면 수호의 축복만 지속시간 표시 켬."""
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch)
    assert catalog.DEFAULT_DURATION_BUFFS == frozenset({GUARDIAN})
    settings, _order = w.buff_tab._load_state()
    assert settings[GUARDIAN].show_duration is True
    assert all(not s.show_duration for bid, s in settings.items() if bid != GUARDIAN)
    saved = [config.BuffSettings(id=GUARDIAN, show_duration=False)]
    monkeypatch.setattr(config, "load_buff_settings", lambda *a, **k: saved)
    settings, _order = w.buff_tab._load_state()
    assert settings[GUARDIAN].show_duration is False  # 저장값은 그대로


# ---- 화면(버프 탭 + 공용 창) ----

def creator_window(window, monkeypatch, *, creator=True):
    w, app = window
    set_creator(monkeypatch, creator)
    w.settings_tab.login_changed.emit()  # 로그인 바뀜 → 버프 목록 다시 읽음·권한 다시 판정
    c = w.debuff_tab.cooldown
    w.debuff_tab.set_lock_state(True)
    c._tick()
    debuff, buff = FakeEngine(), FakeEngine()
    buff.known = {GUARDIAN}
    now = [1000.0]
    c._engine_fn = lambda: debuff
    c._buff_engine_fn = lambda: buff
    c._now = lambda: now[0]
    c._watcher_fn = lambda: True
    c._boss_present_fn = lambda: None
    return w, app, c, debuff, buff, now


def select_buff(w, bid):
    tab = w.buff_tab
    tab.buff_list.setCurrentRow(tab._order.index(bid) + 1)  # 맨 위는 기준 버프
    assert tab._current_id() == bid


@pytest.mark.parametrize("updated", [False, True], ids=("새 설치", "업데이트"))
def test_guardian_defaults_for_everyone(window, monkeypatch, updated):
    """사용자 12-25 '버프추적, 지속시간 표시 이것만 체크': 새 설치와 이 버프가 없던 설정에서 업데이트한 경우 모두."""
    from mabinogi_addon.ui.buff_tab import BuffTab
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch, creator=False)
    monkeypatch.setattr(config, 'load_discord_user', lambda: None)
    raw = config._read_local_config()
    raw.pop("buffTracker", None)
    config._write_local_config(raw)
    if updated:  # 0.77.0까지 쓰던 설정 — 수호의 축복 줄이 없다
        config.save_buff_settings([config.BuffSettings(id="march", show_duration=True),
                                   config.BuffSettings(id="vivace", hidden=True)])
    # 화면이 저장하기 전에도(첫 실행) 판독 목록에 들고 지속시간을 읽는다. 알림 소리는 없음
    order, durations, *_ = w._compute_tracking(catalog.available_catalog())
    assert GUARDIAN in order and durations[GUARDIAN] and GUARDIAN not in w._sound_enabled_ids() | w._warn_gone_ids()
    tab = BuffTab()
    try:
        assert tab._order[:1] == (["march"] if updated else tab._order[:1]) and GUARDIAN in tab._order
        tab.buff_list.setCurrentRow(tab._rows().index(GUARDIAN))
        assert tab.display_check.isChecked() and tab.show_duration.isChecked()
        assert not any(box.isChecked() for box in (tab.warn_gone_check, tab.alert_check, tab.sound_check, tab.alert2_check))
        tab._save()  # 저장한 뒤에도 같은 값
        saved = {s.id: s for s in config.load_buff_settings()}[GUARDIAN]
        assert (saved.hidden, saved.show_duration) == (False, True)
        assert not (saved.alert.enabled or saved.alert.warn_gone or saved.alert.enabled2)
        if updated:
            assert {s.id: s.hidden for s in config.load_buff_settings()}["vivace"]  # 쓰던 값은 그대로
    finally:
        tab.party_alert.shutdown()
        tab.deleteLater()


def test_everyone_counts_guardian(window, monkeypatch):
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch, creator=False)
    select_buff(w, GUARDIAN)
    assert c.buff_box.item_box.isVisibleTo(w.buff_tab) and c.buff_box.on_check.isChecked()
    assert GUARDIAN in c.board.ids and GUARDIAN in w._detect_ids(w.buff_tab._order, catalog.available_catalog())
    buff.values[GUARDIAN] = 1000.0
    now[0] = 1030.0
    c._tick()
    assert c._list.isVisible() and [r[1:] for r in c._list._rows] == [("수호의 축복", "90초 전", False)]


def test_creator_buff_box_same_shape_and_defaults(window, monkeypatch):
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch)
    w._open_setup_feature('buff')
    app.processEvents()
    assert GUARDIAN in w.buff_tab._order and w.buff_tab._display_name(GUARDIAN) == "수호의 축복"
    select_buff(w, GUARDIAN)
    b = c.buff_box
    assert b.item_box.isVisible() and b.item_box.title() == c.item_box.title() == '쿨다운 알림'
    assert b.on_check.text() == '쿨다운 추적 (새로 나타난 순간부터 셈)'
    assert b.on_check.isChecked() and (b.cooldown_spin.value(), b.lead_spin.value(), b.offset_spin.value()) == (120, 10, 0)
    assert b.list_check.text() == c.list_check.text() == '쿨다운 목록 창 보이기'
    assert c.board.ids == [COLLAPSE, GUARDIAN]
    select_buff(w, w.buff_tab._order[0])  # 다른 버프 → 상자 없음
    assert not b.item_box.isVisible()


def test_box_only_while_buff_tracked(window, monkeypatch):
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch)
    w._open_setup_feature('buff')
    app.processEvents()
    select_buff(w, GUARDIAN)
    w.buff_tab.display_check.setChecked(False)  # '이 버프 추적' 끔
    assert not c.buff_box.item_box.isEnabled() and c.board.ids == [COLLAPSE]
    w.buff_tab.display_check.setChecked(True)
    assert c.buff_box.item_box.isEnabled() and c.board.ids == [COLLAPSE, GUARDIAN]


def test_settings_saved_and_counted_with_new_value(window, monkeypatch):
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch)
    select_buff(w, GUARDIAN)
    c.buff_box.cooldown_spin.setValue(90)
    assert config._read_local_config()['debuffCooldown']['items'][GUARDIAN]['cooldown'] == 90
    buff.values[GUARDIAN] = 1000.0
    now[0] = 1030.0
    c._tick()
    assert [r[1:] for r in c._list._rows] == [("수호의 축복", "60초 전", False)]


def test_guardian_counts_warns_and_shares_one_window_with_collapse(window, monkeypatch):
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch)
    played = []
    monkeypatch.setattr(c, '_play', lambda *a, **k: played.append(1))
    select_buff(w, GUARDIAN)
    c.buff_box.sound.setChecked(True)
    played.clear()
    buff.values[GUARDIAN] = 1000.0  # 새로 나타남
    debuff.values[COLLAPSE] = 990.0
    now[0] = 1010.0
    c._tick()
    assert [r[1:] for r in c._list._rows] == [("붕괴의 파동", "160초 전", False), ("수호의 축복", "110초 전", False)]
    now[0] = 1111.0  # 120초 − 10초 전 지남
    c._tick()
    # 가운데 알림 정리(12-19): 목록 창 켬 → 가운데 글자 없이 그 줄 '곧 가능' 강조. 소리는 가능해질 때(12-21)
    assert not c._warning.isVisible() and played == []
    assert ("수호의 축복", "9초", "soon") in [r[1:] for r in c._list._rows]
    now[0] = 1121.0
    c._tick()
    assert ("수호의 축복", "가능", True) in [r[1:] for r in c._list._rows] and played == [1]
    buff.values[GUARDIAN] = 1130.0  # 다시 나타남 → 마지막 나타남 기준으로 다시
    now[0] = 1131.0
    c._tick()
    assert ("수호의 축복", "119초 전", False) in [r[1:] for r in c._list._rows]


def test_buff_counts_without_debuff_engine(window, monkeypatch):
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch)
    c._engine_fn = lambda: None  # 디버프 영역 없음
    buff.values[GUARDIAN] = 1000.0
    now[0] = 1030.0
    c._tick()
    assert [r[1:] for r in c._list._rows] == [("수호의 축복", "90초 전", False)]


def test_tuarim_full_makes_guardian_ready(window, monkeypatch):
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch)
    buff.values[GUARDIAN] = 1000.0
    now[0] = 1020.0
    c._tick()
    assert c.wants_tuarim()
    w.tuarim_tab.full_reached.emit()
    c._tick()
    assert [r[1:] for r in c._list._rows] == [("수호의 축복", "가능", True)]
    assert not c._warning.isVisible()  # 목록 창 켬 → 가운데 글자 없음(12-19)


def test_boss_end_rules_clear_guardian(window, monkeypatch):
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch)
    hp = [50]
    c._boss_present_fn = lambda: True
    c._boss_hp_fn = lambda: hp[0]
    buff.values[GUARDIAN] = 1000.0
    now[0] = 1010.0
    c._tick()
    assert c._list._rows
    hp[0] = 0  # 보스 HP 0% 연속 → 바로 비움
    c._tick()
    c._tick()
    assert not c._list.isVisible()
    assert all(clock.start is None for clock in c.board.clocks.values())


def test_guardian_row_hidden_with_boss_bar_and_keeps_counting(window, monkeypatch):
    """사용자 12-21: 수호의 축복도 같은 목록 — 보스바가 안 보이면 숨고 세기는 계속, 다시 보이면 이어 센 값."""
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch)
    present = [True]
    c._boss_present_fn = lambda: present[0]
    c._boss_hp_fn = lambda: 50
    buff.values[GUARDIAN] = 1000.0
    now[0] = 1010.0
    c._tick()
    assert c._list.isVisible()
    present[0] = False
    now[0] = 1020.0
    c._tick()
    assert not c._list.isVisible() and c.board.clocks[GUARDIAN].start is not None
    present[0] = True
    now[0] = 1030.0
    c._tick()
    assert c._list.isVisible() and [r[1:] for r in c._list._rows] == [("수호의 축복", "90초 전", False)]


def test_buff_engine_tracks_guardian_when_creator_tracks_it(window, monkeypatch):
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch)
    order, *_ = w._compute_tracking(catalog.available_catalog())
    assert GUARDIAN in order and GUARDIAN in w._detect_ids(order, catalog.available_catalog())


def test_list_window_title():
    from mabinogi_addon.ui.cooldown_list_overlay import TITLE
    assert TITLE == '쿨다운 추적'  # 12-19 사용자('추적 중인 쿨다운'에서)


def test_two_ready_at_once_two_pills(window, monkeypatch):
    """제자리 표시(1-3): 둘이 동시에 가능해지면 각 줄 높이에 '사용 가능!' 하나씩."""
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch)
    assert c.board.ids == [COLLAPSE, GUARDIAN]
    debuff.values[COLLAPSE] = 1000.0
    buff.values[GUARDIAN] = 1000.0
    now[0] = 1200.0
    c._tick()
    assert c._pills.isVisible() and c._pills.ys == [c._list.row_center_y(0), c._list.row_center_y(1)]
