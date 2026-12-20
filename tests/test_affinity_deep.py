"""호감도 ♥100·125 구간 + ♥125 '!' 이벤트 + 호감도 모션 9개(기획 12-14 — docs/status.md, docs/characters/*_대사.md
'♥100·125 구간 대사·♥125 이벤트'·'호감도 모션 말풍선')."""
from __future__ import annotations

import json
import os
import random

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from mabinogi_addon import config, paths
from mabinogi_addon.character import affinity as aff
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import lines as ln
from mabinogi_addon.character import memories, quests, roster
from mabinogi_addon.character import motions as mo

DEEP = (0, 25, 50, 75, 100, 125, 150)
KEY = {roster.folder(c): c.key for c in roster.playable()}
FIVE = ("다래", "레나", "이안", "아리아", "시엘")
EVENT = FIVE   # 다래·레나·이안(12-14) + 아리아·시엘(기획 12-15)
CHARS = paths.resource_dir() / "characters"
NEW = {"다래": ("motion_dream_cloud", "motion_key_door", "motion_sunshade"),
       "레나": ("motion_circle_check", "motion_first_magic", "motion_toast"),
       "이안": ("motion_stamp", "motion_clock", "motion_salute"),
       "아리아": ("motion_heal_ball", "motion_burnt_cookie", "motion_picnic_skip"),
       "시엘": ("motion_poem", "motion_violin", "motion_mug")}
OUTFITS = {"다래": ("", "frill_pajama", "white_offshoulder"), "레나": ("", "lab", "red_dress"), "이안": ("", "vest_tie", "guild_uniform"),
           "아리아": ("", "tshirt", "summer_dress"), "시엘": ("", "hood_coat", "knit_muffler")}
WITHOUT = {}   # 아리아 여름 드레스(12-19 원본)·이안 길드 고위 정복(12-18)·시엘 니트 머플러(12-19) 추가 — 빠진 옷 없음
LINE_AT = {"motion_dream_cloud": 10, "motion_key_door": 20, "motion_sunshade": 16, "motion_circle_check": 14,
           "motion_first_magic": 18, "motion_toast": 10, "motion_stamp": 8, "motion_clock": 12, "motion_salute": 10,
           "motion_heal_ball": 12, "motion_burnt_cookie": 16, "motion_picnic_skip": 12,
           "motion_poem": 10, "motion_violin": 12, "motion_mug": 14}


def _load(folder, raw):
    return aff.Affinity.load(raw, key=KEY[folder])


def _grow(a, until):
    """하루 상한을 넘겨 가며 오를 수 있는 만큼 올림."""
    for day in range(200):
        a.day = ""
        a._roll(f"d{day}")
        got = 0
        while a.value < until and a._add(1):
            got += 1
        if not got or a.value >= until:
            break


# ---- 구간 표 ----------------------------------------------------------------------------------
def test_tables_five_deep_and_starline_berta_bjorn_unchanged():
    for folder in FIVE:
        assert aff.stages_for(KEY[folder]) == DEEP and aff.free_for(KEY[folder]) == (75, 100)
        assert aff.event_for(KEY[folder]) == (125 if folder in EVENT else None)
    # Starline(기획 12-15): 같은 구간·125 이벤트, 50도 자유(25 첫 퀘스트만), 150은 퀘스트 없어 149 멈춤
    assert aff.stages_for(KEY["Starline"]) == DEEP and aff.free_for(KEY["Starline"]) == (50, 75, 100)
    assert aff.event_for(KEY["Starline"]) == 125
    assert aff.stages_for("베르타") == (0, 50, 100, 200, 300) and aff.stages_for("비요른") == (0, 150, 200, 300)
    assert aff.STAGES == (0, 25, 50, 75, 150) and aff.event_for("베르타") is None and aff.event_for("비요른") is None
    assert 125 in ln.STAGES   # 대사 구간 125(12-14)


