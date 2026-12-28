"""게임 인터페이스 크기가 100%가 아닌 화면에서 디버프·보스 체력·전투 시간·단축바 읽기(기획 12-28 확인, 사용자 '좋아 전부 보내줘').

실제 화면의 해당 부분을 배율만큼 늘려(게임이 아이콘을 늘려 그리는 방식 — 125% 테스터 화면으로 확인된 것과 같은 보간) 100%와 같은 결과가 나오는지 본다."""
import re
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import pytest

from mabinogi_addon import autofind_regions, catalog, image_io
from mabinogi_addon.detect import bar_scale, boss_hp_large
from mabinogi_addon.detect.boss_bar import locate_boss_bar, make_validator, validate_scaled
from mabinogi_addon.detect.boss_hp_reader import read_percent_frac
from mabinogi_addon.detect.halo_timer import locate_timer, read_seconds, references
from mabinogi_addon.detect.skillbar_anchor import anchor_of, compose, locate_skillbar, source_box_of
from mabinogi_addon.tracker.debuff_engine import DebuffEngine
from test_debuff_native_icons import NATIVE, _detected, entries
from test_halo_timer import TIMES
from test_halo_timer import frame as halo_frame

DATA = Path(__file__).parent / "data"
SCALES = (1.0, 1.1, 1.25, 1.5)
LARGE = SCALES[1:]
HP = {"190901": (1539, 98), "190905": (1539, 97), "190909": (1539, 94), "190911": (1539, 93), "190915": (1539, 92),
      "190926": (1539, 90), "191035": (1539, 96), "185117": (1539, 100), "185247": (1539, 100), "200614": (1540, 99),
      "200724": (1539, 25), "193901": (1540, 40), "201512": (1541, 42)}


@pytest.fixture(autouse=True)
def _reset_scale():
    bar_scale.set_current(1.0)
    yield
    bar_scale.set_current(1.0)


@lru_cache(maxsize=4)
def shot(name):
    return image_io.imread(DATA / name, cv2.IMREAD_COLOR)


def up(image, scale):
    return image if scale == 1 else cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)


@pytest.mark.parametrize("scale", (*SCALES, 1.15, 1.2, 1.3, 1.4, 1.75, 2.0))
@pytest.mark.parametrize("name", HP)
def test_boss_hp_number(name, scale):
    """키운 화면의 숫자는 소수까지 100%와 같다. 100% 크기로 줄여 원래 판독기에 넣으면 98%를 9%로 읽었다."""
    right, value = HP[name]
    screen = shot(f"스크린샷 2026-10-09 {name}.png")
    expected = read_percent_frac(screen[1248:1285, right - 521:right])
    assert expected[0] == value
    big = up(screen[1228:1305, right - 541:right + 20], scale)
    h, w = round(37 * scale), round(521 * scale)
    for shift in (-2, 0, 2):  # 영역이 바와 조금 어긋나도
        y, x = round(20 * scale) + shift, round(20 * scale)
        crop = big[y:y + h, x:x + w]
        assert bar_scale.of_box(crop.shape[1], crop.shape[0]) == scale
        assert boss_hp_large.read(crop, scale) == expected


def test_covered_or_cut_number_is_not_guessed():
    screen = shot("스크린샷 2026-10-09 190901.png")
    crop = up(screen[1248:1285, 1018:1539], 1.25)
    assert boss_hp_large.read(crop, 1.25)[0] == 98
    for x0, x1 in ((82, 73), (74, 62), (60, 52), (52, 42)):  # 앞자리·일의 자리·소수를 가림
        covered = crop.copy()
        covered[:, round(-x0 * 1.25):round(-x1 * 1.25)] = (180, 40, 130)
        got = boss_hp_large.read(covered, 1.25)
        assert got is None or got[0] == 98 or x0 == 82  # 앞자리가 통째로 안 보이면 한 자리로 보일 수밖에 없다
    assert boss_hp_large.read(crop[:, :-40], 1.25) is None
    assert boss_hp_large.read(np.zeros_like(crop), 1.25) is None
    assert boss_hp_large.read(np.full_like(crop, 255), 1.25) is None


