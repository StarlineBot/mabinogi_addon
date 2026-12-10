"""이안 영상판 프레임(기획 11-29 — docs/status.md 이안 '이안 영상 전부 받음').

실행: uv run python -m scripts.build_ian_video
- 소스: docs/characters/assets/이안/영상/원본크기/ — Starline·다래·레나·아리아와 같은 원본 px 체계(서 있기 그림 키 504 = Starline × 0.975,
  키 맞춤 1차 그대로 — 사용자 11-28), 0.1초 간격, 동작 폴더마다 30장이 같은 상자(둘레 투명 여백) — 상자째 놓음.
- 그림은 원본 그대로(WebP 화질 90, 말하기 장만 무손실). 말하기는 시계 든 채 입 다문 11번 몸에 작은 입(12번)·큰 입(10번)만.
- 걷기는 오른쪽 보는 옆모습(다른 넷과 같음 — 왼쪽으로 갈 때 창이 뒤집음, QA 11-29 얼굴 방향 확인).
- 착장(넥타이 조끼·길드 정복) 그림·card.png·frame.png·frame.json·lines.json은 그대로, 예전 기본 옷 PNG는 지움.
"""
from __future__ import annotations

import json

import cv2
import numpy as np

from scripts.build_dare_frames import imread
from scripts.build_dare_video import foot, mouth_on
from scripts.build_outfit_frames import APP_ROOT, ASSETS

SRC = ASSETS / "이안" / "영상" / "원본크기"
OUT = APP_ROOT / "이안"
KEEP = {"card.png", "frame.png", "frame.json", "lines.json"}
WEBP_QUALITY = 90
# 앱 이름 앞부분 → (소스 폴더, 쓸 장 번호, 기준 장 — 그 장 발을 서 있기 발 자리에)
FOLDERS = {
    "walk": ("I2_걷기", range(10, 22), None),         # 오른쪽 보는 옆걸음 10~21 반복
    "watch": ("I3_시계보기", range(30), 0),
    "alert": ("I5_알림말하기", range(30), 0),          # 시계 보며 알림
    "pet": ("I6_쓰다듬기", range(30), 0),
    "drag": ("I13_끌기다시", range(39), 0),            # 새 끌기(11-30, 40장): 0~21 목덜미 잡혀 들림 한 번 → 22~38 다리만 대롱 반복
    "land": ("I14_착지다시", range(9, 40), 39),        # 새 착지(11-30, 40장): 9 = 꼿꼿이 떨어지는 장(0~8 안 씀), 10~39 두 발 착지→섬
    "crouch": ("I9_구석앉기", range(30), 0),           # 0~22 앉기, 23~29 앉아 있기 왕복
    "rise": ("I10_구석에서일어나기", range(30), 29),
    "motion_tidy": ("I11_옷매무새", range(30), 0),
    "motion_tea": ("I12_차마시기", range(30), 0),
    # 서 있기 대기(기획 12-08 — 40장 0.1초, 00·39 = 서기, 영상판 착장도 같은 이름·같은 상자)
    "memo": ("I28_수첩", range(40), 0),
    "papers": ("I29_서류정리", range(40), 0),       # 끝 장 몸이 살짝 돌아 있음(겹침 0.94 — 기획 12-08)
    "yawn": ("I30_하품참기", range(40), 0),
}
TALK = "I4_말하기"
TALK_ANCHOR = 0
TALK_BODY = 11                  # 시계 든 채 입 다문 장 = talk_base(몸)
TALK_MOUTH = {"m1": 12, "m2": 10}   # 작은 입·큰 입
TALK_PICK = {"mid": 6, "emph": 15, "emph2": 17, "end1": 22, "end2": 24}
MOUTH_BOX = (118, 188, 38, 26)  # (x, y, w, h) 11번 입 둘레(저장 px)
EYES_BOX = (85, 158, 90, 26)
DRAW_SCALE: dict = {}


def _src(folder: str, index: int, src=None) -> np.ndarray:
    image = imread((src or SRC) / folder / f"{index:02d}.png", cv2.IMREAD_UNCHANGED)
    if image is None:
        raise SystemExit(f"{folder}/{index:02d}.png가 없어요")
    return image


def _talk_table(src) -> tuple[int, dict]:
    """(몸 장, 입 합성 장) — 착장 원본이 기본 옷과 다른 장만 바꿈(TALK_OVERRIDE, 레나 연구실과 같은 방식)."""
    over = TALK_OVERRIDE.get(src, {})
    return over.get("body", TALK_BODY), {k: over.get(k, v) for k, v in TALK_MOUTH.items()}


