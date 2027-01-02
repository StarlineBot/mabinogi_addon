"""꼬리 끊김 조사(사용자 app.log 11-04): 보스 틱 계산은 작업 스레드, 화면 스레드는 결과 반영만 + 느린 틱 단계별 로그."""
from __future__ import annotations

import logging
import os
import threading
from time import monotonic

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from fake_bar import show_bar
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config


class _Watcher:
    def is_game_active(self):
        return True

    def is_self_active(self):
        return False


def _wait(cond, seconds=5.0):
    deadline = monotonic() + seconds
    while not cond() and monotonic() < deadline:
        loop = QEventLoop()
        QTimer.singleShot(10, loop.quit)
        loop.exec()
    return cond()


def _tab(monkeypatch):
    QApplication.instance() or QApplication([])
    from mabinogi_addon.ui import boss_tab as bt
    monkeypatch.setattr(config, "load_discord_user", lambda *a, **k: {"name": "x"})
    monkeypatch.setattr(bt.BossTab, "INLINE_JOBS", False)
    tab = bt.BossTab(_Watcher())
    tab._timer.stop()
    tab._region = {"x": 0, "y": 0, "w": 150, "h": 36}
    monkeypatch.setattr(tab, "_show_preview", lambda *a: None)
    monkeypatch.setattr(tab, "_play", lambda *a: None)
    return bt, tab


def test_capture_and_reading_run_off_the_ui_thread(monkeypatch):
    bt, tab = _tab(monkeypatch)
    threads = {}

    def grab(*_a):
        threads["grab"] = threading.current_thread()
        return np.zeros((_a[-1], 150, 3), np.uint8)

    def read():
        threads["read"] = threading.current_thread()
        return "lenen_miir", 90

    monkeypatch.setattr(tab, "_grab_worker", grab)
    monkeypatch.setattr(tab, "_grab_rect", lambda *a: (_ for _ in ()).throw(AssertionError("화면 스레드 캡처")))
    show_bar(tab, read)
    applied = []
    original = tab._apply_tick
    monkeypatch.setattr(tab, "_apply_tick", lambda out: (applied.append(threading.current_thread()), original(out)))
    try:
        for _ in range(4):
            tab._tick()
            assert tab._tick_job is not None
            tab._tick()  # 계산 중 다음 틱은 쌓지 않고 건너뛴다
            assert _wait(lambda: tab._tick_job is None)
        main = threading.main_thread()
        assert threads["grab"] is not main and threads["read"] is not main
        assert applied and all(t is main for t in applied)  # 반영은 화면 스레드
        assert len(applied) == 4
        assert tab._cur_boss == "lenen_miir" and tab._stable_hp == 90
    finally:
        tab.shutdown()
    assert "_executor" not in tab.__dict__ and tab._tick_job is None


def test_slow_tick_logs_steps_once_per_minute(monkeypatch, caplog):
    bt, tab = _tab(monkeypatch)
    monkeypatch.setattr(bt.BossTab, "INLINE_JOBS", True)
    clock = iter(x * 0.04 for x in range(1000))  # 단계마다 40ms
    monkeypatch.setattr(bt, "perf_counter", lambda: next(clock))
    monkeypatch.setattr(tab, "_grab_rect", lambda *a: np.zeros((a[-1], 150, 3), np.uint8))
    show_bar(tab)
    caplog.set_level(logging.INFO, logger="mabinogi_addon.ui.boss_tab")
    try:
        tab._tick()
        tab._tick()
        lines = [r.getMessage() for r in caplog.records if "보스 틱 느림" in r.getMessage()]
        assert len(lines) == 1  # 분당 1번
        assert "캡처 40ms" in lines[0] and "보스바 읽기 40ms" in lines[0]
        # 화면 스레드 쪽(미리보기·헤일로·반영)도 함께, 1분 안 느린 틱 횟수도
        assert "[계산·화면]" in lines[0]  # 테스트는 동기(화면 스레드) 실행
        assert "[반영·화면] 미리보기 40ms · 헤일로 40ms · 보스 DPS 40ms · 반영" in lines[0] and "느린 틱 1회" in lines[0]
    finally:
        tab.shutdown()


def test_fast_tick_is_not_logged(monkeypatch, caplog):
    bt, tab = _tab(monkeypatch)
    caplog.set_level(logging.INFO, logger="mabinogi_addon.ui.boss_tab")
    tab._log_slow({"캡처": 3.0, "보스바 읽기": 6.0}, {"미리보기": 1.0, "헤일로": 0.5, "반영": 1.0})  # 16ms 미만
    assert not [r for r in caplog.records if "보스 틱 느림" in r.getMessage()]
    tab.shutdown()


def test_capture_guard_time_is_split_from_capture(monkeypatch, caplog):
    """우리 창이 보스 영역을 덮어 화면 스레드에서 읽는 틱: CaptureGuard(창 빼기)와 실제 캡처를 나눠 적는다."""
    bt, tab = _tab(monkeypatch)
    monkeypatch.setattr(bt.BossTab, "INLINE_JOBS", True)
    times = iter([0.0, 0.050] + [0.050 + i * 0.001 for i in range(1, 400)])
    monkeypatch.setattr(bt, "perf_counter", lambda: next(times))

    def guarded_grab(*_a):
        tab._raw_ms = 5.0  # 실제 캡처 5ms, 나머지 45ms는 창 빼기
        return np.zeros((_a[-1], 150, 3), np.uint8)
    monkeypatch.setattr(tab, "_grab_rect", guarded_grab)
    show_bar(tab)
    caplog.set_level(logging.INFO, logger="mabinogi_addon.ui.boss_tab")
    try:
        tab._tick()
        line = next(r.getMessage() for r in caplog.records if "보스 틱 느림" in r.getMessage())
        assert "[계산·화면] 캡처 5ms · CaptureGuard 45ms" in line
    finally:
        tab.shutdown()


def test_presence_follows_every_tick(monkeypatch):
    """보스바 읽기는 바가 없을 때도 매 틱(가벼워져 건너뛰지 않음) — 나타난 틱에 바로 존재, 사라지면 유예 뒤 없음."""
    bt, tab = _tab(monkeypatch)
    monkeypatch.setattr(bt.BossTab, "INLINE_JOBS", True)
    monkeypatch.setattr(tab, "_grab_rect", lambda *a: np.zeros((a[-1], 150, 3), np.uint8))
    visible, reads = [False], []
    show_bar(tab, lambda: reads.append(1) or ((None, 50) if visible[0] else None))
    try:
        for _ in range(10):
            tab._tick()
        assert len(reads) == 10 and not tab.is_boss_present()
        visible[0] = True
        tab._tick()
        assert tab.is_boss_present()
        visible[0] = False
        for _ in range(tab._UPCOMING_GONE_FRAMES):
            tab._tick()
            assert tab.is_boss_present()
        tab._tick()
        assert not tab.is_boss_present()
    finally:
        tab.shutdown()
