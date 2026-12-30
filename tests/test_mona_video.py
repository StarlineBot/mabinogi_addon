"""모나 공개(기획 12-27 — scripts/build_mona_video 결과를 앱 폴더 assets/characters/모나/에)."""
from __future__ import annotations

import json
import os
import random
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication

from mabinogi_addon import paths
from mabinogi_addon.character import affinity as aff
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import lines as ln
from mabinogi_addon.character import memories, outfits, quests, roster, stickers
from mabinogi_addon.image_io import imread
from mabinogi_addon.ui import pet_window as pw
from scripts import build_mona_video as mv

OUT = mv.OUT
META = json.loads((OUT / "frames.json").read_text(encoding="utf-8"))
ANCHORS = {n: tuple(v) for n, v in json.loads((OUT / "anchors.json").read_text(encoding="utf-8")).items()}
RIGHT, FLOOR = 1600, 700


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def frames(app):
    return pw.load_frames("모나", br.MONA)


def image(name):
    return imread(OUT / f"{name}.webp", cv2.IMREAD_UNCHANGED)


def span(name):
    """발 기준(아래 +) 그림 맨 위·맨 아래 줄."""
    im = image(name)
    rows = np.flatnonzero((im[..., 3] > 128).sum(1) >= 3)
    base = ANCHORS[name][1] - im.shape[0]
    return rows[0] + base, rows[-1] + base


# ---- 그림 ----------------------------------------------------------------------------------------
def test_every_frame_is_there_and_used():
    files = {p.stem for p in OUT.glob("*.webp")}
    want = {f"{p}_{i}" for p, (_f, ids) in mv.CLIPS.items() for i in ids}
    want |= {f"talk_{x}_{k}_0" for x in "abc" for k in ("base", "blink", "m1", "m2", "mid", "emph", "emph2", "end1", "end2")}
    assert files == want == set(ANCHORS)
    used = {n for names, times, _loop in br.MONA.anims.values() for n in names}
    assert used <= files
    assert files - used <= {f"lean_{i}" for i in range(0, 96, 2)}
    for names, times, _loop in br.MONA.anims.values():
        assert len(names) == len(times)


def test_loops_and_joins_within_limit():
    assert set(META["loopJoin"]) == {*mv.LOOPS, *mv.JOINS}
    for label, (join, near) in META["loopJoin"].items():
        assert 0 < join <= mv.JOIN_LIMIT * near, label


def test_odd_cycles_keep_an_even_pace():
    """한 바퀴가 홀수 장(걷기 29·떨며 참기 11)이면 두 바퀴를 2장 간격으로 — 어디서도 같은 장이 이어지거나 건너뛰지 않음."""
    for state, start, n in (("walk", 0, 29), ("pet_loop", 44, 11)):
        ids = [int(x.rsplit("_", 1)[1]) - start for x in br.MONA.anims[state][0]]
        assert sorted(ids) == list(range(n))
        assert all((b - a) % n == 2 for a, b in zip(ids, ids[1:] + ids[:1])), ids


def test_same_ruler_as_dare_and_feet_on_floor():
    top, bottom = span("stand_0")
    assert abs(bottom - top + 1 - 380) <= 4 and META["standH"] == br.MONA_STAND_H
    names = [f"{p}_{i}" for p in ("stand", "walk", "surprise", "pet", "crouch", "game", "rise", "lean", "leave", "hips", "stretch",
                                  "caught", "snack", "boo", "cheer", "mimic", "tease_snack") for i in mv.CLIPS[p][1]]
    names += [f"talk_{x}_{k}_0" for x in "abc" for k in ("base", "m1", "m2", "mid", "emph", "emph2", "end1", "end2")]
    off = {n: v for n in names if abs(v := span(n)[1]) > 5}   # 떠나기 28~36장은 뒤꿈치로 밀며 5 저장 px(화면 약 2px)
    assert not off, off


def test_walk_speed_matches_the_planted_foot():
    assert br.MONA_WALK_SPEED == pytest.approx(br.STARLINE_WALK_SPEED * META["walk01"] / 19.2, abs=.1)


def test_grabbing_does_not_lift_the_head_and_release_keeps_it(frames):
    """끌기 그림은 영상에서 떠 있지만 정수리를 서 있기 높이에 맞춤. 떨어지는 장은 양갈래가 솟아 있어 정수리 줄(headTop)을 따로 앎."""
    assert abs(span("drag_40")[0] - span("stand_0")[0]) <= 12
    assert abs(span("droop_40")[0] - span("drag_40")[0]) <= 3   # 늘어짐도 같은 높이
    w = pw.PetWindow(br.Brain(br.Floor(0, RIGHT, FLOOR), profile=br.MONA), frames, "#E8478F")
    assert w._tops["fall_14"] == pytest.approx(META["headTop"]["fall_14"]) and META["headTop"]["fall_14"] > 80
    w.close()


def test_mouths_move_in_all_three_talks():
    """말하기 세 벌: 다문 몸에 입만 합성 — 입 칸만 바뀌고(손·머리 그대로) 실제로 움직임."""
    for x in "abc":
        base = image(f"talk_{x}_base_0").astype(int)
        for k in ("m1", "m2"):
            moved = np.abs(image(f"talk_{x}_{k}_0").astype(int) - base).max(2) > 40
            ys, xs = np.nonzero(moved)
            assert moved.sum() >= (20 if k == "m1" else 150), (x, k, moved.sum())
            assert np.ptp(xs) <= 60 and np.ptp(ys) <= 45, (x, k)


def test_skirt_stays_filled_when_sitting():
    """쪼그려 앉아 있는 동안(MO13 50장부터·MO14·MO15 8장까지) 두 종아리 사이는 어두운 치마 천으로 메워져 있음(영상을 메운 자리가
    줄인 그림에서도 안 샘) — 장마다 가운데 줄에 살색도 빈칸도 없음."""
    def shin_gap(name):
        im = image(name)
        cx = round(im.shape[1] / 2 - ANCHORS[name][0])
        foot = im.shape[0] - ANCHORS[name][1]
        patch = im[foot - 50:foot - 30, cx - 3:cx + 4]
        b, g, r = (patch[..., c].astype(int) for c in range(3))
        return int(((patch[..., 3] < 200) | ((r > 150) & (g > 100))).sum())
    sit = [("crouch", i) for i in range(50, 96, 2)] + [("game", i) for i in range(4, 90, 2)] + [("rise", i) for i in range(0, 10, 2)]
    bad = {n: v for p, i in sit if (v := shin_gap(n := f"{p}_{i}")) > 0}
    assert not bad, bad


