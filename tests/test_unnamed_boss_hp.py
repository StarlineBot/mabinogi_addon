"""이름 없는(미등록) 보스에서도 이전 던전 쿨다운이 비워지게(사용자 12-23 '이름없는 보스 잡는데 쿨이 초기화 안되어있음').

보스 탭의 프레임 반영(_apply_frame)과 쿨다운 알림의 틱(_tick)을 실제 코드로 0.3초마다 함께 돌린다.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget
from test_boss_thread import _tab, _Watcher
from test_debuff_cooldown import controller, counting
from test_navigation import window

from mabinogi_addon import image_io
from mabinogi_addon.tracker.debuff_cooldown import COLLAPSE
from mabinogi_addon.ui.boss_tab import BossTab
from mabinogi_addon.ui.debuff_tab import DebuffTab

NAMED = "lenen_miir"
DATA = Path(__file__).resolve().parent / "data"


class Fight:
    def __init__(self, window, monkeypatch, *, overlay=False):
        self.w, _app, self.c, self.fake, self.now = controller(window, monkeypatch)
        self.b, self.overlay, self.played = self.w.boss_tab, overlay, []
        self.c._boss_present_fn = None  # 보스 탭의 실제 신호를 씀
        self.b._timer.stop()
        monkeypatch.setattr(self.b, "has_region", lambda: True)
        monkeypatch.setattr(self.b, "_presence_wanted", lambda: True)
        monkeypatch.setattr(self.b, "_play", lambda *a, **k: None)
        monkeypatch.setattr(self.c, "_play", lambda *a, **k: self.played.append(1))

    def frame(self, hp=None, named=False, rule=None):
        """한 틱 — hp None = 바 없음."""
        out = dict(frame=np.zeros((36, 150, 3), np.uint8), boss_id=NAMED if named and hp is not None else None,
                   raw_hp=hp if named else None, bar=None if named and hp is not None else hp is not None, steps={})
        if not named:
            out["bar_pct"] = hp
        if self.overlay:
            out["overlay"] = {"value": None if rule else hp, "frac": None, "boss": out["boss_id"], "seen": hp is not None,
                              "raw": hp, "rule": rule}
        self.now[0] += 0.3
        self.b._apply_frame(out, {})
        self.c._tick()

    def run(self, hp, seconds, named=False, **k):
        for _ in range(round(seconds / 0.3)):
            self.frame(hp, named, **k)

    def collapse(self):
        self.fake.values[COLLAPSE] = self.now[0]


class SmallWindow(QWidget):
    """쿨다운 알림이 창에서 찾아 쓰는 것(보스 탭·디버프 탭·감시)만 있는 창 — 경우의 수가 많은 테스트가 메인 창 전체를 매번 만들지 않게.
    메인 창의 실제 연결은 이 파일의 나머지 테스트(window)가 같은 흐름으로 본다."""

    def __init__(self):
        super().__init__()
        self._watcher = _Watcher()
        self.boss_tab, self.debuff_tab = BossTab(self._watcher), DebuffTab()
        box = QVBoxLayout(self)
        box.addWidget(self.boss_tab)
        box.addWidget(self.debuff_tab)
        self.boss_tab.set_bar_hp_consumer(self.debuff_tab.cooldown.wants_boss_presence)


@pytest.fixture
def small_window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    w = SmallWindow()
    w.show()
    for timer in w.findChildren(QTimer):
        timer.stop()
    yield w, app
    w.debuff_tab.cooldown.shutdown()
    w.boss_tab.shutdown()


@pytest.fixture(params=(False, True), ids=("오버레이끔", "오버레이켬"))
def small_fight(request, small_window, monkeypatch):
    return Fight(small_window, monkeypatch, overlay=request.param)


@pytest.fixture(params=(False, True), ids=("오버레이끔", "오버레이켬"))
def fight(request, window, monkeypatch):
    return Fight(window, monkeypatch, overlay=request.param)


@pytest.mark.parametrize("first,then", [(True, False), (False, True), (False, False), (True, True)],
                         ids=("등록-미등록", "미등록-등록", "미등록-미등록", "등록-등록"))
@pytest.mark.parametrize("last", (0, 2, 8))
@pytest.mark.parametrize("gap", (3, 10, 20, 40))
def test_new_boss_at_full_hp_clears_old_cooldown(small_fight, first, then, last, gap):
    f = small_fight
    f.run(60, 3, first)
    f.collapse()
    f.run(60, 6, first)
    assert counting(f.c)
    f.run(last, 1.5, first)
    f.run(None, gap)
    f.run(100, 3, then)   # 새 보스
    assert not counting(f.c) and not f.c._list.isVisible() and f.played == []
    f.collapse()   # 새 보스에 새로 걸림 → 정상으로 셈
    f.run(100, 3, then)
    f.run(95, 3, then)
    assert counting(f.c) and f.played == []


@pytest.mark.parametrize("first", (True, False))
@pytest.mark.parametrize("then", (True, False))
@pytest.mark.parametrize("last", (8, 30))
@pytest.mark.parametrize("full,gap", ((0, 20), (1, 3), (2, 20), (5, 20)))
def test_new_boss_first_read_below_full_clears(small_window, monkeypatch, first, then, last, full, gap):
    """100%로 보인 시간이 짧아도(0~1.5초) 바로 비움 — 99.99%도 99로 읽힘(QA 12-23)."""
    f = Fight(small_window, monkeypatch)
    f.run(60, 3, first)
    f.collapse()
    f.run(60, 3, first)
    f.run(last, 1.5, first)
    f.run(None, gap)
    for i in range(12):
        f.frame(100 if i < full else int(99.99 - (i - full) * 0.15), then)
    assert not counting(f.c) and f.played == []
    f.collapse()
    f.run(97, 3, then)
    assert counting(f.c)


@pytest.mark.parametrize("named", (True, False))
@pytest.mark.parametrize("before,after", ((40, 40), (40, 37), (40, 46), (40, 60)))
@pytest.mark.parametrize("gap", (3, 20))
def test_same_boss_back_at_similar_hp_keeps(small_window, monkeypatch, named, before, after, gap):
    """패턴으로 사라졌다 같은·조금 낮은·20%p까지 회복된 HP로 돌아오면 유지."""
    f = Fight(small_window, monkeypatch)
    f.run(before, 3, named)
    f.collapse()
    f.run(before, 3, named)
    f.run(None, gap)
    f.run(after, 6, named)
    assert counting(f.c)


def test_rise_while_bar_stays_is_ignored(fight):
    f = fight
    f.run(30, 3)
    f.collapse()
    f.run(30, 3)
    f.run(80, 3)   # 오래 이어진 오독 — 바가 사라진 적 없음
    f.run(30, 3)
    assert counting(f.c)


@pytest.mark.parametrize("delay,kept", ((0.3, False), (1.5, True)))
def test_collapse_on_new_boss_around_the_clear(window, monkeypatch, delay, kept):
    """새 보스 HP가 확정되기 전(바가 나타나고 0.9초 안)에 건 붕괴는 앞 기록과 함께 지워지고, 그 뒤 건 것은 센다."""
    f = Fight(window, monkeypatch)
    f.run(60, 3)
    f.collapse()
    f.run(8, 3)
    f.run(None, 20)
    f.run(99, delay)
    f.collapse()
    f.run(99, 3)
    assert counting(f.c) is kept


@pytest.mark.parametrize("named", (True, False))
def test_pattern_gap_with_same_hp_keeps_counting(fight, named):
    f = fight
    f.run(60, 3, named)
    f.collapse()
    f.run(60, 3, named)
    f.run(None, 20)
    f.run(60, 6, named)
    f.run(58, 3, named)
    assert counting(f.c)


def test_collapse_applied_at_full_hp_survives_misreads_of_100(fight):
    """'100.00'을 10으로 읽는 화면(docs/status.md) — 1~2틱은 확정 안 됨, 3틱 넘게 이어져 확정돼도 바가 계속 보였으면 새 보스가 아님."""
    f = fight
    f.run(100, 3)
    f.collapse()
    for wrong in (1, 2, 3, 6):
        for _ in range(wrong):
            f.frame(10)
        f.run(100, 3)
        assert counting(f.c), wrong
    f.run(None, 9)   # 패턴으로 잠깐 사라졌다 돌아온 뒤
    f.run(97, 3)
    assert counting(f.c)


def test_misreads_during_unnamed_fight_keep_counting(fight):
    f = fight
    f.run(60, 3)
    f.collapse()
    f.run(60, 3)
    for wrong in (100, 19, 1, 0):
        for _ in range(2):
            f.frame(wrong)
        f.run(59, 1.5)
        assert counting(f.c), wrong
    for _ in range(5):   # 100이 오래 이어져도 바가 사라진 적이 없으면 유지
        f.frame(100)
    f.run(58, 3)
    assert counting(f.c)


def test_dead_unnamed_boss_clears_five_seconds_after_bar_gone(fight):
    f = fight
    f.run(40, 3)
    f.collapse()
    f.run(40, 3)
    f.run(2, 1.5)
    f.run(None, 1.8 + 4.5)   # 바 없음 확정(~2초)까지 + 5초 전
    assert counting(f.c)
    f.run(None, 1.5)
    assert not counting(f.c)


def test_named_boss_hp_does_not_leak_into_unnamed_one(fight):
    """등록 보스 값(stable_hp)은 ~18초 남아 있지만, 새로 나타난 이름 없는 보스의 HP는 아님. 패턴 알림 쪽 값은 그대로."""
    f, b = fight, fight.b
    f.run(8, 3, True)
    assert b.bar_hp() == b.stable_hp() == 8 and b.bar_registered()
    f.run(None, 3)
    assert b.bar_hp() is None and b.stable_hp() == 8 and not b.bar_registered()
    f.frame(100)
    assert b.bar_hp() is None and b.stable_hp() == 8 and not b.bar_registered()   # 아직 확정 전
    f.run(100, 0.9)
    assert b.bar_hp() == 100 and b.stable_hp() == 8


def test_overlay_rejected_value_is_not_boss_hp(window, monkeypatch):
    """오버레이가 '보스바 값 아님'(얇은 일반 체력바 등)으로 거른 숫자는 쓰지 않음."""
    f = Fight(window, monkeypatch, overlay=True)
    f.run(100, 3, rule="height")
    assert f.b.is_boss_present() and f.b.bar_hp() is None


def test_party_alert_uses_the_same_value(window, monkeypatch):
    f = Fight(window, monkeypatch)
    f.run(37, 3)
    assert f.w.buff_tab.party_alert._boss_hp() == f.c._boss_hp() == f.b.bar_hp() == 37
    assert f.b._bar_hp_wanted_fn() == bool(f.c.wants_boss_presence() or f.w.buff_tab.party_alert.wants_boss_presence())
    monkeypatch.setattr(f.c, "wants_boss_presence", lambda: True)
    assert f.b._bar_hp_wanted_fn() is True   # main_window가 연결해 둠


@pytest.mark.parametrize("wanted", (True, False))
def test_unnamed_percent_comes_from_the_same_single_check(monkeypatch, wanted):
    """쿨다운을 세는 중이면 존재 확인 한 번에서 %까지 받는다(판독 횟수 그대로). 아니면 예전 확인만."""
    bt, tab = _tab(monkeypatch)
    monkeypatch.setattr(bt.BossTab, "INLINE_JOBS", True)
    monkeypatch.setattr(tab, "_grab_rect", lambda *a: np.zeros((a[-1], 150, 3), np.uint8))
    monkeypatch.setattr(bt, "identify", lambda *a, **k: None)
    calls = {"percent": 0, "visible": 0}

    def count(key, value):
        calls[key] += 1
        return value
    monkeypatch.setattr(tab, "_boss_bar_percent", lambda frame: count("percent", 64))
    monkeypatch.setattr(tab, "_boss_bar_visible", lambda frame: count("visible", True))
    tab.set_bar_hp_consumer(lambda: wanted)
    tab._bar_absent = 0
    try:
        for _ in range(4):
            tab._tick()
        assert tab.is_boss_present()
        assert calls == ({"percent": 4, "visible": 0} if wanted else {"percent": 0, "visible": 4})
        assert tab.bar_hp() == (64 if wanted else None) and tab.stable_hp() is None
    finally:
        tab.shutdown()


def test_percent_check_agrees_with_presence_check_on_real_bars(monkeypatch):
    _bt, tab = _tab(monkeypatch)
    seen = 0
    try:
        for path in sorted((DATA).glob("스크린샷 2026-10-1*.png")):
            shot = image_io.imread(path)
            if shot is None or shot.shape[:2] != (1440, 2560):
                continue
            bar = shot[1246:1283, 1016:1537]
            visible, percent = tab._boss_bar_visible(bar), tab._boss_bar_percent(bar)
            assert visible == (percent is not None), path.name
            seen += visible
        assert seen >= 3
    finally:
        tab.shutdown()
