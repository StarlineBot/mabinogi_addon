"""게임 위에 뜨는 '끌어 옮기는 오버레이' 공용 틀(사용자 12-21 — 오버레이마다 따로 만든 창·잠금·끌기를 한곳에).

공용으로 하는 것:
- 창 모양: 테두리 없음·늘 위·작업 표시줄에 안 뜸(TOP_FLAGS). 부모가 있으면(묶음 창 안) 일반 위젯.
- 잠금(`_apply_lock`): 잠그면 격자 안내선 정리(grid.owner_locked)·잠금 풀림 커서(overlay_unlocked)·Windows 클릭 통과.
- 끌기: 왼쪽 버튼으로 잡아 옮김, 격자 맞춤 켜져 있으면 안내선을 띄우고 칸에 맞춤, 놓으면 `moved`(→ 위치 저장).

오버레이마다 다른 것은 훅으로만 바꾼다:
- GRID_SNAP = False — 격자 맞춤 없이 1px 단위(요리 바, 11-19 결정).
- _can_drag() — 끌 수 있는 때(묶음 안 체력바는 묶음 창이 끌림).
- _drag_anchor() / _drag_move(target) — 기준 자리·옮기는 방법(체력바 받침 자리, 쿨다운 썸네일 따라오기).
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import QWidget

from . import overlay_unlocked

TOP_FLAGS = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool


class MovableOverlay(QWidget):
    """끌어 옮기는 오버레이의 부모. 새 오버레이는 QWidget이 아니라 이걸 상속한다(tests/test_overlay_base.py가 막음)."""

    moved = Signal()          # 끌어서 놓음 → 위치 저장
    GRID_SNAP = True          # 끌 때 격자 맞춤(설정 gridSnap)을 따름

    def __init__(self, parent: QWidget | None = None, flags=None) -> None:
        if flags is None:
            flags = TOP_FLAGS if parent is None else Qt.WindowType.Widget
        super().__init__(parent, flags)
        self._locked = False            # 잠금 = 클릭 통과, 풀림 = 끌어 옮김
        self._drag_offset: QPoint | None = None
        self._snap = False
        self._grid_size = None

    # ---- 잠금 ----
    @property
    def locked(self) -> bool:
        return self._locked

    @property
    def dragging(self) -> bool:
        return self._drag_offset is not None

    def _apply_lock(self, locked: bool, *, block_mouse: bool = False, cursor_locked: bool | None = None,
                    click_through: bool = True) -> None:
        """잠금 공용 처리. block_mouse = Qt 마우스 투과도 함께(잠그면 이벤트를 안 받음),
        cursor_locked = 커서만 다른 값으로(묶음 안 체력바), click_through = Windows 클릭 통과까지(묶음 안이면 False)."""
        if locked:  # 끄던 중 잠기면 격자 안내선도 바로 숨긴다
            from . import grid
            grid.owner_locked(self)
        self._locked = bool(locked)
        overlay_unlocked.apply_cursor(self, locked if cursor_locked is None else cursor_locked)
        if block_mouse:
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, bool(locked))
        if click_through:
            from ..system.clickthrough import set_click_through
            set_click_through(self, bool(locked))

    def set_locked(self, locked: bool) -> None:
        self._apply_lock(locked)
        self.update()

    # ---- 끌기 훅 ----
    def _can_drag(self) -> bool:
        return not self._locked

    def _drag_anchor(self) -> QPoint:
        return self.frameGeometry().topLeft()

    def _drag_move(self, target: QPoint) -> None:
        self.move(target)

    def _cancel_drag(self) -> None:
        """끄는 중 창이 닫히거나 잠김 — 안내선만 치우고 저장 신호는 안 냄."""
        if self._drag_offset is not None:
            self._drag_offset = None
            if self.GRID_SNAP:
                from . import grid
                grid.hide_guide()

    # ---- 끌기 ----
    def mousePressEvent(self, event) -> None:
        if self._can_drag() and event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self._drag_anchor()
            if self.GRID_SNAP:
                from . import grid
                self._snap = grid.enabled()
                self._grid_size = grid.size() if self._snap else None
                if self._snap:
                    grid.show_guide(self)
            else:
                self._snap, self._grid_size = False, None
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if not self._locked and self._drag_offset is not None:
            target = event.globalPosition().toPoint() - self._drag_offset
            if self._snap:
                from . import grid
                target = grid.snap(target, self._grid_size)
            self._drag_move(target)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_offset is not None:
            self._drag_offset = None
            if self.GRID_SNAP:
                from . import grid
                grid.hide_guide()
            self.moved.emit()
