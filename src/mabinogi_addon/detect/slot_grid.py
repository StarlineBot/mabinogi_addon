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


DEBUFF, BUFF = Limits(0.60, 0.55), Limits(0.65, 0.65)


class Hit(NamedTuple):
    ids: tuple[str, ...]  # 보통 하나, 같은 그림이면 여럿
    whole: float
    inner: float
    x: int
    y: int


def _unit(patches: np.ndarray, per_color: bool = False) -> np.ndarray:
    """칸마다 평균을 빼고 크기를 1로 — 두 칸을 곱하면 바로 비슷한 정도(상관)가 된다.
    per_color: 평균을 색(B·G·R)마다 따로 뺀다 — 이펙트가 화면에 한 색을 덮어도(파란빛 등) 그림은 그대로 맞는다."""
    flat = patches.reshape(len(patches), -1, patches.shape[3] if per_color else 1).astype(np.float32)
    flat -= flat.mean(axis=1, keepdims=True)
    flat = flat.reshape(len(patches), -1)
    return flat / (np.sqrt(np.einsum("ij,ij->i", flat, flat))[:, None] + 1e-3)


def _gray(image: np.ndarray) -> np.ndarray:
    return image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def _color(image: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR) if image.ndim == 2 else image[:, :, :3]


class IconSheet:
    """등록 아이콘을 size×size로 맞춰 쌓아 둔 것. others: 후보 경쟁에만 쓰고 결과로 내지 않는 아이콘(추적하지 않는 것).
    per_color: 디버프 줄은 켠다(전투 이펙트 색이 덮인다). 버프 목록은 끈다 — 모양이 같고 색만 다른 카드(별·달)를 가른다."""

    def __init__(self, templates: dict[str, np.ndarray], size: int = ICON, others: dict[str, np.ndarray] | None = None,
                 *, per_color: bool = False) -> None:
        self._per_color = per_color
        self.size, self.edge = size, max(2, round(size * 3 / ICON))
        every = {**templates, **{k: v for k, v in (others or {}).items() if k not in templates}}
        every = {k: v for k, v in every.items() if v.std() > 0}  # 무늬 없는 그림은 비교할 것이 없다
        self.ids, self.own = list(every), np.array([k in templates for k in every], bool)
        self.icons = np.stack([self._fit(_color(t)) for t in every.values()]) if every else np.zeros((0, size, size, 3), np.uint8)
        self._whole, self._inner = (self._vectors(self.icons), self._vectors(self._inside(self.icons))) if every else (None, None)
        self.grays = [cv2.cvtColor(np.ascontiguousarray(i), cv2.COLOR_BGR2GRAY) for i in self.icons]
        same = self._whole @ self._whole.T >= SAME if every else np.zeros((0, 0), bool)
        self._same = [tuple(self.ids[j] for j in np.flatnonzero(row & self.own)) for row in same]

    def _fit(self, icon: np.ndarray) -> np.ndarray:
        if icon.shape[:2] == (self.size, self.size):
            return icon
        shrink = icon.shape[0] > self.size
        return cv2.resize(icon, (self.size, self.size), interpolation=cv2.INTER_AREA if shrink else cv2.INTER_LINEAR)

    def _vectors(self, patches: np.ndarray) -> np.ndarray:
        return _unit(patches, self._per_color)

    def _inside(self, patches: np.ndarray) -> np.ndarray:
        return patches[:, self.edge:-self.edge, self.edge:-self.edge]

    def scores(self, patches: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(칸 × 아이콘) 전체 점수, 안쪽 점수."""
        return self._vectors(patches) @ self._whole.T, self._vectors(self._inside(patches)) @ self._inner.T

    def judge(self, patches: np.ndarray, limits: Limits) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """칸마다 1등 아이콘 번호, 그 전체·안쪽 점수, 기준을 넘었나."""
        whole, inner = self.scores(patches)
        best = (whole + inner).argmax(axis=1)
        rows = np.arange(len(best))
        whole, inner = whole[rows, best], inner[rows, best]
        return best, whole, inner, (whole >= limits.whole) & (inner >= limits.inner)

    def names(self, number: int) -> tuple[str, ...]:
        return self._same[number]


# ---- 디버프: 가로 줄 ---------------------------------------------------------------------------------------------------
PITCH = 18          # 칸 간격
HOLD = Limits(0.35, 0.25)  # 걸린 디버프 붙잡기: 마지막 칸과 왼쪽 두 칸에서 이만큼이면 유지(끝나기 몇 초 전 25%로 흐려지며 깜빡임)
HOLD_SEC = 2.0      # 붙잡기는 정상 기준으로 마지막에 읽은 뒤 이만큼만 — 빈 바탕이 우연히 낮은 기준을 넘어도 걸림으로 굳지 않게
LONE = 0.75         # 줄에 맞는 아이콘이 한 종류뿐이면 전체 점수가 이만큼은 돼야(디버프 없는 화면 배경이 마기그래프 0.61~0.65)
_SPOT = 0.55        # 줄 찾기: 흑백으로 이만큼 맞는 자리만 모은다
_TRIES = 6          # 색까지 확인할 줄 후보 수
SEARCH_EVERY = 0.5  # 못 찾는 동안 다시 찾는 간격(초) — 한 번에 20~35ms


class DebuffRow:
    """디버프 줄을 찾아 기억하고, 기억한 줄의 칸만 읽는다."""

    def __init__(self, sheet: IconSheet) -> None:
        self.sheet = sheet
        self.place: tuple[int, int] | None = None  # (줄 윗변, 첫 칸 왼쪽) — 받은 그림 좌표
        self._last: dict[str, tuple[int, float]] = {}  # 디버프마다 정상 기준으로 마지막에 읽은 (칸 왼쪽, 시각)
        self._total = 0.0  # 그 줄에서 맞은 칸들의 점수 합
        self._searched: float | None = None
        self.sure = False  # 이번 답이 확실한가 — 맞은 칸이 하나도 없는데 줄 찾기를 쉬는 중이면 '없음'이 아니라 '아직 모름'

    def read(self, image: np.ndarray, now: float, *, search: bool = True, margin: int = 0, every: float = SEARCH_EVERY,
             hold: frozenset[str] | set[str] = frozenset()) -> list[Hit]:
        """지금 걸린 칸들. hold: 직전까지 걸림이 확정돼 있던 디버프 — 안 읽히면 자기 칸에서만 낮은 기준(HOLD)으로 한 번 더 본다."""
        hits = self._read(image, now, search, margin, every)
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
        whole, inner = self.sheet.scores(patches)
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
        if hits and inside or not search or self._searched is not None and 0 <= now - self._searched < every:
            return hits
        self._searched, self.sure = now, True
        found = self._find(image[home[0]:home[1]]) if margin else None  # 등록 자리 안
        if found is not None:
            found = found[0] + margin, found[1]
        elif not hits:
            found = self._find(image)
        if found is None:
            return hits
        self.place = found
        hits, self._total = self._row(image, *found)
        return hits

    def _follow(self, image: np.ndarray) -> list[Hit]:
        """기억한 줄. 지난번보다 덜 맞으면 위아래 3px도 본다 — 보스바를 따라 찍는 자리가 줄을 옮길 때마다 1~2px 다르다."""
        y, start = self.place
        hits, total = self._row(image, y, start)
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
        hits = [Hit(self.sheet.names(best[i]), float(whole[i]), float(inner[i]), int(xs[i]), y) for i in np.flatnonzero(ok)]
        return hits, float(whole[ok].sum())

    def _find(self, image: np.ndarray) -> tuple[int, int] | None:
        """아이콘마다 흑백으로 한 번 훑어 잘 맞는 자리를 모으고, 18px 간격으로 가장 많이 겹치는 줄 후보를 색까지 확인해 고른다."""
        if image.shape[0] < ICON:
            return None
        gray, spots = _gray(image), None
        for icon in self.sheet.grays:
            fit = cv2.matchTemplate(gray, icon, cv2.TM_CCOEFF_NORMED)
            spots = fit if spots is None else np.maximum(spots, fit, out=spots)
        spots = np.where(spots > _SPOT, spots - 0.4, 0)
        rows = []
        for start in range(min(PITCH, spots.shape[1])):
            total = spots[:, start::PITCH].sum(axis=1)
            rows += [(float(total[y]), int(y), start) for y in np.argsort(-total)[:3] if total[y] > 0]
        best = max(((self._row(image, y, start)[1], y, start) for _, y, start in sorted(rows, reverse=True)[:_TRIES]), default=(0.0, 0, 0))
        return best[1:] if best[0] > 0 else None


# ---- 버프: 세로 열 ----------------------------------------------------------------------------------------------------
_ANCHOR_SURE = 0.9  # 기준 버프가 이만큼 맞으면 그 자리가 아이콘 열
_GRAY_SPOT = 0.5    # 색까지 볼 자리: 흑백 점수가 이만큼은 되는 줄(기준 0.65보다 넉넉히 아래)


class BuffColumn:
    """버프 목록의 아이콘 열을 찾아 기억하고, 그 열에서 위아래로 칸을 읽는다. 줄은 목록이 당겨질 때마다 바뀌어 매번 본다."""

    def __init__(self, sheet: IconSheet, anchor: str | None = None) -> None:
        self.sheet, self.anchor = sheet, anchor
        self.x: int | None = None
        self._searched: float | None = None
        grays = np.stack(sheet.grays) if sheet.grays else np.zeros((0, sheet.size, sheet.size), np.uint8)
        self._grays = _unit(grays) if len(grays) else grays

    def read(self, strip: np.ndarray, now: float = 0.0) -> list[Hit]:
        """strip(아이콘이 있는 세로 띠)의 아이콘 칸들 — 위에서부터, 한 줄에 하나."""
        size = self.sheet.size
        if strip.shape[0] < size or strip.shape[1] < size or not len(self.sheet.ids):
            return []
        hits = self._slots(strip, self.x) if self.x is not None and self.x + size <= strip.shape[1] else []
        if hits and (self.anchor not in self.sheet.ids or any(self.anchor in hit.ids for hit in hits)):
            return hits
        if self._searched is not None and 0 <= now - self._searched < SEARCH_EVERY:
            return hits
        self._searched = now
        x = self._find(strip)
        if x == self.x:
            return hits
        found = self._slots(strip, x)
        if len(found) < max(1, len(hits)):  # 더 나은 열이 아님(기준 버프만 가려졌다)
            return hits
        self.x = x
        return found

    def _find(self, strip: np.ndarray) -> int:
        """기준 버프 자리, 안 보이면 아이콘이 가장 많이 맞는 열(기준 버프만 보면 가려진 화면에서 50개 놓침)."""
        gray, sheet = _gray(strip), self.sheet
        if self.anchor in sheet.ids:
            _, score, _, at = cv2.minMaxLoc(cv2.matchTemplate(gray, sheet.grays[sheet.ids.index(self.anchor)], cv2.TM_CCOEFF_NORMED))
            if score >= _ANCHOR_SURE:
                return int(at[0])
        best = None
        for icon in sheet.grays:
            fit = cv2.matchTemplate(gray, icon, cv2.TM_CCOEFF_NORMED)
            best = fit if best is None else np.maximum(best, fit, out=best)
        return int(np.sort(best, axis=0)[-3:].mean(axis=0).argmax())  # 가장 잘 맞는 줄 셋의 평균

    def _slots(self, strip: np.ndarray, x: int) -> list[Hit]:
        size = self.sheet.size
        column = np.ascontiguousarray(strip[:, x:x + size])
        spot = (_windows(_gray(column), size) @ self._grays.T).max(axis=1)
        peak = cv2.dilate(spot[:, None], np.ones((5, 1), np.uint8))[:, 0]
        rows = np.flatnonzero((spot >= _GRAY_SPOT) & (spot >= peak))  # 칸마다 가장 잘 맞는 줄 하나
        if not len(rows):
            return []
        column = _color(column)
        best, whole, inner, ok = self.sheet.judge(np.stack([column[y:y + size] for y in rows]), BUFF)
        rank, hits = whole + inner, []
        for i in sorted(np.flatnonzero(ok), key=lambda i: -rank[i]):
            if all(abs(hit.y - rows[i]) > size // 2 for hit in hits):
                hits.append(Hit(self.sheet.names(best[i]), float(whole[i]), float(inner[i]), x, int(rows[i])))
        return sorted((hit for hit in hits if hit.ids), key=lambda hit: hit.y)


def _windows(column: np.ndarray, size: int) -> np.ndarray:
    """흑백 열의 모든 줄에서 자른 size×size 그림을 밝기를 맞춰 쌓은 것."""
    return _unit(np.lib.stride_tricks.sliding_window_view(column, size, axis=0).transpose(0, 2, 1))
