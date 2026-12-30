"""비요른 호감도(기획 12-07 — 사용자 결정): 최대 300·구간 0·50·100·150·300, ♥200은 구간이 아닌 문턱(반응만 —
쓰다듬기 B9 → B9-2, 대사 minValue, ♥200 전용 대기 자리). 베르타는 그대로."""
from __future__ import annotations

import json
import random
from dataclasses import replace

import pytest

from mabinogi_addon.character import affinity as aff
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import lines as ln


def test_bjorn_stages_150_200_300_and_warm_is_cleared_200():
    """사용자 12-07: 비요른 구간 0·150·200·300(50·100은 12-30부터 퀘스트 없이 열림), ♥200 반응은 200 퀘스트를 깼을 때(값 문턱 아님)."""
    assert aff.stages_for("비요른") == (0, 50, 100, 150, 200, 300) and aff.max_for("비요른") == 300
    assert aff.stages_for("베르타") == (0, 25, 50, 75, 100, 200, 300) and not aff.warm("베르타", 300)
    assert aff.stages_for("다래") == aff.STAGES and not aff.warm("다래", 150)
    assert not aff.warm("비요른", 150) and aff.warm("비요른", 200) and aff.warm("비요른", 300)
    a = aff.Affinity.load({"rules": 2, "value": 199, "cleared": 1}, key="비요른")
    assert a.stage == 150 and a.at_ceiling() and not aff.warm("비요른", a.stage)   # 199 = 200 퀘스트 전
    a = aff.Affinity.load({"rules": 2, "value": 250, "cleared": 2}, key="비요른")
    assert a.stage == 200 and aff.warm("비요른", a.stage)


def _picker(items):
    data = ln.parse(json.dumps({"schemaVersion": 2, "character": "비요른", "lines": {"pet_during": items}}).encode())
    return ln.Picker(data, rng=random.Random(1))


def test_lines_min_value_filter_at_199_and_200():
    p = _picker([{"text": "무심"}, {"text": "발그레", "minValue": 200}, {"text": "잘못", "minValue": "200"}])
    texts = {line.text: line.min_value for line in p.data.lines["pet_during"]}
    assert texts == {"무심": 0, "발그레": 200, "잘못": 0}   # 잘못된 값은 조건 없음
    seen = {p.pick("pet_during", 150, 199).text for _ in range(40)}
    assert "발그레" not in seen
    seen = {p.pick("pet_during", 150, 200).text for _ in range(60)}
    assert "발그레" in seen
    assert {p.pick("pet_during", 150).text for _ in range(40)} == {"무심", "잘못"}   # 값 없으면 구간 시작 값(150)


def _bjorn_like() -> br.Profile:
    """비요른 프로필은 노출 전이라 없음 — 베르타 틀에 비요른 쓰다듬기 표·문턱 자리만 얹은 시험용."""
    anims = {**br.BERTA_ANIMS, **br.BJORN_PET, **{k: (("stand_0",), (1.0,), False) for k in br.BJORN_WARM_IDLE}}
    return replace(br.BERTA, anims=anims, egg=False, egg_idle=False, pet_finish=False,
                   warm_anims=br.BJORN_PET_WARM, warm_idle=br.BJORN_WARM_IDLE)


@pytest.mark.parametrize(("value", "prefix", "idle"), [(199, "pet_", False), (200, "petwarm_", True)])
def test_pet_clip_and_idle_pool_switch_at_200(value, prefix, idle):
    profile = _bjorn_like().warmed(aff.warm("비요른", value))
    assert all(name.startswith(prefix) for state in ("pet_in", "pet_loop", "pet_out")
               for name in profile.anims[state][0])
    assert all((k in profile.idle_states) is idle for k in br.BJORN_WARM_IDLE)   # B14~B16(기획 12-11)
    assert profile.warmed(False).anims["pet_loop"] == br.BJORN_PET["pet_loop"]   # 값이 내려가면 되돌림


def test_warm_idle_slot_needs_its_frames():
    """♥200 대기는 자리만 — 그림(anims)이 없으면 후보에 안 들어감."""
    profile = replace(br.BERTA, warm_anims=br.BJORN_PET_WARM, warm_idle=br.BJORN_WARM_IDLE).warmed(True)
    assert not set(br.BJORN_WARM_IDLE) & set(profile.idle_states)


def test_brain_switches_after_petting_ends():
    brain = br.Brain(br.Floor(0, 1000, 800), profile=_bjorn_like(), rng=random.Random(0))
    brain.state = "pet_loop"
    brain.set_warm(True)
    assert not brain.profile.warm   # 쓰다듬는 중엔 그대로
    brain._go("stand", 0.0)
    assert brain.profile.warm and brain.profile.anims["pet_loop"] == br.BJORN_PET_WARM["pet_loop"]
    brain.set_warm(False)           # 서 있을 땐 바로
    assert not brain.profile.warm and brain.profile.anims["pet_loop"] == br.BJORN_PET["pet_loop"]


def test_berta_profile_has_no_threshold():
    assert br.BERTA.warmed(True) is br.BERTA and br.BERTA_HATCHED.warmed(True) is br.BERTA_HATCHED
