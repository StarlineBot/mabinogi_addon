"""대화·컷신 중 단축바·체력바·도르카 숨기기(docs/letterbox-hide-spec.md, 사용자 12-20 — 제작자 전용 먼저, 기본 켬)."""
from __future__ import annotations

import os
from concurrent.futures import Future
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest

from mabinogi_addon import config, feature_access
from mabinogi_addon.detect import cooking_window as cw
from mabinogi_addon.image_io import imread
from mabinogi_addon.ui import letterbox_hide as lh
from test_cooking_autofind import COOKING, SHRUNK, SIGNAL_NOT_COOKING
from test_navigation import window

DATA = Path(__file__).parent / "data"


@pytest.fixture(autouse=True)
def _reset_hidden():
    lh._set_hidden(False)
    yield
    lh._set_hidden(False)


def _ratio(frame):
    """letterbox 측정값(아래 띠 전체, 좌우 각 20%, 위 띠 segmax, 아래 띠 segmax) — 앱과 같은 lh.read 경로."""
    h, w = frame.shape[:2]
    return lh.read(lambda x, y, bw, bh: frame[y:y + bh, x:x + bw], w, h)


# 화면 아래가 검게 가려지는데 요리창은 아닌 화면 — 숨김(대화·크래프트·은행/경매 창, 사용자 스샷)
NPC = {"스크린샷 2026-12-20 130707.png": "NPC 대화창(띠 가운데 덮음 — 전체 0.60·좌우 1.00)",
       "스크린샷 2026-12-20 164149.png": "NPC 대화창(포트레이트, 전체 0.60·좌우 1.00)",
       "스크린샷 2026-12-20 130715.png": "은행/경매 창(전체 1.00)",
       "스크린샷 2026-12-20 195734.png": "NPC 대화 + 인벤토리가 아래 띠를 덮음(전체 0.64·좌우 0.24 — 위·아래 칸 1.00)",
       "스크린샷 2026-12-20 195801.png": "NPC 대화 + 인벤토리 여러 개(전체 0.37·좌우 0.57 — 위·아래 칸 1.00)"}
HIDES = set(SIGNAL_NOT_COOKING) | set(NPC)


def _steps(ratio, n=3):
    gate = lh.Gate()
    return [gate.step(ratio) for _ in range(n)]


@pytest.mark.parametrize("name", sorted(COOKING))
def test_cooking_screens_hide_on_second_check(name):
    ratio = _ratio(imread(DATA / name))
    assert lh.is_signal(ratio)
    assert _steps(ratio) == [False, True, True]  # 두 번 연속(약 1초)부터 숨김


def test_screens_without_bottom_black_band_never_hide():
    """요리창 없는 tests/data 화면 전부(가로 1200px 이상) — 숨김 없음. 크래프트 창(위아래 검은 띠)은 대화창처럼 숨김."""
    checked = 0
    for path in sorted(DATA.iterdir()):
        if path.suffix.lower() not in (".png", ".webp", ".jpg") or path.name in COOKING or path.name in SHRUNK:
            continue
        frame = imread(path)
        if frame is None or frame.shape[1] < 1200:
            continue
        checked += 1
        hide = _steps(_ratio(frame))[-1]
        assert hide == (path.name in HIDES), (path.name, _ratio(frame))
    assert checked >= 100


@pytest.mark.parametrize("name", sorted(NPC))
def test_npc_dialog_and_bank_screens_hide_on_second_check(name):
    """QA 반려 12-20: NPC 대화창이 띠 가운데를 덮어 전체 0.60 → 좌우 20%로 잡는다. 요리창 찾기 신호는 그대로(전체만)."""
    full, sides, top_seg, bottom_seg = _ratio(imread(DATA / name))
    assert _steps((full, sides, top_seg, bottom_seg)) == [False, True, True], NPC[name]
    if "인벤토리" in NPC[name]:  # QA 반려 12-20 둘째: 전체·좌우로는 못 잡고 위·아래 칸으로만
        assert full < cw.SIGNAL_RATIO and sides < lh.SIDE_RATIO and min(top_seg, bottom_seg) >= lh.SEG_RATIO
    elif "대화" in NPC[name]:
        assert full < cw.SIGNAL_RATIO and sides >= lh.SIDE_RATIO


