"""아리아 영상판(기획 11-29 — docs/status.md 아리아 '원본크기'): 원본크기 30장 0.1초, 그리기 배율은 Starline·다래·레나와 같음,
착장 여름 드레스는 예전 시트 그림 그대로, 티셔츠 차림은 영상판(기획 12-01). 호감도 75 화관 2차 영상·구석 두 번째 자세(옆으로 앉기)도(기획 11-29)."""
from __future__ import annotations

import json
import os
import random
from pathlib import Path

import cv2
import numpy as np

from mabinogi_addon import image_io
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import motions as mo

CHARS = Path(__file__).resolve().parents[1] / "src/mabinogi_addon/assets/characters"
AA = CHARS / "아리아"
AB = br.ARIA


def _read(folder, name):
    image = image_io.imread(CHARS / folder / f"{name}.webp", cv2.IMREAD_UNCHANGED)
    assert image is not None, name
    return image


def _alpha_h(image) -> int:
    rows = np.nonzero((image[..., 3] > 128).any(1))[0]
    return int(rows[-1] - rows[0])


def _used():
    names = {n for frames, _t, _l in AB.anims.values() for n in frames}
    return names | {n for m in mo.of("아리아") for n in m.names()}


def _deep():
    """♥100·125·150 모션 장(기획 12-15) — 기본·티셔츠 차림만."""
    return {n for m in mo.of("아리아") if m.stage >= 100 for n in m.names()}


def _app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_every_used_frame_exists_and_nothing_extra():
    on_disk = {p.stem for p in AA.glob("*.webp")}
    assert {p.stem for p in AA.glob("*.png")} == {"card", "frame"}
    assert _used() == on_disk, (sorted(_used() - on_disk)[:5], sorted(on_disk - _used())[:5])


def test_mapping_matches_plan_table():
    def idx(state):
        return [int(n.rsplit("_", 1)[1]) for n in AB.anims[state][0]]
    assert idx("stand") == list(range(30)) and idx("walk") == list(range(4, 20))
    assert idx("hairstroke") == idx("surprise") == idx("stretch") == idx("rise") == list(range(30))
    assert AB.anims["talk_happy"][0] == tuple(f"happy_{i}" for i in range(30))
    assert AB.anims["alert"][:2] == (("pet_3",), (1.5,))
    assert idx("pet_in") == list(range(11)) and idx("pet_loop") == [*range(11, 19), *range(17, 11, -1)]
    assert idx("pet_out") == list(range(19, 30))
    assert idx("drag_in") == list(range(17)) and idx("drag") == list(range(17, 31))   # 새 끌기(11-30)
    assert AB.anims["fall"][0] == ("land_10",) and idx("land") == list(range(11, 40)) and "getup" not in AB.anims
    assert idx("crouch") == list(range(19)) and idx("sit_loop") == [*range(19, 30), *range(28, 19, -1)]
    assert AB.notice_holds and AB.idle_extra == "hairstroke" and AB.rare_extra == "stretch"
    assert [s["base"] for s in AB.talk_sets] == ["talk_a_base_0", "talk_b_base_0"]
    water, wreath = mo.of("아리아")[:2]   # 25·75(♥100·125·150은 test_affinity_deep)
    assert (water.stage, water.count, water.frame, dict(water.hold)) == (25, 30, 0.1, {23: 2.0})
    assert (wreath.stage, wreath.count, wreath.frame, dict(wreath.hold), wreath.loop) == (75, 30, 0.1, {23: 2.0}, None)
    assert not {"crouch2", "sit_loop2", "sit_notice2", "rise2"} & set(AB.anims)   # 두 번째 자세 뺌(사용자 11-30)
    assert [m.key for m in mo.of("아리아", True)] == ["motion_water", "motion_wreath"]   # 착장은 예전 그대로


def test_draw_scale_same_as_starline_and_height_is_0756():
    stand_h = json.loads((AA / "frames.json").read_text(encoding="utf-8"))["standH"]
    sl_h = json.loads((CHARS / "Starline" / "frames.json").read_text(encoding="utf-8"))["standH"]
    assert stand_h == br.ARIA_STAND_H
    assert abs(br.FIGURE_H / stand_h * AB.scale - br.FIGURE_H / sl_h * br.STARLINE_SCALE) < 1e-3 * br.FIGURE_H / sl_h
    ratio = _alpha_h(_read("아리아", "stand_0")) / _alpha_h(_read("Starline", "stand_0"))
    assert abs(ratio / 0.756 - 1) <= 0.02, ratio


