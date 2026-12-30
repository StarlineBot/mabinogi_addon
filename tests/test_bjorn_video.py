"""비요른 영상판(기획 12-07 공개 — scripts/build_bjorn_video 결과를 앱 폴더 assets/characters/비요른/에).
베르타처럼 앱 폴더 그림을 검사(영상에서 다시 빌드하면 75초 넘어 배포 검사 한 건 시간을 넘김)."""
from __future__ import annotations

import json

import numpy as np
import pytest

from mabinogi_addon.character import roster


@pytest.fixture(scope="module")
def built():
    from scripts import build_bjorn_video as bj
    out = bj.OUT
    return bj, out, json.loads((out / "frames.json").read_text(encoding="utf-8"))


def _image(path):
    import cv2

    from mabinogi_addon.image_io import imread
    return imread(path, cv2.IMREAD_UNCHANGED)


EXPECTED = {   # 동작 → 원본 장 번호(기획 12-07 — B8 90장·B12 91장 판, B13 떨어지기 한 장 + 착지 16~68; 12-08 대기 B17·B18)
    **{p: range(0, 96, 2) for p in ("stand", "walk", "cross", "drag", "crouch", "rise", "pet", "petwarm", "alert",
                                    "watch", "think", "handwarm", "holdsneeze", "breath", "neck", "ahem", "legs")},   # 12-15 B61·B62, 12-30 B72
    "joy": range(0, 72, 2), "surprise": range(0, 90, 2), "stretch": range(0, 91, 2), "fall": (8,), "land": range(16, 69, 2),
}
TALK = {"base", "blink", "m1", "m2", "mid", "emph", "emph2", "end1", "end2"}


def test_clip_frames_and_anchors(built):
    _bj, out, meta = built
    anchors = json.loads((out / "anchors.json").read_text(encoding="utf-8"))
    for prefix, indices in EXPECTED.items():
        names = {p.stem for p in out.glob(f"{prefix}_*.webp")}
        assert names == {f"{prefix}_{i}" for i in indices}, prefix
        assert names <= set(anchors)
    talk = {p.stem for p in out.glob("talk_*.webp")}
    assert talk == {f"talk_{b}{k}_0" for k in TALK for b in ("", "b_")} and talk <= set(anchors)
    assert {p.stem.rsplit("_", 1)[0] for p in out.glob("*.webp") if not p.stem.startswith("talk_")} == set(EXPECTED)
    assert meta["frameStep"] == 2 and meta == json.loads((out / "frames.json").read_text(encoding="utf-8"))
    assert meta["petLoop"] == [50, 88] and meta["petWarmPingPong"] == [40, 66] and meta["fall"] == 8


def test_standing_clips_and_landing_feet_on_floor(built):
    """서서 하는 동작(놀람·쓰다듬기 둘·알림·기지개·말하기)과 착지(16~68 — 뜬 장은 내림) 모든 장 몸 맨 아래가 바닥 ±3 저장 px."""
    _bj, out, _meta = built
    anchors = json.loads((out / "anchors.json").read_text(encoding="utf-8"))
    names = [f"{p}_{i}" for p in ("surprise", "pet", "petwarm", "alert", "stretch", "watch", "think", "land") for i in EXPECTED[p]]
    names += [f"talk_{k}_0" for k in TALK]
    off = {}
    for name in names:
        image = _image(out / f"{name}.webp")
        rows = np.flatnonzero((image[..., 3] > 128).sum(1) >= 3)
        off[name] = int(rows[-1] - image.shape[0] + anchors[name][1])
    bad = {n: v for n, v in off.items() if abs(v) > 3}
    assert not bad, bad


def test_loops_join_within_limit(built):
    """서 있기·걷기 반복 이음(94 → 0)·팔짱(24~42)·끌기(64~84) 반복 이음(끝 → 시작)이 이웃 짝수 장 차 중앙값의
    JOIN_LIMIT배 안(베르타와 같은 기준 — 넘으면 빌드가 멈춤)."""
    bj, _out, meta = built
    assert meta["crossLoop"] == [24, 42] and meta["dragLoop"] == [64, 84]
    for prefix in ("stand", "walk", "cross", "drag", "pet"):
        join, near = meta["loopJoin"][prefix]
        assert 0 < join <= bj.JOIN_LIMIT * near, prefix


