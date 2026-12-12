"""게임 상황 대사(기획 12-02 — docs/pet-game-awareness-spec.md 5절): 에린 19:00·07:00(12-12), 사라짐 경고 버프 빠짐, 체력·마나·스태미나 바 낮음.

에린 낮밤은 그 순간 한 번(같은 상황은 현실 2시간에 한 번, 서 있거나 돌아다닐 때만 — 보스 구석·끌림·말하는 중이면 건너뜀).
버프 빠짐은 사라짐 소리와 함께 '{buff} 빠졌어'(앞 두 이름을 '·'로, 30자 넘으면 첫 이름만). 바 낮음은 체력바 경고 소리가 실제로
나기 시작할 때 그 바 말풍선(목소리 팩과 무관). 펫이 꺼져 있으면 아무것도 안 함.
"""
from __future__ import annotations

import datetime
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config, paths
from mabinogi_addon.character import lines as ln
from mabinogi_addon.erinn_time import ERINN_OFFSET_SECONDS, KST_OFFSET

ASSETS = paths.resource_dir() / "characters"
CHARACTERS = ("Starline", "다래", "레나", "아리아", "이안", "시엘")
_WATCHER = __import__("types").SimpleNamespace(is_game_active=lambda: True, is_self_active=lambda: False)
NEW = ("erinn_night", "erinn_dawn", "buff_gone", "low_hp", "low_mp", "low_sta", "cooking")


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


def _epoch_at_erinn(hour: int, minute: int, base_day: int = 20000) -> float:
    """에린 hour:minute이 되는 현실 UTC 초(보정 포함) — 에린 1분 = 현실 1.5초."""
    real = (hour * 3600 + minute * 60) / 40 + 0.6   # 그 분 안쪽(에린 24초) — 현실 초 내림에도 그 분
    return base_day * 86400 - KST_OFFSET + real - ERINN_OFFSET_SECONDS


@pytest.fixture
def pet(app, cfg):
    from mabinogi_addon.ui import character_controller as cc

    config.save_voice_pack("조용한 여성")   # 다래
    config.save_character(pet=True)
    clock = [1000.0]
    ctrl = cc.CharacterController(clock=lambda: clock[0])
    ctrl.set_enabled(True)
    ctrl.start(datetime.datetime(2026, 12, 2, 13))
    ctrl.window._bubble = None
    said = []
    real_say = ctrl._say
    ctrl._say = lambda line: (said.append(line.text if line else None), real_say(line))
    ctrl.window.show()
    ctrl.window.brain.state = "stand"
    ctrl.window.brain._goal = "roam"
    yield ctrl, clock, said
    ctrl.shutdown()


def _erinn(ctrl, clock, hour, minute, dt=2.0):
    clock[0] += dt
    ctrl._wall = lambda: _epoch_at_erinn(hour, minute)
    ctrl.window._bubble = None
    ctrl.window.brain.state = "stand"     # 앞 대사의 말하기 그림이 끝난 뒤(실제로는 brain이 서 있기로 돌아옴)
    ctrl.check_erinn()


# ---- 대사 표 ------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", CHARACTERS)
def test_every_character_has_two_lines_per_new_situation(name):
    data = ln.read(ASSETS / name / "lines.json")
    for key in NEW:
        assert key in ln.SITUATIONS
        assert len(data.lines[key]) == 2, (name, key)
        assert all(0 < len(line.text) <= ln.MAX_CHARS for line in data.lines[key])
    assert all(ln.BUFF_SLOT in line.text for line in data.lines["buff_gone"])
    doc = (paths.resource_dir().parents[2] / "docs" / "characters" / f"{name}_대사.md").read_text(encoding="utf-8")
    assert all(f"({key})" in doc for key in NEW) and all(line.text in doc for key in NEW for line in data.lines[key])


@pytest.mark.parametrize("name", CHARACTERS)
def test_buff_gone_fits_with_longest_korean_buff_name(name):
    """한국어 기본 버프 이름 중 가장 긴 것(11자)으로 채워도 30자 안 — 두 개면 첫 이름만으로 줄어 30자 안."""
    from mabinogi_addon.catalog import DEFAULT_BUFF_NAMES
    from mabinogi_addon.ui.character_controller import fill_buff

    longest = max(DEFAULT_BUFF_NAMES.values(), key=len)
    for line in ln.read(ASSETS / name / "lines.json").lines["buff_gone"]:
        assert len(fill_buff(line, [longest]).text) <= ln.MAX_CHARS
        assert len(fill_buff(line, [longest, longest]).text) <= ln.MAX_CHARS


