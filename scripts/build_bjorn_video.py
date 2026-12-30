"""비요른 영상판 프레임(기획 12-07 — B1 서 있기·B3 걷기 통과, 빌드 준비용. 앱 노출은 나머지 동작이 온 뒤).

실행: uv run python -m scripts.build_bjorn_video  (지금은 앱 폴더에 넣지 않음 — 노출 때 OUT으로 빌드)
- 소스: docs/characters/assets/비요른/요청/<번호>_<동작>/결과.mp4 — 720×1280, 24fps 96장, 초록 배경(베르타와 같은 key).
  모든 영상이 같은 카메라(시작 그림 비요른_영상시작_정면 — 몸 상자 x 170~550·위 184·아래 1096)라 놓는 자리는 영상 좌표로 바로 계산.
- 장: 24fps → 12fps(짝수 장), 파일 이름은 원본 장 번호 그대로(베르타와 같음).
- 크기: 서 있기 키 약 912 영상 px → 저장 약 580(새캐릭터_SD.md — 사용자 12-04 비요른 약 580), K = STAND_H / 912.
- 놓는 자리(anchors.json): 장 상자 아래 가운데 → 서 있기 발(STAND) 기준 오프셋.
- 걷기 빠르기(frames.json walk01): 디딘 발(바닥에 닿은 큰 덩어리)이 원본 장마다 뒤로 가는 양(중앙값) × 2.4장(0.1초) × K
  = 0.1초에 저장 px — 앱 프로필은 베르타처럼 STARLINE_WALK_SPEED × walk01 / 19.2(Starline 같은 잼).
- 반복 이음(95 → 0 대신 짝수 94 → 0, 동작 안 반복은 끝 → 시작)이 이웃 짝수 장 차 중앙값의 JOIN_LIMIT배를 넘으면 빌드 멈춤(베르타와 같은 기준).
- 팔짱(B4, 대기)·끌기(B7 — 장마다 얼굴 자리를 FACE_REF 장에 맞춤, grab = 털 깃 뒤쪽)는 기획 12-07.
"""
from __future__ import annotations

import json
from itertools import pairwise

import cv2
import numpy as np

from scripts.build_berta_video import (
    JOIN_LIMIT,
    WEBP_QUALITY,
    bbox,
    crop,
    key,
    loop_join,
    rel,
    second_talk,
    union,
)
from scripts.build_dare_video import mouth_on
from scripts.build_outfit_frames import APP_ROOT, ASSETS

