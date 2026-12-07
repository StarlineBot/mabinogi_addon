"""비요른 카드 그림·액자 만들기(사용자 확인 12-07 — 봇 DEV가 넘긴 처리 + 애드온 DEV 조정).

원본(docs/characters/assets/비요른/): 액자 Character_card_frame_design_e3a49f95_2K.png, 기본 털 코트 비요른_최종_전신.png,
♥100 셔츠 비요른_최종_전신.png_b7f8f20c_2K.png, ♥300 예복 비요른_최종_전신.png_a2b776a7_2K.png.
결과(기본 docs/characters/assets/비요른/카드/): card.png(기본)·card_shirt.png·card_formal.png(438×547)·frame.png·frame.json.
앱 폴더에는 비요른 노출 작업 때 옮김(착장 키가 정해진 뒤 outfits/<키>/card.png).

    uv run --frozen --with pillow python -m scripts.build_bjorn_card [출력 폴더]

- 액자: 바깥·안쪽 순백만 투명 → 위·아래 막대의 무늬 없는 열(475~553, 1494~1572) 잘라 붙임 → 떨어진 점 여백 잘라냄 →
  사각형 테두리를 다른 캐릭터처럼 카드와 똑같이 224×280(가로만 약 4% 줄임), 방패는 위로 약 12 넘침.
- 셔츠·예복: 회색 배경·팔 사이 틈·워터마크 지움 → 흰 테두리 벗김. 기본 털 코트는 털이 배경 회색과 같아 바깥에서 이어진
  배경만 지우고 흰 테두리 벗기기는 안 함(안쪽 틈까지 지우면 털에 구멍).
- 카드: 머리 꼭대기~허리 4:5, 438×547, 위에 24 저장 px(논리 약 12) 비워 머리 위 여백(사용자 '약간 아래로').
  착장 카드는 자르는 틀을 옆으로 옮겨 얼굴을 기본 카드 얼굴 자리에(착장 카드 테스트 ±6px — 처음엔 셔츠 20·예복 18px 어긋남).
- 머리 바깥선: 회색 배경이 섞인 반투명 칸을 가까운 머리카락 색으로(dehalo, QA 12-07 반려 — 흰 털 가장자리는 그대로).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SRC = Path(__file__).resolve().parents[1] / "docs" / "characters" / "assets" / "비요른"
OUT = SRC / "카드"
FRAME_SRC = "Character_card_frame_design_e3a49f95_2K.png"
CARDS = {"card": ("비요른_최종_전신.png", "outer"), "card_shirt": ("비요른_최종_전신.png_b7f8f20c_2K.png", "full"),
         "card_formal": ("비요른_최종_전신.png_a2b776a7_2K.png", "full")}
CUT_COLUMNS = ((0, 475), (553, 1494), (1572, None))   # 액자 4:5 맞춤 — 남길 열
FRAME_CROP = (177, 21, 1712, 1932)                     # 떨어진 점 여백 뺀 액자
CARD_W, CARD_H = 224, 280
TOP_PAD = 24


def _bbox_crop(img: Image.Image) -> Image.Image:
    return img.crop(img.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox())


def frame_alpha(im: Image.Image) -> Image.Image:
    a = np.array(im.convert("RGBA")).astype(np.float32)
    rgb = a[..., :3]
    mn, mx = rgb.min(2), rgb.max(2)
    h, w = mn.shape
    mask = Image.fromarray(((mn >= 248) & (mx - mn <= 4)).astype(np.uint8) * 255).convert("L").copy()
    for seed in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (w // 2, h // 2)]:
        if mask.getpixel(seed) == 255:
            ImageDraw.floodfill(mask, seed, 128)
    region = np.array(mask) == 128
    ring = np.array(Image.fromarray((region * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(7))) > 0
    ring &= ~region
    alpha = np.full((h, w), 255.0)
    alpha[region] = 0
    t = np.clip((255 - mn) / (255 - 200), 0, 1)
    alpha[ring] = np.minimum(alpha[ring], t[ring] * 255)
    af = alpha / 255.0
    dec = np.clip((rgb - (1 - af)[..., None] * 255) / np.maximum(af, 1e-3)[..., None], 0, 255)
    rgb_out = np.where(ring[..., None], dec, rgb)
    return _bbox_crop(Image.fromarray(np.dstack([rgb_out, alpha]).astype(np.uint8), "RGBA"))


def char_alpha(im: Image.Image, holes: bool = True, tol: int = 14) -> Image.Image:
    """회색 배경 지우기. holes=False면 바깥에서 이어진 배경만(털 코트)."""
    a = np.array(im.convert("RGBA")).astype(np.float32)
    rgb = a[..., :3]
    h, w = rgb.shape[:2]
    edge = np.concatenate([rgb[:4].reshape(-1, 3), rgb[-4:].reshape(-1, 3), rgb[:, :4].reshape(-1, 3),
                           rgb[:, -4:].reshape(-1, 3)])
    bg = np.median(edge, axis=0)
    dist = np.abs(rgb - bg).max(2)
    bgmask = (dist <= tol).astype(np.uint8) * 255
    m = Image.fromarray(bgmask).convert("L").copy()
    for seed in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]:
        if m.getpixel(seed) == 255:
            ImageDraw.floodfill(m, seed, 128)
    if holes:
        er = np.array(Image.fromarray(bgmask).filter(ImageFilter.MinFilter(5))) > 0
        ys, xs = np.nonzero(er & (np.array(m) == 255))
        for y, x in zip(ys[::50], xs[::50], strict=True):
            if m.getpixel((int(x), int(y))) != 255:
                continue
            ImageDraw.floodfill(m, (int(x), int(y)), 64)
            cur = np.array(m)
            area = (cur == 64).sum()
            cur[cur == 64] = 128 if area >= 300 else 200
            m = Image.fromarray(cur).convert("L").copy()
    region = np.array(m) == 128
    fg = Image.fromarray((~region).astype(np.uint8) * 255).convert("L").copy()
    ImageDraw.floodfill(fg, (w // 2, int(h * 0.45)), 128)   # 몸 덩어리만(워터마크 등 제거)
    body = np.array(fg) == 128
    region = ~body
    ring = (np.array(Image.fromarray((region * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(5))) > 0) & body
    alpha = np.where(region, 0.0, 255.0)
    t = np.clip(dist / 40.0, 0, 1)
    alpha[ring] = t[ring] * 255
    af = alpha / 255.0
    dec = np.clip((rgb - (1 - af)[..., None] * bg) / np.maximum(af, 1e-3)[..., None], 0, 255)
    rgb_out = np.where(ring[..., None], dec, rgb)
    return _bbox_crop(Image.fromarray(np.dstack([rgb_out, alpha]).astype(np.uint8), "RGBA"))


def defringe(im: Image.Image) -> Image.Image:
    a = np.array(im.convert("RGBA")).astype(np.float32)
    rgb, alpha = a[..., :3], a[..., 3].copy()
    mn, mx = rgb.min(2), rgb.max(2)
    whiteish = (mn >= 105) & ((mx - mn) <= 22)
    for _ in range(8):
        clear = alpha < 128
        near = np.array(Image.fromarray((clear * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3))) > 0
        strip = near & ~clear & whiteish
        if not strip.any():
            break
        alpha[strip] = 0
    clear = alpha < 128
    edge = (np.array(Image.fromarray((clear * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3))) > 0) & ~clear
    lum = rgb.mean(2)
    alpha[edge] = np.minimum(alpha[edge], np.clip((245 - lum[edge]) / 80, 0.45, 1) * 255)
    return Image.fromarray(np.dstack([rgb, alpha]).astype(np.uint8), "RGBA")


def dehalo(card: Image.Image, solid: float = 0.85) -> Image.Image:
    """머리 바깥선 회색 점(QA 12-07 반려 — 베르타 12-06과 같은 결함) 걷기: 회색 배경이 섞인 가장자리 칸(반투명 칸 중 채도 < 60 — 보라·갈색 끼인 것 포함,
    투명과 맞닿은 불투명 밝은 무채색 점) 중 둘레 11×11에 검은 머리(알파 ≥ 0.8·밝기 < 60) 칸이 흰 털(불투명 밝은 무채색) 칸보다
    많은 칸만 RGB를 가까운 불투명 칸의 채널별 최솟값(머리카락 색)으로. 알파는 그대로. 흰 털 깃·목도리 가장자리는 둘레가
    털이라 그대로(털 안 어두워짐). 피부는 유채색이라 털로 안 셈(귀 위 머리 가닥도 고침)."""
    import cv2

    img = np.array(card.convert("RGBA"))
    a = img[..., 3].astype(np.float32) / 255
    lum = img[..., :3].astype(np.float32).mean(2)
    sat = cv2.cvtColor(img[..., :3], cv2.COLOR_RGB2HSV)[..., 1]
    solid_px = a >= solid
    grey = sat < 40
    k = np.ones((11, 11), np.float32)
    hair = cv2.filter2D(((a >= 0.8) & (lum < 60)).astype(np.float32), -1, k, borderType=cv2.BORDER_CONSTANT)
    fur = cv2.filter2D((solid_px & grey & (lum > 150)).astype(np.float32), -1, k, borderType=cv2.BORDER_CONSTANT)
    touch = cv2.dilate((a < 0.5).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    speck = solid_px & touch & grey & (lum > 55)
    todo = (((a > 0) & ~solid_px & (sat < 60)) | speck) & (hair >= 1) & (hair > fur)
    filled = img[..., :3].copy()
    filled[~solid_px | speck] = 255
    out = img.copy()
    for size in (7, 11, 15, 21):
        low = cv2.erode(filled, np.ones((size, size), np.uint8))
        hit = todo & (low.mean(2) < lum)
        out[hit, :3] = low[hit]
        todo &= ~hit
    return Image.fromarray(out, "RGBA")


def make_card(c: Image.Image, shift: float = 0.0) -> Image.Image:
    """shift = 카드 px만큼 자르는 틀을 옆으로(착장 얼굴을 기본 카드 얼굴 자리에 — face_shift)."""
    w, h = c.size
    a = np.array(c.getchannel("A"))
    cols = np.nonzero(a[: int(h * 0.12)].max(0) > 20)[0]
    cx = (cols[0] + cols[-1]) // 2 + round(shift * int(h * 0.40) * 0.8 / 438)
    ch = int(h * 0.40)
    cw = int(ch * 0.8)
    x0 = cx - cw // 2
    card = Image.new("RGBA", (cw, ch))
    card.alpha_composite(c.crop((max(x0, 0), 0, min(x0 + cw, w), ch)), (max(-x0, 0), 0))
    card = card.resize((438, 547), Image.LANCZOS)
    out = Image.new("RGBA", card.size)
    out.alpha_composite(card.crop((0, 0, card.width, card.height - TOP_PAD)), (0, TOP_PAD))
    return out


def face_shift(base: Image.Image, card: Image.Image) -> int:
    """착장 카드 얼굴이 기본 카드 얼굴보다 옆으로 몇 px(카드 px) — 얼굴 틀(build_outfit_cards.FACE, 착장 카드 테스트와 같은 틀) 맞춤."""
    import cv2

    from scripts.build_outfit_cards import FACE

    def gray(im: Image.Image) -> np.ndarray:
        arr = np.array(im.convert("RGBA")).astype(np.float32)
        a = arr[..., 3:4] / 255
        return (arr[..., :3].mean(2, keepdims=True) * a + 255 * (1 - a))[..., 0].astype(np.uint8)

    h, w = base.height, base.width
    y0, y1, x0, x1 = int(FACE[0] * h), int(FACE[1] * h), int(FACE[2] * w), int(FACE[3] * w)
    _lo, _hi, _l, loc = cv2.minMaxLoc(cv2.matchTemplate(gray(card), gray(base)[y0:y1, x0:x1], cv2.TM_CCOEFF_NORMED))
    return loc[0] - x0


def build_frame(src: Image.Image) -> tuple[Image.Image, dict]:
    raw = frame_alpha(src)
    w, h = raw.size
    parts = [(a, b if b is not None else w) for a, b in CUT_COLUMNS]
    joined = Image.new("RGBA", (sum(b - a for a, b in parts), h))
    x = 0
    for a, b in parts:
        joined.paste(raw.crop((a, 0, b, h)), (x, 0))
        x += b - a
    f = joined.crop(FRAME_CROP)
    opaque = np.array(f)[..., 3] > 128
    rows, cols = np.nonzero(opaque.mean(1) > 0.6)[0], np.nonzero(opaque.mean(0) > 0.6)[0]
    sx, sy = CARD_W / (cols.max() - cols.min()), CARD_H / (rows.max() - rows.min())
    lw, lh = f.width * sx, f.height * sy
    out = f.resize((round(lw * 2), round(lh * 2)), Image.LANCZOS)
    arr = np.array(out)
    arr[..., :3][arr[..., 3] == 0] = 0
    meta = {"x": round(float(-cols.min() * sx), 1), "y": round(float(-rows.min() * sy), 1),
            "w": round(float(lw), 1), "h": round(float(lh), 1)}
    return Image.fromarray(arr), meta


def build(out: Path = OUT) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    frame, meta = build_frame(Image.open(SRC / FRAME_SRC))
    frame.save(out / "frame.png", optimize=True)
    (out / "frame.json").write_text(json.dumps(meta), encoding="utf-8")
    base = None
    for name, (file, mode) in CARDS.items():
        cut = char_alpha(Image.open(SRC / file), holes=mode == "full")
        cut = defringe(cut) if mode == "full" else cut
        card = make_card(cut)
        if base is None:
            base = card
        else:   # 착장 카드는 얼굴을 기본 카드 얼굴 자리에(옷을 바꿔도 얼굴이 옆으로 튀지 않게)
            card = make_card(cut, face_shift(base, card))
        dehalo(dehalo(card)).save(out / f"{name}.png", optimize=True)
    return meta


if __name__ == "__main__":
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT))
