"""기쁨 모션(기획 12-23): 일곱 명 joy 그림·프로필, 고르기(joy_state), 보스 처치 신호(tracker/boss_gone.BossKill)와 재생(Brain.celebrate)."""
from __future__ import annotations

import json
import os
import random
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import pytest

from mabinogi_addon import config, image_io
from mabinogi_addon.character import brain as br
from mabinogi_addon.tracker.boss_gone import BossKill
from mabinogi_addon.ui.companion_joy import CompanionJoy, joy_state
from test_navigation import window  # noqa: F401 — 공용 메인 창 fixture

CHARS = Path(br.__file__).resolve().parents[1] / "assets/characters"
COUNTS = {"Starline": 30, "다래": 40, "레나": 40, "이안": 40, "시엘": 40, "베르타": 48, "비요른": 36}
# 기쁨 그림이 있는 착장(기획 12-26) — 여기 든 옷은 반드시 joy. 베르타·비요른 옷은 그림이 들어오면 더한다.
JOY_OUTFITS = [("다래", "frill_pajama"), ("다래", "white_offshoulder"), ("레나", "lab"), ("레나", "red_dress"),
               ("이안", "vest_tie"), ("이안", "guild_uniform"), ("시엘", "hood_coat"), ("시엘", "knit_muffler")]
OUTFITS = [(p.parents[1].name, p.name) for p in sorted(CHARS.glob("*/outfits/*")) if p.is_dir()]


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ---- 그림·프로필 ------------------------------------------------------------------------------------
@pytest.mark.parametrize("char", COUNTS)
def test_joy_frames_once_then_stand_and_never_random(char):
    p = br.profile_for(char)
    names, _times, loop = p.anims["joy"]
    assert len(names) == COUNTS[char] and loop is False and p.next_map["joy"] == "stand"
    assert all((CHARS / char / f"{n}.webp").is_file() for n in names)
    for seed in range(80):
        b = br.Brain(br.Floor(0, 1600, 700), rng=random.Random(seed), profile=p)
        b._pick_idle(10.0)
        assert b.state != "joy"


@pytest.mark.parametrize("char,outfit", [*((c, "") for c in COUNTS), *JOY_OUTFITS])
def test_first_and_last_frames_meet_stand(char, outfit):
    """첫·끝 장 = 서기: 그리는 자리에서 발 1·가운데 3 저장 px 안, 키 ±3%."""
    from scripts.qa_frame_check import shape
    folder = CHARS / char / "outfits" / outfit if outfit else CHARS / char
    anchors = json.loads((folder / "anchors.json").read_text(encoding="utf-8"))

    def at(name):
        image = image_io.imread(folder / f"{name}.webp", cv2.IMREAD_UNCHANGED)
        return shape(image, tuple(anchors.get(name, (0, 0))))
    p = br.profile_for(char)
    ref = at(p.anims["stand"][0][0])
    for name in (p.anims["joy"][0][0], p.anims["joy"][0][-1]):
        got = at(name)
        assert abs(got.foot_y - ref.foot_y) <= 1 and abs(got.foot_x - ref.foot_x) <= 3, name
        assert abs(got.height / ref.height - 1) <= 0.03, name


# ---- 고르기 ----------------------------------------------------------------------------------------
def test_joy_state_picks_joy_then_happy_then_stand():
    assert {joy_state(br.profile_for(c)) for c in COUNTS} == {"joy"}
    aria = br.profile_for("아리아")
    assert joy_state(aria) == "talk_happy"
    assert joy_state(aria, {}) == "stand" and joy_state(br.profile_for("다래"), {"stand_0"}) == "stand"


@pytest.mark.parametrize("char,outfit", [c for c in OUTFITS if c[0] in COUNTS])
def test_outfit_without_joy_stands_and_never_borrows_base(app, char, outfit):
    """기쁨이 아직 없는 착장은 서 있기. 그 옷 그림이 나중에 들어오면 코드 변경 없이 joy(그때는 옷 폴더 그림)."""
    from mabinogi_addon.ui import pet_window as pw
    folder = CHARS / char / "outfits" / outfit
    if not any(f.stem != "card" for f in folder.glob("*.webp")):
        pytest.skip("카드만 있는 옷 — 몸은 기본 그림")
    p = br.profile_for(char, pw.dressed(char, outfit))
    own = (folder / "joy_0.webp").is_file()
    assert own or (char, outfit) not in JOY_OUTFITS
    assert joy_state(p, pw.load_frames(char, p, outfit)) == ("joy" if own else "stand")