def test_stand_height_is_about_580_and_feet_on_floor(built):
    """서 있기 키 약 580 저장 px(새캐릭터_SD.md 사용자 12-04), 놓는 자리대로 그리면 서 있기 발은 바닥 줄(±3px),
    걷기 발은 바닥에서 위로 뜨지 않고 아래로도 몇 px 안(영상 발 1094~1102)."""
    _bj, out, _meta = built
    anchors = json.loads((out / "anchors.json").read_text(encoding="utf-8"))

    def bottom_and_top(name):   # 발 기준(아래가 +): 그림 맨 아래 줄·맨 위 줄
        image = _image(out / f"{name}.webp")
        rows = np.flatnonzero((image[..., 3] > 128).sum(1) >= 3)
        h, ay = image.shape[0], anchors[name][1]
        return rows[-1] - h + ay, rows[0] - h + ay

    stand = [bottom_and_top(f"{p}_{i}") for p in ("stand", "cross") for i in range(0, 96, 2)]   # 팔짱도 서서
    assert all(abs(b) <= 3 for b, _t in stand), stand
    assert 570 <= -stand[0][1] <= 590
    walk = [bottom_and_top(f"walk_{i}")[0] for i in range(0, 96, 2)]
    assert min(walk) >= -4 and max(walk) <= 8, walk


def test_walk_speed_matches_stride(built):
    """디딘 발이 원본 장마다 약 16 영상 px 뒤로(두 걸음 약 31장) → 0.1초에 약 25 저장 px(Starline 19.2·베르타 10.2와 같은 잼)."""
    bj, _out, meta = built
    assert 22 <= meta["walk01"] <= 28
    assert meta["walk01"] == pytest.approx(round(16.5 * 2.4 * bj.K, 1), abs=2)


def test_public_app_folder_matches_build_and_profile(built):
    """공개(기획 12-07): 베르타 다음 카드, 프로필 모든 장이 앱 폴더에 있음, 카드·액자·착장 카드·대사(알림 = 팩 녹음 이름)."""
    from mabinogi_addon.character import brain as br
    from mabinogi_addon.character import lines as ln
    from mabinogi_addon.character import outfits

    bj, out, meta = built
    keys = [c.key for c in roster.ROSTER]
    assert keys.index("비요른") == keys.index("베르타") + 1 and roster.by_pack("무뚝뚝한 남성") is roster.BJORN
    assert roster.BJORN.max_affinity == 300 and roster.folder(roster.BJORN) == "비요른"
    app = out
    assert br.profile_for("비요른") is br.BJORN and meta["standH"] == br.BJORN_STAND_H
    names = {n for frames, _t, _l in (*br.BJORN.anims.values(), *br.BJORN_PET_WARM.values()) for n in frames}
    assert names <= {p.stem for p in app.glob("*.webp")}, names - {p.stem for p in app.glob("*.webp")}
    for name in ("card.png", "frame.png", "frame.json", "outfits/shirt/card.png", "outfits/formal/card.png"):
        assert (app / name).is_file(), name
    assert [(o.key, o.level) for o in outfits.of("비요른")] == [("", 0), ("shirt", 150), ("formal", 300)]
    data = ln.read(app / "lines.json")
    sounds = app.parents[1] / "sounds" / "무뚝뚝한 남성"
    files = {p.name for p in sounds.glob("*.mp3")}   # 알림 12 + 인사 2
    assert data.character == "비요른" and set(data.alerts) == files


def test_shirt_quest_waits_for_sd_so_stops_at_149():
    """사용자 12-07: 비요른 150 퀘스트(셔츠)는 셔츠 SD(frames.json) 전엔 안 뜸 — 149에서 멈추고 표시 없음."""
    from mabinogi_addon.character import affinity as aff
    from mabinogi_addon.character import quests

    a = aff.Affinity.load({}, key="비요른")
    for day in range(20):
        a._roll(f"2026-12-{day:02d}")
        a._add(10)
    assert a.value == 149 and a.stage == 100 and a.at_ceiling() and a.next_stage() == 150
    assert quests.QUESTS["비요른"][150].outfit == "shirt" and quests.of("비요른", 150) is None
    assert quests.state(a, "비요른") is None


def _placed_grey(out, anchors, name, size=(1200, 1600), foot=(600, 1300)):
    """앱처럼 놓는 자리대로 캔버스에 놓은 회색 그림(발 = foot)."""
    import cv2
    image = _image(out / f"{name}.webp")
    h, w = image.shape[:2]
    ax, ay = anchors[name]
    canvas = np.full((size[1], size[0], 3), 128, np.float32)
    x0, y0 = round(foot[0] - w / 2 + ax), round(foot[1] - h + ay)
    a = image[..., 3:4] / 255
    canvas[y0:y0 + h, x0:x0 + w] = image[..., :3] * a + canvas[y0:y0 + h, x0:x0 + w] * (1 - a)
    return cv2.cvtColor(canvas.astype(np.uint8), cv2.COLOR_BGR2GRAY), (x0, y0)


