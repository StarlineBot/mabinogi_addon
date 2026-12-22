"""울타리 잇기 — 판 {n, c(숫자·'.'), s(칸의 안 1/밖 0)}, 상태 {e: 선마다 0 빈칸·1 선·2 ×}.

선 번호: 가로선 r*n+c(r 0..n), 세로선 H+r*(n+1)+c.
"""
from __future__ import annotations

import sys
from functools import lru_cache
from types import SimpleNamespace

from .common import NORMAL, Cancelled, Hint, josa, solve_with_hints

KEY = "fen"
SPECS = ((5, 14), (7, 30), (7, 22))   # 난이도: (한 변, 남길 숫자)
LINE, CROSS = 1, 2


@lru_cache(maxsize=8)
def shape(n: int) -> SimpleNamespace:
    """ends[선] = (점, 점), cell[칸] = 위·아래·왼·오른 선, dot[점] = 만나는 선, sides[선] = 양쪽 칸(바깥 = n*n)."""
    h = n * (n + 1)
    pid = lambda r, c: r * (n + 1) + c  # noqa: E731
    ends = [(pid(r, c), pid(r, c + 1)) for r in range(n + 1) for c in range(n)]
    ends += [(pid(r, c), pid(r + 1, c)) for r in range(n) for c in range(n + 1)]
    cell = [(r * n + c, (r + 1) * n + c, h + r * (n + 1) + c, h + r * (n + 1) + c + 1)
            for r in range(n) for c in range(n)]
    dot = [[] for _ in range((n + 1) ** 2)]
    for i, (a, b) in enumerate(ends):
        dot[a].append(i)
        dot[b].append(i)
    sides = [[] for _ in ends]
    for i, lines in enumerate(cell):
        for j in lines:
            sides[j].append(i)
    for s in sides:
        if len(s) < 2:
            s.append(n * n)
    return SimpleNamespace(n=n, ends=ends, cell=cell, dot=dot, sides=sides, outside=n * n)


@lru_cache(maxsize=16)
def _answer(n: int, inside: str) -> tuple:
    f = shape(n)
    at = lambda i: "0" if i == f.outside else inside[i]  # noqa: E731
    return tuple(LINE if at(a) != at(b) else CROSS for a, b in f.sides)


def answer(board) -> tuple:
    return _answer(board["n"], board["s"])


def init(board) -> dict:
    return {"e": [0] * len(shape(board["n"]).ends)}


def done(board, state) -> bool:
    return all((a == LINE) == (x == LINE) for a, x in zip(answer(board), state["e"]))


