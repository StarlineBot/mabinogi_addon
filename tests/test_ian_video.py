"""이안 영상판(기획 11-29 — docs/status.md 이안 '이안 영상 전부 받음'): 원본크기 30장 0.1초, 그리기 배율은 넷과 같음,
걷기는 왼쪽 보는 옆걸음(오른쪽으로 갈 때 뒤집음), 착장은 예전 시트 그림 그대로."""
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
    assert idx("drag_in") == list(range(22)) and idx("drag") == list(range(22, 39))   # 새 끌기(11-30)
    assert LB.anims["fall"][0] == ("land_9",) and idx("land") == list(range(10, 40))   # 새 착지(11-30)
    assert idx("crouch") == list(range(23)) and idx("sit_loop") == [*range(23, 30), *range(28, 23, -1)]
    assert not LB.walk_faces_left and LB.notice_holds and LB.click_talks and LB.idle_extra == "watch"
    tidy, tea = mo.of("이안")[:2]   # 25·75(♥100·125·150은 test_affinity_deep)
    assert (tidy.count, tidy.frame, tidy.loop) == (30, 0.1, None) and (tea.count, tea.frame, tea.loop) == (30, 0.1, None)


def _face_side(image) -> float:
    """머리 위 40%에서 피부(분홍빛 살색) 가운데 − 나머지(머리카락·장식) 가운데 — 양수면 얼굴이 오른쪽(QA 11-29 잣대)."""
    a = image[..., 3] > 200
    ys = np.nonzero(a)[0]
    band = np.zeros_like(a)
    band[ys.min():ys.min() + int((ys.max() - ys.min()) * 0.4)] = True
    hsv = cv2.cvtColor(np.ascontiguousarray(image[..., :3]), cv2.COLOR_BGR2HSV)
    skin = (hsv[..., 0] >= 3) & (hsv[..., 0] <= 20) & (hsv[..., 1] >= 20) & (hsv[..., 1] <= 60) & (hsv[..., 2] >= 200) & a & band
    rest = a & band & ~skin
    return float(np.nonzero(skin)[1].mean() - np.nonzero(rest)[1].mean())


def test_every_walk_picture_faces_the_way_it_walks():
    """QA 11-29(이안 뒷걸음): 다섯 캐릭터 걷기 첫 장 얼굴 방향이 Profile.walk_faces_left와 맞고, 왼쪽·오른쪽으로 걸을 때
    그려지는 얼굴(뒤집기 포함)이 가는 쪽을 봄."""
    for folder, profile in br.PROFILES.items():
        image = _read(folder, profile.anims["walk"][0][0])
        side = _face_side(image)
        assert (side < 0) == profile.walk_faces_left, (folder, side)
        assert (_face_side(image[:, ::-1]) < 0) != profile.walk_faces_left, folder   # 뒤집으면 반대
        b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(1), profile=profile)
        for going_left in (True, False):
            b.facing_left = going_left
            drawn = image[:, ::-1] if b.walk_flipped() else image
            assert (_face_side(drawn) < 0) == going_left, (folder, going_left)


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
    for name in ("watch_0", "watch_29", "alert_0", "alert_29", "pet_0", "pet_29", "drag_0", "land_39", "crouch_0",
                 "rise_29", "motion_tidy_0", "motion_tidy_29", "motion_tea_0", "motion_tea_29", "talk_base_0", "talk_end2_0"):
        other = _read("이안", name)
        assert abs(_alpha_h(other) / _alpha_h(stand) - 1) <= 0.03, name
        assert abs(best_scale(head(stand), head(other), 0.85, 1.15, 31) - 1) <= 0.03, name


