"""시엘 공개(기획 12-01 — 사용자 11-30 'SD만 나오면 바로 공개', 12-01 '흰바지로'·'25는 왕족식 인사, 75는 무릎'·'작은 새까지'):
영상판 원본크기 40장 0.1초, 그리기 배율은 다섯과 같음, 목소리 팩 '부드러운 남성', 카드 고를 수 있음(11-30 '준비 중' 해제)."""
from __future__ import annotations

import json
import os
import random
from pathlib import Path

import cv2
import numpy as np
import pytest

from mabinogi_addon import config, image_io, paths
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import motions as mo
from mabinogi_addon.character import roster

CHARS = Path(__file__).resolve().parents[1] / "src/mabinogi_addon/assets/characters"
CA = CHARS / "시엘"
CB = br.CIEL


def _read(name):
    image = image_io.imread(CA / f"{name}.webp", cv2.IMREAD_UNCHANGED)
    assert image is not None, name
    return image


def _alpha_h(image) -> int:
    rows = np.nonzero((image[..., 3] > 128).any(1))[0]
    return int(rows[-1] - rows[0])


def _used():
    names = {n for frames, _t, _l in CB.anims.values() for n in frames}
    return names | {n for m in mo.of("시엘") for n in m.names()}


@pytest.fixture
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", path)
    real_read, real_write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: real_write(data, path))
    return path


# ---- 고를 수 있는 캐릭터(11-30 '준비 중' 해제) ----------------------------------------------------------------------
def test_roster_ciel_is_playable_with_soft_male_pack():
    from mabinogi_addon.ui import notifier

    names = [c.name for c in roster.ROSTER]
    assert names[:6] == ["Starline", "레나", "다래", "이안", "아리아", "시엘"]   # 카드 순서 그대로
    ciel = roster.CIEL
    assert not ciel.coming_soon and ciel.has_pet and ciel in roster.playable()
    assert (ciel.key, ciel.pack, ciel.color, roster.folder(ciel)) == ("시엘", "부드러운 남성", "#8FB8DE", "시엘")
    assert roster.by_pack("부드러운 남성") is ciel and roster.by_pack("차분한 남성").name == "이안"
    assert "부드러운 남성" in notifier.list_voice_packs()
    assert notifier.greeting_path("부드러운 남성").name in ("인사.mp3", "인사2.mp3")


def test_card_can_be_chosen(app, cfg):
    from mabinogi_addon.ui.character_tab import CharacterTab

    tab = CharacterTab()
    tab._play_sample = lambda pack: None
    card = next(c for c in tab.cards if c.character is roster.CIEL)
    assert not card.soon and card.cursor().shape() != __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.CursorShape.ForbiddenCursor
    tab.preview(roster.CIEL)
    card.applied.emit(roster.CIEL)
    assert config.load_voice_pack() == "부드러운 남성" and card.selected()
    tab.set_creator(True)
    assert card.menu_button("test") is not None   # 제작자 호감도 편집기도 있음(카드 메뉴 시험 칸, 8-2절)
    tab.close()


# ---- 그림 --------------------------------------------------------------------------------------------------------
def test_card_frame_silver_sky(app):
    """카드 테두리(기획 12-01, 사용자 '은색 시안 그대로'): 9칸 (158, 294, 1032, 1073, 모서리 40) — 위·아래 가운데 장식이 선 밖이라
    카드 위로 64.5px·아래로 58.5px(줄 간격 80 새 배치가 받음). 가로는 사용자 12-01 '좌우 크기만 좀 줄이면'(옆 아리아 테두리와
    맞닿음) → 원본 111~1078을 카드 폭에(FIT_X) — 좌·우 넘침 6px 이하(이안 2/9.5 수준), 위·아래는 그대로."""
    from scripts.build_card_frames import FIT_X, FRAMES
    from mabinogi_addon.ui import character_tab as ct

    assert FRAMES["시엘"] == (158, 294, 1032, 1073, 40) and FIT_X["시엘"] == (111, 1078)
    meta = json.loads((CA / "frame.json").read_text(encoding="utf-8"))
    assert meta["y"] == -64.5 and meta["h"] == 403.0
    left, right = -meta["x"], meta["x"] + meta["w"] - ct.CARD_W
    assert 0 < left <= 6 and 0 < right <= 6, (left, right)
    pixmap, rect = ct.card_frame(roster.CIEL)
    assert rect.x() == meta["x"] and abs(pixmap.width() / 2 - rect.width()) <= 1


