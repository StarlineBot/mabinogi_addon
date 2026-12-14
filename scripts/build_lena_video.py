"""레나 영상판 프레임(기획 11-28 — docs/status.md '레나 원본크기', 사용자 지시 '다래 레나까지 한번에').

실행: uv run python -m scripts.build_lena_video
- 소스: docs/characters/assets/레나/영상/원본크기/ — Starline·다래와 같은 원본 px 체계(서 있기 상자 키 404 = Starline × 0.782),
  0.1초 간격, 동작 폴더마다 30장이 같은 상자 — 상자째 놓음(다래 scripts/build_dare_video와 같은 규칙).
- 그림은 원본 그대로(WebP 화질 90, 말하기 장만 무손실). 말하기는 팔짱 낀 입 다문 8번 몸에 작은 입(21번)·큰 입(11번)만.
- 놓는 자리(anchors.json): 기준 장 발 = 서 있기 발. 구석 가만히(L8)는 첫 장이 구석 앉기(L7) 끝 장과 같은 자세 → 그 장에 겹치게.
  마법서는 펼치기(L11) 0번·덮기(L12) 29번이 각각 기준 장(한 모션 60장 — 앞 30장 L11, 뒤 30장 L12).
- 착장(빨간 원피스·연구실 차림) 그림·card.png·frame.png·frame.json·lines.json은 그대로, 예전 기본 옷 PNG는 지움.
"""
from __future__ import annotations

import json

import cv2
import numpy as np

from scripts.build_dare_frames import imread
from scripts.build_dare_video import _overlap_anchor, foot, mouth_on
from scripts.build_outfit_frames import APP_ROOT, ASSETS
from scripts.frame_below import add_below

SRC = ASSETS / "레나" / "영상" / "원본크기"
OUT = APP_ROOT / "레나"
KEEP = {"card.png", "frame.png", "frame.json", "lines.json"}
WEBP_QUALITY = 90
# 앱 이름 앞부분 → (소스 폴더, 쓸 장 번호, 기준 장 — 그 장 발을 서 있기 발 자리에; "crouch"면 구석 앉기 끝 장에 겹침)
FOLDERS = {
    "walk": ("L2_걷기", range(10, 25), None),        # 오른쪽 보는 옆모습, 10~24 반복
    "pet": ("L4_쓰다듬기", range(30), 0),
    "drag": ("L5_끌기", range(30), 0),               # 0~7 매달림 시작 한 번 → 8~29 왕복
    "land": ("L6_떨어지기착지", range(7, 30), 29),   # 7 = 떨어지는 한 장
    "crouch": ("L7_구석앉기", range(30), 0),
    "sit": ("L8_구석가만히", range(30), "crouch"),   # 첫 장 = 구석 앉기 끝 장 자세
    "rise": ("L9_구석에서내려오기", range(30), 29),
    "magic": ("L10_마법펑", range(30), 0),
    # 서 있기 대기(기획 12-08 — 40장 0.1초, 00·39 = 서기, 영상판 착장도 같은 이름·같은 상자)
    "tidy": ("L26_옷매무새확인", range(40), 0),     # 허리 돌려 옷 정돈 확인
    "spell": ("L27_마법성공", range(40), 0),        # 마법 성공(보랏빛 소용돌이·번쩍임 포함)
    # 호감도 모션 ♥100·125·150(기획 12-14 — 40장 0.1초 한 번, 00·39 = 서기). 기본·연구실만 — 빨간 원피스엔 폴더 없음(빠짐)
    "motion_circle_check": ("L47_마법진점검", range(40), 0),   # ♥100
    "motion_first_magic": ("L48_첫마법", range(40), 0),        # ♥125(이벤트)
    "motion_toast": ("L49_건배", range(40), 0),                # ♥150
}
OPTIONAL = {"motion_circle_check", "motion_first_magic", "motion_toast"}   # 원본 폴더가 없는 옷은 건너뜀


def _folders(src) -> dict:
    """그 옷 원본에 있는 동작만(OPTIONAL 폴더가 없으면 뺌)."""
    src = src or SRC
    return {k: v for k, v in FOLDERS.items() if k not in OPTIONAL or (src / v[0]).is_dir()}
