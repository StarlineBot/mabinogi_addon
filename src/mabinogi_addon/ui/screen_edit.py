"""화면 편집 모드(docs/screen-edit-mode-spec.md 2부, 12-19 — 0.75.0부터 모두에게 공개).

켜면: 게임 모니터 전체에 반투명 막·격자·가운데 십자선(클릭은 막이 받음 — 게임으로 안 넘어감) + 떠 있는 패널.
패널에서 체크한 오버레이는 '위치 잠금'을 풀어 견본을 띄우고(각 탭 버튼과 같은 경로), 끝내기(Esc)에서 다시 잠근다.
편집 중에는 끌기가 격자에 붙고(설정과 상관없이), 판독·알림은 멈춘다(전투 보조 일시정지와 같은 경로, 견본은 보임).

오버레이마다 다른 잠금·저장 방식은 Target의 함수 넷으로 감싼다 — 목록은 screen_edit_targets.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
                               QWidget)

COMBAT, CONVENIENCE = "전투 보조", "편의 기능"
GROUPS = (COMBAT, CONVENIENCE)
DIM_ALPHA = 70  # 막 어둡기(검정 알파)
GRID_COLOR = QColor(255, 255, 255, 38)
CROSS_COLOR = QColor(0, 209, 167, 120)  # 민트
HOLD_MS = 700
RESET_TEXT = "체크한 창 기본 자리로"
RESET_MARK = "↺"
NOTICE_MS = 3000  # 편집 중 버튼 모양 유지·견본 다시 올리기 주기

_active = False


def active() -> bool:
    """편집 중인가 — 격자 맞춤(grid.enabled)·일시정지 중 견본 보이기가 이걸 본다."""
    return _active


def sample(locked: bool) -> bool:
    """편집 중 잠금이 풀린 견본 창은 일시정지·게임 앞 여부와 상관없이 보인다(잠긴 실제 알림은 그대로 멈춤)."""
    return _active and not locked


@dataclass
class Target:
    """편집 목록 한 줄. 함수는 부를 때마다 지금 상태를 읽는다(탭 버튼과 같은 결과가 나오게 탭 경로를 부름)."""
    key: str
    label: str
    group: str
    enabled: Callable[[], bool]  # 기능이 켜져 있나(처음 목록은 켠 것만)
    unlocked: Callable[[], bool]  # 지금 잠금이 풀려 견본이 떠 있나
    set_unlocked: Callable[[bool], None]  # 탭 '위치 잠금'과 같은 경로로 풀기/잠그기(잠글 때 저장)
    allowed: Callable[[], bool] = lambda: True  # 제작자 전용 기능은 제작자만
    reset: Callable[[], None] | None = None  # 기본 자리로(없으면 그 줄은 건너뜀)
    buttons: tuple = ()  # 이 줄이 쓰는 탭 '위치 잠금' 버튼 — 편집 중엔 보이는 모양을 편집 전 그대로 둔다(QA 반려 12-19)


class ButtonFreeze:
    """편집 중 탭 '위치 잠금' 버튼 모양 고정 — 체크·모두 보기가 안에서 버튼을 눌러도 앱 화면은 '위치 잠금됨' 그대로
    (사용자 12-19 '선택할 때마다 풀리나? 불안'). 실제 상태(isChecked)는 바뀌므로 다른 코드가 읽는 값은 그대로 맞다.
    편집 중엔 버튼을 마우스로 누를 수 없게(모양과 실제가 어긋난 채 눌리지 않게) — 끝내기에서 원래대로."""

    def __init__(self, button) -> None:
        self.button = button
        self.text = button.text()
        self.checked = button.isChecked()
        self.style = button.styleSheet()
        self.transparent = button.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        from .settings_layout import lock_style
        from .palette import color
        if self.checked:
            look = (f"QPushButton, QPushButton:checked:enabled {{ background:{color('accent')}; "
                    f"color:{color('on-accent')}; border-color:{color('accent')}; }}")
        else:
            look = ("QPushButton:checked:enabled { background:palette(button); color:palette(button-text);"
                    " border-color:palette(mid); }")
        self._style = (self.style or lock_style()) + look
        button.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.hold()

    def hold(self) -> None:
        """탭 처리기가 글자·모양을 바꿨어도 편집 전 모양으로(편집 중 주기적으로)."""
        button = self.button
        if button.text() != self.text:
            button.setText(self.text)
        if button.styleSheet() != self._style:
            button.setStyleSheet(self._style)

    def release(self) -> None:
        button = self.button
        button.setStyleSheet(self.style)
        button.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, self.transparent)
        if button.isChecked() == self.checked:
            button.setText(self.text)
        else:  # 끝내기 뒤 상태가 편집 전과 다르면 그 상태 글자로(보통은 다시 잠겨 같음)
            from .settings_layout import set_lock_text
            set_lock_text(button, button.isChecked())


def grid_icon(color: str, size: int = 14) -> QPixmap:
    """'화면 편집' 버튼의 격자 모양(이모지 금지 — 직접 그림, 홈 집 아이콘과 같은 굵기)."""
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(2)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 1.5)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    s = float(size)
    p.drawRoundedRect(QRectF(1.5, 1.5, s - 3, s - 3), 1.5, 1.5)
    for t in (s / 3 + 0.5, 2 * s / 3 - 0.5):
        p.drawLine(QPointF(t, 1.5), QPointF(t, s - 1.5))
        p.drawLine(QPointF(1.5, t), QPointF(s - 1.5, t))
    p.end()
    return pixmap


class EditBackdrop(QWidget):
    """한 모니터를 덮는 막: 어둡게 + 격자(화면 가운데 기준, grid.size()) + 가운데 십자선. 클릭은 막이 받는다."""

    escape = Signal()
    pressed = Signal()  # 막을 눌렀다 → 패널·견본을 다시 위로(QA 반려 12-19)

    def __init__(self, geometry: QRect, cell: int) -> None:
        # 막은 포커스·활성화를 받지 않는다(Windows WS_EX_NOACTIVATE) — 눌러도 막이 맨 위로 올라와 패널·견본을 가리지 않게
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(geometry)
        self.cell = max(4, int(cell))

    def lines(self) -> tuple[list[int], list[int]]:
        """격자 세로·가로 선 위치(위젯 좌표) — 화면 가운데를 지나도록."""
        w, h, s = self.width(), self.height(), self.cell
        return list(range(w // 2 % s, w, s)), list(range(h // 2 % s, h, s))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, DIM_ALPHA))
        xs, ys = self.lines()
        p.setPen(QPen(GRID_COLOR, 1))
        for x in xs:
            p.drawLine(x, 0, x, self.height())
        for y in ys:
            p.drawLine(0, y, self.width(), y)
        p.setPen(QPen(CROSS_COLOR, 1))
        p.drawLine(self.width() // 2, 0, self.width() // 2, self.height())
        p.drawLine(0, self.height() // 2, self.width(), self.height() // 2)
        p.end()

    def mousePressEvent(self, event) -> None:
        self.pressed.emit()
        super().mousePressEvent(event)

    def changeEvent(self, event) -> None:
        if event.type() == event.Type.ActivationChange and self.isActiveWindow():
            self.pressed.emit()  # 어쩌다 활성화돼도 패널·견본을 다시 위로
        super().changeEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.escape.emit()
            return
        super().keyPressEvent(event)


PANEL_STYLE = """
#screenEditPanel { background: rgba(22,20,30,235); border: 1px solid #00D1A7; border-radius: 10px; }
QLabel { color: #F2E8CB; font-size: 13px; background: transparent; }
QLabel#title { font-size: 17px; font-weight: bold; }
QLabel#group { color: #8FE3CF; font-size: 13px; font-weight: bold; padding-top: 6px; }
QLabel#hint { color: #A8A3B5; font-size: 12px; }
QCheckBox { color: #F2E8CB; font-size: 13px; spacing: 6px; background: transparent; }
QCheckBox#off { color: #8C879A; }
QCheckBox::indicator { width: 13px; height: 13px; border: 1px solid #8C879A; border-radius: 3px; background: #1C1A24; }
QCheckBox::indicator:checked { background: #00D1A7; border-color: #8FE3CF; }
QPushButton { color: #F2E8CB; background: #2E2A3A; border: 1px solid #4A4458; border-radius: 6px;
              padding: 5px 10px; font-size: 13px; }
QPushButton:hover { border-color: #00D1A7; }
QPushButton:disabled { color: #6E6980; border-color: #3A3546; }
QComboBox { color: #F2E8CB; background: #2E2A3A; border: 1px solid #4A4458; border-radius: 6px;
            padding: 3px 8px; font-size: 13px; }
QComboBox QAbstractItemView { color: #F2E8CB; background: #2E2A3A; selection-background-color: #00A884; }
QLabel#notice { color: #8FE3CF; font-size: 12px; }
QPushButton#done { background: #00A884; border-color: #00D1A7; color: white; font-weight: bold; }
"""


class EditPanel(QFrame):
    """떠 있는 '화면 편집' 패널(제목 줄을 끌어 옮김). 목록은 controller가 채운다."""

    toggled = Signal(str, bool)
    show_off_changed = Signal(bool)
    show_all = Signal()
    hide_all = Signal()
    reset_checked = Signal()
    grid_size_changed = Signal(int)
    finish = Signal()

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setObjectName("screenEditPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(PANEL_STYLE)
        self.boxes: dict[str, QCheckBox] = {}
        self._drag: QPoint | None = None
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(4)
        self.title = QLabel("화면 편집")
        self.title.setObjectName("title")
        self.title.setCursor(Qt.CursorShape.SizeAllCursor)
        v.addWidget(self.title)
        hint = QLabel("체크하면 견본이 떠요. 끌어서 옮기면 격자에 맞춰 붙어요.")
        hint.setObjectName("hint")
        v.addWidget(hint)
        self._list = QVBoxLayout()
        self._list.setSpacing(4)
        v.addLayout(self._list)
        self.show_off = QCheckBox("끈 기능도 목록에 보이기")
        self.show_off.toggled.connect(self.show_off_changed)
        v.addSpacing(6)
        v.addWidget(self.show_off)
        from .. import config
        size_row = QHBoxLayout()  # 격자 크기 — 설정의 격자 크기와 같은 값(QA 반려 12-19)
        size_row.setSpacing(6)
        size_row.addWidget(QLabel("격자 크기"))
        self.grid_size = QComboBox()
        for px in config.GRID_SIZES:
            self.grid_size.addItem(f"{px} px", px)
        self.set_grid_size(config.load_grid_size())
        self.grid_size.currentIndexChanged.connect(
            lambda _i: self.grid_size_changed.emit(int(self.grid_size.currentData())))
        size_row.addWidget(self.grid_size)
        size_row.addStretch(1)
        v.addSpacing(2)
        v.addLayout(size_row)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.all_btn = QPushButton("모두 보기")
        self.none_btn = QPushButton("모두 숨기기")
        for btn, sig in ((self.all_btn, self.show_all), (self.none_btn, self.hide_all)):
            btn.clicked.connect(sig)
            row.addWidget(btn)
        v.addSpacing(4)
        v.addLayout(row)
        self.reset_btn = QPushButton(RESET_TEXT)  # 동작 그대로 쓴 글자(QA 반려 12-19 '무슨 뜻인지 알기 어려움')
        self.reset_btn.clicked.connect(self.reset_checked)
        self.set_reset_enabled(False)
        v.addWidget(self.reset_btn)
        self.done_btn = QPushButton("끝내기 (위치 저장)")
        self.done_btn.setObjectName("done")
        self.done_btn.setToolTip("체크한 창을 모두 잠그고 위치를 저장해요. Esc도 같아요.")
        self.done_btn.clicked.connect(self.finish)
        v.addSpacing(2)
        v.addWidget(self.done_btn)
        self.notice = QLabel("")
        self.notice.setObjectName("notice")
        self.notice.setWordWrap(True)
        self.notice.hide()
        v.addWidget(self.notice)
        from PySide6.QtCore import QTimer
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(self._hide_notice)
        from PySide6.QtGui import QKeySequence, QShortcut
        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)  # 막이 포커스를 안 받으므로 Esc는 앱 어디서든 끝내기
        esc.setContext(Qt.ShortcutContext.ApplicationShortcut)
        esc.activated.connect(self.finish)

    def set_grid_size(self, px: int) -> None:
        idx = self.grid_size.findData(int(px))
        if idx >= 0 and idx != self.grid_size.currentIndex():
            self.grid_size.blockSignals(True)
            self.grid_size.setCurrentIndex(idx)
            self.grid_size.blockSignals(False)

    def set_reset_enabled(self, on: bool) -> None:
        self.reset_btn.setEnabled(on)
        self.reset_btn.setToolTip(
            f"{RESET_MARK} 표시가 있는 창 중 체크한 것을 처음 자리로 옮겨요. 저장은 끝낼 때 해요." if on
            else f"기본 자리가 있는 창({RESET_MARK} 표시)을 체크하세요.")

    def show_notice(self, text: str, ms: int = NOTICE_MS) -> None:
        self.notice.setText(text)
        self.notice.show()
        self.adjustSize()
        self._notice_timer.start(ms)

    def _hide_notice(self) -> None:
        self.notice.hide()
        self.adjustSize()

    def set_rows(self, rows: list[tuple]) -> None:
        """rows: (key, label, group, checked, enabled[, has_reset]). 묶음마다 두 칸 격자. 끈 기능은 흐린 글자.
        기본 자리가 있는 창은 이름 뒤 ↺ 표시·툴팁(QA 반려 12-19)."""
        _clear(self._list)
        self.boxes = {}
        for group in GROUPS:
            mine = [r for r in rows if r[2] == group]
            if not mine:
                continue
            label = QLabel(group)
            label.setObjectName("group")
            self._list.addWidget(label)
            grid = QGridLayout()
            grid.setHorizontalSpacing(18)
            grid.setVerticalSpacing(3)
            for i, (key, text, _g, checked, on, *rest) in enumerate(mine):
                has_reset = bool(rest and rest[0])
                box = QCheckBox(f"{text} {RESET_MARK}" if has_reset else text)
                box.setChecked(checked)
                tips = []
                if has_reset:
                    tips.append(f"'{RESET_TEXT}'로 처음 자리에 돌아가는 창이에요.")
                if not on:
                    box.setObjectName("off")
                    tips.append("꺼진 기능이에요. 자리만 미리 잡을 수 있어요(기능은 켜지지 않아요).")
                if tips:
                    box.setToolTip("\n".join(tips))
                box.toggled.connect(lambda on_, k=key: self.toggled.emit(k, on_))
                grid.addWidget(box, i // 2, i % 2)
                self.boxes[key] = box
            self._list.addLayout(grid)
        self.adjustSize()

    def paintEvent(self, event) -> None:  # 반투명 둥근 배경(스타일시트 배경은 WA_TranslucentBackground에서 안 칠해짐)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#00D1A7"), 1))
        p.setBrush(QColor(22, 20, 30, 235))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag = None
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.finish.emit()
            return
        super().keyPressEvent(event)


def _object_particle(text: str) -> str:
    """마지막 글자 받침에 맞는 목적격 조사(을/를). 한글이 아니면 '를'."""
    last = text.rstrip()[-1:] if text.strip() else ""
    if "가" <= last <= "힣":
        return "을" if (ord(last) - 0xAC00) % 28 else "를"
    return "를"


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()  # 지우기 전 바로 안 보이게(deleteLater는 다음 이벤트 루프에서)
            widget.setParent(None)
            widget.deleteLater()
        else:
            child = item.layout()
            if child is not None:
                _clear(child)
                child.setParent(None)


class ScreenEdit:
    """편집 켜기·끄기와 목록 상태. targets_fn은 부를 때마다 지금 기능 목록을 돌려준다.

    pause(on, before) — 판독·알림 멈춤/복귀(on=False일 때 before는 편집 전 일시정지 상태).
    screen_fn — 막을 띄울 모니터 geometry(게임 창이 있는 모니터).
    """

    def __init__(self, targets_fn: Callable[[], list[Target]], *, pause: Callable[[bool], None],
                 is_paused: Callable[[], bool], screen_fn: Callable[[], QRect] | None = None,
                 cell_fn: Callable[[], int] | None = None, on_change: Callable[[bool], None] | None = None) -> None:
        self._targets_fn = targets_fn
        self._pause = pause
        self._is_paused = is_paused
        self._screen_fn = screen_fn or _primary_geometry
        self._cell_fn = cell_fn or _grid_size
        self._on_change = on_change
        self.backdrop: EditBackdrop | None = None
        self.panel: EditPanel | None = None
        self._raised: set[int] = set()
        self.checked: set[str] = set()
        self._was_paused = False
        self._targets: dict[str, Target] = {}
        self._frozen: list[ButtonFreeze] = []
        self._hold_timer = None

    @property
    def running(self) -> bool:
        return self.panel is not None

    def targets(self) -> dict[str, Target]:
        return {t.key: t for t in self._targets_fn() if t.allowed()}

    def start(self) -> None:
        global _active
        if self.running:
            self.panel.raise_()
            self.panel.activateWindow()
            return
        _active = True
        self._was_paused = bool(self._is_paused())
        if not self._was_paused:
            self._pause(True)
        self._targets = self.targets()
        seen = set()
        for target in self._targets.values():  # 탭 잠금 버튼 모양은 편집 전 그대로(QA 반려 12-19)
            for button in target.buttons:
                if button is not None and id(button) not in seen:
                    seen.add(id(button))
                    self._frozen.append(ButtonFreeze(button))
        # 처음 체크 = 이미 풀어 둔 것 + 켠 기능(사용자 12-19 '사용하는 건 기본이 노출되는 게 나을 듯')
        self.checked = {k for k, t in self._targets.items() if t.unlocked() or t.enabled()}
        geo = self._screen_fn()
        self.backdrop = EditBackdrop(geo, self._cell_fn())
        self.backdrop.escape.connect(self.finish)
        self.backdrop.pressed.connect(self._raise_samples)
        self.backdrop.show()
        self.panel = EditPanel()
        self.panel.toggled.connect(self.toggle)
        self.panel.show_off_changed.connect(lambda _on: self._fill())
        self.panel.show_all.connect(self.show_all)
        self.panel.hide_all.connect(self.hide_all)
        self.panel.reset_checked.connect(self.reset_checked)
        self.panel.grid_size_changed.connect(self._set_grid_size)
        from . import grid
        grid.size_notifier().changed.connect(self._grid_size_changed)
        self.panel.finish.connect(self.finish)
        for key in self.checked:
            self._targets[key].set_unlocked(True)  # 같은 값이면 아무것도 안 함(탭에서 풀어 둔 창도 편집 풀기로)
        from .overlay_host import host
        host().refresh()  # 편집 중 규칙(편집에서 푼 창만)으로
        self._fill()
        self.panel.move(geo.x() + 270 * geo.width() // 1920, geo.y() + 330 * geo.height() // 1080)
        self.panel.show()
        self.panel.raise_()
        self.panel.activateWindow()
        self._raise_samples()
        from PySide6.QtCore import QTimer
        self._hold_timer = QTimer()
        self._hold_timer.setInterval(HOLD_MS)
        self._hold_timer.timeout.connect(self._hold)
        self._hold_timer.start()
        if self._on_change:
            self._on_change(True)

    def visible_rows(self) -> list[Target]:
        show_off = self.panel is not None and self.panel.show_off.isChecked()
        return [t for k, t in self._targets.items() if show_off or k in self.checked or t.enabled()]

    def _fill(self) -> None:
        if self.panel is None:
            return
        self.panel.set_rows([(t.key, t.label, t.group, t.key in self.checked, t.enabled(), t.reset is not None)
                             for t in self.visible_rows()])
        self._sync_reset()

    def _sync_reset(self) -> None:
        if self.panel is not None:
            self.panel.set_reset_enabled(any(
                k in self.checked and t.reset is not None for k, t in self._targets.items()))

    def _set_grid_size(self, px: int) -> None:
        from . import grid
        grid.set_size(px)  # 저장 + 알림 → _grid_size_changed·설정 콤보

    def _grid_size_changed(self, px: int) -> None:
        if self.backdrop is not None:
            self.backdrop.cell = max(4, int(px))
            self.backdrop.update()
        if self.panel is not None:
            self.panel.set_grid_size(px)

    def toggle(self, key: str, on: bool) -> None:
        target = self._targets.get(key)
        if target is None:
            return
        if on:
            self.checked.add(key)
        else:
            self.checked.discard(key)
        target.set_unlocked(on)  # 같은 값이면 아무것도 안 함
        for freeze in self._frozen:
            freeze.hold()
        self._sync_reset()
        if on:
            self._raise_samples()
            from PySide6.QtCore import QTimer
            QTimer.singleShot(150, self._raise_samples)  # 탭이 견본을 한 박자 늦게 띄워도 막 위로

    def _set_box(self, key: str, on: bool) -> None:
        box = self.panel.boxes.get(key) if self.panel else None
        if box is not None and box.isChecked() != on:
            box.setChecked(on)  # toggled → toggle()
        else:
            self.toggle(key, on)

    def show_all(self) -> None:
        for t in self.visible_rows():
            self._set_box(t.key, True)

    def hide_all(self) -> None:
        for key in list(self.checked):
            self._set_box(key, False)

    def reset_checked(self) -> None:
        moved = []
        for key, target in self._targets.items():  # 목록 순서(체력 바 → 패턴 경고 → 헤일로 …) — 아래 것이 위 자리를 따름
            if key in self.checked and target.reset is not None:
                target.reset()
                moved.append(target.label)
        self._raise_samples()
        if moved and self.panel is not None:
            names = "·".join(moved)
            self.panel.show_notice(f"{names}{_object_particle(names)} 기본 자리로 옮겼어요.")

    def _sample_windows(self) -> list:
        """보이는 항상-위 창(막·패널 빼고) — 견본들."""
        from PySide6.QtWidgets import QApplication
        return [w for w in QApplication.topLevelWidgets()
                if w is not self.backdrop and w is not self.panel and w.isVisible()
                and w.windowFlags() & Qt.WindowType.WindowStaysOnTopHint]

    def _raise_samples(self) -> None:
        """막 위로: 견본 창들 → 패널(막 누름·체크·모두 보기·기본 자리 때)."""
        shown = self._sample_windows()
        for w in shown:
            w.raise_()
        self._raised = {id(w) for w in shown}
        if self.panel is not None:
            self.panel.raise_()

    def _hold(self) -> None:
        """편집 중 주기(HOLD_MS): 탭 잠금 버튼 모양 유지 + **새로 뜬** 견본만 막 위로.
        이미 올린 견본을 주기마다 다시 올리면 Windows에서 항상-위 창을 다시 놓느라 깜빡임(QA 반려 12-19)."""
        if not self.running:
            return
        for freeze in self._frozen:
            freeze.hold()
        shown = self._sample_windows()
        fresh = [w for w in shown if id(w) not in self._raised]
        for w in fresh:
            w.raise_()
        self._raised = {id(w) for w in shown}   # 숨었다 다시 뜨면 그때 또 한 번 올림
        if fresh and self.panel is not None:
            self.panel.raise_()

    def finish(self) -> None:
        """체크한 창 모두 잠그고 저장(각 탭 경로) → 막·패널 닫기 → 판독 원래대로."""
        global _active
        if not self.running:
            return
        for key in list(self.checked):
            target = self._targets.get(key)
            if target is not None and target.unlocked():
                target.set_unlocked(False)
        self.checked = set()
        if self._hold_timer is not None:
            self._hold_timer.stop()
            self._hold_timer = None
        for freeze in self._frozen:
            freeze.release()
        self._frozen = []
        from . import grid
        try:
            grid.size_notifier().changed.disconnect(self._grid_size_changed)
        except (RuntimeError, TypeError):
            pass
        panel, backdrop = self.panel, self.backdrop
        self.panel = self.backdrop = None
        for w in (panel, backdrop):
            if w is not None:
                w.hide()
                w.deleteLater()
        _active = False
        from .overlay_host import host
        host().refresh()  # 편집 끝 → 평소 규칙으로
        if not self._was_paused:
            self._pause(False)
        if self._on_change:
            self._on_change(False)


def _primary_geometry() -> QRect:
    screen = QGuiApplication.primaryScreen()
    return screen.geometry() if screen is not None else QRect(0, 0, 1920, 1080)


def _grid_size() -> int:
    from . import grid
    return grid.size()