REQ = ASSETS / "비요른" / "요청"
OUT = APP_ROOT / "비요른"
EVEN = range(0, 96, 2)
STAND = (360.0, 1096.0)      # 서 있기 발(영상 좌표 — B1 0번 알파 상자 가운데·바닥)
VIDEO_H = 912                # B1 0번 알파 상자 키(위 184 ~ 아래 1096, 영상 px)
STAND_H = 580                # 저장 키(새캐릭터_SD.md — 사용자 12-04 '약 580')
K = STAND_H / VIDEO_H
FLOOR_BAND = (1080, 1104)    # 발 덩어리 찾는 줄(영상 px) — 걷기 발 1094~1102
FALL = 8                     # B13 떨어지는 장(0장 = 매달림 시작 그림 — B7 72장을 110px 올린 것)
CLIPS = {
    "stand": ("B1_서있기", EVEN),
    "walk": ("B3_걷기", EVEN),     # 오른쪽 보는 제자리 걸음(두 걸음 = 팔 한 주기 30장, 반복은 SUB_LOOPS 18~48)
    "cross": ("B4_팔짱", EVEN),    # 대기(사용자 12-07 '가끔 팔짱 끼고 서 있기'): 0~18 끼기, 반복 24~42, 66~78 풀기, 78~ 서 있기
    "drag": ("B7_끌기", EVEN),     # 끌기('체념한 매달림'): 0~62 한 번 → 반복 64~84, 장마다 얼굴 자리 맞춤(face_shift)
    # 구석 앉기(사용자 12-07 '한쪽 무릎만 바닥, 다른 무릎 위로 같은 쪽 손 걸쳐 쉬기' — 기획이 다리 줄인 판): 0~44 앉기,
    # 앉은 뒤 머리가 48~94에 서서히 올라가 한 방향 반복은 안 맞음 → 48~68 왕복(SIT_PINGPONG). 몸 맨 아래는 영상에서 바닥에 붙여 둠.
    "crouch": ("B5_구석앉기", EVEN),
    # 일어나기(B6 — 0장 = B5 58장 무릎 앉기, 95장 = 서 있기): 0~44 일어남, 52~60 코트 털기, 72~ 서 있기.
    # 28~36장 발이 바닥에서 최대 약 12 영상 px 뜸 → 장마다 틈만큼 내림(floor_drops).
    "rise": ("B6_일어나기", EVEN),
    # 기본 동작(기획 12-07 B8~B13·B9-2 — 각 요청.md '## 검증'):
    "surprise": ("B8_놀람", range(0, 90, 2)),             # 90장(효과선 나온 원본 8~13장 뺀 판) — 한 번
    "pet": ("B9_쓰다듬기", EVEN),                         # pet_in 0~50 → 반복 50~88 → pet_out 88~94(♥200 아래 기본)
    "petwarm": ("B9-2_쓰다듬기_발그레", EVEN),            # 따뜻한 쓰다듬기(♥200 이상 — 연결은 사용자 결정 뒤): in 0~40 → 40~66 왕복 → out 66~94
    "alert": ("B11_알림말하기", EVEN),                    # 한 번
    "stretch": ("B12_기지개", range(0, 91, 2)),           # 91장(손이 화면 끝에 잘린 원본 53~57장 뺀 판) — 대기, 팔짱과 번갈아, 한 번
    "watch": ("B17_경계살피기", EVEN),   # 대기(기획 12-08 — 64~89장 입김은 기획이 지운 판, 결과_원본.mp4 아님) — 한 번
    "think": ("B18_생각잠김", EVEN),     # 대기(기획 12-08) — 한 번
    "neck": ("B61_목풀기", EVEN),        # 대기(기획 12-15 — 모든 호감도) — 한 번
    "ahem": ("B62_헛기침_자세", EVEN),   # 대기(기획 12-15 — 모든 호감도) — 한 번
    "joy": ("B69_기쁨_끄덕", range(0, 72, 2)),   # 기쁨(기획 12-23 — 미니게임 완료·보스 처치 때 한 번, 00·끝 = 서기, 대기 무작위 아님) — 72장(3초) 영상
    # ♥200 퀘스트 뒤에만 섞이는 대기 동작(기획 12-11 — 각 요청.md '3. 검증', brain BJORN_WARM_IDLE) — 한 번, 시작=끝=서 있기.
    # B16은 10~14장 움찔할 때 두 발이 약 22 영상 px 뜸 — 장마다 발 맞춤 없이 영상 그대로(한 상자·한 자리)
    "handwarm": ("B14_손난로_몰래", EVEN),
    "holdsneeze": ("B15_재채기_참기", EVEN),
    "breath": ("B16_입김_움츠리기", EVEN),
    "fall": ("B13_떨어지기착지", (FALL,)),                 # 놓았을 때 떨어지는 장 하나 — 끌기 얼굴 자리에 맞춤
    # 무릎 받음 → 서기 한 번 — 바닥 맞춤. 40장은 자리만 서 있기이고 몸은 64장 무렵까지 움직여(40 → 서 있기 0 이음 4.39 >
    # 서 있기 이웃 1.83 × 1.5), 가라앉은 68장까지(68 → 서 있기 0 = 1.71)
    "land": ("B13_떨어지기착지", range(16, 69, 2)),
}
CLIPS["legs"] = ("B72_책상다리_앉기", EVEN)   # 둘째 앉기(♥100 — 기획 12-30): 0~64 앉기, 66~94 왕복, 일어나기는 64~0 거꾸로
FLOORED = ("rise", "land")          # 장마다 몸 맨 아래를 바닥(서 있기 발 줄)에 붙이는 동작
FLOOR_Y = 1095               # 서 있기 몸 맨 아래 줄(영상 px — 알파 칸 3개 이상, STAND 1096은 상자 아래 끝)
# 동작 사이 이음(앞 동작 장 → 뒤 동작 첫 장)이 뒤 동작 이웃 짝수 장 차 중앙값의 JOIN_LIMIT배 안인지(같은 카메라 영상째 비교)
JOINS = {"crouch→rise": ("crouch", 58, "rise", 0), "rise→stand": ("rise", 94, "stand", 0), "land→stand": ("land", 68, "stand", 0)}
SIT_PINGPONG = (48, 68)      # 앉아 있기 왕복(베르타 R14 SIT_LOOP 왕복과 같은 방식)
RISE_FROM = 58               # 일어나기 B6 시작 그림 = B5 58장(비요른_영상시작_무릎앉기.png) — 앱은 왕복 중 이 장에서 넘어감
LOOPS = ("stand",)           # 끝 → 처음 반복
# 동작 안 반복 구간 [시작, 끝](짝수 — 끝 장 ≈ 시작 장, 앱은 시작~끝−2 반복) — 기획 12-07 요청.md 검증
# 걷기(QA 12-07 반려 — 0~94는 3.2주기라 94 → 0에서 팔이 뒤 끝을 두 번 찍음): 팔 흔들기 한 주기(원본 30장) 18~48 — 반복 이음
# 이웃 중앙값의 0.32배(후보 중 가장 작음: 12~72 두 주기 0.40, 0~94 0.72). 서기 → 걷기 첫 장 차는 0~18 어디서나 비슷(17~19).
SUB_LOOPS = {"cross": (24, 42), "drag": (64, 84), "pet": (50, 88), "walk": (18, 48)}
PINGPONGS = {"petwarm": (40, 66)}   # 왕복 반복(한 방향 이음 1.65배라 안 맞음 — 기획 12-07, B5 앉기와 같은 방식)
# 팔짱은 기획 (22, 42)가 빌드 기준(회색 합성 평균 차)으로 이음 1.81 / 이웃 0.94 = 1.93배라 가장 가까운 통과 구간 24~42(1.14배)
# 끌기 얼굴 맞춤(기획 12-07): B7은 깃이 당겨져 0~18 위로 떴다가 48부터 바닥 — 장마다 얼굴을 FACE_REF 장 얼굴 자리에 맞춰
# 위아래로 뜨고 내려오는 움직임을 없앰(잡힌 채 매달린 모양). 얼굴 틀 = FACE_REF 장의 눈썹~턱(영상 px x0, y0, x1, y1).
FACE_REF = 48
FACE_ALIGNED = ("drag", "fall")   # 장마다 얼굴을 B7 48장 얼굴 자리에(놓는 순간 끌기 → 떨어지기 얼굴이 그대로)
# 말하기(B10 — 몸 거의 고정, 입만): 입 다문 0장 몸에 작은 입·큰 입만 합성(베르타 R8과 같은 방식), 나머지는 장째
TALK = "B10_말하기"
TALK_BODY = 0
TALK_MOUTH = {"m1": 40, "m2": 48}       # 작은 입(이 살짝)·크게 벌린 입
TALK_PICK = {"mid": 16, "emph": 24, "emph2": 64, "end1": 88, "end2": 94}
MOUTH_BOX = (315, 410, 70, 55)          # (x, y, w, h) 영상 px — 0장 입 둘레
EYES_BOX = (280, 355, 160, 40)          # 얼굴 맞춤 기준(눈 줄)
FACE_BOX = (285, 330, 435, 450)
FACE_SEARCH = 140            # 얼굴 찾는 범위(틀 둘레, 영상 px) — 0~18 위로 최대 약 104
# 둘째 말하기(♥50 — 기획 12-30 B70): 한 손을 코트 주머니에. 몸 71장에 입·감은 눈만 합성(35장은 입이 두 줄로 겹쳐 안 씀)
TALK2 = "B70_말하기_둘째"
TALK2_BODY = 71
TALK2_MOUTH = {"m1": 57, "m2": 65, "emph": 43, "emph2": 57}
TALK2_BLINK = 51
TALK2_PICK = {"mid": 22, "end1": 84, "end2": 90}
MOUTH2_BOX = (308, 420, 74, 56)
BLINK2_BOX = (258, 352, 184, 56)
GRAB = (360.0, 470.0)        # 잡는 자리 = 털 깃 뒤쪽(머리 바로 아래 목 뒤, FACE_REF 장 영상 좌표)


