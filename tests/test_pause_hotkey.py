"""오버레이 정지 단축키(사용자 결정 12-21 — 대화·컷신 숨기기 폐기의 대안). 기본 Ctrl+Alt+P, 블랙박스 단축키 규칙·변경 창 공용."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config
from mabinogi_addon import pause_hotkey as ph
from mabinogi_addon.blackbox_shortcut import ALT, CTRL, SHIFT, WIN, hotkey_text
from mabinogi_addon.blackbox_shortcut import DEFAULT as BLACKBOX_DEFAULT
from test_navigation import window  # noqa: F401 — 공용 메인 창 fixture


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


# ---- 순수 규칙 ----
def test_default_is_ctrl_alt_p_and_bad_saved_values_fall_back():
    assert hotkey_text(*ph.DEFAULT) == "Ctrl+Alt+P"
    for bad in (None, "x", [CTRL], [WIN | CTRL, 0x50], [0, 0x50], [CTRL, 0x11], [CTRL, 300], [CTRL, "P"], (1.0, 0x50)):
        assert ph.parse(bad) == ph.DEFAULT, bad
    assert ph.parse([CTRL | SHIFT, 0x79]) == (CTRL | SHIFT, 0x79)


def test_config_roundtrip_and_invalid_file_value():
    assert config.load_pause_hotkey() == ph.DEFAULT
    config.save_pause_hotkey((CTRL | SHIFT, 0x4F))
    assert config.load_pause_hotkey() == (CTRL | SHIFT, 0x4F)
    with pytest.raises(ValueError):
        config.save_pause_hotkey((0, 0x4F))
    config.save_general_value(ph.SETTING, "망가진 값")  # 옛·손상 설정 → 기본값
    assert config.load_pause_hotkey() == ph.DEFAULT


def test_only_game_or_app_front_toggles():
    assert ph.should_toggle(True, False) and ph.should_toggle(False, True)
    assert not ph.should_toggle(False, False)  # 다른 프로그램에서 타자 칠 때


def test_notice_text_follows_current_hotkey():
    assert ph.notice_text(True, ph.DEFAULT) == "오버레이 정지 — Ctrl+Alt+P로 다시 시작"
    assert ph.notice_text(True, (CTRL | SHIFT, 0x79)) == "오버레이 정지 — Ctrl+Shift+F10로 다시 시작"
    assert ph.notice_text(False, ph.DEFAULT) == "오버레이 다시 시작"


def test_blackbox_hotkey_from_preferences_or_default():
    assert ph.blackbox_hotkey({}) == BLACKBOX_DEFAULT
    assert ph.blackbox_hotkey({"hotkey": (CTRL | ALT, 0x50)}) == (CTRL | ALT, 0x50)


# ---- 변경 창(블랙박스 창 공용) ----
def test_dialog_blocks_blackbox_combo_and_uses_pause_default(qapp):
    from mabinogi_addon.ui.blackbox_hotkey_dialog import HotkeyDialog
    d = HotkeyDialog(ph.DEFAULT, title="오버레이 정지 단축키 변경", default=ph.DEFAULT,
                     taken=[(BLACKBOX_DEFAULT, ph.TAKEN_BY_BLACKBOX)])
    assert d.windowTitle() == "오버레이 정지 단축키 변경" and d.default.text() == "기본값(Ctrl+Alt+P)"
    d.feed(True, BLACKBOX_DEFAULT[1], BLACKBOX_DEFAULT[0])
    assert d.state == "invalid" and d.verdict.text() == ph.TAKEN_BY_BLACKBOX and not d.save.isEnabled()
    d.feed(True, 0x4F, CTRL | ALT)
    assert d.state == "ok" and d.save.isEnabled()
    d.save.click()
    assert d.result_hotkey == (CTRL | ALT, 0x4F)


def test_blackbox_dialog_blocks_pause_combo(qapp):
    from mabinogi_addon.ui.blackbox_hotkey_dialog import HotkeyDialog
    d = HotkeyDialog(BLACKBOX_DEFAULT, taken=[(ph.DEFAULT, ph.TAKEN_BY_PAUSE)])
    assert d.windowTitle() == "저장 단축키 변경" and d.default.text() == "기본값(Ctrl+Alt+PrintScreen)"
    d.feed(True, ph.DEFAULT[1], ph.DEFAULT[0])
    assert d.state == "invalid" and d.verdict.text() == ph.TAKEN_BY_PAUSE


# ---- 관찰(가짜 HotkeyObserver) ----
class _Observer:
    def __init__(self, modifiers, vk):
        self.chord = (modifiers, vk)
        self.events, self.closed, self.fail = [], False, False

    def consume(self):
        if self.fail:
            raise OSError("훅 오류")
        return self.events.pop(0) if self.events else None

    def set_chord(self, modifiers, vk):
        self.chord = (modifiers, vk)

    def discard(self):
        self.events.clear()

    def close(self):
        self.closed = True


def test_control_polls_observer_and_changes_chord(qapp):
    from mabinogi_addon.ui.pause_hotkey_control import PauseHotkeyControl
    presses = []
    c = PauseHotkeyControl(ph.DEFAULT, lambda: presses.append(1), observer_factory=_Observer, start=False)
    obs = c.observer
    assert obs.chord == ph.DEFAULT
    c.poll()
    assert presses == []
    obs.events.append((1, 99))
    c.poll()
    assert presses == [1]
    c.set_hotkey((CTRL | SHIFT, 0x4F))
    assert obs.chord == (CTRL | SHIFT, 0x4F) and c.hotkey == (CTRL | SHIFT, 0x4F)
    obs.fail = True
    c.poll()  # 관찰 오류 → 조용히 끔(앱은 그대로)
    assert c.observer is None and obs.closed and not c.timer.isActive()


def test_control_without_observer_is_quiet(qapp):
    from mabinogi_addon.ui.pause_hotkey_control import PauseHotkeyControl

    def broken(*_):
        raise OSError("훅 설치 실패")
    c = PauseHotkeyControl(ph.DEFAULT, lambda: None, observer_factory=broken)
    assert c.observer is None and not c.timer.isActive()
    c.poll()
    c.set_hotkey(ph.DEFAULT)
    c.shutdown()


# ---- 메인 창 ----
def test_hotkey_toggles_like_space_and_shows_notice(window, monkeypatch):  # noqa: F811
    from mabinogi_addon.ui.game_notice import GameNotice
    w, app = window
    front = {"game": True, "self": False}
    monkeypatch.setattr(w._watcher, "is_game_active", lambda: front["game"])
    monkeypatch.setattr(w._watcher, "is_self_active", lambda: front["self"])
    toasts = []
    monkeypatch.setattr("mabinogi_addon.ui.toast.show_toast", lambda *a, **k: toasts.append(a))
    calls = []
    real = w._set_paused
    monkeypatch.setattr(w, "_set_paused", lambda paused, **k: (calls.append((paused, k)), real(paused, **k)))
    assert not w._paused
    w._on_pause_hotkey()
    assert w._paused and calls == [(True, {"quiet": True})]  # Space와 같은 _set_paused, 토스트 대신 알약
    notice = w._pause_notice
    assert isinstance(notice, GameNotice) and notice.isVisible()  # GameNotice = 판독 캡처에서 빠지는 공용 알약
    assert notice.text() == "오버레이 정지 — Ctrl+Alt+P로 다시 시작" and toasts == []
    assert notice._show_ms == ph.NOTICE_MS
    w._on_pause_hotkey()
    assert not w._paused and notice.isVisible() and notice.text() == "오버레이 다시 시작"
    front["game"] = False  # 다른 프로그램이 앞
    w._on_pause_hotkey()
    assert not w._paused
    front["self"] = True  # 이 앱이 앞
    w._on_pause_hotkey()
    assert w._paused
    w._set_paused(False, quiet=True)
    notice.hide_message()


def test_hotkey_ignored_while_change_dialog_or_screen_edit(window, monkeypatch):  # noqa: F811
    from mabinogi_addon.ui import screen_edit
    from mabinogi_addon.ui.blackbox_hotkey_dialog import HotkeyDialog
    w, app = window
    monkeypatch.setattr(w._watcher, "is_game_active", lambda: True)
    d = HotkeyDialog(ph.DEFAULT)
    monkeypatch.setattr(QApplication, "activeModalWidget", staticmethod(lambda: d))
    w._on_pause_hotkey()
    assert not w._paused  # 변경 창에서 누른 조합
    monkeypatch.setattr(QApplication, "activeModalWidget", staticmethod(lambda: None))
    monkeypatch.setattr(screen_edit, "active", lambda: True)
    w._on_pause_hotkey()
    assert not w._paused


def test_settings_row_saves_and_updates_running_hotkey(window):  # noqa: F811
    w, app = window
    s = w.settings_tab
    assert s.pause_hotkey_label.text() == "Ctrl+Alt+P" and s.pause_hotkey_button.text() == "변경"
    s._set_pause_hotkey((CTRL | SHIFT, 0x4F))
    assert config.load_pause_hotkey() == (CTRL | SHIFT, 0x4F)
    assert s.pause_hotkey_label.text() == "Ctrl+Shift+O"
    assert w.pause_hotkey.hotkey == (CTRL | SHIFT, 0x4F)  # 재시작 없이 바로
    w._set_paused(True, quiet=True)
    w._show_pause_notice(True)
    assert w._pause_notice.text() == "오버레이 정지 — Ctrl+Shift+O로 다시 시작"
    w._pause_notice.hide_message()
    w._set_paused(False, quiet=True)
