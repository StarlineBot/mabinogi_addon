"""레나 영상판(기획 11-28 — docs/status.md '레나 원본크기'): 원본크기 30장 0.1초, 그리기 배율은 Starline·다래와 같음,
착장은 예전 시트 그림 그대로. 호감도 75 공중 앉기 = 구석 앉기 장 + 머리 하나 높이 떠오르기."""
from __future__ import annotations

import json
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
LA = CHARS / "레나"
LB = br.LENA


def _read(folder, name):
    image = image_io.imread(CHARS / folder / f"{name}.webp", cv2.IMREAD_UNCHANGED)
    assert image is not None, name
    return image


def _alpha_h(image) -> int:
    rows = np.nonzero((image[..., 3] > 128).any(1))[0]
    return int(rows[-1] - rows[0])


def _used():
    names = {n for frames, _t, _l in LB.anims.values() for n in frames}
    return names | {n for m in mo.of("레나") for n in m.names()}


def _app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_every_used_frame_exists_and_nothing_extra():
    on_disk = {p.stem for p in LA.glob("*.webp")}
    assert {p.stem for p in LA.glob("*.png")} == {"card", "frame"}
    assert _used() == on_disk, (sorted(_used() - on_disk)[:5], sorted(on_disk - _used())[:5])


def test_mapping_matches_plan_table():
    def idx(state):
        return [int(n.rsplit("_", 1)[1]) for n in LB.anims[state][0]]
    assert idx("stand") == [*range(30), *range(28, 0, -1)]   # 0→29→1 왕복
    assert idx("walk") == list(range(10, 25))
    assert LB.anims["alert"][:2] == (("talk_alert_0",), (1.5,))
    assert idx("pet_in") == list(range(6)) and idx("pet_loop") == list(range(6, 12)) and idx("pet_out") == list(range(12, 30))
    assert idx("drag_in") == list(range(8)) and idx("drag") == [*range(8, 30), *range(28, 8, -1)]
    assert LB.anims["fall"][0] == ("land_7",) and idx("land") == list(range(8, 30))
    assert idx("crouch") == idx("sit_loop") == idx("rise") == idx("magic") == list(range(30))
    assert LB.anims["sit_loop"][0][0] == "sit_0" and LB.anims["rise"][0][0] == "rise_0"
    assert not LB.pet_shake and LB.notice_holds and LB.rare_extra == "magic" and LB.click_talks
    assert LB.sit_float == (14.0, 3.0, 2.4, 0.4)   # 구석 떠 있기 그대로
    grimoire, float_sit = mo.of("레나")[:2]   # 25·75(♥100·125·150은 test_affinity_deep)
    assert (grimoire.count, grimoire.frame, dict(grimoire.hold)) == (60, 0.1, {29: 1.0})
    assert float_sit.lift == (55.0, 5.0, 2.4, 30, 30) and float_sit.frame == 0.1


def test_draw_scale_same_as_starline_and_height_is_0782():
    stand_h = json.loads((LA / "frames.json").read_text(encoding="utf-8"))["standH"]
    sl_h = json.loads((CHARS / "Starline" / "frames.json").read_text(encoding="utf-8"))["standH"]
    assert stand_h == br.LENA_STAND_H
    assert abs(br.FIGURE_H / stand_h * LB.scale - br.FIGURE_H / sl_h * br.STARLINE_SCALE) < 1e-3 * br.FIGURE_H / sl_h
    ratio = _alpha_h(_read("레나", "stand_0")) / _alpha_h(_read("Starline", "stand_0"))
    assert abs(ratio / 0.782 - 1) <= 0.02, ratio