# ---- 구석 두 자세 --------------------------------------------------------------------------------
def to_corner(seed, x, corner=None, until=("sit_loop",), stage=75):
    b = br.Brain(br.Floor(0, RIGHT, FLOOR), corner=corner, rng=random.Random(seed), profile=br.MONA, lean_half=70.0)
    b.pos, b.stage = (x, FLOOR), stage
    t, seen = 0.0, []
    while t < 40 and b.state not in until:
        b.tick(t, True)
        seen.append((b.state, b.frame(t), b.flipped(), b.pos[0]))
        t += .05
    return b, t, seen


@pytest.mark.parametrize("x", [300, 1300])
def test_both_corner_poses_come_and_lean_touches_the_edge(x):
    left, kinds = x < RIGHT / 2, set()
    for seed in range(24):
        b, t, seen = to_corner(seed, x)
        lean = b.frame(t).startswith("lean")
        kinds.add(lean)
        assert b.pos[0] == ((70 if left else RIGHT - 70) if lean else (150 if left else RIGHT - 150))
        assert b.flipped() == (lean and left)
        assert {f.split("_")[0] for s, f, _fl, _p in seen if s == "crouch"} == ({"lean"} if lean else {"crouch"})
        for k in range(200):   # 게임에서 나감 → 같은 자세에서 일어나 서기로
            b.tick(t := t + .05, False)
            if b.state == "rise":
                assert b.frame(t).startswith("leave" if lean else "rise") and b.flipped() == (lean and left)
            if b.state not in ("sit_loop", "rise"):
                break
        assert b.state == "stand" and not b.flipped()
    assert kinds == {True, False}


def test_dragged_corner_is_always_the_game():
    for seed in range(24):
        b, t, _seen = to_corner(seed, 300, corner=(500.0, 200.0))
        assert b.frame(t).startswith("game") and b.pos == (500.0, FLOOR) and not b.flipped()


def test_pose_does_not_switch_while_getting_up():
    for seed in range(24):
        b, t, _seen = to_corner(seed, 1300)
        kind = b.frame(t).split("_")[0]
        while b.state != "rise":
            b.tick(t := t + .05, False)
        while b.state == "rise":   # 일어나는 중 다시 게임으로
            assert b.frame(t).startswith("leave" if kind == "lean" else "rise")
            b.tick(t := t + .05, True)


