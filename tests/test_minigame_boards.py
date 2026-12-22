"""미니게임 판 만들기·힌트(docs/minigame-spec.md 7·8절) — 답이 하나인지는 만들 때와 다른 방법으로 다시 푼다."""
from __future__ import annotations

import random
import threading

import pytest

from mabinogi_addon.character import roster
from mabinogi_addon.minigame import fence, number_fill, seats
from mabinogi_addon.minigame.common import Cancelled, clock, josa, solve_with_hints
from mabinogi_addon.minigame.games import FEN, GAMES, NUM, SEA, practice_total, preview_state

SEEDS = (1, 2, 3)


def boards(game, level):
    return [game.rules.make(level, random.Random(seed)) for seed in SEEDS]


# ---- 다른 풀이기 -----------------------------------------------------------------------------------
def cover_solutions(board, limit=2):
    """숫자: '칸·줄·상자마다 한 번'을 조건 목록으로 바꿔 푸는 덮기 방식."""
    n, bh, bw = board["n"], board["bh"], board["bw"]
    rows = {}
    for r in range(n):
        for c in range(n):
            for k in range(1, n + 1):
                rows[r, c, k] = (("cell", r, c), ("row", r, k), ("col", c, k), ("box", r // bh, c // bw, k))
    cols: dict = {}
    for row, needs in rows.items():
        for need in needs:
            cols.setdefault(need, set()).add(row)

    def take(row):
        removed = []
        for need in rows[row]:
            for other in cols[need]:
                for n2 in rows[other]:
                    if n2 != need:
                        cols[n2].discard(other)
            removed.append(cols.pop(need))
        return removed

    def give(row, removed):
        for need in reversed(rows[row]):
            cols[need] = removed.pop()
            for other in cols[need]:
                for n2 in rows[other]:
                    if n2 != need:
                        cols[n2].add(other)

    for i, v in enumerate(board["g"]):
        if v != "0":
            take((i // n, i % n, int(v)))
    found, picked = [], []

    def go():
        if len(found) >= limit:
            return
        if not cols:
            found.append(dict(((r, c), k) for r, c, k in picked))
            return
        need = min(cols, key=lambda k: len(cols[k]))
        for row in list(cols[need]):
            picked.append(row)
            removed = take(row)
            go()
            give(row, removed)
            picked.pop()
    go()
    return found


def line_solutions(board, limit=2):
    """울타리: 칸을 칠하지 않고 선을 하나씩 정해 가며(점마다 0개나 2개) 고리 하나인 답을 찾는다."""
    f = fence.shape(board["n"])
    rules = [(lines, (0, 2)) for lines in f.dot] + [(f.cell[i], (int(k),)) for i, k in enumerate(board["c"]) if k != "."]
    of = [[] for _ in f.ends]
    for rule in rules:
        for j in rule[0]:
            of[j].append(rule)
    found = []

    def spread(x, todo):
        while todo:
            lines, totals = todo.pop()
            on, free = sum(x[j] == 1 for j in lines), [j for j in lines if x[j] < 0]
            fits = [t for t in totals if on <= t <= on + len(free)]
            if not fits:
                return False
            value = 0 if fits == [on] else 1 if fits == [on + len(free)] else None
            if value is not None:
                for j in free:
                    x[j] = value
                    todo.extend(of[j])
        return True

    def closed(x):
        """(이미 닫힌 고리 수, 고리에 들지 않은 선이 있는지)"""
        near = {}
        for j, (a, b) in enumerate(f.ends):
            if x[j] == 1:
                near.setdefault(a, []).append(b)
                near.setdefault(b, []).append(a)
        rings, loose, seen = 0, False, set()
        for start in near:
            if start in seen:
                continue
            part, todo = {start}, [start]
            while todo:
                for b in near[todo.pop()]:
                    if b not in part:
                        part.add(b)
                        todo.append(b)
            seen |= part
            if all(len(near[a]) == 2 for a in part):
                rings += 1
            else:
                loose = True
        return rings, loose

    def go(x):
        if len(found) >= limit:
            return
        rings, loose = closed(x)
        if rings > 1 or rings and loose:
            return
        if -1 not in x:
            if rings == 1:
                found.append(tuple(x))
            return
        j = max((j for j in range(len(x)) if x[j] < 0), key=lambda j: sum(x[i] == 1 for d in f.ends[j] for i in f.dot[d]))
        for v in (1, 0):
            y = x[:]
            y[j] = v
            if spread(y, list(of[j])):
                go(y)
    x = [-1] * len(f.ends)
    if spread(x, list(rules)):
        go(x)
    return found


def permutation_solutions(board):
    from itertools import permutations
    n, regions = board["n"], board["R"]
    return [p for p in permutations(range(n)) if all(abs(a - b) > 1 for a, b in zip(p, p[1:]))
            and len({regions[r * n + c] for r, c in enumerate(p)}) == n]


# ---- 만든 판 -------------------------------------------------------------------------------------
@pytest.mark.parametrize("level,size,given", [(0, 6, 16), (1, 9, 40), (2, 9, 32)])
def test_number_boards(level, size, given):
    for b in boards(NUM, level):
        assert b["n"] == size and size * size - b["g"].count("0") == given
        found = cover_solutions(b)
        assert len(found) == 1 and "".join(str(found[0].get(divmod(i, size), b["g"][i])) for i in range(size * size)) == b["s"]
        assert level == 2 or solve_with_hints(number_fill, b)


@pytest.mark.parametrize("level,size,given", [(0, 5, 14), (1, 7, 30), (2, 7, 22)])
def test_fence_boards(level, size, given):
    for b in boards(FEN, level):
        assert b["n"] == size and size * size - b["c"].count(".") == given
        assert line_solutions(b) == [tuple(int(v == fence.LINE) for v in fence.answer(b))]
        assert level == 2 or solve_with_hints(fence, b)


@pytest.mark.parametrize("level,size", [(0, 6), (1, 8), (2, 8)])
def test_seat_boards(level, size):
    for b in boards(SEA, level):
        assert b["n"] == size and permutation_solutions(b) == [tuple(int(c) for c in b["p"])]
        rows = [[int(b["R"][r * size + c]) for c in range(size)] for r in range(size)]
        assert all(seats.region_connected(size, rows, k) and b["R"].count(str(k)) >= 2 for k in range(size))
        assert len(set(b["w"])) == size
        assert solve_with_hints(seats, b) == (level != 2)   # 보통은 여러 수를 내다봐야 하는 판
        assert seats.min_gap(b) > 25   # 레나-비요른(약 23)처럼 가까운 색은 이웃하지 않는다


def test_every_new_board_differs():
    assert len({number_fill.make(0, random.Random())["g"] for _ in range(5)}) == 5


def test_cancel_stops_making():
    stop = threading.Event()
    stop.set()
    for game in GAMES.values():
        with pytest.raises(Cancelled):
            game.rules.make(1, random.Random(1), stop.is_set)


def test_ian_is_brown_only_here():
    assert seats.color("이안") == "#8A5A3C"
    colors = {c.name: c.color for c in roster.ROSTER}
    assert colors["이안"] == "#3B5B9A"
    assert all(seats.color(n) == colors[n] for n in seats.NAMES if n != "이안")


# ---- 힌트·누르기 ----------------------------------------------------------------------------------
@pytest.mark.parametrize("game", GAMES.values(), ids=lambda g: g.key)
def test_hints_always_true_and_reach_the_end(game):
    """틀린 힌트가 없고(정답과 같음), 보통 판도 힌트를 이어 누르면 끝난다."""
    for level in range(3):
        b = game.rules.make(level, random.Random(9))
        state = game.rules.init(b)
        for _ in range(400):
            if game.rules.done(b, state):
                break
            h = game.rules.hint(b, state)
            assert h.action != "clear" and h.text and h.cells
            game.rules.apply(b, state, h)
        assert game.rules.done(b, state)


def test_wrong_move_is_pointed_out_first():
    b, s = NUM.practice, number_fill.init(NUM.practice)
    i = b["g"].index("0")
    number_fill.put(b, s, i, 1 if b["s"][i] != "1" else 2)
    assert number_fill.hint(b, s).action == "clear" and number_fill.hint(b, s).cells == [i]
    b, s = FEN.practice, fence.init(FEN.practice)
    j = fence.answer(b).index(fence.CROSS)
    s["e"][j] = fence.LINE
    assert fence.hint(b, s).cells == [j] and fence.hint(b, s).action == "clear"
    b, s = SEA.practice, seats.init(SEA.practice)
    s["x"][0] = seats.SEAT
    assert seats.hint(b, s).text.startswith("아리아는 여기가 아니에요")


def test_number_memo_and_erase():
    b, s = NUM.practice, number_fill.init(NUM.practice)
    assert not number_fill.put(b, s, 0, 3)            # 처음부터 있던 숫자
    assert number_fill.put(b, s, 1, 3, memo=True) and s["m"][1] == 0b100
    assert number_fill.put(b, s, 2, 3) and s["m"][1] == 0   # 같은 줄에 넣으면 메모에서 지움
    assert number_fill.put(b, s, 1, 3) and number_fill.bad(b, s) >= {1, 2}
    assert number_fill.put(b, s, 1, 3) and s["v"][1] == 0   # 같은 숫자를 한 번 더 = 지우기


def test_seat_press_cycle():
    b, s = SEA.practice, seats.init(SEA.practice)
    seen = []
    for _ in range(3):
        seats.press(b, s, 0)
        seen.append(s["x"][0])
    assert seen == [seats.CROSS, seats.SEAT, 0]
    s["x"][5] = seats.SEAT
    seats.press(b, s, 0)          # 자동 ×가 있는 칸은 바로 동행
    assert s["x"][0] == seats.SEAT and seats.bad(b, s) == {0, 5}
    s["x"][0] = 0
    seats.press(b, s, 0, auto=False)
    assert s["x"][0] == seats.CROSS
    seats.press(b, s, 0, right=True)
    assert s["x"][0] == 0
    assert seats.hint(b, {"x": [0] * 5 + [2] + [0] * 10}, auto=False).action in ("x", "clear")


def test_practice_and_preview():
    assert [practice_total(g) for g in GAMES.values()] == [4, 4, 5]
    assert fence.done(FEN.preview, preview_state(FEN)) and not number_fill.done(NUM.preview, preview_state(NUM))


def test_words():
    assert josa("다래", "은", "는") == "다래는" and josa("Starline", "은", "는") == "Starline은" and josa(7, "이", "가") == "7이"
    assert clock(65.9) == "01:05"