def test_action_edges_keep_height_and_head_with_stand():
    from scripts.silhouette import best_scale

    def head(image):
        ys, xs = np.nonzero(image[..., 3] > 128)
        tight = image[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        return tight[:round(tight.shape[0] * 0.35)]

    stand = _read("레나", "stand_0")
    for name in ("pet_0", "pet_29", "drag_0", "land_29", "crouch_0", "rise_29", "magic_0", "magic_29",
                 "motion_grimoire_0", "motion_grimoire_59", "talk_base_0", "talk_end2_0"):
        other = _read("레나", name)
        assert abs(_alpha_h(other) / _alpha_h(stand) - 1) <= 0.03, name
        assert abs(best_scale(head(stand), head(other), 0.85, 1.15, 31) - 1) <= 0.03, name


def test_anchors_put_reference_frames_on_stand_feet():
    from scripts.qa_frame_check import shape
    anchors = json.loads((LA / "anchors.json").read_text(encoding="utf-8"))
    ref = shape(_read("레나", "stand_0"), (0, 0))
    for name in ("pet_0", "drag_0", "land_29", "crouch_0", "rise_29", "magic_0", "motion_grimoire_0", "motion_grimoire_59"):
        got = shape(_read("레나", name), tuple(anchors.get(name, (0, 0))))
        assert abs(got.foot_y - ref.foot_y) <= 1 and abs(got.foot_x - ref.foot_x) <= 1, (name, got.foot_y, got.foot_x)
    assert len({tuple(anchors.get(f"land_{i}", (0, 0))) for i in range(7, 30)}) == 1   # 상자째(엎어진 장도 같은 오프셋)


def test_talk_mouth_only_frames_keep_one_body():
    base = _read("레나", "talk_base_0")
    for key in ("m1", "m2"):
        other = _read("레나", f"talk_{key}_0")
        diff = (np.abs(other.astype(int) - base.astype(int)).max(-1) > 0) & ((base[..., 3] > 0) | (other[..., 3] > 0))
        ys, xs = np.nonzero(diff)
        assert diff.any() and ys.min() >= 156 and ys.max() < 182 and xs.min() >= 134 and xs.max() < 168, key


def _brain(**kw):
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), profile=LB, **kw)
    b.pos = (300.0, 700.0)
    return b


def test_grab_plays_hang_start_once_then_kicks_back_and_forth():
    b = _brain()
    b.press(1.0, 300, 600)
    b.move(1.1, 340, 560)
    assert b.state == "drag"
    assert [b.frame(1.1 + i * 0.1 + 0.01) for i in range(8)] == [f"drag_{i}" for i in range(8)]   # 매달리기 시작 한 번
    loop = [b.frame(1.1 + 0.8 + i * 0.1 + 0.01) for i in range(42)]
    assert loop[:22] == [f"drag_{i}" for i in range(8, 30)] and loop[22:] == [f"drag_{i}" for i in range(28, 8, -1)]
    assert b.frame(1.1 + 0.8 + 4.2 + 0.01) == "drag_8"   # 다시 8부터(0~7은 안 나옴)


def test_float_sit_motion_rises_head_high_and_comes_down():
    """호감도 75 공중 앉기(사용자 11-28 '앉기에서 위로 띄우기만 하면 공중 앉기'): 구석 앉기 장 동안 0 → 55px(키 190 기준 × 배율),
    가만히 반복 동안 ±5 둥둥, 내려오기 장 동안 55 → 0. 구석 앉기의 떠 있기(14px)는 그대로."""
    b = _brain()
    _grimoire, float_sit = mo.of("레나")[:2]
    b.set_motions({float_sit.key: float_sit}, {float_sit.key: 1.0})
    b.state, b._goal = "stand", "roam"
    assert b.play_motion(float_sit.key, 10.0)
    total = sum(d for _n, d in b._motion_seq)
    k = LB.scale
    assert b.float_offset(10.0) == 0.0
    assert abs(b.float_offset(11.5) + 55 * k * 0.5) < 0.5            # 앉기 절반 = 절반 올라감
    mid = [b.float_offset(13.0 + i * 0.1) for i in range(int((total - 6.5) * 10))]
    assert all(-(55 + 5.01) * k <= v <= -(55 - 5.01) * k for v in mid) and max(mid) - min(mid) > 8 * k   # 둥둥
    assert abs(b.float_offset(10.0 + total - 1.5) + 55 * k * 0.5) < 0.5   # 내려오기 절반
    assert abs(b.float_offset(10.0 + total - 0.01)) < 0.5
    assert b.frame(10.05) == "crouch_0" and b.frame(10.0 + total - 0.05) == "rise_29"


