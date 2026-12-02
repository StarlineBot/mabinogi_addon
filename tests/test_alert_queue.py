"""알림 소리 줄 세우기(QA 12-02 — 사용자 '대사가 겹칠 때 우르르 나오면서…' → '줄 세우기가 나을 듯').

기능마다 따로 있는 알림 재생기가 같은 순간 울려도 하나 끝나면 다음 것, 말풍선(_announce)은 실제 재생을 시작할 때,
5초 넘게 기다린 것은 버림, 같은 파일은 하나만, 미리듣기는 줄 밖에서 바로.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from mabinogi_addon.ui import notifier as nt


class FakePlayer:
    def __init__(self, log, name):
        self.log, self.name, self.playing = log, name, False

    def setSource(self, url):
        self.source = url.toLocalFile()

    def setPosition(self, _pos):
        pass

    def play(self):
        self.playing = True
        self.log.append(("play", self.name, os.path.basename(self.source)))

    def stop(self):
        self.playing = False


@pytest.fixture
def env(tmp_path, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(nt, "_now", lambda: clock[0])
    monkeypatch.setattr(nt, "_queue", [])
    monkeypatch.setattr(nt, "_busy", None)
    monkeypatch.setattr(nt, "_sync_default_device", lambda audio: None)
    log = []
    monkeypatch.setattr(nt, "_play_listeners", [lambda bid, path: log.append(("say", bid))])

    def make(name, *ids):
        files = {}
        for bid in ids:
            f = tmp_path / f"{name}-{bid}.mp3"
            f.write_bytes(b"x")
            files[bid] = f
        n = nt.SoundNotifier.__new__(nt.SoundNotifier)
        n._sounds, n._loaded, n._audio, n._queued = files, None, None, True
        n._player = FakePlayer(log, name)
        return n
    return make, log, clock


def _end(n):
    n._player.playing = False
    nt._finished(n)


def test_three_at_once_play_in_turn_with_bubble_on_start(env):
    make, log, _clock = env
    buff, boss, tuarim = make("buff", "a"), make("boss", "pre"), make("tuarim", "t")
    assert buff.play("a") and boss.play("pre") and tuarim.play("t")
    assert log == [("play", "buff", "buff-a.mp3"), ("say", "a")]          # 하나만 재생, 나머지는 줄
    assert nt.alert_playing()
    _end(buff)
    assert log[-2:] == [("play", "boss", "boss-pre.mp3"), ("say", "pre")]
    _end(boss)
    assert log[-2:] == [("play", "tuarim", "tuarim-t.mp3"), ("say", "t")]
    _end(tuarim)
    assert nt._busy is None and not nt._queue


def test_waited_over_five_seconds_is_dropped(env):
    make, log, clock = env
    first, late = make("buff", "a"), make("boss", "pre")
    first.play("a")
    late.play("pre")
    clock[0] += nt.QUEUE_MAX_WAIT + 0.5
    _end(first)
    assert [e for e in log if e[0] == "play"] == [("play", "buff", "buff-a.mp3")]   # 늦은 알림은 버림
    assert not nt._queue


def test_same_file_queued_once(env):
    make, log, _clock = env
    playing, other = make("buff", "a"), make("buff2", "b")
    playing.play("a")
    other.play("b")
    other.play("b")
    other.play("b")
    assert len(nt._queue) == 1
    _end(playing)
    _end(other)
    assert [e[1:] for e in log if e[0] == "play"] == [("buff", "buff-a.mp3"), ("buff2", "buff2-b.mp3")]


def test_preview_plays_right_away_outside_queue(env):
    make, log, _clock = env
    alert, preview = make("buff", "a"), make("preview", "preview")
    alert.play("a")
    assert preview.play("preview")
    assert [e for e in log if e[0] == "play"][-1] == ("play", "preview", "preview-preview.mp3")
    assert ("say", "preview") not in log and nt._busy is alert            # 미리듣기는 알림 아님(말풍선 없음)·줄을 차지하지 않음


def test_stuck_player_is_skipped_after_limit_and_stop_clears_own_items(env):
    make, log, clock = env
    stuck, next_one, gone = make("buff", "a"), make("boss", "pre"), make("party", "p")
    stuck.play("a")
    gone.play("p")
    gone.stop()
    assert all(item[0] is not gone for item in nt._queue)
    next_one.play("pre")
    clock[0] += nt.QUEUE_STUCK + 0.1
    next_one._sounds["pre2"] = next_one._sounds["pre"].with_name("boss-pre2.mp3")
    next_one._sounds["pre2"].write_bytes(b"x")
    next_one.play("pre2")
    assert ("play", "boss", "boss-pre.mp3") not in log   # 15.1초 기다린 pre는 버리고 방금 넣은 pre2
    assert log[-2:] == [("play", "boss", "boss-pre2.mp3"), ("say", "pre2")]
