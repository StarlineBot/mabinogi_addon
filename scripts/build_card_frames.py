"""캐릭터 카드 테두리(기획 11-25, docs/characters/카드_테두리.md) — 원본 테두리를 카드(224×280) 크기로 9칸 나눠 늘려
2배 해상도 그림 하나로 저장: assets/characters/<폴더>/frame.png + frame.json {x, y, w, h}(카드 왼쪽 위 기준 px, 카드 좌표).

- 원본의 '테두리 선 사각형'(L,T,R,B)을 카드 사각형에 맞춤. 가로는 배율 c = 카드폭 / (R−L) 하나, 세로는 모서리 CS px만
  비율 그대로(위·아래 묶음) 두고 가운데 변만 늘림/줄임. 선 밖 장식(날개·리본)은 카드 밖으로 넘침(x·y가 음수).

    uv run --frozen python -m scripts.build_card_frames
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from mabinogi_addon.image_io import imread
from mabinogi_addon.image_io import write_sprite as imwrite   # 알파 0 RGB 0·압축 9

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "characters" / "assets"
ASSETS = ROOT / "src" / "mabinogi_addon" / "assets" / "characters"
CARD_W, CARD_H = 224, 280
SCALE = 2   # 저장 해상도(카드 2배)

# 이름: (L, T, R, B, 모서리 CS) — 원본 px(기획 측정)
FRAMES = {
    "다래": (85, 43, 1104, 1304, 250),
    "아리아": (146, 64, 1106, 1195, 330),
    "레나": (93, 36, 1087, 1290, 340),
    "이안": (86, 33, 1103, 1304, 110),
    "Starline": (110, 40, 1040, 1273, 300),
    # 시엘(기획 12-01, 사용자 '은색 시안 그대로'): 위·아래 가운데 장식은 선 밖 — 모서리 40, 세로는 양옆 기둥만 늘어남
    "시엘": (158, 294, 1032, 1073, 40),
    # 베르타(기획 12-05 카드_테두리.md): Gemini 회색 배경을 기획이 따낸 투명본 — 액자가 거의 정사각형이라 세로 가운데 변만 약 1.25배, 뿔은 카드 위로 넘침
    "베르타": (179, 178, 845, 846, 260),
}
# 가로만 다른 사각형에 맞춤(세로는 위 표 그대로): 이름 → (가로 L, 가로 R) 원본 px. 시엘(사용자 12-01 '좌우 크기만 좀 줄이면' — 옆 아리아
# 테두리와 맞닿음): 바깥 기둥(89~1099)이 카드 밖 6px 안쪽에 들도록 111~1078을 카드 폭에 — 가로만 0.91배, 안쪽 액자 선은 카드 안 약 10px
FIT_X = {"시엘": (111, 1078)}
# 액자 띠 칠하기(사용자 12-05 '액자가 투명한 게 이상, 금장 사이 색도 다름'): 베르타 테두리는 Gemini 회색 배경을 따낸 것이라
# 금줄 사이 틈이 반투명·회백색으로 들쭉날쭉 → 바깥 금줄 사각형 안 ~ 안쪽 금줄 사각형 밖(띠)의 틈을 한 색으로 채움.
# 이름: (바깥 L, T, R, B, 안쪽 L, T, R, B — 원본 px, 남길 사각형들(뿔), 칠할 색 BGR)
FILL_BAND = {"베르타": ((179, 178, 845, 846), (228, 228, 795, 795), ((400, 0, 620, 230),), (34, 62, 52))}


def fill_band(src: np.ndarray, spec) -> np.ndarray:
    """띠 안에서 금줄·장식(불투명하고 채도 있는 칸)만 남기고 나머지(반투명·회백색 틈)를 한 색으로 — 결과 띠는 불투명."""
    (ol, ot, orr, ob), (il, it, ir, ib), keep, color = spec
    out = src.copy()
    h, w = src.shape[:2]
    band = np.zeros((h, w), bool)
    band[ot:ob + 1, ol:orr + 1] = True
    band[it:ib + 1, il:ir + 1] = False
    for x0, y0, x1, y1 in keep:
        band[y0:y1, x0:x1] = False
    hsv = cv2.cvtColor(src[..., :3], cv2.COLOR_BGR2HSV)
    pale = (hsv[..., 1] < 60) & (hsv[..., 2] > 150)   # 회백색 틈(배경 따낸 자국)
    solid = (src[..., 3] >= 250) & ~pale
    alpha = src[..., 3:4].astype(np.float32) / 255
    mixed = (src[..., :3] * alpha + np.array(color, np.float32) * (1 - alpha)).astype(np.uint8)
    fill = band & ~solid
    out[fill, :3] = np.where(pale[fill][:, None], np.array(color, np.uint8), mixed[fill])
    out[fill, 3] = 255
    return out


def nine_slice(src: np.ndarray, box: tuple[int, int, int, int, int], w: int, h: int) -> tuple[np.ndarray, int, int]:
    """(결과 그림, 카드 왼쪽 위의 결과 안 x, y) — 결과에서 카드 사각형은 (x, y, w, h)."""
    left, top, right, bottom, cs = box
    sh, sw = src.shape[:2]
    c = w / (right - left)
    full = cv2.resize(src, (round(sw * c), round(sh * c)), interpolation=cv2.INTER_AREA)
    ox, oy = round(left * c), round(top * c)
    top_end = round((top + cs) * c)                  # 위 묶음(원본 0 ~ T+CS)
    bot_start = round((bottom - cs) * c)              # 아래 묶음(원본 B−CS ~ 끝)
    out_h = oy + h + (full.shape[0] - round(bottom * c))
    out = np.zeros((out_h, full.shape[1], 4), np.uint8)
    dest_bot = oy + h - (round(bottom * c) - bot_start)
    mid_h = dest_bot - top_end
    out[:top_end] = full[:top_end]
    out[dest_bot:] = full[bot_start:bot_start + (out_h - dest_bot)]
    if mid_h > 0:
        out[top_end:dest_bot] = cv2.resize(full[top_end:bot_start], (full.shape[1], mid_h), interpolation=cv2.INTER_AREA)
    return out, ox, oy


def build() -> dict[str, dict]:
    done = {}
    for folder, box in FRAMES.items():
        src = imread(SRC / folder / "카드_테두리.png", cv2.IMREAD_UNCHANGED)
        if folder in FILL_BAND:
            src = fill_band(src, FILL_BAND[folder])
        image, ox, oy = nine_slice(src, box, CARD_W * SCALE, CARD_H * SCALE)
        if folder in FIT_X:   # 가로만 줄임 — 카드 왼쪽 = 원본 가로 L
            fit_l, fit_r = FIT_X[folder]
            sx = (box[2] - box[0]) / (fit_r - fit_l)
            image = cv2.resize(image, (round(image.shape[1] * sx), image.shape[0]), interpolation=cv2.INTER_AREA)
            ox = round(ox / box[0] * fit_l * sx)
        ys, xs = np.nonzero(image[..., 3] > 0)   # 투명한 바깥은 잘라 냄
        x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        image = image[y0:y1, x0:x1]
        meta = {"x": float(round((x0 - ox) / SCALE, 2)), "y": float(round((y0 - oy) / SCALE, 2)),
                "w": float(round((x1 - x0) / SCALE, 2)), "h": float(round((y1 - y0) / SCALE, 2))}
        imwrite(ASSETS / folder / "frame.png", image)
        (ASSETS / folder / "frame.json").write_text(json.dumps(meta) + "\n", encoding="utf-8")
        done[folder] = meta
    return done


if __name__ == "__main__":
    for folder, meta in build().items():
        print(folder, meta)
