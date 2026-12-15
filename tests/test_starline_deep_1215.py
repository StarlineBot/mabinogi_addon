"""Starline ♥100·125(S59 한 손 마법 + 뒤 효과 셋 무작위, S60 당근 125 이벤트) + 비요른 기본 대기 B61·B62(기획 12-15 —
docs/status.md 12-15, Starline/요청/S59_호감도100_한손마법·S60_호감도125_당근, 비요른/요청/B61_목풀기·B62_헛기침_자세)."""
from __future__ import annotations

import json
import os
import random

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from mabinogi_addon import paths
from mabinogi_addon.character import affinity as aff
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import lines as ln
from mabinogi_addon.character import motions as mo
from mabinogi_addon.character import quests

STAR = "장난스러운 남성"
CHARS = paths.resource_dir() / "characters"
MAGIC = paths.resource_dir() / "effects" / "magic"
SB = br.profile_for("Starline")


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _grow(a, until):
    for day in range(300):
        a.day = ""
        a._roll(f"d{day}")
        got = 0
        while a.value < until and a._add(1):
            got += 1
        if not got or a.value >= until:
            break


# ---- 구간·이벤트 -------------------------------------------------------------------------------
def test_starline_100_free_124_event_then_149_stop():
    a = aff.Affinity.load({"rules": 2, "value": 75, "cleared": 3}, key=STAR)
    _grow(a, 100)
    assert a.value == 100 and a.stage == 100   # 퀘스트·! 없이
    _grow(a, 150)
    assert a.value == 124 and a.next_stage() == 125 and quests.state(a, "Starline") == "event"
    assert a.finish_event() and a.stage == 125 and a.event_seen
    _grow(a, 150)
    assert a.value == 149 and a.ceiling() == 149 and quests.state(a, "Starline") is None   # 150은 퀘스트 없어 그대로 멈춤
    back = aff.Affinity.load(a.to_dict(), key=STAR)
    assert back.stage == 125 and back.event_seen and a.to_dict()["cleared"] == 3   # 옛 앱엔 75까지 깬 것으로


@pytest.mark.parametrize("value,stage,unseen", [(110, 100, False), (140, 125, True), (149, 125, True), (60, 50, False)])
def test_starline_old_saves(value, stage, unseen):
    """12-15 전 Starline 저장(0·25·50·75·150 표, 150 퀘스트 없어 149 멈춤) — 값 그대로, ≥100 → 100, ≥125 → 125 + 안 본 ! 한 번."""
    a = aff.Affinity.load({"rules": 2, "value": value, "cleared": 3 if value >= 75 else 2}, key=STAR)
    assert a.value == value and a.stage == stage and a.event_unseen() == unseen
    if unseen:
        assert quests.state(a, "Starline") == "event" and a.finish_event() and a.value == value
        assert quests.state(a, "Starline") is None


def test_starline_event_and_stage_lines():
    data = ln.read(CHARS / "Starline" / "lines.json")
    event = data.lines[ln.EVENT_SITUATION]
    assert len(event) == 1 and event[0].stage == 125
    assert [event[0].text, *event[0].more] == ["천 년 동안 지킨 비밀 하나 알려 줄까?", "아무한테도 말하면 안 된다?",
                                               "토끼라고 다 당근 좋아하는 줄 알아?", "말하면 저주야. 크크."]
    for situation in ("stage_up", "hello", "click_stand", "pet_end", "game_exit", "idle"):
        stages = [line.stage for line in data.lines[situation]]
        assert 100 in stages and 125 in stages, situation


# ---- 모션 2개 ---------------------------------------------------------------------------------
def test_starline_motions_30_frames_lines_and_effect_only_on_hand_magic():
    specs = {m.stage: m for m in mo.of("Starline")}
    magic, carrot = specs[100], specs[125]
    assert (magic.key, carrot.key) == ("motion_hand_magic", "motion_carrot")
    anchors = json.loads((CHARS / "Starline" / "anchors.json").read_text(encoding="utf-8"))
    for m, anchor in ((magic, [2, 0]), (carrot, [27, 0])):
        assert m.count == 30 and m.frame == 0.1 and m.loop is None and m.line_at == 12 and len(m.lines) == 3
        assert all(0 < len(t) <= ln.MAX_CHARS for t in m.lines) and mo.title(m) != m.key
        assert all((CHARS / "Starline" / f"{n}.webp").is_file() and anchors[n] == anchor for n in m.names())
    assert magic.effect == "magic" and carrot.effect == ""
    assert mo.title(magic) == "한 손 마법" and mo.title(carrot) == "당근"


# ---- 뒤 효과 ----------------------------------------------------------------------------------
def test_effect_meta_three_variants_thirty_steps_files_exist():
    meta = mo.effect_meta("magic")
    assert meta["motion"] == "motion_hand_magic" and mo.effect_variants("magic") == ("fire_sun", "galaxy", "gold_circle")
    left, top, right, bottom = meta["box"]
    assert left < 0 and top < 0 and right > 0 and bottom > 0   # 캐릭터 왼쪽·위로 나감
    for name, steps in meta["effects"].items():
        assert len(steps) == 30 and steps[0] is None and steps[29] is None   # 서기와 잇는 첫·끝 장엔 효과 없음
        shown = [s for s in steps if s is not None]
        assert len(shown) >= 15
        for index, x, y in shown:
            assert (MAGIC / name / f"fx_{index:02d}.webp").is_file() and x < 0
    assert mo.effect_meta("nothing") == {} and mo.effect_variants("") == ()