@pytest.mark.parametrize("x", [300, 1300])
def test_leaning_figure_touches_the_screen_edge_and_window_stays_inside(frames, x):
    """그림이 화면 끝에 닿고 잘리지 않음(왼쪽 끝은 뒤집힘), 창·말풍선은 화면 안. 클릭 판정도 뒤집힌 그림을 따라감."""
    clock = [0.0]
    for seed in range(24):
        b = br.Brain(br.Floor(0, RIGHT, FLOOR), rng=random.Random(seed), profile=br.MONA)
        b.pos, b.stage = (x, FLOOR), 75
        clock[0] = 0.0
        w = pw.PetWindow(b, frames, "#E8478F", game_front=lambda: True, clock=lambda: clock[0], outline="#2A1830")
        assert b.lean_half == pytest.approx(META["leanRight"] * w._k())
        while clock[0] < 40 and b.state != "sit_loop":
            w.step()
            clock[0] += .05
        for _ in range(40):
            w.step()
            clock[0] += .05
        name = b.frame(clock[0])
        if not name.startswith("lean"):
            assert w._dx == pytest.approx(b.pos[0] - b.floor.clamp_x(b.pos[0], w._ww / 2))
            w.close()
            continue
        w.say("구경 중이야. 너 하는 거 웃겨~", clock[0])
        shot = QImage(w.size(), QImage.Format.Format_ARGB32_Premultiplied)
        shot.fill(0)
        clock[0] += .6
        w.step()
        w.render(shot)
        assert 0 <= w.x() and w.x() + w.width() <= RIGHT
        a = np.frombuffer(shot.constBits(), np.uint8).reshape(shot.height(), shot.bytesPerLine() // 4, 4)[..., 3]
        body = np.flatnonzero((a[-150:] > 128).any(0)) + w.x()
        edge = body[0] if x < RIGHT / 2 else RIGHT - 1 - body[-1]
        assert 0 <= edge <= 3, edge
        assert w._bubble_rect.left() >= 0 and w._bubble_rect.right() <= w.width()
        face = QPointF(b.pos[0] - w.x(), w._sprite.top() + 60)
        assert w._on_figure(face)
        w.close()
        return
    raise AssertionError("기대기가 안 나옴")


# ---- 대사·목소리·모션 ----------------------------------------------------------------------------
def test_lines_alerts_and_voice_pack():
    from mabinogi_addon.ui import notifier
    text = (OUT / "lines.json").read_text(encoding="utf-8")
    raw, data = json.loads(text), ln.parse(text)
    assert text == (paths.resource_dir().parents[2] / "docs/characters/assets/모나/lines.json").read_text(encoding="utf-8")
    assert data.character == "모나" and sum(map(len, data.lines.values())) == sum(map(len, raw["lines"].values())) == 109
    assert "click_sleep" not in data.lines
    sounds = {p.name for p in (paths.resource_dir() / "sounds" / "발랄한 여성").glob("*.mp3")}
    assert len(sounds) == 14 and set(data.alerts) == sounds
    assert "발랄한 여성" in notifier.list_voice_packs() and roster.by_pack("발랄한 여성") is roster.MONA
    assert {key for _frame, key in br.MONA.idle_say.values()} == {"hips", "stretch", "caught", "snack", "boo", "cheer", "mimic", "tease_snack"} <= set(data.lines)
    assert {"click_sit2", "drag2", "tease_snack2"} <= set(data.lines)
    assert {x.stage for x in data.lines["stage_up"]} == set(aff.free_for("모나"))   # 열리는 구간마다 한마디


def test_alert_words_match_the_recording_script_and_outlast_the_sound(frames):
    """말풍선 알림 = 녹음 대본(12-28 다시 녹음), 말풍선은 소리(128k 고정)보다 오래 떠 있고 글이 창 안에 다 들어감."""
    root = paths.resource_dir().parents[2] / "docs/characters"
    data = ln.read(OUT / "lines.json")
    script = dict(re.findall(r"^\| (\S.*?\.mp3) \| [^|]+ \| ([^|]+?) \|", (root / "모나_대사.md").read_text(encoding="utf-8"), re.M))
    assert len(script) == 14 and {k: v[0] for k, v in data.alerts.items()} == script
    clock = [1.0]
    w = pw.PetWindow(standing(0), frames, "#E8478F", game_front=lambda: False, clock=lambda: clock[0], outline="#2A1830")
    w._timer.stop()
    for name, (text,) in data.alerts.items():
        raw = (paths.resource_dir() / "sounds" / "발랄한 여성" / name).read_bytes()
        tag = 10 + sum((b & 127) << s for b, s in zip(raw[6:10], (21, 14, 7, 0))) if raw[:3] == b"ID3" else 0   # 앞머리 태그는 소리가 아님
        sound = (len(raw) - tag) * 8 / 128_000
        assert 2.5 < sound < 4.2, name
        w.say(text, clock[0])
        assert w._bubble[2] - w._bubble[1] > max(sound, len(text) * br.TYPE_SECONDS) + 1, name
        clock[0] += 3
        w.grab()
        assert w._bubble_rect.left() >= 0 and w._bubble_rect.top() >= 0 and w._bubble_rect.right() <= w.width(), name
        clock[0] += 10
    w.close()


def test_idle_motions_and_when_they_speak():
    assert set(br.MONA.idle_states) == {"hips", "stretch", "caught", "snack", "boo", "cheer", "mimic", "tease_snack"}
    at = {s: br.MONA.anims[s][0][i] for s, (i, _k) in br.MONA.idle_say.items()}
    assert at == {"hips": "hips_18", "stretch": "stretch_66", "caught": "caught_52", "snack": "snack_48",
                  "boo": "boo_24", "cheer": "cheer_30", "mimic": "mimic_54", "tease_snack": "tease_snack_30"}
    for s in at:
        assert s in br.STANDING and br.MONA.next_map[s] == "stand" and br.MONA.anims[s][2] is False


def test_three_talk_sets_are_random_and_no_sleep():
    seen = set()
    for seed in range(40):
        b = br.Brain(br.Floor(0, RIGHT, FLOOR), rng=random.Random(seed), profile=br.MONA)
        b.tick(0.0, False)
        assert b.talk(.1, 12)
        seen.add(re.match(r"talk_(\w)_", b.frame(.4)).group(1))
    assert seen == set("abc")
    assert br.MONA.doze_state is None and not {"sleep_down", "sit_doze", "sit_drowsy"} & set(br.MONA.anims)
    assert br.MONA.anims["surprise"][0][0] == "surprise_6" and not br.MONA.pet_shake


# ---- 등록·호감도 ---------------------------------------------------------------------------------
def test_roster_card_and_empty_menus(app):
    from mabinogi_addon.ui import character_tab as ct
    mona = roster.MONA
    assert [c.name for c in roster.ROSTER][7:9] == ["비요른", "모나"] and mona in roster.playable()
    assert (mona.key, mona.pack, mona.color, mona.outline) == ("모나", "발랄한 여성", "#E8478F", "#2A1830")
    art, frame = (QPixmap(str(OUT / f)) for f in ("card.png", "frame.png"))
    assert (art.width(), art.height(), frame.width(), frame.height()) == (438, 547, 487, 603)
    pixmap, rect = ct.card_frame(mona)
    assert rect.x() == -9.6 and abs(pixmap.width() / 2 - rect.width()) <= 1
    assert [(o.key, o.level) for o in outfits.of("모나")] == [("", 0), ("hoodie", 200), ("white_gothic", 300)]
    assert stickers.names(mona) == ("인사", "놀림", "인정", "고마움", "사과", "떼쓰기")   # 12-28
    assert list(quests.QUESTS["모나"]) == [200]   # 12-29 (300은 옷 영상 뒤)


def outfit_card(key):
    return imread(OUT / outfits.asset("모나", key, "card.png").split("/", 1)[1], cv2.IMREAD_UNCHANGED)


@pytest.mark.parametrize("key", ["hoodie", "white_gothic"])
def test_outfit_card_lines_up_with_the_base_card(key):
    """얼굴 크기·눈높이가 기본 카드와 같고(±1px), 머리 장식 위에 여백이 있고, 배경은 비고 옷은 안 뚫림."""
    base, card = outfit_card(""), outfit_card(key)
    assert card.shape == base.shape == (547, 438, 4)
    face = cv2.cvtColor(base[150:270, 155:285, :3], cv2.COLOR_BGR2GRAY)
    hit = cv2.matchTemplate(cv2.cvtColor(card[140:280, 145:295, :3], cv2.COLOR_BGR2GRAY), face, cv2.TM_CCOEFF_NORMED)
    _low, score, _p, (x, y) = cv2.minMaxLoc(hit)
    assert score > .95 and abs(x - 10) <= 1 and abs(y - 10) <= 1
    alpha = card[..., 3]
    top = int(np.flatnonzero((alpha > 128).any(1))[0])
    assert 36 <= top <= 48 and not alpha[:30].any()
    assert alpha[330:540, 190:250].min() == 255                    # 가슴·허리(흰 블라우스가 배경으로 지워지지 않음)
    clear = alpha == 0
    assert clear[60:110, :30].all()
    gap = base[190:270, 120:310, 3] == 0   # 목 양옆 머리카락 사이(기본 카드에서 빈 칸) — 옷에 가리지 않는 높이
    assert gap.sum() > 500 and clear[190:270, 120:310][gap].mean() > .7   # 후드·리본이 조금 가림
    # 배경 회색(239 안팎, 붉은 기운 없음)이 불투명한 덩어리로 남지 않음
    grey = (np.abs(card[..., :3].astype(int) - 239).max(2) <= 5) & (alpha > 200)
    grey[290:] = False   # 옷 칸은 위에서 봄
    n, _lab, stats, _c = cv2.connectedComponentsWithStats(grey.astype(np.uint8), connectivity=8)
    assert n == 1 or stats[1:, cv2.CC_STAT_AREA].max() < 20


def test_wardrobe_shows_two_locked_outfits_and_the_body_stays_base(app, frames, tmp_path, monkeypatch):
    """옷장: 1·2차 잠긴 카드(비요른과 같은 서랍) — 199에서는 못 고르고, 저장값이 있어도 몸은 기본 그림."""
    from mabinogi_addon import config
    from mabinogi_addon.ui import character_tab as ct
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"character": {"affinity": {"모나": {"rules": 2, "value": 199, "clearedStage": 175}}}}), encoding="utf-8")
    read, write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: read(cfg))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: write(data, cfg))
    tab = ct.CharacterTab()
    tab.resize(1100, 900)
    tab.show()
    card = next(c for c in tab.cards if c.character is roster.MONA)
    tab.menu_pressed(card, "wardrobe")
    cells = tab.drawer.cells
    assert tab.open_panel() == "wardrobe" and [c.outfit.key for c in cells] == ["hoodie", "white_gothic"]
    assert [(c.unlocked, c.caption(), c._art.isNull()) for c in cells] == [(False, "1차", False), (False, "2차", False)]
    cells[0].picked.emit(cells[0].outfit)
    assert config.load_outfit("모나") == "" and tab.drawer.notice == "1차 옷은 더 친해지면 열려요"
    tab.close()
    dressed = pw.load_frames("모나", br.MONA, "white_gothic")   # 영상 전인 옷(고스로리)은 몸이 기본 그림
    assert set(dressed) == set(frames) and dressed["stand_0"] == frames["stand_0"]


