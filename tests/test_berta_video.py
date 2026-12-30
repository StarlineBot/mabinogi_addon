"""베르타 영상판·따라다니는 알·끌기/놓기·호감도 최대 300(기획 12-05 — scripts/build_berta_video, character/egg.py)."""
from __future__ import annotations

import json
import math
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
    # 12fps: 짝수 장, 장 이름 = 원본 장 번호
    assert P.anims["stand"][0][:3] == ("stand_0", "stand_2", "stand_4")
    assert all(abs(d - 1 / 12) < 1e-9 for d in P.anims["walk"][1]) and len(P.anims["walk"][0]) == 39   # 원본 컷 38~54 뺌(QA 12-20)
    assert _meta()["frameStep"] == 2


def test_transform_frames_are_p1_smoke_and_f2_wing_only():
    """기획 12-06(사용자 'P1·F2-2·F2-3 그대로'): 변신 = 그때 장 + P1 연기, 내려오기 = F2 날갯짓 0~94 반복. 옛 fly·poof 영상은 없음."""
    assert P.anims["fly"][0] == ("drag_94",) and P.anims["poof"][0] == ("wing_0",)   # 실제로는 그때 장(held)
    assert br.SMOKE == tuple(f"smoke_{i}" for i in range(8, 76, 2)) and P.anims["smoke"][0] == br.SMOKE
    assert br.SMOKE[round(br.SMOKE_SWAP_TIME / br.B)] == "smoke_12"                 # 섬광 가장 밝은 12장(≈0.17초)에서 바꿈(기획 12-06)
    assert abs(br.SMOKE_SWAP_TIME - 0.17) < 0.01
    assert P.anims["fly"][1] == (br.SMOKE_SWAP_TIME,) == P.anims["poof"][1]
    assert _names(DIR, "smoke") == set(br.SMOKE)
    for where in (DIR, S100, S200, HDIR):
        assert _names(where, "wing") == {f"wing_{i}" for i in range(0, 96, 2)}, where.name
        assert not _names(where, "fly") and not _names(where, "poof") and not _names(where, "hfly") and not _names(where, "hpoof")


def test_ping_pong_ranges():
    def idx(state):
        return [int(n.rsplit("_", 1)[1]) for n in P.anims[state][0]]
    assert idx("stand") == [*range(0, 95, 2), *range(92, 0, -2)]                  # R1 끝 → 처음 2px — 왕복
    assert idx("drag") == [*range(46, 95, 2), *range(92, 46, -2)]                 # R12 45~95 사이 왕복
    assert idx("drag_in") == list(range(0, 46, 2))
    assert sum(P.anims["drag_in"][1]) == pytest.approx(br.DRAG_IN_TIME) and br.DRAG_IN_TIME <= 0.5   # 빠르게(12-05)
    assert idx("fly_loop") == list(range(0, 96, 2))                               # F2 날갯짓 0~94 반복(94 → 0 이어짐)
    assert idx("pet_in") == list(range(0, 12, 2)) and idx("pet_loop") == [*range(12, 96, 2), *range(0, 12, 2)]    # R10-3 0 → 94 앞으로만 반복(12-06 '원본으로')
    assert idx("pet_out") == list(range(0, 96, 2)) and P.pet_finish                 # 손 떼면 지금 장부터 94까지
    assert P.anims["stand"][2] and P.anims["drag"][2] and P.anims["fly_loop"][2] and not P.anims["fly"][2]
    assert P.next_map["fly"] == "fly_loop" and P.next_map["poof"] == "stand"


def test_dragon_scale_is_one_constant_and_window_holds_it():
    from scripts import build_berta_video as bv
    meta = _meta()
    assert bv.DRAGON_SCALE >= 1.5
    assert meta["drawScale"] == {"wing": bv.DRAGON_SCALE}   # 단계별 F2 모두 같은 상수
    assert meta["standH"] == br.BERTA_STAND_H
    assert set(bv.WING) == {"", "100", "200", "300"} and bv.WING["300"].startswith("F2-3")


def test_sitting_body_rests_on_the_floor_and_tail_hangs_below(app):
    """사용자 12-06 '베르타 앉기는 공중 앉기가 아니라 바닥으로' → 앉아 있는 장(구석 앉기 48~94·일어나기 0~26) 몸(치마·발 — 꼬리 빼고)
    맨 아래 = 바닥(±3, 앉아 있기 중 발 까딱 장은 바닥 아래 6까지), 꼬리는 바닥 아래로(작업 표시줄 위 — 사용자 원함).
    이음: 서기 → 앉기 첫 장, 앉아 있기 끝 → 일어나기 첫 장, 일어나기 끝 → 서기에서 발 자리 같음. 이웃 장 몸 높이 튐 ≤ 30 저장 px."""
    import cv2

    from mabinogi_addon.image_io import imread
    from mabinogi_addon.ui import pet_window as pw
    from scripts import build_berta_video as bv
    anchors = json.loads((DIR / "anchors.json").read_text(encoding="utf-8"))

    def gap(name):   # 바닥 − 몸 맨 아래(저장 px, +면 떠 있음)
        image = imread(DIR / f"{name}.webp", cv2.IMREAD_UNCHANGED)
        return image.shape[0] - anchors[name][1] - bv.body_bottom(image)
    crouch = [gap(f"crouch_{i}") for i in range(0, 96, 2)]
    rise = [gap(f"rise_{i}") for i in range(0, 96, 2)]
    seated = crouch[24:] + rise[:14]
    assert all(-6 <= g <= 3 for g in seated), seated
    assert sum(abs(g) <= 3 for g in seated) >= 0.8 * len(seated)
    stand = gap("stand_0")
    assert crouch[0] == stand == rise[-1] and abs(crouch[-1] - rise[0]) <= 3
    assert anchors["crouch_0"][1] == anchors["stand_0"][1] - (anchors["stand_0"][1] - anchors["crouch_0"][1])
    for seq in (crouch, rise):
        assert max(abs(x - y) for x, y in zip(seq, seq[1:])) <= 30
    tail = imread(DIR / "crouch_56.webp", cv2.IMREAD_UNCHANGED)
    assert bv.bbox(tail)[3] - tail.shape[0] + anchors["crouch_56"][1] > 30   # 꼬리는 바닥 아래로 나감
    b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(1), profile=P)
    w = pw.PetWindow(b, pw.load_frames("베르타", P), "#6B7A2E")
    try:
        assert w._foot == pw.FOOT + math.ceil(_meta()["below"] * w._k())
        for name in [f"crouch_{i}" for i in range(0, 96, 2)] + [f"rise_{i}" for i in range(0, 96, 2)] + list(dict.fromkeys(P.anims["fly_loop"][0])):
            r = w._rect(name)
            image = imread(DIR / f"{name}.webp", cv2.IMREAD_UNCHANGED)
            x0, _y0, x1, y1 = bv.bbox(image)
            sx, sy = r.width() / image.shape[1], r.height() / image.shape[0]
            assert r.top() + y1 * sy <= w.height() + 0.5, name                     # 꼬리·날개 끝(알파)까지 창 안
            assert r.left() + x0 * sx >= -0.5 and r.left() + x1 * sx <= w.width() + 0.5, name
    finally:
        w.close()


def test_wing_sets_show_the_dragon_at_the_same_size():
    """F2-0·1·2·3은 원본 크기가 달라도 0장 그림 키를 같은 크기로 맞춤(지금 용과 같은 보이는 크기)."""
    import cv2
    import numpy as np

    from mabinogi_addon.image_io import imread
    heights = []
    for where in (DIR, S100, S200, HDIR):
        rows = np.nonzero((imread(where / "wing_0.webp", cv2.IMREAD_UNCHANGED)[..., 3] > 128).any(1))[0]
        heights.append(rows[-1] - rows[0])
    assert max(heights) / min(heights) < 1.05, heights


def test_qa_frame_check_passes():
    from scripts import qa_frame_check
    assert qa_frame_check.check("베르타") == []


# ---- 숨김 등록·프로필 ---------------------------------------------------------------------------
def test_berta_public_with_natural_female_pack(monkeypatch):
    """12-05 공개(사용자 '후보 만들어줘'): 환경 변수 없이 목록에 — 시엘 다음(예전 자연스러운 여성 ??? 자리), 팩 = '자연스러운 여성'
    (다시 녹음) → 그 팩을 골랐던 저장값이 그대로 베르타. 이름 없는 실루엣 '자연스러운 여성' 카드는 없음."""
    import importlib
    monkeypatch.delenv(roster.DEV_CHARACTERS_ENV, raising=False)
    r = importlib.reload(roster)
    keys = [c.key for c in r.ROSTER]
    assert keys.index("베르타") == keys.index("시엘") + 1 and keys[-2:] == ["비요른", "모나"]   # 자연스러운 남성 12-07 폐기, 비요른 12-07 공개(베르타 다음), 모나 준비 중 12-15(맨 뒤)
    berta = r.by_pack("자연스러운 여성")
    assert berta is r.BERTA and not berta.dev_only and berta.known and berta.has_pet and r.folder(berta) == "베르타"
    assert r.by_key("자연스러운 여성") is None and r.DEV_ONLY == () and r.dev_characters() == ()
    assert [c.pack for c in r.ROSTER].count("자연스러운 여성") == 1
    monkeypatch.setenv(roster.DEV_CHARACTERS_ENV, "1")
    assert importlib.reload(roster).ROSTER == r.ROSTER   # 환경 변수와 무관(숨긴 캐릭터 없음)
    monkeypatch.delenv(roster.DEV_CHARACTERS_ENV)
    importlib.reload(roster)
    assert br.profile_for("베르타") is P


def test_berta_lines_follow_dialogue_doc():
    """docs/characters/베르타_대사.md → lines.json: 상황별 대사·구간(50·100·200·300 — lines.STAGES가 버리지 않음),
    목소리 14개(대사/), 알림 15개(파티 포함), 첫 퀘스트 50(다른 캐릭터 25와 같은 2일 연속, 여러 줄)."""
    from mabinogi_addon.character import lines as ln
    from mabinogi_addon.character import quests as qs

    raw = json.loads((DIR / "lines.json").read_text(encoding="utf-8"))
    data = ln.read(DIR / "lines.json")
    assert data.character == "베르타"
    for key, items in raw["lines"].items():
        assert len(data.lines[key]) == len(items), key          # 30자 넘거나 구간이 틀려 버려진 줄 없음
    assert {line.stage for line in data.lines["stage_up"]} == {25, 50, 75, 100, 200, 300}
    voices = sorted(line.voice for items in data.lines.values() for line in items if line.voice)
    assert len(voices) == 14 and all(v.startswith("대사/") for v in voices)
    assert {"대사/구간_50.mp3", "대사/구간_300.mp3", "대사/켜기_1.mp3", "대사/켜기_2.mp3"} <= set(voices)
    assert len(data.alerts) == 15 and "파티 알림.mp3" in data.alerts and "인사2.mp3" in data.alerts
    picker = ln.Picker(data)
    assert picker.quest("quest_offer", 50).more and picker.quest("quest_thanks", 50) is not None
    # 숫자 없음(나이·호감도 — 대사집 규칙)
    assert not any(ch.isdigit() for items in data.lines.values() for line in items for ch in line.text + "".join(line.more))
    quest = qs.of("베르타", 50)
    assert quest is not None and quest.goals == () and qs.of("베르타", 25) is None and qs.of("베르타", 100) is None
    a = af.Affinity.load({"rules": 2, "value": 49}, key="베르타")   # 25는 퀘스트 없이 지나옴(12-30)
    assert a.next_stage() == 50 and qs.state(a, "베르타") == "offer"


def test_picker_until_drops_line_from_that_stage():
    """대사 키 until(사용자 12-06 '알 대사는 ♥300에선 안 나오게'): 지금 구간이 until 이상이면 후보에서 뺌, 없으면·잘못되면 상한 없음.
    stage_up·퀘스트(정확한 구간 줄만)는 그대로."""
    from mabinogi_addon.character import lines as ln
    data = ln.parse(json.dumps({"schemaVersion": 2, "character": "x", "lines": {
        "idle": [{"text": "알 줄", "until": 300}, "늘 줄", {"text": "엉터리 상한", "until": 7}, {"text": "글자 상한", "until": "300"},
                 {"text": "영 상한", "until": 0}, {"text": "부화 뒤", "stage": 300}],
        "stage_up": [{"text": "부화", "stage": 300, "until": 300}]}}, ensure_ascii=False).encode())
    by = {line.text: line for line in data.lines["idle"]}
    assert by["알 줄"].until == 300 and by["늘 줄"].until is None
    assert by["엉터리 상한"].until is None and by["글자 상한"].until is None and by["영 상한"].until is None

    def pool(stage):
        picker, seen = ln.Picker(data, rng=random.Random(1)), set()
        for _ in range(200):
            seen.add(picker.pick("idle", stage).text)
        return seen
    assert pool(150) == {"알 줄", "늘 줄", "엉터리 상한", "글자 상한", "영 상한"}
    assert pool(300) == {"늘 줄", "엉터리 상한", "글자 상한", "영 상한", "부화 뒤"}
    assert ln.Picker(data).stage_up(300).text == "부화"