SHORT = {"B69_기쁨_끄덕": 72}   # 96장보다 짧게 받은 영상(그 밖은 90장 미만이면 잘못 읽은 것)


def read_video(folder: str, name: str = "결과.mp4") -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(REQ / folder / name))
    out = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        out.append(frame)
    if len(out) < SHORT.get(folder, 90):
        raise SystemExit(f"{folder}: 장이 모자라요({len(out)})")
    return out


def _feet(image: np.ndarray) -> list[tuple[int, int, int, int]]:
    """발 줄의 덩어리(x0, x1, 아래, 넓이) — 영상 px."""
    y0, y1 = FLOOR_BAND
    strip = (image[y0:y1, :, 3] > 128).astype(np.uint8)
    n, _l, st, _c = cv2.connectedComponentsWithStats(strip)
    return [(int(st[i, 0]), int(st[i, 0] + st[i, 2]), y0 + int(st[i, 1] + st[i, 3]), int(st[i, 4]))
            for i in range(1, n) if st[i, 4] > 30]


def walk_step(frames: list[np.ndarray]) -> float:
    """디딘 발이 원본 장마다 뒤로 가는 양(영상 px, 양수) — 바닥에 닿은 큰 발 덩어리를 다음 장의 가장 가까운 덩어리와 이어 잰 중앙값."""
    moves = []
    for a, b in pairwise(frames):
        fa, fb = _feet(a), _feet(b)
        if not fa or not fb:
            continue
        pa = max(fa, key=lambda t: t[3])
        pb = min(fb, key=lambda t: abs(t[0] - pa[0]))
        if pa[2] >= STAND[1] - 2 and pb[2] >= STAND[1] - 2 and pa[3] > 800 and pb[3] > 800:
            moves.append(((pb[0] - pa[0]) + (pb[1] - pa[1])) / 2)
    return float(-np.median(moves))


