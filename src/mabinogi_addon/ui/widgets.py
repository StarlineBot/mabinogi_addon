"""UI 공용 소형 위젯.

지금 단계는 레이아웃 확정을 위한 '껍데기'다. 동작(파일 선택, 영역 지정,
설정 저장)은 아직 연결하지 않고 자리만 잡는다.
"""

from __future__ import annotations

import math
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontInfo, QFocusEvent, QPainter, QPalette, QPen, QTextLayout, QTextOption
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QApplication, QBoxLayout, QCheckBox, QComboBox, QFormLayout, QFrame,
                               QHBoxLayout, QLabel, QMessageBox, QScrollArea, QSizePolicy, QSpinBox, QStyle, QVBoxLayout,
                               QWidget)
from .palette import color


FEATURE_HEADER_ACTION_SIZE = 26  # logical pixels; shared with the help action


def wrapping_row(left, right):
    """Keep two control groups inline, wrapping the second at its native minimum width."""
    form = QFormLayout()
    form.setContentsMargins(0, 0, 0, 0)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    groups = []
    for layout in (left, right):
        body = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        body.setLayout(layout)
        groups.append(body)
    form.addRow(*groups)
    return form


class CapturePathLabel(QLabel):
    """Wrap unbroken paths without imposing their minimum word width."""

    def __init__(self):
        super().__init__()
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setStyleSheet(f"color:{color('muted')};")
        policy = self.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        self.setSizePolicy(policy)

    def _text_layout(self, width):
        layout = QTextLayout(self.text(), self.font())
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        height = 0
        layout.beginLayout()
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(max(1, width))
            line.setPosition(QPointF(0, height))
            height += line.height()
        layout.endLayout()
        return layout, math.ceil(height)

    def heightForWidth(self, width):
        return self._text_layout(width)[1]

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        self._text_layout(self.width())[0].draw(painter, QPointF())
        painter.end()


_WHEEL_VALUE_WIDGETS = (QAbstractSpinBox, QComboBox)


class _WheelGuard(QObject):
    """앱 전체 숫자 칸·드롭다운: 클릭(포커스)한 칸만 휠로 값이 바뀐다(12-19 사용자 결정 '클릭한 뒤에만 — 앱 전체').
    포커스 없는 칸 위의 휠은 무시하고 부모(페이지·스크롤 영역)로 넘겨 화면이 내려가게 한다 — 스크롤하다 120초가 122초로 바뀌던 문제.
    휠로 포커스를 가져가지 않게 WheelFocus 칸은 처음 그려질 때(Polish) StrongFocus로 바꾼다."""

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.Polish and isinstance(watched, _WHEEL_VALUE_WIDGETS):
            if watched.focusPolicy() == Qt.FocusPolicy.WheelFocus:
                watched.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        elif kind == QEvent.Type.Wheel and isinstance(watched, _WHEEL_VALUE_WIDGETS) and not watched.hasFocus():
            event.ignore()  # 처리 안 함 → Qt가 부모로 넘김(스크롤)
            return True
        return False


_wheel_guard: _WheelGuard | None = None


def install_wheel_guard(app=None) -> None:
    """앱에 휠 가드를 한 번만 건다(앱 시작·MainWindow 생성 때 — 여러 번 불러도 하나)."""
    global _wheel_guard
    app = app or QApplication.instance()
    if app is None:
        return
    if _wheel_guard is None:
        _wheel_guard = _WheelGuard(app)
    app.removeEventFilter(_wheel_guard)
    app.installEventFilter(_wheel_guard)