def test_no_sheet_outfit_left_and_red_dress_quest_opens():
    """레나 착장은 모두 영상판(연구실 차림 11-30·빨간 원피스 12-10, 기획 L30~L42) — 시트 그림을 입는 옷 없음.
    ♥150 퀘스트(옷 red_dress)는 영상판 옷(frames.json standH + card.png)이 생겨 149에서 열림."""
    _app()
    from mabinogi_addon.character import affinity as aff
    from mabinogi_addon.character import quests
    from mabinogi_addon.ui import pet_window as pw

    assert br.profile_for("레나") is LB
    for folder in (LA / "outfits").iterdir():
        assert pw.video_outfit("레나", folder.name) and not pw.dressed("레나", folder.name), folder.name
    quest = quests.of("레나", 150)
    assert quest is not None and quest.outfit == "red_dress" and quests.ready("레나", quest)
    assert quests.state(aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3}), "레나") == "offer"


@pytest.mark.parametrize("outfit", ["lab", "red_dress"])
def test_video_outfit_has_every_base_frame(outfit):
    """기획 11-30·12-10(다래 프릴 잠옷과 같은 방식): 연구실 차림·빨간 원피스 = 기본 옷 영상과 같은 장 이름·놓는 규칙의 한 벌.
    기본 레나 장 중 빠진 것 0, 예전 시트 장·PNG는 card.png만, 기본 영상 프로필."""
    _app()
    from mabinogi_addon import paths
    from mabinogi_addon.ui import pet_window as pw

    root = paths.resource_dir() / "characters" / "레나"
    lab = root / "outfits" / outfit
    assert pw.video_outfit("레나", outfit) and not pw.dressed("레나", outfit)
    # ♥100·125·150 모션(12-14)은 기본·연구실만 — 빨간 원피스엔 없음(앱이 그 옷에선 뺌)
    deep = {n for m in mo.of("레나") if m.stage >= 100 for n in m.names()} if outfit == "red_dress" else set()
    assert {p.stem for p in lab.glob("*.webp")} == {p.stem for p in root.glob("*.webp")} - deep
    assert sorted(p.name for p in lab.glob("*.png")) == ["card.png"]
    frames = pw.load_frames("레나", outfit=outfit)
    assert isinstance(frames, pw.LazyFrames) and set(frames) == _used() - deep
    assert all(frames._paths[n].parent == lab for n in frames._paths)
    assert br.profile_for("레나", pw.dressed("레나", outfit)) is LB


def test_lab_talk_picks_and_hair_color():
    """연구실 차림 말하기: 큰 입 m2 = 눈 뜬 15번(11번은 눈 감아 눈 줄 맞춤이 틀림), 강조·알림 = 20번(13번은 머리끝이 발 높이) —
    머리색은 동작 폴더마다 서기에(ΔE < 3)."""
    from scripts import build_lena_video as e
    from scripts.color_parts import PARTS
    from scripts.sheet_colors import report

    mouth, pick = e._talk_table(e.LAB_SRC)
    assert mouth == {"m1": 21, "m2": 15} and pick["emph"] == pick["alert"] == 20
    assert e._talk_table(e.SRC) == (e.TALK_MOUTH, e.TALK_PICK)   # 기본 옷은 그대로
    read = lambda n: cv2.imdecode(np.fromfile(str(e.LAB_OUT / f"{n}.webp"), np.uint8), cv2.IMREAD_UNCHANGED)   # noqa: E731
    stand = read("stand_0")
    for name in [f"{k}_{v[1][0]}" for k, v in e.FOLDERS.items()] + ["talk_base_0", "motion_grimoire_0"]:
        hair = report({name: read(name)}, stand, PARTS["레나"])[name][0]
        assert hair is None or hair < 3, (name, hair)


