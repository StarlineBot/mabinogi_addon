"""디버프 트래커 안 '쿨다운 알림' — 제작자 전용(docs/collapse-cooldown-spec.md 12-17 개편)."""

from pathlib import Path

import numpy as np
import pytest

from mabinogi_addon import catalog, config, feature_access, image_io
from mabinogi_addon.tracker.debuff_cooldown import (COLLAPSE, GUARDIAN, WARN_SHOW_SEC, CooldownBoard, CooldownClock,
                                                    CooldownItem, clamp_item, default_item, load_item, migrate)
from mabinogi_addon.tracker.debuff_engine import DebuffEngine
from test_navigation import window

DATA = Path(__file__).resolve().parent / "data"
WITH = "스크린샷 2026-10-16 213830.png"  # 보스 디버프 줄에 붕괴의 파동 있음
WITH_MANY = "스크린샷 2026-10-16 213733.png"  # 여러 디버프 사이에 붕괴의 파동
WITHOUT = "스크린샷 2026-10-25 150822.png"  # 디버프 줄에 붕괴 없음
SNOW = "debuff_1"  # 사용자가 '＋ 추가'로 넣은 항목(스노우스톰 자리)


def row(name):
    return image_io.imread(DATA / name)[1200:1240, 1000:1330]


def seen_absent(e, t=-1.0):
    """엔진 시작 뒤 디버프 줄이 보이는 화면에서 '없음'을 한 번 봄 — 이것 없이 처음부터 걸려 있으면 새로 걸림이 아님(12-21)."""
    e.tick(row(WITHOUT), t)


def engine():
    cat = [b for b in catalog.load_debuff_catalog(icon_dirs=(catalog.DEFAULT_DEBUFF_ICON_DIR,)) if b.id == COLLAPSE]
    # 표시 목록(order)은 비워 둠 — 디버프 추적을 꺼 둬도 매칭만으로 센다
    return DebuffEngine(catalog.build_templates(cat), [])


# ---- 판정(실제 스크린샷) ----

@pytest.mark.parametrize("name", [WITH, WITH_MANY])
def test_onset_from_real_boss_debuff_row(name):
    e = engine()
    absent, present = row(WITHOUT), row(name)
    for t in (0.0, 0.15, 0.3):
        e.tick(absent, t)
    assert e.onset(COLLAPSE) is None
    for t in (1.0, 1.15, 1.3, 1.45):
        e.tick(present, t)
    assert e.onset(COLLAPSE) == 1.0  # 확정(0.3초 디바운스) 뒤에도 첫 검출 시각
    for t in (2.0, 5.0, 20.0):  # 계속 걸려 있음(갱신 포함) → 새 시작 아님
        e.tick(present, t)
    assert e.onset(COLLAPSE) == 1.0


def test_short_miss_is_same_onset_but_real_reappearance_restarts():
    e = engine()
    seen_absent(e)
    absent, present = row(WITHOUT), row(WITH)
    for t in (0.0, 0.15, 0.3, 0.45):
        e.tick(present, t)
    first = e.onset(COLLAPSE)
    e.tick(absent, 1.0)  # 한두 프레임 놓침
    for t in (1.5, 1.65, 1.8, 1.95):
        e.tick(present, t)
    assert e.onset(COLLAPSE) == first
    for t in (2.5, 4.0, 6.0):  # 사라졌다가(3초 이상)
        e.tick(absent, t)
    for t in (7.0, 7.15, 7.3, 7.45):  # 다시 걸림 → 마지막 걸림 기준
        e.tick(present, t)
    assert e.onset(COLLAPSE) == 7.0



def test_boss_ui_hidden_time_is_not_a_gap():
    """QA 반려 12-17: 보스 패턴으로 체력바·디버프 줄이 통째로 안 보였다가 다시 보여도 같은 걸림."""
    e = engine()
    seen_absent(e)
    present = row(WITH)
    hidden = np.zeros_like(present)
    t = 0.0
    while t < 10.0:
        e.tick(present, t)
        t += 0.25
    first = e.onset(COLLAPSE)
    e.row_visible = False  # 보스 체력바 안 보임(앱 신호)
    while t < 30.0:
        e.tick(hidden, t)
        t += 0.25
    e.row_visible = True
    for _ in range(4):
        e.tick(present, t)
        t += 0.25
    assert e.onset(COLLAPSE) == first == 0.0
    # 보이는 화면에서 진짜로 빠졌다가 다시 걸리면 새 시작
    absent = row(WITHOUT)
    end = t + 4.0
    while t < end:
        e.tick(absent, t)
        t += 0.25
    again = t
    for _ in range(4):
        e.tick(present, t)
        t += 0.25
    assert e.onset(COLLAPSE) == again



@pytest.mark.parametrize("step", [0.25, 0.5])
@pytest.mark.parametrize("lag", [2.1, 2.4, 2.7, 3.0])
def test_late_boss_signal_is_still_same_onset(lag, step):
    """QA 반려 ⑦: 보스 존재 신호가 늦게 False가 돼도(유예 ~2초+판독 지연) 같은 걸림."""
    e = engine()
    seen_absent(e)
    present = row(WITH)
    hidden = np.zeros_like(present)
    t = 0.0
    while t < 10.0:
        e.tick(present, t)
        t += step
    while t < 30.0:
        e.row_visible = t < 10.0 + lag
        e.tick(hidden, t)
        t += step
    e.row_visible = True
    while t < 33.0:
        e.tick(present, t)
        t += step
    assert e.onset(COLLAPSE) == 0.0


@pytest.mark.parametrize("gap", [5.0, 10.0, 30.0])
def test_real_visible_gap_survives_later_pattern(gap):
    """QA 반려 ⑧: 보이는 화면에서 진짜로 빠졌다가 그 뒤 패턴으로 숨은 다음 다시 걸리면 새 시작."""
    e = engine()
    seen_absent(e)
    present = row(WITH)
    hidden = np.zeros_like(present)
    t = 0.0
    while t < 10.0:
        e.tick(present, t)
        t += 0.25
    e.row_visible = True
    while t < 10.0 + gap:
        e.tick(hidden, t)
        t += 0.25
    hide_at = t
    while t < hide_at + 10.0:
        e.row_visible = t < hide_at + 2.1
        e.tick(hidden, t)
        t += 0.25
    again = t
    e.row_visible = True
    while t < again + 3.0:
        e.tick(present, t)
        t += 0.25
    assert e.onset(COLLAPSE) == again

def test_unknown_visibility_keeps_old_gap_rule():
    """보스바 영역이 없는 사용자(row_visible None)는 예전처럼 — 안 보인 시간도 빈틈."""
    e = engine()
    present = row(WITH)
    hidden = np.zeros_like(present)
    for t in (0.0, 0.15, 0.3, 0.45):
        e.tick(present, t)
    for t in (1.0, 2.0, 3.0, 4.0):
        e.tick(hidden, t)
    for t in (5.0, 5.15, 5.3, 5.45):
        e.tick(present, t)
    assert e.onset(COLLAPSE) == 5.0

