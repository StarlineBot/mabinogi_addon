"""게임 인터페이스 크기를 바꾼 뒤(125%→100%, 100%→125%) 예전 자리에 묶이지 않고 바로 다시 찾나(12-28 테스터 제보).
실제 탐지기 · 4K 화면 한 장으로 만든 두 크기의 화면."""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest

from mabinogi_addon import autofind_regions, autofind_replay, image_io
from mabinogi_addon import autofind_v2 as v2
from mabinogi_addon.detect import bar_scale
from mabinogi_addon.ui import autofind_v2_controller as ctl
from same_input import once_per_input
from test_autofind_v2_controller import Clock, Inline, ShotCapture, Watcher, app, isolated  # noqa: F401

W, H = 3840, 2160
BOSS = {1.0: (1658, 1968, 521, 37), 1.25: (1593, 1920, 651, 46)}


def _screens():
    shot = image_io.imread("tests/data/mabinogi_2026_10_30_214051.png", cv2.IMREAD_COLOR)
    big = np.zeros_like(shot)
    # (x0, y0, x1, y1, 가로 기준, 세로 기준) — 게임처럼 화면 끝·가운데에 붙인 채로 키운다
    for x0, y0, x1, y1, ax, ay in ((0, 0, 1300, 130, 0, 0), (1300, 40, 2100, 230, W / 2, 0),
                                   (1450, 1880, 2390, H, W / 2, H), (3480, 380, W, 1700, W, 0)):
        piece = cv2.resize(shot[y0:y1, x0:x1], None, fx=1.25, fy=1.25, interpolation=cv2.INTER_LINEAR)
        x, y = round(ax + (x0 - ax) * 1.25), round(ay + (y0 - ay) * 1.25)
        x, y = max(0, x), max(0, y)
        piece = piece[:H - y, :W - x]
        big[y:y + piece.shape[0], x:x + piece.shape[1]] = piece
    return {1.0: shot, 1.25: big}


SCREENS = _screens()


def _without_boss(frame):
    out = frame.copy()
    out[1850:2090, 1500:2340] = 40
    return out


def _controller(frame, wanted=None):
    clock, capture = Clock(), ShotCapture(frame)
    c = ctl.AutofindV2Controller(Watcher(), wanted, target_fn=lambda prev: (1, 100, 0, 0, W, H), executor=Inline(),
                                 capture=capture, clock=clock)
    c.engine.reset(0.0)
    return c, clock, capture


def _run(c, clock, seconds):
    end = clock.t + seconds
    while clock.t < end:
        clock.t += 0.5
        c.tick()


def _boss_at(c, scale):
    box = c.engine.items["boss"].box
    return box is not None and all(abs(a - b) <= 4 for a, b in zip(box, BOSS[scale]))


def _write_last(path, boxes):
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["autofindV2"] = {"last": {k: {"box": dict(zip("xywh", b)), "size": [W, H]} for k, b in boxes.items()}}
    path.write_text(json.dumps(raw), encoding="utf-8")


# 같은 4K 화면 네 장을 되풀이해 찾는다 — 실제 탐지기를 화면마다 한 번만
RUN_DETECTOR = once_per_input(autofind_replay.run_detector, skip=(2,))


def _run_needed(feature, frame, assets, trace):
    """이 파일이 보는 것은 단축바·보스바·버프 — 처음 찾기에 늘 끼는 도르카·투아림(4K 한 장에 4초)은 '못 찾음'으로."""
    return None if feature == "resources" else RUN_DETECTOR(feature, frame, assets, trace)


WIDEN_BUFF = once_per_input(ctl.Finders._widen_buff)
FIND_EXPECTED = once_per_input(ctl.find_expected)


@pytest.fixture(autouse=True)
def _one_search_per_screen(monkeypatch):
    monkeypatch.setattr(autofind_replay, "run_detector", _run_needed)
    monkeypatch.setattr(ctl.Finders, "_widen_buff", staticmethod(WIDEN_BUFF))
    monkeypatch.setattr(ctl, "find_expected", FIND_EXPECTED)


@pytest.fixture(autouse=True)
def _reset_scale():
    bar_scale.set_current(1.0)
    yield
    bar_scale.set_current(1.0)


def _only(*keys):
    return lambda key: key in keys


# 예전 판은 125%에서도 높이를 37로 남겼다(테스터 기록 650×38) · 새 판의 46 · 어느 배율에도 안 맞는 폭
OLD_BOSS = ((1593, 1924, 650, 38), (1595, 1972, 651, 37), (1595, 1967, 651, 46), (1595, 1967, 600, 37))


@pytest.mark.parametrize("boss", OLD_BOSS)
@pytest.mark.parametrize("skillbar", ((2, 12, 1460, 111), (2, 12, 1168, 89)))
def test_last_places_of_another_size_are_not_used(app, isolated, skillbar, boss):  # noqa: F811
    """125%에서 남긴 자리 → 100%로 켬. 단축바 기록만 이미 100%로 바뀌어 있어도(예전 판) 마찬가지."""
    _write_last(isolated, {"skillbar": skillbar, "boss": boss, "halo_timer": (1870, 200, 120, 44)})
    c, clock, capture = _controller(_without_boss(SCREENS[1.0]), _only("skillbar", "boss"))
    _run(c, clock, 5)
    assert c.engine.phase == "stable"
    assert c.engine.items["boss"].status == v2.WAITING and autofind_regions.region_for("boss", None) is None
    assert "boss" not in json.loads(isolated.read_text(encoding="utf-8"))["autofindV2"]["last"]
    capture.frame = SCREENS[1.0]  # 보스가 나타남
    _run(c, clock, 3)
    assert _boss_at(c, 1.0) and bar_scale.current() == 1.0
    assert json.loads(isolated.read_text(encoding="utf-8"))["autofindV2"]["last"]["boss"]["box"]["w"] == 521