def test_card_has_no_detached_mark(app):
    """카드 오른쪽 아래 별 표시(몸과 떨어진 26×26 덩어리, 기획 12-01 af688443에서 지움) 없음 — 머리카락 끝 1~9px 조각만 남음."""
    image = image_io.imread(CA / "card.png", cv2.IMREAD_UNCHANGED)
    assert image.shape[:2] == (547, 438)
    n, _labels, stats, _c = cv2.connectedComponentsWithStats((image[..., 3] > 0).astype(np.uint8))
    areas = sorted(stats[1:, 4])
    assert len(areas) >= 1 and max(areas[:-1], default=0) < 20, areas[-3:]


def test_every_used_frame_exists_and_nothing_extra():
    on_disk = {p.stem for p in CA.glob("*.webp")}
    assert {p.stem for p in CA.glob("*.png")} == {"card", "frame"}
    assert _used() == on_disk, (sorted(_used() - on_disk)[:5], sorted(on_disk - _used())[:5])


def test_mapping_matches_plan_table():
    def idx(state):
        return [int(n.rsplit("_", 1)[1]) for n in CB.anims[state][0]]
    assert idx("stand") == list(range(40)) and idx("walk") == list(range(32))
    assert idx("lookup") == idx("bird") == idx("surprise") == idx("alert") == idx("rise") == list(range(40))
    assert idx("pet_in") == list(range(12)) and set(idx("pet_loop")) == set(range(12, 25)) and idx("pet_out") == list(range(25, 40))
    assert idx("drag_in") == list(range(17)) and idx("drag") == list(range(17, 33))
    assert CB.anims["fall"][0] == ("land_12",) and idx("land") == list(range(13, 40))
    assert idx("crouch") == list(range(28)) and idx("sit_loop") == [i for i in range(28, 40) if i != 34]
    assert not CB.walk_faces_left and CB.notice_holds and not CB.click_talks
    assert CB.idle_states == ("lookup", "bird", "behind", "wave") and CB.idle_laps == (1, 1)   # 뒷짐·손 흔들기(12-08)
    bow, kneel = mo.of("시엘")[:2]   # 25·75(♥100·125·150은 test_affinity_deep)
    assert (bow.stage, bow.key, bow.count, bow.frame, dict(bow.hold)) == (25, "motion_bow", 40, 0.1, {15: 1.0})
    assert (kneel.stage, kneel.key, kneel.count, kneel.frame, dict(kneel.hold)) == (75, "motion_kneel", 40, 0.1, {20: 2.0})


def test_draw_scale_same_as_others_and_smaller_than_ian():
    stand_h = json.loads((CA / "frames.json").read_text(encoding="utf-8"))["standH"]
    sl_h = json.loads((CHARS / "Starline" / "frames.json").read_text(encoding="utf-8"))["standH"]
    assert stand_h == br.CIEL_STAND_H
    assert abs(br.FIGURE_H / stand_h * CB.scale - br.FIGURE_H / sl_h * br.STARLINE_SCALE) < 1e-3 * br.FIGURE_H / sl_h
    ian = image_io.imread(CHARS / "이안" / "stand_0.webp", cv2.IMREAD_UNCHANGED)
    ratio = _alpha_h(_read("stand_0")) / _alpha_h(ian)
    assert 0.85 <= ratio <= 0.93, ratio   # 그림 키 450 : 이안 504(사용자 11-30 '이안보다 작게')


def test_anchors_put_reference_frames_on_stand_feet():
    from scripts.qa_frame_check import shape
    anchors = json.loads((CA / "anchors.json").read_text(encoding="utf-8"))
    ref = shape(_read("stand_0"), (0, 0))
    for name in ("lookup_0", "bird_0", "alert_0", "surprise_0", "pet_0", "land_39", "crouch_0", "rise_39",
                 "motion_bow_0", "motion_kneel_0"):
        got = shape(_read(name), tuple(anchors.get(name, (0, 0))))
        assert abs(got.foot_y - ref.foot_y) <= 1 and abs(got.foot_x - ref.foot_x) <= 1, (name, got.foot_y, got.foot_x)


def test_talk_mouth_only_frames_keep_one_body():
    from scripts.build_ciel_video import MOUTH_BOX
    x, y, w, h = MOUTH_BOX
    base = _read("talk_base_0")
    for key in ("m1", "m2"):
        other = _read(f"talk_{key}_0")
        diff = (np.abs(other.astype(int) - base.astype(int)).max(-1) > 0) & ((base[..., 3] > 0) | (other[..., 3] > 0))
        ys, xs = np.nonzero(diff)
        assert diff.any() and ys.min() >= y and ys.max() < y + h and xs.min() >= x and xs.max() < x + w, key