class _SideScroll(QScrollArea):
    """오른쪽 설정 칸 스크롤(12-19 사용자 결정 '오른쪽만 스크롤'). 두 칸일 때는 높이를 차지하지 않아(Ignored)
    페이지 높이는 왼쪽 목록이 정하고, 설정이 길면 이 칸만 자기 안에서 스크롤한다.
    내용 최소 높이는 '현재 폭에서 실제로 필요한 높이'로 고정 — 넘칠 때 찌그러지지 않고 스크롤(main_window._VScroll과 같은 까닭)."""

    def __init__(self, panel):
        super().__init__()
        self.setObjectName("trackerSideScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)  # 높이는 감싼 상자(right_box)가 정함
        self.setStyleSheet("QScrollArea#trackerSideScroll, QScrollArea#trackerSideScroll > QWidget > QWidget"
                           " { background: transparent; }")
        self.setWidget(panel)
        panel.installEventFilter(self)

    def needed_height(self, width: int) -> int:
        panel = self.widget()
        layout = panel.layout()
        height = layout.heightForWidth(width) if layout is not None and layout.hasHeightForWidth() else -1
        return height if height > 0 else panel.sizeHint().height()

    def _fit(self):
        self.widget().setMinimumHeight(self.needed_height(self.viewport().width()))

    def resizeEvent(self, event):
        self._fit()
        super().resizeEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            self._fit()
        return super().eventFilter(watched, event)


class TrackerColumns(QBoxLayout):
    """기본 두 열을 유지하고 실제 최소 폭이 넘칠 때만 세로로 배치한다.
    오른쪽 설정 칸은 자기 스크롤 영역(right_scroll) 안 — 두 열이면 그 칸만 스크롤하고 왼쪽 목록·'＋ 추가' 줄은 늘 보인다(12-19).
    한 칸(세로)으로 접히면 설정 칸은 제 높이대로 펼쳐 페이지 전체가 스크롤한다."""

    def __init__(self, left, right):
        super().__init__(QBoxLayout.Direction.LeftToRight)
        self.setSpacing(14)
        self.left, self.right = left, right
        self.right_scroll = _SideScroll(right)
        # 스크롤 칸을 감싼 상자 — 아래 여백(set_bottom_reserve)으로 떠 있는 얼굴 자리를 비운다(막대까지 그 위에서 끝남)
        self.right_box = QWidget()
        self.right_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        box = QVBoxLayout(self.right_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.right_scroll)
        self.addWidget(left, 1)
        self.addWidget(self.right_box, 1)

    def set_bottom_reserve(self, pixels: int) -> None:
        """오른쪽 칸 아래 비울 높이(창 오른쪽 아래 떠 있는 캐릭터 얼굴 자리)."""
        self.right_box.layout().setContentsMargins(0, 0, 0, pixels)

    @property
    def stacked(self):
        return self.direction() == QBoxLayout.Direction.TopToBottom

    def _bar(self) -> int:
        return self.right_scroll.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent, None, self.right_scroll)

    def fit_width(self, width):
        margins = self.parentWidget().layout().contentsMargins()
        available = width - margins.left() - margins.right()
        widths = [max(w.minimumSizeHint().width(), w.minimumWidth()) for w in (self.left, self.right)]  # 오른쪽은 스크롤 안 설정 칸 기준
        widths[1] += self._bar()  # 오른쪽 칸 스크롤 막대 자리
        required = self.spacing() + sum(widths)
        direction = (QBoxLayout.Direction.TopToBottom if required > available
                     else QBoxLayout.Direction.LeftToRight)
        if direction != self.direction():
            self.setDirection(direction)
        self.right_scroll.setMinimumWidth(widths[1])
        if self.stacked:  # 세로로 접힘: 설정 칸을 제 높이대로(안쪽 스크롤 없음)
            self.right_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
            self.right_scroll.setFixedHeight(self.right_scroll.needed_height(available))
        else:
            self.right_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
            self.right_scroll.setMinimumHeight(0)
            self.right_scroll.setMaximumHeight(16777215)


