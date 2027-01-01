"""앞자리만 남은 판독(17.48 → 1, 55 → 5, 100 → 10)은 오버레이 값으로 확정하지 않는다 — QA 8067a9c. 눈금 글자 자리도 여기서.

채움 경계가 숫자를 가로지르거나 바가 어긋난 조각의 판독은 tests/test_boss_read.py(수집 전부의 기대값 표)가 본다."""
import pytest

from mabinogi_addon.tracker.boss_bar_value import BossBarValue, truncated


@pytest.mark.parametrize("shown,value,expected", [(17, 1, True), (55, 5, True), (100, 10, True), (17, 16, False),
                                                  (10, 1, True), (12, 21, False), (5, 5, False), (100, 1, True)])
def test_truncated(shown, value, expected):
    assert truncated(value, shown) is expected


def test_overlay_value_does_not_confirm_truncated_reading():
    v = BossBarValue()
    assert v.update(17, "gomok_petak", 0.0).value == 17
    s = v.update(1, "gomok_petak", 0.3)
    assert s.value == 17 and s.stale and v.rule == "prefix"  # 17 → 1(앞자리만) 확정하지 않음
    s = v.update(1, "gomok_petak", 0.6)
    assert s.value == 17 and s.stale  # 두 번 이어져도(예전엔 확정됐다)
    s = v.update(16, "gomok_petak", 0.9)
    assert (s.value, s.stale) == (16, False)  # 실제 다음 값은 바로
    v2 = BossBarValue()
    v2.update(100, None, 0.0)
    assert v2.update(10, None, 0.3).value == 100  # 100 → 10
    v3 = BossBarValue()
    v3.update(55, None, 0.0)
    assert v3.update(5, None, 0.3).value == 55
    assert v3.update(5, None, 2.5).value is None  # 계속 그 꼴이면 1.8초 뒤 숨김(직전 값에 매달리지 않음)


# ---- 보스바 오버레이 눈금 글자(0%·25%·50%·75%·100%, 사용자 11-07) ---------------------------------------------------
def test_overlay_scale_strip_above_bar_keeps_saved_bar_position(monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from mabinogi_addon.ui import boss_bar_overlay as bo
    QApplication.instance() or QApplication([])
    ov = bo.BossBarOverlay(100)
    strip = ov._scale_h()
    assert strip > 0 and ov.height() == round(bo.BASE_H) + 4 + strip  # 바 위에 따로 한 줄(바를 가리지 않음)
    ov.set_scale(200)
    assert ov._scale_h() == round(bo.SCALE_H * bo.UNIT * 2) and ov.height() == round(bo.BASE_H * 2) + 4 + ov._scale_h()
    assert bo.SCALE_MARKS == (0, 25, 50, 75, 100)
    ov.close()


def test_saved_position_is_bar_top_so_bar_does_not_move(monkeypatch):
    """저장 위치는 바 위쪽 — 눈금 글자 줄을 더해도(배율을 바꿔도) 바는 같은 자리."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from mabinogi_addon import config, feature_access
    from mabinogi_addon.ui import boss_tab as bt
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(feature_access, "is_creator", lambda: True)
    monkeypatch.setattr(bt.BossTab, "INLINE_JOBS", True)
    config.save_boss_bar_overlay({"enabled": True, "pos": {"x": 300, "y": 500}})
    from test_boss_bar_overlay import _Watcher
    tab = bt.BossTab(_Watcher())
    try:
        sec = tab.bar_section
        ov = sec._ensure_overlay()
        assert ov.y() + ov._scale_h() == 500  # 바 위쪽 = 저장한 자리(예전과 같음)
        sec._on_scale(200)
        assert ov.y() + ov._scale_h() == 500
        ov.moved.emit()
        assert config.load_boss_bar_overlay()["pos"]["y"] == 500
    finally:
        tab.shutdown()
