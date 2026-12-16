"""캐릭터 알파(docs/character-pet-spec.md) — 호감도 규칙·대사·펫 상태 전환·캡처 제외·캐릭터 탭."""
import datetime
import json
import os
import random
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config, paths
from mabinogi_addon.character import affinity as aff
from mabinogi_addon.character import brain as br
from mabinogi_addon.character.lines import QUEST_SITUATIONS
from mabinogi_addon.character import lines as ln
from mabinogi_addon.character import roster

ASSETS = paths.resource_dir() / "characters"
DAY = "2026-11-24"


@pytest.fixture
def growth(monkeypatch):
    """호감도 쌓기 규칙 테스트용 — 베타(11-24)엔 꺼 두었으므로(aff.GROWTH) 켜고 확인."""
    monkeypatch.setattr(aff, "GROWTH", True)


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", path)
    real_read, real_write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: real_write(data, path))
    return path


# ---- 호감도 규칙은 tests/test_affinity_v2.py(2차 규칙, 11-26 게이지 배포) ----------------------------------


# ---- 대사 --------------------------------------------------------------------------------------
def test_builtin_lines_cover_every_situation_and_every_quiet_voice_alert():
    data = ln.read(ASSETS / "다래" / "lines.json")
    assert set(ln.SITUATIONS) <= set(data.lines)
    from mabinogi_addon.ui.notifier import alert_files
    sounds = alert_files(paths.resource_dir() / "sounds" / "조용한 여성")
    assert sounds and sounds <= set(data.alerts)
    assert data.alerts["비바체 연장.mp3"] == ("비바체… 잊은 거 아니지…?",)
    moods = {line.mood for items in data.lines.values() for line in items}
    assert moods == set(ln.MOODS)  # 보통·설명·생각·기쁨 모두 쓰임


def test_picker_is_random_but_never_repeats_the_same_line_in_a_row():
    picker = ln.Picker(ln.parse(json.dumps({"schemaVersion": 1, "character": "다래",
                                            "lines": {"idle": ["가", "나", "다"], "one": ["하나"]}}).encode()),
                       random.Random(1))
    seq = [picker.pick("idle").text for _ in range(200)]
    assert all(a != b for a, b in zip(seq, seq[1:])) and set(seq) == {"가", "나", "다"}
    assert picker.pick("one") == picker.pick("one") == ln.Line("하나")  # 한 줄뿐이면 그 줄
    assert picker.pick("missing") is None


def test_lines_parse_drops_bad_lines_and_rejects_bad_files():
    data = ln.parse(json.dumps({"schemaVersion": 1, "character": "다래",
                                "lines": {"a": ["좋아", "x" * 31, "\x07", 3, {"text": "음…", "mood": "think"},
                                                {"text": "와", "mood": "angry"}, {"mood": "happy"}], "b": []},
                                "alerts": {"a.mp3": "알림", "b.mp3": "y" * 40}}).encode())
    assert data.lines == {"a": (ln.Line("좋아"), ln.Line("음…", "think"), ln.Line("와"))}  # 모르는 분위기 = 보통
    assert data.alerts == {"a.mp3": ("알림",)}
    for bad in (b"[]", b'{"schemaVersion": 2}', b'{"schemaVersion": true, "character": "a", "lines": {"a": ["b"]}}',
                b"x" * (ln.MAX_BYTES + 1)):
        with pytest.raises(ValueError):
            ln.parse(bad)


# ---- 펫 상태 전환(명세 2절 표) ----------------------------------------------------------------------
def _brain(**kw):
    kw.setdefault("profile", br.DARE_SHEET)   # 아래 일반 동작 테스트는 예전 시트 다래(착장 입었을 때) 기준 — 영상판 다래는 test_dare_video
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), **kw)
    b.pos = (300.0, 700.0)
    return b


def _run(b, t0, seconds, front, step=0.05):
    events, t = [], t0
    while t < t0 + seconds:
        t += step
        events += b.tick(t, front)
    return t, events


# 다래 기본 옷·착장은 모두 영상판(프릴 잠옷 11-30·하얀 오프숄더 12-10 — test_dare_video). 아래 일반 펫 창 테스트는 앱 밖에 보관한
# 예전 시트 다래 그림(서 있기 키 285 = FRAME_DIR_H 기준)으로 본다.
SHEET_DIR = Path(__file__).resolve().parents[1] / "docs/characters/assets/다래/시트_앱크기"


def _sheet_frames():
    from mabinogi_addon.ui.pet_window import QImage
    return {p.stem: QImage(str(p)) for p in SHEET_DIR.glob("*.png")}


def test_every_animation_frame_exists_in_assets():
    """예전 시트 다래 그림(앱 밖 보관)에 시트 프로필 동작 장이 모두 있음 — 아래 펫 창 테스트가 쓰는 그림."""
    names = {n for frames, _t, _l in br.ANIMS.values() for n in frames}
    missing = [n for n in names if not (SHEET_DIR / f"{n}.png").exists()]
    assert not missing


def test_game_front_walks_to_corner_crouches_and_dozes_then_rises_when_game_goes_back():
    b = _brain(corner=(900.0, 700.0))
    t, events = _run(b, 0, 0.5, False)
    t, events = _run(b, t, 4.5, True)
    assert ("say", "game_enter") in events and b.pos == (900.0, 700.0)
    assert b.state in br.SITTING
    t, _ = _run(b, t, 6, True)
    assert b.state == "sit_doze" and b.zzz()  # 졸림 5초 → 꾸벅 졸기(Zzz)
    t, events = _run(b, t, 2, False)
    assert ("say", "game_exit") in events and b.state in ("rise", "stand", "walk")
    assert not b.zzz()


def test_brief_focus_change_does_not_move_the_pet():
    b = _brain()
    t, _ = _run(b, 0, 0.5, True)  # 1초 안 짧은 전환은 무시
    t, _ = _run(b, t, 0.5, False)
    assert b._goal == "roam"


def test_clicks_surprise_standing_notice_sitting_and_wake_dozing():
    b = _brain()
    b.press(1, 300, 600)
    assert b.release(1) == [("click",), ("say", "click_stand")] and b.state == "surprise"
    b._go("sit_drowsy", 2)
    b.press(2, 300, 640)
    assert b.release(2)[-1] == ("say", "click_sit") and b.state == "sit_notice"
    b._go("sit_doze", 3)
    b.press(3, 300, 640)
    assert b.release(3)[-1] == ("say", "click_sleep") and b.state == "wake"
    _run(b, 3, 2, False)
    assert b.state in ("stand", "walk")  # 깜짝 깨어 일어나 서 있기


def test_drag_then_drop_falls_lands_and_gets_up():
    b = _brain()
    b.press(0, 300, 600)
    b.move(0.1, 303, 602)
    assert not b.dragging()  # 6px 안 움직임은 아직 클릭
    b.move(0.2, 400, 300)
    assert b.dragging() and b.state == "drag" and b.pos == (400.0, 400.0)
    assert b.release(0.3) == [] and b.state == "fall"
    t, events = _run(b, 0.3, 1.0, False)
    assert b.pos[1] == 700 and ("say", "dropped") in events
    _run(b, t, 3, False)
    assert b.state in ("stand", "walk")


def _drop_in_game(profile, at, corner=None):
    """게임 중 구석에 앉은 펫을 끌어 at에 놓고 12초 — (놓을 때 이벤트, 상태 순서, 마지막 자리, 대사)."""
    b = br.Brain(br.Floor(0, 1000, 700), corner=corner, rng=random.Random(1), profile=profile)
    b.pos = (500.0, 700.0)
    t, _ = _run(b, 0, 8, True)
    x, y = b.pos
    b.press(t, x, y - 100)
    b.move(t, *at)
    events = b.release(t)
    states, said = [b.state], []
    for _ in range(240):
        t += 0.05
        said += [e for e in b.tick(t, True) if e[0] == "say"]
        if b.state != states[-1]:
            states.append(b.state)
    return b, events, states, said


@pytest.mark.parametrize("profile", [br.STARLINE, br.DARE, br.LENA, br.ARIA, br.IAN],
                         ids=["Starline", "다래", "레나", "아리아", "이안"])
def test_drop_high_in_game_falls_then_walks_to_nearest_edge(profile):
    """사용자 11-30 '근처 구석으로 가게 해줘': 게임 중 공중에서 놓으면 떨어져 착지 → 가까운 화면 끝으로 걸어가 앉기.
    놓은 자리는 구석으로 저장하지 않음(corner_saved 없음), 게임 중이라 대사 없음."""
    b, events, states, said = _drop_in_game(profile, (450, 200))
    assert events == [] and b.corner is None
    assert states[:3] == ["fall", "land", "stand"] or states[:2] == ["fall", "land"]
    assert "walk" in states and states.index("walk") < states.index("crouch")
    assert b.pos == (b.floor.clamp_x(b.floor.left), 700.0) and b.state in profile.sitting
    assert ("say", "dropped") not in said


def test_drop_right_of_middle_goes_to_right_edge_and_floor_drop_walks_too():
    b, _e, _s, _ = _drop_in_game(br.DARE, (700, 200))
    assert b.pos == (b.floor.clamp_x(b.floor.right), 700.0)
    b, events, states, _ = _drop_in_game(br.DARE, (300, 700))   # 바닥에 놓음 — 바로 착지, 왼쪽 끝으로 걸어가 앉기
    assert events == [] and states[0] == "land" and "fall" not in states and "walk" in states
    assert b.pos == (b.floor.clamp_x(b.floor.left), 700.0)


def test_old_corner_is_cleared_when_dropped_in_game():
    """예전 저장 구석(450,700)으로 만든 펫도 게임 중 놓으면 그 자리 대신 가까운 끝으로(앱은 저장 구석을 더는 읽지 않음)."""
    b, _e, _s, _ = _drop_in_game(br.DARE, (450, 200), corner=(450.0, 700.0))
    assert b.corner is None and b.pos == (b.floor.clamp_x(b.floor.left), 700.0)


def test_controller_ignores_old_saved_corner(app, cfg):
    """config character.corner(예전 0.56~0.63 끌어 놓은 구석)가 남아 있어도 펫은 그 자리를 구석으로 쓰지 않음."""
    from mabinogi_addon.ui import character_controller as cc

    config.save_voice_pack("조용한 여성")
    config.save_character(pet=True, corner={"x": 450, "y": 300})
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    try:
        ctrl.start(datetime.datetime(2026, 11, 30, 13))
        assert ctrl.window is not None and ctrl.window.brain.corner is None
    finally:
        ctrl.shutdown()


def test_rubbing_head_pets_and_releasing_completes():
    b = _brain()
    t, events = 1.0, []
    for i in range(8):
        t += 0.1
        events += b.hover(t, 300 + (10 if i % 2 else -10), True)
    assert b.state == "pet_in" and not events   # 알아챔 — 대사는 쓰다듬기 모션(pet_loop)에서(사용자 11-28)
    for i in range(30):  # 문지르는 동안 반복
        t += 0.1
        b.hover(t, 300 + (10 if i % 2 else -10), True)
        events += b.tick(t, False)
    assert b.state == "pet_loop" and ("say", "pet_during") in events
    t, events = _run(b, t, 1.2, False)  # 손 뗌
    assert ("pet_done",) in events and ("say", "pet_end") in events and b.state == "pet_out"


def test_pet_needs_two_round_trips_of_20px_within_two_seconds():
    """사용자 11-24 '마우스만 지나가도 쓰다듬는 모션': 한 방향으로 20px 이상 간 뒤 돌아서야 1번, 왕복 2번(전환 3번)·2초 안."""
    def run(xs, dt=0.1, heads=None):
        b = _brain()
        events, t = [], 1.0
        for i, x in enumerate(xs):
            t += dt
            b.hover(t, x, True if heads is None else heads[i])
            if b.state == "pet_in":
                return True   # 쓰다듬기 알아챔(대사는 pet_loop에서 — 사용자 11-28)
        return False

    assert not run([200 + i * 8 for i in range(20)])                     # 한 방향으로 지나가기
    assert not run([300 + (5 if i % 2 else -5) for i in range(40)])      # 떨림 ±5(10px 되돌림)
    assert not run([300 + (3 if i % 2 else -3) for i in range(40)])
    assert not run([280, 300, 320, 300, 280, 300, 320])                  # 왕복 1번 반(전환 2번)
    assert run([280, 300, 320, 300, 280, 300, 320, 300])                 # 왕복 2번(전환 3번)
    assert not run([280, 300, 320, 300, 280, 300, 320, 300], dt=0.6)     # 천천히 — 전환 사이가 2초 창 밖
    xs = [280, 320, 280, 320, 300, 300, 280, 320, 280]                   # 전환 2번 뒤 머리를 벗어나면 처음부터
    assert not run(xs, heads=[True] * 4 + [False] + [True] * 4)
    assert run(xs)
    assert run([280, 320, 280, 320, 280])                                # 크게 빨리


def test_hover_below_head_or_while_sitting_does_not_pet():
    b = _brain()
    assert not any(b.hover(1 + i * 0.1, 300 + (10 if i % 2 else -10), False) for i in range(8))
    b._go("sit_drowsy", 2)
    assert not any(b.hover(3 + i * 0.1, 300 + (10 if i % 2 else -10), True) for i in range(8))


def test_corner_minute_event_every_minute_while_sitting_in_game():
    b = _brain(corner=(300.0, 700.0))
    t, _ = _run(b, 0, 2, True)
    t, events = _run(b, t, 600, True, step=0.5)
    assert events.count(("corner_minute",)) == 10
    t, events = _run(b, t, 120, False, step=0.5)
    assert ("corner_minute",) not in events[4:]  # 게임 밖이면 안 셈


@pytest.mark.parametrize("mood,frames", [
    ("normal", {"talk_mid_0", "talk_m1_0", "talk_m2_0", "talk_emph_0", "talk_emph2_0"}),  # 20자 → 중간 강조
    ("explain", {"talk_mid_0", "talk_emph_0", "talk_emph2_0", "talk_m1_0", "talk_base_0", "talk_m2_0"}),
    ("think", {"talk_think_0"}),
    ("happy", {"talk_smile_0"}),
    ("angry", {"talk_mid_0", "talk_m1_0", "talk_m2_0", "talk_emph_0", "talk_emph2_0"}),
])
def test_talking_picks_frames_by_mood_then_closes_mouth(mood, frames):
    """새 말하기(사용자 11-24): 사이 → 입만 바꾸기, 설명은 첫머리 강조, 생각·기쁨은 그 그림, 끝은 base → 사이 → 서기."""
    b = _brain()
    b._target = (800.0, 700.0)
    b._go("walk", 0)
    assert b.talk(1.0, 20, mood) is True and b._target is None  # 걷다 멈추고 말함
    until = b._talk_until
    seen = {b.frame(1.0 + i * 0.05) for i in range(int((until - 1.0) / 0.05))}
    seen.discard("talk_blink_0")
    assert frames <= seen <= frames | {"talk_base_0"}
    _run(b, 1.0, until - 1.0 + 0.1, False)
    assert b.state == "talk_end"
    end0 = b._t0
    assert b.frame(end0 + 0.1) == "talk_base_0" and b.frame(end0 + 0.4) == "talk_mid_0"
    _run(b, until, 1.0, False)
    assert b.state in ("stand", "walk")


def test_talk_start_order_emphasis_once_and_blinks():
    b = _brain()
    b.talk(10.0, 30, "normal")  # 30글자 → 2.1초
    assert b.frame(10.05) == "talk_mid_0"  # 서기 → 사이
    assert b.frame(10.25) == "talk_m1_0"  # → 입만 바꾸기(m1·m2·m1·base)
    seq = [b.frame(10.2 + 0.2 * i + 0.01) for i in range(30)]
    assert sum(1 for x, y in zip(seq, seq[1:]) if y == "talk_emph_0" and x != "talk_emph_0") == 1  # 강조 한 문장 1번
    short = _brain()
    short.talk(0.0, 8, "normal")  # 12자 미만 → 강조 없음
    assert short._emph_at is None
    gaps = [y - x for x, y in zip(b._blinks, b._blinks[1:])]
    assert all(3.0 <= g <= 5.0 for g in gaps) and 3.0 <= b._blinks[0] - 10.2 <= 5.0


def test_aria_picks_talk_set_a_or_b_each_time():
    b = _aria()
    picked = set()
    for i in range(40):
        b._go("stand", i * 10)
        b.talk(i * 10.0, 10)
        picked.add(b._talk_set["base"])
    assert picked == {"talk_a_base_0", "talk_b_base_0"}


@pytest.mark.parametrize("profile,folder", [(br.DARE, "다래"), (br.ARIA, "아리아"), (br.IAN, "이안"), (br.LENA, "레나"),
                                            (br.STARLINE, "Starline")])
