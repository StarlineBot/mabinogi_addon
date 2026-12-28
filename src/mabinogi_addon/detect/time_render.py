"""게임 인터페이스 크기가 100%가 아닐 때의 버프 시간 판독(12-28, 4K 125% 테스터 제보).

100%는 time_reader(화면에서 뜬 글자 세트)가 읽는다. 다른 크기에서는 게임이 글자를 그 크기로 새로 그리므로(글꼴 11px × 배율,
글자마다 가로 소수 픽셀 자리, 획이 조금 두껍게) 크게 그려 둔 원본(masters.npz — scripts/build_time_masters.py)을 배율에 맞게
줄여 회색조로 비교한다. 오른쪽 끝 단위(초·분…)로 글꼴·밑줄 자리를 먼저 정하고, 그 밑줄에 놓인 글자만 읽는다.
설명 못 한 잉크가 있거나 두 숫자가 비슷하게 맞으면 틀린 값 대신 None.
"""
from __future__ import annotations

import itertools
from functools import lru_cache

import cv2
import numpy as np

from .. import paths
from .binarize import binarize
from .time_reader import _CLUSTER_GAP, _UNIT_SECONDS, _parse, _time_entries, _unexplained_ink

ZOOM, BASE = 16, 11
_PATH = paths.detect_templates_dir() / "time_render" / "masters.npz"
FONTS = ("classic", "nanum")
UNITS = tuple(_UNIT_SECONDS)
X_PHASES = Y_PHASES = (0.0, 0.25, 0.5, 0.75)
_BOLD = (0.25, 0.5)   # 획이 두꺼워지는 정도(px, 가로·세로) — 125% 화면 실측
UNIT_SURE = 0.88      # 지난번에 맞은 글꼴·밑줄로 바로 읽는 기준
GLYPH_MIN = 0.80      # 글자 하나(실측 0.93~0.98)
MEAN_MIN = 0.87
AMBIGUOUS = 0.03      # 같은 자리 다른 글자와 이만큼도 차이 안 나면 못 읽음


@lru_cache(maxsize=1)
def _masters() -> dict[str, dict[str, np.ndarray]]:
    out: dict[str, dict[str, np.ndarray]] = {}
    with np.load(_PATH) as data:
        for name in data.files:
            if name.endswith("/w"):
                continue
            font, key = name.split("/")
            out.setdefault(font, {})[key] = np.unpackbits(data[name], axis=1)[:, :int(data[name + "/w"])] * np.uint8(255)
    return out


@lru_cache(maxsize=2048)
def _glyph(font: str, key: str, scale: float, y_phase: float) -> tuple[tuple[int, np.ndarray], ...]:
    """(밑줄 기준 위끝 줄, 회색 그림) × 가로 자리. scale = 인터페이스 배율."""
    master = _masters()[font][key]
    step = ZOOM / scale  # 화면 1px에 해당하는 원본 크기
    kernel = np.ones((max(1, round(_BOLD[1] * step)), max(1, round(_BOLD[0] * step))), np.uint8)
    base = ZOOM * BASE * 3 // 2
    up = int(np.ceil(base / step)) + 1
    out = []
    for x_phase in X_PHASES:
        left, top = round((1 + x_phase) * step), round(up * step - base + y_phase * step)
        w = int(np.ceil((left + master.shape[1]) / step)) + 1
        h = int(np.ceil((top + master.shape[0]) / step)) + 1
        big = np.zeros((round(h * step), round(w * step)), np.uint8)
        big[top:top + master.shape[0], left:left + master.shape[1]] = master[:, :big.shape[1] - left]
        small = cv2.resize(cv2.dilate(big, kernel), (w, h), interpolation=cv2.INTER_AREA)
        ys, xs = np.flatnonzero(small.max(axis=1) > 40), np.flatnonzero(small.max(axis=0) > 40)
        out.append((int(ys[0]) - up, small[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]))
    return tuple(out)


def _last_text(ink: np.ndarray, scale: float) -> tuple[int, int] | None:
    """잉크 열 중 맨 오른쪽 글자 덩어리 (x0, x1). 패널 테두리 같은 가는 세로선은 건너뛴다."""
    cols = np.flatnonzero(ink)
    if cols.size == 0:
        return None
    for run in reversed(np.split(cols, np.flatnonzero(np.diff(cols) > _CLUSTER_GAP * scale) + 1)):
        if run[-1] - run[0] + 1 >= 5 * scale:
            return int(run[0]), int(run[-1]) + 1
    return None


