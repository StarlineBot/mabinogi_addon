"""에린 알람(docs/alarm-spec.md 6절 — 기획 12-12, 같은 날 모두 공개): 다음 울림 계산·보정·한 번/매번·미리 알림·누구에게나."""
from __future__ import annotations

import datetime as dt
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from mabinogi_addon import alarm as m
from mabinogi_addon import config, erinn_time, feature_access

KST = dt.timezone(dt.timedelta(hours=9))
T0 = dt.datetime(2026, 12, 12, 14, 0, 0, tzinfo=KST).timestamp()


@pytest.fixture(autouse=True)
def _reset_offset():
    erinn_time.set_user_minutes(0)
    yield
    erinn_time.set_user_minutes(0)


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def _erinn_at(t, offset=None):
    return erinn_time.erinn_hm(t + 0.001, offset)


@pytest.mark.parametrize("minutes", [0, 30, -180, 180])
def test_next_ring_is_when_erinn_clock_shows_target(minutes):
    """다음 울림 현실 시각에 앱 에린 시계가 그 시각(보정 0·+30분 등), 그 직전은 아님. 매번 = 현실 2160초 간격."""
    erinn_time.set_user_minutes(minutes)
    a = m.new_erinn_alarm(18, 0, repeat="every")
    t = m.next_time(a, T0)
    assert T0 < t <= T0 + 2160
    assert _erinn_at(t) == (18, 0) and erinn_time.erinn_hm(t - 0.01) == (17, 59)
    assert m.next_time(a, t) == pytest.approx(t + 2160)


def test_offset_30_minutes_moves_ring_45_seconds_earlier():
    a = m.new_erinn_alarm(6, 30)
    base = m.next_time(a, T0)
    erinn_time.set_user_minutes(30)
    assert m.next_time(a, T0) == pytest.approx(base - 45) or m.next_time(a, T0) == pytest.approx(base - 45 + 2160)
    assert erinn_time.offset_seconds() == erinn_time.ERINN_OFFSET_SECONDS + 45


def test_offset_applies_to_night_judgement():
    """보정은 erinn_hm 기본값(캐릭터 밤 대사·게임 위 에린 시각)에도 더해짐."""
    t = m.next_time(m.new_erinn_alarm(18, 40), T0)   # 보정 0에서 에린 18:40(밤은 19:00부터, 12-12)
    assert not erinn_time.is_night(erinn_time.erinn_hm(t + 0.001)[0])
    erinn_time.set_user_minutes(30)
    assert erinn_time.erinn_hm(t + 0.001) == (19, 10) and erinn_time.is_night(erinn_time.erinn_hm(t + 0.001)[0])
    erinn_time.set_user_minutes(999)
    assert erinn_time.user_minutes() == 180


def test_once_and_every_and_pre():
    clock = m.AlarmClock([])
    once = m.new_erinn_alarm(18, 0, name="밤", repeat="once", pre=60)
    every = m.new_erinn_alarm(18, 0, repeat="every", pre=120)
    clock.alarms = [once, every]
    t = m.next_time(once, T0)
    clock.start(t - 200)
    fires, _ = clock.check(t - 170)   # 에린 2시간 전 = 현실 180초 전
    assert [(f.kind, f.alarm) for f in fires] == [("pre", every)] and fires[0].target == pytest.approx(t)
    fires, _ = clock.check(t - 80)    # 에린 1시간 전 = 현실 90초 전
    assert [(f.kind, f.alarm) for f in fires] == [("pre", once)]
    assert m.notice_text(fires[0]) == "에린 1시간 뒤 · 밤  에린 18:00"
    fires, changed = clock.check(t + 0.5)
    assert [f.alarm.id for f in fires if f.kind == "time"] in ([once.id, every.id], [every.id, once.id]) and changed
    assert not once.enabled and every.enabled and once in clock.alarms
    assert m.notice_text(next(f for f in fires if f.alarm is once)) == "에린 18:00  밤"
    clock.check(t + 30)
    fires, _ = clock.check(t + 2160 + 0.5)   # 다음 에린 하루 — 매번만
    assert [(f.kind, f.alarm) for f in fires if f.kind == "time"] == [("time", every)]


def test_erinn_alarm_rings_and_shows_in_status_for_everyone():
    """12-12 모두 공개 — 제작자 판정 없이 울리고 다가오는 알람·상태 줄에 나옴."""
    a = m.new_erinn_alarm(18, 0, name="밤", repeat="every")
    clock = m.AlarmClock([a])
    t = m.next_time(a, T0)
    clock.start(t - 10)
    assert clock.upcoming(t - 5)[0][1] is a
    assert m.status_text(clock, t - 5) == f"다음 알람 {m.clock_text(t)} 에린 밤"
    fires, _ = clock.check(t + 1)
    assert [(f.kind, f.alarm.id) for f in fires] == [("time", a.id)]


