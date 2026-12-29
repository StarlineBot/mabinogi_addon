"""모나 후드티와 레깅스 + '모나의 관객 되기'(기획 12-29 — docs/characters/모나_의상.md '♥200 퀘스트')."""
from __future__ import annotations

import json

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config, paths
from mabinogi_addon.character import affinity as aff
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import lines as ln
from mabinogi_addon.character import quests
from mabinogi_addon.image_io import imread
from mabinogi_addon.ui import pet_window as pw
from scripts import build_mona_video as mv
from test_mona_video import FLOOR, RIGHT, to_corner
from test_quests_more import _controller, cfg  # noqa: F401  (픽스처)

BASE, OUT = mv.OUT, mv.OUT / "outfits" / "hoodie"
QUEST = quests.QUESTS["모나"][200]


def read(folder, name):
    return json.loads((folder / name).read_text(encoding="utf-8"))


META, ANCHORS = read(OUT, "frames.json"), read(OUT, "anchors.json")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def span(folder, anchors, name):
    """발 기준(아래 +) 그림 맨 위·맨 아래 줄."""
    image = imread(folder / f"{name}.webp", cv2.IMREAD_UNCHANGED)
    rows = np.flatnonzero((image[..., 3] > 128).sum(1) >= 3)
    foot = anchors[name][1] - image.shape[0]
    return rows[0] + foot, rows[-1] + foot


# ---- 그림 ----------------------------------------------------------------------------------------
def test_hoodie_has_every_frame_of_every_motion(app):
    """기본 옷과 같은 장 이름 한 벌 — 호감도로 섞이는 동작도 빠짐없이 후드티 그림."""
    files = {p.stem for p in OUT.glob("*.webp")}
    used = {n for names, _times, _loop in br.MONA.anims.values() for n in names}
    assert files == {p.stem for p in BASE.glob("*.webp")} == set(ANCHORS) and used <= files
    assert pw.video_outfit("모나", "hoodie") and not pw.video_outfit("모나", "white_gothic")
    dressed, plain = pw.load_frames("모나", br.MONA, "hoodie"), pw.load_frames("모나", br.MONA)
    assert set(dressed) == set(plain)
    for name in ("stand_0", "caught_52", "lean_70", "cheer_30", "mimic_54", "droop_60", "tease_snack_86", "wobble_40"):
        assert dressed[name] != plain[name], name


def test_same_height_and_floor_as_the_base_outfit():
    base = read(BASE, "anchors.json")
    top, bottom = span(OUT, ANCHORS, "stand_0")
    base_top, base_bottom = span(BASE, base, "stand_0")
    assert abs(top - base_top) <= 3 and abs(bottom - base_bottom) <= 2
    assert abs(META["standH"] - br.MONA_STAND_H) <= 2
    names = [f"{p}_{i}" for p in ("stand", "walk", "surprise", "pet", "crouch", "game", "rise", "lean", "leave", "hips", "stretch",
                                  "caught", "snack", "boo", "cheer", "mimic", "tease_snack") for i in mv.CLIPS[p][1]]
    names += [f"talk_{x}_{k}_0" for x in "abc" for k in ("base", "m1", "m2", "mid", "emph", "emph2", "end1", "end2")]
    off = {n: v for n in names if abs(v := span(OUT, ANCHORS, n)[1]) > 5}
    assert not off, off


def test_joins_within_limit_and_head_does_not_jump_when_sitting():
    assert set(META["loopJoin"]) == {*mv.LOOPS, *mv.JOINS}
    for label, (join, near) in META["loopJoin"].items():
        assert 0 < join <= mv.JOIN_LIMIT * near, label
    tops = [span(OUT, ANCHORS, n)[0] for n in ("crouch_94", "game_4", "rise_0")]   # 게임하기만 몸통이 길던 것을 맞춤
    assert max(tops) - min(tops) <= 2, tops


def test_drag_uses_84_frames_without_a_repeat():
    """끌기 한 바퀴가 84장(기본 85) — 이름 43개에 서로 다른 장, 건너뛰는 간격은 1~2장."""
    source = list(mv.OUTFITS["hoodie"].source["drag"].values())
    assert list(mv.OUTFITS["hoodie"].source["drag"]) == list(range(0, 85, 2)) and source[-1] == 83
    assert {b - a for a, b in zip(source, source[1:])} == {1, 2} and sum(b - a == 1 for a, b in zip(source, source[1:])) == 1


def test_mouths_move_and_hands_stay():
    for x in "abc":
        base = imread(OUT / f"talk_{x}_base_0.webp", cv2.IMREAD_UNCHANGED).astype(int)
        for k in ("m1", "m2"):
            moved = np.abs(imread(OUT / f"talk_{x}_{k}_0.webp", cv2.IMREAD_UNCHANGED).astype(int) - base).max(2) > 40
            ys, xs = np.nonzero(moved)
            assert moved.sum() >= (20 if k == "m1" else 150), (x, k, moved.sum())
            assert np.ptp(xs) <= 60 and np.ptp(ys) <= 45, (x, k)


