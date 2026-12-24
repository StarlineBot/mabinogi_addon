"""다래 영상판(기획 11-28 — docs/status.md '다래 영상판 원본크기·DEV 넘김'): 원본크기 30장 0.1초, 그리기 배율은 Starline과 같음,
착장(프릴 잠옷·하얀 오프숄더)도 같은 장 이름의 영상판 한 벌."""
from __future__ import annotations

import itertools
import os
import random
from pathlib import Path

import cv2
import numpy as np
import pytest

from mabinogi_addon import image_io
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import motions as mo

CHARS = Path(__file__).resolve().parents[1] / "src/mabinogi_addon/assets/characters"
DA = CHARS / "다래"
DB = br.DARE


def _read(folder, name):
    image = image_io.imread(CHARS / folder / f"{name}.webp", cv2.IMREAD_UNCHANGED)
    assert image is not None, name
    return image


def _alpha_h(image) -> int:
    rows = np.nonzero((image[..., 3] > 128).any(1))[0]
    return int(rows[-1] - rows[0])


def _used():
    names = {n for frames, _t, _l in DB.anims.values() for n in frames}
    return names | {n for m in mo.of("다래") for n in m.names()}


def _app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_every_used_frame_exists_and_nothing_extra():
    """매핑의 모든 장이 WebP로 있고(장 누락 0), 앱 폴더엔 쓰는 장 + 카드·테두리만(예전 기본 옷 PNG 없음)."""
    on_disk = {p.stem for p in DA.glob("*.webp")}
    assert {p.stem for p in DA.glob("*.png")} == {"card", "frame"}
    assert _used() == on_disk, (sorted(_used() - on_disk)[:5], sorted(on_disk - _used())[:5])


def test_mapping_matches_plan_table():
    """기획 장 매핑 표(11-28)."""
    def idx(state):
        return [int(n.rsplit("_", 1)[1]) for n in DB.anims[state][0]]
    assert idx("stand") == list(range(30)) and idx("walk") == list(range(12, 28))
    assert idx("surprise") == idx("alert") == list(range(30))
    assert idx("pet_in") == [0, 1, 2, 3] and idx("pet_out") == list(range(22, 30))
    assert idx("pet_loop") == [*range(4, 22), *range(20, 4, -1)]   # 4→21→5 왕복
    assert idx("drag_in") == list(range(14)) and idx("drag") == list(range(14, 34))   # D17 새 끌기(11-30): 들려 올라감 한 번 → 매달림 반복
    assert DB.anims["fall"][0] == ("land_8",) and idx("land") == list(range(9, 40))   # D18 새 착지(11-30, 40장)
    assert idx("crouch") == list(range(21)) and idx("sit_loop") == list(range(21, 28))
    assert idx("sleep_down") == list(range(20)) and idx("sleep_loop") == list(range(20, 28))
    assert DB.anims["sleep_up"][0][0].startswith("sleepup_") and idx("sleep_up") == list(range(30))
    for state in ("nod", "fidget", "stretch", "candy"):   # 서 있기 대기 넷(기획 12-08 — 40장, 첫·끝 = 서기)
        assert idx(state) == list(range(40)) and DB.anims[state][2] is False and DB.next_map[state] == "stand", state
    assert idx("wake") == idx("rise") == list(range(30))   # 일어나기도 졸다 깨어 일어남(기획 11-28 — 20~29는 자세가 툭 바뀜)
    for state, (frames, times, _loop) in DB.anims.items():
        if state not in ("fall", "sit_notice", "talk", "talk_end"):
            assert set(times) == {0.1}, state
    sheep, bubbles = mo.of("다래")[:2]   # 25·75(♥100·125·150은 test_affinity_deep)
    assert (sheep.count, sheep.frame, dict(sheep.hold), sheep.loop) == (30, 0.1, {15: 1.0}, None)
    assert (bubbles.count, bubbles.frame, bubbles.loop) == (30, 0.1, None)