def test_dict_round_trip_and_bad_values():
    a = m.new_erinn_alarm(7, 30, name="x", repeat="every", pre=120)
    assert m.Alarm.from_dict(a.to_dict()) == a
    assert m.Alarm.from_dict({"kind": "erinn", "hour": 25, "minute": 0}) is None
    assert m.Alarm.from_dict({"kind": "erinn", "hour": "a", "minute": 0}) is None
    b = m.Alarm.from_dict({"kind": "erinn", "hour": 1, "minute": 2, "repeat": "daily", "pre": 5})
    assert (b.repeat, b.pre) == ("once", 0)


def test_config_offset_clamped_and_saved():
    config.save_alarms(erinn_offset=95)
    assert config.load_alarms()["erinnOffsetMinutes"] == 90
    config.save_alarms(erinn_offset=-999)
    assert config.load_alarms()["erinnOffsetMinutes"] == -180


def _tab(now, events):
    from mabinogi_addon.ui.alarm_tab import AlarmTab
    return AlarmTab(None, now=lambda: now[0], game_hwnd=lambda: 0,
                    toast=lambda title, body: events.append((title, body)), sound=lambda kind: events.append(kind))


@pytest.mark.parametrize("creator", [False, True])
def test_tab_shows_erinn_for_everyone_and_rings(app, monkeypatch, creator):
    """제작자가 아니어도(로그인 안 함 포함) 에린 줄·보정 칸·'에린 시각' 고르기·에린 알람 목록이 보이고 울림(12-12 공개)."""
    monkeypatch.setattr(feature_access, "is_creator", lambda: creator)
    now, events = [T0], []
    tab = _tab(now, events)
    try:
        assert not tab.erinn_row.isHidden() and not tab.mode.buttons["erinn"].isHidden()
        tab._on_mode("erinn")
        tab.erinn_edit.setValue(18 * 60)
        tab.erinn_repeat.setCurrentIndex(1)
        tab.erinn_name.setText("밤")
        tab._add_erinn()
        a = next(x for x in tab.clock.alarms if x.kind == "erinn")
        assert config.load_alarms()["items"][0]["kind"] == "erinn"
        row = next(r for r in tab._rows if r[0] is a)
        t = m.next_time(a, T0)
        assert row[1].text() == "에린 18:00 · 매번 · 밤" and row[2].text().startswith(f"다음 현실 {m.clock_text(t)}")
        now[0] = T0 + 1
        tab.tick()
        assert tab.erinn_clock.text() == "에린 {:02d}:{:02d}".format(*erinn_time.erinn_hm(T0 + 1))
        tab.erinn_offset.setValue(30)
        assert config.load_alarms()["erinnOffsetMinutes"] == 30 and erinn_time.user_minutes() == 30
        assert tab.erinn_clock.text() == "에린 {:02d}:{:02d}".format(*erinn_time.erinn_hm(T0 + 1))
        t = m.next_time(a, now[0])
        now[0] = t - 0.5
        tab.tick()
        now[0] = t + 0.5
        tab.tick()
        assert events[-1] == ("에린 알람", "에린 18:00  밤")
        # 로그인이 바뀌어도(제작자 여부와 무관) 그대로 보이고 다음 에린 하루에도 울림
        monkeypatch.setattr(feature_access, "is_creator", lambda: not creator)
        n = len(events)
        now[0] = t + 2160 - 0.5
        tab.tick()
        assert tab.overlay_lines(now[0])[0][1] == "에린 밤"
        now[0] = t + 2160 + 0.5
        tab.tick()
        assert not tab.erinn_row.isHidden() and any(r[0] is a for r in tab._rows)
        assert events[n:] == ["time", ("에린 알람", "에린 18:00  밤")]
    finally:
        tab.shutdown()
        tab.deleteLater()


def test_offset_box_typing_rounds_to_10(app):
    from mabinogi_addon.ui.alarm_tab import OffsetBox
    box = OffsetBox(0)
    assert box.textFromValue(30) == "+30분" and box.textFromValue(0) == "0분" and box.textFromValue(-60) == "-60분"
    assert box.valueFromText("25") == 30 and box.valueFromText("-14") == -10 and box.valueFromText("400") == 180
    box.stepBy(1)
    assert box.value() == 30