def test_voice_files_are_level_with_the_other_companions():
    """소리 14개 크기 −20 LUFS ±0.5, 최고값 0 dB 아래(사용자 12-28 '다른 동행이랑 맞추고'), 14개 모두 원본에서 바뀜.
    ffmpeg가 있으면 실제 파일을 재서 기록과 견주고, 없으면 파일 지문이 기록과 같은지만 봄
    (기록 만들기: docs/characters/도구/모나_목소리_크기.py.txt)."""
    import hashlib
    import shutil
    import subprocess
    from pathlib import Path
    record = json.loads((Path(__file__).parent / "data/mona_voice_loudness.json").read_text(encoding="utf-8"))
    files = {p.name: p for p in (paths.resource_dir() / "sounds" / "발랄한 여성").glob("*.mp3")}
    assert len(files) == 14 and set(files) == set(record)
    for name, path in files.items():
        want = record[name]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == want["sha256"] != want["source_sha256"], name
        assert abs(want["lufs"] + 20) <= .5 and want["peak"] < 0, name
        if shutil.which("ffmpeg"):
            out = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"],
                                 capture_output=True, check=True).stderr.decode("utf-8", "replace")
            out = out[out.rindex("Summary:"):]
            lufs, peak = (float(re.search(p, out)[1]) for p in (r"I:\s+(-?[\d.]+) LUFS", r"Peak:\s+(-?[\d.]+) dBFS"))
            assert abs(lufs - want["lufs"]) <= .2 and abs(peak - want["peak"]) <= .2, (name, lufs, peak)


def test_affinity_opens_free_stages_and_stops_before_the_outfit():
    """50~150은 퀘스트 없이 닿으면 바로 열림, 200은 옷 퀘스트라 199에서 멈추고 '!'(12-29)."""
    a = aff.Affinity.load({}, key="모나")
    opened = []
    for day in range(60):
        a._roll(f"day-{day}")
        for _ in range(10):
            a._add(1)
            assert quests.state(a, "모나") == ("offer" if a.value == 199 else None)
            assert a.stage == max(s for s in (0, 50, 75, 100, 125, 150, 175) if s <= a.value)
            opened += [a.stage] if a.stage not in opened else []
    assert opened == [0, 50, 75, 100, 125, 150, 175] and aff.max_for("모나") == 300
    assert a.value == 199 and a.at_ceiling()
    again = aff.Affinity.load(a.to_dict(), key="모나")
    assert (again.value, again.stage) == (199, 175)
    assert [(r.stage, r.mode) for r in memories.test_rows("모나", "모나")] == [
        (50, "free"), (75, "free"), (100, "free"), (125, "free"), (150, "free"), (175, "free"), (200, "quest"), (300, "locked")]


# ---- 호감도로 섞이는 것(기획 12-28 — 교체가 아니라 무작위) ------------------------------------------
def standing(stage, seed=0):
    b = br.Brain(br.Floor(0, RIGHT, FLOOR), rng=random.Random(seed), profile=br.MONA)
    b.stage = stage
    b.tick(0.0, False)
    return b


@pytest.mark.parametrize("stage, extra", [(0, set()), (50, {"caught"}), (75, {"caught"}), (100, {"caught", "cheer"}),
                                          (125, {"caught", "cheer", "mimic"}), (150, {"caught", "cheer", "mimic"}),
                                          (175, {"caught", "cheer", "mimic", "tease_snack"})])
def test_idle_pool_grows_with_the_stage(stage, extra):
    want, got = {"hips", "stretch", "snack", "boo"} | extra, set()
    for seed in range(120):
        b = standing(stage, seed)
        b._pick_idle(1.0)
        got.add(b.state)
    assert got == want


@pytest.mark.parametrize("value", [49, 74, 99, 124, 149, 174])
def test_one_point_opens_the_next_stage(value):
    a = aff.Affinity.load({"rules": 2, "value": value, "clearedStage": aff.Affinity.load({"value": value}, key="모나").stage}, key="모나")
    assert a.stage < value + 1
    a._add(1)
    assert a.stage == value + 1


# ---- 열린 것을 볼 수 있게(사용자 12-28 '호감도에 따른 모션 적용이 안 된 것 같다') -------------------
STAGE_STATES = {50: "caught", 75: "crouch2", 100: "cheer", 125: "mimic", 150: "drag2", 175: "tease_snack"}


def roaming(stage, x=800, corner=None, seed=0):
    b = standing(stage, seed)
    b._go("stand", 0.5)
    b.pos, b.corner, b._target, b._next_walk = (x, FLOOR), corner, None, 4.0
    b.tick(1.0, False)
    assert b.state == "stand"
    return b


