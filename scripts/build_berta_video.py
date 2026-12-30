"""베르타 영상판 프레임(기획 12-05 — docs/status.md 베르타 '개발 묶음 DEV에 보냄', docs/characters/새캐릭터_SD.md §3).

실행: uv run python -m scripts.build_berta_video
- 소스: docs/characters/assets/베르타/요청/<번호>_<동작>/결과.mp4 — 720×1280, 24fps 96장, 초록 배경(순초록 아님 — 아래 key).
  모든 영상이 같은 카메라(시작 그림 서 있기 x 208~511·발 바닥 1097)라 놓는 자리는 영상 좌표로 바로 계산한다.
- 장: 24fps → 12fps(두 장에 한 장), 파일 이름은 **원본 장 번호 그대로**(기획 장 번호와 바로 맞음 — wing_40 = F2 40번), 짝수 장.
- 크기: 서 있기 키(뿔 끝까지) 약 700 영상 px → 저장 560(이안 530 상자와 같은 줄세우기, K = 0.8). 동작마다 쓴 장 전체의 알파 상자째 잘라 놓음.
- 놓는 자리(anchors.json): 장 상자 아래 가운데 → 서 있기 발(영상 S) 기준 오프셋. R14 구석 앉기·R15 일어나기는 장마다 앉은 몸
  (치마·발 — 꼬리 빼고) 맨 아래가 바닥에 오게 내림(sit_floor — 사용자 12-06 '공중 앉기 아니라 바닥으로', 꼬리는 바닥 아래로 나감).
- 변신(사용자 12-06): 놓으면 그때 끌기 장 위에 펑 연기(smoke_* — P1)를 얹고 24장(가장 짙을 때) 용 날갯짓(wing_* — F2)으로 바꿈,
  날갯짓하며 내려와 발이 바닥에 닿으면 바로 다시 연기 → 서기(wingFeet). 연기 구름 몸통 = 서 있기 키 × SMOKE_H_RATIO, 가운데 = 바뀌는 그림들 몸 가운데의 가운데(smoke_place).
- frames.json: standH, drawScale(용 wing = DRAGON_SCALE), frameStep 2(QA 이웃 장 = 번호 차 2), grab(끌기 잡는 자리 = R12 95번 알 바로 위),
  eggSpot(끌기 시작 때 알이 가는 발치 오른쪽), extent(가장 큰 그림 — 창 크기), holdsEgg(이 세트 그림에 알 포함).
- 알 단계 세트(기획 12-05 보탬): stages/<100|200|300>/ — 같은 장 이름, 폴더만 바꿈(character/egg_stages). 100·200은 build_stage(E5·E6·E12).
- 알(따로 그리는 그림): R5 통통(배경이 탁한 회녹색 — 색 거리 키), R6 팽이. 알 높이 = 끌기 시작 그림의 알 190 영상 px(무릎 높이).
- 앉아서 알 쓰다듬기(기획 12-06 R18·R18-2): eggpet_*·eggrise_* — 영상 속 알을 씀(그동안 따라다니는 알 숨김), 세트마다 단계 알 판, 반복 구간 eggPetLoop.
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
WING = {"": "F2-0_용날갯짓", "100": "F2-1_용날갯짓", "200": "F2-2_용날갯짓", "300": "F2-3_빈손용날갯짓"}   # 단계 → 영상
WING_H = 580.0               # 용 0장 알파 상자 키를 이 영상 px(R13 날갯짓 용과 같은 보이는 크기 — R13 95장 644는 날개가 더 높음)로
SMOKE = "P1_펑연기"          # 가로 1280×720, 탁한 초록 배경(순초록 아님)
SMOKE_BG = (59, 136, 3)      # P1 배경(BGR) — 연기는 무채색이라 초록 넘침(g − max(r, b))으로 알파를 풀고 색을 되돌림
SMOKE_IDX = range(0, 76, 2)  # 72장 뒤 빈 화면
SMOKE_SWAP = 12              # 바꾸는 장(섬광이 가장 밝을 때 — '펑 하면 바로', 기획 12-06) — 앱 brain.SMOKE_SWAP_TIME = 이 장까지 시간
SMOKE_SIZE_FRAME = 24        # 크기 잴 장(구름 몸통이 가장 짙고 꽉 찰 때 — 몸통 키 = smoke_place 키)
SMOKE_EDGE = 40              # 위·아래 가장자리 알파 흐리게(36~68장 흩어지는 연기가 영상 끝에서 잘림)
SMOKE_MARK = (1140, 560, 1195, 620)   # 오른쪽 아래 반짝이 워터마크(x0, y0, x1, y1) — 지움
SMOKE_H_RATIO = 0.6          # 24장 구름 몸통 키 = 서 있기 키 × 이 값(사용자 12-06 '펑 크기 더 줄여도' — 기획)
SMOKE_MARGIN = 40            # 몸 가운데들이 구름 몸통 위·아래 끝에서 이만큼 안(모자라면 몸통 키를 늘림, 상한 서 있기 키)
EVEN, ODD = range(0, 96, 2), range(1, 96, 2)
# R3-2 걷기: 38장(= 0장 자세)에서 한 바퀴 끝 → 38~54 다시 걷다 56에서 처음 자세로 되감기는 원본 컷 → 그 구간 뺌(QA 12-20, brain.BERTA_WALK)
WALK = (*range(0, 38, 2), *range(56, 96, 2))
# 앱 이름 앞부분 → (요청 폴더, 쓸 원본 장 번호)
CLIPS = {
    "stand": ("R1_서있기", EVEN),
    "walk": ("R3-2_걷기_새꼬리", WALK),   # 오른쪽 보는 제자리 옆걸음(95 → 0 이어짐) — 꼬리를 기본 꼬리로 다시(사용자·기획 12-19, 옛 R3_걷기)
    "cross": ("R4-가2_다리꼬기", EVEN),    # 대기: 다리 꼬고 꼬리 크게 살랑(가2 — 사용자 12-06, 꼬리 끝 화살촉 고친 판)
    "cross2": ("R4_다리꼬기_나", EVEN),
    "stretch": ("R11_기지개_2판", EVEN),
    "surprise": ("R7_놀람_2판", EVEN),
    "alert": ("R9_알림말하기", EVEN),
    "sneeze": ("R19_재채기_불꽃", EVEN),   # 드문 동작 재채기 — 손 양옆 불꽃 조각(몸과 떨어짐, _keep 상자 안)
    # 호감도 구간 뒤에 하나씩 섞이는 대기 동작(기획 12-11 — 각 요청.md '3. 검증', brain BERTA_STAGE_IDLE) — 한 번, 시작=끝=서 있기
    "whisper": ("R20_알에게_속삭이기", EVEN),   # ♥50 뒤 — 눈길·고개가 화면 왼쪽 아래 발치(28~64장, 앱이 알을 그쪽에)
    "lullaby": ("R21_자장가", EVEN),            # ♥100 뒤
    "knit": ("R22_뜨개질", EVEN),               # ♥200 뒤
    "babywave": ("R23_새끼용_손내밀기", EVEN),   # ♥300 뒤(부화) — 오른쪽 위 올려다보며 손 흔듦(24~60장), 앱 새끼 용이 그 자리로.
    #                                              결과.mp4 = Flow가 넣은 날벌레를 지운 판(결과_원본.mp4 아님)
    "joy": ("R31_기쁨_박수", EVEN),        # 기쁨(기획 12-23 — 미니게임 완료·보스 처치 때 한 번, 00·끝 = 서기, 대기 무작위 아님). 결과.mp4 = 인물 크기 맞춘 판(결과_원본.mp4 아님)
    "pet": ("R10-3_쓰다듬기_살랑", EVEN),  # 고개 살랑·눈 감음, 빛방울 없음(사용자 12-06 '쓰다듬기는 원본으로' — 시작·끝 = 서 있기)
    "drag": ("R12_끌기_3판", EVEN),        # 0~44 알이 떠서 품으로·몸이 떠오름 → 46~94 왕복
    "crouch": ("R14_구석앉기_2판", EVEN),  # 0~46 앉기, 48~94 앉아 있기 왕복
    "rise": ("R15_일어나기", EVEN),
}
SIT_CLIPS = ("crouch", "rise")   # 앉은 몸을 바닥으로 내리는 동작(sit_floor)
SIT_LOOP = 48                # R14 48번부터 앉아 있기 왕복 — 내림 하나로 고정(발 까딱에 몸이 들썩이지 않게)
TALK = "R8_말하기"
TALK_BODY = 0                # 입 다문 웃음
TALK_MOUTH = {"m1": 24, "m2": 28}     # 작은 동그란 입·크게 벌린 입
TALK_PICK = {"mid": 4, "emph": 40, "emph2": 56, "end1": 72, "end2": 84}
# 둘째 말하기(♥25 — 기획 12-30 R32, docs/characters/둘째동작.md): 팔꿈치 받치고 손끝을 뺨 옆에. 몸 24장에 입·감은 눈만 합성, 사이·끝은
# 손이 올라오는 앞부분 장(내려가는 뒷부분은 입이 벌어져 있어 안 씀). 영상은 기획이 서 있는 키(702)로 맞춰 둔 판이라 K 그대로.
TALK2 = "R32_말하기_둘째"
TALK2_BODY = 24
TALK2_MOUTH = {"m1": 44, "m2": 34, "emph": 46, "emph2": 56}
TALK2_BLINK = 70
TALK2_PICK = {"mid": 10, "end1": 12, "end2": 8}
MOUTH2_BOX = (312, 618, 56, 52)
BLINK2_BOX = (270, 575, 130, 42)
# 둘째 앉기(♥75 — R34): 의자에 앉기 34장 + 다리 꼬기·뜨개질 45장, 둘 다 이미 12fps → 이름은 장 번호 × 2(이웃 장 번호 차 2, frameStep).
# 앱 장 순서는 brain.BERTA_ANIMS crouch2·sit_loop2·rise2.
CHAIR = "R34_의자에서_뜨개질"
CHAIR_CLIPS = {"chairsit": ("앉기.mp4", 34), "chair": ("결과.mp4", 45)}
# 앉기 장마다 바닥에 딛는 발의 맨 아래 줄(영상 px, 원본을 키워 잰 값 — 사이는 직선). 알파 맨 아래는 꼬리라 못 씀. 서 있기 = 1095.
CHAIR_SOLE = ((0, 1095), (15, 1095), (16, 1093), (17, 1089), (18, 1085), (19, 1083), (20, 1079), (21, 1077), (22, 1075), (23, 1073),
              (29, 1073), (30, 1069), (31, 1059), (32, 1051), (33, 1048))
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
# 앉아서 알 쓰다듬기(R18)·일어나기(R18-2) — 기획 12-06 사용자: 게임 밖 서 있기 대기 동작. 알 단계마다 영상 따로(같은 카메라·장 번호
# — 서 있기 알옆_여백 ↔ 앉은 그림), 세트마다 같은 이름 eggpet_*·eggrise_*. ♥300(알 없음)은 R18-0 알 없이 앉기·R18-0-2 일어나기
# (기획 12-07 — 사용자 12-06 '알 없을 땐 두 팔로 무릎 감싸 앉음', 같은 이름으로 stages/300).
EGG_IDLE = {"eggpet": "R18_앉아서_알쓰다듬기", "eggrise": "R18-2_일어나기"}
EGG_IDLE_FILE = {"": "결과.mp4", "100": "결과_금감.mp4", "200": "결과_빛샘.mp4"}
EGG_IDLE_HATCHED = {"eggpet": "R18-0_알없이_앉기_2판", "eggrise": "R18-0-2_알없이_일어나기"}   # ♥300 — 둘 다 결과.mp4(R18-0-2는 2판)
# 쓰다듬는 반복 구간 [시작, 끝](짝수 장 — 끝 장 ≈ 시작 장이라 앱은 시작~끝−2를 반복하고 끝 장부터 94까지, 기획 12-06 요청.md 검증)
EGG_PET_LOOP = {"": (44, 84), "100": (49, 72, 1, 1.75), "200": (58, 94), "300": (66, 94)}
# ♥100 금감은 영상 손 왕복이 짧아(24장) 짝수 반복 한 바퀴가 0.83초 — 사용자 12-07 '금간알은 너무 빠르게 쓰다듬음'(QA 반려). 홀수 장까지
# 49~71(23장)을 한 바퀴 1.75초로(기본 1.67·빛샘 1.50과 비슷). 이음 71→49는 한 장 차 중앙값의 1.44배 — 50~70(21장)은 1.65배라 안 됨.
# R18-0-2 48~66장(뒤로 한 발)은 두 발이 바닥에서 뜸(몸 맨 아래 영상 px 1079~1093, 서 있기 1097 — 기획 12-07) → 장마다 그만큼 내림
RISE_FLOAT = {"300": (48, 66)}
JOIN_LIMIT = 1.5             # 반복 이음(끝 → 시작 장 차)이 반복 안 이웃 장 차(중앙값)의 이 배를 넘으면 빌드 멈춤(기획 12-06)
DASH_CLIP = ("N4_새끼용_빠른날기", EVEN)   # 가로 1280×720 제자리 빠른 날갯짓(오른쪽 봄) 0→95 반복 — 왼쪽은 앱이 좌우 뒤집기
BABY_CLIP = ("N3_새끼용_날갯짓", EVEN)   # 가로 1280×720 제자리 날갯짓 0→95 반복(이음 차 2.09 < 이웃 5.56)   # 오른쪽 아래 별 표시(x0, y0, x1, y1) — 그 안의 작은 조각은 버림


def read_video(folder: str, name: str = "결과.mp4", count: int = 96) -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(REQ / folder / name))
    out = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        out.append(frame)
    if len(out) != count:
        raise SystemExit(f"{folder}/{name}: {count}장이 아니에요({len(out)})")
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


def eye_area(image: np.ndarray) -> float:
    """새끼 용 호박색 눈(가장 큰 주황 덩어리) 넓이(px²) — N3·N4 머리 크기 맞춤(BGRA, 불투명한 곳만)."""
    hsv = cv2.cvtColor(np.ascontiguousarray(image[..., :3]), cv2.COLOR_BGR2HSV)
    m = (hsv[..., 0] >= 8) & (hsv[..., 0] <= 28) & (hsv[..., 1] > 120) & (hsv[..., 2] > 120) & (image[..., 3] > 200)
    n, _labels, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8))
    return float(st[1:, 4].max()) if n > 1 else float("nan")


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


def body_bottom(image: np.ndarray) -> int:
    """치마·발 맨 아래 줄(저장 px) — 색 있는 칸(채도>95·밝기>60, 꼬리는 회색이라 빠짐) 둘레 4px까지의 알파 맨 아래."""
    hsv = cv2.cvtColor(image[..., :3], cv2.COLOR_BGR2HSV)
    alpha = image[..., 3] > 128
    colour = (alpha & (hsv[..., 1] > 95) & (hsv[..., 2] > 60)).astype(np.uint8)
    colour = cv2.morphologyEx(colour, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    body = alpha & (cv2.dilate(colour, np.ones((9, 9), np.uint8)) > 0)
    return int(np.flatnonzero(body.sum(1) >= 3)[-1])


def sit_floor(prefix: str, made: dict, ay: float) -> dict[int, float]:
    """앉기(R14)·일어나기(R15) 장마다 내릴 양(저장 px) — 서 있으면 0, 다 앉으면 앉은 몸 맨 아래 = 바닥.
    잰 틈(바닥 − 색 있는 몸 맨 아래)은 서 있을 때 샌들 밑창(회색)만큼 남으니 그 값(첫/끝 장)을 빼고, 앉을수록 밑창 몫도 더 내림.
    앉기는 내림이 줄지 않게(누적 최대), 일어나기는 늘지 않게(누적 최소), 앉아 있기 왕복은 하나로."""
    idx = list(EVEN)
    gaps = []
    for i in idx:
        _ok, data = cv2.imencode(".webp", made[f"{prefix}_{i}"], [cv2.IMWRITE_WEBP_QUALITY, WEBP_QUALITY])
        image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)   # 앱이 보는 그대로(저장 WebP — 반투명 가장자리 색이 달라 몇 px 차이)
        gaps.append(image.shape[0] - ay - body_bottom(image))
    gaps = np.array(gaps, float)
    gaps = np.array([np.median(gaps[max(0, j - 1):j + 2]) for j in range(len(gaps))])   # 한 장 튐 줄이기
    stand = gaps[0] if prefix == "crouch" else gaps[-1]
    seated = np.median(gaps[[j for j, i in enumerate(idx) if i >= SIT_LOOP]]) if prefix == "crouch" else gaps[0]
    if prefix == "crouch":
        gaps = np.maximum.accumulate(np.where(np.array(idx) >= SIT_LOOP, seated, gaps))
    else:
        gaps = np.minimum.accumulate(np.minimum(gaps, seated))
    lift = np.clip(gaps - stand, 0.0, None)
    full = max(seated - stand, 1.0)
    return {i: float(d + stand * min(1.0, d / full)) for i, d in zip(idx, lift)}


def wing_feet(image: np.ndarray) -> int | None:
    """용 장의 발 맨 아래 줄(저장 px) — 아래쪽 금 발찌(알파·금색 덩어리) 밑으로 이어진 발가락 끝. 못 찾으면 None."""
    h = image.shape[0]
    hsv = cv2.cvtColor(image[..., :3], cv2.COLOR_BGR2HSV)
    alpha = image[..., 3] > 128
    gold = (alpha & (hsv[..., 0] >= 8) & (hsv[..., 0] <= 28) & (hsv[..., 1] > 110) & (hsv[..., 2] > 140)).astype(np.uint8)
    gold[: h // 2] = 0
    n, _labels, stats, _c = cv2.connectedComponentsWithStats(gold)
    feet = []
    for i in range(1, n):
        x, y, w, hh, area = stats[i]
        if area < 15:
            continue
        band, r = alpha[:, max(0, x - 15):x + w + 25], y + hh
        while r < h and band[r].any():
            r += 1
        feet.append(r - 1)
    return max(feet) if feet else None


def wing(folder: str, made: dict, anchors: dict) -> dict[str, float]:
    """용 날갯짓 F2 한 판 → wing_0~94(짝수, 0 → 95 반복). 판마다 0장 용 키가 달라(F2-1은 0.6배로 넣은 판) 0장 알파 상자 키가
    WING_H 영상 px가 되게 배율을 맞춤(앱 drawScale wing = DRAGON_SCALE).
    놓는 자리(발) = 발이 가장 높은 장의 발 맨 아래(사용자 12-06 '꼬리 말고 다리가 바닥에 닿기 직전 변신' — 꼬리·날개 끝은 바닥 아래로).
    돌려줌: 장마다 발이 놓는 자리보다 아래인 만큼(저장 px, ≥ 0 — frames.json wingFeet, 앱이 바닥에 닿는 높이로 씀)."""
    frames = [key(f) for f in read_video(folder)]
    x0, y0, x1, y1 = bbox(frames[0])
    scale = K * WING_H / (y1 - y0)
    box = union([frames[i] for i in EVEN])
    a = tuple(-v for v in rel(((x0 + x1) / 2, float(y1)), box, scale))
    up = {}
    for i in EVEN:
        made[f"wing_{i}"] = image = crop(frames[i], box, scale)
        row = wing_feet(image)
        up[i] = None if row is None else image.shape[0] - a[1] - row   # 꼬리 끝(0장 맨 아래) 기준 발 높이
    known = [v for v in up.values() if v is not None and v >= 20]
    filled = [up[i] if up[i] is not None and up[i] >= 20 else float(np.median(known)) for i in EVEN]
    n = len(filled)
    smooth = [float(np.median([filled[(j - 1) % n], filled[j], filled[(j + 1) % n]])) for j in range(n)]   # 고리라 끝↔처음 이웃
    top = max(smooth)
    for i in EVEN:
        anchors[f"wing_{i}"] = (round(a[0]), round(a[1] + top))
    return {f"wing_{i}": round(top - v, 1) for i, v in zip(EVEN, smooth)}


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


def centre_up(image: np.ndarray, anchor, scale: float = 1.0) -> float:
    """몸 가운데(알파>128 칸 행 평균)가 놓는 자리 위 몇 저장 px인지(그리기 배율 곱함)."""
    rows = np.nonzero(image[..., 3] > 128)[0]
    return -(rows.mean() - image.shape[0] + anchor[1]) * scale


def smoke_place(made: dict, anchors: dict, feet: dict[str, float]) -> tuple[float, float]:
    """연기 몸통 키·가운데(발 위 저장 px) — 바뀌는 순간 그림들의 몸 가운데(공중: 놓은 끌기 장·날갯짓 첫 장, 바닥: 날갯짓 장과
    그 자리에 서는 서기 장 — 연기는 착지 자리에 남고 서기는 발 높이 차만큼 아래)가 모두 몸통 안 SMOKE_MARGIN 여유로."""
    s = DRAGON_SCALE
    stand = centre_up(made["stand_0"], anchors["stand_0"])
    # 기획 12-06 네 그림: 놓은 끌기 장 drag_94 · 날갯짓 첫 장 wing_0(용 몸 가운데 — 다른 날갯짓 장은 날개가 무게중심을 끌어 몸 가운데가 아님)
    # · 서기 stand_0(공중에서 놓아 바로 서는 것 없음 — 착지 때는 착지 장 발 높이 차만큼 아래, 가장 큰 차까지)
    ups = [centre_up(made["drag_94"], anchors["drag_94"]), centre_up(made["wing_0"], anchors["wing_0"], s),
           stand, stand - max(feet.values()) * s]
    lo, hi = min(ups), max(ups)
    stand_h = made["stand_0"].shape[0]
    height = min(stand_h, max(round(stand_h * SMOKE_H_RATIO), hi - lo + 2 * SMOKE_MARGIN))
    assert hi - lo + 2 * SMOKE_MARGIN <= height + 1e-6, (lo, hi, height)
    return height, (lo + hi) / 2


def smoke(made: dict, anchors: dict, height: float, centre: float) -> None:
    """펑 연기 smoke_8~74 — 24장 구름 몸통(알파>230 가장 큰 덩어리) 키가 height가 되게 줄이고, 몸통 가운데를 발 위 centre
    (smoke_place)에 둠. 흩어지는 조각까지 장 전체를 창이 담음(자르기·끝 흐림 없음 — 영상 위·아래 끝 SMOKE_EDGE 흐림만)."""
    raw = read_video(SMOKE)
    frames = {i: key_smoke(raw[i]) for i in SMOKE_IDX}
    frames = {i: f for i, f in frames.items() if (f[..., 3] > 16).sum() > 50}   # 빈 화면(시작 전·끝) 장은 없음 = 앱이 안 그림
    box = union(frames.values())
    ys, xs = np.nonzero(smoke_body(frames[SMOKE_SIZE_FRAME]))
    scale = height / (ys.max() - ys.min() + 1)
    rx, ry = rel(((xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2), box, scale)
    a = (round(-rx), round(-centre - ry))
    for i, image in frames.items():   # 장마다 그림 있는 데(알파>0)만 + 투명 1px — 미리 읽기 메모리·디코드 줄임(QA 12-06), 기준점은 그만큼 옮김
        image = crop(image, box, scale)
        h, w = image.shape[:2]
        ys, xs = np.nonzero(image[..., 3])
        x0, y0, x1, y1 = (int(v) for v in (max(0, xs.min() - 1), max(0, ys.min() - 1), min(w, xs.max() + 2), min(h, ys.max() + 2)))
        made[f"smoke_{i}"] = image[y0:y1, x0:x1]
        anchors[f"smoke_{i}"] = (round(a[0] + x0 + (x1 - x0) / 2 - w / 2), a[1] + y1 - h)


def smoke_body(image: np.ndarray) -> np.ndarray:
    """연기 장의 구름 몸통(알파>230 가장 큰 연결 덩어리 — 떨어진 반짝이 별은 빼고) 마스크."""
    m = (image[..., 3] > 230).astype(np.uint8)
    _n, labels, stats, _c = cv2.connectedComponentsWithStats(m)
    return labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))


def _over_grey(image: np.ndarray) -> np.ndarray:
    a = image[..., 3:4].astype(np.float32) / 255
    return image[..., :3].astype(np.float32) * a + 128 * (1 - a)


def loop_join(frames: list[np.ndarray], start: int, end: int, step: int = 2) -> tuple[float, float]:
    """반복 이음 차와 반복 안 이웃 장(step 간격) 차 중앙값 — 회색 바탕 합성 평균 색 차(영상 크기).
    짝수(step 2)는 끝 장 ≈ 시작 장이라 끝 → 시작, 홀수까지(step 1)는 실제로 넘어가는 끝 전 장 → 시작."""
    grey = {i: _over_grey(frames[i]) for i in range(start, end + 1, step)}
    near = [float(np.abs(grey[i] - grey[i + step]).mean()) for i in range(start, end, step)]
    last = end if step == 2 else end - step
    return float(np.abs(grey[last] - grey[start]).mean()), float(np.median(near))


def egg_idle(stage: str, made: dict, anchors: dict) -> list[int]:
    """앉아서 알 쓰다듬기 eggpet_0~94(R18) + 일어나기 eggrise_0~94(R18-2) — 이 단계 영상, 놓는 자리 = 서 있기 발(같은 카메라).
    반복 이음이 JOIN_LIMIT를 넘으면 멈춤. 돌려줌: frames.json eggPetLoop [시작, 끝]."""
    loop = EGG_PET_LOOP[stage]
    start, end = loop[:2]
    step = loop[2] if len(loop) > 2 else 2
    clips = EGG_IDLE_HATCHED if stage == HATCH else EGG_IDLE
    for prefix, folder in clips.items():
        frames = [key(f) for f in read_video(folder, EGG_IDLE_FILE.get(stage, "결과.mp4"))]
        if prefix == "eggpet":
            join, near = loop_join(frames, start, end, step)
            assert join <= JOIN_LIMIT * near, f"♥{stage or 0} eggpet 반복 이음 {join:.2f} > 이웃 {near:.2f} × {JOIN_LIMIT} — 근처 짝수 장으로 다시 고름"
        box = union([frames[i] for i in EVEN])
        a = tuple(-v for v in rel(STAND, box))
        indices = sorted({*EVEN, *(range(start, end, step) if prefix == "eggpet" else ())})   # 홀수 반복은 그 장도
        for i in indices:
            made[f"{prefix}_{i}"] = crop(frames[i], box, K)
        drops = rise_floor(made, a[1], RISE_FLOAT[stage]) if prefix == "eggrise" and stage in RISE_FLOAT else {}
        for i in indices:
            anchors[f"{prefix}_{i}"] = (round(a[0]), round(a[1] + drops.get(i, 0.0)))
    return list(loop)


def alpha_bottom(image: np.ndarray) -> int:
    """그림 맨 아래 줄(알파>128 칸 3개 이상) — 알 없이 일어나기는 꼬리가 발보다 위라 이게 발 끝(기획 12-07 잰 값과 같은 식).
    색 기준 body_bottom은 서 있을 때 회색 샌들·다리를 빼서 장마다 튐."""
    return int(np.flatnonzero((image[..., 3] > 128).sum(1) >= 3)[-1])


def _gap(image: np.ndarray, ay: float) -> float:
    """놓는 자리 − 발 끝(저장 px) — 앱이 보는 그대로(저장 WebP)."""
    _ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, WEBP_QUALITY])
    image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    return image.shape[0] - ay - alpha_bottom(image)


def rise_floor(made: dict, ay: float, span: tuple[int, int]) -> dict[int, float]:
    """일어나기 중 발이 뜬 장(span — 그 장만) 내릴 양(저장 px) = 그 장 틈 − 서 있기(94장) 틈, 이웃 장 중앙값으로 튐 줄임.
    sit_floor의 누적 최소는 가운데만 뜬 구간을 못 내려서 따로(기획 12-07 R18-0-2)."""
    gaps = np.array([_gap(made[f"eggrise_{i}"], ay) for i in EVEN], float)
    gaps = np.array([np.median(gaps[max(0, j - 1):j + 2]) for j in range(len(gaps))])
    stand = gaps[-1]
    return {i: float(max(0.0, g - stand)) for i, g in zip(EVEN, gaps) if span[0] <= i <= span[1]}


def patch_on(base: np.ndarray, src: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    """base에 src의 네모 칸만(가장자리 흐리게) — 같은 자세 영상의 감은 눈 옮기기."""
    x, y, w, h = box
    mask = np.zeros((h, w), np.float32)
    mask[6:-6, 6:-6] = 1.0
    mask = cv2.GaussianBlur(mask, (9, 9), 0)[..., None]
    out = base.copy()
    region = out[y:y + h, x:x + w].astype(np.float32)
    out[y:y + h, x:x + w] = (region * (1 - mask) + src[y:y + h, x:x + w] * mask + 0.5).clip(0, 255).astype(np.uint8)
    return out


def second_talk(frames: list[np.ndarray], body: int, mouths: dict, blink: int, picks: dict, boxes: tuple) -> dict[str, np.ndarray]:
    """둘째 말하기 한 벌(영상 크기) — 몸 한 장에 입·감은 눈만 합성(boxes = 입, 눈 줄, 감은 눈 칸), 사이·끝은 장째."""
    base = frames[body]
    out = {"base": base, "blink": patch_on(base, frames[blink], boxes[2])}
    out.update({k: mouth_on(base, frames[i], boxes[0], boxes[1]) for k, i in mouths.items()})
    out.update({k: frames[i] for k, i in picks.items()})
    return out


def second(made: dict, anchors: dict) -> None:
    """둘째 말하기 talk_b_*(R32)·의자에 앉기 chairsit_*·chair_*(R34) — 같은 카메라라 놓는 자리는 서 있기 발(STAND)."""
    pieces = second_talk([key(f) for f in read_video(TALK2)], TALK2_BODY, TALK2_MOUTH, TALK2_BLINK, TALK2_PICK,
                         (MOUTH2_BOX, EYES_BOX, BLINK2_BOX))
    box = union(pieces.values())
    a = tuple(-v for v in rel(STAND, box))
    for k, image in pieces.items():
        made[f"talk_b_{k}_0"] = crop(image, box, K)
        anchors[f"talk_b_{k}_0"] = (round(a[0]), round(a[1]))
    for prefix, (name, count) in CHAIR_CLIPS.items():
        frames = [key(f) for f in read_video(CHAIR, name, count)]
        box = union(frames)
        ax, ay = (-v for v in rel(STAND, box))
        for i, image in enumerate(frames):
            sole = np.interp(i, *zip(*CHAIR_SOLE)) if prefix == "chairsit" else CHAIR_SOLE[-1][1]
            made[f"{prefix}_{i * 2}"] = crop(image, box, K)
            anchors[f"{prefix}_{i * 2}"] = (round(ax), round(ay + (CHAIR_SOLE[0][1] - sole) * K))


def build(out=None) -> dict:
    dest = out or OUT
    dest.mkdir(parents=True, exist_ok=True)
    made: dict[str, np.ndarray] = {}
    anchors: dict[str, tuple[int, int]] = {}
    boxes: dict[str, tuple] = {}
    for prefix, (folder, indices) in CLIPS.items():
        frames = [key(f) for f in read_video(folder)]
        box = union([frames[i] for i in indices])
        boxes[prefix] = box
        for i in indices:
            made[f"{prefix}_{i}"] = crop(frames[i], box, K)
    # 놓는 자리: 서 있기 발 S가 펫 발 밑에 오게(같은 카메라)
    for prefix in CLIPS:
        ax, ay = (-v for v in rel(STAND, boxes[prefix]))
        drops = sit_floor(prefix, made, ay) if prefix in SIT_CLIPS else {}
        for i in CLIPS[prefix][1]:
            anchors[f"{prefix}_{i}"] = (round(ax), round(ay + drops.get(i, 0.0)))
    egg_pet_loop = egg_idle("", made, anchors)   # 앉아서 알 쓰다듬기(R18·R18-2 — 기획 12-06)
    feet = wing(WING[""], made, anchors)   # 용 날갯짓(F2-0) — 발이 바닥에 닿으면 연기 → 서기(wingFeet)
    smoke_h, smoke_c = smoke_place(made, anchors, feet)
    smoke(made, anchors, smoke_h, smoke_c)   # 펑 연기(P1) — 단계와 상관없이 하나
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
    second(made, anchors)   # 둘째 말하기·의자 앉기(♥25·♥75 — 기획 12-30)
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
    # 창 크기: 그리는 모든 장의 알파 상자(그리기 배율 포함) — 발 기준 가로 절반·위로. 연기는 장 전체(잘림 없이), below = 발 밑
    half, up, below = 0.0, 0.0, 0.0
    for name, image in made.items():
        prefix = name.rsplit("_", 1)[0]
        if prefix in EGG_CLIPS:
            continue
        k = s if prefix in DRAGON else 1.0
        h, w = image.shape[:2]
        bx0, by0, bx1, by1 = (0, 0, w, h) if prefix == "smoke" else bbox(image)
        ax, ay = anchors.get(name, (0, 0))
        half = max(half, abs((bx0 - w / 2 + ax) * k), abs((bx1 - w / 2 + ax) * k))
        up = max(up, (h - by0 - ay) * k)
        below = max(below, (by1 - h + ay) * k)   # 발 밑으로 나간 만큼(연기 장 전체·앉은 꼬리 — 사용자 12-06 작업 표시줄 위로)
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
        "below": round(below, 1),   # 창을 발 밑 이만큼(저장 px) 늘림 — 연기 장 전체·앉은 꼬리·날개 끝을 잘림 없이 담음
        "wingFeet": feet,           # 날갯짓 장마다 발이 놓는 자리보다 아래인 만큼(저장 px, 그리기 배율 전) — 앱: 발이 바닥에 닿으면 펑
        "smoke": [round(smoke_h, 1), round(smoke_c, 1)],   # 연기 몸통 키·가운데(발 위, 저장 px) — 확인용
        "holdsEgg": True,   # 끌기·용·펑 앞부분 그림에 알이 들어 있음 → 그동안 따라다니는 알 숨김(character/egg_stages)
        "eggPetLoop": egg_pet_loop,   # 앉아서 알 쓰다듬기 반복 구간 [시작, 끝] — 앱은 시작~끝−2를 합 6초 이상 반복(brain.EGG_PET_MIN)
    }
    (dest / "frames.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
    if not (dest / "lines.json").is_file():   # 대사 없음(기획 12-05 — 대사·목소리는 다음 묶음) — 빈 표
        (dest / "lines.json").write_text(json.dumps({"schemaVersion": 2, "character": "베르타", "lines": {}},
                                                    ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("베르타", len(made), meta)
    return meta


def _extent(made: dict, anchors: dict) -> tuple[float, float, float]:
    """그리는 장들의 알파 상자(그리기 배율 포함) — 발 기준 가로 절반·위로·발 밑으로(창 크기)."""
    half, up, below = 0.0, 0.0, 0.0
    for name, image in made.items():
        k = DRAGON_SCALE if name.rsplit("_", 1)[0] in DRAGON else 1.0
        h, w = image.shape[:2]
        bx0, by0, bx1, by1 = bbox(image)
        ax, ay = anchors.get(name, (0, 0))
        half = max(half, abs((bx0 - w / 2 + ax) * k), abs((bx1 - w / 2 + ax) * k))
        up = max(up, (h - by0 - ay) * k)
        below = max(below, (by1 - h + ay) * k)
    return half, up, below


def _write(dest, made: dict) -> None:
    for name, image in sorted(made.items()):
        ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, WEBP_QUALITY])
        if not ok:
            raise SystemExit(f"{name} WebP로 못 바꿨어요")
        (dest / f"{name}.webp").write_bytes(data.tobytes())


def build_hatched(base=None) -> dict:
    """♥300 부화 뒤 세트 → <베르타>/stages/300/: 알 없는 끌기(hdrag)·빈손 용 날갯짓(wing — F2-3)·알 없이 앉아 쉬기(eggpet·eggrise
    — R18-0·R18-0-2) + 새끼 용(baby).
    holdsEgg false(새끼 용을 숨기지 않음), anims "hatched"(앱 프로필 BERTA_HATCHED), grab·extent는 이 세트 값."""
    base = base or OUT
    dest = base / "stages" / HATCH
    dest.mkdir(parents=True, exist_ok=True)
    made: dict[str, np.ndarray] = {}
    anchors: dict[str, tuple[int, int]] = {}
    boxes: dict[str, tuple] = {}
    for prefix, (folder, indices) in HATCHED.items():
        frames = [key(f) for f in read_video(folder)]
        boxes[prefix] = union([frames[i] for i in indices])
        for i in indices:
            made[f"{prefix}_{i}"] = crop(frames[i], boxes[prefix], K)
    ad = tuple(-v for v in rel(STAND, boxes["hdrag"]))           # 같은 카메라 — 서 있기 발이 펫 발 밑
    for i in HATCHED["hdrag"][1]:
        anchors[f"hdrag_{i}"] = (round(ad[0]), round(ad[1]))
    feet = wing(WING[HATCH], made, anchors)
    egg_pet_loop = egg_idle(HATCH, made, anchors)   # 알 없이 앉아 쉬기(R18-0·R18-0-2 — 기획 12-07)
    a12 = anchors["hdrag_94"]
    grab = tuple(a12[j] + rel(GRAB0, boxes["hdrag"])[j] for j in (0, 1))
    half, up, below = _extent(made, anchors)
    base_meta = json.loads((base / "frames.json").read_text(encoding="utf-8"))
    half, up = max(half, base_meta["extent"][0]), max(up, base_meta["extent"][1])   # 서기·걷기 등은 원본 그림 그대로
    below = max(below, base_meta["below"])
    # 새끼 용: 그림 전체 키(날개 끝~발) ≈ 몸통 — 따라다니는 알 키(EGG_H × K)와 같은 저장 크기, 놓는 자리 없음(상자 아래 가운데)
    folder, indices = BABY_CLIP
    frames = [key(f) for f in read_video(folder)]
    bx = union([frames[i] for i in indices])
    heights = [bbox(frames[i])[3] - bbox(frames[i])[1] for i in indices]
    scale = EGG_H * K / float(np.median(heights))
    for i in indices:
        made[f"baby_{i}"] = crop(frames[i], bx, scale)
    # 새끼 용 빠르게 날기(N4 — 기획 12-08): 호박색 눈 넓이를 두 영상(원본 크기)에서 재 N3 배율에 맞춤(머리 크기 같게 — 줄인 그림에서
    # 재면 눈 가장자리가 흐려져 작게 잼). 두 영상 눈은 거의 같아(551·553 px²) 배율도 N3와 거의 같음.
    eye3 = np.nanmedian([eye_area(frames[i]) for i in indices])
    folder, indices = DASH_CLIP
    fast = [key(f) for f in read_video(folder)]
    eye4 = np.nanmedian([eye_area(fast[i]) for i in indices])
    box = union([fast[i] for i in indices])
    for i in indices:
        made[f"babydash_{i}"] = crop(fast[i], box, scale * float((eye3 / eye4) ** 0.5))
    for old in dest.glob("*.webp"):
        old.unlink()
    _write(dest, made)
    table = {n: list(v) for n, v in sorted(anchors.items())}   # 단계 세트 — (0, 0)까지 모두(egg_stages.anchors_over)
    (dest / "anchors.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    meta = {"holdsEgg": False, "anims": "hatched", "grab": [round(v, 1) for v in grab],
            "extent": [round(half, 1), round(up, 1)], "below": round(below, 1), "wingFeet": feet,
            "eggPetLoop": egg_pet_loop}
    (dest / "frames.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
    print("베르타 ♥300", len(made), meta)
    return meta


# ♥100·♥200 알 단계 세트(기획 12-06 — 영상작업.md E5-1·E6-1·E12-1 금 간 알, E6-2·E12-2 빛 새는 알) → stages/<단계>/
# 원본(R5·R6·R12)과 같은 카메라·장 번호 → 같은 장 이름, 처리도 같음(키·K·서 있기 발 기준·알 높이 EGG_H). 영상마다 상자가 조금
# 달라 놓는 자리는 세트 anchors.json(그 세트 장 모두 — (0, 0) 포함). E5는 초록 배경(R5 회녹색과 달리 key()).
# 200 egg = E5-2(12-06 판정 통과 — 먼지 고리 없는 판). 세트에 없는 장은 앱이 아래 세트에서(egg_stages.chain).
STAGE_SETS = {
    "100": {"egg": "E5-1_알통통", "eggspin": "E6-1_알팽이", "drag": "E12-1_끌기"},
    "200": {"egg": "E5-2_알통통", "eggspin": "E6-2_알팽이", "drag": "E12-2_끌기"},
}
# 뜀 고리(egg.HOP과 같은 기준 — 첫 장 = 바닥(쉬는 장과 같음), 한 번 뜀, 끝 → 처음·쉬는 장 이음이 뜀 안 이웃 장보다 작음):
# E5-1은 1번째 뜀(12~26)이 공중 장에서 시작해 2번째 뜀 30(바닥)~44(착지 직전) — 이음 44→30 0.9·94→30 0.1·44→94 0.9 < 뜀 안 4.1.
# E5-2도 1번째 뜀(12~26)이 막 떠오르는 장에서 시작 → 2번째 뜀 30(바닥)~52(눌렸다 쉬는 장 가까이) — 이음 52→30 1.2·94→30 1.5·
# 52→94 0.5 < 뜀 안 4.2.
STAGE_HOP = {"100": [30, 44], "200": [30, 52]}


def build_stage(stage: str, base=None) -> dict:
    """알 단계 세트 하나 → <베르타>/stages/<stage>/: 같은 장 이름의 egg·eggspin·drag·wing(F2)·eggpet·eggrise(R18 금감·빛샘 판)
    + anchors.json + frames.json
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
    meta["wingFeet"] = wing(WING[stage], made, anchors)
    meta["eggPetLoop"] = egg_idle(stage, made, anchors)
    if stage in STAGE_HOP:
        meta["eggHop"] = STAGE_HOP[stage]
    half, up, below = _extent({n: v for n, v in made.items() if n.startswith(("wing_", "eggpet_", "eggrise_"))}, anchors)
    base_meta = json.loads((base / "frames.json").read_text(encoding="utf-8"))
    meta["extent"] = [round(max(half, base_meta["extent"][0]), 1), round(max(up, base_meta["extent"][1]), 1)]
    meta["below"] = round(max(below, base_meta["below"]), 1)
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
    build_stage("200")
    build_hatched()


if __name__ == "__main__":
    main()