def test_anchors_put_reference_frames_on_stand_feet():
    from scripts.qa_frame_check import shape
    anchors = json.loads((LA / "anchors.json").read_text(encoding="utf-8"))
    ref = shape(_read("이안", "stand_0"), (0, 0))
    for name in ("watch_0", "alert_0", "pet_0", "drag_0", "land_39", "crouch_0", "rise_29", "motion_tidy_0", "motion_tea_0"):
        got = shape(_read("이안", name), tuple(anchors.get(name, (0, 0))))
        assert abs(got.foot_y - ref.foot_y) <= 1 and abs(got.foot_x - ref.foot_x) <= 1, (name, got.foot_y, got.foot_x)
    assert len({tuple(anchors.get(f"land_{i}", (0, 0))) for i in range(9, 40)}) == 1   # 상자째(쪼그린 장도 같은 오프셋)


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
    assert [b.frame(1.1 + i * 0.1 + 0.01) for i in range(22)] == [f"drag_{i}" for i in range(22)]
    assert b.frame(1.1 + 2.2 + 0.01) == "drag_22" and b.frame(1.1 + 2.2 + 1.7 + 0.01) == "drag_22"


def test_no_sheet_outfit_left_and_guild_quest_opens():
    """이안 착장은 모두 영상판(넥타이 조끼 12-03·길드 고위 정복 12-10, 기획 I45) — 시트 그림을 입는 옷 없음.
    ♥150 퀘스트(옷 guild_uniform)는 영상판 옷(frames.json standH + card.png)이 생겨 149에서 열림."""
    _app()
    from mabinogi_addon.character import affinity as aff
    from mabinogi_addon.character import quests
    from mabinogi_addon.ui import pet_window as pw

    assert br.profile_for("이안") is LB
    for folder in (LA / "outfits").iterdir():
        assert pw.video_outfit("이안", folder.name) and not pw.dressed("이안", folder.name), folder.name
    quest = quests.of("이안", 150)
    assert quest is not None and quest.outfit == "guild_uniform" and quests.ready("이안", quest)
    a = aff.Affinity.load({"rules": 2, "value": 149, "cleared": 3})
    assert quests.state(a, "이안") == "offer"


def test_guild_talk_mouths_open_and_end_closed():
    """정복판 말하기 영상은 입 여는 때가 14~23(기본 8~19) — 작은 입 16·큰 입 18, 말 끝 24·25(입 다묾, 팔 내림)."""
    from scripts import build_ian_video as b

    assert b.TALK_OVERRIDE[b.GUILD_SRC] == {"m1": 16, "m2": 18, "end1": 24, "end2": 25}
    x, y, w, h = b.MOUTH_BOX
    read = lambda n: cv2.imdecode(np.fromfile(str(b.GUILD_OUT / f"{n}.webp"), np.uint8), cv2.IMREAD_UNCHANGED)   # noqa: E731
    dark = {n: int((cv2.cvtColor(read(n)[y:y + h, x:x + w, :3], cv2.COLOR_BGR2GRAY) < 90).sum())
            for n in ("talk_base_0", "talk_m1_0", "talk_m2_0", "talk_end1_0", "talk_end2_0")}
    assert dark["talk_m1_0"] >= 20 and dark["talk_m2_0"] >= 20, dark
    assert dark["talk_base_0"] == dark["talk_end1_0"] == dark["talk_end2_0"] == 0, dark