def test_draw_scale_same_as_starline_and_height_is_0787():
    """화면 px/저장 px = Starline과 같음(190 × 1.15 / 524), 그래서 다래 서기 키 ≈ Starline × 0.787(±2%) — 따로 줄이거나 키우지 않음."""
    import json
    stand_h = json.loads((DA / "frames.json").read_text(encoding="utf-8"))["standH"]
    sl_h = json.loads((CHARS / "Starline" / "frames.json").read_text(encoding="utf-8"))["standH"]
    assert stand_h == br.DARE_STAND_H == 412
    # 깨기·일어나기(7_깨기)만 0.98로 그림 — 앉은 자세에서 원본이 졸기보다 약 3.5% 크게 찍힘(기획 11-28, 그림 파일은 그대로)
    scale = json.loads((DA / "frames.json").read_text(encoding="utf-8"))["drawScale"]
    assert {k: v for k, v in scale.items() if "_" not in k} == {"wake": 0.98, "walk": 0.965}   # 장별 키는 이음 맞춤(12-10)
    assert abs(br.FIGURE_H / stand_h * DB.scale - br.FIGURE_H / sl_h * br.STARLINE_SCALE) < 1e-3 * br.FIGURE_H / sl_h
    ratio = _alpha_h(_read("다래", "stand_0")) / _alpha_h(_read("Starline", "stand_0"))
    assert abs(ratio / 0.787 - 1) <= 0.02, ratio
    drawn = br.FIGURE_H / stand_h * DB.scale * _alpha_h(_read("다래", "stand_0"))
    assert 168 <= drawn <= 176   # dpr1 키 약 172px(Starline 약 218)