def _brain(seed=1):
    b = br.Brain(br.Floor(0, 1600, 700), rng=random.Random(seed), profile=SB)
    specs = {m.key: m for m in mo.of("Starline")}
    b.set_motions(specs, {k: 1 for k in specs})
    b.pos, b.state, b._goal = (800.0, 700.0), "stand", "roam"
    return b


def test_brain_picks_random_effect_each_play_and_none_for_others():
    b, seen = _brain(3), set()
    for i in range(30):
        b.state = "stand"
        assert b.play_motion("motion_hand_magic", 10.0 + i * 10)
        seen.add(b.motion_fx)
    assert seen == {"fire_sun", "galaxy", "gold_circle"}   # 틀 때마다 셋 중 하나
    b.state = "stand"
    assert b.play_motion("motion_carrot", 1000.0) and b.motion_fx == "" and b.effect_frame(1000.5) is None
    b.state = "stand"
    assert b.play_motion("motion_hand_magic", 2000.0)
    assert b.effect_frame(2000.0 + 14 * 0.1 + 0.05) == (b.motion_fx, 14)
    b.state = "stand"
    assert b.preview("laugh", 3000.0) and b.motion_fx == "" and b.effect_frame(3000.1) is None   # 제작자 모션 보기(효과 없는 것)


def test_window_paints_effect_behind_grows_and_shrinks(app):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor, QImage

    from mabinogi_addon.ui import pet_window as pw
    clock = [10.0]
    b = _brain()
    w = pw.PetWindow(b, pw.load_frames("Starline", SB), "#3A0729", clock=lambda: clock[0])
    base = (w.width(), w.height())
    assert b.play_motion("motion_hand_magic", clock[0])
    b.motion_fx = "gold_circle"
    clock[0] = 10.0 + 0.05
    w.step()
    assert w._effect_step(clock[0]) is None   # 0번 장엔 효과 없음
    big = (w.width(), w.height())
    assert big[0] >= base[0] and big[1] >= base[1]
    for rect in w._effect_rects():   # 효과는 창 안에 다 들어옴
        assert rect.left() >= 0 and rect.top() >= 0 and rect.right() <= w.width() and rect.bottom() <= w.height()
    clock[0] = 10.0 + 14 * 0.1 + 0.05
    w.step()
    step = w._effect_step(clock[0])
    assert step is not None and step[:3] == ("magic", "gold_circle", 14)
    shot = QImage(w.size(), QImage.Format.Format_ARGB32)
    shot.fill(QColor(0, 0, 0, 0))
    w.render(shot)
    rect, f = w._rect(b.frame(clock[0])), w._k()
    ex, ey = rect.left() + (step[3] + 100) * f, rect.top() + (step[4] + 250) * f   # 효과 안쪽(마법진 원) — 캐릭터 밖
    assert not w._sprite.contains(QPointF(ex, ey)) or not w._on_figure(QPointF(ex, ey))   # 효과는 눌리지 않음
    clock[0] = 10.0 + 4.0
    for _ in range(3):
        w.step()
    assert b.state != "motion" and (w.width(), w.height()) == base   # 끝나면 평소 크기
    w.close()


# ---- 비요른 B61·B62 ---------------------------------------------------------------------------
def test_bjorn_neck_and_ahem_idle_with_bubbles():
    bj = br.profile_for("비요른")
    assert {"neck", "ahem"} <= set(bj.idle_variants) and bj.idle_say["neck"] == (16, "neck") and bj.idle_say["ahem"] == (19, "ahem")
    anchors = json.loads((CHARS / "비요른" / "anchors.json").read_text(encoding="utf-8"))
    for state, said in (("neck", "neck_32"), ("ahem", "ahem_38")):
        names, times, loop = bj.anims[state]
        assert len(names) == 48 and not loop and bj.next_map[state] == "stand" and names[bj.idle_say[state][0]] == said
        assert all((CHARS / "비요른" / f"{n}.webp").is_file() and n in anchors for n in names)
    data = ln.read(CHARS / "비요른" / "lines.json")
    assert [x.text for x in data.lines["neck"]] == ["…흠. 몸이 굳었군.", "긴장 풀어라. 나 말고 너.", "북부였으면 벌써 얼었다."]
    assert [x.text for x in data.lines["ahem"]] == ["흠, 흠. …아무것도 아니다.", "자세가 흐트러졌군. 다시.", "보고 있었나. …흠."]
    assert not any((CHARS / "비요른" / "outfits" / o / "neck_0.webp").exists() for o in ("shirt", "formal"))   # 기본 옷만


def test_bjorn_neck_says_once_at_frame_16(app):
    bj = br.profile_for("비요른")
    b = br.Brain(br.Floor(0, 1600, 700), rng=random.Random(1), profile=bj)
    b.pos, b._goal = (800.0, 700.0), "roam"
    b._next_walk, b._next_rare, b._next_extra = 1e9, 1e9, 1e9
    b._go("neck", 0.0)
    length = sum(bj.anims["neck"][1])
    b._extra_until = length
    says, t = [], 0.0
    while t < length + 0.5:
        t += 0.02
        says += [e for e in b.tick(t, False) if e[0] == "say"]
        if t < length - 0.1:
            assert b.state == "neck", t   # 말풍선이 떠도 동작은 끝까지
    assert says == [("say", "neck")] and b.state == "stand"
