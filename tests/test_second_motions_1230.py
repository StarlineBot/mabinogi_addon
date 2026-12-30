"""베르타·비요른 둘째 말하기·둘째 앉기(기획 12-30 — docs/characters/둘째동작.md): 베르타 ♥25 말하기·♥75 의자 뜨개질,
비요른 ♥50 말하기·♥100 책상다리. 퀘스트 없이 닿으면 열리고, 구간 전에는 안 나오며, 예전 저장의 퀘스트·깬 구간은 그대로."""
from __future__ import annotations

import json
import random

import numpy as np
import pytest

from mabinogi_addon import paths
from mabinogi_addon.character import affinity as aff
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import memories, motion_catalog, motions, quests, roster
from mabinogi_addon.character import lines as ln
from mabinogi_addon.image_io import imread

FLOOR, RIGHT = 900.0, 1600.0
WHO = {"베르타": (25, 75), "비요른": (50, 100)}
PREFIX = {"베르타": ("chairsit", "chair"), "비요른": ("legs",)}
PROFILES = [("베르타", br.BERTA), ("베르타", br.BERTA_HATCHED), ("비요른", br.BJORN), ("비요른", br.BJORN.warmed(True))]
KEYS = {name: next(c for c in roster.ROSTER if roster.folder(c) == name).key for name in WHO}


def _app(name):
    return paths.resource_dir() / "characters" / name


def _brain(profile, stage, seed=0, x=800.0):
    b = br.Brain(br.Floor(0, RIGHT, FLOOR), profile=profile, rng=random.Random(seed))
    b.pos, b.stage = (x, FLOOR), stage
    b._go("stand", 0.0)
    b.tick(0.5, False)
    b._go("stand", 0.5)
    b._target, b._next_walk, b._next_extra = None, 1e9, 1e9
    return b


def _play(b, start, seconds, game=False, dt=0.05):
    out, t = [], start
    while t < start + seconds:
        b.tick(t, game)
        out.append((t, b.state, b.frame(t)))
        t += dt
    return out


# ---- 말하기 ---------------------------------------------------------------------------------
@pytest.mark.parametrize("name, profile", PROFILES)
def test_second_talk_only_after_its_stage(name, profile):
    need = WHO[name][0]
    for stage, want in ((0, {False}), (need - 1, {False}), (need, {True, False}), (300, {True, False})):
        got = set()
        for seed in range(30):
            b = _brain(profile, stage, seed)
            assert b.talk(1.0, 20)
            frames = {f for _t, st, f in _play(b, 1.0, 3.0) if st in br.TALKING}
            assert frames and len({f.startswith("talk_b_") for f in frames}) == 1   # 한 번 말하는 동안 벌이 안 섞임
            got.add(next(iter(frames)).startswith("talk_b_"))
        assert got == want, stage


@pytest.mark.parametrize("name, profile", PROFILES)
def test_just_opened_talk_is_used_for_the_next_line_once(name, profile):
    later = set()
    for seed in range(20):
        b = _brain(profile, WHO[name][0], seed)
        b.debut("talk2", 1.0)
        assert b._next_extra == 1e9   # 대기 동작 차례를 당기지 않음
        b.talk(1.0, 20)
        assert b._talk_set is profile.talk_sets[1] and b._debut is None
        b._go("stand", 9.0)
        b.talk(10.0, 20)
        later.add(b._talk_set is profile.talk_sets[1])
    assert later == {True, False}


# ---- 앉기 ---------------------------------------------------------------------------------
@pytest.mark.parametrize("name, profile", PROFILES)
def test_second_seat_only_after_its_stage_and_same_pose_to_the_end(name, profile):
    need = WHO[name][1]
    for stage, want in ((0, {False}), (need - 1, {False}), (need, {True, False})):
        got = set()
        for seed in range(16):
            b = _brain(profile, stage, seed)
            log = _play(b, 1.0, 14.0, game=True) + _play(b, 15.0, 9.0)
            seat = [(st, f.rsplit("_", 1)[0]) for _t, st, f in log if st in br.SIT_ALT]
            assert {"crouch", "sit_loop", "rise"} <= {st for st, _p in seat}
            second = {p in PREFIX[name] for _st, p in seat}
            assert len(second) == 1   # 앉기 → 앉아 있기 → 일어나기가 같은 자세
            got |= second
        assert got == want, stage


@pytest.mark.parametrize("name, profile", PROFILES)
def test_click_while_seated_holds_the_frame_and_goes_on(name, profile):
    b = _brain(profile, 300, 1)
    b.debut("crouch2", 0.6)
    _play(b, 1.0, 16.0, game=True)
    assert b.state == "sit_loop" and b._sit_alt and b._debut is None   # 막 열렸으면 꼭 둘째 자세
    b.press(17.0, b.pos[0], FLOOR - 60)
    before = b.frame(17.05)
    events = b.release(17.05)
    assert b.state == "sit_notice" and ("say", "click_sit") in events
    assert {f for _t, st, f in _play(b, 17.05, 1.0, game=True) if st == "sit_notice"} == {before}
    assert _play(b, 18.1, 1.0, game=True)[-1][1] == "sit_loop"