def test_action_edges_keep_height_and_head_with_stand():
    from scripts.silhouette import best_scale

    def head(image):
        ys, xs = np.nonzero(image[..., 3] > 128)
        tight = image[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        return tight[:round(tight.shape[0] * 0.35)]

    stand = _read("아리아", "stand_0")
    for name in ("hair_0", "hair_29", "surprise_0", "surprise_29", "pet_0", "pet_29", "stretch_0", "stretch_29",
                 "drag_0", "land_39", "crouch_0", "rise_29", "motion_water_0", "motion_water_29",
                 "motion_wreath_0", "motion_wreath_29",
                 "talk_a_base_0", "talk_b_base_0", "happy_0"):
        other = _read("아리아", name)
        assert abs(_alpha_h(other) / _alpha_h(stand) - 1) <= 0.03, name
        assert abs(best_scale(head(stand), head(other), 0.85, 1.15, 31) - 1) <= 0.03, name


def test_anchors_put_reference_frames_on_stand_feet():
    from scripts.qa_frame_check import shape
    anchors = json.loads((AA / "anchors.json").read_text(encoding="utf-8"))
    ref = shape(_read("아리아", "stand_0"), (0, 0))
    for name in ("pet_0", "drag_0", "land_39", "crouch_0", "rise_29", "stretch_0", "motion_water_0", "happy_0",
                 "motion_wreath_0"):
        got = shape(_read("아리아", name), tuple(anchors.get(name, (0, 0))))
        assert abs(got.foot_y - ref.foot_y) <= 1 and abs(got.foot_x - ref.foot_x) <= 1, (name, got.foot_y, got.foot_x)


def test_talk_mouth_only_frames_keep_one_body():
    from scripts import build_aria_video as b
    for prefix, spec in b.TALKS.items():
        x, y, w, h = spec[5]
        base = _read("아리아", f"{prefix}base_0")
        for key in ("m1", "m2"):
            other = _read("아리아", f"{prefix}{key}_0")
            diff = (np.abs(other.astype(int) - base.astype(int)).max(-1) > 0) & ((base[..., 3] > 0) | (other[..., 3] > 0))
            ys, xs = np.nonzero(diff)
            assert diff.any() and ys.min() >= y and ys.max() < y + h and xs.min() >= x and xs.max() < x + w, (prefix, key)


def test_grab_plays_lift_once_then_dangles():
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), profile=AB)
    b.pos = (300.0, 700.0)
    b.press(1.0, 300, 600)
    b.move(1.1, 340, 560)
    assert [b.frame(1.1 + i * 0.1 + 0.01) for i in range(17)] == [f"drag_{i}" for i in range(17)]
    assert b.frame(1.1 + 1.7 + 0.01) == "drag_17"


def test_stage_75_wreath_back_in_idle_candidates():
    """화관 2차 영상(11-29)으로 75를 넘은 사용자의 대기 후보에 화관이 다시 들어감(75 구간이면 새 것 2배)."""
    _app()
    from mabinogi_addon.ui import pet_window as pw
    frames = pw.load_frames("아리아", AB)
    assert mo.unlocked("아리아", 100, frames) == {"motion_water": 1.0, "motion_wreath": 1.0, "motion_heal_ball": 2.0}   # 12-15
    assert mo.unlocked("아리아", 75, frames) == {"motion_water": 1.0, "motion_wreath": 2.0}


def test_corner_has_one_sitting_pose_for_now():
    """구석은 늘 머리 다발 안기(A12 → A13) — 두 번째 자세(무릎앉기)는 새로 그리는 동안 뺌(사용자 11-30). 앱 자산에도 crouch2·rise2 없음."""
    assert not list(AA.glob("crouch2_*.webp")) and not list(AA.glob("rise2_*.webp"))
    anchors = json.loads((AA / "anchors.json").read_text(encoding="utf-8"))
    assert not [k for k in anchors if k.startswith(("crouch2_", "rise2_"))]
    for seed in range(8):
        b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(seed), profile=AB, corner=(900.0, 700.0))
        b.pos = (300.0, 700.0)
        t = 0.0
        while b.state != "sit_loop" and t < 30:
            t += 0.05
            b.tick(t, True)
        assert b.frame(t + 0.5).startswith("crouch_")
        while b.state != "rise" and t < 60:
            t += 0.05
            b.tick(t, False)
        assert b.frame(t + 0.01).startswith("rise_")