def play(b, start, seconds, game=False, dt=0.05):
    out, t = [], start
    while t < start + seconds:
        says = [e[1] for e in b.tick(t, game) if e[0] == "say"]
        out.append((t, b.state, b.frame(t).split("_")[0], says))
        t += dt
    return out


def test_every_free_stage_has_something_to_show(frames):
    from mabinogi_addon.character import motions
    items = motions.reveals("모나")
    assert {r.stage: r.state for r in items} == STAGE_STATES and set(STAGE_STATES) == set(aff.free_for("모나"))
    gates = {**{n: s for s, n in br.MONA.stage_idle}, br.MONA.alt_sit_stage: "crouch2", br.MONA.alt_drag_stage: "drag2"}
    assert gates == STAGE_STATES   # 실제로 섞이는 조건과 같은 표
    assert all(r.still in frames and r.still in br.MONA.anims[r.state][0] + br.MONA.anims.get("sit_loop2")[0] for r in items)


@pytest.mark.parametrize("stage", [50, 100, 125, 175])
def test_new_idle_plays_right_after_the_stage_line(stage):
    """구간 오름 말풍선이 사라지고 서면 무작위 차례를 기다리지 않고 그 동작부터 한 번, 말풍선도 평소처럼."""
    for seed in range(8):
        b = roaming(stage, seed=seed)
        assert b.talk(1.0, 20)
        b.bubble_until(5.0)
        b.debut(STAGE_STATES[stage], 1.0)
        log = play(b, 1.05, 9.0)
        begun = next(t for t, state, _p, _s in log if state == STAGE_STATES[stage])
        assert 5.0 <= begun <= 6.5, (seed, begun)
        assert any(says and says[0].startswith(STAGE_STATES[stage]) for _t, _st, _p, says in log)
        assert b._debut is None


def test_new_idle_waits_out_the_game():
    """게임 중 열리면(대부분 이때) 게임이 끝나고 처음 서 있을 때 한 번."""
    b = roaming(100)
    log = play(b, 1.0, 12.0, game=True)
    assert log[-1][1] == "sit_loop"
    b.debut("cheer", 13.0)
    assert "cheer" not in {st for _t, st, _p, _s in play(b, 13.0, 20.0, game=True)}
    after = [st for _t, st, _p, _s in play(b, 33.0, 12.0)]
    assert "cheer" in after and not {"hips", "stretch", "snack", "boo", "caught"} & set(after[:after.index("cheer")])


@pytest.mark.parametrize("x, corner", [(300, None), (1300, None), (1300, (500.0, FLOOR))])
def test_opened_leaning_walks_to_the_edge_and_comes_back(x, corner):
    b = roaming(75, x, corner)
    b.debut("crouch2", 1.0)
    log = play(b, 1.05, 25.0)
    seen = [p for _t, _st, p, _s in log]
    assert "lean" in seen and "leave" in seen and "game" not in seen and seen.index("lean") < seen.index("leave")
    leaning = next(t for t, _st, p, _s in log if p == "lean")
    c = roaming(75, x, corner)
    c.debut("crouch2", 1.0)
    play(c, 1.05, leaning + 1.0 - 1.05)
    side = c.pos[0]
    assert abs(side - (c.lean_half if x < 800 else RIGHT - c.lean_half)) <= 2, side
    assert b._goal == "roam" and not b._visit and b.corner == corner
    assert "caught" not in seen[:seen.index("lean")]


def test_leaning_visit_gives_way_to_game_and_grab():
    b = roaming(75, 1300)
    assert b.show_stage("crouch2", 1.0)
    play(b, 1.05, 6.0)
    assert b.state in br.SIT_ALT and b._visit
    log = play(b, 7.1, 30.0, game=True)   # 게임이 앞으로 오면 그대로 구석 자리
    assert not b._visit and b._goal == "corner" and log[-1][1] == "sit_loop"
    b = roaming(75, 1300)
    b.show_stage("crouch2", 1.0)
    play(b, 1.05, 6.0)
    b.press(7.1, b.pos[0], FLOOR - 100)
    b.move(7.2, b.pos[0], FLOOR - 170)
    b.release(7.5)
    assert b._goal == "roam" and b.corner is None   # 잡아 옮겨도 구석 자리로 저장되지 않음


def test_leaning_visit_skips_an_edge_under_the_game():
    b = roaming(75, 1300)
    b.tick(1.1, False, blocked=((1100, RIGHT),))
    assert not b.show_stage("crouch2", 1.2) and b._goal == "roam" and not b._visit


def test_opened_droop_comes_on_the_next_grab_once():
    kinds = []
    for seed in range(20):
        b = roaming(150, seed=seed)
        b.debut("drag2", 1.0)
        assert b.state == "stand"
        b.press(1.1, 800, FLOOR - 100)
        assert ("say", "drag2") in b.move(1.2, 800, FLOOR - 170) and b._debut is None
        b._dragging, b._press = False, None
        b._go("stand", 1.3)
        b.press(1.4, 800, FLOOR - 100)
        b.move(1.5, 800, FLOOR - 170)
        kinds.append(b._drag_alt)
    assert set(kinds) == {True, False}   # 그다음은 무작위 그대로


def test_memory_cells_show_what_opened(app, tmp_path, monkeypatch):
    """동행 탭 추억 — 다른 동행처럼 1차~6차 모션, 못 연 것은 잠김. 누르면 펫이 그 동작을 함."""
    from mabinogi_addon import config
    from mabinogi_addon.ui import card_menu, character_controller as cc
    a = aff.Affinity.load({"rules": 2, "value": 110, "clearedStage": 100}, key="모나")
    items = memories.memories("모나", a)
    assert [(m.stage, m.title, m.unlocked, m.order) for m in items] == [
        (50, "들킨 기지개", True, 1), (75, "화면 끝에 기대기", True, 2), (100, "거꾸로 응원", True, 3),
        (125, "네 흉내", False, 4), (150, "늘어지기", False, 5), (175, "과자 메롱", False, 6)]
    assert all(m.sub == f"{m.order}차 모션" and not card_menu.memory_image("모나", m).isNull() for m in items)

    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", path)
    real_read, real_write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: real_write(data, path))
    config.save_voice_pack("발랄한 여성")
    config.save_character(pet=True, affinity=("모나", {"rules": 2, "value": 99, "clearedStage": 75}))
    monkeypatch.setattr(config, "load_affinity_rules", lambda *a, **k: {"action_chance": 0})   # 앱 켜기·말 점수로 먼저 오르지 않게
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    ctrl.start()
    try:
        b = ctrl.window.brain
        ctrl.affinity._add(1)
        ctrl._save_affinity()
        assert b.stage == 100 and b._debut == "cheer"   # 구간이 오르면 새 동작부터
        b._debut = None
        b._goal, b._visit = "roam", False
        b._go("stand", ctrl._clock())
        assert ctrl.preview_motion(items[2].motion.key) and b.state == "cheer"
        assert ctrl.preview_motion(items[0].motion.key) and b.state == "caught"
    finally:
        ctrl.shutdown()
        if ctrl.window is not None:
            ctrl.window.close()


