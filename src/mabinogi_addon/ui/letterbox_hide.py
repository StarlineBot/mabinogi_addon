"""대화·컷신 중 단축바·체력바·도르카 숨기기(docs/letterbox-hide-spec.md, 사용자 12-20 — 제작자 전용 먼저, 설정 기본 켬).

- 신호: 요리창 찾기의 시작 신호 그대로(게임 창 높이 80~88% 띠의 밝기 8 미만 비율 ≥ 0.7, detect/cooking_window).
- 세 기능 중 하나라도 켜져 있고 게임이 앞(일시정지 아님)일 때 0.5초마다 띠를 읽는다(작업 스레드 1개, 캡처는 요리창 찾기와 같은 경로).
- 신호 두 번 연속 → 숨김, 한 번이라도 없으면 바로 다시 보임. 숨김 동안 세 탭은 `hidden()`을 보고 '게임이 뒤'와 같은 경로를
  탄다(오버레이 숨김·판독 쉼·체력바 화면 경고 초기화). 화면 편집 견본은 각 탭의 편집 규칙이 먼저라 그대로 보인다.
- 숨김·다시 보임이 바뀔 때만 로그 한 줄(띠 검은 비율).
"""
from __future__ import annotations

import logging
from concurrent.futures import Future

from PySide6.QtCore import QObject, QTimer

from ..detect.cooking_window import SIGNAL_RATIO

_log = logging.getLogger("mabinogi_addon.letterbox")
INTERVAL_MS = 500
NEED = 2          # 신호 연속 횟수(약 1초) — 이만큼 있어야 숨김
SETTING = "letterboxHide"  # config general 플래그(기본 켬)

_hidden = False


def hidden() -> bool:
    """지금 대화·컷신으로 세 오버레이를 숨기는 중인가(세 탭의 _active가 본다)."""
    return _hidden


def _set_hidden(on: bool) -> None:
    global _hidden
    _hidden = bool(on)


class Gate:
    """순수 판정: 신호 NEED번 연속 → 숨김, 한 번이라도 없으면(캡처 실패 포함) 바로 보임."""

    def __init__(self, need: int = NEED) -> None:
        self.need = need
        self.count = 0

    def step(self, ratio: float | None) -> bool:
        self.count = self.count + 1 if ratio is not None and ratio >= SIGNAL_RATIO else 0
        return self.count >= self.need

    def reset(self) -> None:
        self.count = 0


def enabled() -> bool:
    from .. import config
    return config.load_general_flag(SETTING, True)


class LetterboxHide(QObject):
    """0.5초 타이머. run_fn이 참일 때만 띠를 읽고, 결과로 hidden()을 바꾼다."""

    def __init__(self, run_fn, probe=None, parent=None, start: bool = True) -> None:
        super().__init__(parent)
        self._run_fn = run_fn
        self._probe = probe
        self._future: Future | None = None
        self.gate = Gate()
        self.last_ratio: float | None = None
        self._running = False
        self.timer = QTimer(self)
        self.timer.setInterval(INTERVAL_MS)
        self.timer.timeout.connect(self.tick)
        if start:
            self.timer.start()

    def _probe_obj(self):
        if self._probe is None:
            from .cooking_autofind import CookingAutoFind
            self._probe = CookingAutoFind()
        return self._probe

    def _should_run(self) -> bool:
        try:
            return bool(self._run_fn()) and enabled()
        except Exception:  # noqa: BLE001
            _log.debug("대화·컷신 숨기기: 조건 확인 실패", exc_info=True)
            return False

    def tick(self) -> None:
        if not self._should_run():
            self._stop()
            return
        self._running = True
        probe = self._probe_obj()
        if self._future is not None and self._future.done():
            try:
                ratio = self._future.result()
            except Exception:  # noqa: BLE001
                _log.debug("대화·컷신 숨기기: 띠 읽기 실패", exc_info=True)
                ratio = None
            self._future = None
            self.last_ratio = ratio
            self._apply(self.gate.step(ratio), ratio)
        if self._future is None:
            self._future = probe.submit(probe.measure_band)

    def _apply(self, hide: bool, ratio: float | None) -> None:
        if hide == hidden():
            return
        _set_hidden(hide)
        _log.info("대화·컷신 숨기기: %s 띠검은비율=%s", "숨김" if hide else "다시 보임",
                  "-" if ratio is None else f"{ratio:.2f}")

    def _stop(self) -> None:
        self.gate.reset()
        self._apply(False, self.last_ratio)
        self._future = None
        if self._running and self._probe is not None:
            self._probe.release()  # 라이브 카메라·mss 놓기
        self._running = False

    def shutdown(self) -> None:
        self.timer.stop()
        _set_hidden(False)
        self._future = None
        if self._probe is not None:
            self._probe.shutdown()
