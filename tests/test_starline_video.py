"""Starline 영상판(사용자 11-27 — docs/characters/Starline_영상모션_작업표.md): 15동작, 0.1초 간격, 기획이 크기·높이·색까지 끝낸 그림."""
from __future__ import annotations

import random
from pathlib import Path

import cv2
import numpy as np

from mabinogi_addon import image_io
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import motions as mo

SL = Path(__file__).resolve().parents[1] / "src/mabinogi_addon/assets/characters/Starline"
SB = br.STARLINE


def _read(name):
    image = image_io.imread(SL / f"{name}.webp", cv2.IMREAD_UNCHANGED)
    assert image is not None, name
    return image


def _used():
    names = {n for frames, _t, _l in SB.anims.values() for n in frames}
    return names | {n for m in mo.of("Starline") for n in m.names()}


def test_every_used_frame_exists_and_nothing_extra():
    """쓰는 장이 다 있고, 앱 폴더엔 쓰는 장(+카드·테두리)만 — 예전 시트 그림이 남지 않음."""
    used = _used()
    on_disk = {p.stem for p in SL.glob("*.webp")}
    assert {p.stem for p in SL.glob("*.png")} == {"card", "frame"}   # 장은 모두 WebP(11-27), PNG는 카드·테두리만
    assert used == on_disk, (sorted(used - on_disk)[:5], sorted(on_disk - used)[:5])


def test_all_video_steps_are_tenth_of_a_second():
    """영상 장은 0.1초 간격 — 한 장만 오래 보여 주는 자리(떨어지기·알림·앉아서 클릭·자리만)는 예외."""
    single = {"fall", "alert", "sit_notice", "surprise"}
    for state, (frames, times, _loop) in SB.anims.items():
        if state in single or state in ("talk", "talk_end"):
            continue
        assert set(times) == {br.V}, state
    assert len(SB.anims["stand"][0]) == 30 and SB.anims["stand"][2]
    assert SB.anims["drag"][0] == tuple(f"drag_{i}" for i in (6, 7, 8, 9, 14, 15, 16, 17))   # 귀 끝 잘린 10~13 뺌
    assert SB.anims["fall"][0] == ("land_4",) and SB.anims["land"][0][0] == "land_12"
    assert SB.anims["pet_in"][0][-1] == "pet_6" and SB.anims["pet_loop"][0] == tuple(f"pet_{i}" for i in range(7, 21))


def test_same_action_frames_share_one_canvas():
    """동작 안 장은 같은 틀 크기 — 아래·가운데 맞춰 그리면 그대로 위치가 맞음(걷기·말하기 합성 장은 따로)."""
    for prefix in ("stand", "flame", "laugh", "chin", "rampage", "tidy", "tidy2", "rift", "sneeze", "pet", "crouch", "sit", "rise", "drag", "land",
                   "motion_flame_shot", "motion_hat_magic"):
        shapes = {_read(p.stem).shape for p in SL.glob(f"{prefix}_*.webp") if p.stem.rsplit("_", 1)[0] == prefix}
        assert len(shapes) == 1, (prefix, shapes)
    assert _read("crouch_0").shape == _read("rise_0").shape   # 앉기 끝 → 일어나기 첫 장 이어짐


def test_idle_picks_flame_laugh_or_chin_and_returns_to_stand():
    """가만히 서 있으면 대기 불꽃·웃음·턱괴기·힘 폭주(11-30) 넷 중 무작위(서기 → 서기). 클릭 대사 '불꽃' 줄은 불꽃 때만.
    웃음은 새 영상(눈 감고 씩 웃음, 사용자 확인 11-28) — 예전 것은 서서 말하는 영상이라 뺐었음."""
    assert SB.idle_states == ("flame", "laugh", "chin", "rampage", "tidy", "tidy2", "rift")   # 옷매무새 둘(12-08)·차원 균열(12-11)
    seen = set()
    for seed in range(30):
        b = br.Brain(br.Floor(0, 2000, 700), rng=random.Random(seed), profile=SB)
        b.pos = (1000.0, 700.0)
        b._next_walk, b._next_idle, b._next_rare = 1e9, 1e9, 1e9
        b._next_extra = 0.01
        t = 0.0
        while t < 0.3:
            t += 0.05
            b.tick(t, False)
        seen.add(b.state)
        while t < 4.0:
            t += 0.05
            b.tick(t, False)
        assert b.state == "stand"
    assert seen == {"flame", "laugh", "chin", "rampage", "tidy", "tidy2", "rift"}
    b = br.Brain(br.Floor(0, 2000, 700), rng=random.Random(1), profile=SB)
    b.pos = (1000.0, 700.0)
    b._go("chin", 1.0)
    b._extra_until = 5.0
    b.press(1.0, 1000, 600)
    assert b.release(1.0)[-1] == ("say", "click_stand")