def test_action_edges_keep_height_and_head_with_stand():
    """서기 ↔ 각 동작 첫·끝 장(기준 장): 앱이 그리는 키 ±3%·머리 실루엣 ±3%."""
    from scripts.silhouette import best_scale

    def head(image):
        ys, xs = np.nonzero(image[..., 3] > 128)
        tight = image[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        return tight[:round(tight.shape[0] * 0.35)]

    stand = _read("다래", "stand_0")
    for name in ("surprise_0", "surprise_29", "pet_0", "pet_29", "drag_0", "land_39", "crouch_0", "sleepup_29",
                 "wake_29", "motion_sheep_doll_0", "motion_sheep_doll_29", "motion_bubbles_0", "motion_bubbles_29",
                 "nod_0", "nod_39", "fidget_0", "fidget_39", "stretch_0", "stretch_39", "candy_0", "candy_39",
                 "talk_base_0"):
        other = _read("다래", name)
        assert abs(_alpha_h(other) / _alpha_h(stand) - 1) <= 0.03, name
        assert abs(best_scale(head(stand), head(other), 0.85, 1.15, 31) - 1) <= 0.03, name


def test_anchors_put_reference_frames_on_stand_feet():
    """동작 상자째 놓고, 기준 장 발 바닥·가운데가 서기와 같은 자리(빌드가 잰 오프셋, 저장 px 2 안)."""
    import json

    from scripts.qa_frame_check import shape
    anchors = json.loads((DA / "anchors.json").read_text(encoding="utf-8"))
    ref = shape(_read("다래", "stand_0"), (0, 0))
    for name in ("surprise_0", "pet_0", "drag_0", "land_39", "crouch_0", "sleepup_29", "wake_29", "talk_base_0",
                 "motion_sheep_doll_0", "motion_bubbles_0", "nod_0", "fidget_0", "stretch_0", "candy_0"):
        got = shape(_read("다래", name), tuple(anchors.get(name, (0, 0))))
        assert abs(got.foot_y - ref.foot_y) <= 1 and abs(got.foot_x - ref.foot_x) <= 1, (name, got.foot_y, got.foot_x)
    # 서 있기 대기 넷 끝 장(기획 12-08 — 서기로 돌아가는 장): 기본·프릴 모두 발 2 저장 px 안(졸다 깸 끝 1.5 ≈ 화면 0.6px)
    for folder in (DA, DA / "outfits" / "frill_pajama", DA / "outfits" / "white_offshoulder"):
        table = json.loads((folder / "anchors.json").read_text(encoding="utf-8"))
        base = shape(image_io.imread(folder / "stand_0.webp", cv2.IMREAD_UNCHANGED), (0, 0))
        for name in ("nod_39", "fidget_39", "stretch_39", "candy_39"):
            got = shape(image_io.imread(folder / f"{name}.webp", cv2.IMREAD_UNCHANGED), tuple(table[name]))
            assert abs(got.foot_y - base.foot_y) <= 1 and abs(got.foot_x - base.foot_x) <= 2, (folder.name, name)
    assert len({tuple(anchors[f"pet_{i}"]) for i in range(30)}) == 1   # 같은 동작은 한 오프셋(장마다 다시 맞추지 않음)



def test_idle_motions_seam_on_stand_by_body():
    """서 있기 대기 넷 첫·끝 장이 서기와 윗몸(머리·후광·몸통) 기준 가로 2 저장 px 안(화면 ≈0.8px) — 기본·프릴·오프숄더 모두.

    발 띠 잼은 치마 밑단에 속을 수 있음(12-09 QA 반려 — 프릴 기지개 첫 장이 서기에서 6.5 저장 px 툭 옆으로).
    """
    import json

    from scripts.build_dare_video import body_dx
    for folder in (DA, DA / "outfits" / "frill_pajama", DA / "outfits" / "white_offshoulder"):
        table = json.loads((folder / "anchors.json").read_text(encoding="utf-8"))
        stand = image_io.imread(folder / "stand_0.webp", cv2.IMREAD_UNCHANGED)
        for prefix in ("nod", "fidget", "stretch", "candy"):
            for name in (f"{prefix}_0", f"{prefix}_39"):
                image = image_io.imread(folder / f"{name}.webp", cv2.IMREAD_UNCHANGED)
                dx = body_dx(image, tuple(table.get(name, (0, 0))), stand)
                assert abs(dx) <= 2, (folder.name, name, round(dx, 1))


def test_offshoulder_stand_motions_start_on_stand_by_body():
    """오프셋숄더 서기에서 바로 나가는 동작(쓰다듬기·비눗방울·양 인형·놀람)도 윗몸 기준 2 저장 px 안(12-10 QA 반려 — −1.7~−3.2 px).
    놀람은 끝 포즈가 서기가 아니라 첫 장만."""
    import json

    from scripts.build_dare_video import body_dx
    folder = DA / "outfits" / "white_offshoulder"
    table = json.loads((folder / "anchors.json").read_text(encoding="utf-8"))
    stand = image_io.imread(folder / "stand_0.webp", cv2.IMREAD_UNCHANGED)
    for prefix, ends in (("pet", (0, 29)), ("motion_bubbles", (0, 29)), ("motion_sheep_doll", (0, 29)), ("surprise", (0,))):
        for i in ends:
            name = f"{prefix}_{i}"
            image = image_io.imread(folder / f"{name}.webp", cv2.IMREAD_UNCHANGED)
            dx = body_dx(image, tuple(table.get(name, (0, 0))), stand)
            assert abs(dx) <= 2, (name, round(dx, 1))

def test_talk_mouth_only_frames_keep_one_body():
    """말하기는 Starline 방식 — 입 다문 0번 몸에 25·26번 입만(입 둘레 밖은 픽셀 그대로)."""
    base = _read("다래", "talk_base_0")
    for key in ("m1", "m2"):
        other = _read("다래", f"talk_{key}_0")
        diff = (np.abs(other.astype(int) - base.astype(int)).max(-1) > 0) & ((base[..., 3] > 0) | (other[..., 3] > 0))
        ys, xs = np.nonzero(diff)
        assert diff.any() and ys.min() >= 194 and ys.max() < 218 and xs.min() >= 146 and xs.max() < 178, key


def _video(**kw):
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), profile=DB, **kw)
    b.pos = (300.0, 700.0)
    return b


def _run(b, t, seconds, front, step=0.05):
    seen = []
    end = t + seconds
    while t < end:
        t += step
        b.tick(t, front)
        seen.append(b.state)
    return t, seen