def test_berta_egg_lines_stop_at_hatch_and_hatched_lines_join():
    """베르타 lines.json(기획 12-06 — 베르타_대사.md '(300 전까지)'): ♥300 후보에 '알' 들어간 줄 없음(stage_up 빼고),
    그 전 구간엔 알 줄이 나옴, ♥300 새 줄 3개(30자 안)."""
    from mabinogi_addon.character import lines as ln
    data = ln.read(DIR / "lines.json")
    until = {line.text for items in data.lines.values() for line in items if line.until == 300}
    assert until == {"알은 오늘도 세상 구경할 마음이 없나 봐요.", "알이 기분 좋게 따뜻해요. 다행이에요.", "알은 놓치지 않게 제가 잘 안고 갈게요.",
                     "기다리고 있었어요. 알도 당신을 반기는걸요.", "후후, 알이 질투하면 어쩌려고 그래요.",
                     "당신 목소리는 알 속의 아이에게도 들릴 거예요."}
    for situation, items in data.lines.items():
        if situation == "stage_up" or situation in ln.QUEST_SITUATIONS:
            continue
        hatched = [line.text for line in items if line.stage <= 300 and (line.until is None or 300 < line.until)]
        assert not [t for t in hatched if "알" in t.replace("알림", "")], situation
    new = {(s, line.text) for s, items in data.lines.items() for line in items if line.stage == 300 and s in ("idle", "drag")}
    assert new == {("idle", "아이가 세상 구경에 푹 빠졌네요. 후후."), ("idle", "아이 날갯짓이 제법 힘차졌어요. 다행이에요."),
                   ("drag", "아이는 그 자리에서 기다릴 거예요. 걱정 마요.")}
    picker = ln.Picker(data, rng=random.Random(2))
    assert "알은 오늘도 세상 구경할 마음이 없나 봐요." in {picker.pick("idle", 150).text for _ in range(300)}


def test_berta_voice_pack_has_alerts_and_greetings():
    """목소리 팩 '자연스러운 여성' = 베르타 녹음 14개(알림 12 + 인사 2, 기획 12-05 정정 — 다른 팩과 같은 구성).
    파티 알림·대사/ 녹음은 없음(다른 팩도 대사 폴더 없음 — 없으면 voice_file None → 말풍선만, 파티는 기본 소리)."""
    from mabinogi_addon.character import lines as ln
    from mabinogi_addon.ui.voice_lines import voice_file

    pack = paths.resource_dir() / "sounds" / roster.BERTA.pack
    data = ln.read(DIR / "lines.json")
    recorded = sorted(p.name for p in pack.glob("*.mp3"))
    assert recorded == sorted(n for n in data.alerts if n != "파티 알림.mp3")
    assert voice_file(roster.BERTA.pack, "대사/클릭.mp3") is None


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


def _egg_diff(a: str, b: str, where=None) -> float:
    """QA 12-06 기준: 알파 곱 RGB + 알파 평균 차(저장 장 그대로, 놓는 자리 anchors 반영)."""
    import cv2
    import numpy as np

    from mabinogi_addon.image_io import imread
    where = where or DIR
    anchors = json.loads((where / "anchors.json").read_text(encoding="utf-8"))

    def load(name):
        im = imread(where / f"{name}.webp", cv2.IMREAD_UNCHANGED).astype(np.float32)
        al = im[..., 3:] / 255.0
        out = np.concatenate([im[..., :3] * al, im[..., 3:]], axis=2)
        canvas = np.zeros((400, 400, 4), np.float32)   # 키 152 안팎 알 + 뜀 높이
        dx, dy = (round(v) for v in anchors.get(name, (0, 0)))
        h, w = out.shape[:2]
        x0, y0 = 200 - w // 2 + dx, 400 - h + dy
        canvas[max(0, y0):y0 + h, max(0, x0):x0 + w] = out[max(0, -y0):, max(0, -x0):][:400 - max(0, y0), :400 - max(0, x0)]
        return canvas
    return float(np.abs(load(a) - load(b)).mean())


def test_egg_hop_loop_joins_smoothly():
    """사용자 12-06 '뒤로 기울었다 앞으로 튐': 뜀 고리 끝 → 처음, 쉬는 장 → 뜀 첫 장, 뜀 끝 → 쉬는 장 차가 뜀 안 이웃 장 최대보다 작음."""
    hop = eg.HOP
    assert hop[0] == "egg_14" and hop[-1] == "egg_32" and len(hop) == 10
    inner = max(_egg_diff(a, b) for a, b in zip(hop, hop[1:]))
    for a, b in ((hop[-1], hop[0]), (eg.REST, hop[0]), (hop[-1], eg.REST)):
        assert _egg_diff(a, b) < inner, (a, b)


def test_egg_lands_hop_before_resting():
    """도착하면 공중에서 끊지 않고 이 뜀 끝 장(32)까지 마저 튼 뒤 쉬는 장(94). 다시 출발하면 뜀 장을 이어서."""
    b = _brain()
    egg = b.egg
    egg.reach = 2000.0
    egg._target, egg._speed = egg.x + 30, eg.HOP_SPEED
    t, frames = 0.0, []
    egg.tick(t, b)
    while t < 3.0:
        t += 0.02
        b.state = "stand"
        egg.tick(t, b)
        frames.append((egg.state, egg.frame(t)))
        if egg.state == "stop":
            break
    states = [s for s, _f in frames]
    assert "land" in states and states[-1] == "stop"
    last_moving = [f for s, f in frames if s in ("hop", "land")][-1]
    assert last_moving == eg.HOP[-1] and frames[-1][1] == eg.REST
    assert all(f in eg.HOP or f == eg.REST for _s, f in frames)   # 예전 멈춤(70~) 장 안 씀
    egg2 = _brain().egg
    egg2.state, egg2._phase = "hop", eg.FRAME * 4.5
    egg2._land(0.0)
    assert egg2.state == "land" and egg2.frame(0.0) == eg.HOP[4]
    egg2._go("hop", 0.1)
    assert egg2.frame(0.1) == eg.HOP[4]   # 착지 중 다시 출발 — 처음(14)으로 안 튐


def test_egg_arriving_on_floor_frame_stops_at_once():
    """뜀 경계를 막 넘어 첫 장(바닥, 14)일 때 도착하면 제자리 뜀 한 번을 더 하지 않고 바로 쉬는 장."""
    cycle = len(eg.HOP) * eg.FRAME
    for phase in (0.0, eg.FRAME * 0.3, cycle + eg.FRAME * 0.3, 3 * cycle + eg.FRAME * 0.99):
        egg = _brain().egg
        egg.state, egg._phase = "hop", phase
        egg._land(0.0)
        assert egg.state == "stop" and egg.frame(0.0) == eg.REST, phase
    egg = _brain().egg
    egg.state, egg._phase = "hop", cycle + eg.FRAME * 1.2   # 공중 장 — 32까지 마저
    egg._land(0.0)
    assert egg.state == "land" and egg.frame(0.0) == eg.HOP[1]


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
    assert b.state == "drag"   # 12-05: 알을 기다리지 않고 바로 끌기 그림
    for i in range(40):
        t += 0.05
        b.move(t, 1510, 795 + dy * min(1.0, i / 20))
        b.tick(t, front)
    return t


def test_drag_starts_at_once_hides_egg_and_grab_moves_above_egg():
    """사용자 12-05 후보 '이미 위로 올렸는데 알이 올라오고 있는 게 이상': 누르자마자 끌기 그림(알 기다림 없음), 따로 그린 알은 바로 숨김
    (그림 속 알과 둘로 보이지 않음), 시작 장면은 DRAG_IN_TIME 안에 끝나 품에 안고 떠 있는 왕복으로."""
    b = _brain()
    b.grab_target = (-20.0, -180.0)
    b.egg.x = b.pos[0] - 100   # 왼쪽 멀리 있어도
    b.press(0.0, 1500, 800)
    b.move(0.05, 1510, 795)
    assert b.state == "drag"
    t, frames = 0.05, []
    while t < 0.05 + br.DRAG_IN_TIME + 0.1:
        t += 0.02
        b.move(t, 1510, 700)
        b.tick(t, False)
        assert not b.egg.visible   # 알이 두 개로 보이는 장 없음
        frames.append(b.frame(t))
    loop = set(P.anims["drag"][0])
    first_loop = next(i for i, f in enumerate(frames) if f in loop)
    assert 0.05 + 0.02 * (first_loop + 1) - 0.05 <= br.DRAG_IN_TIME + 0.03   # 누른 뒤 ≈0.5초 안에 떠 있기 왕복
    for _ in range(40):
        t += 0.05
        b.move(t, 1510, 700)
        b.tick(t, False)
    assert b._grab == pytest.approx(b.grab_target, abs=0.5)   # 잡는 자리가 알 위로 모임
    assert b.pos == pytest.approx((1510 + 20.0, 700 + 180.0), abs=0.5)


def test_hatched_drag_in_is_fast_too():
    assert sum(H.anims["drag_in"][1]) == pytest.approx(br.DRAG_IN_TIME)
    assert H.anims["drag_in"][0][0] == "hdrag_0" and H.anims["drag_in"][0][-1] == "hdrag_48"


def test_high_release_smoke_swaps_to_wing_flaps_down_then_smoke_back_to_stand():
    """놓기 → 그때 끌기 장 그대로 + 연기 → 가장 짙을 때(24장) 날갯짓 → 날며 내려옴 → 바닥에서 그때 날갯짓 장 + 연기 → 서기·알."""
    b = _brain()
    t = _grab(b, 0.0)
    assert b.state == "drag" and b.pos[1] < b.floor.y - 100 and b.will_fly()
    held = b.frame(t)
    b.release(t)
    assert b.state == "fly" and not b.egg.visible
    assert b.frame(t + 0.01) == held and b.smoke(t + 0.01) == "smoke_8"   # 사람 장 그대로 + 연기 첫 장
    y0 = b.pos[1]
    t = _run(b, t, t + br.SMOKE_SWAP_TIME - 0.06, step=0.02)
    assert b.state == "fly" and b.frame(t) == held and b.pos[1] == y0     # 바뀌기 전까지 놓은 자리에서
    t = _run(b, t, t + 0.1, step=0.02)
    assert b.state == "fly_loop" and b.frame(t).startswith("wing_")
    assert b.smoke(t) in ("smoke_12", "smoke_14")                          # 섬광 가장 밝을 때 바뀜(펑 하면 바로)
    states, last_wing, ys = [], None, []
    while t < 60 and b.state != "poof":
        t += 0.05
        last_wing = b.frame(t)
        b.tick(t, False)
        states.append(b.state)
        ys.append(b.pos[1])
    assert b.state == "poof" and ys == sorted(ys) and b.pos[1] == b.floor.y   # 날갯짓하며 내려와 바닥
    assert b.frame(t + 0.01) == last_wing and b.smoke(t + 0.01) == "smoke_8"   # 바닥에서 그때 날갯짓 장 + 연기
    assert not b.egg.visible
    t = _run(b, t, t + br.SMOKE_SWAP_TIME + 0.06, step=0.02)
    assert b.state == "stand" and b.egg.visible                            # 짙을 때 서기 + 알 다시 보임
    assert b.egg.x == pytest.approx(b.pos[0] + b.egg.spot, abs=30)
    t = _run(b, t, t + br.SMOKE_END)
    assert b.smoke(t) is None


def test_egg_hidden_until_smoke_swaps_to_stand():
    b = _brain()
    t = _grab(b, 0.0)
    hidden = []
    b.release(t)
    while t < 40 and b.state != "stand":
        t += 0.05
        b.tick(t, False)
        hidden.append((b.state, b.egg.visible))
    assert all(not v for s, v in hidden if s in ("fly", "fly_loop", "poof")) and hidden[-1] == ("stand", True)


def test_release_on_floor_also_turns_dragon_and_early_release_just_stands():
    b = _brain()
    t = _grab(b, 0.0, dy=0.0)
    b.release(t)
    assert b.state == "fly"
    b = _brain()
    b.press(0.0, 1500, 800)
    b.move(0.05, 1530, 790)
    assert b.state == "drag" and not b.will_fly(0.1)   # 시작 장면 중 바닥 근처 — 놓으면 그냥 서기(창도 용 자리로 안 옮김)
    b.release(0.1)
    assert b.state == "stand" and b.pos[1] == b.floor.y and b.egg is not None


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