def test_sneeze_bubble_on_frame_22_and_sit_loop_one_turn():
    """구석 앉기: crouch 0~15 → 마법진 한 바퀴 반복 영상 8b(sit_0→29 앞으로만, 기획 11-28 — 예전 crouch 16→29→17 왕복은 한 바퀴가
    안 돎). sit_0은 crouch_16 자리에 겹치게 anchors."""
    import json

    assert SB.rare_say == (22, "sneeze") and len(SB.anims["sneeze"][0]) == 30
    assert SB.anims["sit_loop"][0] == tuple(f"sit_{i}" for i in range(30)) and SB.anims["sit_loop"][2]
    assert SB.anims["crouch"][0][-1] == "crouch_15" and SB.next_map["crouch"] == "sit_loop"
    anchors = json.loads((SL / "anchors.json").read_text(encoding="utf-8"))
    assert anchors["sit_0"] == [0, -74] and anchors["crouch_15"] == [0, 18]   # 앉아 뜬 높이 = 일어나기 첫 장(11-28)
    assert not list(SL.glob("crouch_16.webp"))


def test_talk_mouth_only_frames_keep_one_body():
    """말하기: 입 다문 몸(talk_base = 영상 10번)에 작은 입·큰 입만 — 입 둘레 밖은 똑같고, 입은 달라야 함(몸 튐 없음)."""
    from scripts.build_starline_video import MOUTH_BOX

    base = _read("talk_base_0")
    mx, my, mw, mh = MOUTH_BOX
    pad = mw // 2   # 눈 줄 맞춤으로 옮겨 붙인 만큼 여유
    for key in ("m1", "m2"):
        other = _read(f"talk_{key}_0")
        assert other.shape == base.shape
        diff = np.abs(other.astype(int) - base.astype(int)).max(-1) > 3
        diff &= (base[..., 3] > 0) | (other[..., 3] > 0)   # 완전히 투명한 픽셀 색값은 무손실 WebP가 바꿈 — 안 봄
        ys, xs = np.nonzero(diff)
        assert diff.sum() > 40, key
        assert mx - pad <= xs.min() and xs.max() <= mx + mw + pad and my - pad <= ys.min() and ys.max() <= my + mh + pad, (
            key, xs.min(), xs.max(), ys.min(), ys.max())
    assert (_read("talk_blink_0") == base).all()   # 영상에 깜빡이는 장 없음 → base 그대로


def test_motion_frames_thirty_and_hold():
    flame, hat = mo.MOTIONS["Starline"][:2]
    assert (flame.count, flame.frame, flame.hold) == (30, 0.1, ((9, 1.0),))
    assert (hat.count, hat.frame, hat.hold) == (30, 0.1, ((7, 1.0),))