def test_creator_list_marks_the_stage(frames):
    from mabinogi_addon.character import motion_catalog as mc
    rows = mc.entries("모나", br.MONA, (), lambda n: n in frames)
    assert [(k, t.split()[0]) for g, k, t in rows if g == "호감도 모션"] == [(s, f"♥{n}") for n, s in STAGE_STATES.items()]
    assert len({k for _g, k, _t in rows}) == len(rows)


def test_leaning_waits_for_its_stage():
    def kinds(stage):
        out = set()
        for seed in range(24):
            b, t, _seen = to_corner(seed, 1300, stage=stage)
            out.add(b.frame(t).split("_")[0])
        return out
    assert kinds(50) == {"game"} and kinds(75) == {"game", "lean"}


def test_clicking_in_the_corner_speaks_for_that_pose():
    for seed in range(12):
        b, t, _seen = to_corner(seed, 1300)
        lean = b.frame(t).startswith("lean")
        b.press(t, *b.pos)
        assert ("say", "click_sit2" if lean else "click_sit") in b.release(t)


def drag(b, t):
    b.press(t, b.pos[0], FLOOR - 60)
    return b.move(t, b.pos[0] + 40, FLOOR - 200)


def test_drooping_waits_for_its_stage_and_stays_for_the_whole_drag():
    """150 전엔 늘 바둥바둥, 150부터 잡을 때마다 둘 중 하나 — 끄는 동안 안 바뀌고, 늘어짐은 시작 한 번 → 왕복. 말도 그림 따라."""
    seen = set()
    for stage in (0, 125, 150):
        for seed in range(24):
            b = standing(stage, seed)
            events, names = drag(b, 1.0), []
            for k in range(200):
                b.tick(1.0 + k * br.B, False)
                b.move(1.0 + k * br.B, 700 + k, 400)
                names.append(b.frame(1.0 + k * br.B + .001))
            kind, = {n.split("_")[0] for n in names}
            seen.add((stage, kind))
            assert ("say", "drag2" if kind == "droop" else "drag") in events
            if kind == "droop":
                ids = [int(n.split("_")[1]) for n in names]
                assert ids[:18] == list(range(0, 36, 2)) and min(ids[18:]) == 36 and max(ids) == 94
                assert max(abs(p - q) for p, q in zip(ids, ids[1:])) == 2
            b.release(20.0)
            assert b.state == "fall" and b.frame(20.0) == "fall_14"
    assert seen == {(0, "drag"), (125, "drag"), (150, "drag"), (150, "droop")}


def drop(b, t, x=700, y=400, front=False):
    """끌어서 (x, y)에 놓음 → (잡은 그림, [(시각, 상태, 장, 사건)])."""
    drag(b, t)
    b.tick(t + .1, front)
    b.move(t + .1, x, y)
    kind = b.frame(t + .1).split("_")[0]
    seen = [(t + .2, b.state, b.frame(t + .2), b.release(t + .2))]
    return kind, t + .2, seen


def land_through(b, t, seen, front=False, until=8.0):
    end = t + until
    while t < end and (b.state in ("fall", "land")):
        t += .02
        events = b.tick(t, front)
        seen.append((t, b.state, b.frame(t), events))
    return seen


@pytest.mark.parametrize("y", [400, FLOOR])   # 공중에서 놓기 · 바닥에서 놓기
def test_landing_follows_how_it_was_held(y):
    """바둥바둥하다 놓으면 비틀비틀 착지(한 발로 닿은 장부터 — 앞에 웅크린 장 없음), 늘어져 있다 놓으면 원래 착지."""
    pairs = set()
    for stage in (0, 150):
        for seed in range(24):
            b = standing(stage, seed)
            kind, t, seen = drop(b, 1.0, y=y)
            seen = land_through(b, t, seen)
            falls = {f for _t, s, f, _e in seen if s == "fall"}
            lands = list(dict.fromkeys(f for _t, s, f, _e in seen if s == "land"))
            assert falls <= {"fall_14"}
            pairs.add((stage, kind, lands[0].split("_")[0]))
            if kind == "drag":
                assert lands == [f"wobble_{i}" for i in range(0, 89, 2)]
            else:
                assert lands == [f"land_{i}" for i in range(18, 90, 2)]
            assert b.state in ("stand", "walk") and not b._land_alt and b.pos[1] == FLOOR
            said = [(f, s) for _t, s, f, e in seen for x in e if x == ("say", "dropped")]
            assert len(said) == 1
            if kind == "drag":   # 두 발로 선 뒤에야(원본 61번 장 다음 짝수 장)
                assert said[0][0] == "wobble_62"
            else:
                assert said[0][0] in ("land_18", "land_20", "fall_14") or said[0][0].startswith("droop")   # 닿는 순간(바닥에서 놓으면 놓는 순간)
    assert pairs == {(0, "drag", "wobble"), (150, "drag", "wobble"), (150, "droop", "land")}


@pytest.mark.parametrize("how", ["grab", "click", "game"])
def test_landing_words_are_dropped_when_interrupted(how):
    b = standing(0)
    _kind, t, seen = drop(b, 1.0)
    while b.state != "land" or int(b.frame(t).split("_")[1]) < 30:
        t += .02
        seen.append((t, b.state, b.frame(t), b.tick(t, False)))
    if how == "grab":
        assert ("say", "drag") in drag(b, t) and b.state == "drag"
        for _ in range(200):
            seen.append((t, b.state, b.frame(t), b.tick(t := t + .02, False)))
    else:
        if how == "click":
            b.press(t, *b.pos)
            assert ("click",) in b.release(t)
        land_through(b, t, seen, front=how == "game")
    assert not [e for *_x, e in seen if ("say", "dropped") in e]