@pytest.mark.parametrize("char,outfit", JOY_OUTFITS)
def test_outfit_plays_its_own_joy_on_clear_screen_and_boss_kill(app, monkeypatch, char, outfit):
    """완료 화면(CompanionJoy)과 보스 처치(Brain.celebrate) 모두 그 옷 그림 40장을 한 번 → 서 있기."""
    from mabinogi_addon.character import roster
    from mabinogi_addon.ui import companion_joy, pet_window as pw
    who = {roster.folder(c): c for c in (roster.DARE, roster._LENA, roster._IAN, roster.CIEL)}[char]
    monkeypatch.setattr(companion_joy, "companion", lambda: who)
    monkeypatch.setattr(config, "load_outfit", lambda *a, **k: outfit)
    joy = CompanionJoy()
    joy.load()
    assert joy.state == "joy" and len(joy._anim[0]) == 40
    own, base = (image_io.imread(d / "joy_20.webp", cv2.IMREAD_UNCHANGED)
                 for d in (CHARS / char / "outfits" / outfit, CHARS / char))
    shown = joy._frames.get("joy_20")
    assert (shown.width(), shown.height()) == (own.shape[1], own.shape[0])
    assert own.shape != base.shape or (own != base).any()
    joy._clock = lambda: joy._from + sum(joy._anim[1]) + .05
    assert joy.frame().startswith("stand_")
    b = br.Brain(br.Floor(0, 1600, 900), rng=random.Random(1), profile=br.profile_for(char, pw.dressed(char, outfit)))
    b.pos, b.state = (800.0, 900.0), "stand"
    b.tick(0.0, False)
    b.celebrate(joy.state, 0.0)
    played = _joy_frames(b, 0.0, 60.0)
    # 0.1초 표본과 장 길이(0.1초)가 같아 소수 오차로 끝 한 장은 안 잡힐 수 있음(기본 옷도 같음)
    assert played[0] == "joy_0" and played[-1] in ("joy_38", "joy_39") and len(played) == len(set(played)) >= 38
    assert b.state != "motion"


def test_clear_screen_plays_joy_once_then_stands(app, monkeypatch):
    monkeypatch.setattr(config, "load_voice_pack", lambda *a: "조용한 여성", raising=False)
    clock = [0.0]
    joy = CompanionJoy()
    joy._clock = lambda: clock[0]
    p = br.profile_for("다래")
    joy._anim, joy._stand, joy.state, joy._from = p.anims["joy"], p.anims["stand"], "joy", 0.0
    shown = []
    for t in (0.0, 2.0, 3.95, 4.05, 9.0):
        clock[0] = t
        shown.append(joy.frame().rsplit("_", 1)[0])
    assert shown == ["joy", "joy", "joy", "stand", "stand"]


# ---- 처치 신호 -------------------------------------------------------------------------------------
def _kills(steps):
    k = BossKill()
    return [now for present, hp, now in steps if k.step(present, hp, now)]


def test_dead_boss_gone_five_seconds_is_one_kill():
    gone = [(False, None, 1 + i * .5) for i in range(200)]
    assert _kills([(True, 2, 0.5), *gone]) == [6.0]
    assert _kills([(True, 2, 0.5), *gone, (True, 100, 200), (True, 1, 250), (False, None, 251), (False, None, 256)]) == [6.0, 256]


def test_not_a_kill():
    gone = [(False, None, 1 + i * .5) for i in range(200)]
    assert _kills([(True, 40, 0.5), *gone]) == [] and _kills([(True, None, 0.5), *gone]) == [] and _kills(gone) == []
    assert _kills([(True, 2, 0), (False, None, 1), (True, 2, 5), (True, 2, 6)]) == []       # 5초 안에 다시 보임
    assert _kills([(True, 2, 0), *[(None, None, float(i)) for i in range(1, 60)]]) == []      # 정지·다른 창 = 모름


# ---- 재생 ------------------------------------------------------------------------------------------
def _brain(char="다래"):
    b = br.Brain(br.Floor(0, 1600, 900), rng=random.Random(1), profile=br.profile_for(char))
    b.pos, b.state = (800.0, 900.0), "stand"
    b.tick(0.0, False)
    return b


def _joy_frames(b, t, until, front=False, boss=False):
    shown = []
    while t < until:
        t += .1
        b.boss = boss
        assert not [e for e in b.tick(t, front) if e[0] == "say" and e[1] == "joy"]
        name = b.frame(t)
        if name.startswith("joy_") and (not shown or shown[-1] != name):
            shown.append(name)
    return shown


def test_plays_whole_joy_once_when_standing():
    b = _brain()
    b.celebrate("joy", 0.0)
    shown = _joy_frames(b, 0.0, 60.0)
    assert shown[0] == "joy_0" and shown[-1] == "joy_39" and len(shown) == len(set(shown)) >= 38


