"""붕괴의 파동 쿨다운 알림 — 제작자 전용(docs/collapse-cooldown-spec.md, 기획 12-16)."""

from pathlib import Path

import pytest

from mabinogi_addon import catalog, config, feature_access, image_io
from mabinogi_addon.tracker.debuff_cooldown import (COLLAPSE, DEFAULT_ITEMS, CooldownClock, CooldownItem,
                                                    clamp_item)
from mabinogi_addon.tracker.debuff_engine import DebuffEngine
from test_navigation import window

DATA = Path(__file__).resolve().parent / "data"
WITH = "스크린샷 2026-10-16 213830.png"  # 보스 디버프 줄에 붕괴의 파동 있음
WITH_MANY = "스크린샷 2026-10-16 213733.png"  # 여러 디버프 사이에 붕괴의 파동
WITHOUT = "스크린샷 2026-10-25 150822.png"  # 디버프 줄에 붕괴 없음


def row(name):
    return image_io.imread(DATA / name)[1200:1240, 1000:1330]


def engine():
    cat = [b for b in catalog.load_debuff_catalog(icon_dirs=(catalog.DEFAULT_DEBUFF_ICON_DIR,)) if b.id == COLLAPSE]
    # 표시 목록(order)은 비워 둠 — 디버프 목록에서 꺼 둬도 매칭만으로 센다
    return DebuffEngine(catalog.build_templates(cat), [])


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
    for t in (7.0, 7.15, 7.3, 7.45):  # 다시 걸림(다른 세바 등) → 마지막 걸림 기준
        e.tick(present, t)
    assert e.onset(COLLAPSE) == 7.0


def test_texts_follow_injected_clock_and_warn_once():
    clock = CooldownClock(DEFAULT_ITEMS[0])
    assert clock.observe(None, 0).phase == "idle"
    s = clock.observe(100.0, 100.0)
    assert clock.countdown_text(s) == "다음 붕괴 03:00" and clock.warning_text(s) is None
    s = clock.observe(100.0, 113.2)
    assert clock.countdown_text(s) == "다음 붕괴 02:47"
    s = clock.observe(100.0, 270.0)
    assert s.phase == "warning" and s.warn_now
    assert clock.warning_text(s) == "붕괴 가능 10초 전" and clock.countdown_text(s) == "다음 붕괴 00:10"
    assert not clock.observe(100.0, 271.0).warn_now  # 소리는 한 번
    for t in (280.0, 400.0, 2000.0):  # 다 참 → 다음 붕괴가 걸릴 때까지 계속
        s = clock.observe(100.0, t)
        assert s.phase == "ready" and clock.warning_text(s) == "붕괴 가능" and clock.countdown_text(s) is None
    s = clock.observe(2001.0, 2001.0)  # 새로 걸림 → 다시 셈
    assert s.phase == "running" and clock.countdown_text(s) == "다음 붕괴 03:00"
    assert clock.observe(2001.0, 2171.0).warn_now


@pytest.mark.parametrize("offset,expected", [(0, "02:50"), (3, "02:47"), (-4, "02:54")])
def test_offset_shifts_start(offset, expected):
    clock = CooldownClock(CooldownItem(COLLAPSE, "붕괴", offset=offset))
    assert clock.countdown_text(clock.observe(50.0, 60.0)) == f"다음 붕괴 {expected}"


def test_lead_and_cooldown_settings_and_clamp():
    clock = CooldownClock(clamp_item(DEFAULT_ITEMS[0], {"cooldown": 60, "lead": 5, "offset": 2}))
    s = clock.observe(0.0, 53.5)  # 시작 −2초(보정) → 남은 4.5초
    assert s.phase == "warning" and clock.warning_text(s) == "붕괴 가능 5초 전"
    bad = clamp_item(DEFAULT_ITEMS[0], {"cooldown": 5, "lead": "x", "offset": 99})
    assert (bad.cooldown, bad.lead, bad.offset) == (180, 10, 0)


# ---- 화면(제작자 전용) ----

class FakeEngine:
    def __init__(self):
        self.value = None
        self.calls = 0

    def tracks(self, bid):
        return bid == COLLAPSE

    def onset(self, bid):
        self.calls += 1
        return self.value