def test_battle_screens_keep_margin_below_side_threshold():
    """좌우 기준 0.9 근거: 전투·일반 화면 좌우 최대 0.54(10-18 001541) — 여유 있게 아래."""
    worst = 0.0
    for path in sorted(DATA.iterdir()):
        if path.suffix.lower() not in (".png", ".webp", ".jpg") or path.name in COOKING or path.name in SHRUNK \
                or path.name in HIDES:
            continue
        frame = imread(path)
        if frame is None or frame.shape[1] < 1200:
            continue
        worst = max(worst, _ratio(frame)[1])
    assert worst < 0.6 < lh.SIDE_RATIO


def _segs(frame):
    h, w = frame.shape[:2]
    x, y, bw, bh = cw.band_rect(w, h)
    t = lh.top_rect(w, h)
    return lh.segmax(frame[t[1]:t[1] + t[3]]), lh.segmax(frame[y:y + bh])


def test_top_and_bottom_segmax_margin_on_other_screens():
    """위·아래 칸 기준 0.95 근거: 숨기지 않는 화면 min(위, 아래) 최대 0.76(10-18 001541 위 0.76·아래 0.91),
    위만 높은 화면(10-18 001116 위 0.99·아래 0.43)도 아래가 낮아 안 걸림."""
    worst = 0.0
    for path in sorted(DATA.iterdir()):
        if path.suffix.lower() not in (".png", ".webp", ".jpg") or path.name in COOKING or path.name in SHRUNK \
                or path.name in HIDES:
            continue
        frame = imread(path)
        if frame is None or frame.shape[1] < 1200:
            continue
        worst = max(worst, min(_segs(frame)))
    assert worst < 0.85 < lh.SEG_RATIO
    top, bottom = _segs(imread(DATA / "스크린샷 2026-10-18 001116.png"))
    assert top >= lh.SEG_RATIO > 0.5 > bottom


S = (0.95, 1.0, 1.0, 1.0)   # 신호(QA 반려 12-21 재현 값)
N = (0.30, 0.40, 0.5, 0.0)   # 신호 없음


@pytest.mark.parametrize("seq, want", [
    ([S, S, S, N, S, S, N, N], [False, True, True, True, True, True, True, False]),  # 대화 끝나는 동안 한 번 빠짐
    ([S, S, None, S, S, N, N], [False, True, True, True, True, True, False]),        # 캡처 실패 한 번
    ([S, None, S, N, None, N], [False, False, True, True, True, False]),              # None은 연속 횟수도 그대로
])
def test_gate_needs_two_misses_to_show_and_ignores_capture_failure(seq, want):
    """QA 반려 12-21(사용자 0.76.1 후보 '컷신 끝나고 돌아올 때 깜빡거림'): 보임도 신호 없는 읽기 두 번 연속일 때만,
    캡처 실패(None)는 판정에 안 셈 — 숨김 중 보임이 끼지 않는다."""
    gate = lh.Gate()
    got = [gate.step(r) for r in seq]
    assert got == want
    first = got.index(True)
    assert all(got[first:-1])  # 숨김 뒤 마지막(두 번째 없음) 전까지 보임 없음


class _Probe:
    """작업 스레드 대신 바로 끝난 Future로 비율을 돌려줌."""

    def __init__(self, ratios):
        self.ratios = list(ratios)
        self.released = 0

    def measure_frame(self, fn):
        return self.ratios.pop(0) if self.ratios else 0.0

    def submit(self, fn):
        f = Future()
        f.set_result(fn())
        return f

    def release(self):
        self.released += 1

    def shutdown(self):
        pass


def _controller(ratios, run=lambda: True):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    return lh.LetterboxHide(run, probe=_Probe(ratios), start=False)


