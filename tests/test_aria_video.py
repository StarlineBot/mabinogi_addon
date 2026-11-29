"""아리아 영상판(기획 11-29 — docs/status.md 아리아 '원본크기'): 원본크기 30장 0.1초, 그리기 배율은 Starline·다래·레나와 같음,
착장은 예전 시트 그림 그대로. 호감도 75 화관은 새 영상이 올 때까지 기본 옷에서 뺌(기획 답 ③)."""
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
    assert idx("drag_in") == list(range(9)) and idx("drag") == [*range(13, 22), *range(20, 13, -1)]
    assert AB.anims["fall"][0] == ("land_2",) and idx("land") == list(range(3, 30)) and "getup" not in AB.anims
    assert idx("crouch") == list(range(19)) and idx("sit_loop") == [*range(19, 30), *range(28, 19, -1)]
    assert AB.notice_holds and AB.idle_extra == "hairstroke" and AB.rare_extra == "stretch"
    assert [s["base"] for s in AB.talk_sets] == ["talk_a_base_0", "talk_b_base_0"]
    (water,) = mo.of("아리아")   # 화관은 새 영상이 올 때까지 없음
    assert (water.stage, water.count, water.frame, dict(water.hold)) == (25, 30, 0.1, {25: 1.2})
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
                 "drag_0", "land_29", "crouch_0", "rise_29", "motion_water_0", "motion_water_29",
                 "talk_a_base_0", "talk_b_base_0", "happy_0"):
        other = _read("아리아", name)
        assert abs(_alpha_h(other) / _alpha_h(stand) - 1) <= 0.03, name
        assert abs(best_scale(head(stand), head(other), 0.85, 1.15, 31) - 1) <= 0.03, name


def test_anchors_put_reference_frames_on_stand_feet():
    from scripts.qa_frame_check import shape
    anchors = json.loads((AA / "anchors.json").read_text(encoding="utf-8"))
    ref = shape(_read("아리아", "stand_0"), (0, 0))
    for name in ("pet_0", "drag_0", "land_29", "crouch_0", "rise_29", "stretch_0", "motion_water_0", "happy_0"):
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


def test_grab_plays_hang_start_once_then_struggles_back_and_forth():
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), profile=AB)
    b.pos = (300.0, 700.0)
    b.press(1.0, 300, 600)
    b.move(1.1, 340, 560)
    assert [b.frame(1.1 + i * 0.1 + 0.01) for i in range(9)] == [f"drag_{i}" for i in range(9)]
    assert b.frame(1.1 + 0.9 + 0.01) == "drag_13"


def test_stage_75_without_new_wreath_just_has_no_base_motion():
    """화관이 비는 동안 75를 넘어도 오류·빈 장면 없음 — 대기 후보는 물 주기만, 구간 오름에 새 모션 없음."""
    _app()
    from mabinogi_addon.ui import pet_window as pw
    frames = pw.load_frames("아리아", AB)
    weights = mo.unlocked("아리아", 100, frames)
    assert weights == {"motion_water": 1.0}
    assert not [m for m in mo.of("아리아") if m.stage == 75]


def test_outfits_keep_sheet_pictures_and_profile():
    _app()
    from mabinogi_addon.ui import pet_window as pw

    assert br.profile_for("아리아") is AB and br.profile_for("아리아", True) is br.ARIA_SHEET
    for outfit in ("tshirt", "summer_dress"):
        frames = pw.load_frames("아리아", outfit=outfit)
        assert isinstance(frames, dict)
        names = {n for f, _t, _l in br.ARIA_SHEET.anims.values() for n in f}
        assert names <= set(frames) and "motion_wreath_7" in frames and "motion_water_7" in frames
        assert mo.unlocked("아리아", 100, frames, True) == {"motion_water": 1.0, "motion_wreath": 1.0}
    base = pw.load_frames("아리아")
    assert isinstance(base, pw.LazyFrames) and base.frame_h == br.ARIA_STAND_H and set(base) == _used()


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
