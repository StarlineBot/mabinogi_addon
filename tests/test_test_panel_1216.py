"""동행 탭 '시험' 칸(제작자) 개선 — 사용자 12-16(QA 전달):
A. X·같은 카드 '시험'으로만 닫힘(마우스가 벗어나도 그대로), 다른 카드 '시험' → 그 캐릭터로 옮김.
B. 표 줄 = 그 캐릭터 구간 전부 — 퀘스트 세 칸 · 열리기 직전 한 칸 · 이벤트 ! 직전 한 칸 · 잠김. 그림 버튼 = 그림 있는 퀘스트 구간.
C. 호감도 바로 바꾸기 구간 버튼 글이 잘리지 않음."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config
from mabinogi_addon.character import affinity as aff
from mabinogi_addon.character import memories, quests, roster

DARE = "조용한 여성"
KEYS = {c.name: c.key for c in roster.playable()}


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


def _tab(cfg):
    from mabinogi_addon.ui import character_tab as ct
    cfg.write_text(json.dumps({"voice": {"pack": DARE}, "character": {"affinity": {}}}), encoding="utf-8")
    tab = ct.CharacterTab()
    tab.resize(1100, 1400)
    tab.set_creator(True)
    tab.show()
    return tab, {c.character.name: c for c in tab.cards}


def _load(raw, key):
    return aff.Affinity.load(raw, key=key)


# ---- B. 맞추기 새 종류(열리기 직전·이벤트 ! 직전) ----
def test_arrange_free_and_event_kinds():
    key = KEYS["다래"]
    a = _load(memories.arrange({"rules": 2, "value": 3}, "다래", 100, "free", key), key)
    assert (a.value, a.stages[a.cleared], a.taken) == (99, 75, False)
    a = _load(memories.arrange({"rules": 2, "value": 3}, "다래", 125, "event", key), key)
    assert (a.value, a.stages[a.cleared], a.taken, a.event_seen) == (124, 100, False, False)
    assert quests.state(a, "다래") == "event"   # 머리 위 '!'
    star = KEYS["Starline"]
    a = _load(memories.arrange({"rules": 2, "value": 3}, "Starline", 50, "free", star), star)
    assert (a.value, a.stages[a.cleared]) == (49, 25)


@pytest.mark.parametrize("kind,state", [("offer", "offer"), ("progress", "progress"), ("done", "done")])
def test_arrange_berta_200_and_bjorn_stages(kind, state):
    berta = KEYS["베르타"]
    a = _load(memories.arrange({"rules": 2}, "베르타", 200, kind, berta), berta)
    assert (a.value, a.stages[a.cleared], quests.state(a, "베르타")) == (199, 100, state)
    bjorn = KEYS["비요른"]
    a = _load(memories.arrange({"rules": 2}, "비요른", 300, kind, bjorn), bjorn)
    assert (a.value, a.stages[a.cleared]) == (299, 200)


def test_arrange_rejects_stage_outside_character_table():
    with pytest.raises(ValueError):
        memories.arrange({"rules": 2}, "베르타", 125, "offer", KEYS["베르타"])   # 베르타 표엔 125 없음
    with pytest.raises(ValueError):
        memories.arrange({"rules": 2}, "다래", 50, "nope", DARE)


def _modes(name):
    c = next(c for c in roster.playable() if c.name == name)
    return [(r.stage, r.mode) for r in memories.test_rows(roster.folder(c), c.key)]


def test_rows_follow_each_character_table():
    dare = [(25, "quest"), (50, "quest"), (75, "free"), (100, "free"), (125, "event"), (150, "quest")]
    for name in ("다래", "레나", "이안", "아리아", "시엘"):
        assert _modes(name) == dare, name
    assert _modes("Starline") == [(25, "quest"), (50, "free"), (75, "free"), (100, "free"), (125, "event"),
                                  (150, "locked")]
    # 베르타·비요른: 구간 표 그대로. 옷 그림(영상판 한 벌)이 아직 없는 퀘스트 구간은 잠김(quests.ready — 지금 데이터 기준)
    berta = _modes("베르타")
    assert [s for s, _ in berta] == [25, 50, 75, 100, 200, 300] and dict(berta)[50] == dict(berta)[200] == "quest"
    bjorn = _modes("비요른")
    assert [s for s, _ in bjorn] == [50, 100, 150, 200, 300] and dict(bjorn)[200] == "quest"
    for name in ("베르타", "비요른"):
        c = next(c for c in roster.playable() if c.name == name)
        for row in memories.test_rows(roster.folder(c), c.key):
            want = ("free" if row.stage in aff.free_for(c.key)
                    else "quest" if quests.of(roster.folder(c), row.stage) is not None else "locked")
            assert row.mode == want and (row.reason == "outfit") == (want == "locked"), (name, row)


# ---- B·C. 화면 ----
@pytest.mark.parametrize("name,count", [("다래", 6), ("Starline", 6), ("베르타", 6), ("비요른", 5)])
def test_panel_rows_pictures_and_editor_buttons(app, cfg, name, count):
    tab, cards = _tab(cfg)
    card = cards[name]
    tab.menu_pressed(card, "test")
    panel = tab.test_panel
    panel._anim.stop()
    panel.setGeometry(panel._anim.endValue())   # 펼침 움직임 끝 자리로
    rows = panel.rows
    assert panel.isVisible() and len(rows) == count
    for row in rows:
        if row.mode in memories.ONE_KINDS:
            assert panel.buttons[(row.stage, row.mode)].isEnabled()
            assert not any((row.stage, k) in panel.buttons for k in memories.TEST_KINDS)
        else:
            assert all(panel.buttons[(row.stage, k)].isEnabled() == (row.mode == "quest") for k in memories.TEST_KINDS)
    folder = roster.folder(card.character)
    want = sorted(s for s, q in quests.QUESTS.get(folder, {}).items() if q.picture)
    assert sorted(panel.picture_buttons) == want
    locked = [r.stage for r in rows if r.mode == "locked"]
    assert panel.locked_hint.isVisible() == bool(locked)
    assert all(str(s) in panel.locked_hint.text() for s in locked)
    # 구간 버튼 글이 잘리지 않고 칸 안
    stages = aff.stages_for(card.character.key)
    shown = [b for b in panel.editor.buttons if not b.isHidden()]
    assert [b.text() for b in shown] == [str(s) for s in stages]
    for b in shown:
        assert b.sizeHint().width() <= b.width(), (b.text(), b.sizeHint().width(), b.width())
        right = b.mapTo(panel, QPoint(b.width(), 0)).x()
        assert right <= panel.width() - 8, (b.text(), right, panel.width())
    tab.close()


def test_panel_event_button_arranges_event(app, cfg):
    tab, cards = _tab(cfg)
    tab.menu_pressed(cards["다래"], "test")
    tab.test_panel.buttons[(125, "event")].click()
    a = tab._affinity_of(cards["다래"].character)
    assert a.value == 124 and quests.state(a, "다래") == "event" and tab.testing(DARE)
    assert tab.test_panel.isVisible()
    tab.close()


# ---- A. 닫기 ----
def test_test_panel_closes_only_by_x_or_same_button(app, cfg):
    tab, cards = _tab(cfg)
    dare, lena = cards["다래"], cards["레나"]
    tab.menu_pressed(dare, "test")
    panel = tab.test_panel
    assert panel.isVisible() and panel.card is dare
    far = QPoint(tab.width() - 2, tab.height() - 2)
    tab._maybe_close_drawer(far)                      # 마우스가 카드·칸 밖 → 시험 칸은 그대로
    assert panel.isVisible() and panel.card is dare
    tab._hover_card(lena)
    tab._hover_timer.timeout.emit()                   # 다른 카드 메뉴가 떠도 그대로
    assert panel.isVisible() and panel.card is dare
    tab.menu_pressed(lena, "test")                    # 다른 카드 '시험' → 그 캐릭터로 옮김
    assert panel.isVisible() and panel.card is lena and panel.title.text().endswith("레나")
    from PySide6.QtWidgets import QPushButton
    known = set(panel.buttons.values()) | set(panel.picture_buttons.values()) | set(panel.editor.buttons) | {
        panel.restore_button, panel.again_button, panel.close_button}
    stray = [b for b in panel.findChildren(QPushButton) if b.isVisibleTo(panel) and b not in known]
    assert stray == []   # 앞 캐릭터 줄·그림 버튼이 남아 겹치지 않음
    tab.menu_pressed(lena, "test")                    # 같은 카드 '시험' 다시 → 닫힘
    assert not panel.isVisible()
    tab.menu_pressed(dare, "test")
    panel.close_button.click()                        # X → 닫힘
    assert not panel.isVisible() and panel.card is None
    # 옷장 칸은 지금처럼 밖으로 나가면 닫힘
    tab.menu_pressed(dare, "wardrobe")
    if tab.drawer.isVisible():
        tab._maybe_close_drawer(far)
        assert not tab.drawer.isVisible()
    tab.close()


def test_creator_off_closes_test_panel(app, cfg):
    tab, cards = _tab(cfg)
    tab.menu_pressed(cards["다래"], "test")
    tab.set_creator(False)
    assert not tab.test_panel.isVisible()
    tab.close()


# ---- 줄 이름 = 순서 + 구간(사용자 12-16, 화면 글만) ----
def _labels(name):
    c = next(c for c in roster.playable() if c.name == name)
    return [r.label() for r in memories.test_rows(roster.folder(c), c.key)]


def test_row_labels_order_and_stage():
    assert _labels("다래") == ["퀘스트 1 · ♥25", "퀘스트 2 · ♥50", "♥75 바로 열림", "♥100 바로 열림", "♥125 이벤트",
                              "퀘스트 3 · ♥150"]
    assert _labels("베르타") == ["♥25 바로 열림", "퀘스트 1 · ♥50", "♥75 바로 열림", "퀘스트 2 · ♥100", "퀘스트 3 · ♥200", "퀘스트 4 · ♥300"]
    assert _labels("비요른") == ["♥50 바로 열림", "♥100 바로 열림", "퀘스트 1 · ♥150", "퀘스트 2 · ♥200", "퀘스트 3 · ♥300"]
    assert _labels("Starline") == ["퀘스트 1 · ♥25", "♥50 바로 열림", "♥75 바로 열림", "♥100 바로 열림", "♥125 이벤트",
                                   "♥150"]


def test_panel_shows_row_labels(app, cfg):
    tab, cards = _tab(cfg)
    tab.menu_pressed(cards["비요른"], "test")
    panel = tab.test_panel
    texts = [panel.grid.itemAtPosition(r, 0).widget().text() for r in range(1, len(panel.rows) + 1)]
    assert texts == ["♥50 바로 열림", "♥100 바로 열림", "퀘스트 1 · ♥150", "퀘스트 2 · ♥200", "퀘스트 3 · ♥300"]
    tab.close()