@pytest.mark.parametrize("folder", FIVE)
def test_100_opens_on_reach_then_stops_at_124(folder):
    a = _load(folder, {"rules": 2, "value": 75, "cleared": 3})
    assert a.stage == 75 and a.ceiling() == 124
    _grow(a, 100)
    assert a.value == 100 and a.stage == 100 and a.stages[a.cleared] == 100   # 퀘스트·! 없이 바로
    _grow(a, 150)
    assert a.value == 124 and a.at_ceiling() and a.next_stage() == 125
    assert quests.state(a, folder) == ("event" if folder in EVENT else None)   # 아리아·시엘은 ! 없이 멈춤
    assert a.floor() == 100   # 바닥 = 연 구간(100)


@pytest.mark.parametrize("folder", EVENT)
def test_event_opens_125_and_marks_seen(folder):
    a = _load(folder, {"rules": 2, "value": 124, "cleared": 3})
    assert a.cleared == 4 and a.event_open() and not a.take()   # 받기·진행 ? 없음
    assert a.finish_event() and a.value == 125 and a.stage == 125 and a.event_seen and not a.event_pending()
    assert not a.finish_event() and a.floor() == 125
    saved = a.to_dict()
    assert saved["clearedStage"] == 125 and saved["cleared"] == 3 and saved["eventSeen"] is True   # 옛 앱엔 75까지 깬 것으로
    back = _load(folder, saved)
    assert back.cleared == 5 and back.event_seen and back.ceiling() == 149


def test_aria_ciel_event_on_since_1215():
    """기획 12-15: 아리아·시엘도 124에서 '!' → 이벤트(125 모션 = 탄 쿠키·바이올린)."""
    for folder, title in (("아리아", "탄 쿠키"), ("시엘", "바이올린")):
        a = _load(folder, {"rules": 2, "value": 124, "cleared": 3})
        assert a.event_pending() and quests.state(a, folder) == "event"
        motion = next(m for m in mo.of(folder) if m.stage == 125)
        assert mo.title(motion) == title and motion.lines
        assert a.finish_event() and a.value == 125 and a.stage == 125


@pytest.mark.parametrize("folder", FIVE)
def test_old_save_keeps_value_and_opens_125_with_one_unseen_mark(folder):
    a = _load(folder, {"rules": 2, "value": 140, "cleared": 3})   # 12-14 전: 75 깸, 150 퀘스트 앞
    assert a.value == 140 and a.stage == 125 and a.ceiling() == 149
    assert a.event_pending() == (folder in EVENT)
    state = quests.state(a, folder)
    assert state in ("offer", None) or state == "event"
    done = _load(folder, {"rules": 2, "value": 150, "cleared": 4})   # 150까지 깬 사용자
    assert done.stage == 150 and done.cleared == 6 and done.event_unseen() == (folder in EVENT)
    if folder in EVENT:
        assert quests.state(done, folder) == "event" and done.finish_event() and done.value == 150
        assert quests.state(done, folder) is None and _load(folder, done.to_dict()).event_seen   # '!' 한 번만
    low = _load(folder, {"rules": 2, "value": 110, "cleared": 3})
    assert low.stage == 100 and low.ceiling() == 124   # 125 아래는 100만 열림


def test_old_save_with_taken_150_quest_keeps_progress_and_quest_mark_first():
    a = _load("이안", {"rules": 2, "value": 149, "cleared": 3, "taken": True, "questProgress": {"app_day": 2}})
    assert a.stage == 125 and a.taken and a.progress == {"app_day": 2} and a.next_stage() == 150
    assert a.event_unseen() and quests.state(a, "이안") in ("progress", "done", "event")
    if quests.of("이안", 150) is not None:
        assert quests.state(a, "이안") in ("progress", "done")   # 퀘스트 ?가 먼저(이벤트 !는 막지 않음)
    decayed = _load("다래", {"rules": 2, "value": 112, "cleared": 3, "taken": True})   # 받은 뒤 줄어든 값
    assert decayed.stage == 100 and decayed.cleared == 5 and decayed.taken   # 받은 150 퀘스트는 그대로(125까지 연 것으로)


def test_other_tables_round_trip_and_set_value():
    for key in ("베르타", "비요른"):
        a = aff.Affinity.load({"rules": 2, "value": 160, "cleared": 2}, key=key)
        again = aff.Affinity.load(a.to_dict(), key=key)
        assert again.cleared == a.cleared and again.value == a.value and not again.event_pending()
    a = _load("다래", {"rules": 2, "value": 0})
    a.set_value(125)
    assert a.stage == 125 and a.event_unseen()   # 제작자 값 — 안 본 이벤트 ! 한 번


