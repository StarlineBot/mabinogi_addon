"""동행 탭 카드 메뉴 — 부탁·추억·옷장·시험(기획 12-03 docs/pet-game-awareness-spec.md 8-2절)."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config
from mabinogi_addon.character import affinity as aff
from mabinogi_addon.character import memories, quests

DARE = "조용한 여성"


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


def _tab(cfg, affinity=None, creator=False):
    from mabinogi_addon.ui import character_tab as ct
    cfg.write_text(json.dumps({"voice": {"pack": DARE}, "character": {"affinity": affinity or {}}}), encoding="utf-8")
    tab = ct.CharacterTab()
    tab.resize(1100, 640)
    tab.set_creator(creator)
    tab.show()
    return tab, {c.character.name: c for c in tab.cards}


def test_hover_shows_menu_after_300ms_drawer_only_from_wardrobe_one_panel_and_leave_closes(app, cfg):
    tab, cards = _tab(cfg, {DARE: {"rules": 2, "value": 60, "cleared": 2}})
    dare = cards["다래"]
    tab._hover_card(dare)
    assert not dare.menu_visible()                       # 0.3초 전엔 없음
    tab._hover_timer.timeout.emit()
    assert dare.menu_visible() and tab.open_panel() is None and not tab.drawer.isVisible()
    assert [b.text() for b in dare.menu if b.isVisible()] == ["부탁", "추억", "옷장", "스티커"]   # 비제작자는 시험 없음
    assert dare.menu_button("test") is None
    soon = next(c for c in tab.cards if c.character.coming_soon) if any(c.character.coming_soon for c in tab.cards) else None
    if soon is not None:
        assert not soon.has_menu()                       # 준비 중 카드는 메뉴 없음
    dare.menu_button("memory").click()
    assert tab.open_panel() == "memory" and dare.menu_button("memory").active
    dare.menu_button("wardrobe").click()                 # 한 번에 한 칸
    assert tab.open_panel() == "wardrobe" and not tab.memory.isVisible() and tab.drawer.isVisible()
    assert dare.menu_button("wardrobe").active and not dare.menu_button("memory").active
    gap = tab.drawer.geometry().left() - (dare.mapTo(tab, QPoint(0, 0)).x() + dare.width())
    assert gap == 16 or tab.drawer.geometry().right() < dare.mapTo(tab, QPoint(0, 0)).x()   # 카드 옆(간격 16)
    tab._maybe_close_drawer(QPoint(2, 2))                # 카드·칸 밖 → 닫힘
    assert tab.open_panel() is None and not dare.menu_visible()


def test_ask_dimmed_without_request_and_card_bubble_when_not_companion(app, cfg):
    tab, cards = _tab(cfg, {DARE: {"rules": 2, "value": 49, "cleared": 1}})
    lena_key = cards["레나"].character.key
    config.save_character(affinity=(lena_key, {"rules": 2, "value": 150, "cleared": 4, "eventSeen": True}))   # 150 — 다음 이야기 없음
    tab.refresh()
    tab.quest_handler = lambda key: False                # 화면 펫 없음 → 카드 옆 말풍선
    lena, dare = cards["레나"], cards["다래"]
    tab._hover_card(lena)
    tab._hover_timer.timeout.emit()
    assert lena.menu_button("ask").dim                   # 부탁 없음 → 흐림
    tab.menu_pressed(lena, "ask")
    assert not tab.bubble.isVisible()
    tab._hover_card(dare)
    tab._hover_timer.timeout.emit()
    assert not dare.menu_button("ask").dim               # 다래 50 ! 있음
    tab.menu_pressed(dare, "ask")
    assert tab.bubble.isVisible() and tab.bubble.card is dare and dare.menu_button("ask").active
    to_pet = []
    tab.quest_handler = lambda key: to_pet.append(key) or True   # 함께하는 캐릭터·펫 떠 있음 → 펫이 말함
    tab.menu_pressed(dare, "ask")
    assert to_pet == [DARE]


def test_memory_cells_lock_by_stage_and_picture_cell_opens_picture(app, cfg, monkeypatch):
    a = aff.Affinity.load({"rules": 2, "value": 30, "cleared": 1})
    items = memories.memories("다래", a)
    assert [(m.kind, m.stage, m.unlocked) for m in items] == [("picture", 50, False), ("motion", 25, True),
                                                              ("motion", 75, False), ("motion", 100, False), ("motion", 125, False),
                                                              ("picture", 150, False)]   # ♥100·125 모션(12-14)   # 150 그림 — 하얀 오프숄더 영상판(12-10)으로 퀘스트가 생겨 보임
    assert items[0].title == "편한 옷으로" and items[1].title == "양 인형" and items[2].title == "비눗방울"
    a = aff.Affinity.load({"rules": 2, "value": 80, "cleared": 3})
    assert [m.unlocked for m in memories.memories("다래", a)] == [True, True, True, False, False, False]   # 150 그림은 150에서
    a = aff.Affinity.load({"rules": 2, "value": 150, "cleared": 4})
    assert all(m.unlocked for m in memories.memories("다래", a))
    assert [(m.kind, m.stage) for m in memories.memories("시엘", a)] == [("picture", 50), ("motion", 25), ("motion", 75),
                                                                     ("motion", 100), ("motion", 125), ("picture", 150)]   # ♥100·125 모션(12-15)   # 이미 깬 그림은 그대로
    b = aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3})
    assert [(m.kind, m.stage) for m in memories.memories("시엘", b)] == [("picture", 50), ("motion", 25), ("motion", 75),
                                                                     ("motion", 100), ("motion", 125), ("picture", 150)]   # ♥100·125 모션(12-15)
    # 150 퀘스트 그림은 니트 머플러 영상판(12-10)으로 퀘스트가 생겨 잠긴 칸으로 보임 — 50은 흰 후드 코트(기획 12-03)

    tab, cards = _tab(cfg, {DARE: {"rules": 2, "value": 60, "cleared": 2}})
    dare = cards["다래"]
    tab.menu_pressed(dare, "memory")
    assert [c.item.unlocked for c in tab.memory.cells] == [True, True, False, False, False, False]
    shown = []
    from mabinogi_addon.ui import quest_talk
    monkeypatch.setattr(quest_talk.QuestTalk, "show_picture", lambda self, q: shown.append(q.stage) or None)
    tab._memory_picked(dare, tab.memory.cells[0].item)  # 완료 그림 칸 → 그림 창
    assert shown == [50]
    played = []
    tab.motion_requested.connect(played.append)
    tab._memory_picked(dare, tab.memory.cells[1].item)  # 함께하지 않으면 모션 안 틂
    assert played == []
    tab.companion_check = lambda key: True
    tab._memory_picked(dare, tab.memory.cells[1].item)
    assert played == ["motion_sheep_doll"]


@pytest.mark.parametrize("stage,kind,value,cleared,state", [
    (25, "offer", 24, 0, "offer"), (25, "progress", 24, 0, "progress"), (25, "done", 24, 0, "done"),
    (50, "offer", 49, 1, "offer"), (50, "progress", 49, 1, "progress"), (50, "done", 49, 1, "done"),
])
def test_arrange_sets_value_taken_and_progress(stage, kind, value, cleared, state):
    raw = memories.arrange({"rules": 2, "value": 3}, "다래", stage, kind)
    a = aff.Affinity.load(raw)
    assert (a.value, a.cleared, quests.state(a, "다래")) == (value, cleared, state)
    assert a.taken == (kind != "offer")
    if stage == 50:
        done, total = a.quest_count(quests.QUESTS["다래"][50].goals)
        assert done == {"offer": 0, "progress": 1, "done": total}[kind]


def test_test_panel_arrange_restore_exact_even_after_restart_and_creator_only(app, cfg):
    before = {"rules": 2, "value": 12, "cleared": 0, "talks": 7}
    tab, cards = _tab(cfg, {DARE: before}, creator=True)
    config.save_character(outfit=(DARE, ""))
    dare = cards["다래"]
    dare.menu_button("test")                              # 제작자만
    tab.menu_pressed(dare, "test")
    panel = tab.test_panel
    assert panel.isVisible() and not panel.testing.isVisible()
    assert panel.buttons[(75, "free")].isEnabled() and (75, "offer") not in panel.buttons   # 75는 퀘스트 없이 열림 — '열리기 직전' 한 칸(12-16)
    assert panel.buttons[(150, "offer")].isEnabled()   # 150은 하얀 오프숄더 영상판(12-10)이라 열림
    panel.buttons[(50, "done")].click()
    a = tab._affinity_of(dare.character)
    assert a.value == 49 and quests.state(a, "다래") == "done" and tab.testing(DARE)
    assert panel.testing.isVisible() and panel.testing.text().startswith("시험 중")
    panel.buttons[(25, "offer")].click()                  # 두 번째 맞추기 — 저장본은 처음 그대로
    assert config.load_character_test_backup()[DARE]["affinity"] == before

    from mabinogi_addon.ui import character_tab as ct
    tab2 = ct.CharacterTab()
    tab2.set_creator(True)                                # 앱을 껐다 켜도(새 탭) 되돌릴 수 있음
    assert tab2.testing(DARE)
    tab2.restore_test(DARE)
    assert config.load_affinity(DARE) == before and not tab2.testing(DARE)
    assert config.load_outfit(DARE) == ""

    tab2.set_creator(False)
    dare2 = next(c for c in tab2.cards if c.character.key == DARE)
    assert dare2.menu_button("test") is None


# ---- 호감도 숫자 대신 차수(사용자 12-04 '차수로 — 모션끼리 1차 2차, 옷끼리 1차 2차') ----
_NUMBERS = ("25", "50", "75", "100", "149", "150")


@pytest.mark.parametrize("folder", ["다래", "레나", "아리아", "이안", "시엘", "Starline"])
def test_memory_labels_are_orders_without_affinity_numbers(folder):
    for value, cleared in ((0, 0), (60, 2), (150, 4)):
        items = memories.memories(folder, aff.Affinity.load({"rules": 2, "value": value, "cleared": cleared}))
        pictures = [m for m in items if m.kind == "picture"]
        shown_motions = [m for m in items if m.kind == "motion"]
        assert [m.order for m in pictures] == list(range(1, len(pictures) + 1))      # 그림·옷끼리 1, 2(있는 것만)
        assert [m.order for m in shown_motions] == list(range(1, len(shown_motions) + 1))   # 모션끼리 따로 1, 2
        for m in items:
            text = m.sub + m.locked_text()
            assert not any(n in text for n in _NUMBERS), (folder, m)
            want = "그림·이야기" if m.kind == "picture" and m.unlocked else (
                f"{m.order}차" if m.kind == "picture" else f"{m.order}차 모션")
            assert m.sub == want
        assert all(m.locked_text() == f"{m.order}차 {'옷' if m.kind == 'picture' else '모션'}은 더 친해지면 열려요"
                   for m in items)
    ciel = memories.memories("시엘", aff.Affinity.load({"rules": 2, "value": 0}))
    if folder == "시엘":   # 니트 머플러 영상판(12-10) — 그림 칸 1·2차, 모션 1·2차
        assert sorted((m.kind, m.order) for m in ciel) == [("motion", 1), ("motion", 2), ("motion", 3), ("motion", 4),
                                                             ("picture", 1), ("picture", 2)]


def test_memory_locked_cell_tooltip_and_drawer_captions_use_orders(app, cfg):
    tab, cards = _tab(cfg, {DARE: {"rules": 2, "value": 30, "cleared": 1}})
    dare = cards["다래"]
    tab.menu_pressed(dare, "memory")
    cells = tab.panels["memory"].cells
    assert [c.toolTip() for c in cells if not c.item.unlocked] == [
        "1차 옷은 더 친해지면 열려요", "2차 모션은 더 친해지면 열려요", "3차 모션은 더 친해지면 열려요",
        "4차 모션은 더 친해지면 열려요", "2차 옷은 더 친해지면 열려요"]
    tab.menu_pressed(dare, "wardrobe")
    captions = [c.caption() for c in tab.drawer.cells]
    assert captions == ["1차", "2차"] and [c.locked_text() for c in tab.drawer.cells] == [
        "1차 옷은 더 친해지면 열려요", "2차 옷은 더 친해지면 열려요"]