# ---- 앱을 켤 때 이미 걸려 있던 것(QA 반려 12-21 — 재시작하면 쿨다운이 처음부터 돌던 것) ----

def ticks(e, frame, start, end, step=0.15):
    t = start
    while t < end - 1e-9:
        e.tick(frame, t)
        t += step
    return t


def test_present_from_start_is_not_an_onset():
    e = engine()
    ticks(e, row(WITH), 0.0, 20.0)
    assert e.onset(COLLAPSE) is None  # 켜질 때 이미 걸려 있던 것 — 쿨다운을 세지 않음


def test_absent_then_present_after_start_is_an_onset():
    e = engine()
    ticks(e, row(WITHOUT), 0.0, 1.0)
    ticks(e, row(WITH), 2.0, 3.0)
    assert e.onset(COLLAPSE) == 2.0


def test_present_from_start_then_long_gap_then_back_is_an_onset():
    e = engine()
    ticks(e, row(WITH), 0.0, 5.0)
    assert e.onset(COLLAPSE) is None
    ticks(e, row(WITHOUT), 5.0, 9.0)  # ONSET_GAP_SEC 넘게 사라졌다가
    ticks(e, row(WITH), 10.0, 11.0)
    assert e.onset(COLLAPSE) == 10.0


def test_only_hidden_frames_before_present_is_not_an_onset():
    """줄이 안 보이는 화면(보스바 없음 신호)만 지나고 걸려 있으면 '없음'을 본 게 아님."""
    e = engine()
    e.row_visible = False
    ticks(e, np.zeros_like(row(WITH)), 0.0, 10.0)
    e.row_visible = True
    ticks(e, row(WITH), 10.0, 12.0)
    assert e.onset(COLLAPSE) is None


def test_restart_repro_note_presence_without_seen_absent():
    """QA 재현 그대로: 엔진 시작 뒤 없음을 본 적 없이 확정되면 기록 없음."""
    from types import SimpleNamespace as S
    o = S(_missing_visible={}, _onsets={}, _detect_since={COLLAPSE: 7.0})
    DebuffEngine._note_presence(o, COLLAPSE, 7.5)
    assert o._onsets == {}


# ---- 시계·목록·경고 ----

def items():
    return [default_item(COLLAPSE), clamp_item(default_item(SNOW, "스노우스톰"), {"on": True})]


def test_defaults_collapse_on_others_off():
    collapse, other = default_item(COLLAPSE), default_item(SNOW, "스노우스톰")
    assert (collapse.on, collapse.cooldown, collapse.lead, collapse.offset) == (True, 180, 10, 0)
    assert (other.on, other.cooldown, other.lead, other.offset) == (False, 60, 5, 0)
    bad = clamp_item(collapse, {"cooldown": 5, "lead": "x", "offset": 99, "on": 1})
    assert (bad.cooldown, bad.lead, bad.offset, bad.on) == (180, 10, 0, True)


@pytest.mark.parametrize("offset,expected", [(0, "170초 전"), (3, "167초 전"), (-4, "174초 전")])
def test_offset_shifts_start(offset, expected):
    board = CooldownBoard()
    board.set_items([clamp_item(default_item(COLLAPSE), {"offset": offset})])
    rows, _ = board.observe(lambda did: 50.0, 60.0)
    assert rows[0].text == expected


def test_two_items_list_warnings_in_turn_ready_stays_and_restarts():
    board = CooldownBoard()
    board.set_items(items())
    onsets = {COLLAPSE: None, SNOW: None}
    rows, _ = board.observe(onsets.get, 0.0)
    assert rows == []  # 아직 안 걸린 항목은 목록에 없음
    onsets.update({COLLAPSE: 0.0, SNOW: 5.0})
    rows, _ = board.observe(onsets.get, 13.2)
    assert [(r.item.label, r.text) for r in rows] == [("붕괴의 파동", "167초 전"), ("스노우스톰", "52초 전")]
    # 스노우 5초 전(60초 쿨) → 경고 하나
    rows, fresh = board.observe(onsets.get, 60.0)
    assert [i.debuff for i in fresh] == [SNOW]
    item, started = board.warning(60.0)
    assert item.debuff == SNOW and started
    assert board.warning(61.0) == (item, False)
    # 스노우 다 참 → 초록 가능, 다음 걸림까지 유지
    rows, _ = board.observe(onsets.get, 100.0)
    assert [(r.text, r.ready) for r in rows] == [("80초 전", False), ("가능", True)]
    # 붕괴 10초 전과 스노우 재시작이 겹침 → 먼저 온 것부터 차례로
    onsets[SNOW] = 115.0
    board.observe(onsets.get, 170.0)  # 붕괴 경고
    board.observe(onsets.get, 171.0)
    onsets[SNOW] = 115.0
    rows, _ = board.observe(onsets.get, 171.0)
    assert [(r.item.label, r.text) for r in rows] == [("붕괴의 파동", "9초"), ("스노우스톰", "4초")]  # 곧 가능 구간은 큰 글자 '9초'(12-19)
    first, _ = board.warning(171.0)
    assert first.debuff == COLLAPSE
    assert board.warning(171.0 + WARN_SHOW_SEC - 0.1)[0].debuff == COLLAPSE
    second, started = board.warning(171.0 + WARN_SHOW_SEC)
    assert second.debuff == SNOW and started
    # 새로 걸림 → 다시 셈
    onsets[COLLAPSE] = 400.0
    rows, _ = board.observe(onsets.get, 400.0)
    assert rows[0].text == "180초 전"


def test_reset_waits_for_next_new_onset():
    clock = CooldownClock(default_item(COLLAPSE))
    clock.observe(10.0, 20.0)
    clock.reset()
    assert clock.observe(10.0, 30.0).phase == "idle"  # 같은 걸림으로 다시 세지 않음
    assert clock.observe(50.0, 60.0).phase == "running"


def test_migrate_074_settings_once():
    old = {"items": {COLLAPSE: {"cooldown": 170, "lead": 8, "offset": 2}}, "sound": True,
           "countdownPos": {"x": 10, "y": 20}, "warnPos": {"x": 30, "y": 40}}
    new, changed = migrate(old)
    assert changed and new["version"] == 2
    assert new["items"][COLLAPSE] == {"on": True, "cooldown": 170, "lead": 8, "offset": 2, "sound": True}
    assert new["listPos"] == {"x": 10, "y": 20} and new["warnPos"] == {"x": 30, "y": 40}
    assert "countdownPos" not in new and "sound" not in new
    assert migrate(new) == (new, False)
    assert migrate(None)[0] == {"version": 2, "items": {}}


# ---- 화면(디버프 탭, 제작자 전용) ----

class FakeEngine:
    def __init__(self):
        self.values = {}
        self.calls = 0
        self.known = {COLLAPSE, SNOW}
        self.row_visible = None

    def tracks(self, bid):
        return bid in self.known

    def onset(self, bid):
        self.calls += 1
        return self.values.get(bid)


