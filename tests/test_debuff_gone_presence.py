"""보스 체력바가 안 보이는 곳에서 디버프 '사라짐' 알림이 잘못 울리지 않게(사용자 12-23
'보스잡다 패턴으로 다른곳왔을때 보스피통이 안보이면 디버프가 빠진것처럼 알람이 울려').

실제 스크린샷 + 실제 엔진. 보스 신호는 보스 탭과 같은 규칙(0.3초마다 판독, 6틱 유예)으로 흉내 내고, 판독이 늦는 PC도 본다.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest
from fake_bar import show_bar
from test_boss_thread import _tab
from test_debuff_engine import _bar_region, _bar_with_icon, _bases, _noise
from test_navigation import window

from mabinogi_addon import catalog, image_io
from mabinogi_addon.detect import boss_read
from mabinogi_addon.tracker.debuff_engine import DebuffEngine, PresenceSignal

DATA = Path(__file__).resolve().parent / "data"
BOSS = "스크린샷 2026-10-15 213313.png"  # 프라가라흐 물리·마법 걸림
AWAY = ("mabinogi_2026_01_16_220220.png", "mabinogi_2026_07_24_230523.png", "스크린샷 2026-12-19 175828.png",
        "스크린샷 2026-12-23 211531.png", "스크린샷 2026-11-06 233616.png", "스크린샷 2026-11-06 233618.png",
        "스크린샷 2026-11-06 233838.png")


@lru_cache(maxsize=None)
def shot(name):
    image = image_io.imread(DATA / name)
    return image[1195:1283, 1016:1537].copy(), image[1246:1283, 1016:1537].copy()


@lru_cache(maxsize=None)
def catalog_ids():
    items = catalog.load_debuff_catalog(icon_dirs=(catalog.DEFAULT_DEBUFF_ICON_DIR,))
    return tuple(b for b in items if "프라가라흐" in b.name)


class World:
    """0.15초마다 디버프 엔진, period마다 보스 판독(찍은 뒤 lag초 뒤에 결과가 반영됨)."""

    def __init__(self, *, region=True, period=0.3, lag=0.15, extra=0.0):
        items = catalog_ids()
        assert len(items) == 2
        self.e = DebuffEngine(catalog.build_templates(list(items)), [b.id for b in items], gate_mode="auto")
        self.e.set_warn_gone_ids({b.id for b in items})
        self.period, self.lag, self.extra = period, lag, extra
        self.signal = PresenceSignal(False) if region else PresenceSignal()
        self.region, self.t, self.next_read = region, 0.0, 0.0
        self.pending, self.absent, self.gone_at = [], 7, None
        self.e.presence_fn = lambda: self.signal
        self.alerts, self.crosses = [], []

    def run(self, seconds, frame, bar, present):
        for _ in range(round(seconds / 0.15)):
            while self.pending and self.pending[0][0] <= self.t:
                _, shot_at, seen = self.pending.pop(0)
                self.absent = 0 if seen else self.absent + 1
                gone = self.absent > 6
                self.gone_at = (self.gone_at if self.gone_at is not None else self.t) if gone else None
                shown = not gone or self.t - self.gone_at < self.extra
                self.signal = PresenceSignal(shown, seen, shot_at if seen else self.signal.at)
            if self.region and self.t >= self.next_read and not self.pending:
                self.pending.append((self.t + self.lag, self.t, present))
                self.next_read = self.t + self.period
            result = self.e.tick(frame, self.t, True)
            self.alerts += [(round(self.t, 2), a) for a in result.alerts]
            self.crosses += [self.t for x in result.entries if x.gone]
            self.t += 0.15
        return self


def without_icons(frame):
    """체력바는 그대로, 디버프 아이콘 줄만 바닥으로."""
    out = frame.copy()
    out[:48] = np.random.default_rng(3).integers(0, 90, out[:48].shape, dtype=np.uint8)
    return out


@pytest.mark.parametrize("name", AWAY)
def test_away_screens_are_not_a_boss_bar(name):
    """뒤 셋은 바가 두 줄이라 그 자리(아랫줄)는 '고대의 의지' — 화면 전체로 보면 윗줄의 보스를 읽는다(test_boss_read)."""
    found = boss_read.locate(image_io.imread(DATA / name))
    assert (found is not None) == ("2026-11-06" in name)
    assert boss_read.find(shot(BOSS)[1])


@pytest.mark.parametrize("name", AWAY)
@pytest.mark.parametrize("pc", (dict(), dict(lag=1.0, period=1.0), dict(lag=2.7, period=2.7), dict(extra=0.9)),
                         ids=("보통", "판독1초", "판독2.7초", "유예더김"))
def test_no_gone_alert_while_away_or_after_return(name, pc):
    w = World(**pc)
    w.run(9, *shot(BOSS), True)
    w.run(10, *shot(name), False)
    w.run(9, *shot(BOSS), True)
    assert w.alerts == [] and w.crosses == []


@pytest.mark.parametrize("away", (0.6, 1.5, 2.4, 2.7, 2.85, 3.0, 3.3))
def test_short_trip_away_and_back(away):
    """신호가 꺼지기 전(~2초 유예)에 돌아와도 — 디버프가 그대로면 울리지 않음."""
    w = World()
    w.run(6, *shot(BOSS), True)
    w.run(away, *shot(AWAY[0]), False)
    w.run(9, *shot(BOSS), True)
    assert w.alerts == [] and w.crosses == []


@pytest.mark.parametrize("region", (True, False), ids=("보스영역", "영역없음"))
@pytest.mark.parametrize("away", (5, 10))
def test_row_hides_before_bar_then_return_does_not_alert(region, away):
    """재현 2: 디버프 줄이 체력바보다 먼저 사라지고, '애매한' 화면(확실한 바닥도 밝은 띠도 아님)을 거쳐 돌아옴."""
    frame, bar = shot(BOSS)
    vague = np.full_like(frame, 12)
    assert not DebuffEngine._bar_present(vague) and not DebuffEngine._is_background(vague)
    w = World(region=region)
    w.run(6, frame, bar, True)
    w.run(0.3, without_icons(frame), bar, True)
    w.run(away, vague, vague[51:], False)
    w.run(9, frame, bar, True)
    assert w.alerts == [] and w.crosses == []


@pytest.mark.parametrize("region", (True, False), ids=("보스영역", "영역없음"))
def test_real_falloff_alerts_once_after_three_seconds(region):
    frame, bar = shot(BOSS)
    w = World(region=region)
    w.run(6, frame, bar, True)
    fell = w.t
    w.run(12, without_icons(frame), bar, True)
    assert len(w.alerts) == 2 and {a for _t, a in w.alerts} == {b.id for b in catalog_ids()}
    assert all(2.99 <= t - fell <= 3.35 for t, _a in w.alerts), (fell, w.alerts)


def test_real_falloff_with_a_few_missed_reads_still_alerts():
    """이펙트에 %가 잠깐 안 읽혀도(유예 안) 이어서 센다 — 알림이 조금 늦을 뿐 없어지지 않음."""
    frame, bar = shot(BOSS)
    w = World()
    w.run(6, frame, bar, True)
    fell = w.t
    for _ in range(4):
        w.run(0.9, without_icons(frame), bar, True)
        w.run(0.6, without_icons(frame), bar, False)
    w.run(3, without_icons(frame), bar, True)
    assert len(w.alerts) == 2 and all(t - fell <= 6.0 for t, _a in w.alerts)


def test_fell_off_while_away_is_only_shown_as_missing():
    frame, bar = shot(BOSS)
    w = World()
    w.run(6, frame, bar, True)
    w.run(10, *shot(AWAY[0]), False)
    w.run(9, without_icons(frame), bar, True)
    assert w.alerts == [] and w.crosses == []
    assert len(w.e.tick(without_icons(frame), w.t, True).entries) == 2   # '안 걸린 것'
    w.run(3, frame, bar, True)   # 다시 걸었다가 보이는 동안 빠짐 → 알림
    w.run(6, without_icons(frame), bar, True)
    assert len(w.alerts) == 2


@pytest.mark.parametrize("color", ((40, 40, 220), (30, 210, 230), (160, 60, 120)), ids=("빨강", "노랑", "보라"))
def test_bar_colors_keep_alerting(color):
    tpl = _bases()
    e = DebuffEngine(tpl, ["a"])
    e.set_warn_gone_ids({"a"})

    def paint(frame):
        frame[22:40, :] = color
        return frame
    now, alerts = 0.0, []
    e.presence_fn = lambda: PresenceSignal(True, True, now)
    for i in range(40):
        now = i * 0.15
        alerts += e.tick(paint(_bar_with_icon(tpl["a"]) if now < 1.5 else _bar_region()), now).alerts
    assert alerts == ["a"]


def test_red_cross_goes_away_when_boss_bar_disappears():
    tpl = _bases()
    e = DebuffEngine(tpl, ["a"])
    e.set_warn_gone_ids({"a"})
    now, present = 0.0, True
    e.presence_fn = lambda: PresenceSignal(present, present, now)
    for i in range(35):
        now = i * 0.15
        r = e.tick(_bar_with_icon(tpl["a"]) if now < 1.5 else _bar_region(), now)
    assert [x.gone for x in r.entries] == [True]
    present, now = False, now + 0.15
    assert [x.gone for x in e.tick(_bar_region(), now).entries] == [False]


def test_no_boss_region_pending_survives_short_flicker():
    """보스 영역 없는 사람: 띠가 1초 안쪽으로 깜빡이면 예전처럼 이어서 셈."""
    tpl = _bases()
    e = DebuffEngine(tpl, ["a"])
    e.set_warn_gone_ids({"a"})
    alerts = []
    for i in range(40):
        t = i * 0.15
        frame = _bar_with_icon(tpl["a"]) if t < 1.5 else _noise(40, 160) if 2.0 < t < 2.8 else _bar_region()
        alerts += e.tick(frame, t).alerts
    assert alerts == ["a"]


def test_boss_tab_signal(monkeypatch):
    """보스 탭이 내는 신호: 확인 시각 = 찍은 때, 유예 중엔 보임·미확인, 그 뒤 안 보임. 영역 없음·판정 쉼 = 모름."""
    bt, tab = _tab(monkeypatch)
    monkeypatch.setattr(bt.BossTab, "INLINE_JOBS", True)
    monkeypatch.setattr(tab, "_grab_rect", lambda *a: np.zeros((a[-1], 150, 3), np.uint8))
    clock, visible = [100.0], [True]
    monkeypatch.setattr(bt, "monotonic", lambda: clock[0])
    show_bar(tab, lambda: (None, 50) if visible[0] else None)
    tab._bar_absent = 0
    try:
        tab._tick()
        assert tab.presence_signal() == PresenceSignal(True, True, 100.0)
        visible[0] = False
        for i in range(tab._UPCOMING_GONE_FRAMES):
            clock[0] += 0.3
            tab._tick()
            assert tab.presence_signal() == PresenceSignal(True, False, 100.0)
        tab._tick()
        assert tab.presence_signal()[:2] == (False, False)
        tab.set_presence_consumer(lambda: False)
        tab._tick()
        assert tab.presence_signal().present is None
        tab._region = None
        tab._tick()
        assert tab.presence_signal().present is None
    finally:
        tab.shutdown()


def test_main_window_connects_signal_and_wants_presence(window, monkeypatch):
    """'사라짐 경고'를 켠 디버프가 있으면(일반 사용자도) 보스 존재 판정을 돌림 — 추적 안 하는 디버프만 켰으면 아님."""
    from mabinogi_addon.ui import main_window as mw
    w, _app = window
    made = []

    class Source:
        def __getattr__(self, _name):
            return lambda *a, **k: None
    monkeypatch.setattr(mw, "create_live_source", lambda *a, **k: Source())
    monkeypatch.setattr(mw, "_feature_region", lambda key: {"x": 0, "y": 0, "w": 300, "h": 60})
    monkeypatch.setattr(w, "_reload_buff_region", lambda *a: None)
    monkeypatch.setattr(mw.BuffController, "start", lambda self, *a, **k: made.append(1))
    monkeypatch.setattr("mabinogi_addon.setup_state.enabled", lambda *a, **k: True)
    w._closing = w._config_pending_restart = False
    w._start_debuff_tracking()
    e = w._debuff_engine
    assert made and e.presence_fn() is w.boss_tab.presence_signal()
    monkeypatch.setattr(w.stat_bars_tab, "has_active_alert", lambda: False)
    monkeypatch.setattr(w, "_debuff_gate_wants_presence", lambda: False)
    monkeypatch.setattr(w.buff_tab.party_alert, "wants_boss_presence", lambda: False)
    monkeypatch.setattr(w.debuff_tab.cooldown, "wants_boss_presence", lambda: False)
    for tools in ("blackbox_tools", "character_tools"):
        if getattr(w, tools, None) is not None:
            monkeypatch.setattr(getattr(w, tools), "wants_boss_presence", lambda: False, raising=False)
    e.set_warn_gone_ids(set())
    assert w.boss_tab._presence_wanted_fn() == (e.gate_mode in ("auto", "percent"))   # 보스 유무 판정도 이 신호를 쓴다
    e._gate_mode = "off"
    assert not w.boss_tab._presence_wanted_fn()
    e.set_warn_gone_ids({"없는 디버프"})
    assert not w.boss_tab._presence_wanted_fn()
    e.set_warn_gone_ids({next(iter(e._templates))})
    assert w.boss_tab._presence_wanted_fn()
