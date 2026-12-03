"""나머지 50·150 퀘스트 9개(기획 12-03 — docs/pet-game-awareness-spec.md 8-3절): 데이터·셈·옷 그림 없는 단계."""
from __future__ import annotations

import datetime
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QImageReader
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config, paths
from mabinogi_addon.character import affinity as aff
from mabinogi_addon.character import lines as ln
from mabinogi_addon.character import memories, outfits, quests, roster

TARGETS = {("시엘", 50): 5, ("시엘", 150): 10, ("이안", 50): 2, ("이안", 150): 3, ("아리아", 50): 3, ("아리아", 150): 5,
           ("레나", 50): 5, ("레나", 150): 10, ("다래", 150): 10}   # 이안·아리아는 형평성 조정(사용자 12-03)
NEW = [("시엘", 50), ("시엘", 150), ("이안", 50), ("이안", 150), ("아리아", 50), ("아리아", 150),
       ("레나", 50), ("레나", 150), ("다래", 150)]
KEY = {roster.folder(c): c.key for c in roster.playable()}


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


@pytest.mark.parametrize("folder,stage", NEW)
def test_quest_data_lines_progress_outfit_picture(folder, stage):
    quest = quests.QUESTS[folder][stage]
    data = ln.read(paths.resource_dir() / "characters" / folder / "lines.json")
    for situation in ("quest_offer", "quest_progress", "quest_thanks"):
        group = [line for line in data.lines[situation] if line.stage == stage]
        assert len(group) == 1, situation                                  # 여러 줄 묶음 하나(누르면 다음 줄)
        texts = (group[0].text, *group[0].more)
        assert all(0 < len(t) <= ln.MAX_CHARS for t in texts)              # 모든 줄 30자 안
    thanks = [line for line in data.lines["quest_thanks"] if line.stage == stage][0]
    assert 1 <= quest.reveal_after <= len(thanks.more)                     # 옷·그림 뒤에도 남은 줄
    a = aff.Affinity.load({"rules": 2, "value": stage - 1, "cleared": aff.STAGES.index(stage) - 1})
    a.take()
    (kind, target), = quest.goals                                          # 칸 하나짜리(5·10칸)
    assert target == TARGETS[(folder, stage)] and kind in quests.GOAL_KINDS
    assert f"{quest.label(folder)} {a.quest_count(quest.goals)[0]}/{target}" == f"{quest.title} 0/{target}"   # 진행 글
    if quests.ready(folder, quest):
        assert quests.progress_text(a, folder, folder) == f"{quest.title} 0/{target}"
    reader = QImageReader(str(paths.resource_dir() / quest.picture))
    assert (reader.size().width(), reader.size().height()) == (2432, 1368)  # 완료 그림(16:9)
    assert quest.memory
    assert outfits.find(folder, quest.outfit).level == stage
    # 시엘 150(니트 머플러)만 그림 전 — card.png 없어 잠김(기획 12-03, 흰 후드 코트로 50은 열림)
    assert quests.ready(folder, quest) == ((folder, stage) != ("시엘", 150))


def test_counts_only_after_taking_aria_two_a_day_ian_once_a_day():
    goals = quests.QUESTS["아리아"][150].goals   # 5칸
    a = aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3})
    assert not a.count("pet", goals, "2026-12-03", daily=2)              # 받기 전 행동은 안 셈
    a.take()
    daily = quests.DAILY_GOALS["pet"]
    assert a.count("pet", goals, "2026-12-03", daily) and a.count("pet", goals, "2026-12-03", daily)
    assert not a.count("pet", goals, "2026-12-03", daily)               # 하루 2칸까지
    assert a.count("pet", goals, "2026-12-04", daily) and a.quest_count(goals) == (3, 5)
    aria50 = quests.QUESTS["아리아"][50].goals   # 3칸 — 하루 2칸이라 2일에 걸쳐 참
    d = aff.Affinity.load({"rules": 2, "value": 49, "cleared": 1})
    d.take()
    assert d.count("pet", aria50, "2026-12-03", daily) and d.count("pet", aria50, "2026-12-03", daily)
    assert not d.count("pet", aria50, "2026-12-03", daily) and not d.quest_complete(aria50)
    assert d.count("pet", aria50, "2026-12-04", daily) and d.quest_complete(aria50) and quests.state(d, "아리아") == "done"
    ian = quests.QUESTS["이안"][150].goals   # 3일
    b = aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3})
    b.take()
    days = quests.DAILY_GOALS["app_day"]
    assert b.count("app_day", ian, "2026-12-03", days) and not b.count("app_day", ian, "2026-12-03", days)
    assert b.count("app_day", ian, "2026-12-07", days) and b.quest_count(ian) == (2, 3)   # 연속 아니어도 됨
    c = aff.Affinity.load(b.to_dict())                                   # 저장했다 읽어도 같은 날은 안 셈
    assert not c.count("app_day", ian, "2026-12-07", days)
    assert not b.count("pet", ian, "2026-12-08", 2)                      # 그 퀘스트에 없는 칸은 안 셈