def test_red_dress_talk_body_hair_and_shoe_room():
    """빨간 원피스 말하기: 영상이 7번부터 입을 벌려 몸 = 입 다문 6번(8번은 동그란 입), 입 21·11·고르는 장은 기본 그대로.
    머리색은 동작 폴더마다 서기에(ΔE < 3). 굽 밑창 때문에 원본 틀이 기본보다 아래로 4px 큼(가로 같음) — 자르지 않고 그대로."""
    from scripts import build_lena_video as e
    from scripts.color_parts import PARTS
    from scripts.sheet_colors import report

    assert e._body(e.RED_SRC) == 6 and e._body(e.SRC) == e.TALK_BODY == 8
    assert e._talk_table(e.RED_SRC) == (e.TALK_MOUTH, e.TALK_PICK)
    base, red = e._src(e.TALK, 0, e.SRC), e._src(e.TALK, 0, e.RED_SRC)
    assert red.shape[1] == base.shape[1] and red.shape[0] == base.shape[0] + 4
    read = lambda n: cv2.imdecode(np.fromfile(str(e.RED_OUT / f"{n}.webp"), np.uint8), cv2.IMREAD_UNCHANGED)   # noqa: E731
    stand_src = image_io.imread(e.RED_SRC / "stand_00.png", cv2.IMREAD_UNCHANGED)
    assert read("stand_0").shape == stand_src.shape and read("talk_mid_0").shape == red.shape   # 밑창 자리 그대로(잘라 맞추지 않음)
    x, y, w, h = e.MOUTH_BOX
    dark = lambda n: int((cv2.cvtColor(read(n)[y:y + h, x:x + w, :3], cv2.COLOR_BGR2GRAY) < 120).sum())   # noqa: E731
    assert dark("talk_m2_0") > dark("talk_base_0") and dark("talk_m1_0") > dark("talk_base_0")
    stand = read("stand_0")
    for name in [f"{k}_{v[1][0]}" for k, v in e._folders(e.RED_SRC).items()] + ["talk_base_0", "motion_grimoire_0"]:
        hair = report({name: read(name)}, stand, PARTS["레나"])[name][0]
        assert hair is None or hair < 3, (name, hair)


def test_lazy_frames_memory_like_starline():
    _app()
    from mabinogi_addon.ui import pet_window as pw

    frames = pw.load_frames("레나", LB)
    w = pw.PetWindow(br.Brain(br.Floor(0, 1600, 700), profile=LB), frames, "#5B6BC9")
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
    assert check("레나") == []
    assert check("레나", "lab") == []
    assert check("레나", "red_dress") == []   # 걸터앉아 구두 흔들다 내려오기 — 윗몸 그대로면 발 띠 차이는 튐 아님(upper_steady)


def test_red_dress_sit_starts_with_body_on_crouch_end():
    """빨간 원피스 공중 앉기(L8 원본 다시, 12-10): crouch_29→sit_0 — 구두 끝만 몇 px 다르고 머리 꼭대기·윗몸은 1px 안.
    qa_frame_check는 앉은 반복 첫 장 이음에서 윗몸이 그대로면 발 높이 튐으로 보지 않는다(머리 크기는 그대로 검사)."""
    d = LA / "outfits" / "red_dress"
    anchors = json.loads((d / "anchors.json").read_text(encoding="utf-8"))

    def placed(name):
        im = image_io.imread(d / f"{name}.webp", cv2.IMREAD_UNCHANGED)
        ax, ay = anchors[name]
        h, w = im.shape[:2]
        can = np.zeros((800, 600), np.float32)
        x0, y0 = 300 - w // 2 + round(ax), 760 - h + round(ay)
        can[y0:y0 + h, x0:x0 + w] = im[..., 3] / 255.0
        return can
    a, b = placed("crouch_29"), placed("sit_0")
    rows_a, rows_b = np.where(a.max(1) > 0.5)[0], np.where(b.max(1) > 0.5)[0]
    assert abs(int(rows_a[0]) - int(rows_b[0])) <= 1          # 머리 꼭대기
    cut = rows_a[0] + int((rows_a[-1] - rows_a[0]) * 0.55)
    (dx, dy), _ = cv2.phaseCorrelate(a[:cut].copy(), b[:cut].copy())
    assert abs(dx) <= 1 and abs(dy) <= 1                       # 윗몸