def test_fall_without_a_drag_keeps_the_old_landing():
    b = standing(0)
    assert b.preview("fall", 1.0) and b.state == "fall"
    seen = land_through(b, 1.0, [])
    assert "land_18" in {f for *_x, f, _e in seen} and not any(f.startswith("wobble") for *_x, f, _e in seen)


def test_wobble_stands_where_standing_does():
    """양옆을 넓힌 영상(가로 1104)이어도 발 자리는 서 있기와 같음 — 끝 장과 서 있기 첫 장의 두 발이 겹침, 바닥도 같음."""
    def feet(name):
        im = image(name)
        foot = im.shape[0] - ANCHORS[name][1]
        xs = np.flatnonzero((im[foot - 40:foot, :, 3] > 128).any(0)) - im.shape[1] / 2 + ANCHORS[name][0]
        return xs[0], xs[-1]
    assert np.allclose(feet("wobble_88"), feet("stand_0"), atol=4)
    assert abs((image("wobble_62").shape[0] - ANCHORS["wobble_62"][1]) - (image("stand_0").shape[0] - ANCHORS["stand_0"][1])) <= 12   # 말풍선 높이
    for i in range(34, 89, 2):   # 통통 튀는 앞부분(~32) 말고는 발이 바닥
        assert abs(span(f"wobble_{i}")[1]) <= 5, i


@pytest.mark.parametrize("x", [30, RIGHT - 30])
def test_wobble_is_not_cut_by_the_window_near_the_edge(frames, x):
    """화면 끝 가까이 놓아도 크게 기운 양갈래가 창 안에 다 들어옴(옆 모니터로 넘어가 보임), 다 서면 창은 다시 화면 안."""
    clock = [1.0]
    b = standing(0)
    w = pw.PetWindow(b, frames, "#E8478F", game_front=lambda: False, clock=lambda: clock[0], outline="#2A1830")
    w._timer.stop()
    drop(b, 1.0, x=x)
    b.pos = (x, b.pos[1])
    clock[0], wide, stood = 1.2, 0, False
    while b.state in ("fall", "land"):
        clock[0] += .04
        w.step()
        name = b.frame(clock[0])
        if name.startswith("wobble"):
            rect = w._rect(name)
            if b.tumbling(clock[0]):
                assert rect.left() >= 0 and rect.right() <= w.width(), name
                wide += 1
            elif int(name.split("_")[1]) > 74:
                stood = True
                assert w.x() >= -1 and w.x() + w.width() <= RIGHT + 1
    assert wide > 20 and stood
    w.close()


def test_snack_tease_words_match_the_scene():
    """과자 메롱 — 한 번 재생에 한마디: 건네며 기다릴 때(30) 또는 혀를 내미는 순간(86). 끝나면 서기, 도중 누르거나 끌면 안 함."""
    seen = []
    for seed in range(60):
        b = standing(175, seed)
        while b.state != "tease_snack":
            b._pick_idle(1.0)
        b._next_walk = b._next_extra = 999
        t, said = 1.0, []
        while b.state == "tease_snack" and t < 12:
            t += .02
            said += [(b.frame(t), e[1]) for e in b.tick(t, False) if e[0] == "say"]
        assert b.state == "stand" and 8.0 <= t - 1.0 <= 8.2 and len(said) == 1
        seen += said
    assert set(seen) == {("tease_snack_30", "tease_snack"), ("tease_snack_86", "tease_snack2")}
    assert 10 <= sum(key == "tease_snack2" for _f, key in seen) <= 30   # 세 줄이 고르게(셋 중 하나)
    for how in ("click", "drag"):
        for seed in range(12):
            b = standing(175, seed)
            while b.state != "tease_snack":
                b._pick_idle(1.0)
            b.tick(1.5, False)
            if how == "click":
                b.press(1.6, *b.pos)
                b.release(1.65)
            else:
                drag(b, 1.6)
            t = 1.7
            while t < 12:
                t += .02
                assert not [e for e in b.tick(t, False) if e[0] == "say" and e[1].startswith("tease_snack")] or b.state == "tease_snack"
                if t < 5:
                    assert b.state != "tease_snack"


def test_other_companions_keep_one_corner_and_one_drag():
    for name, profile in br.PROFILES.items():
        if name == "모나":
            continue
        assert not {"drag2", "drag_in2", "land2"} & set(profile.anims) and profile.alt_drag_stage == 0
        want = {"베르타": 75, "비요른": 100}.get(name, 0)   # 둘째 앉기(12-30)
        assert ("crouch2" in profile.anims) == bool(want) and profile.alt_sit_stage == want and not profile.edge_lean
    assert [c.key for c in roster.ROSTER if 175 in aff.stages_for(c.key)] == ["모나"]


def test_preview_plays_the_named_pose(frames):
    """제작자 '모션 보기' — 두 번째 구석·끌기도 따로 볼 수 있고, 마지막에 고른 자세에 흔들리지 않음."""
    from mabinogi_addon.character import motion_catalog as mc
    keys = {k for _g, k, _t in mc.entries("모나", br.MONA, (), lambda n: n in frames)}
    assert {"boo", "cheer", "mimic", "caught", "drag", "drag2", "crouch", "crouch2", "rise", "rise2", "fall", "land2"} <= keys
    for alt in (False, True):
        for key, prefix in (("drag", "drag"), ("drag2", "droop"), ("crouch", "crouch"), ("crouch2", "lean"), ("rise", "rise"), ("rise2", "leave"),
                            ("land2", "wobble")):
            b = standing(150)
            b._sit_alt = b._drag_alt = alt
            assert b.preview(key, 1.0) and b.frame(1.0).startswith(prefix + "_"), (alt, key)


