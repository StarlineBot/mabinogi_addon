"""게임 인터페이스 크기가 100%가 아닐 때의 버프 읽기(12-28 — 4K 125% 새 테스터 '버프 자동찾기가 안 됨').

원인: 자리는 찾았지만 아이콘(16px)·줄 간격(24px)·시간 글자(7px)를 100% 크기로만 비교해 하나도 못 읽고 다시 찾기를 되풀이했다.
이제 100%로 안 보일 때만 크기를 재서 아이콘·줄·시간을 그 크기로 읽는다. 100% 화면은 예전과 같은 길.
"""
import random
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from mabinogi_addon import image_io
from mabinogi_addon.catalog import build_templates, load_catalog
from mabinogi_addon.detect import time_render as tr
from mabinogi_addon.detect.list_scale import ICON, ScaleFinder, resize_templates, text_scales
from mabinogi_addon.detect.status_panel import anchor_template, locate_icon_column, locate_status_region
from mabinogi_addon.tracker import BuffEngine

PANEL = "tests/data/2026-12-28_버프목록_4K_인터페이스125.png"  # 테스터 화면에서 자른 상태 목록(380×1770)
FULL_100 = "tests/data/mabinogi_2026_10_30_213520.png"
TIMES = {185: 297, 348: 13, 378: 300, 408: 300, 438: 300, 468: 300}  # 아이콘 줄 → 4분57초 · 빨간 13초 · 5분0초 넷
NO_TIME = (305, 498, 528, 558, 588, 618, 648)  # 시간이 없는 줄
FAVORITES_OFF = {"manashield": 35, "vivace": 65, "march": 95, "voice_of_vitality": 125,
                 "overture_of_the_battlefield": 155, "han_adrenaline": 245}


def _panel():
    return image_io.imread(PANEL, cv2.IMREAD_COLOR)


def _screen():
    """상태 목록이 놓인 4K 화면(나머지는 밋밋한 배경)."""
    frame = np.full((2160, 3840, 3), 40, np.uint8)
    frame[200:200 + 1770, 3400:3780] = _panel()
    return frame


def _engine(**kwargs):
    cat = load_catalog()
    return BuffEngine(build_templates(cat), [b.id for b in cat], anchor_id="premium_battle", appear_frames=1,
                      favorites=True, **kwargs)


def _run(engine, region, ticks=12, start=0.0):
    result = None
    for i in range(ticks):
        result = engine.tick(region, now=start + i * 0.001)
    return result


def test_position_icons_and_times_at_125_percent():
    frame = _screen()
    x, y, w, h = locate_status_region(frame, anchor_template())
    region = frame[y:y + h, x:x + w]
    engine = _engine()
    result = _run(engine, region)
    assert (engine.icon_size, engine.scale) == (20, 1.25)
    assert result.seen and result.anchor and engine.anchor_seen  # 다시 찾기를 되풀이하지 않는다
    offset = 200 - y
    shown = {e.buff_id: e.remaining for e in result.entries}
    assert set(shown) == {"magic_attack", "premium_battle", "sharp"}  # 비슷한 아이콘(자아의 현신 0.82 등)을 만들지 않는다
    assert shown["magic_attack"] == pytest.approx(297, abs=0.1)
    assert shown["sharp"] == pytest.approx(300, abs=0.1)
    reader = engine.favorites
    assert reader.boundary == pytest.approx(337 + offset, abs=1)
    off = {bid: row.y - offset for bid, row in reader.rows.items() if not reader.on[bid]}
    assert off == pytest.approx(FAVORITES_OFF, abs=1)
    assert {bid for bid, on in reader.on.items() if on} == {"magic_attack", "premium_battle"}


def test_every_time_row_reads_at_125_percent():
    engine = _engine()
    region = _panel()
    _run(engine, region, ticks=6)
    assert {y: engine._read_row_time(region, y) for y in TIMES} == TIMES
    assert [engine._read_row_time(region, y) for y in NO_TIME] == [None] * len(NO_TIME)
    assert not engine.time_unreadable


