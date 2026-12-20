"""알림 깜빡임(0.75.1 QA 요청 — 파티원 버프 빠짐·쿨다운 사용 가능 표시).

창을 숨겼다 보였다 하지 않고 그림의 투명도만 바꾼다(창은 계속 떠 있음 → 깜빡일 때 창이 사라지며 생기는 번쩍임·포커스 문제 없음).
처음 나타난 뒤 BLINK_SEC 동안 PERIOD 주기로 밝게(1.0)·흐리게(DIM)를 번갈아, 그 뒤엔 밝게 그대로.

Ticker: 깜빡이는 동안만 TICK_MS마다 위젯 update() — 다 끝나면 타이머를 멈춰 쓸데없는 다시 그리기가 없다.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QTimer

PERIOD = 0.8      # 한 번 밝게+흐리게(초)
DIM = 0.25        # 흐릴 때 불투명도
BLINK_SEC = 5.0   # 처음 나타난 뒤 깜빡이는 시간(초) — 쿨다운 '사용 가능!' 알약이 떠 있는 시간과 같음
TICK_MS = PERIOD * 1000 // 2


def now() -> float:
    return time.monotonic()


def blinking(since: float | None, at: float | None = None) -> bool:
    if since is None:
        return False
    return (now() if at is None else at) - since < BLINK_SEC


def alpha(since: float | None, at: float | None = None) -> float:
    """since(처음 나타난 시각)부터 지난 시간에 맞는 불투명도 — 밝게·흐리게 반 주기씩.

    위상을 1/4 주기 당긴다(QA 반려 12-20): 다시 그리기 틱(since + TICK·k)이 밝음/흐림 경계(since + PERIOD/4 + TICK·k)와
    반 틱 떨어져, 타이머가 ±PERIOD/4 흔들려도 밝게·흐리게가 번갈아 나온다(첫 장은 밝게)."""
    t = now() if at is None else at
    if not blinking(since, t):
        return 1.0
    return 1.0 if (t - since + PERIOD / 4) % PERIOD < PERIOD / 2 else DIM


class Ticker:
    """widget을 깜빡이는 동안만 주기적으로 다시 그린다. sync(깜빡이는 것이 있는지)를 그릴 거리가 바뀔 때마다 부른다."""

    def __init__(self, widget) -> None:
        self._widget = widget
        self.timer = QTimer(widget)
        self.timer.setInterval(int(TICK_MS))
        self.timer.timeout.connect(self._tick)
        self._active = None  # () -> bool

    def sync(self, active) -> None:
        self._active = active
        if active():
            if not self.timer.isActive():
                self.timer.start()
        else:
            self.timer.stop()

    def stop(self) -> None:
        self.timer.stop()

    def _tick(self) -> None:
        self._widget.update()
        if self._active is None or not self._active():
            self.timer.stop()
