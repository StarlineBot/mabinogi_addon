"""제자리 표시(docs/screen-edit-mode-spec.md 1-3, 12-19) — 가운데 경고 대신 그 자리에.

- PartyMarkOverlay: 게임 파티창 그 줄 버프 아이콘 줄에 빨간 테두리 + '행진곡 빠짐!' 알약(파티창 오른쪽 바깥).
  다시 받을 때까지 남고(PartyWatch.marks), 파티창을 옮기면 다음 찾기에서 영역이 바뀌어 따라간다.
- ReadyPillOverlay: 쿨다운 추적 창 옆, 가능해진 줄 높이에 초록 '사용 가능!' 알약 + 창 가장자리까지 선(5초).

둘 다 클릭 통과·판독 캡처 제외(게임 위에 겹쳐도 판독이 이 그림을 읽지 않게).
둘 다 처음 나타난 뒤 blink.BLINK_SEC 동안 그림 투명도로 깜빡인다(0.75.1 — 창 hide/show 아님).
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

from . import blink

BORDER = QColor("#FF4D4D")
PILL_BG = QColor("#D93838")
PILL_TEXT = QColor("#FFFFFF")
PILL_PX = 18      # 빠짐 알약 글자(논리 px)
EXTRA_W = 420     # 파티 영역 오른쪽으로 더 덮는 폭(물리 px) — 알약 자리

READY_BG = QColor("#7CE0A0")
READY_TEXT = QColor("#0B3D24")
READY_PX = 20     # '사용 가능!' 글자
READY_LINE = 36   # 알약 → 목록 창 가장자리 선 길이(논리 px)
READY_TEXT_STR = "사용 가능!"


# 항상 위·테두리 없음·작업 표시줄 없음(창 종류는 OVERLAYS에 PartyMarkOverlay·ReadyPillOverlay로 등록)
_FLAGS = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool


def _font(px) -> QFont:
    font = QFont()
    font.setPixelSize(px)
    font.setBold(True)
    return font


def _pill_size(text, px):
    fm = QFontMetrics(_font(px))
    return fm.horizontalAdvance(text) + 24, fm.height() + 8


def _draw_pill(p, rect, text, fg, bg, px):
    p.setPen(QPen(fg, 2))
    p.setBrush(bg)
    p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 8, 8)
    p.setFont(_font(px))
    p.setPen(fg)
    p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), text)


class _ClickThroughOverlay(QWidget):
    def __init__(self) -> None:
        super().__init__(None, _FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.blinker = blink.Ticker(self)

    def hideEvent(self, event) -> None:
        self.blinker.stop()
        super().hideEvent(event)

    def _show_at(self, geometry: QRect) -> None:
        if self.geometry() != geometry:
            self.setGeometry(geometry)
        if not self.isVisible():
            self.show()
            from ..system.clickthrough import set_click_through
            set_click_through(self, True)
        self.update()


class PartyMarkOverlay(_ClickThroughOverlay):
    def __init__(self) -> None:
        super().__init__()
        from . import overlay_capture
        overlay_capture.watch(self)  # 판독 캡처 제외(OVERLAYS — 테스트가 이 줄로 찾음)
        self._scale = 1.0
        self.marks: list[tuple[tuple[int, int, int, int], int, str]] = []  # (테두리, 알약 x, 글자) — 영역 안 물리 px
        self.since: dict[str, float] = {}  # 글자 → 처음 나타난 시각(깜빡임 시작)

    def set_marks(self, region, marks) -> None:
        """region = 파티 목록 영역(물리 x, y, w, h), marks = [(테두리, 알약 x, 글자)]. 비면 숨김."""
        self.marks = list(marks)
        if not self.marks or region is None:
            self.since.clear()
            self.hide()
            return
        t = blink.now()
        texts = {text for _box, _x, text in self.marks}
        self.since = {text: self.since.get(text, t) for text in texts}  # 사라진 빠짐은 잊음 → 다시 빠지면 다시 깜빡임
        from .dpi import to_logical
        x, y, w, h = region
        lx, ly, lw, lh = to_logical(x, y, w + EXTRA_W, h + 8)
        self._scale = lw / float(w + EXTRA_W) if w + EXTRA_W else 1.0
        self._show_at(QRect(lx, ly, lw, lh))
        self.blinker.sync(lambda: any(blink.blinking(v) for v in self.since.values()))

    def pill_rect(self, box, pill_x, text) -> QRectF:
        w, h = _pill_size(text, PILL_PX)
        cy = (box[1] + box[3] / 2) * self._scale
        return QRectF(pill_x * self._scale, cy - h / 2, w, h)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self._scale
        for box, pill_x, text in self.marks:
            p.setOpacity(blink.alpha(self.since.get(text)))
            bx, by, bw, bh = (v * s for v in box)
            rect = QRectF(bx, by, bw, bh).adjusted(1, 1, -1, -1)
            p.setPen(QPen(BORDER, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect, 4, 4)
            pill = self.pill_rect(box, pill_x, text)
            if pill.left() > rect.right() + 2:  # 두 열: 테두리에서 알약까지 가는 선
                p.drawLine(QPointF(rect.right(), pill.center().y()), QPointF(pill.left(), pill.center().y()))
            _draw_pill(p, pill, text, PILL_TEXT, PILL_BG, PILL_PX)
        p.end()


class ReadyPillOverlay(_ClickThroughOverlay):
    """쿨다운 목록 창 옆 '사용 가능!' — 창이 화면 오른쪽 반이면 왼쪽 바깥, 왼쪽 반이면 오른쪽 바깥."""

    def __init__(self) -> None:
        super().__init__()
        from . import overlay_capture
        overlay_capture.watch(self)  # 판독 캡처 제외(OVERLAYS — 테스트가 이 줄로 찾음)
        self.ys: list[int] = []   # 목록 창 안 줄 가운데 y(논리 px)
        self.left = True          # True = 목록 창 왼쪽에 붙음
        self.since: float | None = None  # 알약이 (없다가) 처음 나타난 시각 — 알약은 5초만 떠서 내내 깜빡임

    def width_needed(self) -> int:
        return _pill_size(READY_TEXT_STR, READY_PX)[0] + READY_LINE

    def set_pills(self, list_geometry: QRect | None, ys, *, screen_center_x: int | None = None) -> None:
        """list_geometry = 목록 창 자리, ys = 가능해진 줄 가운데(창 안 y). 비면 숨김."""
        more = len(ys) > len(self.ys)
        self.ys = list(ys)
        if not self.ys or list_geometry is None:
            self.since = None
            self.hide()
            return
        if self.since is None or more:  # 새로 가능해진 줄이 생기면 다시 처음부터 깜빡임
            self.since = blink.now()
        center = screen_center_x if screen_center_x is not None else list_geometry.center().x()
        self.left = list_geometry.center().x() >= center
        w = self.width_needed()
        x = list_geometry.x() - w if self.left else list_geometry.right() + 1
        self._show_at(QRect(x, list_geometry.y(), w, list_geometry.height()))
        self.blinker.sync(lambda: blink.blinking(self.since))

    def pill_rect(self, y) -> QRectF:
        w, h = _pill_size(READY_TEXT_STR, READY_PX)
        x = 0 if self.left else self.width() - w
        return QRectF(x, y - h / 2, w, h)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(blink.alpha(self.since))
        for y in self.ys:
            pill = self.pill_rect(y)
            p.setPen(QPen(READY_BG, 3))
            edge = self.width() if self.left else 0
            p.drawLine(QPointF(pill.right() if self.left else pill.left(), y), QPointF(edge, y))
            _draw_pill(p, pill, READY_TEXT_STR, READY_TEXT, READY_BG, READY_PX)
        p.end()