def test_fill_buff_one_two_and_long_names():
    from mabinogi_addon.ui.character_controller import fill_buff

    line = ln.Line("{buff} 빠졌어.")
    assert fill_buff(line, ["축복"]).text == "축복 빠졌어."
    assert fill_buff(line, ["축복", "방어", "보호"]).text == "축복·방어 빠졌어."          # 앞 두 개만
    long = "가" * 24
    assert fill_buff(line, [long, "방어"]).text == f"{long} 빠졌어."                   # 둘이면 30자 넘음 → 첫 이름만
    assert fill_buff(line, []) is None and fill_buff(None, ["축복"]) is None


@pytest.mark.parametrize("name", CHARACTERS)
def test_buff_gone_never_shows_code_names_and_fits(name):
    """QA 12-02 반려: 한글 이름 없는 기본 버프(flame_of_resurrection 등)는 '버프'로 — 하나·둘·한글과 섞임·긴 한글 이름 모두 한글만·30자 안."""
    from mabinogi_addon.ui.character_controller import BUFF_FALLBACK, fill_buff

    for line in ln.read(ASSETS / name / "lines.json").lines["buff_gone"]:
        cases = {
            "하나": ([None], BUFF_FALLBACK),
            "둘": ([None, None], BUFF_FALLBACK),
            "한글 먼저": ([None, "축복"], "축복"),
            "둘 다 한글": (["축복", "방어"], "축복·방어"),
            "긴 한글": (["가" * 40], BUFF_FALLBACK),
        }
        for label, (names, want) in cases.items():
            text = fill_buff(line, names).text
            assert text == line.text.replace(ln.BUFF_SLOT, want), (label, text)
            assert len(text) <= ln.MAX_CHARS and not any("a" <= c.lower() <= "z" for c in text), (label, text)


def test_bubble_name_uses_user_or_korean_names_only(app, cfg):
    from types import SimpleNamespace

    from mabinogi_addon.ui.buff_tab import BuffTab

    tab = BuffTab()
    try:
        tab._catalog = {"flame_of_resurrection": SimpleNamespace(name="flame_of_resurrection"),
                        "magic_speed": SimpleNamespace(name="마법 시전 속도 증가"),
                        "cat": SimpleNamespace(name="cat")}
        tab._settings = {"flame_of_resurrection": SimpleNamespace(name="flame_of_resurrection"),
                         "magic_speed": SimpleNamespace(name=""),
                         "cat": SimpleNamespace(name="냥이 버프")}
        assert tab.bubble_name("flame_of_resurrection") is None          # 영어 코드명 → 안 씀('버프'로)
        assert tab.bubble_name("magic_speed") == "마법 시전 속도 증가"      # 한글 기본 이름
        assert tab.bubble_name("cat") == "냥이 버프"                       # 사용자가 붙인 이름
        tab._settings["cat"].name = "-"                                    # 미설정 표시
        assert tab.bubble_name("cat") is None and tab.bubble_name("없는") is None
    finally:
        tab.close()


# ---- 에린 낮밤 ----------------------------------------------------------------------------------
def test_erinn_epoch_helper_matches_module():
    from mabinogi_addon.erinn_time import erinn_hm
    assert erinn_hm(_epoch_at_erinn(18, 59)) == (18, 59) and erinn_hm(_epoch_at_erinn(19, 0)) == (19, 0)


def test_erinn_night_at_1900_once_and_dawn_at_0700(pet):
    """에린 밤 19:00·아침 07:00(사용자 12-12 — 전엔 18·6)."""
    ctrl, clock, said = pet
    _erinn(ctrl, clock, 17, 58)                  # 처음 확인 — 켜자마자는 말하지 않음
    _erinn(ctrl, clock, 18, 59)
    assert said == []
    _erinn(ctrl, clock, 19, 0)
    night = {line.text for line in ctrl.picker().data.lines["erinn_night"]}
    assert len(said) == 1 and said[0] in night
    _erinn(ctrl, clock, 19, 1)
    _erinn(ctrl, clock, 23, 0)
    assert len(said) == 1                        # 밤 동안 다시 안 함
    _erinn(ctrl, clock, 6, 59)
    _erinn(ctrl, clock, 7, 0)
    dawn = {line.text for line in ctrl.picker().data.lines["erinn_dawn"]}
    assert len(said) == 2 and said[1] in dawn


