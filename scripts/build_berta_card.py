"""베르타 카드 그림(12-05): 기획 투명판 docs/characters/assets/베르타/베르타_카드.png(896×1120, 최종_상반신 회색 배경·사슬 틈·반짝이 따냄)에서
얼굴 중심으로 확대해 잘라 카드 그림 438×547(가로/세로 0.8). 사용자 12-05 '다른 애들처럼 얼굴이 더 잘 보이게'.

    uv run --frozen python -m scripts.build_berta_card
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from mabinogi_addon.image_io import imread, write_sprite

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "characters" / "assets" / "베르타" / "베르타_카드.png"
OUT = ROOT / "src" / "mabinogi_addon" / "assets" / "characters" / "베르타" / "card.png"
BOX = (205, 222, 480)   # 사용자 12-06 '가슴이 좀 보이게 뒤로' → 480·위 90(기획) — 투명판 안 왼쪽 위 x, y, 폭(높이 = 폭 / 0.8)
SIZE = (438, 547)
SOLID = 0.85            # 이보다 불투명하면 제 색, 아래면(가장자리) 안쪽 불투명 이웃 색으로 — 흰 배경 섞인 회색 테두리 걷기(QA 12-06)


def defringe(img: np.ndarray, solid: float = SOLID) -> np.ndarray:
    """가장자리 칸의 RGB를 가까운 불투명 칸 중 가장 어두운 색(채널별 최솟값 — 머리카락 외곽선 색)으로 바꿈. 알파는 그대로.
    가장자리 = 반투명 칸 + 투명과 맞닿은 불투명 칸 중 흰 배경이 남은 무채색 점(채도 < 30, 밝기 > 55 — QA 12-06 머리 회색 점선)."""
    a = img[..., 3].astype(np.float32) / 255
    hsv = cv2.cvtColor(np.ascontiguousarray(img[..., :3]), cv2.COLOR_BGR2HSV)
    touch = cv2.dilate((a < 0.5).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    speck = touch & (a >= solid) & (hsv[..., 1] < 30) & (hsv[..., 2] > 55)
    known = (a >= solid) & ~speck
    rgb = img[..., :3].copy()
    rgb[~known] = 255
    todo = (a > 0) & ~known
    out = img.copy()
    for k in (7, 9, 17, 33, 65):
        low = cv2.erode(rgb, np.ones((k, k), np.uint8))
        reach = cv2.dilate(known.astype(np.uint8), np.ones((k, k), np.uint8)) > 0
        hit = todo & reach
        out[hit, :3] = low[hit]
        todo &= ~hit
        if not todo.any():
            break
    return out


def build() -> None:
    src = imread(SRC, cv2.IMREAD_UNCHANGED)
    x, y, w = BOX
    crop = defringe(src[y:y + round(w / 0.8), x:x + w])
    out = defringe(cv2.resize(crop, SIZE, interpolation=cv2.INTER_AREA))
    out[out[..., 3] == 0, :3] = 0
    write_sprite(OUT, out)


if __name__ == "__main__":
    build()