# ---- 모션 그림·정의 ----------------------------------------------------------------------------
@pytest.mark.parametrize("folder", list(NEW))
def test_deep_motions_have_40_frames_in_listed_outfits_only(folder):
    specs = {m.key: m for m in mo.of(folder)}
    assert [specs[k].stage for k in NEW[folder]] == [100, 125, 150]
    for key in NEW[folder]:
        m = specs[key]
        assert m.count == 40 and m.frame == 0.1 and m.loop is None and m.line_at == LINE_AT[key]
        assert len(m.lines) == 3 and all(0 < len(t) <= ln.MAX_CHARS for t in m.lines) and mo.title(m) != key
        for outfit in OUTFITS[folder]:
            base = CHARS / folder / ("outfits/" + outfit if outfit else "")
            anchors = json.loads((base / "anchors.json").read_text(encoding="utf-8"))
            assert all((base / f"{key}_{i}.webp").is_file() and f"{key}_{i}" in anchors for i in range(40)), (outfit, key)
    for outfit in OUTFITS[folder]:   # 입은 옷마다 ♥100·125·150 모션이 대기 후보에 들어감(레나 빨간 원피스 — 기획 12-17)
        base = CHARS / folder / ("outfits/" + outfit if outfit else "")
        frames = {p.stem for p in base.glob("*.webp")}
        assert set(NEW[folder]) <= set(mo.unlocked(folder, 150, frames)), outfit
    if folder in WITHOUT:
        base = CHARS / folder / "outfits" / WITHOUT[folder]
        frames = {p.stem for p in base.glob("*.webp")}
        assert not any(k in name for k in NEW[folder] for name in frames)
        assert not set(NEW[folder]) & set(mo.unlocked(folder, 150, frames))   # 그 옷엔 없음 → 대기 후보에서 빠짐


# ---- 동작 말풍선 -------------------------------------------------------------------------------
def _brain(folder):
    b = br.Brain(br.Floor(0, 2000, 900), rng=random.Random(3), profile=br.profile_for(folder))
    b.pos, b.state, b._goal = (1000.0, 900.0), "stand", "roam"
    b.set_motions({m.key: m for m in mo.of(folder)}, {})
    return b


def _play(b, key, quiet=False):
    assert b.play_motion(key, 10.0, quiet=quiet)
    says, t = [], 10.0
    while b.state == "motion" and t < 20:
        t += 0.02
        says += [e for e in b.tick(t, False) if e[0] == "say_text"]
    return says, b


@pytest.mark.parametrize("folder", list(NEW))
def test_motion_bubble_once_at_its_frame_random_line_and_quiet_for_event(folder):
    for key in NEW[folder]:
        m = {x.key: x for x in mo.of(folder)}[key]
        b = _brain(folder)
        assert b.play_motion(key, 10.0)
        t, said_at = 10.0, None
        while b.state == "motion" and t < 20:
            t += 0.02
            frame = b.frame(t)
            events = [e for e in b.tick(t, False) if e[0] == "say_text"]
            if events:
                assert said_at is None and events[0][1] in m.lines
                said_at = frame
                assert not b.talk_waits()   # 말풍선은 그림 위에 — 동작은 끝까지
        assert said_at == f"{key}_{m.line_at}"
        says, _b = _play(_brain(folder), key, quiet=True)
        assert says == []   # 이벤트 첫 재생은 말풍선 없이
        quiet = _brain(folder)
        quiet.play_motion(key, 10.0, quiet=True)
        quiet.tick(10.05, False)
        assert quiet.talk_waits()   # 이벤트 ③은 동작이 끝난 뒤
    lines = {t for k in NEW[folder] for t in {x.key: x for x in mo.of(folder)}[k].lines}
    picked = set()
    for seed in range(30):
        b = _brain(folder)
        b.rng = random.Random(seed)
        picked |= {e[1] for e in _play(b, NEW[folder][0])[0]}
    assert len(picked) >= 2 and picked <= lines   # 재생마다 무작위


