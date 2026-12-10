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
VIDEO150 = {"다래", "이안", "레나", "아리아"}   # 150 옷이 영상판 한 벌(다래 하얀 오프숄더·이안 길드 고위 정복·레나 빨간 원피스·아리아 가벼운 여름 드레스 12-10) — 150 퀘스트 열림


@pytest.fixture
def video150(monkeypatch):
    """150 옷이 영상판으로 들어왔다고 치고(frames.json standH) 150 퀘스트 흐름을 시험."""
    monkeypatch.setattr(quests, "_video_outfit", lambda base: True)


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
        label = quests.daily_label(kind, folder, quest.daily_limit(kind))
        assert quests.progress_text(a, folder, folder) == f"{label} 0/{target} ({target}번 남음)"   # 8-4절
    reader = QImageReader(str(paths.resource_dir() / quest.picture))
    assert (reader.size().width(), reader.size().height()) == (2432, 1368)  # 완료 그림(16:9)
    assert quest.memory
    assert outfits.find(folder, quest.outfit).level == stage
    # 150은 아직 영상판 옷이 없어 잠김(시엘은 카드만 — 12-09, 나머지는 예전 시트판 — QA 12-04). 50은 모두 영상판이라 열림.
    # 다래 150 하얀 오프숄더는 12-10 영상판(기획 D27)이라 열림
    assert quests.ready(folder, quest) == (stage == 50 or folder in VIDEO150)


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


@pytest.mark.parametrize("folder,stage", [f for f in NEW if f != ("시엘", 150)])
def test_arrange_offer_progress_done_then_claim_opens_stage(folder, stage, video150):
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


def test_controller_counts_aria_pet_lena_voice_ian_day_dare_erinn(app, cfg, monkeypatch, video150):
    from pathlib import Path
    ctrl, fake = _controller(monkeypatch, "아리아", 49, 1)
    try:
        ctrl._on_events([("pet_done",)])
        assert ctrl.affinity.progress == {}                             # 받기 전엔 안 셈
        ctrl._on_events([("quest_click",)])                             # ! 받기 — 첫 줄 + 진행 글
        assert ctrl.affinity.taken and fake.said[-1] == "저기, 잠깐 숨 좀 돌리고 있어?"
        assert fake.notes[-1] == "쓰다듬기(하루 2번까지) 0/3 (3번 남음)"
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


SHEET150 = ["아리아"]   # 150 옷이 예전 시트판이라고 치는 캐릭터(sheet150 — 실제 150 옷은 모두 영상판, 12-10)


@pytest.fixture
def sheet150(monkeypatch):
    """150 옷이 영상판이 아니라고 치고(frames.json 없음) 저장값·추억 처리를 시험."""
    monkeypatch.setattr(quests, "_video_outfit", lambda base: False)


@pytest.mark.parametrize("folder", SHEET150 + ["시엘"])
def test_150_quest_stays_closed_until_video_outfit(folder, sheet150):
    """150 옷이 영상판 한 벌이 아니면 150 퀘스트 없음 — 149에서 멈추고 ! 없음(QA 12-04)."""
    assert quests.of(folder, 150) is None
    a = aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3})
    assert a.at_ceiling() and a.ceiling() == 149
    assert quests.state(a, folder) is None and quests.progress_text(a, folder, folder) == ""
    assert quests.card_text(aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3}), folder, folder) == "다음 이야기는 준비 중이에요"


@pytest.mark.parametrize("folder", sorted(VIDEO150))
def test_150_quest_opens_for_real_video_outfit(folder):
    """실제 자산: 150 옷이 영상판이면(모의 없이) 149에서 150 퀘스트 받기."""
    assert quests.of(folder, 150) is quests.QUESTS[folder][150]
    a = aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3})
    assert quests.state(a, folder) == "offer" and quests.card_text(a, folder, folder) == "새 이야기가 있어요 — 화면의 캐릭터를 눌러 보세요"


@pytest.mark.parametrize("folder", sorted(VIDEO150))
def test_50_quest_still_opens(folder):
    assert quests.of(folder, 50) is not None
    a = aff.Affinity.load({"rules": 2, "value": 49, "cleared": 1})
    assert quests.state(a, folder) == "offer"


def test_150_quest_opens_with_video_outfit(tmp_path, monkeypatch):
    """옷 폴더에 영상판 frames.json(standH)과 card.png가 생기면 150 퀘스트가 열림."""
    base = tmp_path / "characters" / "이안" / "outfits" / "guild_uniform"
    base.mkdir(parents=True)
    (base / "card.png").write_bytes(b"x")
    monkeypatch.setattr(paths, "resource_dir", lambda: tmp_path)
    assert quests.of("이안", 150) is None                    # card만으론 안 열림
    (base / "frames.json").write_text('{"standH": 0}', encoding="utf-8")
    assert quests.of("이안", 150) is None                    # standH 잘못되면 안 열림
    (base / "frames.json").write_text('{"standH": 900}', encoding="utf-8")
    assert quests.of("이안", 150) is quests.QUESTS["이안"][150]
    a = aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3})
    assert quests.state(a, "이안") == "offer"


@pytest.mark.parametrize("folder", SHEET150)
def test_saved_150_taken_or_cleared_keeps_data(folder, sheet150):
    """이미 150 퀘스트를 받은 저장값: 표시만 없고(진행 글 없음) 저장은 그대로 — 영상판 옷이 들어오면 이어서.
    이미 깬(cleared 4) 저장값: 150 그대로, 150 옷 칸 열린 채."""
    taken = aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3, "taken": True})
    assert taken.taken and quests.state(taken, folder) is None and quests.progress_text(taken, folder, folder) == ""
    assert taken.to_dict()["taken"] is True and taken.value == 149
    done = aff.Affinity.load({"rules": 2, "value": 150, "cleared": 4})
    assert done.value == 150 and done.next_stage() is None and quests.state(done, folder) is None
    top = outfits.of(folder)[-1]
    assert top.level == 150 and outfits.unlocked(top, done.value) and not outfits.unlocked(top, 149)


@pytest.mark.parametrize("folder", SHEET150)
def test_memories_hide_150_picture(folder, sheet150):
    """추억: 150 그림 칸은 퀘스트가 없으니 안 보임(50 그림만)."""
    pics = [m for m in memories.memories(folder, aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3}))
            if m.kind == "picture"]
    assert [m.stage for m in pics] == [50]
    done = memories.memories(folder, aff.Affinity.load({"rules": 2, "value": 150, "cleared": 4}))
    assert [m.stage for m in done if m.kind == "picture" and m.unlocked] == [50, 150]   # 이미 깬 그림은 그대로