@pytest.mark.parametrize("outfit", ["", "lab", "red_dress"])
def test_grimoire_two_parts_meet_at_one_head_size(outfit):
    """마법서 두 부분(책 펴기 0~29·덮기 30~59)은 따로 찍힌 영상이라 29→30에서 머리가 튐(QA 12-10) —
    덮기 처음 10장 drawScale로 이음 차 0.5% 이하(머리 폭·위 30% 실루엣 두 잼 다), 두 부분 서기 대비 머리 0.99~1.01
    (부분 중앙값 — 장마다는 폭 1px 눈금·머리 위 반짝이(52번)·책이 낀 장에서 튐, 폭은 장마다도 ±1.5%)."""
    from scripts.build_lena_video import head_ratio, head_silhouette
    folder = "레나" + (f"/outfits/{outfit}" if outfit else "")
    scale = json.loads((CHARS / folder / "frames.json").read_text(encoding="utf-8")).get("drawScale", {})
    assert {k for k in scale if k.startswith("motion_grimoire")} == {f"motion_grimoire_{i}" for i in range(30, 40)}
    made = {"stand_0": _read(folder, "stand_0")}
    names = [f"motion_grimoire_{i}" for i in range(60)]
    made.update({n: _read(folder, n) for n in names})
    width = [head_ratio(made, n) * scale.get(n, 1.0) for n in names]
    shape = {i: head_silhouette(made, names[i]) * scale.get(names[i], 1.0) for i in (*range(0, 30, 3), 29, *range(30, 60, 3))}
    assert abs(width[30] / width[29] - 1) <= 0.005, width[29:31]
    assert abs(shape[30] / shape[29] - 1) <= 0.005, (shape[29], shape[30])
    assert all(abs(r - 1) <= 0.015 for r in width), [round(r, 4) for r in width]   # 장마다: 폭 1px ≈ 1% 눈금
    for part in (range(30), range(30, 60)):
        assert 0.99 <= float(np.median(width[part.start:part.stop])) <= 1.01, width
        assert 0.99 <= float(np.median([v for i, v in shape.items() if i in part])) <= 1.01, shape


