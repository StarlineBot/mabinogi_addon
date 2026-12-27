"""생각 없이 하는 가벼운 게임 셋(docs/minigame-spec.md 15절) — 규칙만, 화면 없음. 숫자·모습은 시험판(trial/) 그대로.

쏟은 것 담기(40초) · 짝 맞추기(시간 제한 없음) · 비눗방울 터뜨리기(30초). 져도 벌이 없고 기록도 남기지 않는다.
셋 다 같은 모양: step(초) → 그대로 진행, done = 끝남, result(물건 이름) = 끝났을 때 한 줄.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

W, H = 784, 500          # 놀이판(논리 px)
GROUND = 452             # 발이 닿는 높이
STAND = 230              # 동행 키
BASKET_Y = GROUND - round(STAND * .4)
POPUP = .6               # +1·터지는 표시가 떠 있는 시간


@dataclass(frozen=True)
class Light:
    key: str
    name: str
    about: str
    tip: str
    length: str


LIGHT = {g.key: g for g in (
    Light("catch", "쏟은 것 담기", "동행이 쏟은 것을 바구니로 받는 게임이에요. 마우스를 좌우로 움직이면 동행이 따라 걸어요.",
          "마우스를 좌우로 움직여 떨어지는 것을 바구니에 담아요.", "한 판 40초"),
    Light("pairs", "짝 맞추기", "뒤집힌 카드에서 같은 얼굴을 두 장씩 찾는 게임이에요.",
          "카드를 두 장씩 뒤집어 같은 얼굴을 찾아요.", "시간 제한 없음"),
    Light("pop", "비눗방울 터뜨리기", "떠오르는 비눗방울을 터뜨리는 게임이에요. 실패가 없어요.",
          "방울을 누르거나, 누른 채 문질러서 터뜨려요.", "한 판 30초"),
)}
# 동행마다 쏟는 것(15-1절 표) — 그림은 assets/minigame/light/<이름>.png
ITEMS = {"아리아": "꽃송이", "레나": "마나 구슬", "다래": "사탕", "이안": "편지", "시엘": "시집", "베르타": "보석",
         "비요른": "장작", "Starline": "별", "모나": "과자"}


@dataclass
class Popup:
    """잠깐 떴다 사라지는 표시 — r이 있으면 방울 터짐, 없으면 +1."""
    x: float
    y: float
    r: float = 0.0
    color: str = ""
    t: float = 0.0


@dataclass
class Item:
    x: float
    speed: float
    angle: float
    spin: float
    y: float = -26.0
    rest: float = 0.0    # 바닥에 떨어진 뒤 지난 시간(놓친 것)


class Catch:
    LENGTH, ALL, FULL = 40.0, 28, 24
    REACH, MAX_SPEED, REST = 56, 900.0, 1.1

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng
        self.t, self.count, self.out, self._next = 0.0, 0, 0, .6
        self.x = self.target = self._last = W / 2      # 바구니 가운데
        self.facing = self._turn = 1.0                  # 1 오른쪽, -1 왼쪽(도는 동안 그 사이)
        self.phase = 0.0                                # 걷기 한 바퀴 = 1
        self.items: list[Item] = []
        self.popups: list[Popup] = []

    @property
    def left(self) -> float:
        return max(0.0, 1 - self.t / self.LENGTH)

    @property
    def done(self) -> bool:
        return self.t > self.LENGTH or (self.out >= self.ALL and not self.items and self.t > self.LENGTH - 4)

    def point(self, x: float) -> None:
        self.target = x

    def step(self, d: float) -> None:
        self.t += d
        self._next -= d
        rng = self._rng
        if self.out < self.ALL and self._next <= 0:
            self.out += 1
            self._next = 1.22
            self._last = min(W - 64, max(64, self._last + rng.uniform(-400, 400)))
            self.items.append(Item(self._last, 175 + self.t * 3.2, rng.uniform(0, 360), rng.uniform(-86, 86)))
        go = min(W - 58, max(58, self.target)) - self.x
        move = max(-self.MAX_SPEED * d, min(self.MAX_SPEED * d, go))
        self.x += move
        if abs(go) > 14:
            self._turn = math.copysign(1, go)
        self.facing += max(-13 * d, min(13 * d, self._turn - self.facing))
        self.phase = self.phase + min(abs(move) / 132, 2 * d) if abs(move) > 36 * d else 0.0
        kept = []
        for i in self.items:
            before = i.y
            i.y += i.speed * d
            i.angle += i.spin * d
            if not i.rest and before < BASKET_Y <= i.y + 6 and abs(i.x - self.x) < self.REACH:
                self.count += 1
                self.popups.append(Popup(self.x, BASKET_Y - 42))
                continue
            if i.y > GROUND - 6:
                i.y, i.spin = GROUND - 6, 0.0
                i.rest += d
                if i.rest > self.REST:
                    continue
            kept.append(i)
        self.items = kept
        _age(self.popups, d)

    def pile(self) -> int:
        """바구니에 보이는 개수 — 셋까지는 하나씩, 그 뒤는 받은 비율대로 13개까지."""
        n = self.count
        return n if n < 4 else min(13, 3 + round((n - 3) / (self.FULL - 3) * 10))

    def result(self, item: str) -> str:
        n = self.count
        if n >= self.FULL:
            return f"바구니가 가득 찼어요. {item} {n}개!"
        return f"바구니가 제법 찼어요. {item} {n}개." if n > 10 else f"{item} {n}개를 담았어요."

    def score(self, item: str) -> str:
        return f"{item} {self.count}개"


BUBBLES = ("#9fe8ff", "#ffc4e6", "#d3c6ff", "#bff5d2", "#ffe6a8")


@dataclass
class Bubble:
    x: float
    y: float
    r: float
    big: bool
    speed: float
    sway: float
    color: str
    alpha: float = 0.0


class Pop:
    LENGTH, START, MOST = 30.0, 13, 34

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng
        self.t, self.count, self._next = 0.0, 0, 0.0
        self.bubbles: list[Bubble] = []
        self.popups: list[Popup] = []
        for _ in range(self.START):
            self._add(rng.uniform(60, H - 100))

    @property
    def left(self) -> float:
        return max(0.0, 1 - self.t / self.LENGTH)

    @property
    def done(self) -> bool:
        return self.t > self.LENGTH

    def _add(self, y: float = H + 50, x: float | None = None, r: float = 0.0) -> None:
        rng = self._rng
        big = not r and rng.random() < .13
        self.bubbles.append(Bubble(rng.uniform(40, W - 40) if x is None else x, y, r or (58 if big else rng.uniform(22, 42)), big,
                                   rng.uniform(46, 98), rng.uniform(0, 6), rng.choice(BUBBLES)))

    def press(self, x: float, y: float) -> bool:
        """누르거나 문지른 곳의 방울을 터뜨림 — 큰 방울은 작은 방울 넷으로 나뉨."""
        hit = [b for b in self.bubbles if math.hypot(b.x - x, b.y - y) < b.r + 9]
        if not hit:
            return False
        self.bubbles = [b for b in self.bubbles if not any(b is h for h in hit)]
        for b in hit:
            self.count += 1
            self.popups.append(Popup(b.x, b.y, b.r, b.color))
            if b.big:
                for _ in range(4):
                    self._add(b.y + self._rng.uniform(-30, 30), b.x + self._rng.uniform(-45, 45), self._rng.uniform(20, 28))
        return True

    def step(self, d: float) -> None:
        self.t += d
        self._next -= d
        if self._next <= 0:
            self._next = .42
            if len(self.bubbles) < self.MOST:
                self._add()
        for b in self.bubbles:
            b.y -= b.speed * d
            b.alpha = min(1.0, b.alpha + d * 5)
            b.x += math.sin(self.t * 1.6 + b.sway) * 22 * d
        self.bubbles = [b for b in self.bubbles if b.y > -b.r]
        _age(self.popups, d)

    def result(self, _item: str) -> str:
        return f"방울 {self.count}개를 터뜨렸어요."

    def score(self, _item: str) -> str:
        return f"방울 {self.count}개"


@dataclass
class Card:
    who: str
    up: bool = False       # 앞면이 보이게(뒤집는 중이면 뒤집은 뒤의 모습)
    turn: float = 1.0      # 뒤집기 0 → 1(가운데에서 면이 바뀜)
    found: float = -1.0    # 짝을 찾은 뒤 지난 시간(-1 = 아직)


class Pairs:
    SIDE, TURN, BACK, FADE, END = 4, .26, .9, .42, 1.0

    def __init__(self, rng: random.Random, names=tuple(ITEMS)) -> None:
        picked = rng.sample(names, self.SIDE * self.SIDE // 2)   # 판은 4×4 그대로 — 동행이 더 많으면 매 판 여덟 명(12-27 모나로 9명)
        deck = [*picked, *picked]
        rng.shuffle(deck)
        self.cards = [Card(who) for who in deck]
        self.open: list[int] = []
        self.count, self._wait, self._end = 0, 0.0, 0.0
        self.popups: list[Popup] = []

    left = None   # 시간 제한 없음

    @property
    def done(self) -> bool:
        return self._end >= self.END

    @property
    def moving(self) -> bool:
        """그릴 것이 남았는지 — 아니면 화면이 타이머를 쉰다."""
        return (not self.done and self.count == len(self.cards) // 2) or len(self.open) == 2 or any(
            c.turn < 1 or 0 <= c.found < self.FADE + .3 for c in self.cards)

    def press(self, i: int) -> bool:
        card = self.cards[i]
        if card.found >= 0 or i in self.open:
            return False
        if len(self.open) == 2:   # 틀린 두 장이 아직 보임 — 바로 덮고 이어 감
            self._cover()
        self._flip(i, True)
        self.open.append(i)
        if len(self.open) == 2:
            a, b = (self.cards[k] for k in self.open)
            if a.who == b.who:
                a.found = b.found = 0.0
                self.open = []
                self.count += 1
            else:
                self._wait = self.BACK
        return True

    def _flip(self, i: int, up: bool) -> None:
        self.cards[i].up, self.cards[i].turn = up, 0.0

    def _cover(self) -> None:
        for k in self.open:
            self._flip(k, False)
        self.open = []

    def step(self, d: float) -> None:
        for c in self.cards:
            c.turn = min(1.0, c.turn + d / self.TURN)
            if c.found >= 0:
                c.found += d
        if len(self.open) == 2:
            self._wait -= d
            if self._wait <= 0:
                self._cover()
        if self.count == len(self.cards) // 2:
            self._end += d

    def result(self, _item: str) -> str:
        return "짝을 모두 찾았어요."

    def score(self, _item: str) -> str:
        return f"짝 {self.count} / {len(self.cards) // 2}"


def _age(popups: list, d: float) -> None:
    for p in popups:
        p.t += d
    popups[:] = [p for p in popups if p.t < POPUP]


RULES = {"catch": Catch, "pairs": Pairs, "pop": Pop}
