"""모나 착장 카드(사용자 12-28 '해금 포트레이트 정했던 것도 나오게'): ♥200 후드티 + 레깅스, ♥300 흰 블라우스 고스로리.

원본: docs/characters/assets/모나/의상/<옷>/전신.png(1752×2336, 회색 배경) — 기본 전신(모나_전신.png)과 얼굴·머리카락 자리가 픽셀까지
같아서, 기본 카드(docs/characters/도구/모나_카드_만들기.py.txt)와 **같은 칸**을 잘라 얼굴 크기·눈높이가 저절로 맞음.
배경은 바깥에서 이어진 것 + 머리카락 사이에 갇힌 것을 지움. 흰 블라우스는 배경과 밝기가 비슷해 붉은 기운으로 가름(split).
결과: src/mabinogi_addon/assets/characters/모나/outfits/<key>/card.png(438×547).

    uv run --frozen --with pillow python -m scripts.build_mona_outfit_cards [모나 폴더]
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from mabinogi_addon.image_io import imread, write_sprite

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "characters" / "assets" / "모나"
APP = ROOT / "src" / "mabinogi_addon" / "assets" / "characters" / "모나"
CARDS = {"hoodie": "후드티_레깅스", "white_gothic": "흰블라우스_고스로리"}
TOP, CROP_H, CROP_W = 86, int(2336 * 0.42), int(int(2336 * 0.42) * 0.8)   # 기본 카드가 자른 칸(머리 꼭대기 86)
TOP_PAD = 44                    # 저장 px — 기본 카드와 같음(머리띠 4px는 이 여백 안)
TINT = 4.5       # 갇힌 덩어리의 붉은 기운(배경과의 빨강 차이): 배경 -4~+3, 흰 블라우스·끈·살빛 +5.7~+11(12-28 잰 값)
# 색으로 못 가르는 배경 틈(원본 px): 턱 오른쪽 목 뒤(살빛에 물듦 — 기본 카드 도구에서도 손으로 짚은 자리), 왼쪽 옆머리와 어깨 사이
POINTS = [(950, 470), (800, 530)]
SLEEVES = (640, 520, 1160, 1100)   # 흰 옷 칸 — 외곽선이 옅어(밝기 70~100) 회색 띠로 잘못 걷히지 않게 밝은 띠(150 넘음)만 걷음
LACE = (715, 515, 1110, 880)   # 블라우스 위 작은 레이스·주름 칸(원본 x0·y0·x1·y1) — 이 안의 400px 미만 덩어리는 색이 섞여 배경처럼 보여도 옷


def split(im: np.ndarray, diff: np.ndarray, bg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """배경색에 가까운 칸을 (배경, 흰 옷)으로 — 바깥에서 이어진 것과 갇힌 회색 덩어리는 배경, 붉은 기운이 있는 덩어리는 옷."""
    n, lab, stats, _ = cv2.connectedComponentsWithStats((diff < 14).astype(np.uint8), connectivity=4)
    area = stats[:, cv2.CC_STAT_AREA]
    red = np.bincount(lab.ravel(), im[..., 2].ravel(), n) / area - bg[2]
    cx, cy = stats[:, 0] + stats[:, 2] / 2, stats[:, 1] + stats[:, 3] / 2
    lace = (area < 400) & (cx > LACE[0]) & (cx < LACE[2]) & (cy > LACE[1]) & (cy < LACE[3])
    gone = (area >= 80) & (red < TINT) & ~lace
    gone[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = True
    gone[[lab[y, x] for x, y in POINTS]] = True
    gone[0] = False
    cloth = (area >= 80) & ~gone
    cloth[0] = False
    return gone[lab], cloth[lab]


def cutout(path: Path) -> np.ndarray:
    """회색 배경 전신 → BGRA."""
    im = imread(path, cv2.IMREAD_COLOR).astype(np.float32)
    bg = np.median(np.concatenate([im[0], im[-1], im[:, 0], im[:, -1]]), 0)
    diff = np.abs(im - bg).max(2)
    gone, cloth = split(im, diff, bg)
    cloth = cv2.dilate(cloth.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0   # 흰 옷과 그 가장자리는 건드리지 않음
    lum, sat = im.mean(2), im.max(2) - im.min(2)
    warm = (im[..., 2] - im[..., 0] > 12) & (im[..., 1] - im[..., 0] >= 3) & (lum > 170)   # 살빛
    dark = np.full(lum.shape, 70.0)
    dark[SLEEVES[1]:SLEEVES[3], SLEEVES[0]:SLEEVES[2]] = 150
    halo = (lum > dark) & (sat < 45) & ~warm & ~cloth   # 외곽선 바깥의 번진 회색 띠(6px까지)
    for _ in range(6):
        gone = (cv2.dilate(gone.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & (halo | gone)
    alpha = np.where(gone, 0.0, 1.0)
    ring = (cv2.dilate(gone.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & ~gone & (diff < 104) & ~warm & ~cloth
    alpha[ring] = np.clip((diff[ring] - 14) / 90, 0, 1)
    a3 = alpha[..., None]
    color = np.where(a3 > 0.05, (im - (1 - a3) * bg) / np.maximum(a3, 1e-3), im)
    out = np.dstack([np.clip(color, 0, 255), alpha * 255]).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats((out[..., 3] > 0).astype(np.uint8), connectivity=8)
    out[(stats[:, cv2.CC_STAT_AREA] < 60)[lab], 3] = 0
    return out


def crop(body: np.ndarray, left: int) -> np.ndarray:
    """기본 카드와 같은 칸 → 438×547(위 TOP_PAD 여백은 원본의 머리 위를 그대로 씀 — 머리띠가 안 잘림)."""
    scale = 547 / CROP_H
    pad = round(TOP_PAD / scale)
    box = body[TOP - pad:TOP - pad + CROP_H, left:left + CROP_W]
    image = np.array(Image.fromarray(np.ascontiguousarray(box)).resize((438, 547), Image.LANCZOS))
    image[image[..., 3] == 0, :3] = 0
    return image


def left_of(base: np.ndarray) -> int:
    """기본 카드의 자른 칸 왼쪽(머리 맨 위 10%의 가운데 기준 — 기본 카드 도구와 같음)."""
    cols = np.flatnonzero(base[TOP:TOP + int(base.shape[0] * 0.10), :, 3].max(0) > 20)
    return int((cols[0] + cols[-1]) // 2) - CROP_W // 2


def build(out: Path = APP) -> list[Path]:
    left = left_of(cutout(SRC / "모나_전신.png"))
    made = []
    for key, folder in CARDS.items():
        dest = out / "outfits" / key / "card.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_sprite(dest, crop(cutout(SRC / "의상" / folder / "전신.png"), left))
        made.append(dest)
    return made


if __name__ == "__main__":
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else APP))
