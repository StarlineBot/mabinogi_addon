"""버프·디버프 아이콘 칸을 먼저 찾고, 칸마다 등록 아이콘 전체와 한 번에 비교한다 (docs/detect-grid-spec.md).

예전에는 아이콘마다 영역 전체를 훑어 '가장 닮은 자리'의 점수로 있다/없다를 정했다 — 칸이 아닌 배경도 후보라 아이콘별 기준과
'걸림 유지' 기준이 필요했고, 다른 아이콘이 있는 칸도 닮았으면 걸림으로 봤다. 지금은
  1. 칸 자리를 정하고(디버프 = 18px 간격 가로 줄, 버프 = 세로 열) 2. 칸마다 모든 아이콘과 비교해 1등 하나만 후보로 3. 기준을 넘으면 있음.
점수는 둘: 칸 전체, 테두리 3px을 뺀 안쪽(아이콘끼리 테두리가 같아서). 비교는 밝기를 맞춘(평균 0·길이 1) 그림끼리의 곱이라 행렬곱 한 번이다.
"""
from __future__ import annotations

from typing import NamedTuple

import cv2
import numpy as np

ICON = 16
SAME = 0.95  # 아이콘끼리 이만큼 닮으면 같은 그림 — 어느 쪽인지 알 수 없으니 함께 둔다


class Limits(NamedTuple):
    whole: float
    inner: float


LEARN = Limits(0.80, 0.75)  # 직접 등록한 아이콘이 칸에서 얼마나 어긋났는지 정할 만큼 잘 맞음
DEBUFF, BUFF = Limits(0.60, 0.55), Limits(0.65, 0.65)
BLURRY = 20         # 화면에 맞춘 그림(adopt)은 칸이 이만큼 클 때(125%부터)만 다시 본다 — 110%(17.6px)는 반올림 탓에 줄이면 진짜도 0.64까지 떨어진다
STILL = Limits(0.69, 0.68)  # 큰 인터페이스의 직접 등록 아이콘을 100% 크기로 줄여 다시 볼 때(_still)


class Hit(NamedTuple):
    ids: tuple[str, ...]  # 보통 하나, 같은 그림이면 여럿
    whole: float
    inner: float
    x: int
    y: int
    exact: bool = True  # 기본 아이콘(칸과 딱 맞는 그림)이 맞았나 — 줄·열 자리의 근거


def _unit(patches: np.ndarray, per_color: bool = False) -> np.ndarray:
    """칸마다 평균을 빼고 크기를 1로 — 두 칸을 곱하면 바로 비슷한 정도(상관)가 된다.
    per_color: 평균을 색(B·G·R)마다 따로 뺀다 — 이펙트가 화면에 한 색을 덮어도(파란빛 등) 그림은 그대로 맞는다."""
    flat = patches.reshape(len(patches), -1, patches.shape[3] if per_color else 1).astype(np.float32)
    flat -= flat.mean(axis=1, keepdims=True)
    flat = flat.reshape(len(patches), -1)
    return flat / (np.sqrt(np.einsum("ij,ij->i", flat, flat))[:, None] + 1e-3)


def _rim(patches: np.ndarray) -> np.ndarray:
    """칸들의 바깥 2px 둘레만(흑백)."""
    edge = np.ones(patches.shape[1:3], bool)
    edge[2:-2, 2:-2] = False
    return patches[:, edge][:, :, None]


def _gray(image: np.ndarray) -> np.ndarray:
    return image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def _color(image: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR) if image.ndim == 2 else image[:, :, :3]


