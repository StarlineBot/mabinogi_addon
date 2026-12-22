"""숫자 채우기 — 판 {n, bh, bw, g(문제), s(정답)}, 상태 {v: 숫자들, m: 메모 비트}."""
from __future__ import annotations

import sys
from functools import lru_cache

from .common import NORMAL, Cancelled, Hint, josa, solve_with_hints

KEY = "num"
# 난이도: (한 변, 상자 높이, 상자 폭, 남길 숫자)
SPECS = ((6, 2, 3, 16), (9, 3, 3, 40), (9, 3, 3, 32))


@lru_cache(maxsize=8)
def units(n: int, bh: int, bw: int) -> tuple:
    rows = [("가로줄", tuple(r * n + c for c in range(n))) for r in range(n)]
    cols = [("세로줄", tuple(r * n + c for r in range(n))) for c in range(n)]
    boxes = [("굵은 상자", tuple(r * n + c for r in range(top, top + bh) for c in range(left, left + bw)))
             for top in range(0, n, bh) for left in range(0, n, bw)]
    return tuple(rows + cols + boxes)


@lru_cache(maxsize=8)
def _peers(n: int, bh: int, bw: int) -> tuple:
    out = [set() for _ in range(n * n)]
    for _name, cells in units(n, bh, bw):
        for i in cells:
            out[i].update(cells)
    return tuple(frozenset(p - {i}) for i, p in enumerate(out))


def peers(board) -> tuple:
    return _peers(board["n"], board["bh"], board["bw"])


def init(board) -> dict:
    return {"v": [int(x) for x in board["g"]], "m": [0] * board["n"] ** 2}


def done(board, state) -> bool:
    return all(v == int(a) for v, a in zip(state["v"], board["s"]))


def bad(board, state) -> set:
    v, p = state["v"], peers(board)
    return {i for i, x in enumerate(v) if x and any(v[j] == x for j in p[i])}


def hint(board, state, auto: bool = True) -> Hint:
    n, v, p = board["n"], state["v"], peers(board)
    for i, x in enumerate(v):
        if x and x != int(board["s"][i]):
            return Hint("이 칸의 숫자는 다시 보세요.", [i], "clear")
    cand = [None if x else [k for k in range(1, n + 1) if all(v[j] != k for j in p[i])] for i, x in enumerate(v)]
    groups = units(n, board["bh"], board["bw"])
    for name, cells in groups:
        empty = [i for i in cells if not v[i]]
        if len(empty) == 1:
            k = int(board["s"][empty[0]])
            return Hint(f"이 {name}에는 {k}만 없어요. 빈칸에 들어갈 숫자는 하나뿐이에요.", empty, "num", k, list(cells))
    for name, cells in reversed(groups):
        for k in range(1, n + 1):
            spots = [i for i in cells if cand[i] and k in cand[i]]
            if len(spots) == 1:
                return Hint(f"이 {name}에서 {josa(k, '이', '가')} 들어갈 수 있는 칸은 여기뿐이에요.", spots, "num", k, list(cells))
    for i, c in enumerate(cand):
        if c and len(c) == 1:
            return Hint(f"이 칸의 가로줄·세로줄·상자에 없는 숫자는 {c[0]}뿐이에요.", [i], "num", c[0], sorted(p[i]))
    i = min((i for i, c in enumerate(cand) if c), key=lambda i: len(cand[i]))
    k = int(board["s"][i])
    return Hint(f"여러 수를 내다봐야 하는 칸이에요. 답은 {josa(k, '이에요', '예요')}.", [i], "num", k, guess=True)


def apply(board, state, h: Hint) -> None:
    for i in h.cells:
        state["v"][i] = h.value if h.action == "num" else 0
        state["m"][i] = 0


def put(board, state, i: int, k: int, memo: bool = False) -> bool:
    """i칸에 k(0 = 지우기). 처음부터 있던 숫자는 못 바꿈. 바뀌었으면 True."""
    if board["g"][i] != "0":
        return False
    if memo and k:
        state["v"][i] = 0
        state["m"][i] ^= 1 << (k - 1)
        return True
    if not k and not state["v"][i] and not state["m"][i]:
        return False
    state["v"][i] = 0 if state["v"][i] == k else k
    state["m"][i] = 0
    if state["v"][i]:   # 같은 줄·상자의 메모에서 그 숫자 지우기
        for j in peers(board)[i]:
            state["m"][j] &= ~(1 << (k - 1))
    return True


# ---- 만들기 ----
def count_solutions(grid: list, n: int, p: tuple, limit: int = 2, rng=None, cancelled=None) -> int:
    """답 개수(limit까지만). rng를 주면 무작위로 하나 채우고 grid에 남긴다."""
    if cancelled is not None and cancelled():
        raise Cancelled
    best = None
    for i in range(n * n):
        if grid[i] == 0:
            used = {grid[j] for j in p[i]}
            cand = [k for k in range(1, n + 1) if k not in used]
            if not cand:
                return 0
            if best is None or len(cand) < len(best[1]):
                best = (i, cand)
            if len(cand) == 1:
                break
    if best is None:
        return 1
    i, cand = best
    if rng is not None:
        rng.shuffle(cand)
    total = 0
    for k in cand:
        grid[i] = k
        total += count_solutions(grid, n, p, limit - total, rng, cancelled)
        if total >= limit:
            if rng is not None:
                return total   # 채우기용: 그대로 둔다
            break
    grid[i] = 0
    return total


def make(level: int, rng, cancelled=None) -> dict:
    n, bh, bw, target = SPECS[level]
    p = _peers(n, bh, bw)
    while True:
        grid = [0] * (n * n)
        count_solutions(grid, n, p, 1, rng, cancelled)
        answer, order, left = grid[:], list(range(n * n)), n * n
        rng.shuffle(order)
        for i in order:
            if left <= target:
                break
            k, grid[i] = grid[i], 0
            if count_solutions(grid[:], n, p, cancelled=cancelled) != 1:
                grid[i] = k
            else:
                left -= 1
        if left > target:
            continue
        board = {"n": n, "bh": bh, "bw": bw, "g": "".join(map(str, grid)), "s": "".join(map(str, answer))}
        if level == NORMAL or solve_with_hints(sys.modules[__name__], board):
            return board