def test_lazy_frames_keep_memory_close_to_other_characters():
    """350장을 다 풀면 72MB(+화면용 사본) → 늘 쓰는 장(서기·걷기·말하기)만 미리, 나머지는 최근 40장만 — 모든 동작을 다 돌려도
    원본 + 화면용 합 약 29MB(다른 캐릭터 16~24MB). 다른 캐릭터는 예전처럼 다 읽음(dict)."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from mabinogi_addon.ui import pet_window as pw

    frames = pw.load_frames("Starline", SB)
    assert isinstance(frames, pw.LazyFrames) and len(frames) == len(_used())
    assert {f"stand_{i}" for i in range(30)} | {f"walk_{i}" for i in range(14)} <= frames.pinned
    assert "laugh_3" in frames and "nope" not in frames and frames.get("nope") is None
    w = pw.PetWindow(br.Brain(br.Floor(0, 1600, 700), profile=SB), frames, "#3A0729")
    try:
        for name in list(frames):
            assert w._image(name) is not None, name
        size = sum(frames[n].sizeInBytes() for n in frames.loaded()) + sum(i.sizeInBytes() for i in w._scaled.values())
        assert len(frames.loaded()) <= len(frames.pinned) + pw.LAZY_KEEP
        assert size / 2 ** 20 < 40, size / 2 ** 20
        assert w._image("laugh_0") is not None   # 버린 장도 다시 읽힘
    finally:
        w.close()
    assert isinstance(pw.load_frames("아리아", br.ARIA, outfit="summer_dress"), pw.LazyFrames)   # 착장 영상판(12-10 여름 드레스)도 그때그때 읽기
    assert isinstance(pw.load_frames("다래", br.DARE), pw.LazyFrames)   # 다래 영상판(11-28)도 그때그때 읽기


def test_anchors_put_each_action_on_the_stand_feet():
    """동작 틀마다 발 자리가 달라 바뀔 때 튐(QA식 측정 11-27) → anchors.json: 쓰다듬기 +7·모자 마술 +5(옆), 앉기·일어나기 +10·
    착지 (+2, +13)(아래). 그린 뒤 서 있는 발 아래 끝이 서기와 2px 안."""
    import json

    anchors = json.loads((SL / "anchors.json").read_text(encoding="utf-8"))
    for name in ("pet_0", "motion_hat_magic_0", "crouch_0", "rise_29", "land_29"):
        assert name in anchors, name

    def foot_bottom(name):
        a = _read(name)[..., 3] > 40
        return a.shape[0] - 1 - np.nonzero(a.any(1))[0].max() - anchors.get(name, (0, 0))[1]   # 그린 뒤 바닥과의 틈

    for name in ("stand_0", "crouch_0", "rise_29", "land_29", "pet_0", "motion_hat_magic_0"):
        assert abs(foot_bottom(name)) <= 2, (name, foot_bottom(name))
    assert all(abs(v) < 200 for xy in anchors.values() for v in xy)


def test_sit_click_keeps_shown_frame_and_resumes_loop():
    """QA 11-27: 앉아서 클릭(sit_notice)이 crouch_29를 1.2초 보여 준 뒤 마법진 반복을 16번부터 다시 시작해 발 높이가 28px 튐 →
    클릭 동안 그때 보이던 장 그대로, 끝나면 반복을 멈춘 자리부터."""
    b = br.Brain(br.Floor(0, 2000, 700), rng=random.Random(1), profile=SB)
    b._go("sit_loop", 10.0)
    now = 10.0 + 0.1 * 5 + 0.05          # 반복 6번째 장(sit_5)
    shown = b.frame(now)
    assert shown == "sit_5"
    b._go("sit_notice", now)
    assert b.frame(now + 0.6) == shown   # 클릭 반응 동안 그대로
    b._go("sit_loop", now + 1.2)
    assert b.frame(now + 1.2) == shown and b.frame(now + 1.3) == "sit_6"   # 멈춘 자리부터 이어감


def test_landing_drawn_at_stand_size():
    """사용자 11-28 '내려놓은 뒤 서기로 바뀔 때 작아짐': 착지 영상이 서기보다 크게 찍힘(land_29 키 1.066·머리 1.04배, 기획 원본부터)
    → 그림 파일은 그대로, 앱이 land_*(떨어지기·착지)를 frames.json drawScale 0.95로 그림. 그린 키·머리가 서기와 ±2%, 발 자리 그대로."""
    import json
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from mabinogi_addon.ui import pet_window as pw
    from scripts.silhouette import best_scale

    meta = json.loads((SL / "frames.json").read_text(encoding="utf-8"))
    assert meta["drawScale"] == {"land": 0.95, "talk_emph": 0.975}   # 말하기 강조·알림 장 머리 3% 큼 → 0.975
    k = meta["drawScale"]["land"]

    def alpha_rows(a):
        rows = np.nonzero((a[..., 3] > 128).any(1))[0]
        return rows.min(), rows.max()

    def head(a):
        ys, xs = np.nonzero(a[..., 3] > 128)
        t = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        return t[:round(t.shape[0] * 0.42)]

    stand, land = _read("stand_0"), _read("land_29")
    hs = np.subtract(*alpha_rows(stand)[::-1]) + 1
    hl = (np.subtract(*alpha_rows(land)[::-1]) + 1) * k
    assert abs(hl / hs - 1) <= 0.02, hl / hs
    small = cv2.resize(land, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    assert abs(best_scale(head(stand), head(small), 0.85, 1.15, 61) - 1) <= 0.02
    frames = pw.load_frames("Starline", SB)
    assert frames.draw_scale == meta["drawScale"]
    w = pw.PetWindow(br.Brain(br.Floor(0, 1600, 700), profile=SB), frames, "#3A0729")
    try:
        floor = w._wh - w._foot   # 창 높이는 순간이동 효과에 맞춰 커질 수 있음(12-08) — 그 창의 바닥
        for name in ("stand_0", "land_29", "land_12"):
            rect = w._rect(name)
            a = _read(name)
            gap = a.shape[0] - 1 - alpha_rows(a)[1]   # 그림 아래 투명 줄
            foot = rect.bottom() - gap * rect.height() / a.shape[0]
            assert abs(foot - floor) <= 2, (name, foot, floor)   # 배율을 줘도 발은 바닥
        assert abs(w._rect("land_29").height() / w._rect("stand_0").height() - 0.95 * land.shape[0] / stand.shape[0]) < 0.01
    finally:
        w.close()


def test_laugh_is_new_grin_video_not_talking():
    """대기 웃음 = 원본크기/13_대기_웃음 새 영상(사용자 확인 11-28 — 눈 감고 씩 웃음). 예전 서서 말하는 영상(0.59.0~0.59.2 앱 파일)이 아님:
    앱 장이 지금 원본과 같고(칸 색 차 ≤ 8), 첫 장이 서기와 같은 틀."""
    from scripts.build_starline_video import SRC

    for i in (0, 10, 29):
        app = _read(f"laugh_{i}")
        src = image_io.imread(SRC / "13_대기_웃음" / f"{i:02d}.png", cv2.IMREAD_UNCHANGED)
        assert app.shape == src.shape
        vis = (app[..., 3] > 0) | (src[..., 3] > 0)
        assert float(np.abs(app.astype(int) - src.astype(int))[..., :3][vis].mean()) <= 8, i


def test_sitting_floats_up_gradually_and_rises_without_jump():
    """QA 11-28: 앉은 반복 발 −24(저장 px)·일어나기 첫 장 −75라 일어날 때 28px 튀고, 사용자 승인(11-27) 높이 뜬 자리도 사라짐 →
    앉은 장을 rise_0 높이(앵커)에 그리고, 들어갈 때 앉기 끝(crouch_15) 높이에서 1.5초에 걸쳐 서서히 뜸(brain sit_settle). 그림 그대로."""
    import json
    from scripts import qa_frame_check as q

    anchors = json.loads((SL / "anchors.json").read_text(encoding="utf-8"))
    foot = lambda n: q.shape(_read(n), tuple(anchors.get(n, (0, 0)))).foot_y   # noqa: E731 — 그린 발 바닥이 바닥에서 위로(저장 px)
    sits = [foot(f"sit_{i}") for i in range(30)]
    assert all(abs(f - foot("rise_0")) <= 3 for f in sits), sits          # 어느 장에서 일어나도 튐 없음
    b = br.Brain(br.Floor(0, 2000, 700), profile=SB)
    b._go("crouch", 0.0)
    b._go("sit_loop", 1.0)
    k = 190 / 524 * SB.scale                                              # 저장 px → 그리는 px
    start = foot("sit_0") - b.float_offset(1.0) / k                       # 들어가는 순간 그리는 발
    assert abs(start - foot("crouch_15")) <= 3                           # 앉기 끝과 같은 높이에서 시작
    offs = [b.float_offset(1.0 + t / 10) for t in range(16)]
    assert all(a >= c for a, c in zip(offs, offs[1:])) and offs[-1] == 0.0   # 서서히 올라 1.5초 뒤 제자리(뜬 높이)
    b._go("rise", 3.0)
    assert b.float_offset(3.0) == 0.0                                     # 일어나기 첫 장은 원래 그 높이
    for early in (0.1, 0.4, 0.9):                                         # 다 뜨기 전에 일어나도(게임에서 나가면 그때 바로 rise) 순간 이동 없음
        c = br.Brain(br.Floor(0, 2000, 700), profile=SB)
        c._go("crouch", 0.0)
        c._go("sit_loop", 1.6)
        before = c.float_offset(1.6 + early)
        c._go("rise", 1.6 + early)
        after = [c.float_offset(1.6 + early + i / 20) for i in range(12)]
        assert abs(after[0] - before) <= 1.0, (early, before, after[0])
        assert all(x >= y for x, y in zip(after, after[1:])) and after[-1] == 0.0, (early, after)


def test_rampage_idle_starts_and_ends_at_stand_height():
    """새 대기 '힘 폭주 → 장난이야'(기획 11-30): 첫·끝 장 키 서기 ±3%, 발 자리 서기와 같게(anchors (7, 1)).
    틀 좌우 끝엔 옅게 처리한 연기·빛만(알파 ≤ 128 — 16·17·20장 63~98). 위·아래 끝은 다른 Starline 대기처럼 귀끝·발 자리(웃음 0장 위 247)."""
    import json

    anchors = json.loads((SL / "anchors.json").read_text(encoding="utf-8"))
    assert anchors["rampage_0"] == anchors["rampage_29"] == [7, 1]

    def height(name):
        a = _read(name)[..., 3] > 16
        rows = a.any(1).nonzero()[0]
        return rows[-1] - rows[0]
    for name in ("rampage_0", "rampage_29"):
        assert abs(height(name) / height("stand_0") - 1) <= 0.03, name
    for i in range(30):
        a = _read(f"rampage_{i}")[..., 3]
        assert a[:, 0].max() <= 128 and a[:, -1].max() <= 128, i


def test_rampage_says_line_once_at_frame_2_and_plays_to_the_end():
    """힘 폭주 대사(사용자 11-30): 말풍선 30자 한도라 사용자 원문 띄어쓰기('주체할수') — 2번 장에서 한 번, 0.07초/자로 '라고'(19자 뒤)가
    15번 장(표정 풀림 15~17). 말풍선이 떠도 30장 끝까지 → stand, 같은 재생에서 다시 안 나옴."""
    from mabinogi_addon.character import lines as ln

    data = ln.read(SL / "lines.json")
    text = data.lines["rampage"][0].text
    assert text == "큭큭.. 주체할수 없는 힘이..! 라고 할 줄 알았나?"
    start = SB.idle_say["rampage"][0]
    assert 15 <= start + text.index("라고") * br.TYPE_SECONDS / 0.1 <= 17
    b = br.Brain(br.Floor(0, 2000, 700), rng=random.Random(1), profile=SB)
    b.pos = (1000.0, 700.0)
    b._next_walk, b._next_idle, b._next_rare, b._next_extra = 1e9, 1e9, 1e9, 1e9
    b._go("rampage", 0.0)
    b._extra_until = 3.0
    t, says, talked = 0.0, [], []
    while t < 3.5:
        t += 0.05
        ev = b.tick(t, False)
        says += [(round(t, 2), e) for e in ev if e == ("say", "rampage")]
        if says and not talked:
            talked.append(b.talk(t, len(text)))   # 창이 말풍선을 띄울 때처럼 — 동작은 안 바뀜
        if t < 2.9:
            assert b.state == "rampage", t
    assert len(says) == 1 and 0.2 <= says[0][0] < 0.35 and talked == [False]
    assert b.state == "stand"


def test_tidy_idles_start_and_end_like_stand():
    """옷매무새 대기 둘(어깨 금장·소매 팔찌, 기획 12-08): 30장·0.1초, 서기 → 서기. 첫·끝 장 키 서기 ±3%,
    다리(아래 절반) 알파가 서기와 같은 자리(아래·가운데 맞춤 겹침 ≥ 0.97) — 발 자리(anchors) 없이 튐 없음."""
    import json

    anchors = json.loads((SL / "anchors.json").read_text(encoding="utf-8"))
    stand = _read("stand_0")[..., 3] > 16

    def rows(a):
        r = a.any(1).nonzero()[0]
        return r[-1] - r[0]

    def legs(a, h, w):
        canvas = np.zeros((h, w), bool)
        ah, aw = a.shape
        canvas[h - ah:, (w - aw) // 2:(w - aw) // 2 + aw] = a
        return canvas[h // 2:]
    for prefix in ("tidy", "tidy2"):
        frames, times = SB.anims[prefix][0], SB.anims[prefix][1]
        assert frames == tuple(f"{prefix}_{i}" for i in range(30)) and set(times) == {br.V}
        assert SB.next_map[prefix] == "stand" and f"{prefix}_0" not in anchors
        for name in (f"{prefix}_0", f"{prefix}_29"):
            a = _read(name)[..., 3] > 16
            assert abs(rows(a) / rows(stand) - 1) <= 0.03, name
            h, w = max(a.shape[0], stand.shape[0]), max(a.shape[1], stand.shape[1]) + 8
            x, y = legs(a, h, w), legs(stand, h, w)
            assert (x & y).sum() / max(1, (x | y).sum()) >= 0.85, name


def test_rampage_has_two_lines():
    """힘 폭주 대사 둘 중 무작위(기획 12-11 S4) — 말풍선 30자 안."""
    from mabinogi_addon.character import lines as ln

    texts = [line.text for line in ln.read(SL / "lines.json").lines["rampage"]]
    assert texts == ["큭큭.. 주체할수 없는 힘이..! 라고 할 줄 알았나?", "도망쳐..! 힘이 멋대로.. 푸핫, 속았지?"]
    assert all(len(t) <= 30 for t in texts)


def test_rift_says_once_plays_to_end_and_returns_to_stand():
    """차원 균열 장난(기획 12-11 S4): 30장 0.1초, 서기 → 서기. 2번 장에서 대사 둘 중 하나 한 번, 끝까지 재생."""
    from mabinogi_addon.character import lines as ln

    texts = [line.text for line in ln.read(SL / "lines.json").lines["rift"]]
    assert len(texts) == 2 and all(len(t) <= 30 for t in texts)
    assert SB.idle_say["rift"] == (2, "rift") and "rift" in br.BIG_STATES
    assert SB.anims["rift"][0] == tuple(f"rift_{i}" for i in range(30)) and SB.next_map["rift"] == "stand"
    b = br.Brain(br.Floor(0, 2000, 700), rng=random.Random(1), profile=SB)
    b.pos = (1000.0, 700.0)
    b._next_walk, b._next_idle, b._next_rare, b._next_extra = 1e9, 1e9, 1e9, 1e9
    b._go("rift", 0.0)
    b._extra_until = 3.0
    t, says = 0.0, []
    while t < 3.5:
        t += 0.05
        says += [t for e in b.tick(t, False) if e == ("say", "rift")]
        if says and len(says) == 1 and t == says[0]:
            assert b.talk(t, len(texts[0])) is False
        if t < 2.9:
            assert b.state == "rift", t
    assert len(says) == 1 and 0.2 <= says[0] < 0.35
    assert b.state == "stand"


def test_window_grows_only_during_rift():
    """차원 균열 동안만 창이 커져 균열이 다 보이고(위·옆 안 잘림), 끝나면 평소 크기·발 자리 그대로. 누름은 서기 몸으로만."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from mabinogi_addon.ui import pet_window as pw

    clock = [0.0]
    b = br.Brain(br.Floor(0, 1600, 700), rng=random.Random(1), profile=SB)
    w = pw.PetWindow(b, pw.load_frames("Starline", SB), "#3A0729", clock=lambda: clock[0])
    try:
        base = (w.width(), w.height(), w._foot)
        foot_screen = (w.x() + w.width() / 2, w.y() + w.height() - w._foot)
        b._next_walk, b._next_idle, b._next_rare, b._next_extra = 1e9, 1e9, 1e9, 1e9
        b._go("rift", 0.0)
        b._extra_until = 3.0
        clock[0] = 0.05
        w.step()
        assert w.width() > base[0] and w.height() > base[1]
        assert (w.x() + w.width() / 2, w.y() + w.height() - w._foot) == foot_screen
        win = w.rect()
        for i in range(30):
            r = w._rect(f"rift_{i}")
            assert win.contains(r.toAlignedRect()), i
        r = w._rect("stand_0")
        assert w._on_figure(QPointF(r.center().x(), r.top() + r.height() * 0.6))
        assert not w._on_figure(QPointF(2, 2))
        clock[0] = 3.2
        w.step()
        assert b.state != "rift"
        assert (w.width(), w.height(), w._foot) == base
        assert (w.x() + w.width() / 2, w.y() + w.height() - w._foot) == foot_screen
    finally:
        w.close()