def test_window_size_holds_wings_and_smoke(app):
    from mabinogi_addon.ui import pet_window as pw
    b = _brain()
    w = pw.PetWindow(b, pw.load_frames("베르타", P), "#6B7A2E")
    try:
        assert w.width() > pw.WIN_W and w.height() > pw.WIN_H
        k = w._k()
        for name in (*P.anims["fly_loop"][0], *P.anims["smoke"][0], *P.anims["drag"][0], *P.anims["stand"][0]):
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
            if profile.teleport is None:
                # 발 밑으로 나가는 장(frames.json below — 끌기·착지 발, QA 12-10)만큼만 아래로 늘림
                assert (w.width(), w.height()) == (pw.WIN_W, pw.WIN_H + w._foot - pw.FOOT)
            else:   # Starline: 순간이동 효과(12-08)만큼만 넓힘 — 용·알 몫 아님
                half, up = w._tp_box()
                assert (w.width(), w.height()) == (max(pw.WIN_W, math.ceil(2 * half) + 10),
                                                   max(pw.WIN_H, math.ceil(up) + w._foot + 10))
            assert b.egg is None and b.grab_target is None
        finally:
            w.close()


# ---- 호감도 최대 -------------------------------------------------------------------------------
def test_berta_affinity_max_300_ratio_and_stages():
    a = af.Affinity.load({"rules": 2, "value": 280, "cleared": 4}, key="베르타")
    assert a.stages == (0, 25, 50, 75, 100, 200, 300) and a.max_value == 300 and a.value == 280
    assert a.ratio() == pytest.approx(280 / 300)
    a = af.Affinity.load({"rules": 2, "value": 400, "cleared": 9}, key="베르타")
    assert a.value == 300 and a.stages[a.cleared] == 300
    a = af.Affinity.load({"rules": 2, "value": 120, "cleared": 2}, key="베르타")
    assert a.stage == 100 and a.ceiling() == 199 and a.next_stage() == 200   # 구간마다 퀘스트(사용자 12-07)
    a.set_value(200)
    assert a.stages[a.cleared] == 200 == a.stage
    assert roster.BERTA.max_affinity == af.max_for("베르타") == 300


@pytest.mark.parametrize("key", ["조용한 여성", "부드러운 여성", "차분한 남성", "화난 여성", "장난스러운 남성", "시엘"])
def test_other_characters_keep_150(key):
    deep = key in af.DEEP_KEYS   # 12-14: 다래·레나·이안·아리아·시엘은 100·125 구간이 더 있음(최대는 그대로 150)
    a = af.Affinity.load({"rules": 2, "value": 999, "cleared": 9}, key=key)
    assert a.stages == (af.DEEP_STAGES if deep else af.STAGES) and a.value == 150 and a.max_value == af.MAX_VALUE
    a = af.Affinity.load({"rules": 2, "value": 60, "cleared": 2}, key=key)
    assert a.stage == 50 and a.ceiling() == (124 if deep else 149)   # 75(·100) 퀘스트 없음 — 125 이벤트/멈춤·150 퀘스트 앞(8-7절)
    assert af.Affinity.load({"rules": 2, "value": 60, "cleared": 2}).to_dict() == a.to_dict()


def test_card_bar_shows_ratio_not_number(app):
    from mabinogi_addon.ui.character_tab import AffinityEditor
    editor = AffinityEditor("조용한 여성")
    assert editor.spin.maximum() == 150 and [b.text() for b in editor.buttons] == ["0", "25", "50", "75", "100", "125", "150"]
    editor.set_key("베르타")
    shown = [b.text() for b in editor.buttons if b.isVisibleTo(editor)]   
    assert editor.spin.maximum() == 300 and shown == ["0", "25", "50", "75", "100", "200", "300"]
    editor.buttons[5].click()
    assert editor.spin.value() == 200



def test_affinity_editor_shows_only_that_characters_stages(app):
    """QA 12-09: 5구간 캐릭터 → 비요른(4구간)이면 5번째 버튼에 앞 값이 남아 '300' 두 번·안 눌림 — 모든 A → B 순서쌍에서
    보이는 버튼 글자 = stages_for(B), 누르면 그 구간."""
    from mabinogi_addon.character import roster
    from mabinogi_addon.character.affinity import stages_for
    from mabinogi_addon.ui.character_tab import AffinityEditor
    keys = [c.key for c in roster.ROSTER]
    for a in keys:
        editor = AffinityEditor(a)
        for b in keys:
            editor.set_key(b)
            shown = [x for x in editor.buttons if x.isVisibleTo(editor)]
            assert [x.text() for x in shown] == [str(v) for v in stages_for(b)], (a, b)
            for button, stage in zip(shown, stages_for(b)):
                editor.spin.setValue(1 if stage == 0 else 0)
                button.click()
                assert editor.spin.value() == stage, (a, b, stage)
        editor._pick(99)   # 범위 밖은 무시
        editor.deleteLater()

# ---- 알 단계 세트·부화 뒤(기획 12-05 보탬) ------------------------------------------------------
def _stage_root(tmp_path, sets: dict) -> object:
    """가짜 자산 폴더 — 베르타 원본 일부(frames·anchors·두 장) + stages/<구간>/ (frames.json 값, 넣을 장 이름)."""
    import shutil
    root = tmp_path / "characters"
    berta = root / "베르타"
    berta.mkdir(parents=True)
    for name in ("frames.json", "anchors.json", "stand_0.webp", "drag_46.webp", *(p.name for p in DIR.glob("egg_*.webp"))):
        shutil.copy(DIR / name, berta / name)
    for stage, (meta, names) in sets.items():
        d = berta / "stages" / str(stage)
        d.mkdir(parents=True)
        if meta is not None:
            (d / "frames.json").write_text(json.dumps(meta), encoding="utf-8")
        for n in names:
            shutil.copy(DIR / "stand_0.webp", d / f"{n}.webp")
    return root


def test_stage_set_choice_falls_back_to_lower_set(tmp_path):
    from mabinogi_addon.character import egg_stages as es
    root = _stage_root(tmp_path, {})
    base = root / "베르타"
    assert [es.set_dir("베르타", s, root) for s in (0, 50, 100, 200, 300)] == [None] * 5
    assert es.holds_egg(base, None) is True and _meta()["holdsEgg"] is True
    (base / "stages" / "100").mkdir(parents=True)
    got = [es.set_dir("베르타", s, root) for s in (0, 50, 100, 200, 300)]
    assert got[:2] == [None, None] and {p.name for p in got[2:]} == {"100"}   # 없는 단계는 앞 단계 세트
    (base / "stages" / "300").mkdir()
    (base / "stages" / "300" / "frames.json").write_text('{"holdsEgg": false}', encoding="utf-8")
    assert es.set_dir("베르타", 150, root).name == "100" and es.set_dir("베르타", 200, root).name == "100" and es.set_dir("베르타", 300, root).name == "300"
    assert es.holds_egg(base, base / "stages" / "100") is True        # 세트에 표시 없음 → 원본(알 포함)
    assert es.holds_egg(base, base / "stages" / "300") is False       # 알 없는 판
    assert es.set_dir("시엘", 300, root) is None                       # 세트 없는 캐릭터


def test_load_frames_swaps_only_files_in_the_stage_set(app, tmp_path, monkeypatch):
    from mabinogi_addon.ui import pet_window as pw
    root = _stage_root(tmp_path, {100: (None, ["drag_46"]), 300: ({"holdsEgg": False}, ["drag_46", "egg_94"])})
    monkeypatch.setattr(paths, "resource_dir", lambda: tmp_path)
    berta = root / "베르타"
    for stage, where, holds, name in ((0, set(), True, ""), (50, set(), True, ""), (100, {"drag_46"}, True, "100"),
                                      (150, {"drag_46"}, True, "100"), (200, {"drag_46"}, True, "100"), (300, {"drag_46", "egg_94"}, False, "300")):
        frames = pw.load_frames("베르타", P, stage=stage)
        assert {"stand_0", "drag_46", "egg_94"} <= set(frames) and "drag_48" not in frames
        swapped = {n for n, p in frames._paths.items() if p.parent != berta}
        assert swapped == where, stage
        assert frames._paths["stand_0"].parent == berta             # 단계와 상관없는 장은 원본
        assert frames.extra["holdsEgg"] is holds and frames.extra["stageSet"] == name, stage
        assert frames._anchors == pw._anchors(berta)                   # 놓는 자리 표는 함께 씀


def _wait_run(b, t, until=60.0):
    seen = []
    while t < until and b.state != "stand":
        t += 0.05
        b.tick(t, False)
        seen.append((b.state, b.egg.visible, b.egg.x))
    return t, seen


def test_hatched_baby_hovers_in_place_while_dragged_and_flying():
    """♥300 부화(알 없는 판 세트, 기획 12-05 정정): 끌기 시작에 불러들이지 않고, 끌기·용·펑 내내 숨기지 않고 그 자리에 떠서
    기다림(바닥으로 내리지 않음) → 서면 반경 안으로 날아 옴."""
    b = _brain()
    b.egg.holds, b.egg.kind = False, "baby"
    b.egg.x = x0 = b.pos[0] - 90.0
    b.press(0.0, 1500, 800)
    b.move(0.05, 1510, 795)
    assert b.state != "drag_egg"
    t, dragging = 0.05, []
    for i in range(60):
        t += 0.05
        b.move(t, 1510 + 15 * i, 795 - 300 * min(1.0, i / 20))
        b.tick(t, False)
        dragging.append((b.state, b.egg.visible, b.egg.x))
    assert {s for s, _v, _x in dragging} & {"drag_in", "drag"}
    assert all(v and x == x0 for _s, v, x in dragging)                 # 끌어서 멀리 가도 그 자리
    assert b.egg.height(t) >= b.egg.alt - eg.BABY_BOB                  # 떠 있음(바닥으로 안 내림)
    b.release(t)
    assert b.state == "fly"
    t, flying = _wait_run(b, t)
    assert {"fly", "fly_loop", "poof"} <= {s for s, _v, _x in flying}
    assert all(v and x == x0 for s, v, x in flying if s != "stand")
    t = _run(b, t, t + 8.0)
    assert abs(b.egg.x - b.pos[0]) <= b.egg.reach                       # 내려와 서면 반경 안으로 뛰어 옴


def test_egg_set_hides_while_carried_and_r17_until_poof():
    b = _brain()
    t = _grab(b, 0.0)
    assert b.state == "drag" and not b.egg.visible
    b.release(t)
    t, seen = _wait_run(b, t)
    assert all(not v for s, v, _x in seen if s in ("fly", "fly_loop"))
    assert seen[-1][1]