def test_siel_50_opens_with_hood_coat_but_150_stops_at_149_without_muffler_card():
    a = aff.Affinity.load({"rules": 2, "value": 40, "cleared": 1})
    a.game_points = 0
    for _ in range(20):
        a._add(10)
        a.gained = 0
    assert a.value == 49 and a.at_ceiling()                              # 49에서 멈춤
    assert quests.state(a, "시엘") == "offer"                           # 흰 후드 코트 카드가 있으니 !(기획 12-03)
    assert memories.testable("시엘", 50) and not memories.testable("시엘", 150)
    b = aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3})
    assert b.at_ceiling() and quests.state(b, "시엘") is None           # 니트 머플러 그림 전 — ! 없이 149에서 멈춤
    assert not quests.card_text(b, "시엘", "시엘").startswith("새 이야기")
    assert quests.state(b, "아리아") == "offer"                         # 옷 그림이 있는 캐릭터는 !


@pytest.mark.parametrize("folder,stage", [f for f in NEW if f != ("시엘", 150)])
def test_arrange_offer_progress_done_then_claim_opens_stage(folder, stage):
    quest = quests.QUESTS[folder][stage]
    for kind in memories.TEST_KINDS:
        a = aff.Affinity.load(memories.arrange({"rules": 2}, folder, stage, kind))
        assert quests.state(a, folder) == kind and a.value == stage - 1
    (goal, target), = quest.goals
    assert a.progress == {goal: target}
    progress = aff.Affinity.load(memories.arrange({"rules": 2}, folder, stage, "progress"))
    assert progress.quest_count(quest.goals) == (1, target)
    assert a.claim(quest.goals) and a.stage == stage


def _controller(monkeypatch, folder, value, cleared, **extra):
    from mabinogi_addon.ui import character_controller as cc

    from tests.test_affinity_quests import _Window

    class Window(_Window):
        def say(self, line, *a, **k):
            if line is not None:   # 알림 녹음에 맞는 말풍선이 없으면 None(진짜 창도 그냥 넘어감)
                super().say(line, *a, **k)

    key = KEY[folder]
    config.save_voice_pack(roster.by_key(key).pack)
    config.save_character(affinity=(key, {"rules": 2, "value": value, "cleared": cleared, **extra}))
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    ctrl.window = fake = Window()
    ctrl._window_for = ctrl.character
    monkeypatch.setattr(ctrl, "sync_window", lambda: None)
    ctrl._refresh_quest()
    return ctrl, fake


def test_controller_counts_aria_pet_lena_voice_ian_day_dare_erinn(app, cfg, monkeypatch):
    from pathlib import Path
    ctrl, fake = _controller(monkeypatch, "아리아", 49, 1)
    try:
        ctrl._on_events([("pet_done",)])
        assert ctrl.affinity.progress == {}                             # 받기 전엔 안 셈
        ctrl._on_events([("quest_click",)])                             # ! 받기 — 첫 줄 + 진행 글
        assert ctrl.affinity.taken and fake.said[-1] == "저기, 잠깐 숨 좀 돌리고 있어?"
        assert fake.notes[-1] == "아리아와 여유롭게 시간 보내기 0/3"
        for _ in range(3):
            ctrl.affinity.last_action = -1e18
            ctrl._on_events([("pet_done",)])
        assert ctrl.affinity.progress == {"pet": 2}                     # 하루 2칸까지
    finally:
        ctrl.window = None
        ctrl.shutdown()
    ctrl, fake = _controller(monkeypatch, "레나", 49, 1, taken=True)
    try:
        pack = roster.by_key(KEY["레나"]).pack
        ctrl._on_sound("haste", Path("voices") / pack / "haste.mp3")
        ctrl._on_sound("haste", Path("voices") / "기본" / "haste.mp3")   # 다른 목소리면 안 셈
        assert ctrl.affinity.progress == {"voice_alert": 1}
    finally:
        ctrl.window = None
        ctrl.shutdown()
    ctrl, fake = _controller(monkeypatch, "이안", 149, 3, taken=True)
    try:
        ctrl.check_erinn()
        ctrl.check_erinn()
        assert ctrl.affinity.progress == {"app_day": 1} and fake.marks[-1] == "progress"
    finally:
        ctrl.window = None
        ctrl.shutdown()


def test_controller_siel_corner_30_minutes_is_one_count(app, cfg, monkeypatch):
    ctrl, fake = _controller(monkeypatch, "시엘", 49, 1, taken=True)
    try:
        assert fake.marks[-1] == "progress"
        for _ in range(29):
            ctrl._on_events([("corner_minute",)])
        assert ctrl.affinity.progress.get("corner_30m", 0) == 0
        saved = aff.Affinity.load(config.load_affinity(KEY["시엘"]))      # 모은 분은 10분마다 저장(껐다 켜도 이어짐)
        assert saved.progress.get("corner_minutes") == 20
        ctrl._on_events([("corner_minute",)])
        assert ctrl.affinity.progress["corner_30m"] == 1 and ctrl.affinity.progress["corner_minutes"] == 0
        assert ctrl.affinity.quest_count(quests.QUESTS["시엘"][50].goals) == (1, 5)
    finally:
        ctrl.window = None
        ctrl.shutdown()