def test_every_picture_change_is_instant_no_ghost(app, profile, folder):
    """잔상 없음(사용자 11-24 '클릭·착지·손짓 때 잔상' — QA ghost_survey: 덮기 전환이 포즈가 다른 두 그림을 0.13초 겹침).
    덮기 전환을 없애 모든 캐릭터·시나리오(서서 클릭·말 4분위기·강조·대기 동작·알림·끌기→착지·쓰다듬기·구석→일어나기)에서
    그리는 그림은 늘 한 장."""
    from mabinogi_addon.ui.pet_window import PetWindow, load_frames

    clock = [5.0]
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), profile=profile)
    b.pos = (300.0, 700.0)
    w = PetWindow(b, load_frames(folder, profile), "#888888", clock=lambda: clock[0])
    seen = set()

    def run(seconds, front=False, each=None):
        for i in range(int(seconds * 60)):
            clock[0] += 1 / 60
            if each:
                each(i)
            w._game_front = lambda: front
            w.step()
            layers = w.layers(clock[0])
            assert len(layers) == 1 and layers[0][1] == 1.0, layers
            seen.add(layers[0][0])

    try:
        b._next_walk = 1e9
        run(0.3)
        b.press(clock[0], 300, 600)
        w.events.emit(b.release(clock[0]))
        for mood in ("normal", "explain", "think", "happy"):
            b.talk(clock[0], 24, mood)
            run(2.5)
        b._next_extra = clock[0]
        run(3)
        b.notify(clock[0])
        run(2)
        b.press(clock[0], 300, 600)
        run(0.5, each=lambda i: b.move(clock[0], 300 + i * 3, 600 - i * 4))
        b.release(clock[0])
        run(3)
        x0 = b.pos[0]
        run(3, each=lambda i: b.hover(clock[0], x0 + (25 if (i // 6) % 2 else -25), True))
        run(2.5)
        b.corner = (900.0, 700.0)
        run(9, front=True)
        run(3, front=False)
    finally:
        w.close()
    assert any(n.startswith("talk_") for n in seen) and any(n.startswith(("land", "pet")) for n in seen)


def test_talking_while_sitting_or_busy_keeps_the_picture():
    b = _brain()
    for state in ("sit_drowsy", "sit_doze", "crouch", "land", "pet_loop", "drag"):
        b._go(state, 1)
        assert b.talk(1, 8, "happy") is False and b.state == state


def test_click_while_talking_is_surprise():
    b = _brain()
    b.talk(1, 20)
    b.press(1.1, 300, 600)
    assert b.release(1.1)[-1] == ("say", "click_stand") and b.state == "surprise"


def test_alert_notice_pose():
    b = _brain()
    b.notify(1)
    assert b.state == "alert"
    b._go("sit_half", 2)
    b.notify(2)
    assert b.state == "sit_notice"


# ---- 창·탭·연결 ---------------------------------------------------------------------------------
def test_pet_window_is_excluded_from_capture_and_takes_no_focus(app, monkeypatch):
    from PySide6.QtCore import Qt

    from mabinogi_addon.system import capture_exclusion
    from mabinogi_addon.ui import overlay_capture
    from mabinogi_addon.ui.pet_window import PetWindow

    calls = []
    monkeypatch.setattr(capture_exclusion, "available", lambda: True)
    monkeypatch.setattr(capture_exclusion, "set_excluded", lambda hwnd, on: calls.append(on) or True)
    assert "PetWindow" in overlay_capture.OVERLAYS
    w = PetWindow(_brain(), _sheet_frames(), roster.DARE.color)
    try:
        assert overlay_capture.is_overlay(w)
        w.show()
        app.processEvents()
        assert True in calls  # 뜨자마자 판독 캡처에서 뺌
        flags = w.windowFlags()
        assert flags & Qt.WindowType.WindowDoesNotAcceptFocus and flags & Qt.WindowType.WindowStaysOnTopHint
        assert w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    finally:
        w.close()


def test_pet_window_draws_figure_190px_and_follows_feet(app):
    from mabinogi_addon.ui.pet_window import FOOT, WIN_H, PetWindow

    clock = [5.0]
    b = _brain()
    w = PetWindow(b, _sheet_frames(), roster.DARE.color, clock=lambda: clock[0])
    try:
        w.grab()
        from mabinogi_addon.ui.pet_window import FRAME_DIR_H
        stand_h = _img_of(SHEET_DIR / "stand_0.png").shape[0]
        # 시트 그림은 기준 키 FRAME_DIR_H(285)를 190으로 — 서 있기는 그림 키만큼
        assert abs(w._sprite.height() - br.FIGURE_H * stand_h / FRAME_DIR_H) <= 1
        assert (w.x() + w.width() / 2, w.y() + WIN_H - FOOT) == b.pos
        w.say(ln.Line("응… 안녕.", "happy"))
        assert w.bubble() == "응… 안녕." and w.bubble_shown() == "응"  # 한 글자씩
        assert b.state == "talk_happy" and b.frame(clock[0]) == "talk_smile_0"
        clock[0] += 0.15
        assert w.bubble_shown() == "응… "[:3]
        clock[0] += 1
        w.step()
        assert w.bubble_shown() == "응… 안녕." and b.state == "talk_end"  # 다 나옴 → 입 다묾
        clock[0] += 10
        w.step()
        assert w.bubble() is None and b.state in ("stand", "walk")
    finally:
        w.close()


def test_sound_listener_raises_affinity_and_notices_only_for_chosen_voice(growth, app, cfg, monkeypatch):
    from mabinogi_addon.ui import character_controller as cc
    from mabinogi_addon.ui import notifier

    config.save_voice_pack("조용한 여성")
    config.save_character(rules={"action_chance": 1})   # 행동 점수 확률을 1로(규칙 값 덮어쓰기)
    ctrl = cc.CharacterController()
    sounds = paths.resource_dir() / "sounds"
    notifier._announce("vivace", sounds / "조용한 여성" / "비바체 연장.mp3")
    assert ctrl.affinity.value == 0  # 제작자 아님(알파는 제작자 전용) — 아무것도 안 함
    ctrl.set_enabled(True)
    try:
        notifier._announce("vivace", sounds / "조용한 여성" / "비바체 연장.mp3")
        notifier._announce("vivace", sounds / "비바체 연장.mp3")  # 기본 녹음 — 다른 목소리
        notifier._announce("preview", sounds / "조용한 여성" / "투아림 부스트 발동 직전.mp3")  # 미리듣기
        assert ctrl.affinity.value == 1   # 처음 알림 +1, 같은 5분 안엔 안 오름
        saved = config.load_affinity("조용한 여성")
        assert saved["actionPoints"] == 1 and saved["value"] == 1
    finally:
        ctrl.shutdown()
    notifier._announce("vivace", sounds / "조용한 여성" / "비바체 연장.mp3")
    assert ctrl.affinity.value == 1  # 끈 뒤엔 안 받음


def test_launch_bonus_once_a_day_and_greeting(growth, app, cfg):
    from mabinogi_addon.ui import character_controller as cc

    config.save_voice_pack("조용한 여성")
    config.save_character(rules={"action_chance": 1})
    ctrl = cc.CharacterController()
    try:
        now = datetime.datetime(2026, 11, 24, 13, 0)
        ctrl.start(now)
        assert ctrl.affinity.value == 0  # 비제작자: 켜기 보너스·인사 없음
        ctrl.set_enabled(True)
        ctrl.start(now)
        ctrl.start(now)
        assert ctrl.affinity.value == 1 and config.load_pet_last_seen() == "2026-11-24"   # 켜기 = 행동 점수(5분 쿨다운)
    finally:
        ctrl.shutdown()
    g = cc.greeting
    assert g("2026-11-24", now) is None
    assert g("2026-11-20", now) == "hello_long" and g("2026-11-23", now) == "hello"
    assert g("2026-11-23", datetime.datetime(2026, 11, 24, 2)) == "night"
    assert g("", datetime.datetime(2026, 11, 24, 7)) == "morning"


def test_character_tab_cards_choose_voice_and_toggle_pet(app, cfg, monkeypatch):
    from mabinogi_addon.ui import character_tab as ct

    played = []
    monkeypatch.setattr(ct.CharacterTab, "_play_sample", lambda self, pack: played.append(pack))
    tab = ct.CharacterTab()
    changed, toggled = [], []
    tab.voice_pack_changed.connect(lambda: changed.append(1))
    tab.pet_toggled.connect(toggled.append)
    # 카드 순서(사용자 11-24, 베르타 12-05 — 예전 자연스러운 여성 ??? 자리): Starline → 레나 → 다래 → 이안 → 아리아 → 시엘 → 베르타(??? 자연스러운 남성 12-07 폐기)
    assert [c.character.name for c in tab.cards] == ["Starline", "레나", "다래", "이안", "아리아", "시엘", "베르타", "비요른", "모나"]
    assert not any(c.selected() for c in tab.cards)  # 기본 녹음 — 고른 카드 없음
    tab.cards[6].clicked.emit(tab.cards[6].character)  # 누르면 인사만(사용자 11-25 B안) — 선택은 그대로
    assert config.load_voice_pack() == "" and played == ["자연스러운 여성"] and changed == []
    assert tab.cards[6].pending() and tab.cards[6].apply_button.isVisibleTo(tab.cards[6])
    tab.cards[6].apply_button.click()                  # 카드 안 '이 캐릭터로 적용' → 그 목소리로(베르타 = 자연스러운 여성 팩)
    assert config.load_voice_pack() == "자연스러운 여성" and changed == [1] and played == ["자연스러운 여성"]
    assert [c.selected() for c in tab.cards] == [False, False, False, False, False, False, True, False, False]
    assert not tab.cards[6].pending()
    tab.choose(roster.DARE)
    assert tab.cards[2].selected() and "돌아다녀요" in tab.pet_hint.text()
    tab.pet_switch.setChecked(True)
    assert toggled == [True] and config.load_pet_on() is True
    tab.grab()


def test_tab_min_width_is_96_for_seven_tabs():
    from mabinogi_addon.ui import main_window

    assert "min-width: 96px" in main_window._tab_qss(True) and "104px" not in main_window._tab_qss(False)


def test_creator_sets_affinity_directly_with_number_and_stage_buttons(app, cfg, monkeypatch):
    from mabinogi_addon.ui import character_tab as ct

    config.save_character(affinity=("조용한 여성", {"rules": 2, "value": 3, "day": DAY, "gained": 3, "actionPoints": 3}))
    tab = ct.CharacterTab()
    tab.set_creator(True)
    edited = []
    tab.affinity_edited.connect(lambda: edited.append(1))
    tab.menu_pressed(tab.cards[2], "test")   # 다래(카드 순서 11-24) — 호감도 숫자·구간 버튼은 시험 칸으로(8-2절)
    editor = tab.test_panel.editor
    assert editor.spin.value() == 3 and [b.text() for b in editor.buttons] == ["0", "25", "50", "75", "100", "125", "150"]   # 12-14
    editor.buttons[3].click()
    saved = config.load_affinity("조용한 여성")
    assert saved["value"] == 75 and saved["cleared"] == 3 and saved["clearedStage"] == 75  # 25·50·75 구간 깬 것으로
    assert saved["gained"] == 3 and saved["actionPoints"] == 3  # 오늘 값은 그대로(하루 상한과 무관)
    assert tab.cards[2]._affinity == 75 and tab.cards[2]._quest == "♥ 124에서 다음 이야기" and edited == [1]   # 12-14 — 100은 닿으면 열림, 125 이벤트에서 멈춤
    assert tab.cards[4]._quest.startswith("오늘 할 일 — 0/2일 채움")
    editor.spin.setValue(42)
    assert config.load_affinity("조용한 여성")["value"] == 42
    tab.menu_pressed(tab.cards[3], "test")   # 이안
    tab.test_panel.editor.buttons[6].click()
    assert config.load_affinity("차분한 남성")["value"] == 150


def test_settings_voice_choice_hides_for_creator_and_follows_character_tab(app, cfg):
    from mabinogi_addon.ui.settings_tab import SettingsTab

    tab = SettingsTab(None)
    tab.set_voice_visible(False)
    assert not tab._voice_box.isVisibleTo(tab)
    config.save_voice_pack("조용한 여성")
    tab.sync_voice_choice()
    assert tab._voice_pack.currentData() == "조용한 여성"
    tab.set_voice_visible(True)
    assert tab._voice_box.isVisibleTo(tab)


def test_frame_sizes_match_standing_height():
    from mabinogi_addon.image_io import imread
    import cv2

    # 다래 영상판(11-28): 서 있기 상자 키 412(Starline 524 × 0.787), 걷기 14장 상자 그대로
    stand = imread(ASSETS / "다래" / "stand_0.webp", cv2.IMREAD_UNCHANGED)
    walk = [imread(ASSETS / "다래" / f"walk_{i}.webp", cv2.IMREAD_UNCHANGED).shape[0] for i in range(12, 28)]
    assert stand.shape[0] == 412 and len(set(walk)) == 1   # 새 걷기(11-29)는 링·날개가 높아 상자 433 — 키는 test_dare_video(눈 높이)


# ---- 아리아(부드러운 여성, 사용자 11-24 알파 포함 — docs/characters/아리아.md) -------------------------------
ARIA = ASSETS / "아리아"
# 아리아 기본 옷은 영상판(11-29, test_aria_video) — 아래 예전 시트 동작 테스트는 착장(ARIA_SHEET)과 앱 밖 보관 시트 그림으로
ARIA_SHEET_DIR = Path(__file__).resolve().parents[1] / "docs/characters/assets/아리아/시트_앱크기"


def _aria(**kw):
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(5), profile=br.ARIA_SHEET, **kw)   # 예전 시트(착장)
    b.pos = (300.0, 700.0)
    return b


def test_aria_roster_card_and_frames():
    aria = roster.by_pack("부드러운 여성")
    assert (aria.name, aria.known, aria.has_pet, aria.color) == ("아리아", True, True, "#F5A25D")
    assert (ASSETS / aria.card).is_file() and roster.folder(aria) == "아리아"
    assert [c.name for c in roster.ROSTER] == ["Starline", "레나", "다래", "이안", "아리아", "시엘", "베르타", "비요른", "모나"]   # 카드 순서(사용자 11-24, 시엘 11-30, 베르타 12-05)
    names = {n for frames, _t, _l in br.ARIA_SHEET.anims.values() for n in frames}
    assert not [n for n in names if not (ARIA_SHEET_DIR / f"{n}.png").exists()]


def test_aria_standing_height_drag_edges_and_walk_hair_color():
    import cv2
    from mabinogi_addon.image_io import imread

    stand = imread(ARIA_SHEET_DIR / "stand_0.png", cv2.IMREAD_UNCHANGED)
    assert stand.shape[0] == 285
    for name in ():  # 11-24부터 서 있는 계열은 키 대신 머리 폭으로 맞춤 — test_standing_frames_keep_head_size_within_5_percent
        assert abs(imread(ARIA_SHEET_DIR / f"{name}.png", cv2.IMREAD_UNCHANGED).shape[0] - 285) <= 3, name
    for name in ("drag_0", "drag_1"):  # 옅은 막(알파 1~40)을 지워 가장자리는 투명
        a = imread(ARIA_SHEET_DIR / f"{name}.png", cv2.IMREAD_UNCHANGED)[..., 3]
        corners = [a[0, 0], a[0, -1], a[-1, 0], a[-1, -1]]
        assert max(corners) == 0 and ((a > 0) & (a <= 40)).mean() < 0.02  # 막이 남으면 네 귀퉁이·옅은 칸이 차 있음

    import numpy as np

    def top_lab(frame):
        top = frame[: int(frame.shape[0] * 0.18)]
        solid = top[..., 3] > 220
        lab = cv2.cvtColor(top[..., :3].copy(), cv2.COLOR_BGR2LAB).reshape(-1, 3)[solid.reshape(-1)]
        return np.median(lab.astype(float), axis=0)

    walk = imread(ARIA_SHEET_DIR / "walk_0.png", cv2.IMREAD_UNCHANGED)
    d = top_lab(walk) - top_lab(stand)
    delta = float(np.sqrt(((d * np.array([100 / 255, 1, 1])) ** 2).sum()))  # OpenCV Lab(8비트) → L 0~100
    assert delta < 4, delta  # 걷기 정수리 머리색을 서 있기에 맞춤


def test_aria_lines_have_stroke_click_and_no_sleep_click():
    data = ln.read(ARIA / "lines.json")
    assert data.character == "아리아"
    assert set(ln.SITUATIONS) - {"click_sleep"} <= set(data.lines)
    assert "idle_extra_click" in data.lines and "click_sleep" not in data.lines  # 머리 쓰다듬는 중 클릭(공통 이름)
    from mabinogi_addon.ui.notifier import alert_files
    sounds = alert_files(paths.resource_dir() / "sounds" / "부드러운 여성") - {"파티 알림.mp3"}
    assert len(data.alerts) == 14 and sounds <= set(data.alerts)   # 11 + 투아림 2차 말풍선(11-24, 녹음은 나중)   # + 아리아 인사2·파티 알림 말풍선(11-27)
    assert data.alerts["비바체 연장.mp3"] == ("비바체~ 잊은 거 아니지?",)
    assert data.lines["annoyed_click"][0].text == "으응… 너무 자주 누르면 어지러워."


def test_aria_sits_without_dozing_and_smiles_when_clicked():
    b = _aria(corner=(900.0, 700.0))
    t, _ = _run(b, 0, 0.5, False)
    t, _ = _run(b, t, 5, True)
    assert b.state in br.ARIA_SHEET.sitting
    seen = set()
    for _ in range(400):
        t += 0.05
        b.tick(t, True)
        seen.add(b.frame(t))
        assert b.state not in ("sit_doze", "wake") and not b.zzz()
    assert {"sit_0", "sit_1", "sit_2", "sit_3"} <= seen  # 머리 안고 앉아 웃음 반복
    b.press(t, 900, 640)
    assert b.release(t)[-1] == ("say", "click_sit") and b.frame(t) == "sit_1"  # 앉아서 클릭 = 웃음


def test_aria_alternates_stand_and_hair_stroke_and_walking_cuts_it():
    b = _aria()
    b._next_walk = 1e9
    t, _ = _run(b, 0, 16, False)
    assert b.state == "hairstroke" or b._extra_until > 0  # 8~15초 안에 머리 쓰다듬기 시작
    t, _ = _run(b, t, 4.0, False)
    assert b.state == "stand"  # 1~2바퀴(약 1.9초씩) 뒤 서 있기로
    b._go("hairstroke", t)
    b._extra_until = t + 2
    b._next_walk = t
    t, _ = _run(b, t, 0.1, False)
    assert b.state == "hairstroke"  # 걸을 차례여도 끝까지(사용자 11-28 'idle 중에는 끝나고 걷게')
    t, _ = _run(b, t, 2.0, False)
    assert b.state == "walk"  # 끝나 서 있기로 돌아오면 바로 걸음


def test_aria_click_while_stroking_hair_says_stroke_click():
    b = _aria()
    b._go("hairstroke", 1)
    b._extra_until = 10
    b.press(1.2, 300, 600)
    assert b.release(1.2) == [("click",), ("say", "idle_extra_click")] and b.state == "surprise"
    b._go("stand", 2)
    b.press(2.1, 300, 600)
    assert b.release(2.1)[-1] == ("say", "click_stand")


def test_aria_think_mood_falls_back_to_normal_mouth():
    b = _aria()
    assert b.talk(1, 10, "think") and b.state == "talk"  # 생각 그림 없음 → 보통 말하기
    assert b.talk(2, 10, "happy") and b.state == "talk_happy"


def test_idle_timing_is_a_settings_value():
    p = br.ARIA_SHEET.with_timing({"gap": [3, 4], "laps": [2, 2]})
    assert p.idle_gap == (3.0, 4.0) and p.idle_laps == (2, 2)
    assert br.ARIA_SHEET.with_timing({"gap": [5, 1]}).idle_gap == (8.0, 15.0)  # 잘못된 값은 무시


def test_choosing_other_character_swaps_the_pet(app, cfg, monkeypatch):
    from mabinogi_addon.ui import character_controller as cc

    config.save_voice_pack("조용한 여성")
    config.save_character(pet=True)
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    try:
        ctrl.start(datetime.datetime(2026, 11, 24, 13))
        assert ctrl.window is not None and ctrl.window.brain.profile.anims is br.DARE.anims  # 다래(기본 옷 = 영상판)
        first = ctrl.window
        config.save_voice_pack("부드러운 여성")
        ctrl.voice_changed()
        assert ctrl.window is not None and ctrl.window is not first and ctrl.window.brain.profile.idle_extra == "hairstroke"
        assert ctrl.window.tint.name() == "#f5a25d" and ctrl.picker().data.character == "아리아"
        config.save_voice_pack("")
        ctrl.voice_changed()
        assert ctrl.window is None  # 기본 목소리(캐릭터 없음) → 펫 없음
    finally:
        ctrl.shutdown()


def test_quest_text_shows_25_quest_progress_then_next_story():
    a = aff.Affinity()
    assert a.quest_text("아리아", "2026-12-08") == "오늘 할 일 — 0/2일 채움\n☐ 쓰다듬기  ☐ 찔러 보기(캐릭터 누르기)"
    b = aff.Affinity.load({"value": 30, "cleared": 1})
    assert b.quest_text("다래") == "다음 이야기는 준비 중이에요"
    assert aff._has_final("곰") and not aff._has_final("다래") and aff._has_final("Starline")


def test_card_preview_plays_pack_greeting_first_without_flat_fallback(tmp_path, monkeypatch):
    """카드 인사 녹음(사용자 11-24): 그 팩에 인사.mp3가 있으면 그것, 없으면 투아림 알림. 기본 녹음 인사로 폴백하지 않음."""
    from mabinogi_addon.ui import notifier

    sounds = tmp_path / "sounds"
    (sounds / "인사 있음").mkdir(parents=True)
    (sounds / "인사 없음").mkdir()
    for folder in (sounds / "인사 있음", sounds / "인사 없음", sounds):
        (folder / notifier.SAMPLE_FILE).write_bytes(b"x")
    (sounds / "인사 있음" / "인사.mp3").write_bytes(b"x")
    (sounds / "인사.mp3").write_bytes(b"x")  # 팩 밖(기본 녹음) 인사는 쓰지 않음
    monkeypatch.setattr(notifier, "SOUND_DIR", sounds)
    monkeypatch.setattr(config, "load_voice_pack", lambda *a, **k: "인사 없음")
    assert notifier.greeting_path("인사 있음") == sounds / "인사 있음" / "인사.mp3"
    assert notifier.greeting_path("인사 없음") == sounds / "인사 없음" / notifier.SAMPLE_FILE
    assert notifier.alert_files(sounds / "인사 있음") == {notifier.SAMPLE_FILE}  # 인사는 알림 파일로 안 셈


def test_card_click_plays_greeting_of_chosen_pack(app, cfg, monkeypatch):
    from mabinogi_addon.ui import character_tab as ct
    from mabinogi_addon.ui import notifier

    played = []
    monkeypatch.setattr(notifier, "greeting_path", lambda pack: played.append(pack) or Path("없음.mp3"))
    tab = ct.CharacterTab()
    tab.preview(roster.DARE)
    assert played == ["조용한 여성"]
    tab.choose(roster.DARE)            # 적용은 인사를 다시 안 틂
    assert played == ["조용한 여성"]


def test_tuarim_extra_alert_uses_second_recording_slot(tmp_path, monkeypatch):
    """투아림 추가 알림 자리(사용자 11-24): '…2.mp3'가 팩에 있으면 그것, 없으면 첫 알림 소리. 팩 바꾸면 둘 다 갱신."""
    from types import SimpleNamespace

    from mabinogi_addon.ui import notifier, tuarim_tab

    sounds = tmp_path / "sounds"
    for pack in ("둘 있음", "하나만"):
        (sounds / pack).mkdir(parents=True)
        (sounds / pack / tuarim_tab.TUARIM_SOUND).write_bytes(b"x")
    (sounds / "둘 있음" / "투아림 부스트 발동 직전2.mp3").write_bytes(b"x")
    monkeypatch.setattr(notifier, "SOUND_DIR", sounds)
    pack = {"name": "둘 있음"}
    monkeypatch.setattr(config, "load_voice_pack", lambda *a, **k: pack["name"])
    assert tuarim_tab._tuarim_sounds() == {"tuarim": sounds / "둘 있음" / tuarim_tab.TUARIM_SOUND,
                                           "tuarim2": sounds / "둘 있음" / "투아림 부스트 발동 직전2.mp3"}
    played, loaded = [], []
    fake = SimpleNamespace(_paused=False, _thresholds=[80, 95], _sounds=[True, True],
                           _notifier=SimpleNamespace(play=lambda key: played.append(key) or True,
                                                     set_sounds=loaded.append))
    tuarim_tab.TuarimTab._play(fake, 80)
    tuarim_tab.TuarimTab._play(fake, 95)
    assert played == ["tuarim", "tuarim2"]
    pack["name"] = "하나만"
    tuarim_tab.TuarimTab.refresh_sound(fake)
    assert loaded[-1] == {"tuarim": sounds / "하나만" / tuarim_tab.TUARIM_SOUND,
                          "tuarim2": sounds / "하나만" / tuarim_tab.TUARIM_SOUND}  # 2 없으면 첫 알림 소리


def test_second_alert_bubble_falls_back_to_first_line_and_counts_as_alert(growth, app, cfg):
    from mabinogi_addon.ui import character_controller as cc
    from mabinogi_addon.ui import notifier

    picker = ln.Picker(ln.parse(json.dumps({"schemaVersion": 2, "character": "x", "lines": {"idle": ["a"]},
                                            "alerts": {"투아림 부스트 발동 직전.mp3": "곧 터져"}}).encode()))
    assert picker.alert("투아림 부스트 발동 직전2.mp3") == picker.alert("투아림 부스트 발동 직전.mp3")  # 2차 줄 없으면 1차
    picker = ln.Picker(ln.read(ARIA / "lines.json"))
    assert picker.alert("비바체 연장2.mp3").text == "비바체, 잊으면 안 돼!"  # 있는 2차 줄은 그대로
    config.save_voice_pack("부드러운 여성")
    config.save_character(rules={"action_chance": 1})
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    try:
        notifier._announce("tuarim2", paths.resource_dir() / "sounds" / "부드러운 여성" / "투아림 부스트 발동 직전2.mp3")
        assert ctrl.affinity.action_points == 1  # 추가 알림도 같은 '목소리 알림' 행동(확률 1로)
    finally:
        ctrl.shutdown()


# ---- 호감도 구간 대사(사용자 11-24 '대사는 일단 넣어' — 목소리는 녹음 뒤) -----------------------------------
def _doc(lines, version=2):
    return json.dumps({"schemaVersion": version, "character": "다래", "lines": lines}).encode()


def test_lines_schema_reads_old_and_new_stage_voice_keys():
    old = ln.parse(_doc({"idle": ["가"]}, version=1))
    assert old.lines["idle"] == (ln.Line("가"),)
    data = ln.parse(_doc({"idle": [
        {"text": "가", "stage": 25, "voice": "대사/구간_25.mp3"},
        {"text": "나", "stage": 30},                  # 모르는 구간 → 0
        {"text": "다", "stage": "50"},                # 문자열 → 0
        {"text": "라", "voice": "../밖.mp3"},          # 팩 밖 경로 → 버림
        {"text": "마", "voice": "C:/x.mp3"},
        {"text": "바", "voice": "대사/소리.wav"},
        {"text": "x" * 31, "stage": 25},              # 30자 넘으면 그 줄만 버림
    ], "stage_up": [{"text": "올랐다", "stage": 25}]}))
    got = {line.text: (line.stage, line.voice) for line in data.lines["idle"]}
    assert got == {"가": (25, "대사/구간_25.mp3"), "나": (0, None), "다": (0, None), "라": (0, None),
                   "마": (0, None), "바": (0, None)}
    assert data.lines["stage_up"][0].stage == 25
    with pytest.raises(ValueError):
        ln.parse(_doc({"idle": ["가"]}, version=3))


def test_pick_uses_only_unlocked_stages_and_doubles_the_current_one():
    data = ln.parse(_doc({"idle": [
        {"text": "영", "stage": 0}, {"text": "이오", "stage": 25}, {"text": "오십", "stage": 50}]}))
    picker = ln.Picker(data, random.Random(11))
    assert {picker.pick("idle", 0).text for _ in range(50)} == {"영"}
    picker = ln.Picker(data, random.Random(11))
    seq = [picker.pick("idle", 25).text for _ in range(3000)]
    assert set(seq) == {"영", "이오"} and all(a != b for a, b in zip(seq, seq[1:]))
    # 연속 금지 때문에 두 줄이면 번갈아 — 세 줄(구간 50)에서 지금 구간 줄이 2배인지 본다
    picker = ln.Picker(data, random.Random(11))
    seq = [picker.pick("idle", 50).text for _ in range(6000)]
    share = seq.count("오십") / len(seq)
    assert 0.37 < share < 0.44, share  # 2:1:1 가중 + 연속 금지 → 정상 상태 0.40(가중치 없으면 0.33)


def test_both_characters_have_24_stage_lines_and_voices_kept():
    for name, extra_voice in (("다래", "자다깸"), ("아리아", "머리정리")):
        data = ln.read(ASSETS / name / "lines.json")
        staged = [line for key, items in data.lines.items() for line in items if line.stage > 0
                  and key not in QUEST_SITUATIONS and key != ln.EVENT_SITUATION]   # 퀘스트 대사(8절)·♥125 이벤트는 따로
        assert len(staged) == 36 and sorted({line.stage for line in staged}) == [25, 50, 75, 100, 125, 150]   # ♥100·125 12줄(12-14)
        ups = [line for line in data.lines["stage_up"] if line.stage not in (100, 125)]
        assert [line.stage for line in ups] == [25, 50, 75, 150]   # A안(12-03) — 100 줄이 150으로(녹음 파일 이름은 그대로)
        assert [line.voice for line in ups] == [f"대사/구간_{s}.mp3" for s in (25, 50, 75, 100)]
        voices = {line.voice for items in data.lines.values() for line in items if line.voice}
        assert len(voices) == 14 and f"대사/{extra_voice}.mp3" in voices  # 0구간 10줄 + 구간 오름 4줄
        assert {"hello", "click_stand", "pet_end", "game_exit", "idle"} <= {
            k for k, items in data.lines.items() if any(line.stage == 150 for line in items)}


class _FakeWindow:
    def __init__(self):
        self.said = []
        self.marks = []
        self.more = []
        self.notes = []
        self.brain = br.Brain(br.Floor(0, 1000, 700))

    def say(self, line, mood="normal", more=False, note="", on_show=None):
        self.said.append(line.text if line is not None and not isinstance(line, str) else line)
        self.more.append(more)
        self.notes.append(note)
        if on_show is not None:
            on_show()

    def set_mark(self, kind):
        self.marks.append(kind)

    def isVisible(self):  # noqa: N802
        return True


def test_stage_up_once_highest_only_no_drop_line_and_silent_without_pet(app, cfg):
    from mabinogi_addon.ui import character_controller as cc
    from mabinogi_addon.ui import character_tab as ct

    config.save_voice_pack("조용한 여성")
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    tab = ct.CharacterTab()
    tab.affinity_edited.connect(ctrl.reload_affinity)
    ctrl.window = fake = _FakeWindow()
    try:
        tab.set_affinity("조용한 여성", 25)  # 제작자 구간 버튼으로 올림
        assert fake.said == ["…너, 생각보다 괜찮은 사람이네."]
        tab.set_affinity("조용한 여성", 150)  # 50·75를 건너뜀 → 가장 높은 구간 것 하나만
        assert fake.said[-1] == "…이 열쇠, 너한테 줄게. 내 마음 열쇠야." and len(fake.said) == 2
        tab.set_affinity("조용한 여성", 50)  # 내려감 → 말 없음
        assert len(fake.said) == 2
        assert ctrl._pick("hello").stage <= 50
        ctrl.window = None  # 펫 꺼짐 → 말하지 않고 밀린 것도 안 쌓음
        tab.set_affinity("조용한 여성", 75)
        ctrl.window = fake
        tab.set_affinity("조용한 여성", 75)
        assert len(fake.said) == 2
    finally:
        ctrl.window = None
        ctrl.shutdown()


def test_quest_clear_triggers_stage_up_line(growth, app, cfg):
    from mabinogi_addon.ui import character_controller as cc

    yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    config.save_voice_pack("부드러운 여성")
    config.save_character(rules={"action_chance": 1})
    config.save_character(affinity=("부드러운 여성", {"rules": 2, "value": 24, "quest": {
        "pet": {"last": yesterday, "run": 1}, "click": {"done": True}, "game": {"done": True}}}))   # 옛 저장값 → 1일 채움
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    ctrl.window = fake = _FakeWindow()
    try:
        ctrl._on_events([("pet_done",)])  # 이틀째 쓰다듬기 + 찔러 보기 → 25 퀘스트 다 채움 — 저절로 끝나지 않음(8절)
        ctrl.affinity.poked(0, cc.today())
        assert ctrl.affinity.stage == 0 and ctrl.affinity.value == 24 and fake.said == []
        ctrl._refresh_quest()
        assert fake.marks[-1] == "offer" and fake.brain.quest_click   # 아직 안 받음 → 노란 !
        ctrl._on_events([("quest_click",)])   # ! → 받기 + 퀘스트 대사(이미 다 채웠으니 바로 노란 ?)
        assert ctrl.affinity.taken and fake.notes[-1] == "다 채웠어요 — 2/2일"
        while ctrl._queue:
            ctrl._on_events([("quest_click",)])
        assert fake.marks[-1] == "done"
        n = len(fake.said)
        ctrl._on_events([("quest_click",)])   # 노란 ? → 고마워 + ▼ → 누르면 구간 오름 대사
        assert ctrl.affinity.stage == 25 and ctrl.affinity.cleared == 1   # 값 = 25(+ 말풍선 행동 점수)
        assert fake.said[n] == "매일 와 줘서 고마워! 덕분에 신났어~" and fake.more[n] is True
        ctrl._on_events([("quest_click",)])
        assert fake.said[n + 1] == "우리 꽤 친해진 것 같지? 헤헤" and fake.more[n + 1] is False
        assert fake.marks[-1] is None and not fake.brain.quest_click   # 50 퀘스트 없는 캐릭터 — 표시 없음
    finally:
        ctrl.window = None
        ctrl.shutdown()


# ---- 대사 목소리 재생(사용자 11-24 — docs/character-pet-spec.md '대사 목소리 재생') ----------------------------
class _FakeVoice:
    def __init__(self):
        self.played, self.stops = [], 0
        self.on_duration = None

    def play(self, path):
        self.played.append(path)
        return True

    def stop(self):
        self.stops += 1


@pytest.fixture
def voiced(app, cfg, tmp_path, monkeypatch):
    """임시 sounds 폴더(다래 팩에 대사/구간_25.mp3·대사/클릭.mp3만) + 가짜 펫 창·재생기."""
    from mabinogi_addon.ui import character_controller as cc
    from mabinogi_addon.ui import notifier

    sounds = tmp_path / "sounds"
    (sounds / "조용한 여성" / "대사").mkdir(parents=True)
    for name in ("구간_25.mp3", "클릭.mp3"):
        (sounds / "조용한 여성" / "대사" / name).write_bytes(b"x")
    (sounds / "대사").mkdir()
    (sounds / "대사" / "켜기_1.mp3").write_bytes(b"x")  # 팩 밖(기본 녹음) — 쓰지 않음
    monkeypatch.setattr(notifier, "SOUND_DIR", sounds)
    config.save_voice_pack("조용한 여성")
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    ctrl.voice = _FakeVoice()
    ctrl.window = _FakeWindow()
    yield ctrl, sounds
    ctrl.window = None
    ctrl.shutdown()


def test_voice_plays_only_existing_file_in_chosen_pack(voiced):
    ctrl, sounds = voiced
    ctrl._say(ln.Line("응…? 불렀어…?", voice="대사/클릭.mp3"))
    ctrl._say(ln.Line("왔어…? 기다렸어… 조금.", voice="대사/켜기_1.mp3"))  # 팩에 없음 → 기본 폴더로 안 감
    ctrl._say(ln.Line("…졸려."))  # 목소리 없는 줄
    assert ctrl.voice.played == [sounds / "조용한 여성" / "대사" / "클릭.mp3"]
    assert ctrl.window.said == ["응…? 불렀어…?", "왔어…? 기다렸어… 조금.", "…졸려."]  # 말풍선은 언제나
    assert ctrl.voice.stops >= 3  # 새 말풍선마다 앞 소리 멈춤


def test_voice_switch_off_and_pause_keep_bubbles_silent(voiced):
    ctrl, _ = voiced
    config.save_character(voiceLines=False)
    ctrl._say(ln.Line("응…? 불렀어…?", voice="대사/클릭.mp3"))
    config.save_character(voiceLines=True)
    ctrl.set_paused(True)
    ctrl._say(ln.Line("응…? 불렀어…?", voice="대사/클릭.mp3"))
    assert ctrl.voice.played == [] and len(ctrl.window.said) == 2
    ctrl.set_paused(False)
    ctrl._say(ln.Line("응…? 불렀어…?", voice="대사/클릭.mp3"))
    assert len(ctrl.voice.played) == 1


def test_alert_sound_stops_dialogue_voice(voiced):
    from mabinogi_addon.ui import notifier

    ctrl, sounds = voiced
    before = ctrl.voice.stops
    notifier._announce("vivace", sounds / "조용한 여성" / "비바체 연장.mp3")
    assert ctrl.voice.stops == before + 1


def test_stage_up_line_plays_its_voice(voiced):
    ctrl, sounds = voiced
    ctrl.affinity.set_value(25)
    ctrl._check_stage()
    assert ctrl.window.said == ["…너, 생각보다 괜찮은 사람이네."]
    assert ctrl.voice.played == [sounds / "조용한 여성" / "대사" / "구간_25.mp3"]


def test_stage_reaches_brain_for_stage_idles(voiced):
    """구간이 오르면 brain.stage도 — 구간 뒤 대기 동작(베르타 R20~R23, Profile.stage_idle)을 다음에 고를 때부터."""
    ctrl, _sounds = voiced
    ctrl.affinity.set_value(25)
    ctrl._check_stage()
    assert ctrl.window.brain.stage == ctrl.affinity.stage == 25


def test_voice_player_skips_while_alert_plays_or_volume_zero(app, monkeypatch, tmp_path):
    from mabinogi_addon.ui import notifier, voice_lines

    path = tmp_path / "a.mp3"
    path.write_bytes(b"x")
    player = voice_lines.VoiceLinePlayer()
    monkeypatch.setattr(notifier, "alert_playing", lambda: True)
    assert player.play(path) is False  # 알림 우선
    monkeypatch.setattr(notifier, "alert_playing", lambda: False)
    monkeypatch.setattr(notifier, "master_volume", lambda: 0)
    assert player.play(path) is False  # 알림 음량 0%
    assert voice_lines.voice_file("조용한 여성", "../부드러운 여성/인사.mp3") is None  # 팩 밖으로 못 나감


def test_talking_picture_lasts_as_long_as_the_voice(app):
    from mabinogi_addon.ui.pet_window import PetWindow

    clock = [10.0]
    b = _brain()
    w = PetWindow(b, _sheet_frames(), roster.DARE.color, clock=lambda: clock[0])
    try:
        w.say(ln.Line("응… 안녕."))  # 6글자 → 글자 기준 약 0.4초
        w.hold_talk(2.5)  # 가짜 소리 길이 2.5초
        clock[0] += 1.5
        w.step()
        assert b.state == "talk"  # 글자는 끝났지만 소리 동안 입 움직임 유지
        clock[0] += 1.2
        w.step()
        assert b.state == "talk_end"
        w.say(ln.Line("오늘도… 같이 있자."))
        w.hold_talk(0.1)  # 소리가 짧으면 글자 기준 그대로
        assert b._talk_until >= clock[0] + 0.6
    finally:
        w.close()


def test_character_tab_has_voice_lines_switch_default_on(app, cfg):
    from mabinogi_addon.ui import character_tab as ct

    tab = ct.CharacterTab()
    assert tab.voice_switch.text() == "대사 목소리" and tab.voice_switch.isChecked()
    tab.voice_switch.setChecked(False)
    assert config.load_voice_lines() is False


# ---- 이안(차분한 남성, 사용자 11-24 알파 포함 — docs/characters/이안.md) ----------------------------------------
IAN_APP = ASSETS / "이안"
# 이안 기본 옷은 영상판(11-29, test_ian_video) — 아래 예전 시트 테스트는 착장(IAN_SHEET)과 앱 밖 보관 시트 그림으로
IAN_DIR = Path(__file__).resolve().parents[1] / "docs/characters/assets/이안/시트_앱크기"


def _ian(**kw):
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(9), profile=br.IAN_SHEET, **kw)
    b.pos = (300.0, 700.0)
    return b


def test_ian_roster_card_frames_and_heights():
    import cv2
    from mabinogi_addon.image_io import imread

    ian = roster.by_pack("차분한 남성")   # 사용자 녹음 팩(11-30 이름 '차분한 남성', 저장 키와 같음)
    assert (ian.name, ian.known, ian.has_pet, ian.color) == ("이안", True, True, "#3B5B9A")
    assert (ASSETS / ian.card).is_file() and [c.name for c in roster.ROSTER][3] == "이안"
    names = {n for frames, _t, _l in br.IAN_SHEET.anims.values() for n in frames}
    assert not [n for n in names if not (IAN_DIR / f"{n}.png").exists()]
    h = lambda n: imread(IAN_DIR / f"{n}.png", cv2.IMREAD_UNCHANGED).shape  # noqa: E731
    for name in ("stand_0", "stand_1", "crouch_0"):  # 나머지 서 있는 계열은 머리 폭 기준(아래 ±5% 테스트)
        assert abs(h(name)[0] - 285) <= 3, name
    assert abs(h("rise_0")[1] - h("crouch_2")[1]) <= 3  # 일어나기 첫 장 = 쪼그림 폭
    assert abs(_head(IAN_DIR / "rise_2.png") / _head(IAN_DIR / "stand_1.png") - 1) <= 0.05  # 끝 = 서 있는 머리 폭
    # 앉아 기다리기: 머리 폭 구간에 머리카락·어깨가 섞여 머리 폭으론 얼굴이 8% 커졌음(사용자 11-25) → 얼굴 템플릿으로 맞춤
    # (test_ian_sit_face_matches_crouch_and_rise). 머리 폭은 그만큼 작게 나옴(0.94)
    assert 0.90 <= _head(IAN_DIR / "sit_0.png") / _head(IAN_DIR / "stand_1.png") <= 1.0
    for n in ("talk_end1_0", "talk_end2_0"):  # v2 말 끝 두 장
        assert n in br.IAN_SHEET.anims["talk_end"][0]


def test_ian_lines_have_alerts_stage_lines_and_watch_click():
    data = ln.read(IAN_APP / "lines.json")
    assert data.character == "이안" and "click_sleep" not in data.lines
    assert set(ln.SITUATIONS) - {"click_sleep"} <= set(data.lines) and "idle_extra_click" in data.lines
    from mabinogi_addon.ui.notifier import alert_files
    sounds = alert_files(paths.resource_dir() / "sounds" / "차분한 남성") - {"파티 알림.mp3"}
    assert len(data.alerts) == 14 and sounds <= set(data.alerts)   # 11 + 투아림 2차 말풍선(11-24, 녹음은 나중)   # + 이안 인사·인사2 말풍선(11-27)
    staged = [line for key, items in data.lines.items() for line in items if line.stage > 0
              and key not in QUEST_SITUATIONS and key != ln.EVENT_SITUATION]   # 퀘스트 대사(8절)·♥125 이벤트는 따로
    assert len(staged) == 36 and [line.stage for line in data.lines["stage_up"]] == [25, 50, 75, 100, 125, 150]   # ♥100·125 12줄(12-14)
    voices = {line.voice: (key, line.text) for key, items in data.lines.items() for line in items if line.voice}
    names = ["켜기_1", "켜기_2", "오랜만", "밤", "게임시작", "게임끝", "휴식", "쓰다듬기끝", "클릭", "시계",
             "구간_25", "구간_50", "구간_75", "구간_100"]
    assert set(voices) == {f"대사/{n}.mp3" for n in names}  # 녹음목록.md '이안' 표 14줄(사용자 11-24 오디오 추가)
    assert voices["대사/시계.mp3"] == ("idle_extra_click", "시각 확인 중이었습니다.")
    assert voices["대사/켜기_1.mp3"] == ("hello", "오셨습니까. 오늘 일정 시작하죠.")
    assert voices["대사/구간_100.mp3"] == ("stage_up", "이 시계, 이제 당신 시간에 맞추겠습니다.")


def test_ian_never_dozes_or_gets_up_and_lands_straight_to_standing():
    b = _ian()
    b.press(0, 300, 600)
    b.move(0.1, 300, 300)
    assert b.state == "drag"
    assert b.release(0.2) == [] and b.state == "fall"
    t, events = _run(b, 0.2, 0.8, False)
    assert b.state == "land" and ("say", "dropped") in events
    seen = set()
    while t < 3:
        t += 0.05
        b.tick(t, False)
        seen.add(b.state)
    assert "getup" not in seen and b.state in ("stand", "walk", "watch")  # 착지 → 바로 서기
    b2 = _ian(corner=(900.0, 700.0))
    t, _ = _run(b2, 0, 6, True)
    for _ in range(400):
        t += 0.05
        b2.tick(t, True)
        assert b2.state not in ("sit_doze", "wake", "getup") and not b2.zzz()
    assert b2.state in br.IAN_SHEET.sitting


def test_ian_alternates_watch_and_click_while_watching():
    b = _ian()
    b._next_walk = 1e9
    t, _ = _run(b, 0, 16, False)
    assert b.state == "watch" or b._extra_until > 0
    b._go("watch", t)
    b._extra_until = t + 5
    b.press(t, 300, 600)
    assert b.release(t) == [("click",), ("say", "idle_extra_click")]  # 시계 보는 중 클릭


def test_ian_standing_click_talks_right_away():
    """이안 서서 클릭(사용자 11-24): 쓰다듬기 첫 장(머리 크기 달라 튐) 없이 바로 말하기 — 사이 → 입."""
    b = _ian()
    b.press(1, 300, 600)
    assert b.release(1)[-1] == ("say", "click_stand") and b.state == "stand"
    assert b.talk(1, 10, "normal") is True and b.frame(1.05) == "talk_mid_0" and b.frame(1.25) == "talk_m1_0"
    assert "pet_0" not in {b.frame(1 + i * 0.05) for i in range(20)}
    d = _brain()  # 다래는 그대로(놀람 뒤 서 있기)
    d.press(1, 300, 600)
    d.release(1)
    assert d.state == "surprise" and d.talk(1, 10) is False


def test_ian_alert_points_at_watch():
    b = _ian()
    b.notify(1)
    assert b.state == "alert" and b.frame(1) == "talk_alert_0"
    _run(b, 1, 2.0, False)
    assert b.state in ("stand", "walk", "watch")


def test_walk_values_come_from_character_data_and_corner_rush_speeds_up_steps():
    """걷기 미끄러짐(사용자 11-24): 캐릭터별 프레임 시간·속도, 이안 v2 0.18초·62px/초(보폭 67px), 다래 새 걷기(11-25) 100px/초(디딘 발 장마다 약 21px 그리기 크기)."""
    assert br.IAN_SHEET.walk_speed == 66.0 and br.IAN_SHEET.anims["walk"][1] == (0.15,) * 8   # v3 8장(11-25)
    for profile in (br.DARE, br.DARE_SHEET, br.ARIA, br.ARIA_SHEET, br.IAN, br.IAN_SHEET, br.LENA, br.LENA_SHEET, br.STARLINE):
        cycle = sum(profile.anims["walk"][1])
        low = 40 if profile in (br.DARE, br.LENA, br.ARIA) else 60   # 영상판 다래·레나(11-28) — 디딘 발 잼(44·54px/초)
        assert low <= profile.walk_speed <= 100 and 60 <= profile.walk_speed * cycle <= 130  # 한 바퀴 거리 ≈ 보폭(Starline 영상 걷기 129)
    b = _ian()
    b._walk_to((800.0, 700.0), 0)
    _run(b, 0, 1.0, False)
    assert abs(b.pos[0] - 366.0) < 6  # 66px/초(첫 틱은 시간 0)
    b2 = _ian(corner=(900.0, 700.0))
    _run(b2, 0, 2.0, True)
    assert b2.state == "walk" and b2._walk_rate > 1.5  # 구석으로 서두를 땐 걸음 그림도 빨리


def test_ian_fall_and_land_keep_head_size():
    """이안 떨어지기·착지(사용자 11-24 '낙하가 어색'): 떨어지기 머리 폭 = 서 있기 머리 폭, 착지는 첫 장 머리 폭 → 끝 서 있는 키."""
    import cv2
    import numpy as np
    from mabinogi_addon.image_io import imread

    def head_width(name):
        a = imread(IAN_DIR / f"{name}.png", cv2.IMREAD_UNCHANGED)[..., 3] > 100
        cols = np.where(a[: int(a.shape[0] * 0.4)].any(0))[0]
        return cols.max() - cols.min()

    stand = head_width("stand_1")
    for name in ("fall_0", "fall_1", "land_0"):
        assert abs(head_width(name) - stand) / stand <= 0.03, name
    assert abs(head_width("land_2") - stand) / stand <= 0.05  # 끝 = 서 있는 머리 폭


def test_ian_falls_with_one_frame():
    """이안 떨어지기(사용자 11-24): 두 장을 번갈면 두근거려 보여 fall_0 한 장만."""
    assert br.IAN_SHEET.anims["fall"][0] == ("fall_0",)


def test_frame_anchor_loader_is_harmless_without_or_with_bad_file(app, tmp_path):
    """기준점 불러오기는 범용으로 남김(이안 떨어지기 한 장 결정 뒤 파일 없음) — 없거나 잘못되면 발 밑 그대로."""
    from mabinogi_addon.ui import pet_window

    assert pet_window._anchors(tmp_path) == {}
    (tmp_path / "anchors.json").write_text('{"a": [1, 2], "b": [1], "c": ["x", 1], "d": [9999, 0], "e": [true, 0]}', encoding="utf-8")
    assert pet_window._anchors(tmp_path) == {"a": (1.0, 2.0)}
    (tmp_path / "anchors.json").write_text("not json", encoding="utf-8")
    assert pet_window._anchors(tmp_path) == {}
    assert (ASSETS / "이안" / "anchors.json").exists()   # 이안 영상판(11-29)
    assert (ASSETS / "아리아" / "anchors.json").exists()   # 아리아 영상판(11-29)
    assert (ASSETS / "레나" / "anchors.json").exists()   # 레나 영상판(11-28)
    assert (ASSETS / "다래" / "anchors.json").exists()   # 다래 영상판(11-28)도 동작 상자마다 발 자리 맞춤 — test_dare_video
    assert (ASSETS / "Starline" / "anchors.json").exists()   # 영상판(11-27) 동작 틀마다 발 자리 맞춤 — test_starline_video
    sheet = Path(__file__).resolve().parents[1] / "docs/characters/assets/이안/시트_앱크기"   # 기준점 없는 예전 시트 그림(앱 밖 보관)
    frames = {p.stem: pet_window.QImage(str(p)) for p in sheet.glob("*.png")}
    w = pet_window.PetWindow(_ian(), frames, "#3B5B9A")
    try:
        assert all(w._frame_rect(image).bottom() == w.height() - 6 for image in frames.values())
    finally:
        w.close()


@pytest.mark.parametrize("folder,prefix", [("다래", "talk_"), ("아리아", "talk_a_"), ("아리아", "talk_b_"), ("이안", "talk_"),
                                           ("레나", "talk_"), ("Starline", "talk_")])
def test_mouth_only_frames_differ_only_around_the_mouth(folder, prefix):
    """입만 바꾸기(빌드 합성, 사용자 11-24): talk_base·m1·m2는 입 둘레 작은 곳 밖에서 알파·색이 똑같다."""
    import cv2
    import numpy as np
    from mabinogi_addon.image_io import imread

    base = _img_of(ASSETS / folder / f"{prefix}base_0.png")
    for key in ("m1", "m2"):
        other = _img_of(ASSETS / folder / f"{prefix}{key}_0.png")
        assert other.shape == base.shape
        diff = np.abs(other.astype(int) - base.astype(int)).max(-1) > 0
        diff &= (base[..., 3] > 0) | (other[..., 3] > 0)   # 완전히 투명한 픽셀의 색값은 안 봄(무손실 WebP가 바꿈 — Starline)
        ys, xs = np.where(diff)
        assert diff.any()  # 입은 달라야 함
        h, w = base.shape[:2]
        assert xs.max() - xs.min() < w * 0.25 and ys.max() - ys.min() < h * 0.13  # 입 둘레 밖은 0 차이
        assert h * 0.3 < ys.mean() < h * 0.65  # 얼굴(입) 높이


@pytest.mark.parametrize("profile", [br.DARE, br.DARE_SHEET, br.ARIA, br.ARIA_SHEET, br.IAN, br.IAN_SHEET, br.LENA, br.LENA_SHEET, br.STARLINE])
def test_corner_without_saved_spot_is_nearest_screen_edge(profile):
    """사용자 11-24: 끌어서 정한 구석이 없으면 가까운 화면 끝(왼쪽일 수도) — 앉은 동안 유지, 다시 게임이 오면 다시 정함."""
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(2), profile=profile)
    b.pos = (300.0, 700.0)
    b._next_walk = 1e9
    t, _ = _run(b, 0, 1.3, True)
    assert b.state == "walk" and b.facing_left  # 왼쪽 끝으로 걸어감(걷기 그림 뒤집기)
    t, _ = _run(b, t, 6, True)
    assert b.pos == (150.0, 700.0) and b.state in profile.sitting  # 왼쪽 끝(창 폭 절반 안쪽)에 앉음
    b.pos = (900.0, 700.0)  # 앉은 동안 다시 계산하지 않음(좌우로 안 튐)
    assert b.home() == (150.0, 700.0)
    b.pos = (150.0, 700.0)
    t, _ = _run(b, t, 3, False)  # 게임이 뒤로
    b.pos = (800.0, 700.0)
    b._go("stand", t)
    t, _ = _run(b, t, 6, True)  # 다시 앞 — 지금 자리(오른쪽) 기준
    assert b.pos == (850.0, 700.0) and b.state in profile.sitting


def test_saved_corner_still_wins_over_nearest_edge():
    b = _brain(corner=(400.0, 500.0))
    b.pos = (100.0, 700.0)
    t, _ = _run(b, 0, 6, True)
    assert b.pos == (400.0, 700.0)   # 저장 구석 x가 가까운 화면 끝보다 우선 — 높이는 바닥(사용자 11-30 공중에 앉지 않음)


def _head(path):
    import cv2
    import numpy as np
    from mabinogi_addon.image_io import imread

    a = imread(path, cv2.IMREAD_UNCHANGED)[..., 3] > 40
    cols = np.where(a[: int(a.shape[0] * 0.3)].any(0))[0]
    return cols.max() - cols.min() + 1


# 서 있는 계열(머리가 보이는 선 자세) — 사용자 11-24 '동작마다 머리 크기가 달라짐'
STANDING_FRAMES = {
    "아리아": ("stand", "walk", "surprise", "pet", "hair", "drag", "talk_a_", "talk_b_", "talk_happy", "talk_laugh",
             "getup_2", "rise_2", "land_0"),
    "이안": ("stand", "walk", "watch", "pet", "drag", "talk_", "fall_0", "land_2", "rise_2"),
    "레나": ("stand", "walk", "pet", "drag", "talk_", "rise_2", "land_3"),  # 쓰다듬기 시트도 머리 폭으로(사용자 11-24)
}
HEAD_EXEMPT = {
    "pet_0",    # 아리아: 머리 옆 '!' 표시가 위 30% 폭에 들어감(머리는 같은 배율)
    "drag_3",   # 이안: 몸이 기울어진 자세
}


@pytest.mark.parametrize("folder", [])   # 다섯 캐릭터 모두 영상판(11-27~29) — 예전 시트 머리 폭 잣대는 이제 대상 없음
def test_standing_frames_keep_head_size_within_5_percent(folder):
    """서 있는 계열 머리 폭(위 30% 폭)이 stand의 ±5% — 다래는 헤일로·뿔 때문에 이 잣대가 머리가 아니라 제외."""
    d = ASSETS / folder
    ref = _head(d / ("stand_1.png" if folder == "이안" else "stand_0.png"))
    bad = {}
    for path in d.glob("*.png"):
        name = path.stem
        if name == "card" or name in HEAD_EXEMPT or not name.startswith(STANDING_FRAMES[folder]):
            continue
        ratio = _head(path) / ref
        if not 0.95 <= ratio <= 1.05:
            bad[name] = round(ratio, 3)
    assert not bad


# ---- 레나(화난 여성, 기획 11-24 '레나는 마무리해서 넘겨줘' — docs/characters/레나.md) ------------------------------
LENA_DIR = ASSETS / "레나"
# 레나 기본 옷은 영상판(0.60.0, test_lena_video) — 아래 예전 시트 동작 테스트는 착장(LENA_SHEET)과 앱 밖 보관 시트 그림으로
LENA_SHEET_DIR = Path(__file__).resolve().parents[1] / "docs/characters/assets/레나/시트_앱크기"


def _lena(**kw):
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(5), profile=br.LENA_SHEET, **kw)
    b.pos = (300.0, 700.0)
    return b