@pytest.mark.parametrize("dx, dy", [(0, 0), (3, 2), (7, 5)])
def test_manual_region_reads_wherever_it_starts(dx, dy):
    region = _panel()[dy:, dx:] if dx < 7 else cv2.copyMakeBorder(_panel(), dy, 0, dx, 0, cv2.BORDER_REPLICATE)
    engine = _engine()
    shown = {e.buff_id: e.remaining for e in _run(engine, region).entries}
    assert engine.icon_size == 20
    assert shown["magic_attack"] == pytest.approx(297, abs=0.1) and shown["sharp"] == pytest.approx(300, abs=0.1)


def test_size_change_while_playing_goes_and_comes_back():
    small = image_io.imread(FULL_100, cv2.IMREAD_COLOR)
    x, y, w, h = locate_status_region(small, anchor_template())
    at_100, at_125 = small[y:y + h, x:x + w], _panel()
    engine = _engine()
    _run(engine, at_100)
    assert engine.icon_size == ICON
    _run(engine, at_125, start=1.0)
    assert engine.icon_size == 20
    result = _run(engine, at_100, start=2.0)
    assert engine.icon_size == ICON and result.anchor


def test_100_percent_never_measures_other_sizes(monkeypatch):
    small = image_io.imread(FULL_100, cv2.IMREAD_COLOR)
    x, y, w, h = locate_status_region(small, anchor_template())
    engine = _engine()
    monkeypatch.setattr(ScaleFinder, "_score", lambda *a: pytest.fail("100%에서 다른 크기를 쟀음"))
    _run(engine, small[y:y + h, x:x + w], ticks=20)
    assert engine.icon_size == ICON and engine._render_times is None


def test_icon_registered_at_the_large_size_does_not_hide_the_scale():
    """125% 화면에서 그대로 잘라 등록한 아이콘(20px)이 100% 기준에서 1.0으로 맞아도 크기를 재고, 그 아이콘은 늘리지 않는다."""
    region = _panel()
    templates = build_templates(load_catalog()) | {"mine": region[408:428, 7:27].copy()}
    engine = BuffEngine(templates, list(templates), anchor_id="premium_battle", appear_frames=1, favorites=True)
    result = _run(engine, region)
    assert engine.icon_size == 20
    shown = {e.buff_id: e.remaining for e in result.entries}
    assert shown["mine"] == pytest.approx(300, abs=0.1) and shown["magic_attack"] == pytest.approx(297, abs=0.1)


def test_empty_region_rests_between_sweeps(monkeypatch):
    calls = []
    score = ScaleFinder._score
    monkeypatch.setattr(ScaleFinder, "_score", lambda self, region, size: calls.append(size) or score(self, region, size))
    engine = _engine()
    _run(engine, np.full((700, 304, 3), 40, np.uint8), ticks=50)
    assert len(calls) == 15 and len(set(calls)) == 15  # 한 바퀴 뒤 쉰다(틱마다 하나)
    assert not engine.size_unreadable
    _run(engine, np.full((700, 304, 3), 40, np.uint8), ticks=70)
    assert engine.size_unreadable and engine.icon_size == ICON


@pytest.mark.parametrize("percent", [110, 115, 120, 130, 140, 150, 160])
def test_in_between_sizes_find_icons(percent):
    """목록 아이콘을 그 크기로 놓은 화면(실제 125%처럼 정수 자리)에서 크기를 맞게 고른다."""
    size = round(ICON * percent / 100)
    templates = build_templates(load_catalog())
    rng = np.random.default_rng(percent)
    region = rng.integers(20, 60, (round(300 * percent / 100), round(304 * percent / 100), 3)).astype(np.uint8)
    names = ("premium_battle", "march", "vivace", "sharp", "magic_attack")
    big = resize_templates({n: templates[n] for n in names}, size)
    for i, name in enumerate(names):
        y = 20 + round(i * 24 * percent / 100)
        region[y:y + size, 6:6 + size] = big[name]
    engine = _engine()
    _run(engine, region, ticks=22)
    assert engine.icon_size == size
    assert percent / 100 in text_scales(size)
    assert {d.buff_id for d in engine.last_diag["detections"]} == set(names)


