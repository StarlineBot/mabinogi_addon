"""Read the centered 0..15 word, never the nearby Tuarim percentage."""

import cv2
import numpy as np
import re
from zipfile import BadZipFile

from .. import paths

SHAPE = (23, 28)
MIN_SCORE = 0.88
MIN_MARGIN = 0.10


def prepare(region):
    if (not isinstance(region, np.ndarray) or region.dtype != np.uint8
            or region.ndim != 3 or region.shape[2] != 3
            or region.shape[0] < 16 or region.shape[1] < 19
            or not 1.1 <= region.shape[1] / region.shape[0] <= 1.35):
        return None
    normalized = cv2.resize(region, SHAPE[::-1], interpolation=cv2.INTER_AREA)
    ink = (normalized[4:19, 3:25].min(axis=2) >= 150).astype(np.float32)
    if (not ink.any() or ink[0].any() or ink[-1].any()
            or ink[:, 0].any() or ink[:, -1].any()):
        return None
    return ink


def _normalize(ink):
    vector = ink.ravel() - ink.mean()
    return vector / max(float(vector.std()), 1e-6)


def _load():
    try:
        with np.load(paths.detect_templates_dir() / "dorcha" / "refs.npz", allow_pickle=False) as data:
            refs, labels = data["refs"], data["labels"]
            if (refs.ndim != 2 or labels.ndim != 1 or labels.dtype.kind not in "iu"
                    or refs.dtype.kind not in "fiu" or refs.shape[1] != 330 or len(refs) != len(labels)
                    or set(labels.tolist()) != set(range(16)) or not np.isfinite(refs).all()):
                return None
            return refs.astype(np.float32), labels.astype(np.int64)
    except (OSError, ValueError, KeyError, EOFError, BadZipFile):
        return None


_REFS = _load()


def reference_assets():
    if _REFS is None:
        return {}
    refs, labels = _REFS
    return {f"word_{int(label)}_{index}": (ref.reshape(15,22)>0).astype(np.uint8)*255
            for index,(ref,label) in enumerate(zip(refs,labels))}


def references_from_assets(assets):
    refs, labels = [], []
    for name,image in sorted(assets.items()):
        match = re.fullmatch(r"word_([0-9]+)_([0-9]+)",name)
        if match is None:
            continue
        if (not isinstance(image,np.ndarray) or image.dtype != np.uint8
                or image.shape != (15,22) or not np.isin(image,[0,255]).all()
                or not image.any() or image.all()):
            return None
        labels.append(int(match[1]))
        refs.append(_normalize((image>0).astype(np.float32)))
    if set(labels) != set(range(16)):
        return None
    return np.asarray(refs,np.float32), np.asarray(labels,np.int64)


# ---- 키운 인터페이스(12-28) ----
# 100%로 줄일 때 반 픽셀만 어긋나도 획이 끊겨 못 읽는다 → 조금씩 옮겨 가며 줄이고, 밝기를 0/1로 자르지 않고 비교한다.
# 보정(73장 × 105~200% × 상자 1px 어긋남): 125% 이상 전부 맞음, 틀린 값 0. 서로 다른 값이 하나라도 나오면 못 읽음.
_SHIFTS = (0.0, -0.5, 0.5, -1.0, 1.0)
_SOFT_SCORE, _SOFT_MARGIN = 0.80, 0.06


def _soft_references(references):
    refs, labels = references
    blurred = [cv2.GaussianBlur((ref.reshape(15, 22) > 0).astype(np.float32), (0, 0), 0.6) for ref in refs]
    return np.stack([_normalize(image) for image in blurred]), labels


_SOFT = None if _REFS is None else _soft_references(_REFS)


def _read_large(region):
    """그려진 크기 그대로의 칸(28×23의 배율) → 값 또는 None."""
    if (_SOFT is None or not isinstance(region, np.ndarray) or region.dtype != np.uint8 or region.ndim != 3
            or region.shape[2] != 3 or not region.size):
        return None
    scale = region.shape[1] / SHAPE[1]
    if not 1.03 <= scale <= 2.1 or abs(region.shape[0] - SHAPE[0] * scale) > 1.5:
        return None
    refs, labels = _SOFT
    seen = set()
    for dy in _SHIFTS:
        for dx in _SHIFTS:
            move = np.float32([[scale, 0, (0.5 + dx) * scale - 0.5], [0, scale, (0.5 + dy) * scale - 0.5]])
            small = cv2.warpAffine(region, move, SHAPE[::-1], flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                                   borderMode=cv2.BORDER_REPLICATE)
            tone = np.clip((small[4:19, 3:25].min(axis=2).astype(np.float32) - 70) / 130, 0, 1)
            if (tone[0] > .6).any() or (tone[-1] > .6).any() or not (tone > .6).any():
                continue
            scores = refs @ _normalize(tone) / tone.size
            by_value = sorted(((float(scores[labels == value].max()), value) for value in range(16)), reverse=True)
            if by_value[0][0] >= _SOFT_SCORE and by_value[0][0] - by_value[1][0] >= _SOFT_MARGIN:
                seen.add(by_value[0][1])
    return seen.pop() if len(seen) == 1 else None


def read_dorcha(region, diagnostics=None, *, references=None):
    """가운데 숫자(0~15) 또는 None. 100% 기준으로 먼저, 안 읽히고 칸이 더 크면 키운 인터페이스로."""
    trace = diagnostics if diagnostics is not None else {}
    value = _read_native(region, trace, references=references)
    if value is None and isinstance(region, np.ndarray) and region.ndim == 3:
        value = _read_large(region)
        if value is not None:
            trace.pop("rejection", None)
            trace.update(candidate=value, large=True)
    return value


def _read_native(region, diagnostics=None, *, references=None):
    trace = diagnostics if diagnostics is not None else {}
    references = _REFS if references is None else references
    ink = prepare(region)
    if ink is None or references is None:
        trace["rejection"] = "invalid_input" if ink is None else "missing_references"
        return None
    refs, labels = references
    scores = refs @ _normalize(ink) / ink.size
    by_value = sorted(((float(scores[labels == value].max()), value) for value in range(16)), reverse=True)
    score, value = by_value[0]
    margin = score - by_value[1][0]
    trace.update(score=score, margin=margin, candidate=value, min_score=MIN_SCORE, min_margin=MIN_MARGIN)
    if score < MIN_SCORE or margin < MIN_MARGIN:
        trace["rejection"] = "uncertain_word"
        return None
    return value