def test_erinn_same_situation_only_once_per_two_real_hours(pet):
    ctrl, clock, said = pet
    _erinn(ctrl, clock, 18, 59)
    _erinn(ctrl, clock, 19, 0)
    _erinn(ctrl, clock, 7, 0, dt=600)
    _erinn(ctrl, clock, 19, 0, dt=36 * 60)       # 다음 에린 밤(현실 36분 뒤) — 2시간 안이라 건너뜀
    assert [s in {line.text for line in ctrl.picker().data.lines["erinn_night"]} for s in said] == [True, False]
    _erinn(ctrl, clock, 7, 0, dt=600)
    _erinn(ctrl, clock, 19, 0, dt=2 * 3600)      # 2시간 지남 → 다시
    assert len(said) == 3 and said[2] in {line.text for line in ctrl.picker().data.lines["erinn_night"]}


@pytest.mark.parametrize("how", ["boss_corner", "dragging", "talking", "sitting", "hidden"])
def test_erinn_skipped_not_deferred_when_busy(pet, how):
    ctrl, clock, said = pet
    brain = ctrl.window.brain
    _erinn(ctrl, clock, 18, 59)
    if how == "boss_corner":
        brain._goal = "corner"
    elif how == "dragging":
        brain._dragging = True
    elif how == "sitting":
        brain.state = "sit_loop" if "sit_loop" in brain.profile.sitting else brain.profile.sitting[0]
    elif how == "hidden":
        ctrl.window.hide()
    clock[0] += 2
    ctrl._wall = lambda: _epoch_at_erinn(19, 0)
    if how == "talking":
        ctrl.window.say("앞 대사")
        said.clear()
    else:
        ctrl.window._bubble = None
    ctrl.check_erinn()
    assert said == []
    brain._goal, brain._dragging, brain.state = "roam", False, "stand"   # 바로 뒤 한가해져도 미루지 않음(건너뜀)
    ctrl.window.show()
    _erinn(ctrl, clock, 19, 1)
    assert said == []


def test_erinn_nothing_when_pet_off(app, cfg):
    from mabinogi_addon.ui import character_controller as cc

    config.save_voice_pack("조용한 여성")
    config.save_character(pet=False)
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    ctrl.start(datetime.datetime(2026, 12, 2, 13))
    try:
        assert ctrl.window is None
        ctrl._wall = lambda: _epoch_at_erinn(18, 59)
        ctrl.check_erinn()
        ctrl._wall = lambda: _epoch_at_erinn(19, 0)
        ctrl.check_erinn()                    # 창 없음 — 오류 없이 아무것도 안 함
        ctrl.buff_gone(["축복"])
        from mabinogi_addon.ui import notifier
        notifier._announce("low_hp", paths.resource_dir() / "sounds" / "체력바 경고.mp3")
    finally:
        ctrl.shutdown()


# ---- 버프 빠짐 -----------------------------------------------------------------------------------
def test_buff_gone_bubble_with_name_and_sitting_keeps_frame(pet):
    ctrl, clock, said = pet
    ctrl.buff_gone(["축복"])
    assert len(said) == 1 and "축복" in said[0] and "{buff}" not in said[0]
    assert ctrl.window.bubble() == said[0]
    brain = ctrl.window.brain
    sit = brain.profile.sitting[0]
    brain.state = sit
    ctrl.window._bubble = None
    ctrl.buff_gone(["축복", "방어"])
    assert "축복·방어" in said[1] and brain.state == sit        # 앉아 있으면 그림 그대로, 말풍선만


