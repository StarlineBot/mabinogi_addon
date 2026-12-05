"""베르타 영상판·따라다니는 알·끌기/놓기·호감도 최대 300(기획 12-05 — scripts/build_berta_video, character/egg.py)."""
from __future__ import annotations

import json
import os
import random

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mabinogi_addon import paths
from mabinogi_addon.character import affinity as af
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import egg as eg
from mabinogi_addon.character import roster

DIR = paths.resource_dir() / "characters" / "베르타"
P = br.BERTA


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _meta() -> dict:
    return json.loads((DIR / "frames.json").read_text(encoding="utf-8"))


def _brain(seed: int = 1) -> br.Brain:
    b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(seed), profile=P)
    b.pos = (1500.0, 900.0)
    b.egg.x = b.pos[0] + b.egg.spot
    return b


def _run(b: br.Brain, t0: float, t1: float, front: bool = False, step: float = 0.05) -> float:
    t = t0
    while t < t1:
        t += step
        b.tick(t, front)
    return t


# ---- 그림·표 ----------------------------------------------------------------------------------
def test_every_frame_in_profile_exists_and_names_are_source_indices():
    names = {n for frames, _t, _l in P.anims.values() for n in frames}
    missing = [n for n in names if not (DIR / f"{n}.webp").is_file()]
    assert not missing
    # 12fps: 짝수 장(R13·R17은 홀수), 장 이름 = 원본 장 번호
    assert P.anims["stand"][0][:3] == ("stand_0", "stand_2", "stand_4")
    assert P.anims["fly"][0][0] == "fly_1" and P.anims["fly"][0][-1] == "fly_69"
    assert P.anims["poof"][0][0] == "poof_3" and P.anims["poof"][0][-1] == "poof_95"
    assert all(abs(d - 1 / 12) < 1e-9 for d in P.anims["walk"][1]) and len(P.anims["walk"][0]) == 48
    assert _meta()["frameStep"] == 2


def test_ping_pong_ranges():
    def idx(state):
        return [int(n.rsplit("_", 1)[1]) for n in P.anims[state][0]]
    assert idx("stand") == [*range(0, 95, 2), *range(92, 0, -2)]                  # R1 끝 → 처음 2px — 왕복
    assert idx("drag") == [*range(46, 95, 2), *range(92, 46, -2)]                 # R12 45~95 사이 왕복
    assert idx("drag_in") == list(range(0, 46, 2))
    assert idx("fly_loop") == [*range(71, 96, 2), *range(93, 71, -2)]              # R13 70~95 왕복
    assert idx("pet_loop") == [*range(30, 71, 2), *range(68, 30, -2)]
    assert P.anims["stand"][2] and P.anims["drag"][2] and P.anims["fly_loop"][2] and not P.anims["fly"][2]
    assert P.next_map["fly"] == "fly_loop" and P.next_map["poof"] == "stand"


def test_dragon_scale_is_one_constant_and_window_holds_it():
    from scripts import build_berta_video as bv
    meta = _meta()
    assert bv.DRAGON_SCALE >= 1.5
    assert meta["drawScale"] == {"fly": bv.DRAGON_SCALE, "poof": bv.DRAGON_SCALE}
    assert meta["standH"] == br.BERTA_STAND_H


def test_sit_lowering_ramp_and_rise_without_offset():
    anchors = json.loads((DIR / "anchors.json").read_text(encoding="utf-8"))
    base = anchors["crouch_0"][1]
    drop = {i: anchors[f"crouch_{i}"][1] - base for i in range(0, 96, 2)}
    assert drop[0] == drop[10] == drop[12] == 0
    assert 0 < drop[30] < drop[46]
    assert all(abs(drop[i] - 75 * 0.8) <= 1 for i in range(48, 96, 2))   # 75 영상 px → 저장 px, 그 뒤로 내린 채
    rise = {tuple(anchors[f"rise_{i}"]) for i in range(0, 96, 2)}
    stand = tuple(anchors["stand_0"])
    assert len(rise) == 1 and next(iter(rise))[1] == stand[1]   # R15는 오프셋 없음(서 있기와 같은 발 기준)


