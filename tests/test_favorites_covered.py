"""12-28 사용자: 알트탭으로 딴 창을 보다 돌아오면 마나 실드가 몇 초~계속 꺼진 것처럼 보임.

상태목록창의 즐겨찾기 줄만 다른 창에 오래 가려지면(구분선·기준 버프는 계속 보임) 빠진 줄 기억이 150프레임 뒤 지워져,
다시 보여도 다른 줄이 흔들려 다시 맞출 때까지 안 돌아왔다(게임 안 9초·게임 밖 80초부터).
자료: 창 모드 wireweb_2(마나 실드 켜짐)·wireweb_1.
"""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from mabinogi_addon import image_io
from mabinogi_addon.catalog import available_catalog, build_templates
from mabinogi_addon.detect import detect_buffs
from mabinogi_addon.detect import favorites as fav
from mabinogi_addon.detect.status_panel import anchor_template, locate_status_region
from mabinogi_addon.tracker.engine import BuffEngine

FAST, SLOW = 0.05, 0.5   # 판독 간격(초): 게임 안·게임 밖


@pytest.fixture(scope="module")
def templates():
    return build_templates(available_catalog())


@pytest.fixture(scope="module")
def shots():
    def region(n):
        frame = image_io.imread(f"tests/data/2026-10-30_windowed_wireweb_{n}.png", cv2.IMREAD_COLOR)
        x, y, w, h = fav.widen_to_favorites(frame, locate_status_region(frame, anchor_template()))
        return frame[y:y + h, x:x + w].copy()
    return {n: region(n) for n in (1, 2)}


@pytest.fixture(scope="module")
def other_window():
    blocks = np.random.default_rng(1).integers(60, 220, (60, 20, 3), np.uint8)
    return cv2.resize(blocks, (400, 1200), interpolation=cv2.INTER_NEAREST)


class Bench:
    """FavoritesReader만 돌림(목록 아이콘 찾기는 이 버그와 무관하고 느림)."""

    def __init__(self, region, templates, other):
        self.region, self.other = region, other
        self.list_ys = [d.y for d in detect_buffs(region, templates, (0, 50))]
        self.reader = fav.FavoritesReader(templates, (0, 50))
        self.run(region, 30)
        self.rows = {b: r.y for b, r in self.reader.rows.items()}
        self.lit = {b for b, on in self.reader.on.items() if on}

    def run(self, region, frames):
        for _ in range(frames):
            self.reader.update(region, self.list_ys)

    def cover(self, ids, region=None):
        out = (self.region if region is None else region).copy()
        for bid in ids:
            y = self.rows[bid]
            out[max(0, y - 8):y + 24] = self.other[max(0, y - 8):y + 24, :out.shape[1]]
        return out

    def back_after(self, ids, region=None, limit=200):
        """돌아온 뒤 모두 켜짐으로 다시 읽히기까지 프레임 수."""
        for i in range(1, limit):
            self.run(self.region if region is None else region, 1)
            if all(self.reader.on.get(b) for b in ids):
                return i
        return None


@pytest.fixture
def bench(shots, templates, other_window):
    b = Bench(shots[2], templates, other_window)
    assert "manashield" in b.lit
    return b


@pytest.mark.parametrize("seconds, step", [(5, FAST), (9, FAST), (12, FAST), (60, SLOW), (80, SLOW), (90, SLOW), (600, SLOW)])
def test_covered_row_returns_within_a_second(bench, seconds, step):
    bench.run(bench.cover(["manashield"]), round(seconds / step))
    assert not bench.reader.on.get("manashield")          # 가려진 동안 켜짐으로 두지 않음
    assert bench.back_after(["manashield"]) <= 2          # 게임 밖 0.5초 간격이어도 1초 안


@pytest.mark.parametrize("n", [1, 2])
def test_all_lit_rows_return_together(shots, templates, other_window, n):
    b = Bench(shots[n], templates, other_window)
    assert len(b.lit) >= 2
    b.run(b.cover(b.rows), 200)
    assert not any(b.reader.on.values())
    assert b.back_after(b.lit) <= 2
    b.run(b.region, 10)
    assert {k: r.y for k, r in b.reader.rows.items()} == b.rows
    assert {k for k, on in b.reader.on.items() if on} == b.lit


@pytest.mark.parametrize("frames", [1, 3, 30, 300])
def test_covered_row_does_not_settle_on_a_lookalike(bench, frames):
    """기준 버프 줄(544)이 가려지자 비슷한 꺼진 줄(568)로 옮겨 가 굳던 것 — 짧게 가려져도 생겼다."""
    assert "premium_battle" in bench.lit
    bench.run(bench.cover(["premium_battle"]), frames)
    assert not bench.reader.on.get("premium_battle")
    assert bench.back_after(["premium_battle"]) <= 2
    assert bench.reader.rows["premium_battle"].y == bench.rows["premium_battle"]


