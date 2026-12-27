"""'준비 중' 카드(기획 12-15 — 시엘 11-30·모나 12-15가 쓰던 방식): 그림 위 늘 덮개·'준비 중' 칸, 누르거나 올려도 아무 일 없음,
호감도 감소·by_pack 어디에도 안 걸림. 모나가 12-27 공개돼 지금 명단에는 없음 → 가짜 캐릭터로 기능만 지킴."""
import dataclasses
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config
from mabinogi_addon.character import roster


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", path)
    real_read, real_write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: real_write(data, path))
    return path


SOON = dataclasses.replace(roster.MONA, key="준비중", name="준비중", pack="준비중", coming_soon=True)


@pytest.fixture
def soon(monkeypatch):
    monkeypatch.setattr(roster, "ROSTER", (*(c for c in roster.ROSTER if c is not roster.MONA), SOON))


def test_never_chosen(soon):
    assert SOON not in roster.playable() and all(not c.coming_soon for c in roster.playable())
    for pack in ("", SOON.pack):
        assert roster.by_pack(pack) is not SOON


def _release(widget):
    pos = QPointF(widget.width() / 2, 100)
    return QMouseEvent(QMouseEvent.Type.MouseButtonRelease, pos, pos, Qt.MouseButton.LeftButton,
                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)


def test_card_does_nothing_and_shows_soon(app, cfg, soon):
    from mabinogi_addon.ui.character_tab import CharacterTab

    tab = CharacterTab()
    card = next(c for c in tab.cards if c.character is SOON)
    clicked, hovered = [], []
    card.clicked.connect(clicked.append)
    card.hovered.connect(hovered.append)
    card.mouseReleaseEvent(_release(card))
    card.enterEvent(None)
    card.set_selected(True)
    card.set_pending(True)
    tab.preview(SOON)
    tab.choose(SOON)   # 신호를 거치지 않고 불려도 저장·인사 없음
    assert config.load_voice_pack() == "" and not card.pending()
    assert clicked == [] and hovered == [] and not card.selected() and not card.pending() and not card.bright()
    assert not card.has_menu() and not card.bar_visible()
    assert card.cursor().shape() == Qt.CursorShape.ForbiddenCursor and card.toolTip() == "준비 중이에요"
    tab.set_creator(True)
    assert card.menu == [] and not card.has_menu()   # 제작자 메뉴(모션 보기·호감도 편집기)도 없음
    # '준비 중' 알약은 얼굴을 가리지 않게 메뉴 버튼 줄(부탁·추억·옷장) 자리 — 이름 바로 위(사용자 12-16)
    rect = card.card_rect()
    soon = card.soon_rect(rect)
    other = next(c for c in tab.cards if c.character is roster.BJORN)   # 이름 올림 없는 이웃 카드
    other._place_menu()
    menu_y = other.menu[0].y() - other.card_rect().top()
    assert abs((soon.top() - rect.top()) - menu_y) <= 1 and soon.height() == other.menu[0].height()
    assert soon.top() > rect.top() + rect.height() * 0.7   # 카드 아래 30% 안(얼굴은 위쪽)
    assert abs(soon.center().x() - rect.center().x()) < 1
    tab.close()


def test_refresh_selects_nothing_and_decay_skips_it(app, cfg, soon, monkeypatch):
    from mabinogi_addon.ui import character_controller as cc
    from mabinogi_addon.ui.character_tab import CharacterTab

    config.save_voice_pack("")
    tab = CharacterTab()
    tab.refresh()
    assert not any(c.selected() for c in tab.cards)
    seen = []
    real = config.load_affinity
    monkeypatch.setattr(config, "load_affinity", lambda key, *a, **k: seen.append(key) or real(key, *a, **k))
    ctrl = cc.CharacterController()
    ctrl._decay_all("2026-12-10", "2026-12-15")
    assert SOON.key not in seen and seen   # 고를 수 있는 캐릭터만 줄어들기
    tab.close()
