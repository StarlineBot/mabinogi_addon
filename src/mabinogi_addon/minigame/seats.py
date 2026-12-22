"""동행 자리 찾기 — 판 {n, R(칸의 구역), p(줄마다 앉는 칸), w(구역마다 캐릭터 번호)}, 상태 {x: 0 빈칸·1 ×·2 동행}.

색은 roster.py의 캐릭터 색이되 이안만 갈색(사용자 12-22 — 레나와 비슷한 파랑이라 한 구역이 잘린 것처럼 보임).
이 덮어쓰기는 이 게임 안에서만 쓴다(roster의 이안 색은 그대로).
"""
from __future__ import annotations

import sys
from functools import lru_cache

from ..character import roster
from .common import NORMAL, Cancelled, Hint, josa, solve_with_hints

KEY = "sea"
SPECS = (6, 8, 8)
NAMES = ("Starline", "다래", "레나", "이안", "아리아", "시엘", "베르타", "비요른")
COLOR_OVERRIDES = {"이안": "#8A5A3C"}
CROSS, SEAT = 1, 2


def color(name: str) -> str:
    return COLOR_OVERRIDES.get(name) or next(c.color for c in roster.ROSTER if c.name == name)


@lru_cache(maxsize=32)
def _sees(n: int, regions: str) -> tuple:
    """칸마다, 거기 앉으면 앉을 수 없게 되는 칸들."""
    cells = [(r, c) for r in range(n) for c in range(n)]
    return tuple(frozenset(j for j, (R, C) in enumerate(cells)
                           if j != i and (r == R or c == C or regions[i] == regions[j] or max(abs(r - R), abs(c - C)) <= 1))
                 for i, (r, c) in enumerate(cells))


def sees(board) -> tuple:
    return _sees(board["n"], board["R"])


def init(board) -> dict:
    return {"x": [0] * board["n"] ** 2}


def seated(state) -> list:
    return [i for i, v in enumerate(state["x"]) if v == SEAT]


def blocked(board, state) -> set:
    """앉은 동행 때문에 앉을 수 없는 칸(× 자동 표시)."""
    see = sees(board)
    out = set().union(*(see[i] for i in seated(state))) if seated(state) else set()
    return {i for i in out if state["x"][i] != SEAT}


def bad(board, state) -> set:
    see, on = sees(board), seated(state)
    return {i for i in on if any(j in see[i] for j in on)}


def done(board, state) -> bool:
    return len(seated(state)) == board["n"] and not bad(board, state)


def who(board, i: int) -> str:
    return NAMES[int(board["w"][int(board["R"][i])])]


@lru_cache(maxsize=32)
def _groups(n: int, regions: str) -> tuple:
    out = [("r", k, tuple(i for i in range(n * n) if int(regions[i]) == k)) for k in range(n)]
    out += [("가로줄", r, tuple(r * n + c for c in range(n))) for r in range(n)]
    out += [("세로줄", c, tuple(r * n + c for r in range(n))) for c in range(n)]
    return tuple(out)


