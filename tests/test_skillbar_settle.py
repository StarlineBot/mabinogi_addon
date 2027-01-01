"""단축바 자리 다시 맞추기(사용자 01-01 '단축바 오버레이 아래와 오른쪽이 한 픽셀씩 밀려서 빈 공간이 보여').

화면이 어둡거나 이펙트에 덮인 순간에 찾으면 맞는 자리를 찾고도 버려 (2,12) 대신 (5,14)를 쓰고, 그 뒤로 다시 재지 않아 껐다 켤 때까지
밀려 있었다. 게임 창을 내렸다 올리면 크기가 바뀐 줄 알고 처음부터 다시 찾아, 돌아오는 어두운 순간에 걸렸다."""
import json
import logging
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import pytest
from test_autofind_v2_controller import Finders, _make, _run, app, isolated  # noqa: F401 — 공용 fixture
from test_skillbar_testers import CASES

from mabinogi_addon import autofind_regions, image_io
from mabinogi_addon.detect import skillbar_anchor as sa
from mabinogi_addon.ui import skillbar_capture

DATA = Path(__file__).parent / "data"
NAME, TRUE, SHIFTED = "2026-10-11_123333.png", (3, 12, 1168, 89), (5, 14, 1168, 89)
STANDARD = [(name, tuple(box)) for name, box, _ in CASES if box and tuple(box[2:]) == (1168, 89)]


@lru_cache(maxsize=2)
def band(name):
    return image_io.imread(DATA / name, cv2.IMREAD_COLOR)[:420]


def covered(frame, count=1, strength=.5):
    """실제 전투 이펙트를 위쪽에 겹친 장들(장마다 다른 부분). 첫 장이 제보를 재현한 장이다."""
    effect, rng = image_io.imread(DATA / "mabinogi_2027_01_01_185735.png", cv2.IMREAD_COLOR), np.random.default_rng(4)
    width, out = frame.shape[1], []
    rng.integers(200, 1700), rng.integers(0, 1800)
    for _ in range(count):
        y, x = int(rng.integers(200, 1700)), int(rng.integers(0, 1800))
        image = frame.copy()
        image[:150] = cv2.addWeighted(frame[:150], 1 - strength, cv2.resize(effect[y:y + 150, x:x + 1900], (width, 150)), strength, 0)
        out.append(image)
    return out


def around(frame, box):
    pad = sa.SETTLE_PAD
    x0, y0 = max(0, box[0] - pad), max(0, box[1] - pad)
    return frame[y0:box[1] + box[3] + pad, x0:box[0] + box[2] + pad], x0, y0


def settled(frames, start):
    crops = [around(f, start) for f in frames]
    _, x0, y0 = crops[0]
    at = sa.settle([c[0] for c in crops], start[0] - x0, start[1] - y0)
    return None if at is None else (at[0] + x0, at[1] + y0, *start[2:])


@pytest.mark.parametrize("name", ("스크린샷 2026-11-06 233838.png", "스크린샷 2026-10-07 013118.png"))
def test_dark_screen_still_gives_the_right_place(name):
    """사용자 화면 크기(2560×1440): 밝기 0.4 아래에서 (5,12)·(5,14)로 잡히던 것."""
    for light in (1, .6, .5, .45, .4, .35, .3):
        assert sa.locate_skillbar((band(name) * light).astype(np.uint8)) == (2, 12, 1168, 89), light


def test_covered_bar_is_found_and_settled_at_the_right_place():
    frame = covered(band(NAME))[0]
    assert sa.locate_skillbar(frame) == TRUE  # 예전에는 (5, 14)
    assert settled([frame] * sa.SETTLE_FRAMES, SHIFTED) == TRUE
    assert settled(covered(band(NAME), sa.SETTLE_FRAMES), SHIFTED) == TRUE


@pytest.mark.parametrize("part", range(4))
def test_every_known_bar_keeps_its_place(part):
    """단축바 화면 전부: 맞는 자리에서도, 어긋난 자리에서도 지금 정답 자리로."""
    for name, box in STANDARD[part::4]:
        frame = band(name)
        for dx, dy in ((0, 0), (2, 2), (-3, 1)):
            start = (max(0, box[0] + dx), max(0, box[1] + dy), *box[2:])
            assert settled([frame] * 3, start) == box, (name, start)