@pytest.mark.parametrize("scale", SCALES)
@pytest.mark.parametrize("name", NATIVE)
def test_debuff_row(name, scale):
    source, x, y, _ = NATIVE[name]
    region = image_io.imread(source, cv2.IMREAD_COLOR)[y - 6:y + 22, max(0, x - 60):x + 76]
    engine = DebuffEngine(catalog.build_templates(list(entries().values())), list(entries()))
    base = _detected(engine, region)
    engine = DebuffEngine(catalog.build_templates(list(entries().values())), list(entries()))
    engine.scale_fn = lambda: scale
    got = _detected(engine, up(region, scale))
    assert name in got and got <= base  # 걸린 것은 알아보고, 100%에 없던 것을 새로 걸렸다고 하지 않는다


@pytest.mark.parametrize("scale", (*SCALES, 1.15, 1.2, 1.3, 1.75, 2.0))
@pytest.mark.parametrize("index", (1, 2, 16, 33, 48, 74))
def test_battle_time(index, scale):
    minutes, seconds = map(int, TIMES[index - 1].split(":"))
    assert read_seconds(up(halo_frame(index), scale)) == minutes * 60 + seconds


@pytest.mark.parametrize("scale", LARGE)
def test_battle_time_is_found_and_empty_screen_stays_empty(scale):
    screen = np.zeros((1440, 2560, 3), np.uint8)
    patch = up(halo_frame(1), scale)
    screen[120:120 + patch.shape[0], 1200:1200 + patch.shape[1]] = patch
    x, y, w, h = locate_timer(screen, references(), {})
    assert read_seconds(screen[y:y + h, x:x + w]) == 881
    assert read_seconds(up(halo_frame(75), scale)) is None
    assert read_seconds(np.concatenate([patch, patch], axis=1)) is None  # 둘이면 모름(100%와 같은 규칙)


@pytest.mark.parametrize("scale", LARGE)
def test_boss_bar_is_found_on_the_whole_screen(scale):
    screen = up(shot("스크린샷 2026-10-25 150822.png"), scale)
    box = locate_boss_bar(screen, make_validator())
    assert box is not None and bar_scale.of_box(*box[2:]) == scale
    assert abs(box[0] - 1018 * scale) <= 3 and abs(box[1] - 1248 * scale) <= 3
    x, y, w, h = box
    assert validate_scaled(screen[y:y + h, x:x + w], make_validator()) == scale  # 지난 자리 확인도 된다


def _enlarged(full, box, scale):
    """보스바 둘레를 게임처럼 화면 아래·가운데에 붙인 채 키운 화면과 기대 자리."""
    height, width = full.shape[:2]
    x, y, w, _ = box
    x0, x1, y0 = max(0, x - 150), min(width, x + w + 150), y - 110
    piece = up(full[y0:, x0:x1], scale)
    left, top = round(width / 2 + (x0 - width / 2) * scale), round(height + (y0 - height) * scale)
    out = full.copy()
    piece = piece[max(0, -top):, max(0, -left):]
    left, top = max(0, left), max(0, top)
    piece = piece[:height - top, :width - left]
    out[top:top + piece.shape[0], left:left + piece.shape[1]] = piece
    return out, (round(width / 2 + (x - width / 2) * scale), round(height + (y - height) * scale))


# 125%에서 못 찾거나 아랫줄·틀린 값으로 잡던 화면(QA 12-28): 짧은 이름(펠롬)·두 줄 보스바·폭 518·바닥과 이어진 바·13px 숫자
HARD = {"스크린샷 2026-10-18 001541.png": (42, "25"), "스크린샷 2026-10-18 001216.png": (87, "39"),
        "스크린샷 2026-10-18 001307.png": (75, "71"), "스크린샷 2026-10-09 201512.png": (42, "04"),
        "스크린샷 2026-10-18 001801.png": (8, "49"), "스크린샷 2026-11-06 233618.png": (55, "00"),
        "image03.png": (100, "00"), "image04.png": (100, "00"), "스크린샷 2026-10-31 174946.png": (55, "05"),
        "스크린샷 2026-10-31 174933.png": (100, "00"), "mabinogi_2026_10_30_213520.png": (76, "52"),
        "스크린샷 2026-11-06 233616.png": (55, "00"), "스크린샷 2026-10-09 200614.png": (99, "99"),
        "스크린샷 2026-10-09 185152.png": (100, "00")}