def _img(name):
    import cv2
    from mabinogi_addon.image_io import imread
    return imread(LENA_SHEET_DIR / f"{name}.png", cv2.IMREAD_UNCHANGED)


def test_lena_roster_card_and_every_frame():
    lena = roster.by_pack("화난 여성")
    assert (lena.name, lena.known, lena.has_pet, lena.color) == ("레나", True, True, "#5B6BC9")
    from mabinogi_addon.image_io import imread
    card = imread(LENA_DIR / "card.png", -1)   # 카드는 앱 폴더 그대로
    assert abs(card.shape[1] / card.shape[0] - 1199 / 1312) < 0.02  # 가로형 상반신을 다른 카드와 같은 세로 비율로
    names = {n for frames, _t, _l in br.LENA_SHEET.anims.values() for n in frames}
    assert not [n for n in names if not (LENA_SHEET_DIR / f"{n}.png").exists()]
    assert _img("stand_0").shape[0] == 285 and _img("rise_2").shape[0] == 285 and _img("crouch_0").shape[0] == 285
    assert abs(_img("sit_0").shape[0] - _img("crouch_2").shape[0]) <= 3  # 앉아 있기 = 웅크리기 끝 높이
    from mabinogi_addon.ui import character_lines_feed
    assert character_lines_feed.REMOTE_NAMES["레나"] == "lena-lines.json"