def test_drag_face_stays_put_and_grab_is_under_chin(built):
    """B7 끌기(기획 12-07): 깃이 당겨져 0~18장 위로 최대 약 104 영상 px 뜸 → 장마다 얼굴을 48장 자리에 맞춰 놓음.
    놓은 그림에서 얼굴(48장 눈썹~턱 틀)을 찾으면 모든 장이 4 저장 px 안. 잡는 자리(grab)는 얼굴 바로 아래(털 깃)."""
    import cv2
    bj, out, meta = built
    anchors = json.loads((out / "anchors.json").read_text(encoding="utf-8"))
    ref, (rx, ry) = _placed_grey(out, anchors, "drag_48")
    # 저장 그림 안 얼굴 틀 = 영상 틀 − 장 상자 왼쪽 위(영상) × K — 상자는 빌드가 같은 동작 장 전체로 잡은 것
    frames = [bj.key(f) for f in bj.read_video("B7_끌기")]
    bx0, by0, _bx1, _by1 = bj.union([frames[i] for i in range(0, 96, 2)])
    x0, y0, x1, y1 = (round((v - o) * bj.K) for v, o in zip(bj.FACE_BOX, (bx0, by0, bx0, by0)))
    tmpl = ref[ry + y0:ry + y1, rx + x0:rx + x1]
    spots = []
    for name in [*(f"drag_{i}" for i in range(0, 96, 2)), "fall_8"]:   # 놓으면 떨어지는 장도 같은 얼굴 자리(기획 12-07 B13)
        g, _o = _placed_grey(out, anchors, name)
        _lo, _hi, _l, loc = cv2.minMaxLoc(cv2.matchTemplate(g, tmpl, cv2.TM_CCOEFF_NORMED))
        spots.append(loc)
    xs, ys = zip(*spots)
    assert max(xs) - min(xs) <= 4 and max(ys) - min(ys) <= 4, spots
    assert max(abs(v[1]) for v in meta["dragFace"].values()) >= 90   # 맞추지 않았다면 크게 뜸
    gx, gy = meta["grab"]
    face_bottom = ry + y1 - 1300   # 발 기준(아래 +)
    assert abs(gx) <= 30 and 0 <= gy - face_bottom <= 60, (meta["grab"], face_bottom)


def test_crouch_sits_on_floor_and_pingpong_head_is_still(built):
    """B5 구석 앉기(기획 12-07 다리 줄인 판): 모든 장 몸 맨 아래가 서 있기 발 줄(±3 저장 px — 영상에서 바닥 1095에 붙여 둠),
    앉아 있기 48~68 왕복 동안 머리 위 줄 흔들림 ≤ 6 저장 px(영상 4px — 48~94 한 방향은 머리가 21px 올라감), 일어나기는 58장에서."""
    _bj, out, meta = built
    anchors = json.loads((out / "anchors.json").read_text(encoding="utf-8"))
    assert meta["sitLoop"] == [48, 68] and meta["riseFrom"] == 58 and 48 <= meta["riseFrom"] <= 68
    tops = {}
    for i in range(0, 96, 2):
        image = _image(out / f"crouch_{i}.webp")
        rows = np.flatnonzero((image[..., 3] > 128).sum(1) >= 3)
        h, ay = image.shape[0], anchors[f"crouch_{i}"][1]
        assert abs(rows[-1] - h + ay) <= 3, (i, rows[-1] - h + ay)
        tops[i] = rows[0] - h + ay
    loop = [tops[i] for i in range(48, 70, 2)]
    assert max(loop) - min(loop) <= 6, loop
    assert tops[48] - tops[94] >= 10   # 한 방향(48~94)이었다면 머리가 크게 올라감