GRIMOIRE = (("L11_마법서펼치기", 0), ("L12_마법서덮기", 29))   # motion_grimoire_0~29, 30~59
CROUCH_END = 29
TALK = "L3_말하기"
TALK_ANCHOR = 0                 # 말하기 영상 기준 장(서 있는 0번)
TALK_BODY = 8                   # 팔짱 끼고 입 다문 장 = talk_base(몸)
TALK_MOUTH = {"m1": 21, "m2": 11}   # 작은 입·큰 입
# 검지 세운 장은 12~19 — 14~17은 오른쪽 머리끝이 발 높이까지 내려와 발 띠(qa_frame_check)가 10px 옆으로 잡힘(발은 같음) → 13·18
TALK_PICK = {"mid": 3, "emph": 13, "emph2": 18, "end1": 28, "end2": 29, "alert": 13}
MOUTH_BOX = (134, 156, 34, 26)  # (x, y, w, h) 8번 입 둘레(저장 px)
EYES_BOX = (102, 128, 96, 26)   # 얼굴 맞춤 기준(눈 줄)
DRAW_SCALE: dict = {}


def _src(folder: str, index: int, src=None) -> np.ndarray:
    image = imread((src or SRC) / folder / f"{index:02d}.png", cv2.IMREAD_UNCHANGED)
    if image is None:
        raise SystemExit(f"{folder}/{index:02d}.png가 없어요")
    return image


def _body(src) -> int:
    """입 다문 몸 장 번호 — 착장 원본이 기본(8번)과 다르면 TALK_OVERRIDE['body']."""
    return TALK_OVERRIDE.get(src, {}).get("body", TALK_BODY)


def _talk_table(src) -> tuple[dict, dict]:
    """(입 합성 장, 고르기 장) — 착장 원본이 기본 옷과 다른 장만 바꿈(TALK_OVERRIDE)."""
    over = TALK_OVERRIDE.get(src, {})
    return ({k: over.get(k, v) for k, v in TALK_MOUTH.items()}, {k: over.get(k, v) for k, v in TALK_PICK.items()})


def _sources(src) -> dict[str, list[tuple[str, np.ndarray]]]:
    """색 맞추기 무리(동작 폴더) → [(앱 장 이름, 원본 그림)] — 말하기는 몸·입·고르기 원본(입 합성 전)."""
    out = {"stand": [(f"stand_{i}", imread(src / f"stand_{i:02d}.png", cv2.IMREAD_UNCHANGED)) for i in range(30)]}
    for prefix, (folder, indices, _ref) in _folders(src).items():
        out[prefix] = [(f"{prefix}_{i}", _src(folder, i, src)) for i in indices]
    for part, (folder, _ref) in enumerate(GRIMOIRE):
        out[f"grimoire{part}"] = [(f"motion_grimoire_{part * 30 + i}", _src(folder, i, src)) for i in range(30)]
    mouth, pick = _talk_table(src)
    talk = sorted({_body(src), *mouth.values(), *pick.values()})
    out["talk"] = [(f"@talk{i}", _src(TALK, i, src)) for i in talk]
    return out


def recolor(sources: dict) -> dict:
    """동작 폴더마다 머리·피부를 서 있기(stand_00)에 맞춤(시트 색 맞추기, 부위 color_parts '레나', 옷은 그대로) —
    폴더 첫 장에서 잰 차이를 그 폴더 모든 장에 같게(다래 프릴 잠옷과 같은 규칙, scripts/build_dare_video.recolor)."""
    from scripts.color_parts import PARTS
    from scripts.sheet_colors import harmonize
    stand = sources["stand"][0][1]
    frames = {k: [im for _n, im in v] for k, v in sources.items()}
    groups = {(k, i): (k, 0) for k, v in frames.items() for i in range(1, len(v))}
    fixed = harmonize(frames, stand, PARTS["레나"], groups)
    return {k: [(n, im) for (n, _old), im in zip(sources[k], fixed[k])] for k in sources}


