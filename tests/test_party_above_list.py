"""버프 영역이 파티창까지 덮을 때 — 연주하면 파티원 줄에도 같은 아이콘이 떠서 내 목록의 전장의 서곡·행진곡이 늦게 뜨던 것.

01-01 테스터 문의(0.78.0) '전장과 행진곡이 부른 직후에 바로 안 뜨고 시간이 좀 지난 뒤에'. 실제 화면(233838)의 상태목록을 파티창 바로 아래로
옮겨 붙이고 파티원 네 명의 버프 아이콘(가로 18px·줄 22px)을 그려 만든다."""
from functools import lru_cache

import cv2
import numpy as np
import pytest
from test_hand_cut_icons import bundled
from test_slot_grid import load

from mabinogi_addon.detect.slot_grid import BuffColumn, IconSheet
from mabinogi_addon.tracker import BuffEngine

SONGS = ("overture_of_the_battlefield", "march")
MINE = ["premium_battle", *SONGS, "vivace", "sharp", "fortification"]
PANEL = (slice(417, 1019), slice(2, 304))  # 상태목록창
MARCH = (705, 16)                          # 그 화면의 행진곡 아이콘(y, x)
SEPARATOR = 542                            # 옮겨 붙인 뒤 즐겨찾기 구분선 y


@lru_cache(maxsize=1)
def lists():
    """(노래 두 줄이 없는 목록, 있는 목록)"""
    on = load("스크린샷 2026-11-06 233838.png").copy()
    y, x = MARCH
    on[y - 24:y - 8, x:x + 16] = bundled("buff")[SONGS[0]][:, :, :3]
    off = on.copy()
    top = y - 28
    off[top:PANEL[0].stop - 48] = on[top + 48:PANEL[0].stop]
    return off, on


def scene(source, dx, party, anchor=True, separator=True):
    frame = load("스크린샷 2026-11-06 233838.png").copy()
    frame[:, :520] = cv2.GaussianBlur(np.random.default_rng(3).integers(40, 200, (frame.shape[0], 520, 3), np.uint8), (0, 0), 6)
    frame[359:961, 2 + dx:304 + dx] = source[PANEL]
    for row, buffs in enumerate(party):
        for k, bid in enumerate(buffs):
            frame[168 + 22 * row:184 + 22 * row, 143 + 18 * k:159 + 18 * k] = bundled("buff")[bid][:, :, :3]
    if not anchor:
        strip = frame[300:1100, 140:200]
        _, score, _, at = cv2.minMaxLoc(cv2.matchTemplate(strip, bundled("buff")[MINE[0]][:, :, :3], cv2.TM_CCOEFF_NORMED))
        assert score > 0.9
        strip[at[1]:at[1] + 16, at[0]:at[0] + 16] = 30
    if not separator:
        frame[SEPARATOR - 3:SEPARATOR + 5, 2 + dx:304 + dx] = frame[SEPARATOR - 4, 2 + dx:304 + dx]
    return frame[6:1409, 160:464].copy()


def parties(position):
    base = ["vivace", "sharp", "fortification"]
    return [base] * 4, [base[:position] + list(SONGS) + base[position:]] * 4


def shown_after(before, after, ticks=10):
    """{노래: 바뀐 뒤 몇 초 만에 떴나}, 엔진"""
    templates = bundled("buff")
    engine = BuffEngine({b: templates[b] for b in MINE}, MINE, anchor_id=MINE[0], favorites=True,
                        reference_templates={b: t for b, t in templates.items() if b not in MINE})
    seen = {}
    for i in range(30 + ticks):
        entries = engine.tick(before if i < 30 else after, now=i * 0.05, foreground=True).entries
        for bid in {e.buff_id for e in entries} & set(SONGS):
            seen.setdefault(bid, round((i - 29) * 0.05, 2))
    return seen, engine


@pytest.mark.parametrize("anchor", [True, False])
@pytest.mark.parametrize("part", range(6))
def test_my_songs_show_at_once_below_party_window(part, anchor):
    """상태목록과 파티창이 가로로 어떻게 어긋나든(0~17px), 파티원 줄 어디에 노래가 끼든, 기준 버프가 있든 없든 0.5초 안에."""
    off, on = lists()
    for dx in range(145 + part, 163, 6):
        for position in range(3):
            quiet, song = parties(position)
            seen, engine = shown_after(scene(off, dx, quiet, anchor), scene(on, dx, song, anchor))
            assert set(seen) == set(SONGS) and 0 < min(seen.values()) and max(seen.values()) <= 0.5, (dx, position, seen)
            assert abs(engine.favorites.separator - (SEPARATOR - 6)) <= 1
            assert all(row.y > 250 for row in engine.favorites.rows.values()), (dx, engine.favorites.rows)  # 파티창 줄을 기억하지 않음


@pytest.mark.parametrize("anchor", [True, False])
@pytest.mark.parametrize("separator", [True, False])
def test_party_songs_are_not_mine(separator, anchor):
    """파티원만 받고 나는 안 받았으면 뜨지 않는다. 즐겨찾기 구분선이 없는 목록에서도 내 것은 바로 뜬다."""
    off, on = lists()
    for dx in (145, 148, 154, 161, 163):
        quiet, song = parties(1)
        before = scene(off, dx, quiet, anchor, separator)
        assert shown_after(before, scene(off, dx, song, anchor, separator), 30)[0] == {}, dx
        seen, _ = shown_after(before, scene(on, dx, song, anchor, separator))
        assert set(seen) == set(SONGS) and max(seen.values()) <= 0.5, (dx, seen)


def test_single_party_icon_is_told_by_row_spacing():
    """파티원마다 아이콘이 하나뿐이면 옆 칸 대신 줄 간격(22px)으로 가른다. 한 줄에 하나씩 24px인 목록은 그대로."""
    icon, sheet = bundled("buff")["march"][:, :, :3], IconSheet(bundled("buff"))
    for pitch, expected in ((22, 0), (24, 4)):
        image = np.random.default_rng(5).integers(20, 60, (200, 120, 3), np.uint8)
        for row in range(4):
            image[20 + row * pitch:36 + row * pitch, 30:46] = icon
        assert len(BuffColumn(sheet).read(image[:, :50], 0.0, image)) == expected


def test_unseen_registered_icons_stay_cheap():
    """화면에 없는 직접 등록 아이콘이 많아도 매번 모두 훑지 않는다(하나씩 돌아가며)."""
    rng = np.random.default_rng(1)
    mine = {f"나의{i}": cv2.GaussianBlur(rng.integers(0, 255, (18, 18, 3), np.uint8), (0, 0), 1.2) for i in range(12)}
    sheet = IconSheet({**bundled("buff"), **mine}, hand_cut=frozenset(mine))
    column, region, scanned = BuffColumn(sheet, "premium_battle"), scene(lists()[1], 148, parties(0)[0]), []
    spots = sheet.spots
    sheet.spots = lambda gray, numbers=None: scanned.append(len(sheet.ids if numbers is None else numbers)) or spots(gray, numbers)
    for i in range(20):
        column.read(region[:, :50], i * 0.05, region)
    assert scanned[-10:] == [1] * 10
