"""베르타 착장 카드(기획 12-07 — 사용자 확정 옷 이름): ♥100 knit '오프숄더 니트', ♥300 gold_gown '금빛 자수 드레스'.

원본(docs/characters/assets/베르타/): 베르타_니트_얼굴기본.png(니트 — 기획 12-10 R24 기본 전신 얼굴을 붙인 판), 베르타_착장시안_티아라_눈수정.png(드레스 — 기획 12-06 눈만 고친 판, 12-09 QA)
— 1792×2400 회색 배경 전신. 회색 배경·팔 사이 틈·워터마크(오른쪽 아래 별) 지움(build_bjorn_card.char_alpha) → 기본 card.png
얼굴에 맞춰(build_outfit_cards.fit — 얼굴 템플릿 배율·위치) 같은 자리·크기로 → 머리 가장자리 회색 기운 걷기(build_berta_card.defringe).
결과: src/mabinogi_addon/assets/characters/베르타/outfits/<key>/card.png(438×547).

    uv run --frozen --with pillow python -m scripts.build_berta_outfit_cards
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from mabinogi_addon.image_io import imread, write_sprite
from scripts.build_berta_card import defringe
from scripts.build_bjorn_card import char_alpha
from scripts.build_outfit_cards import chain_cut, clean_hair, fit

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "characters" / "assets" / "베르타"
APP = ROOT / "src" / "mabinogi_addon" / "assets" / "characters" / "베르타"
CARDS = {"knit": "베르타_니트_얼굴기본.png", "gold_gown": "베르타_착장시안_티아라_눈수정.png"}
CLEAN = {"knit"}   # 뿔 사슬 사이 회색 자르기(원본 해상도, chain_cut) + 머리 둘레·가닥 틈 회색 점 지우기(clean_hair) — 기획 12-10 R24,
#                    사용자가 본 건 니트만(드레스는 그대로)
MIN_HOLE = 20   # 머리 웨이브 사이로 보이는 작은 회색 틈도 지움(300이면 왼쪽 머리 가장자리에 흰 조각이 남음)
MAX_K = 1.6     # 전신(1792×2400) → 카드 배율 찾는 상한(얼굴 템플릿 맞춤, 0.01 단위)


def cutout(path: Path) -> np.ndarray:
    """회색 배경 전신 → BGRA(몸 덩어리만)."""
    src = Image.open(path)
    rgba = np.array(char_alpha(src))
    bg = np.median(np.array(src.convert("RGB"))[:8].reshape(-1, 3), axis=0)
    return np.ascontiguousarray(clear_gaps(rgba, bg)[..., [2, 1, 0, 3]])


def clear_gaps(rgba: np.ndarray, bg: np.ndarray, tol: int = 14) -> np.ndarray:
    """char_alpha가 남긴 작은 안쪽 틈(넓이 < 300 — 머리 웨이브 사이로 보이는 회색 배경)도 투명으로.
    배경색에 가까운(tol) 불투명 덩어리 중 MIN_HOLE 이상, 가장자리 1px는 반투명(배경과 거리 비례)."""
    out = rgba.copy()
    dist = np.abs(rgba[..., :3].astype(np.float32) - bg).max(2)
    gap = ((dist <= tol) & (rgba[..., 3] > 0)).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(gap, connectivity=4)
    keep = np.zeros(n, bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= MIN_HOLE
    hole = keep[lab]
    out[hole, 3] = 0
    ring = (cv2.dilate(hole.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & ~hole & (out[..., 3] > 0)
    out[ring, 3] = np.minimum(out[ring, 3], np.clip(dist[ring] / 40.0, 0, 1) * 255).astype(np.uint8)
    return out


def build(out: Path = APP) -> dict[str, tuple[float, float]]:
    card = imread(APP / "card.png", cv2.IMREAD_UNCHANGED)
    done = {}
    for key, file in CARDS.items():
        body = cutout(SRC / file)
        if key in CLEAN:
            body = chain_cut(body)[0]
        image, score, k = fit(card, body, MAX_K)
        image = defringe(image)
        if key in CLEAN:
            image = clean_hair(image)[0]
        image[image[..., 3] == 0, :3] = 0
        dest = out / "outfits" / key / "card.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_sprite(dest, image)
        done[key] = (round(score, 3), round(k, 3))
    return done


if __name__ == "__main__":
    import sys
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else APP))