def _set_meta(where) -> dict:
    return json.loads((where / "frames.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("where", ["", "100", "200", "300"])
def test_smoke_cloud_size_and_centre_hold_the_bodies_at_the_swap(where):
    """사용자 12-06 '펑 크기 더 줄여도' → 기획: 24장 구름 몸통 키 = standH × 0.6, 가운데 = 바뀌는 순간 네 그림 몸 가운데(알파>128 행 평균,
    그리는 배율)의 가운데 — 공중: 놓은 끌기 장·날갯짓 첫 장, 바닥: 날갯짓 장(착지 자리 = 연기 자리)·서기(발 높이 차만큼 아래).
    네 몸 가운데 모두 몸통 위·아래 끝에서 40 이상 안(세트마다)."""
    import cv2
    import numpy as np

    from mabinogi_addon.image_io import imread
    from scripts import build_berta_video as bv
    d = DIR / "stages" / where if where else DIR
    anchors = {**json.loads((DIR / "anchors.json").read_text(encoding="utf-8")),
               **json.loads((d / "anchors.json").read_text(encoding="utf-8"))}
    meta = {**_meta(), **json.loads((d / "frames.json").read_text(encoding="utf-8"))}

    def read(name):
        return imread(d / f"{name}.webp" if (d / f"{name}.webp").is_file() else DIR / f"{name}.webp", cv2.IMREAD_UNCHANGED)
    cloud = read("smoke_24")
    ys, _xs = np.nonzero(bv.smoke_body(cloud))
    height = ys.max() - ys.min() + 1
    assert abs(height - round(_meta()["standH"] * bv.SMOKE_H_RATIO)) <= 2, height
    top = -(ys.min() - cloud.shape[0] + anchors["smoke_24"][1])                    # 몸통 위·아래 끝(발 위 저장 px)
    bottom = -(ys.max() - cloud.shape[0] + anchors["smoke_24"][1])
    assert abs((top + bottom) / 2 - _meta()["smoke"][1]) <= 2
    profile = H if where == "300" else P
    drag = profile.anims["fly"][0][0]
    stand = bv.centre_up(read("stand_0"), anchors["stand_0"])
    ups = [bv.centre_up(read(drag), anchors[drag]), bv.centre_up(read("wing_0"), anchors["wing_0"], bv.DRAGON_SCALE),
           stand, stand - max(meta["wingFeet"].values()) * bv.DRAGON_SCALE]
    assert all(bottom + 40 <= u <= top - 40 for u in ups), (bottom, top, ups)


def test_floor_transform_starts_the_moment_it_lands():
    """사용자 12-06 '늦게 나옴' → 바닥에 닿은 그 틱에 그때 날갯짓 장 위로 연기(접힌 장 기다림 없음)."""
    b = _brain()
    t = _grab(b, 0.0)
    b.release(t)
    t = _run(b, t, t + br.SMOKE_SWAP_TIME + 0.05, step=0.02)
    assert b.state == "fly_loop"
    while t < 60 and b.state == "fly_loop":
        t += 0.02
        frame = b.frame(t)
        b.tick(t, False)
    assert b.state == "poof" and b.pos[1] == b.floor.y and b.frame(t + 0.01) == frame
    assert not hasattr(b, "wing_compact")


def test_window_holds_whole_smoke_and_is_smaller(app):
    """연기 장 전체(흩어지는 조각까지)가 창 안 — 잘린 선 없음. 창은 앞 후보(1209×569 논리 px)보다 작게."""
    import cv2

    from mabinogi_addon.image_io import imread
    from mabinogi_addon.ui import pet_window as pw
    for stage, profile in ((0, P), (200, P), (300, H)):
        b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(1), profile=profile)
        w = pw.PetWindow(b, pw.load_frames("베르타", profile, stage=stage), "#6B7A2E")
        try:
            assert w._foot == pw.FOOT + math.ceil(_meta()["below"] * w._k())
            assert w.width() < 789 and w.height() <= 600, (w.width(), w.height())   # 앞 후보 789 폭보다 좁게(높이는 꼬리·날개 끝이 바닥 아래로 — 사용자 12-06)
            for name in br.SMOKE:
                r = w._rect(name)
                assert r.left() >= -0.5 and r.right() <= w.width() + 0.5 and r.top() >= -0.5 and r.bottom() <= w.height() + 0.5, name
        finally:
            w.close()
    for name in br.SMOKE:   # 장 가장자리 줄이 투명 — 창 안에 다 들어가도 장 끝에서 곧게 잘린 선이 없음
        alpha = imread(DIR / f"{name}.webp", cv2.IMREAD_UNCHANGED)[..., 3]
        assert max(alpha[0].max(), alpha[-1].max(), alpha[:, 0].max(), alpha[:, -1].max()) <= 8, name


def test_smoke_plays_once_per_transform_and_not_while_dragging():
    b = _brain()
    assert b.smoke(0.0) is None
    t = _grab(b, 0.0)
    assert b.smoke(t) is None
    b.release(t)
    k = br.SMOKE_SWAP_INDEX
    times = [br.B * (i + 0.5) for i in range(k)] + [br.SMOKE_SWAP_TIME + br.B / br.SMOKE_AFTER_SPEED * (i + 0.5) for i in range(len(br.SMOKE) - k)]
    assert [b.smoke(t + x) for x in times] == list(br.SMOKE)                # 바꾸기 전 12fps, 바꾼 뒤(12장부터) 2배속 — 8~74 한 번
    assert br.SMOKE[k] == "smoke_12" and br.SMOKE_AFTER_SPEED == 2.0
    assert abs(br.SMOKE_END - 1.5) < 0.05 and b.smoke(t + br.SMOKE_END - 0.01) == "smoke_74"
    assert b.smoke(t + br.SMOKE_END + 0.01) is None                         # 사용자 12-06 '좀 더 빨리 사라져도' — 2.83 → 1.5초


def _tilts(wobble: bool, kind: str = "egg") -> list[float]:
    b = _brain(seed=4)
    b.egg.wobble, b.egg.kind = wobble, kind
    out, t = [], 0.0
    b.state = "stand"
    while t < 90.0:
        t += 0.05
        b.egg.tick(t, b)   # 베르타는 서 있는 채(알만)
        out.append(b.egg.tilt(t))
    return out


def test_wobble_from_50_only_for_the_egg():
    on = _tilts(True)
    assert max(map(abs, on)) > 2.0 and max(map(abs, on)) <= eg.WOBBLE_DEG + 1e-9
    starts = [i for i in range(1, len(on)) if on[i - 1] == 0.0 and on[i] != 0.0]
    assert 4 <= len(starts) <= 16                                       # 6~12초마다(90초)
    assert all(v == 0.0 for v in _tilts(False)) and all(v == 0.0 for v in _tilts(True, "baby"))


def test_window_reads_set_flags_and_draws_waiting_follower_outside(app, tmp_path, monkeypatch):
    from mabinogi_addon.ui import pet_window as pw
    _stage_root(tmp_path, {300: ({"holdsEgg": False}, ["egg_94"])})
    monkeypatch.setattr(paths, "resource_dir", lambda: tmp_path)
    b = _brain()
    w = pw.PetWindow(b, pw.load_frames("베르타", P, stage=300), "#6B7A2E")
    try:
        assert b.egg.holds is False and b.egg.kind == "egg"   # 새끼 용 그림이 아직 없는 300 세트 — 알 그대로(바닥에서 기다림)
        b.egg.x = b.pos[0] + b.egg.spot
        w.step()
        assert w.egg_inside() and (w._follower is None or not w._follower.isVisible())
        b.pos = (b.pos[0], b.floor.y - 400)   # 끌어 올림 — 바닥에 남은 그림은 창 밖
        b.state = "drag"
        w._sync_follower(w._clock())
        assert not w.egg_inside() and w._follower is not None and w._follower.isVisible()
        rect = w.egg_rect()
        assert w._follower.geometry().bottom() >= w.y() + rect.bottom() - 1
        w.stop()
        assert not w._follower.isVisible()
    finally:
        w.close()
    b2 = _brain()
    w2 = pw.PetWindow(b2, pw.load_frames("베르타", P), "#6B7A2E")
    try:
        assert b2.egg.holds is True and b2.egg.kind == "egg"
    finally:
        w2.close()


def test_roster_skips_dev_character_when_release_build_left_its_folder_out(monkeypatch, tmp_path):
    """QA 12-05: 배포 exe는 숨김 캐릭터 폴더를 뺌 → 환경 변수를 켜도 그림 폴더가 없으면 목록에 넣지 않음(깨지지 않게).
    베르타는 공개(12-05)라 DEV_ONLY가 비었으므로 가짜 숨김 캐릭터로 장치만 봄."""
    from dataclasses import replace
    hidden = replace(roster.BERTA, key="숨김", name="숨김", pack="숨김", card="숨김/card.png", dev_only=True)
    monkeypatch.setattr(roster, "DEV_ONLY", (hidden,))
    monkeypatch.setenv(roster.DEV_CHARACTERS_ENV, "1")
    monkeypatch.setattr(paths, "resource_dir", lambda: tmp_path)
    assert roster.dev_characters() == ()
    (tmp_path / "characters" / "숨김").mkdir(parents=True)
    (tmp_path / "characters" / "숨김" / "frames.json").write_text("{}", encoding="utf-8")
    assert roster.dev_characters() == (hidden,)
    monkeypatch.delenv(roster.DEV_CHARACTERS_ENV)
    assert roster.dev_characters() == ()


def test_baby_floats_near_upper_body_within_radius_and_follows_walk():
    b = _brain(seed=7)
    b.egg.kind, b.egg.holds = "baby", False
    b.egg.x = b.pos[0] + 60
    b.state = "stand"
    t, seen = 0.0, []
    while t < 60.0:
        t += 0.05
        b.egg.tick(t, b)
        seen.append((b.egg.x - b.pos[0], b.egg.height(t), b.egg.frame(t)))
    assert all(abs(dx) <= eg.BABY_RADIUS + 1e-6 for dx, _h, _f in seen)
    assert all(b.egg.alt - eg.BABY_BOB - 1e-6 <= h <= b.egg.alt + eg.BABY_BOB + 1e-6 for _dx, h, _f in seen)
    assert len({round(dx) for dx, _h, _f in seen}) > 5                  # 천천히 떠다님
    assert {f for *_x, f in seen} <= set(eg.BABY) and len({f for *_x, f in seen}) == len(eg.BABY)   # N3 한 영상 반복
    b2 = _brain(seed=7)
    b2.egg.kind, b2.egg.holds = "baby", False
    b2._go("walk", 0.0)
    b2.facing_left = False
    t = 0.0
    for _ in range(200):
        t += 0.05
        b2.pos = (b2.pos[0] + b2.walk_speed_now() * 0.05, b2.pos[1])   # 실제 걷는 빠르기
        b2.egg.tick(t, b2)
    assert abs(b2.egg.x - (b2.pos[0] - eg.FOLLOW_GAP)) < 20 and not b2.egg.facing_left   # 뒤에서 날아 따라붙음


def test_window_draws_baby_at_egg_size_in_the_air(app, tmp_path, monkeypatch):
    """새끼 용 그림이 300 세트에 있으면 떠다님 — 그릴 키 = 알 키 × BABY_SCALE, 바닥에서 상반신 높이 근처, 서 있을 땐 펫 창 안."""
    from mabinogi_addon.ui import pet_window as pw
    _stage_root(tmp_path, {300: ({"holdsEgg": False}, list(eg.BABY))})
    monkeypatch.setattr(paths, "resource_dir", lambda: tmp_path)
    b = _brain()
    w = pw.PetWindow(b, pw.load_frames("베르타", P, stage=300), "#6B7A2E")
    try:
        assert b.egg.kind == "baby" and b.egg.holds is False
        assert set(eg.BABY) <= set(w.frames)
        stand_h = w._rect("stand_0").height()
        assert b.egg.alt == pytest.approx(eg.BABY_ALT * stand_h)
        b.egg.x = b.pos[0] + 70
        now = w._clock()
        rect = w.egg_rect(now)
        assert rect.height() == pytest.approx(w._rect(b.egg.frame(now)).height() * eg.BABY_SCALE, rel=1e-6)
        floor_in_window = b.floor.y - b.pos[1] + w._wh - w._foot
        assert rect.bottom() == pytest.approx(floor_in_window - b.egg.height(now), abs=0.5)
        assert w.egg_inside(now)
        b.pos = (b.pos[0], b.floor.y - 400)   # 끌어 올림 — 새끼 용은 그 자리 공중(창 밖이면 작은 창)
        b.state = "drag"
        w._sync_follower(w._clock())
        assert not w.egg_inside() and w._follower.isVisible()
    finally:
        w.close()


# ---- ♥300 부화 뒤 세트(알 없는 판·새끼 용 — 기획 12-05 영상 도착) -----------------------------------
H = br.BERTA_HATCHED
HDIR = DIR / "stages" / "300"


def _hmeta() -> dict:
    return json.loads((HDIR / "frames.json").read_text(encoding="utf-8"))


def test_hatched_set_is_chosen_at_300_only_and_swaps_drag_and_fly_table():
    from mabinogi_addon.character import egg_stages as es
    root = paths.resource_dir() / "characters"
    assert es.set_dir("베르타", 50, root) is None and es.set_dir("베르타", 300, root) == HDIR
    assert es.variant(HDIR) == "hatched" and es.holds_egg(DIR, HDIR) is False
    assert br.stage_profile("베르타", "hatched", P) is H and br.stage_profile("베르타", "", P) is P
    assert br.stage_profile("시엘", "hatched", br.CIEL) is br.CIEL

    def idx(state):
        return [int(n.rsplit("_", 1)[1]) for n in H.anims[state][0]]
    assert idx("drag_in")[0] == 0 and idx("drag_in")[-1] == 48 and idx("drag")[0] == 50 and max(idx("drag")) == 94
    assert H.anims["fly"][0] == ("hdrag_94",) and H.anims["fly_loop"] == P.anims["fly_loop"] and H.anims["poof"] == P.anims["poof"]
    names = {n for f, _t, _l in H.anims.values() for n in f if n.startswith("h")}
    on_disk = {p.stem for p in HDIR.glob("*.webp")}
    assert names <= on_disk and {n for n in on_disk if n.startswith("baby_")} == set(eg.BABY)


def test_stage_sets_pick_their_own_f2_wing(app):
    """♥100 → F2-1, ♥200 → F2-2, ♥300 부화 → F2-3(빈손), 그 밑 → F2-0: 창이 세트 폴더의 wing을 읽음."""
    from mabinogi_addon.ui import pet_window as pw
    for stage, profile, where in ((0, P, DIR), (100, P, S100), (200, P, S200), (300, H, HDIR)):
        frames = pw.load_frames("베르타", profile, stage=stage)
        assert frames._paths["wing_0"] == where / "wing_0.webp", stage
        assert frames._paths["smoke_24"] == DIR / "smoke_24.webp"


def _hbrain() -> br.Brain:
    b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(1), profile=H)
    b.pos = (1500.0, 900.0)
    b.egg.kind, b.egg.holds = "baby", False
    b.egg.x = b.pos[0] + 70
    return b