def frames(src=None) -> dict[str, np.ndarray]:
    src = src or SRC
    out: dict[str, np.ndarray] = {f"stand_{i}": imread(src / f"stand_{i:02d}.png", cv2.IMREAD_UNCHANGED) for i in range(30)}
    for prefix, (folder, indices, _ref) in FOLDERS.items():
        out.update({f"{prefix}_{i}": _src(folder, i, src) for i in indices})
    body_i, mouth = _talk_table(src)
    body = _src(TALK, body_i, src)
    out["talk_base_0"] = body
    out["talk_blink_0"] = body   # 말하며 깜빡이는 장 없음 — base 그대로(Starline·다래와 같음)
    for key, index in mouth.items():
        out[f"talk_{key}_0"] = mouth_on(body, _src(TALK, index, src), MOUTH_BOX, EYES_BOX)
    picks = {k: TALK_OVERRIDE.get(src, {}).get(k, v) for k, v in TALK_PICK.items()}
    out.update({f"talk_{key}_0": _src(TALK, index, src) for key, index in picks.items()})
    missing = [n for n, im in out.items() if im is None]
    if missing:
        raise SystemExit(f"소스가 없어요: {missing}")
    return out


def anchors(made: dict[str, np.ndarray], src=None) -> dict[str, tuple[int, int]]:
    """장 이름 → 놓는 오프셋(저장 px)."""
    sy, sx = foot(made["stand_0"])

    def to_stand(image: np.ndarray) -> tuple[int, int]:
        fy, fx = foot(image)
        return round(sx - fx), round(fy - sy)

    by_prefix: dict[str, tuple[int, int]] = {}
    for prefix, (folder, indices, ref) in FOLDERS.items():
        if isinstance(ref, int):
            by_prefix[prefix] = to_stand(_src(folder, ref, src))
        elif ref is None:   # 걷기: 기준 장 없음 — 발 평균을 서 있기 발 자리에
            feet = [foot(_src(folder, i, src)) for i in indices]
            fy, fx = float(np.mean([f[0] for f in feet])), float(np.mean([f[1] for f in feet]))
            by_prefix[prefix] = (round(sx - fx), round(fy - sy))
    talk = to_stand(_src(TALK, TALK_ANCHOR, src))
    out: dict[str, tuple[int, int]] = {}
    for name in made:
        prefix = name.rsplit("_", 1)[0]
        if prefix.startswith("talk_"):
            out[name] = talk
        elif prefix in by_prefix:
            out[name] = by_prefix[prefix]
    return out


# 착지 끝 자세가 그 옷 서기와 다른 옷(12-10 QA 반려 — 길드 고위 정복: 착지 끝 코트 폭 219·팔 붙임 vs 서기 234·장갑 벌림, 윗몸 +5.8 저장 px)
# → 착지 오프셋을 윗몸 기준으로(끝 장 윗몸 = 서기), 끝 LAND_BLEND[원본]장을 착지 → 서기 첫 장으로 서서히 겹쳐 바꿈(끝 장 = 서기 그대로).
LAND_BLEND: dict = {}
BLEND_PAD = 12   # 겹친 장 둘레 여백(저장 px) — 착지 장이 서기 틀 밖으로 나가도 잘리지 않게


def _blend(land: np.ndarray, anchor: tuple[int, int], stand: np.ndarray, t: float) -> tuple[np.ndarray, tuple[int, int]]:
    """land(anchor 자리)와 stand(0, 0 자리)를 앱이 그리는 자리대로 한 판에 놓고 t(0 → land, 1 → stand)로 겹침(곱한 알파).
    돌려주는 (그림, 오프셋)을 앱에 놓으면 서기 발 자리 그대로."""
    ax, ay = anchor
    hs, ws = stand.shape[:2]
    hl, wl = land.shape[:2]
    pad = BLEND_PAD + max(abs(ax), abs(ay))
    h, w = max(hs, hl) + 2 * pad, max(ws, wl) + 2 * pad
    w += w % 2
    canvas = np.zeros((2, h, w, 4), np.float32)
    for k, (im, (dx, dy)) in enumerate(((land, (ax, ay)), (stand, (0, 0)))):
        y0, x0 = h - pad - im.shape[0] + dy, w // 2 - im.shape[1] // 2 + dx
        canvas[k, y0:y0 + im.shape[0], x0:x0 + im.shape[1]] = im.astype(np.float32)
    a = canvas[..., 3:4] / 255.0
    alpha = a[0] * (1 - t) + a[1] * t
    rgb = canvas[0, ..., :3] * a[0] * (1 - t) + canvas[1, ..., :3] * a[1] * t
    rgb = np.where(alpha > 0, rgb / np.maximum(alpha, 1e-6), 0)
    out = np.dstack([rgb, alpha * 255]).clip(0, 255).astype(np.uint8)
    return out, (0, pad)