def test_r13_95_lands_on_r17_3_in_the_same_place():
    """R13 95 → R17 3: 같은 자리에 같은 1.5배로 — 두 장의 알파 겹침이 날갯짓 이웃 장 수준."""
    import cv2
    import numpy as np

    from mabinogi_addon.image_io import imread
    anchors = json.loads((DIR / "anchors.json").read_text(encoding="utf-8"))

    def placed(name):
        image = imread(DIR / f"{name}.webp", cv2.IMREAD_UNCHANGED)
        h, w = image.shape[:2]
        dx, dy = anchors.get(name, (0, 0))
        canvas = np.zeros((1600, 1400), np.uint8)
        x0, y0 = round(700 - w / 2 + dx), round(1500 - h + dy)
        canvas[y0:y0 + h, x0:x0 + w] = image[..., 3] > 128
        return canvas

    a, b = placed("fly_95"), placed("poof_3")
    iou = (a & b).sum() / (a | b).sum()
    assert iou > 0.8, iou
    assert P.anims["fly_loop"][0][len(P.anims["fly_loop"][0]) // 2] == "fly_95"


def test_qa_frame_check_passes():
    from scripts import qa_frame_check
    assert qa_frame_check.check("베르타") == []


# ---- 숨김 등록·프로필 ---------------------------------------------------------------------------
def test_berta_hidden_unless_dev_env(monkeypatch):
    import importlib
    monkeypatch.delenv(roster.DEV_CHARACTERS_ENV, raising=False)
    r = importlib.reload(roster)
    assert all(c.key != "베르타" for c in r.ROSTER) and r.by_pack("베르타") is None
    monkeypatch.setenv(roster.DEV_CHARACTERS_ENV, "1")
    r = importlib.reload(roster)
    assert r.ROSTER[-1].key == "베르타" and r.folder(r.ROSTER[-1]) == "베르타"
    monkeypatch.delenv(roster.DEV_CHARACTERS_ENV)
    importlib.reload(roster)
    assert br.profile_for("베르타") is P


# ---- 알 ---------------------------------------------------------------------------------------
def test_egg_hops_while_walking_and_stops_when_standing():
    b = _brain()
    b._next_extra = 1e9
    b._walk_to((1900.0, 900.0), 0.0)
    t, seen = 0.0, set()
    while b.state == "walk" and t < 30:
        t += 0.05
        b.tick(t, False)
        if b.state == "walk" and t > 1.0:
            seen.add(b.egg.frame(t))
            assert b.egg.x < b.pos[0]   # 오른쪽으로 가면 뒤(왼쪽)에서 따라옴
    assert seen and seen <= set(eg.HOP)
    b._next_walk = b._next_extra = 1e9
    b.egg._next_wander = b.egg._next_spin = 1e9
    t = _run(b, t, t + 4)
    assert b.state == "stand" and b.egg.state == "stop" and b.egg.frame(t) == eg.REST


def test_egg_hop_plays_faster_when_moving_faster():
    b = _brain()
    egg = b.egg
    egg.reach = 2000.0
    egg._target, egg._speed = egg.x + 400, eg.HOP_SPEED
    egg.tick(0.0, b)
    egg.tick(0.5, b)
    slow = egg._phase
    egg._phase, egg._speed, egg._target, egg._last = 0.0, eg.HOP_SPEED * 2.5, egg.x + 400, 0.0
    egg.tick(0.5, b)
    assert egg._phase == pytest.approx(slow * 2.5, rel=0.05)


def test_egg_wanders_within_radius_and_flips():
    for seed in range(5):
        b = _brain(seed)
        b._next_walk = b._next_extra = 1e9
        t, xs, faces = 0.0, [], set()
        while t < 120:
            t += 0.05
            b.tick(t, False)
            xs.append(b.egg.x - b.pos[0])
            if b.egg.state == "hop":
                faces.add(b.egg.facing_left)
        assert max(abs(x) for x in xs) <= max(eg.WANDER_RADIUS, b.egg.spot) + 1
        assert len({round(x) for x in xs}) > 3   # 혼자 돌아다님
    assert faces == {True, False}


def test_egg_spins_sometimes():
    b = _brain(2)
    b._next_walk = b._next_extra = 1e9
    b.egg._next_wander = 1e9
    b.egg._next_spin = 1.0
    _run(b, 0.0, 1.2)
    assert b.egg.state == "spin" and b.egg.frame(1.3).startswith("eggspin_")
    _run(b, 1.2, 1.2 + len(eg.SPIN) / 12 + 0.2)
    assert b.egg.state == "stop"


# ---- 끌기·놓기 ---------------------------------------------------------------------------------
def _grab(b: br.Brain, t: float, dy: float = -300.0, front: bool = False) -> float:
    b.press(t, 1500, 800)
    t += 0.05
    b.move(t, 1510, 795)
    assert b.state == "drag_egg"   # 알이 발치로 오는 동안 서 있기
    for i in range(40):
        t += 0.05
        b.move(t, 1510, 795 + dy * min(1.0, i / 20))
        b.tick(t, front)
    return t


def test_drag_calls_egg_to_feet_then_hides_it_and_grab_moves_above_egg():
    b = _brain()
    b.grab_target = (-20.0, -180.0)
    b.egg.x = b.pos[0] - 100   # 왼쪽 멀리 — 빠르게 뛰어옴
    b.press(0.0, 1500, 800)
    b.move(0.05, 1510, 795)
    assert b.state == "drag_egg" and b.egg.visible
    t, seen = 0.05, []
    while b.state == "drag_egg" and t < 2:
        t += 0.05
        b.tick(t, False)
        seen.append(b.egg.state)
    assert b.state == "drag" and "hop" in seen and t <= br.DRAG_EGG_WAIT + 0.1
    assert not b.egg.visible   # R12 그림 속 알
    for _ in range(40):
        t += 0.05
        b.move(t, 1510, 700)
        b.tick(t, False)
    assert b._grab == pytest.approx(b.grab_target, abs=0.5)   # 잡는 자리가 알 위로 모임
    assert b.pos == pytest.approx((1510 + 20.0, 700 + 180.0), abs=0.5)


def test_high_release_flaps_down_then_poofs_and_egg_comes_back():
    b = _brain()
    t = _grab(b, 0.0)
    assert b.state == "drag" and b.pos[1] < b.floor.y - 100
    assert b.will_fly()
    b.release(t)
    assert b.state == "fly" and not b.egg.visible
    fly_len = sum(P.anims["fly"][1])
    y0 = b.pos[1]
    t = _run(b, t, t + fly_len - 0.1)
    assert b.pos[1] == y0   # 변신(0~69)은 놓은 자리에서
    states, last_fly, seen_egg = [], None, None
    while t < 60 and b.state != "stand":
        t += 0.05
        frame = b.frame(t)
        before = b.state
        b.tick(t, False)
        states.append(b.state)
        if before == "fly_loop":
            last_fly = frame
        if b.state == "poof" and b.egg.visible and seen_egg is None:
            seen_egg = b.frame(t)
            assert b.egg.x == pytest.approx(b.pos[0] + b.egg.spot)   # 발치 오른쪽에 바로
    assert "fly_loop" in states and "poof" in states and b.state == "stand"
    assert last_fly == "fly_95"                     # R13 95 → R17 3
    assert int(seen_egg.rsplit("_", 1)[1]) >= eg.POOF_SHOW
    assert b.pos[1] == b.floor.y


def test_egg_hidden_during_fly_and_drag_only():
    b = _brain()
    t = _grab(b, 0.0)
    hidden = []
    b.release(t)
    while t < 40 and b.state != "stand":
        t += 0.05
        b.tick(t, False)
        hidden.append((b.state, b.egg.visible))
    assert all(not v for s, v in hidden if s in ("fly", "fly_loop"))
    assert any(v for s, v in hidden if s == "poof") and hidden[-1][1]


def test_release_on_floor_also_turns_dragon_and_early_release_just_stands():
    b = _brain()
    t = _grab(b, 0.0, dy=0.0)
    b.release(t)
    assert b.state == "fly"
    b = _brain()
    b.press(0.0, 1500, 800)
    b.move(0.05, 1530, 790)
    assert b.state == "drag_egg"
    b.release(0.1)
    assert b.state == "stand" and b.pos[1] == b.floor.y


def test_game_front_release_goes_to_corner_after_poof():
    b = _brain()
    _run(b, 0.0, 2.0, front=True)
    t = _grab(b, 2.0, front=True)
    b.release(t)
    assert b.state == "fly" and b._goal == "corner"
    while t < 80 and b.state not in ("crouch", "sit_loop"):
        t += 0.05
        b.tick(t, True)
    assert b.state in ("crouch", "sit_loop")


def test_window_size_holds_dragon_and_release_shift(app):
    from mabinogi_addon.ui import pet_window as pw
    b = _brain()
    w = pw.PetWindow(b, pw.load_frames("베르타", P), "#6B7A2E")
    try:
        assert w.width() > pw.WIN_W and w.height() > pw.WIN_H
        k = w._k()
        for name in (*P.anims["fly"][0], *P.anims["poof"][0], *P.anims["drag"][0]):
            r = w._rect(name)
            assert r.left() >= -0.5 and r.right() <= w.width() + 0.5 and r.top() >= -0.5, name
        meta = _meta()
        assert b.grab_target == pytest.approx((meta["grab"][0] * k, meta["grab"][1] * k))
        assert b.egg.spot == pytest.approx(meta["eggSpot"] * k)
        b.egg.x = b.pos[0] + b.egg.spot
        w.step()
        w.grab()
        egg = w.egg_rect()
        assert not egg.isEmpty() and egg.bottom() <= w.height() and egg.right() <= w.width()
        assert 55 < egg.height() < 90   # 무릎 높이(알 약 63 논리 px + 뜀 자리 여백)
    finally:
        w.close()


def test_other_windows_keep_default_size(app):
    from mabinogi_addon.ui import pet_window as pw
    for folder in ("다래", "시엘", "Starline"):
        profile = br.PROFILES[folder]
        b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(1), profile=profile)
        w = pw.PetWindow(b, pw.load_frames(folder, profile), "#888888")
        try:
            assert (w.width(), w.height()) == (pw.WIN_W, pw.WIN_H) and b.egg is None and b.grab_target is None
        finally:
            w.close()


