"""Masked structural anchors shared by the two opt-in UI locators."""

from pathlib import Path

import cv2
import numpy as np

from .. import image_io


SCALES = (0.75, 1.0, 1.25, 1.5, 2.0)
# 위 배율로 못 찾았을 때만 보는 나머지 인터페이스 크기(12-28 — 110·120·130% 등)
OTHER_SCALES = (1.1, 1.2, 1.05, 1.15, 1.3, 1.35, 1.4, 1.6, 1.75)
ACCEPT = 0.97


def other_scales(trace):
    """더 찾아볼 배율. 단축바로 인터페이스 크기를 이미 알면(trace["interface_scale"]) 그 크기만 — 100%면 더 찾지 않는다."""
    known = trace.get("interface_scale")
    if known is None:
        return OTHER_SCALES
    return tuple(scale for scale in OTHER_SCALES if abs(scale - known) <= 0.03)


def assets(feature):
    root = Path(__file__).parent / "templates/autofind"
    result = {}
    for name in ("anchor", "mask"):
        flags = cv2.IMREAD_GRAYSCALE if name == "mask" else cv2.IMREAD_COLOR
        image = image_io.imread(root / f"{feature}_{name}.png", flags)
        if image is not None:
            result[name] = image
    return result


def candidates(frame, templates, trace, cancelled=None, accept=ACCEPT, peaks=3, scales=SCALES):
    anchor, mask = templates["anchor"], templates["mask"]
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or frame.dtype != np.uint8:
        trace["rejection"] = "invalid_frame"
        return []
    if mask.shape != anchor.shape[:2] or not np.any(mask):
        trace["rejection"] = "invalid_mask"
        return []
    ratio = min(1.0, 1280 / max(frame.shape[:2]))
    small = cv2.resize(frame, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA)
    trace.update(accept_score=accept, search_scales=list(scales),
                 transforms=["BGR masked CCORR_NORMED", "coarse max side <= 1280", "native-resolution refinement"],
                 coarse_ratio=ratio, candidates=[])
    found = []
    for scale in scales:
        if cancelled is not None and cancelled():
            return []
        w, h = round(anchor.shape[1] * scale), round(anchor.shape[0] * scale)
        cw, ch = max(2, round(w * ratio)), max(2, round(h * ratio))
        if cw > small.shape[1] or ch > small.shape[0]:
            continue
        template = cv2.resize(anchor, (cw, ch), interpolation=cv2.INTER_AREA)
        scaled_mask = cv2.resize(mask, (cw, ch), interpolation=cv2.INTER_NEAREST)
        scores = cv2.matchTemplate(small, template, cv2.TM_CCORR_NORMED, mask=scaled_mask)
        scores = np.nan_to_num(scores, nan=0, posinf=0, neginf=0)
        for _ in range(peaks):  # 배율마다 원본 정밀 비교할 봉우리 수(다른 UI가 자리를 차지해도 진짜가 빠지지 않게)
            _, score, _, point = cv2.minMaxLoc(scores)
            if score < 0.90:
                break
            x, y = (round(v / ratio) for v in point)
            left, top = max(0, x - 6), max(0, y - 6)
            right, bottom = min(frame.shape[1], x + w + 7), min(frame.shape[0], y + h + 7)
            crop = frame[top:bottom, left:right]
            if crop.shape[1] >= w and crop.shape[0] >= h:
                native = cv2.resize(anchor, (w, h), interpolation=cv2.INTER_AREA)
                native_mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
                refined = cv2.matchTemplate(crop, native, cv2.TM_CCORR_NORMED, mask=native_mask)
                refined = np.nan_to_num(refined, nan=0, posinf=0, neginf=0)
                _, score, _, point_native = cv2.minMaxLoc(refined)
                x, y = left + point_native[0], top + point_native[1]
                item = {"anchor": [x, y, w, h], "scale": scale, "score": float(score)}
                trace["candidates"].append(item)
                if score >= accept:
                    found.append(item)
            px, py = point
            scores[max(0, py - ch // 2):py + ch // 2 + 1,
                   max(0, px - cw // 2):px + cw // 2 + 1] = 0
    unique = []
    for item in sorted(found, key=lambda c: c["score"], reverse=True):
        x, y, w, h = item["anchor"]
        if not any(abs(x - other["anchor"][0]) < w / 2
                   and abs(y - other["anchor"][1]) < h / 2 for other in unique):
            unique.append(item)
    return unique


def native_band_candidates(frame, templates, trace, band_height, accept=ACCEPT, peaks=10):
    """화면 위쪽 띠만 원본 해상도·배율 1.0으로 찾는다(축소 손실 없음). 크기가 고정인 UI의 빠른 첫 단계."""
    anchor, mask = templates["anchor"], templates["mask"]
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or frame.dtype != np.uint8:
        return []
    band = frame[:min(frame.shape[0], int(band_height))]
    h, w = anchor.shape[:2]
    if band.shape[0] < h or band.shape[1] < w:
        return []
    scores = cv2.matchTemplate(band, anchor, cv2.TM_CCORR_NORMED, mask=mask)
    scores = np.nan_to_num(scores, nan=0, posinf=0, neginf=0)
    found = []
    for _ in range(peaks):
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        item = {"anchor": [x, y, w, h], "scale": 1.0, "score": float(score)}
        trace.setdefault("band_candidates", []).append(item)  # 진단: 둘째 후보와의 여유도 볼 수 있게 봉우리는 모두 기록
        if score < 0.90:
            break
        if score >= accept:
            found.append(item)
        scores[max(0, y - h // 2):y + h // 2 + 1, max(0, x - w // 2):x + w // 2 + 1] = 0
    return found