def set_creator(monkeypatch, on=True):
    user = ({'id': feature_access.CREATOR_DISCORD_ID, 'tier': 'creator', 'name': 'c'} if on
            else {'id': '1', 'tier': 'user', 'name': 'u'})
    monkeypatch.setattr(config, 'load_discord_user', lambda: user)


def controller(window, monkeypatch, *, creator=True):
    w, app = window
    set_creator(monkeypatch, creator)
    c = w.debuff_tab.cooldown
    w.debuff_tab.set_lock_state(True)  # 탭 '위치 잠금' 풀림이면 경고·목록 창이 견본을 보이므로 잠근 채로
    c._tick()
    fake = FakeEngine()
    now = [1000.0]
    c._engine_fn = lambda: fake
    c._now = lambda: now[0]
    c._watcher_fn = lambda: True
    c._boss_present_fn = lambda: None
    return w, app, c, fake, now


def add_user_item(tab, name="스노우스톰"):
    """'＋ 추가'로 넣은 항목처럼 목록 맨 아래에(아이콘 파일은 안 씀 — 사용자 폴더를 건드리지 않게)."""
    did = SNOW
    tab._catalog[did] = catalog.BuffDef(did, name, catalog.NONE_MATCH_ICON, None)
    tab._settings[did] = config.BuffSettings(id=did, name=name)
    tab._order.append(did)
    tab._rebuild_list()
    tab.cooldown.refresh_items()
    return did


def select(w, did):
    tab = w.debuff_tab
    tab.debuff_list.setCurrentRow(tab._order.index(did))


@pytest.mark.parametrize("user", [None, {'id': '1', 'tier': 'user', 'name': 'u'}], ids=("비로그인", "일반"))
def test_everyone_sees_box_and_counts(window, monkeypatch, user):
    """0.78.0 모두 공개(사용자 12-25) — 로그인 안 해도 상자·목록 창·보스 확인·투아림 초기화가 제작자와 같다. 기본 켜짐."""
    w, app, c, fake, now = controller(window, monkeypatch, creator=False)
    monkeypatch.setattr(config, 'load_discord_user', lambda: user)
    w.settings_tab.login_changed.emit()
    select(w, COLLAPSE)
    assert c.item_box.isVisibleTo(w.debuff_tab) and c.on_check.isChecked() and c.list_check.isChecked()
    assert w._debuff_cooldown_ids() == [COLLAPSE]
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1013.2
    c._tick()
    assert c._list.isVisible() and [r[1:] for r in c._list._rows] == [("붕괴의 파동", "167초 전", False)]
    assert c.wants_boss_presence() and c.wants_tuarim() and [item.debuff for item in c.tuarim_full()] == [COLLAPSE]
    w.debuff_tab.set_lock_state(False)
    assert not c._list._locked
    w.debuff_tab.set_lock_state(True)


