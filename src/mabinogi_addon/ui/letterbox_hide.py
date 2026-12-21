"""대화·컷신 중 단축바·체력바·도르카 숨기기(docs/letterbox-hide-spec.md, 사용자 12-20 — 제작자 전용 먼저, 설정 기본 켬).

- 신호: 요리창 찾기와 같은 띠(게임 창 높이 80~88%, 밝기 8 미만)에서 ① 띠 전체 검은 비율 ≥ 0.7 또는 ② 띠 좌우 각 20%만의
  검은 비율 ≥ 0.9. ②는 NPC 대화창(가로 30~70%)이 띠 가운데를 덮어 전체가 0.60인 화면용(QA 반려 12-20 — 사용자 스샷
  130707·164149: 전체 0.60·좌우 1.00). tests/data 가로 1200px 이상 149장 재 봄: 전투·일반 화면 좌우 최대 0.54
  (10-18 001541), 0.52(10-09 190901/905/915), 전체 최대 0.35. 요리창 찾기 신호(cooking_window)는 그대로.
  ③ 위 띠(높이 1~6%)와 아래 띠를 각각 가로 10칸으로 나눠 가장 검은 칸의 비율(segmax)이 둘 다 ≥ 0.95 — 대화 중 인벤토리
  창이 아래 띠 가운데·좌우를 덮은 화면용(QA 반려 12-20 — 사용자 '위에도 까맣게 된다', 스샷 195734 전체 0.64·좌우 0.24,
  195801 전체 0.37·좌우 0.57 → 위·아래 segmax 1.00/1.00). tests/data 가로 1200px 이상 147장: 대화·요리·크래프트 화면은
  위·아래 모두 1.00(11image만 위 0.72 — ①로 잡힘), 나머지 min(위, 아래) 최대 0.76(10-18 001541 위 0.76·아래 0.91),
  위만 높은 화면 10-18 001116 위 0.99·아래 0.43. 위 띠 전체 비율은 왼쪽 버프 아이콘 때문에 여유가 없어(대화 0.64 vs 전투
  0.55) 칸별 최댓값을 쓴다.
- 세 기능 중 하나라도 켜져 있고 게임이 앞(일시정지 아님)일 때 0.5초마다 띠를 읽는다(작업 스레드 1개, 캡처는 요리창 찾기와 같은 경로).
- 신호 두 번 연속(둘째는 첫 신호 0.15초 뒤) → 숨김, 신호 없는 읽기 두 번 연속(같은 방식) → 다시 보임. 캡처 실패(None)는
  판정에 안 센다(QA 반려 12-21 — 사용자 0.76.1 후보 '컷신 끝나고 돌아올 때 깜빡거림': 대화가 끝나는 동안 한 번 빠지거나
  캡처가 한 번 실패하면 보임→0.15초 뒤 숨김→보임). 기능 꺼짐·게임 뒤(_stop)는 지금처럼 바로 보임.
- 한 번에 돌아오기: 다시 보일 때 단축바가 켜져 있으면 '보임 준비'(revealing) 동안 hidden()은 참 그대로 두고 단축바만 캡처를
  다시 건다 — 첫 새 캡처가 오면(frame_ready) 세 탭이 같은 순간에 보인다(빈 투명 조각을 먼저 띄우지 않음). 캡처가 REVEAL_MAX_MS
  안에 안 오면 그냥 보임. 읽기가 끝나자마자 반영하고 세 탭을 바로 다시 그림. 숨김 동안 세 탭은 `hidden()`을 보고 '게임이 뒤'와 같은 경로를
  탄다(오버레이 숨김·판독 쉼·체력바 화면 경고 초기화). 화면 편집 견본은 각 탭의 편집 규칙이 먼저라 그대로 보인다.
- 숨김·다시 보임이 바뀔 때만 로그 한 줄(띠 검은 비율).
"""
from __future__ import annotations

import logging
from concurrent.futures import Future

from PySide6.QtCore import QObject, QTimer, Signal

import numpy as np

from ..detect.cooking_window import BLACK_LEVEL, SIGNAL_RATIO, band_rect, black_ratio, to_gray

_log = logging.getLogger("mabinogi_addon.letterbox")
INTERVAL_MS = 500
NEED = 2          # 신호 연속 횟수 — 이만큼 있어야 숨김(첫 신호 뒤 FAST_MS에 두 번째 확인)
FAST_MS = 150     # 첫 신호 뒤 두 번째 확인까지(QA 반려 12-20 — 들어갈 때 0.5초 더 기다리던 것)
REVEAL_MAX_MS = 400  # 보임 준비 최대 — 단축바 첫 새 캡처(120ms 주기)를 이만큼만 기다림
SETTING = "letterboxHide"  # config general 플래그(기본 켬)

SIDE = 0.20         # 띠 좌우 각 이 비율만큼
SIDE_RATIO = 0.9    # 좌우 검은 비율 기준
TOP = (0.01, 0.06)  # 위 띠(게임 창 높이 비율)
SEGMENTS = 10       # segmax 가로 칸 수
SEG_RATIO = 0.95    # 위·아래 segmax 기준(둘 다)