# ---- 새 대기 '옆으로 앉았다 일어나기'(사용자 12-01, 기획 A36·A37 — 구석 말고 돌아다니다 가끔) ----
def _sitting_aria(seed=1):
    """서 있는 아리아가 대기 차례에 옆으로 앉기를 고르기까지."""
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(seed), profile=AB)
    b.pos = (300.0, 700.0)
    b.tick(0.0, False)
    b.rng = random.Random(seed)
    b.rng.choice = lambda options: "sidesit" if "sidesit" in options else options[0]
    b._next_walk = 1e9
    b._next_rare = 1e9
    b._pick_idle(1.0)
    return b


def _run(b, t, until, front=False, stop=None):
    while t < until:
        t += 0.05
        b.tick(t, front)
        if stop and stop(b):
            break
    return t


def test_sidesit_is_idle_variant_with_hairstroke():
    assert AB.idle_states == ("hairstroke", "sidesit", "hum") and AB.idle_sit == (4.0, 8.0)
    picked = set()
    for seed in range(60):
        b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(seed), profile=AB)
        b.pos = (300.0, 700.0)
        b.tick(0.0, False)
        b._pick_idle(1.0)
        picked.add(b.state)
    assert picked == {"hairstroke", "sidesit", "hum"}   # 셋 중 무작위(열린 모션이 없을 때 — 콧노래 빙글 12-08)


def test_sidesit_sits_rests_then_rises_to_stand_without_walking():
    """앉기(31장) → 앉아 쉬기 4~8초(31~39 왕복) → 일어나기(40장) → 서기. 그동안 걷지 않음(사용자 11-28 '대기 중엔 끝나고 걷게')."""
    for seed in range(6):
        b = _sitting_aria(seed)
        assert b.state == "sidesit" and b.frame(1.01) == "sidesit_0"
        t = _run(b, 1.0, 10.0, stop=lambda x: x.state == "sidesit_loop")
        assert b.state == "sidesit_loop" and 3.0 <= t - 1.0 <= 3.2
        start = t
        seen = set()
        while b.state == "sidesit_loop" and t < 30:
            seen.add(b.frame(t))
            t = _run(b, t, t + 0.05)
        assert 4.0 - 0.06 <= t - start <= 8.0 + 0.06 and seen <= {f"sidesit_{i}" for i in range(31, 40)}
        assert b.state == "sidesit_rise" and b.frame(t + 0.01) == "sidesit_rise_0"
        t = _run(b, t, t + 10, stop=lambda x: x.state != "sidesit_rise")
        assert b.state == "stand" and b.pos == (300.0, 700.0)


def test_click_while_sitting_keeps_frame_and_stays_seated():
    """앉아 쉬는 중 클릭: 그때 장 그대로 click_sit 말풍선, 일어나지 않고 멈춘 자리부터 다시 쉬기. 앉는 중 클릭은 말풍선만."""
    b = _sitting_aria()
    b.press(1.5, 300, 600)
    events = b.release(1.5)
    assert ("say", "click_sit") in events and b.state == "sidesit"
    t = _run(b, 1.5, 10.0, stop=lambda x: x.state == "sidesit_loop")
    t = _run(b, t, t + 0.33)
    shown = b.frame(t)
    b.press(t, 300, 600)
    events = b.release(t)
    assert ("say", "click_sit") in events and b.state == "sidesit_notice"
    assert all(b.frame(t + d) == shown for d in (0.0, 0.4, 1.0))
    assert not b.talk(t + 0.1, 20)   # 앉아 있는 동안 말풍선은 그림 위에만
    t = _run(b, t, t + 1.3)
    assert b.state == "sidesit_loop" and b.frame(t) != "stand_0"


def test_game_front_rises_then_goes_to_corner_and_drag_works():
    b = _sitting_aria()
    t = _run(b, 1.0, 10.0, stop=lambda x: x.state == "sidesit_loop")
    t = _run(b, t, t + 1.5, front=True, stop=lambda x: x.state == "sidesit_rise")
    assert b.state == "sidesit_rise"                     # 쉬는 시간이 남았어도 바로 일어남(게임 1초 뒤)
    t = _run(b, t, t + 30, front=True, stop=lambda x: x.state in ("crouch", "sit_loop"))
    assert b.state in ("crouch", "sit_loop") and b._near(b.home())
    b2 = _sitting_aria()
    t = _run(b2, 1.0, 10.0, stop=lambda x: x.state == "sidesit_loop")
    b2.press(t, 300, 600)
    b2.move(t + 0.1, 340, 560)
    assert b2.state == "drag"
    assert not b2.play_motion("motion_water", t) and not _sitting_aria().play_motion("motion_water", 1.1)


