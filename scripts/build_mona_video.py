"""모나 영상판 프레임(기획 12-27 — 공개). 비요른(build_bjorn_video)과 같은 방식.

실행: uv run python -m scripts.build_mona_video [옷 key …]   (없으면 기본 옷. 옷은 outfits/<key>/에 한 벌, 카드 card.png는 그대로)
- 옷(OUTFITS)은 기본 옷 영상에 옷만 바꾼 것 — 장 이름·놓는 자리·크기가 기본과 같고, 때가 다른 장(말하기·끌기)만 따로 고름.
- 소스: docs/characters/assets/모나/요청/<번호>_<동작>/결과.mp4 — 720×1280, 24fps, 순초록(받은원본*.mp4는 쓰지 않음). 모두 같은 카메라.
- 장: 24fps → 12fps(짝수 장), 파일 이름 = 원본 장 번호. 한 바퀴가 홀수 장인 반복(걷기 29장·쓰다듬기 44~54)은 두 바퀴를 돌며 홀수 장까지
  씀(0·2…28·1·3…27 — 장 사이가 늘 2장이라 이음에서도 빠르기가 같음).
- 크기: 서 있기 키 702 영상 px → 저장 380(기획 12-15 확정 — 다래 408·아리아 392와 같은 자).
- 놓는 자리(anchors.json): 장 상자 아래 가운데 → 서 있기 발(STAND) 기준.
- 끌기(MO9)는 영상에서 약 88px 떠 있음 → 정수리를 서 있기 높이로 내림(잡는 순간 위로 튀지 않게, 사용자 11-30 규칙).
- headTop: 떨어지는 장은 양갈래가 머리 위로 솟아 맨 윗 줄이 정수리가 아님 → 끌기·떨어지기 장의 정수리 줄을 적어 앱이 그걸로 맞춤.
- leanRight: 기대기(MO11·MO12)에서 발부터 오른쪽 끝까지(저장 px) — 앱이 이만큼 화면 끝에서 띄워 세움(머리카락이 안 잘리고 끝에 닿음).
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field

import cv2
import numpy as np

from scripts import build_bjorn_video as bjorn
from scripts.build_berta_video import JOIN_LIMIT, WEBP_QUALITY, bbox, crop, key, rel, union
from scripts.build_dare_video import mouth_on
from scripts.build_outfit_frames import APP_ROOT, ASSETS

REQ = ASSETS / "모나" / "요청"
OUT = APP_ROOT / "모나"
EVEN = range(0, 96, 2)
STAND = (360.0, 1100.0)      # 서 있기 발(MO1 0번 알파 상자 x 106~614 가운데·바닥)
VIDEO_H = 702                # MO1 0번 알파 상자 키(398~1100)
STAND_H = 380
K = STAND_H / VIDEO_H
FALL = 14                    # 떨어지는 장(양갈래가 위로 솟음 — 착지 18번과 이어짐)
WALK_N = 29                  # 걷기 한 주기(기획이 자름)
PET_LOOP = (44, 54)          # 떨며 참기(55 ≈ 44)


def laps(start: int, end: int) -> tuple[int, ...]:
    """홀수 장짜리 한 바퀴(start~end)를 2장 간격으로 두 바퀴."""
    return (*range(start, end + 1, 2), *range(start + 1, end + 1, 2))


def swap(ids, table: dict[int, int]) -> tuple[int, ...]:
    """흠 있는 장만 바로 옆 장으로."""
    return tuple(table.get(i, i) for i in ids)


CLIPS = {
    "stand": ("MO1_서있기", EVEN),
    "walk": ("MO3_걷기", laps(0, WALK_N - 1)),
    "surprise": ("MO7_딱콩", (6, 8, *range(16, 88, 2))),   # 6 = 맞는 장(앞은 멀쩡히 서 있음), 10~14·88~ = 다시 멀쩡한 얼굴
    "pet": ("MO8_쓰다듬기", (*range(0, 44, 2), *laps(*PET_LOOP), *range(56, 96, 2))),
    "drag": ("MO9_끌기", range(0, 85, 2)),            # 84 → 0은 한 장 차(이음 2.85 < 이웃 5.67)
    "fall": ("MO10_착지", (FALL,)),
    "land": ("MO10_착지", range(18, 90, 2)),          # 88 → 서 있기 0 이음 1.54(가장 가까움)
    "crouch": ("MO13_게임시작", EVEN),
    "game": ("MO14_게임하기", range(4, 90, 2)),       # 90 → 4 이음 0.80(가장 가까운 짝수)
    "rise": ("MO15_일어나기", EVEN),
    "lean": ("MO11_기대기", EVEN),                    # 0~70 기대기, 70~94 왕복
    "leave": ("MO12_떠나기", EVEN),
    "hips": ("MO16_허리손", EVEN),
    "stretch": ("MO17_기지개1", EVEN),
    "caught": ("MO18_기지개2", EVEN),
    "snack": ("MO19_과자", EVEN),
    "joy": ("MO20_기쁨", EVEN),
    "boo": ("MO21_야유", EVEN),
    "droop": ("MO22_늘어짐", EVEN),                   # 끌기 두 번째 — 0~34 한 번, 36~94 왕복
    "cheer": ("MO23_거꾸로응원", swap(EVEN, {16: 15, 72: 71})),   # 16 = 깃발 꺼내는 손이 떨어져 보임, 72 = 깃발 끝이 영상 밖
    "mimic": ("MO24_네흉내", swap(EVEN, {72: 73})),              # 72 = 내리는 두 손이 뭉개짐
}
CLIPS["tease_snack"] = ("MO25_과자메롱", range(0, 192, 2))   # 줄 듯 말 듯 → 메롱 → 자기가 먹음(♥175, 다른 영상의 두 배 길이)
CLIPS["wobble"] = ("MO26_착지비틀", range(0, 89, 2))   # 바둥바둥하다 놓은 착지 — 한 발로 통통, 비틀비틀(62부터 두 발)
WIDER = {"wobble": 192}      # 양옆을 이만큼 넓힌 영상(가로 1104) — 서 있는 자리 x도 그만큼 오른쪽
SPLIT = {"wobble": 62}       # 이 장부터는 상자를 따로(서 있는 부분) — 통통 튄 높이까지 한 상자면 말풍선이 머리에서 뜸
HELD = ("drag", "droop")     # 매달린 그림 — 정수리를 서 있기 높이로 내림
FRAMES = {"MO3_걷기": WALK_N, "MO9_끌기": 85, "MO26_착지비틀": 89, "MO25_과자메롱": 192}         # 나머지는 96장
# 반복 이음(끝 장 → 첫 장) — 이웃(2장 차) 중앙값의 JOIN_LIMIT배 안이어야 함
LOOPS = {"stand": (94, 0), "walk": (WALK_N - 1, 0), "pet": (PET_LOOP[1] + 1, PET_LOOP[0]), "drag": (84, 0), "game": (90, 4)}
# 동작 사이 이음(앞 장 → 뒤 장) — 두 영상 중 큰 이웃 중앙값의 JOIN_LIMIT배 안(게임하기는 거의 멈춰 있음)
JOINS = {"crouch→game": ("crouch", 94, "game", 4), "game→rise": ("game", 4, "rise", 0), "rise→stand": ("rise", 94, "stand", 0),
         "lean→leave": ("lean", 94, "leave", 0), "leave→stand": ("leave", 94, "stand", 0), "land→stand": ("land", 88, "stand", 0),
         "wobble→stand": ("wobble", 88, "stand", 0), "boo→stand": ("boo", 94, "stand", 0), "cheer→stand": ("cheer", 94, "stand", 0), "tease_snack→stand": ("tease_snack", 190, "stand", 0), "mimic→stand": ("mimic", 94, "stand", 0)}
LEAN_LOOP = (70, 94)
# 말하기 세 벌 — 입 다문 몸(base)에 입만 합성(손·머리가 거의 안 움직이는 이웃 장끼리 골라 손과 겹치지 않음), 나머지는 장째
TALKS = {
    "a": ("MO4_말하기1", 39, {"m1": 40, "m2": 43}, {"mid": 12, "emph": 46, "emph2": 44, "end1": 60, "end2": 68}, (332, 626, 60, 46)),
    "b": ("MO5_말하기2", 40, {"m1": 41, "m2": 45}, {"mid": 12, "emph": 60, "emph2": 57, "end1": 76, "end2": 84}, (328, 618, 74, 54)),
    "c": ("MO6_말하기3", 48, {"m1": 54, "m2": 51}, {"mid": 12, "emph": 44, "emph2": 42, "end1": 68, "end2": 76}, (330, 618, 84, 56)),
}


@dataclass(frozen=True)
class Outfit:
    folder: dict                                  # 기본 폴더 이름 → 이 옷 영상(REQ 기준)
    frames: dict = field(default_factory=dict)    # 장 수가 기본과 다른 영상
    talks: dict = field(default_factory=dict)     # 말하기 장(기본과 말하는 때가 다름)
    source: dict = field(default_factory=dict)    # 동작 → {장 이름 번호: 영상 장 번호} (기본과 장 수가 다른 동작)
    lower: dict = field(default_factory=dict)     # 동작 → (내릴 줄 수, 위 끝, 아래 끝): 앞뒤 동작과 키가 다른 영상 맞춤(sink)


def _hoodie_folder(name: str) -> str:
    number, _, action = name.partition("_")
    n = int(number[2:])
    own = {1: "MO27_후드티_서있기/결과.mp4", 3: "MO28_후드티_걷기/결과.mp4"}
    return own.get(n, f"MO31_후드티_동작/결과/{n:02d}_{action}.mp4")


OUTFITS = {
    # 후드티와 레깅스(♥200, 기획 12-29) — 장 번호는 docs/characters/assets/모나/요청/MO31_후드티_동작/요청.md '결과'
    "hoodie": Outfit(
        folder={name: _hoodie_folder(name) for name in {*(v[0] for v in CLIPS.values()), *(v[0] for v in TALKS.values())}},
        frames={"MO9_끌기": 84},
        talks={
            "a": ("MO4_말하기1", 50, {"m1": 48, "m2": 52}, {"mid": 20, "emph": 46, "emph2": 44, "end1": 62, "end2": 74}, (332, 626, 60, 46)),
            "b": ("MO5_말하기2", 40, {"m1": 41, "m2": 45}, {"mid": 14, "emph": 60, "emph2": 57, "end1": 76, "end2": 84}, (328, 618, 74, 54)),
            "c": ("MO6_말하기3", 38, {"m1": 39, "m2": 41}, {"mid": 12, "emph": 44, "emph2": 42, "end1": 68, "end2": 76}, (330, 618, 84, 56)),
        },
        # 끌기 한 바퀴가 84장(기본 85) — 이름 43개를 그대로 쓰도록 가운데 한 번만 1장 건너뜀(기본도 끝 → 처음이 1장 차), 멈칫하는 장 없음
        source={"drag": {i: i if i <= 42 else i - 1 for i in range(0, 85, 2)}},
        # 게임하기만 몸통이 20줄 길게 나와 앉기·일어나기와 이어질 때 머리가 튐(이음 10.1 → 2.9)
        lower={"game": (20, 950, 1060)}),
}
EYES_BOX = (290, 565, 150, 40)   # 얼굴 맞춤 기준(눈 줄)
GRAB = (360.0, 660.0)            # 잡는 자리 = 목 뒤(서 있기 영상 좌표 — 끌기는 이 높이로 내려 맞춤)
ICON = (222, 402, 276)            # 미니게임 얼굴 아이콘(짝 맞추기) — 서 있기 0번의 얼굴 정사각형(왼쪽·위·변)
CROWN_X = (340, 381)             # 정수리 찾는 칸(머리핀·양갈래를 피한 가운데)


def read_video(folder: str, outfit: Outfit | None = None) -> list[np.ndarray]:
    where = outfit.folder[folder] if outfit else f"{folder}/결과.mp4"
    want = (outfit.frames if outfit else {}).get(folder, FRAMES.get(folder, 96))
    cap = cv2.VideoCapture(str(REQ / where))
    out = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        out.append(frame)
    if len(out) != want:
        raise SystemExit(f"{where}: 장 수가 달라요({len(out)})")
    return out


def sink(image: np.ndarray, down: int, top: int, bottom: int) -> np.ndarray:
    """top 위(머리·몸통)를 down줄 그대로 내리고 top~bottom에서 줄어든 만큼 흡수 — bottom 아래(발)는 그대로."""
    h, w = image.shape[:2]
    y = np.arange(h, dtype=np.float32)
    squeezed = top + (y - top - down) * (bottom - top) / (bottom - top - down)
    rows = np.where(y < top + down, y - down, np.where(y < bottom, squeezed, y)).astype(np.float32)
    columns = np.tile(np.arange(w, dtype=np.float32), (h, 1))
    return cv2.remap(image, columns, np.repeat(rows[:, None], w, 1), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)


def crown(image: np.ndarray) -> int:
    """정수리 줄(영상 px) — 얼굴 가운데 칸의 가장 윗줄. 양갈래·머리핀이 더 높아도 안 걸림."""
    rows = np.flatnonzero((image[:, CROWN_X[0]:CROWN_X[1], 3] > 128).sum(1) >= 20)
    return int(rows[0])


def walk_step(frames: list[np.ndarray]) -> float:
    return bjorn.walk_step([*frames, frames[0]])


def build(out=None, key_name: str = "") -> dict:
    outfit = OUTFITS[key_name] if key_name else None
    dest = out or (OUT / "outfits" / key_name if key_name else OUT)
    dest.mkdir(parents=True, exist_ok=True)
    made: dict[str, np.ndarray] = {}
    anchors: dict[str, tuple[int, int]] = {}
    joins: dict[str, list[float]] = {}
    head_top: dict[str, float] = {}
    near: dict[str, float] = {}
    kept: dict[tuple[str, int], np.ndarray] = {}
    wanted = {(p, i) for pa, ia, pb, ib in JOINS.values() for p, i in ((pa, ia), (pb, ib))}
    lean_right, step, stand_crown, grab = 0.0, 0.0, 0, []
    for prefix, (folder, indices) in CLIPS.items():   # 영상 하나씩만 메모리에(한 영상 약 350MB)
        frames = [key(f) for f in read_video(folder, outfit)]
        source = outfit.source.get(prefix, {}) if outfit else {}
        if source:   # 이름 번호 자리에 그 장을 놓음(사이 홀수 자리는 안 쓰임)
            frames = [frames[source.get(i, source.get(i - 1, 0))] for i in range(max(source) + 1)]
        if outfit and prefix in outfit.lower:
            frames = [sink(f, *outfit.lower[prefix]) for f in frames]
        near[prefix] = float(np.median([bjorn._diff(frames[i], frames[i + 2]) for i in range(0, len(frames) - 2, 2)]))
        side = WIDER.get(prefix, 0)
        kept.update({(p, i): frames[i][:, side:frames[i].shape[1] - side] for p, i in wanted if p == prefix})
        if prefix in LOOPS:
            a, b = LOOPS[prefix]
            join = bjorn._diff(frames[a], frames[b])
            assert join <= JOIN_LIMIT * near[prefix], f"{prefix} 반복 이음 {join:.2f} > 이웃 {near[prefix]:.2f} × {JOIN_LIMIT}"
            joins[prefix] = [round(join, 2), round(near[prefix], 2)]
        if prefix == "stand":
            stand_crown = crown(frames[0])
            if out is None and outfit is None:
                x, y, size = ICON
                icon = cv2.resize(frames[0][y:y + size, x:x + size], (160, 160), interpolation=cv2.INTER_AREA)
                (APP_ROOT.parent / "minigame" / "모나.png").write_bytes(cv2.imencode(".png", icon)[1].tobytes())
        if prefix == "walk":
            step = walk_step(frames)
        down = stand_crown - round(float(np.median([crown(f) for f in frames]))) if prefix in HELD else 0
        cut = SPLIT.get(prefix, 10 ** 6)
        boxes = {late: union([frames[i] for i in indices if (i >= cut) == late]) for late in {i >= cut for i in indices}}
        for i in indices:
            box = boxes[i >= cut]
            ax, ay = (-v for v in rel((STAND[0] + side, STAND[1]), box, K))
            name = f"{prefix}_{i}"
            made[name] = crop(frames[i], box, K)
            anchors[name] = (round(ax), round(ay + down * K))
            if prefix in (*HELD, "fall"):
                head_top[name] = round(float((crown(frames[i]) - box[1]) * K), 1)
        if prefix == "drag":
            gx, gy = rel(GRAB, (STAND[0], 0, STAND[0], STAND[1]), K)
            grab = [round(float(gx), 1), round(float(gy), 1)]
        if prefix in ("lean", "leave"):
            lean_right = max(lean_right, max(bbox(frames[i])[2] for i in indices) - STAND[0])
    for label, (pa, ia, pb, ib) in JOINS.items():
        join, base = bjorn._diff(kept[pa, ia], kept[pb, ib]), max(near[pa], near[pb])
        assert join <= JOIN_LIMIT * base, f"{label} 이음 {join:.2f} > 이웃 {base:.2f} × {JOIN_LIMIT}"
        joins[label] = [round(join, 2), round(base, 2)]
    for letter, (folder, body_i, mouths, picks, mouth_box) in (outfit.talks if outfit else TALKS).items():
        frames = [key(f) for f in read_video(folder, outfit)]
        body = frames[body_i]
        pieces = {"base": body, "blink": body}
        pieces.update({k: mouth_on(body, frames[i], mouth_box, EYES_BOX) for k, i in mouths.items()})
        pieces.update({k: frames[i] for k, i in picks.items()})
        box = union(pieces.values())
        ax, ay = (-v for v in rel(STAND, box, K))
        for k, image in pieces.items():
            made[f"talk_{letter}_{k}_0"] = crop(image, box, K)
            anchors[f"talk_{letter}_{k}_0"] = (round(ax), round(ay))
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
        "standH": int(made["stand_0"].shape[0]),
        "frameStep": 2,
        "extent": [round(half, 1), round(up, 1)],
        "below": round(below, 1),
        "walk01": round(step * 2.4 * K, 1),   # 0.1초에 디딘 발이 뒤로 가는 저장 px(앱 걷기 빠르기 근거)
        "loopJoin": joins,                    # 확인용 — [이음, 이웃 중앙값]
        "grab": grab,                         # 끌기 잡는 자리(발 기준 저장 px — 목 뒤)
        "headTop": head_top,                  # 정수리 줄(장 위에서 저장 px)
        "leanRight": round(lean_right * K, 1),
    }
    (dest / "frames.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
    print("모나", key_name, len(made), meta)
    return meta


if __name__ == "__main__":
    for name in sys.argv[1:] or [""]:
        build(key_name=name)