def test_buff_controller_calls_on_gone_with_confirmed_ids_once_with_sound(monkeypatch):
    """사라짐 확정 → 소리 한 번 + on_gone(확정 id 목록) 한 번(main_window가 표시 이름으로 바꿔 캐릭터에 넘김)."""
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "src/mabinogi_addon/ui/buff_controller.py").read_text(encoding="utf-8")
    block = source.split("if just_confirmed and not self._paused:", 1)[1].split("self._items =", 1)[0]
    assert block.index("play_warn_gone_sound()") < block.index("self.on_gone(list(just_confirmed))")
    main = (Path(__file__).resolve().parents[1] / "src/mabinogi_addon/ui/main_window.py").read_text(encoding="utf-8")
    assert "self.buff_controller.on_gone = lambda ids: self.character_tools.buff_gone(" in main
    assert "[self.buff_tab.bubble_name(bid) for bid in ids]" in main


# ---- 바 낮음 ------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["low_hp", "low_mp", "low_sta"])
def test_low_bar_sound_start_shows_that_bar_line(pet, key):
    from mabinogi_addon.ui import notifier

    ctrl, clock, said = pet
    notifier._announce(key, paths.resource_dir() / "sounds" / "체력바 경고.mp3")   # 기본 녹음(목소리 팩 아님)
    lines = {line.text for line in ctrl.picker().data.lines[key]}
    assert len(said) == 1 and said[0] in lines


def test_low_bar_with_character_voice_pack_keeps_recording_sentence(pet):
    """그 캐릭터 녹음(팩 파일)으로 울리면 녹음과 같은 문장(기존 연장 알림 그대로), 녹음 문장이 없을 때만 바 대사."""
    from mabinogi_addon.ui import notifier

    ctrl, clock, said = pet
    sounds = paths.resource_dir() / "sounds" / "조용한 여성"
    alert = ctrl.picker().data.alerts.get("체력바 경고.mp3")
    notifier._announce("low_mp", sounds / "체력바 경고.mp3")
    if alert:
        assert said == [] and ctrl.window.bubble() in alert
    else:
        assert len(said) == 1 and said[0] in {line.text for line in ctrl.picker().data.lines["low_mp"]}


def test_stat_bars_fire_once_until_recovery_with_bar_key(app, cfg, monkeypatch):
    """바가 낮아지면 그 바 id(low_mp)로 한 번, 회복 전엔 다시 안 울림, 회복 뒤 다시 — 지금 체력바 경고 규칙 그대로."""
    from types import SimpleNamespace

    from mabinogi_addon.ui import stat_bars_tab as sb

    tab = sb.StatBarsTab(_WATCHER)
    tab._timer.stop()
    played = []
    monkeypatch.setattr(tab, "_play_alert_sound", lambda sid="hp": played.append(sid))
    tab._alert_sound_on = True
    tab._paused = False
    tab._boss_present_fn = None
    for sid in ("hp", "mp", "sta"):
        tab._bars_cfg[sid]["alert"].update(on=True, pct=30)
    monkeypatch.setattr(sb, "_complete_readings", lambda r: True)
    monkeypatch.setattr(tab, "_update_visual_alerts", lambda *a: None)

    def read(mp, t):
        tab._check_alerts({"hp": SimpleNamespace(ratio=0.9), "mp": SimpleNamespace(ratio=mp),
                           "sta": SimpleNamespace(ratio=0.9)}, t)

    t = 0.0
    for _ in range(20):
        t += 0.5
        read(0.1, t)
    assert played == ["mp"]
    read(0.9, t + 1)                            # 회복 → 재무장
    for _ in range(20):
        t += 0.5
        read(0.1, t + 2)
    assert played == ["mp", "mp"]
    tab.shutdown()
    tab.close()


def test_stat_bars_alert_player_keys_per_bar(app, cfg, monkeypatch):
    from mabinogi_addon.ui import notifier
    from mabinogi_addon.ui import stat_bars_tab as sb

    keys = []

    class Fake:
        def __init__(self, sounds, *a, **k):
            keys.extend(sounds)

        def play(self, key):
            keys.append(("play", key))
            return True

    monkeypatch.setattr(notifier, "SoundNotifier", Fake)
    tab = sb.StatBarsTab(_WATCHER)
    tab._timer.stop()
    tab._play_alert_sound("sta")
    assert keys == ["low_hp", "low_mp", "low_sta", ("play", "low_sta")]
    tab.shutdown()
    tab.close()


