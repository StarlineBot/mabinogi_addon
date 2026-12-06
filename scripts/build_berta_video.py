"""베르타 영상판 프레임(기획 12-05 — docs/status.md 베르타 '개발 묶음 DEV에 보냄', docs/characters/새캐릭터_SD.md §3).

실행: uv run python -m scripts.build_berta_video
- 소스: docs/characters/assets/베르타/요청/<번호>_<동작>/결과.mp4 — 720×1280, 24fps 96장, 초록 배경(순초록 아님 — 아래 key).
  모든 영상이 같은 카메라(시작 그림 서 있기 x 208~511·발 바닥 1097)라 놓는 자리는 영상 좌표로 바로 계산한다.
- 장: 24fps → 12fps(두 장에 한 장), 파일 이름은 **원본 장 번호 그대로**(기획 장 번호와 바로 맞음 — fly_95 = R13 95번).
  R13·R17은 홀수 장(R13 95 → R17 3이 정확히 이어짐), 나머지는 짝수 장.
- 크기: 서 있기 키(뿔 끝까지) 약 700 영상 px → 저장 560(이안 530 상자와 같은 줄세우기, K = 0.8). 동작마다 쓴 장 전체의 알파 상자째 잘라 놓음.
- 놓는 자리(anchors.json): 장 상자 아래 가운데 → 서 있기 발(영상 S) 기준 오프셋. R14 구석 앉기는 12~48번 동안 75 영상 px까지
  내려 그 뒤로 내린 채(R15는 내린 자리에서 시작 — 오프셋 없음). R17은 1.5배로 그린 95번(작은 사람) 발 = 서 있기 발,
  R13은 95번이 R17 3번과 같은 자리.
- frames.json: standH, drawScale(용 R13·R17 = DRAGON_SCALE 한 상수), frameStep 2(QA 이웃 장 = 번호 차 2),
  release(R12 끝 → R13 첫 장 1.5배 이음 — 놓을 때 펫 자리 옮김), grab(끌기 잡는 자리 = R12 95번 알 바로 위),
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
DRAGON_SCALE = 1.5           # 용(R13·R17) 그리기 배율 — 사용자 '용 폼이니 최소 1.5배', 게임에서 보고 바꿀 값(앱 drawScale 상한 2.0)
DRAGON = ("fly", "poof", "hfly", "hpoof")   # 알 판(fly·poof)·부화 뒤 알 없는 판(hfly·hpoof) 모두 같은 배율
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
    "fly": ("R13_용으로내려옴", ODD),      # 놓으면 1~69 변신 한 번 → 71~95 날갯짓 왕복(창이 내려감)
    "poof": ("R17_용에서사람", range(3, 96, 2)),   # 땅 가까이 R13 95 → R17 3, 31번쯤 펑(알 다시 보임) → 작은 사람(1.5배 = 서 있기)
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
# ♥300 부화 뒤 세트(기획 12-05 — 새캐릭터_SD.md '알 없는 판 장 번호', 영상작업_결과.json R12-0·R13-0·R17-0·N3) → stages/300/
# 알 판과 장 구간이 달라 이름을 따로 씀(hdrag·hfly·hpoof — 앱 프로필 BERTA_HATCHED), 놓는 자리도 이 세트 상자로 따로.
HATCH = "300"
HATCHED = {
    "hdrag": ("R12-0_알없이끌기", EVEN),           # 무릎 안고 떠 있음: 0~48 한 번 → 50~94 왕복(끝 칸 비워 만든 영상 — 끝까지 떠 있음)
    "hfly": ("R13-0_빈손용으로내려옴", ODD),        # 0~69 펑(40~65 연기가 화면 끝까지) → 81~95 날갯짓 왕복(70~79 연기 찌꺼기는 한 번만)
    "hpoof": ("R17-0_빈손용에서사람", EVEN),        # R13-0 95 → 0번부터 바로(겹침 0.967), 연기 16~76은 앱이 빠르게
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
        if prefix in DRAGON:
            continue
        ax, ay = (-v for v in rel(STAND, boxes[prefix]))
        for i in CLIPS[prefix][1]:
            drop = sit_drop(i) * K if prefix == "crouch" else 0.0
            anchors[f"{prefix}_{i}"] = (round(ax), round(ay + drop))
    # 용: R17 95번(1.5배 작은 사람)의 발 = 서 있기 발 → R13은 95번이 R17 3번과 같은 자리
    p95 = keyed["poof"][95]
    x0, y0, x1, y1 = bbox(p95)
    foot17 = ((x0 + x1) / 2, float(y1))
    a17 = tuple(-v for v in rel(foot17, boxes["poof"]))
    (b13, b17) = boxes["fly"], boxes["poof"]
    a13 = (a17[0] + ((b13[0] + b13[2]) / 2 - (b17[0] + b17[2]) / 2) * K, a17[1] + (b13[3] - b17[3]) * K)
    for prefix, a in (("poof", a17), ("fly", a13)):
        for i in CLIPS[prefix][1]:
            anchors[f"{prefix}_{i}"] = (round(a[0]), round(a[1]))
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
    # 놓을 때 이음: R12 95번(1배, 자리 A) = R13 1번(1.5배, 자리 B) → B − A(저장 px, 앱이 화면 배율을 곱함)
    s = DRAGON_SCALE
    # 두 장의 알파 상자 가운데끼리 맞춤: 화면 A + (a12 + rel12(c12))·k = B + (a13 + rel13(c13))·k·s
    t12, t13 = bbox(keyed["drag"][94]), bbox(keyed["fly"][1])
    c12, c13 = ((t12[0] + t12[2]) / 2, (t12[1] + t12[3]) / 2), ((t13[0] + t13[2]) / 2, (t13[1] + t13[3]) / 2)
    bd, bf = boxes["drag"], boxes["fly"]
    a12 = anchors["drag_94"]
    r12, r13 = rel(c12, bd), rel(c13, bf)
    release = tuple(a12[j] + r12[j] - s * (a13[j] + r13[j]) for j in (0, 1))
    grab = tuple(a12[j] + rel(GRAB, bd)[j] for j in (0, 1))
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
        "release": [round(v, 1) for v in release],
        "grab": [round(v, 1) for v in grab],
        "eggSpot": round(EGG_SPOT * K, 1),
        "extent": [round(half, 1), round(up, 1)],
        "holdsEgg": True,   # 끌기·용·펑 앞부분 그림에 알이 들어 있음 → 그동안 따라다니는 알 숨김(character/egg_stages)
    }
    (dest / "frames.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
    # 개발용 카드(선택 목록에 숨긴 캐릭터 — 정식 카드 그림은 공개 때): 서 있기 0번 머리~허리, 다른 카드와 같은 폭 438
    first = keyed["stand"][0][388:888, 160:560]
    card = crop(first, (0, 0, first.shape[1], first.shape[0]), 438 / first.shape[1])
    cv2.imencode(".png", card)[1].tofile(str(dest / "card.png"))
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
    """♥300 부화 뒤 세트 → <베르타>/stages/300/: 알 없는 끌기(hdrag)·용 내려옴(hfly)·용에서 사람(hpoof) + 새끼 용(baby).
    holdsEgg false(새끼 용을 숨기지 않음), anims "hatched"(앱 프로필 BERTA_HATCHED), grab·release·extent는 이 세트 값."""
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
    last = HATCHED["hpoof"][1][-1]
    x0, _y0, x1, y1 = bbox(keyed["hpoof"][last])                   # R17-0 끝(1.5배로 그리는 작은 사람) 발 = 서 있기 발
    a17 = tuple(-v for v in rel(((x0 + x1) / 2, float(y1)), boxes["hpoof"]))
    b13, b17 = boxes["hfly"], boxes["hpoof"]                      # R13-0 95 = R17-0 0(같은 영상 좌표)
    a13 = (a17[0] + ((b13[0] + b13[2]) / 2 - (b17[0] + b17[2]) / 2) * K, a17[1] + (b13[3] - b17[3]) * K)
    for prefix, a in (("hdrag", ad), ("hfly", a13), ("hpoof", a17)):
        for i in HATCHED[prefix][1]:
            anchors[f"{prefix}_{i}"] = (round(a[0]), round(a[1]))
    # 놓을 때 이음(build와 같은 식): R12-0 끝(1배) 알파 상자 가운데 = R13-0 첫 장(1.5배) 가운데
    s = DRAGON_SCALE
    t12, t13 = bbox(keyed["hdrag"][94]), bbox(keyed["hfly"][1])
    c12, c13 = ((t12[0] + t12[2]) / 2, (t12[1] + t12[3]) / 2), ((t13[0] + t13[2]) / 2, (t13[1] + t13[3]) / 2)
    a12 = anchors["hdrag_94"]
    r12, r13 = rel(c12, boxes["hdrag"]), rel(c13, b13)
    release = tuple(a12[j] + r12[j] - s * (a13[j] + r13[j]) for j in (0, 1))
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
    table = {n: list(v) for n, v in sorted(anchors.items()) if v != (0, 0)}
    (dest / "anchors.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    meta = {"holdsEgg": False, "anims": "hatched", "release": [round(v, 1) for v in release],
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
    """알 단계 세트 하나 → <베르타>/stages/<stage>/: 같은 장 이름의 egg·eggspin·drag + anchors.json + frames.json
    (holdsEgg true, 이 세트 끌기로 다시 잰 grab·release, eggHop)."""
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
            fly = [key(f) for f in read_video(CLIPS["fly"][0])]   # 놓을 때 이음 — 원본 R13 첫 장과(빌드 build와 같은 식)
            bf = union([fly[i] for i in CLIPS["fly"][1]])
            base_anchors = json.loads((base / "anchors.json").read_text(encoding="utf-8"))
            a13 = base_anchors.get("fly_1", [0, 0])
            t12, t13 = bbox(frames[94]), bbox(fly[1])
            c12, c13 = ((t12[0] + t12[2]) / 2, (t12[1] + t12[3]) / 2), ((t13[0] + t13[2]) / 2, (t13[1] + t13[3]) / 2)
            a12 = anchors["drag_94"]
            r12, r13 = rel(c12, box), rel(c13, bf)
            meta["release"] = [round(float(a12[j] + r12[j] - DRAGON_SCALE * (a13[j] + r13[j])), 1) for j in (0, 1)]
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
    if stage in STAGE_HOP:
        meta["eggHop"] = STAGE_HOP[stage]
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
