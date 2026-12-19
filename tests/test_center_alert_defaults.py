"""가운데 알림 기본 자리 겹침 정리(12-19, docs/screen-edit-mode-spec.md 1-2) — 위치를 한 번도 저장하지 않은 사람만.

위에서부터: 보스 체력 바(12%) → 보스 패턴 경고(체력 바 아래 +12) → 헤일로 카운트다운·경고(이어 붙음) → 파티원 빠짐 경고(헤일로 경고 아래 +16).
"""

from copy import deepcopy

import pytest
from PySide6.QtCore import QRect, QTimer
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config
from mabinogi_addon.ui.boss_bar_overlay import default_rect, overlay_size
from mabinogi_addon.ui.main_window import MainWindow


def _window(monkeypatch, width, height, raw=None, bar_scale=None):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QApplication, 'quit', lambda: None)
    monkeypatch.setattr(config, 'load_discord_user', lambda: {'id': 'test', 'name': '테스트'})
    data = deepcopy(raw or {"general": {"skipSetup": True}})
    if bar_scale is not None:
        data.setdefault("bossBarOverlay", {})["scale"] = bar_scale
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: deepcopy(data))
    monkeypatch.setattr(config, "_write_local_config", lambda *a, **k: None)
    screen = type(app.primaryScreen())
    monkeypatch.setattr(screen, 'availableGeometry', lambda self: QRect(0, 0, width, height))
    monkeypatch.setattr(screen, 'geometry', lambda self: QRect(0, 0, width, height))
    w = MainWindow()
    w._post_show_done = True
    for timer in w.findChildren(QTimer):
        timer.stop()
    return w, app


def _stack(w):
    geometry = QRect(0, 0, *w._test_size)
    bar = default_rect(geometry, config.load_boss_bar_overlay()["scale"])
    pattern = w.boss_tab._overlay
    halo = w.boss_tab.halo_capture
    halo._place_warning()
    party = w.buff_tab.party_alert
    party._place()
    return [("bar", bar)] + [(name, QRect(o.pos(), o.size())) for name, o in (
        ("pattern", pattern), ("halo_countdown", halo._countdown), ("halo_warning", halo._warning), ("party", party._warning))]


@pytest.mark.parametrize("size,scale", [((1920, 1080), None), ((2560, 1440), None), ((1920, 1080), 150), ((2560, 1440), 60)])
def test_default_center_alerts_do_not_overlap(monkeypatch, size, scale):
    w, app = _window(monkeypatch, *size, bar_scale=scale)
    try:
        w._test_size = size
        rects = _stack(w)
        state = [(n, r.getRect()) for n, r in rects]
        for (upper_name, upper), (lower_name, lower) in zip(rects, rects[1:]):
            assert not upper.intersects(lower), state
            assert lower.top() > upper.bottom(), state  # 위에서 아래로 차례
        bar, pattern, party = rects[0][1], rects[1][1], rects[4][1]
        assert pattern.top() == bar.bottom() + 12, state
        assert party.top() == rects[3][1].bottom() + 16, state
        for rect in (bar, pattern, party):  # 가운데 줄(헤일로는 예전처럼 패턴 경고 왼쪽 끝에 맞춤 — 명세 '바꿀 것 없음')
            assert abs(rect.center().x() - size[0] // 2) <= 2, state
        assert rects[2][1].x() == rects[3][1].x() == pattern.x(), state
    finally:
        w._force_quit = True
        w.close()


def test_spec_numbers_1920(monkeypatch):
    """명세 시안(1920×1080): 체력 바 129~186, 패턴 경고 197~ — 체력 바 기본(배율 100)에서 패턴 경고가 바 바로 아래 +12."""
    w, app = _window(monkeypatch, 1920, 1080)
    try:
        w._test_size = (1920, 1080)
        rects = dict(_stack(w))
        assert rects["bar"].top() == 129 and rects["bar"].height() == overlay_size(100)[1]
        assert rects["pattern"].top() == 197  # 명세 시안 숫자 그대로
    finally:
        w._force_quit = True
        w.close()


def test_saved_positions_stay(monkeypatch):
    raw = {"general": {"skipSetup": True},
           "bossPattern": {"warnPos": {"x": 300, "y": 40}},
           "partyBuffAlert": {"warnPos": {"x": 500, "y": 700}}}
    w, app = _window(monkeypatch, 1920, 1080, raw=raw)
    try:
        assert (w.boss_tab._overlay.x(), w.boss_tab._overlay.y()) == (300, 40)
        party = w.buff_tab.party_alert
        assert party._positioned
        party._place()
        assert (party._warning.x(), party._warning.y()) == (500, 700)
        w.boss_tab._follow_bar_default()  # 저장 자리는 배율이 바뀌어도 그대로
        assert (w.boss_tab._overlay.x(), w.boss_tab._overlay.y()) == (300, 40)
    finally:
        w._force_quit = True
        w.close()


def test_bar_scale_change_moves_unsaved_pattern_warning(monkeypatch):
    w, app = _window(monkeypatch, 1920, 1080)
    try:
        before = w.boss_tab._overlay.y()
        w.boss_tab.bar_section.scale_spin.setValue(200)
        assert w.boss_tab._overlay.y() == default_rect(QRect(0, 0, 1920, 1080), 200).bottom() + 12 > before
    finally:
        w._force_quit = True
        w.close()
