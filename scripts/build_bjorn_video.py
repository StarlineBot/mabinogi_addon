"""비요른 영상판 프레임(기획 12-07 — B1 서 있기·B3 걷기 통과, 빌드 준비용. 앱 노출은 나머지 동작이 온 뒤).

실행: uv run python -m scripts.build_bjorn_video  (지금은 앱 폴더에 넣지 않음 — 노출 때 OUT으로 빌드)
- 소스: docs/characters/assets/비요른/요청/<번호>_<동작>/결과.mp4 — 720×1280, 24fps 96장, 초록 배경(베르타와 같은 key).
  모든 영상이 같은 카메라(시작 그림 비요른_영상시작_정면 — 몸 상자 x 170~550·위 184·아래 1096)라 놓는 자리는 영상 좌표로 바로 계산.
- 장: 24fps → 12fps(짝수 장), 파일 이름은 원본 장 번호 그대로(베르타와 같음).
- 크기: 서 있기 키 약 912 영상 px → 저장 약 580(새캐릭터_SD.md — 사용자 12-04 비요른 약 580), K = STAND_H / 912.
- 놓는 자리(anchors.json): 장 상자 아래 가운데 → 서 있기 발(STAND) 기준 오프셋.
- 걷기 빠르기(frames.json walk01): 디딘 발(바닥에 닿은 큰 덩어리)이 원본 장마다 뒤로 가는 양(중앙값) × 2.4장(0.1초) × K
  = 0.1초에 저장 px — 앱 프로필은 베르타처럼 STARLINE_WALK_SPEED × walk01 / 19.2(Starline 같은 잼).
- 반복 이음(95 → 0 대신 짝수 94 → 0)이 이웃 짝수 장 차 중앙값의 JOIN_LIMIT배를 넘으면 빌드 멈춤(베르타와 같은 기준).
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
    union,
)
from scripts.build_outfit_frames import APP_ROOT, ASSETS

REQ = ASSETS / "비요른" / "요청"
OUT = APP_ROOT / "비요른"
EVEN = range(0, 96, 2)
STAND = (360.0, 1096.0)      # 서 있기 발(영상 좌표 — B1 0번 알파 상자 가운데·바닥)
VIDEO_H = 912                # B1 0번 알파 상자 키(위 184 ~ 아래 1096, 영상 px)
STAND_H = 580                # 저장 키(새캐릭터_SD.md — 사용자 12-04 '약 580')
K = STAND_H / VIDEO_H
FLOOR_BAND = (1080, 1104)    # 발 덩어리 찾는 줄(영상 px) — 걷기 발 1094~1102
CLIPS = {
    "stand": ("B1_서있기", EVEN),
    "walk": ("B3_걷기", EVEN),     # 오른쪽 보는 제자리 걸음(두 걸음 약 31장, 96장에 여섯 걸음, 95 → 0 이어짐)
}
LOOPS = ("stand", "walk")    # 끝 → 처음 반복


def read_video(folder: str, name: str = "결과.mp4") -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(REQ / folder / name))
    out = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        out.append(frame)
    if len(out) != 96:
        raise SystemExit(f"{folder}: 96장이 아니에요({len(out)})")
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


def build(out=None) -> dict:
    dest = out or OUT
    dest.mkdir(parents=True, exist_ok=True)
    made: dict[str, np.ndarray] = {}
    anchors: dict[str, tuple[int, int]] = {}
    joins: dict[str, list[float]] = {}
    step = 0.0
    for prefix, (folder, indices) in CLIPS.items():
        frames = [key(f) for f in read_video(folder)]
        if prefix in LOOPS:
            join, near = loop_join(frames, indices[0], indices[-1])
            assert join <= JOIN_LIMIT * near, f"{prefix} 반복 이음 {join:.2f} > 이웃 {near:.2f} × {JOIN_LIMIT}"
            joins[prefix] = [round(join, 2), round(near, 2)]
        if prefix == "walk":
            step = walk_step(frames)
        box = union([frames[i] for i in indices])
        ax, ay = (-v for v in rel(STAND, box, K))
        for i in indices:
            made[f"{prefix}_{i}"] = crop(frames[i], box, K)
            anchors[f"{prefix}_{i}"] = (round(ax), round(ay))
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
    }
    (dest / "frames.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
    print("비요른", len(made), meta)
    return meta


if __name__ == "__main__":
    build()
