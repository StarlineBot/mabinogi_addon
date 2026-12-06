"""베르타 영상판 프레임(기획 12-05 — docs/status.md 베르타 '개발 묶음 DEV에 보냄', docs/characters/새캐릭터_SD.md §3).

실행: uv run python -m scripts.build_berta_video
- 소스: docs/characters/assets/베르타/요청/<번호>_<동작>/결과.mp4 — 720×1280, 24fps 96장, 초록 배경(순초록 아님 — 아래 key).
  모든 영상이 같은 카메라(시작 그림 서 있기 x 208~511·발 바닥 1097)라 놓는 자리는 영상 좌표로 바로 계산한다.
- 장: 24fps → 12fps(두 장에 한 장), 파일 이름은 **원본 장 번호 그대로**(기획 장 번호와 바로 맞음 — wing_40 = F2 40번), 짝수 장.
- 크기: 서 있기 키(뿔 끝까지) 약 700 영상 px → 저장 560(이안 530 상자와 같은 줄세우기, K = 0.8). 동작마다 쓴 장 전체의 알파 상자째 잘라 놓음.
- 놓는 자리(anchors.json): 장 상자 아래 가운데 → 서 있기 발(영상 S) 기준 오프셋. R14 구석 앉기는 12~48번 동안 75 영상 px까지
  내려 그 뒤로 내린 채(R15는 내린 자리에서 시작 — 오프셋 없음).
- 변신(사용자 12-06): 놓으면 그때 끌기 장 위에 펑 연기(smoke_* — P1)를 얹고 24장(가장 짙을 때) 용 날갯짓(wing_* — F2)으로 바꿈,
  날갯짓하며 내려와 바닥에서 날개 접힌 장(wingCompact)에 오면 다시 연기 → 서기. 용 0장 꼬리 끝 = 발 높이, 연기 짙은 덩어리 아래 끝 = 발 밑(SMOKE_LIFT).
- frames.json: standH, drawScale(용 wing = DRAGON_SCALE), frameStep 2(QA 이웃 장 = 번호 차 2), grab(끌기 잡는 자리 = R12 95번 알 바로 위),
  eggSpot(끌기 시작 때 알이 가는 발치 오른쪽), extent(가장 큰 그림 — 창 크기), holdsEgg(이 세트 그림에 알 포함).
- 알 단계 세트(기획 12-05 보탬): stages/<100|150|300>/ — 같은 장 이름, 폴더만 바꿈(character/egg_stages). 100·150은 build_stage(E5·E6·E12).
- 알(따로 그리는 그림): R5 통통(배경이 탁한 회녹색 — 색 거리 키), R6 팽이. 알 높이 = 끌기 시작 그림의 알 190 영상 px(무릎 높이).
- 말하기(R8 1판): 입 다문 0번 몸에 작은 입(24번)·큰 입(28번)만 합성.
- 빼는 것(기획 12-05): 빠른 이동·착장·호감도 모션·알 단계 그림·대사·목소리. 베르타는 선택 목록에 숨김(roster dev_only).
"""
from __future__ import annotations

import json

import cv2
import numpy as np

from scripts.build_dare_video import mouth_on
from scripts.build_outfit_frames import APP_ROOT, ASSETS