class RenderReader:
    """한 배율의 시간 판독기. scales = 아이콘 크기로 좁힌 배율 후보(1px 반올림 때문에 둘까지)."""

    def __init__(self, scales: tuple[float, ...]) -> None:
        self.scales = scales
        self._style: tuple[str, float, float] | None = None  # (글꼴, 배율, 밑줄 소수 자리) — 마지막으로 맞은 것

    def _unit(self, value: np.ndarray, style) -> tuple[float, int]:
        """이 글꼴·배율·밑줄로 오른쪽 끝 단위를 맞춘 (점수, 밑줄 y)."""
        best = (-1.0, 0)
        for key in UNITS:
            for top, glyph in _glyph(style[0], key, style[1], style[2]):
                if glyph.shape[0] > value.shape[0] or glyph.shape[1] > value.shape[1]:
                    continue
                _lo, score, _at, (_x, y) = cv2.minMaxLoc(cv2.matchTemplate(value, glyph, cv2.TM_CCOEFF_NORMED))
                if score > best[0]:
                    best = (float(score), y - top)
        return best

    def read(self, strip: np.ndarray) -> int | None:
        if strip.size == 0:
            return None
        binary = binarize(strip)
        text = _last_text(binary.max(axis=0) > 0, max(self.scales))
        if text is None:
            return None
        gray = strip.max(axis=2)
        scale = max(self.scales)
        tail = gray[:, max(0, text[1] - round(13 * scale)):text[1] + 3]
        score, line = self._unit(tail, self._style) if self._style is not None else (-1.0, 0)
        if score < UNIT_SURE:
            styles = [(font, s, y) for font in FONTS for s in self.scales for y in Y_PHASES]
            (score, line), style = max(((self._unit(tail, st), st) for st in styles), key=lambda r: r[0][0])
            if score < GLYPH_MIN:
                return None
            self._style = style
        font, scale, y_phase = self._style
        left = max(0, text[0] - 3)
        hits = []
        for key in _masters()[font]:
            for top, glyph in _glyph(font, key, scale, y_phase):
                y = line + top
                band = gray[max(0, y):y + glyph.shape[0], left:text[1] + 3]
                if band.shape[0] < glyph.shape[0] or band.shape[1] < glyph.shape[1]:
                    continue
                best = cv2.matchTemplate(band, glyph, cv2.TM_CCOEFF_NORMED).max(axis=0)
                peaks = np.flatnonzero((best >= GLYPH_MIN - AMBIGUOUS) & (best >= cv2.dilate(best[None], np.ones((1, 5)))[0]))
                hits += [(int(x) + left, float(best[x]), key, glyph.shape[1]) for x in peaks]
        ents = _time_entries(self._pick(hits), round(_CLUSTER_GAP * scale))
        units = [i for i, e in enumerate(ents) if e[2] in _UNIT_SECONDS]
        ents = ents[:units[-1] + 1] if units else []
        if not ents or any(e[1] < GLYPH_MIN or e[4] < AMBIGUOUS for e in ents) or np.mean([e[1] for e in ents]) < MEAN_MIN:
            return None
        if any(b[0] - (a[0] + a[3]) < -1.5 * scale for a, b in itertools.pairwise(ents)):
            return None  # 글자끼리 겹침 = 한 글자의 획을 다른 숫자로 한 번 더 센 것('8'의 왼쪽 획 → '1')
        rows = binary[max(0, line - round(10 * scale)):line + round(3 * scale)]
        if text[0] > 0 and np.count_nonzero(rows[:, text[0]:ents[0][0]].any(axis=0)) >= 3:
            return None  # 이름과 떨어진 시간 덩어리인데 앞 글자('1시간')를 못 읽음 — 남은 뒤쪽만 읽으면 틀린 값
        if _unexplained_ink(rows, [e[:4] for e in ents], scale):
            return None
        return _parse([e[2] for e in ents])

    @staticmethod
    def _pick(hits: list) -> list:
        """자리마다 가장 잘 맞는 글자 (x, 점수, 글자, 너비, 둘째 글자와의 차이)."""
        kept: list = []
        for x, score, key, w in sorted(hits, key=lambda h: -h[1]):
            center = x + w / 2
            rival = next((k for k in kept if abs(center - (k[0] + k[3] / 2)) < max(w, k[3]) * 0.5), None)
            if rival is None:
                kept.append([x, score, key, w, 1.0])
            elif key != rival[2]:
                rival[4] = min(rival[4], rival[1] - score)
        return sorted(kept, key=lambda k: k[0])