def test_rise_joins_crouch_and_stand_and_feet_stay_on_floor(built):
    """B6 일어나기(기획 12-07): 구석 앉기 58장 → rise 0장, rise 94장 → 서 있기 0장 이음이 JOIN_LIMIT 안(같은 카메라 영상째),
    28~36장 뜬 발(영상 최대 약 12px)을 장마다 내려 모든 장 몸 맨 아래가 바닥 ±3 저장 px."""
    bj, out, meta = built
    for label in ("crouch→rise", "rise→stand", "land→stand"):
        join, near = meta["loopJoin"][label]
        assert join <= bj.JOIN_LIMIT * near, label
    anchors = json.loads((out / "anchors.json").read_text(encoding="utf-8"))
    bottoms = {}
    for i in range(0, 96, 2):
        image = _image(out / f"rise_{i}.webp")
        rows = np.flatnonzero((image[..., 3] > 128).sum(1) >= 3)
        bottoms[i] = rows[-1] - image.shape[0] + anchors[f"rise_{i}"][1]
    assert all(abs(v) <= 3 for v in bottoms.values()), bottoms
    assert anchors["rise_34"][1] - anchors["rise_0"][1] >= 5   # 뜬 장은 내림


@pytest.mark.parametrize(("card", "fur_before"), [("card.png", 51197), ("outfits/shirt/card.png", 16220),
                                                  ("outfits/formal/card.png", 5828)])
def test_card_hair_edge_has_no_grey_halo_and_fur_stays_white(card, fur_before):
    """QA 12-07 반려(베르타 12-06 '머리 끝 하얗게'와 같은 결함): 어두운 바탕에 얹었을 때 검은 머리 바깥선(위쪽 y<150)에
    회색 배경이 섞인 반투명 칸이 없음. 흰 털 깃(y≥150) 밝은 칸 수는 고치기 전과 거의 같음(털 안 어두워짐)."""
    import cv2

    from mabinogi_addon.image_io import imread

    from scripts.build_bjorn_video import OUT

    im = imread(OUT / card, cv2.IMREAD_UNCHANGED)
    a = im[..., 3].astype(np.float32) / 255
    rgb = im[..., :3].astype(np.float32)
    bg = np.array([45, 30, 40], np.float32)
    lum = (rgb * a[..., None] + bg * (1 - a[..., None])).mean(2)
    hsv = cv2.cvtColor(im[..., :3], cv2.COLOR_BGR2HSV)
    hair = ((hsv[..., 2] < 60) & (a > 0.8)).astype(np.uint8)
    near = cv2.dilate(hair, np.ones((7, 7), np.uint8)) > 0
    halo = (a > 0.02) & (a < 0.85) & near & (lum > bg.mean() + 12)
    assert int(halo[:150].sum()) == 0
    fur = int(((lum > 150) & (a > 0.5))[150:].sum())
    assert fur >= fur_before * 0.99


def _sleeve_x(out, anchors, name, foot=600):
    """앞쪽 소매 털(채도 < 40·밝기 > 170, 가로 ≥ 세로, 키의 50~66% 높이 덩어리 중 가장 큰 것) 가로 가운데 — 놓는 자리 기준."""
    import cv2
    image = _image(out / f"{name}.webp").astype(np.uint8)
    h, w = image.shape[:2]
    hsv = cv2.cvtColor(np.ascontiguousarray(image[..., :3]), cv2.COLOR_BGR2HSV)
    fur = ((image[..., 3] > 128) & (hsv[..., 1] < 40) & (hsv[..., 2] > 170)).astype(np.uint8)
    n, _lab, st, cen = cv2.connectedComponentsWithStats(fur, 8)
    blobs = [(st[i, cv2.CC_STAT_AREA], cen[i][0]) for i in range(1, n)
             if st[i, cv2.CC_STAT_WIDTH] >= st[i, cv2.CC_STAT_HEIGHT] and st[i, cv2.CC_STAT_AREA] > 200
             and 0.5 * h < cen[i][1] < 0.66 * h]
    return foot - w / 2 + anchors[name][0] + max(blobs)[1]


def test_walk_loop_is_one_arm_cycle_without_double_swing(built):
    """QA 12-07 반려(사용자 '걸을 때 두 번째에서 팔이 딱딱 두 번'): 걷기 반복 = 팔 흔들기 주기(원본 30장)의 정수배,
    반복 이음 ≤ 이웃 중앙값 × 0.5, 앞 소매가 한 바퀴에 앞 끝·뒤 끝 한 번씩(극값 수 = 주기 수 × 2)."""
    from mabinogi_addon.character import brain as br
    _bj, out, meta = built
    start, end = meta["walkLoop"]
    names = br.BJORN.anims["walk"][0]
    assert names == tuple(f"walk_{i}" for i in range(start, end, 2))
    cycles, rest = divmod(end - start, 30)
    assert cycles >= 1 and rest == 0
    join, near = meta["loopJoin"]["walk"]
    assert join <= near * 0.5
    anchors = json.loads((out / "anchors.json").read_text(encoding="utf-8"))
    xs = [_sleeve_x(out, anchors, n) for n in names]
    turns = sum(1 for i, x in enumerate(xs) if (x - xs[i - 1]) * (xs[(i + 1) % len(xs)] - x) < 0)
    assert turns == cycles * 2, [round(x) for x in xs]
    assert max(xs) - min(xs) > 40                                  # 팔이 실제로 흔들림(앞뒤 약 70 저장 px)