@pytest.mark.parametrize("name, profile", PROFILES)
@pytest.mark.parametrize("x", [300.0, 1300.0])
def test_memory_shows_the_seat_at_the_usual_edge_and_comes_back(name, profile, x):
    b = _brain(profile, 100, x=x)
    assert b.show_stage("crouch2", 1.0)
    spots, log = set(), []
    for i in range(700):
        t = 1.05 + i * 0.05
        b.tick(t, False)
        log.append(b.frame(t).rsplit("_", 1)[0])
        if b.state in br.SIT_ALT:
            spots.add(b.pos[0])
            assert b._sit_alt and not b.flipped()
    assert spots == {b.floor.clamp_x(0.0 if x < 800 else RIGHT)}   # 늘 앉던 화면 끝 자리(기대지 않음)
    assert PREFIX[name][-1] in log and b._goal == "roam" and not b._visit
    b = _brain(profile, 100)
    assert b.show_stage("talk2", 1.0) and b.frame(1.3).startswith("talk_b_")


def test_getting_up_from_the_chair_is_not_longer_than_from_the_floor():
    for state in ("rise", "rise2"):
        assert sum(br.BERTA.anims[state][1]) <= 4.0 + 1e-6
    names = br.BERTA.anims["rise2"][0]
    assert names == tuple(reversed(br.BERTA.anims["crouch2"][0]))   # 뜨개감 넣기 → 다리 풀기 → 의자에서 일어서기
    assert br.BJORN.anims["rise2"][0] == tuple(reversed(br.BJORN.anims["crouch2"][0]))


def _bottom(name, frame, columns=None):
    """장의 맨 아래 줄이 놓는 자리(바닥)보다 몇 저장 px 아래인지."""
    image = imread(_app(name) / f"{frame}.webp", -1)
    dx, dy = json.loads((_app(name) / "anchors.json").read_text(encoding="utf-8"))[frame]
    h, w = image.shape[:2]
    alpha = image[..., 3] > 128
    if columns is not None:   # 발 기준 가로 범위만(베르타 — 꼬리는 바닥 앞으로 나와 있음)
        alpha = alpha[:, round(w / 2 - dx + columns[0]):round(w / 2 - dx + columns[1])]
        rows = np.flatnonzero(alpha.any(1))
        gap = np.flatnonzero(np.diff(rows) > 1)   # 위에서부터 첫 틈까지 = 발
        rows = rows[:gap[0] + 1] if len(gap) else rows
        return int(rows[-1]) + 1 - h + dy
    return int(np.flatnonzero(alpha.sum(1) >= 3)[-1]) + 1 - h + dy


def test_bjorn_legs_stay_on_the_floor():
    stand = _bottom("비요른", "stand_0")
    assert all(abs(_bottom("비요른", f"legs_{i}") - stand) <= 2 for i in range(0, 96, 2))


def test_berta_knitting_foot_is_on_the_floor():
    """뜨개질하는 동안 바닥에 댄 발(가운데 — 꼬리와 떨어져 있음) 바닥 = 서 있을 때 샌들 바닥."""
    stand = _bottom("베르타", "stand_0")
    for i in range(54, 90, 2):
        assert abs(_bottom("베르타", f"chair_{i}", (-55, -28)) - stand) <= 4, i


@pytest.mark.parametrize("name, profile", [PROFILES[0], PROFILES[2]])
def test_new_frames_fit_inside_the_pet_window(app, name, profile):
    from mabinogi_addon.ui import pet_window as pw
    b = _brain(profile, 100)
    w = pw.PetWindow(b, pw.load_frames(name, profile, stage=100), "#6B7A2E")
    try:
        for frame in (*profile.anims["crouch2"][0], *profile.anims["sit_loop2"][0], *profile.anims["talk2"][0]):
            shown = imread(_app(name) / f"{frame}.webp", -1)[..., 3] > 8   # 보이는 부분만(둘레 투명 여백은 창 밖이어도 됨)
            r = w._rect(frame)
            k = r.height() / shown.shape[0]
            rows, cols = np.flatnonzero(shown.any(1)), np.flatnonzero(shown.any(0))
            assert r.left() + cols[0] * k >= -0.5 and r.left() + (cols[-1] + 1) * k <= w.width() + 0.5, frame
            assert r.top() + rows[0] * k >= -0.5 and r.top() + (rows[-1] + 1) * k <= w.height() + 0.5, frame
    finally:
        w.close()