class WrapRow(QWidget):
    """한 줄에 두 묶음 — 좁아 다 안 들어가면 두 번째 묶음만 다음 줄로(버프·디버프 탭 위 2줄: 잠금 세 칸 + 체크박스, 명세 17절)."""

    def __init__(self, first, second, spacing: int = 16, parent=None):
        super().__init__(parent)
        self.first, self.second = first, second
        self._box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._box.setContentsMargins(0, 0, 0, 0)
        self._box.setSpacing(spacing)
        self._box.addWidget(first)
        self._box.addWidget(second)
        self._box.addStretch(1)

    @property
    def wrapped(self) -> bool:
        return self._box.direction() == QBoxLayout.Direction.TopToBottom

    def _need(self) -> int:
        return self.first.minimumSizeHint().width() + 16 + self.second.sizeHint().width()

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(max(self.first.minimumSizeHint().width(), self.second.minimumSizeHint().width()))
        return hint

    def resizeEvent(self, event):
        direction = (QBoxLayout.Direction.TopToBottom if self._need() > event.size().width()
                     else QBoxLayout.Direction.LeftToRight)
        if direction != self._box.direction():
            self._box.setDirection(direction)
            self._box.setSpacing(4 if direction == QBoxLayout.Direction.TopToBottom else 16)
        super().resizeEvent(event)


class EqualRow(QWidget):
    """같은 너비 칸 한 줄(잠금 세 칸) — 최소 폭 = 가장 넓은 칸 × 칸 수(스타일·글꼴·배율이 바뀌어도 그때 다시 계산).
    위 2줄(명세 17절)에서 늘어나지 않는 자리에 놓여도 '불투명도 100 %'가 잘리지 않게."""

    def __init__(self, layout, widgets, parent=None):
        super().__init__(parent)
        self._widgets = tuple(widgets)
        layout.setContentsMargins(0, 0, 0, 0)
        self.setLayout(layout)

    def _width(self) -> int:
        widest = max(max(w.sizeHint().width(), w.minimumSizeHint().width(), w.minimumWidth()) for w in self._widgets)
        return widest * len(self._widgets) + self.layout().spacing() * (len(self._widgets) - 1)

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(max(hint.width(), self._width()))
        return hint

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setWidth(max(hint.width(), self._width()))
        return hint


class MinWidthPanel(QWidget):
    """최소 폭을 함수로 더 거는 칸 — 버프·디버프 왼쪽 칸(명세 17절): 잠금 줄이 위로 갔어도 두 칸 → 한 칸 접힘 조건(15절)은
    예전처럼 '잠금 세 칸 각자 최소 폭의 합'으로 둔다."""

    min_width = None

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        if self.min_width is not None:
            hint.setWidth(max(hint.width(), self.min_width()))
        return hint


class ElidedLabel(QLabel):
    """넘치면 줄마다 끝을 '…'로 줄이고 전체 글자는 툴팁으로(버프·디버프 위 1줄 상태 문구, 명세 17절 — QA 50a07f9).
    높이는 그대로 줄 수만큼(여러 줄 안내도 배치 재판정에 그대로 전달), 최소 폭만 작게."""

    MIN_CHARS = 8

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setWordWrap(False)

    def minimumSizeHint(self):
        from PySide6.QtCore import QSize
        fm = self.fontMetrics()
        m = self.contentsMargins()
        return QSize(fm.averageCharWidth() * self.MIN_CHARS + fm.horizontalAdvance("…") + m.left() + m.right(),
                     super().sizeHint().height())

    def _lines(self, width: int) -> list[str]:
        from PySide6.QtCore import Qt
        fm = self.fontMetrics()
        return [fm.elidedText(line, Qt.TextElideMode.ElideRight, width) for line in self.text().split("\n")]

    def _update_tip(self) -> None:
        full = self.text()
        self.setToolTip(full if self._lines(self.contentsRect().width()) != full.split("\n") else "")

    def setText(self, text: str) -> None:
        super().setText(text)
        self._update_tip()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_tip()

    def paintEvent(self, _event):
        from PySide6.QtGui import QPainter
        rect = self.contentsRect()
        painter = QPainter(self)
        self.style().drawItemText(painter, rect, int(self.alignment()), self.palette(), self.isEnabled(),
                                  "\n".join(self._lines(rect.width())), self.foregroundRole())
        painter.end()


def divider() -> QWidget:
    """탭 머리 구분선과 같은 모양의 가로줄."""
    line = QWidget()
    line.setFixedHeight(1)
    line.setStyleSheet("background:palette(mid);")
    return line