REQ = ASSETS / "베르타" / "요청"
OUT = APP_ROOT / "베르타"
KEEP = {"card.png", "frame.png", "frame.json", "lines.json"}
WEBP_QUALITY = 90
K = 0.8                      # 저장 px / 영상 px — 서 있기 약 700 → 560
STAND = (359.5, 1097.0)      # 서 있기 발(영상 좌표 — R1 0번 알파 상자 가운데·바닥)
PAD = 10                     # 장 상자 둘레 여백(영상 px)
DRAGON_SCALE = 1.5           # 용 그리기 배율 — 사용자 '용 폼이니 최소 1.5배', 게임에서 보고 바꿀 값(앱 drawScale 상한 2.0)
DRAGON = ("wing",)           # 용 날갯짓(F2 — 단계 세트마다 같은 이름 wing_*)
# 변신(사용자 12-06 — 새캐릭터_SD.md '변신'): 변신 영상(R13·R17) 대신 펑 연기(P1)를 캐릭터 위에 얹고 가장 짙을 때 그림을 바꿈.
WING = {"": "F2-0_용날갯짓", "100": "F2-1_용날갯짓", "150": "F2-2_용날갯짓", "300": "F2-3_빈손용날갯짓"}   # 단계 → 영상
WING_H = 580.0               # 용 0장 알파 상자 키를 이 영상 px(R13 날갯짓 용과 같은 보이는 크기 — R13 95장 644는 날개가 더 높음)로
SMOKE = "P1_펑연기"          # 가로 1280×720, 탁한 초록 배경(순초록 아님)
SMOKE_BG = (59, 136, 3)      # P1 배경(BGR) — 연기는 무채색이라 초록 넘침(g − max(r, b))으로 알파를 풀고 색을 되돌림
SMOKE_IDX = range(0, 76, 2)  # 72장 뒤 빈 화면
SMOKE_SWAP = 24              # 바꾸는 장(가운데 꽉 차고 가장 짙을 때) — 앱 brain.SMOKE_SWAP_TIME = 이 장까지 시간
SMOKE_SCALE = 2.3            # 저장 px / 영상 px — 덮기 검사(사람·부화 끌기 장 전부·접힌 날개 장)를 통과하는 가장 작은 값(2.2는 뿔 끝이 나옴, 기획 12-06 '필요한 최소')
SMOKE_EDGE = 40              # 위·아래 가장자리 알파 흐리게(36~68장 흩어지는 연기가 영상 끝에서 잘림)
SMOKE_MARK = (1140, 560, 1195, 620)   # 오른쪽 아래 반짝이 워터마크(x0, y0, x1, y1) — 지움
SMOKE_DENSE = 128            # 덮기 검사 연기 알파 — 바꾸는 장(알파>128)이 연기 알파>128 밖으로 나오면 안 됨(기획 12-06, QA 측정과 같은 기준)
SMOKE_SLACK = 20             # 덮기 검사 허용 화소(저장 px — 가장자리 안티앨리어싱 몇 점)
SMOKE_LIFT = -80.0           # 24장 구름 몸통(알파>230, 반짝이 별 빼고) 아래 끝 = 발 밑 80 저장 px — 몸통 아래가 울퉁불퉁해 옆쪽 발·꼬리 끝까지 덮는 값(덮기 검사)
SMOKE_BELOW = 120            # 연기는 발 밑 이만큼까지(창을 그만큼 아래로 늘림 — frames.json below), 그 끝 SMOKE_FADE만 흐리고 자름
SMOKE_FADE = 50              # 창 아래 끝 쪽 알파 흐림(공중 변신 때 연기에 곧은 잘린 선이 안 보이게) — 캐릭터 위는 안 흐림
EVEN, ODD = range(0, 96, 2), range(1, 96, 2)
# 앱 이름 앞부분 → (요청 폴더, 쓸 원본 장 번호)
CLIPS = {
    "stand": ("R1_서있기", EVEN),
    "walk": ("R3_걷기", EVEN),            # 오른쪽 보는 제자리 옆걸음(95 → 0 이어짐)
    "cross": ("R4-가2_다리꼬기", EVEN),    # 대기: 다리 꼬고 꼬리 크게 살랑(가2 — 사용자 12-06, 꼬리 끝 화살촉 고친 판)
    "cross2": ("R4_다리꼬기_나", EVEN),
    "stretch": ("R11_기지개_2판", EVEN),
    "surprise": ("R7_놀람_2판", EVEN),
    "alert": ("R9_알림말하기", EVEN),
    "pet": ("R10_쓰다듬기_2판", EVEN),     # 머리 위 반짝이(작은 조각)도 남김
    "drag": ("R12_끌기_3판", EVEN),        # 0~44 알이 떠서 품으로·몸이 떠오름 → 46~94 왕복
    "crouch": ("R14_구석앉기_2판", EVEN),  # 0~46 앉기, 48~94 앉아 있기 왕복
    "rise": ("R15_일어나기", EVEN),
}
SIT_DROP = (12, 48, 75.0)    # R14: 이 장 사이에 영상 px만큼 내림(새캐릭터_SD.md — 앉은 몸이 바닥선보다 75px 위)
TALK = "R8_말하기"
TALK_BODY = 0                # 입 다문 웃음
TALK_MOUTH = {"m1": 24, "m2": 28}     # 작은 동그란 입·크게 벌린 입
TALK_PICK = {"mid": 4, "emph": 40, "emph2": 56, "end1": 72, "end2": 84}
MOUTH_BOX = (316, 620, 60, 50)   # (x, y, w, h) 영상 px — 0번 입 둘레
EYES_BOX = (285, 588, 140, 30)   # 얼굴 맞춤 기준(눈 줄)
GRAB = (300.0, 560.0)        # 끌기 잡는 자리 — R12 95번 알 바로 위(영상 좌표, 기획 12-05)
EGG_SPOT = 231.0             # 끌기 시작 그림 알 가운데 − 서 있기 발(영상 px, 알 x 521~660·바닥 1097)
EGG_H = 190.0                # 알 높이(영상 px — 무릎 높이)
EGG_BG = (117, 180, 126)     # R5 배경(BGR)
EGG_CLIPS = {"egg": ("R5_알_통통", EVEN), "eggspin": ("R6_알_팽이", EVEN)}
WATERMARK = (540, 1110, 680, 1220)
# ♥300 부화 뒤 세트(기획 12-05 — 새캐릭터_SD.md '알 없는 판 장 번호', 영상작업_결과.json R12-0·N3, 변신 F2-3) → stages/300/
# 끌기만 알 판과 장 구간이 달라 이름을 따로 씀(hdrag — 앱 프로필 BERTA_HATCHED). 용 날갯짓은 같은 이름 wing_*(F2-3).
HATCH = "300"
HATCHED = {
    "hdrag": ("R12-0_알없이끌기", EVEN),           # 무릎 안고 떠 있음: 0~48 한 번 → 50~94 왕복(끝 칸 비워 만든 영상 — 끝까지 떠 있음)
}
GRAB0 = (400.0, 680.0)       # 알 없는 판 끌기 잡는 자리 — R12-0 끝 장 가슴 앞(몸 가운데, 영상 좌표)
BABY_CLIP = ("N3_새끼용_날갯짓", EVEN)   # 가로 1280×720 제자리 날갯짓 0→95 반복(이음 차 2.09 < 이웃 5.56)   # 오른쪽 아래 별 표시(x0, y0, x1, y1) — 그 안의 작은 조각은 버림