def hint(board, state, auto: bool = True) -> Hint:   # noqa: C901 — 체험판 규칙 순서 그대로
    n, f, x, ans = board["n"], shape(board["n"]), state["e"], answer(board)

    def having(lines, v):
        return [i for i in lines if x[i] == v]

    for i, v in enumerate(x):
        if v and v != ans[i]:
            return Hint("이 선은 다시 보세요." if v == LINE else "이 ×는 다시 보세요.", [i], "clear")
    clues = [(int(k), i) for i, k in enumerate(board["c"]) if k != "."]
    for k, i in clues:
        u = having(f.cell[i], 0)
        if k == 0 and u:
            return Hint("0 둘레에는 선이 없어요. 네 곳에 ×를 적어 두세요.", u, "x", zone=[i])
    for k, i in clues:
        u, on = having(f.cell[i], 0), having(f.cell[i], LINE)
        if u and len(on) < k and len(on) + len(u) == k:
            return Hint(f"남은 곳이 모두 선이어야 {josa(k, '이', '가')} 돼요. 점선을 눌러 이어 주세요.", u, "line", zone=[i])
    for i, lines in enumerate(f.dot):
        u, on = having(lines, 0), having(lines, LINE)
        if len(on) == 1 and len(u) == 1:
            return Hint("울타리는 끊기지 않아요. 이 점에서 이어질 곳은 하나뿐이에요.", u, "line", dots=[i])
    for k, i in clues:
        u, on = having(f.cell[i], 0), having(f.cell[i], LINE)
        if u and len(on) == k:
            return Hint(f"숫자 {k}만큼 선을 다 그었어요. 남은 곳은 ×예요.", u, "x", zone=[i])
    for i, lines in enumerate(f.dot):
        u, on = having(lines, 0), having(lines, LINE)
        if len(on) == 2 and u:
            return Hint("선 두 개가 만난 점에는 더 이을 수 없어요. 남은 곳은 ×예요.", u, "x", dots=[i])
    for i, lines in enumerate(f.dot):
        u, on = having(lines, 0), having(lines, LINE)
        if not on and len(u) == 1:
            return Hint("이쪽으로 가면 막다른 길이에요. 울타리가 끊기니 ×예요.", u, "x", dots=[i])
    for k, i in clues:
        r, c = divmod(i, n)
        if r in (0, n - 1) and c in (0, n - 1):
            corner = having([f.cell[i][1 if r else 0], f.cell[i][3 if c else 2]], 0)
            if k == 3 and corner:
                return Hint("구석의 3이에요. 모서리 두 선은 함께 있거나 함께 없는데, 없으면 3을 채울 수 없어요. 그래서 둘 다 선이에요.",
                            corner, "line", zone=[i])
            if k == 1 and corner:
                return Hint("구석의 1이에요. 모서리 두 선은 함께 있거나 함께 없는데, 1이면 둘 다 있을 수 없어요. 그래서 둘 다 ×예요.",
                            corner, "x", zone=[i])

    def three(r, c):
        return 0 <= r < n and 0 <= c < n and board["c"][r * n + c] == "3"

    diagonal = "3 두 개가 대각선으로 붙어 있으면, 바깥쪽 모서리는 늘 선이에요."
    for k, i in clues:
        if k != 3:
            continue
        r, c = divmod(i, n)
        a = f.cell[i]
        for near, j, pick, text in (
                (three(r, c + 1), i + 1, lambda b: (a[2], a[3], b[3]), "3 두 개가 나란히 붙어 있으면, 사이와 양쪽 바깥은 늘 선이에요."),
                (three(r + 1, c), i + n, lambda b: (a[0], a[1], b[1]), "3 두 개가 위아래로 붙어 있으면, 사이와 위아래 바깥은 늘 선이에요."),
                (three(r + 1, c + 1), i + n + 1, lambda b: (a[0], a[2], b[1], b[3]), diagonal),
                (three(r + 1, c - 1), i + n - 1, lambda b: (a[0], a[3], b[1], b[2]), diagonal)):
            u = having(pick(f.cell[j]), 0) if near else []
            if u:
                return Hint(text, u, "line", zone=[i, j])
    # 안/밖: 바깥에서 시작해 이미 정한 선을 건너며 칸의 안팎을 퍼뜨린다
    side, todo = {f.outside: 0}, [f.outside]
    around = {}
    for j, pair in enumerate(f.sides):
        if x[j]:
            for a, b in (pair, pair[::-1]):
                around.setdefault(a, []).append((b, x[j]))
    while todo:
        a = todo.pop()
        for b, v in around.get(a, ()):
            if b not in side:
                side[b] = 1 - side[a] if v == LINE else side[a]
                todo.append(b)
    for j, (a, b) in enumerate(f.sides):
        if not x[j] and a in side and b in side:
            zone = [i for i in (a, b) if i != f.outside]
            if side[a] != side[b]:
                return Hint("한쪽은 울타리 안, 다른 쪽은 밖이에요. 안과 밖 사이에는 선이 있어야 해요.", [j], "line", zone=zone)
            return Hint(f"양쪽이 모두 울타리 {'안' if side[a] else '밖'}이에요. 그 사이에는 선이 없어요.", [j], "x", zone=zone)
    # 이미 이어진 두 점을 다시 이으면 작은 울타리가 닫힌다
    root = list(range(len(f.dot)))

    def find(i):
        while root[i] != i:
            root[i] = root[root[i]]
            i = root[i]
        return i

    for j, (a, b) in enumerate(f.ends):
        if x[j] == LINE:
            root[find(a)] = find(b)
    for j, (a, b) in enumerate(f.ends):
        if not x[j] and ans[j] == CROSS and find(a) == find(b):
            return Hint("여기를 이으면 작은 울타리가 먼저 닫혀 버려요. 그래서 ×예요.", [j], "x")
    j = max((j for j in range(len(x)) if not x[j] and ans[j] == LINE),
            key=lambda j: sum(len(having(f.dot[d], LINE)) for d in f.ends[j]))
    return Hint("여러 수를 내다봐야 하는 곳이에요. 답은 선이에요.", [j], "line", guess=True)


def apply(board, state, h: Hint) -> None:
    v = {"line": LINE, "x": CROSS}.get(h.action, 0)
    for i in h.cells:
        state["e"][i] = v