def test_cut_talk_starts_event_motion_while_talking():
    b = _brain("다래")
    b._start_talk(10.0, 12.0, "normal", 10)
    assert b.state in br.TALKING and not b.play_motion("motion_key_door", 10.1)
    assert b.play_motion("motion_key_door", 10.1, quiet=True, cut_talk=True) and b.state == "motion"


# ---- 대사 -------------------------------------------------------------------------------------
@pytest.mark.parametrize("folder", FIVE)
def test_stage_lines_100_125_and_event_bubbles(folder):
    data = ln.read(CHARS / folder / "lines.json")
    situations = ("click_stand", "pet_end", "game_exit", "hello", "stage_up") + (() if folder == "시엘" else ("idle",))
    for situation in situations:
        for stage in (100, 125):
            assert any(line.stage == stage for line in data.lines[situation]), (situation, stage)
    picker = ln.Picker(data, random.Random(1))
    assert picker.stage_up(100) is not None and picker.stage_up(125) is not None
    event = picker.quest(ln.EVENT_SITUATION, 125)
    assert event is not None and 4 <= 1 + len(event.more) <= 5
    assert picker.pick("hello", 75).stage <= 75   # 75 구간엔 100·125 줄이 안 나옴


# ---- 퀘스트 대화(이벤트 흐름) ---------------------------------------------------------------------
class _Host:
    def __init__(self, folder, raw):
        self.folder = folder
        self.affinity = _load(folder, raw)
        self.picker = ln.Picker(ln.read(CHARS / folder / "lines.json"), random.Random(0))
        self.log = []

    def talk_affinity(self):
        return self.affinity

    def talk_picker(self):
        return self.picker

    def talk_folder(self):
        return self.folder

    def talk_name(self):
        return self.folder

    def talk_save(self):
        self.log.append("save")

    def talk_say(self, line, more, note):
        self.log.append(("say", line.text, more))

    def talk_wear(self, key):
        self.log.append(("wear", key))

    def talk_claimed(self, stage):
        self.log.append(("claimed", stage))

    def talk_motion(self, stage):
        self.log.append(("motion", stage))

    def talk_event_motion(self, stage):
        self.log.append(("event_motion", stage))

    def talk_refresh(self):
        pass


@pytest.mark.parametrize("folder", EVENT)
def test_event_talk_two_lines_motion_then_rest_then_opens(app, folder):
    from mabinogi_addon.ui.quest_talk import QuestTalk
    host = _Host(folder, {"rules": 2, "value": 124, "cleared": 3})
    talk = QuestTalk(host)
    assert talk.state() == "event" and talk.click()
    while talk.busy():
        talk.click()
    events = [e for e in host.log if e != "save"]
    says = [e for e in events if e[0] == "say"]
    assert 4 <= len(says) <= 5 and all(more for _s, _t, more in says[:-1]) and not says[-1][2]
    i = events.index(("event_motion", 125))
    assert [e[0] for e in events[:i]] == ["say", "say"] and events[-1] == ("claimed", 125)
    assert host.log[-1] == "save" and host.affinity.value == 125 and host.affinity.event_seen
    assert ("motion", 125) not in events and talk.state() is None   # 구간 오름 연출은 이벤트가 대신
    host.log.clear()
    assert talk.replay_event()   # 추억 칸 — 다시 보기(호감도 그대로, 저장 없음)
    while talk.busy():
        talk.click()
    assert ("event_motion", 125) in host.log and "save" not in host.log and host.affinity.value == 125


def test_memory_event_cell_for_125_motion():
    a = _load("다래", {"rules": 2, "value": 125, "cleared": 3, "eventSeen": True})
    items = memories.memories("다래", a)
    cell = next(m for m in items if m.kind == "motion" and m.stage == 125)
    assert cell.event and cell.unlocked and cell.title == "열쇠 문"
    assert not next(m for m in items if m.kind == "motion" and m.stage == 100).event
    assert not any(m.stage == 150 and m.kind == "motion" for m in items)   # 150 모션 칸은 나중(그대로)
    aria = memories.memories("아리아", _load("아리아", {"rules": 2, "value": 125, "cleared": 3, "eventSeen": True}))
    assert next(m for m in aria if m.kind == "motion" and m.stage == 125).event   # 12-15 아리아·시엘도 이벤트 칸
    star = memories.memories("Starline", _load("Starline", {"rules": 2, "value": 125, "cleared": 3, "eventSeen": True}))
    assert next(m for m in star if m.kind == "motion" and m.stage == 125).event   # 12-15 Starline 당근
    assert not any(m.event for m in memories.memories("비요른", aff.Affinity.load({"rules": 2, "value": 300}, key="비요른")))