# ---- 호감도 최대 -------------------------------------------------------------------------------
def test_berta_affinity_max_300_ratio_and_stages():
    a = af.Affinity.load({"rules": 2, "value": 280, "cleared": 4}, key="베르타")
    assert a.stages == (0, 50, 100, 150, 300) and a.max_value == 300 and a.value == 280
    assert a.ratio() == pytest.approx(280 / 300)
    a = af.Affinity.load({"rules": 2, "value": 400, "cleared": 9}, key="베르타")
    assert a.value == 300 and a.cleared == 4
    a = af.Affinity.load({"rules": 2, "value": 120, "cleared": 2}, key="베르타")
    assert a.stage == 100 and a.ceiling() == 149 and a.next_stage() == 150
    a.set_value(200)
    assert a.cleared == 3 and a.stage == 150
    assert roster.BERTA.max_affinity == af.max_for("베르타") == 300


@pytest.mark.parametrize("key", ["조용한 여성", "부드러운 여성", "차분한 남성", "화난 여성", "장난스러운 남성", "시엘"])
def test_other_characters_keep_150(key):
    a = af.Affinity.load({"rules": 2, "value": 999, "cleared": 9}, key=key)
    assert a.stages == af.STAGES == (0, 25, 50, 75, 150) and a.value == 150 and a.max_value == af.MAX_VALUE
    a = af.Affinity.load({"rules": 2, "value": 60, "cleared": 2}, key=key)
    assert a.stage == 50 and a.ceiling() == 74
    assert af.Affinity.load({"rules": 2, "value": 60, "cleared": 2}).to_dict() == a.to_dict()


def test_card_bar_shows_ratio_not_number(app):
    from mabinogi_addon.ui.character_tab import AffinityEditor
    editor = AffinityEditor("조용한 여성")
    assert editor.spin.maximum() == 150 and [b.text() for b in editor.buttons] == ["0", "25", "50", "75", "150"]
    editor.set_key("베르타")
    assert editor.spin.maximum() == 300 and [b.text() for b in editor.buttons] == ["0", "50", "100", "150", "300"]
    editor.buttons[3].click()
    assert editor.spin.value() == 150