def _slack(size: int) -> int:
    """손으로 자른 그림의 한 변이 칸과 어긋날 수 있는 만큼(100%에서 2px)."""
    return -(-size // 8)


class Cut(NamedTuple):
    """직접 등록한 그림 한 장을 '이 크기의 칸에서 잘랐다'고 본 것. 어느 인터페이스 크기에서 잘랐는지 모르면 여러 장이 된다."""
    picture: np.ndarray
    cell: int   # 자를 때의 칸 한 변(100% 16, 125% 20)


_CELLS = (ICON, 20, 24, 18, 22, 28, 32)  # 인터페이스 크기 100·125·150·110·135(140)·175·200%의 칸


def _near(icon: np.ndarray, cell: int) -> bool:
    return all(abs(n - cell) <= 4 for n in icon.shape[:2])  # 네 변이 2px씩


def likely_cell(icon: np.ndarray, taken: float | None, size: int) -> int:
    """등록 그림을 자를 때의 칸 한 변. taken: 등록할 때 적어 둔 인터페이스 크기(1.25 = 125%), 모르면 None. size: 지금 화면의 칸.
    모르면 100%로 보되, 지금 칸만큼 큰 그림은 지금 크기에서 자른 것으로 본다."""
    if taken is not None and _near(icon, round(ICON * taken)):
        return round(ICON * taken)
    if icon.shape[0] >= ICON + 2 and abs(icon.shape[0] - size) <= 1:
        return size
    return ICON if _near(icon, ICON) else min(_CELLS, key=lambda cell: abs(cell - max(icon.shape[:2])))


class _HandCut:
    """직접 등록한 아이콘들 — 손으로 자른 그림은 칸과 어긋나 있어(네 변이 저마다 ±2px) 칸 위에 조금씩 옮겨 놓은 것을 모두 만들어 두고,
    칸과 겹치는 부분끼리만 견준다. 칸마다 아이콘 하나에 점수 하나.

    여러 자리를 다 인정하면 우연히 맞을 기회도 그만큼 늘어 없는 버프가 잡힌다. 그래서 가운데 자리가 아니거나 칸의 3/4보다 작은 그림은 아주 잘 맞을 때(LEARN)만
    인정하고, 그렇게 맞으면 칸에 맞춘 그림으로 바꿔 쓴다(IconSheet.adopt)."""

    def __init__(self, icons: list[list[Cut]], size: int, edge: int, per_color: bool, strict: bool = False) -> None:
        """strict: 어느 자리든 아주 잘 맞을 때만(가장 그럴듯한 크기가 아닌 쪽)."""
        self._size, self._per_color = size, per_color
        masks, whole, inner = {}, [], []
        self._owner, self._mask, self._away, self._at = [], [], [], []
        for number, cut in ((n, cut) for n, cuts in enumerate(icons) for cut in cuts):
            h, w = cut.picture.shape[:2]
            cell = cut.cell
            slack = _slack(cell)
            places = [(top, left) for top in range(-slack, slack + 1) for left in range(-slack, slack + 1)
                      if abs(top + h - cell) <= slack and abs(left + w - cell) <= slack]
            for top, left in places:  # 그림의 왼쪽 위가 (자를 때의) 칸의 (top, left)
                picture, box = self._place(cut.picture, cell, top, left)
                self._mask.append(masks.setdefault(box, len(masks)))
                self._owner.append(number)
                self._at.append((picture, box))
                self._away.append(abs(top - (cell - h) // 2) + abs(left - (cell - w) // 2))
                whole.append(self._vector(picture, box))
                inner.append(self._vector(picture, self._trim(box, edge)))
        self._starts = np.flatnonzero(np.diff(self._owner, prepend=-1))
        self._owner, self._mask, self._away = np.array(self._owner), np.array(self._mask), np.array(self._away)
        area = np.array([(y1 - y0) * (x1 - x0) for _, (y0, y1, x0, x1) in self._at])
        self._plain = (not strict) & (self._away == 0) & (area >= 0.75 * size * size)  # 보통 기준으로 봐도 되는 자리 — 그림이 너무 작으면 우연히도 맞는다
        self._parts = [(np.stack(v), self._covers(list(masks) if k == 0 else [self._trim(m, edge) for m in masks]))
                       for k, v in enumerate((whole, inner))]

    def _place(self, icon: np.ndarray, cell: int, top: int, left: int) -> tuple[np.ndarray, tuple[int, ...]]:
        """(칸에 놓은 그림, 그림이 덮는 자리). 자른 크기 그대로 놓은 다음 지금 칸 크기로 바꾼다 — 먼저 줄이면 1px 미만 어긋남이 남는다."""
        h, w = icon.shape[:2]
        y0, y1, x0, x1 = max(0, top), min(cell, top + h), max(0, left), min(cell, left + w)
        picture = cv2.copyMakeBorder(icon[y0 - top:y1 - top, x0 - left:x1 - left], y0, cell - y1, x0, cell - x1, cv2.BORDER_REPLICATE)
        size = self._size
        if cell != size:  # 줄이는 방식은 디버프 화면을 100%로 줄일 때(bar_scale)와, 늘리는 방식은 게임과 같다
            picture = cv2.resize(picture, (size, size), interpolation=cv2.INTER_CUBIC if cell > size else cv2.INTER_LINEAR)
            y0, x0, y1, x1 = -(-y0 * size // cell), -(-x0 * size // cell), y1 * size // cell, x1 * size // cell
        return picture, (y0, y1, x0, x1)

    def _trim(self, box: tuple[int, ...], edge: int) -> tuple[int, ...]:
        y0, y1, x0, x1 = box
        return max(y0, edge), min(y1, self._size - edge), max(x0, edge), min(x1, self._size - edge)

    def _vector(self, picture: np.ndarray, box: tuple[int, ...]) -> np.ndarray:
        y0, y1, x0, x1 = box
        out = np.zeros((self._size, self._size, 3), np.float32)
        out[y0:y1, x0:x1] = _unit(picture[None, y0:y1, x0:x1], self._per_color).reshape(y1 - y0, x1 - x0, 3)
        return out.ravel()

    def _covers(self, boxes: list[tuple[int, ...]]) -> np.ndarray:
        out = np.zeros((len(boxes), self._size, self._size), np.float32)
        for cover, (y0, y1, x0, x1) in zip(out, boxes):
            cover[y0:y1, x0:x1] = 1
        return out.reshape(len(boxes), -1)

    def placed(self, number: int, patch: np.ndarray) -> np.ndarray | None:
        """이 칸에서 아주 잘 맞으면 칸에 맞춘 그림(겹치는 부분은 등록한 그림, 모자란 가장자리는 이 칸에서)."""
        whole, inner = (part[0] for part in self._places(patch[None]))
        mine = np.flatnonzero(self._owner == number)
        best = mine[(whole + inner)[mine].argmax()]
        if whole[best] < LEARN.whole or inner[best] < LEARN.inner:
            return None
        picture, (y0, y1, x0, x1) = self._at[best]
        out = patch.copy()
        out[y0:y1, x0:x1] = picture[y0:y1, x0:x1]
        return out

    def fit(self, patch: np.ndarray) -> float:
        """이 칸에서 가장 잘 맞는 자리의 점수(전체 + 안쪽). 아주 잘 맞지 않으면 0."""
        whole, inner = (part[0] for part in self._places(patch[None]))
        good = (whole >= LEARN.whole) & (inner >= LEARN.inner)
        return float(((whole + inner) * good).max())

    def scores(self, patches: np.ndarray, anywhere: bool) -> tuple[np.ndarray, np.ndarray]:
        """anywhere: 인정하는 자리를 가리지 않는다(이미 걸림이 확정된 디버프를 자기 칸에서 붙잡을 때)."""
        found = self._places(patches)
        good = (found[0] >= LEARN.whole) & (found[1] >= LEARN.inner)
        found[0] = found[0] - 0.02 * self._away  # 비슷하면 덜 옮긴 자리(가장자리를 잘라 내는 것만으로도 점수는 조금 오른다)
        if not anywhere:
            found = [np.where(self._plain | good, part, -1) for part in found]
        rank = found[0] + found[1]
        best = np.stack([start + part.argmax(axis=1) for start, part in
                         zip(self._starts, np.split(rank, self._starts[1:], axis=1))], axis=1)
        return tuple(np.take_along_axis(f, best, axis=1) for f in found)

    def best(self, patches: np.ndarray) -> np.ndarray:
        """자리를 가리지 않은 가장 높은 전체 점수."""
        return np.maximum.reduceat(self._places(patches)[0], self._starts, axis=1)

    def _places(self, patches: np.ndarray) -> list[np.ndarray]:
        """(칸 × 모든 자리) 전체 점수, 안쪽 점수."""
        flat = patches.reshape(len(patches), -1).astype(np.float32)
        flat -= flat.mean(axis=1, keepdims=True)  # 칸 평균을 먼저 빼 둔다 — 단색에 가까운 배경은 큰 수끼리 빼다 오차로 1.3점이 나왔다(QA 01-02)
        colors = flat.reshape(len(patches), -1, 3)
        found = []
        for vectors, covers in self._parts:
            count = covers.sum(axis=1)
            sums = np.stack([colors[:, :, c] @ covers.T for c in range(3)])
            spread = (colors * colors).sum(axis=2) @ covers.T
            spread -= (sums ** 2).sum(axis=0) / count if self._per_color else sums.sum(axis=0) ** 2 / (3 * count)
            found.append(flat @ vectors.T / (np.sqrt(np.maximum(spread, 0)) + 1e-3)[:, self._mask])
        return found


class IconSheet:
    """등록 아이콘을 size×size로 맞춰 쌓아 둔 것. others: 후보 경쟁에만 쓰고 결과로 내지 않는 아이콘(추적하지 않는 것).
    per_color: 디버프 줄은 켠다(전투 이펙트 색이 덮인다). 버프 목록은 끈다 — 모양이 같고 색만 다른 카드(별·달)를 가른다."""

    def __init__(self, templates: dict[str, np.ndarray], size: int = ICON, others: dict[str, np.ndarray] | None = None,
                 *, per_color: bool = False, hand_cut: frozenset[str] = frozenset(), taken: dict[str, float] | None = None) -> None:
        """hand_cut: 직접 등록한 아이콘 — 자른 그대로 받아 칸 안에서 ±2px 옮겨 보며 견준다(_HandCut).
        taken: 그 그림을 자를 때의 인터페이스 크기(1.25 = 125%). 없는 것은 가능한 크기를 모두 본다."""
        self._per_color = per_color
        self.size, self.edge = size, max(2, round(size * 3 / ICON))
        every = {**templates, **{k: v for k, v in (others or {}).items() if k not in templates}}
        every = {k: v for k, v in every.items() if v.std() > 0}  # 무늬 없는 그림은 비교할 것이 없다
        self.ids, self.own = list(every), np.array([k in templates for k in every], bool)
        self.icons = np.stack([self._fit(_color(t)) for t in every.values()]) if every else np.zeros((0, size, size, 3), np.uint8)
        self._raw = {k: _color(v) for k, v in every.items() if k in hand_cut}
        self._looking, self._turn = [], 0  # 이번에 다른 크기로도 보는 등록 아이콘(look)
        self._taken, self._screen = taken or {}, size  # _screen: 화면에 그려진 칸 한 변(디버프는 화면을 줄여 읽어 size와 다르다)
        self._pictures = {k: self._cuts(k) for k in self._raw}
        self._small: dict[str, _HandCut] = {}  # 100% 크기로 줄여 다시 볼 때 쓰는 것(_still)
        self.adopted: dict[str, np.ndarray] = {}  # 직접 등록한 아이콘 → 화면에서 칸에 맞춘 그림(메모리에서만, 사용자 파일은 그대로)
        self._build()

    def _build(self) -> None:
        self._looking = [k for k in self._looking if k in self._pictures and len(self._pictures[k]) > 1]
        self.cut = [i for i, k in enumerate(self.ids) if k in self._pictures]
        self.exact = np.array([k not in self._pictures for k in self.ids], bool)  # 칸과 딱 맞는 그림 — 줄·열 자리의 근거가 된다
        self._hand = _HandCut([cuts[:1] for cuts in self._pictures.values()], self.size, self.edge, self._per_color) if self._pictures else None
        self._whole, self._inner = (self._vectors(self.icons), self._vectors(self._inside(self.icons))) if self.ids else (None, None)
        self.grays = [cv2.cvtColor(np.ascontiguousarray(i), cv2.COLOR_BGR2GRAY) for i in self.icons]
        self._others = {}  # 번호 → 다른 크기에서 잘랐다고 본 흑백 그림들(자리 훑기에만)
        for i in self.cut:
            self.grays[i], *self._others[i] = [self._middle(self._scaled(cut)) for cut in self._pictures[self.ids[i]]]
        exact = [gray for gray, ok in zip(self.grays, self.exact) if ok]
        self.exact_grays = _unit(np.stack(exact)) if exact else np.zeros((0, self.size ** 2), np.float32)
        self.frame = _unit(_unit(_rim(np.stack(exact)))[None].mean(axis=1))[0] if exact else None  # 버프 아이콘이 함께 쓰는 테두리
        same = self._whole @ self._whole.T >= SAME if self.ids else np.zeros((0, 0), bool)
        if self._hand is not None:  # 같은 그림을 쓰는 다른 버프 — 직접 등록한 쪽은 옮겨 본 점수로
            alike = self._hand.best(self.icons) >= SAME
            same[:, self.cut] |= alike
            same[self.cut] |= alike.T
        self._same = [tuple(self.ids[j] for j in np.flatnonzero(row & self.own)) for row in same]
        self._spare: dict[str, _HandCut] = {}
        self._prepare()

    def _prepare(self) -> None:
        for bid in self._looking:
            if bid not in self._spare:
                self._spare[bid] = _HandCut([self._pictures[bid][1:]], self.size, self.edge, self._per_color, strict=True)

    def look(self, count: int = 1) -> None:
        """이번에 '다른 크기에서 잘랐다'로도 볼 등록 아이콘을 다음 것으로 — 늘 다 보면 등록한 수만큼 느려져 몇 개씩 돌아가며 본다."""
        waiting = [k for k, cuts in self._pictures.items() if len(cuts) > 1]
        self._turn = (self._turn + count) % max(1, len(waiting))
        self._looking = list(dict.fromkeys(waiting[(self._turn + n) % len(waiting)] for n in range(count))) if waiting else []
        self._prepare()

    def settle(self, image: np.ndarray, hits: list[Hit]) -> None:
        """다른 크기에서 잘랐다고 볼 때 더 잘 맞은 아이콘은 그 크기를 먼저 보게 바꾼다."""
        for hit in hits:
            for bid in () if hit.exact else set(hit.ids) & set(self._looking):
                patch = _color(image[hit.y:hit.y + self.size, hit.x:hit.x + self.size])
                cuts = self._pictures[bid]
                fits = [_HandCut([[cut]], self.size, self.edge, self._per_color).fit(patch) for cut in cuts]
                best = int(np.argmax(fits))
                if best and fits[best] > 0:
                    self._pictures[bid] = [cuts[best], *cuts[:best], *cuts[best + 1:]]
                    self._build()
                    return

    def _cuts(self, bid: str) -> list[Cut]:
        """등록 그림을 자를 때의 칸 크기 후보 — 가장 그럴듯한 것부터. 크기를 적어 두었어도 나머지를 함께 본다(잘못 적혔을 때)."""
        icon = self._raw[bid]
        first = likely_cell(icon, self._taken.get(bid), self._screen)
        cells = [cell for cell in dict.fromkeys((first, self._screen, *_CELLS)) if _near(icon, cell)]
        return [Cut(icon, cell) for cell in cells] or [Cut(self._fit(icon), self.size)]

    def screen(self, scale: float) -> None:
        """화면을 100%로 줄여 읽는 쪽(디버프)이 지금 인터페이스 크기를 알려 준다 — 그 크기에서 자른 등록 그림을 보려고."""
        cell = round(ICON * scale)
        if cell != self._screen:
            self._screen = cell
            if self._pictures:
                self._pictures = {k: self._cuts(k) for k in self._pictures}
                self._build()

    def _scaled(self, cut: Cut) -> np.ndarray:
        gray, k = _gray(cut.picture), self.size / cut.cell
        return gray if k == 1 else cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k < 1 else cv2.INTER_LINEAR)

    def _middle(self, gray: np.ndarray) -> np.ndarray:
        y, x = (max(0, n - self.size + 1) // 2 for n in gray.shape)
        return np.ascontiguousarray(gray[y:y + self.size, x:x + self.size])

    def offset(self, number: int) -> tuple[int, int]:
        """흑백 그림(grays)의 왼쪽 위가 칸의 왼쪽 위에서 얼마나 안쪽인가(작게 자른 그림만 0이 아님)."""
        return self._inset(self.grays[number])

    def _inset(self, gray: np.ndarray) -> tuple[int, int]:
        h, w = gray.shape
        return (self.size - h) // 2, (self.size - w) // 2

    def spots(self, gray: np.ndarray, numbers: list[int] | None = None) -> np.ndarray:
        """자리마다 가장 잘 맞는 아이콘의 흑백 점수 — (y, x)가 칸의 왼쪽 위."""
        best = np.full((gray.shape[0] - self.size + 1, gray.shape[1] - self.size + 1), -1, np.float32)
        for number in range(len(self.grays)) if numbers is None else numbers:
            for icon in (self.grays[number], *(self._others[number] if self.ids[number] in self._looking else ())):
                fit, (dy, dx) = cv2.matchTemplate(gray, icon, cv2.TM_CCOEFF_NORMED), self._inset(icon)
                fit = fit[dy:dy + best.shape[0], dx:dx + best.shape[1]]
                np.maximum(best[:fit.shape[0], :fit.shape[1]], fit, out=best[:fit.shape[0], :fit.shape[1]])
        return best

    def _fit(self, icon: np.ndarray) -> np.ndarray:
        if icon.shape[:2] == (self.size, self.size):
            return icon
        shrink = icon.shape[0] > self.size
        return cv2.resize(icon, (self.size, self.size), interpolation=cv2.INTER_AREA if shrink else cv2.INTER_LINEAR)

    def _vectors(self, patches: np.ndarray) -> np.ndarray:
        return _unit(patches, self._per_color)

    def _inside(self, patches: np.ndarray) -> np.ndarray:
        return patches[:, self.edge:-self.edge, self.edge:-self.edge]

    def scores(self, patches: np.ndarray, anywhere: bool = False) -> tuple[np.ndarray, np.ndarray]:
        """(칸 × 아이콘) 전체 점수, 안쪽 점수. anywhere: _HandCut.scores."""
        whole, inner = self._vectors(patches) @ self._whole.T, self._vectors(self._inside(patches)) @ self._inner.T
        if self._hand is not None:
            whole[:, self.cut], inner[:, self.cut] = self._hand.scores(patches, anywhere)
            for bid in self._looking:
                number, (other, inside) = self.ids.index(bid), (part[:, 0] for part in self._spare[bid].scores(patches, False))
                better = other + inside > whole[:, number] + inner[:, number]
                whole[better, number], inner[better, number] = other[better], inside[better]
        return whole, inner

    def judge(self, patches: np.ndarray, limits: Limits) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """칸마다 1등 아이콘 번호, 그 전체·안쪽 점수, 기준을 넘었나."""
        whole, inner = self.scores(patches)
        best = (whole + inner).argmax(axis=1)
        rows = np.arange(len(best))
        whole, inner = whole[rows, best], inner[rows, best]
        ok = (whole >= limits.whole) & (inner >= limits.inner)
        if self._raw and self.size > ICON:
            for i in np.flatnonzero(ok & ((whole < LEARN.whole) | (inner < LEARN.inner))):
                ok[i] = self._still(self.ids[best[i]], patches[i])
        return best, whole, inner, ok

    def _still(self, bid: str, patch: np.ndarray) -> bool:
        """큰 인터페이스에서 애매하게 맞은 직접 등록 아이콘을 100% 크기로 줄여 다시 본다 — 늘려 그린 그림은 흐려서 다른 아이콘과도 닮아
        안 걸린 버프가 켜졌다(QA 01-02). 자를 때의 크기를 모르면 가능한 크기를 모두 견준다."""
        if bid not in self._raw or (bid in self.adopted and self.size < BLURRY):
            return True
        if bid not in self._small:
            cuts = self._pictures.get(bid) or [Cut(self.adopted[bid], self.size)]
            self._small[bid] = _HandCut([cuts], ICON, 3, self._per_color)
        small = cv2.resize(patch, (ICON, ICON), interpolation=cv2.INTER_CUBIC)
        whole, inner = (float(part[0, 0]) for part in self._small[bid].scores(small[None], False))
        return whole >= STILL.whole and inner >= STILL.inner

    def adopt(self, image: np.ndarray, hits: list[Hit]) -> None:
        """자리가 확실한 칸에서 아주 잘 맞은 직접 등록 아이콘은 칸에 맞춘 그림으로 바꿔 쓴다 — 그 뒤로는 기본 아이콘과 똑같이 다룬다."""
        found = {}
        for hit in hits:
            for bid in () if hit.exact else hit.ids:
                if bid in self._pictures and bid not in found:
                    patch = _color(image[hit.y:hit.y + self.size, hit.x:hit.x + self.size])
                    found[bid] = self._hand.placed(list(self._pictures).index(bid), patch)
        found = {bid: picture for bid, picture in found.items() if picture is not None}
        if found:
            for bid, picture in found.items():
                self.icons[self.ids.index(bid)] = picture
                del self._pictures[bid]
                self._small.pop(bid, None)
            self.adopted = {**self.adopted, **found}
            self._build()

    def names(self, number: int) -> tuple[str, ...]:
        return self._same[number]


# ---- 디버프: 가로 줄 ---------------------------------------------------------------------------------------------------
PITCH = 18          # 칸 간격
HOLD = Limits(0.35, 0.25)  # 걸린 디버프 붙잡기: 마지막 칸과 왼쪽 두 칸에서 이만큼이면 유지(끝나기 몇 초 전 25%로 흐려지며 깜빡임)
HOLD_SEC = 2.0      # 붙잡기는 정상 기준으로 마지막에 읽은 뒤 이만큼만 — 빈 바탕이 우연히 낮은 기준을 넘어도 걸림으로 굳지 않게
LONE = 0.75         # 줄에 맞는 아이콘이 한 종류뿐이면 전체 점수가 이만큼은 돼야(디버프 없는 화면 배경이 마기그래프 0.61~0.65)
_SPOT = 0.55        # 줄 찾기: 흑백으로 이만큼 맞는 자리만 모은다
_LOOK = 2           # 한 번에 다른 인터페이스 크기로도 볼 등록 아이콘 수
_TRIES = 6          # 색까지 확인할 줄 후보 수
SEARCH_EVERY = 0.5  # 못 찾는 동안 다시 찾는 간격(초) — 한 번에 20~35ms


class DebuffRow:
    """디버프 줄을 찾아 기억하고, 기억한 줄의 칸만 읽는다."""

    def __init__(self, sheet: IconSheet) -> None:
        self.sheet = sheet
        self.place: tuple[int, int] | None = None  # (줄 윗변, 첫 칸 왼쪽) — 받은 그림 좌표
        self._last: dict[str, tuple[int, float]] = {}  # 디버프마다 정상 기준으로 마지막에 읽은 (칸 왼쪽, 시각)
        self._total = 0.0  # 그 줄에서 맞은 칸들의 점수 합
        self._firm = False  # 그 줄에서 기본 아이콘이 맞은 적 있나
        self._searched: float | None = None
        self.sure = False  # 이번 답이 확실한가 — 맞은 칸이 하나도 없는데 줄 찾기를 쉬는 중이면 '없음'이 아니라 '아직 모름'

    def read(self, image: np.ndarray, now: float, *, search: bool = True, margin: int = 0, every: float = SEARCH_EVERY,
             hold: frozenset[str] | set[str] = frozenset()) -> list[Hit]:
        """지금 걸린 칸들. hold: 직전까지 걸림이 확정돼 있던 디버프 — 안 읽히면 자기 칸에서만 낮은 기준(HOLD)으로 한 번 더 본다."""
        self.sheet.look(_LOOK)
        hits = self._read(image, now, search, margin, every)
        self.sheet.settle(image, hits)
        if any(hit.exact and hit.whole >= LEARN.whole for hit in hits):  # 줄 자리가 확실할 때만
            self.sheet.adopt(image, hits)
        for hit in hits:
            self._last.update(dict.fromkeys(hit.ids, (hit.x, now)))
        lost = {bid for bid in hold - {bid for hit in hits for bid in hit.ids}
                if bid in self._last and now - self._last[bid][1] <= HOLD_SEC}
        return hits + self._held(image, lost) if lost and self.place is not None else hits

    def _held(self, image: np.ndarray, lost: set[str]) -> list[Hit]:
        """끝난 아이콘이 빠지면 오른쪽이 당겨져 오므로 왼쪽 두 칸까지. 다른 아이콘이 정상 기준으로 차지한 칸은 보지 않는다."""
        y, start = self.place
        xs = np.arange(start, image.shape[1] - ICON + 1, PITCH)
        if y < 0 or y + ICON > image.shape[0] or not len(xs):
            return []
        patches = np.stack([image[y:y + ICON, x:x + ICON] for x in xs])
        whole, inner = self.sheet.scores(patches, anywhere=True)
        taken, out = self.sheet.judge(patches, DEBUFF)[3], []
        for bid in lost:
            k, last = self.sheet.ids.index(bid), self._last[bid][0]
            near = [i for i, x in enumerate(xs) if not taken[i] and last - 2.5 * PITCH < x < last + 0.5 * PITCH]
            best = max(near, key=lambda i: whole[i, k], default=None)
            if best is not None and whole[best, k] >= HOLD.whole and inner[best, k] >= HOLD.inner:
                out.append(Hit((bid,), float(whole[best, k]), float(inner[best, k]), int(xs[best]), y))
        return out

    def _read(self, image: np.ndarray, now: float, search: bool, margin: int, every: float) -> list[Hit]:
        """search=False(보스바 없음)면 기억한 줄만 본다.
        margin: 그림 위아래의 여유(등록 자리 밖). 등록 자리 안의 줄이 먼저다 — 아래 다른 바의 디버프 줄이 더 길어도 고르지 않게."""
        if image.ndim != 3 or image.shape[0] < ICON or image.shape[1] < ICON or not len(self.sheet.ids):
            return []
        hits = self._follow(image) if self.place is not None else []
        home = (margin, image.shape[0] - margin)
        inside = self.place is not None and home[0] <= self.place[0] <= home[1] - ICON
        self.sure = bool(hits)
        # 직접 등록한 아이콘만 맞은 줄은 자리가 1~2px 어긋나 있을 수 있다 — 기본 아이콘이 보일 때까지 계속 다시 찾는다
        if hits and inside and self._firm or not search or self._searched is not None and 0 <= now - self._searched < every:
            return hits
        self._searched, self.sure = now, True
        found = self._find(image[home[0]:home[1]]) if margin else None  # 등록 자리 안
        if found is not None:
            found = found[0] + margin, found[1]
        elif not hits:
            found = self._find(image)
        if found is None:
            return hits
        if found != self.place:
            self.place, self._firm = found, False
        hits, self._total = self._row(image, *found)
        self._firm |= any(hit.exact for hit in hits)
        return hits

    def _follow(self, image: np.ndarray) -> list[Hit]:
        """기억한 줄. 지난번보다 덜 맞으면 위아래 3px도 본다 — 보스바를 따라 찍는 자리가 줄을 옮길 때마다 1~2px 다르다."""
        y, start = self.place
        hits, total = self._row(image, y, start)
        self._firm |= any(hit.exact for hit in hits)
        if total < self._total - 0.05:
            for near in (y - 1, y + 1, y - 2, y + 2, y - 3, y + 3):
                other, score = self._row(image, near, start)
                if score > total:
                    hits, total, self.place = other, score, (near, start)
        self._total = total
        return hits

    def _row(self, image: np.ndarray, y: int, start: int) -> tuple[list[Hit], float]:
        xs = np.arange(start, image.shape[1] - ICON + 1, PITCH)
        if y < 0 or y + ICON > image.shape[0] or not len(xs):
            return [], 0.0
        patches = np.stack([image[y:y + ICON, x:x + ICON] for x in xs])
        best, whole, inner, ok = self.sheet.judge(patches, DEBUFF)
        kinds = len(set(best[ok].tolist()))  # 같은 디버프가 두 칸에 있을 수 없다 — 되풀이되는 배경 무늬(마기그래프 둘)도 하나로 센다
        if not kinds or kinds == 1 and float(whole[ok].max()) < LONE:
            return [], 0.0
        hits = [Hit(self.sheet.names(best[i]), float(whole[i]), float(inner[i]), int(xs[i]), y, bool(self.sheet.exact[best[i]])) for i in np.flatnonzero(ok)]
        return hits, float(whole[ok].sum())

    def _find(self, image: np.ndarray) -> tuple[int, int] | None:
        """아이콘마다 흑백으로 한 번 훑어 잘 맞는 자리를 모으고, 18px 간격으로 가장 많이 겹치는 줄 후보를 색까지 확인해 고른다."""
        if image.shape[0] < ICON:
            return None
        gray, sheet = _gray(image), self.sheet
        if not sheet.cut:
            places = self._rows(sheet.spots(gray))
        else:  # 직접 등록한 그림은 밋밋한 바탕과도 조금씩 맞아 여러 칸을 더하면 진짜 줄을 밀어낸다 — 기본 아이콘만으로도, 가장 잘 맞는 자리로도 본다
            exact, cut = (sheet.spots(gray, np.flatnonzero(some).tolist()) for some in (sheet.exact, ~sheet.exact))
            places = dict.fromkeys([*self._rows(exact), *self._rows(np.maximum(exact, cut)), *self._peaks(cut)])
        best = max(((self._row(image, y, start)[1], y, start) for y, start in places), default=(0.0, 0, 0))
        return best[1:] if best[0] > 0 else None

    @staticmethod
    def _rows(spots: np.ndarray) -> list[tuple[int, int]]:
        """18px 간격으로 가장 많이 겹치는 (줄, 첫 칸)."""
        spots = np.where(spots > _SPOT, spots - 0.4, 0)
        rows = []
        for start in range(min(PITCH, spots.shape[1])):
            total = spots[:, start::PITCH].sum(axis=1)
            rows += [(float(total[y]), int(y), start) for y in np.argsort(-total)[:3] if total[y] > 0]
        return [(y, start) for _, y, start in sorted(rows, reverse=True)[:_TRIES]]

    @staticmethod
    def _peaks(spots: np.ndarray) -> list[tuple[int, int]]:
        """한 칸이 가장 또렷하게 맞는 자리들의 (줄, 첫 칸)."""
        spots, out = spots.copy(), []
        for _ in range(_TRIES):
            y, x = np.unravel_index(int(spots.argmax()), spots.shape)
            if spots[y, x] <= _SPOT:
                break
            out.append((int(y), int(x) % PITCH))
            spots[max(0, y - 2):y + 3, max(0, x - 2):x + 3] = -1
        return out


# ---- 버프: 세로 열 ----------------------------------------------------------------------------------------------------
_ANCHOR_SURE = 0.9  # 기준 버프가 이만큼 맞으면 그 자리가 아이콘 열
_FRAME = 0.5        # 칸 테두리: 목록 아이콘 833개 모두 0.57↑, 목록 줄의 옆 칸(±18px)은 0.40↓
_FRAME_BELOW = 0.65 # 위아래 22px 자리의 테두리 — 목록(24px)에서도 0.52까지 나온다
_NEXT = np.array([24, 48, 34])  # 목록에 이어진 줄까지의 거리(100%): 한 줄, 두 줄, 즐겨찾기 구분선 건너 한 줄
_PROOF_SEC = 3.0    # 목록의 줄로 확인한 자리를 기억하는 시간(초)
_PARTY_ROW = 22     # 파티창 줄 간격(목록은 24px). 파티창 아이콘은 가로로 18px마다 나란하다(PITCH)
_LOOK_EVERY = 3     # 다른 인터페이스 크기로도 보는 것은 세 번에 한 번
_COLUMNS = 5        # 열을 고를 때 견줄 후보 수(파티창 아이콘이 걸친 열이 여럿)
_CUT_SPOT = 0.4     # 직접 등록한 아이콘은 섞인 바탕만큼 낮게 나온다
_GRAY_SPOT = 0.5    # 색까지 볼 자리: 흑백 점수가 이만큼은 되는 줄(기준 0.65보다 넉넉히 아래)


class BuffColumn:
    """버프 목록의 아이콘 열을 찾아 기억하고, 그 열에서 위아래로 칸을 읽는다. 줄은 목록이 당겨질 때마다 바뀌어 매번 본다."""

    def __init__(self, sheet: IconSheet, anchor: str | None = None) -> None:
        self.sheet, self.anchor = sheet, anchor
        self.x: int | None = None
        self._searched: float | None = None
        self._turn = self._reads = 0
        self._now, self._proved = 0.0, {}  # 아이콘 번호 → 목록의 줄로 확인한 (줄, 시각)
        self._kept: list[int] = []  # 직접 등록한 아이콘이 지난번에 맞은 줄
        self._firm = False  # 그 열에서 기본 아이콘이 맞은 적 있나(열 자리가 확실)

    def read(self, strip: np.ndarray, now: float = 0.0, around: np.ndarray | None = None) -> list[Hit]:
        """strip(아이콘이 있는 세로 띠)의 아이콘 칸들 — 위에서부터, 한 줄에 하나. 파티창의 버프 아이콘은 뺀다.
        around: strip과 왼쪽 위가 같고 오른쪽으로 더 넓은 그림 — 옆 칸에 아이콘이 있는지(파티창) 볼 때."""
        size, self._now = self.sheet.size, now
        self._reads = (self._reads + 1) % _LOOK_EVERY
        self.sheet.look(0 if self._reads else 1)
        self._around = strip if around is None else around
        if strip.shape[0] < size or strip.shape[1] < size or not len(self.sheet.ids):
            return []
        hits = self._slots(strip, self.x) if self.x is not None and self.x + size <= strip.shape[1] else []
        if hits and (self.anchor not in self.sheet.ids or any(self.anchor in hit.ids for hit in hits)):
            return hits
        if self._searched is not None and 0 <= now - self._searched < SEARCH_EVERY:
            return hits
        self._searched = now
        mine = self._firm, self._kept, self._proved
        x, found, seen = self._find(strip)
        if x == self.x or len(found) < max(1, len(hits)):  # 더 나은 열이 아님(기준 버프만 가려졌다)
            self._firm, self._kept, self._proved = mine
            return hits
        self._kept, self._proved = seen
        self.x, self._firm = x, any(hit.exact for hit in found)
        return found

    def _tried(self, strip: np.ndarray, x: int) -> tuple[int, list[Hit], tuple]:
        """다른 열을 처음 보듯 읽은 것과 그때의 기억. 지금 열의 기억은 read가 되돌린다 — 섞이면 켜진 버프가 몇 초 꺼진다(QA 01-02)."""
        self._firm, self._kept, self._proved = False, [], {}
        hits = self._slots(strip, x)
        return x, hits, (self._kept, self._proved)

    def _find(self, strip: np.ndarray) -> tuple[int, list[Hit], tuple]:
        """(열, 그 열의 칸들, 그 열의 기억). 기준 버프 자리, 안 보이면 아이콘이 가장 많이 맞는 열(기준 버프만 보면 가려진 화면에서 50개 놓침)."""
        gray, sheet = _gray(strip), self.sheet
        if self.anchor in sheet.ids and sheet.exact[sheet.ids.index(self.anchor)]:
            _, score, _, at = cv2.minMaxLoc(cv2.matchTemplate(gray, sheet.grays[sheet.ids.index(self.anchor)], cv2.TM_CCOEFF_NORMED))
            if score >= _ANCHOR_SURE and (tried := self._tried(strip, int(at[0])))[1]:
                return tried
        spots = sheet.spots(gray, np.flatnonzero(sheet.exact).tolist()) if sheet.cut else None
        if spots is None or spots.max() < _ANCHOR_SURE:  # 직접 등록한 그림은 그만큼 어긋난 열을 가리키므로 기본 아이콘이 없을 때만
            spots = sheet.spots(gray)
        fit, best = np.sort(spots, axis=0)[-3:].mean(axis=0), None  # 가장 잘 맞는 줄 셋의 평균
        for _ in range(_COLUMNS):  # 잘 맞는 열부터. 파티창 열은 칸이 남지 않는다
            x = int(fit.argmax())
            if fit[x] < _GRAY_SPOT:
                break
            tried = self._tried(strip, x)
            if best is None or len(tried[1]) > len(best[1]):
                best = tried
            fit[max(0, x - 2):x + 3] = -1
        return best or (int(fit.argmax()), [], ([], {}))

    def _framed(self, x: int, ys: np.ndarray) -> np.ndarray:
        """그 자리들에 버프 아이콘 테두리가 있는 정도(그림 밖이면 -1)."""
        size, out = self.sheet.size, np.full(len(ys), -1, np.float32)
        inside = np.flatnonzero((ys >= 0) & (ys + size <= self._around.shape[0]))
        if self.sheet.frame is None or x < 0 or x + size > self._around.shape[1] or not len(inside):
            return out
        patches = np.stack([_gray(self._around[y:y + size, x:x + size]) for y in ys[inside]])
        out[inside] = _unit(_rim(patches)) @ self.sheet.frame
        return out

    def _listed(self, x: int, rows: np.ndarray, asked: np.ndarray, best: np.ndarray, whole: np.ndarray, learnt: np.ndarray) -> np.ndarray:
        """목록의 줄로 볼 수 있나. 영역이 목록보다 길면 그 아래 게임 배경도 아이콘과 0.8까지 닮아 안 걸린 버프가 켜졌다(사용자 01-02).
        근거가 있는 줄(칸 테두리가 보임·거의 똑같음·방금 전 같은 자리에서 같은 버프로 확인함)과, 그 사이·그 위아래로 줄 간격이 맞는 한두 줄만."""
        if self.sheet.frame is None:
            return np.ones_like(asked)
        sure = asked & (whole >= _ANCHOR_SURE)
        for i in np.flatnonzero(asked & ~sure):
            y, seen = self._proved.get(int(best[i]), (-9, -9.0))
            sure[i] = (abs(y - rows[i]) <= 1 and 0 <= self._now - seen < _PROOF_SEC
                       or self._bordered(x, int(rows[i])))
        if not sure.any():
            sure = asked & learnt  # 근거가 있는 줄이 하나도 없으면 아주 잘 맞은 것
            if not sure.any():
                return sure
        away = abs(rows[:, None] - rows[sure])[:, :, None] - self.sheet.size / ICON * _NEXT
        return (sure | (abs(away) <= 2).any(axis=(1, 2)) | (rows > rows[sure].min()) & (rows < rows[sure].max()))

    def _bordered(self, x: int, y: int) -> bool:
        """그 줄에 칸 테두리가 보이나. 열 자리를 아직 모르면 옆으로 2px까지."""
        aside = (0,) if self._firm else (0, -1, 1, -2, 2)
        return any(self._framed(x + d, y + np.arange(-2, 3)).max() >= _FRAME for d in aside)

    def _prove(self, x: int, hits: list[Hit], best: list[int]) -> None:
        """테두리까지 보인 줄을 기억한다 — 이펙트가 잠깐 덮어 테두리가 안 보여도 그 줄은 목록이다."""
        for hit, number in zip(hits, best):
            if hit.whole >= _ANCHOR_SURE or self._bordered(x, hit.y):
                self._proved[number] = (hit.y, self._now)

    def _party(self, x: int, ys: np.ndarray) -> np.ndarray:
        """파티창의 아이콘인가 — 옆 칸에도 아이콘이 있거나, 파티창 줄 간격으로 위아래에 아이콘이 있다."""
        side, row = round(PITCH * self.sheet.size / ICON), round(_PARTY_ROW * self.sheet.size / ICON)
        beside = np.max([self._framed(x + d, ys) for d in (-side, side)], axis=0)
        below = np.max([self._framed(x, ys + d) for d in (-row, row)], axis=0)
        return (beside >= _FRAME) | (below >= _FRAME_BELOW)

    def party_rows(self, region: np.ndarray) -> list[int]:
        """아이콘 열에 걸친 파티창 줄들(즐겨찾기 줄 맞춤이 피할 자리)."""
        if self.x is None or self.sheet.frame is None:
            return []
        self._around = region
        size = self.sheet.size
        fit = self._frames(region[:, self.x:self.x + size])
        ys = np.flatnonzero((fit >= _FRAME) & (fit >= cv2.dilate(fit[:, None], np.ones((5, 1), np.uint8))[:, 0]))
        return ys[self._party(self.x, ys)].tolist() if len(ys) else []

    def _frames(self, column: np.ndarray) -> np.ndarray:
        """열의 모든 줄에서 테두리 점수."""
        size = self.sheet.size
        rows = np.lib.stride_tricks.sliding_window_view(np.ascontiguousarray(_gray(column)), size, axis=0).transpose(0, 2, 1)
        return _unit(_rim(rows)) @ self.sheet.frame

    def _slots(self, strip: np.ndarray, x: int) -> list[Hit]:
        size = self.sheet.size
        column = np.ascontiguousarray(strip[:, x:x + size])
        spot = (_windows(_gray(column), size) @ self.sheet.exact_grays.T).max(axis=1, initial=-1.0)
        if self.sheet.cut:  # 직접 등록한 아이콘은 가로로도 2px까지 어긋날 수 있다
            side = _slack(size)
            # 열이 확실하면 테두리가 칸의 진짜 줄을 알려 준다(아래). 그림이 테두리까지 번진 아이콘은 그래도 놓치므로 하나씩 돌아가며 훑는다
            self._turn += self._firm
            turn = [self.sheet.cut[self._turn % len(self.sheet.cut)]] if self._firm else self.sheet.cut
            cut = self.sheet.spots(_gray(strip[:, max(0, x - side):x + size + side]), turn).max(axis=1)
        peak = cv2.dilate(spot[:, None], np.ones((5, 1), np.uint8))[:, 0]
        rows = np.flatnonzero((spot >= _GRAY_SPOT) & (spot >= peak))  # 칸마다 가장 잘 맞는 줄 하나
        if self.sheet.cut and self._firm:
            fit = self._frames(column)
            fit[peak >= _ANCHOR_SURE] = -1  # 기본 아이콘이 있는 칸
            framed = np.flatnonzero((fit >= _FRAME) & (fit >= cv2.dilate(fit[:, None], np.ones((5, 1), np.uint8))[:, 0]))
            rows = np.union1d(np.union1d(rows, framed), [y for y in self._kept if y < len(spot)]).astype(int)
        if self.sheet.cut:  # 바탕이 섞인 그림은 칸의 진짜 줄이 2px까지 위아래다 — 색까지 본 점수로 고른다
            peaks = np.flatnonzero((cut >= _CUT_SPOT) & (cut >= cv2.dilate(cut[:, None], np.ones((5, 1), np.uint8))[:, 0]))
            near = (peaks[:, None] + np.arange(-side, side + 1)).ravel()
            rows = np.union1d(rows, near[(near >= 0) & (near < len(spot))])
        if not len(rows):
            return []
        column = _color(column)
        best, whole, inner, ok = self.sheet.judge(np.stack([column[y:y + size] for y in rows]), BUFF)
        if ok.any():
            ok[ok] = ~self._party(x, rows[ok])
            ok &= self._listed(x, rows, ok, best, whole, (whole >= LEARN.whole) & (inner >= LEARN.inner))
        exact, rank = self.sheet.exact[best], whole + inner
        lines = self._apart(rows, rank, ok & exact)  # 기본 아이콘이 맞은 줄
        on_grid = ((rows[:, None] - rows[lines]) % round(size * 1.5) == 0).any(axis=1)  # 그 줄들과 간격이 맞는 줄 = 칸의 진짜 줄
        picked = self._apart(rows, rank + 0.1 * (on_grid & ~exact), ok) if self.sheet.cut else lines
        hits = [Hit(self.sheet.names(best[i]), float(whole[i]), float(inner[i]), x, int(rows[i]), bool(exact[i])) for i in picked]
        self._prove(x, hits, [int(best[i]) for i in picked])
        self._firm |= x == self.x and len(lines) > 0
        self._kept = [hit.y for hit in hits if not hit.exact]
        self.sheet.settle(strip, hits)
        self.sheet.adopt(strip, [hit for hit, i in zip(hits, picked) if on_grid[i]])
        return sorted((hit for hit in hits if hit.ids), key=lambda hit: hit.y)

    def _apart(self, rows: np.ndarray, rank: np.ndarray, ok: np.ndarray) -> list[int]:
        """점수가 높은 것부터, 반 칸 넘게 떨어진 것만."""
        picked: list[int] = []
        for i in sorted(np.flatnonzero(ok), key=lambda i: -rank[i]):
            if all(abs(rows[k] - rows[i]) > self.sheet.size // 2 for k in picked):
                picked.append(int(i))
        return picked


def _windows(column: np.ndarray, size: int) -> np.ndarray:
    """흑백 열의 모든 줄에서 자른 size×size 그림을 밝기를 맞춰 쌓은 것."""
    return _unit(np.lib.stride_tricks.sliding_window_view(column, size, axis=0).transpose(0, 2, 1))