# ---- 호감도 구간·예전 저장 ------------------------------------------------------------------------
@pytest.mark.parametrize("name", list(WHO))
def test_opens_by_value_without_quest_and_shows_first(name):
    talk, seat = WHO[name]
    assert aff.free_for(KEYS[name]) == (talk, seat)
    assert {r.stage: r.state for r in motions.reveals(name)} == {talk: "talk2", seat: "crouch2"}
    profile = dict(PROFILES[:1] + PROFILES[2:3])[name]
    assert (profile.talk2_stage, profile.alt_sit_stage) == (talk, seat)
    a = aff.Affinity.load({"rules": 2, "value": talk - 1}, key=KEYS[name])
    assert a.stage == 0 and a._add(1) == 1 and a.stage == talk and not a.taken


# 12-30 전 저장: cleared = 예전 표 번호, clearedStage = 그 구간 값
OLD = [("베르타", 0, 0, 0, None), ("베르타", 30, 0, 25, None), ("베르타", 49, 0, 25, "offer"), ("베르타", 60, 50, 50, None),
       ("베르타", 99, 50, 75, None), ("베르타", 150, 100, 100, None), ("베르타", 300, 300, 300, None),
       ("비요른", 0, 0, 0, None), ("비요른", 99, 0, 50, None), ("비요른", 149, 0, 100, None), ("비요른", 199, 150, 150, "offer"),
       ("비요른", 250, 200, 200, None), ("비요른", 300, 300, 300, None)]


@pytest.mark.parametrize("name, value, done, stage, mark", OLD)
@pytest.mark.parametrize("both", [True, False])   # clearedStage가 없는 더 옛 저장도
def test_old_saves_keep_value_and_cleared_quests(name, value, done, stage, mark, both):
    old = aff.LEGACY_BY_KEY[KEYS[name]]
    raw = {"rules": 2, "value": value, "cleared": old.index(done), **({"clearedStage": done} if both else {})}
    a = aff.Affinity.load(raw, key=KEYS[name])
    assert (a.value, a.stage, quests.state(a, name)) == (value, stage, mark)
    quest_stages = [s for s in a.stages[1:] if s not in a.free]
    assert [s for s in quest_stages if s <= a.stages[a.cleared]] == [s for s in quest_stages if s <= done]   # 깬 퀘스트 그대로
    out = a.to_dict()
    assert out["cleared"] == old.index(done)   # 옛 앱이 다시 읽어도 같은 구간
    again = aff.Affinity.load(out, key=KEYS[name])
    assert (again.value, again.cleared) == (a.value, a.cleared)


@pytest.mark.parametrize("name, value, done, stop, progress", [
    ("베르타", 49, 0, 50, {}), ("베르타", 99, 50, 100, {"app_day": 2}), ("베르타", 60, 50, 100, {"app_day": 1}),   # 받은 뒤 오래 안 켜 줄어든 값
    ("베르타", 199, 100, 200, {"egg_pet": 3}), ("비요른", 149, 0, 150, {"voice_alert": 4}), ("비요른", 80, 0, 150, {"voice_alert": 1}),
    ("비요른", 199, 150, 200, {"pet": 2, "click": 1})])
def test_quest_in_progress_survives_the_new_stages(name, value, done, stop, progress):
    old = aff.LEGACY_BY_KEY[KEYS[name]]
    raw = {"rules": 2, "value": value, "cleared": old.index(done), "clearedStage": done, "taken": True,
           "questProgress": progress, "questDay": "pet@2026-12-29", "first": {"days": 1, "day": "2026-12-29", "today": ["pet"]}}
    a = aff.Affinity.load(raw, key=KEYS[name])
    assert a.taken and a.next_stage() == stop and a.progress == progress and a.progress_day == "pet@2026-12-29"
    assert a.first_days() == 1 and a.first_today("2026-12-29") == ("pet",)
    before = a.value
    a._roll("2026-12-30")
    a._add(10)
    assert a.taken and a.progress == progress and before <= a.value < stop


def test_stops_and_quests_are_where_they_were():
    berta = aff.Affinity.load({"rules": 2, "value": 40}, key=KEYS["베르타"])
    assert berta.ceiling() == 49 and berta.first_quest() == 50
    berta = aff.Affinity.load({"rules": 2, "value": 60, "clearedStage": 50}, key=KEYS["베르타"])
    assert berta.ceiling() == 99
    bjorn = aff.Affinity.load({"rules": 2, "value": 10}, key=KEYS["비요른"])
    assert bjorn.ceiling() == 149 and not aff.warm(KEYS["비요른"], 150) and aff.warm(KEYS["비요른"], 200)
    assert sorted(quests.QUESTS["베르타"]) == [50, 100, 200, 300] and sorted(quests.QUESTS["비요른"]) == [150, 200, 300]
    first = aff.Affinity.load({"rules": 2, "value": 30}, key=KEYS["베르타"])
    assert "쓰다듬기" in quests.card_text(quests_ready(first), "베르타", "베르타")   # 25가 먼저 열려도 첫 퀘스트 진행이 보임