def read_video(folder: str) -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(REQ / folder / "결과.mp4"))
    out = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        out.append(frame)
    if len(out) != 96:
        raise SystemExit(f"{folder}: 96장이 아니에요({len(out)})")
    return out


def _keep(mask: np.ndarray, small: int = 4) -> np.ndarray:
    """가장 큰 덩어리 + 그 상자(25% 넓힘) 근처 조각(반짝이·연기도) — 별 표시 자리의 작은 조각은 뺌."""
    n, labels, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    if n <= 1:
        return np.zeros(mask.shape, bool)
    big = 1 + int(np.argmax(st[1:, 4]))
    x, y, w, h = st[big, :4]
    px, py = int(w * 0.25), int(h * 0.25)
    keep = []
    for i in range(1, n):
        sx, sy, sw, sh, area = st[i]
        near = not (sx > x + w + px or sx + sw < x - px or sy > y + h + py or sy + sh < y - py)
        mark = (i != big and area < 1500 and sx >= WATERMARK[0] and sy >= WATERMARK[1]
                and sx + sw <= WATERMARK[2] and sy + sh <= WATERMARK[3])
        if i == big or (near and area >= small and not mark):
            keep.append(i)
    return np.isin(labels, keep)


def key(frame: np.ndarray) -> np.ndarray:
    """초록 배경 → BGRA(docs/characters/도구/영상검증.py.txt key와 같은 식 + 작은 조각 남김·별 표시 뺌)."""
    f = frame.astype(np.float32)
    b, g, r = f[..., 0], f[..., 1], f[..., 2]
    al = np.clip(1 - ((g - np.maximum(r, b)) - 25) / 70, 0, 1)
    keep = _keep(al > 0.5)
    al = al * cv2.dilate(keep.astype(np.uint8), np.ones((3, 3), np.uint8))
    g2 = np.minimum(g, np.maximum(r, b) + 8)
    return np.dstack([b, g2, r, al * 255]).clip(0, 255).astype(np.uint8)