def test_corner_dozes_click_wakes_then_sits_again_and_game_end_rises():
    """구석: 웅크리기 0~20 → 졸기 21~27 반복(Zzz) → 클릭 = 깨기 0~29 → 서기 → (게임 중) 다시 웅크림. 게임 끝 = 일어나기."""
    b = _video(corner=(900.0, 700.0))
    t, seen = _run(b, 0, 20, True)
    assert "crouch" in seen and b.state == "sit_loop" and b.zzz()
    x, y = b.pos
    b.press(t, x, y - 60)
    assert ("say", "click_sleep") in b.release(t) and b.state == "wake"
    t, seen = _run(b, t, 6, True)
    n = seen.count("wake")
    assert 58 <= n <= 60 and seen[n] in ("stand", "crouch") and b.state in ("crouch", "sit_loop")   # 3초 깨기 → 서자마자 다시 웅크림
    t, seen = _run(b, t, 3, True)
    t, seen = _run(b, t, 6, False)   # 1.5초 뒤 게임 밖 → 일어나기 3초 → 서기
    assert "rise" in seen and seen[seen.index("rise") - 1] == "sit_loop" and "stand" in seen


def test_lying_down_wakes_standing_then_crouches_again_in_game():
    """엎드려 자기: 졸기 중 3~6분마다 엎드림 0~19 → 숨쉬기 20~27 → 엎드려 깨기 7B(일어나 섬) → 게임 중이면 다시 웅크려 졸기,
    게임이 끝나면 엎드려 깨기 → 서기(예전 '앉은 뒤 일어나기' 없음)."""
    b = _video(corner=(900.0, 700.0))
    t, seen = 0.0, []
    while t < 900 and "sleep_up" not in seen:
        t, more = _run(b, t, 1.0, True, step=0.25)
        seen += more
    assert "sleep_down" in seen and "sleep_loop" in seen
    t, more = _run(b, t, 6, True)
    after = seen[seen.index("sleep_up"):] + more
    assert "crouch" in after and b.state in ("crouch", "sit_loop")
    c = _video(corner=(900.0, 700.0))
    t = 0.0
    while c.state != "sleep_loop":
        t += 0.25
        c.tick(t, True)
    t, seen = _run(c, t, 6, False)
    assert "sleep_up" in seen and seen[seen.index("sleep_up") - 1] == "sleep_loop" and "stand" in seen and "rise" not in seen


def test_no_sheet_outfit_left_and_offshoulder_quest_opens():
    """다래 착장은 모두 영상판(프릴 잠옷 11-30·하얀 오프숄더 12-10, 기획 D27) — 시트 그림을 입는 옷 없음, 영상판 프로필.
    ♥150 퀘스트(옷 white_offshoulder)는 영상판 옷(frames.json standH + card.png)이 생겨 열림."""
    _app()
    from mabinogi_addon import paths
    from mabinogi_addon.character import affinity as aff
    from mabinogi_addon.character import quests
    from mabinogi_addon.ui import pet_window as pw

    assert br.profile_for("다래") is DB and br.profile_for("이안", True) is br.IAN_SHEET and br.profile_for("이안") is br.IAN
    for folder in (paths.resource_dir() / "characters" / "다래" / "outfits").iterdir():
        assert pw.video_outfit("다래", folder.name) and not pw.dressed("다래", folder.name), folder.name
    quest = quests.of("다래", 150)
    assert quest is not None and quest.outfit == "white_offshoulder" and quests.ready("다래", quest)
    b = aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3})
    assert quests.state(b, "다래") == "offer" and quests.card_text(b, "다래", "다래") == "새 이야기가 있어요 — 화면의 캐릭터를 눌러 보세요"


