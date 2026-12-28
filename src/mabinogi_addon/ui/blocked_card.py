"""막혔을 때 게임 위 카드 + '방법 보기' 창(명세 docs/screen-edit-mode-spec.md 4부).

카드는 그리기와 누름만 — 언제 뜨는지는 공용 부품(overlay_host)과 메인 창이, 문구는 `blocked`가 정한다.
다른 오버레이와 다른 점: 단추를 눌러야 하므로 클릭이 통과하지 않는다(CLICK_THROUGH=False), 대신 눌러도 게임 포커스를 뺏지 않는다.
옮기지 않는다(버프 창 자리를 따라감).
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .. import blocked
from .overlay_base import TOP_FLAGS, MovableOverlay
from .palette import color

WIDTH = 280
STYLE = """
QLabel { color: #F2E8CB; font-size: 12px; background: transparent; }
QLabel#title { font-size: 14px; font-weight: bold; }
QPushButton#todo { color: white; background: %(warn)s; border: none; border-radius: 5px; padding: 5px 13px; font-size: 12px; font-weight: bold; }
QPushButton#close { color: #A8A3B5; background: transparent; border: none; font-size: 13px; }
QPushButton#close:hover { color: #F2E8CB; }
"""


class BlockedCard(MovableOverlay):
    pressed = Signal(str)   # 단추(이유)
    closed = Signal(str)    # ✕(이유)
    CLICK_THROUGH = False

    def __init__(self) -> None:
        super().__init__(flags=TOP_FLAGS | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet(STYLE % {"warn": color("warn", dark=True)})
        self.setFixedWidth(WIDTH)
        self.reason: str | None = None
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 9, 8, 12)
        v.setSpacing(4)
        head = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("title")
        head.addWidget(self.title, 1)
        self.close_btn = QPushButton("✕")
        self.close_btn.setObjectName("close")
        self.close_btn.setFixedSize(24, 24)
        self.close_btn.setToolTip("오늘은 그만 보기")
        head.addWidget(self.close_btn)
        v.addLayout(head)
        self.body = QLabel()
        self.body.setWordWrap(True)
        v.addWidget(self.body)
        v.addSpacing(3)
        self.button = QPushButton()
        self.button.setObjectName("todo")
        v.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeft)
        for b in (self.close_btn, self.button):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(lambda: self.closed.emit(self.reason or ""))
        self.button.clicked.connect(lambda: self.pressed.emit(self.reason or ""))

    def set_reason(self, key: str | None) -> None:
        if key is None or key == self.reason:
            return
        self.reason = key
        r = blocked.REASONS[key]
        self.title.setText(r.title)
        self.body.setText(r.todo.replace(". ", ".\n"))
        self.button.setText(r.button)
        self.layout().activate()
        self.setFixedHeight(self.layout().totalHeightForWidth(WIDTH))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(color("warn", dark=True)), 1))
        p.setBrush(QColor(22, 20, 30, 240))   # 화면 편집 패널과 같은 어두운 바탕
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 4, 4)
        p.end()

    def _can_drag(self) -> bool:
        return False


def card_pos(size, buff: QRect, buff_visible: bool, area: QRect) -> QPoint:
    """버프 창이 나올 자리. 버프 창이 떠 있으면(시간만 못 읽음) 가리지 않게 바로 아래, 자리가 없으면 위. 화면 밖으로는 안 나감."""
    x, y = buff.x(), buff.y()
    if buff_visible:
        y = buff.bottom() + 7
        if y + size.height() > area.bottom():
            y = buff.top() - 6 - size.height()
    return QPoint(max(area.left(), min(x, area.right() + 1 - size.width())),
                  max(area.top(), min(y, area.bottom() + 1 - size.height())))


class HowToDialog(QDialog):
    """'방법 보기' — 그 이유 하나만 그림 한 장, 맨 아래 문의하기."""
    inquiry = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("버프 목록 창 켜기")
        v = QVBoxLayout(self)
        v.setSpacing(10)
        top = QLabel(blocked.REASONS[blocked.MISSING].todo)
        top.setStyleSheet("font-size:15px; font-weight:700;")
        v.addWidget(top)
        from .guide_figure import guide_path
        picture = QLabel()
        full = QPixmap(str(guide_path("buff")))
        picture.setPixmap(full.copy(0, 150, 560, 315))   # 버프 목록 창이 있는 왼쪽만(전체 그림은 도움말에)
        v.addWidget(picture)
        note = QLabel("점선 안이 버프 목록 창이에요. 게임 화면에 보이면 앱이 알아서 찾아요.")
        note.setWordWrap(True)
        v.addWidget(note)
        row = QHBoxLayout()
        self.ask = QPushButton("그래도 안 나오면 문의하기")
        self.ask.clicked.connect(self._ask)
        row.addWidget(self.ask)
        row.addStretch(1)
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)

    def _ask(self) -> None:
        self.accept()
        self.inquiry.emit()