def test_controller_hides_after_two_signals_and_shows_after_two_misses(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", tmp_path / "c.json")
    c = _controller([0.9, 0.9, 0.9, 0.2, 0.2])
    seen, fast = [], []
    for _ in range(5):
        c.tick()
        seen.append(lh.hidden())
        fast.append(c.fast.isActive())
        c.fast.stop()
    # 읽기가 끝나자마자 반영(QA 반려 12-20): 0.9(첫 신호) → 0.9 숨김 → 0.9 유지 → 0.2 첫 없음(유지) → 0.2 보임
    assert seen == [False, True, True, True, False]
    # 첫 신호·첫 없음 뒤엔 FAST_MS 뒤 한 번 더(들어갈 때와 나올 때 같은 방식, QA 반려 12-21)
    assert fast == [True, False, False, True, False]


def test_capture_failure_keeps_state_and_fast_recheck(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", tmp_path / "c.json")
    c = _controller([0.9, 0.9, None, 0.1, None, 0.1])
    seen = []
    for _ in range(6):
        c.tick()
        seen.append(lh.hidden())
    assert seen == [False, True, True, True, True, False]


def test_reveal_waits_for_skillbar_frame_then_all_at_once(tmp_path, monkeypatch):
    """다시 보일 때 단축바가 켜져 있으면 보임 준비 — hidden()은 참 그대로(체력바·도르카도 아직 숨김), 단축바 첫 새 캡처가
    오면(frame_ready) 한 번에 보임. 캡처가 안 오면 REVEAL_MAX_MS 뒤 보임. 준비 중 신호가 다시 오면 숨김 그대로."""
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", tmp_path / "c.json")
    c = _controller([0.9, 0.9, 0.1, 0.1, 0.9, 0.9])
    c._hold_fn = lambda: True
    changes = []
    c._on_change = lambda: changes.append((lh.hidden(), lh.revealing()))
    for _ in range(4):
        c.tick()
    assert lh.hidden() and lh.revealing() and c.reveal.isActive()
    assert changes == [(True, False), (True, True)]
    assert c.reveal.interval() == lh.REVEAL_MAX_MS
    lh.frame_ready()
    assert not lh.hidden() and not lh.revealing() and not c.reveal.isActive()
    assert changes[-1] == (False, False)
    # 준비 중 다시 신호 두 번 → 준비 취소, 숨김 그대로
    c2 = _controller([0.9, 0.9, 0.1, 0.1, 0.9, 0.9])
    c2._hold_fn = lambda: True
    for _ in range(6):
        c2.tick()
    assert lh.hidden() and not lh.revealing()
    lh.frame_ready()
    assert lh.hidden()  # 준비 중이 아니면 아무 일 없음
    # 캡처가 안 오면 최대 시간 뒤 그냥 보임
    c2._apply(False, None)
    assert lh.revealing()
    c2.reveal.timeout.emit()
    assert not lh.hidden()



class _TimedProbe(_Probe):
    """시뮬레이션 시각 clock[0]에 신호가 있는지로 비율을 돌려줌(캡처는 바로 끝남)."""

    def __init__(self, clock, on_at, off_at):
        super().__init__([])
        self.clock, self.on_at, self.off_at = clock, on_at, off_at

    def measure_frame(self, fn):
        t = self.clock[0]
        return 0.95 if self.on_at <= t < self.off_at else 0.1


def test_enter_and_exit_delays_are_short(tmp_path, monkeypatch):
    """QA 반려 12-20('들어갈 땐 눈에 띄게 느리고 나올 땐 바로'): 0.5초 틱 사이 무작위 시각에 대화가 시작·끝날 때
    숨김까지 ≤ 0.8초(첫 신호 뒤 FAST_MS에 두 번째 확인), 다시 보임까지 ≤ 0.6초(결과를 다음 틱까지 미루지 않음)."""
    import random
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", tmp_path / "c.json")
    rnd = random.Random(7)
    enter, leave = [], []
    for _ in range(200):
        clock = [0.0]
        on_at = rnd.uniform(1.0, 1.5)
        off_at = on_at + rnd.uniform(3.0, 3.5)
        c = _controller([])
        c._probe = _TimedProbe(clock, on_at, off_at)
        changes = []
        c._on_change = lambda: changes.append((clock[0], lh.hidden()))
        periodic, fast_at = 0.0, None
        while clock[0] < off_at + 2:
            if c.fast.isActive() and fast_at is None:
                fast_at = clock[0] + lh.FAST_MS / 1000
            if fast_at is not None and fast_at <= periodic:
                clock[0], fast_at = fast_at, None
                c.fast.stop()
            else:
                clock[0] = periodic
                periodic += lh.INTERVAL_MS / 1000
            c.tick()
        (t_hide, h1), (t_show, h2) = changes
        assert h1 and not h2
        enter.append(t_hide - on_at)
        leave.append(t_show - off_at)
        lh._set_hidden(False)
    # 나올 때도 두 번 확인(QA 반려 12-21): 첫 없음 뒤 FAST_MS — 들어갈 때와 같은 상한
    assert max(enter) <= 0.8 and max(leave) <= 0.8, (max(enter), max(leave))


def test_main_window_redraws_three_tabs_on_change(window, monkeypatch):
    w, app = window
    calls = []
    monkeypatch.setattr(w.skillbar_tab, "_apply_visibility", lambda: calls.append("skill"))
    monkeypatch.setattr(w.stat_bars_tab, "_apply_visibility", lambda: calls.append("stat"))
    monkeypatch.setattr(w.dorcha_tab, "_sync_overlay", lambda: calls.append("dorcha"))
    assert w.letterbox._on_change == w._letterbox_changed
    assert w.letterbox._hold_fn == w.skillbar_tab.wants_reveal_frame
    w._letterbox_changed()
    assert calls == ["skill", "stat", "dorcha"]


def test_setting_off_or_not_running_never_hides_and_releases_camera(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", tmp_path / "c.json")
    config.save_general_flag(lh.SETTING, False)
    c = _controller([0.9] * 5)
    for _ in range(4):
        c.tick()
    assert not lh.hidden()
    config.save_general_flag(lh.SETTING, True)
    running = [True]
    c = _controller([0.9] * 5, run=lambda: running[0])
    for _ in range(3):
        c.tick()
    assert lh.hidden()
    running[0] = False  # 게임이 뒤로·일시정지·세 기능 끔 → 바로 보임, 카메라 놓기
    c.tick()
    assert not lh.hidden() and c._probe.released == 1


def _set_creator(monkeypatch, w, on=True):
    user = ({'id': feature_access.CREATOR_DISCORD_ID, 'tier': 'creator', 'name': 'c'} if on
            else {'id': '1', 'tier': 'user', 'name': 'u'})
    monkeypatch.setattr(config, 'load_discord_user', lambda: user)
    w.settings_tab._refresh_diag()


def test_runs_only_for_creator_with_a_feature_on_and_game_front(window, monkeypatch):
    w, app = window
    monkeypatch.setattr(w._watcher, 'is_game_active', lambda: True)
    w.dorcha_tab.enable.setChecked(True)
    _set_creator(monkeypatch, w, False)
    assert not w._letterbox_should_run()  # 비제작자: 동작 없음
    assert w.settings_tab.letterbox_hide.isHidden()  # 체크도 안 보임
    _set_creator(monkeypatch, w)
    assert w._letterbox_should_run() and not w.settings_tab.letterbox_hide.isHidden()
    assert w.settings_tab.letterbox_hide.isChecked()  # 기본 켬
    from mabinogi_addon.ui import screen_edit
    monkeypatch.setattr(screen_edit, 'active', lambda: True)
    assert not w._letterbox_should_run()  # 화면 편집 중엔 판정 안 함(견본 그대로)
    monkeypatch.setattr(screen_edit, 'active', lambda: False)
    monkeypatch.setattr(w._watcher, 'is_game_active', lambda: False)
    assert not w._letterbox_should_run()  # 게임이 뒤


def test_hidden_takes_game_behind_path_and_stops_reading(window, monkeypatch):
    """숨김 동안 세 탭은 '게임이 뒤'와 같게 — 오버레이 숨김, 캡처·판독 없음, 체력바 화면 경고 초기화."""
    w, app = window
    monkeypatch.setattr(w._watcher, 'is_game_active', lambda: True)
    monkeypatch.setattr(w._watcher, 'is_self_active', lambda: False)
    stat, skill, dorcha = w.stat_bars_tab, w.skillbar_tab, w.dorcha_tab
    assert stat._active() and skill._active() and dorcha._active()
    lh._set_hidden(True)
    assert not stat._active() and not skill._active() and not dorcha._active()
    grabs = []
    stat._region = {"x": 0, "y": 0, "w": 100, "h": 20}
    monkeypatch.setattr(stat, '_grab_rect', lambda *a: grabs.append(a))
    resets = []
    monkeypatch.setattr(stat, '_reset_visual_alerts', lambda: resets.append(1))
    stat._tick()
    assert grabs == [] and resets  # 체력바 판독 없음·화면 경고 초기화
    hides = []
    monkeypatch.setattr(dorcha, '_hide', lambda: hides.append(1))
    dorcha._tick()
    assert hides  # 도르카(투아림 칸 포함) 숨김·판독 없음
    requests = []
    capture = skill._capture()
    monkeypatch.setattr(capture, 'set_request', lambda *a, **k: requests.append(a))
    skill._anchor = skill._anchor or object()
    skill._tick()
    assert requests == []  # 단축바 조각 캡처 없음
    for ov in skill._overlays.values():
        assert not ov.isVisible()


def test_skillbar_hide_and_show_keeps_place_and_drops_stale_cells(window, monkeypatch, caplog):
    """0.75.1 후보 제보(단축바 오버레이가 위로 밀림): 대화·컷신 숨김 → 다시 보임에서 조각 창 자리·읽는 자리는 그대로이고,
    숨길 때 그림을 비워 다시 뜰 때 숨기기 전 그림이 잠깐 보이지 않는다. 읽는 자리가 바뀌면 app.log에 출처와 함께 한 줄."""
    import logging
    w, app = window
    monkeypatch.setattr(w._watcher, 'is_game_active', lambda: True)
    monkeypatch.setattr(w._watcher, 'is_self_active', lambda: False)
    s = w.skillbar_tab
    frame = imread(DATA / "스크린샷 2026-12-17 224200.png")
    monkeypatch.setattr(s, "_grab_rect", lambda x, y, ww, hh: frame[y:y + hh, x:x + ww].copy())
    s._anchor = {"x": 2, "y": 12}
    with caplog.at_level(logging.INFO, logger="mabinogi_addon.ui.skillbar_tab"):
        s._tick()
        s._tick()
    assert sum("단축바 미러: 읽는 자리" in r.getMessage() for r in caplog.records) == 1  # 바뀔 때만
    shown = {k: ov.pos().toTuple() for k, ov in s._overlays.items() if ov.isVisible()}
    assert shown and all(any(c is not None for c in s._overlays[k]._cells) for k in shown)
    lh._set_hidden(True)
    w._letterbox_changed()
    assert not any(ov.isVisible() for ov in s._overlays.values())
    assert all(c is None for k in shown for c in s._overlays[k]._cells)  # 숨기기 전 그림 버림
    lh._set_hidden(False)
    w._letterbox_changed()
    assert not any(ov.isVisible() for ov in s._overlays.values())  # 빈 투명 조각을 먼저 띄우지 않음(QA 반려 12-21)
    s._tick()
    assert {k: ov.pos().toTuple() for k, ov in s._overlays.items() if ov.isVisible()} == shown
    assert s._anchor == {"x": 2, "y": 12}
    assert all(any(c is not None for c in s._overlays[k]._cells) for k in shown)  # 새 캡처로 채움


def test_reveal_shows_skillbar_chunks_and_other_tabs_together(window, monkeypatch):
    """QA 반려 12-21: 숨김 → 보임 때 단축바 조각은 첫 새 캡처 전엔 안 보이고(체력바·도르카도 아직 숨김 경로),
    캡처가 오면 모든 조각이 함께 보이고 그 순간 hidden()이 풀려 세 탭이 같이 돌아온다."""
    w, app = window
    monkeypatch.setattr(w._watcher, 'is_game_active', lambda: True)
    monkeypatch.setattr(w._watcher, 'is_self_active', lambda: False)
    monkeypatch.setattr(lh, "_controller", w.letterbox)
    s = w.skillbar_tab
    frame = imread(DATA / "스크린샷 2026-12-17 224200.png")
    monkeypatch.setattr(s, "_grab_rect", lambda x, y, ww, hh: frame[y:y + hh, x:x + ww].copy())
    s._anchor = {"x": 2, "y": 12}
    s._tick()
    s._tick()
    shown = {k for k, ov in s._overlays.items() if ov.isVisible()}
    assert len(shown) >= 2
    w.letterbox._apply(True, None)  # 숨김
    assert lh.hidden() and not any(ov.isVisible() for ov in s._overlays.values())
    w.letterbox._apply(False, None)  # 다시 보임 → 단축바 켜짐이라 보임 준비
    assert lh.hidden() and lh.revealing()
    assert not w.stat_bars_tab._active() and not w.dorcha_tab._active()  # 체력바·도르카도 아직
    s._apply_visibility()
    w.stat_bars_tab._apply_visibility()
    assert not any(ov.isVisible() for ov in s._overlays.values())  # 첫 캡처 전엔 조각 안 보임
    assert all(c is None for k in shown for c in s._overlays[k]._cells)
    s._tick()  # 첫 새 캡처 → frame_ready → 세 탭 같이
    assert not lh.hidden() and not lh.revealing()
    assert {k for k, ov in s._overlays.items() if ov.isVisible()} == shown  # 모든 조각이 함께
    assert all(any(c is not None for c in s._overlays[k]._cells) for k in shown)
    assert w.stat_bars_tab._active() and w.dorcha_tab._active()
