"""끌어서 옮기는 게임 위 오버레이의 '잠금 풀림' 모양을 하나로(QA 반려 12-20, 사용자 '통일된 느낌도 없고').

잠금 풀림 = 창 전체 옅은 검정(완전 투명 픽셀 없음 → Windows에서 어디를 잡아도 끌림) + 민트 점선 테두리 + SizeAll 커서.
잠금 = 화살표 커서·테두리 없음. 모든 창이 ui/overlay_unlocked.py 공용 함수를 쓰는지도 본다(새 오버레이가 빠지면 실패).
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

UI = Path(__file__).parents[1] / "src/mabinogi_addon/ui"
NOT_OVERLAY = {"EditPanel", "MovableOverlay"}  # 화면 편집 조작 패널(오버레이 아님)·공용 틀 자체(overlay_base)


def _overlay_classes():
    """창을 끌어 옮기는 클래스(공용 틀 MovableOverlay 상속, 또는 mouseMoveEvent에서 self.move/move_base) + 그 하위 클래스."""
    found, bases = {}, {}
    for path in sorted(UI.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for cls in (n for n in ast.parse(text).body if isinstance(n, ast.ClassDef)):
            bases[cls.name] = ([b.id for b in cls.bases if isinstance(b, ast.Name)], path, cls, text)
            for fn in (n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "mouseMoveEvent"):
                src = ast.get_source_segment(text, fn)
                if ("self.move(" in src or "self.move_base(" in src) and cls.name not in NOT_OVERLAY:
                    found[cls.name] = (path, cls, text)
    for _ in range(3):   # 하위의 하위까지(CooldownListOverlay ← PatternWarningOverlay ← MovableOverlay)
        for name, (parents, path, cls, text) in bases.items():
            if name not in NOT_OVERLAY and any(p in found or p == "MovableOverlay" for p in parents):
                found[name] = (path, cls, text)
    return found


# 끌어 옮기지 않는 창 — 잠금 풀림 모양이 없음(이유와 함께)
NOT_DRAGGABLE = {"BlockedCard": "막혔을 때 카드 — 버프 창 자리를 따라가고 화면 편집 목록에도 없음(화면 편집 명세 4부)"}
OVERLAYS = {name: found for name, found in _overlay_classes().items() if name not in NOT_DRAGGABLE}


def test_not_draggable_overlays_really_cannot_be_dragged():
    _app()
    from mabinogi_addon.ui.blocked_card import BlockedCard
    assert set(NOT_DRAGGABLE) == {"BlockedCard"}
    card = BlockedCard()
    for locked in (True, False):
        card.set_locked(locked)
        assert not card._can_drag()


def test_every_draggable_overlay_listed_here():
    assert set(OVERLAYS) == set(FACTORIES), "새 오버레이는 FACTORIES에 넣고 공용 잠금 풀림 모양을 쓰세요"


@pytest.mark.parametrize("name", sorted(OVERLAYS))
def test_overlay_uses_shared_unlocked_look(name):
    path, cls, text = OVERLAYS[name]
    src = ast.get_source_segment(text, cls)
    # 공용 틀의 잠금(_apply_lock → apply_cursor)을 쓰거나 apply_cursor를 직접
    # (쿨다운 목록도 12-22부터 MovableOverlay 직접 — 예전 PatternWarningOverlay 상속 예외 없음, docs/overlay-host-spec.md)
    if True:
        assert "self._apply_lock(" in src or "overlay_unlocked.apply_cursor(" in src, f"{name}: 커서는 공용 apply_cursor로"
    assert "overlay_unlocked.paint_back(" in src and "overlay_unlocked.paint_border(" in src, \
        f"{name}: 잠금 풀림 바탕·테두리는 공용 paint_back/paint_border로"
    assert "SizeAllCursor" not in src, f"{name}: 커서를 따로 정하지 말고 공용 함수로"


def _app():
    return QApplication.instance() or QApplication([])


def _buff():
    from mabinogi_addon.ui.overlay import BuffOverlay, OverlayItem
    o = BuffOverlay()
    pix = QPixmap(24, 24)
    pix.fill(Qt.GlobalColor.darkRed)
    o.set_items([OverlayItem(pixmap=pix, duration_text="12분"), OverlayItem(pixmap=pix, duration_text="3초")])
    return o


def _chunk():
    from mabinogi_addon.ui.skillbar_mirror import ChunkOverlay, group_defs
    return ChunkOverlay(group_defs()[0])


def _cooking():
    from mabinogi_addon import cooking
    from mabinogi_addon.ui.cooking_gauge import CookingBarOverlay
    o = CookingBarOverlay()
    o.set_dish({d.name: d for d in cooking.load()}["모둠회덮밥"])
    return o


def _boss():
    from mabinogi_addon.ui.boss_bar_overlay import BossBarOverlay
    return BossBarOverlay(100)


def _cooldown():
    from mabinogi_addon.ui.cooldown_overlay import CooldownOverlay
    return CooldownOverlay(100)


def _dorcha():
    from mabinogi_addon.ui.dorcha_overlay import DorchaOverlay
    return DorchaOverlay()


def _frame():
    from mabinogi_addon.ui.frame_overlay import FrameOverlay
    o = FrameOverlay(100)
    o.set_items([("FPS", "144", "", ""), ("GPU", "100", "%", "")])
    return o


def _memo():
    from mabinogi_addon.ui.memo_overlay import MemoOverlay
    o = MemoOverlay()
    o.set_text("메모 한 줄")
    return o


def _mirror():
    from mabinogi_addon.ui.mirror_overlay import MirrorOverlay
    return MirrorOverlay({"x": 0, "y": 0, "w": 80, "h": 40, "name": "견본"})


def _alarm():
    from mabinogi_addon.ui.alarm_overlay import AlarmListOverlay
    return AlarmListOverlay()


def _pattern():
    from mabinogi_addon.ui.pattern_overlay import PatternWarningOverlay
    return PatternWarningOverlay(on_change=lambda: None)


def _upcoming():
    from mabinogi_addon.ui.upcoming_overlay import UpcomingPatternsOverlay
    o = UpcomingPatternsOverlay()
    o.set_items([75, 50])
    return o


def _dps():
    from mabinogi_addon.ui.boss_dps_overlay import BossDpsOverlay
    return BossDpsOverlay()


def _stat():
    from mabinogi_addon.ui.stat_overlay import StatBarOverlay
    return StatBarOverlay("hp")


def _cooldown_list():
    from mabinogi_addon.ui.cooldown_list_overlay import CooldownListOverlay
    return CooldownListOverlay()


FACTORIES = {
    "AlarmListOverlay": _alarm, "BossBarOverlay": _boss, "BossDpsOverlay": _dps, "BuffOverlay": _buff, "ChunkOverlay": _chunk,
    "CookingBarOverlay": _cooking, "CooldownListOverlay": _cooldown_list, "CooldownOverlay": _cooldown,
    "DorchaOverlay": _dorcha, "FrameOverlay": _frame, "MemoOverlay": _memo, "MirrorOverlay": _mirror,
    "PatternWarningOverlay": _pattern, "StatBarOverlay": _stat, "UpcomingPatternsOverlay": _upcoming,
}


def _is_mint(c):
    return c.green() > 180 and c.red() < 60 and c.blue() > 130 and c.alpha() > 200


def _top_row_mint(image):
    return sum(_is_mint(image.pixelColor(x, 0)) for x in range(image.width())) / image.width()


@pytest.mark.parametrize("name", sorted(FACTORIES))
def test_unlocked_fills_whole_window_mint_dash_and_move_cursor(name):
    _app()
    o = FACTORIES[name]()
    try:
        o.set_locked(False)
        assert o.cursor().shape() == Qt.CursorShape.SizeAllCursor, name
        image = o.grab().toImage()
        assert image.width() > 4 and image.height() > 4, name
        w, h = image.width(), image.height()
        alphas = [image.pixelColor(x, y).alpha() for y in range(h) for x in range(w)]
        assert min(alphas) >= 100, f"{name}: 잠금 풀림인데 거의 투명한 곳(알파 {min(alphas)})이 있음 — Windows에서 클릭 통과"
        assert _top_row_mint(image) > .3, f"{name}: 위 테두리가 민트 점선이 아님"
        assert _is_mint(image.pixelColor(0, h // 2)) or _is_mint(image.pixelColor(0, h // 2 + 1)) \
            or _is_mint(image.pixelColor(0, h // 2 - 1)) or _is_mint(image.pixelColor(0, h // 2 + 2)), name
        o.set_locked(True)
        assert o.cursor().shape() == Qt.CursorShape.ArrowCursor, name
        locked = o.grab().toImage()
        assert _top_row_mint(locked) == 0, f"{name}: 잠갔는데 민트 테두리가 남음"
    finally:
        o.close()