class SuffixSpinBox(QSpinBox):
    """suffix(' 만' 등)가 있어도 숫자 입력이 막히지 않는 스핀박스.

    기본 QSpinBox는 커서가 suffix 뒤에 놓이면(칸을 클릭하면 보통 맨 뒤=suffix 뒤로
    간다) 타이핑이 전부 무시된다. 그래서:
    - 포커스가 들어오면 숫자를 전체 선택해 바로 타이핑하면 덮어쓰게 하고,
    - 커서가 suffix 영역으로 들어가면 숫자 끝(suffix 앞)으로 되돌린다.
    """

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.lineEdit().cursorPositionChanged.connect(self._clamp_cursor)

    def _max_cursor(self) -> int:
        return len(self.lineEdit().text()) - len(self.suffix())

    def _clamp_cursor(self, _old: int, new: int) -> None:
        limit = self._max_cursor()
        if new > limit:
            self.lineEdit().setCursorPosition(limit)  # suffix 앞으로 되돌림

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        self.lineEdit().selectAll()  # 포커스 즉시 전체 선택 → 타이핑하면 교체


def checkbox(text: str = "") -> QCheckBox:
    """체크박스를 글자 너비만큼만 차지하게 만든다.

    세로/stretch 레이아웃에 넣으면 체크박스가 가로로 꽉 늘어나, 그 줄의 빈 공간을
    클릭해도 토글돼 버린다(앱을 클릭하려다 설정이 바뀌는 문제). 가로 정책을 Maximum으로
    두면 sizeHint 너비(체크표시+이름)만 차지해 그 영역만 클릭에 반응한다.
    """
    cb = QCheckBox(text)
    cb.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return cb


class SwitchButton(QAbstractButton):
    """기능 켜기·끄기 스위치(명세 14.5): 홈과 같은 그린 둥근 스위치 + 옆에 기능 이름 글자.

    체크박스와 같은 API(setChecked·isChecked·toggled·setText)라 기존 연결을 그대로 쓴다. 이모지·글꼴 의존 없음.
    색: 켜짐 = 강조(accent), 꺼짐 = 회색 트랙.
    """

    TRACK_W, TRACK_H, GAP = 36, 20, 8

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        metrics = self.fontMetrics()
        text_w = metrics.horizontalAdvance(self.text()) + self.GAP if self.text() else 0
        return QSize(self.TRACK_W + text_w + 2, max(self.TRACK_H, metrics.height()) + 4)

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = (self.height() - self.TRACK_H) / 2
        on = self.isChecked()
        track = QColor(color("accent")) if on else self.palette().color(QPalette.ColorRole.Mid)
        if not self.isEnabled():
            track.setAlpha(110)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(1, y, self.TRACK_W, self.TRACK_H), self.TRACK_H / 2, self.TRACK_H / 2)
        p.setBrush(QColor("#ffffff"))
        knob = self.TRACK_H - 6
        p.drawEllipse(QRectF(1 + (self.TRACK_W - knob - 3 if on else 3), y + 3, knob, knob))
        if self.text():
            p.setPen(self.palette().color(QPalette.ColorGroup.Active if self.isEnabled() else QPalette.ColorGroup.Disabled,
                                          QPalette.ColorRole.WindowText))
            rect = self.rect().adjusted(self.TRACK_W + self.GAP + 1, 0, 0, 0)
            p.drawText(rect, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self.text())
        if self.hasFocus():
            pen = QPen(QColor(color("accent")), 1, Qt.PenStyle.DotLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(0.5, y - 1.5, self.TRACK_W + 1, self.TRACK_H + 3), self.TRACK_H / 2, self.TRACK_H / 2)
        p.end()


def switch(text: str = "") -> SwitchButton:
    return SwitchButton(text)


def feature_switch(key: str, text: str) -> SwitchButton:
    """설정(setup_state)의 기능 사용 값과 묶인 스위치."""
    return _bind_feature(key, switch(text))


def feature_checkbox(key: str, text: str) -> QCheckBox:
    return _bind_feature(key, checkbox(text))