# ---- 퀘스트 --------------------------------------------------------------------------------------
def full(value, cleared, **extra):
    return aff.Affinity.load({"rules": 2, "value": value, "clearedStage": cleared, **extra}, key="모나")


def test_quest_opens_200_and_then_stops_at_299():
    a = full(199, 175)                          # 옛 저장(이미 199)도 이어짐
    assert quests.of("모나", 200) is QUEST and quests.state(a, "모나") == "offer" and a.take()
    assert not a.quest_complete(QUEST.goals)
    days = QUEST.daily_limit("late_night")
    assert days == 1 and a.count("late_night", QUEST.goals, "2026-12-29", days)
    assert not a.count("late_night", QUEST.goals, "2026-12-29", days)          # 밤은 하루 한 번
    assert a.count("late_night", QUEST.goals, "2026-12-30", days)
    for _ in range(3):
        assert a.count("corner_30m", QUEST.goals, "2026-12-30", QUEST.daily_limit("corner_30m"))
    assert quests.state(a, "모나") == "done" and a.claim(QUEST.goals) and a.stage == 200
    for day in range(40):
        a._roll(f"day-{day}")
        a._add(10)
    assert a.value == 299 and a.at_ceiling() and quests.state(a, "모나") is None
    assert (again := aff.Affinity.load(a.to_dict(), key="모나")).value == 299 and again.stage == 200


@pytest.mark.parametrize("lean", [False, True])
def test_both_corner_poses_count_minutes(lean):
    """구석에서 게임하기도 화면 끝에 기대기도 1분마다 corner_minute(= corner_30m 칸)."""
    for seed in range(24):
        b, t, _seen = to_corner(seed, 1300)
        if b.frame(t).startswith("lean") == lean:
            break
    b.boss = True
    minutes = 0
    for _ in range(130 * 20):
        minutes += sum(e[0] == "corner_minute" for e in b.tick(t, True) or ())
        t += .05
    assert b.frame(t).startswith("lean") == lean and minutes == 2


def test_offer_then_claim_puts_the_hoodie_on(app, cfg, monkeypatch):  # noqa: F811
    ctrl, fake = _controller(monkeypatch, "모나", 199, 6)
    try:
        assert fake.marks[-1] == "offer"
        ctrl._on_events([("quest_click",)])
        assert ctrl.affinity.taken and fake.said[-1] == "나 지금 연승 중~ 특별석 줄 테니까 구경해, 허접!"
        assert "게임 중 구석에서 30분 함께 0/3" in fake.notes[-1] and "밤 10시 넘어 함께 있기(하루 1번) 0/2" in fake.notes[-1]
        for _ in range(90):
            ctrl._on_events([("corner_minute",)])
        assert ctrl.affinity.progress["corner_30m"] == 3
        ctrl.affinity.progress["late_night"] = 2
        ctrl._save_affinity()
        for _ in range(10):
            ctrl._on_events([("quest_click",)])
            if fake.said[-1] == "다 봤지? 이게 실력 차이야~":
                break
        assert config.load_outfit("모나") == ""                       # 옷은 첫 줄 뒤
        ctrl._on_events([("quest_click",)])
        assert config.load_outfit("모나") == "hoodie" and fake.said[-1] == "짠~ 연승할 때 입는 옷! 넌 입을 일 없지~?"
        assert ctrl.affinity.stage == 200
    finally:
        ctrl.window = None
        ctrl.shutdown()


# ---- 대사 ----------------------------------------------------------------------------------------
def test_every_line_is_in_the_script_and_no_tsundere_habits():
    """앱 대사 = 대사집 표. 사용자 12-29 '츤데레 요소가 별로' — '흥'과 말 더듬기('쓰, 쓰다듬지')가 없음."""
    data = ln.read(BASE / "lines.json")
    doc = (paths.resource_dir().parents[2] / "docs/characters/모나_대사.md").read_text(encoding="utf-8")
    head, _, tail = doc.partition("## 츤데레로 들리는 대사 바꾸기")
    table = head + tail[tail.index("## 호감도가 열릴 때"):]
    for situation, items in data.lines.items():
        for line in items:
            for text in (line.text, *line.more):
                assert f"| {text} |" in table, (situation, text)
                assert "흥" not in text and "쓰, 쓰" not in text and "봐, 봤" not in text, text
    assert data.lines["pet_during"][0].text == "쓰…다…듬…지…마…!"


def test_window_draws_the_hoodie_with_the_same_foot(app):
    w = pw.PetWindow(br.Brain(br.Floor(0, RIGHT, FLOOR), profile=br.MONA), pw.load_frames("모나", br.MONA, "hoodie"), "#E8478F")
    plain = pw.PetWindow(br.Brain(br.Floor(0, RIGHT, FLOOR), profile=br.MONA), pw.load_frames("모나", br.MONA), "#E8478F")
    assert abs(w._sprite.height() - plain._sprite.height()) <= 2 and abs(w._sprite.bottom() - plain._sprite.bottom()) <= 2
    w.close()
    plain.close()