def test_hatched_drag_release_flows_r12_0_r13_0_loop_then_r17_0_from_frame_0():
    b = _hbrain()
    b.press(0.0, 1500, 800)
    b.move(0.05, 1510, 795)
    assert b.state != "drag_egg"            # 알을 불러들이지 않음
    t, frames = 0.05, []
    for i in range(60):
        t += 0.05
        b.move(t, 1510, 795 - 300 * min(1.0, i / 20))
        frames.append(b.frame(t))
        b.tick(t, False)
    assert frames[1].startswith("hdrag_") and any(f in H.anims["drag"][0] for f in frames[-10:])
    x0, alt = b.egg.x, b.egg.alt
    b.release(t)
    assert b.state == "fly"
    seen, land = [], None
    while t < 80 and b.state != "stand":
        t += 0.05
        before, frame = b.state, b.frame(t)
        b.tick(t, False)
        seen.append((before, frame, b.egg.visible, b.egg.x, b.state))
        if before == "fly_loop" and b.state == "poof":
            land = frame
    states = [s for s, *_ in seen]
    assert "fly_loop" in states and "poof" in states and b.state == "stand"
    assert {f for s, f, *_ in seen if s == "fly_loop"} <= set(H.anims["fly_loop"][0])
    assert land.startswith("wing_")
    assert all(f == land for s, f, *_ in seen if s == "poof")                 # 바닥에서 그때 날갯짓 장 + 연기
    assert all(v and x == x0 for _s, _f, v, x, after in seen if after in ("fly", "fly_loop", "poof"))   # 새끼 용은 그 자리 공중
    assert b.egg.alt == alt and b.pos[1] == b.floor.y


def test_baby_frames_match_egg_size_loop_and_flip(app):
    import cv2
    import numpy as np

    from mabinogi_addon.image_io import imread

    def alpha_h(path):
        rows = np.nonzero((imread(path, cv2.IMREAD_UNCHANGED)[..., 3] > 128).any(1))[0]
        return rows[-1] - rows[0]
    egg_h = alpha_h(DIR / "egg_94.webp")
    for n in ("baby_0", "baby_24", "baby_48", "baby_94"):
        assert abs(alpha_h(HDIR / f"{n}.webp") / egg_h - 1) < 0.08, n   # 그림 키 ≈ 알 키(날개는 더 넓음)
    b = _hbrain()
    b.state = "stand"
    t, names = 0.0, []
    for _ in range(int(4.5 / 0.05)):
        t += 0.05
        b.egg.tick(t, b)
        names.append(b.egg.frame(t))
    assert names[0] == "baby_0" or names[0] == "baby_2"
    assert names.count("baby_94") >= 1 and "baby_0" in names[len(names) // 2:]   # 0 → 94 → 다시 0(반복)
    b.egg.x, b.egg._target = b.pos[0] + 90, b.pos[0] - 80
    b.egg.tick(t + 0.05, b)
    assert b.egg.facing_left                                         # 왼쪽으로 가면 뒤집어 그림(창 paint_follower)


def test_hatched_window_uses_set_grab_and_holds_big_smoke(app):
    from mabinogi_addon.ui import pet_window as pw
    b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(1), profile=H)
    b.pos = (1500.0, 900.0)
    w = pw.PetWindow(b, pw.load_frames("베르타", H, stage=300), "#6B7A2E")
    try:
        k, meta = w._k(), _hmeta()
        assert b.egg.kind == "baby" and b.egg.holds is False
        assert b.grab_target == pytest.approx((meta["grab"][0] * k, meta["grab"][1] * k))
        assert meta["extent"][0] >= _meta()["extent"][0]
        for name in (*H.anims["fly_loop"][0], *H.anims["smoke"][0], *H.anims["drag"][0]):
            r = w._rect(name)
            assert r.left() >= -0.5 and r.right() <= w.width() + 0.5 and r.top() >= -0.5, name
        b.egg.x = b.pos[0] + 70
        w.step()
        assert w.egg_inside() and 40 < w.egg_rect().height() < 80
    finally:
        w.close()


def test_qa_frame_check_passes_for_hatched_set():
    from scripts.qa_frame_check import check
    assert check("베르타", stage=300) == []


# ---- ♥100·♥200 알 단계 세트(기획 12-06 — E5-1·E6-1·E12-1 금 간 알, E6-2·E12-2 빛 새는 알) ------------------------
S100, S200 = DIR / "stages" / "100", DIR / "stages" / "200"


def _names(where, prefix):
    return {p.stem for p in where.glob(f"{prefix}_*.webp")}


def test_stage_100_200_sets_have_same_frame_names_as_original():
    """같은 카메라·장 번호 → 원본과 같은 이름 48장씩(150 egg = E5-2, 12-06)."""
    for where, prefixes in ((S100, ("egg", "eggspin", "drag")), (S200, ("egg", "eggspin", "drag"))):
        for prefix in prefixes:
            assert _names(where, prefix) == _names(DIR, prefix) and len(_names(where, prefix)) == 48, (where.name, prefix)
        anchors = json.loads((where / "anchors.json").read_text(encoding="utf-8"))
        assert set(anchors) == {p.stem for p in where.glob("*.webp")}   # (0, 0)까지 모두 — 아래 세트 값이 남지 않게
        meta = json.loads((where / "frames.json").read_text(encoding="utf-8"))
        assert meta["holdsEgg"] is True and "anims" not in meta
        assert "release" not in meta and all(a >= b for a, b in zip(meta["extent"], _meta()["extent"]))   # 이 세트 날개 끝까지 창이 품음(원본보다 작지 않게)
        for key in ("grab",):   # 같은 카메라라 원본 값과 몇 px 안
            assert all(abs(a - b) < 6 for a, b in zip(meta[key], _meta()[key])), (where.name, key, meta[key])
    assert json.loads((S100 / "frames.json").read_text(encoding="utf-8"))["eggHop"] == [30, 44]
    assert json.loads((S200 / "frames.json").read_text(encoding="utf-8"))["eggHop"] == [30, 52]


def test_stage_200_falls_back_to_100_egg_then_original():
    from mabinogi_addon.character import egg_stages as es
    from mabinogi_addon.ui import pet_window as pw
    root = paths.resource_dir() / "characters"
    assert es.set_dir("베르타", 100, root) == S100 and es.set_dir("베르타", 200, root) == S200
    assert es.chain(S200) == [S200, S100] and es.chain(S100) == [S100] and es.chain(None) == []
    assert es.chain(HDIR) == [HDIR, S200, S100]
    for stage, want in ((0, {"egg_30": DIR, "drag_46": DIR, "stand_0": DIR}),
                        (100, {"egg_30": S100, "eggspin_0": S100, "drag_46": S100, "stand_0": DIR}),
                        (200, {"egg_30": S200, "eggspin_0": S200, "drag_46": S200, "stand_0": DIR})):
        frames = pw.load_frames("베르타", P, stage=stage)
        for name, where in want.items():
            assert frames._paths[name].parent == where, (stage, name)
        anchors = json.loads(((want["drag_46"]) / "anchors.json").read_text(encoding="utf-8"))
        assert frames._anchors["drag_46"] == tuple(float(v) for v in anchors["drag_46"]), stage
        egg_where = want["egg_30"]
        assert frames._anchors.get("egg_30") == tuple(float(v) for v in json.loads(
            (egg_where / "anchors.json").read_text(encoding="utf-8"))["egg_30"]), stage
        hop = frames.extra.get("eggHop")
        assert hop == {0: None, 100: [30, 44], 200: [30, 52]}[stage], stage


def test_egg_hop_follows_stage_set():
    assert eg.hop_frames([30, 44]) == tuple(f"egg_{i}" for i in range(30, 46, 2))
    for bad in (None, [30], [31, 44], [44, 30], [0, 96], [True, 44], "30,44"):
        assert eg.hop_frames(bad) == eg.HOP, bad
    egg = _brain().egg
    egg.hop = eg.hop_frames([30, 44])
    egg.state, egg._phase = "hop", eg.FRAME * 2.5
    assert egg.frame(0.0) == "egg_34"
    egg._land(0.0)
    assert egg.state == "land"
    egg.state, egg._phase = "hop", len(egg.hop) * eg.FRAME + 0.01   # 첫 장(바닥 30) → 바로 쉬는 장
    egg._land(0.0)
    assert egg.state == "stop" and egg.frame(0.0) == eg.REST


@pytest.mark.parametrize("where, spec", [(S100, [30, 44]), (S200, [30, 52])])
def test_stage_hop_loop_joins_smoothly(where, spec):
    """E5-1 30~44·E5-2 30~52: 끝 → 처음·쉬는 장 → 첫 장·끝 → 쉬는 장 차가 뜀 안 이웃 장 최대의 절반보다 작음(egg.HOP과 같은 기준)."""
    hop = eg.hop_frames(spec)
    inner = max(_egg_diff(a, b, where) for a, b in zip(hop, hop[1:]))
    for a, b in ((hop[-1], hop[0]), (eg.REST, hop[0]), (hop[-1], eg.REST)):
        assert _egg_diff(a, b, where) < inner / 2, (a, b)


@pytest.mark.parametrize("stage", [100, 200])
def test_window_uses_stage_egg_hop(app, stage):
    from mabinogi_addon.ui import pet_window as pw
    b = _brain()
    w = pw.PetWindow(b, pw.load_frames("베르타", P, stage=stage), "#888888")
    try:
        assert b.egg.hop == eg.hop_frames({100: [30, 44], 200: [30, 52]}[stage]) and all(n in w.frames for n in b.egg.hop)
    finally:
        w.close()
    c = _brain()
    w = pw.PetWindow(c, pw.load_frames("베르타", P, stage=0), "#888888")
    try:
        assert c.egg.hop == eg.HOP
    finally:
        w.close()


@pytest.mark.parametrize("stage", [100, 200])
def test_qa_frame_check_passes_for_stage_sets(stage):
    from scripts.qa_frame_check import check
    assert check("베르타", stage=stage) == []


def test_cross_is_r4_ga2_and_fits_window():
    """사용자 12-06 '꼬리가 더 크게 움직이는 걸로' → 다리 꼬기 가2(꼬리 끝 화살촉 고친 판). 꼬리를 크게 흘려도 창(extent) 안."""
    import cv2
    import numpy as np

    from mabinogi_addon.image_io import imread
    from scripts import build_berta_video as bv
    assert bv.CLIPS["cross"][0] == "R4-가2_다리꼬기" and bv.CLIPS["cross2"][0] == "R4_다리꼬기_나"
    anchors = json.loads((DIR / "anchors.json").read_text(encoding="utf-8"))
    half, up = _meta()["extent"]
    for i in range(0, 96, 2):
        im = imread(DIR / f"cross_{i}.webp", cv2.IMREAD_UNCHANGED)
        h, w = im.shape[:2]
        ys, xs = np.nonzero(im[..., 3] > 16)
        ax, ay = anchors.get(f"cross_{i}", (0, 0))
        assert max(abs(xs.max() - w / 2 + ax), abs(xs.min() - w / 2 + ax)) < half and h - ys.min() - ay < up, i


@pytest.mark.skipif(__import__("shutil").which("ffmpeg") is None, reason="ffmpeg 없음(음량 측정)")
def test_berta_voice_loudness_matches_other_packs():
    """사용자 12-06 '베르타만 음량 올리기': 자연스러운 여성 14개가 다른 팩 중앙값(약 -20 LUFS)에 맞고 피크 ≤ -1 dBTP(잘림 없음)."""
    import subprocess

    folder = paths.resource_dir() / "sounds" / "자연스러운 여성"
    files = sorted(folder.glob("*.mp3"))
    assert len(files) == 14
    for f in files:
        err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(f), "-af", "loudnorm=print_format=json",
                              "-f", "null", "-"], capture_output=True, text=True).stderr
        stats = json.loads(err[err.rindex("{"):err.rindex("}") + 1])
        assert -21.0 <= float(stats["input_i"]) <= -19.0, (f.name, stats["input_i"])
        assert float(stats["input_tp"]) <= -1.0, (f.name, stats["input_tp"])


@pytest.mark.parametrize("profile", [P, H], ids=["egg", "hatched"])
@pytest.mark.parametrize("rub", [2.0, 6.0])
def test_petting_loops_forward_and_finishes_the_round(profile, rub):
    """사용자 12-06 '쓰다듬기는 원본으로'(R10-3) → 쓰다듬는 동안 0 → 94 앞으로만 반복(94 → 0 이음), 손 떼면 그 회차를 끊지 않고
    94까지 이어 재생한 뒤 서기(94 = 서 있기 그림). 장 번호는 +2씩만(되감기·건너뛰기 없음)."""
    b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(1), profile=profile)
    b.pos = (1500.0, 900.0)
    b.state = "stand"
    t = 1.0
    while b.state != "pet_in" and t < 5:
        t += 0.02
        b.hover(t, 1500.0 + (40 if int(t * 10) % 2 else -40), True)
        b.tick(t, False)
    assert b.state == "pet_in"
    seq, states = [], []
    end = t + rub
    while t < end or b.state in ("pet_in", "pet_loop", "pet_out"):
        t += 0.02
        if t < end:
            b.hover(t, 1500.0 + (40 if int(t * 10) % 2 else -40), True)
        b.tick(t, False)
        name = b.frame(t)
        if name.startswith("pet_") and (not seq or seq[-1] != int(name.rsplit("_", 1)[1])):
            seq.append(int(name.rsplit("_", 1)[1]))
            states.append(b.state)
        assert t < end + 10
    steps = [(y - x) % 96 for x, y in zip(seq, seq[1:])]
    assert set(steps) == {2}, (seq, steps)                         # 앞으로 한 장씩만(94 → 0 이음 포함)
    assert seq[-1] == 94 and b.state == "stand"
    assert "pet_out" in states and seq.count(0) == 1 + (rub > 4.0)   # 6초면 한 바퀴(4초) 넘게 돌아 0장을 다시 지남


