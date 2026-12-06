"""베르타 카드 그림(12-05): 기획 투명판 docs/characters/assets/베르타/베르타_카드.png(896×1120, 최종_상반신 회색 배경·사슬 틈·반짝이 따냄)에서
얼굴 중심으로 확대해 잘라 카드 그림 438×547(가로/세로 0.8). 사용자 12-05 '다른 애들처럼 얼굴이 더 잘 보이게'.

    uv run --frozen python -m scripts.build_berta_card
"""
from __future__ import annotations

from pathlib import Path

import cv2

from mabinogi_addon.image_io import imread, write_sprite

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "characters" / "assets" / "베르타" / "베르타_카드.png"
OUT = ROOT / "src" / "mabinogi_addon" / "assets" / "characters" / "베르타" / "card.png"
BOX = (205, 222, 480)   # 사용자 12-06 '가슴이 좀 보이게 뒤로' → 480·위 90(기획) — 투명판 안 왼쪽 위 x, y, 폭(높이 = 폭 / 0.8)
SIZE = (438, 547)


def build() -> None:
    src = imread(SRC, cv2.IMREAD_UNCHANGED)
    x, y, w = BOX
    out = cv2.resize(src[y:y + round(w / 0.8), x:x + w], SIZE, interpolation=cv2.INTER_AREA)
    out[out[..., 3] == 0, :3] = 0
    write_sprite(OUT, out)


if __name__ == "__main__":
    build()
