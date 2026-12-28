"""인터페이스를 키운 화면(110%~)의 보스 체력 숫자 읽기(12-28).

늘려 그린 글자를 100%로 줄여 원래 판독기에 넣으면 획 굵기가 달라져 98%를 9%로 읽는 일이 있었다(앞자리만 확신 — 패턴 알림이 거짓으로 울림).
키운 화면은 글자가 커서 하나씩 떨어져 보이므로, 줄이지 않고 그대로 '정수 1~3자리 . 소수 2자리 %' 모양을 통째로 확인한다.
모양이 다르거나 한 글자라도 애매하면 못 읽음(None) — 틀린 값보다 안전.
"""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

INK_V = (150, 125, 110)  # 흰 글자 밝기 기준(가장자리 흐림 때문에 여러 값으로 보고 닮은 정도를 평균)
SAT_MAX = 110
TEXT_W = 100        # 바 오른쪽 끝에서 '100.00 %'까지 + 여유(100% px, 실측 92)
GLYPH_H = (12.75, 15.7)  # 숫자 높이(100% px, 실측 14~15, 11-06 보스들은 13) — 배율이 맞는지도 이것으로 걸러진다(100% 숫자를 110%로 보면 12.73)
ACCEPT, MARGIN = 0.70, 0.06
_CANVAS = (24, 18)


def _fit(glyph: np.ndarray) -> np.ndarray:
    """글자 조각(0/1) → 비율을 지켜 같은 칸에 넣고 살짝 흐리게 한 단위 벡터."""
    h, w = glyph.shape
    scale = min(20 / h, 14 / w)
    nh, nw = max(1, round(h * scale)), max(1, round(w * scale))
    canvas = np.zeros(_CANVAS, np.float32)
    top, left = (_CANVAS[0] - nh) // 2, (_CANVAS[1] - nw) // 2
    canvas[top:top + nh, left:left + nw] = cv2.resize(glyph.astype(np.float32), (nw, nh), interpolation=cv2.INTER_AREA)
    flat = cv2.GaussianBlur(canvas, (5, 5), 1.2).ravel()
    flat -= flat.mean()
    return flat / max(float(np.linalg.norm(flat)), 1e-6)


@lru_cache(maxsize=1)
def _references() -> tuple[np.ndarray, np.ndarray]:
    """흰 글자 숫자 표본(100% 화면에서 자른 것, boss_hp_reader의 저HP용과 같음)."""
    from .boss_hp_reader import _GRAY_SAMPLES
    pairs = [(int(digit), _fit(sample > 127)) for digit, samples in _GRAY_SAMPLES.items() for sample in samples]
    return np.array([d for d, _ in pairs]), np.stack([v for _, v in pairs])


def _segments(ink: np.ndarray, scale: float):
    """글자 줄에서 왼쪽부터 (숫자 조각들, 점 앞 숫자 개수). '정수 . 소수 두 자리' 모양이 아니면 None."""
    rows = np.flatnonzero(ink.sum(axis=1) >= 2)
    if not rows.size:
        return None
    cuts = np.flatnonzero(np.diff(rows) > 1)
    lines = [(part[0], part[-1]) for part in np.split(rows, cuts + 1)]
    line = max(lines, key=lambda r: r[1] - r[0])
    top = max(0, line[0] - 1)
    text = ink[top:line[1] + 2]
    columns = text.any(axis=0).astype(np.int8)
    edges = np.diff(np.pad(columns, 1))
    boxes = []
    for x0, x1 in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
        ys = np.flatnonzero(text[:, x0:x1].any(axis=1))
        boxes.append((x0, x1, ys[0], ys[-1] + 1))
    low, high = GLYPH_H[0] * scale, GLYPH_H[1] * scale
    kinds = []
    for x0, x1, y0, y1 in boxes:
        h, w = y1 - y0, x1 - x0
        if low <= h <= high and 2 * scale <= w <= 11 * scale:
            kinds.append("d")
        elif h <= 4.5 * scale and w <= 4.5 * scale and y1 >= text.shape[0] * 0.7:
            kinds.append(".")
        else:
            kinds.append("x")
    if kinds.count(".") != 1:
        return None
    dot = kinds.index(".")
    first = dot
    while first > 0 and kinds[first - 1] == "d" and boxes[first][0] - boxes[first - 1][1] <= 7 * scale:
        first -= 1
    if not 1 <= dot - first <= 3 or first > 0 and boxes[first][0] - boxes[first - 1][1] <= 9 * scale:
        return None  # 정수가 없거나, 바로 왼쪽에 알 수 없는 조각이 붙어 있음(앞자리를 빠뜨렸을 수 있음)
    if kinds[dot + 1:dot + 3] != ["d", "d"] or len(boxes) <= dot + 3:
        return None  # 소수 두 자리 뒤에 %가 있어야
    if boxes[dot + 3][0] - boxes[dot + 2][1] < 2.5 * scale:
        return None
    glyphs = [text[y0:y1, x0:x1] for x0, x1, y0, y1 in boxes[first:dot] + boxes[dot + 1:dot + 3]]
    return glyphs, dot - first


def read(crop: np.ndarray, scale: float) -> tuple[int, str] | None:
    """보스바 조각(오른쪽 끝 = 바 오른쪽 끝, 화면에 그려진 크기 그대로) → (정수 %, 소수 두 자리) 또는 None."""
    if crop is None or crop.ndim != 3 or crop.size == 0:
        return None
    h = crop.shape[0]
    area = crop[round(h * 0.12):round(h * 0.90), max(0, crop.shape[1] - round(TEXT_W * scale)):]
    hsv = cv2.cvtColor(np.ascontiguousarray(area), cv2.COLOR_BGR2HSV)
    labels, refs = _references()
    totals: dict[int, list] = {}
    for value in INK_V:
        found = _segments((hsv[:, :, 1] < SAT_MAX) & (hsv[:, :, 2] >= value), scale)
        if found is None:
            continue
        glyphs, count = found
        scores = np.stack([_fit(g) for g in glyphs]) @ refs.T
        per_digit = np.stack([scores[:, labels == d].max(axis=1) for d in range(10)], axis=1)
        totals.setdefault(count, []).append(per_digit)
    if len(totals) != 1:
        return None  # 못 봤거나 기준마다 자릿수가 다름
    (count, parts), = totals.items()
    mean = np.mean(parts, axis=0)
    ranked = np.sort(mean, axis=1)
    if ranked[:, -1].min() < ACCEPT or (ranked[:, -1] - ranked[:, -2]).min() < MARGIN:
        return None
    text = "".join(map(str, mean.argmax(axis=1)))
    whole = text[:count]
    if count > 1 and whole[0] == "0" or int(whole) > 100 or int(whole) == 100 and text[count:] != "00":
        return None
    return int(whole), text[count:]
