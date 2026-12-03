"""퀘스트 완료 그림 — 화면 가운데 3초(기획 12-03 — docs/pet-game-awareness-spec.md 8-1절).

화면 전체를 덮는 투명 창: 뒤 45% 어둡게 + 가운데 그림(화면 가로 60%, 둥근 모서리 14·흰 테두리 2px). 나타남·사라짐은
은은하게(0.35초), 누르면 바로 닫힘. 닫히면 closed 신호(컨트롤러가 남은 대사를 이어 말함). 포커스는 뺏지 않는다.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

SHOW_MS = 3000
FADE_MS = 350
DIM = 0.45
WIDTH = 0.6
RADIUS = 14
BORDER = 2
TICK_MS = 30


class QuestPicture(QWidget):
    closed = Signal()

    def __init__(self, pixmap: QPixmap, area: QRect | None = None, clock=None, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        from . import overlay_capture
        overlay_capture.watch(self)  # 판독 캡처에서 빼기(게임 위 가운데에 떠도 버프 판독이 그림을 읽지 않게)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        import time
        self._clock = clock or time.monotonic
        self.pixmap = pixmap
        self.setGeometry(area or QGuiApplication.primaryScreen().geometry())
        self._start = None
        self._closing_at: float | None = None
        self._done = False
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.step)

    # ---- 바깥에서 ----
    def start(self) -> None:
        self._start = self._clock()
        self.show()
        self._timer.start()

    def close_now(self) -> None:
        """누름 — 바로 사라지기 시작."""
        if self._closing_at is None:
            self._closing_at = self._clock()

    def opacity(self, now: float | None = None) -> float:
        if self._start is None:
            return 0.0
        now = self._clock() if now is None else now
        fade = FADE_MS / 1000
        shown = min(1.0, (now - self._start) / fade)
        end = self._closing_at if self._closing_at is not None else self._start + SHOW_MS / 1000
        if now >= end:
            shown = min(shown, max(0.0, 1.0 - (now - end) / fade))
        return max(0.0, shown)

    def finished(self, now: float | None = None) -> bool:
        if self._start is None:
            return False
        now = self._clock() if now is None else now
        end = self._closing_at if self._closing_at is not None else self._start + SHOW_MS / 1000
        return now >= end + FADE_MS / 1000

    def step(self) -> None:
        if self.finished():
            self._finish()
            return
        self.update()

    def _finish(self) -> None:
        if self._done:
            return
        self._done = True
        self._timer.stop()
        self.hide()
        self.closed.emit()

    # ---- 그리기·마우스 ----
    def picture_rect(self) -> QRectF:
        w = self.width() * WIDTH
        h = w * self.pixmap.height() / max(1, self.pixmap.width())
        if h > self.height() * 0.8:   # 세로가 짧은 화면이면 높이에 맞춤
            h = self.height() * 0.8
            w = h * self.pixmap.width() / max(1, self.pixmap.height())
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(self.opacity())
        p.fillRect(self.rect(), QColor(0, 0, 0, round(255 * DIM)))
        rect = self.picture_rect()
        clip = QPainterPath()
        clip.addRoundedRect(rect, RADIUS, RADIUS)
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(rect, self.pixmap, QRectF(self.pixmap.rect()))
        p.restore()
        p.setPen(QPen(QColor("#ffffff"), BORDER))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, RADIUS, RADIUS)
        p.end()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.close_now()