def test_lena_falls_with_one_frame_and_lands_through_four_to_standing():
    assert br.LENA_SHEET.anims["fall"][0] == ("fall_0",)
    assert br.LENA_SHEET.anims["land"][:2] == (("land_0", "land_1", "land_2", "land_3"), (0.6, 0.35, 0.5, 0.8))
    b = _lena()
    b.press(0, 300, 600)
    b.move(0.1, 300, 300)
    b.release(0.2)
    assert b.state == "fall" and b.frame(0.3) == "fall_0"
    t, events = _run(b, 0.2, 0.8, False)
    assert b.state == "land" and ("say", "dropped") in events
    seen = set()
    while t < 4:
        t += 0.05
        b.tick(t, False)
        seen.add(b.state)
    assert "getup" not in seen and b.state in ("stand", "walk")


def test_lena_standing_click_talks_right_away_and_ends_with_two_end_frames():
    b = _lena()
    b.press(1, 300, 600)
    assert b.release(1)[-1] == ("say", "click_stand") and b.state == "stand"
    assert b.talk(1, 6, "normal") is True and b.frame(1.05) == "talk_mid_0" and b.frame(1.25) == "talk_m1_0"
    assert "pet_0" not in {b.frame(1 + i * 0.05) for i in range(20)}
    t, _ = _run(b, 1, 0.85, False)
    assert b.state == "talk_end"
    t0 = b._t0
    assert [b.frame(t0 + x) for x in (0.1, 0.4, 0.6)] == ["talk_base_0", "talk_end1_0", "talk_end2_0"]
    _run(b, t, t0 + 0.75, False)
    assert b.state in ("stand", "walk")
    e = _lena()
    assert e.talk(1, 20, "explain") and e.frame(1.25) == "talk_emph_0"  # 설명 = 손가락 먼저
    for mood in ("think", "happy"):  # 생각·기쁨 그림 없음 → 보통
        m = _lena()
        assert m.talk(1, 6, mood) and m.state == "talk"


def test_lena_sits_without_dozing_click_keeps_sit_picture():
    b = _lena(corner=(900.0, 700.0))
    t, _ = _run(b, 0, 6, True)
    seen = set()
    for _ in range(600):
        t += 0.05
        b.tick(t, True)
        seen.add(b.frame(t))
        assert not b.zzz() and b.state not in ("sit_doze", "wake")
    assert {"sit_0", "sit_1", "sit_3"} <= seen and "sit_2" not in seen   # 눈 흘김 sit_2는 뺌(11-25)
    frames, times, _loop = br.LENA_SHEET.anims["sit_loop"]
    zero = sum(d for f, d in zip(frames, times) if f == "sit_0")
    assert zero / sum(times) > 0.7  # 0번이 길게, 나머지는 가끔
    b.press(t, 900, 600)
    assert b.release(t)[-1] == ("say", "click_sit") and b.frame(t) == "sit_0"


def test_lena_pet_sequence_and_one_pixel_shake():
    assert br.LENA_SHEET.anims["pet_in"][:2] == (("pet_0", "pet_1"), (0.4, 0.4))
    assert br.LENA_SHEET.anims["pet_out"][:2] == (("pet_5",), (1.6,))
    b = _lena()
    b._go("pet_loop", 0)
    b._last_rub = 0
    shakes = {b.shake(i * 0.13 + 0.01) for i in range(4)}
    assert shakes == {-1, 0, 1}
    b._go("stand", 1)
    assert b.shake(1.2) == 0 and _ian().shake(0.2) == 0


def test_lena_partial_composites_keep_body_identical():
    """부분 합성(빌드): 쓰다듬기 3·4번은 2번과 얼굴 둘레 밖이 같고, 앉아 있기 1·2·3번은 0번과 바뀐 덩어리 밖이 같다."""
    import numpy as np

    for base, others, limit in (("pet_2", ("pet_3", "pet_4"), 0.5), ("sit_0", ("sit_1", "sit_2", "sit_3"), 0.5)):
        a = _img(base)
        for name in others:
            o = _img(name)
            assert o.shape == a.shape
            diff = np.abs(o.astype(int) - a.astype(int)).max(-1) > 0
            assert diff.any() and diff.mean() < 0.15, name
            ys, xs = np.where(diff)
            assert xs.max() - xs.min() < a.shape[1] * limit + 40 and ys.max() - ys.min() < a.shape[0] * limit, name