@pytest.mark.parametrize("name", HARD)
def test_hard_boss_bars_are_found_at_every_scale(name):
    full = shot(name)
    base = locate_boss_bar(full, make_validator())
    for scale in LARGE:
        screen, (x, y) = _enlarged(full, base, scale)
        box = locate_boss_bar(screen, make_validator())
        assert box is not None and abs(box[0] - x) <= 5 and abs(box[1] - y) <= 5, (scale, box, (x, y))
        assert bar_scale.of_box(*box[2:]) == scale
        assert boss_hp_large.read(screen[box[1]:box[1] + box[3], box[0]:box[0] + box[2]], scale) == HARD[name]


def test_upper_row_is_the_boss_even_when_its_health_is_low():
    """고목의 페타크 14.99 / 고대의 의지 100 — 윗줄은 채움이 짧아 띠로 안 잡힌다. 디버프는 윗줄 위에 있다."""
    full = shot("스크린샷 2026-11-06 233838.png")
    for scale in LARGE[1:]:
        screen, (_, lower) = _enlarged(full, (1018, 1252, 521, 37), scale)
        x, y, w, h = locate_boss_bar(screen, make_validator())
        assert 34 * scale <= lower - y <= 40 * scale and boss_hp_large.read(screen[y:y + h, x:x + w], scale) == (14, "99")


def test_covered_upper_row_does_not_make_the_lower_row_the_boss():
    full = shot("스크린샷 2026-11-06 233618.png")
    x, y, w, h = locate_boss_bar(full, make_validator())
    screen, (left, top) = _enlarged(full, (x, y, w, h), 1.25)
    screen[top + 8:top + 36, left + 560:left + 640] = (0, 200, 230)  # 윗줄 숫자를 가림
    box = locate_boss_bar(screen, make_validator())
    assert box is None or abs(box[1] - top) <= 5


def test_upper_row_is_the_boss_at_100_too():
    """100%에서도 윗줄(1215)이 보스 — 아랫줄(1252)을 잡으면 그 위에서 잘라 낸 디버프 줄이 빗나가 걸린 디버프가 모두 '안 걸림'."""
    full = shot("스크린샷 2026-11-06 233838.png")
    diagnostics = {}
    x, y, w, h = locate_boss_bar(full, make_validator(), diagnostics=diagnostics)
    assert (w, h) == (521, 37) and abs(x - 1018) <= 2 and abs(y - 1215) <= 1 and diagnostics["rejection"] is None
    assert boss_hp_large.read(full[y:y + h, x:x + w], 1.0) == (14, "99")

    def debuffs(top):
        region = autofind_regions._debuff_from_boss({"x": x, "y": top, "w": w, "h": h})
        engine = DebuffEngine(catalog.build_templates(list(entries().values())), list(entries()))
        return _detected(engine, full[region["y"]:region["y"] + region["h"], x:x + w])
    assert len(debuffs(y)) >= 10 and len(debuffs(1252)) == 0


def test_covered_upper_row_at_100_does_not_make_the_lower_row_the_boss():
    screen = shot("스크린샷 2026-11-06 233618.png").copy()
    x, y, w, h = locate_boss_bar(screen, make_validator())
    screen[y + 6:y + 29, x + 440:x + 515] = (0, 200, 230)  # 윗줄 숫자를 가림
    diagnostics = {}
    assert locate_boss_bar(screen, make_validator(), diagnostics=diagnostics) is None
    assert diagnostics["rejection"] == "upper_row_unreadable"


def test_experience_bar_is_not_a_boss():
    assert locate_boss_bar(shot("스크린샷 2026-11-14 230836.png"), make_validator()) is None


