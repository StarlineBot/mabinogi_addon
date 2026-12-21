"""단축바 미러 '읽는 자리' 로그(0.75.1 후보 제보 조사 — 단축바 오버레이가 위로 밀림): 읽는 자리가 바뀔 때만 app.log 한 줄.
대화·컷신 숨기기 폐기(사용자 12-21) 뒤에도 남기는 부분 — 원래 tests/test_letterbox_hide.py에 있던 시험을 옮김."""
from __future__ import annotations

import logging
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mabinogi_addon.image_io import imread
from test_navigation import window  # noqa: F401 — 공용 메인 창 fixture

DATA = Path(__file__).parent / "data"


def test_read_rect_logged_only_when_it_changes(window, monkeypatch, caplog):  # noqa: F811
    w, app = window
    monkeypatch.setattr(w._watcher, 'is_game_active', lambda: True)
    monkeypatch.setattr(w._watcher, 'is_self_active', lambda: False)
    s = w.skillbar_tab
    frame = imread(DATA / "스크린샷 2026-12-17 224200.png")
    monkeypatch.setattr(s, "_grab_rect", lambda x, y, ww, hh: frame[y:y + hh, x:x + ww].copy())
    s._anchor = {"x": 2, "y": 12}
    with caplog.at_level(logging.INFO, logger="mabinogi_addon.ui.skillbar_tab"):
        s._tick()
        s._tick()
    logs = [r.getMessage() for r in caplog.records if "단축바 미러: 읽는 자리" in r.getMessage()]
    assert len(logs) == 1 and "출처" in logs[0]  # 바뀔 때만
    shown = [k for k, ov in s._overlays.items() if ov.isVisible()]
    assert shown and all(any(c is not None for c in s._overlays[k]._cells) for k in shown)
    s._anchor = {"x": 2, "y": 40}
    with caplog.at_level(logging.INFO, logger="mabinogi_addon.ui.skillbar_tab"):
        s._tick()
    assert sum("단축바 미러: 읽는 자리" in r.getMessage() for r in caplog.records) == 2


def test_overlays_follow_game_front_only(window, monkeypatch):  # noqa: F811
    """대화·컷신 숨기기 폐기(사용자 12-21): 세 탭은 기능 추가 전처럼 게임이 앞이면 보임 — 어두운 던전 화면에서 사라지지 않음."""
    w, app = window
    front = [True]
    monkeypatch.setattr(w._watcher, 'is_game_active', lambda: front[0])
    monkeypatch.setattr(w._watcher, 'is_self_active', lambda: False)
    tabs = (w.skillbar_tab, w.stat_bars_tab, w.dorcha_tab)
    assert all(t._active() for t in tabs)
    front[0] = False
    assert not any(t._active() for t in tabs)
    assert not hasattr(w, "letterbox") and not hasattr(w.settings_tab, "letterbox_hide")