def test_rise_keeps_original_little_hop():
    """일어나기 중간에 발이 잠깐 뜨는 장은 사용자 결정(12-01 '오리지널로 — 약간 뿅 일어나서 서는 걸로')으로 그대로 둠 —
    qa_frame_check는 원본 이웃 장 사이 움직임을 그림 자체의 것으로 봐서 발 튐으로 잡지 않음(통과). 그 장이 남아 있는지 고정."""
    for folder in (AA, AA / "outfits" / "tshirt"):
        anchors = json.loads((folder / "anchors.json").read_text(encoding="utf-8"))
        gaps = []
        for i in range(40):
            im = image_io.imread(folder / f"sidesit_rise_{i}.webp", cv2.IMREAD_UNCHANGED)
            rows = np.nonzero((im[..., 3] > 16).any(1))[0]
            gaps.append(im.shape[0] - 1 - rows[-1] - anchors.get(f"sidesit_rise_{i}", [0, 0])[1])
        assert max(gaps[12:19]) - gaps[-1] >= 10, (folder.name, gaps)   # 뜨는 장(발 아래 빈 줄이 서기보다 큼)


def test_summer_dress_is_video_outfit_and_quest_opens():
    """기획 12-10 A57: 가벼운 여름 드레스(♥150) = 기본 옷 영상과 같은 장 이름·놓는 규칙의 한 벌 — 예전 시트 PNG는 card.png만,
    기본 영상 프로필, ♥150 퀘스트가 149에서 열림. standH는 기본 틀 키(모자로 늘린 위 16px 뺌 — 기본 옷과 같은 크기로 그림)."""
    _app()
    from mabinogi_addon.character import affinity as aff
    from mabinogi_addon.character import quests
    from mabinogi_addon.ui import pet_window as pw

    folder = CHARS / "아리아" / "outfits" / "summer_dress"
    assert [p.name for p in folder.glob("*.png")] == ["card.png"]
    meta = json.loads((folder / "frames.json").read_text(encoding="utf-8"))
    assert meta["standH"] == br.ARIA_STAND_H and set(meta) <= {"standH", "below"}   # below = 발 밑으로 나간 장(12-10)
    assert pw.video_outfit("아리아", "summer_dress") and br.profile_for("아리아") is AB
    frames = pw.load_frames("아리아", AB, outfit="summer_dress")
    assert set(frames) == _used() - _deep() and frames.frame_h == br.ARIA_STAND_H   # ♥100~150 모션(12-15)은 여름 드레스엔 없음
    assert quests.of("아리아", 150) is quests.QUESTS["아리아"][150]
    a = aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3})
    assert quests.state(a, "아리아") == "offer"


def test_summer_dress_hat_frame_places_body_like_base():
    """모자 때문에 늘린 틀(맞춤.json 기본틀_대비): 장마다 기본 옷과 같은 자르기라 오프셋 = 기본 옷 + 틀 차이 —
    서기에서 나가는 동작 첫·끝 장 윗몸이 서기와 2.5 저장 px 안, 서기 그림 맨 위 16줄 안에 모자(안 잘림)."""
    from scripts import build_aria_video as b
    from scripts.build_dare_video import body_dx
    folder = CHARS / "아리아" / "outfits" / "summer_dress"
    table = json.loads((folder / "anchors.json").read_text(encoding="utf-8"))
    stand = image_io.imread(folder / "stand_0.webp", cv2.IMREAD_UNCHANGED)
    pads = b.frame_pad(b.SUMMER_SRC)
    assert pads["stand"][0] == 16 and stand.shape[0] == br.ARIA_STAND_H + 16
    assert (stand[:16, :, 3] > 128).any()
    for prefix, ends in (("hair", (0, 29)), ("pet", (0, 29)), ("surprise", (0, 29)), ("happy", (0, 29)), ("stretch", (0, 29)),
                         ("hum", (0, 39)), ("motion_water", (0, 29)), ("motion_wreath", (0, 29)), ("sidesit", (0,)),
                         ("sidesit_rise", (39,)), ("rise", (29,)), ("land", (39,))):
        for i in ends:
            name = f"{prefix}_{i}"
            image = image_io.imread(folder / f"{name}.webp", cv2.IMREAD_UNCHANGED)
            dx = body_dx(image, tuple(table.get(name, (0, 0))), stand)
            assert abs(dx) <= 2.5, (name, round(dx, 1))