def test_creator_boxes_and_collapse_defaults(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    w._open_setup_feature('debuff')
    app.processEvents()
    select(w, COLLAPSE)
    assert c.item_box.isVisible() and not hasattr(c, 'display_box')
    assert c.list_check.text() == '쿨다운 목록 창 보이기' and c.item_box.isAncestorOf(c.list_check)
    assert c.on_check.isChecked() and (c.cooldown_spin.value(), c.lead_spin.value(), c.offset_spin.value()) == (180, 10, 0)
    assert w._debuff_cooldown_ids() == [COLLAPSE]


def test_cooldown_only_while_debuff_tracked(window, monkeypatch):
    """사용자 결정 12-17 '추적 켤 때만(버프와 같게)': 끄면 상자 흐림·세지 않음·엔진 매칭도 빠짐, 다시 켜면 그대로."""
    w, app, c, fake, now = controller(window, monkeypatch)
    w._open_setup_feature('debuff')
    app.processEvents()
    tab = w.debuff_tab
    select(w, COLLAPSE)
    assert c.item_box.isEnabled() and c.board.ids == [COLLAPSE, GUARDIAN]
    tab.display_check.setChecked(False)  # '이 디버프 추적' 끔
    assert tab._settings[COLLAPSE].hidden
    assert not c.item_box.isEnabled() and c.item_box.isVisible() and c.on_check.isChecked()  # 값은 보존·표시
    assert c.board.ids == [GUARDIAN] and w._debuff_cooldown_ids() == []
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1013.2
    c._tick()
    assert not c._warning.isVisible() and c._list._rows == []
    select(w, COLLAPSE)  # 다시 골라도 흐림 유지
    assert not c.item_box.isEnabled()
    tab.display_check.setChecked(True)
    assert c.item_box.isEnabled() and c.board.ids == [COLLAPSE, GUARDIAN] and w._debuff_cooldown_ids() == [COLLAPSE]
    assert c.on_check.isChecked() and c.cooldown_spin.value() == 180


def test_cooldown_list_window(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    select(w, COLLAPSE)
    assert c.board.ids == [COLLAPSE, GUARDIAN]
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1013.2
    c._tick()
    assert c._list.isVisible() and [r[1:] for r in c._list._rows] == [("붕괴의 파동", "167초 전", False)]
    now[0] = 1175.0
    c._tick()
    # 가운데 알림 정리(12-19): 목록 창이 켜져 있으면 가운데 글자 없음 → 그 줄이 '곧 가능'(주황 띠·큰 숫자)
    assert not c._warning.isVisible() and [r[1:] for r in c._list._rows] == [("붕괴의 파동", "5초", "soon")]
    now[0] = 1200.0
    c._tick()
    assert [r[1:] for r in c._list._rows] == [("붕괴의 파동", "가능", True)]


def test_only_collapse_has_cooldown_box_and_other_saved_items_ignored(window, monkeypatch):
    """쿨다운 알림 대상은 붕괴의 파동 하나(사용자 12-17 — 다른 디버프는 의미 있게 추적할 게 없음)."""
    w, app, c, fake, now = controller(window, monkeypatch)
    tab = w.debuff_tab
    new = add_user_item(tab)
    fake.known.add(new)
    select(w, new)
    assert not c.item_box.isVisibleTo(tab) and c._current is None
    select(w, COLLAPSE)
    assert c.item_box.isVisibleTo(tab)
    raw = config._read_local_config()  # 예전에 다른 디버프를 켜 둔 저장값 — 그대로 두되 안 씀
    raw["debuffCooldown"] = {"version": 2, "items": {new: {"on": True, "cooldown": 60, "lead": 5, "offset": 0,
                                                            "sound": False}}}
    config._write_local_config(raw)
    c.refresh_items()
    assert c.board.ids == [COLLAPSE, GUARDIAN] and w._debuff_cooldown_ids() == [COLLAPSE]


def test_missing_template_requests_tracking_once(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    fake.known = set()
    asked = []
    c.tracking_needed.connect(lambda: asked.append(1))
    c._requested = None
    for _ in range(3):
        c._tick()
    assert asked == [1]


def test_missing_sound_file_is_silent(window, monkeypatch, tmp_path):
    w, app, c, fake, now = controller(window, monkeypatch)
    monkeypatch.setattr(c, '_sound_path', lambda: tmp_path / "쿨다운 알림.mp3")
    select(w, COLLAPSE)
    c.sound.setChecked(True)  # 켤 때 한 번 들려 주기 — 파일이 없으면 조용히
    assert c._notifier is None
    c.list_check.setChecked(False)  # 가운데 경고는 목록 창을 끈 사람만(12-19)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1171.0
    c._tick()
    assert c._warning._text == "붕괴의 파동 가능 10초 전" and c._notifier is None


def test_074_settings_move_into_debuff_item(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch)
    raw = config._read_local_config()
    raw["debuffCooldown"] = {"items": {COLLAPSE: {"cooldown": 150, "lead": 7, "offset": -1}}, "sound": True,
                             "countdownPos": {"x": 5, "y": 6}}
    config._write_local_config(raw)
    from mabinogi_addon.ui.debuff_cooldown import DebuffCooldown
    c = DebuffCooldown(w.debuff_tab)
    try:
        saved = config._read_local_config()["debuffCooldown"]
        assert saved["version"] == 2 and saved["listPos"] == {"x": 5, "y": 6}
        assert load_item(saved, COLLAPSE) == CooldownItem(COLLAPSE, COLLAPSE, True, 150, 7, -1, True)
        c.select(COLLAPSE)
        assert (c.cooldown_spin.value(), c.lead_spin.value(), c.offset_spin.value(), c.sound.isChecked()) == (150, 7, -1, True)
        assert (c._list.x(), c._list.y()) == (5, 6)
    finally:
        c.shutdown()


def test_boss_gone_keeps_counting_and_warns(window, monkeypatch):
    """사용자 12-17 '패턴 중에도 셈' + 12-21 '보이기는 보스 체력바 오버레이와 같이': 바가 사라지면 목록은 숨고 세기는 계속,
    다시 보이면 이어 센 값으로."""
    w, app, c, fake, now = controller(window, monkeypatch)
    present = [True]
    c._boss_present_fn = lambda: present[0]
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1010.0
    c._tick()
    assert c._list.isVisible()
    present[0] = False
    now[0] = 1011.0
    c._tick()
    assert not c._list.isVisible() and not c._warning.isVisible()
    now[0] = 1041.0  # 보스바 30초 안 보임 — 숨긴 채 세는 중
    c._tick()
    assert not c._list.isVisible() and c.board.clocks[COLLAPSE].start is not None
    present[0] = True  # 패턴 끝(45초 안쪽) → 다시 보임, 이어 센 값
    now[0] = 1042.0
    c._tick()
    assert c._list.isVisible() and [r[1:] for r in c._list._rows] == [("붕괴의 파동", "138초 전", False)]
    now[0] = 1042.0
    c._tick()
    now[0] = 1175.0
    c._tick()
    # 목록 창을 켠 사람: 가운데 글자 없이 목록 줄 강조(곧 가능, 12-19)
    assert not c._warning.isVisible() and [r[1:] for r in c._list._rows] == [("붕괴의 파동", "5초", "soon")]


def boss_fight(c, monkeypatch, hp):
    """보스바 보임(HP hp) 상태에서 붕괴가 1000초에 걸림 → 신호 목록 present·hp를 바꿔 가며 진행."""
    present, cur = [True], [hp]
    c._boss_present_fn = lambda: present[0]
    c._boss_hp_fn = lambda: cur[0]
    return present, cur


def counting(c):
    """세는 중(시계) — 보이기는 보스바와 같이(12-21)라 따로 본다."""
    return c.board.clocks[COLLAPSE].start is not None


def counting_shown(c):
    return counting(c) and c._list.isVisible()


def test_dead_boss_clears_cooldown_soon_after_bar_gone(window, monkeypatch):
    """사용자 12-18 '던전 끝나면 쿨이 안 보이게': HP 2%에서 바가 사라짐 → 5초 뒤 비움(세는 중이어도)."""
    w, app, c, fake, now = controller(window, monkeypatch)
    present, hp = boss_fight(c, monkeypatch, 40)
    fake.values[COLLAPSE] = 1000.0
    for t, h in ((1010.0, 40), (1020.0, 2)):
        now[0], hp[0] = t, h
        c._tick()
    present[0], hp[0] = False, None
    for t in (1021.0, 1025.9):
        now[0] = t
        c._tick()
        assert counting(c)
    now[0] = 1026.0
    c._tick()
    assert c.board.clocks[COLLAPSE].start is None and not c._list.isVisible() and not c._warning.isVisible()
    present[0], hp[0] = True, 100  # 다음 보스에 붕괴가 걸리면 평소대로 새로 셈
    fake.values[COLLAPSE] = 1100.0
    now[0] = 1101.0
    c._tick()
    assert counting_shown(c) and [r[1:] for r in c._list._rows] == [("붕괴의 파동", "179초 전", False)]


def test_alive_boss_pattern_keeps_counting_until_45s(window, monkeypatch):
    """HP 40%에서 바가 사라짐(패턴): 30초는 그대로 세고 보임, 45초 넘으면 비움."""
    w, app, c, fake, now = controller(window, monkeypatch)
    present, hp = boss_fight(c, monkeypatch, 40)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1010.0
    c._tick()
    present[0] = False
    for t in (1011.0, 1041.0, 1056.0):
        now[0] = t
        c._tick()
        assert counting(c)
    now[0] = 1056.1  # 45초 넘음
    c._tick()
    assert c.board.clocks[COLLAPSE].start is None and not c._list.isVisible()


def test_unregistered_boss_without_hp_clears_after_45s(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    present, hp = boss_fight(c, monkeypatch, None)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1010.0
    c._tick()
    present[0] = False
    now[0] = 1011.0
    c._tick()
    now[0] = 1050.0
    c._tick()
    assert counting(c)
    now[0] = 1057.0
    c._tick()
    assert c.board.clocks[COLLAPSE].start is None


def test_all_ready_uses_same_45s_rule(window, monkeypatch):
    """모두 '가능'일 때도 같은 기준(예전 60초 대체)."""
    w, app, c, fake, now = controller(window, monkeypatch)
    present, hp = boss_fight(c, monkeypatch, 40)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1180.0
    c._tick()
    assert [r[1:] for r in c._list._rows] == [("붕괴의 파동", "가능", True)]
    present[0] = False
    now[0] = 1181.0
    c._tick()
    now[0] = 1226.0
    c._tick()
    assert counting(c) and not c._list.isVisible()  # 바 없음 — 숨긴 채 기억(12-21)
    now[0] = 1226.1
    c._tick()
    assert c.board.clocks[COLLAPSE].start is None and not c._list.isVisible()


def test_old_dead_boss_hp_not_reused_for_next_bar(window, monkeypatch):
    """지난 보스가 2%에서 사라졌어도, 다시 보인 바(HP 못 읽음)가 사라질 땐 45초 기준."""
    w, app, c, fake, now = controller(window, monkeypatch)
    present, hp = boss_fight(c, monkeypatch, 2)
    now[0] = 990.0
    c._tick()  # 아직 붕괴 안 걸림(줄 없음)
    present[0] = False
    now[0] = 991.0
    c._tick()
    present[0], hp[0] = True, None
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1001.0
    c._tick()
    present[0] = False
    for t in (1002.0, 1010.0):
        now[0] = t
        c._tick()
    assert counting(c)


def test_boss_back_restarts_gone_timer(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    present = [False]
    c._boss_present_fn = lambda: present[0]
    fake.values[COLLAPSE] = 1000.0
    for t, p in ((1001.0, False), (1040.0, True), (1041.0, False), (1080.0, False)):
        now[0], present[0] = t, p
        c._tick()
    assert c.board.clocks[COLLAPSE].start is not None and not c._list.isVisible()  # 세는 중·바 없음이라 숨김(12-21)


def test_retry_boss_back_to_full_hp_clears_without_alert(window, monkeypatch):
    """사용자 12-18 '던전 재시도 — 보스 피가 100%면 쿨타임 초기화': 60 → 100(연속 확정) → 비움·알림 없음, 새 붕괴는 새로 셈."""
    w, app, c, fake, now = controller(window, monkeypatch)
    played = []
    monkeypatch.setattr(c, '_play', lambda *a, **k: played.append(1))
    present, hp = boss_fight(c, monkeypatch, 60)
    fake.values[COLLAPSE] = 1000.0
    for t, h in ((1010.0, 60), (1011.0, 100)):
        now[0], hp[0] = t, h
        c._tick()
        assert counting(c)
    now[0] = 1011.3
    c._tick()
    assert c.board.clocks[COLLAPSE].start is None and not c._list.isVisible() and not c._warning.isVisible()
    assert played == []
    for t in (1020.0, 1180.0):  # 같은 걸림으로는 다시 안 셈
        now[0] = t
        c._tick()
        assert c.board.clocks[COLLAPSE].start is None
    fake.values[COLLAPSE] = 1200.0  # 재시도 전투에서 새로 걸림 → 평소대로
    now[0] = 1201.0
    c._tick()
    assert counting_shown(c) and [r[1:] for r in c._list._rows] == [("붕괴의 파동", "179초 전", False)]


def test_start_at_full_hp_keeps_counting(window, monkeypatch):
    """전투 시작 HP 100%인 채 붕괴를 바로 거는 경우 — 낮아진 적이 없으니 그대로 셈."""
    w, app, c, fake, now = controller(window, monkeypatch)
    present, hp = boss_fight(c, monkeypatch, 100)
    fake.values[COLLAPSE] = 1000.0
    for t in (1001.0, 1002.0, 1003.0, 1010.0):
        now[0] = t
        c._tick()
        assert counting_shown(c)


def test_single_full_hp_misread_keeps_counting(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    present, hp = boss_fight(c, monkeypatch, 60)
    fake.values[COLLAPSE] = 1000.0
    for t, h in ((1010.0, 60), (1011.0, 100), (1011.3, 58), (1012.0, 57)):
        now[0], hp[0] = t, h
        c._tick()
        assert counting(c)


def test_boss_hp_zero_clears_at_once_without_alert(window, monkeypatch):
    """사용자 12-18 '0%가 되면 안 보이게': HP 1 → 0(연속 확정) → 바가 보이는 채로 바로 비움, 알림 없음."""
    w, app, c, fake, now = controller(window, monkeypatch)
    played = []
    monkeypatch.setattr(c, '_play', lambda *a, **k: played.append(1))
    present, hp = boss_fight(c, monkeypatch, 1)
    fake.values[COLLAPSE] = 1000.0
    for t, h in ((1010.0, 1), (1011.0, 0)):
        now[0], hp[0] = t, h
        c._tick()
        assert counting_shown(c)
    now[0] = 1011.3
    c._tick()
    assert c.board.clocks[COLLAPSE].start is None and not c._list.isVisible() and played == []


def test_single_zero_hp_misread_keeps_counting(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    present, hp = boss_fight(c, monkeypatch, 30)
    fake.values[COLLAPSE] = 1000.0
    for t, h in ((1010.0, 30), (1011.0, 0), (1011.3, 29), (1012.0, 29)):
        now[0], hp[0] = t, h
        c._tick()
        assert counting_shown(c)


def test_boss_pattern_tab_has_no_collapse_tab(window):
    w, app = window
    tabs = w.boss_tab.pattern_tabs
    assert [tabs.tabText(i) for i in range(tabs.count())] == ['체력별 패턴', '1분 헤일로']


def test_default_places_list_right_and_warning_center(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    from mabinogi_addon.ui.overlay_host import host
    for key in ('cooldown_list', 'cooldown_warn'):
        host().reset_position(key)  # 기본 자리(공용 부품)
    area = c._list.screen().availableGeometry()
    assert c._list.x() + c._list.width() > area.x() + area.width() * 3 // 4  # 오른쪽 목록
    middle = c._warning.x() + c._warning.width() // 2
    assert abs(middle - (area.x() + area.width() // 2)) <= 1  # 가운데 경고


def test_list_window_can_be_turned_off_but_warning_stays(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    c.list_check.setChecked(False)
    assert config._read_local_config()["debuffCooldown"]["listVisible"] is False
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1172.0
    c._tick()
    assert not c._list.isVisible()
    assert c._warning.isVisible() and c._warning._text == "붕괴의 파동 가능 10초 전"
    c.list_check.setChecked(True)
    c._tick()
    assert c._list.isVisible()


def test_cooldown_wants_presence_and_leaves_engine_signal_alone(window, monkeypatch):
    """엔진의 보스 신호는 엔진이 보스 탭에서 직접 받는다(12-23, tests/test_debuff_gone_presence.py) — 쿨다운은 필요하다고만 알림."""
    w, app, c, fake, now = controller(window, monkeypatch)
    c._boss_present_fn = lambda: False
    fake.row_visible = "그대로"
    c._tick()
    assert c.wants_boss_presence()
    c._stop()
    assert fake.row_visible == "그대로"


def test_no_boss_or_tuarim_reading_without_engine(window, monkeypatch):
    """영역이 없어 셀 수 없으면(엔진 없음) 보스 확인·투아림 판독도 시키지 않는다 — 기본 켜짐이라 안 쓰는 사람 CPU(12-25)."""
    w, app, c, fake, now = controller(window, monkeypatch, creator=False)
    assert c.wants_boss_presence() and c.wants_tuarim()
    c._engine_fn = c._buff_engine_fn = lambda: None
    assert not c.wants_boss_presence() and not c.wants_tuarim()


def test_tab_lock_moves_list_and_warning(window, monkeypatch):
    """기획 12-18: 공용 줄 없음 — 디버프 탭 '위치 잠금'을 풀면 쓰는 창이 견본으로 떠서 옮길 수 있음.
    QA 반려 12-21: 화면 편집과 같은 '쓰는 창만' — 목록 켬이면 목록만(가운데 경고 견본은 잔재), 끔이면 가운데 경고만."""
    w, app, c, fake, now = controller(window, monkeypatch)
    tab = w.debuff_tab
    select(w, COLLAPSE)
    assert c.list_check.isChecked()
    assert c._list._locked and c._warning._locked
    tab.set_lock_state(False)
    assert not c._list._locked and c._list.isVisible()
    assert c._warning._locked and not c._warning.isVisible()  # 목록 켬 → 가운데 경고 견본 없음
    c.list_check.setChecked(False)  # 풀린 채 목록 끔 → 가운데 경고만
    assert c._list._locked and not c._list.isVisible()
    assert not c._warning._locked and c._warning.isVisible()
    c.list_check.setChecked(True)  # 다시 켬 → 목록만
    assert not c._list._locked and c._list.isVisible()
    assert c._warning._locked and not c._warning.isVisible()
    tab.set_lock_state(True)
    assert c._list._locked and c._warning._locked
    assert not c._warning.isVisible()


def test_tab_unlock_and_screen_edit_same_rule(window, monkeypatch):
    """탭 풀기와 화면 편집(set_edit_unlocked)이 같은 규칙 — 목록 켬·끔 각각 같은 창만 풀림."""
    w, app, c, fake, now = controller(window, monkeypatch)
    select(w, COLLAPSE)
    for listed in (True, False):
        c.list_check.setChecked(listed)
        w.debuff_tab.set_lock_state(False)
        by_tab = (c._list._locked, c._warning._locked)
        w.debuff_tab.set_lock_state(True)
        c.set_edit_unlocked(True)
        by_edit = (c._list._locked, c._warning._locked)
        c.set_edit_unlocked(False)
        assert by_tab == by_edit == (not listed, listed)


def test_sound_on_plays_once(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    select(w, COLLAPSE)
    played = []
    monkeypatch.setattr(c, '_play', lambda *a, **k: played.append(1))
    c.sound.setChecked(False)
    played.clear()
    c.sound.setChecked(True)
    assert played == [1]
    c.sound.setChecked(False)
    assert played == [1]


# ---- 투아림 100% → 쿨타임 초기화(사용자 12-18 '투아림 100이면 붕괴의 파동도 다시 쓸 수 있음') ----

from mabinogi_addon.tracker.tuarim import REARM_FRAMES, TuarimFullDetector  # noqa: E402


def feed(detector, steps):
    """steps: 정수 = 확정값, 'F' = 100% 직접 인식, None = 판독 없음. 사건 난 칸 번호 목록."""
    return [i for i, s in enumerate(steps) if detector.observe(None if s == 'F' else s, s == 'F')]


def test_full_detector_needs_two_full_reads_and_fires_once_per_cycle():
    d = TuarimFullDetector()
    assert feed(d, [95, 98, 'F']) == []  # 100% 한 번(오독일 수 있음)은 그대로
    assert feed(d, ['F']) == [0]  # 연속 두 번 → 사건
    assert feed(d, ['F'] * 10 + [80, 60, 0, 4] * 3 + ['F'] * 5) == []  # 100% 유지·'00' 잘림 노이즈 → 다시 안 남
    assert feed(d, [0] * REARM_FRAMES + [40, 95, 'F', 'F']) == [REARM_FRAMES + 3]  # 진짜 리셋 뒤 다음 바퀴


def test_full_detector_single_full_misread_between_values_does_nothing():
    d = TuarimFullDetector()
    assert feed(d, [50, 'F', 52, 'F', 55, None, 'F', 60]) == []


def test_full_detector_drop_from_high_counts_when_100_missed():
    d = TuarimFullDetector()
    steps = [92, 97] + [0] * (REARM_FRAMES - 1)
    assert feed(d, steps) == []
    assert feed(d, [0]) == [0]  # ≥90 뒤 0 근처 지속(진짜 리셋) → 사건
    assert feed(d, [0] * 30) == []  # 같은 바퀴엔 다시 없음
    d2 = TuarimFullDetector()
    assert feed(d2, [92, 97, 0, 4, 0, 85, 'F', 'F']) == [7]  # 짧은 0 근처(노이즈)는 사건 아님, 뒤 100%는 사건


def test_board_make_ready_running_only_and_cancels_lead_warning():
    board = CooldownBoard()
    board.set_items([default_item(COLLAPSE)])
    assert board.make_ready(10.0) == []  # 아직 안 걸림
    board.observe(lambda d: 0.0, 1.0)
    done = board.make_ready(100.0)
    assert [i.debuff for i in done] == [COLLAPSE]
    rows, fresh = board.observe(lambda d: 0.0, 100.0)
    assert rows[0].ready and rows[0].text == "가능" and fresh == []
    item, started = board.warning(100.0)
    assert item.debuff == COLLAPSE and started and board.text == "붕괴의 파동 가능"
    assert board.make_ready(101.0) == []  # 이미 가능 → 알림 없음
    board.observe(lambda d: 0.0, 300.0)
    assert board.warning(300.0) == (None, False)  # 미리 알림 다시 안 옴
    rows, _ = board.observe(lambda d: 400.0, 401.0)  # 새로 걸리면 평소처럼 다시 셈
    assert not rows[0].ready


def test_board_make_ready_replaces_pending_lead_warning():
    board = CooldownBoard()
    board.set_items([default_item(COLLAPSE)])
    board.observe(lambda d: 0.0, 175.0)  # 미리 알림 구간 진입(대기 줄에 들어감)
    board.make_ready(175.5)
    item, started = board.warning(175.5)
    assert started and board.text == "붕괴의 파동 가능"
    assert board.warning(175.5 + WARN_SHOW_SEC) == (None, False)


def test_tuarim_full_resets_running_cooldown_with_warning_and_sound(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    played = []
    monkeypatch.setattr(c, '_play', lambda *a, **k: played.append(1))
    select(w, COLLAPSE)
    c.sound.setChecked(True)
    played.clear()
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1010.0
    c._tick()
    assert not c._warning.isVisible() and played == []
    w.tuarim_tab.full_reached.emit()  # main_window 연결 경로
    c._tick()
    assert [r[1:] for r in c._list._rows] == [("붕괴의 파동", "가능", True)]
    assert not c._warning.isVisible() and played == [1]  # 목록 창 켬 → 가운데 글자 없이 목록 '가능' 강조, 소리 그대로(12-19)
    w.tuarim_tab.full_reached.emit()  # 이미 가능 → 아무것도 안 함
    now[0] = 1020.0
    c._tick()
    assert played == [1]


def test_tuarim_full_ignored_when_not_tracked(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1010.0
    c._tick()
    w._open_setup_feature('debuff')
    app.processEvents()
    select(w, COLLAPSE)
    w.debuff_tab.display_check.setChecked(False)  # '이 디버프 추적' 끔
    assert not c.wants_tuarim() and c.tuarim_full() == []


def test_cooldown_alert_requests_tuarim_reading(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    c._tick()
    assert c.wants_tuarim() and w.tuarim_tab._reset_requested()
    assert not w.tuarim_tab.enable.isChecked()


def tuarim_reads(monkeypatch, tab, values):
    """투아림 탭 판독을 차례 값으로 흉내(정수 = 숫자, 'F' = 100%). 영역·게임 활성은 있다고 둠."""
    from mabinogi_addon.ui import tuarim_tab as mod
    seq = iter(values)
    cur = [None]

    def percent(frame):
        cur[0] = next(seq)
        return None if cur[0] == 'F' else cur[0]
    monkeypatch.setattr(mod, 'read_percent', percent)
    monkeypatch.setattr(mod, 'read_observation', lambda frame: 100 if cur[0] == 'F' else cur[0])
    monkeypatch.setattr(tab, '_grab_rect', lambda *a: np.zeros((a[-1], 40, 3), np.uint8))
    monkeypatch.setattr(tab._watcher, 'is_game_active', lambda: True)


def test_tuarim_tab_reads_for_cooldown_and_emits_full_once(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    c._tick()
    tab = w.tuarim_tab
    monkeypatch.setattr(type(tab), '_region', {"x": 10, "y": 10, "w": 40, "h": 20}, raising=False)
    tuarim_reads(monkeypatch, tab, [95, 95, 98, 98, 'F', 'F', 'F', 'F'])
    fired = []
    tab.full_reached.connect(lambda: fired.append(1))
    for _ in range(8):
        tab._tick_enabled()
    assert fired == [1]


def test_tuarim_no_region_keeps_cooldown(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1010.0
    c._tick()
    tab = w.tuarim_tab
    monkeypatch.setattr(type(tab), '_region', None, raising=False)
    fired = []
    tab.full_reached.connect(lambda: fired.append(1))
    for _ in range(5):
        tab._tick_enabled()
    c._tick()
    assert fired == [] and [r[1:] for r in c._list._rows] == [("붕괴의 파동", "170초 전", False)]


# ---- 가운데 알림 정리(12-19, docs/screen-edit-mode-spec.md 1-1) ----

def test_list_off_keeps_center_warning_and_sound_once(window, monkeypatch):
    """'쿨다운 목록 창 보이기'를 끈 사람만 지금처럼 가운데 경고. 소리는 목록 창과 상관없이 '사용 가능'이 되는 순간 한 번
    (QA 반려 12-21 — 노란 미리 알림 땐 소리 없음)."""
    w, app, c, fake, now = controller(window, monkeypatch)
    played = []
    monkeypatch.setattr(c, '_play', lambda *a, **k: played.append(1))
    select(w, COLLAPSE)
    c.sound.setChecked(True)
    played.clear()
    c.list_check.setChecked(False)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1175.0
    c._tick()
    assert c._warning.isVisible() and c._warning._text == "붕괴의 파동 가능 10초 전" and played == []
    assert not c._list.isVisible()
    now[0] = 1176.0
    c._tick()
    assert played == []
    for t in (1185.0, 1186.0, 1190.0):
        now[0] = t
        c._tick()
    assert played == [1]


def test_list_on_sound_once_without_center_text(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    played = []
    monkeypatch.setattr(c, '_play', lambda *a, **k: played.append(1))
    select(w, COLLAPSE)
    c.sound.setChecked(True)
    played.clear()
    fake.values[COLLAPSE] = 1000.0
    for t in (1175.0, 1176.0, 1179.0):
        now[0] = t
        c._tick()
    assert played == [] and not c._warning.isVisible()  # 노란 미리 알림: 소리 없음(12-21)
    assert [r[1:] for r in c._list._rows] == [("붕괴의 파동", "1초", "soon")]
    for t in (1185.0, 1186.0):
        now[0] = t
        c._tick()
    assert played == [1]


def _edge(img, x, y):
    color = img.pixelColor(x, y)
    return color.red(), color.green(), color.blue()


@pytest.mark.parametrize("marks,edge", [((False, False), None), (("soon", False), "#FFB340"), (("soon", True), "#7CE0A0")])
def test_list_rows_emphasis_and_border(window, marks, edge):
    """곧 가능 줄 = 주황 띠·큰 글자, 가능 줄 = 초록 띠, 창 테두리 = 가능이 있으면 초록 > 곧 가능이면 주황 > 없음."""
    from PySide6.QtGui import QColor, QImage, QPainter
    from mabinogi_addon.ui.cooldown_list_overlay import CooldownListOverlay
    overlay = CooldownListOverlay()
    overlay._locked = True
    overlay._rows = [(None, "붕괴의 파동", "8초" if marks[0] == "soon" else "120초 전", marks[0]),
                     (None, "수호의 축복", "가능" if marks[1] is True else "90초 전", marks[1])]
    overlay._relayout()
    img = QImage(overlay.size(), QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    overlay.render(img)
    mid = img.height() // 2
    left = _edge(img, 1, mid)
    if edge is None:
        assert left == (20, 16, 24) or img.pixelColor(1, mid).alpha() < 255
    else:
        want = QColor(edge)
        assert abs(left[0] - want.red()) < 40 and abs(left[1] - want.green()) < 40 and abs(left[2] - want.blue()) < 40, left
    overlay.close()


def test_emphasis_keeps_window_width(window):
    """곧 가능·가능으로 바뀌어도 창 폭이 튀지 않음(큰 글자 폭을 늘 잡아 둠)."""
    from mabinogi_addon.ui.cooldown_list_overlay import CooldownListOverlay
    overlay = CooldownListOverlay()
    overlay._locked = True
    widths = []
    for mark, text in ((False, "120초 전"), ("soon", "8초"), (True, "가능")):
        overlay._rows = [(None, "붕괴의 파동", text, mark)]
        overlay._relayout()
        widths.append(overlay.width())
    assert len(set(widths)) == 1
    overlay.close()


# ---- 제자리 표시(12-19, docs/screen-edit-mode-spec.md 1-3) — 목록 창 옆 '사용 가능!' ----

def test_ready_pill_beside_list_for_5s(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    select(w, COLLAPSE)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1175.0
    c._tick()
    assert c._list.isVisible() and not c._pills.isVisible()  # 곧 가능 — 알약 없음
    now[0] = 1180.0
    c._tick()
    assert c._pills.isVisible() and c._pills.ys == [c._list.row_center_y(0)]
    screen = c._list.screen().geometry()
    assert c._list.geometry().center().x() > screen.center().x()  # 기본 자리 = 오른쪽 → 알약은 왼쪽 바깥
    assert c._pills.left and c._pills.geometry().right() + 1 == c._list.x()
    assert c._pills.geometry().y() == c._list.y()
    now[0] = 1184.75
    c._tick()
    assert c._pills.isVisible()
    now[0] = 1185.0
    c._tick()
    assert not c._pills.isVisible() and [r[1:] for r in c._list._rows] == [("붕괴의 파동", "가능", True)]  # 줄은 그대로


def test_ready_pill_right_side_when_list_on_left(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    select(w, COLLAPSE)
    c._list.move(40, 200)
    c._list.moved.emit()  # 끌어 놓음 → 공용 부품이 자리 저장
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1200.0
    c._tick()
    assert c._pills.isVisible() and not c._pills.left and c._pills.x() == c._list.geometry().right() + 1


def test_ready_pill_none_when_list_off_center_warning_instead(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    select(w, COLLAPSE)
    c.list_check.setChecked(False)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1175.0
    c._tick()
    assert c._warning.isVisible()  # 1-1 가운데 경고 그대로
    now[0] = 1200.0
    c._tick()
    assert not c._pills.isVisible() and not c._list.isVisible()


def test_ready_pill_again_after_reuse_and_hidden_when_paused(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    select(w, COLLAPSE)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1200.0
    c._tick()
    assert c._pills.isVisible()
    w._paused = True
    c._tick()
    assert not c._pills.isVisible()
    w._paused = False
    fake.values[COLLAPSE] = 1300.0  # 다시 씀 → 120초 뒤 다시 가능
    now[0] = 1301.0
    c._tick()
    assert not c._pills.isVisible()
    now[0] = 1479.0
    c._tick()
    assert not c._pills.isVisible()
    now[0] = 1480.0
    c._tick()
    assert c._pills.isVisible()


def test_bundled_cooldown_sound_exists_and_plays_once(window, monkeypatch):
    """사용자 12-20 '지금 올린 걸 쿨다운 추적 사용 가능 알림음으로' — 기본 경로에 '쿨다운 알림.mp3'가 있고, 알림 시점에 한 번 실제 재생기로 간다."""
    from mabinogi_addon.ui import debuff_cooldown as dc
    from mabinogi_addon.ui import notifier
    monkeypatch.setattr(config, "load_voice_pack", lambda: "")
    path = notifier.sound_path(dc.SOUND_FILE)
    assert path == notifier.SOUND_DIR / dc.SOUND_FILE and path.stat().st_size > 10_000
    w, app, c, fake, now = controller(window, monkeypatch)
    plays = []
    monkeypatch.setattr(notifier.SoundNotifier, "play", lambda self, key, now=False: plays.append((key, self._sounds[key])))
    select(w, COLLAPSE)
    c.sound.setChecked(True)
    plays.clear()
    fake.values[COLLAPSE] = 1000.0
    for t in (1175.0, 1176.0, 1179.0, 1185.0, 1186.0):
        now[0] = t
        c._tick()
    assert plays == [("cooldown", path)]


def test_sound_only_when_ready_not_at_lead_warning(window, monkeypatch):
    """QA 반려 12-21(사용자 '쿨다운 추적은 사용 가능 때가 아니고 노랗게 되었을 때 소리'): 소리는 사용 가능이 되는 순간 한 번,
    그 뒤 반복 없음, 다시 쓰고 다시 가능해지면 또 한 번. 소리 끈 항목은 조용."""
    w, app, c, fake, now = controller(window, monkeypatch)
    played = []
    monkeypatch.setattr(c, '_play', lambda *a, **k: played.append(now[0]))
    select(w, COLLAPSE)
    c.sound.setChecked(True)
    played.clear()
    fake.values[COLLAPSE] = 1000.0
    for t in (1165.0, 1170.0, 1175.0, 1179.0):
        now[0] = t
        c._tick()
    assert played == []  # 노란 미리 알림(가능 10초 전)까지 조용
    for t in (1180.0, 1181.0, 1200.0, 1300.0):
        now[0] = t
        c._tick()
    assert played == [1180.0]
    fake.values[COLLAPSE] = 1400.0  # 다시 씀
    for t in (1400.0, 1500.0, 1580.0, 1590.0):
        now[0] = t
        c._tick()
    assert played == [1180.0, 1580.0]
    c.sound.setChecked(False)
    played.clear()
    fake.values[COLLAPSE] = 1600.0
    for t in (1600.0, 1780.0, 1790.0):
        now[0] = t
        c._tick()
    assert played == []


# ---- 보이기는 보스 체력바 오버레이와 같이(사용자 12-21 — 디버프 오버레이와 같은 공용 게이트) ----

def sound_on(w, c, monkeypatch, now):
    played = []
    monkeypatch.setattr(c, '_play', lambda *a, **k: played.append(now[0]))
    select(w, COLLAPSE)
    c.sound.setChecked(True)
    played.clear()
    return played


def test_cooldown_and_party_use_shared_debuff_overlay_gate(window, monkeypatch):
    from mabinogi_addon.debuff_gate import DebuffOverlayGate
    w, app, c, fake, now = controller(window, monkeypatch)
    assert isinstance(c._gate, DebuffOverlayGate)
    assert isinstance(w.buff_tab.party_alert._gate, DebuffOverlayGate)


def test_ready_while_bar_hidden_sounds_once_when_back(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    played = sound_on(w, c, monkeypatch, now)
    present, hp = boss_fight(c, monkeypatch, 50)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1100.0
    c._tick()
    present[0] = False  # 패턴으로 바 숨음
    for t in (1150.0, 1175.0, 1180.0, 1185.0):  # 숨은 동안(45초 안쪽) 미리 경고·가능
        now[0] = t
        c._tick()
        assert not c._list.isVisible() and not c._warning.isVisible()
    assert played == []
    present[0] = True  # HP 그대로(50) 다시 보임
    now[0] = 1186.0
    c._tick()
    assert played == [1186.0] and c._list.isVisible()
    assert [r[1:] for r in c._list._rows] == [("붕괴의 파동", "가능", True)]
    for t in (1187.0, 1200.0):
        now[0] = t
        c._tick()
    assert played == [1186.0]  # 한 번만


def test_lead_warning_while_hidden_not_shown_late(window, monkeypatch):
    """목록 끈 사람(가운데 경고): 숨은 동안 생긴 노란 미리 경고 글자는 다시 보일 때 늦게 뜨지 않음."""
    w, app, c, fake, now = controller(window, monkeypatch)
    select(w, COLLAPSE)
    c.list_check.setChecked(False)
    present, hp = boss_fight(c, monkeypatch, 50)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1100.0
    c._tick()
    present[0] = False
    for t in (1171.0, 1172.0):  # 가능 10초 전 미리 경고가 생기는 때
        now[0] = t
        c._tick()
    assert not c._warning.isVisible()
    present[0] = True
    now[0] = 1173.0
    c._tick()
    assert not c._warning.isVisible()


def test_ready_while_hidden_then_retry_full_hp_clears_without_sound(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)
    played = sound_on(w, c, monkeypatch, now)
    present, hp = boss_fight(c, monkeypatch, 60)
    fake.values[COLLAPSE] = 1000.0
    now[0] = 1100.0
    c._tick()
    present[0] = False
    for t in (1150.0, 1185.0):  # 45초 안쪽(바 없음 비우기 전)
        now[0] = t
        c._tick()
    assert counting(c)
    present[0], hp[0] = True, 100  # 던전 재시도 — 100%로 다시 보임
    for t in (1186.0, 1186.3, 1187.0):
        now[0] = t
        c._tick()
        assert not c._list.isVisible() and not c._warning.isVisible()
    assert c.board.clocks[COLLAPSE].start is None and played == []


def test_no_boss_region_always_shown(window, monkeypatch):
    w, app, c, fake, now = controller(window, monkeypatch)  # _boss_present_fn → None(보스 영역 없음)
    fake.values[COLLAPSE] = 1000.0
    for t in (1010.0, 1100.0, 1170.0):
        now[0] = t
        c._tick()
        assert c._list.isVisible()
