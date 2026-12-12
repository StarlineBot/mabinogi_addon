"""에린 시각(기획 12-02 — docs/pet-game-awareness-spec.md 1절, 알파: 계산만, 보정 없음) + 게임 위 정보 '에린 시각' 항목."""
from __future__ import annotations

import datetime as dt
import os
from types import SimpleNamespace as NS

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mabinogi_addon import erinn_time as et
from mabinogi_addon.ui import optimization_controller as oc

# 촬영 시각(KST, tests/data/mabinogi_2026_10_30_*.png 파일 이름) → 화면 에린 시계(10분 단위 내림), 기획 12-02 검증
SHOTS = [("21:35:20", "23:30"), ("21:39:27", "02:10"), ("21:39:42", "02:20"), ("21:40:16", "02:40"),
         ("21:40:51", "03:10"), ("21:46:48", "07:10")]


def _epoch(kst: str) -> float:
    return dt.datetime.fromisoformat(f"2026-10-30T{kst}+09:00").timestamp()


def _floor10(epoch: float) -> str:
    hour, minute = et.erinn_hm(epoch, offset=0)   # 10-30 스크린샷 = 보정 전 기준 자료(그땐 보정 0에서 맞았음)
    return f"{hour:02d}:{minute // 10 * 10:02d}"


@pytest.mark.parametrize("kst,screen", SHOTS)
def test_matches_screen_clock_within_pc_clock_error(kst, screen):
    """계산(10분 내림)이 화면 시계와 같음 — PC 시계 오차를 현실 2초까지 둠. 21:40:16은 계산 2:50:40으로 2:50을 넘긴 지 41초
    (현실 약 1초) 뒤라, PC 시계가 게임보다 1초쯤 빠르면 화면은 2:40(11-04 사례처럼 몇 초 차이 — 알파는 보정 없음)."""
    epoch = _epoch(kst)
    assert screen in {_floor10(epoch - lag) for lag in (0, 1, 2)}, (kst, _floor10(epoch), screen)


def test_five_of_six_match_exactly_and_boundary_case():
    exact = [kst for kst, screen in SHOTS if _floor10(_epoch(kst)) == screen]
    assert len(exact) == 5 and "21:40:16" not in exact
    assert et.erinn_hm(_epoch("21:40:16"), offset=0) == (2, 50) and _floor10(_epoch("21:40:16") - 2) == "02:40"


def test_independent_of_pc_timezone(monkeypatch):
    """한국 시각은 UTC에서 바로 계산(PC 시간대·TZ와 무관)."""
    epoch = _epoch("21:35:20")
    before = et.erinn_hm(epoch, offset=0)
    monkeypatch.setenv("TZ", "America/New_York")
    import time
    if hasattr(time, "tzset"):
        time.tzset()
    assert et.erinn_hm(epoch, offset=0) == before == (23, 33)


def test_day_is_2160_real_seconds_and_night():
    epoch = _epoch("21:35:20")
    assert et.erinn_hm(epoch) == et.erinn_hm(epoch + 2160)
    assert et.erinn_hm(epoch + 90) != et.erinn_hm(epoch)          # 현실 90초 = 에린 1시간
    assert et.is_night(19) and et.is_night(23) and et.is_night(0) and et.is_night(6)   # 에린 밤 19:00~07:00(사용자 12-12)
    assert not et.is_night(7) and not et.is_night(12) and not et.is_night(18)
    assert et.erinn_text(epoch - et.ERINN_OFFSET_SECONDS) == "23:33"  # 분까지, 10분 내림 안 함


def test_not_shown_in_game_overlay_even_if_saved():
    """사용자 12-02 (나): 게임 위 정보에 에린 시각 항목 없음 — 계산·밤 판정만 앱 안에(나중에 캐릭터 대사 낮밤용). 게임 기준이 밀리면
    앱이 스스로 알 수 없어 숫자 표시는 틀린 채로 보이기 때문. 예전에 erinn=True로 저장돼 있어도 무시."""
    assert "erinn" not in oc.OVERLAY_ITEMS
    fake = NS(_metrics={**{key: False for key in oc.OVERLAY_ITEMS}, "fps": True, "erinn": True})
    assert [i[0] for i in oc.OptimizationController.overlay_items(fake, 60, {})] == ["FPS"]
    saved = {"erinn": True, "fps": True}
    assert "erinn" not in {key: (saved[key] if type(saved.get(key)) is bool else key == "fps") for key in oc.OVERLAY_ITEMS}


def test_offset_matches_user_measurement_12_02():
    """사용자 실측(12-02): 보정 없이 계산하면 게임보다 에린 30분(현실 45초) 늦음 — ① 앱(보정 전) 8:30일 때 게임 9:00
    ④ 현실 09:54:18에 게임 12:40·앱(보정 전) 12:12. 그날은 보정 45초를 더하면 게임과 맞았음(그날 자료 — 12-12부터 기본 0초)."""
    shot = dt.datetime.fromisoformat("2026-12-02T09:54:18+09:00").timestamp()
    assert et.erinn_hm(shot, offset=0) == (12, 12)
    hour, minute = et.erinn_hm(shot, offset=45)
    assert hour == 12 and 40 <= minute < 50                         # 게임 12:40(10분 단위)
    start = dt.datetime.fromisoformat("2026-12-02T09:00:00+09:00").timestamp()
    at = next(start + s for s in range(2160) if et.erinn_hm(start + s, offset=0) == (8, 30))
    assert et.erinn_hm(at, offset=45) == (9, 0)                     # 앱 8:30 → 게임 9:00


def test_default_offset_is_zero_since_12_12():
    """사용자 실측(12-12, 0.72.1 후보): 제작자 보정 −30분(= 기본 45초를 뺀 것)이 게임과 맞음 → 기본 0초."""
    assert et.ERINN_OFFSET_SECONDS == 0
    et.set_user_minutes(0)
    assert et.offset_seconds() == 0


@pytest.mark.parametrize("hm,night", [((18, 59), False), ((19, 0), True), ((6, 59), True), ((7, 0), False)])
def test_night_boundaries_19_to_7(hm, night):
    t = et.next_real_time(hm[0] * 60 + hm[1], _epoch("21:35:20"), offset=0) + 0.01
    assert et.erinn_hm(t, offset=0) == hm and et.is_night(et.erinn_hm(t, offset=0)[0]) is night


def test_saved_user_offset_reset_once():
    """기본 0초로 바꾼 버전: 저장된 보정(제작자 −30)을 한 번 0으로 — 그 뒤 다시 맞춘 값은 그대로."""
    from mabinogi_addon import config
    config.save_alarms(erinn_offset=-30)
    assert config.reset_erinn_offset_once() is True
    assert config.load_alarms()["erinnOffsetMinutes"] == 0
    config.save_alarms(erinn_offset=20)
    assert config.reset_erinn_offset_once() is False
    assert config.load_alarms()["erinnOffsetMinutes"] == 20