def test_lena_alert_lines_pick_one_of_two_and_old_string_format_still_reads():
    data = ln.read(LENA_DIR / "lines.json")
    from mabinogi_addon.ui.notifier import alert_files
    sounds = alert_files(paths.resource_dir() / "sounds" / "화난 여성") - {"파티 알림.mp3"}
    assert len(data.alerts) == 13 and sounds <= set(data.alerts)  # 11 + 투아림 2차(한 줄, 11-24)   # + 레나 인사2 말풍선(11-27)
    assert all(len(v) == 2 for k, v in data.alerts.items() if k not in ("투아림 부스트 발동 직전2.mp3", "인사2.mp3"))   # 인사는 녹음 한 줄
    picker = ln.Picker(data, random.Random(3))
    seen = {picker.alert("비바체 연장.mp3").text for _ in range(40)}
    assert seen == {"비바체, 설마 잊은 거 아니지?", "비바체 또 잊었지? 이런 것도 못 해?"}
    assert picker.alert("투아림 부스트 발동 직전2.mp3").text == "투아림 터진다고! 준비 안 했으면 혼나!"
    old = ln.parse(json.dumps({"schemaVersion": 2, "character": "x", "lines": {"idle": ["a"]},
                               "alerts": {"a.mp3": "알림", "b.mp3": ["하나", "y" * 40, 3], "c.mp3": []}}).encode())
    assert old.alerts == {"a.mp3": ("알림",), "b.mp3": ("하나",)}
    assert ln.Picker(old).alert("a.mp3") == ln.Line("알림")


def test_lena_lines_situations_stage_lines_and_voices():
    data = ln.read(LENA_DIR / "lines.json")
    assert data.character == "레나" and "click_sleep" not in data.lines
    assert set(ln.SITUATIONS) - {"click_sleep"} <= set(data.lines)
    staged = [line for key, items in data.lines.items() for line in items if line.stage > 0
              and key not in QUEST_SITUATIONS and key != ln.EVENT_SITUATION]   # 퀘스트 대사(8절)·♥125 이벤트는 따로
    assert len(staged) == 36 and [line.stage for line in data.lines["stage_up"]] == [25, 50, 75, 100, 125, 150]   # ♥100·125 12줄(12-14)
    voices = {line.voice: (key, line.text) for key, items in data.lines.items() for line in items if line.voice}
    names = ["켜기_1", "켜기_2", "오랜만", "밤", "게임시작", "게임끝", "휴식", "쓰다듬기끝", "클릭", "착지",
             "구간_25", "구간_50", "구간_75", "구간_100"]
    assert set(voices) == {f"대사/{n}.mp3" for n in names}  # 녹음목록.md '레나' 표(인사·투아림2 뺀 14줄)
    assert voices["대사/착지.mp3"] == ("dropped", "…방금 거, 못 본 걸로 해.")
    assert voices["대사/구간_100.mp3"] == ("stage_up", "…이 초커, 너 가져. 잃어버리면 화낼 거야.")


@pytest.mark.parametrize("folder", [])   # Starline(11-27)·다래·레나(11-28)·아리아(11-29)는 영상판 — 기획이 색까지 끝낸 그림
def test_sheet_colors_match_standing_hair_and_skin(folder):
    """시트 색 맞추기(사용자 11-24 '동작마다 머리색·피부 톤이 다름'): 모든 그림의 머리·피부가 서 있기 대비 ΔE<3."""
    import cv2
    from scripts.color_parts import PARTS, STAND
    from scripts.sheet_colors import report

    d = ASSETS / folder
    frames = {p.stem: _img_of(p) for p in d.glob("*.png") if p.stem != "card"}
    rows = report(frames, frames[STAND[folder]], PARTS[folder])
    bad = {name: row for name, row in rows.items() if any(v is not None and v >= 3 for v in row)}
    assert not bad
    assert sum(row[0] is not None for row in rows.values()) >= len(rows) * 0.9  # 머리는 거의 모든 그림에서 잼
    del cv2


@pytest.mark.parametrize("folder,sheet_path", [
    ("아리아", "아리아/SD/파스텔 치비 소녀 걷기 스프라이트.png"),
    ("아리아", "아리아/SD/투명 배경 치비 캐릭터 4컷 스프라이트.png"),
    ("레나", "레나/SD/레나_쓰다듬기.png"),
    ("다래", "다래/SD/부끄러운 치비 천사 악마 스티커 세트.png"),
    # Starline은 영상판(11-27) — 옛 시트 색 맞추기 안 씀
])
def test_sheet_colors_touch_only_hair_and_skin(folder, sheet_path):
    """바뀌는 픽셀은 머리·피부 마스크(+흐림 둘레 5px) 안뿐 — 옷(검정·크림 드레스·리본·장화)·눈은 그대로."""
    import cv2
    import numpy as np
    from scripts.build_aria_frames import clean
    from scripts.build_dare_frames import ROOT, imread, split
    from scripts.color_parts import PARTS, STAND
    from scripts.sheet_colors import apply, colors, diffs, masks

    parts = PARTS[folder]
    targets = colors(_img_of(ASSETS / folder / f"{STAND[folder]}.png"), parts)
    for raw in split(clean(imread(ROOT / "docs/characters/assets" / sheet_path, cv2.IMREAD_UNCHANGED)))[:3]:
        fixed = apply(raw, parts, diffs(raw, parts, targets))
        changed = (fixed != raw).any(-1)
        union = np.zeros(raw.shape[:2], np.uint8)
        for m in masks(raw, parts):
            union |= m.astype(np.uint8)
        near = cv2.dilate(union, np.ones((11, 11), np.uint8)) > 0  # 흐림(σ1.2)이 닿는 둘레
        assert not (changed & ~near).any()
        hsv = cv2.cvtColor(np.ascontiguousarray(raw[..., :3]), cv2.COLOR_BGR2HSV)
        dark = (hsv[..., 2] < 60) & (raw[..., 3] > 0)   # 검은 옷·눈동자·외곽선
        assert not (changed & dark).any()


def _img_of(path):
    import cv2
    from mabinogi_addon.image_io import imread
    path = Path(path)
    if not path.is_file() and path.suffix == ".png" and path.with_suffix(".webp").is_file():
        path = path.with_suffix(".webp")   # Starline 영상판(11-27)은 WebP
    return imread(path, cv2.IMREAD_UNCHANGED)


# ---- Starline(장난스러운 남성, 기획 11-24 '음성팩 들어갈 자리만 만들고 같이 알파로' — docs/characters/Starline.md) ----
SL_DIR = ASSETS / "Starline"


def _starline(profile=br.STARLINE, **kw):
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(4), profile=profile, **kw)
    b.pos = (300.0, 700.0)
    return b


def test_starline_roster_english_name_gold_outline_and_frames():
    sl = roster.ROSTER[0]   # 카드 맨 앞(11-24)
    assert (sl.key, sl.name, sl.pack, sl.color, sl.outline) == ("장난스러운 남성", "Starline", "장난스러운 남성", "#3A0729", "#D8AA5E")
    assert len(roster.ROSTER) == 9 and all(c.outline == "#FFFFFF" for c in roster.ROSTER[1:] if c not in (roster.BERTA, roster.BJORN, roster.MONA))   # 베르타도 금 외곽선(12-05)
    assert sl.name.isascii() and roster.folder(sl) == "Starline"
    card = _img_of(SL_DIR / "card.png")
    assert abs(card.shape[1] / card.shape[0] - 224 / 260) < 0.005   # 손 전체 보이게(기획 11-25) — 카드 비율 그대로
    from mabinogi_addon.ui import character_tab as ct
    assert ct.CARD_FIT_HEIGHT == {"Starline"}
    names = {n for frames, _t, _l in br.STARLINE.anims.values() for n in frames}
    from mabinogi_addon.ui.pet_window import frame_file
    assert not [n for n in names if frame_file(SL_DIR, n) is None]   # 영상판(11-27)은 WebP
    standh = json.loads((SL_DIR / "frames.json").read_text(encoding="utf-8"))["standH"]   # 원본 크기(11-27) 저장 키
    assert _img_of(SL_DIR / "stand_0.png").shape[0] == standh >= 440   # 화면배율 2.0 화면 키(약 440) 이상 — 앱은 줄이기만
    from mabinogi_addon.ui import character_lines_feed
    assert character_lines_feed.REMOTE_NAMES["Starline"] == "starline-lines.json"


def test_starline_flame_idle_click_talks_and_corner():
    b = _starline()
    b._next_walk = 1e9
    t, _ = _run(b, 0, 16, False)
    assert b.state == "flame" or b._extra_until > 0   # 가만히 서 있으면 가끔 손바닥 불꽃
    b._go("flame", t)
    b._extra_until = t + 5
    b.press(t, 300, 600)
    assert b.release(t) == [("click",), ("say", "idle_extra_click")]   # 불꽃 중 클릭
    s = _starline()
    s.press(1, 300, 600)
    assert s.release(1)[-1] == ("say", "click_stand") and s.state == "stand"
    assert s.talk(1, 20, "explain") and s.frame(1.25) == "talk_emph_0"
    c = _starline(corner=(900.0, 700.0))
    t, _ = _run(c, 0, 6, True)
    seen = set()
    for _ in range(100):
        t += 0.05
        c.tick(t, True)
        seen.add(c.frame(t))
        assert not c.zzz()
    assert {f"sit_{i}" for i in range(30)} <= seen   # 마법진 한 바퀴 반복(8b, 11-28)
    shown = c.frame(t)
    c.press(t, 900, 600)
    assert c.release(t)[-1] == ("say", "click_sit") and c.frame(t) == shown   # 그때 보이던 장 그대로(QA 11-27)


def test_starline_lines_alerts_and_stage_lines():
    data = ln.read(SL_DIR / "lines.json")
    assert data.character == "Starline" and "click_sleep" not in data.lines
    assert set(ln.SITUATIONS) - {"click_sleep"} <= set(data.lines) and "idle_extra_click" in data.lines
    assert len(data.alerts) == 14 and {"투아림 부스트 발동 직전2.mp3", "파티 알림.mp3"} <= set(data.alerts)   # + Starline 인사2 말풍선(11-27)
    staged = [line for key, items in data.lines.items() for line in items if line.stage > 0
              and key not in QUEST_SITUATIONS]   # 퀘스트 대사(8절)는 따로
    assert len(staged) == 37 and [line.stage for line in data.lines["stage_up"]] == [25, 50, 75, 100, 125, 150]   # ♥100·125 12줄 + 이벤트 1묶음(12-15)
    assert not [line for items in data.lines.values() for line in items if line.voice]   # 녹음 전 — 목소리 키 없음


def test_empty_voice_pack_hidden_from_settings_and_falls_back_to_default(monkeypatch, tmp_path):
    """목소리 팩 자리만(11-24 Starline 처음): 폴더는 있지만 녹음이 없으면 설정 목록에 안 보이고, 알림·카드 미리듣기는 기본 녹음."""
    from dataclasses import replace

    from mabinogi_addon import config
    from mabinogi_addon.ui import notifier

    tmp_path = tmp_path / "sounds"
    tmp_path.mkdir()
    (tmp_path / "빈 팩").mkdir()
    (tmp_path / "빈 팩" / ".gitkeep").write_bytes(b"")
    (tmp_path / "찬 팩").mkdir()
    (tmp_path / "찬 팩" / "비바체 연장.mp3").write_bytes(b"x")
    (tmp_path / "목록 밖 팩").mkdir()   # 캐릭터 목록에 없는 팩(노출 전 비요른 등)은 녹음이 있어도 안 보임(12-07)
    (tmp_path / "목록 밖 팩" / "비바체 연장.mp3").write_bytes(b"x")
    monkeypatch.setattr(roster, "ROSTER", (replace(roster.DARE, pack="빈 팩"), replace(roster.DARE, pack="찬 팩")))
    for name in ("비바체 연장.mp3", "투아림 부스트 발동 직전.mp3"):
        (tmp_path / name).write_bytes(b"x")
    monkeypatch.setattr(notifier, "SOUND_DIR", tmp_path)
    assert notifier.list_voice_packs() == ["찬 팩"]
    assert notifier.list_voice_packs(include_empty=True) == ["빈 팩", "찬 팩"]
    monkeypatch.setattr(config, "load_voice_pack", lambda *a, **k: "빈 팩")
    assert notifier.sound_path("비바체 연장.mp3") == tmp_path / "비바체 연장.mp3"
    assert notifier.greeting_path("빈 팩") == tmp_path / "투아림 부스트 발동 직전.mp3"


def test_starline_pack_has_recordings_and_shows_in_settings(monkeypatch):
    """Starline 녹음 12개(사용자 11-24 '목소리 추가했어 연결해줘'): 설정 목록에 보임, 투아림 2차는 이 팩 파일, 파티는 기본 녹음."""
    from mabinogi_addon import config
    from mabinogi_addon.ui import notifier

    folder = notifier.SOUND_DIR / "장난스러운 남성"
    files = notifier.alert_files(folder)
    assert len(files) == 12 and "파티 알림.mp3" not in files and "장난스러운 남성" in notifier.list_voice_packs()
    monkeypatch.setattr(config, "load_voice_pack", lambda *a, **k: "장난스러운 남성")
    assert notifier.sound_path("비바체 연장.mp3") == folder / "비바체 연장.mp3"
    assert notifier.second_sound_path("투아림 부스트 발동 직전.mp3") == folder / "투아림 부스트 발동 직전2.mp3"
    assert notifier.sound_path("파티 알림.mp3") == notifier.SOUND_DIR / "파티 알림.mp3"
    data = ln.read(SL_DIR / "lines.json")
    assert files <= set(data.alerts)   # 녹음마다 같은 문장 말풍선


def test_alert_bubble_outlasts_longest_recording():
    """알림은 말하기 그림이 아니라 알림 자세(짧게) + 말풍선 — 말풍선은 가장 짧은 글도 4.5초+글자 시간이라
    Starline 녹음(가장 긴 3.9초)보다 오래 남음(기획 11-24 '녹음이 3초 넘는 게 있어' 확인)."""
    from mabinogi_addon.ui import pet_window

    for folder in ("다래", "아리아", "이안", "레나", "Starline"):
        shortest = min(len(t) for texts in ln.read(ASSETS / folder / "lines.json").alerts.values() for t in texts)
        assert shortest * br.TYPE_SECONDS + pet_window.BUBBLE_SECONDS > 3.9 + 1.0


@pytest.mark.parametrize("folder,first", [("다래", None), ("아리아", None), ("이안", None), ("레나", None)])
def test_tuarim_second_alert_bubble_differs_from_first(folder, first):
    """투아림 추가 알림 말풍선(기획 11-24 '목소리 있는 애들 투아림 2차 대사 정리') — 1차와 다른 줄."""
    data = ln.read(ASSETS / folder / "lines.json")
    second = data.alerts["투아림 부스트 발동 직전2.mp3"]
    assert len(second) == 1 and second[0] not in data.alerts["투아림 부스트 발동 직전.mp3"]


def test_starline_bubble_has_gold_outline(app):
    from mabinogi_addon.ui import pet_window

    frames = pet_window.load_frames("Starline", br.STARLINE)
    w = pet_window.PetWindow(_starline(), frames, "#3A0729", outline="#D8AA5E")
    d = pet_window.PetWindow(_starline(), frames, "#B48CE6", outline="#FFFFFF")
    try:
        assert w.outline is not None and w.outline.name() == "#d8aa5e" and d.outline is None
    finally:
        w.close()
        d.close()


def test_starline_click_and_land_show_one_picture_at_a_time(app):
    """덮기 전환 없음 — 서서 클릭(서기 → 사이)·착지 → 서기 동안 layers()가 늘 한 장."""
    from mabinogi_addon.ui import pet_window

    clock = {"t": 1.0}
    b = _starline()
    w = pet_window.PetWindow(b, pet_window.load_frames("Starline", br.STARLINE), "#3A0729", clock=lambda: clock["t"],
                             outline="#D8AA5E")
    try:
        w.step()
        b.talk(clock["t"], 10)
        for _ in range(20):
            clock["t"] += 0.03
            w.step()
            assert len(w.layers(clock["t"])) == 1
        b._go("land", clock["t"])
        for _ in range(80):
            clock["t"] += 0.03
            w.step()
            assert len(w.layers(clock["t"])) == 1
    finally:
        w.close()


def test_known_cards_fill_down_to_card_bottom():
    """카드 224×280(기획 11-25): 그림은 양옆을 잘라 높이를 채움(가운데 기준 폭 = 높이×224/280) — 모든 카드·착장 카드가
    그만큼 넓어야 아래가 비지 않음(머리 위 20px만큼 아래가 잘림)."""
    from mabinogi_addon.character import outfits
    from mabinogi_addon.ui import character_tab as ct

    assert (ct.CARD_W, ct.CARD_H, ct.HEAD_ROOM) == (224, 280, 20)
    paths = [ASSETS / c.card for c in roster.ROSTER if c.known]
    paths += [ASSETS / outfits.asset(f, o.key, "card.png") for f, items in outfits.OUTFITS.items() for o in items[1:]]
    paths = [p for p in paths if p.exists() or "knit_muffler" not in str(p)]   # 카드 없는 옷은 건너뜀(지금은 모두 있음)
    for path in paths:
        art = _img_of(path)
        assert art.shape[1] >= art.shape[0] * ct.CARD_W / ct.CARD_H, path


@pytest.mark.parametrize("profile,folder,scale", [(br.DARE, "다래", br.DARE_SCALE), (br.ARIA, "아리아", br.ARIA_V_SCALE), (br.IAN, "이안", br.IAN_V_SCALE),
                                                  (br.LENA, "레나", br.LENA_V_SCALE), (br.STARLINE, "Starline", 1.15)])
def test_character_scale_applies_to_every_frame_and_fits_window(app, profile, folder, scale):
    """캐릭터별 그리기 배율(사용자 11-24 B안 — 얼굴 크기 맞춤: Starline ×1.15, 레나 ×0.95): 서 있기 그리기 키 = 190×배율,
    모든 프레임이 창 안(위·옆 잘림 없음), 잡기 판정(그림 영역)이 그림 크기를 따라감."""
    from mabinogi_addon.ui import pet_window

    assert profile.scale == scale
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(1), profile=profile)
    frames = pet_window.load_frames(folder, profile)
    w = pet_window.PetWindow(b, frames, "#888888")
    try:
        stand = profile.anims["stand"][0][0]
        rect = w._frame_rect(frames[stand])
        frame_h = getattr(frames, "frame_h", pet_window.FRAME_DIR_H)   # Starline 원본 크기(frames.json standH, 11-27)
        assert abs(rect.height() - br.FIGURE_H * scale * frames[stand].height() / frame_h) < 0.5
        for name, image in frames.items():
            r = w._frame_rect(image)
            assert r.top() >= 0 and r.left() >= 0 and r.right() <= pet_window.WIN_W, name
        w.step()
        w.grab()   # paintEvent가 그린 자리(_sprite)를 정함
        sprite = w._sprite
        assert abs(sprite.height() - w._rect(w._cur_name).height()) < 0.01   # 그린 자리 = 배율 적용 크기(동작 drawScale 포함)
        from PySide6.QtCore import QPointF
        inside = QPointF(sprite.center().x(), sprite.top() + sprite.height() * 0.6)
        above = QPointF(sprite.center().x(), sprite.top() - 4)
        assert w._on_figure(inside) and not w._on_figure(above)   # 판정이 그려진 크기를 따라감
    finally:
        w.close()


def test_affinity_grows_after_gauge_release_and_frozen_switch_still_works(monkeypatch):
    """11-26 게이지 배포로 GROWTH 켬. 끄면(스위치) 점수·퀘스트·줄어들기는 멈추고 짜증 반응은 그대로."""
    assert aff.GROWTH is True
    monkeypatch.setattr(aff, "GROWTH", False)
    a = aff.Affinity.load({"value": 30, "cleared": 1})
    before = a.to_dict()
    assert a.launched(0, DAY) == 0 and a.alerted(0, DAY) == 0 and a.decay(10) == 0 and a.leave(DAY) == 0
    for _ in range(31):
        assert a.corner_minute(DAY) == 0
    results = [a.petted(100.0 + i * 70, DAY) for i in range(4)]
    assert results[:3] == ["gain"] * 3 and results[3] == "annoyed"
    after = a.to_dict()
    for key in ("value", "cleared", "quest", "gained"):
        assert after.get(key) == before.get(key), key


