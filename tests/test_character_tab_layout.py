"""동행 탭 새 배치(사용자 12-01 — 시엘 테두리가 이웃 글을 덮는 문제, 시안2 docs/characters/assets/시엘/요청/카드_테두리/
동행탭_새배치_시안2.png): 카드 아래 ♥ 바·퀘스트 줄 없음, 줄 간격 80, 호감도 바는 마우스를 올린 카드 안쪽 위에만."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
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


def test_card_height_without_bar_and_row_gap_80(app, cfg):
    from mabinogi_addon.ui import character_tab as ct

    tab = ct.CharacterTab()
    tab.resize(900, 1200)
    tab.show()
    app.processEvents()
    for card in tab.cards:
        assert card.height() == ct.PAD_TOP + ct.CARD_H + ct.PAD_BOTTOM   # ♥ 바·퀘스트 줄 자리 없음
    first, below = tab.cards[0], tab.cards[ct.COLUMNS]
    art_bottom = first.mapTo(tab, first.card_rect().bottomLeft().toPoint()).y()
    art_top = below.mapTo(tab, below.card_rect().topLeft().toPoint()).y()
    assert abs((art_top - art_bottom) - ct.ROW_GAP) <= 3   # 위 줄 그림 아래 끝 ~ 아래 줄 그림 위 끝 약 80
    # 시엘 위 장식(64.5) + 윗줄 아래 장식(최대 15)이 그 사이에 들어감
    ciel = next(c for c in tab.cards if c.character is roster.CIEL)
    assert -ciel.frame[1].y() <= ct.ROW_GAP - 15
    tab.close()


def test_bar_only_while_hovered_inside_card(app, cfg):
    from mabinogi_addon.ui import character_tab as ct

    tab = ct.CharacterTab()
    for card in tab.cards:
        card.set_affinity(40, "2일 연속 — 쓰다듬기 0/2")
        assert not card.bar_visible()
        if card.soon:   # 준비 중(모나 12-15) — 올려도 바 없음(test_mona_coming_soon)
            continue
        card.enterEvent(None)
        assert card.bar_visible()
        rect = card.card_rect()
        bar = card.bar_rect(rect)
        top = ct.HOVER_BAR_TOP.get(roster.folder(card.character), ct.HOVER_BAR_DEFAULT_TOP) if card.frame \
            else ct.HOVER_BAR_DEFAULT_TOP
        assert rect.contains(bar) and bar.top() - rect.top() == top
        assert bar.left() - rect.left() == ct.HOVER_BAR_LEFT and rect.right() - bar.right() == ct.HOVER_BAR_RIGHT
        card.leaveEvent(None)
        assert not card.bar_visible()
    assert ct.HOVER_BAR_TOP == {"Starline": 30, "레나": 16, "다래": 30, "이안": 22, "아리아": 18, "시엘": 20}
    tab.close()


def test_hover_bar_drawn_on_frame_layer(app, cfg):
    """바는 테두리 층 위에 그림(마우스 올린 카드만) — 올리기 전·후 층 그림이 바 자리에서만 달라짐."""
    from mabinogi_addon.ui import character_tab as ct

    tab = ct.CharacterTab()
    tab.resize(900, 1200)
    tab.show()
    app.processEvents()
    card = tab.cards[3]   # 이안
    card.set_affinity(60)
    before = tab.grab().toImage()
    card.enterEvent(None)
    app.processEvents()
    after = tab.grab().toImage()
    bar = card.bar_rect(card.card_rect()).translated(card.mapTo(tab, card.rect().topLeft()).toPointF())
    cx, cy = int(bar.left() + bar.width() * 0.3), int(bar.center().y())
    assert before.pixelColor(cx, cy) != after.pixelColor(cx, cy)   # 바 채움이 보임
    tab.close()


@pytest.mark.parametrize("dark", [False, True], ids=["라이트", "어두운"])
def test_bar_track_has_edge_line_on_white_card(app, cfg, dark, monkeypatch):
    """사용자 12-01 '밝은 테마에서 호감도 바가 안 보여 — 바 테두리 선만': 흰 바탕 카드(시엘)에서 빈 트랙(호감도 0) 둘레 1px 선이
    선을 뺀 그림과 달리 보이고 흰 트랙보다 어두움 — 라이트·어두운 테마 모두. 크기·위치는 그대로."""
    from PySide6.QtGui import QColor

    from mabinogi_addon.ui import character_tab as ct
    from mabinogi_addon.ui import theme

    def shot():
        tab = ct.CharacterTab()
        tab.resize(900, 1200)
        tab.show()
        app.processEvents()
        card = next(c for c in tab.cards if c.character is roster.CIEL)
        card.set_affinity(0)
        card.enterEvent(None)
        app.processEvents()
        image = tab.grab().toImage()
        bar = card.bar_rect(card.card_rect()).translated(card.mapTo(tab, card.rect().topLeft()).toPointF())
        tab.close()
        return image, bar

    if dark:
        theme.apply_theme("custom", {"background": "#1f2125", "accent": "#10a37f", "content": "auto"})
    try:
        image, bar = shot()
        monkeypatch.setattr(ct, "HOVER_TRACK_EDGE", QColor(0, 0, 0, 0))
        plain, _ = shot()
    finally:
        theme.apply_theme("light")
    x = int(bar.left() + bar.width() * 0.6)
    track_top = int(bar.center().y() - ct.HOVER_TRACK_H / 2)
    inside = image.pixelColor(x, track_top + ct.HOVER_TRACK_H // 2)
    assert inside.lightness() > 240                               # 흰 트랙
    for y in (track_top - 1, track_top + ct.HOVER_TRACK_H):        # 위·아래 둘레 줄
        line, without = image.pixelColor(x, y), plain.pixelColor(x, y)
        assert line != without and inside.lightness() - line.lightness() >= 30, (y, line.name(), without.name())