@pytest.mark.parametrize("outfit", ["frill_pajama", "white_offshoulder"])
def test_video_outfit_has_every_base_frame(outfit):
    """기획 11-30·12-10(사용자 '기존 애니메이션을 옷만 바꿔'): 프릴 잠옷·하얀 오프숄더 = 기본 옷 영상과 같은 장 이름·놓는 규칙의 한 벌.
    기본 다래 장 중 프릴에 없는 것 0(있으면 펫 창이 그 장만 기본 옷 — 동작 중 옷이 바뀜), 예전 시트 장·PNG는 card.png만."""
    _app()
    from mabinogi_addon import paths
    from mabinogi_addon.ui import pet_window as pw

    root = paths.resource_dir() / "characters" / "다래"
    frill = root / "outfits" / outfit
    assert pw.video_outfit("다래", outfit) and not pw.dressed("다래", outfit)
    from outfit_frames import expected
    base_names = expected((p.stem for p in root.glob("*.webp")), frill)
    assert base_names - {p.stem for p in frill.glob("*.webp")} == set()
    assert {p.stem for p in frill.glob("*.webp")} == base_names
    assert sorted(p.name for p in frill.glob("*.png")) == ["card.png"]
    frames = pw.load_frames("다래", outfit=outfit)
    assert isinstance(frames, pw.LazyFrames) and frames.frame_h == 412 and set(frames) == expected(_used(), frill)
    assert all(frames._paths[n].parent == frill for n in frames._paths)   # 기본 옷 장과 섞지 않음
    assert br.profile_for("다래", pw.dressed("다래", outfit)) is DB   # 컨트롤러와 같은 규칙 — 영상판 프로필


@pytest.mark.parametrize("outfit", ["frill_pajama", "white_offshoulder"])
def test_video_outfit_hair_matches_stand_and_qa_passes(outfit):
    """동작 폴더마다 머리색을 그 옷 서 있기에 맞춤(목표 ΔE < 3), qa_frame_check(틀 끝·이음·원본과 다름) 통과."""
    import cv2
    import numpy as np

    from scripts import build_dare_video as d
    from scripts.color_parts import PARTS
    from scripts.qa_frame_check import check
    from scripts.sheet_colors import report

    frill = d.OUT / "outfits" / outfit
    read = lambda n: cv2.imdecode(np.fromfile(str(frill / f"{n}.webp"), np.uint8), cv2.IMREAD_UNCHANGED)
    stand = read("stand_0")
    firsts = [f"{k}_{v[1][0]}" for k, v in d._folders({"frill_pajama": d.FRILL_SRC, "white_offshoulder": d.WS_SRC}[outfit]).items()] + ["talk_base_0"]
    for name in firsts:
        delta = report({name: read(name)}, stand, PARTS["다래"])[name][0]
        assert delta is None or delta < 3, (name, delta)
    assert check("다래", outfit) == []


def test_lazy_frames_memory_like_starline():
    """다래 344장도 늘 쓰는 장만 미리 읽고 나머지는 그때그때 — 모든 장을 한 번씩 다 그려도 원본 + 화면용 40MB 아래."""
    _app()
    from mabinogi_addon.ui import pet_window as pw

    frames = pw.load_frames("다래", DB)
    w = pw.PetWindow(br.Brain(br.Floor(0, 1600, 700), profile=DB), frames, "#B48CE6")
    try:
        for name in list(frames):
            assert w._image(name) is not None, name
        size = sum(frames[n].sizeInBytes() for n in frames.loaded()) + sum(i.sizeInBytes() for i in w._scaled.values())
        assert len(frames.loaded()) <= len(frames.pinned) + pw.LAZY_KEEP
        assert size / 2 ** 20 < 40, size / 2 ** 20
    finally:
        w.close()


def test_qa_frame_check_passes():
    from scripts.qa_frame_check import check
    assert check("다래") == []   # 착장은 예전 시트 그림 그대로(바꾸지 않음) — 이 검사 대상 밖


def _eye_height(image):
    """발 바닥 → 눈(보라 덩어리 중앙값) 저장 px — 눈 감은 장(덩어리 200px 미만)은 None."""
    h = image.shape[0]
    hsv = cv2.cvtColor(np.ascontiguousarray(image[..., :3]), cv2.COLOR_BGR2HSV)
    m = (hsv[..., 0] >= 115) & (hsv[..., 0] <= 165) & (hsv[..., 1] > 30) & (image[..., 3] > 200)
    m[:int(h * 0.25)] = False
    m[int(h * 0.6):] = False
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    if m.sum() < 200:
        return None
    return np.nonzero((image[..., 3] > 128).any(1))[0][-1] - np.median(np.nonzero(m)[0])


