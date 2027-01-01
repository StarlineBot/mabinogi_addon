"""보스 체력바 읽기(detect/boss_read, docs/boss-read-spec.md) — 화면 아래 가운데 띠에서 '%' → 숫자 → 이름, 틱마다 결과 하나.

기대값 표 tests/data/boss_read_expected.json: 게임 화면 89장(자리·값·이름)과 수집 zip 1,230조각(위 바부터 값).
zip 값 1,333개는 기획이 그림으로 모두 대조한 시제품(hp_read_new)과 전부 같고, 빈칸 71개는 보스바가 없는 조각(바닥·이펙트)이거나
소수가 없는 다른 종류의 바(unknown_hpxxx_047의 001~013)로 눈으로 확인했다."""
import json
import zipfile
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import pytest

from mabinogi_addon import image_io
from mabinogi_addon.detect import bar_scale, boss_read
from mabinogi_addon.tracker.boss_bar_value import BossBarValue

DATA = Path(__file__).parent / "data"
EXPECTED = json.loads((DATA / "boss_read_expected.json").read_text(encoding="utf-8"))
SCREENS, ZIPS = EXPECTED["screens"], EXPECTED["zips"]
PARTS = 6  # 배포 검사는 테스트 하나에 60초까지 — 화면을 나눠 본다
POINCHE, UPPER = "eotgallin_poinche_hp004_115", "unknown_hpxxx_show001_upper_197"
NEW_4K = "mabinogi_2027_01_01_173249.png"


def text(bar):
    return None if bar is None else f"{bar.whole}.{bar.frac}"


def image(name):
    return image_io.imread(DATA / name, cv2.IMREAD_COLOR)


@lru_cache(maxsize=600)
def piece(pack, name):
    with zipfile.ZipFile(DATA / f"{pack}.zip") as z:
        return cv2.imdecode(np.frombuffer(z.read(name + ".png"), np.uint8), cv2.IMREAD_COLOR)


def texts(crop, scale=1.0, **kw):
    return " ".join(text(b) for b in boss_read.find(crop, scale, **kw))


# ---- 저장 화면 전부 -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("part", range(PARTS))
def test_every_screen(part):
    """보스 화면 89장: 자리 ±2, 값·이름. 보스 없는 화면 64장: 아무것도 안 읽음."""
    wrong = {}
    for path in sorted(DATA.glob("*.png"))[part::PARTS]:
        frame = image_io.imread(path, cv2.IMREAD_COLOR)
        if frame is None or frame.shape[1] < 1200:
            continue
        found, want = boss_read.locate(frame), SCREENS.get(path.name)
        if found is None or want is None:
            if found is not None or want is not None:
                wrong[path.name] = found, want
            continue
        bar, scale = found
        if (scale, text(bar), bar.boss) != (1.0, *want[4:]) or max(abs(a - b) for a, b in zip(bar.box, want)) > 2:
            wrong[path.name] = found, want
    assert wrong == {}


def test_screens_the_old_reader_missed():
    """예전에 못 찾던 화면(작은 글꼴 · 0.00 · 15.39 · 47.65 · 10.74)과 사용자가 준 4K 화면."""
    table = {name: SCREENS[name][4] for name in ("2026-10-11_123333.png", "image1.png", "small_ui_skillbar_20261126.png")}
    assert table == {"2026-10-11_123333.png": "100.00", "image1.png": "15.39", "small_ui_skillbar_20261126.png": "0.00"}
    assert [SCREENS[f"스크린샷 2026-{s}.png"][4] for s in ("10-17 012459", "12-17 224200")] == ["0.00", "10.74"]
    assert SCREENS[NEW_4K] == [1658, 1968, 521, 37, "96.97", "lenen_miir"]
    assert len(SCREENS) == 89