_hidden = False
_revealing = False
_controller = None  # 지금 판정 중인 LetterboxHide(frame_ready가 부름)


def segmax(band, step: int = 4) -> float:
    """띠를 가로 SEGMENTS칸으로 나눠 가장 검은 칸의 검은 비율."""
    black = to_gray(band)[::step, ::step] < BLACK_LEVEL
    if not black.size:
        return 0.0
    return max(float(c.mean()) for c in np.array_split(black, min(SEGMENTS, black.shape[1]), axis=1))


def top_rect(width: int, height: int) -> tuple[int, int, int, int]:
    """위 띠(x, y, w, h) — 게임 창 기준."""
    y0, y1 = int(height * TOP[0]), int(height * TOP[1])
    return 0, y0, width, max(1, y1 - y0)


def measure(band, top=None) -> tuple[float, float, float, float]:
    """(아래 띠 전체 검은 비율, 아래 띠 좌우 각 SIDE만의 검은 비율, 위 띠 segmax, 아래 띠 segmax) — 작업 스레드에서 부른다.
    top이 없으면 위 segmax 0(③ 조건 없음)."""
    s = max(1, int(band.shape[1] * SIDE))
    top_seg = 0.0 if top is None else segmax(top)
    return (black_ratio(band), black_ratio(np.hstack([band[:, :s], band[:, -s:]])), top_seg,
            segmax(band) if top_seg >= SEG_RATIO else 0.0)  # 위가 기준 밑이면 아래 칸 계산 생략


def read(grab, width: int, height: int):
    """작업 스레드: 게임 창에서 아래 띠(요리창 찾기와 같은 자리)·위 띠를 잡아 measure. 캡처 실패면 None."""
    band = grab(*band_rect(width, height))
    if band is None:
        return None
    return measure(band, grab(*top_rect(width, height)))


def is_signal(value) -> bool:
    """value: measure() 결과(옛 형식 (전체, 좌우)나 숫자 하나 = 전체 비율도 받음). None(캡처 실패)은 신호 없음."""
    if value is None:
        return False
    if not isinstance(value, tuple):
        value = (value,)
    full, sides, top_seg, bottom_seg = (tuple(value) + (0.0, 0.0, 0.0))[:4]
    return full >= SIGNAL_RATIO or sides >= SIDE_RATIO or (top_seg >= SEG_RATIO and bottom_seg >= SEG_RATIO)


def hidden() -> bool:
    """지금 대화·컷신으로 세 오버레이를 숨기는 중인가(세 탭의 _active가 본다)."""
    return _hidden


def _set_hidden(on: bool) -> None:
    global _hidden, _revealing
    _hidden = bool(on)
    _revealing = False


def revealing() -> bool:
    """다시 보임 준비 중인가 — hidden()은 아직 참, 단축바만 첫 새 캡처를 받으려고 캡처를 건다."""
    return _revealing


def frame_ready() -> None:
    """단축바가 보임 준비 중 첫 새 캡처를 받음 → 세 탭 같이 보임. 준비 중이 아니면 아무 일 없음."""
    if _revealing and _controller is not None:
        _controller.finish_reveal()


class Gate:
    """순수 판정: 신호 NEED번 연속 → 숨김, 신호 없는 읽기 NEED번 연속 → 보임(QA 반려 12-21 — 양쪽 같은 확인).
    캡처 실패(None)는 세지 않는다(상태·연속 횟수 그대로). count는 지금 상태와 반대인 읽기의 연속 횟수."""

    def __init__(self, need: int = NEED) -> None:
        self.need = need
        self.count = 0
        self.hidden = False

    def step(self, value) -> bool:
        if value is None:
            return self.hidden
        self.count = self.count + 1 if is_signal(value) != self.hidden else 0
        if self.count >= self.need:
            self.hidden, self.count = not self.hidden, 0
        return self.hidden

    def reset(self) -> None:
        self.count = 0
        self.hidden = False


def enabled() -> bool:
    from .. import config
    return config.load_general_flag(SETTING, True)