def _grey(image: np.ndarray) -> np.ndarray:
    a = image[..., 3:4].astype(np.float32) / 255
    return cv2.cvtColor((image[..., :3].astype(np.float32) * a + 128 * (1 - a)).astype(np.uint8), cv2.COLOR_BGR2GRAY)


def face_shift(frames: list[np.ndarray], indices, ref: np.ndarray | None = None) -> dict[int, tuple[int, int]]:
    """장마다 얼굴을 ref(기본 이 영상 FACE_REF 장 — B7 48장) 얼굴 자리로 옮길 양(dx, dy 영상 px) — 얼굴 틀(FACE_BOX) 템플릿 맞춤."""
    x0, y0, x1, y1 = FACE_BOX
    tmpl = _grey(frames[FACE_REF] if ref is None else ref)[y0:y1, x0:x1]
    m = FACE_SEARCH
    out = {}
    for i in indices:
        g = _grey(frames[i])
        sx0, sy0 = max(0, x0 - m), max(0, y0 - m)
        region = g[sy0:y1 + m, sx0:x1 + m]
        _lo, _hi, _l, (fx, fy) = cv2.minMaxLoc(cv2.matchTemplate(region, tmpl, cv2.TM_CCOEFF_NORMED))
        out[i] = (x0 - (sx0 + fx), y0 - (sy0 + fy))
    return out


def floor_drops(frames: list[np.ndarray], indices) -> dict[int, float]:
    """장마다 내릴 양(영상 px) = 바닥 줄 − 몸 맨 아래(뜬 만큼, 0 이상)."""
    gaps = []
    for i in indices:
        rows = np.flatnonzero((frames[i][..., 3] > 128).sum(1) >= 3)
        gaps.append(max(0.0, float(FLOOR_Y - rows[-1])))
    gaps = np.array(gaps)
    # 이웃 중앙값으로 한 장 튐을 줄이되 그 장 틈보다 덜 내리진 않음(착지 18~20장처럼 한두 장만 뜬 곳도 바닥에)
    return {i: max(float(gaps[j]), float(np.median(gaps[max(0, j - 1):j + 2]))) for j, i in enumerate(indices)}