@pytest.mark.parametrize("pack", sorted(ZIPS))
def test_every_collected_piece(pack):
    got = {name: texts(piece(pack, name)) for name in ZIPS[pack]}
    assert {n: (v, ZIPS[pack][n]) for n, v in got.items() if v != ZIPS[pack][n]} == {}


def test_low_hp_frames_the_user_reported():
    """6.34·6.97·6.46·6.68 — 예전엔 못 읽거나 직전 값을 흐리게 보여 주던 6%대."""
    assert [ZIPS[POINCHE][f"eotgallin_poinche_hpxxx_{n}"] for n in ("155", "156", "157", "049")] == ["7.05", "6.34", "5.46", "6.68"]
    assert ZIPS[UPPER]["gomok_petak_hpxxx_172"].split()[-1] == "6.97"


# ---- 숫자 모양 --------------------------------------------------------------------------------------------------
COLORS = {"회색": (70, 70, 70), "빨강": (40, 40, 190), "노랑": (40, 170, 200), "초록": (60, 150, 60), "파랑": (180, 110, 40), "보라": (170, 60, 120)}
ONE_DIGIT = {n: [name for name, v in ZIPS[POINCHE].items() if v.startswith(f"{n}.")] for n in range(10)}


@pytest.mark.parametrize("color", sorted(COLORS))
@pytest.mark.parametrize("digit", range(10))
def test_every_single_digit_on_every_bar_color(digit, color):
    names = ONE_DIGIT[digit]
    assert names
    for name in names:
        crop = piece(POINCHE, name)
        dark = crop.min(axis=2).astype(np.float32)[..., None]
        ink = np.clip((dark - 90) / 140, 0, 1)
        painted = (np.array(COLORS[color], np.float32) * (1 - ink) + 245 * ink).astype(np.uint8)
        assert texts(painted, names=False) == ZIPS[POINCHE][name], name


