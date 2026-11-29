"""이안 영상판(기획 11-29 — docs/status.md 이안 '이안 영상 전부 받음'): 원본크기 30장 0.1초, 그리기 배율은 넷과 같음,
걷기는 왼쪽 보는 옆걸음(오른쪽으로 갈 때 뒤집음), 착장은 예전 시트 그림 그대로."""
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
LA = CHARS / "이안"
LB = br.IAN


def _read(folder, name):
    image = image_io.imread(CHARS / folder / f"{name}.webp", cv2.IMREAD_UNCHANGED)
    assert image is not None, name
    return image


def _alpha_h(image) -> int:
    rows = np.nonzero((image[..., 3] > 128).any(1))[0]
    return int(rows[-1] - rows[0])


def _used():
    names = {n for frames, _t, _l in LB.anims.values() for n in frames}
    return names | {n for m in mo.of("이안") for n in m.names()}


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
    assert idx("stand") == list(range(30)) and idx("walk") == list(range(10, 22))
    assert idx("watch") == idx("alert") == idx("rise") == list(range(30))
    assert idx("pet_in") == list(range(7)) and idx("pet_loop") == list(range(7, 26)) and idx("pet_out") == list(range(26, 30))
    assert idx("drag_in") == list(range(13)) and idx("drag") == list(range(18, 29))
    assert LB.anims["fall"][0] == ("land_8",) and idx("land") == list(range(9, 30))
    assert idx("crouch") == list(range(23)) and idx("sit_loop") == [*range(23, 30), *range(28, 23, -1)]
    assert LB.walk_faces_left and LB.notice_holds and LB.click_talks and LB.idle_extra == "watch"
    tidy, tea = mo.of("이안")
    assert (tidy.count, tidy.frame, tidy.loop) == (30, 0.1, None) and (tea.count, tea.frame, tea.loop) == (30, 0.1, None)


def test_walk_faces_left_and_flips_when_going_right():
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(1), profile=LB)
    b.facing_left = True
    assert not b.walk_flipped()
    b.facing_left = False
    assert b.walk_flipped()
    s = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(1), profile=br.STARLINE)
    s.facing_left = True
    assert s.walk_flipped()   # 오른쪽 보는 걷기는 예전처럼 왼쪽 갈 때 뒤집음


def test_draw_scale_same_as_starline_and_height_is_0975():
    stand_h = json.loads((LA / "frames.json").read_text(encoding="utf-8"))["standH"]
    sl_h = json.loads((CHARS / "Starline" / "frames.json").read_text(encoding="utf-8"))["standH"]
    assert stand_h == br.IAN_STAND_H
    assert abs(br.FIGURE_H / stand_h * LB.scale - br.FIGURE_H / sl_h * br.STARLINE_SCALE) < 1e-3 * br.FIGURE_H / sl_h
    ratio = _alpha_h(_read("이안", "stand_0")) / _alpha_h(_read("Starline", "stand_0"))
    assert abs(ratio / 0.975 - 1) <= 0.02, ratio


def test_action_edges_keep_height_and_head_with_stand():
    from scripts.silhouette import best_scale

    def head(image):
        ys, xs = np.nonzero(image[..., 3] > 128)
        tight = image[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        return tight[:round(tight.shape[0] * 0.35)]

    stand = _read("이안", "stand_0")
    for name in ("watch_0", "watch_29", "alert_0", "alert_29", "pet_0", "pet_29", "drag_0", "land_29", "crouch_0",
                 "rise_29", "motion_tidy_0", "motion_tidy_29", "motion_tea_0", "motion_tea_29", "talk_base_0", "talk_end2_0"):
        other = _read("이안", name)
        assert abs(_alpha_h(other) / _alpha_h(stand) - 1) <= 0.03, name
        assert abs(best_scale(head(stand), head(other), 0.85, 1.15, 31) - 1) <= 0.03, name


def test_anchors_put_reference_frames_on_stand_feet():
    from scripts.qa_frame_check import shape
    anchors = json.loads((LA / "anchors.json").read_text(encoding="utf-8"))
    ref = shape(_read("이안", "stand_0"), (0, 0))
    for name in ("watch_0", "alert_0", "pet_0", "drag_0", "land_29", "crouch_0", "rise_29", "motion_tidy_0", "motion_tea_0"):
        got = shape(_read("이안", name), tuple(anchors.get(name, (0, 0))))
        assert abs(got.foot_y - ref.foot_y) <= 1 and abs(got.foot_x - ref.foot_x) <= 1, (name, got.foot_y, got.foot_x)
    assert len({tuple(anchors.get(f"land_{i}", (0, 0))) for i in range(8, 30)}) == 1   # 상자째(쪼그린 장도 같은 오프셋)


def test_talk_mouth_only_frames_keep_one_body():
    base = _read("이안", "talk_base_0")
    for key in ("m1", "m2"):
        other = _read("이안", f"talk_{key}_0")
        diff = (np.abs(other.astype(int) - base.astype(int)).max(-1) > 0) & ((base[..., 3] > 0) | (other[..., 3] > 0))
        ys, xs = np.nonzero(diff)
        assert diff.any() and ys.min() >= 188 and ys.max() < 214 and xs.min() >= 118 and xs.max() < 156, key


def _brain(**kw):
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), profile=LB, **kw)
    b.pos = (300.0, 700.0)
    return b


def test_grab_lifts_once_then_loops():
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), profile=LB)
    b.pos = (300.0, 700.0)
    b.press(1.0, 300, 600)
    b.move(1.1, 340, 560)
    assert [b.frame(1.1 + i * 0.1 + 0.01) for i in range(13)] == [f"drag_{i}" for i in range(13)]
    assert b.frame(1.1 + 1.3 + 0.01) == "drag_18" and b.frame(1.1 + 1.3 + 1.1 + 0.01) == "drag_18"


def test_outfits_keep_sheet_pictures_and_profile():
    _app()
    from mabinogi_addon.ui import pet_window as pw

    assert br.profile_for("이안") is LB and br.profile_for("이안", True) is br.IAN_SHEET
    assert not br.IAN_SHEET.walk_faces_left   # 착장(예전 시트) 걷기는 오른쪽 보기 그대로
    for outfit in ("vest_tie", "guild_uniform"):
        frames = pw.load_frames("이안", outfit=outfit)
        assert isinstance(frames, dict)
        names = {n for f, _t, _l in br.IAN_SHEET.anims.values() for n in f}
        assert names <= set(frames) and "motion_tidy_7" in frames and "motion_tidy_8" not in frames
    base = pw.load_frames("이안")
    assert isinstance(base, pw.LazyFrames) and base.frame_h == br.IAN_STAND_H and set(base) == _used()


def test_lazy_frames_memory_like_starline():
    _app()
    from mabinogi_addon.ui import pet_window as pw

    frames = pw.load_frames("이안", LB)
    w = pw.PetWindow(br.Brain(br.Floor(0, 1600, 700), profile=LB), frames, "#3B5B9A")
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
    assert check("이안") == []
