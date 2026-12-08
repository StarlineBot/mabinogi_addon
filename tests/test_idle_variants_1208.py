"""서 있기 대기 동작 늘리기(기획 12-08 — 영상작업.md '대기 동작 늘리기'): 레나·이안·시엘·아리아 새 대기(각 40장 0.1초, 첫·끝 = 서기).
기본 옷·영상판 착장 모두 같은 이름 장, 서 있다 무작위로 한 번 → 서기, 시트 착장(SHEET_PROFILES)엔 없음.
다래 넷은 test_dare_video, 비요른 둘은 test_bjorn_video."""
from __future__ import annotations

import json
import random
from pathlib import Path

import cv2
import numpy as np
import pytest

from mabinogi_addon import image_io
from mabinogi_addon.character import brain as br

CHARS = Path(__file__).resolve().parents[1] / "src/mabinogi_addon/assets/characters"
NEW = {   # 캐릭터 폴더 → (프로필, 영상판 착장 폴더, 새 대기 동작)
    "레나": (br.LENA, "lab", ("tidy", "spell")),
    "이안": (br.IAN, "vest_tie", ("memo", "papers", "yawn")),
    "시엘": (br.CIEL, "hood_coat", ("behind", "wave")),
    "아리아": (br.ARIA, "tshirt", ("hum",)),
}
CASES = [(c, s) for c, (_p, _o, states) in NEW.items() for s in states]


def _read(folder: Path, name: str):
    image = image_io.imread(folder / f"{name}.webp", cv2.IMREAD_UNCHANGED)
    assert image is not None, (folder, name)
    return image


def _alpha_h(image) -> int:
    rows = np.nonzero((image[..., 3] > 128).any(1))[0]
    return int(rows[-1] - rows[0])


@pytest.mark.parametrize("char,state", CASES)
def test_new_idle_is_40_frames_once_then_stand(char, state):
    profile, _outfit, _states = NEW[char]
    frames, times, loop = profile.anims[state]
    assert frames == tuple(f"{state}_{i}" for i in range(40)) and set(times) == {0.1} and loop is False
    assert profile.next_map[state] == "stand" and state in profile.idle_states and state in br.STANDING
    assert profile.idle_laps == (1, 1)


@pytest.mark.parametrize("char", list(NEW))
def test_every_new_frame_in_base_and_video_outfit(char):
    profile, outfit, states = NEW[char]
    for folder in (CHARS / char, CHARS / char / "outfits" / outfit):
        for state in states:
            for name in profile.anims[state][0]:
                assert (folder / f"{name}.webp").is_file(), (folder.name, name)


@pytest.mark.parametrize("char,state", CASES)
def test_first_and_last_frames_land_on_stand_feet_and_keep_height(char, state):
    """첫·끝 장(= 서기): 발 바닥 1·가운데 2 저장 px 안(서기로 넘어갈 때 튀지 않음), 그리는 키 ±3% — 기본·착장 모두."""
    from scripts.qa_frame_check import shape
    _profile, outfit, _states = NEW[char]
    for folder in (CHARS / char, CHARS / char / "outfits" / outfit):
        anchors = json.loads((folder / "anchors.json").read_text(encoding="utf-8"))
        stand = _read(folder, "stand_0")
        ref = shape(stand, (0, 0))
        for i in (0, 39):
            name = f"{state}_{i}"
            image = _read(folder, name)
            got = shape(image, tuple(anchors.get(name, (0, 0))))
            assert abs(got.foot_y - ref.foot_y) <= 1 and abs(got.foot_x - ref.foot_x) <= 2, \
                (folder.name, name, got.foot_y - ref.foot_y, got.foot_x - ref.foot_x)
            assert abs(_alpha_h(image) / _alpha_h(stand) - 1) <= 0.03, (folder.name, name)


@pytest.mark.parametrize("char", list(NEW))
def test_idle_pick_reaches_every_new_state(char):
    profile, _outfit, states = NEW[char]
    picked = set()
    for seed in range(80):
        b = br.Brain(br.Floor(0, 1600, 700), rng=random.Random(seed), profile=profile)
        b._pick_idle(10.0)
        picked.add(b.state)
    assert set(states) <= picked, picked


@pytest.mark.parametrize("char", ["레나", "이안", "아리아"])
def test_sheet_outfit_profile_has_none_of_them(char):
    """♥100 시트 착장(레나 빨간 원피스·이안 길드 정복·아리아 여름 드레스)은 예전 시트 프로필 — 새 대기 이름이 없고 고르지도 않음."""
    _profile, _outfit, states = NEW[char]
    sheet = br.profile_for(char, dressed=True)
    assert sheet is br.SHEET_PROFILES[char]
    assert not set(states) & set(sheet.anims) and not set(states) & set(sheet.idle_states)