def test_click_hits_at_once_and_cries_soon():
    """누른 그 순간 맞는 장, 0.3초 안에 울기 — 말은 누를 때 한 번, 다시 누르면 처음부터, 끝나면 서기."""
    b = standing(0)
    b.press(1.0, 800, FLOOR - 60)
    events = b.release(1.0)
    assert [e for e in events if e[0] == "say"] == [("say", "click_stand")]
    assert b.frame(1.0) == "surprise_6" and b.frame(1.3) == "surprise_18"
    assert not b.talk(1.0, 12) and b.state == "surprise"   # 말풍선은 그림 위에, 동작은 끝까지
    names, seconds, _loop = br.MONA.anims["surprise"]
    ids = [int(n.rsplit("_", 1)[1]) for n in names]
    assert ids[3:] == list(range(18, 88, 2))   # 울기·볼 부풀리기는 한 장도 안 빠짐
    b._next_walk = b._next_extra = 999
    t = 1.0
    while b.state == "surprise":
        t += .02
        assert not [e for e in b.tick(t, False) if e[0] == "say"]
    assert b.state == "stand" and t - 1.0 == pytest.approx(sum(seconds), abs=.05) and sum(seconds) < 3.3


def _hop_run(x, floor=None, blocked=(), press=None):
    """공중에서 놓아 land2가 끝날 때까지 — [(장 번호, x)]와 Brain."""
    b = br.Brain(floor or br.Floor(0, RIGHT, FLOOR), rng=random.Random(0), profile=br.MONA)
    b.tick(0.0, False, blocked)
    b.press(1.0, 500, FLOOR - 60)
    b.move(1.0, 540, FLOOR - 200)
    b.pos = (x, FLOOR - 120)
    b.release(1.1)
    t, seen, names = 1.1, [], br.MONA.anims["land2"][0]
    while t < 12 and b.state in ("fall", "land"):
        t += .016
        b.tick(t, False, blocked)
        if b.state == "land":
            seen.append((names.index(b.frame(t)), b.pos[0]))
            if press is not None and seen[-1][0] == press and b._press is None:
                b.press(t, b.pos[0], FLOOR - 60)
    return seen, b


AIR = {2, 3, 4, 7, 8, 9, 10, 15, 16}   # 발이 바닥에서 뜬 장(그림에서 잰 값 — 아래 테스트)


def test_hop_frames_are_the_ones_off_the_floor(frames):
    """표의 구간 = 그림에서 발이 뜬 장(발밑이 기준보다 5px 넘게 위)."""
    import cv2
    folder = paths.resource_dir() / "characters" / "모나"
    names = br.MONA.anims["land2"][0][:31]
    foot = [np.where((cv2.imdecode(np.fromfile(folder / f"{n}.webp", np.uint8), -1)[..., 3] > 100).any(axis=1))[0].max() for n in names]
    assert {i for i, y in enumerate(foot) if max(foot) - y > 5} == AIR
    assert {i for up, down, _dx in br.MONA.land2_hops for i in range(up, down)} == AIR


@pytest.mark.parametrize("x, side", [(900, 1), (150, 1), (RIGHT - 150, -1), (RIGHT - 40, -1), (20, 1)])
def test_one_foot_landing_moves_only_in_the_air(x, side):
    """가운데·왼쪽 끝은 오른쪽으로, 오른쪽 끝은 뒤집어 안쪽으로. 발이 닿은 장에서는 x가 그대로이고 끝난 자리에서 이어짐."""
    seen, b = _hop_run(x)
    for (i, a), (j, c) in zip(seen, seen[1:]):
        if i == j and i not in AIR:
            assert a == c, i
        assert abs(c - a) < 12
    at = dict(seen)   # 장마다 마지막 x
    assert at[6] - x == pytest.approx(40 * side) and at[12] - at[6] == pytest.approx(26 * side)
    outside = not 150 <= at[12] <= RIGHT - 150   # 이미 끝에 바짝 놓였으면 셋째는 바깥으로 더 안 나감
    assert at[20] - at[12] == pytest.approx(0 if outside else -16 * side)
    assert b.state == "stand" and b.pos == (at[20], FLOOR) and not b.flipped()


def test_hops_stay_on_the_free_floor():
    """좁은 바닥·보이는 게임 화면 옆에서는 갈 수 있는 만큼만."""
    seen, _b = _hop_run(160, br.Floor(0, 320, FLOOR))
    assert all(150 <= x <= 170 for _i, x in seen)
    seen, _b = _hop_run(700, blocked=((860, RIGHT),))     # 빈 바닥 가운데 범위 150~710 — 뒤집어 왼쪽으로
    assert min(x for _i, x in seen) == pytest.approx(634) and max(x for _i, x in seen) <= 710


def test_pressing_stops_the_hop_and_droop_landing_stays():
    seen, _b = _hop_run(900, press=3)
    assert len({round(x, 3) for i, x in seen if i > 3}) == 1
    b = standing(150)
    b._drag_alt, b._dragging, b._press, b.state, b.pos = True, True, (0, 0), "drag", (900, FLOOR - 100)
    b.release(1.0)
    for i in range(300):
        b.tick(1.0 + i * .016, False)
        assert b.pos[0] == 900 or b.state not in ("fall", "land")
    assert not any(p.land2_hops for n, p in br.PROFILES.items() if n != "모나")


def test_minigame_says_and_cookie(app):
    from mabinogi_addon.minigame import seats
    from mabinogi_addon.minigame.light import ITEMS
    from mabinogi_addon.minigame.requests import SAYS
    say = SAYS["모나"]
    doc = (paths.resource_dir().parents[2] / "docs/characters/모나_대사.md").read_text(encoding="utf-8")
    for text in (*say.ask.values(), say.later, say.thanks, say.closed):
        assert text in doc, text
    assert ITEMS["모나"] == "과자" and "모나" not in seats.NAMES
    folder = paths.resource_dir() / "minigame" / "light"
    assert QPixmap(str(folder.parent / "모나.png")).width() == 160   # 짝 맞추기 카드 얼굴
    assert QPixmap(str(folder / "모나.png")).size() == QPixmap(str(folder / "다래.png")).size()


def test_every_companion_card_can_be_drawn(app):
    """짝 맞추기 — 아홉 명 누구의 카드든 앞면(얼굴·색)을 그릴 수 있음, 견본도 나옴."""
    from mabinogi_addon.minigame.light import ITEMS
    from mabinogi_addon.ui import minigame_boards, minigame_light
    for name in ITEMS:
        assert minigame_boards.face(name).width() == 160 and minigame_boards.ring_color(name).startswith("#")
    assert not minigame_light.preview_pixmap("pairs", 300, 1.0).isNull()