def key_egg(frame: np.ndarray) -> np.ndarray:
    """R5: 탁한 회녹색 배경 — 배경 색과 먼 곳의 가장 큰 덩어리, 안쪽 구멍(밝은 반점) 채움, 가장자리만 부드럽게."""
    dist = np.linalg.norm(frame.astype(np.float32) - np.array(EGG_BG, np.float32), axis=2)
    keep = _keep(dist > 40, small=10 ** 9)   # 큰 덩어리 하나만
    filled = keep.astype(np.uint8)
    contours, _ = cv2.findContours(filled, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    filled = cv2.drawContours(np.zeros_like(filled), contours, -1, 1, -1)
    alpha = cv2.GaussianBlur(filled.astype(np.float32), (3, 3), 0)
    return np.dstack([frame, (alpha * 255).clip(0, 255).astype(np.uint8)])


def bbox(image: np.ndarray) -> tuple[int, int, int, int]:
    ys, xs = np.nonzero(image[..., 3] > 16)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def union(images) -> tuple[int, int, int, int]:
    images = list(images)
    h, w = images[0].shape[:2]   # 세로 720×1280(사람·용), 가로 1280×720(새끼 용 N3)
    boxes = np.array([bbox(im) for im in images])
    return (max(0, boxes[:, 0].min() - PAD), max(0, boxes[:, 1].min() - PAD),
            min(w, boxes[:, 2].max() + PAD), min(h, boxes[:, 3].max() + PAD))


def crop(image: np.ndarray, box, scale: float) -> np.ndarray:
    x0, y0, x1, y1 = box
    part = image[y0:y1, x0:x1]
    size = (max(1, round((x1 - x0) * scale)), max(1, round((y1 - y0) * scale)))
    out = cv2.resize(part, size, interpolation=cv2.INTER_AREA)
    out[out[..., 3] == 0, :3] = 0   # 투명한 곳 색 0(파일 크기 — 캐릭터 그림 규칙)
    return out


def rel(point, box, scale: float = K) -> tuple[float, float]:
    """영상 점 → 장 상자 아래 가운데 기준(저장 px)."""
    x0, _y0, x1, y1 = box
    return (point[0] - (x0 + x1) / 2) * scale, (point[1] - y1) * scale


def sit_drop(index: int) -> float:
    """R14 그 장을 내리는 양(영상 px)."""
    a, b, px = SIT_DROP
    return px * min(1.0, max(0.0, (index - a) / (b - a)))


def uncovered(image: np.ndarray, anchor, scale: float, smoke_image: np.ndarray, smoke_anchor) -> int:
    """그 장(알파>128)을 앱처럼 발 기준·drawScale로 놓았을 때 연기 장 짙은 덩어리(알파>SMOKE_DENSE) 밖으로 나오는 화소 수(저장 px).
    앱 _frame_rect와 같은 자리: 가운데 − w·s/2 + dx·s, 발 − h·s + dy·s."""
    def place(img, a, s):
        h, w = img.shape[:2]
        size = (max(1, round(w * s)), max(1, round(h * s)))
        al = cv2.resize(img[..., 3], size, interpolation=cv2.INTER_AREA) if s != 1 else img[..., 3]
        return al, round(-size[0] / 2 + a[0] * s), round(-size[1] + a[1] * s)
    fa, fx, fy = place(image, anchor, scale)
    sa, sx, sy = place(smoke_image, smoke_anchor, 1.0)
    x0, y0 = min(fx, sx), min(fy, sy)
    canvas = np.zeros((max(fy + fa.shape[0], sy + sa.shape[0]) - y0, max(fx + fa.shape[1], sx + sa.shape[1]) - x0), bool)
    fig = canvas.copy()
    fig[fy - y0:fy - y0 + fa.shape[0], fx - x0:fx - x0 + fa.shape[1]] = fa > 128
    canvas[sy - y0:sy - y0 + sa.shape[0], sx - x0:sx - x0 + sa.shape[1]] = sa > SMOKE_DENSE
    fig[-y0 + SMOKE_BELOW:] = False   # 창 아래 끝(발 밑 SMOKE_BELOW) 밑은 그려지지 않음
    return int((fig & ~canvas).sum())


def compact_wings(made: dict, anchors: dict, smoke_image: np.ndarray, smoke_anchor) -> list[int]:
    """날개 접힌 장 = 연기 24장 짙은 덩어리가 다 덮는 wing 장(기획 12-06 — 바닥 변신은 이 장에서 연기 시작, frames.json wingCompact)."""
    return [i for i in EVEN
            if uncovered(made[f"wing_{i}"], anchors[f"wing_{i}"], DRAGON_SCALE, smoke_image, smoke_anchor) <= SMOKE_SLACK]


def base_smoke(base) -> tuple[np.ndarray, tuple]:
    """원본 폴더의 연기 바꾸는 장(smoke_24)과 기준점 — 단계 세트의 접힌 날개 장 계산용(연기는 원본에만 있음)."""
    name = f"smoke_{SMOKE_SWAP}"
    image = cv2.imdecode(np.fromfile(str(base / f"{name}.webp"), np.uint8), cv2.IMREAD_UNCHANGED)
    table = json.loads((base / "anchors.json").read_text(encoding="utf-8"))
    return image, tuple(table.get(name, (0, 0)))


def wing(folder: str, made: dict, anchors: dict) -> None:
    """용 날갯짓 F2 한 판 → wing_0~94(짝수, 0 → 95 반복). 판마다 0장 용 키가 달라(F2-1은 0.6배로 넣은 판) 0장 알파 상자 키가
    WING_H 영상 px가 되게 배율을 맞춤(앱 drawScale wing = DRAGON_SCALE). 놓는 자리 = 0장 알파 상자 아래 가운데가 발."""
    frames = [key(f) for f in read_video(folder)]
    x0, y0, x1, y1 = bbox(frames[0])
    scale = K * WING_H / (y1 - y0)
    box = union([frames[i] for i in EVEN])
    a = tuple(-v for v in rel(((x0 + x1) / 2, float(y1)), box, scale))
    for i in EVEN:
        made[f"wing_{i}"] = crop(frames[i], box, scale)
        anchors[f"wing_{i}"] = (round(a[0]), round(a[1]))


def key_smoke(frame: np.ndarray) -> np.ndarray:
    """P1 연기: 무채색 연기 + 탁한 초록 배경 → 알파 = 1 − 초록 넘침/배경 넘침, 색 = (관측 − (1 − a)·배경)/a.
    워터마크 지움, 위·아래 SMOKE_EDGE px 알파 흐림."""
    f = frame.astype(np.float32)
    bg = np.array(SMOKE_BG, np.float32)
    excess = f[..., 1] - np.maximum(f[..., 0], f[..., 2])
    al = np.clip(1 - excess / (bg[1] - max(bg[0], bg[2])), 0, 1)
    al[al < 0.08] = 0
    x0, y0, x1, y1 = SMOKE_MARK
    al[y0:y1, x0:x1] = 0
    h = al.shape[0]
    ramp = np.clip(np.minimum(np.arange(h), h - 1 - np.arange(h)) / SMOKE_EDGE, 0, 1)
    al *= ramp[:, None]
    color = (f - (1 - al[..., None]) * bg) / np.maximum(al[..., None], 1e-3)
    return np.dstack([color.clip(0, 255), al * 255]).astype(np.uint8)


def smoke(made: dict, anchors: dict) -> None:
    """펑 연기 smoke_8~74 — 24장 짙은 덩어리 아래 끝 가운데가 발 위 SMOKE_LIFT(발 밑). 발 밑 SMOKE_BELOW까지만 남기고
    그 끝 SMOKE_FADE를 흐려 자름(창은 frames.json below만큼 아래로 늘어 다 담음)."""
    raw = read_video(SMOKE)
    frames = {i: key_smoke(raw[i]) for i in SMOKE_IDX}
    frames = {i: f for i, f in frames.items() if (f[..., 3] > 16).sum() > 50}   # 빈 화면(시작 전·끝) 장은 없음 = 앱이 안 그림
    box = union(frames.values())
    m = (frames[SMOKE_SWAP][..., 3] > 230).astype(np.uint8)
    _n, labels, stats, _c = cv2.connectedComponentsWithStats(m)
    body = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))    # 구름 몸통(떨어진 반짝이 별은 빼고)
    ys, xs = np.nonzero(labels == body)
    bottom = ((xs.min() + xs.max()) / 2, float(ys.max()))
    rx, ry = rel(bottom, box, SMOKE_SCALE)
    a = (-rx, -SMOKE_LIFT - ry)
    for i, image in frames.items():
        out = crop(image, box, SMOKE_SCALE)
        h, dy = out.shape[0], round(a[1])
        cut = max(0, dy - SMOKE_BELOW)                     # 발 밑 SMOKE_BELOW보다 아래 줄은 버림(창 밖)
        out = out[:h - cut].copy()
        depth = np.arange(h - cut) - h + dy                # 그 줄의 발 밑 깊이(저장 px, 위는 음수)
        out[..., 3] = (out[..., 3] * np.clip((SMOKE_BELOW - depth) / SMOKE_FADE, 0, 1)[:, None]).astype(np.uint8)
        out[out[..., 3] == 0, :3] = 0
        made[f"smoke_{i}"] = out
        anchors[f"smoke_{i}"] = (round(a[0]), dy - cut)


