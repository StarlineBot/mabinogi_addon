"""시엘 영상판 프레임(기획 12-01 — docs/status.md 시엘 '원본크기', 사용자 11-30 'SD만 나오면 바로 공개').

실행: uv run python -m scripts.build_ciel_video
- 소스: docs/characters/assets/시엘/영상/원본크기/ — 이안·아리아와 같은 원본 px 체계(서 있기 그림 키 450, 상자 463 — 둘레 10px 투명),
  Flow 24fps → 10fps 40장(i×2.4), 동작 폴더마다 40장이 같은 상자 — 상자째 놓음(다래·레나·아리아·이안과 같은 규칙).
- 그림은 원본 그대로(WebP 화질 90, 말하기 장만 무손실). 말하기는 손을 가슴에 얹고 입 다문 0번 몸에 작은 입(12번)·큰 입(5번)만.
- 걷기는 오른쪽 보는 옆모습(다른 다섯과 같음 — 왼쪽으로 갈 때 창이 뒤집음).
- 놓는 자리(anchors.json): 기준 장 발 = 서 있기 발. 끌기는 drag_steady로 머리끝을 서 있기 높이에.
- card.png는 그대로(기획 11-30 상반신 카드).
"""
from __future__ import annotations

import json

import cv2
import numpy as np

from scripts.build_dare_frames import imread
from scripts.build_dare_video import foot, mouth_on
from scripts.build_outfit_frames import APP_ROOT, ASSETS
from scripts.frame_below import add_below

SRC = ASSETS / "시엘" / "영상" / "원본크기"
OUT = APP_ROOT / "시엘"
KEEP = {"card.png", "frame.png", "frame.json", "lines.json"}
WEBP_QUALITY = 90
# 앱 이름 앞부분 → (소스 폴더, 쓸 장 번호, 기준 장 — 그 장 발을 서 있기 발 자리에)
FOLDERS = {
    "walk": ("C4_걷기", range(32), None),               # 오른쪽 보는 옆걸음 0~31 반복(31→0 차 5.0 < 이웃 27.3)
    "surprise": ("C5_놀람", range(40), 0),
    "alert": ("C7_알림말하기", range(40), 0),           # 손바닥을 살며시 내밀며 알림
    "lookup": ("C8_하늘올려다보기", range(40), 0),       # 가끔 하늘 올려다보기(서기 → 서기)
    "bird": ("C16_작은새", range(40), 0),               # 가끔 작은 새(위에서 들어와 손가락에 앉았다 날아감 — 틀 549, 새는 틀 끝에서 흐려짐)
    "pet": ("C9_쓰다듬기", range(40), 0),
    "drag": ("C10_끌기", range(33), 0),                 # 0~16 들려 올라감 한 번 → 17~32 대롱 반복(32→17 차 12.0 < 이웃 21.3)
    "land": ("C11_떨어지기착지", range(12, 40), 39),     # 12 = 무릎 접고 떨어지는 장(0~11 끌기 끝 자세·뜨기 — 안 씀), 13~ 착지 → 섬
    # 0~27 앉기, 28~39 앉아 있기 반복(39→28 차 10.7 < 이웃 18.2) — 고개가 오른쪽 끝까지 가는 34번은 안 씀(사용자 12-01)
    "crouch": ("C12_구석앉기", [i for i in range(40) if i != 34], 0),
    "rise": ("C13_구석에서일어나기", range(40), 39),
    "motion_bow": ("C14_호감도25_왕족식인사", range(40), 0),         # 호감도 25 왕족식 인사(가장 깊이 숙인 15번)
    "motion_kneel": ("C15_호감도75_무릎꿇고손내밀기", range(40), 0),  # 호감도 75 무릎 꿇고 손 내밀기(손 내민 20번)
    # 서 있기 대기(기획 12-08 — 40장 0.1초, 00·39 = 서기, 영상판 착장도 같은 이름·같은 상자)
    "behind": ("C33_뒷짐까딱", range(40), 0),
    "wave": ("C34_손흔들기", range(40), 0),
    # 호감도 ♥100·125·150 모션(기획 12-15 — 40장 0.1초 한 번, 00·39 = 서기). 기본·흰 후드 코트·니트 머플러(니트는 기획 12-19 원본 추가)
    "motion_poem": ("C56_시집", range(40), 0),
    "motion_violin": ("C57_바이올린", range(40), 0),
    "motion_mug": ("C58_머그잔", range(40), 0),
    "joy": ("C59_기쁨", range(40), 0),   # 기쁨(기획 12-23 — 미니게임 완료·보스 처치 때 한 번, 00·끝 = 서기, 대기 무작위 아님)
}
OPTIONAL = {"motion_poem", "motion_violin", "motion_mug", "joy"}   # 원본 폴더가 없는 옷은 건너뜀


def _folders(src=None) -> dict:
    """그 옷 원본에 있는 동작만(OPTIONAL 폴더가 없으면 뺌)."""
    src = src or SRC
    return {k: v for k, v in FOLDERS.items() if k not in OPTIONAL or (src / v[0]).is_dir()}
