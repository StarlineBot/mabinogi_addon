"""착장 카드 그림 만들기(기획 11-25) — 상반신.png를 지금 card.png와 같은 틀로(얼굴 맞춤) 잘라
assets/characters/<폴더>/outfits/<key>/card.png 로 저장.

방법: card.png(회색, 흰 배경 합성)의 얼굴 영역(세로 18~55%, 가로 28~72%)을 템플릿으로, 상반신을 배율 0.25~1.2(96단계)
바꿔 가며 matchTemplate(TM_CCOEFF_NORMED) → 최고 위치·배율로 card 크기 캔버스(투명)에 붙임.

    uv run --frozen python -m scripts.build_outfit_cards [폴더/key ...]   # 예: 시엘/hood_coat (그 옷만)
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from mabinogi_addon.character import outfits
from mabinogi_addon.image_io import imread
from mabinogi_addon.image_io import write_sprite as imwrite   # 알파 0 RGB 0·압축 9

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "characters" / "assets"
ASSETS = ROOT / "src" / "mabinogi_addon" / "assets" / "characters"
FACE = (0.18, 0.55, 0.28, 0.72)
# 상반신이 허리 위에서 끝나 카드 아래가 비는 옷 → 전신.png를 잘라 씀(사용자 11-25 '전신이 있으니 잘라 쓰면 되잖아'),
# 전신은 작게 그려져 있어 배율 상한을 조금 올림
FROM_FULL = {("이안", "vest_tie"): ("전신.png", 1.25), ("이안", "guild_uniform"): ("전신.png", 1.25)}   # 배율 0.002 단위로   # 세로 위·아래, 가로 왼·오른(비율)


def _gray_on_white(rgba: np.ndarray) -> np.ndarray:
    a = rgba[..., 3:].astype(np.float32) / 255
    g = cv2.cvtColor(np.ascontiguousarray(rgba[..., :3]), cv2.COLOR_BGR2GRAY).astype(np.float32)[..., None]
    return (g * a + 255 * (1 - a))[..., 0].astype(np.uint8)


def fit(card: np.ndarray, upper: np.ndarray, max_k: float = 1.2, step: float = 0.01) -> tuple[np.ndarray, float, float]:
    """(카드 크기 그림, 일치 점수, 배율)."""
    h, w = card.shape[:2]
    y0, y1, x0, x1 = (int(FACE[0] * h), int(FACE[1] * h), int(FACE[2] * w), int(FACE[3] * w))
    tmpl = _gray_on_white(card)[y0:y1, x0:x1]
    gray = _gray_on_white(upper)
    best = (-2.0, 1.0, (0, 0))
    lo = 0.25 if step >= 0.01 else max(0.25, max_k - 0.2)   # 촘촘히 찾을 땐 상한 근처만(전신은 배율 1.0~1.25)
    for k in np.linspace(lo, max_k, int(round((max_k - lo) / step)) + 1):
        g = cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        if g.shape[0] < tmpl.shape[0] or g.shape[1] < tmpl.shape[1]:
            continue
        res = cv2.matchTemplate(g, tmpl, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(res)
        if score > best[0]:
            best = (float(score), float(k), loc)
    score, k, (lx, ly) = best
    big = cv2.resize(upper, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    ox, oy = x0 - lx, y0 - ly   # 상반신을 카드 좌표로 옮기는 양
    out = np.zeros((h, w, 4), np.uint8)
    sx0, sy0 = max(0, -ox), max(0, -oy)
    dx0, dy0 = max(0, ox), max(0, oy)
    cw = min(w - dx0, big.shape[1] - sx0)
    ch = min(h - dy0, big.shape[0] - sy0)
    out[dy0:dy0 + ch, dx0:dx0 + cw] = big[sy0:sy0 + ch, sx0:sx0 + cw]
    return out, score, k


def clean_hair(im: np.ndarray) -> tuple[np.ndarray, int, int]:
    """머리 둘레·머리 가닥 틈의 밝은 회색 점(회색 배경이 남은 것)을 둘레 머리 외곽선 색으로 → (그림, 둘레 수, 틈 수). im BGRA uint8.
    머리 = 둘레 불투명 칸 대부분이 어두움(밝기<60). 무채색만(배경 회색) — 귀걸이·눈·뿔·피부는 건드리지 않음.
    기획 12-10 R24(docs/characters/assets/베르타/요청/R24_니트_포트레이트_다시/머리점지우기.py.txt clean과 같음)."""
    a=im[...,3].astype(np.float32)/255; bgr=im[...,:3].astype(np.int16)
    lum=bgr.mean(2); b,g,r=bgr[...,0],bgr[...,1],bgr[...,2]
    neutral=(np.abs(r-b)<14)&(np.abs(g-b)<16)&(np.abs(r-g)<14)
    opq=(a>=0.5).astype(np.float32); dark=((lum<60)&(a>=0.5)).astype(np.float32)
    k=np.ones((9,9),np.float32)
    darkfrac=cv2.filter2D(dark,-1,k)/np.maximum(cv2.filter2D(opq,-1,k),1)
    skin=((r>g+15)&(lum>100)).astype(np.uint8)
    nearskin=cv2.dilate(skin,np.ones((9,9),np.uint8))>0
    hair=(darkfrac>0.55)&~nearskin
    near=cv2.dilate((a<0.05).astype(np.uint8),np.ones((5,5),np.uint8))>0
    edge=near&(a>0.05)&hair&neutral&(lum>45)                 # ① 바깥 둘레 회색 점
    light=((lum>80)&neutral&(a>0.05)).astype(np.uint8)        # ② 가닥 틈 밝은 회색 조각
    n,l,st,_=cv2.connectedComponentsWithStats(light,connectivity=8)
    small=np.zeros(n,bool); small[1:]=st[1:,4]<=80
    hole=small[l]&hair
    bad=edge|hole
    known=(a>=0.5)&~bad&(lum<70)
    out=im.copy(); todo=bad.copy(); rgb=im[...,:3].copy(); rgb[~known]=255
    for kk in (3,5,9,17):
        low=cv2.erode(rgb,np.ones((kk,kk),np.uint8)); reach=cv2.dilate(known.astype(np.uint8),np.ones((kk,kk),np.uint8))>0
        hit=todo&reach; out[hit,:3]=low[hit]; todo&=~hit
    return out, int(edge.sum()), int(hole.sum())


def chain_cut(bgra: np.ndarray, LO: int = 12, HI: int = 45) -> tuple[np.ndarray, int]:
    """원본 해상도(잘라낸 BGRA)에서 뿔 금 사슬 사이로 보이는 회색 배경·밝은 테두리를 투명으로.
    사슬은 금색(채도 높음), 배경·테두리는 무채색 → 채도로 불투명도(LO 이하 0, HI 이상 그대로). 뿔·옷(큰 무채색 덩어리)·뿔 보석 둘레 상자 밖은 그대로.
    기획 12-10 R24(docs/characters/assets/베르타/요청/R24_니트_포트레이트_다시/사슬자르기.py.txt와 같음) → (그림, 바뀐 칸 수)."""
    a=bgra[...,3]; hsv=cv2.cvtColor(np.ascontiguousarray(bgra[...,:3]),cv2.COLOR_BGR2HSV)
    h,s,v=hsv[...,0].astype(int),hsv[...,1].astype(int),hsv[...,2].astype(int)
    gold=((h>=10)&(h<=32)&(s>=60)&(v>=120)&(a>=128)).astype(np.uint8)
    neu=((s<55)&(a>=128)).astype(np.uint8)
    core=cv2.erode(neu,np.ones((11,11),np.uint8))
    n,l,st,_=cv2.connectedComponentsWithStats(core,connectivity=8)
    big=np.zeros(n,bool); big[1:]=st[1:,4]>3000
    body=(cv2.dilate(big[l].astype(np.uint8),np.ones((15,15),np.uint8))>0)&(neu>0)   # 뿔·옷·피부 등 큰 덩어리
    nearbg=cv2.dilate((a==0).astype(np.uint8),np.ones((31,31),np.uint8))>0     # 사슬은 바탕 위에 걸림(목걸이·귀걸이는 피부·머리 위)
    zone=(cv2.dilate(gold&nearbg.astype(np.uint8),np.ones((9,9),np.uint8))>0)&~body&nearbg
    rn,_rl,rst,_=cv2.connectedComponentsWithStats((((h<8)|(h>170))&(s>=120)&(a>=128)).astype(np.uint8),connectivity=8)
    bigr=[i for i in range(1,rn) if rst[i,4]>=0.3*rst[1:,4].max()]; j=min(bigr,key=lambda i:rst[i,1])
    jx,jy=rst[j,0]+rst[j,2]//2,rst[j,1]+rst[j,3]//2   # 뿔 보석(큰 빨강 중 가장 위 — 목걸이 보석은 아래) 가운데
    top=np.zeros(a.shape,bool); top[max(0,jy-60):jy+180,max(0,jx-80):jx+220]=True     # 보석 장식에 달린 사슬 자리만
    pale=zone&top&(v>=150)&(a>0)                     # 어두운 사슬 외곽선은 그대로
    f=np.clip((s-LO)/float(HI-LO),0,1)
    out=bgra.copy(); na=(a*f).astype(np.uint8)
    out[pale,3]=np.minimum(a[pale],na[pale])
    return out,int((pale&(out[...,3]<a)).sum())


# 검은 배경 RGB 그림이라 얼굴 템플릿 맞춤이 안 되는 옷(일치 0.4~0.6) → 눈 가운데·배율을 손으로 잰 값으로 놓음(기획 12-03)
# (원본 경로, 원본 두 눈 가운데 (x, y), 기본 card.png 두 눈 가운데 (x, y), 배율 — 눈 사이·눈~턱 길이 비)
BY_EYES = {("시엘", "hood_coat"): (SRC / "시엘" / "의상" / "흰 후드 코트" / "영상편집" / "2_옷참고_상반신.png",
                                   (487.5, 246.0), (216.0, 150.5), 0.655),
           # 니트 머플러(12-09 사용자 '컨셉3차' — 초록 배경): 얼굴 템플릿 일치 0.47뿐(고개 각도) → 눈. 눈 사이 109·눈~입 75 →
           # 기본 카드 61·42 → 배율 0.56(둘 다 같음)
           ("시엘", "knit_muffler"): (SRC / "시엘" / "의상" / "니트 머플러" / "영상편집" / "2_옷참고_상반신.png",
                                      (451.5, 252.0), (216.0, 150.5), 0.56)}


def cut_black(rgb: np.ndarray) -> np.ndarray:
    """검은 배경 RGB → RGBA: 가장자리에 닿은 거의 검은(≤12) 영역 = 배경, 남은 것 중 가장 큰 덩어리(몸)만 —
    따로 떨어진 칼·반짝이(워터마크)는 투명. 테두리 1px 깎아 검은 테 없앰."""
    dark = (rgb.max(axis=2) <= 12).astype(np.uint8)
    _n, lab = cv2.connectedComponents(dark, connectivity=4)
    edge = [b for b in np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])) if b != 0]
    fg = (~np.isin(lab, edge)).astype(np.uint8)
    _n2, lab2, stats, _ = cv2.connectedComponentsWithStats(fg, connectivity=8)
    body = ((lab2 == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))) * 255).astype(np.uint8)
    body = cv2.GaussianBlur(cv2.erode(body, np.ones((3, 3), np.uint8)), (3, 3), 0)
    return np.dstack([rgb[..., :3], body])


def cut_green(rgb: np.ndarray) -> np.ndarray:
    """초록 배경 RGB → RGBA(build_berta_video.key와 같은 식): 초록이 빨강·파랑보다 25 넘게 크면 투명 쪽, 가장 큰 덩어리(몸)만,
    가장자리 초록 기운 걷음(g ≤ max(r, b) + 8) — 은발 테두리에 초록·회색 띠 남지 않게."""
    f = rgb[..., :3].astype(np.float32)
    b, g, r = f[..., 0], f[..., 1], f[..., 2]
    al = np.clip(1 - ((g - np.maximum(r, b)) - 25) / 70, 0, 1)
    _n, lab, stats, _ = cv2.connectedComponentsWithStats((al > 0.5).astype(np.uint8), connectivity=8)
    body = lab == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    al = al * cv2.dilate(body.astype(np.uint8), np.ones((3, 3), np.uint8))
    # 반투명 가장자리는 배경 초록이 섞인 색 → 둘레 불투명 픽셀 색 평균으로(빼기는 분홍 띠가 남음)
    solid = (al >= 0.999).astype(np.float32)
    near = cv2.blur(f * solid[..., None], (7, 7)) / np.maximum(cv2.blur(solid, (7, 7)), 1e-3)[..., None]
    edge = ((al < 0.999) & (cv2.blur(solid, (7, 7)) > 0))[..., None]
    f = np.where(edge, near, f)
    b, g, r = f[..., 0], f[..., 1], f[..., 2]
    g2 = np.minimum(g, np.maximum(r, b) + 8)
    # 테두리 4px 띠는 더 세게(초록 ≤ 빨강·파랑 평균 + 4) — 은발 바깥 가닥에 청록 기운 남지 않게
    band = cv2.dilate((al < 0.999).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    g2 = np.where(band, np.minimum(g2, (r + b) / 2 + 4), g2)
    return np.dstack([b, g2, r, al * 255]).clip(0, 255).astype(np.uint8)


def by_eyes(card: np.ndarray, spec) -> np.ndarray:
    path, (ex, ey), (bx, by), k = spec
    rgb = imread(path, cv2.IMREAD_UNCHANGED)
    corner = rgb[0, 0, :3].astype(int)
    rgba = cut_green(rgb) if corner[1] > 200 and corner[1] - max(corner[0], corner[2]) > 100 else cut_black(rgb)
    m = np.float32([[k, 0, bx - ex * k], [0, k, by - ey * k]])
    h, w = card.shape[:2]
    return cv2.warpAffine(rgba, m, (w, h), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))


def build(only: set[tuple[str, str]] | None = None) -> list[tuple[str, str, float, float]]:
    """only = {(폴더, key)}면 그 옷만(다른 카드는 손대지 않음)."""
    done = []
    for folder, items in outfits.OUTFITS.items():
        card = imread(ASSETS / folder / "card.png", cv2.IMREAD_UNCHANGED)
        for outfit in items:
            if outfit.key == outfits.BASE or (only is not None and (folder, outfit.key) not in only):
                continue
            dest = ASSETS / outfits.asset(folder, outfit.key, "card.png")
            if (folder, outfit.key) in BY_EYES:
                dest.parent.mkdir(parents=True, exist_ok=True)
                imwrite(dest, by_eyes(card, BY_EYES[(folder, outfit.key)]))
                done.append((folder, outfit.name, 1.0, BY_EYES[(folder, outfit.key)][3]))
                continue
            if not (SRC / folder / "의상" / outfit.name).is_dir():
                continue   # 그림 없는 옷 — 잠김 그대로
            source, max_k = FROM_FULL.get((folder, outfit.key), ("상반신.png", 1.2))
            upper = imread(SRC / folder / "의상" / outfit.name / source, cv2.IMREAD_UNCHANGED)
            image, score, k = fit(card, upper, max_k, 0.002 if (folder, outfit.key) in FROM_FULL else 0.01)
            dest.parent.mkdir(parents=True, exist_ok=True)
            imwrite(dest, image)
            done.append((folder, outfit.name, score, k))
    return done


if __name__ == "__main__":
    import sys
    only = {tuple(a.split("/", 1)) for a in sys.argv[1:]} or None   # 예: 시엘/hood_coat
    for folder, name, score, k in build(only):
        print(f"{folder} {name}: 일치 {score:.2f} 배율 {k:.2f}")