def floor_lifts(frames: list[np.ndarray], indices) -> dict[int, float]:
    """장마다 옮길 양(영상 px, 음수 = 올림) — 몸 맨 아래가 늘 바닥 줄에(책상다리로 앉으면 발끝이 서 있을 때보다 아래로 그려져 있음)."""
    return {i: float(FLOOR_Y - np.flatnonzero((frames[i][..., 3] > 128).sum(1) >= 3)[-1]) for i in indices}


def _diff(a: np.ndarray, b: np.ndarray) -> float:
    def grey(im):
        al = im[..., 3:4].astype(np.float32) / 255
        return im[..., :3].astype(np.float32) * al + 128 * (1 - al)
    return float(np.abs(grey(a) - grey(b)).mean())


def build(out=None) -> dict:
    dest = out or OUT
    dest.mkdir(parents=True, exist_ok=True)
    made: dict[str, np.ndarray] = {}
    anchors: dict[str, tuple[int, int]] = {}
    joins: dict[str, list[float]] = {}
    step = 0.0
    grab: list[float] = []
    faces: dict[str, list[int]] = {}
    keyed: dict[str, list[np.ndarray]] = {}
    cache: dict[str, list[np.ndarray]] = {}
    for prefix, (folder, indices) in CLIPS.items():
        if folder not in cache:
            cache[folder] = [key(f) for f in read_video(folder)]
        frames = cache[folder]
        assert max(indices) < len(frames), (prefix, len(frames))
        keyed[prefix] = frames
        if prefix in LOOPS:
            join, near = loop_join(frames, indices[0], indices[-1])
            assert join <= JOIN_LIMIT * near, f"{prefix} 반복 이음 {join:.2f} > 이웃 {near:.2f} × {JOIN_LIMIT}"
            joins[prefix] = [round(join, 2), round(near, 2)]
        if prefix in SUB_LOOPS:
            join, near = loop_join(frames, *SUB_LOOPS[prefix])
            assert join <= JOIN_LIMIT * near, f"{prefix} 반복 이음 {join:.2f} > 이웃 {near:.2f} × {JOIN_LIMIT}"
            joins[prefix] = [round(join, 2), round(near, 2)]
        if prefix == "walk":
            step = walk_step(frames)
        shift = face_shift(frames, indices, keyed["drag"][FACE_REF]) if prefix in FACE_ALIGNED else {}
        if prefix in FLOORED:
            shift = {i: (0, d) for i, d in floor_drops(frames, indices).items()}
        if prefix == "legs":
            shift = {i: (0, d) for i, d in floor_lifts(frames, indices).items()}
        box = union([frames[i] for i in indices])
        ax, ay = (-v for v in rel(STAND, box, K))
        for i in indices:
            dx, dy = shift.get(i, (0, 0))
            made[f"{prefix}_{i}"] = crop(frames[i], box, K)
            anchors[f"{prefix}_{i}"] = (round(ax + dx * K), round(ay + dy * K))
        if prefix == "drag":
            ref = anchors[f"drag_{FACE_REF}"]
            gx, gy = rel(GRAB, box, K)
            grab = [round(float(ref[0] + gx), 1), round(float(ref[1] + gy), 1)]
            faces = {str(i): list(v) for i, v in shift.items()}
    # 말하기 — 영상 크기에서 입 합성 뒤 B10 상자째(놓는 자리 서 있기 발)
    talk = [key(f) for f in read_video(TALK)]
    body = talk[TALK_BODY]
    pieces = {"base": body, "blink": body}
    pieces.update({k: mouth_on(body, talk[i], MOUTH_BOX, EYES_BOX) for k, i in TALK_MOUTH.items()})
    pieces.update({k: talk[i] for k, i in TALK_PICK.items()})
    tbox = union(pieces.values())
    tax, tay = (-v for v in rel(STAND, tbox, K))
    for k, image in pieces.items():
        made[f"talk_{k}_0"] = crop(image, tbox, K)
        anchors[f"talk_{k}_0"] = (round(tax), round(tay))
    pieces = second_talk([key(f) for f in read_video(TALK2)], TALK2_BODY, TALK2_MOUTH, TALK2_BLINK, TALK2_PICK,
                         (MOUTH2_BOX, EYES_BOX, BLINK2_BOX))
    tbox = union(pieces.values())
    tax, tay = (-v for v in rel(STAND, tbox, K))
    for k, image in pieces.items():
        made[f"talk_b_{k}_0"] = crop(image, tbox, K)
        anchors[f"talk_b_{k}_0"] = (round(tax), round(tay))
    for label, (pa, ia, pb, ib) in JOINS.items():
        frames = keyed[pb]
        near = float(np.median([_diff(frames[i], frames[i + 2]) for i in range(0, 94, 2)]))
        join = _diff(keyed[pa][ia], frames[ib])
        assert join <= JOIN_LIMIT * near, f"{label} 이음 {join:.2f} > 이웃 {near:.2f} × {JOIN_LIMIT}"
        joins[label] = [round(join, 2), round(near, 2)]
    half, up, below = 0.0, 0.0, 0.0
    for name, image in made.items():
        h, w = image.shape[:2]
        bx0, by0, bx1, by1 = bbox(image)
        ax, ay = anchors[name]
        half = max(half, abs(bx0 - w / 2 + ax), abs(bx1 - w / 2 + ax))
        up = max(up, h - by0 - ay)
        below = max(below, by1 - h + ay)
    for old in dest.glob("*.webp"):
        old.unlink()
    for name, image in sorted(made.items()):
        ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, WEBP_QUALITY])
        if not ok:
            raise SystemExit(f"{name} WebP로 못 바꿨어요")
        (dest / f"{name}.webp").write_bytes(data.tobytes())
    table = {n: list(v) for n, v in sorted(anchors.items())}
    (dest / "anchors.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    meta = {
        "standH": int(made["stand_0"].shape[0]),   # 서 있기 장 키(저장 px — 베르타와 같은 기준, 앱 줄임 기준)
        "frameStep": 2,
        "extent": [round(half, 1), round(up, 1)],
        "below": round(below, 1),
        "walk01": round(step * 2.4 * K, 1),   # 0.1초에 디딘 발이 뒤로 가는 저장 px(앱 걷기 빠르기 근거)
        "loopJoin": joins,                    # 확인용 — 동작별 [이음, 이웃 중앙값]
        "crossLoop": list(SUB_LOOPS["cross"]),   # 팔짱 대기 반복 구간 [시작, 끝]
        "walkLoop": list(SUB_LOOPS["walk"]),     # 걷기 반복 [시작, 끝](끝 ≈ 시작 — 앱은 시작~끝−2)
        "dragLoop": list(SUB_LOOPS["drag"]),     # 끌기 반복 구간(0~시작−2 한 번 뒤)
        "grab": grab,                         # 끌기 잡는 자리(발 기준 저장 px — 털 깃 뒤쪽)
        "petLoop": list(SUB_LOOPS["pet"]),    # 쓰다듬기 반복 [시작, 끝] — pet_in 0~시작, pet_out 끝~94
        "petWarmPingPong": list(PINGPONGS["petwarm"]),   # 따뜻한 쓰다듬기 왕복(♥200 연결은 사용자 결정 뒤)
        "fall": FALL,
        "sitLoop": list(SIT_PINGPONG),        # 구석 앉아 있기 왕복 [시작, 끝]
        "riseFrom": RISE_FROM,                # 일어나기(B6)로 넘어가는 앉은 장
        "dragFace": faces,                    # 확인용 — 끌기 장마다 얼굴 맞춤 옮김(영상 px)
    }
    (dest / "frames.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
    print("비요른", len(made), meta)
    return meta


if __name__ == "__main__":
    build()