TALK = "C6_말하기"
TALK_ANCHOR = 0
TALK_BODY = 0                    # 손 가슴에 얹고 입 다문 장 = talk_base(몸)
TALK_MOUTH = {"m1": 12, "m2": 5}   # 작은 입·큰 입(웃으며 벌림)
TALK_PICK = {"mid": 3, "emph": 6, "emph2": 10, "end1": 27, "end2": 29}
MOUTH_BOX = (100, 152, 40, 26)   # (x, y, w, h) 0번 입 둘레(저장 px)
EYES_BOX = (62, 120, 112, 28)    # 얼굴 맞춤 기준(눈 줄)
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
    out: dict[str, np.ndarray] = {f"stand_{i}": imread(src / f"stand_{i:02d}.png", cv2.IMREAD_UNCHANGED) for i in range(40)}
    for prefix, (folder, indices, _ref) in _folders(src).items():
        out.update({f"{prefix}_{i}": _src(folder, i, src) for i in indices})
    body_i, mouth = _talk_table(src)
    body = _src(TALK, body_i, src)
    out["talk_base_0"] = body
    out["talk_blink_0"] = body   # 말하며 깜빡이는 장 없음 — base 그대로(이안과 같음)
    for key, index in mouth.items():
        out[f"talk_{key}_0"] = mouth_on(body, _src(TALK, index, src), MOUTH_BOX, EYES_BOX)
    out.update({f"talk_{key}_0": _src(TALK, index, src) for key, index in TALK_PICK.items()})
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
    for prefix, (folder, indices, ref) in _folders(src).items():
        if isinstance(ref, int):
            by_prefix[prefix] = to_stand(_src(folder, ref, src))
        else:   # 걷기: 기준 장 없음 — 발 평균을 서 있기 발 자리에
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


def build(src=None, out=None, keep=KEEP, label: str = "시엘") -> None:
    """src(원본크기 폴더) → out(앱 폴더). 기본 옷: build(), 착장: build(<착장 원본크기>, <outfits/key>, {"card.png"})."""
    src, dest = src or SRC, out or OUT
    made = frames(src)
    dest.mkdir(parents=True, exist_ok=True)
    for old in [*dest.glob("*.png"), *dest.glob("*.webp")]:
        if old.name not in keep:
            old.unlink()
    for name, image in sorted(made.items()):
        quality = 101 if name.startswith("talk_") else WEBP_QUALITY   # 말하기는 무손실(입만 바뀌는 장끼리 몸 픽셀 같게)
        ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, quality])
        if not ok:
            raise SystemExit(f"{name} WebP로 못 바꿨어요")
        (dest / f"{name}.webp").write_bytes(data.tobytes())
    table = {name: list(v) for name, v in sorted(anchors(made, src).items()) if v != (0, 0)}
    (dest / "anchors.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    stand_h = int(made["stand_0"].shape[0])
    meta = {"standH": stand_h, **({"drawScale": DRAW_SCALE} if DRAW_SCALE else {})}
    (dest / "frames.json").write_text(json.dumps(meta) + "\n", encoding="utf-8")
    from mabinogi_addon.character import brain
    from scripts.drag_steady import steady
    steady(dest, brain.CIEL)   # 잡을 때 위로 튀지 않게(사용자 11-30) — 끌기 장 세로값만
    add_below(dest)   # 끌기·착지 발이 창 아래로 나가는 만큼(QA 12-10)
    print(label, len(made), "anchors", sorted({tuple(v) for v in table.values()}))


# 착장 '흰 후드 코트'(기획 12-03 — 기본 옷 영상의 옷만 바꾼 원본크기, 기본 옷과 같은 폴더 구조·틀·장 쓰임·말하기 규칙)
HOOD_SRC = ASSETS / "시엘" / "의상" / "흰 후드 코트" / "원본크기"
# 착장 원본에서 기본 옷과 다른 말하기 장 — 흰 후드 코트: 0번이 입을 벌려 몸은 눈 뜨고 입 다문 20번
TALK_OVERRIDE: dict = {}
HOOD_OUT = OUT / "outfits" / "hood_coat"

TALK_OVERRIDE[HOOD_SRC] = {"body": 20, "m1": 12, "m2": 5}

# 착장 '니트 머플러'(♥150, 기획 12-10 C37~C51) — 흰 후드 코트와 같은 폴더 구조·장 수·틀·배율(C34 손흔들기만 밑창 몫 아래 +2px, 발로 놓으니 그대로)
KNIT_SRC = ASSETS / "시엘" / "의상" / "니트 머플러" / "원본크기"
KNIT_OUT = OUT / "outfits" / "knit_muffler"


def main() -> None:
    build()
    build(HOOD_SRC, HOOD_OUT, {"card.png"}, label="시엘 흰 후드 코트")
    build(KNIT_SRC, KNIT_OUT, {"card.png"}, label="시엘 니트 머플러")


if __name__ == "__main__":
    main()