@pytest.mark.parametrize("name", ("2026-10-11_123333.png", "2026-10-30_windowed_wireweb_1.png"))
@pytest.mark.parametrize("scale", SCALES)
def test_skillbar_is_found_and_whole_bar_is_copied(name, scale):
    full = shot(name)
    screen = up(full[:full.shape[0] // 3], scale)
    base = locate_skillbar(full[:full.shape[0] // 3])
    box = locate_skillbar(screen)
    assert box is not None and all(abs(a - b * scale) <= 3 * scale for a, b in zip(box, base))
    anchor = anchor_of(box, box[3] / 89)
    assert ("w" in anchor) == (scale != 1)
    x, y, w, h = source_box_of(anchor)
    assert (w, h) == tuple(box[2:])
    copied = compose(screen[y:y + h, x:x + w], (0, 0, w, h))
    bx, by, bw, bh = base
    diff = cv2.absdiff(copied, full[by:by + bh, bx:bx + bw])
    assert copied.shape == (89, 1168, 3) and float(diff.mean()) < 60  # 같은 자리(어긋나면 60 넘음)


# ---- 배율 바꾸기 ----
def test_width_decides_the_scale():
    assert bar_scale.of_width(521) == 1.0 and bar_scale.of_width(518) == 1.0 and bar_scale.of_width(523) == 1.0
    assert bar_scale.of_width(651) == 1.25 and bar_scale.of_width(573) == 1.1 and bar_scale.of_width(782) == 1.5
    assert bar_scale.of_width(647) == 1.25 and bar_scale.of_width(654) == 1.25  # 518·523의 1.25배
    assert bar_scale.fits(521, 37) and bar_scale.fits(651, 46) and not bar_scale.fits(650, 38) and not bar_scale.fits(600, 37)
    assert bar_scale.of_width(560) is None and bar_scale.of_width(300) is None
    assert bar_scale.of_box(651, 46) == 1.25
    assert bar_scale.of_box(651, 60) == 1.0  # 손으로 잡은 상자


def test_measure_keeps_the_scale_in_use_when_its_bar_is_visible():
    frame = np.zeros((49, 700, 3), np.uint8)
    frame[5:12, 20:20 + 651] = (0, 0, 200)
    assert bar_scale.measure(frame) == 1.25
    frame[30:36, :] = 0
    frame[30:36, 20:20 + 521] = (0, 0, 200)
    assert bar_scale.measure(frame, 1.0) == 1.0
    assert bar_scale.measure(np.zeros((49, 700, 3), np.uint8)) is None


@pytest.mark.parametrize("scale", LARGE)
def test_new_scale_needs_the_number_of_that_size(scale):
    screen = shot("스크린샷 2026-10-09 190909.png")
    big = up(screen[1228:1305, 998:1559], scale)
    middle, half = big.shape[0] // 2, 24
    frame = big[middle - half:middle + half + 1, round(20 * scale):round(541 * scale)]
    assert bar_scale.confirm(frame, 1.0) == scale
    assert bar_scale.confirm(frame, scale) is None  # 이미 그 배율
    native = screen[1242:1291, 1018:1539]
    assert bar_scale.confirm(native, 1.0) is None
    assert bar_scale.confirm(native, scale) == 1.0  # 다시 100%로 바꾼 사람
    # 바닥이 바와 이어져 폭이 길게 재져도 숫자 크기가 100%면 바꾸지 않는다
    wide = np.concatenate([np.full((49, round(521 * scale) - 521, 3), (180, 40, 130), np.uint8), native], axis=1)
    wide[:6] = wide[-6:] = (180, 40, 130)
    assert bar_scale.measure(wide, 1.0) == scale and bar_scale.confirm(wide, 1.0) is None


def test_no_screenshot_changes_the_scale_at_100():
    """수집한 100% 보스 화면에서는 크기가 바뀌지 않는다(바닥 색이 이어진 213520 등 포함)."""
    for name, x, y in (("mabinogi_2026_10_30_213520.png", 1658, 1967), ("스크린샷 2026-10-31 174933.png", 1018, 1248),
                       ("스크린샷 2026-12-17 231000.png", 1018, 1248), ("image04.png", 703, 818)):
        assert bar_scale.confirm(shot(name)[y - 6:y + 43, x:x + 521], 1.0) is None


NAMES = {"190909": None, "185117": "lenen_miir", "185247": "lenen_miir_hoehan", "200614": "pellom", "200724": "gomok_petak",
         "193901": "eotgallin_poinche", "201512": "pellom"}


@pytest.mark.parametrize("scale", (*LARGE, 1.15, 1.2, 1.3, 1.4, 2.0))
@pytest.mark.parametrize("name", NAMES)
def test_boss_name(name, scale):
    from mabinogi_addon.detect.boss_name_matcher import identify, identify_large, load_name_templates, load_name_variants
    templates, variants = load_name_templates(), load_name_variants()
    right = HP[name][0]
    screen = shot(f"스크린샷 2026-10-09 {name}.png")
    bar = screen[1248:1285, right - 521:right]
    assert identify(bar[:, :312], templates, variants=variants) == NAMES[name]
    big = up(screen[1228:1305, right - 541:right + 20], scale)
    for shift in (-1, 0, 1):
        y, x = round(20 * scale) + shift, round(20 * scale)
        assert identify_large(big[y:y + round(37 * scale), x:x + round(521 * scale)], scale, templates, variants) == NAMES[name]


@pytest.mark.parametrize("scale", LARGE)
@pytest.mark.parametrize("hand_drawn", (False, True))
def test_boss_tab_reads_the_large_bar(monkeypatch, scale, hand_drawn):
    """보스 탭 전체 경로: 찍기 → 배율 → 이름·체력. 손으로 잡은 영역이면 못 읽다가 폭을 재서 스스로 맞춘다."""
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from mabinogi_addon.ui.boss_tab import BossTab
    from test_boss_thread import _Watcher
    tab = BossTab(_Watcher())
    tab._timer.stop()
    screen = up(shot("스크린샷 2026-10-09 200614.png"), scale)
    x, y, w, h = 1019 * scale, 1248 * scale, 521 * scale, 37 * scale
    if hand_drawn:
        y, h = y + 2, h - 4
    else:
        bar_scale.set_current(scale)  # 자동 찾기가 알린 배율
    tab._region = {"x": round(x), "y": round(y), "w": round(w), "h": round(h)}

    def grab(gx, gy, gw, gh):
        return screen[gy:gy + gh, gx:gx + gw].copy()
    monkeypatch.setattr(tab, "INLINE_JOBS", True, raising=False)
    monkeypatch.setattr(tab, "_grab_rect", grab)
    monkeypatch.setattr(tab, "_grab_worker", grab, raising=False)
    monkeypatch.setattr("PySide6.QtGui.QGuiApplication.primaryScreen", lambda: _Screen(screen.shape[1], screen.shape[0]))
    tab._presence_wanted_fn = lambda: True
    seen = []
    for _ in range(6):
        tab._tick()
        seen.append(tab._last_raw_hp)
    assert set(seen) <= {None, 99} and seen[-1] == 99  # 크기를 맞추는 동안에도 틀린 값은 내지 않는다
    assert bar_scale.current() == scale
    assert tab._last_frame.shape[:2] in ((37, 521), (38, 521), (36, 521))


class _Screen:
    def __init__(self, w, h):
        from PySide6.QtCore import QRect
        self._rect = QRect(0, 0, w, h)

    def geometry(self):
        return self._rect

    def devicePixelRatio(self):
        return 1.0


def test_large_crop_covers_the_large_bar_and_timer():
    from mabinogi_addon.ui.autofind_v2_controller import expected_crop, find_expected
    for w, h in ((2560, 1440), (1920, 1080), (3840, 2160)):
        up_px = 263 if h <= 1080 else 193
        for scale in (1.0, *LARGE):
            x, y, cw, ch = expected_crop("boss", (0, 0, 0, 0, w, h), True)
            bar_x, bar_y = w / 2 - 261 * scale, h - up_px * scale
            assert x <= bar_x and x + cw >= bar_x + 521 * scale and y <= bar_y and y + ch >= bar_y + 37 * scale
    screen = up(shot("스크린샷 2026-10-25 150822.png"), 1.25)
    h, w = screen.shape[:2]
    x, y, cw, ch = expected_crop("boss", (0, 0, 0, 0, w, h), True)
    box = find_expected("boss", screen[y:y + ch, x:x + cw])
    assert box is not None and bar_scale.of_box(*box[2:]) == 1.25


def test_autofind_tells_the_scale():
    source = (Path(__file__).parents[1] / "src/mabinogi_addon/ui/autofind_v2_controller.py").read_text(encoding="utf-8")
    assert re.search(r"bar_scale\.set_current\(bar_scale\.of_box", source)