def test_creator_affinity_edit_still_saves_in_beta(app, cfg):
    from mabinogi_addon.ui import character_tab as ct

    tab = ct.CharacterTab()
    tab.set_creator(True)
    i = [c.character.key for c in tab.cards].index("조용한 여성")
    tab.menu_pressed(tab.cards[i], "test")
    tab.test_panel.editor.buttons[2].click()
    assert config.load_affinity("조용한 여성")["value"] == 50 and tab.cards[i]._affinity == 50
    tab.set_creator(False)
    assert tab.cards[i].details_visible() and tab.cards[i].menu_button("test") is None   # 게이지는 모두에게, 시험은 제작자만
    assert not tab.test_panel.isVisible()


def test_default_voice_button_returns_to_recorded_voice(app, cfg, monkeypatch):
    """0.56.0(사용자 11-24 '기본을 원하는 사람이 있긴 할 거 같은데'): 카드를 고른 뒤 `기본 목소리로` → 팩 "" ·
    카드 선택 없음 · voice_pack_changed 1번 · 기본 안내 글 · 기본 녹음 미리듣기. 이미 기본이면 버튼 비활성."""
    from mabinogi_addon.ui import character_tab as ct
    from mabinogi_addon.ui import notifier

    played = []
    monkeypatch.setattr(ct.CharacterTab, "_play_sample",
                        lambda self, pack: played.append(notifier.greeting_path(pack)))
    tab = ct.CharacterTab()
    assert not tab.default_button.isEnabled()   # 처음엔 기본
    tab.choose(roster.DARE)
    assert tab.default_button.isEnabled()
    changed = []
    tab.voice_pack_changed.connect(lambda: changed.append(1))
    tab.default_button.click()
    assert config.load_voice_pack() == "" and not any(c.selected() for c in tab.cards) and changed == [1]
    assert "기본 녹음 목소리" in tab.pet_hint.text() and not tab.default_button.isEnabled()
    assert played[-1] == notifier.SOUND_DIR / notifier.SAMPLE_FILE   # 기본 녹음 미리듣기


def test_card_click_previews_only_and_apply_button_moves(app, cfg, monkeypatch):
    """카드 고르기(사용자 11-25 B안): 누르면 인사만(저장 안 함), 쓰는 중이 아닌 카드엔 안쪽 '이 캐릭터로 적용'(한 번에 하나 —
    다른 카드 누르면 옮겨 감), 쓰는 중인 카드는 눌러도 버튼 없음·대기 풀림, 적용 = 저장·신호, 기본 목소리로·탭 떠나기는 대기 풀림."""
    from mabinogi_addon.ui import character_tab as ct

    played, saved = [], []
    monkeypatch.setattr(ct.CharacterTab, "_play_sample", lambda self, pack: played.append(pack))
    real_save = config.save_voice_pack
    monkeypatch.setattr(config, "save_voice_pack", lambda pack, *a, **k: saved.append(pack) or real_save(pack, *a, **k))
    tab = ct.CharacterTab()
    changed = []
    tab.voice_pack_changed.connect(lambda: changed.append(1))
    by = {c.character.name: c for c in tab.cards}
    by["레나"].clicked.emit(by["레나"].character)
    assert saved == [] and played == ["화난 여성"] and [c for c in tab.cards if c.pending()] == [by["레나"]]
    by["다래"].clicked.emit(by["다래"].character)
    assert [c for c in tab.cards if c.pending()] == [by["다래"]]   # 버튼이 옮겨 감
    by["다래"].apply_button.click()
    assert saved == ["조용한 여성"] and changed == [1] and by["다래"].selected() and not any(c.pending() for c in tab.cards)
    by["다래"].clicked.emit(by["다래"].character)                  # 쓰는 중 카드 — 인사만, 버튼 없음
    assert played[-1] == "조용한 여성" and not by["다래"].pending() and saved == ["조용한 여성"]
    by["이안"].clicked.emit(by["이안"].character)
    tab.default_button.click()
    assert not any(c.pending() for c in tab.cards)
    by["이안"].clicked.emit(by["이안"].character)
    tab.show()
    tab.hide()
    assert not any(c.pending() for c in tab.cards)
    assert by["이안"].size() == by["레나"].size()   # 버튼이 카드 안 — 크기 그대로


def test_greeting_random_among_existing_without_repeat(tmp_path, monkeypatch):
    """인사 여러 개(사용자 11-25): 인사.mp3·인사2~5.mp3 중 있는 것만 무작위, 같은 것 연속 금지, 하나면 그것, 없으면 투아림.
    '인사'로 시작하는 파일은 알림 소리 목록에 안 들어감."""
    from mabinogi_addon.ui import notifier

    sounds = tmp_path / "sounds"
    pack = sounds / "팩"
    pack.mkdir(parents=True)
    (sounds / notifier.SAMPLE_FILE).write_bytes(b"x")
    for name in ("인사.mp3", "인사2.mp3", "인사4.mp3", "비바체 연장.mp3"):
        (pack / name).write_bytes(b"x")
    monkeypatch.setattr(notifier, "SOUND_DIR", sounds)
    monkeypatch.setattr(notifier, "_last_greeting", {})
    seq = [notifier.greeting_path("팩", random.Random(i)).name for i in range(40)]
    assert set(seq) == {"인사.mp3", "인사2.mp3", "인사4.mp3"} and all(a != b for a, b in zip(seq, seq[1:]))
    assert notifier.alert_files(pack) == {"비바체 연장.mp3"}
    one = sounds / "하나"
    one.mkdir()
    (one / "인사3.mp3").write_bytes(b"x")
    assert {notifier.greeting_path("하나").name for _ in range(3)} == {"인사3.mp3"}
    (sounds / "없음").mkdir()
    monkeypatch.setattr(config, "load_voice_pack", lambda *a, **k: "")
    assert notifier.greeting_path("없음") == sounds / notifier.SAMPLE_FILE


@pytest.mark.parametrize("profile,rare", [(br.ARIA, "stretch"), (br.LENA, "magic"), (br.STARLINE, "sneeze")])
def test_rare_basic_motion_only_standing_out_of_game_every_3_to_6_minutes(profile, rare):
    """드문 기본 동작(기획 11-25 '너무 자주 나오면 이상함'): 게임 밖 서 있기에서만 3~6분에 한 번·1바퀴 뒤 서기,
    간격 안엔 안 나옴, 게임 중엔 안 나옴, 클릭하면 바로 끊김, 대기 동작과 같은 때 겹치지 않음."""
    assert profile.rare_extra == rare and profile.rare_gap == (180.0, 360.0)
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(2), profile=profile)
    b.pos = (300.0, 700.0)
    b._next_walk = 1e9
    t, starts, last = 0.0, [], None
    while t < 1500:
        t += 0.25
        b._next_walk = max(b._next_walk, 1e9)
        b._next_idle = 1e9
        b.tick(t, False)
        if b.state == rare and last != rare:
            starts.append(t)
            assert profile.idle_extra is None or b._next_extra > t   # 대기 동작이 같은 때 끼지 않음
        last = b.state
    gaps = [b2 - a for a, b2 in zip(starts, starts[1:])]
    assert starts and starts[0] >= 180 and all(175 <= g <= 375 for g in gaps), (starts, gaps)
    c = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(2), profile=profile)
    c.pos = (300.0, 700.0)
    c.corner = (900.0, 700.0)
    t = 0.0
    while t < 800:
        t += 0.5
        c.tick(t, True)
        assert c.state != rare   # 게임 중엔 안 나옴
    d = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(2), profile=profile)
    d.pos = (300.0, 700.0)
    d._next_walk = 1e9
    d.tick(0, False)
    d._next_rare, d._next_walk, d._next_idle = 1.0, 1e9, 1e9
    d.tick(2, False)
    assert d.state == rare
    d.press(2.1, 300, 600)
    d.release(2.1)
    assert d.state != rare   # 클릭하면 바로 끊김


def test_rare_motion_waits_for_idle_line_and_settings_override():
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(1), profile=br.ARIA)
    b.pos = (300.0, 700.0)
    b._next_walk = 1e9
    b.tick(0, False)
    b._next_rare, b._next_walk, b._next_idle = 1.0, 1e9, 10.0   # 혼잣말이 곧 → 미룸
    b.tick(2, False)
    assert b.state != "stretch" and b._next_rare >= 2 + br.RARE_DEFER - 0.01
    custom = br.ARIA.with_timing({"rareGap": [60, 90], "sleepGap": [40, 50]})
    assert custom.rare_gap == (60.0, 90.0) and custom.sleep_gap is None   # 엎드려 자기 없는 캐릭터는 그대로
    dare = br.DARE_SHEET.with_timing({"sleepGap": [40, 50], "sleepHold": [10, 12]})
    assert dare.sleep_gap == (40.0, 50.0) and dare.sleep_hold == (10.0, 12.0)


def test_starline_sneeze_says_line_at_frame_four_once():
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(1), profile=br.STARLINE)
    b.pos = (300.0, 700.0)
    b._next_walk = 1e9
    b.tick(0, False)
    b._next_rare, b._next_walk, b._next_idle, b._next_extra = 1.0, 1e9, 1e9, 1e9
    t, events = 0.0, []
    while t < 8:
        t += 0.05
        events += b.tick(t, False)
    assert events.count(("say", "sneeze")) == 1
    lines = ln.read(SL_DIR / "lines.json").lines["sneeze"]
    assert "누가 내 욕하나?" in [line.text for line in lines]


def test_dare_lies_down_every_3_to_6_minutes_in_corner_then_sits_again():
    """다래 엎드려 자기(기획 11-25 정정 — '구석에서는 자주 보이게'): 구석에 앉은 뒤 3~6분에 한 번 엎드림(0→2) →
    숨쉬기 20~40초(Zzz) → 6·7·8로 앉아 원래 앉아 있기로. 엎드린 동안 클릭 = 자다 깸, 게임 끝 = 앉은 뒤 일어나기."""
    assert br.DARE_SHEET.sleep_gap == (180.0, 360.0) and br.DARE_SHEET.sleep_hold == (20.0, 40.0) and br.IAN_SHEET.sleep_gap is None
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), profile=br.DARE_SHEET, corner=(900.0, 700.0))
    b.pos = (300.0, 700.0)
    t, seen = 0.0, []
    while t < 1000:
        t += 0.25
        b.tick(t, True)
        seen.append((t, b.state))
    sat = next(x for x, s in seen if s == "crouch")
    downs = [x for (x, s), (_, prev) in zip(seen[1:], seen) if s == "sleep_down" and prev != "sleep_down"]
    assert downs and 180 <= downs[0] - sat <= 365
    loop = [x for x, s in seen if s == "sleep_loop" and downs[0] < x < downs[0] + 60]
    assert 19 <= loop[-1] - loop[0] <= 41   # 숨쉬기 20~40초
    after = [s for x, s in seen if loop[-1] < x < loop[-1] + 6]
    assert "sleep_up" in after and br.DARE_SHEET.sit_state in after   # 다시 구석 앉아 있기로
    assert all(s in br.DARE_SHEET.sitting for x, s in seen if x > sat + 1)   # 게임 중엔 계속 구석
    assert len(downs) >= 2 and all(175 <= b2 - a <= 420 for a, b2 in zip(downs, downs[1:]))
    # 엎드린 동안 클릭 → 자다 깸 / 게임 끝 → 앉은 뒤 일어나기
    c = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), profile=br.DARE_SHEET, corner=(900.0, 700.0))
    c.pos = (300.0, 700.0)
    t = 0.0
    while c.state != "sleep_loop":
        t += 0.25
        c.tick(t, True)
    assert c.zzz()
    c.press(t, 900, 650)
    assert c.release(t)[-1] == ("say", "click_sleep") and c.state == "wake"
    d = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), profile=br.DARE_SHEET, corner=(900.0, 700.0))
    d.pos = (300.0, 700.0)
    t = 0.0
    while d.state != "sleep_loop":
        t += 0.25
        d.tick(t, True)
    states = []
    for _ in range(40):
        t += 0.25
        d.tick(t, False)
        states.append(d.state)
    assert "sleep_up" in states and "rise" in states


@pytest.mark.parametrize("folder,ref,other", [
    ("아리아", "stand_0", "stretch_0"), ("아리아", "stand_0", "stretch_5"),
    ("레나", "stand_0", "magic_0"), ("레나", "stand_0", "magic_5"),
    ("Starline", "stand_0", "sneeze_0"), ("Starline", "stand_0", "sneeze_29"),   # 영상판(11-27) 30장 — 처음·끝 = 서기
    ("Starline", "stand_0", "flame_0"), ("Starline", "stand_0", "flame_29"),   # 불꽃(QA 11-25 — 예전 1.07)
])
def test_basic_motion_same_pose_frames_match_neighbour_silhouette(folder, ref, other):
    """기본 동작 크기 튐 방지(QA 11-25 '기지개 전에 커지고, 엎드리기 전에 작아지고…'): 이웃 그림과 같은 자세인 장을
    발 밑 가운데 맞춰 겹쳤을 때 실루엣이 가장 잘 맞는 배율이 0.97~1.03(머리 폭·얼굴 창은 머리카락·귀에 끌려 못 씀)."""
    from scripts.silhouette import best_scale

    assert 0.97 <= best_scale(_img_of(ASSETS / folder / f"{ref}.png"), _img_of(ASSETS / folder / f"{other}.png")) <= 1.03


def test_starline_sneeze_bubble_keeps_sneeze_frames_to_the_end(app):
    """QA 11-25: 재채기 4번 말풍선이 말하기로 바꿔 4·5번이 안 나오고 크기가 튀었음 → 말풍선은 그림 위에만,
    재채기 0~5번 그대로 뒤 서기(talk_* 없음), 말풍선 1번, 말풍선이 떠 있는 동안 state == 'sneeze'."""
    from mabinogi_addon.ui import pet_window

    clock = {"t": 1.0}
    b = _starline(br.STARLINE)
    b._next_walk = 1e9
    w = pet_window.PetWindow(b, pet_window.load_frames("Starline", br.STARLINE), "#3A0729",
                             clock=lambda: clock["t"], outline="#D8AA5E")
    picker = ln.Picker(ln.read(SL_DIR / "lines.json"), random.Random(1))
    said = []
    w.events.connect(lambda events: [said.append(e[1]) or w.say(picker.pick(e[1])) for e in events if e[0] == "say"])
    try:
        w.step()
        b._next_rare, b._next_walk, b._next_idle, b._next_extra = clock["t"] + 0.01, 1e9, 1e9, 1e9
        frames = []
        for _ in range(int(4.0 * 30)):   # 영상판 재채기 3초 — 뒤 걷기(3~9초 뒤) 전까지
            clock["t"] += 1 / 30
            w.step()
            name = b.frame(clock["t"])
            if not frames or frames[-1] != name:
                frames.append(name)
            if w.bubble() and b.state != "stand":
                assert b.state == "sneeze"
        assert said == ["sneeze"]
        start = frames.index("sneeze_0")
        assert frames[start:start + 31] == [f"sneeze_{i}" for i in range(30)] + ["stand_0"]   # 영상판 30장(11-27)
        assert not [f for f in frames if f.startswith("talk_")]
    finally:
        w.close()


def test_starline_sneeze_is_on_with_new_sheet():
    """재채기 켬 — 영상판(11-27) 22번(두리번 시작)에서 '누가 내 욕하나?'."""
    assert br.STARLINE.rare_extra == "sneeze" and br.STARLINE.rare_say == (22, "sneeze")


# ---- 착장(옷) 8벌 + 카드 서랍(기획 11-25, docs/character-pet-spec.md 3-2절) ----------------------------
def test_outfit_unlock_levels_and_drawer_order():
    from mabinogi_addon.character import outfits

    lab, red = outfits.find("레나", "lab"), outfits.find("레나", "red_dress")
    assert (outfits.unlocked(lab, 49), outfits.unlocked(lab, 50)) == (False, True)
    assert (outfits.unlocked(red, 149), outfits.unlocked(red, 150)) == (False, True)
    names = lambda items: [o.key for o in items]  # noqa: E731
    assert names(outfits.drawer("레나", "")) == ["lab", "red_dress"]          # 기본 입음 → 50·150
    assert names(outfits.drawer("레나", "lab")) == ["", "red_dress"]          # 50 입음 → 기본·150(돌아갈 길)
    assert names(outfits.drawer("레나", "red_dress")) == ["", "lab"]
    assert names(outfits.drawer("레나", "모름")) == ["lab", "red_dress"]       # 모르는 값 = 기본
    assert outfits.drawer("Starline", "") == [] and outfits.of("Starline") == ()
    assert sorted(outfits.OUTFITS) == sorted(["다래", "아리아", "레나", "이안", "시엘", "비요른", "베르타"])
    for folder, items in outfits.OUTFITS.items():   # A안(12-03) — 100 옷이 150으로, 최대 300인 비요른 150·300·베르타 100·300(12-07)
        assert [o.level for o in items] == {"비요른": [0, 150, 300], "베르타": [0, 100, 300]}.get(folder, [0, 50, 150])
        for o in items[1:]:   # 착장 카드 9장(상반신을 얼굴로 맞춰 card.png 틀로)
            card = ASSETS / outfits.asset(folder, o.key, "card.png")
            assert card.is_file(), card
            from scripts.build_outfit_cards import BY_EYES
            source = BY_EYES[(folder, o.key)][0] if (folder, o.key) in BY_EYES else SRC_ASSETS / folder / "의상" / o.name / "상반신.png"
            if folder == "비요른":   # 전신 원본에서 scripts/build_bjorn_card가 만듦(12-07 — 스크립트 CARDS와 같은 파일)
                ids = {"shirt": "b7f8f20c", "formal": "a2b776a7"}
                source = SRC_ASSETS / folder / f"비요른_최종_전신.png_{ids[o.key]}_2K.png"
            if folder == "베르타":   # 전신 원본에서 scripts/build_berta_outfit_cards가 만듦(12-07 — 스크립트 CARDS와 같은 파일)
                import ast   # 스크립트는 PIL이 있어야 읽혀서 CARDS 줄만 읽음
                script = (SRC_ASSETS.parents[2] / "scripts" / "build_berta_outfit_cards.py").read_text(encoding="utf-8")
                line = next(t for t in script.splitlines() if t.startswith("CARDS = "))
                source = SRC_ASSETS / folder / ast.literal_eval(line.split("=", 1)[1].strip())[o.key]   # 드레스는 눈 고친 판(12-09)
            assert source.is_file(), source


SRC_ASSETS = Path(__file__).resolve().parents[1] / "docs" / "characters" / "assets"


def _drawer_tab(cfg_path, affinity=None, outfit=None, pack="조용한 여성"):
    import json

    cfg_path.write_text(json.dumps({"voice": {"pack": pack},
                                    "character": {"affinity": affinity or {}, "outfit": outfit or {}}}), encoding="utf-8")
    from mabinogi_addon.ui import character_tab as ct
    tab = ct.CharacterTab()
    tab.resize(760, 680)
    tab.show()
    return tab, {c.character.name: c for c in tab.cards}


