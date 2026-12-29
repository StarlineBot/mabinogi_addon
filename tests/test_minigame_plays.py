"""미니게임을 얼마나 했는지 저장(docs/minigame-spec.md 15-4절)."""
from __future__ import annotations

import io
import json
import zipfile

import pytest
from PySide6.QtCore import QRect

from mabinogi_addon import cloud_sync, config
from mabinogi_addon.minigame import plays
from mabinogi_addon.minigame.games import GAMES
from mabinogi_addon.minigame.light import LIGHT
from mabinogi_addon.ui.minigame_tab import MinigameTab
from test_minigame_window import play, solve, wait  # noqa: F401  (픽스처)

COVER = QRect(0, 0, 1000, 800)
ZERO = {"start": 0, "done": 0, "seconds": 0, "asked": 0}


@pytest.fixture
def game(play, tmp_path, monkeypatch):  # noqa: F811
    path = tmp_path / "config.json"
    real_read, real_write = config._read_local_config, config._write_local_config
    play.config_path, play.writes = path, []
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: (play.writes.append(1), real_write(data, path)))
    for key in GAMES:
        play.store.set_known(key)
    return play


def window(p):
    return p.light.window if p.light.rules is not None else p.window


def run(p, seconds):
    """창의 0.25초 확인을 그만큼."""
    for _ in range(round(seconds * 4)):
        p.now[0] += .25
        window(p).tick()


def begin(p, key, level=1):
    p.open(key, level)
    if key in GAMES:
        wait(p)
    window(p)._timer.stop()
    window(p).tick()


def finish(p):
    p.light._finish() if p.light.rules is not None else solve(p)


def got(key):
    return plays.load(key)


@pytest.mark.parametrize("key", [*GAMES, *LIGHT])
def test_start_time_and_done(game, key):
    begin(game, key)
    run(game, 20)
    assert not game.writes                    # 하는 동안엔 설정을 쓰지 않음
    finish(game)
    assert got(key) == {"start": 1, "done": 1, "seconds": 20, "asked": 0}
    game.writes.clear()                       # (퍼즐은 스티커 칸도 이때 저장)
    run(game, 30)                             # 완료 화면은 안 셈
    game.close()
    assert got(key) == {"start": 1, "done": 1, "seconds": 20, "asked": 0} and not game.writes
    begin(game, key)                          # 바로 닫아도 시작한 판
    game.close()
    assert got(key) == {"start": 2, "done": 1, "seconds": 20, "asked": 0}
    assert all(got(k) == ZERO for k in (*GAMES, *LIGHT) if k != key)


@pytest.mark.parametrize("key", ["num", "pairs"])
def test_request_is_counted_but_trial_is_not(game, key):
    for trial, want in ((True, ZERO), (False, {"start": 1, "done": 1, "seconds": 8, "asked": 1})):
        game.open_request(key, COVER, trial=trial)
        if key in GAMES:
            wait(game)
        window(game)._timer.stop()
        window(game).tick()
        run(game, 8)
        finish(game)
        game.close()
        assert got(key) == want


def test_companion_passes_the_trial_flag(game):
    """동행의 부탁 흐름이 시험인지 알려 줌."""
    from mabinogi_addon.ui import minigame_request as mr
    calls = []

    class Companion:
        window, request, talk = None, None, type("T", (), {"busy": staticmethod(lambda: False)})

        def talk_refresh(self):
            pass

    request = mr.MinigameRequest(game, Companion())
    request.companion.window = type("W", (), {"drop_buttons": lambda self: None})()
    request._monitor = lambda _w: COVER
    game.open_request = lambda key, cover, trial: calls.append(trial)
    for trial in (True, False):
        request.state, request.trial, request.game = "mark", trial, "num"
        request.answer("help")
    assert calls == [True, False]
    request._open, request.state = False, ""


def test_practice_is_not_counted(game):
    game.open_rule("num")
    game.practice()
    game.window._timer.stop()
    run(game, 30)
    game.close()
    assert got("num") == ZERO and not game.writes