def _effect(crop, kind):
    rng = np.random.default_rng(3)
    h, w = crop.shape[:2]
    if kind == "흐림":
        return cv2.GaussianBlur(crop, (0, 0), .6)
    if kind == "흰 막":
        return cv2.addWeighted(crop, .6, np.full_like(crop, 255), .4, 0)
    noise = cv2.GaussianBlur(rng.integers(0, 255, (h // 7, w // 14, 3)).astype(np.uint8), (0, 0), 1)
    amount = {"이펙트 30": .3, "이펙트 50": .5}[kind]
    return cv2.addWeighted(crop, 1 - amount, cv2.resize(noise, (w, h), interpolation=cv2.INTER_CUBIC), amount, 0)


@pytest.mark.parametrize("kind", ["흐림", "이펙트 30", "이펙트 50", "흰 막"])
def test_covered_bars_never_read_wrong(kind):
    """덮인 조각: 틀린 값 0, 못 읽음은 전체의 2% 아래."""
    missed = total = 0
    for name, want in ZIPS[POINCHE].items():
        got = texts(_effect(piece(POINCHE, name), kind), names=False)
        assert got in ("", want), (name, got)
        total += bool(want)
        missed += bool(want) and not got
    assert missed <= total * .02, (missed, total)


def test_region_cut_six_pixels_off_still_reads():
    """찍은 조각이 바 위아래를 6px 잘라도(영역이 2~6px 어긋남) 읽고, 틀린 값은 없다."""
    missed = total = 0
    for name, want in list(ZIPS["gomok_petak_hp019_158"].items())[::4]:
        for bar in boss_read.find(piece("gomok_petak_hp019_158", name), names=False):
            whole = piece("gomok_petak_hp019_158", name)
            for shift in (-6, -4, -2, 2, 4, 6):
                top = bar.y + shift
                crop = whole[max(0, top):max(0, top) + 37]
                got = [text(b) for b in boss_read.find(crop, names=False)]
                assert set(got) <= set(want.split()), (name, shift, got)
                total += 1
                missed += text(bar) not in got
    assert missed <= total * .03, (missed, total)


@pytest.mark.parametrize("scale", [1.05, 1.1, 1.15, 1.25, 1.5, 1.75, 2.0])
def test_other_interface_sizes(scale):
    missed = total = 0
    for name, want in list(ZIPS[POINCHE].items())[::3]:
        big = cv2.resize(piece(POINCHE, name), None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
        got = texts(big, scale, names=False)
        assert got in ("", want), (name, got)
        total += bool(want)
        missed += bool(want) and not got
    assert missed <= total * .05, (missed, total)


@pytest.mark.parametrize("scale", [1.1, 1.25, 1.5, 2.0])
def test_unknown_interface_size_is_found(scale):
    """쓰던 배율이 100%인데 화면이 커짐 — 자리·배율·값을 한 번에."""
    frame = image(NEW_4K)
    big = cv2.resize(frame[-420:, 1500:2340], None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    screen = np.zeros((2160, 3840, 3), np.uint8)
    left = 1920 - big.shape[1] // 2
    screen[-big.shape[0]:, left:left + big.shape[1]] = big
    bar, found = boss_read.locate(screen)
    assert (found, text(bar), bar.boss) == (scale, "96.97", "lenen_miir")


def test_digits_are_never_guessed():
    assert boss_read.find(np.zeros((37, 521, 3), np.uint8)) == [] and boss_read.find(np.zeros((0, 0, 3), np.uint8)) == []
    for bad in (None, np.zeros((0, 0, 3), np.uint8), np.zeros((30, 30, 3), np.uint8)):
        assert boss_read.locate(bad) is None


def test_plain_places_are_not_boss_bars():
    """보스 없는 화면 아무 데나 잘라도 값이 안 나온다."""
    rng, read = np.random.default_rng(0), 0
    for path in sorted(DATA.glob("*.png"))[::5]:
        frame = image_io.imread(path, cv2.IMREAD_COLOR)
        if frame is None or frame.shape[1] < 1200 or path.name in SCREENS:
            continue
        for _ in range(25):
            x, y = int(rng.integers(0, frame.shape[1] - 569)), int(rng.integers(0, frame.shape[0] - 137))
            read += bool(boss_read.find(frame[y:y + 137, x:x + 569]))
    assert read == 0


@pytest.mark.parametrize("name,places", [("스크린샷 2026-10-12 024008.png", [(1628, 1100), (1628, 1214)]),
                                         ("스크린샷 2026-10-09 195115.png", [(1221, 710)])])
def test_field_places_that_used_to_show_a_bar(name, places):
    """보스전이 아닌데 오버레이가 뜨던 세 자리(1%·7%·17%로 읽힘, 기획 재현)."""
    frame = image(name)
    for x, y in places:
        assert boss_read.find(frame[y - 60:y + 97, max(0, x - 24):x + 545]) == [], (x, y)


# ---- 이름 -----------------------------------------------------------------------------------------------------
def test_longer_name_wins_and_shorter_when_cut():
    x, y, w, h, *_ = SCREENS["mabinogi_2026_10_30_214648.png"]
    bar = image("mabinogi_2026_10_30_214648.png")[y:y + h, x:x + w].copy()
    assert boss_read.name_at(bar) == (True, "lenen_miir_hoehan")
    bar[:, 118:180] = bar[0, 300]
    assert boss_read.name_at(bar) == (True, "lenen_miir")  # ': 회한'이 없으면 일반 레넨


def test_lookalike_and_auxiliary_names():
    frame = image("스크린샷 2026-10-18 001801.png")  # 펠롬 아래 '어둠의 에르그' — 보스바가 아님
    bars = boss_read.find(frame[1230:1330, 992:1561])
    assert [(b.boss, text(b)) for b in bars] == [("pellom", SCREENS["스크린샷 2026-10-18 001801.png"][4])]
    assert SCREENS["스크린샷 2026-10-25 142736.png"][5] is None  # 망집의 키리아(등록 안 된 보스)


# ---- 틱마다 읽기 -------------------------------------------------------------------------------------------------
class Play:
    """앱의 0.3초 틱 흉내: 찍을 곳을 묻고 → 그만큼 잘라 → 읽기."""

    def __init__(self, home, scale=1.0):
        self.reader, self.home, self.scale, self.now = boss_read.BossReader(), home, scale, 0.0

    def __call__(self, frame, ticks=1):
        out = []
        for _ in range(ticks):
            self.now += .3
            whole = self.reader.wants_whole()
            area = self.reader.look(self.home, self.scale, (0, 0, frame.shape[1], frame.shape[0]) if whole else None)
            x, y, w, h = area
            got = self.reader.read(frame[y:y + h, x:x + w], area, self.scale, self.now, whole)
            self.scale = got.scale or self.scale
            out.append(got)
        return out


HOME = (1658, 1968, 521, 37)


@pytest.fixture(scope="module")
def four_k():
    return image(NEW_4K)


def test_first_sight_needs_two_reads_in_the_same_place(four_k):
    play, blank = Play(HOME), np.zeros_like(four_k)
    first, second = play(four_k, 2)
    assert first.bar is None and first.unsure  # 한 번 읽힌 것으로는 안 띄운다
    assert text(second.bar) == "96.97" and second.bar.boss == "lenen_miir"
    flicker = Play(HOME)
    for _ in range(5):  # 한 번씩만 읽히고 사라지면 끝내 안 뜬다
        assert flicker(four_k)[0].bar is None
        assert flicker(blank)[0].bar is None


def test_two_reads_in_different_places_do_not_show(four_k):
    moved = np.roll(four_k, -30, axis=0)
    play = Play(HOME)
    assert [r.bar for r in play(four_k) + play(moved) + play(four_k)] == [None] * 3


def test_gone_and_back_at_another_height(four_k):
    play = Play(HOME)
    play(four_k, 3)
    assert all(r.bar is None for r in play(np.zeros_like(four_k), 8))
    back = play(np.roll(four_k, -60, axis=0), 5)
    assert [text(r.bar) for r in back[-2:]] == ["96.97"] * 2 and back[-1].bar.y == 1908 and back[-1].row == -60


def test_brief_cover_keeps_reading_without_reconfirming(four_k):
    play = Play(HOME)
    play(four_k, 3)
    assert play(np.zeros_like(four_k))[0].bar is None
    assert text(play(four_k)[0].bar) == "96.97"


@pytest.mark.parametrize("shift", [-70, -35, 35, 70])
def test_bar_moving_rows_is_followed_at_once(four_k, shift):
    play = Play(HOME)
    play(four_k, 3)
    got = play(np.roll(four_k, shift, axis=0))[0]
    assert text(got.bar) == "96.97" and got.row == pytest.approx(shift, abs=1)


def test_saved_region_far_from_the_bar(four_k):
    """저장된 영역이 다른 곳이어도 화면 아래 가운데 띠에서 찾는다."""
    play = Play((1658, 1700, 521, 37))
    assert text(play(four_k, 5)[-1].bar) == "96.97"


def test_interface_size_changes_during_the_fight(four_k):
    big = cv2.resize(four_k[-700:, 1100:2740], None, fx=1.25, fy=1.25, interpolation=cv2.INTER_LINEAR)
    screen = np.zeros_like(four_k)
    left = 1920 - big.shape[1] // 2
    screen[-big.shape[0]:, left:left + big.shape[1]] = big
    play = Play(HOME)
    play(four_k, 3)
    got = play(screen, 24)
    assert play.scale == 1.25 and text(got[-1].bar) == "96.97"


def test_upper_row_is_the_boss_even_when_unreadable():
    frame = image("스크린샷 2026-11-06 233838.png")
    play = Play((1018, 1248, 521, 37))
    got = play(frame, 3)[-1]
    assert (text(got.bar), got.bar.boss) == ("14.99", "gomok_petak")
    covered = frame.copy()
    covered[1218:1247, 1448:1531] = covered[1234, 1433]
    for got in play(covered, 4):  # 아랫줄 '고대의 의지' 100.00%로 내려가지 않는다
        assert got.bar is None and got.hidden


def test_poinche_ten_to_zero_never_fades():
    """포인셰 10 → 0을 수집 순서대로: 오버레이 값이 흐려지거나 비지 않고 화면 값 그대로."""
    names = [n for n, v in ZIPS[POINCHE].items() if 41 < int(n[-3:]) < 56]
    names.sort(key=lambda n: int(n[-3:]))
    value, now, seen = BossBarValue(), 0.0, []
    for name in names:
        for _ in range(2):
            now += .3
            bar = boss_read.find(piece(POINCHE, name))[0]
            shown = value.update(bar.whole, bar.boss, now)
        seen.append(shown.value)
        assert not shown.stale and shown.value == int(float(ZIPS[POINCHE][name])), name
    assert seen[0] == 10 and seen[-1] == 0 and len(set(seen)) == 11


def test_speed(four_k):
    """평소 틱 5ms 아래(CI가 느려도 15ms 안), 첫 찾기 포함."""
    from time import perf_counter
    cv2.setNumThreads(1)
    play = Play(HOME)
    play(four_k, 3)
    x, y, w, h = area = play.reader.look(HOME, 1.0)
    crop, times = four_k[y:y + h, x:x + w].copy(), []
    for i in range(20):
        start = perf_counter()
        play.reader.read(crop, area, 1.0, play.now + .3 * i)
        times.append((perf_counter() - start) * 1000)
    assert np.median(times) < 15, times


def test_strip_covers_every_known_place():
    for name, (x, y, w, h, *_) in SCREENS.items():
        frame = image(name) if name.startswith(("mabinogi_2027", "image01", "small_ui")) else None
        if frame is None:
            continue
        for scale in (1.0, bar_scale.MAX):
            left, top, width, height = boss_read.strip_area((0, 0, frame.shape[1], frame.shape[0]), scale)
            assert left <= x and x + w <= left + width and top <= y and y + h <= top + height


def _reads(reader, image, home, times):
    out = []
    for now in times:
        x, y, w, h = reader.look(home)
        out.append(reader.read(image[y:y + h, x:x + w], (x, y, w, h), 1.0, now))
    return out


def test_unnamed_boss_moving_down_is_followed_by_its_health():
    """미등록 보스가 두 줄 → 한 줄로 내려옴: 체력이 이어지면 같은 보스라 바로 따라간다."""
    image = image_io.imread(DATA / "스크린샷 2026-10-09 190909.png")
    upper = np.roll(image, -36, axis=0)
    reader, home = boss_read.BossReader(), (1018, 1248, 521, 37)
    assert _reads(reader, upper, home, (0, .3, .6))[-1].bar.y == 1212
    assert _reads(reader, image, home, (.9, 1.2))[-1].bar.y == 1248


def test_other_bar_below_waits_until_the_boss_is_gone_for_good():
    """윗바가 통째로 안 보이고 아래에 이름 모르는 다른 바(고대의 의지 91.85)만 읽힘 — 가려진 것으로 보고 기다렸다가 6초 뒤에야 받아들인다."""
    image = image_io.imread(DATA / "스크린샷 2026-11-06 233618.png").copy()
    reader, home = boss_read.BossReader(), (1018, 1214, 521, 37)
    assert _reads(reader, image, home, (0, .3))[-1].bar.whole == 55
    image[1210:1254, 1010:1550] = (120, 230, 250)
    held = _reads(reader, image, home, np.arange(.6, 6.2, .3))
    assert all(r.bar is None and r.row == 0 for r in held)
    assert _reads(reader, image, home, (6.6, 6.9, 7.2))[-1].bar.whole == 91