def quests_ready(a):
    assert a.next_stage() == 50
    return a


@pytest.mark.parametrize("name", list(WHO))
def test_creator_test_cells_for_the_new_stages(name):
    key = KEYS[name]
    for stage in WHO[name]:
        a = aff.Affinity.load(memories.arrange({"rules": 2, "value": 300, "clearedStage": 300}, name, stage, "free", key), key=key)
        assert a.value == stage - 1 and a.stage < stage and a._add(1) == 1 and a.stage == stage
        assert a.first_days() == (0 if stage < a.first_quest() else a.rules.quest_days)
    if name == "베르타":
        for kind, days in (("offer", 0), ("progress", 1), ("done", 2)):
            a = aff.Affinity.load(memories.arrange({"rules": 2}, name, 50, kind, key), key=key)
            assert (a.value, a.first_days(), quests.state(a, name)) == (49, days, kind)


# ---- 대사·추억·모션 보기·컨트롤러 -------------------------------------------------------------------
@pytest.mark.parametrize("name", list(WHO))
def test_stage_lines_match_the_dialogue_doc(name):
    root = paths.resource_dir().parents[2] / "docs/characters"
    doc = (root / f"{name}_대사.md").read_text(encoding="utf-8")
    data = ln.read(_app(name) / "lines.json")
    plan = (root / "둘째동작.md").read_text(encoding="utf-8")
    for stage in WHO[name]:
        (line,) = [x for x in data.lines["stage_up"] if x.stage == stage]
        assert not line.voice and line.text in doc and line.text in plan
    if (root / "assets" / name / "lines.json").is_file():
        assert json.loads((root / "assets" / name / "lines.json").read_text(encoding="utf-8")) == json.loads(
            (_app(name) / "lines.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("name", list(WHO))
def test_memory_cells_and_motion_list(app, name):
    from mabinogi_addon.ui import card_menu
    talk, seat = WHO[name]
    items = [m for m in memories.memories(name, aff.Affinity.load({"rules": 2, "value": talk}, key=KEYS[name])) if m.kind == "motion"]
    assert [(m.stage, m.unlocked, m.order) for m in items] == [(talk, True, 1), (seat, False, 2)]
    assert all(not card_menu.memory_image(name, m).isNull() for m in items)
    files = {p.stem for p in _app(name).glob("*.webp")}
    rows = motion_catalog.entries(name, dict(PROFILES[:1] + PROFILES[2:3])[name], (), files.__contains__)
    mine = [(g, k) for g, k, _t in rows if k in ("talk2", "crouch2", "rise2")]
    assert sorted(mine) == [("구석", "rise2"), ("호감도 모션", "crouch2"), ("호감도 모션", "talk2")]


@pytest.mark.parametrize("name, stage, state", [("베르타", 25, "talk2"), ("베르타", 75, "crouch2"), ("비요른", 50, "talk2"), ("비요른", 100, "crouch2")])
def test_reaching_the_stage_says_its_line_and_shows_the_new_pose(app, tmp_path, monkeypatch, name, stage, state):
    from mabinogi_addon import config
    from mabinogi_addon.ui import character_controller as cc
    path = tmp_path / "config.json"
    real_read, real_write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", path)
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: real_write(data, path))
    monkeypatch.setattr(config, "load_affinity_rules", lambda *a, **k: {"action_chance": 0})
    config.save_voice_pack(next(c for c in roster.ROSTER if c.key == KEYS[name]).pack)
    done = max(s for s in (0, 50) if s < stage and (name == "베르타" or s == 0))
    config.save_character(pet=True, affinity=(KEYS[name], {"rules": 2, "value": stage - 1, "clearedStage": done}))
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    ctrl.start()
    try:
        b, said = ctrl.window.brain, []
        monkeypatch.setattr(ctrl.window, "say", lambda line, **k: (said.append(line.text), b.talk(ctrl._clock(), len(line.text))))
        b._goal, b._visit = "roam", False
        b._go("stand", ctrl._clock())
        ctrl.affinity._add(1)
        ctrl._save_affinity()
        want = [x.text for x in ln.read(_app(name) / "lines.json").lines["stage_up"] if x.stage == stage]
        assert b.stage == stage and said == want
        if state == "talk2":   # 구간 오름 말부터 새 자세로
            assert b._debut is None and b._talk_set is b.profile.talk_sets[1]
        else:
            assert b._debut == "crouch2"
    finally:
        ctrl.set_enabled(False)