class LetterboxHide(QObject):
    """0.5초 타이머. run_fn이 참일 때만 띠를 읽고, 결과로 hidden()을 바꾼다.

    빠르기(QA 반려 12-20 — 사용자 '들어갈 땐 눈에 띄게 느리고 나올 땐 바로'): 캡처가 끝나면 다음 틱을 기다리지 않고 바로 반영
    (작업 스레드 → _done 신호 → 화면 스레드), 첫 신호가 잡히면 다음 확인을 FAST_MS 뒤 한 번 더(두 번 연속 조건은 그대로).
    숨김·보임이 바뀌면 on_change()로 세 탭이 다음 폴링을 기다리지 않고 바로 다시 그린다."""

    _done = Signal(object)

    def __init__(self, run_fn, probe=None, parent=None, start: bool = True, on_change=None, hold_fn=None) -> None:
        super().__init__(parent)
        global _controller
        _controller = self
        self._run_fn = run_fn
        self._hold_fn = hold_fn  # 다시 보일 때 단축바 첫 새 캡처를 기다릴지(단축바 켜짐)
        self._probe = probe
        self._on_change = on_change
        self._future: Future | None = None
        self.gate = Gate()
        self.last_ratio: float | None = None
        self._running = False
        self._done.connect(self._on_done)
        self.timer = QTimer(self)
        self.timer.setInterval(INTERVAL_MS)
        self.timer.timeout.connect(self.tick)
        self.fast = QTimer(self)  # 첫 신호(또는 첫 '없음') 뒤 한 번 더 빨리
        self.fast.setSingleShot(True)
        self.fast.setInterval(FAST_MS)
        self.fast.timeout.connect(self.tick)
        self.reveal = QTimer(self)  # 보임 준비 최대 시간
        self.reveal.setSingleShot(True)
        self.reveal.setInterval(REVEAL_MAX_MS)
        self.reveal.timeout.connect(self.finish_reveal)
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
        if self._future is not None:
            return  # 읽는 중 — 끝나면 _on_done
        probe = self._probe_obj()
        future = probe.submit(lambda: probe.measure_frame(read))
        self._future = future
        future.add_done_callback(self._emit_done)

    def _emit_done(self, future) -> None:
        """작업 스레드에서 불림 → 신호는 화면 스레드로(큐 연결). 앱 종료로 객체가 사라졌으면 버림."""
        try:
            self._done.emit(future)
        except RuntimeError:
            pass

    def _on_done(self, future) -> None:
        if future is not self._future:
            return  # 멈춘 뒤 끝난 옛 읽기
        self._future = None
        try:
            ratio = future.result()
        except Exception:  # noqa: BLE001
            _log.debug("대화·컷신 숨기기: 띠 읽기 실패", exc_info=True)
            ratio = None
        if not self._running:
            return
        if ratio is not None:
            self.last_ratio = ratio
        self._apply(self.gate.step(ratio), ratio if ratio is not None else self.last_ratio)
        if 0 < self.gate.count < self.gate.need:
            self.fast.start()  # 첫 신호·첫 '없음' → 0.5초 대신 FAST_MS 뒤 한 번 더

    def _apply(self, hide: bool, ratio: float | None) -> None:
        global _revealing
        if hide and _revealing:  # 보임 준비 중 다시 신호 → 준비 취소(숨김 그대로)
            self.reveal.stop()
            _revealing = False
            return
        if hide == hidden() or (not hide and _revealing):
            return
        if not hide and self._hold():
            _revealing = True  # hidden()은 참 그대로 — 단축바가 첫 새 캡처를 받으면 frame_ready → finish_reveal
            self._reveal_ratio = ratio
            self.reveal.start()
            self._changed()
            return
        self._switch(hide, ratio)

    def _hold(self) -> bool:
        try:
            return self._hold_fn is not None and bool(self._hold_fn())
        except Exception:  # noqa: BLE001
            _log.debug("대화·컷신 숨기기: 보임 준비 조건 확인 실패", exc_info=True)
            return False

    def finish_reveal(self) -> None:
        """보임 준비 끝(단축바 첫 새 캡처 또는 REVEAL_MAX_MS) → 세 탭 같이 보임."""
        self.reveal.stop()
        if _revealing:
            self._switch(False, getattr(self, "_reveal_ratio", self.last_ratio))

    def _switch(self, hide: bool, ratio) -> None:
        self.reveal.stop()
        _set_hidden(hide)
        if isinstance(ratio, tuple):
            text = f"{ratio[0]:.2f} 좌우={ratio[1]:.2f}" + (f" 위칸={ratio[2]:.2f} 아래칸={ratio[3]:.2f}" if len(ratio) > 3 else "")
        else:
            text = "-" if ratio is None else f"{ratio:.2f}"
        _log.info("대화·컷신 숨기기: %s 띠검은비율=%s", "숨김" if hide else "다시 보임", text)
        self._changed()

    def _changed(self) -> None:
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:  # noqa: BLE001
                _log.debug("대화·컷신 숨기기: 탭 갱신 실패", exc_info=True)

    def _stop(self) -> None:
        self.fast.stop()
        self.gate.reset()
        if hidden():
            self._switch(False, self.last_ratio)  # 기능 꺼짐·게임 뒤 — 준비 없이 바로 보임
        self._future = None
        if self._running and self._probe is not None:
            self._probe.release()  # 라이브 카메라·mss 놓기
        self._running = False

    def shutdown(self) -> None:
        global _controller
        self.timer.stop()
        self.fast.stop()
        self.reveal.stop()
        if _controller is self:
            _controller = None
        _set_hidden(False)
        self._future = None
        if self._probe is not None:
            self._probe.shutdown()