# ---- 요리(기획 12-03 — 7절) ---------------------------------------------------------------------
def test_cooking_opened_says_once_per_ten_minutes(pet):
    from mabinogi_addon.ui import character_controller as cc

    ctrl, clock, said = pet
    lines = {line.text for line in ctrl.picker().data.lines["cooking"]}
    ctrl.cooking()
    assert len(said) == 1 and said[0] in lines
    for _ in range(3):                                   # 요리를 연달아 — 창이 여러 번 열려도 10분 안엔 없음
        clock[0] += 120
        ctrl.window._bubble = None
        ctrl.cooking()
    assert len(said) == 1
    clock[0] += cc.COOKING_GAP
    ctrl.window._bubble = None
    ctrl.cooking()
    assert len(said) == 2 and said[1] in lines


@pytest.mark.parametrize("how", ["dragging", "talking", "hidden"])
def test_cooking_skipped_not_deferred_when_busy(pet, how):
    ctrl, clock, said = pet
    if how == "dragging":
        ctrl.window.brain._dragging = True
    elif how == "talking":
        ctrl.window.say("앞 대사")
        said.clear()
    else:
        ctrl.window.hide()
    ctrl.cooking()
    assert said == []
    ctrl.window.brain._dragging = False                  # 건너뛴 건 10분 제한에도 안 셈 — 다음 열림엔 말함
    ctrl.window._bubble = None
    ctrl.window.show()
    ctrl.cooking()
    assert len(said) == 1


def test_cooking_while_sitting_keeps_frame(pet):
    ctrl, clock, said = pet
    brain = ctrl.window.brain
    sit = brain.profile.sitting[0]
    brain.state = sit
    ctrl.cooking()
    assert len(said) == 1 and brain.state == sit and ctrl.window.bubble() == said[0]


def test_cooking_tab_emits_only_when_window_becomes_found(app, cfg):
    """자동 찾기 결과가 '닫힘/찾기 전 → 찾음'으로 바뀌는 순간만 신호. 찾음이 이어지면 없음, 닫혔다 다시 찾으면 또."""
    from mabinogi_addon.detect.cooking_window import State
    from mabinogi_addon.ui.cooking_tab import CookingTab

    tab = CookingTab()
    got = []
    tab.cooking_opened.connect(lambda: got.append(True))
    try:
        found = State("found", (10, 10, 245, 10))
        tab._apply_auto(found)
        tab._apply_auto(found)
        assert len(got) == 1
        tab._apply_auto(State("closed"))
        tab._apply_auto(found)
        assert len(got) == 2
        tab._apply_auto(None, reset=True)                 # 바 끄기/켜기 — 찾기 전(manual)
        tab._apply_auto(found)
        assert len(got) == 3
    finally:
        tab.autofind.shutdown()
        tab.close()


def test_cooking_only_runs_with_bar_on_and_is_wired(app, cfg):
    """자동 찾기는 요리 바를 켜고 요리를 골랐을 때만 돎 → 꺼진 사람에겐 사건이 없음. main_window가 캐릭터에 연결."""
    from pathlib import Path

    from mabinogi_addon.ui.cooking_tab import CookingTab

    tab = CookingTab()
    runs = []
    tab.autofind.tick = lambda run: runs.append(run)
    tab._watcher = __import__("types").SimpleNamespace(is_game_active=lambda: True, is_self_active=lambda: False)
    try:
        tab._overlay_on = False
        tab._auto_tick()
        assert runs == [False]
    finally:
        tab.autofind.shutdown()
        tab.close()
    main = (Path(__file__).resolve().parents[1] / "src/mabinogi_addon/ui/main_window.py").read_text(encoding="utf-8")
    assert "self.cooking_tab.cooking_opened.connect(self.character_tools.cooking)" in main


def test_cooking_nothing_when_pet_off(app, cfg):
    from mabinogi_addon.ui import character_controller as cc

    config.save_voice_pack("조용한 여성")
    config.save_character(pet=False)
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    ctrl.start(datetime.datetime(2026, 12, 3, 13))
    try:
        assert ctrl.window is None
        ctrl.cooking()
        assert ctrl._cooking_said is None
    finally:
        ctrl.shutdown()