def frames(src=None, colors: bool = False) -> dict[str, np.ndarray]:
    sources = _sources(src or SRC)
    if colors:
        sources = recolor(sources)
    out: dict[str, np.ndarray] = {n: im for k, items in sources.items() if k != "talk" for n, im in items}
    talk = {int(n[5:]): im for n, im in sources["talk"]}
    mouth, pick = _talk_table(src or SRC)
    body = talk[_body(src or SRC)]
    out["talk_base_0"] = body
    out["talk_blink_0"] = body   # 말하며 깜빡이는 장 없음 — base 그대로(Starline·다래와 같음)
    for key, index in mouth.items():
        out[f"talk_{key}_0"] = mouth_on(body, talk[index], MOUTH_BOX, EYES_BOX)
    out.update({f"talk_{key}_0": talk[index] for key, index in pick.items()})
    missing = [n for n, im in out.items() if im is None]
    if missing:
        raise SystemExit(f"소스가 없어요: {missing}")
    return out


HEAD_ROWS = range(0, 80, 5)   # 머리 폭을 재는 줄(머리 기준 줄에서 아래로, 저장 px)
HEAD_START = 100              # 머리 기준 줄 = 그림 폭이 처음 이만큼 되는 줄(머리 위 반짝이·책 끝은 좁아서 안 걸림)


def head_widths(image: np.ndarray) -> np.ndarray:
    """머리 기준 줄부터 HEAD_ROWS 줄마다 머리(진한 알파 > 200) 폭."""
    alpha = image[..., 3] > 200
    span = np.array([(xs[-1] - xs[0]) if xs.size else 0 for xs in (np.where(row)[0] for row in alpha)])
    top = int(np.argmax(span >= HEAD_START))
    return span[[top + r for r in HEAD_ROWS]].astype(float)


def head_ratio(made: dict[str, np.ndarray], name: str) -> float:
    """그 장 머리 크기 ÷ 서기 머리 크기(줄마다 폭 비의 중앙값 — 반짝이·책이 끼는 줄은 중앙값이 버림)."""
    return float(np.median(head_widths(made[name]) / head_widths(made["stand_0"])))


def head_silhouette(made: dict[str, np.ndarray], name: str) -> float:
    """그 장 머리 크기 ÷ 서기 머리 크기(그림 위 30% 실루엣이 가장 잘 겹치는 배율 — QA 잼과 같은 방식)."""
    from scripts.silhouette import head_size

    return head_size(made["stand_0"], made[name])


def seam_ratio(made: dict[str, np.ndarray]) -> float:
    """마법서 29 → 30(펼치기 끝 → 덮기 처음) 머리 크기 비 — 폭·실루엣 두 잼의 기하 평균."""
    a, b = "motion_grimoire_29", "motion_grimoire_30"
    width = head_ratio(made, b) / head_ratio(made, a)
    shape = head_silhouette(made, b) / head_silhouette(made, a)
    return float(np.sqrt(width * shape))


GRIMOIRE_RAMP = 10   # 덮기 처음 배율을 이만큼 장(1초)에 걸쳐 1로 — 서서히라 눈에 안 띔, 덮기 끝 → 서기는 그대로