def _bind_feature(key, cb):
    from ..setup_state import enabled, save_enabled

    cb.setChecked(enabled(key))

    def save(value):
        try:
            save_enabled(key, value)
        except OSError:
            cb.blockSignals(True)
            cb.setChecked(enabled(key))
            cb.blockSignals(False)
            QMessageBox.warning(cb, "설정 저장 실패", "사용 설정을 저장하지 못했어요. 쓰기 권한을 확인하세요.")

    cb.toggled.connect(save)
    return cb


def icon_slot(placeholder: str = "▣") -> QLabel:
    """아이콘 미리보기 칸. 나중에 QPixmap을 setPixmap으로 채운다."""
    slot = QLabel(placeholder)
    slot.setAlignment(Qt.AlignmentFlag.AlignCenter)
    slot.setFixedSize(44, 44)
    slot.setStyleSheet(
        "border:1px solid palette(mid); border-radius:6px;"
        "font-size:22px; color:palette(mid); background:palette(base);"
    )
    return slot


def hint_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)  # 긴 안내문이 한 줄로 창 폭을 강제하지 않게(여러 줄로 접힘)
    lbl.setStyleSheet(f"color:{color('muted')};")
    return lbl


NEXON_CREDIT = "Data based on NEXON Open API"
VOICE_CREDIT = "목소리: ElevenLabs (elevenlabs.io)"


def credit_label(text: str) -> QLabel:
    """출처 표기 한 줄 — 작은 회색 글씨(넥슨 오픈 API·ElevenLabs 무료 요금제 표기, 기획 11-26)."""
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setObjectName("creditLabel")
    lbl.setStyleSheet(f"color:{color('muted')}; font-size:10px;")
    return lbl


def section_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet("font-weight:600;")
    return lbl


def callout(text: str, icon: str = "⚠") -> QLabel:
    """꼭 알아야 할 제약·주의를 눈에 띄게 보여주는 호박색 박스.

    회색 각주(hint_label)로 묻히면 놓치기 쉬운 '제약'(예: 같은 아이콘은 구분 불가)을
    테두리·배경 있는 콜아웃으로 승격한다. 색은 라이트/다크 테마 모두에서 읽히게
    반투명 호박색을 쓴다.
    """
    lbl = QLabel(f"{icon}  {text}" if icon else text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet(
        "QLabel { background: rgba(230,160,30,0.12);"
        " border:1px solid rgba(230,160,30,0.55);"
        f" border-radius:7px; padding:8px 10px; color:{color('warn')}; }}"
    )
    return lbl


class FeatureHeader(QWidget):
    """Shared feature title, muted summary and divider; settings keep their own header."""

    def __init__(self, title, description, help_widget=None, parent=None, *, switches=()):
        """switches: 제목 바로 옆 '사용' 스위치(ui/use_switch — 모든 기능 화면이 같은 자리, 화면 편집 명세 3부 4번)."""
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel(title)
        self.title.setWordWrap(not switches)  # 스위치가 있으면 제목은 한 줄(줄바꿈하면 스위치 자리 때문에 일찍 꺾임)
        row.addWidget(self.title, 0 if switches else 1)
        for button in switches:
            row.addSpacing(12)
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        if switches:
            row.addStretch(1)
        if help_widget is not None:
            row.addWidget(help_widget, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(row)
        from .feature_copy import DESCRIPTIONS
        self.description = QLabel(DESCRIPTIONS.get(title, description))
        self.description.setWordWrap(True)
        self.description.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        layout.addWidget(self.description)
        self.divider = QWidget()
        self.divider.setFixedHeight(1)
        self.divider.setStyleSheet("background:palette(mid);")
        layout.addWidget(self.divider)
        self._fit_title()

    def _fit_title(self):
        font = self.font()
        font.setPixelSize(round(QFontInfo(font).pixelSize() * 7 / 6))
        font.setBold(True)
        self.title.setFont(font)
        self.title.setMinimumHeight(max(FEATURE_HEADER_ACTION_SIZE, self.title.fontMetrics().height()))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "title"):
            self._fit_title()
