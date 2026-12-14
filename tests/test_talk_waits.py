"""동작 중 말풍선(사용자 결정 12-10, QA 전달 '2번'): 서서 하는 대기 동작·호감도 모션 중에 오는 말풍선(혼잣말·알림·퀘스트 대사)은
동작이 끝까지 나온 뒤 서기로 돌아오는 순간 말풍선·목소리·말하기 그림을 같이 시작, 여러 개면 온 순서대로.
반복이 긴 모션은 이번 바퀴에서 마무리로. 클릭·끌기는 예전처럼 바로 끊음, 드문 동작·대사 있는 대기 동작은 말풍선만."""
from __future__ import annotations

import os
import random

import pytest

from mabinogi_addon.character import brain as br
from mabinogi_addon.character import motions as mo

PROFILES = {"다래": br.DARE, "레나": br.LENA, "아리아": br.ARIA, "이안": br.IAN, "시엘": br.CIEL, "Starline": br.STARLINE,
            "비요른": br.BJORN}


def _brain(profile):
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(5), profile=profile)
    b.pos = (500.0, 700.0)
    b.state, b._goal = "stand", "roam"
    b._next_walk = b._next_extra = 1e9   # 시험 중 저절로 걷거나 다른 대기 동작을 고르지 않게
    return b


def _waiting_states(profile):
    out = []
    for state in profile.idle_states:
        if state in br.IDLE_SIT or state not in br.STANDING or state in ("stand", "walk"):
            continue
        if state == profile.rare_extra or state in (profile.idle_say or {}):
            continue
        out.append(state)
    return out


def _cases():
    for folder, profile in PROFILES.items():
        for state in _waiting_states(profile):
            yield pytest.param(folder, state, id=f"{folder}-{state}")


@pytest.mark.parametrize("folder,state", list(_cases()))
def test_idle_action_plays_to_end_then_talks(folder, state):
    """대기 동작 중 talk → 동작 장이 순서대로 끝까지, 끝난 뒤 서기에서 talk."""
    profile = PROFILES[folder]
    b = _brain(profile)
    frames, times, _loop = profile.anims[state]
    b._extra_until = 0.1 + sum(times)
    b._go(state, 0.1)
    assert b.talk_waits() and not b.talk(0.2, 10) and b.state == state
    b.hurry(0.2)
    seen, t = [], 0.1
    while b.state == state and t < 60:
        seen.append(b.frame(t))
        t += 0.02
        b.tick(t, False)
    def runs(names):
        return [n for i, n in enumerate(names) if i == 0 or names[i - 1] != n]

    order, want = runs(seen), runs(list(frames) * 10)
    assert order == want[:len(order)]   # 장 순서 그대로(끊김 없이)
    assert order[-1] == frames[-1] and b.state == "stand" and not b.talk_waits()
    assert b.talk(t, 10) and b.state in br.TALKING


@pytest.mark.parametrize("folder", ["다래", "레나", "아리아", "이안", "시엘", "Starline"])
def test_affinity_motion_plays_to_end_then_talks(folder):
    profile = PROFILES[folder]
    b = _brain(profile)
    specs = {m.key: m for m in mo.of(folder)}
    b.set_motions(specs, {k: 1 for k in specs})
    for key in specs:
        b.state = "stand"
        assert b.play_motion(key, 1.0)
        if specs[key].lines:   # 동작 말풍선 모션(♥100·125·150, 12-14)은 말풍선을 그림 위에 — 기다리지 않음, 동작은 끝까지
            assert not b.talk_waits() and b.state == "motion"
        else:
            assert b.talk_waits() and not b.talk(1.05, 10) and b.state == "motion"
        length = sum(d for _n, d in b._motion_seq)
        names = [n for n, _d in b._motion_seq]
        t, seen = 1.0, []
        while b.state == "motion" and t < 1.0 + length + 1:
            seen.append(b.frame(t))
            t += 0.05
            b.tick(t, False)
        assert seen[-1] == names[-1] and b.state != "motion", key