def test_qa_frame_check_passes():
    from scripts.qa_frame_check import check
    assert check("시엘") == []
    assert check("시엘", "hood_coat") == []
    assert check("시엘", "knit_muffler") == []


@pytest.mark.parametrize("key,stage", [("hood_coat", 50), ("knit_muffler", 150)])
def test_outfit_is_video_outfit_and_quest_opens(app, key, stage):
    """기획 12-03 흰 후드 코트(50)·12-10 니트 머플러(150) = 기본 옷 영상과 같은 장 이름·놓는 규칙의 한 벌 + 카드 → 그 구간 퀘스트 열림."""
    from mabinogi_addon.character import outfits, quests
    from mabinogi_addon.ui import pet_window as pw

    hood = CA / "outfits" / key
    assert [(o.key, o.level) for o in outfits.of("시엘")] == [("", 0), ("hood_coat", 50), ("knit_muffler", 150)]
    assert pw.video_outfit("시엘", key) and not pw.dressed("시엘", key)
    # ♥100·125·150 모션(12-15)은 기본·흰 후드 코트만 — 니트 머플러엔 없음(앱이 그 옷에선 뺌)
    deep = {n for m in mo.of("시엘") if m.stage >= 100 for n in m.names()} if key == "knit_muffler" else set()
    assert {p.stem for p in hood.glob("*.webp")} == {p.stem for p in CA.glob("*.webp")} - deep
    assert sorted(p.name for p in hood.glob("*.png")) == ["card.png"]
    frames = pw.load_frames("시엘", outfit=key)
    assert isinstance(frames, pw.LazyFrames) and set(frames) == _used() - deep
    assert all(frames._paths[n].parent == hood for n in frames._paths)
    assert quests.ready("시엘", quests.QUESTS["시엘"][stage]) and quests.of("시엘", stage) is quests.QUESTS["시엘"][stage]


def test_hood_coat_card_same_frame_as_base_card(app):
    """카드 = 기본 card.png와 같은 크기, 머리끝 높이 ±6px(후드), 가장자리 투명(검은 배경·워터마크 없음)."""
    base = image_io.imread(CA / "card.png", cv2.IMREAD_UNCHANGED)
    card = image_io.imread(CA / "outfits" / "hood_coat" / "card.png", cv2.IMREAD_UNCHANGED)
    assert card.shape == base.shape
    top = lambda im: int(np.nonzero((im[..., 3] > 20).any(1))[0][0])   # noqa: E731
    assert abs(top(card) - top(base)) <= 6
    assert card[0, 0, 3] == 0 and card[:, :20, 3].max() == 0          # 왼쪽 여백 투명(칼은 빠짐)
    opaque = card[..., 3] > 200
    assert (card[..., :3][opaque].max(-1) <= 12).mean() < 0.01        # 검은 배경이 남지 않음


# ---- 움직임 ------------------------------------------------------------------------------------------------------
def _brain(seed=3):
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(seed), profile=CB)
    b.pos = (300.0, 700.0)
    b.tick(0.0, False)
    return b


def test_click_surprises_then_stands():
    b = _brain()
    b.press(1.0, 300, 600)
    events = b.release(1.0)
    assert ("say", "click_stand") in events and b.state == "surprise" and b.frame(1.01) == "surprise_0"
    t = 1.0
    while b.state == "surprise" and t < 10:
        t += 0.05
        b.tick(t, False)
    assert b.state == "stand" and 3.9 <= t - 1.0 <= 4.1


def test_idle_picks_sky_or_bird_and_click_on_sky_has_own_line():
    picked = set()
    for seed in range(60):
        b = _brain(seed)
        b._pick_idle(1.0)
        picked.add(b.state)
    assert picked == {"lookup", "bird", "behind", "wave"}   # 뒷짐 까딱·손 흔들기(기획 12-08)
    b = _brain()
    b._pick_idle(1.0)
    b.state = "lookup"
    b.press(1.2, 300, 600)
    assert ("say", "idle_extra_click") in b.release(1.2)


def test_affinity_motions_hold_deepest_bow_and_kneel(app):
    from mabinogi_addon.ui import pet_window as pw
    frames = pw.load_frames("시엘", CB)
    assert mo.unlocked("시엘", 100, frames) == {"motion_bow": 1.0, "motion_kneel": 1.0, "motion_poem": 2.0}   # 12-15
    assert mo.unlocked("시엘", 75, frames) == {"motion_bow": 1.0, "motion_kneel": 2.0}
    bow, kneel = mo.of("시엘")[:2]
    assert {n: d for n, d in bow.sequence(random.Random(1)) if d != 0.1} == {"motion_bow_15": 1.0}
    assert {n: d for n, d in kneel.sequence(random.Random(1)) if d != 0.1} == {"motion_kneel_20": 2.0}