@pytest.mark.parametrize("outfit", ["vest_tie", "guild_uniform"])
def test_video_outfit_has_every_base_frame(outfit):
    """기획 12-03·12-10(아리아 티셔츠·레나 연구실과 같은 방식): 넥타이 조끼·길드 고위 정복 = 기본 옷 영상과 같은 장 이름·놓는 규칙의 한 벌.
    기본 이안 장 중 빠진 것 0, 예전 시트 PNG는 card.png만, 기본 영상 프로필·모션(옷매무새·차 마시기 30장)."""
    _app()
    from mabinogi_addon.ui import pet_window as pw

    vest = LA / "outfits" / outfit
    assert pw.video_outfit("이안", outfit) and not pw.dressed("이안", outfit)
    # ♥100·125·150 모션(12-14)은 기본·넥타이 조끼만 — 길드 고위 정복엔 없음(앱이 그 옷에선 뺌)
    deep = {n for m in mo.of("이안") if m.stage >= 100 for n in m.names()} if outfit == "guild_uniform" else set()
    assert {p.stem for p in vest.glob("*.webp")} == {p.stem for p in LA.glob("*.webp")} - deep
    assert sorted(p.name for p in vest.glob("*.png")) == ["card.png"]
    frames = pw.load_frames("이안", outfit=outfit)
    assert isinstance(frames, pw.LazyFrames) and set(frames) == _used() - deep and frames.frame_h == br.IAN_STAND_H
    assert all(frames._paths[n].parent == vest for n in frames._paths)
    assert br.profile_for("이안", pw.dressed("이안", outfit)) is LB
    assert mo.unlocked("이안", 75, frames, False) == {"motion_tidy": 1.0, "motion_tea": 2.0}


@pytest.mark.parametrize("outfit", ["vest_tie", "guild_uniform"])
def test_video_outfit_same_size_as_base(outfit):
    """착장 차림 인물 키가 기본 옷과 같은 장끼리 ±2%(서기·착지 사이에서 커졌다 작아지지 않게)."""
    from scripts import build_ian_video as b

    read = lambda d, n: cv2.imdecode(np.fromfile(str(d / f"{n}.webp"), np.uint8), cv2.IMREAD_UNCHANGED)   # noqa: E731
    for name in ["stand_0", "walk_10", "land_39", "drag_0", "crouch_0", "rise_29", "watch_0", "motion_tidy_0",
                 "motion_tea_29", "talk_base_0"]:
        k = _alpha_h(read(b.OUT / "outfits" / outfit, name)) / _alpha_h(read(b.OUT, name))
        assert abs(k - 1) <= 0.02, (name, round(k, 3))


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
    assert check("이안", "vest_tie") == []
    assert check("이안", "guild_uniform") == []


def test_guild_landing_ends_on_stand_by_body():
    """길드 착지 끝이 서기로 이어짐(12-10 QA 반려 — land_39 → 서기 윗몸 +5.8 저장 px, 끝 포즈 폭 219 vs 234).
    섞은 장 없음(겹그림 잔상 — 12-10 QA 반려 둘째): 끝 6장은 서기 첫 장과 픽셀 같고, 그 앞 장은 원본 한 장(qa_frame_check 원본 비교).
    서기로 바뀌기 직전 장까지 윗몸 기준 2 저장 px 안."""
    from scripts import build_ian_video as b
    from scripts.build_dare_video import body_dx
    folder = LA / "outfits" / "guild_uniform"
    table = json.loads((folder / "anchors.json").read_text(encoding="utf-8"))
    stand = image_io.imread(folder / "stand_0.webp", cv2.IMREAD_UNCHANGED)
    lands = sorted((int(p.stem.rsplit("_", 1)[1]) for p in folder.glob("land_*.webp")))
    n = b.LAND_STAND[b.GUILD_SRC]
    assert n == 6 and lands[-1] == 39
    for i in lands[-n:]:
        image = image_io.imread(folder / f"land_{i}.webp", cv2.IMREAD_UNCHANGED)
        assert np.array_equal(image, stand) and f"land_{i}" not in table, i
    for i in lands[-n - 4:-n]:
        image = image_io.imread(folder / f"land_{i}.webp", cv2.IMREAD_UNCHANGED)
        assert not np.array_equal(image, stand)
        dx = body_dx(image, tuple(table.get(f"land_{i}", (0, 0))), stand)
        assert abs(dx) <= 2, (i, round(dx, 1))


def test_land_stand_only_for_guild():
    """끝 장 서기로 바꾸기는 길드 옷만 — 기본·넥타이 조끼 착지는 원본 그대로."""
    from scripts import build_ian_video as b
    assert b.LAND_STAND == {b.GUILD_SRC: 6}