def test_buff_that_ended_while_covered_stays_off(bench):
    """가려진 동안 꺼짐 = 줄이 회색(이름 글자 최대 127) — 자리는 되살아나도 켜짐이 아니다."""
    ended = bench.region.copy()
    y = bench.rows["manashield"]
    ended[y - 4:y + 20] = np.minimum(ended[y - 4:y + 20], 127)
    bench.run(bench.cover(["manashield"]), 200)
    bench.run(ended, 60)
    assert "manashield" in bench.reader.rows and bench.reader.on["manashield"] is False
    assert bench.back_after(["manashield"]) == 1          # 다시 걸면 바로


def test_order_swap_keeps_the_new_place(bench):
    """가려지지 않고 순서만 바꾼 경우 — 떠난 자리를 기억해도 새 자리가 그대로."""
    a, b = bench.rows["manashield"], bench.rows["vivace"]
    bench.run(_swap(bench.region, a, b), 60)
    assert abs(bench.reader.rows["manashield"].y - b) <= 1 and abs(bench.reader.rows["vivace"].y - a) <= 1
    assert bench.reader.on["manashield"] and bench.reader.on["vivace"] and not bench.reader._dropped


def _swap(region, a, b):
    out = region.copy()
    out[a - 4:a + 20], out[b - 4:b + 20] = region[b - 4:b + 20], region[a - 4:a + 20]
    return out


def test_order_changed_while_covered(bench):
    """가려진 동안 즐겨찾기 순서를 바꿈 — 예전 자리에는 안 되살리고, 게임이 앞에 오면(recheck) 새 자리로."""
    free = next(y for y in range(bench.rows["manashield"] + 24, bench.reader.separator - 24, 24)
                if all(abs(y - other) >= 12 for other in bench.rows.values()))
    moved = _swap(bench.region, bench.rows["manashield"], free)
    bench.run(bench.cover(["manashield"]), 200)
    bench.reader.recheck()
    bench.run(moved, 1)
    assert abs(bench.reader.rows["manashield"].y - free) <= 1 and bench.reader.on["manashield"]
    bench.run(moved, 300)
    assert abs(bench.reader.rows["manashield"].y - free) <= 1 and bench.reader.on["manashield"]


def test_removed_favorite_does_not_come_back(bench):
    """목록에서 잡힌 버프(즐겨찾기에서 뺌)는 빠진 자리 기억도 지운다. 구분선이 바뀌어도 비운다."""
    bench.run(bench.cover(["manashield"]), 200)
    assert "manashield" in bench.reader._dropped
    bench.reader.forget("manashield")
    assert "manashield" not in bench.reader._dropped
    bench.run(bench.region, 40)
    assert not bench.reader.on.get("manashield")


def test_long_cover_costs_no_more_remaps(bench, monkeypatch):
    """오래 가려진 줄은 한 자리만 보고, 전체 다시 맞춤(9~13ms)은 돌지 않는다. 다시 보이면 한 번."""
    calls = []
    original = fav.map_rows
    bench.run(bench.cover(["manashield"]), 250)
    monkeypatch.setattr(fav, "map_rows", lambda *a, **k: calls.append(1) or original(*a, **k))
    bench.run(bench.cover(["manashield"]), 300)
    assert calls == []
    bench.run(bench.region, 100)
    assert len(calls) == 1


def test_engine_rechecks_when_the_game_or_the_anchor_is_back(shots, templates, monkeypatch):
    engine = BuffEngine(templates, list(templates), anchor_id="premium_battle", favorites=True)
    calls = []
    monkeypatch.setattr(engine.favorites, "recheck", lambda: calls.append(1))
    region, t = shots[2], 0.0

    def ticks(frame, count, foreground=True):
        nonlocal t
        for _ in range(count):
            t += FAST
            engine.tick(frame, t, foreground=foreground)
    ticks(region, 6)
    assert calls == []
    ticks(region, 3, foreground=False)
    assert calls == []
    ticks(region, 3)
    assert calls == [1]                    # 돌아온 순간 한 번만
    y = engine.last_y("premium_battle")
    hidden = region.copy()
    hidden[y - 4:y + 20] = 0
    ticks(hidden, 3)
    ticks(region, 2)
    assert calls == [1]                    # 잠깐 깜빡임은 무시
    ticks(hidden, 12)
    ticks(region, 3)
    assert calls == [1, 1]


def test_engine_shows_mana_shield_again_after_alt_tab(shots, templates, other_window):
    """사용자 상황 그대로(엔진까지): 게임 밖에서 80초 가려졌다 돌아오면 1초 안에 다시 나온다."""
    region = shots[2]
    engine = BuffEngine(templates, list(templates), anchor_id="premium_battle", favorites=True)
    t = 0.0
    for _ in range(15):
        t += FAST
        result = engine.tick(region, t)
    assert "manashield" in {e.buff_id for e in result.entries}
    y = engine.favorites.rows["manashield"].y
    covered = region.copy()
    covered[y - 8:y + 24] = other_window[y - 8:y + 24, :region.shape[1]]
    for _ in range(165):
        t += SLOW
        result = engine.tick(covered, t, foreground=False)
    assert "manashield" not in {e.buff_id for e in result.entries}
    start = t
    while "manashield" not in {e.buff_id for e in engine.tick(region, t).entries}:
        t += FAST
        assert t - start < 1.0