def test_waits_in_corner_then_plays_after_coming_out():
    b = _brain("이안")
    t = 0.0
    while b.state != "sit_loop" and t < 60:
        t += .1
        b.boss = True
        b.tick(t, True)
    b.celebrate("joy", t)
    assert _joy_frames(b, t, t + 3, True, True) == []          # 구석에 앉아 있는 동안은 안 함
    assert _joy_frames(b, t + 3, t + 29, True, False)[0] == "joy_0"


def test_gives_up_after_thirty_seconds_and_on_cancel():
    b = _brain()
    b.celebrate("joy", 0.0)
    b._dragging = True
    assert _joy_frames(b, 0.0, 31.0) == []
    b._dragging = False
    assert _joy_frames(b, 31.0, 60.0) == []
    c = _brain()
    c.celebrate("joy", 0.0)
    c.celebrate(None, 0.0)
    assert _joy_frames(c, 0.0, 30.0) == []


def test_does_not_cut_talk_or_other_action():
    b = _brain()
    b.talk(0.0, 60)
    state = b.state
    b.celebrate("joy", 0.0)
    b.tick(0.1, False)
    assert b.state == state != "motion" and _joy_frames(b, 0.1, 29.0)[0] == "joy_0"
    c = _brain()
    c._go("candy", 0.0)
    assert not c.play_joy("joy", 0.0) and c.state == "candy"


# ---- 컨트롤러·메인 창 ------------------------------------------------------------------------------
@pytest.fixture
def ctrl(app, tmp_path, monkeypatch):
    from mabinogi_addon.ui import character_controller as cc
    path = tmp_path / "config.json"
    real_read, real_write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: real_write(data, path))
    config.save_voice_pack("조용한 여성")
    config.save_character(pet=True)
    clock = [1000.0]
    c = cc.CharacterController(clock=lambda: clock[0])
    c.set_enabled(True)
    c.sync_window()
    c.window._timer.stop()
    c.window.hush()
    c.window.brain.state, c.window.brain._goal = "stand", "roam"
    c.clock = clock
    yield c
    c.shutdown()


def _fight(c, *steps):
    for dt, present, hp in steps:
        c.clock[0] += dt
        c.set_boss_life_source(lambda p=present, h=hp: (p, h))
        c.check_boss_kill()


KILL = ((0, True, 2), (1, False, None), (5, False, None))


def test_controller_tells_brain_once_without_bubble_or_affinity(ctrl):
    before = ctrl.affinity.to_dict()
    _fight(ctrl, *KILL)
    assert ctrl.window.brain._joy[0] == "joy" and ctrl.window.bubble() is None and ctrl.affinity.to_dict() == before
    ctrl.window.brain._joy = None
    _fight(ctrl, (1, False, None), (60, False, None))
    assert ctrl.window.brain._joy is None


def test_controller_cancels_when_boss_returns(ctrl):
    _fight(ctrl, *KILL, (1, True, 100))
    assert ctrl.window.brain._joy is None


def test_controller_silent_when_outfit_has_no_joy_or_companion_off(ctrl):
    window = ctrl.window
    window.frames = {"stand_0": None}
    _fight(ctrl, *KILL)
    assert window.brain._joy is None
    ctrl.window = None
    _fight(ctrl, *KILL)   # 꺼 둔 동안의 전투
    ctrl.window = window
    window.frames = {n: None for n in window.brain.profile.anims["joy"][0]}
    _fight(ctrl, (1, False, None), (10, False, None))
    assert window.brain._joy is None


def test_main_window_feeds_boss_tab_and_pause_is_unknown(window, monkeypatch):  # noqa: F811
    window = window[0]
    tab = window.boss_tab
    monkeypatch.setattr(tab, "presence_known", lambda: True)
    monkeypatch.setattr(tab, "stable_hp", lambda: 2)
    monkeypatch.setattr(window._watcher, "is_game_active", lambda: True)
    source = window.character_tools._boss_life
    monkeypatch.setattr(tab, "is_boss_present", lambda: True)
    assert source() == (True, 2)
    monkeypatch.setattr(tab, "is_boss_present", lambda: False)
    assert source() == (False, None)
    monkeypatch.setattr(window._watcher, "is_game_active", lambda: False)
    assert source() == (None, None)
    monkeypatch.setattr(window._watcher, "is_game_active", lambda: True)
    window._paused = True
    assert source() == (None, None)
    window._paused = False
    monkeypatch.setattr(tab, "presence_known", lambda: False)
    assert source() == (None, None)