# ---- 만들기: 칸을 안(1)/밖(0)으로 칠하면 그 경계가 울타리 ----
class _Paint:
    """바깥 한 겹을 두른 (n+2)×(n+2) 칸에서 칠하기로 답을 센다."""

    def __init__(self, n: int, cancelled=None) -> None:
        self.n, self.m, self._cancelled = n, n + 2, cancelled
        m = self.m
        self.size = m * m
        self.nb = [[j for j, ok in ((i - m, i >= m), (i + m, i < m * (m - 1)), (i - 1, i % m), (i + 1, i % m < m - 1)) if ok]
                   for i in range(self.size)]
        self.inner = [r * m + c for r in range(1, n + 1) for c in range(1, n + 1)]
        self.squares = [(r * m + c, r * m + c + 1, (r + 1) * m + c, (r + 1) * m + c + 1)
                        for r in range(m - 1) for c in range(m - 1)]

    def connected(self, g, v) -> bool:
        """v칸(또는 빈칸)만 밟아 확정된 v칸이 모두 이어지는가."""
        want = [i for i in range(self.size) if g[i] == v]
        if not want:
            return True
        seen, todo = {want[0]}, [want[0]]
        while todo:
            for j in self.nb[todo.pop()]:
                if j not in seen and g[j] in (v, -1):
                    seen.add(j)
                    todo.append(j)
        return all(i in seen for i in want)

    def _crossed(self, g) -> bool:   # 점에서 네 선이 만나는 모양(대각선끼리만 같은 색)
        return any(g[a] == g[d] != g[b] == g[c] for a, b, c, d in self.squares)

    def spread(self, g, clue) -> bool:
        """정해지는 칸을 끝까지 채운다. 어긋나면 False."""
        changed = True
        while changed:
            changed = False
            for i, k in clue.items():
                near, options = self.nb[i], []
                unknown = sum(g[j] < 0 for j in near)
                for me in ((0, 1) if g[i] < 0 else (g[i],)):
                    diff = sum(g[j] == 1 - me for j in near)
                    if diff <= k <= diff + unknown:
                        options.append((me, diff))
                if not options:
                    return False
                if len(options) == 1:
                    me, diff = options[0]
                    if g[i] < 0:
                        g[i], changed = me, True
                    if unknown and (diff == k or diff + unknown == k):
                        for j in near:
                            if g[j] < 0:
                                g[j], changed = (me if diff == k else 1 - me), True
            for square in self.squares:
                w = [g[i] for i in square]
                blank = w.count(-1)
                if blank == 0 and w[0] == w[3] != w[1] == w[2]:
                    return False
                if blank == 1:
                    k = w.index(-1)
                    others = [w[i] for i in range(4) if i not in (k, 3 - k)]
                    if others[0] == others[1] != w[3 - k]:
                        g[square[k]], changed = others[0], True
        return self.connected(g, 0) and self.connected(g, 1)

    def count(self, g, clue, limit: int = 2) -> int:
        if self._cancelled is not None and self._cancelled():
            raise Cancelled
        if not self.spread(g, clue):
            return 0
        unknown = [i for i in self.inner if g[i] < 0]
        if not unknown:
            return 1 if any(g[i] == 1 for i in self.inner) else 0
        i = max(unknown, key=lambda i: sum(g[j] >= 0 for j in self.nb[i]) + 2 * (i in clue))
        total = 0
        for v in (0, 1):
            h = g[:]
            h[i] = v
            total += self.count(h, clue, limit - total)
            if total >= limit:
                break
        return total

    def blank(self) -> list:
        g = [0] * self.size
        for i in self.inner:
            g[i] = -1
        return g

    def loop(self, rng) -> list:
        """구멍·끊김 없는 안쪽 덩어리 하나."""
        while True:
            g = [0] * self.size
            g[rng.choice(self.inner)] = 1
            want, size, fail = int(len(self.inner) * rng.uniform(.45, .62)), 1, 0
            while size < want and fail < 300:
                i = rng.choice(self.inner)
                touching = sum(g[j] for j in self.nb[i])
                if g[i] or not touching or (touching > 1 and rng.random() < .6):
                    fail += 1
                    continue
                g[i] = 1
                if self.connected(g, 0) and not self._crossed(g):
                    size, fail = size + 1, 0
                else:
                    g[i], fail = 0, fail + 1
            if size >= want:
                return g


def make(level: int, rng, cancelled=None) -> dict:
    n, target = SPECS[level]
    paint = _Paint(n, cancelled)
    while True:
        g = paint.loop(rng)
        clue = {i: sum(g[j] != g[i] for j in paint.nb[i]) for i in paint.inner}
        if paint.count(paint.blank(), clue) != 1:
            continue
        order = paint.inner[:]
        rng.shuffle(order)
        for i in order:
            if len(clue) <= target:
                break
            k = clue.pop(i)
            if paint.count(paint.blank(), clue) != 1:
                clue[i] = k
        if len(clue) > target:
            continue
        board = {"n": n, "c": "".join(str(clue.get(i, ".")) for i in paint.inner), "s": "".join(str(g[i]) for i in paint.inner)}
        if level == NORMAL or solve_with_hints(sys.modules[__name__], board):
            return board