def land_fix(made: dict[str, np.ndarray], table: dict[str, tuple[int, int]], src) -> dict[str, tuple[int, int]]:
    """LAND_BLEND 옷: 착지 오프셋 가로를 끝 장 윗몸 기준으로 고치고, 끝 n장을 서기 첫 장으로 겹쳐 바꿈(made를 고침)."""
    n = LAND_BLEND.get(src, 0)
    if not n:
        return {}
    from scripts.build_dare_video import body_dx
    stand = made["stand_0"]
    names = sorted((k for k in made if k.rsplit("_", 1)[0] == "land"), key=lambda k: int(k.rsplit("_", 1)[1]))
    x0, y0 = table[names[-1]]
    x = round(x0 - body_dx(made[names[-1]], (x0, y0), stand))
    out = {k: (x, y0) for k in names}
    for i, k in enumerate(names[-n:]):
        made[k], out[k] = _blend(made[k], (x, y0), stand, (i + 1) / n)
    return out


def build(src=None, out=None, keep=KEEP, label: str = "이안") -> None:
    """src(원본크기 폴더) → out(앱 폴더). 기본 옷: build(), 착장: build(<착장 원본크기>, <outfits/key>, {"card.png"})."""
    src, dest = src or SRC, out or OUT
    made = frames(src)
    fixed = land_fix(made, anchors(made, src), src)
    for old in [*dest.glob("*.png"), *dest.glob("*.webp")]:
        if old.name not in keep:
            old.unlink()
    for name, image in sorted(made.items()):
        quality = 101 if name.startswith("talk_") else WEBP_QUALITY   # 말하기는 무손실(입만 바뀌는 장끼리 몸 픽셀 같게)
        ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, quality])
        if not ok:
            raise SystemExit(f"{name} WebP로 못 바꿨어요")
        (dest / f"{name}.webp").write_bytes(data.tobytes())
    table = {name: list(v) for name, v in sorted({**anchors(made, src), **fixed}.items()) if v != (0, 0)}
    (dest / "anchors.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    stand_h = int(made["stand_0"].shape[0])
    meta = {"standH": stand_h, **({"drawScale": DRAW_SCALE} if DRAW_SCALE else {})}
    (dest / "frames.json").write_text(json.dumps(meta) + "\n", encoding="utf-8")
    from mabinogi_addon.character import brain
    from scripts.drag_steady import steady
    steady(dest, brain.IAN)   # 잡을 때 위로 튀지 않게(사용자 11-30) — 끌기 장 세로값만
    print(label, len(made), "anchors", sorted({tuple(v) for v in table.values()}))


# 착장 '넥타이 조끼'(기획 12-03 — 기본 옷 영상의 옷만 바꾼 원본크기, 기본 옷과 같은 폴더 구조·틀·장 쓰임·말하기 규칙)
VEST_SRC = ASSETS / "이안" / "의상" / "넥타이 조끼" / "원본크기"
# 착장 원본에서 기본 옷과 다른 말하기 장 — 넥타이 조끼: 12번이 입을 다물어 작은 입은 동그랗게 벌린 19번
TALK_OVERRIDE: dict = {}
VEST_OUT = OUT / "outfits" / "vest_tie"

TALK_OVERRIDE[VEST_SRC] = {"m1": 19}
# 착장 '길드 고위 정복'(♥150, 기획 12-10 I45 — 넥타이 조끼와 같은 폴더 구성·상자·배율·틀). 말하기 영상은 입 여는 때가 14~23으로 밀림:
# 기본 m1 12·m2 10은 입 다묾 → 작은 입 16·큰 입 18, 말 끝 end1 22는 입 벌림 → 입 다문 24·end2 25(팔 내린 서기 자세)
GUILD_SRC = ASSETS / "이안" / "의상" / "길드 고위 정복" / "원본크기"
GUILD_OUT = OUT / "outfits" / "guild_uniform"
TALK_OVERRIDE[GUILD_SRC] = {"m1": 16, "m2": 18, "end1": 24, "end2": 25}
LAND_BLEND[GUILD_SRC] = 6   # land_34~39(0.6초) 착지 → 서기 첫 장


def main() -> None:
    build()
    build(VEST_SRC, VEST_OUT, {"card.png"}, label="이안 넥타이 조끼")
    build(GUILD_SRC, GUILD_OUT, {"card.png"}, label="이안 길드 고위 정복")


if __name__ == "__main__":
    main()