def test_drawer_open_click_wears_and_locked_only_notices(app, cfg):
    """열린 옷 누름 → 그 캐릭터 옷 저장·카드 그림·서랍 다시(지금 옷 뺀 두 벌)·신호, 잠긴 옷 → 저장 안 함·안내.
    다른 캐릭터 옷을 바꿔도 고른 캐릭터(알림 목소리)는 그대로."""
    tab, cards = _drawer_tab(cfg, affinity={"화난 여성": {"value": 60, "cleared": 2}})
    changed = []
    tab.outfit_changed.connect(changed.append)
    lena = cards["레나"]
    assert lena.affinity() == 60
    tab.open_drawer(lena)
    assert tab.drawer.isVisible() and [c.outfit.key for c in tab.drawer.cells] == ["lab", "red_dress"]
    assert [c.unlocked for c in tab.drawer.cells] == [True, False]
    assert [c.caption() for c in tab.drawer.cells] == ["1차 · 입을 수 있음", "2차"]   # 호감도 숫자 대신 차수(사용자 12-04)
    locked = tab.drawer.cells[1]
    locked.picked.emit(locked.outfit)
    assert config.load_outfit("화난 여성") == "" and changed == [] and tab.drawer.notice == "2차 옷은 더 친해지면 열려요"
    old_art = lena._art.cacheKey()
    tab.drawer.cells[0].picked.emit(tab.drawer.cells[0].outfit)
    assert config.load_outfit("화난 여성") == "lab" and changed == ["화난 여성"]
    assert lena.outfit == "lab" and lena._art.cacheKey() != old_art
    assert [c.outfit.key for c in tab.drawer.cells] == ["", "red_dress"]
    assert tab.drawer.cells[0].caption() == "기본"
    assert config.load_voice_pack() == "조용한 여성"            # 고른 캐릭터 그대로
    assert not lena.selected() and not lena.pending()
    tab.drawer.cells[0].picked.emit(tab.drawer.cells[0].outfit)  # 기본으로 돌아감
    assert config.load_outfit("화난 여성") == "" and lena.outfit == ""
    tab.refresh()                                               # 저장 값으로 다시 맞춰도 같음
    assert lena.outfit == ""


def test_drawer_direction_starline_none_and_closes_outside(app, cfg):
    from PySide6.QtCore import QPoint

    tab, cards = _drawer_tab(cfg)
    tab.open_drawer(cards["Starline"])
    assert not tab.drawer.isVisible()                       # 착장 없음 → 서랍 없음
    tab.open_drawer(cards["레나"])                            # 가운데 줄 → 오른쪽
    lena = cards["레나"].geometry()
    assert not tab.drawer.opens_left
    tab.drawer.open_for(cards["레나"], animate=False)
    assert tab.drawer.geometry().left() > lena.right() and tab.drawer.geometry().right() <= tab.width()
    tab.drawer.open_for(cards["다래"], animate=False)        # 맨 오른쪽 줄 → 왼쪽
    assert tab.drawer.opens_left and tab.drawer.geometry().right() < cards["다래"].geometry().left()
    assert tab.drawer.cells and all(not c.unlocked for c in tab.drawer.cells)   # 베타 호감도 0 — 잠긴 채로 보임
    inside = tab.drawer.geometry().center()
    tab._maybe_close_drawer(inside)
    assert tab.drawer.isVisible()
    tab._maybe_close_drawer(cards["다래"].geometry().center())
    assert tab.drawer.isVisible()
    tab._maybe_close_drawer(QPoint(2, 2))
    assert not tab.drawer.isVisible()


def test_saved_outfit_shows_on_card_and_pet_frames_fall_back(app, cfg, tmp_path, monkeypatch):
    from mabinogi_addon.ui import pet_window

    _tab, cards = _drawer_tab(cfg, outfit={"부드러운 여성": "tshirt", "화난 여성": "없는옷"})
    assert cards["아리아"].outfit == "tshirt" and cards["레나"].outfit == ""
    # SD가 없는 착장 → 기본 프레임 그대로(11-26부터 옷 8벌 모두 SD 있음 — 폴더가 없는 key로 확인)
    base = pet_window.load_frames("아리아", br.ARIA)
    dressed = pet_window.load_frames("아리아", br.ARIA, "no_such_outfit")
    assert set(base) == set(dressed) and all(base[n] == dressed[n] for n in base)
    # 착장 폴더에 같은 이름 프레임이 생기면 그걸 먼저(시트 캐릭터 규칙 — 다섯 캐릭터는 모두 영상판이라 가짜 폴더로, 영상판은 옷 폴더 한 벌만)
    root = tmp_path / "res"
    (root / "characters" / "시트캐릭" / "outfits" / "vest_tie").mkdir(parents=True)
    from PySide6.QtGui import QImage
    for name, size in (("stand_1", 10), ("walk_0", 10)):
        img = QImage(size, size, QImage.Format.Format_ARGB32)
        img.fill(0xFF00FF00)
        img.save(str(root / "characters" / "시트캐릭" / f"{name}.png"))
    big = QImage(20, 20, QImage.Format.Format_ARGB32)
    big.fill(0xFFFF0000)
    big.save(str(root / "characters" / "시트캐릭" / "outfits" / "vest_tie" / "stand_1.png"))
    monkeypatch.setattr(pet_window.paths, "resource_dir", lambda: root)
    frames = pet_window.load_frames("시트캐릭", br.IAN_SHEET, "vest_tie")
    assert frames["stand_1"].width() == 20 and frames["walk_0"].width() == 10


def test_config_outfit_saves_per_character(cfg):
    assert config.load_outfit("화난 여성") == ""
    config.save_character(outfit=("화난 여성", "lab"))
    config.save_character(outfit=("조용한 여성", "frill_pajama"))
    assert config.load_outfit("화난 여성") == "lab" and config.load_outfit("조용한 여성") == "frill_pajama"


# ---- 11-25 카드 테두리·상태 표시·서랍 열기 지연(기획 — docs/characters/카드_테두리.md) ----
def test_card_frames_built_for_known_characters_only(app, cfg):
    import json

    from mabinogi_addon.ui import character_tab as ct

    for c in roster.ROSTER:
        frame = ct.card_frame(c)
        if not c.known:
            assert frame is None                       # ??? 테두리 없음(시엘은 12-01 은·하늘 테두리, 준비 중 모나도 테두리 있음)
            continue
        pixmap, rect = frame
        meta = json.loads((ASSETS / roster.folder(c) / "frame.json").read_text(encoding="utf-8"))
        assert rect.x() == meta["x"] <= 0 and rect.y() <= 0   # 선 밖 장식은 카드 밖으로 넘침
        assert rect.right() >= ct.CARD_W and rect.bottom() >= ct.CARD_H
        assert abs(pixmap.width() / 2 - rect.width()) <= 1   # 2배 해상도
    assert ct.NAME_LIFT == {"Starline": 12, "이안": 6, "다래": 4, "아리아": 2, "레나": 0}


def test_card_states_dim_plate_and_pending_float(app, cfg):
    tab, cards = _drawer_tab(cfg)                     # 다래 사용 중
    dare, lena, ian = cards["다래"], cards["레나"], cards["이안"]
    assert dare.selected() and dare.bright()           # 사용 중은 늘 밝게(명판)
    assert not lena.bright() and not ian.bright()      # 나머지 25% 어둡게
    assert cards["다래"].card_rect().top() == ct_pad() + 1.5
    tab._play_sample = lambda pack: None
    tab.preview(lena.character)                       # 눌러 인사 → 적용 대기
    assert lena.pending() and lena.bright() and lena.apply_button.isVisible()
    assert lena.card_rect().top() == ct_pad() + 1.5 - 6       # 6px 떠오름
    button = lena.apply_button.geometry()
    assert button.bottom() < lena.card_rect().bottom() - 30   # 이름 바로 위(이름 자리 위)
    ian._hover = True
    assert ian.bright()                                # 마우스 올리면 원래 밝기
    tab._leave_card(ian)
    ian._hover = False
    assert not ian.bright()
    # 그리기 — 층이 카드마다 테두리·이름·명판을 그림(예외 없이)
    image = tab.grab()
    assert not image.isNull()


def ct_pad():
    from mabinogi_addon.ui import character_tab as ct
    return ct.PAD_TOP


def test_drawer_opens_after_300ms_hover_and_follows_floating_card(app, cfg):
    tab, cards = _drawer_tab(cfg, affinity={"화난 여성": {"value": 60, "cleared": 2}})
    lena = cards["레나"]
    tab._hover_card(lena)
    assert not tab.drawer.isVisible() and tab._hover_timer.isActive()
    assert tab._hover_timer.interval() == 300
    tab._leave_card(lena)                              # 지나가는 마우스 → 안 열림
    assert not tab._hover_timer.isActive()
    tab._hover_card(lena)
    tab._hover_timer.timeout.emit()                    # 0.3초 머묾 → 메뉴 버튼 줄(서랍은 옷장을 눌러야 — 8-2절)
    assert lena.menu_visible() and not tab.drawer.isVisible()
    assert [b.text() for b in lena.menu if b.isVisible()] == ["부탁", "추억", "옷장"]
    lena.menu_button("wardrobe").click()
    assert tab.drawer.isVisible() and tab.drawer.card is lena and lena.bright()   # 서랍 열린 카드는 밝게
    assert lena.menu_button("wardrobe").active
    tab._play_sample = lambda pack: None
    tab.resize(800, 680)                               # 창 폭 여유(좁으면 서랍이 탭 안으로 당겨짐)
    tab.preview(lena.character)                        # 적용 대기 → 떠오른 카드에 맞춰 서랍도
    from PySide6.QtCore import QPoint, QPointF
    rect = lena.card_rect().translated(QPointF(lena.mapTo(tab, QPoint(0, 0)))).toAlignedRect()
    assert tab.drawer.geometry().top() == rect.top()
    assert tab.drawer.geometry().left() - rect.right() == 16    # 테두리 장식만큼 간격
    tab.drawer.cells[0].picked.emit(tab.drawer.cells[0].outfit)   # 서랍에서 옷 → 대기 유지
    assert lena.pending()
    tab.drawer.close_drawer()                          # 서랍만 닫힘
    assert lena.pending() and not lena.keep_bright


# ---- 11-25 Starline 말하기: 발 그대로·색 서 있기와 같게(QA 반려) ----
def _sl(name):
    import cv2

    return _img_of(SL_DIR / f"{name}.png")


def test_ian_sit_face_matches_crouch_and_rise():
    """이안 구석: 쪼그림 → 앉아 있기 → 일어나기에서 얼굴 크기가 서 있기와 같음(±2%) — 예전 sit 1.07~1.085(사용자 11-25)."""
    import cv2

    from mabinogi_addon.image_io import imread
    from scripts.build_ian_frames import face_ratio

    read = lambda n: imread(IAN_DIR / f"{n}.png", cv2.IMREAD_UNCHANGED)  # noqa: E731
    stand = read("stand_1")
    for name in ("crouch_2", "sit_0", "sit_1", "sit_2", "sit_3", "rise_0"):
        assert abs(face_ratio(stand, read(name)) - 1) <= 0.02 + 1e-9, name
    assert len({read(f"sit_{i}").shape[0] for i in range(4)}) == 1   # 한 배율(꿈틀거림 없음)


