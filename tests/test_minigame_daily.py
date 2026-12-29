"""저절로 뜨는 동행의 부탁(docs/minigame-spec.md 15-3절) — 때·하루 한 번·고르기·호감도·끄기."""
from __future__ import annotations

import random

import pytest

from mabinogi_addon import config
from mabinogi_addon.character import roster
from mabinogi_addon.character.affinity import Affinity
from mabinogi_addon.minigame.daily import Day, Quiet, pick
from mabinogi_addon.minigame.games import GAMES
from mabinogi_addon.minigame.light import LIGHT
from mabinogi_addon.minigame.requests import SAYS, say_for
from mabinogi_addon.ui.minigame_request import MinigameRequest
from test_minigame_request import ask, choose, press, quiet, trial  # noqa: F401  (픽스처)
from test_autofind_default_window import make_window  # noqa: F401  (픽스처)
from test_minigame_window import play, solve, wait  # noqa: F401  (픽스처)

DAY1, DAY2 = "2026-12-29", "2026-12-30"


class Watcher:
    front = True

    def is_game_active(self):
        return self.front

    def visible_game_rects(self):
        return []


@pytest.fixture
def daily(trial, monkeypatch):  # noqa: F811
    """게임이 앞, 보스 체력바는 읽지만 안 보임, 오늘 함께 30분."""
    from mabinogi_addon.ui import character_controller as cc
    r = trial
    r.today = [DAY1]
    monkeypatch.setattr(cc, "today", lambda *_a: r.today[0])
    r.pet._watcher, r.boss = Watcher(), [False]
    r.pet._boss_life = lambda: (r.boss[0], None)
    r.pet._boss_timer.stop()
    minutes(r, 30)
    return r


def minutes(r, n):
    r.pet.affinity.day, r.pet.affinity.game_minutes = r.today[0], n


def run(r, seconds):
    """0.5초마다 확인하는 타이머를 그만큼."""
    for _ in range(round(seconds * 2)):
        r.clock[0] += 0.5
        r.pet.check_boss_kill()


def up(r):
    return r.state == "mark" and r.pet.window.mark() == "offer"


def saved():
    return config.load_minigame_ask_day()


def press_mark(r):
    r.pet.window.hush()
    r.pet.window.grab()
    press(r.pet, r.pet.window._mark_rect.center())
    r.pet.window.grab()


def again(r):
    """앱을 다시 켬 — 저장만 남음."""
    r.play.finished.disconnect(r._finished)
    r.state = ""
    new = MinigameRequest(r.play, r.pet)
    new.pet, new.clock, new.today, new.boss = r.pet, r.clock, r.today, r.boss
    r.pet._refresh_quest()
    return new


# ---- 때 ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("n, want", [(29, False), (30, True)])
def test_after_thirty_minutes_together(daily, n, want):
    minutes(daily, n)
    run(daily, 200)
    assert up(daily) is want and daily.pet.window.bubble() is None and bool(saved()) is want   # 말 없이 !만


def test_yesterdays_minutes_do_not_count(daily):
    daily.today[0] = DAY2
    run(daily, 200)
    assert not up(daily)


def test_boss_bar_must_be_gone_over_three_minutes(daily):
    daily.boss[0] = True
    run(daily, 600)
    assert not up(daily)
    daily.boss[0] = False
    run(daily, 170)
    daily.boss[0] = True      # 다시 보이면 처음부터
    run(daily, 1)
    daily.boss[0] = False
    run(daily, 179)
    assert not up(daily)
    run(daily, 3)
    assert up(daily)
    daily.boss[0] = True      # 이미 뜬 !는 그대로
    run(daily, 5)
    assert up(daily)


def test_unread_boss_bar_only_needs_minutes(daily):
    daily.boss[0] = None
    run(daily, 1)
    assert up(daily)


def test_stopped_reading_mid_fight_still_waits():
    q = Quiet()
    assert q.step(True, None, 0.0)
    assert not q.step(True, True, 1.0) and not q.step(True, None, 2.0)


def test_not_while_game_is_behind(daily):
    daily.pet._watcher.front = False
    run(daily, 400)
    assert not up(daily)
    daily.pet._watcher.front = True    # 뒤에 있던 시간은 못 본 시간이라 안 셈
    run(daily, 170)
    assert not up(daily)
    run(daily, 12)
    assert up(daily)