def test_new_walk_ring_closed_and_height_face_close_to_stand():
    """새 걷기(W_걷기2, 기획 11-29 — 링이 닫힌 고리): 얼굴은 옛 걷기와 같은데 몸이 약 5% 길어 0.965로 그림 —
    그린 키(발 → 눈) 평균이 서기 ±3%, 얼굴은 −3.5%(머리 ±5% 안)."""
    from scripts import build_dare_video as b
    assert b.FOLDERS["walk"][0] == "W_걷기2" and b.DRAW_SCALE["walk"] == 0.965
    stand = [v for v in (_eye_height(_read("다래", f"stand_{i}")) for i in range(30)) if v]
    walk = [v * 0.965 for v in (_eye_height(_read("다래", f"walk_{i}")) for i in range(12, 28)) if v]
    ratio = np.mean(walk) / np.median(stand)
    assert len(walk) >= 12 and abs(ratio - 1) <= 0.03, ratio


def test_standing_idles_pick_all_four_and_sheet_outfit_has_none():
    """서 있기 대기 넷(기획 12-08): 기본·프릴 잠옷·하얀 오프숄더(영상판 착장 = 같은 프로필) 서 있다 넷 중 하나를 한 번 → 서기.
    하얀 오프숄더도 12-10부터 영상판(같은 프로필). 시트 프로필 DARE_SHEET은 대기 동작 없이 그대로(지금 입는 옷 없음)."""
    assert DB.idle_states == ("nod", "fidget", "stretch", "candy") and DB.idle_laps == (1, 1)
    assert {"nod", "fidget", "stretch", "candy"} <= set(br.STANDING)
    assert br.profile_for("다래", dressed=False) is DB and br.profile_for("다래", dressed=True) is br.DARE_SHEET
    assert br.DARE_SHEET.idle_states == () and not {"nod", "fidget", "candy"} & set(br.DARE_SHEET.anims)
    picked = set()
    for seed in range(40):
        b = br.Brain(br.Floor(0, 1600, 700), rng=random.Random(seed), profile=DB)
        b._pick_idle(10.0)
        picked.add(b.state)
    assert {"nod", "fidget", "stretch", "candy"} <= picked, picked
    for outfit in ("frill_pajama", "white_offshoulder"):
        for state in ("nod", "fidget", "stretch", "candy"):
            for name in DB.anims[state][0]:
                assert (DA / "outfits" / outfit / f"{name}.webp").is_file(), (outfit, name)


def test_offshoulder_talk_and_wake_seams_fixed_only_where_needed():
    """하얀 오프숄더(12-10): 말하기 8·11번 장이 몸 장보다 9~10 저장 px 옆(Flow) → 그 장만 몸 장 발 자리로(talk_fix),
    깨기 첫 장 앉은 바닥이 졸기보다 6 저장 px 높음 → 장마다 세로 오프셋을 졸기 → 서기로 고르게(wake_slide), 깨기 배율 0.987.
    기본·프릴은 둘 다 해당 없음(예전 값 그대로)."""
    import json

    from scripts import build_dare_video as d
    for src, colors in ((d.SRC, False), (d.FRILL_SRC, True)):
        made = d.frames(src, colors, only=("wake", "crouch"))
        table = d.anchors(made, src)
        assert d.talk_fix(made, table["talk"]) == {} and d.wake_slide(made, table) == {}
    ws = DA / "outfits" / "white_offshoulder"
    anchors = json.loads((ws / "anchors.json").read_text(encoding="utf-8"))
    assert anchors["talk_emph_0"] != anchors["talk_base_0"] and anchors["talk_m2_0"] == anchors["talk_base_0"]
    ys = [anchors[f"wake_{i}"][1] for i in range(30)]
    # 졸기 바닥(wake_slide) → 서기 윗몸(end_lift, 12-10)으로 장마다 1 저장 px 안쪽씩만 옮김
    assert max(abs(a - b) for a, b in itertools.pairwise(ys)) <= 1 and len({anchors[f"wake_{i}"][0] for i in range(30)}) == 1
    assert json.loads((ws / "frames.json").read_text(encoding="utf-8"))["drawScale"]["wake"] == d.WS_SCALE["wake"]