def hint(board, state, auto: bool = True) -> Hint:
    n, x, see, on = board["n"], state["x"], sees(board), seated(state)

    def right(i):
        return int(board["p"][i // n]) == i % n

    wrong = next((i for i in on if not right(i)), None)
    if wrong is not None:
        return Hint(f"{josa(who(board, wrong), '은', '는')} 여기가 아니에요. 다시 찾아보세요.", [wrong], "clear")
    wrong = next((i for i, v in enumerate(x) if v == CROSS and right(i)), None)
    if wrong is not None:
        return Hint("이 칸의 ×는 다시 보세요.", [wrong], "clear")
    out = blocked(board, state)
    if not auto:
        missing = sorted(i for i in out if not x[i])
        if missing:
            return Hint("앉은 동행과 같은 줄, 같은 색, 바로 옆 칸에는 앉을 수 없어요.", missing, "x", zone=on)
    free = [i for i, v in enumerate(x) if v == 0 and i not in out]
    free_set, seated_set = set(free), set(on)
    groups = [(kind, k, cells, [i for i in cells if i in free_set])
              for kind, k, cells in _groups(n, board["R"]) if not seated_set.intersection(cells)]
    for kind, _k, cells, left in groups:
        if len(left) == 1:
            name = who(board, left[0])
            text = (f"{name} 구역에 남은 칸은 하나뿐이에요. 두 번 눌러 앉혀 주세요." if kind == "r" else
                    f"이 {kind}에 남은 칸은 하나뿐이에요. {josa(name, '이', '가')} 앉을 자리예요. 두 번 눌러 주세요.")
            return Hint(text, left, "seat", zone=list(cells))
    best = None
    for kind, k, _cells, left in groups:
        common = free_set.intersection(*(see[i] for i in left)) if left else set()
        if common:
            rank = (kind != "r", len(left))
            if best is None or rank < best[0]:
                best = (rank, kind, k, left, sorted(common))
    if best is not None:
        _rank, kind, k, left, common = best
        if kind != "r":
            text = f"이 {kind}의 누군가는 밝은 칸 중 하나에 앉아요. 어디에 앉아도 점선 칸은 막히니 ×예요."
        else:
            name = josa(NAMES[int(board["w"][k])], "은", "는")
            in_line = len({i // n for i in left}) == 1 or len({i % n for i in left}) == 1
            text = (f"{name} 밝은 칸 중 하나에 앉아요. 모두 같은 줄이라 그 줄의 다른 구역은 비어 있어요. 점선 칸에 ×를 적어 주세요."
                    if in_line else f"{name} 밝은 칸 중 하나에 앉아요. 어디에 앉아도 점선 칸은 막히니 ×예요.")
        return Hint(text, common, "x", zone=left)
    i = next(i for i in free if right(i))
    return Hint(f"여러 수를 내다봐야 하는 곳이에요. {josa(who(board, i), '이', '가')} 앉을 자리예요.", [i], "seat", guess=True)


def apply(board, state, h: Hint) -> None:
    v = {"seat": SEAT, "x": CROSS}.get(h.action, 0)
    for i in h.cells:
        state["x"][i] = v


def press(board, state, i: int, right: bool = False, auto: bool = True) -> None:
    """누를 때마다 × → 동행 → 빈칸. 자동 ×가 있는 칸은 바로 동행. 오른쪽은 ×만 켜고 끔."""
    v = state["x"][i]
    if right:
        state["x"][i] = 0 if v == CROSS else CROSS
    elif v == SEAT:
        state["x"][i] = 0
    else:
        state["x"][i] = SEAT if v == CROSS or (auto and i in blocked(board, state)) else CROSS


# ---- 만들기 ----
def solutions(n: int, regions, limit: int = 2) -> list:
    out: list = []

    def go(r, cols, regs, cur):
        if len(out) >= limit:
            return
        if r == n:
            out.append(tuple(cur))
            return
        for c in range(n):
            k = regions[r][c]
            if not cols >> c & 1 and not regs >> k & 1 and (not cur or abs(cur[-1] - c) > 1):
                go(r + 1, cols | 1 << c, regs | 1 << k, cur + [c])

    go(0, 0, 0, [])
    return out


def _near(n, r, c):
    return [(a, b) for a, b in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)) if 0 <= a < n and 0 <= b < n]


def region_connected(n: int, regions, k: int) -> bool:
    cells = {(r, c) for r in range(n) for c in range(n) if regions[r][c] == k}
    if not cells:
        return False
    start = next(iter(cells))
    seen, todo = {start}, [start]
    while todo:
        for near in _near(n, *todo.pop()):
            if near in cells and near not in seen:
                seen.add(near)
                todo.append(near)
    return len(seen) == len(cells)


def _place(n, rng):
    while True:
        p = list(range(n))
        rng.shuffle(p)
        if all(abs(a - b) > 1 for a, b in zip(p, p[1:])):
            return p


def _grow(n, p, rng):
    regions = [[-1] * n for _ in range(n)]
    for r, c in enumerate(p):
        regions[r][c] = r
    weight = [rng.random() ** 2 + .05 for _ in range(n)]
    for _ in range(n * n - n):
        edge = [(r, c, regions[a][b]) for r in range(n) for c in range(n) if regions[r][c] < 0
                for a, b in _near(n, r, c) if regions[a][b] >= 0]
        r, c, k = rng.choices(edge, [weight[e[2]] for e in edge])[0]
        regions[r][c] = k
    return regions


def _layout(n, rng, cancelled):
    """답이 하나인 (자리, 구역). 다른 답이 있으면 그 답의 칸을 옆 구역에 넘겨 없앤다."""
    while True:
        p = _place(n, rng)
        regions = _grow(n, p, rng)
        for _ in range(60):
            if cancelled is not None and cancelled():
                raise Cancelled
            others = [s for s in solutions(n, regions) if s != tuple(p)]
            if not others:
                if min(sum(row.count(k) for row in regions) for k in range(n)) >= 2:
                    return p, regions
                break
            moves = [(r, c, regions[a][b]) for r, c in enumerate(others[0]) if c != p[r]
                     for a, b in _near(n, r, c) if regions[a][b] != regions[r][c]]
            rng.shuffle(moves)
            for r, c, k in moves:
                old, regions[r][c] = regions[r][c], k
                if region_connected(n, regions, old):
                    break
                regions[r][c] = old
            else:
                break


def _lab(value: str) -> tuple:
    rgb = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb)
    xyz = ((.4124 * r + .3576 * g + .1805 * b) / .9505, .2126 * r + .7152 * g + .0722 * b,
           (.0193 * r + .1192 * g + .9505 * b) / 1.089)
    x, y, z = (v ** (1 / 3) if v > .008856 else 7.787 * v + 16 / 116 for v in xyz)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


@lru_cache(maxsize=1)
def color_distance() -> tuple:
    labs = [_lab(color(name)) for name in NAMES]
    return tuple(tuple(sum((a - b) ** 2 for a, b in zip(p, q)) ** .5 for q in labs) for p in labs)


def touching(n: int, regions) -> set:
    """맞닿은 구역 쌍. regions는 줄 목록이나 판의 R 글자."""
    at = (lambda r, c: int(regions[r * n + c])) if isinstance(regions, str) else (lambda r, c: regions[r][c])
    return {(min(at(r, c), at(a, b)), max(at(r, c), at(a, b))) for r in range(n) for c in range(n)
            for a, b in ((r + 1, c), (r, c + 1)) if a < n and b < n and at(r, c) != at(a, b)}


def min_gap(board) -> float:
    d = color_distance()
    return min(d[int(board["w"][i])][int(board["w"][j])] for i, j in touching(board["n"], board["R"]))


def _cast(n, regions, rng) -> list:
    """가까운 두 색이 이웃하지 않게 캐릭터 배정(무작위 1500번 중 이웃 최소 차이가 가장 큰 것)."""
    pairs, d = tuple(touching(n, regions)), color_distance()
    best, gap = None, -1.0
    for _ in range(1500):
        w = rng.sample(range(len(NAMES)), n)
        g = min(d[w[i]][w[j]] for i, j in pairs)
        if g > gap:
            best, gap = w, g
    return best


def _by_hints(board) -> bool:
    return solve_with_hints(sys.modules[__name__], board)


def make(level: int, rng, cancelled=None) -> dict:
    n = SPECS[level]
    while True:
        p, regions = _layout(n, rng, cancelled)
        board = {"n": n, "R": "".join(str(k) for row in regions for k in row), "p": "".join(map(str, p)),
                 "w": "".join(map(str, range(n)))}
        # 짧은 판·쉬움은 힌트로 이유를 다 말할 수 있는 판만. 보통은 크기가 쉬움과 같아 '여러 수 내다보기'가 있는 판으로(체험판과 같음)
        if _by_hints(board) != (level != NORMAL):
            continue
        board["w"] = "".join(map(str, _cast(n, regions, rng)))
        return board