def creator(monkeypatch, on=True):
    user = {'id': feature_access.CREATOR_DISCORD_ID, 'tier': 'creator'} if on else {'id': '1', 'tier': 'user'}
    monkeypatch.setattr(config, 'load_discord_user', lambda: user)


def section(window, monkeypatch, *, is_creator=True):
    w, app = window
    creator(monkeypatch, is_creator)
    s = w.boss_tab.collapse_cooldown
    s.login_refresh()
    fake = FakeEngine()
    now = [1000.0]
    s._engine_fn = lambda: fake
    s._now = lambda: now[0]
    monkeypatch.setattr(s._watcher, 'is_game_active', lambda: True)
    return w, app, s, fake, now


def test_non_creator_has_no_tab_and_no_detection(window, monkeypatch):
    w, app, s, fake, now = section(window, monkeypatch, is_creator=False)
    s._tick()
    assert not w.boss_tab.pattern_tabs.isTabVisible(2)
    assert fake.calls == 0 and not s._countdown.isVisible() and not s._warning.isVisible()
    assert w._debuff_cooldown_ids() == []


def test_creator_tab_and_live_overlays(window, monkeypatch):
    w, app, s, fake, now = section(window, monkeypatch)
    assert w.boss_tab.pattern_tabs.isTabVisible(2) and w.boss_tab.pattern_tabs.tabText(2) == "붕괴의 파동"
    assert w._debuff_cooldown_ids() == [COLLAPSE]
    s._tick()
    assert "대기" in s.state.text() and not s._countdown.isVisible()
    fake.value = 1000.0
    now[0] = 1013.2
    s._tick()
    assert s._countdown.isVisible() and s._countdown._text == "다음 붕괴 02:47"
    now[0] = 1175.0
    s._tick()
    assert s._warning.isVisible() and s._warning._text == "붕괴 가능 10초 전"
    now[0] = 1190.0
    s._tick()
    assert s._warning._text == "붕괴 가능" and "붕괴 가능" in s.state.text()


def test_missing_sound_file_is_silent(window, monkeypatch, tmp_path):
    w, app, s, fake, now = section(window, monkeypatch)
    monkeypatch.setattr(s, '_sound_path', lambda: tmp_path / "붕괴 알림.mp3")
    s.sound.setChecked(True)
    s._preview()  # 미리보기도 오류 없이 글자만
    assert s._warning._text == "붕괴 가능 10초 전" and s._notifier is None
    fake.value = 1000.0
    now[0] = 1171.0
    s._tick()
    assert s._warning._text == "붕괴 가능 10초 전" and s._notifier is None


def test_times_are_saved_and_applied(window, monkeypatch):
    w, app, s, fake, now = section(window, monkeypatch)
    s.cooldown_spin.setValue(120)
    s.offset_spin.setValue(-2)
    saved = config._read_local_config()["debuffCooldown"]["items"][COLLAPSE]
    assert saved == {"cooldown": 120, "lead": 10, "offset": -2}
    fake.value = 1000.0
    now[0] = 1010.0
    s._tick()
    assert s._countdown._text == "다음 붕괴 01:52"
    s.lead_spin.setValue(15)
    assert "15초 전에 알려요" in s.header.description.text()


def test_boss_gone_hides_then_resets(window, monkeypatch):
    w, app, s, fake, now = section(window, monkeypatch)
    present = [True]
    s._boss_present_fn = lambda: present[0]
    fake.value = 1000.0
    now[0] = 1010.0
    s._tick()
    assert s._countdown.isVisible()
    present[0] = False
    now[0] = 1011.0
    s._tick()
    assert not s._countdown.isVisible() and s.clock.start is not None
    now[0] = 1027.0
    s._tick()
    assert s.clock.start is None


def test_missing_template_requests_tracking_once(window, monkeypatch):
    w, app, s, fake, now = section(window, monkeypatch)
    monkeypatch.setattr(fake, 'tracks', lambda bid: False)
    asked = []
    s.tracking_needed.connect(lambda: asked.append(1))
    s._requested_for = None
    for _ in range(3):
        s._tick()
    assert asked == [1]