OUTFITS = ["", "frill_pajama", "white_offshoulder"]


def _dir(outfit):
    return DA / "outfits" / outfit if outfit else DA


def _meta(outfit):
    import json
    d = _dir(outfit)
    return (json.loads((d / "anchors.json").read_text(encoding="utf-8")),
            json.loads((d / "frames.json").read_text(encoding="utf-8")).get("drawScale", {}))


def _drawn(outfit, name):
    anchors, scale = _meta(outfit)
    image = _read("다래" + (f"/outfits/{outfit}" if outfit else ""), name)
    return image, tuple(anchors.get(name, (0, 0))), scale.get(name, scale.get(name.rsplit("_", 1)[0], 1.0))


@pytest.mark.parametrize("outfit", OUTFITS)
def test_pet_and_wake_end_on_stand_head_and_body(outfit):
    """쓰다듬기 끝(pet_out)·깨기 끝 → 서기(QA 12-10 — 하얀 오프숄더 pet_29 머리 0.985·윗몸 6.5 아래, wake_29 윗몸 4.9 아래·배율
    0.987): 끝 장을 그린 머리 크기 서기 대비 0.995~1.005, 윗몸 위아래 ≤ 2 저장 px. 구간 첫 장 배율은 그대로(깨기 첫 장 = 졸기)."""
    from scripts import build_dare_video as d
    from scripts.silhouette import head_size

    stand = _read("다래" + (f"/outfits/{outfit}" if outfit else ""), "stand_0")
    _anchors, scale = _meta(outfit)
    for name in ("pet_29", "wake_29"):
        image, anchor, k = _drawn(outfit, name)
        assert 0.995 <= head_size(stand, image) * k <= 1.005, (name, k)
        assert abs(d.body_dy(image, anchor, k, stand)) <= 2.0, name
    assert scale.get("pet_12", 1.0) == 1.0 and scale.get("pet_11", 1.0) == 1.0
    assert scale.get("wake_0") == scale.get("wake", 1.0) == (d.WS_SCALE["wake"] if outfit == "white_offshoulder" else d.DRAW_SCALE["wake"])


@pytest.mark.parametrize("outfit", OUTFITS)
def test_sleep_click_wakes_from_lying_pose(outfit):
    """엎드려 자는 중 클릭(사용자 12-10 '잘 때에서 깨기로 바뀔 때 위치가 바뀜'): 엎드려 깨기(sleep_up)로 — 다음 장이 엎드린 자세,
    그린 자리·크기로 자던 장과 실루엣 겹침 ≥ 0.6(앉아 졸다 깨기 wake_0은 0.5)."""
    from scripts.silhouette import iou_at

    def canvas(name):
        image, (ax, ay), k = _drawn(outfit, name)
        im = cv2.resize(image, (round(image.shape[1] * k), round(image.shape[0] * k)), interpolation=cv2.INTER_AREA)
        out = np.zeros((1000, 1000, 4), np.uint8)
        h, w = im.shape[:2]
        x0, y0 = 500 - w // 2 + round(ax * k), 940 - h + round(ay * k)
        out[y0:y0 + h, x0:x0 + w] = im
        return out

    for i in range(20, 28):
        assert iou_at(canvas(f"sleep_{i}"), canvas("sleepup_0"), 1.0) >= 0.6, i

    b = _video(corner=(900.0, 700.0))
    t = 0.0
    while b.state != "sleep_loop":
        t += 0.25
        b.tick(t, True)
    x, y = b.pos
    b.press(t, x, y - 40)
    assert ("say", "click_sleep") in b.release(t) and b.state == "sleep_up" and b.frame(t) == "sleepup_0"