def test_idle_watch_and_think_join_stand(built):
    """대기 B17 경계 살피기·B18 생각 잠기기(기획 12-08): 서 있기 중 기지개와 섞여 나오고, 첫·끝 장이 stand_0과
    이웃 장 차 수준으로 이어짐(시작·끝 튐 없음)."""
    from mabinogi_addon.character import brain as br

    _bj, out, _meta = built
    assert set(br.BJORN.idle_variants) == {"stretch", "watch", "think", "neck", "ahem"}   # B61 목 풀기·B62 헛기침(12-15)
    anchors = json.loads((out / "anchors.json").read_text(encoding="utf-8"))

    def placed(name):   # 장 상자 아래 가운데 + anchors 오프셋으로 발을 한 자리에 맞춘 같은 캔버스의 알파
        image = _image(out / f"{name}.webp")
        ax, ay = (int(round(v)) for v in anchors[name][:2])
        canvas = np.zeros((1000, 1000), np.int32)
        top, left = 900 + ay - image.shape[0], 500 + ax - image.shape[1] // 2
        canvas[top:top + image.shape[0], left:left + image.shape[1]] = image[..., 3]
        return canvas

    stand = placed("stand_0")
    for prefix in ("watch", "think", "neck", "ahem"):
        assert br.BJORN.next_map[prefix] == "stand" and br.BJORN.anims[prefix][2] is False
        frames = [placed(f"{prefix}_{i}") for i in EXPECTED[prefix]]
        near = float(np.median([np.abs(a - b).mean() for a, b in zip(frames, frames[1:])]))
        for edge in (frames[0], frames[-1]):
            assert np.abs(edge - stand).mean() <= 3 * near, (prefix, np.abs(edge - stand).mean(), near)


@pytest.mark.parametrize("prefix", ["handwarm", "holdsneeze", "breath"])
def test_warm_idles_join_stand_and_open_only_after_200(built, prefix):
    """♥200 퀘스트 뒤 대기 B14 손난로·B15 재채기 참기·B16 입김(기획 12-11): 한 번 돌고 서 있기로, 첫·끝 장이 stand_0과
    이웃 장 차 수준으로 이어짐. ♥199(문턱 전)엔 후보에 없고 ♥200 뒤엔 있음. B16 움찔(10~14장) 발 뜸은 영상 그대로(한 자리)."""
    from mabinogi_addon.character import affinity as aff
    from mabinogi_addon.character import brain as br

    _bj, out, _meta = built
    assert br.BJORN.next_map[prefix] == "stand" and br.BJORN.anims[prefix][2] is False
    assert prefix not in br.BJORN.warmed(aff.warm("비요른", 199)).idle_states
    assert prefix in br.BJORN.warmed(aff.warm("비요른", 200)).idle_states
    anchors = json.loads((out / "anchors.json").read_text(encoding="utf-8"))
    assert len({tuple(anchors[f"{prefix}_{i}"]) for i in EXPECTED[prefix]}) == 1   # 장마다 발 맞춤 없음

    def placed(name):
        image = _image(out / f"{name}.webp")
        ax, ay = (int(round(v)) for v in anchors[name][:2])
        canvas = np.zeros((1000, 1000), np.int32)
        top, left = 900 + ay - image.shape[0], 500 + ax - image.shape[1] // 2
        canvas[top:top + image.shape[0], left:left + image.shape[1]] = image[..., 3]
        return canvas

    stand = placed("stand_0")
    frames = [placed(f"{prefix}_{i}") for i in EXPECTED[prefix]]
    near = float(np.median([np.abs(a - b).mean() for a, b in zip(frames, frames[1:])]))
    for edge in (frames[0], frames[-1]):
        assert np.abs(edge - stand).mean() <= 3 * near, (prefix, np.abs(edge - stand).mean(), near)