def test_arrange_150_keeps_125_open_and_event_seen():
    raw = memories.arrange({"rules": 2}, "다래", 150, "offer", KEY["다래"])
    a = _load("다래", raw)
    assert a.value == 149 and a.stage == 125 and a.event_seen and quests.state(a, "다래") in ("offer", None)


# ---- 펫 컨트롤러 ------------------------------------------------------------------------------
@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", path)
    real_read, real_write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: real_write(data, path))
    return path


def play_out(ctrl, fake, limit: float = 30.0) -> None:
    """퀘스트 대화가 기다리는 모션이 끝날 때까지 brain 시간을 흘려 사건을 컨트롤러에 넘김(사용자 12-15 — 끝까지 보여 주기)."""
    t = ctrl._clock()
    end = t + limit
    while fake.brain.quest_motion is not None and t < end:
        t += 0.05
        ctrl._on_events(fake.brain.tick(t, False))
    assert fake.brain.quest_motion is None


def test_controller_event_click_plays_motion_and_opens_without_stage_up(app, cfg, monkeypatch):
    from tests.test_affinity_quests import _controller
    ctrl, fake = _controller(monkeypatch, value=124, cleared=3)
    try:
        fake.frames = {n for m in mo.of("다래") for n in m.names()}
        fake.brain.pos, fake.brain.state, fake.brain._goal = (500.0, 700.0), "stand", "roam"
        assert fake.marks[-1] == "event" and fake.brain.quest_click
        for _ in range(2):
            ctrl._on_events([("quest_click",)])
        ctrl._on_events([("quest_click",)])   # ② 뒤 → 모션(말풍선 없이) — ③은 모션이 끝난 뒤(사용자 12-15)
        assert fake.brain.state == "motion" and fake.brain.motion_key == "motion_key_door" and fake.brain._motion_quiet
        play_out(ctrl, fake)
        while ctrl.talk.busy():
            ctrl._on_events([("quest_click",)])
        assert ctrl.affinity.value == 125 and ctrl.affinity.event_seen
        saved = config.load_affinity(KEY["다래"])
        assert saved["clearedStage"] == 125 and saved["eventSeen"] is True
        up = ctrl.picker().stage_up(125)
        assert up is not None and up.text not in fake.said   # 구간 오름 말은 이벤트가 대신
        assert "motion_key_door" in fake.brain.motion_weights
        ctrl._on_events([("say_text", "쉿… 꿈으로 가는 문이야…")])
        assert fake.said[-1] == "쉿… 꿈으로 가는 문이야…"
    finally:
        ctrl.window = None
        ctrl.shutdown()


def test_controller_100_reach_says_stage_up_and_plays_motion(app, cfg, monkeypatch):
    from tests.test_affinity_quests import _controller
    ctrl, fake = _controller(monkeypatch, value=99, cleared=3)
    try:
        fake.frames = {n for m in mo.of("다래") for n in m.names()}
        ctrl._apply_motions(fake)
        fake.brain.pos, fake.brain.state, fake.brain._goal = (500.0, 700.0), "stand", "roam"
        ctrl.affinity.rng = random.Random(0)
        ctrl.affinity.rules = aff.Rules(action_chance=1.0)
        assert ctrl.affinity.action("click", 1.0, "2026-12-14") == 1 and ctrl.affinity.stage == 100
        ctrl._save_affinity()
        assert fake.said[-1] == ctrl.picker().stage_up(100).text
        assert fake.brain.motion_key == "motion_dream_cloud" or fake.brain._queued_motion == "motion_dream_cloud"
        assert fake.brain.motion_weights["motion_dream_cloud"] == 2.0   # 새로 연 모션 2배
    finally:
        ctrl.window = None
        ctrl.shutdown()