def test_sleep_down_first_half_click_still_wakes_sitting():
    """엎드리는 중 앞 절반(아직 앉은 자세에 가까움)은 예전처럼 앉아 깨기, 뒤 절반은 엎드려 깨기."""
    for late, want in ((False, "wake"), (True, "sleep_up")):
        b = _video(corner=(900.0, 700.0))
        t = 0.0
        while b.state != "sleep_down":
            t += 0.05
            b.tick(t, True)
        if late:
            t += sum(DB.anims["sleep_down"][1]) * 0.6
            b.tick(t, True)
        assert b.state == "sleep_down"
        x, y = b.pos
        b.press(t, x, y - 40)
        b.release(t)
        assert b.state == want, late


@pytest.mark.parametrize("outfit", OUTFITS)
def test_landing_smoke_fades_before_box_edges(outfit):
    """착지 연기(사용자 12-10 '양옆에서 잘리는데 양옆에 가기 전에 안 보이는 게 나을 듯'): 아래 띠 좌우 끝 열(상자 끝 여백 + 2)에
    연기가 보이지 않음(연기 픽셀 알파 > 8 ≤ 3칸), 연기 아닌 픽셀은 그대로(바이트 같음), 연기가 있는 장(12~15)은 실제로 옅어짐."""
    from scripts import build_dare_video as d
    src = {"": d.SRC, "frill_pajama": d.FRILL_SRC, "white_offshoulder": d.WS_SRC}[outfit]
    made = d.frames(src, colors=bool(outfit), only=("land",))
    faded = 0
    for name, image in made.items():
        if not name.startswith("land_"):
            continue
        mask = d.smoke_mask(image)
        out = d.smoke_fade(image)
        assert np.array_equal(out[~mask], image[~mask]) and np.array_equal(out[..., :3], image[..., :3]), name
        if mask.any():
            faded += 1
            seen = (out[..., 3] > 8) & mask   # 연기 픽셀만(머리끝이 띠 위에서 끝에 닿는 장은 몸이라 그대로)
            g = d.SMOKE_GAP + 2
            assert int(seen[:, :g].sum() + seen[:, -g:].sum()) <= 3, name
    assert faded >= 4


def test_frill_pajama_dream_cloud_keeps_cross_necklace():
    """사용자 12-15 '다래 구름 모션 할 때 가슴에 십자가가 없어짐' — 프릴 잠옷 꿈 구름(♥100) 장에도 서기 첫 장의 십자가 목걸이가 있음
    (기획이 원본 PNG에 옮겨 그림). 서기 십자가(x150·y266, 18×21)를 본으로 같은 자리(아래·가운데 맞춤) ±60px 템플릿 맞춤 ≥ 0.95
    (고치기 전 0.48~0.51)."""
    import cv2
    import numpy as np

    from mabinogi_addon import paths
    d = paths.resource_dir() / "characters" / "다래" / "outfits" / "frill_pajama"

    def flat(name):
        im = cv2.imdecode(np.fromfile(str(d / f"{name}.webp"), np.uint8), cv2.IMREAD_UNCHANGED)
        a = im[..., 3:4] / 255.0
        return (im[..., :3] * a + 255 * (1 - a)).astype(np.uint8)

    stand = flat("stand_0")
    x, y, w, h = 150, 266, 18, 21
    cross = stand[y:y + h, x:x + w]
    lower = stand[y + h // 2:y + h, x:x + w]   # 손이 가슴 앞에 모인 장(11~17)은 십자가 윗부분이 손 뒤 — 아랫부분만 보임(7~10·29~31은 손에 더 가림)

    def score(i, tpl):
        im = flat(f"motion_dream_cloud_{i}")
        dy, dx = im.shape[0] - stand.shape[0], (im.shape[1] - stand.shape[1]) // 2
        area = im[max(0, y + dy - 60):y + dy + h + 60, max(0, x + dx - 60):x + dx + w + 60]
        return float(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED).max())

    for i in (*range(0, 6), *range(18, 29), *range(33, 40)):   # 손·구름에 안 가린 장 — 십자가 통째로
        assert score(i, cross) >= 0.95, i
    for i in range(11, 18):
        assert score(i, lower) >= 0.95, i   # 고치기 전 0.58~0.71
