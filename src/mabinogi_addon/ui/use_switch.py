"""제목 옆 '사용' 스위치(docs/screen-edit-mode-spec.md 3부 4번, 시안 use-switch-20261228/제목옆_스위치.png).

모든 기능 화면이 공용 제목 줄(widgets.FeatureHeader)의 같은 자리에 같은 스위치를 둔다. 글자는 없고 이름은 툴팁·접근성 이름으로.
값은 홈 스위치와 같은 사용 값 하나(setup_state.save_enabled → autofind_regions.set_use)이고, 다른 곳(홈·화면 편집·직접 지정)에서
바꾸면 refresh_use()로 맞춘다. 자동 찾기 꺼짐(숨은 비상 값)이면 사용 값이 없어 스위치를 숨긴다 — 홈 스위치와 같은 규칙.
"""
from __future__ import annotations

import logging
import weakref

from .widgets import SwitchButton

_SWITCHES: "weakref.WeakSet[UseSwitch]" = weakref.WeakSet()


def switchable(key: str | None) -> bool:
    """영역과 별개인 사용 값(홈 스위치)이 있는 기능인가."""
    from .. import autofind_regions
    return key is not None and autofind_regions.active() and key in autofind_regions.USE_KEYS


def save_use(key: str, on: bool) -> bool:
    """사용 값 저장 → 그 기능 다시 시작. 저장하지 못하면 예전 값 그대로 두고 False."""
    from .. import setup_state
    try:
        setup_state.save_enabled(key, on)
    except OSError:
        logging.getLogger(__name__).warning("사용 값 저장 실패: %s", key, exc_info=True)
        return False
    return True


def name_switch(button, name: str, text: str = ""):
    """이미 있는 '… 사용' 스위치를 제목 옆 모양으로 — 글자 없이(한 줄에 둘이면 text로 이름), 뜻은 툴팁·접근성 이름."""
    button.setText(text)
    button.setToolTip(f"{name} 사용")
    button.setAccessibleName(f"{name} 사용")
    button.updateGeometry()
    return button


class UseSwitch(SwitchButton):
    """사용 값과 묶인 제목 옆 스위치. get/set을 주면 그 값(자동 찾기 꺼짐이어도 보임), 아니면 setup_state의 사용 값."""

    def __init__(self, key: str, name: str, *, get=None, set=None, parent=None) -> None:
        super().__init__("", parent)
        self.key = key
        self._get, self._set = get, set
        name_switch(self, name)
        self.toggled.connect(self._on_toggled)
        _SWITCHES.add(self)
        self.refresh()

    def value(self) -> bool:
        from .. import setup_state
        if self._get is not None:
            return bool(self._get())
        return switchable(self.key) and setup_state.enabled(self.key)

    def _on_toggled(self, on: bool) -> None:
        if on == self.value():
            return   # 다른 곳에서 바뀐 값을 따라간 것
        if self._set is not None:
            self._set(on)
        else:
            save_use(self.key, on)
        self.refresh()   # 저장하지 못했으면 되돌림

    def refresh(self) -> None:
        self.setHidden(self._get is None and not switchable(self.key))
        on = self.value()
        if self.isChecked() != on:
            self.setChecked(on)
        elif getattr(self, "dim", None) is not None:
            self.dim()   # 값은 같아도 스위치가 생기거나 없어졌을 수 있음


def refresh_use(key: str | None = None) -> None:
    """사용 값이 다른 곳에서 바뀜 → 그 기능 화면의 스위치 맞춤."""
    from shiboken6 import isValid
    for button in list(_SWITCHES):
        if not isValid(button):
            _SWITCHES.discard(button)
        elif key is None or button.key == key:
            button.refresh()


def dim_when_off(button, *widgets) -> None:
    """꺼진 동안 위치 잠금·배율·불투명도 줄을 흐리게(누를 수 없음). 스위치가 없는 상태(비상 값)면 그대로 쓸 수 있게 둔다."""
    def apply(_on=None):
        usable = button.isChecked() or (isinstance(button, UseSwitch) and button._get is None and not switchable(button.key))
        for widget in widgets:
            widget.setEnabled(usable)
    button.toggled.connect(apply)
    button.dim = apply
    apply()