def test_long_loop_motion_cuts_at_this_lap():
    """레나 공중 앉기(앉기 30 → 반복 30장 × 10~20초 → 내려오기 30): 말풍선이 기다리면 이번 바퀴 끝 → 내려오기."""
    b = _brain(br.LENA)
    specs = {m.key: m for m in mo.of("레나")}
    b.set_motions(specs, {k: 1 for k in specs})
    assert b.play_motion("motion_float_sit", 0.0)
    full = sum(d for _n, d in b._motion_seq)
    assert full >= 3.0 + 10.0 + 3.0 - 0.01
    b.hurry(4.5)   # 반복 첫 바퀴 중(3.0~6.0)
    names = [n for n, _d in b._motion_seq]
    assert len(names) == 90 and names[30:60] == [f"sit_{i}" for i in range(30)] and names[-1] == "rise_29"
    assert abs(sum(d for _n, d in b._motion_seq) - 9.0) < 1e-6
    b.hurry(8.5)   # 마무리 중엔 그대로
    assert len(b._motion_seq) == 90


def test_click_and_drag_still_stop_at_once():
    b = _brain(br.DARE)
    specs = {m.key: m for m in mo.of("다래")}
    b.set_motions(specs, {k: 1 for k in specs})
    assert b.play_motion("motion_sheep_doll", 1.0)
    b.press(1.1, 500, 650)
    b.release(1.2)
    assert b.state == "surprise"
    c = _brain(br.DARE)
    c.set_motions(specs, {k: 1 for k in specs})
    assert c.play_motion("motion_sheep_doll", 1.0)
    c.press(1.1, 500, 650)
    c.move(1.2, 560, 600)
    assert c.state == "drag" and not c.talk_waits()


def test_alert_waits_too_during_motion():
    """목소리 알림(!) 알아챔도 동작 중이면 끊지 않음 — 말풍선은 끝난 뒤."""
    b = _brain(br.DARE)
    specs = {m.key: m for m in mo.of("다래")}
    b.set_motions(specs, {k: 1 for k in specs})
    assert b.play_motion("motion_bubbles", 1.0)
    b.notify(1.1)
    assert b.state == "motion"
    s = _brain(br.DARE)
    s.notify(1.0)
    assert s.state == "alert"


def test_window_shows_bubble_and_voice_after_motion_in_order():
    """PetWindow: 모션 중 say 두 번 → 말풍선 안 뜸(기다림 2). 모션이 끝나 서기로 → 첫 말풍선 + on_show(목소리) 1번 + 말하기 그림,
    첫 말풍선이 사라지면 둘째. 끌면 기다리던 것도 버림."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from mabinogi_addon.ui import pet_window as pw

    clock = {"t": 1.0}
    b = _brain(br.DARE)
    specs = {m.key: m for m in mo.of("다래")}
    b.set_motions(specs, {k: 1 for k in specs})
    w = pw.PetWindow(b, pw.load_frames("다래", br.DARE), "#888888", clock=lambda: clock["t"], game_front=lambda: False)
    shown = []
    try:
        assert b.play_motion("motion_bubbles", 1.0)
        assert not w.say("첫째 말", on_show=lambda: shown.append(1))
        assert not w.say("둘째 말", on_show=lambda: shown.append(2))
        assert w.bubble() is None and w.waiting() == 2 and b.state == "motion"
        length = sum(d for _n, d in b._motion_seq)
        while b.state == "motion":
            clock["t"] += 0.05
            w.step()
            if b.state == "motion":
                assert w.bubble() is None and shown == []
        assert clock["t"] <= 1.0 + length + 0.2
        assert w.bubble() == "첫째 말" and shown == [1] and b.state in br.TALKING and w.waiting() == 1
        for _ in range(400):
            clock["t"] += 0.05
            w.step()
            if w.bubble() == "둘째 말":
                break
        assert w.bubble() == "둘째 말" and shown == [1, 2] and w.waiting() == 0
        assert b.play_motion("motion_bubbles", clock["t"] + 20) or True
        w.say("셋째 말")
        w.hush()
        assert w.waiting() == 0
    finally:
        w.close()
