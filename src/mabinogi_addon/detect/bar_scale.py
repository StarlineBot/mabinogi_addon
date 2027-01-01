"""보스 체력바 폭으로 게임 인터페이스 크기(배율) 알기 — 100%가 아닐 때(12-28).

보스 체력바는 해상도와 무관하게 100%에서 폭 521px(tests/data 보스 화면 82장 모두)이고 배율만큼 함께 커진다(125% = 651px).
그래서 바 폭 하나로 배율이 정해진다(재는 곳: detect/boss_read). 디버프 줄은 찍은 조각을 100% 크기로 줄여 지금 판독에 그대로 넣는다
(판독 코드·기준 그림은 하나). 배율은 자동 찾기와 보스 탭이 확인해 여기 두고, 디버프 엔진도 같은 값을 쓴다.
"""
from __future__ import annotations

import cv2
import numpy as np

BAR_W, BAR_H = 521, 37
STEP = 0.05         # 게임 인터페이스 크기는 5% 단위로 본다(한 칸 = 26px)
MIN, MAX = 0.9, 2.0  # 90% 미만은 자동 찾기의 최소 폭(461px)보다 짧다
WIDTH_TOL = 4       # 실측 폭 518~523(100%에서 — 배율만큼 함께 늘어난다)

_current = 1.0


def current() -> float:
    """지금 쓰는 배율. 확인된 적 없으면 1.0."""
    return _current


def set_current(scale: float) -> None:
    global _current
    _current = float(scale) if MIN <= scale <= MAX else 1.0


def of_width(width: int) -> float | None:
    """바 폭 → 배율. 5% 단위에 맞지 않으면 None."""
    scale = round(round(width / BAR_W / STEP) * STEP, 2)
    return scale if MIN <= scale <= MAX and abs(width - BAR_W * scale) <= WIDTH_TOL * max(1.0, scale) else None


def of_box(w: int, h: int) -> float:
    """자동 찾기가 잡은 상자(폭·높이 둘 다 그 배율) → 배율. 아니면 1.0(손으로 잡은 상자 등)."""
    scale = of_width(w)
    return scale if scale is not None and abs(h - BAR_H * scale) <= 2 else 1.0


def fits(w: int, h: int) -> bool:
    """자동 찾기가 남긴 상자로 맞는 크기인가 — 폭이 어느 배율이고 높이도 그 배율. 예전 판은 125%에서도 높이를 37로 남겼다(650×38)."""
    scale = of_width(w)
    return scale is not None and abs(h - BAR_H * scale) <= 2


def resize(crop: np.ndarray, scale: float, interpolation: int = cv2.INTER_LINEAR) -> np.ndarray:
    """그 배율로 그려진 조각 → 100% 크기."""
    if scale == 1.0 or crop is None or crop.size == 0:
        return crop
    h, w = crop.shape[:2]
    return cv2.resize(crop, (max(1, round(w / scale)), max(1, round(h / scale))), interpolation=interpolation)


def normalize_box_height(box: tuple[int, int, int, int], screen_h: int, dpr: float = 1.0) -> tuple[int, int, int, int]:
    """손으로 잡은 상자의 세로 중심은 두고 높이를 바 높이(물리 37px — 해상도와 무관)로. box·screen_h는 논리 좌표, dpr = 화면 배율."""
    x, y, w, h = box
    height = round(BAR_H / (dpr or 1.0))
    top = round(y + h / 2 - height / 2)
    return int(x), max(0, min(int(top), screen_h - height)), int(w), int(height)