@pytest.mark.parametrize("x, side", [(150.0, 75.0), (2850.0, -75.0)], ids=["left_corner", "right_corner"])
def test_egg_stays_visible_while_sitting_in_corner(app, x, side):
    """QA 12-06: 왼쪽 구석에서 알(몸 오른쪽)이 앉은 그림의 꼬리에 덮임 → 앉기·앉아 있기·일어나기 동안 알을 캐릭터 앞에 그림."""
    import numpy as np

    from mabinogi_addon.ui import pet_window as pw
    b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(1), profile=P)
    w = pw.PetWindow(b, pw.load_frames("베르타", P), "#6B7A2E")
    try:
        b.pos, b.state, b._t0 = (x, 900.0), "sit_loop", 0.0
        b.egg.x, b.egg.visible = x + side, True
        assert w._egg_in_front()
        rect = w.egg_rect()
        assert not rect.isEmpty() and w.egg_inside() and b.floor.left <= b.egg.x <= b.floor.right

        def shot(egg_on):
            b.egg.visible = egg_on
            image = w.grab().toImage().convertToFormat(pw.QImage.Format.Format_ARGB32)
            arr = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4)
            dpr = image.devicePixelRatio()
            x0, y0 = int(rect.left() * dpr), int(rect.top() * dpr)
            x1, y1 = int(rect.right() * dpr), int(rect.bottom() * dpr)
            return arr[y0:y1, x0:x1].astype(int)
        with_egg, without = shot(True), shot(False)
        egg_alpha = (with_egg[..., 3] > 128).sum()
        changed = (np.abs(with_egg - without).sum(-1) > 60).sum()
        assert egg_alpha and changed >= 0.8 * egg_alpha, (changed, egg_alpha)   # 알 거의 전부가 보임(꼬리에 안 덮임)
        b.state = "stand"
        assert not w._egg_in_front()
    finally:
        w.close()


def test_cached_frame_is_not_decoded_again(app):
    """QA 12-06 '렉' — 줄인 장이 캐시에 있으면 원본을 다시 읽지 않음(그때그때 읽는 캐릭터는 원본을 최근 몇 장만 들고 있어 예전엔
    캐시 적중에도 _image가 원본부터 꺼내 매번 디코드)."""
    from mabinogi_addon.ui import pet_window as pw
    frames = pw.load_frames("베르타", P)
    w = pw.PetWindow(_brain(), frames, "#6B7A2E")
    try:
        names = list(br.SMOKE)[:12]
        for name in names:
            w._image(name)
        reads = []
        original = frames._read
        frames._read = lambda name: reads.append(name) or original(name)
        for name in names:
            assert w._image(name) is not None
        assert reads == []
    finally:
        w.close()


@pytest.mark.parametrize("stage, profile", [(0, P), (300, H)])
def test_transform_frames_are_ready_before_release(app, stage, profile):
    """QA 12-06 '연기 첫 그리기 65~87ms/장' → 끄는 동안 백그라운드에서 연기 전부 + 날갯짓 첫 장을 줄여 둠: 놓는 순간 연기 첫 장 _image가
    캐시 적중(디코드 0회), 변신이 끝날 때까지 안 버리고, 끝나면 풀어 보통 캐시(최근 LAZY_KEEP장)로 — 메모리 기준."""
    from concurrent.futures import wait

    from mabinogi_addon.ui import pet_window as pw
    frames = pw.load_frames("베르타", profile, stage=stage)
    b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(1), profile=profile)
    b.pos = (1500.0, 900.0)
    if b.egg is not None:
        b.egg.x = b.pos[0] + b.egg.spot
    w = pw.PetWindow(b, frames, "#6B7A2E")
    try:
        t = _grab(b, 0.0)
        w._warm_step(t)
        assert set(br.SMOKE) <= w._warm and len(w._warm) == len(br.SMOKE) + pw.WARM_WINGS
        wait(list(w._warm_jobs.values()))
        w._warm_step(t)
        assert w._warm <= set(w._scaled)
        for i in range(60):   # 끄는 동안 다른 장을 많이 그려도 미리 읽은 장은 안 버림
            w._image(f"{'hdrag' if stage == 300 else 'drag'}_{i * 2 % 96}")
        assert w._warm <= set(w._scaled)
        warm_mb = sum(w._scaled[n].sizeInBytes() for n in w._warm) / 2 ** 20
        assert warm_mb < 40, warm_mb
        reads = []
        original = frames._read
        frames._read = lambda name: reads.append(name) or original(name)
        b.release(t)
        assert b.state == "fly" and w._image(b.smoke(t + 0.01)) is not None
        for name in dict.fromkeys(b.profile.anims["fly_loop"][0][:pw.WARM_WINGS]):
            w._image(name)
        assert reads == []
        while b.state != "stand" or b.smoke(t) is not None:   # 내려와 바닥에서 펑 → 서기, 연기 끝
            t += 0.05
            b.tick(t, False)
            w._warm_step(t)
            assert t < 60
        w._warm_step(t)
        assert not w._warm and len([n for n in w._scaled if n not in frames.pinned]) <= pw.LAZY_KEEP
    finally:
        w.close()


@pytest.mark.parametrize("stage, profile", [(0, P), (300, H)])
def test_dragon_poofs_when_feet_touch_the_floor(app, stage, profile):
    """사용자 12-06 '꼬리 말고 다리가 바닥에 닿기 직전 변신' → 착지 펑 순간 그때 날갯짓 장의 발 맨 아래가 바닥(±4 화면 px), 꼬리는
    바닥 아래로. 펑 뒤 서기는 바닥에 서고 연기는 착지 자리에 남음(smoke_offset). 창은 wingFeet를 화면 px로 넘김."""
    import cv2

    from mabinogi_addon.image_io import imread
    from mabinogi_addon.ui import pet_window as pw
    from scripts import build_berta_video as bv
    frames = pw.load_frames("베르타", profile, stage=stage)
    b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(1), profile=profile)
    b.pos = (1500.0, 900.0)
    if b.egg is not None:
        b.egg.x = b.pos[0] + b.egg.spot
    w = pw.PetWindow(b, frames, "#6B7A2E")
    try:
        assert b.wing_feet and max(b.wing_feet.values()) > 5
        t = _grab(b, 0.0)
        b.release(t)
        while b.state != "poof":
            t += 0.02
            b.tick(t, False)
            assert t < 60
        name = b.frame(t + 0.01)
        assert name.startswith("wing_") and b.pos[1] <= b.floor.y
        image = imread(frames._paths[name], cv2.IMREAD_UNCHANGED)
        rect = w._rect(name)
        sy = rect.height() / image.shape[0]
        anchor_y = b.pos[1] - (w.height() - w._foot) + rect.top() + (image.shape[0] - frames._anchors[name][1]) * sy
        feet_y = anchor_y + frames.extra["wingFeet"][name] * sy                       # 화면 y(놓는 자리 아래 d)
        assert abs(anchor_y - b.pos[1]) <= 1 and abs(feet_y - b.floor.y) <= 4, (feet_y, b.floor.y)
        # 장마다 잰 발(금 발찌 밑 발가락 끝)과 wingFeet가 맞음(발찌 띠가 꼬리로 이어져 못 잰 장 2장까지는 이웃 값)
        meta = frames.extra["wingFeet"]
        off = []
        for n in meta:
            im = imread(frames._paths[n], cv2.IMREAD_UNCHANGED)
            row = bv.wing_feet(im)
            off.append(None if row is None else abs((row + 1) - (im.shape[0] - frames._anchors[n][1]) - meta[n]))
        assert sum(o is None or o > 6 for o in off) <= 2, off
        tail_y = b.pos[1] - (w.height() - w._foot) + rect.top() + bv.bbox(image)[3] * sy
        lifted = b.floor.y - b.pos[1]
        smoke_y = b.pos[1]
        t = _run(b, t, t + br.SMOKE_SWAP_TIME + 0.05, step=0.02)
        assert b.state == "stand" and b.pos[1] == b.floor.y
        assert b.smoke_offset() == pytest.approx(lifted) and b.pos[1] - b.smoke_offset() == pytest.approx(smoke_y)   # 연기는 제자리
        assert tail_y >= b.floor.y - 4 or lifted > 0
    finally:
        w.close()


def test_pet_frames_are_the_r10_3_set_only():
    """기획 12-06(R10-3 살랑): pet_0 ~ pet_94 짝수 48장만 있고(이전 판 장 번호가 남지 않음) 장마다 앵커가 있음."""
    from scripts import build_berta_video as bv
    assert bv.CLIPS["pet"][0] == "R10-3_쓰다듬기_살랑"
    names = {p.stem for p in DIR.glob("pet_*.webp")}
    assert names == {f"pet_{i}" for i in range(0, 96, 2)}
    anchors = json.loads((DIR / "anchors.json").read_text(encoding="utf-8"))
    assert names <= set(anchors)


def test_card_is_cut_from_the_wider_box():
    """사용자 12-06 '베르타 포트레이트 가슴이 좀 보이게 뒤로' → 기획 BOX (205, 222, 480): 카드 438×547 RGBA."""
    import cv2
    from mabinogi_addon.image_io import imread
    from scripts import build_berta_card as bc
    assert bc.BOX == (205, 222, 480) and bc.SIZE == (438, 547)
    card = imread(DIR / "card.png", cv2.IMREAD_UNCHANGED)
    assert card.shape == (547, 438, 4)


@pytest.mark.parametrize("card", ["card.png", "outfits/knit/card.png"])
def test_card_hair_edge_has_no_grey_halo(card):
    """사용자 12-06 '아직도 머리에 하얀게 남았음'(QA 반려): 어두운 바탕에 합성했을 때 머리카락 바깥 반투명 칸이 밝게 뜨지 않음.
    니트 카드도(12-09). 드레스는 12-07 빌드부터 그림 테두리 선 1칸(회색 61, 합성 밝기 55)이 기준(50.7)을 살짝 넘어 뺌."""
    import cv2
    import numpy as np
    from mabinogi_addon.image_io import imread
    im = imread(DIR / card, cv2.IMREAD_UNCHANGED)
    a = im[..., 3].astype(np.float32) / 255
    bg = np.array([45, 30, 40], np.float32)
    lum = (im[..., :3].astype(np.float32) * a[..., None] + bg * (1 - a[..., None])).mean(2)
    hsv = cv2.cvtColor(np.ascontiguousarray(im[..., :3]), cv2.COLOR_BGR2HSV)
    hair = ((hsv[..., 0] >= 35) & (hsv[..., 0] <= 95) & (hsv[..., 2] < 120) & (a > 0.8)).astype(np.uint8)
    near = cv2.dilate(hair, np.ones((7, 7), np.uint8)) > 0
    halo = (a > 0.02) & (a < 0.85) & near & (lum > bg.mean() + 12)
    assert int(halo.sum()) == 0, np.argwhere(halo)[:10]


# ---- 앉아서 알 쓰다듬기(기획 12-06 R18·R18-2) ------------------------------------------------------------
def test_egg_pet_frames_exist_for_every_set_and_hatched_sits_without_egg():
    """세 알 판(기본·♥100 금감·♥200 빛샘)과 ♥300(R18-0 알 없이 앉기·R18-0-2 일어나기 — 기획 12-07)마다 eggpet_0~94·eggrise_0~94
    짝수 장과 놓는 자리, 세트 반복 구간(eggPetLoop). BERTA_HATCHED도 이 동작을 고름(egg_idle)."""
    from scripts import build_berta_video as bv
    sets = (("", DIR), ("100", DIR / "stages" / "100"), ("200", DIR / "stages" / "200"), ("300", DIR / "stages" / "300"))
    for stage, where in sets:
        anchors = json.loads((where / "anchors.json").read_text(encoding="utf-8"))
        meta = json.loads((where / "frames.json").read_text(encoding="utf-8"))
        assert meta["eggPetLoop"] == list(bv.EGG_PET_LOOP[stage]), stage
        for prefix in ("eggpet", "eggrise"):
            names = {p.stem for p in where.glob(f"{prefix}_*.webp")}
            loop = bv.EGG_PET_LOOP[stage]
            odd = set(range(loop[0], loop[1], loop[2])) if prefix == "eggpet" and len(loop) > 2 else set()
            assert names == {f"{prefix}_{i}" for i in {*range(0, 96, 2), *odd}}, (stage, prefix)
            assert names <= set(anchors), (stage, prefix)
    assert bv.EGG_PET_LOOP["300"] == (66, 94)
    for prof in (P, br.BERTA_HATCHED):
        assert set(br.EGG_PET_STATES) <= set(prof.anims) and prof.egg_idle
        assert prof.next_map["eggpet"] == "eggrise" and prof.next_map["eggrise"] == "stand"