@pytest.mark.parametrize("skillbar,boss", (((2, 12, 1460, 111), BOSS[1.25]), ((2, 12, 1460, 111), OLD_BOSS[0]), ((2, 12, 1168, 89), OLD_BOSS[1]),
                                           ((2, 12, 1168, 89), BOSS[1.0])))
def test_old_places_on_a_larger_screen(app, isolated, skillbar, boss):  # noqa: F811
    """지금 125% — 크기가 맞는 지난 자리(651×46)만 남기고, 보스가 나타나면 그 크기로 잡는다."""
    _write_last(isolated, {"skillbar": skillbar, "boss": boss})
    c, clock, capture = _controller(_without_boss(SCREENS[1.25]), _only("skillbar", "boss"))
    _run(c, clock, 5)
    item = c.engine.items["boss"]
    kept = boss[2:] == (651, 46) and skillbar[3] == 111
    assert item.pending if kept else item.status == v2.WAITING and item.box is None
    capture.frame = SCREENS[1.25]
    _run(c, clock, 3)
    assert _boss_at(c, 1.25) and bar_scale.current() == 1.25


def test_last_places_of_the_same_size_are_still_used_at_once(app, isolated):  # noqa: F811
    _write_last(isolated, {"skillbar": (2, 12, 1168, 89), "boss": BOSS[1.0]})
    c, clock, _capture = _controller(_without_boss(SCREENS[1.0]), _only("skillbar", "boss"))
    _run(c, clock, 3)
    assert c.engine.items["boss"].pending and _boss_at(c, 1.0)


@pytest.mark.parametrize("before,after", ((1.25, 1.0), (1.0, 1.25)))
def test_changed_while_running(app, isolated, before, after):  # noqa: F811
    """켜 둔 채 크기를 바꿈 — 보스바만 쓰고 아무것도 읽히지 않아도 단축바 크기로 알아챈다."""
    c, clock, capture = _controller(SCREENS[before], _only("skillbar", "boss"))
    _run(c, clock, 3)
    assert _boss_at(c, before) and bar_scale.current() == before
    capture.frame = _without_boss(SCREENS[after])
    _run(c, clock, 30)
    assert c.engine.items["boss"].status == v2.WAITING
    skillbar = c.engine.items["skillbar"].box
    assert abs(skillbar[2] - 1168 * after) <= 4
    capture.frame = SCREENS[after]
    _run(c, clock, 6)  # 다른 크기 자리까지 넓게 보는 것은 세 번에 한 번(LARGE_EVERY) — 어느 차례에 나타나도 한 번은 들게
    assert _boss_at(c, after) and bar_scale.current() == after


def test_buff_list_size_tells_it_at_once(app, isolated):  # noqa: F811
    """버프가 계속 읽히면 'UI 보이나' 확인이 없다 → 버프 엔진이 잰 크기로 알아챈다."""
    c, clock, capture = _controller(SCREENS[1.25], _only("buff", "boss"))
    _run(c, clock, 3)
    autofind_regions.report_size("buff", 1.25)
    assert _boss_at(c, 1.25)
    capture.frame = SCREENS[1.0]
    clock.t += 1
    autofind_regions.report_size("buff", 1.0)
    _run(c, clock, 3)
    assert _boss_at(c, 1.0) and bar_scale.current() == 1.0


def test_first_measure_and_same_size_do_not_search_again(app, isolated):  # noqa: F811
    c, clock, _capture = _controller(SCREENS[1.0], _only("buff", "boss"))
    _run(c, clock, 3)
    generation = c.engine.generation
    for _ in range(3):
        autofind_regions.report_size("buff", 1.0)
        autofind_regions.report_size("boss", 1.0)
    assert c.engine.generation == generation


def test_user_places_stay(app, isolated):  # noqa: F811
    saved = {"x": 1593, "y": 1965, "w": 650, "h": 38}
    c, clock, capture = _controller(SCREENS[1.25], _only("skillbar", "boss"))
    _run(c, clock, 3)
    autofind_regions.user_set("boss")
    capture.frame = SCREENS[1.0]
    _run(c, clock, 30)
    assert c.engine.items["boss"].user and autofind_regions.region_for("boss", saved) == saved


def test_size_rules():
    assert v2.size_differs("skillbar", (0, 0, 1168, 89), (0, 0, 1226, 93))       # 105%
    assert not v2.size_differs("skillbar", (0, 0, 1168, 89), (3, 1, 1170, 90))
    assert not v2.size_differs("stat_bars", (0, 0, 102, 32), (0, 0, 108, 33))    # 실측 폭 102~108
    assert v2.size_differs("stat_bars", (0, 0, 104, 32), (0, 0, 130, 40))
    last = {"skillbar": (2, 12, 888, 68), "boss": BOSS[1.0], "tuarim": (1, 1, 42, 16)}
    assert v2.stale_after_resize(last, {"skillbar": (2, 12, 888, 68)}) == set()  # 단축바만 작은 화면
    assert v2.stale_after_resize(last, {}) == set()
    for boss in OLD_BOSS[:2]:  # 상자만 봐도 틀린 기록 — 단축바를 못 찾았어도, 지금 화면이 몇 %여도
        for now in ({}, {"skillbar": (2, 12, 1168, 89)}, {"skillbar": (2, 12, 1460, 111)}):
            assert "boss" in v2.stale_after_resize({"boss": boss}, now)
    assert v2.stale_after_resize(last, {"skillbar": (2, 12, 888, 68)}, resized=True) == {"boss", "tuarim"}