@pytest.mark.parametrize("mark", ["offer", "progress", "done"])
def test_affinity_quest_marks_come_first(daily, mark):
    daily.pet.quest_state = lambda: mark
    run(daily, 200)
    assert daily.state == "" and not saved()
    daily.pet.quest_state = lambda: None   # 그날 안에 비면 뜸
    run(daily, 1)
    assert up(daily)
    daily.pet.quest_state = lambda: mark   # 떠 있는 동안 생기면 비켰다가
    daily.pet._refresh_quest()
    assert daily.pet.window.mark() == mark and not daily.active()
    daily.pet.quest_state = lambda: None   # 다시
    daily.pet._refresh_quest()
    assert up(daily)


def test_not_over_a_board_opened_in_the_tab(daily):
    daily.play.open("pop")
    run(daily, 200)
    assert daily.state == ""
    daily.play.close()
    run(daily, 1)
    assert up(daily)


# ---- 하루 한 번 ------------------------------------------------------------------------------------
@pytest.mark.parametrize("end", ["skip", "x", "solved"])
def test_once_a_day(daily, end):
    run(daily, 200)
    press_mark(daily)
    assert daily.pet.window.bubble() == SAYS["아리아"].ask[daily.game]
    if end == "skip":
        choose(daily, "skip")
    else:
        choose(daily, "help")
        assert saved()["state"] == "done"        # 연 채 앱이 꺼져도 그날은 끝
        daily.play.light._solved = end == "solved"
        daily.play.close()
    assert daily.state == "" and saved()["state"] == "done"
    run(daily, 400)
    assert daily.state == "" and saved()["count"] == 1
    r = again(daily)                             # 앱을 다시 켜도
    run(r, 400)
    assert r.state == ""
    r.today[0] = DAY2                            # 다음 날
    minutes(r, 30)
    run(r, 1)
    assert up(r) and saved()["count"] == 2 and saved()["day"] == DAY2


def test_later_stays_until_the_day_ends(daily):
    run(daily, 200)
    press_mark(daily)
    choose(daily, "later")
    assert up(daily) and saved()["state"] == "up"
    game = daily.game
    r = again(daily)
    run(r, 1)
    assert up(r) and r.game == game and saved()["count"] == 1   # 떠 있던 !는 같은 게임으로
    r.today[0] = DAY2
    run(r, 1)
    assert r.state == "" and r.pet.window.mark() is None         # 말없이 사라지고
    minutes(r, 30)
    run(r, 200)
    assert up(r) and r.game != game and saved()["count"] == 2    # 새 날의 조건을 다시


def test_day_change_removes_open_bubble(daily):
    run(daily, 200)
    press_mark(daily)
    daily.today[0] = DAY2
    run(daily, 1)
    assert daily.state == "" and not daily.pet.window.asking() and daily.pet.window.bubble() is None


def test_other_pc_already_did_it_today(daily):
    config.save_character(minigameAskDay={"day": DAY1, "state": "done", "game": "pop", "count": 5, "last": "pop"})
    run(daily, 200)
    assert daily.state == "" and saved()["count"] == 5


def test_new_companion_takes_over_and_pet_off_hides(daily):
    run(daily, 200)
    game = daily.game
    daily.pet.character = roster.by_pack("조용한 여성")
    daily.pet.affinity = daily.pet._load_affinity()
    daily.pet.sync_window()
    quiet(daily.pet)
    run(daily, 1)
    assert up(daily) and daily.game == game and daily._who == roster.folder(daily.pet.character)
    config.save_character(pet=False)
    daily.pet.sync_window()
    run(daily, 5)
    assert daily.state == ""
    config.save_character(pet=True)
    daily.pet.sync_window()
    quiet(daily.pet)
    run(daily, 1)
    assert up(daily) and daily.game == game and saved()["count"] == 1


def test_switch_off_removes_mark_at_once(daily):
    run(daily, 200)
    press_mark(daily)
    daily.set_on(False)
    assert daily.state == "" and daily.pet.window.mark() is None and not daily.pet.window.asking()
    run(daily, 400)
    assert daily.state == ""
    daily.start("num")          # 시험은 스위치와 상관없음
    assert up(daily) and daily.trial


def test_switch_in_companion_tab(make_window):  # noqa: F811
    w = make_window()
    tab, request = w.character_tab, w.minigame_request
    assert tab.ask_switch.isChecked() and request.on
    tab.ask_switch.setChecked(False)
    assert not request.on and config.load_minigame_ask() is False
    tab.ask_switch.setChecked(True)
    assert request.on and config.load_minigame_ask() is True