def test_grab_lifts_once_then_loops():
    b = _brain()
    b.press(1.0, 300, 600)
    b.move(1.1, 340, 560)
    assert [b.frame(1.1 + i * 0.1 + 0.01) for i in range(17)] == [f"drag_{i}" for i in range(17)]
    assert b.frame(1.1 + 1.7 + 0.01) == "drag_17"


def test_lazy_frames_load_and_memory(app):
    from mabinogi_addon.ui import pet_window as pw

    frames = pw.load_frames("시엘", CB)
    assert isinstance(frames, pw.LazyFrames) and frames.frame_h == br.CIEL_STAND_H and set(frames) == _used()
    w = pw.PetWindow(br.Brain(br.Floor(0, 1600, 700), profile=CB), frames, roster.CIEL.color)
    try:
        for name in list(frames):
            assert w._image(name) is not None, name
        size = sum(frames[n].sizeInBytes() for n in frames.loaded()) + sum(i.sizeInBytes() for i in w._scaled.values())
        assert len(frames.loaded()) <= len(frames.pinned) + pw.LAZY_KEEP
        assert size / 2 ** 20 < 40, size / 2 ** 20
    finally:
        w.close()


# ---- 대사 --------------------------------------------------------------------------------------------------------
def test_lines_cover_every_situation_like_ian():
    from mabinogi_addon.character import lines

    ciel = lines.read(paths.resource_dir() / "characters" / "시엘" / "lines.json")
    ian = lines.read(paths.resource_dir() / "characters" / "이안" / "lines.json")
    assert ciel.character == "시엘" and set(ciel.lines) == set(ian.lines)
    raw = json.loads((CA / "lines.json").read_text(encoding="utf-8"))
    assert sum(len(v) for v in raw["lines"].values()) == sum(len(v) for v in ciel.lines.values())   # 30자 넘어 빠진 줄 없음
    assert {line.stage for line in ciel.lines["stage_up"]} == {25, 50, 75, 100, 125, 150}   # A안 100 → 150(12-03) + ♥100·125 구간(12-14)
    pack = paths.resource_dir() / "sounds" / "부드러운 남성"
    assert set(raw["alerts"]) == {p.name for p in pack.glob("*.mp3")}
    assert set(ciel.alerts) == set(raw["alerts"])   # 인사2는 끝 마침표를 빼 30자(기획 12-01 — 31자면 30자 제한에 걸려 빠짐)
    assert "저… 도와드릴 일 있을까요?" in [line.text for line in ciel.lines["click_stand"]]   # 카드 인사 목소리와 겹치지 않게(사용자 12-01)
    assert "네, 여기 있어요. 무슨 일이세요?" not in [line.text for line in ciel.lines["click_stand"]]


def test_corner_sit_loop_is_slow_like_starline_and_lena():
    """사용자 12-01(후보 46637040643) '시엘 구석 앉기 고개가 너무 빨리 움직여': 장 0.25초. 그다음 '고개 오른쪽 끝까지 안 넘어가게
    한 프레임만 빼면' — 머리가 가장 오른쪽인 34번만 뺀 11장(2.75초), 나머지 그림·순서 그대로."""
    frames, times, loop = CB.anims["sit_loop"]
    assert loop and list(frames) == [f"crouch_{i}" for i in range(28, 40) if i != 34]
    assert set(times) == {0.25} and abs(sum(times) - 2.75) < 1e-9


def test_voice_pack_rerecorded_and_no_second_pack():
    """사용자 12-01 '이안 목소리를 시엘에 — 이안은 그대로 두고 시엘만 교체': 팩 '부드러운 남성' 14개가 새 녹음(이안 화자 Adam),
    올릴 때 쓴 '부드러운 남성2' 폴더는 없음(남으면 목소리 목록에 새 팩으로 잡힘), 알림 문장과 파일 이름 짝 맞음."""
    from mabinogi_addon.character import lines
    from mabinogi_addon.ui import notifier

    sounds = paths.resource_dir() / "sounds"
    assert not (sounds / "부드러운 남성2").exists() and "부드러운 남성2" not in notifier.list_voice_packs()
    assert len(list((sounds / "부드러운 남성").glob("*.mp3"))) == 14
    raw = json.loads((CA / "lines.json").read_text(encoding="utf-8"))
    assert raw["alerts"]["전장의 서곡 연장2.mp3"] == "전장의 서곡이 끝나 버려요!"
    parsed = lines.read(CA / "lines.json")
    assert set(parsed.alerts) == {p.name for p in (sounds / "부드러운 남성").glob("*.mp3")}