def test_drawer_cells_use_card_ratio_and_fill_to_bottom(app, cfg):
    """서랍 칸 = 카드와 같은 4:5, 그림 놓는 규칙도 카드와 같음(사용자 11-25 '서랍 칸 비율이 달라 그림 높낮이가 달라 보임') —
    8벌 모두 칸 아래 끝까지 그림(흰 칸 바탕 띠 없음)."""
    from mabinogi_addon.character import outfits
    from mabinogi_addon.ui import character_tab as ct

    assert abs(ct.CELL_W / ct.CELL_H - ct.CARD_W / ct.CARD_H) < 0.01
    awaiting = set()   # 이안 두 벌은 전신.png에서 잘라 아래까지 참(사용자 11-25 '전신이 있으니 잘라 쓰면 되잖아')
    for folder, items in outfits.OUTFITS.items():
        character = next(c for c in roster.ROSTER if c.known and roster.folder(c) == folder)
        for o in items:
            if (folder, o.key) in awaiting:
                continue
            cell = ct.OutfitCell(character, o, True)
            image = cell.grab().toImage()
            w = image.width()
            frame_h = (ct.CELL_W - 4) * ct.CARD_H / ct.CARD_W
            y = int(1 + frame_h - 5)   # 칸 그림 아래 끝 바로 위(흰 테두리 안쪽)
            white = sum(1 for x in range(w // 3, 2 * w // 3) if image.pixelColor(x, y).lightness() > 245)
            assert white < (w // 3) * 0.5, (folder, o.key, white)


def test_outfit_card_images_reach_bottom_with_face_in_place():
    """착장 card.png 8장: 얼굴은 기본 카드와 크기 ±5%·위치 ±6px, 전신에서 자른 이안 두 벌은 아래 끝 줄까지 그림."""
    import cv2
    import numpy as np

    from mabinogi_addon.character import outfits
    from mabinogi_addon.image_io import imread
    from scripts.build_outfit_cards import BY_EYES, FACE, FROM_FULL

    def gray(im):
        a = im[..., 3] / 255
        return (cv2.cvtColor(np.ascontiguousarray(im[..., :3]), cv2.COLOR_BGR2GRAY) * a + 255 * (1 - a)).astype(np.uint8)

    for folder, items in outfits.OUTFITS.items():
        base = imread(ASSETS / folder / "card.png", cv2.IMREAD_UNCHANGED)
        h, w = base.shape[:2]
        y0, y1, x0, x1 = int(FACE[0] * h), int(FACE[1] * h), int(FACE[2] * w), int(FACE[3] * w)
        tmpl = gray(base)[y0:y1, x0:x1]
        for o in items[1:]:
            if (folder, o.key) in BY_EYES or not (ASSETS / outfits.asset(folder, o.key, "card.png")).exists():
                continue   # 시엘 후드(눈 자리로 놓음 — 후드가 머리 윤곽을 가려 템플릿 맞춤 안 됨, test_ciel_video), 머플러는 그림 전
            card = imread(ASSETS / outfits.asset(folder, o.key, "card.png"), cv2.IMREAD_UNCHANGED)
            if (folder, o.key) in FROM_FULL:   # 나머지 6벌은 아래 띠가 화면에서 잘리는 자리(서랍·카드 테스트가 확인)
                assert (card[-4:, w // 3: 2 * w // 3, 3] > 128).mean() > 0.9, (folder, o.key)
            best = (-1.0, 1.0, 0.0, 0.0)
            for k in np.linspace(0.9, 1.1, 41):
                t = cv2.resize(tmpl, None, fx=k, fy=k)
                _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(gray(card), t, cv2.TM_CCOEFF_NORMED))
                if score > best[0]:
                    best = (score, k, loc[0] + t.shape[1] / 2 - (x0 + x1) / 2, loc[1] + t.shape[0] / 2 - (y0 + y1) / 2)
            _, k, dx, dy = best
            assert abs(k - 1) <= 0.05 + 1e-9 and abs(dx) <= 6 and abs(dy) <= 6, (folder, o.key, best)


# ---- 이안 착장 '넥타이 조끼' — 12-03 영상판 한 벌(기본 옷과 같은 장 이름, tests/test_ian_video) ----
VEST = ASSETS / "이안" / "outfits" / "vest_tie"


def test_wearing_vest_tie_swaps_pet_frames(app):
    """조끼를 입으면 펫 창 프레임이 착장 폴더 그림으로(기본 옷과 같은 장 이름·크기)."""
    from mabinogi_addon.ui import pet_window

    vest = pet_window.load_frames("이안", outfit="vest_tie")
    base = pet_window.load_frames("이안")
    assert set(vest) == set(base) and vest["stand_0"].size() == base["stand_0"].size()
    assert vest._paths["stand_0"] == VEST / "stand_0.webp"


# ---- 이안 목소리 팩 '차분한 남성'·시엘 '부드러운 남성'(사용자 11-30) — 예전 저장 값은 한 번만 옮김 ----
def test_ian_voice_pack_is_calm_male_and_keeps_saved_state(cfg):
    """이안 카드 팩 = 차분한 남성(인사 1·2), 저장 키도 '차분한 남성' — 호감도·옷이 같은 키로 이어짐."""
    import json

    from mabinogi_addon.ui import notifier

    ian = next(c for c in roster.ROSTER if c.name == "이안")
    assert (ian.key, ian.pack) == ("차분한 남성", "차분한 남성")
    pack_dir = paths.resource_dir() / "sounds" / "차분한 남성"
    assert {p.name for p in pack_dir.glob("인사*.mp3")} >= {"인사.mp3", "인사2.mp3"}
    picks = {notifier.greeting_path("차분한 남성", random.Random(seed)).name for seed in range(20)}
    assert picks == {p.name for p in pack_dir.glob("인사*.mp3")}
    cfg.write_text(json.dumps({"voice": {"pack": "차분한 남성"},
                               "character": {"affinity": {"차분한 남성": {"value": 60, "cleared": 2}},
                                             "outfit": {"차분한 남성": "vest_tie"}}}), encoding="utf-8")
    assert config.load_voice_pack() == "차분한 남성" and roster.by_pack(config.load_voice_pack()) is ian
    assert config.load_affinity(ian.key)["value"] == 60 and config.load_outfit(ian.key) == "vest_tie"


@pytest.mark.parametrize("saved,want", [
    ({"pack": "부드러운 남성"}, "차분한 남성"),            # 11-25~11-30 이안을 고른 사용자 → 이안 그대로
    ({"pack": "차분한 남성"}, "차분한 남성"),              # 11-25 전(TTS 시절) 이안
    ({"pack": "부드러운 남성", "v": 2}, "부드러운 남성"),    # 옮긴 뒤의 '부드러운 남성'은 시엘 팩 그대로(이안으로 안 바뀜)
    ({"pack": "조용한 여성"}, "조용한 여성"), ({"pack": ""}, "")])
def test_voice_pack_moved_once_to_v2(cfg, saved, want):
    import json
    cfg.write_text(json.dumps({"voice": saved}), encoding="utf-8")
    assert config.load_voice_pack() == want
    stored = json.loads(cfg.read_text(encoding="utf-8"))["voice"]
    if saved["pack"]:
        assert stored == {"pack": want, "v": config.VOICE_VERSION}   # 한 번 옮기면 v=2로 저장 — 다음엔 그대로 읽음
    assert config.load_voice_pack() == want
    config.save_voice_pack("부드러운 남성")
    assert json.loads(cfg.read_text(encoding="utf-8"))["voice"] == {"pack": "부드러운 남성", "v": 2}
    assert config.load_voice_pack() == "부드러운 남성"


def test_ciel_pack_has_recordings_and_is_chosen():
    """시엘 팩 '부드러운 남성'(녹음 14개 — 알림 12·인사 2): 12-01 공개로 설정 목록·by_pack에 걸림(11-30엔 준비 중)."""
    from mabinogi_addon.ui import notifier

    pack_dir = paths.resource_dir() / "sounds" / "부드러운 남성"
    assert len(list(pack_dir.glob("*.mp3"))) == 14 and (pack_dir / "인사.mp3").is_file()
    assert roster.CIEL.pack == "부드러운 남성" and roster.by_pack("부드러운 남성") is roster.CIEL
    assert {"부드러운 남성", "차분한 남성"} <= set(notifier.list_voice_packs())


def test_natural_male_candidate_retired_and_saved_pack_moves_to_default(app, cfg, monkeypatch):
    """자연스러운 남성(??? 후보, 예전 이안 TTS 팩) 12-07 폐기: 카드·팩 폴더·목소리 목록에 없음, 골라 뒀던 저장값은
    기본 목소리(빈 값)로 한 번 옮겨 저장 → 알림은 기본 녹음(flat)."""
    from mabinogi_addon.ui import character_tab as ct
    from mabinogi_addon.ui import notifier

    assert "자연스러운 남성" not in {c.pack for c in roster.ROSTER} and roster.by_pack("자연스러운 남성") is None
    assert not (paths.resource_dir() / "sounds" / "자연스러운 남성").exists()
    assert not list((paths.resource_dir() / "characters").glob("silhouette_*.png"))
    assert "자연스러운 남성" not in notifier.list_voice_packs(include_empty=True)
    tab = ct.CharacterTab()
    assert all(c.character.known for c in tab.cards)   # ??? 카드 없음
    local = config.LOCAL_CONFIG_PATH
    local.write_text(json.dumps({"voice": {"pack": "자연스러운 남성", "v": config.VOICE_VERSION}}), encoding="utf-8")
    assert config.load_voice_pack() == ""
    assert json.loads(local.read_text(encoding="utf-8"))["voice"]["pack"] == ""   # 한 번 옮겨 저장
    local.write_text(json.dumps({"voice": {"pack": "자연스러운 남성"}}), encoding="utf-8")   # 판 표시 없는 예전 값도
    assert config.load_voice_pack() == ""
    assert notifier.greeting_path("") == notifier.SOUND_DIR / notifier.SAMPLE_FILE


def test_voice_list_is_roster_packs_with_bjorn():
    """설정 목소리 목록 = 캐릭터 목록 팩(880858fb) — 비요른 공개(12-07)로 '무뚝뚝한 남성'도 보임."""
    from mabinogi_addon.ui import notifier
    packs = notifier.list_voice_packs(include_empty=True)
    assert set(packs) <= {c.pack for c in roster.playable()}
    assert {"부드러운 남성", "차분한 남성", "자연스러운 여성", "무뚝뚝한 남성"} <= set(notifier.list_voice_packs())


def test_lena_corner_sit_loop_without_side_glance():
    """레나 구석 앉기: 눈을 옆으로 흘기는 sit_2 뺌(사용자 11-25), 주기 15초 그대로."""
    frames, times, loop = br.LENA_SHEET.anims["sit_loop"]   # 착장(예전 시트) — 영상판은 L8 30장(test_lena_video)
    assert "sit_2" not in frames and loop and abs(sum(times) - 15.0) < 1e-9
    winks = [d for f, d in zip(frames, times) if f == "sit_3"]
    assert len(winks) == 1 and winks[0] >= 0.6   # 윙크는 한 번, 휙 지나가지 않게(11-26)


def test_character_pngs_have_no_hidden_color_under_transparent_pixels():
    """캐릭터 PNG는 알파 0 픽셀의 RGB가 0(QA 11-25 — exe 200 MiB 초과로 무손실 줄임, 빌드도 write_sprite로 저장)."""
    import cv2
    import numpy as np

    from mabinogi_addon.image_io import imread

    for path in sorted(ASSETS.rglob("*.png")):
        image = imread(path, cv2.IMREAD_UNCHANGED)
        if image.ndim == 3 and image.shape[2] == 4:
            assert not image[image[..., 3] == 0, :3].any(), path


def test_write_sprite_keeps_visible_pixels(tmp_path):
    import numpy as np

    from mabinogi_addon.image_io import imread, write_sprite

    rng = np.random.default_rng(1)
    image = rng.integers(0, 256, (20, 30, 4), dtype=np.uint8)
    image[::3, ::2, 3] = 0
    assert write_sprite(tmp_path / "a.png", image)
    import cv2
    back = imread(tmp_path / "a.png", cv2.IMREAD_UNCHANGED)
    seen = image[..., 3] > 0
    assert np.array_equal(back[seen], image[seen]) and not back[~seen, :3].any()


def test_silhouette_card_preview_uses_its_own_pack_not_selected_one(monkeypatch):
    """??? 카드 미리듣기(QA 11-25 — 고른 팩이 화난 여성이면 자연스러운 남성·여성 카드도 화난 여성 투아림이 나왔음):
    인사가 없으면 **그 카드 팩**의 투아림, 그 팩에도 없으면 기본(flat)."""
    from mabinogi_addon.ui import notifier

    monkeypatch.setattr(config, "load_voice_pack", lambda *a, **k: "화난 여성")
    sounds = notifier.SOUND_DIR
    # 자연스러운 여성 = 베르타 녹음(12-05) — 인사가 생겨 그 팩의 인사가 나옴(고른 팩 아님)
    assert notifier.greeting_path("자연스러운 여성").parent == sounds / "자연스러운 여성"
    assert notifier.greeting_path("") == sounds / notifier.SAMPLE_FILE
    assert notifier.greeting_path("없는 팩") == sounds / notifier.SAMPLE_FILE


def test_ian_walk_v3_eight_frames_alternate_legs():
    """이안 걷기 v3(기획 11-25 — 예전 6장은 반걸음뿐): walk_0~7(기본·조끼), 키·머리(위 42%) 실루엣 ±5%(서 있기 대비),
    이웃 장끼리 다리 구역(아래 40%)이 다름(7·8번째 장 제외 — 4+4 박자로 거의 같음)."""
    import cv2
    import numpy as np

    from mabinogi_addon.image_io import imread
    from scripts.silhouette import best_scale

    for folder in (IAN_DIR,):   # 넥타이 조끼는 12-03 영상판(걷기 12장, tests/test_ian_video)
        names = {p.stem for p in folder.glob("walk_*.png")}
        assert names == {f"walk_{i}" for i in range(8)}, folder
        stand = imread(folder / "stand_1.png", cv2.IMREAD_UNCHANGED)
        frames = [imread(folder / f"walk_{i}.png", cv2.IMREAD_UNCHANGED) for i in range(8)]
        head = lambda f: f[: int(f.shape[0] * 0.42)]  # noqa: E731
        for i, f in enumerate(frames):
            assert abs(f.shape[0] / stand.shape[0] - 1) <= 0.05, (folder, i)
            assert abs(best_scale(head(stand), head(f)) - 1) <= 0.05, (folder, i)

        def legs(f):
            h, w = f.shape[:2]
            out = np.zeros((120, 200), np.float32)
            leg = cv2.resize((f[int(h * 0.6):, :, 3] > 128).astype(np.float32), (w, 120))
            out[:, (200 - w) // 2:(200 - w) // 2 + w] = leg
            return out
        for i in range(6):
            assert np.abs(legs(frames[i]) - legs(frames[i + 1])).mean() > 0.03, (folder, i)
    assert br.IAN_SHEET.anims["walk"][0] == tuple(f"walk_{i}" for i in range(8))


def test_every_pack_sound_has_a_bubble():
    """사용자 11-27(QA 전달) '목소리만 나오고 말풍선 없이 말하는 그림': 펫 캐릭터 팩 폴더의 모든 mp3(인사·파티 알림 포함)에
    말풍선이 있어야 함 — 없으면 알아챔(말하는 그림)만 하고 말풍선이 비었음."""
    sounds = paths.resource_dir() / "sounds"
    for character in roster.ROSTER:
        lines_file = ASSETS / roster.folder(character) / "lines.json"
        if not lines_file.exists():
            continue
        picker = ln.Picker(ln.read(lines_file), random.Random(1))
        missing = [f.name for f in (sounds / character.pack).glob("*.mp3") if picker.alert(f.name) is None]
        assert not missing, (character.pack, missing)


@pytest.mark.parametrize("pack,text", [("장난스러운 남성", "…응? 날 부른 건가? 크크"), ("부드러운 여성", "헤헤, 불러 줘서 고마워~"),
                                       ("차분한 남성", "일정 관리는 맡겨 주십시오.")])
def test_greeting_preview_shows_bubble(app, tmp_path, monkeypatch, pack, text):
    """동행 탭 카드 인사(미리듣기) → 알아챔 그림과 함께 말풍선(녹음 문장)."""
    from mabinogi_addon.ui import character_controller as cc
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", path)
    real_read, real_write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: real_write(data, path))
    config.save_voice_pack(pack)
    config.save_character(pet=True)
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    ctrl.start()
    try:
        assert ctrl.window is not None
        ctrl.window._bubble = None   # 켜기 인사 말풍선 지움
        ctrl._on_sound("preview", paths.resource_dir() / "sounds" / pack / "인사2.mp3")
        assert ctrl.window.bubble() == text   # 녹음 문장 그대로(녹음목록 39줄 — 파형 소리 길이·쉼으로 맞춤)
    finally:
        ctrl.shutdown()
        if ctrl.window is not None:
            ctrl.window.close()


@pytest.mark.parametrize("chars", [20, 5, 34])   # '감히 머리를 쓰다듬다니, 제정신이야?' · 짧은 줄 · 긴 줄
@pytest.mark.parametrize("profile", [br.DARE, br.DARE_SHEET, br.ARIA, br.ARIA_SHEET, br.IAN, br.IAN_SHEET, br.LENA, br.LENA_SHEET, br.STARLINE,
                                     br.BERTA, br.BERTA_HATCHED])
def test_pet_lines_only_while_petting_motion_plays(profile, chars):
    """사용자 11-28 '쓰다듬기 대사는 쓰다듬기 모션이 나올 때만': 문지르기를 알아챈 pet_in 동안은 대사 없음, pet_loop 첫 장에서 시작 대사,
    그 말풍선이 다 떠 있다 사라지고(타이핑 + BUBBLE_SECONDS) 짧은 틈(READ_GAP) 뒤 아직 쓰다듬는 중이면 쓰는 중 대사 — 사용자 12-06
    '하던 말이 끝나지 않았는데 다음 말이 나옴'. 손 떼면 pet_out 시작 때 끝 대사."""
    from mabinogi_addon.ui.pet_window import BUBBLE_SECONDS
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), profile=profile)
    b.pos = (300.0, 700.0)
    t, log = 1.0, []
    rub = lambda t: 300 + (12 if int(t * 20) % 2 else -12)   # noqa: E731
    while b.state != "pet_in":
        t += 0.05
        assert not [e for e in b.hover(t, rub(t), True) if e[0] == "say"]
    while t < 14.0:
        t += 0.05
        b.hover(t, rub(t), True)
        for e in b.tick(t, False):
            if e[0] == "say":
                log.append((round(t, 2), e[1], b.state))
                if e[1] == "pet_start":
                    b.bubble_until(t + chars * br.TYPE_SECONDS + BUBBLE_SECONDS)   # 창 say()가 알려 주는 것(말풍선이 사라지는 시각)
    starts = [x for x in log if x[1] == "pet_start"]
    durings = [x for x in log if x[1] == "pet_during"]
    assert starts and starts[0][2] == "pet_loop" and log[0][1] == "pet_start", log   # pet_in 동안 대사 없음 → 첫 대사는 pet_loop
    assert durings and durings[0][0] >= starts[0][0] + chars * br.TYPE_SECONDS + BUBBLE_SECONDS + br.READ_GAP - 0.051, log
    assert len(durings) == 1, log
    t, events = _run(b, t, 3.0, False)            # 손 뗌 → pet_out 시작과 함께 끝 대사
    says = [e[1] for e in events if e[0] == "say"]
    assert says == ["pet_end"], says
    c = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(3), profile=profile)
    c.pos = (300.0, 700.0)
    t = 1.0
    while c.state != "pet_in":
        t += 0.05
        c.hover(t, rub(t), True)
    t, events = _run(c, t, 4.0, False)            # 알아채자마자 손 뗌 — 쓰다듬기 모션 전이라 시작·쓰는 중 대사 없음
    assert ("say", "pet_start") not in events and ("say", "pet_during") not in events


def test_window_tells_brain_when_bubble_disappears(app):
    """사용자 12-06: 창이 brain에 알려 주는 시각은 글자 끝이 아니라 말풍선이 사라지는 시각(타이핑 + BUBBLE_SECONDS·목소리 길이).
    지우면(잡힘) 지금 시각 — 쓰다듬는 중 대사가 떠 있는 말풍선을 덮지 않음."""
    from mabinogi_addon.ui import pet_window

    clock = [10.0]
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(1), profile=br.STARLINE)
    b.pos = (300.0, 700.0)
    w = pet_window.PetWindow(b, pet_window.load_frames("Starline", br.STARLINE), "#888888", clock=lambda: clock[0])
    try:
        text = "감히 머리를 쓰다듬다니, 제정신이야?"
        w.say(text)
        assert b._bubble_until == pytest.approx(10.0 + len(text) * br.TYPE_SECONDS + pet_window.BUBBLE_SECONDS)
        w.hold_talk(9.0)
        assert b._bubble_until == pytest.approx(10.0 + 9.0 + 1.5)
        clock[0] = 11.0
        w.hush()
        assert b._bubble_until == pytest.approx(11.0)
    finally:
        w.close()


@pytest.mark.parametrize("folder", ["다래", "아리아", "이안", "레나", "Starline"])
def test_grabbing_while_talking_drops_the_old_bubble_and_voice(app, folder):
    """사용자 11-28 '말하고 있을 때 잡으면 앞의 말풍선이 사라지지 않아서 잡혔을 때 말풍선이 안 나와': 끌기가 시작되는 순간
    하던 말풍선은 지우고(drag_start 사건) 대사 목소리도 멈춤 — 그 뒤 잡힘 대사가 나오면 그것만 보임. 모든 캐릭터."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from mabinogi_addon.ui import character_controller as cc
    from mabinogi_addon.ui import pet_window

    profile = br.PROFILES[folder]
    clock = [10.0]
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(1), profile=profile)
    b.pos = (300.0, 700.0)
    w = pet_window.PetWindow(b, pet_window.load_frames(folder, profile), "#888888", clock=lambda: clock[0])
    got = []
    w.events.connect(got.extend)
    try:
        w.grab()
        w.say("아주 긴 혼잣말을 하는 중이에요, 끝까지 들어 주세요.")
        assert w.bubble()
        clock[0] += 0.5
        inside = QPointF(w._sprite.center().x(), w._sprite.top() + w._sprite.height() * 0.6)
        glob = QPointF(w.x() + inside.x(), w.y() + inside.y())

        def ev(kind, local, globl, buttons):
            return QMouseEvent(kind, local, globl, Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier)
        w.mousePressEvent(ev(QMouseEvent.Type.MouseButtonPress, inside, glob, Qt.MouseButton.LeftButton))
        far = QPointF(glob.x() + 40, glob.y() - 40)
        w.mouseMoveEvent(ev(QMouseEvent.Type.MouseMove, inside, far, Qt.MouseButton.LeftButton))
        assert b.state == "drag" and ("drag_start",) in got
        assert w.bubble() is None   # 앞 말풍선 지움(잡힘 대사는 컨트롤러가 이 뒤에 띄움)
    finally:
        w.close()
    stopped = []

    class Voice:
        def stop(self):
            stopped.append(1)
    ctrl = cc.CharacterController.__new__(cc.CharacterController)
    ctrl.voice, ctrl.window, ctrl.affinity = Voice(), None, None
    ctrl._clock, ctrl.picker = (lambda: 0.0), (lambda: None)
    ctrl._on_events([("drag_start",)])
    assert stopped == [1]   # 대사 목소리 멈춤


def _with_motions(b, folder):
    from mabinogi_addon.character import motions as mo
    opened = {m.key: m for m in mo.of(folder)}
    b.set_motions(opened, {k: 1.0 for k in opened})


@pytest.mark.parametrize("folder", ["다래", "아리아", "이안", "레나", "Starline"])
def test_idle_motions_finish_before_walking(folder):
    """사용자 11-28 'idle 모션 나오는 중인데 걷기를 시작해서 모션 중간에 걸어가 — idle 중에는 끝나고 걷게': 게임 밖 900초 ×
    여러 시드, 호감도 모션 열림 — 대기 동작·모션·드문 동작이 걷기로 끊긴 횟수 0(끝난 뒤 서 있기 → 걷기)."""
    profile = br.PROFILES[folder]
    long_states = {"motion", *profile.idle_states} | ({profile.rare_extra} if profile.rare_extra else set())
    finished = 0
    for seed in range(6):
        b = br.Brain(br.Floor(0, 1600, 700), rng=random.Random(seed), profile=profile)
        b.pos = (800.0, 700.0)
        _with_motions(b, folder)
        prev, t, end = b.state, 0.0, 0.0
        while t < 900:
            t += 0.05
            b.tick(t, False)
            if b.state != prev and b.state in long_states:   # 시작 — 끝날 시각
                if b.state == "motion":
                    end = t + sum(d for _n, d in b._motion_seq)
                elif b.state in profile.idle_states:
                    end = b._extra_until
                else:
                    end = t + sum(profile.anims[b.state][1])
            if prev in long_states and b.state != prev:
                if b.state == "walk":
                    assert t >= end - 0.06, (seed, prev, t, end)   # 걷기는 그 동작이 다 끝난 뒤(같은 틱에 서 있기 → 걷기)
                finished += 1
            prev = b.state
    assert finished > 5


@pytest.mark.parametrize("folder", ["아리아", "이안", "Starline"])
def test_game_coming_front_waits_for_idle_to_finish_then_goes_to_corner(folder):
    """게임이 앞으로 와도 대기 동작은 끝까지 — 끝나 서 있기로 돌아온 뒤 구석으로 출발(사용자 11-28)."""
    profile = br.PROFILES[folder]
    b = br.Brain(br.Floor(0, 1600, 700), rng=random.Random(1), profile=profile)
    b.pos = (800.0, 700.0)
    b._next_walk = 1e9
    b._go(profile.idle_extra, 0.0)
    length = sum(profile.anims[profile.idle_extra][1])
    b._extra_until = length
    seen, t = [], 0.0
    while t < length + 6:
        t += 0.05
        b.tick(t, True)
        seen.append((t, b.state))
    assert all(s == profile.idle_extra for x, s in seen if x < length - 0.05)   # 게임이 와도(1초 뒤 구석 목표) 끝까지
    after = [s for x, s in seen if x >= length]
    assert after[0] in ("stand", "walk") and "walk" in after


@pytest.mark.parametrize("folder", ["다래", "아리아", "이안", "레나", "Starline"])
def test_every_grab_says_drag_line(folder):
    """사용자 11-28 '잡을 때마다 항상 나오게': 끌기 시작마다 drag_start(앞 말풍선·목소리 끊기) + 잡힘 대사 한 번 — 서 있을 때·말할 때."""
    profile = br.PROFILES[folder]
    for seed in range(20):
        b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(seed), profile=profile)
        b.pos = (300.0, 700.0)
        if seed % 2:
            b.talk(0.0, 20)
        b.press(0.1, 300, 600)
        events = b.move(0.2, 340, 560)
        assert events == [("drag_start",), ("say", "drag")], (seed, events)
        assert b.move(0.3, 360, 540) == []   # 끄는 동안 다시 안 나옴


def test_starline_march_last_call_bubble_matches_recording():
    """기획 11-29(사용자): 행진곡 막차 녹음은 '행진곡 끊겨도 난 모른다?' — 말풍선 글자를 녹음에 맞춤(녹음 파일은 그대로)."""
    from mabinogi_addon.ui import notifier
    second = notifier.DEFAULT_SOUNDS["march"][:-4] + "2.mp3"   # 막차 알림 파일 이름(second_sound_path와 같은 규칙)
    assert second == "행진곡 연장2.mp3"
    picker = ln.Picker(ln.read(ASSETS / "Starline" / "lines.json"))
    assert picker.alert(second).text == "행진곡 끊겨도 난 모른다?"
    assert (paths.resource_dir() / "sounds" / "장난스러운 남성" / second).is_file()   # 녹음은 그대로


@pytest.mark.parametrize("corner", [None, (120.0, 300.0)], ids=["새로 놓기", "예전 공중 구석"])
def test_game_in_out_never_walks_into_the_air(corner):
    """QA 11-30 보충 제보: 게임 중 높이 놓기 → 게임 밖 → 다시 게임 → 게임 밖 동안 펫은 늘 바닥(떨어지는 중 제외),
    공중 구석으로 걸어 올라가거나 거기서 걸어 내려오지 않음. 예전 공중 구석으로 만든 펫도 같음."""
    b = br.Brain(br.Floor(0, 1000, 700), corner=corner, rng=random.Random(2), profile=br.STARLINE)
    b.pos = (850.0, 700.0)
    t, bad = 0.0, []

    def run(seconds, front):
        nonlocal t
        end = t + seconds
        while t < end:
            t += 0.05
            b.tick(t, front)
            if b.state != "fall" and b.pos[1] != 700.0:
                bad.append((round(t, 2), b.state, b.pos))

    run(8, True)                       # ① 게임 — 구석에 앉음
    if corner is None:
        x, y = b.pos
        b.press(t, x, y - 100)
        b.move(t, 120, 200)
        b.release(t)                   # ② 끌어 높이 놓음 → 떨어져 바닥 구석
    run(15, False)                     # ③ 게임 밖
    run(10, True)                      # ④ 다시 게임
    run(10, False)                     # ⑤ 게임 밖
    assert bad == [], bad[:5]