def grimoire_scale(made: dict[str, np.ndarray]) -> dict[str, float]:
    """마법서 두 부분(L11 펼치기·L12 덮기)은 따로 찍힌 영상이라 29 → 30에서 머리가 ≈1% 커짐(사용자 제보 0.71.0
    '미묘하게 커졌다가 작아짐', QA 12-10). 덮기 처음 장을 펼치기 끝 장 크기로 그리고 GRIMOIRE_RAMP 장에 걸쳐 1로.
    두 부분 전체 크기는 서기와 같음(±1%) — 차이는 이음 한 장뿐이라 이음만 맞춤.
    drawScale은 장 이름 키(앱 _scale_of는 장 이름 먼저) — 그림 파일은 원본 그대로."""
    k0 = 1 / seam_ratio(made)
    out: dict[str, float] = {}
    for i in range(GRIMOIRE_RAMP):
        k = round(1 + (k0 - 1) * (1 - i / GRIMOIRE_RAMP), 4)
        if k != 1.0:
            out[f"motion_grimoire_{30 + i}"] = k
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
        elif ref is None:   # 걷기: 기준 장 없음 — 발 평균을 서 있기 발 자리에
            feet = [foot(_src(folder, i, src)) for i in indices]
            fy, fx = float(np.mean([f[0] for f in feet])), float(np.mean([f[1] for f in feet]))
            by_prefix[prefix] = (round(sx - fx), round(fy - sy))
    by_prefix["sit"] = _overlap_anchor(_src(FOLDERS["sit"][0], 0, src), _src(FOLDERS["crouch"][0], CROUCH_END, src),
                                       by_prefix["crouch"])
    talk = to_stand(_src(TALK, TALK_ANCHOR, src))
    out: dict[str, tuple[int, int]] = {}
    for name in made:
        prefix = name.rsplit("_", 1)[0]
        if prefix.startswith("talk_"):
            out[name] = talk
        elif prefix in by_prefix:
            out[name] = by_prefix[prefix]
    for part, (folder, ref) in enumerate(GRIMOIRE):
        offset = to_stand(_src(folder, ref, src))
        for i in range(30):
            out[f"motion_grimoire_{part * 30 + i}"] = offset
    return out


def build(src=None, out=None, keep=KEEP, colors: bool = False, label: str = "레나") -> None:
    """src(원본크기 폴더) → out(앱 폴더). 기본 옷: build(), 착장: build(LAB_SRC, LAB_OUT, {"card.png"}, colors=True)."""
    src, dest = src or SRC, out or OUT
    made = frames(src, colors)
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
    scale = {**DRAW_SCALE, **grimoire_scale(made)}
    meta = {"standH": stand_h, **({"drawScale": scale} if scale else {})}
    (dest / "frames.json").write_text(json.dumps(meta) + "\n", encoding="utf-8")
    add_below(dest)   # 끌기·착지 발이 창 아래로 나가는 만큼(QA 12-10)
    print(label, len(made), "anchors", sorted({tuple(v) for v in table.values()}))


# 착장 '연구실 차림'(기획 11-30, 다래 프릴 잠옷과 같은 방식 — 기본 옷 영상의 옷만 바꿈): 같은 폴더 구조·틀·인물 자리
LAB_SRC = ASSETS / "레나" / "의상" / "연구실 차림" / "원본크기"
LAB_OUT = OUT / "outfits" / "lab"
# 착장 원본에서 기본 옷과 다른 말하기 장(원본 폴더 → {이름: 장 번호}). 연구실 차림: 11번은 눈을 감아 눈 줄 맞춤이 12px 틀림 →
# 큰 입은 눈 뜬 15번, 13번은 오른쪽 머리끝이 발 높이까지 내려와 발 띠가 9px 옆으로 잡힘 → 강조·알림은 검지 세운 20번(발 같음)
TALK_OVERRIDE = {LAB_SRC: {"m2": 15, "emph": 20, "alert": 20}}
# 착장 '빨간 원피스'(♥150, 기획 12-10 L30~L42 — 연구실 차림과 같은 폴더 구성·상자·배율, 굽 밑창 때문에 틀만 아래로 4px 큼):
# 말하기 영상이 7번부터 입을 벌려 몸 장 8번은 동그랗게 벌린 입 → 입 다문 6번을 몸으로. 입 21·11, 고르는 장은 기본 그대로 맞음
RED_SRC = ASSETS / "레나" / "의상" / "빨간 원피스" / "원본크기"
RED_OUT = OUT / "outfits" / "red_dress"
TALK_OVERRIDE[RED_SRC] = {"body": 6}


def main() -> None:
    build()
    build(LAB_SRC, LAB_OUT, {"card.png"}, colors=True, label="레나 연구실 차림")
    build(RED_SRC, RED_OUT, {"card.png"}, colors=True, label="레나 빨간 원피스")


if __name__ == "__main__":
    main()
