"""화면 편집 모드(docs/screen-edit-mode-spec.md 2부, 12-19 — 0.75.0부터 모두에게 공개).

켜면: 게임 모니터 전체에 반투명 막·격자·가운데 십자선(클릭은 막이 받음 — 게임으로 안 넘어감) + 떠 있는 패널.
사용 중인 오버레이는 모두 잠금을 풀어 띄우고(공용 부품의 편집용 풀기 — 탭 버튼은 그대로), 끝내기(Esc)에서 다시 잠근다.
줄마다 스위치 = 기능 사용 값(홈·기능 화면 제목 옆과 같은 값, 3부 12-28). 꺼진 기능은 '다른 기능 켜기'를 펼쳐 켠다.
편집 중에는 끌기가 격자에 붙고(설정과 상관없이), 판독·알림은 멈춘다(전투 보조 일시정지와 같은 경로, 견본은 보임).

목록은 공용 부품(overlay_host)에 등록된 창에서 나온다 — 차례만 screen_edit_targets.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

COMBAT, CONVENIENCE = "전투 보조", "편의 기능"
GROUPS = (COMBAT, CONVENIENCE)
DIM_ALPHA = 70  # 막 어둡기(검정 알파)
GRID_COLOR = QColor(255, 255, 255, 38)
CROSS_COLOR = QColor(0, 209, 167, 120)  # 민트
HOLD_MS = 700  # 새로 뜬 견본을 막 위로 올리는 주기
RESET_TEXT = "기본 자리로"
NOTICE_MS = 3000  # 패널 안내 글이 떠 있는 시간

_active = False


def active() -> bool:
    """편집 중인가 — 격자 맞춤(grid.enabled)·일시정지 중 견본 보이기가 이걸 본다."""
    return _active


@dataclass
class Target:
    """편집 목록 한 줄. 함수는 부를 때마다 지금 상태를 읽는다(탭 버튼과 같은 결과가 나오게 탭 경로를 부름)."""
    key: str
    label: str
    group: str
    enabled: Callable[[], bool]  # 기능 사용 값(스위치) — 처음 목록은 켠 것만
    unlocked: Callable[[], bool]  # 지금 잠금이 풀려 견본이 떠 있나
    set_unlocked: Callable[[bool], None]  # 탭 '위치 잠금'과 같은 경로로 풀기/잠그기(잠글 때 저장)
    allowed: Callable[[], bool] = lambda: True  # 제작자 전용 기능은 제작자만
    reset: Callable[[], None] | None = None  # 기본 자리로(없으면 그 줄은 건너뜀)
    set_used: Callable[[bool], object] | None = None  # 기능 사용 값 바꾸기(없으면 스위치를 누를 수 없음)
    hint: Callable[[], str] = lambda: ""  # 이름 아래 한 줄 — 언제 보이나
    blocked: Callable[[], str] = lambda: ""  # 지금은 눌러도 켤 수 없는 까닭(없으면 "") — 꺼진 줄에도 보인다
    sample: Callable[[], bool] = lambda: True  # 켜져 있을 때 띄울 창이 있나(소리로만 알림이면 False)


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
QLabel#off { color: #A8A3B5; }
QLabel#when { color: #8FE3CF; font-size: 11px; }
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


class EditRow(QWidget):
    """이름 + 언제 보이나 | 스위치. 꺼진 줄은 흐린 이름만(켤 수 없는 까닭이 있으면 그 한 줄도)."""

    toggled = Signal(str, bool)

    def __init__(self, key: str, name: str, hint: str, on: bool, usable: bool, blocked: str = "") -> None:
        super().__init__()
        from .widgets import switch
        self.key = key
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 3, 0, 3)
        row.setSpacing(24)
        text = QVBoxLayout()
        text.setSpacing(0)
        self.name = QLabel(name)
        self.when = QLabel("")
        self.when.setObjectName("when")
        text.addWidget(self.name)
        text.addWidget(self.when)
        row.addLayout(text, 1)
        self.switch = switch()
        self.switch.setAccessibleName(f"{name} 사용")
        self.switch.setToolTip(f"{name} 사용" if usable else "이 기능은 기능 화면에서 켜고 꺼 주세요.")
        palette = self.switch.palette()   # 어두운 패널에서도 보이는 꺼짐 색(앱 테마와 상관없이)
        palette.setColor(QPalette.ColorRole.Mid, QColor("#3E4757"))
        self.switch.setPalette(palette)
        self.switch.setEnabled(usable)
        self.switch.toggled.connect(lambda value: self.toggled.emit(self.key, value))
        row.addWidget(self.switch, 0, Qt.AlignmentFlag.AlignVCenter)
        self.set_state(on, hint, blocked)

    def set_state(self, on: bool, hint: str, blocked: str = "") -> None:
        if self.switch.isChecked() != on:
            self.switch.blockSignals(True)
            self.switch.setChecked(on)
            self.switch.blockSignals(False)
            self.switch.update()
        self.name.setObjectName("" if on else "off")
        self.name.setStyleSheet("" if on else "color:#A8A3B5;")
        text = hint if on else blocked
        self.when.setText(text)
        self.when.setVisible(bool(text))


class EditPanel(QFrame):
    """떠 있는 '화면 편집' 패널(제목 줄을 끌어 옮김). 목록은 controller가 채운다(시안 use-switch-20261228/화면편집.png)."""

    toggled = Signal(str, bool)
    fold_toggled = Signal()
    reset_checked = Signal()
    grid_size_changed = Signal(int)
    finish = Signal()

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setObjectName("screenEditPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(PANEL_STYLE)
        self.rows: dict[str, EditRow] = {}
        self._drag: QPoint | None = None
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(4)
        self.title = QLabel("화면 편집")
        self.title.setObjectName("title")
        self.title.setCursor(Qt.CursorShape.SizeAllCursor)
        v.addWidget(self.title)
        self.hint = QLabel("사용 중인 창을 끌어서 원하는 곳에 두세요.")
        self.hint.setObjectName("hint")
        v.addWidget(self.hint)
        self.used_title = QLabel("사용 중")
        self.used_title.setObjectName("group")
        v.addWidget(self.used_title)
        self._used = QVBoxLayout()
        self._used.setSpacing(0)
        v.addLayout(self._used)
        v.addSpacing(4)
        self.fold_btn = QPushButton("")   # 꺼진 기능 펼치기·접기
        self.fold_btn.clicked.connect(self.fold_toggled)
        v.addWidget(self.fold_btn)
        self._others = QVBoxLayout()
        self._others.setSpacing(0)
        v.addLayout(self._others)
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
        v.addSpacing(4)
        v.addLayout(size_row)
        self.reset_btn = QPushButton(RESET_TEXT)
        self.reset_btn.clicked.connect(self.reset_checked)
        self.set_reset_names([])
        v.addSpacing(4)
        v.addWidget(self.reset_btn)
        self.done_btn = QPushButton("끝내기 (저장)")
        self.done_btn.setObjectName("done")
        self.done_btn.setToolTip("창을 모두 잠그고 자리를 저장해요. Esc도 같아요.")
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

    def set_reset_names(self, names: list[str]) -> None:
        """기본 자리가 있는 켠 창들 — 누르기 전에 무엇이 옮겨지는지 툴팁으로."""
        self.reset_btn.setEnabled(bool(names))
        self.reset_btn.setToolTip(f"처음 자리로 옮겨요: {' · '.join(names)}" if names
                                  else "켠 창 중에 정해진 기본 자리가 있는 창이 없어요.")

    def show_notice(self, text: str, ms: int = NOTICE_MS) -> None:
        self.notice.setText(text)
        self.notice.show()
        self.refit()
        self._notice_timer.start(ms)

    def _hide_notice(self) -> None:
        self.notice.hide()
        self.adjustSize()

    def set_rows(self, used: list[tuple], others: list[tuple], *, expanded: bool) -> None:
        """used·others: (key, 이름, 언제 보이나, 켬, 누를 수 있음). others는 펼쳤을 때만 보인다."""
        for layout in (self._used, self._others):
            _clear(layout)
        self.rows = {}
        for layout, rows in ((self._used, used), (self._others, others if expanded else [])):
            for data in rows:
                row = EditRow(*data)
                row.toggled.connect(self.toggled)
                layout.addWidget(row)
                self.rows[row.key] = row
        self.used_title.setVisible(bool(used))
        self.hint.setText("사용 중인 창을 끌어서 원하는 곳에 두세요." if used else "아직 켠 기능이 없어요. 아래에서 켜면 바로 나와요.")
        self.fold_btn.setText("다른 기능 켜기  ▲" if expanded else f"다른 기능 켜기 ({len(others)})  ▼")
        self.fold_btn.setVisible(bool(others))
        self.refit()

    def refit(self) -> None:
        for row in self.rows.values():   # 안내 줄이 막 생기거나 사라진 줄의 크기부터 다시 재야 글이 잘리지 않음
            row.layout().invalidate()
            row.layout().activate()
            row.updateGeometry()
        self.layout().invalidate()
        self.layout().activate()
        self.adjustSize()
        screen = self.screen()
        if screen is not None and self.isVisible():   # 펼치면 길어져 화면 아래로 나가지 않게
            area = screen.availableGeometry()
            y = max(area.top() + 8, min(self.y(), area.bottom() - self.height() - 8))
            if y != self.y():
                self.move(self.x(), y)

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
        self.checked: set[str] = set()   # 지금 떠 있는 창(= 켜져 있고 띄울 창이 있음)
        self._listed: list[str] = []     # '사용 중' 줄 — 이번 편집에서 꺼도 끝날 때까지 남는다
        self.expanded = False
        self._was_paused = False
        self._targets: dict[str, Target] = {}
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
        self._listed = [k for k, t in self._targets.items() if t.enabled()]
        self.expanded = not self._listed   # 켠 것이 하나도 없으면 처음부터 펼침
        self.checked = {k for k in self._listed if self._targets[k].sample()}
        geo = self._screen_fn()
        self.backdrop = EditBackdrop(geo, self._cell_fn())
        self.backdrop.escape.connect(self.finish)
        self.backdrop.pressed.connect(self._raise_samples)
        self.backdrop.show()
        self.panel = EditPanel()
        self.panel.toggled.connect(self.toggle)
        self.panel.fold_toggled.connect(self.toggle_fold)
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

    def _row(self, target: Target) -> tuple:
        on = target.enabled()
        return target.key, target.label, target.hint(), on, target.set_used is not None, target.blocked()

    def _fill(self) -> None:
        if self.panel is None:
            return
        used = [self._row(self._targets[k]) for k in self._targets if k in self._listed]
        others = [self._row(t) for k, t in self._targets.items() if k not in self._listed]
        self.panel.set_rows(used, others, expanded=self.expanded)
        self._sync_reset()

    def toggle_fold(self) -> None:
        """'다른 기능 켜기' 펼치기·접기. 접을 때 그 안에서 켠 것은 '사용 중'으로 올라간다(접혀서 안 보이지 않게)."""
        self.expanded = not self.expanded
        if not self.expanded:
            self._listed += [k for k, t in self._targets.items() if k not in self._listed and t.enabled()]
        self._fill()

    def _sync_reset(self) -> None:
        if self.panel is not None:
            self.panel.set_reset_names([t.label for k, t in self._targets.items()
                                        if k in self.checked and t.reset is not None])

    def _set_grid_size(self, px: int) -> None:
        from . import grid
        grid.set_size(px)  # 저장 + 알림 → _grid_size_changed·설정 콤보

    def _grid_size_changed(self, px: int) -> None:
        if self.backdrop is not None:
            self.backdrop.cell = max(4, int(px))
            self.backdrop.update()
        if self.panel is not None:
            self.panel.set_grid_size(px)

    def _apply(self, target: Target) -> tuple[bool, bool]:
        """그 기능의 지금 값으로 줄·견본을 맞춤 → (켜짐, 견본이 떠 있나)."""
        now = bool(target.enabled())
        shown = now and bool(target.sample())
        (self.checked.add if shown else self.checked.discard)(target.key)
        target.set_unlocked(shown)
        row = self.panel.rows.get(target.key) if self.panel is not None else None
        if row is not None:
            row.set_state(now, target.hint(), target.blocked())
        return now, shown

    def _stale(self, target: Target) -> bool:
        """줄이나 견본이 그 기능의 지금 값과 다른가 — 같은 줄은 건드리지 않는다(뜬 견본을 다시 띄우면 깜빡임)."""
        now = bool(target.enabled())
        if (target.key in self.checked) != (now and bool(target.sample())):
            return True
        row = self.panel.rows.get(target.key) if self.panel is not None else None
        return row is not None and (row.switch.isChecked() != now
                                    or row.when.text() != (target.hint() if now else target.blocked()))

    def toggle(self, key: str, on: bool) -> None:
        """줄 스위치 — 기능 사용 값을 정말 바꾸고(홈과 같은 값), 켰으면 바로 화면에 띄워 자리를 잡게 한다."""
        target = self._targets.get(key)
        if target is None:
            return
        blocked = target.blocked() if on else ""
        if target.set_used is not None and not blocked:
            try:
                target.set_used(on)
            except Exception:  # noqa: BLE001 — 한 기능이 실패해도 편집은 계속
                import logging
                logging.getLogger(__name__).warning("화면 편집에서 켜고 끄기 실패: %s", key, exc_info=True)
        now, shown = self._apply(target)
        for other in self._targets.values():  # 이 스위치를 따라 켜짐이 바뀌는 줄(쿨다운 추적 ← 버프·디버프, 12-29)
            if other is not target and self._stale(other):
                shown = self._apply(other)[1] or shown
        if self.panel is not None:
            self.panel.refit()
            if now != on:
                self.panel.show_notice(f"{target.label}: {blocked or '바꾸지 못했어요. 그 기능 화면에서 확인해 주세요.'}")
        self._sync_reset()
        if shown:
            self._raise_samples()
            from PySide6.QtCore import QTimer
            QTimer.singleShot(150, self._raise_samples)  # 탭이 견본을 한 박자 늦게 띄워도 막 위로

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
        """견본 = 공용 부품에 등록해 지금 보이는 창."""
        from .overlay_host import host
        return host().visible_windows()

    def _other_windows(self, samples) -> list:
        """등록 대상이 아닌 항상-위 창(캐릭터·커서·알림 등) — 편집 중에도 막에 가려지지 않게 같이 올린다."""
        from PySide6.QtWidgets import QApplication
        skip = {id(w) for w in (*samples, self.backdrop, self.panel)}
        return [w for w in QApplication.topLevelWidgets()
                if id(w) not in skip and w.isVisible() and w.windowFlags() & Qt.WindowType.WindowStaysOnTopHint]

    def _above_backdrop(self) -> list:
        samples = self._sample_windows()
        return samples + self._other_windows(samples)

    def _raise_samples(self) -> None:
        """막 위로: 견본 창들 → 패널(막 누름·켜기·기본 자리 때)."""
        shown = self._above_backdrop()
        for w in shown:
            w.raise_()
        self._raised = {id(w) for w in shown}
        if self.panel is not None:
            self.panel.raise_()

    def _hold(self) -> None:
        """편집 중 주기(HOLD_MS): **새로 뜬** 창만 막 위로.
        이미 올린 견본을 주기마다 다시 올리면 Windows에서 항상-위 창을 다시 놓느라 깜빡임(QA 반려 12-19)."""
        if not self.running:
            return
        shown = self._above_backdrop()
        fresh = [w for w in shown if id(w) not in self._raised]
        for w in fresh:
            w.raise_()
        self._raised = {id(w) for w in shown}   # 숨었다 다시 뜨면 그때 또 한 번 올림
        if fresh and self.panel is not None:
            self.panel.raise_()

    def finish(self) -> None:
        """떠 있는 창 모두 잠그고 저장(각 탭 경로) → 막·패널 닫기 → 판독 원래대로."""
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