def _paint(text, font, scale, x_phase, y_phase, background, red):
    """원본 글자 그림으로 시간 줄을 그린다(판독기가 쓰는 자리와 어긋난 소수 자리)."""
    height, width = background.shape[:2]
    cover, x, step = np.zeros((height, width)), width - 6 * scale - x_phase, tr.ZOOM / scale
    for key in reversed(text):
        if key == " ":
            x -= 4 * scale
            continue
        master = tr._masters()[font][key]
        x -= master.shape[1] / step + 1.5 * scale
        move = np.float32([[step, 0, -x * step], [0, step, (tr.ZOOM * tr.BASE * 1.5) - (18 * scale + y_phase) * step]])
        fine = cv2.warpAffine(master, np.float32([[step / 8, 0, move[0, 2]], [0, step / 8, move[1, 2]]]), (width * 8, height * 8),
                              flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        fine = cv2.dilate(fine, np.ones((3, 2), np.uint8))
        cover = np.maximum(cover, cv2.resize(fine, (width, height), interpolation=cv2.INTER_AREA) / 255)
    color = np.array((0, 0, 255) if red else (255, 255, 255))
    return (background * (1 - cover[..., None]) + color * cover[..., None]).astype(np.uint8)


def _keys(seconds):
    hours, minutes, rest = seconds // 3600, seconds % 3600 // 60, seconds % 60
    out = []
    for number, unit in ((hours, "hour"), (minutes, "bun"), (rest, "cho")):
        if number or unit == "cho":
            out += [*str(number), unit, " "]
    return out[:-1]


@pytest.mark.parametrize("font", tr.FONTS)
@pytest.mark.parametrize("percent", [110, 120, 125, 135, 150, 165])
def test_every_digit_reads_or_stays_empty(font, percent):
    """그림에 없던 숫자(2·6·8·9·시간)와 중간 크기: 대부분 읽고, 못 읽으면 비운다 — 틀린 값은 없다."""
    scale, rng = percent / 100, random.Random(percent)
    reader = tr.RenderReader(text_scales(round(ICON * scale)))
    texture = _panel()[700:700 + round(29 * scale), 60:60 + round(150 * scale)].astype(float)
    right, line = 0, rng.random()  # 밑줄 자리는 한 화면에서 늘 같다(125% 그림 여섯 줄)
    values = [68, 92, 126, 189, 258, 347, 486, 529, 603, 799, 1286, 1748, 2389, 3599, 5316, 7196] + [rng.randrange(3600) for _ in range(24)]
    for seconds in values:
        strip = _paint(_keys(seconds), font, scale, rng.random(), line, np.minimum(texture * rng.uniform(.6, 1.6), 150), rng.random() < .3)
        got = reader.read(strip)
        assert got in (seconds, None)
        right += got == seconds
    assert right >= len(values) * 0.85


def test_column_without_membership_at_125_percent():
    frame = _screen()
    frame[200 + 300:200 + 330, 3400:3430] = 40  # 기준 버프(프리미엄 배틀 멤버십)를 지움
    trace = {}
    x, _y, w, _h = locate_icon_column(frame, diagnostics=trace)
    assert trace["icon_size"] == 20 and abs(x - 3402) <= 1 and w == 380


def test_status_says_size_not_missing(monkeypatch):
    from mabinogi_addon import autofind_regions
    from mabinogi_addon.ui import main_window as mw
    monkeypatch.setattr(mw, "_feature_region", lambda key: (0, 0, 1, 1))
    monkeypatch.setattr(autofind_regions, "source", lambda key: "auto")
    window = SimpleNamespace(buff_controller=SimpleNamespace(item_count=0), _watcher=SimpleNamespace(is_game_active=lambda: True),
                             _STATUS_WARN="w", _STATUS_OK="o", _STATUS_MUTED="m")

    def status(**state):
        window._engine = SimpleNamespace(**{"favorites": None, "anchor_seen": True, "time_unreadable": False, "scale": 1.0,
                                            "size_unreadable": False, **state})
        return mw.MainWindow._buff_status(window)[0]
    unread = "자리는 찾았는데 내용을 읽지 못해요. 화면을 보내 주시면 고칠게요"   # 까닭을 추측하거나 게임 설정을 바꾸라고 하지 않음(명세 4부)
    assert status(anchor_seen=False, size_unreadable=True) == unread
    assert "기준 버프 미검출" in status(anchor_seen=False)
    assert status(time_unreadable=True, scale=1.25) == status(time_unreadable=True) == unread
