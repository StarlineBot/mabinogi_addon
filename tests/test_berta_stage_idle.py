"""베르타 R20~R23 구간 뒤 대기 동작(기획 12-11 — 각 요청.md '3. 검증'): ♥50 알에게 속삭이기·♥100 자장가·♥200 뜨개질·♥300 새끼 용
손 흔들기. 구간(Brain.stage)이 닿아야 고르고, 속삭이기는 알이 발치 왼쪽(눈길 자리)으로, 손 흔들기는 새끼 용이 오른쪽 위로 올라감."""
from __future__ import annotations

import itertools
import json
import random
from pathlib import Path

import cv2
import numpy as np
import pytest

from mabinogi_addon.character import brain as br
from mabinogi_addon.character import egg as egg_mod
from mabinogi_addon.image_io import imread

APP = Path(__file__).resolve().parents[1] / "src/mabinogi_addon/assets/characters/베르타"
NEW = {"whisper": 50, "lullaby": 100, "knit": 200, "babywave": 300}


def _brain(stage: int, baby: bool = False) -> br.Brain:
    profile = br.BERTA_HATCHED if baby else br.BERTA
    brain = br.Brain(br.Floor(0, 2000, 800), profile=profile, rng=random.Random(1))
    brain.pos = (1000.0, 800.0)
    brain.stage = stage
    egg = brain.egg
    egg.alt = egg_mod.BABY_ALT * 280.0   # 서 있는 키 280 논리 px
    egg.reach = 200.0
    if baby:
        egg.kind, egg.holds = "baby", False
    egg.x = 1000.0 + egg.spot
    return brain


def _picked(brain: br.Brain, n: int = 400) -> set[str]:
    seen = set()
    for i in range(n):
        brain.state = "stand"
        brain._pick_idle(float(i))
        seen.add(brain.state)
    return seen


@pytest.mark.parametrize("stage", [0, 49, 50, 99, 100, 199, 200])
def test_egg_stage_idles_open_by_stage(stage):
    seen = _picked(_brain(stage))
    for state, need in NEW.items():
        if state == "babywave":
            assert state not in seen   # 알일 때(부화 전)는 새끼 용이 없음
        else:
            assert (state in seen) is (stage >= need), (state, stage, seen)


def test_after_hatch_wave_comes_and_whisper_does_not():
    seen = _picked(_brain(300, baby=True))
    assert {"lullaby", "knit", "babywave"} <= seen
    assert "whisper" not in seen   # 부화 뒤엔 알이 없음


def test_whisper_needs_room_left_of_feet():
    brain = _brain(50)
    brain.pos = (brain.floor.left + 60.0, brain.floor.y)
    assert not brain._idle_ok("whisper")


def test_whisper_brings_egg_to_left_feet_facing_her():
    brain = _brain(50)
    brain._go("whisper", 0.0)
    egg = brain.egg
    for k in range(1, 60):
        egg.tick(k / 20, brain)
    assert abs(egg.x - (1000.0 - egg.spot)) < 0.5 and egg.state == "stop" and not egg.facing_left


def test_wave_lifts_baby_up_right_then_back_down():
    brain = _brain(300, baby=True)
    egg = brain.egg
    h = egg.stand_h()
    low = egg.height(0.0) - egg_mod.BABY_BOB * np.sin(0.0)
    brain._go("babywave", 0.0)
    t = 0.0
    for _ in range(40):   # 2초
        t += 0.05
        egg.tick(t, brain)
    bob = egg_mod.BABY_BOB * np.sin(2 * np.pi * t / egg_mod.BABY_BOB_PERIOD)
    assert abs(egg.height(t) - bob - h * egg_mod.PERCH_ALT) < 1e-6
    assert abs(egg.x - (1000.0 + h * egg_mod.PERCH_DX)) < 0.5 and egg.facing_left
    assert egg.dash is None
    brain._go("stand", t)
    for _ in range(40):
        t += 0.05
        egg.tick(t, brain)
    bob = egg_mod.BABY_BOB * np.sin(2 * np.pi * t / egg_mod.BABY_BOB_PERIOD)
    assert abs(egg.height(t) - bob - low) < 1e-6


def test_no_dash_while_waving():
    brain = _brain(300, baby=True)
    egg = brain.egg
    egg.can_dash, egg._next_dash = True, 0.001
    brain._go("babywave", 0.0)
    assert not egg._dash_due(1.0, brain)
    assert not brain._idle_ok("babywave") or egg.dash is None