def test_hidden_bar_is_not_settled():
    """대화·로딩처럼 단축바가 없는 화면에서는 자리를 고르지 않는다."""
    for image in (np.zeros((420, 1920, 3), np.uint8), np.random.default_rng(0).integers(0, 255, (420, 1920, 3), np.uint8)):
        assert settled([image] * 5, TRUE) is None
    for name, box in STANDARD[::6]:
        frame = image_io.imread(DATA / name, cv2.IMREAD_COLOR)[500:800]  # 같은 화면의 단축바 없는 부분
        assert settled([frame] * 5, box) is None, name


def test_settling_is_cheap():
    import time
    frames = [around(f, SHIFTED)[0] for f in covered(band(NAME), 5)]
    sa.settle(frames, 5, 8)
    t0 = time.perf_counter()
    sa.settle(frames, 5, 8)
    assert time.perf_counter() - t0 < 0.1  # 이 서버 6.5ms


# ---- 앱 연결 --------------------------------------------------------------------------------------
class Screen(skillbar_capture.SkillbarCapture):
    """화면 대신 정해 둔 장을 차례로 주는 공유 캡처."""
    INLINE = True

    def __init__(self, frames):
        super().__init__(grab=self.take)
        self.frames, self.mirror, self.count = frames, True, 0

    def take(self, x, y, w, h):
        self.count += 1
        return self.frames[self.count % len(self.frames)][y:y + h, x:x + w].copy()

    def active(self, name):
        return self.mirror


@pytest.fixture
def started(app, isolated, monkeypatch):  # noqa: F811
    def start(frames, box=SHIFTED):
        screen = Screen(frames)
        monkeypatch.setattr(skillbar_capture, "_shared", screen)
        finders = Finders()
        finders.boxes["skillbar"] = box
        c, clock, *_ = _make(app, finders=finders)
        screen.mirror = False
        _run(c, clock, 6)
        assert c.engine.items["skillbar"].box == box
        screen.mirror = True
        return c, clock, screen
    return start


def place(c):
    region = autofind_regions.region_for("skillbar", None)
    assert region["px"] == list(c.engine.items["skillbar"].box)
    return tuple(region["px"])


def test_found_place_is_used_at_once_then_settled(started, isolated):  # noqa: F811
    c, clock, screen = started(covered(band(NAME), 5))
    assert place(c) == SHIFTED  # 찾은 자리는 바로 쓰고
    _run(c, clock, 3)
    assert place(c) == TRUE     # 다섯 장 뒤 맞춘다
    assert json.loads(isolated.read_text(encoding="utf-8"))["autofindV2"]["last"]["skillbar"]["px"] == list(TRUE)
    used = screen.count
    _run(c, clock, 20)
    assert screen.count == used  # 그 뒤로는 30초마다만 찍는다
    _run(c, clock, 15)
    assert used < screen.count <= used + 5 and place(c) == TRUE


def test_later_move_needs_the_same_answer_twice(started):
    c, clock, screen = started([band(NAME)], TRUE)
    _run(c, clock, 3)
    moved = np.roll(band(NAME), (1, 2), axis=(0, 1))
    screen.frames = [moved]
    _run(c, clock, 34)
    assert place(c) == TRUE      # 한 번으로는 옮기지 않는다
    screen.frames = [band(NAME)]
    _run(c, clock, 34)
    screen.frames = [moved]
    _run(c, clock, 34)
    assert place(c) == TRUE      # 사이에 원래 자리가 나오면 처음부터
    _run(c, clock, 34)
    assert place(c) == (5, 13, 1168, 89)


def test_hidden_bar_or_hidden_overlay_is_left_alone(started):
    c, clock, screen = started([np.zeros((420, 1920, 3), np.uint8)])
    _run(c, clock, 10)
    assert place(c) == SHIFTED
    screen.frames = covered(band(NAME), 5)  # 다시 보이면 그때 맞춘다
    _run(c, clock, 6)
    assert place(c) == TRUE
    c, clock, screen = started(covered(band(NAME), 5))
    screen.mirror = False
    _run(c, clock, 40)
    assert screen.count == 0 and place(c) == SHIFTED


