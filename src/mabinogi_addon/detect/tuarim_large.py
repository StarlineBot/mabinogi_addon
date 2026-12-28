"""키운 인터페이스(110%~)의 투아림 % 읽기(12-28, QA 4K 125% 제보).

글자는 흰 획에 어두운 테두리가 둘러 있어, 배경이 무엇이든 '획은 밝고 바로 둘레는 어둡다'는 모양만 비교한다.
100% 글자 표본(tuarim_small)을 세 배로 키운 칸에서 맞춰 보므로 화면이 몇 %로 그려졌든 같은 표본을 쓴다.
'%'를 먼저 찾고 왼쪽으로 한 자리씩. 숫자인지 애매하면 못 읽음(None) — 틀린 값보다 안전.
"""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

BOX = (42, 16)        # 100%의 읽는 칸
UP = 3                # 비교하는 칸의 확대
PERCENT_MIN = 0.62
DIGIT_MIN = 0.66      # 이 이상이면 숫자
BLANK_MAX = 0.50      # 이 아래면 빈 자리(그 사이는 애매 → None)
MARGIN = 0.05
BRIGHT_MIN = 0.8      # 획 밝기 ÷ '%' 획 밝기


def scale_of(width: int, height: int) -> float | None:
    """읽는 칸 크기 → 인터페이스 배율. 자동 찾기가 만든 칸(42×16의 배율)이 아니면 None."""
    scale = width / BOX[0]
    return scale if 1.04 <= scale <= 2.1 and abs(height - BOX[1] * scale) <= 1.01 else None


def _model(ink: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """흰 획 표본(0/1) → (밝기 모양, 비교할 자리). 둘레 한 칸은 어두운 테두리."""
    ink = np.pad(ink[:, ink.any(axis=0)], 1).astype(np.uint8)
    ring = cv2.dilate(ink, np.ones((3, 3), np.uint8))
    size = (ink.shape[1] * UP, ink.shape[0] * UP)
    tone = cv2.GaussianBlur(cv2.resize(ink.astype(np.float32), size, interpolation=cv2.INTER_NEAREST), (0, 0), 1.3)
    mask = cv2.resize(ring, size, interpolation=cv2.INTER_NEAREST).astype(np.float32)
    return tone, mask


@lru_cache(maxsize=1)
def _models():
    from . import tuarim_small
    digits: list[tuple[int, np.ndarray, np.ndarray]] = []
    percents = []
    for rendering in (tuarim_small._REFS, tuarim_small._UHD):
        if rendering is None:
            continue
        refs, labels, percent = rendering
        seen = set()
        for ref, label in zip(refs, labels):
            key = (int(label), ref.tobytes())
            if key not in seen:
                seen.add(key)
                digits.append((int(label), *_model(ref)))
        percents += [_model(p) for p in (percent if percent.ndim == 3 else [percent])]
    return digits, percents


def _match(image, model, mask):
    if image.shape[0] < model.shape[0] or image.shape[1] < model.shape[1]:
        return -1.0, (0, 0)
    scores = np.nan_to_num(cv2.matchTemplate(image, model, cv2.TM_CCOEFF_NORMED, mask=mask), nan=-1, posinf=-1, neginf=-1)
    _, score, _, point = cv2.minMaxLoc(scores)
    return float(score), point


def _brightness(image, point, tone) -> float:
    patch = image[point[1]:point[1] + tone.shape[0], point[0]:point[0] + tone.shape[1]]
    return float(patch[tone > tone.max() * 0.8].mean())


PERCENT_RIGHT, PERCENT_TOP = 36.3, 2.0  # 100% 칸에서 '%'의 오른쪽 끝·위(테두리 포함, 73장 중 72장이 같음)


def settle(frame: np.ndarray, box: tuple, scale: float, pad: int = 5) -> tuple | None:
    """장식으로 잡은 칸을 '%' 자리에 맞춰 옮긴다(키운 화면은 장식이 3px까지 어긋나 잡힌다). 거기서 숫자가 안 읽히면 None."""
    x, y, w, h = box
    pad = round(pad * scale)
    x0, y0 = max(0, x - pad), max(0, y - pad)
    trace: dict = {}
    if read(frame[y0:y + h + pad, x0:x + w + pad], scale, trace) is None:
        return None
    left, top, width = trace["at"]
    new = (round(x0 + ((left + width) / UP - PERCENT_RIGHT) * scale), round(y0 + (top / UP - PERCENT_TOP) * scale), w, h)
    x, y = new[:2]
    if x < 0 or y < 0 or x + w > frame.shape[1] or y + h > frame.shape[0]:
        return None
    return new if read(frame[y:y + h, x:x + w], scale) is not None else None


def read(region: np.ndarray, scale: float, trace: dict | None = None) -> int | None:
    """그려진 크기 그대로의 칸 → 0~100 또는 None."""
    digits, percents = _models()
    trace = {} if trace is None else trace
    if not percents or region is None or region.ndim != 3 or region.size == 0:
        return None
    size = (round(region.shape[1] / scale * UP), round(region.shape[0] / scale * UP))
    image = cv2.resize(region.min(axis=2), size, interpolation=cv2.INTER_CUBIC if UP > scale else cv2.INTER_AREA).astype(np.float32)
    image = np.clip(image, 60, 235)
    best = max(((*_match(image, tone, mask), tone) for tone, mask in percents), key=lambda r: r[0])
    trace["percent"] = best[0]
    if best[0] < PERCENT_MIN:
        return None
    (left, top) = best[1]
    trace["at"] = (left, top, best[2].shape[1])
    bright = _brightness(image, best[1], best[2])
    row = image[max(0, top - UP):top + best[2].shape[0] + UP]
    value, place = 0, 1
    for _ in range(3):
        found: dict[int, tuple[float, int]] = {}
        for digit, tone, mask in digits:
            width = tone.shape[1]
            # 글자 사이는 1~2px, 테두리 한 칸은 겹친다 — 더 겹치면 앞 글자의 세로획을 '1'로 본다
            x0, x1 = left - width - 2 * UP, left - width + UP + 2
            if x1 <= 0:
                continue
            x0 = max(0, x0)
            area = row[:, x0:x1 + width]
            score, point = _match(area, tone, mask)
            if score >= DIGIT_MIN and _brightness(area, point, tone) < bright * BRIGHT_MIN:
                continue  # 배경의 줄무늬
            if score > found.get(digit, (-1.0, 0))[0]:
                found[digit] = (score, x0 + point[0])
        ranked = sorted(((s, d, x) for d, (s, x) in found.items()), reverse=True)
        trace.setdefault("digits", []).append([(d, round(s, 2)) for s, d, _ in ranked[:2]])
        if not ranked or ranked[0][0] < BLANK_MAX:
            break
        if ranked[0][0] < DIGIT_MIN or len(ranked) > 1 and ranked[0][0] - ranked[1][0] < MARGIN:
            return None
        value += ranked[0][1] * place
        place *= 10
        left = ranked[0][2]
    if place == 1 or place > 10 and value < place // 10 or value > 100:
        return None
    return value
