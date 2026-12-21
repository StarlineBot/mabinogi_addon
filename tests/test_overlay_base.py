"""화면 간 통일성(사용자 12-21 '각 오버레이가 따로 개발되어 있거나 화면 간 통일성이 없는 부분') — 공용 부품을 쓰게 막는다.

① 끌어 옮기는 오버레이는 공용 틀(ui/overlay_base.MovableOverlay)을 상속 — QWidget을 직접 상속해 mouseMoveEvent로 창을 옮기면 실패.
② 표는 settings_layout.data_table — ui/에서 QTableWidget(을 직접 만들면 실패.
③ '위치 잠금' 버튼은 settings_layout.lock_button — QPushButton("위치 잠금…")을 직접 만들면 실패.
"""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

UI = Path(__file__).parents[1] / "src/mabinogi_addon/ui"
# 끌어 옮기지만 게임 위 오버레이가 아닌 것(이유와 함께)
NOT_OVERLAY = {
    "MovableOverlay": "공용 틀 자체",
    "EditPanel": "화면 편집 조작 패널(12-19 명세 2부) — 오버레이가 아니라 저장 없이 끌기만",
}


def _sources():
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(UI.glob("*.py"))}


def _classes():
    out = {}
    for name, text in _sources().items():
        for cls in (n for n in ast.parse(text).body if isinstance(n, ast.ClassDef)):
            out[cls.name] = (name, [ast.unparse(b) for b in cls.bases], cls, text)
    return out


def _inherits_movable(cls_name, classes, seen=()):
    if cls_name == "MovableOverlay":
        return True
    entry = classes.get(cls_name)
    if entry is None or cls_name in seen:
        return False
    return any(_inherits_movable(b.split(".")[-1], classes, (*seen, cls_name)) for b in entry[1])


def test_every_dragged_window_uses_movable_overlay():
    """mouseMoveEvent에서 self.move/move_base로 창을 옮기는 클래스는 MovableOverlay 하위여야(공용 틀 자체·예외 목록 빼고)."""
    classes = _classes()
    bad = []
    for name, (fname, _bases, cls, text) in classes.items():
        for fn in (n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "mouseMoveEvent"):
            src = ast.get_source_segment(text, fn)
            if ("self.move(" in src or "self.move_base(" in src) and name not in NOT_OVERLAY \
                    and not _inherits_movable(name, classes):
                bad.append(f"{fname}:{name}")
    assert bad == [], f"끌어 옮기는 창은 ui/overlay_base.MovableOverlay를 상속하세요: {bad}"


def test_movable_overlays_do_not_reimplement_dragging():
    """공용 틀 하위가 끌기(mouseMoveEvent·mouseReleaseEvent)를 다시 쓰지 않는다 — 다르게 할 건 훅(_drag_move 등)으로."""
    classes = _classes()
    subs = [n for n in classes if n != "MovableOverlay" and _inherits_movable(n, classes)]
    assert len(subs) >= 13
    bad = [f"{classes[n][0]}:{n}.{fn.name}" for n in subs for fn in classes[n][2].body
           if isinstance(fn, ast.FunctionDef) and fn.name in ("mouseMoveEvent", "mouseReleaseEvent")]
    assert bad == []


def test_tables_use_data_table():
    bad = [f"{name}:{i + 1}" for name, text in _sources().items() for i, line in enumerate(text.splitlines())
           if "QTableWidget(" in line and name != "settings_layout.py"]
    assert bad == [], f"표는 settings_layout.data_table로 만드세요: {bad}"


def test_lock_buttons_use_lock_button():
    pat = re.compile(r"""QPushButton\(\s*["'](전체 )?위치 잠금""")
    bad = [f"{name}:{i + 1}" for name, text in _sources().items() for i, line in enumerate(text.splitlines())
           if pat.search(line)]
    assert bad == [], f"위치 잠금 버튼은 settings_layout.lock_button으로 만드세요: {bad}"


# ---- 공용 틀 동작 ----
@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def _mouse(kind, gx, gy, button=Qt.MouseButton.LeftButton):
    return QMouseEvent(kind, QPointF(5, 5), QPointF(gx, gy), button, button, Qt.KeyboardModifier.NoModifier)


def test_base_drag_lock_and_hooks(app, monkeypatch):
    from mabinogi_addon import config
    from mabinogi_addon.ui import grid
    from mabinogi_addon.ui.overlay_base import TOP_FLAGS, MovableOverlay

    config.save_general_flag("gridSnap", False)
    ov = MovableOverlay()
    assert ov.windowFlags() & TOP_FLAGS == TOP_FLAGS and not ov.locked and not ov.dragging
    moved = []
    ov.moved.connect(lambda: moved.append(1))
    ov.move(100, 100)
    try:
        start = ov.frameGeometry().topLeft() + QPoint(5, 5)
        ov.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, start.x(), start.y()))
        assert ov.dragging
        ov.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, start.x() + 7, start.y() + 3))
        assert ov.pos() == QPoint(107, 103)          # 격자 꺼짐 → 1px 그대로
        ov.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, start.x() + 7, start.y() + 3))
        assert moved == [1] and not ov.dragging
        ov.set_locked(True)
        ov.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, start.x(), start.y()))
        assert not ov.dragging and ov.locked          # 잠기면 안 끌림
        ov.set_locked(False)
        ov.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, start.x(), start.y()))
        ov._cancel_drag()                              # 끄던 중 닫힘·잠김 → 저장 없이
        assert not ov.dragging and moved == [1] and not grid.guide_visible()
    finally:
        ov.close()
    child = MovableOverlay(parent=ov)                  # 부모가 있으면 일반 위젯(묶음 안)
    assert not child.isWindow()