def _set_frames(where, prefix):
    from mabinogi_addon.image_io import imread
    import cv2
    return {i: imread(where / f"{prefix}_{i}.webp", cv2.IMREAD_UNCHANGED) for i in range(0, 96, 2)}


def test_hatched_sit_loop_join_within_limit():
    """♥300 반복 구간 66~94(R18-0 2판) 이음(94 → 66)이 반복 안 이웃 장 차 중앙값의 JOIN_LIMIT(1.5)배 안(저장 그림으로 다시 잼)."""
    from scripts import build_berta_video as bv
    frames = _set_frames(DIR / "stages" / "300", "eggpet")
    join, near = bv.loop_join(frames, *bv.EGG_PET_LOOP["300"])
    assert 0 < join <= bv.JOIN_LIMIT * near, (join, near)


def test_hatched_sit_loop_head_stays_still():
    """사용자 12-07 '알 없을 때 앉아 있기 고개가 너무 심하게 까딱거림'(1판 반복 얼굴 좌우 24·위아래 23px) → R18-0 2판:
    반복 66~94 장을 놓는 자리대로 놓았을 때 머리 위 줄·얼굴 가로 가운데(머리 위 120 저장 px 띠의 알파 가운데) 흔들림이 8 저장 px 이하."""
    import numpy as np
    from scripts import build_berta_video as bv
    where = DIR / "stages" / "300"
    anchors = json.loads((where / "anchors.json").read_text(encoding="utf-8"))
    frames = _set_frames(where, "eggpet")
    start, end = bv.EGG_PET_LOOP["300"]
    tops, mids = [], []
    for i in range(start, end + 1, 2):
        image = frames[i]
        h, w = image.shape[:2]
        ax, ay = anchors[f"eggpet_{i}"]
        rows = np.flatnonzero((image[..., 3] > 128).sum(1) >= 3)
        band = image[rows[0]:rows[0] + 120, :, 3] > 128
        xs = np.nonzero(band)[1]
        tops.append(-h + ay + rows[0])                 # 발 기준 머리 위 줄
        mids.append(-w / 2 + ax + float(xs.mean()))     # 발 기준 얼굴 가로 가운데
    assert max(tops) - min(tops) <= 8 and max(mids) - min(mids) <= 8, (np.ptp(tops), np.ptp(mids))


def test_hatched_rise_feet_stay_on_floor():
    """R18-0-2 48~66장(뒤로 한 발 — 영상에선 발이 서 있기보다 최대 18 영상 px 뜸)을 장마다 내려, 앱이 그리는 발 끝(놓는 자리 기준)이
    서 있기(94장)와 같은 줄 3px 안. 내림 없이 그리면 뜸이 그대로 보임(이 검사가 잡음)."""
    from scripts import build_berta_video as bv
    where = DIR / "stages" / "300"
    anchors = json.loads((where / "anchors.json").read_text(encoding="utf-8"))
    frames = _set_frames(where, "eggrise")

    def feet(i, dy=None):   # 놓는 자리(발) 기준 발 끝 높이(저장 px, 위가 +)
        image = frames[i]
        return image.shape[0] - (anchors[f"eggrise_{i}"][1] if dy is None else dy) - bv.alpha_bottom(image)

    stand = feet(94)
    for i in range(48, 68, 2):
        assert abs(feet(i) - stand) <= 3, (i, feet(i), stand)
    base_dy = anchors["eggrise_0"][1]
    assert max(feet(i, base_dy) - stand for i in range(48, 68, 2)) >= 10   # 내리지 않았다면 뜸