@pytest.mark.parametrize("outfit", ["", "lab", "red_dress"])
def test_every_action_drawn_with_stand_head_size(outfit):
    """원본 영상이 서기보다 머리가 ≈2~3.5% 크게 찍힌 동작(사용자 제보 12-15 '♥100 이후 모션 하면 서 있기로 돌아올 때 머리 크기가
    바뀜', '레나 전체적으로 점검') — drawScale을 곱해 그린 모든 동작 첫·끝 장 머리가 서기 ±1.5%(QA SIFT 잼, 위 33% 흰 바탕 3배).
    걷기 옆모습처럼 서기와 SIFT 짝이 모자란 장은 같은 영상 빨간 원피스 장을 거쳐 잼(옷끼리 같은 장 머리 0.3% 안).
    서기와 이어지는 장(STAND_ENDS)은 배율로 발이 안 움직이고(앱 _frame_rect가 크기·기준점을 같이 곱함) 기준 장은 서기 발 자리 그대로."""
    from scripts.build_dare_video import foot
    from scripts.build_lena_video import HEAD_INLIERS, HEAD_MATCH, STAND_ENDS, sift_head
    folder = "레나" + (f"/outfits/{outfit}" if outfit else "")
    red = "레나/outfits/red_dress"
    d = CHARS / folder
    scale = json.loads((d / "frames.json").read_text(encoding="utf-8")).get("drawScale", {})
    anchors = json.loads((d / "anchors.json").read_text(encoding="utf-8"))
    stand = _read(folder, "stand_0")

    def k_of(name, table=scale):
        return table.get(name, table.get(name.rsplit("_", 1)[0], 1.0))

    def head(name):   # 그 장 머리 ÷ 서기 머리(그리기 배율 전)
        ratio, inliers = sift_head(stand, _read(folder, name))
        if inliers >= HEAD_INLIERS:
            return ratio
        via, n1 = sift_head(_read(red, name), _read(folder, name))           # 같은 영상 빨간 원피스 장 → 이 옷 장
        rs, n2 = sift_head(_read(red, "stand_0"), _read(red, name))          # 빨간 원피스 서기 → 그 장
        st, n3 = sift_head(stand, _read(red, "stand_0"))                     # 이 옷 서기 → 빨간 원피스 서기
        assert min(n1, n2, n3) >= HEAD_INLIERS, (name, n1, n2, n3)
        return via * rs * st

    def drawn_foot(name, image, k):
        gap, fx = foot(image)
        dx, dy = anchors.get(name, (0, 0))
        return k * (dy - 1 - gap), k * (dx + fx)   # 발 밑 줄·가운데(창 아래 가운데 기준, 저장 px)

    names = sorted({p.stem for p in d.glob("*.webp")} - {"card"})
    by_prefix: dict = {}
    for n in names:
        a, b = n.rsplit("_", 1)
        by_prefix.setdefault(a, []).append(int(b))
    sy, sx = drawn_foot("stand_0", stand, 1.0)
    bad, checked = [], 0
    for prefix, idx in sorted(by_prefix.items()):
        if prefix == "stand":
            continue
        assert prefix in HEAD_MATCH or prefix.startswith(("talk_", "motion_grimoire")), prefix   # 새 동작은 HEAD_MATCH에
        ends = (min(idx), max(idx))
        for i in sorted(set(ends)):
            name = f"{prefix}_{i}"
            if name == "land_7":   # 떨어지는 공중 자세(머리 거꾸로·기움) — 잴 짝 없음, 착지 끝 장(land_29)으로 잼
                continue
            k = k_of(name)
            got = head(name) * k
            checked += 1
            # 마법서 덮기 부분(30~59)은 SIFT로 ≈1.013(연구실 끝 장 1.016)이나 머리 폭·실루엣 잼으론 0.99~1.01(이음 배율 테스트가
            # 맡음 — 덮기 부분을 줄이면 그 잼 중앙값이 0.986으로 벗어남) → 마법서만 ±2%
            if abs(got - 1) > (0.02 if prefix == "motion_grimoire" else 0.015):
                bad.append((name, k, round(got, 4)))
        for end in STAND_ENDS.get(prefix, (0, -1)) if prefix in HEAD_MATCH else ():
            name = f"{prefix}_{ends[end]}"
            image, k = _read(folder, name), k_of(name)
            fy, fx = drawn_foot(name, image, k)
            uy, ux = drawn_foot(name, image, 1.0)
            assert abs(fy - uy) <= 1 and abs(fx - ux) <= 1, (name, fy, uy, fx, ux)   # 배율로 발이 안 움직임
            if end == 0 and prefix not in ("walk", "drag"):   # 기준 장(anchors) — 서기 발 자리 그대로
                assert abs(fy - sy) <= 1 and abs(fx - sx) <= 1, (name, fy, sy, fx, sx)
    assert not bad, bad
    assert checked >= 30, checked


def test_scale_of_reads_frame_name_before_motion():
    from types import SimpleNamespace
    from mabinogi_addon.ui.pet_window import PetWindow
    me = SimpleNamespace(frames=SimpleNamespace(draw_scale={"land": 0.95, "motion_grimoire_3": 1.006}))
    assert PetWindow._scale_of(me, "motion_grimoire_3") == 1.006
    assert PetWindow._scale_of(me, "motion_grimoire_4") == 1.0
    assert PetWindow._scale_of(me, "land_7") == 0.95
    assert PetWindow._scale_of(SimpleNamespace(frames=SimpleNamespace(draw_scale={})), "land_7") == 1.0