def test_summer_dress_talk_mouths_open_and_bodies_closed():
    """여름 드레스 말하기(12-10): 나 몸 = 두 손 모은 채 입 다문 19번, 가 m1·m2 = 벌린 입 7·5번(0·1번은 입 다문 웃음)."""
    from scripts import build_aria_video as b
    assert b.talk_spec("talk_b_", b.SUMMER_SRC)[0] == 19
    assert b.talk_spec("talk_a_", b.SUMMER_SRC)[1] == {"m1": 7, "m2": 5}
    assert b.talk_spec("talk_a_") == (2, {"m1": 0, "m2": 21}, {"mid": 1, "emph": 23, "emph2": 26})   # 기본·티셔츠 그대로
    boxes = b.talk_boxes(b.SUMMER_SRC)
    assert boxes["talk_a_"][0] == (149, 192, 38, 30) and boxes["talk_b_"][0] == (150, 196, 36, 30)   # 기본 상자 + (왼쪽, 위)
    folder = CHARS / "아리아" / "outfits" / "summer_dress"
    for prefix in ("talk_a_", "talk_b_"):
        base = image_io.imread(folder / f"{prefix}base_0.webp", cv2.IMREAD_UNCHANGED)
        for key in ("m1", "m2"):
            other = image_io.imread(folder / f"{prefix}{key}_0.webp", cv2.IMREAD_UNCHANGED)
            x, y, w, h = boxes[prefix][0]
            diff = np.abs(other.astype(int) - base.astype(int)).max(-1) > 24
            assert diff[y:y + h, x:x + w].sum() > 30, (prefix, key)   # 입이 바뀜
            diff[y:y + h, x:x + w] = False
            assert diff.sum() <= 20, (prefix, key)                    # 입 상자 밖은 몸 그대로(가장자리 섞임 몇 픽셀)


def test_tshirt_is_video_outfit_with_every_base_frame():
    """기획 12-01(다래 프릴·레나 연구실과 같은 방식): 티셔츠 차림 = 기본 옷 영상과 같은 장 이름·놓는 규칙의 한 벌.
    기본 아리아 장 중 빠진 것 0, 예전 시트 장·PNG는 card.png만, 기본 영상 프로필·모션(물주기·화관 23번 2.0초 그대로)."""
    _app()
    from mabinogi_addon.ui import pet_window as pw

    shirt = AA / "outfits" / "tshirt"
    assert pw.video_outfit("아리아", "tshirt") and not pw.dressed("아리아", "tshirt")
    assert {p.stem for p in shirt.glob("*.webp")} == {p.stem for p in AA.glob("*.webp")}
    assert sorted(p.name for p in shirt.glob("*.png")) == ["card.png"]
    frames = pw.load_frames("아리아", outfit="tshirt")
    assert isinstance(frames, pw.LazyFrames) and set(frames) == _used()
    assert all(frames._paths[n].parent == shirt for n in frames._paths)
    assert br.profile_for("아리아", pw.dressed("아리아", "tshirt")) is AB
    assert mo.unlocked("아리아", 100, frames, False) == {"motion_water": 1.0, "motion_wreath": 1.0, "motion_heal_ball": 2.0}


def test_tshirt_same_size_as_base_and_hair_matches_stand():
    """티셔츠 차림 인물 키가 기본 옷과 같은 장끼리 ±2%(원본크기 둘레가 묶음마다 다르면 서기·착지 사이에서 커졌다 작아짐 — 12-01),
    머리색은 동작 폴더마다 서기에(ΔE < 3)."""
    from scripts import build_aria_video as a
    from scripts.color_parts import PARTS
    from scripts.sheet_colors import report

    read = lambda d, n: cv2.imdecode(np.fromfile(str(d / f"{n}.webp"), np.uint8), cv2.IMREAD_UNCHANGED)   # noqa: E731
    refs = ["stand_0", "land_39", "drag_0", "hair_0", "crouch_0", "rise_29", "motion_water_0", "motion_wreath_29", "talk_a_base_0"]
    for name in refs:
        k = _alpha_h(read(a.TSHIRT_OUT, name)) / _alpha_h(read(a.OUT, name))
        assert abs(k - 1) <= 0.02, (name, round(k, 3))
    stand = read(a.TSHIRT_OUT, "stand_0")
    for name in [f"{k}_{v[1][0]}" for k, v in a.FOLDERS.items()] + ["talk_a_base_0", "talk_b_base_0"]:
        hair = report({name: read(a.TSHIRT_OUT, name)}, stand, PARTS["아리아"])[name][0]
        assert hair is None or hair < 3, (name, hair)


def test_lazy_frames_memory_like_starline():
    _app()
    from mabinogi_addon.ui import pet_window as pw
    frames = pw.load_frames("아리아", AB)
    w = pw.PetWindow(br.Brain(br.Floor(0, 1600, 700), profile=AB), frames, "#F5A25D")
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
    assert check("아리아") == []
    assert check("아리아", "tshirt") == []