def build(out=None) -> dict:
    dest = out or OUT
    dest.mkdir(parents=True, exist_ok=True)
    made: dict[str, np.ndarray] = {}
    anchors: dict[str, tuple[int, int]] = {}
    boxes: dict[str, tuple] = {}
    keyed: dict[str, list[np.ndarray]] = {}
    for prefix, (folder, indices) in CLIPS.items():
        frames = [key(f) for f in read_video(folder)]
        keyed[prefix] = frames
        box = union([frames[i] for i in indices])
        boxes[prefix] = box
        for i in indices:
            made[f"{prefix}_{i}"] = crop(frames[i], box, K)
    # 놓는 자리: 서 있기 발 S가 펫 발 밑에 오게(같은 카메라)
    for prefix in CLIPS:
        ax, ay = (-v for v in rel(STAND, boxes[prefix]))
        for i in CLIPS[prefix][1]:
            drop = sit_drop(i) * K if prefix == "crouch" else 0.0
            anchors[f"{prefix}_{i}"] = (round(ax), round(ay + drop))
    wing(WING[""], made, anchors)          # 용 날갯짓(F2-0) — 0장 꼬리 끝이 발 높이(바닥에 닿으면 연기 → 서기)
    smoke(made, anchors)                   # 펑 연기(P1) — 단계와 상관없이 하나
    swap = f"smoke_{SMOKE_SWAP}"
    compact = compact_wings(made, anchors, made[swap], anchors[swap])
    # 말하기 — 영상 크기에서 입 합성 뒤 R8 상자째
    talk = [key(f) for f in read_video(TALK)]
    body = talk[TALK_BODY]
    pieces = {"base": body, "blink": body}
    pieces.update({k: mouth_on(body, talk[i], MOUTH_BOX, EYES_BOX) for k, i in TALK_MOUTH.items()})
    pieces.update({k: talk[i] for k, i in TALK_PICK.items()})
    tbox = union(pieces.values())
    ta = tuple(-v for v in rel(STAND, tbox))
    for k, image in pieces.items():
        made[f"talk_{k}_0"] = crop(image, tbox, K)
        anchors[f"talk_{k}_0"] = (round(ta[0]), round(ta[1]))
    # 알 — 쉬는 장(0번) 알 바닥 가운데가 알 발 밑, 키 EGG_H × K
    egg_extent = 0.0
    for prefix, (folder, indices) in EGG_CLIPS.items():
        raw = read_video(folder)
        frames = [key_egg(f) if prefix == "egg" else key(f) for f in raw]
        x0, y0, x1, y1 = bbox(frames[0])
        scale = EGG_H * K / (y1 - y0)
        box = union([frames[i] for i in indices])
        a = tuple(-v for v in rel(((x0 + x1) / 2, float(y1)), box, scale))
        for i in indices:
            made[f"{prefix}_{i}"] = crop(frames[i], box, scale)
            anchors[f"{prefix}_{i}"] = (round(a[0]), round(a[1]))
        egg_extent = max(egg_extent, (box[2] - box[0]) * scale / 2)
    bd = boxes["drag"]
    a12 = anchors["drag_94"]
    grab = tuple(a12[j] + rel(GRAB, bd)[j] for j in (0, 1))
    s = DRAGON_SCALE
    # 창 크기: 그리는 모든 장의 알파 상자(그리기 배율 포함) — 발 기준 가로 절반·위로
    half, up = 0.0, 0.0
    for name, image in made.items():
        prefix = name.rsplit("_", 1)[0]
        if prefix in EGG_CLIPS:
            continue
        k = s if prefix in DRAGON else 1.0
        h, w = image.shape[:2]
        bx0, by0, bx1, _ = bbox(image)
        ax, ay = anchors.get(name, (0, 0))
        half = max(half, abs((bx0 - w / 2 + ax) * k), abs((bx1 - w / 2 + ax) * k))
        up = max(up, (h - by0 - ay) * k)
    half = max(half, EGG_SPOT * K + egg_extent)
    for old in [*dest.glob("*.png"), *dest.glob("*.webp")]:
        if old.name not in KEEP:
            old.unlink()
    for name, image in sorted(made.items()):
        quality = 101 if name.startswith("talk_") else WEBP_QUALITY
        ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, quality])
        if not ok:
            raise SystemExit(f"{name} WebP로 못 바꿨어요")
        (dest / f"{name}.webp").write_bytes(data.tobytes())
    table = {n: list(v) for n, v in sorted(anchors.items()) if v != (0, 0)}
    (dest / "anchors.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    meta = {
        "standH": int(made["stand_0"].shape[0]),
        "drawScale": {p: DRAGON_SCALE for p in DRAGON},
        "frameStep": 2,
        "grab": [round(v, 1) for v in grab],
        "eggSpot": round(EGG_SPOT * K, 1),
        "extent": [round(half, 1), round(up, 1)],
        "wingCompact": compact,
        "below": SMOKE_BELOW,   # 창을 발 밑 이만큼(저장 px) 늘림 — 연기 아래쪽을 잘린 선 없이 담음
        "holdsEgg": True,   # 끌기·용·펑 앞부분 그림에 알이 들어 있음 → 그동안 따라다니는 알 숨김(character/egg_stages)
    }
    (dest / "frames.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
    if not (dest / "lines.json").is_file():   # 대사 없음(기획 12-05 — 대사·목소리는 다음 묶음) — 빈 표
        (dest / "lines.json").write_text(json.dumps({"schemaVersion": 2, "character": "베르타", "lines": {}},
                                                    ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("베르타", len(made), meta)
    return meta


def _extent(made: dict, anchors: dict) -> tuple[float, float]:
    """그리는 장들의 알파 상자(그리기 배율 포함) — 발 기준 가로 절반·위로(창 크기)."""
    half, up = 0.0, 0.0
    for name, image in made.items():
        k = DRAGON_SCALE if name.rsplit("_", 1)[0] in DRAGON else 1.0
        h, w = image.shape[:2]
        bx0, by0, bx1, _ = bbox(image)
        ax, ay = anchors.get(name, (0, 0))
        half = max(half, abs((bx0 - w / 2 + ax) * k), abs((bx1 - w / 2 + ax) * k))
        up = max(up, (h - by0 - ay) * k)
    return half, up


def _write(dest, made: dict) -> None:
    for name, image in sorted(made.items()):
        ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, WEBP_QUALITY])
        if not ok:
            raise SystemExit(f"{name} WebP로 못 바꿨어요")
        (dest / f"{name}.webp").write_bytes(data.tobytes())


def build_hatched(base=None) -> dict:
    """♥300 부화 뒤 세트 → <베르타>/stages/300/: 알 없는 끌기(hdrag)·빈손 용 날갯짓(wing — F2-3) + 새끼 용(baby).
    holdsEgg false(새끼 용을 숨기지 않음), anims "hatched"(앱 프로필 BERTA_HATCHED), grab·extent는 이 세트 값."""
    base = base or OUT
    dest = base / "stages" / HATCH
    dest.mkdir(parents=True, exist_ok=True)
    made: dict[str, np.ndarray] = {}
    anchors: dict[str, tuple[int, int]] = {}
    boxes: dict[str, tuple] = {}
    keyed: dict[str, list[np.ndarray]] = {}
    for prefix, (folder, indices) in HATCHED.items():
        frames = [key(f) for f in read_video(folder)]
        keyed[prefix] = frames
        boxes[prefix] = union([frames[i] for i in indices])
        for i in indices:
            made[f"{prefix}_{i}"] = crop(frames[i], boxes[prefix], K)
    ad = tuple(-v for v in rel(STAND, boxes["hdrag"]))           # 같은 카메라 — 서 있기 발이 펫 발 밑
    for i in HATCHED["hdrag"][1]:
        anchors[f"hdrag_{i}"] = (round(ad[0]), round(ad[1]))
    wing(WING[HATCH], made, anchors)
    compact = compact_wings(made, anchors, *base_smoke(base))
    a12 = anchors["hdrag_94"]
    grab = tuple(a12[j] + rel(GRAB0, boxes["hdrag"])[j] for j in (0, 1))
    half, up = _extent(made, anchors)
    base_meta = json.loads((base / "frames.json").read_text(encoding="utf-8"))
    half, up = max(half, base_meta["extent"][0]), max(up, base_meta["extent"][1])   # 서기·걷기 등은 원본 그림 그대로
    # 새끼 용: 그림 전체 키(날개 끝~발) ≈ 몸통 — 따라다니는 알 키(EGG_H × K)와 같은 저장 크기, 놓는 자리 없음(상자 아래 가운데)
    folder, indices = BABY_CLIP
    frames = [key(f) for f in read_video(folder)]
    bx = union([frames[i] for i in indices])
    heights = [bbox(frames[i])[3] - bbox(frames[i])[1] for i in indices]
    scale = EGG_H * K / float(np.median(heights))
    for i in indices:
        made[f"baby_{i}"] = crop(frames[i], bx, scale)
    for old in dest.glob("*.webp"):
        old.unlink()
    _write(dest, made)
    table = {n: list(v) for n, v in sorted(anchors.items())}   # 단계 세트 — (0, 0)까지 모두(egg_stages.anchors_over)
    (dest / "anchors.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    meta = {"holdsEgg": False, "anims": "hatched", "wingCompact": compact,
            "grab": [round(v, 1) for v in grab], "extent": [round(half, 1), round(up, 1)]}
    (dest / "frames.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
    print("베르타 ♥300", len(made), meta)
    return meta


# ♥100·♥150 알 단계 세트(기획 12-06 — 영상작업.md E5-1·E6-1·E12-1 금 간 알, E6-2·E12-2 빛 새는 알) → stages/<단계>/
# 원본(R5·R6·R12)과 같은 카메라·장 번호 → 같은 장 이름, 처리도 같음(키·K·서 있기 발 기준·알 높이 EGG_H). 영상마다 상자가 조금
# 달라 놓는 자리는 세트 anchors.json(그 세트 장 모두 — (0, 0) 포함). E5는 초록 배경(R5 회녹색과 달리 key()).
# 150 egg = E5-2(12-06 판정 통과 — 먼지 고리 없는 판). 세트에 없는 장은 앱이 아래 세트에서(egg_stages.chain).
STAGE_SETS = {
    "100": {"egg": "E5-1_알통통", "eggspin": "E6-1_알팽이", "drag": "E12-1_끌기"},
    "150": {"egg": "E5-2_알통통", "eggspin": "E6-2_알팽이", "drag": "E12-2_끌기"},
}
# 뜀 고리(egg.HOP과 같은 기준 — 첫 장 = 바닥(쉬는 장과 같음), 한 번 뜀, 끝 → 처음·쉬는 장 이음이 뜀 안 이웃 장보다 작음):
# E5-1은 1번째 뜀(12~26)이 공중 장에서 시작해 2번째 뜀 30(바닥)~44(착지 직전) — 이음 44→30 0.9·94→30 0.1·44→94 0.9 < 뜀 안 4.1.
# E5-2도 1번째 뜀(12~26)이 막 떠오르는 장에서 시작 → 2번째 뜀 30(바닥)~52(눌렸다 쉬는 장 가까이) — 이음 52→30 1.2·94→30 1.5·
# 52→94 0.5 < 뜀 안 4.2.
STAGE_HOP = {"100": [30, 44], "150": [30, 52]}


def build_stage(stage: str, base=None) -> dict:
    """알 단계 세트 하나 → <베르타>/stages/<stage>/: 같은 장 이름의 egg·eggspin·drag·wing(F2) + anchors.json + frames.json
    (holdsEgg true, 이 세트 끌기로 다시 잰 grab, eggHop, extent — 날개가 원본보다 넓으면)."""
    base = base or OUT
    dest = base / "stages" / stage
    dest.mkdir(parents=True, exist_ok=True)
    made: dict[str, np.ndarray] = {}
    anchors: dict[str, tuple[int, int]] = {}
    meta: dict = {"holdsEgg": True}
    for prefix, folder in STAGE_SETS[stage].items():
        frames = [key(f) for f in read_video(folder)]
        if prefix == "drag":
            indices = CLIPS["drag"][1]
            box = union([frames[i] for i in indices])
            a = tuple(-v for v in rel(STAND, box))
            for i in indices:
                made[f"drag_{i}"] = crop(frames[i], box, K)
                anchors[f"drag_{i}"] = (round(a[0]), round(a[1]))
            a12 = anchors["drag_94"]
            meta["grab"] = [round(float(a12[j] + rel(GRAB, box)[j]), 1) for j in (0, 1)]
        else:
            indices = EGG_CLIPS[prefix][1]
            x0, y0, x1, y1 = bbox(frames[0])
            scale = EGG_H * K / (y1 - y0)
            box = union([frames[i] for i in indices])
            a = tuple(-v for v in rel(((x0 + x1) / 2, float(y1)), box, scale))
            for i in indices:
                made[f"{prefix}_{i}"] = crop(frames[i], box, scale)
                anchors[f"{prefix}_{i}"] = (round(a[0]), round(a[1]))
    wing(WING[stage], made, anchors)
    meta["wingCompact"] = compact_wings(made, anchors, *base_smoke(base))
    if stage in STAGE_HOP:
        meta["eggHop"] = STAGE_HOP[stage]
    half, up = _extent({n: v for n, v in made.items() if n.startswith("wing_")}, anchors)
    base_meta = json.loads((base / "frames.json").read_text(encoding="utf-8"))
    meta["extent"] = [round(max(half, base_meta["extent"][0]), 1), round(max(up, base_meta["extent"][1]), 1)]
    for old in dest.glob("*.webp"):
        old.unlink()
    _write(dest, made)
    (dest / "anchors.json").write_text(json.dumps({n: list(v) for n, v in sorted(anchors.items())}, ensure_ascii=False, indent=1) + "\n",
                                       encoding="utf-8")
    (dest / "frames.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"베르타 ♥{stage}", len(made), meta)
    return meta


def main() -> None:
    build()
    build_stage("100")
    build_stage("150")
    build_hatched()


if __name__ == "__main__":
    main()
