"""게임을 덮고 하는 놀이 창(공용 틀, docs/ui-rules.md 0절 '클릭을 막고 게임 위에서 하는 놀이 창') — 지금은 미니게임이 쓴다.

기준 화면은 퀘스트 완료 그림(`quest_picture.QuestPicture`): 포커스를 뺏지 않는 맨 위 창·뒤를 어둡게·판독 캡처 제외.
다른 점(docs/minigame-spec.md 3·5절): 저절로 사라지지 않고, 덮은 곳의 클릭·휠을 받아 버린다(게임으로 안 감). 키보드는 게임에 그대로.
- 게임 창이 있으면 그 전체를 덮어 65% 어둡게 하고 가운데에 내용 판, 없으면 앱이 있는 모니터 가운데에 판만.
- 동행의 부탁(cover, minigame-spec 15-2·15-3절): 게임 창이 없거나 수락할 때 뒤에 있으면(알트탭 중) 정한 모니터 전체를 덮고,
  그동안은 앞 창을 보지 않는다(동행을 눌러도 앞 창은 안 바뀌어 바로 숨어 버림). 게임이(게임 창이 있으면 우리 앱도) 한 번 앞에 오면 아래와 같다.
- 게임도 우리 앱도 앞이 아니면 숨긴다(paused — 내용 쪽이 시간을 멈춤). 앞 창은 0.25초마다 본다(열려 있는 동안만).
- 위아래 순서: 이 창 < 전투 경고 < 펫 < 커서(overlay_capture.keep_play_back).
"""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter
from PySide6.QtWidgets import QWidget

from . import overlay_capture

DIM = 0.65
TICK_MS = 250


class PlayWindow(QWidget):
    """내용(content, 고정 크기)을 게임 위 가운데에 띄운다. front: () → (게임 앞, 우리 앱 앞), game_area: () → 게임 창 논리 QRect | None,
    home_area: () → 게임이 없을 때 쓸 모니터 영역."""
    ticked = Signal(bool)   # 0.25초마다 — 지금 보이는지

    def __init__(self, content: QWidget, *, front, game_area, home_area, parent=None) -> None:
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        overlay_capture.watch(self)
        overlay_capture.keep_play_back(self)
        self._front, self._game_area, self._home_area = front, game_area, home_area
        self.content = content
        content.setParent(self)
        self.cover = None
        self.dimmed = False
        self.opened = False
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)

    @property
    def cover(self) -> QRect | None:
        """게임 창이 없거나 아직 앞에 온 적이 없을 때 대신 덮을 모니터(동행의 부탁일 때만)."""
        return self._cover

    @cover.setter
    def cover(self, area: QRect | None) -> None:
        self._cover, self._met = area, False   # 부탁마다 새로 — 앞에 왔던 기억이 다음 판에 남지 않게

    def open(self) -> None:
        self.opened = True
        self._timer.start()
        self.tick()

    def dismiss(self) -> None:
        self.opened = False
        self._timer.stop()
        self.hide()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.opened = False
        self._timer.stop()
        super().closeEvent(event)

    def tick(self) -> None:
        if not self.opened:
            return
        game, own = self._front()
        area = self._game_area()
        over_game = area is not None and area.width() > 0 and area.height() > 0
        front = game or own
        self._met |= game or (own and over_game)   # 한 번 만나면 게임을 최소화해도(게임 창 없음) 되돌아가지 않는다
        covering = self.cover is not None and not self._met
        if covering or not over_game:
            area = self.cover
        if not (front or covering):
            self.hide()
        else:
            self._place(area)
            if not self.isVisible():
                self.show()
                overlay_capture.raise_overlay(self)   # 뒤이어 경고·펫·커서를 다시 위로
        self.ticked.emit(self.isVisible())

    def _place(self, area: QRect | None) -> None:
        w, h = self.content.width(), self.content.height()
        full = area is not None
        if full:
            panel = QRect(0, 0, w, h)
            panel.moveCenter(area.center())
            target = area.united(panel) if not area.contains(panel) else QRect(area)   # 게임 창이 판보다 작으면 판만큼 넓힘
        else:
            home = self._home_area() or QGuiApplication.primaryScreen().availableGeometry()
            target = panel = QRect(0, 0, w, h)
            panel.moveCenter(home.center())
        if full != self.dimmed:
            self.dimmed = full
            self.update()
        if self.geometry() != target:
            self.setGeometry(target)
        spot = panel.topLeft() - target.topLeft()
        if self.content.pos() != spot:
            self.content.move(spot)

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self.dimmed:   # 투명한 픽셀이 없어야 Windows에서 클릭이 게임으로 새지 않는다
            QPainter(self).fillRect(self.rect(), QColor(0, 0, 0, round(255 * DIM)))

    # 덮은 곳의 마우스는 받아서 버린다
    def mousePressEvent(self, event) -> None:  # noqa: N802
        event.accept()

    mouseReleaseEvent = mouseDoubleClickEvent = mouseMoveEvent = wheelEvent = contextMenuEvent = mousePressEvent
