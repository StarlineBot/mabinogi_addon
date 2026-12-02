"""앱 시작 단계 시간 한 줄(0.65.1 — QA 12-02, 사용자 '집 와서 실행하는데 평소보다 오래 걸렸어')."""
from __future__ import annotations

import logging
import time
from pathlib import Path

from mabinogi_addon import startup_timing as st

ROOT = Path(__file__).resolve().parents[1]


def _timer(times, created=100.0):
    it = iter(times)
    return st.StartupTimer(wall=lambda: next(it), created=lambda: created)


def test_line_has_each_step_in_ms_and_context():
    t = _timer([101.234, 101.300, 102.100, 102.150])
    for key in ("main", "qapp", "window", "shown"):
        t.mark(key)
    line = t.line(version="0.65.1", just_updated=True, tray=False, files=4999)
    assert line == ("시작 시간: 풀기·검사 1234ms · QApplication 66ms · 메인 창 800ms · 표시 50ms "
                    "(합계 2150ms, v0.65.1, 업데이트 직후 예, 번들 파일 4999)")


def test_tray_start_and_unknown_values():
    t = _timer([100.5, 100.6, 101.0, 101.0])
    for key in ("main", "qapp", "window", "shown"):
        t.mark(key)
    assert "트레이 0ms" in t.line(version="0.0.0", just_updated=False, tray=True, files=None)
    unknown = _timer([5.0], created=None)
    unknown.mark("main")
    line = unknown.line(version="0.0.0", just_updated=False, tray=False, files=None)
    assert line.startswith("시작 시간: 풀기·검사 ? · QApplication ?") and "합계 ?" in line and "번들 파일 -" in line


def test_mark_keeps_first_time_and_logs_to_app_log(caplog):
    t = _timer([1.0, 2.0, 3.0, 4.0, 5.0], created=0.5)
    t.mark("main")
    t.mark("main")            # 두 번 불려도 처음 시각
    for key in ("qapp", "window", "shown"):
        t.mark(key)
    with caplog.at_level(logging.INFO, logger="mabinogi_addon.startup"):
        text = t.log(version="0.65.1", just_updated=False, tray=False, files=1)
    assert "풀기·검사 500ms · QApplication 2000ms" in text and text in caplog.text


def test_process_created_is_in_the_past():
    created = st.process_created()
    assert created is not None and 0 <= time.time() - created < 3600


def test_marks_in_start_order():
    body = (ROOT / "src" / "mabinogi_addon" / "__init__.py").read_text(encoding="utf-8").split("def _main(startup)", 1)[1]
    body = body.split("\ndef ", 1)[0]
    order = [body.index(s) for s in ('timer.mark("main")', "app = QApplication(sys.argv)", 'timer.mark("qapp")',
                                     "window = MainWindow()", 'timer.mark("window")', "window.show()", 'timer.mark("shown")',
                                     "timer.log(")]
    assert order == sorted(order)