# ---- 고르기 --------------------------------------------------------------------------------------
@pytest.mark.parametrize("seed", range(20))
def test_first_three_light_then_every_fourth_puzzle(seed):
    rng, day, seen = random.Random(seed), Day(), []
    for i in range(24):
        seen.append(day.rise(f"d{i}", rng))
        day = Day.load(day.to_dict())
    assert all(g in LIGHT for g in seen[:3])
    assert [i + 1 for i, g in enumerate(seen) if g in GAMES] == [4, 8, 12, 16, 20, 24]
    assert all(a != b for a, b in zip(seen, seen[1:]))


def test_every_game_can_come():
    rng = random.Random(1)
    assert {pick(n, "", rng) for n in range(1, 200)} == {*GAMES, *LIGHT}


@pytest.mark.parametrize("raw", [None, [], {"count": -1, "state": "up", "game": "없음"}, {"day": 3, "count": True, "state": 1}])
def test_broken_save_starts_fresh(raw):
    assert Day.load(raw).count == 0 and Day.load(raw).state == ""


# ---- 호감도 --------------------------------------------------------------------------------------
def finish(r, solved=True):
    press_mark(r)
    choose(r, "help")
    r.play.light._solved = solved
    r.play.close()


def test_reward_ignores_daily_cap_and_is_not_counted(daily):
    a = daily.pet.affinity
    a.value, a.gained = 10, a.rules.daily_cap
    run(daily, 200)
    finish(daily)
    assert a.value == 13 and a.gained == a.rules.daily_cap
    assert config.load_affinity(daily.pet.character.key)["value"] == 13
    assert daily.pet.window.bubble() == say_for("아리아", daily.game).thanks
    daily.play.open("pop")       # 그 뒤 탭에서 하는 것은 안 오름
    daily.play.light._solved = True
    daily.play.close()
    assert a.value == 13


def test_no_reward_when_closed(daily):
    before = daily.pet.affinity.value
    run(daily, 200)
    finish(daily, solved=False)
    assert daily.pet.affinity.value == before


@pytest.mark.parametrize("value, want", [(22, 24), (24, 24), (20, 23)])
def test_reward_stops_at_stage_end(value, want):
    a = Affinity(value=value)
    a.reward(3)
    assert a.value == want and a.gained == 0


def test_solved_puzzle_counts_even_if_app_quits_on_the_clear_screen(daily):
    daily.pet.affinity.value = 10
    config.save_character(minigameAskDay={"day": DAY1, "state": "up", "game": "num", "count": 4, "last": "num"})
    daily.play.store.set_known("num")
    r = again(daily)
    run(r, 1)
    press_mark(r)
    choose(r, "help")
    wait(r.play)
    assert r.play.level == 0
    solve(r.play)
    r.shutdown()
    assert config.load_affinity(r.pet.character.key)["value"] == 13


def test_stage_up_line_waits_for_thanks(daily, monkeypatch):
    pet = daily.pet
    a = pet.affinity
    a.cleared = a.stages.index(50)
    a.value = 73
    pet._stage = pet._current_stage()
    run(daily, 200)
    said = []
    monkeypatch.setattr(pet, "_check_stage", lambda: said.append(daily.clock[0]))
    finish(daily)
    assert a.value == 76 and a.stage == 75 and not said
    assert pet.window.bubble() == say_for("아리아", daily.game).thanks
    run(daily, 30)
    assert len(said) == 1


# ---- 시험과 함께 ----------------------------------------------------------------------------------
def test_trial_first_then_mark_returns_untouched(daily):
    run(daily, 200)
    before, game, value = saved(), daily.game, daily.pet.affinity.value
    ask(daily, "pairs" if game != "pairs" else "pop")
    assert daily.trial
    choose(daily, "help")
    daily.play.light._solved = True
    daily.play.close()
    assert daily.pet.affinity.value == value and saved() == before
    run(daily, 1)
    assert up(daily) and not daily.trial and daily.game == game


def test_opening_over_a_tab_board_keeps_the_request(daily):
    """탭에서 연 판이 떠 있을 때 부탁을 받아도, 닫히는 판을 부탁이 끝난 것으로 알지 않음."""
    run(daily, 200)
    daily.play.store.set_known("num")
    daily.play.open("num", 0)
    press_mark(daily)
    choose(daily, "help")
    assert daily.state == "play" and daily.play.light.rules is not None and daily.play.view == ""
