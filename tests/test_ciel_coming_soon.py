"""시엘 '준비 중' 카드(기획 11-30, 사용자 '컨셉 이미지만 공개하고 선택 안 되게끔' — 시안 B
docs/assets/character-ciel-teaser-20261130/ciel_B.png): 상반신 카드에 늘 덮개, 바 자리에 '준비 중', 누르거나 올려도 아무 일 없음."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config, paths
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


def test_roster_order_and_never_chosen_by_pack():
    names = [c.name for c in roster.ROSTER]
    assert names[:6] == ["Starline", "레나", "다래", "이안", "아리아", "시엘"] and names[6:] == ["???", "???"]
    ciel = roster.CIEL
    assert ciel.coming_soon and not ciel.has_pet and ciel not in roster.playable()
    for pack in ("", ciel.pack, ciel.key, "시엘"):   # 기본 녹음("")·이름으로도 시엘이 골라지지 않음
        assert roster.by_pack(pack) is not ciel
    assert roster.by_pack("") is None
    assert (paths.resource_dir() / "characters" / ciel.card).is_file()


def test_card_art_is_upper_body_at_card_ratio(app):
    from PySide6.QtGui import QPixmap
    art = QPixmap(str(paths.resource_dir() / "characters" / roster.CIEL.card))
    assert (art.width(), art.height()) == (438, 547)   # 상반신을 폭 438로, 카드 칸 4:5에 맞춰 아래를 자름(늘이지 않음)
    # 0.63.1(사용자 제보 '시엘 머리가 잘렸어'): 정수리까지 그린 판 — 맨 윗줄 불투명 20화소 이하(옛 판 269~277)
    image = art.toImage()
    top = sum(1 for x in range(image.width()) if image.pixelColor(x, 0).alpha() > 200)
    assert top <= 20, top


def _release(widget):
    pos = QPointF(widget.width() / 2, 100)
    return QMouseEvent(QMouseEvent.Type.MouseButtonRelease, pos, pos, Qt.MouseButton.LeftButton,
                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)


def test_card_does_nothing_and_shows_soon(app, cfg):
    from mabinogi_addon.ui.character_tab import CharacterCard, CharacterTab

    tab = CharacterTab()
    card = next(c for c in tab.cards if c.character is roster.CIEL)
    clicked, hovered = [], []
    card.clicked.connect(clicked.append)
    card.hovered.connect(hovered.append)
    card.mouseReleaseEvent(_release(card))
    card.enterEvent(None)
    card.set_selected(True)
    card.set_pending(True)
    tab.preview(roster.CIEL)
    tab.choose(roster.CIEL)   # 신호를 거치지 않고 불려도 저장·인사 없음
    assert config.load_voice_pack() == "" and not card.pending()
    assert clicked == [] and hovered == [] and not card.selected() and not card.pending() and not card.bright()
    assert card.cursor().shape() == Qt.CursorShape.ForbiddenCursor and card.toolTip() == "준비 중이에요"
    assert isinstance(card, CharacterCard) and card.frame is None   # 테두리 그림 없음 — 얇은 선
    tab.set_creator(True)
    editor = tab.editors[tab.cards.index(card)]
    assert editor.isHidden()   # 제작자 호감도 편집기도 없음
    others = [e for c, e in zip(tab.cards, tab.editors) if c is not card]
    assert all(not e.isHidden() for e in others)
    image = card.grab().toImage()
    assert image.height() == card.sizeHint().height()
    # 바 자리(카드 아래) 가운데는 검은 '준비 중' 칸
    from mabinogi_addon.ui.character_tab import BAR_H, CARD_H, PAD_BOTTOM, PAD_TOP
    y = int((PAD_TOP + CARD_H + PAD_BOTTOM + 4) * image.height() / card.height())
    px = image.pixelColor(8, y)
    assert px.red() < 40 and px.green() < 40 and px.blue() < 40, (px.name(), BAR_H)
    tab.close()


def test_refresh_with_default_voice_selects_nothing_and_decay_skips_ciel(app, cfg, monkeypatch):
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
    ctrl._decay_all("2026-11-20", "2026-11-30")
    assert roster.CIEL.key not in seen and seen   # 고를 수 있는 캐릭터만 줄어들기
    tab.close()
