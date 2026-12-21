"""오버레이 정지 단축키 관찰(사용자 결정 12-21). 전역 입력은 블랙박스와 같은 저수준 관찰(system/blackbox_hotkey.HotkeyObserver —
키를 먹지 않아 게임에도 그대로 감)을 쓰고, 화면 스레드에서 50ms마다 눌림만 꺼내 on_press를 부른다.

Windows가 아니거나 관찰을 시작하지 못하면 조용히 꺼진 채로 둔다(앱 안 Space·트레이 정지는 그대로).
"""
from __future__ import annotations

import logging
import sys

from PySide6.QtCore import QObject, QTimer

_log = logging.getLogger(__name__)
POLL_MS = 50


def _default_factory():
    if sys.platform != "win32":
        return None
    from ..system.blackbox_hotkey import HotkeyObserver
    return HotkeyObserver


class PauseHotkeyControl(QObject):
    def __init__(self, hotkey, on_press, parent=None, *, observer_factory=None, start: bool = True) -> None:
        super().__init__(parent)
        self.hotkey = tuple(hotkey)
        self._on_press = on_press
        self.observer = None
        factory = observer_factory if observer_factory is not None else _default_factory()
        if factory is not None:
            try:
                self.observer = factory(*self.hotkey)
            except Exception:  # noqa: BLE001
                _log.warning("오버레이 정지 단축키: 관찰 시작 실패", exc_info=True)
        self.timer = QTimer(self)
        self.timer.setInterval(POLL_MS)
        self.timer.timeout.connect(self.poll)
        if start and self.observer is not None:
            self.timer.start()

    def poll(self) -> None:
        if self.observer is None:
            return
        try:
            event = self.observer.consume()
        except Exception:  # noqa: BLE001
            _log.warning("오버레이 정지 단축키: 관찰 오류 — 단축키를 끔", exc_info=True)
            self.shutdown()
            return
        if event is not None:
            self._on_press()

    def set_hotkey(self, hotkey) -> None:
        """설정에서 바꾸면 훅은 그대로 두고 조합만 교체(블랙박스와 같은 방식)."""
        self.hotkey = tuple(hotkey)
        if self.observer is not None:
            self.observer.set_chord(*self.hotkey)

    def discard(self) -> None:
        if self.observer is not None:
            self.observer.discard()

    def shutdown(self) -> None:
        self.timer.stop()
        observer, self.observer = self.observer, None
        if observer is not None:
            try:
                observer.close()
            except Exception:  # noqa: BLE001
                _log.debug("오버레이 정지 단축키: 관찰 종료 실패", exc_info=True)