@pytest.mark.parametrize("prefix", list(NEW))
def test_new_clips_join_stand_and_keep_one_spot(prefix):
    """한 번 돌고 서 있기로 — 첫·끝 장이 stand_0과 이웃 장 차 수준, 장마다 자리 맞춤 없음(한 자리)."""
    anchors = json.loads((APP / "anchors.json").read_text(encoding="utf-8"))
    names = list(br.BERTA.anims[prefix][0])
    assert names == [f"{prefix}_{i}" for i in range(0, 96, 2)] and br.BERTA.next_map[prefix] == "stand"
    assert len({tuple(anchors[n]) for n in names}) == 1

    def placed(name):
        image = imread(APP / f"{name}.webp", cv2.IMREAD_UNCHANGED)
        ax, ay = (round(v) for v in anchors[name][:2])
        canvas = np.zeros((1200, 1400), np.int32)
        top, left = 1100 + ay - image.shape[0], 700 + ax - image.shape[1] // 2
        canvas[top:top + image.shape[0], left:left + image.shape[1]] = image[..., 3]
        return canvas

    stand = placed("stand_0")
    frames = [placed(n) for n in names]
    near = float(np.median([np.abs(a - b).mean() for a, b in itertools.pairwise(frames)]))
    for edge in (frames[0], frames[-1]):
        assert np.abs(edge - stand).mean() <= 3 * near, (prefix, np.abs(edge - stand).mean(), near)


def test_wave_hand_sits_under_baby_perch():
    """R23 손 흔들 때(36~60장) 손 끝 ≈ 서 있는 키 × 0.76~0.82, 오른쪽 0.1~0.27 — 새끼 용 자리(오른쪽 0.35·바닥 0.9) 바로 아래 왼쪽."""
    anchors = json.loads((APP / "anchors.json").read_text(encoding="utf-8"))

    def placed(name):
        image = imread(APP / f"{name}.webp", cv2.IMREAD_UNCHANGED)
        ax, ay = (round(v) for v in anchors[name][:2])
        canvas = np.zeros((1400, 1400), np.uint8)
        top, left = 1300 + ay - image.shape[0], 700 + ax - image.shape[1] // 2
        canvas[top:top + image.shape[0], left:left + image.shape[1]] = image[..., 3]
        return canvas > 128
    rows = np.where(placed("stand_0").any(1))[0]
    h = 1300 - rows[0]
    for i in (36, 48, 60):
        mask = placed(f"babywave_{i}")[:1300 - int(0.6 * h), 760:]
        ys, xs = np.where(mask)
        top = (1300 - ys.min()) / h
        assert 0.74 <= top <= 0.84 and (xs[ys.argmin()] + 60) / h < egg_mod.PERCH_DX
        assert top < egg_mod.PERCH_ALT


@pytest.mark.parametrize(("state", "frame"), [("whisper", 28), ("lullaby", 12)])
def test_whisper_and_lullaby_say_once_and_play_to_the_end(state, frame):
    """R20·R21 말풍선(기획 12-11, 녹음 없음): 속삭이기는 입 움직이기 시작(원본 28장), 자장가는 눈 감고 흥얼(원본 12장)에서 한 번 —
    말풍선이 떠도 동작은 끝까지(talk() False) → 서기, 같은 재생에서 다시 안 나옴."""
    from mabinogi_addon.character import lines as ln

    data = ln.read(APP / "lines.json")
    assert len(data.lines[state]) == 2 and all(0 < len(line.text) <= ln.MAX_CHARS for line in data.lines[state])
    index, situation = br.BERTA.idle_say[state]
    assert situation == state and br.BERTA.anims[state][0][index] == f"{state}_{frame}"
    assert br.BERTA_HATCHED.idle_say == br.BERTA.idle_say
    b = _brain(300)
    b._next_walk, b._next_rare, b._next_extra = 1e9, 1e9, 1e9
    b._go(state, 0.0)
    length = sum(br.BERTA.anims[state][1])
    b._extra_until = length
    t, says, talked = 0.0, [], []
    while t < length + 0.5:
        t += 0.05
        ev = b.tick(t, False)
        says += [(round(t, 2), e) for e in ev if e == ("say", state)]
        if says and not talked:
            talked.append(b.talk(t, 20))
        if t < length - 0.1:
            assert b.state == state, t
    assert len(says) == 1 and abs(says[0][0] - frame / 24) <= 0.1 and talked == [False]
    assert b.state == "stand"