@pytest.mark.parametrize("loop, laps", [((44, 84), 4), ((50, 70), 8), ((58, 94), 4), ((66, 94), 6)])
def test_egg_pet_loop_repeats_whole_cycle_at_least_six_seconds(loop, laps):
    """사용자 '쓰다듬기를 원래보다 좀 더 오래 하고 일어나기' → 반복 구간(시작 ~ 끝−2, 끝 장 ≈ 시작 장)을 합 6초 이상 되는 가장 적은 횟수."""
    start, end = loop
    seq = br.egg_pet_indices(start, end)
    cycle = list(range(start, end, 2))
    assert seq[:start // 2] == tuple(range(0, start, 2)) and seq[-((96 - end) // 2):] == tuple(range(end, 96, 2))
    middle = list(seq[start // 2: len(seq) - (96 - end) // 2])
    assert middle == cycle * laps
    assert laps * len(cycle) * br.B >= br.EGG_PET_MIN - 1e-9 > (laps - 1) * len(cycle) * br.B


def test_cracked_egg_petting_lap_is_as_slow_as_other_sets():
    """사용자 12-07 '금간알은 너무 빠르게 쓰다듬음'(QA 반려): ♥100 반복 한 바퀴 1.5~1.75초(기본 1.67·빛샘 1.50과 비슷 — 전엔 0.83초),
    홀수 장까지 넣어 한 장씩(뚝뚝 끊기지 않게), 합 ≥ 6초, 앉기·끝 장은 1/12초, 이음(71→49)은 한 장 차 중앙값 × JOIN_LIMIT 안."""
    from scripts import build_berta_video as bv
    loop = bv.EGG_PET_LOOP["100"]
    start, end, step, lap = loop
    cycle = list(range(start, end, step))
    assert 1.5 <= lap <= 1.75 and cycle == list(range(49, 72))
    seq, times = br.egg_pet_indices(*loop), br.egg_pet_times(*loop)
    assert len(seq) == len(times)
    laps = len(seq[len(range(0, start, 2)):len(seq) - len(range(end, 96, 2))]) // len(cycle)
    assert seq == (*range(0, 49, 2), *cycle * laps, *range(72, 96, 2))
    lap_time = sum(times[len(range(0, start, 2)):][:len(cycle)])
    assert lap_time == pytest.approx(lap) and lap_time * laps >= br.EGG_PET_MIN > lap_time * (laps - 1)
    assert set(times[:len(range(0, start, 2))]) == {br.B} and set(times[-len(range(72, 96, 2)):]) == {br.B}
    for other in ("", "200"):   # 다른 알 판 한 바퀴
        s, e = bv.EGG_PET_LOOP[other]
        assert 1.5 <= len(range(s, e, 2)) * br.B <= 1.75
    frames = _set_frames(DIR / "stages" / "100", "eggpet") | {i: _img(DIR / "stages" / "100" / f"eggpet_{i}.webp") for i in cycle}
    join, near = bv.loop_join(frames, start, end, step)
    assert join <= bv.JOIN_LIMIT * near, (join, near)
    b = _egg_pet_brain()
    b.egg_pet_loop = loop
    names, ts, _l = b._anim("eggpet")
    assert names[len(range(0, start, 2))] == "eggpet_49" and ts == times


def _img(path):
    from mabinogi_addon.image_io import imread
    import cv2
    return imread(path, cv2.IMREAD_UNCHANGED)


def test_build_stops_when_loop_join_jumps(monkeypatch):
    """반복 이음(끝 → 시작)이 이웃 장 차의 1.5배를 넘으면 빌드가 멈춤(기획 12-06). loop_join은 끝 장만 다르면 이음 차가 큼."""
    import numpy as np
    from scripts import build_berta_video as bv
    plain = np.zeros((20, 20, 4), np.uint8)
    odd = plain.copy()
    odd[..., :3], odd[..., 3] = 200, 255
    join, near = bv.loop_join([odd if i == 84 else plain for i in range(96)], 44, 84)
    assert near == 0.0 and join > 0
    monkeypatch.setattr(bv, "read_video", lambda folder, name="결과.mp4": [np.zeros((20, 20, 3), np.uint8)] * 96)
    body = plain.copy()
    body[5:15, 5:15] = 120, 120, 120, 255
    monkeypatch.setattr(bv, "key", lambda f: body)
    monkeypatch.setattr(bv, "loop_join", lambda frames, s, e, step=2: (1.6, 1.0))
    with pytest.raises(AssertionError, match="반복 이음"):
        bv.egg_idle("", {}, {})
    monkeypatch.setattr(bv, "loop_join", lambda frames, s, e, step=2: (1.4, 1.0))
    made, anchors = {}, {}
    assert bv.egg_idle("200", made, anchors) == [58, 94] and len(made) == 96 and set(made) == set(anchors)
    made, anchors = {}, {}
    assert bv.egg_idle("100", made, anchors) == [49, 72, 1, 1.75] and len(made) == 96 + 12 and set(made) == set(anchors)
    assert {f"eggpet_{i}" for i in range(49, 72, 2)} <= set(made) and "eggrise_49" not in made


def _egg_pet_brain(profile=P):
    b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(2), profile=profile)
    b.pos = (1500.0, 900.0)
    b.state = "stand"
    return b


def test_egg_hops_to_video_spot_then_sits_pets_rises_and_egg_returns():
    """흐름: 알이 발치 오른쪽(영상 알 자리)으로 통통 와서 오른쪽 보고 멈춤 → 앉기·쓰다듬기(반복 합 ≥ 6초, 영상 속 알 — 따라다니는
    알 숨김) → 일어나기(R18-2) → 서기, 따라다니는 알은 그 자리에 다시 보임. 걷지 않음."""
    b = _egg_pet_brain()
    egg = b.egg
    egg.x, egg.facing_left = b.pos[0] - 80.0, True
    t = 1.0
    b.tick(t, False)
    b._start_egg_pet(t)
    assert b.state == "eggpet_go"
    log = []
    while b.state != "stand" and t < 40:
        t += 0.05
        b.tick(t, False)
        log.append((round(t, 2), b.state, b.frame(t), egg.visible, egg.x, egg.state, egg.facing_left))
    states = [s for _t, s, *_ in log]
    assert b.state == "stand" and b.pos == (1500.0, 900.0)
    go = [x for x in log if x[1] == "eggpet_go"]
    assert any(x[5] in ("hop", "land") for x in go)                     # 통통 뛰어 옴
    first = next(x for x in log if x[1] == "eggpet")
    before = log[log.index(first) - 1]
    assert before[4] == pytest.approx(b.pos[0] + egg.spot) and before[5] == "stop" and before[6] is False   # 자리에 멈춰 오른쪽
    sitting = [x for x in log if x[1] in ("eggpet", "eggrise")]
    assert sitting and not any(x[3] for x in sitting)                    # 영상 속 알 — 따라다니는 알 숨김
    pet_time = sum(1 for x in log if x[1] == "eggpet") * 0.05
    total = sum(b._anim("eggpet")[1])
    assert pet_time == pytest.approx(total, abs=0.1) and total >= br.EGG_PET_MIN
    assert [s for s in dict.fromkeys(states)] == ["eggpet_go", "eggpet", "eggrise", "stand"]
    assert "walk" not in states
    t += 0.05
    b.tick(t, False)
    assert egg.visible and egg.x == pytest.approx(b.pos[0] + egg.spot)   # 일어나면 그 자리에 다시


def test_egg_already_at_spot_sits_at_once():
    b = _egg_pet_brain()
    b.egg.x = b.pos[0] + b.egg.spot + 8.0
    b.egg.facing_left = True
    b._start_egg_pet(1.0)
    assert b.state == "eggpet" and b.egg.x == b.pos[0] + b.egg.spot and b.egg.facing_left is False


def test_egg_pet_uses_set_loop_and_is_picked_only_when_egg_spot_fits():
    """창이 세트 frames.json eggPetLoop를 넣으면 그 구간(♥200 58~94). 대기 고르기 후보: 알 판은 알이 보이고 알 자리가 화면 안일 때만."""
    b = _egg_pet_brain()
    b.egg_pet_loop = (58, 94)
    names = b._anim("eggpet")[0]
    assert names[:29] == tuple(f"eggpet_{i}" for i in range(0, 58, 2)) and names[-1] == "eggpet_94"
    assert list(names).count("eggpet_58") == 4
    assert b._egg_idle_ok()
    picked = set()
    for seed in range(40):
        c = _egg_pet_brain()
        c.rng = random.Random(seed)
        c.egg.x = c.pos[0] + c.egg.spot
        c._pick_idle(1.0)
        picked.add(c.state)
    assert {"eggpet", "cross", "cross2", "stretch"} <= picked
    c = _egg_pet_brain()
    c.egg.visible = False
    assert not c._egg_idle_ok()
    c = _egg_pet_brain()
    c.pos = (c.floor.right - 100.0, c.floor.y)
    assert not c._egg_idle_ok()


def _hatched_brain(seed=2):
    b = _egg_pet_brain(br.BERTA_HATCHED)
    b.rng = random.Random(seed)
    b.egg.holds, b.egg.kind = False, "baby"   # 앱 ♥300 세트(pet_window — holdsEgg false, baby 그림)
    b.egg.x = b.pos[0] - 300.0                # 새끼 용이 멀리 있어도
    return b


def test_hatched_sits_at_once_loops_rises_and_baby_stays():
    """♥300(기획 12-07): 대기 후보에 앉아 쉬기 — 알 기다림(eggpet_go) 없이 바로 앉기 → 살랑 반복(합 ≥ 6초, 구간 66~94 — R18-0 2판) → 일어나기 → 서기.
    새끼 용은 그동안 계속 보이고 떠다님, 걷지 않음."""
    b = _hatched_brain()
    b.egg_pet_loop = (66, 94)
    assert b._egg_idle_ok()
    picked = set()
    for seed in range(60):
        c = _hatched_brain(seed)
        c._pick_idle(1.0)
        picked.add(c.state)
    assert "eggpet" in picked and "eggpet_go" not in picked
    t = 1.0
    b.tick(t, False)
    b._start_egg_pet(t)
    assert b.state == "eggpet"
    log = []
    while b.state != "stand" and t < 40:
        t += 0.05
        b.tick(t, False)
        log.append((b.state, b.frame(t), b.egg.visible))
    states = [s for s, *_ in log]
    assert [s for s in dict.fromkeys(states)] == ["eggpet", "eggrise", "stand"] and b.pos == (1500.0, 900.0)
    assert all(v for *_x, v in log)   # 새끼 용 숨기지 않음
    names = b._anim("eggpet")[0]
    assert list(names).count("eggpet_66") == 6 and names[-1] == "eggpet_94"
    pet_time = states.count("eggpet") * 0.05
    assert pet_time == pytest.approx(sum(b._anim("eggpet")[1]), abs=0.1) and pet_time >= br.EGG_PET_MIN


def test_window_reads_egg_pet_loop_of_stage_set(app):
    from mabinogi_addon.ui import pet_window as pw
    for stage, loop in ((0, (44, 84)), (100, (49, 72, 1, 1.75)), (150, (49, 72, 1, 1.75)), (200, (58, 94)), (300, (66, 94))):
        b = _brain()
        w = pw.PetWindow(b, pw.load_frames("베르타", P, stage=stage), "#6B7A2E")
        try:
            assert b.egg_pet_loop == loop, stage
            assert all(n in w.frames for n in b._anim("eggpet")[0]) and "eggrise_94" in w.frames
        finally:
            w.close()


# ---- 재채기(R19 — 사용자 12-06 '에취! 하는데 가린 손 양옆으로 불꽃이 펑') ------------------------------------
def test_sneeze_is_rare_motion_in_every_set_with_fire_pieces(app):
    """드문 기본 동작(Starline처럼 게임 밖 서 있기 3~6분에 한 번, 1바퀴, 말풍선 없음) — ♥300 프로필도. 그림은 원본 한 벌을
    모든 알 단계 세트가 씀(세트에 없는 장은 원본). 손 양옆 불꽃(주황 조각)이 빌드에서 남음."""
    import cv2
    import numpy as np
    from mabinogi_addon.image_io import imread
    from mabinogi_addon.ui import pet_window as pw
    for profile in (P, br.BERTA_HATCHED):
        assert profile.rare_extra == "sneeze" and profile.rare_say is None and profile.next_map["sneeze"] == "stand"
        assert profile.anims["sneeze"][0] == tuple(f"sneeze_{i}" for i in range(0, 96, 2)) and not profile.anims["sneeze"][2]
    assert {p.stem for p in DIR.glob("sneeze_*.webp")} == {f"sneeze_{i}" for i in range(0, 96, 2)}
    for stage in (0, 100, 150, 300):
        profile = br.BERTA_HATCHED if stage >= 300 else P
        frames = pw.load_frames("베르타", profile, stage=stage)
        assert all(f"sneeze_{i}" in frames for i in range(0, 96, 2)), stage
    fire = 0
    for i in range(34, 50, 2):
        image = imread(DIR / f"sneeze_{i}.webp", cv2.IMREAD_UNCHANGED)
        hsv = cv2.cvtColor(np.ascontiguousarray(image[..., :3]), cv2.COLOR_BGR2HSV)
        fire = max(fire, int(((image[..., 3] > 128) & (hsv[..., 0] >= 5) & (hsv[..., 0] <= 22)
                              & (hsv[..., 1] > 150) & (hsv[..., 2] > 200)).sum()))
    assert fire > 0


def test_sneeze_plays_once_while_standing_then_stands():
    b = _brain()
    b._next_walk = b._next_extra = 1e9
    b._next_rare, b._next_idle = 1.0, 1e9   # 혼잣말 차례가 가까우면 드문 동작을 미룸(RARE_DEFER)
    t, states, says = 0.5, [], []
    while t < 12 and not ("sneeze" in states and b.state != "sneeze"):
        t += 0.05
        says += [e for e in b.tick(t, False) if e[0] == "say" and e[1] == "sneeze"]
        states.append(b.state)
    assert "sneeze" in states and b.state == "stand" and not says   # 한 바퀴 뒤 서기(걷기는 그 뒤 차례)
    run = sum(1 for s in states if s == "sneeze") * 0.05
    assert run == pytest.approx(48 * br.B, abs=0.1)


# ---- 알 누르기·쓰다듬기(사용자 12-08, 8-6절) ----------------------------------------------------------
def _rub(egg, t0, x0, width=30, turns=8, step=0.1):
    events, t, x = [], t0, x0
    for i in range(turns * 2):
        x = x0 + (width if i % 2 == 0 else 0)
        t += step
        events += egg.rub(t, x)
    return events, t


def test_egg_poke_wobbles_and_rub_sways_then_done():
    from mabinogi_addon.character import egg as eg
    e = eg.Egg(x=100.0)
    assert e.poke(10.0) and e.tilt(10.1) != 0 and e.tilt(10.01 + eg.WOBBLE_TIME) == 0   # 누르기 → 톡톡 한 번
    events, t = _rub(e, 20.0, 100.0, turns=3)
    assert events == [] and e.petting(t) and e.tilt(t + 0.4) != 0                     # 문지르는 동안 살랑
    done = []
    while t < 20.0 + eg.EGG_PET_TIME + 2 and not done:
        t += 0.1
        done = e.rub(t, 100.0 + (15 if int(t * 10) % 2 else 0))
    assert done == [("egg_pet_done",)] and not e.petting(t + 0.01)                     # 끝까지 → 칸 하나 + 톡톡
    e2 = eg.Egg(x=0.0)
    _, t = _rub(e2, 0.0, 0.0, turns=3)
    assert e2.petting(t) and not e2.petting(t + eg.EGG_RUB_STOP + 0.1)                 # 손 떼면 끝까지 아님
    assert e2.rub(t + 5, 0.0) == [] and not e2.petting(t + 5)
    for hidden in ({"visible": False}, {"kind": "baby"}):                               # 숨김·부화 뒤엔 없음
        e3 = eg.Egg(x=0.0, **hidden)
        assert not e3.poke(1.0) and _rub(e3, 0.0, 0.0)[0] == [] and e3.tilt(0.5) == 0


def test_window_egg_press_pokes_without_drag_and_hover_rub_emits(app):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from mabinogi_addon.ui import pet_window as pw
    b = _brain()
    w = pw.PetWindow(b, pw.load_frames("베르타", P), "#6B7A2E")
    clock = [50.0]
    w._clock = lambda: clock[0]
    got = []
    w.events.connect(got.extend)
    try:
        b.egg.x = b.pos[0] + b.egg.spot
        w.step()
        rect = w.egg_rect()
        center = rect.center()
        assert w._on_egg(center) and not w._on_figure(center)

        def ev(kind, pos, buttons):
            g = w.mapToGlobal(pos.toPoint())
            button = Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton
            return QMouseEvent(kind, pos, QPointF(g), button, buttons, Qt.KeyboardModifier.NoModifier)
        state, pos0 = b.state, tuple(b.pos)
        w.mousePressEvent(ev(QEvent.Type.MouseButtonPress, center, Qt.MouseButton.LeftButton))
        assert w._egg_hold and b.egg.tilt(clock[0] + 0.1) != 0
        w.mouseMoveEvent(ev(QEvent.Type.MouseMove, center + QPointF(80, -60), Qt.MouseButton.LeftButton))
        w.mouseReleaseEvent(ev(QEvent.Type.MouseButtonRelease, center + QPointF(80, -60), Qt.MouseButton.NoButton))
        assert b.state == state and tuple(b.pos) == pos0 and not w._egg_hold                # 끌기 안 됨
        assert all(e[0] not in ("drag_start", "click", "poke") for e in got)
        for i in range(80):
            clock[0] += 0.08
            dx = 8 if i % 2 == 0 else -8
            w.mouseMoveEvent(ev(QEvent.Type.MouseMove, center + QPointF(dx, 0), Qt.MouseButton.NoButton))
        assert ("egg_pet_done",) in got and not any(e[0] in ("pet_done", "doze_pet") for e in got)
        b.egg.visible = False
        assert not w._on_egg(center)
    finally:
        w.close()



def test_knit_card_has_base_face_and_no_grey_dots_in_hair():
    """기획 12-10 R24(사용자 '좋아'): 니트 카드 = 기본 전신 얼굴을 붙인 원본 + 머리 둘레·가닥 틈 회색 점 지움(clean_hair, 니트만).
    다시 돌려도 지울 칸 0, 드레스 카드는 바이트 그대로(이번에 손대지 않음)."""
    import hashlib

    import cv2

    from mabinogi_addon.image_io import imread
    from scripts.build_outfit_cards import clean_hair
    knit = imread(DIR / "outfits" / "knit" / "card.png", cv2.IMREAD_UNCHANGED)
    _out, edge, hole = clean_hair(knit)
    assert (edge, hole) == (0, 0)
    gold = (DIR / "outfits" / "gold_gown" / "card.png").read_bytes()
    assert hashlib.sha256(gold).hexdigest() == "5d2b35e00820296c2658a95bd3d90797f1c369e03f42df29b131c1db1dadc8c8"


def test_knit_card_horn_chain_has_no_pale_gaps():
    """기획 12-10 R24 사슬 자르기(사용자 '훨씬 낫다 좋아'): 뿔 사슬 다발(카드 y 30~70, x 375~395)에 회색 배경 흰 칸이 없음
    (채도<30·밝기≥180·알파≥128 — 자르기 전 판 5칸)."""
    import cv2
    import numpy as np

    from mabinogi_addon.image_io import imread
    im = imread(DIR / "outfits" / "knit" / "card.png", cv2.IMREAD_UNCHANGED)
    hsv = cv2.cvtColor(np.ascontiguousarray(im[..., :3]), cv2.COLOR_BGR2HSV)
    pale = (hsv[..., 1] < 30) & (hsv[..., 2] >= 180) & (im[..., 3] >= 128)
    assert int(pale[30:70, 375:395].sum()) == 0


def test_chain_cut_only_touches_pale_cells_by_the_horn_jewel():
    """chain_cut은 뿔 보석(큰 빨강 중 가장 위) 둘레 상자 안·금 사슬 곁·바탕 가까운 밝은 무채색 칸만 투명 쪽으로 —
    상자 밖 같은 칸, 아래 보석(목걸이) 곁 칸은 그대로."""
    import numpy as np

    from scripts.build_outfit_cards import chain_cut
    im = np.zeros((900, 900, 4), np.uint8)
    def put(y, x, h, w, bgr):
        im[y:y + h, x:x + w, :3] = bgr
        im[y:y + h, x:x + w, 3] = 255
    put(100, 300, 20, 20, (20, 20, 220))        # 뿔 보석(위)
    put(700, 300, 20, 20, (20, 20, 220))        # 목걸이 보석(아래, 같은 크기)
    for y0 in (140, 740):                       # 보석 아래 금 사슬 + 사이 회색 틈
        put(y0, 330, 40, 3, (40, 170, 220))
        put(y0, 336, 40, 3, (40, 170, 220))
        put(y0, 333, 40, 3, (200, 200, 200))
    put(140, 600, 40, 3, (40, 170, 220))        # 상자 밖 사슬
    put(140, 603, 40, 3, (200, 200, 200))
    out, n = chain_cut(im)
    assert n > 0 and (out[150:170, 333:336, 3] < 255).all()
    assert (out[750:770, 333:336, 3] == 255).all() and (out[150:170, 603:606, 3] == 255).all()
    assert (out[..., :3] == im[..., :3]).all()   # 색은 그대로, 알파만


def test_walk_loop_has_no_jump():
    """R3-2 걷기 원본 컷(56장에서 걸음 중간에 처음 자세로 되감김 — QA·사용자 12-20)을 뺐는지: 걷기 장 순서대로 이웃 장
    차(RGBA 평균 절대차)와 마지막 → 처음 이음이 모두 15 미만(옛 54 → 56은 19.9, 보통 이웃 6~13)."""
    import cv2
    import numpy as np

    from mabinogi_addon.image_io import imread
    names = P.anims["walk"][0]
    frames = [imread(DIR / f"{n}.webp", cv2.IMREAD_UNCHANGED).astype(np.float32) for n in names]
    diffs = [float(np.abs(a - b).mean()) for a, b in zip(frames, frames[1:] + frames[:1])]
    assert max(diffs) < 15, list(zip(names, (round(d, 1) for d in diffs)))
    assert names == tuple(f"walk_{i}" for i in br.BERTA_WALK) and "walk_56" in names and "walk_54" not in names
