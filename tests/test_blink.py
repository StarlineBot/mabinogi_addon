"""알림 깜빡임(0.75.1 QA 요청 — 파티원 버프 빠짐·쿨다운 사용 가능): 그림 투명도로만, 창은 계속 떠 있음.

처음 나타난 뒤 BLINK_SEC 동안 PERIOD 주기로 밝게·흐리게, 그 뒤엔 밝게 멈춤(다시 그리기 타이머도 멈춤).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from mabinogi_addon.ui import blink

UI = Path(__file__).parents[1] / "src/mabinogi_addon/ui"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def clock(monkeypatch):
    t = [100.0]
    monkeypatch.setattr(blink, "now", lambda: t[0])
    return t


def test_alpha_bright_then_dim_then_stops_after_blink_sec():
    half = blink.PERIOD / 2
    assert blink.alpha(0, 0.01) == 1.0
    assert blink.alpha(0, half + 0.01) == blink.DIM
    assert blink.alpha(0, blink.PERIOD + 0.01) == 1.0
    assert blink.alpha(0, blink.BLINK_SEC + half + 0.01) == 1.0  # 5초 뒤엔 계속 밝게
    assert blink.alpha(None, 3) == 1.0
    assert not blink.blinking(0, blink.BLINK_SEC)


def test_alternates_even_when_ticks_jitter():
    """틱이 TICK·k ± 0.15초로 흔들려도 밝게·흐리게가 번갈아(QA 반려 12-20 — 틱이 경계 바로 앞에 떨어져 20ms 늦으면 같은 상태가 두 번)."""
    import random
    tick = blink.TICK_MS / 1000
    rnd = random.Random(1)
    for jitter in (-0.15, 0.15, None):
        seen = []
        k = 0
        while k * tick < blink.BLINK_SEC - tick:
            j = rnd.uniform(-0.15, 0.15) if jitter is None else jitter
            seen.append(blink.alpha(0, max(0.0, k * tick + j)))
            k += 1
        assert seen[0] == 1.0
        assert all(a != b for a, b in zip(seen, seen[1:])), (jitter, seen)


def _solid(widget):
    """거의 불투명한 픽셀 수 — 흐릴 땐 0에 가깝다."""
    img = widget.grab().toImage()
    return sum(img.pixelColor(x, y).alpha() > 200 for x in range(0, img.width(), 2) for y in range(0, img.height(), 2))


def test_party_mark_blinks_by_paint_window_stays_visible(app, clock):
    from mabinogi_addon.ui.inplace_marks import PartyMarkOverlay
    w = PartyMarkOverlay()
    w.set_marks((10, 10, 200, 60), [((4, 4, 120, 24), 140, '행진곡 빠짐!')])
    assert w.isVisible() and w.blinker.timer.isActive()
    bright = _solid(w)
    clock[0] += blink.PERIOD / 2 + 0.01
    dim = _solid(w)
    assert w.isVisible() and dim < bright * 0.1
    clock[0] += blink.BLINK_SEC
    assert _solid(w) == bright
    w.blinker._tick()
    assert not w.blinker.timer.isActive()  # 다 깜빡이면 다시 그리기도 멈춤
    # 같은 빠짐이 이어지면 다시 깜빡이지 않고, 사라졌다 다시 빠지면 처음부터
    w.set_marks((10, 10, 200, 60), [((4, 4, 120, 24), 140, '행진곡 빠짐!')])
    assert not w.blinker.timer.isActive()
    w.set_marks(None, [])
    assert not w.isVisible()
    w.set_marks((10, 10, 200, 60), [((4, 4, 120, 24), 140, '행진곡 빠짐!')])
    assert w.blinker.timer.isActive() and w.since['행진곡 빠짐!'] == clock[0]
    w.close()


def test_ready_pill_blinks_and_restarts_for_new_ready_row(app, clock):
    from mabinogi_addon.ui.inplace_marks import ReadyPillOverlay
    w = ReadyPillOverlay()
    geo = QRect(400, 100, 200, 120)
    w.set_pills(geo, [30])
    start = w.since
    bright = _solid(w)
    clock[0] += blink.PERIOD / 2 + 0.01
    assert w.isVisible() and _solid(w) < bright * 0.1
    w.set_pills(geo, [30])
    assert w.since == start
    w.set_pills(geo, [30, 70])  # 새로 가능해진 줄
    assert w.since == clock[0]
    w.set_pills(None, [])
    assert w.since is None and not w.blinker.timer.isActive()
    w.close()


def test_cooldown_list_ready_row_blinks_soon_row_does_not(app, clock):
    from mabinogi_addon.ui.cooldown_list_overlay import CooldownListOverlay
    w = CooldownListOverlay()
    w.set_locked(True)
    w.set_rows([(None, '붕괴의 파동', '가능', True), (None, '약점 노출', '8초 전', 'soon')])
    w.show()  # 창은 내용만 받음 — 보이기는 공용 부품(overlay_host)이 하므로 여기선 직접
    assert set(w.ready_since) == {'붕괴의 파동'} and w.blinker.timer.isActive()

    def green():
        img = w.grab().toImage()
        n = 0
        for x in range(img.width()):
            for y in range(img.height()):
                c = img.pixelColor(x, y)
                n += c.green() > 180 and c.red() < 160 and c.alpha() > 200
        return n

    bright = green()
    clock[0] += blink.PERIOD / 2 + 0.01
    assert w.isVisible() and green() < bright * 0.3
    clock[0] += blink.BLINK_SEC
    assert green() == bright
    w.set_rows([(None, '붕괴의 파동', '3초 전', False)])  # 다시 씀 → 다음에 가능해지면 다시 깜빡임
    assert w.ready_since == {} and not w.blinker.timer.isActive()
    w.close()


def test_blink_code_never_hides_or_shows_window():
    src = (UI / "blink.py").read_text(encoding="utf-8")
    assert not re.search(r"\.(hide|show|setVisible|setWindowOpacity)\(", src)