def test_hand_picked_place_is_never_moved(started):
    c, clock, screen = started(covered(band(NAME), 5))
    autofind_regions.user_set("skillbar")
    _run(c, clock, 40)
    assert screen.count == 0 and autofind_regions.region_for("skillbar", {"x": 5, "y": 14}) == {"x": 5, "y": 14}


WINDOW, DOWN = (1, 100, 0, 0, 1920, 1080), (1, 100, -32000, -32000, 160, 28)  # 작업 표시줄로 내린 창의 GetWindowRect


def test_minimised_game_keeps_places_and_is_measured_once_on_return(app, isolated, monkeypatch):  # noqa: F811
    """일시정지 → 게임 창 내림 → 어두운 순간에 돌아옴: 처음 찾기를 다시 하지 않고 자리도 그대로."""
    screen = Screen([band("스크린샷 2026-11-06 233838.png")])
    monkeypatch.setattr(skillbar_capture, "_shared", screen)
    finders, right = Finders(), (2, 12, 1168, 89)
    finders.boxes["skillbar"] = right
    c, clock, _, finders, watcher, window = _make(app, finders=finders)
    paused = [False]
    c._paused_fn = lambda: paused[0]
    _run(c, clock, 8)
    searches, generation, used = len(finders.calls), c.engine.generation, screen.count
    paused[0], watcher.active, window["t"] = True, False, DOWN
    _run(c, clock, 5)
    assert place(c) == right and screen.count == used
    screen.frames = [(f * .35).astype(np.uint8) for f in screen.frames]
    paused[0], watcher.active, window["t"] = False, True, WINDOW
    _run(c, clock, 5)
    assert c.engine.generation == generation and len([k for k in finders.calls[searches:] if k == "skillbar"]) == 0
    assert place(c) == right and used < screen.count <= used + 5  # 돌아온 뒤 한 번 다시 잰다
    window["t"] = (1, 100, 0, 0, 2560, 1440)  # 정말 크기가 바뀌면 처음부터
    _run(c, clock, 5)
    assert c.engine.generation > generation and "skillbar" in finders.calls[searches:]


def test_game_already_minimised_at_start_waits(app, isolated):  # noqa: F811
    c, clock, cap, finders, _, window = _make(app, target=DOWN)
    _run(c, clock, 5)
    assert c.target is None and not finders.calls and not cap.calls
    window["t"] = WINDOW
    _run(c, clock, 5)
    assert "skillbar" in finders.calls


@pytest.mark.parametrize("windows", (1.0, 1.25, 1.5, 1.75))
@pytest.mark.parametrize("box", (TRUE, (7, 13, 1168, 89), (3, 15, 1460, 111), (4, 18, 1752, 134)))
def test_found_pixels_are_read_exactly_on_any_windows_scale(started, monkeypatch, caplog, windows, box):
    """논리 좌표로 바꿨다 되돌리면 Windows 배율 125%에서 (3,12)가 (2,12)가 되고 크기도 커졌다 — 찍는 자리는 찾은 그대로."""
    from mabinogi_addon.ui.skillbar_tab import SkillbarTab
    monkeypatch.setattr("mabinogi_addon.ui.dpi.screen_scale", lambda: windows)
    c, clock, screen = started([band(NAME)], box)
    c._publish()
    asked = []

    class Tab(SkillbarTab):
        def __init__(self):  # 화면 부품 없이 읽기만
            pass
    tab = Tab.__new__(Tab)
    overlay = type("Overlay", (), {"isVisible": lambda self: True})()
    tab.__dict__.update(_paused=False, _shutting_down=False, _overlays={"g": overlay}, _defs={"g": None},
                        groups=type("Groups", (), {"isVisible": lambda self: False})())
    for name in ("_apply_login_gate", "_apply_visibility"):
        tab.__dict__[name] = lambda: None
    tab.__dict__["_active"] = lambda: True
    fake = type("Capture", (), {"set_request": lambda self, name, rect, *a, **k: asked.append(tuple(rect))})()
    tab.__dict__["_capture"] = lambda: fake
    with caplog.at_level(logging.INFO, logger="mabinogi_addon.ui.skillbar_tab"):
        tab._tick()
    assert asked == [box]
    x, y, w, h = sa.source_box_of(autofind_regions.region_for("skillbar", None))  # 표시용 논리 상자도 같은 크기
    assert abs(w * windows - box[2]) <= 1 and abs(h * windows - box[3]) <= 1