def test_resume_is_the_same_play_and_time_is_not_doubled(game):
    begin(game, "num")
    run(game, 30)
    game.close()
    assert got("num") == {"start": 1, "done": 0, "seconds": 30, "asked": 0}
    begin(game, "num", None)
    assert game.time == 30
    run(game, 10)
    game.rule_again()                         # 규칙을 보고 와도 같은 판
    game.skip()
    run(game, 5)
    finish(game)
    game.close()
    assert got("num")["start"] == 1 and got("num")["done"] == 1
    assert got("num")["seconds"] == pytest.approx(45, abs=1)


def test_play_again_counts_anew(game):
    begin(game, "num")
    finish(game)
    game.new_board()
    wait(game)
    game.close()
    begin(game, "pop")
    finish(game)
    game.light.again()
    game.close()
    assert [got(k)["start"] for k in ("num", "pop")] == [2, 2] and [got(k)["done"] for k in ("num", "pop")] == [1, 1]


@pytest.mark.parametrize("key", ["fen", "pairs"])
def test_hidden_time_is_not_counted(game, key):
    begin(game, key)
    run(game, 10)
    game.front[0] = (False, False)
    run(game, 60)
    game.front[0] = (True, False)
    window(game).tick()
    run(game, 5)
    game.close()
    assert got(key)["seconds"] == pytest.approx(15, abs=1)


def test_switching_games_keeps_both(game):
    begin(game, "num")
    run(game, 12)
    begin(game, "sea")
    run(game, 7)
    game.shutdown()                           # 앱 종료
    assert got("num")["seconds"] == 12 and got("sea") == {"start": 1, "done": 0, "seconds": 7, "asked": 0}


def test_moves_do_not_write_config(game):
    begin(game, "num")
    for _ in range(4):
        game.hint()
    run(game, 10)
    assert not game.writes


def test_broken_values_read_as_zero(game):
    config.save_character(minigamePlays={"num": {"start": -3, "done": "2", "seconds": True, "asked": 1.5}, "fen": 7})
    assert got("num") == ZERO and got("fen") == ZERO
    begin(game, "num")
    game.close()
    assert got("num")["start"] == 1
    config.save_character(minigamePlays="x")
    assert got("num") == ZERO


def test_save_failure_does_not_stop_the_game(game, monkeypatch):
    def fail(*_a, **_k):
        raise OSError
    monkeypatch.setattr(config, "save_character", fail)
    begin(game, "pop")
    finish(game)
    game.close()
    assert game.ended == [("pop", True)]


@pytest.mark.parametrize("seconds, want", [(0, "1분 미만"), (59, "1분 미만"), (60, "1분"), (48 * 60 + 59, "48분"),
                                           (3600, "1시간"), (80 * 60, "1시간 20분")])
def test_length(seconds, want):
    assert plays.length(seconds) == want


def test_tab_line_updates_when_window_closes(game):
    tab = MinigameTab(game)
    assert all(p.plays.isHidden() for p in tab.pages.values())
    for key in ("num", "pop"):
        begin(game, key)
        run(game, 61)
        game.close()
        assert not tab.pages[key].plays.isHidden() and tab.pages[key].plays.text() == "1판 했어요 · 모두 1분"
    assert tab.pages["fen"].plays.isHidden()
    tab.deleteLater()


def test_value_is_in_both_uploads(game, tmp_path):
    begin(game, "num")
    run(game, 5)
    game.close()
    want = {"start": 1, "done": 0, "seconds": 5, "asked": 0}
    doc = json.loads(game.config_path.read_text(encoding="utf-8"))
    assert cloud_sync.strip_for_sync(doc)["character"]["minigamePlays"]["num"] == want
    blob, _digest = cloud_sync.build_guest_blob(game.config_path, tmp_path, resolution="1x1")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        docs = [json.loads(z.read(n)) for n in z.namelist() if n.endswith(".json")]
    assert any(d.get("character", {}).get("minigamePlays", {}).get("num") == want for d in docs if isinstance(d, dict))
