"""아리아 영상판 프레임(기획 11-29 — docs/status.md 아리아 '원본크기').

실행: uv run python -m scripts.build_aria_video
- 소스: docs/characters/assets/아리아/영상/원본크기/ — Starline·다래·레나와 같은 원본 px 체계(서 있기 그림 키 391 = Starline × 0.756, 둘레 투명 여백판 상자 409),
  0.1초 간격, 동작 폴더마다 30장이 같은 상자 — 상자째 놓음(다래·레나와 같은 규칙).
- 그림은 원본 그대로(WebP 화질 90, 말하기 장만 무손실). 말하기 두 벌: 가(A5, 팔 내림 — 늘 웃으며 입 벌림) 2번 몸에 0·21번 입,
  나(A6, 두 손 모음) 입 다문 8번 몸에 12·14번 입.
- 놓는 자리(anchors.json): 기준 장 발 = 서 있기 발.
- 호감도 75 화관은 2차 영상(A15, 기획 11-29)으로 다시 넣음. 착장은 예전 그대로.
- 착장 여름 드레스 그림·card.png·frame.png·frame.json·lines.json은 그대로, 예전 기본 옷 PNG는 지움.
- 착장 '티셔츠 차림'(기획 12-01, 다래 프릴·레나 연구실과 같은 방식): 기본 옷 원본크기와 같은 이름·틀·배율·장 수 →
  build(TSHIRT_SRC, TSHIRT_OUT, {"card.png"}, colors=True). 끌기·물주기·화관은 옷 입은 그림으로 새로 만든 영상(장 쓰임은 같음).
"""
from __future__ import annotations

import json

import cv2
import numpy as np

from scripts.build_dare_frames import imread
from scripts.build_dare_video import _overlap_anchor, foot, mouth_on
from scripts.build_outfit_frames import APP_ROOT, ASSETS
from scripts.frame_below import add_below

SRC = ASSETS / "아리아" / "영상" / "원본크기"
OUT = APP_ROOT / "아리아"
KEEP = {"card.png", "frame.png", "frame.json", "lines.json"}
WEBP_QUALITY = 90
# 앱 이름 앞부분 → (소스 폴더, 쓸 장 번호, 기준 장 — 그 장 발을 서 있기 발 자리에)
FOLDERS = {
    "walk": ("A2_걷기", range(4, 20), None),          # 오른쪽 보는 옆모습, 4~19 반복
    "hair": ("A3_머리쓰다듬기", range(30), 0),
    "surprise": ("A4_놀람", range(30), 0),
    "happy": ("A7_기쁨웃음", range(30), 0),
    "pet": ("A8_쓰다듬기", range(30), 0),
    "stretch": ("A9_기지개", range(30), 0),
    "drag": ("A18_끌기다시", range(31), 0),            # 새 끌기(11-30, 40장): 0~16 곧게 떠올라 늘어짐 한 번 → 17~30 대롱 반복
    "land": ("A19_착지다시", range(10, 40), 39),       # 새 착지(11-30, 40장): 10 = 무릎 접고 치마 누른 채 떨어지는 장(0~9 안 씀)
    "crouch": ("A12_구석앉기", range(30), 0),         # 0~18 앉기, 19~29 앉아 있기 왕복
    "rise": ("A13_구석에서일어나기", range(30), 29),
    "motion_water": ("A14_물주기", range(30), 0),
    "motion_wreath": ("A15_화관", range(30), 0),      # 화관(2차, 기획 11-29) — 25~27번은 화관이 흐려지며 사라지는 편집판
    # 구석 두 번째 자세(A16·A17 → crouch2·rise2)는 뺌(사용자 11-30 '무릎앉기라 폐기하고 새로')
    # 새 대기 '옆으로 앉았다 일어나기'(사용자 12-01 — 구석 말고 돌아다니다 가끔): 앉기 0 = 서기 발, 일어나기 39 = 서기 발
    "sidesit": ("A36_옆으로앉기다시", range(40), 0),               # 0~30 앉음, 31~39 앉은 채 눈 깜빡(반복)
    "sidesit_rise": ("A37_옆으로앉기다시에서일어나기", range(40), 39),   # 0 = 앉은 자세 → 39 = 서기(살짝 뜨는 장은 사용자 '오리지널로')
    # 서 있기 대기(기획 12-08 — 40장 0.1초, 00·39 = 서기, 영상판 착장도 같은 이름·같은 상자)
    "hum": ("A40_콧노래빙글", range(40), 0),         # 제자리 한 바퀴(뒷모습 장 있음)
    # 호감도 ♥100·125·150 모션(기획 12-15 — 40장 0.1초 한 번, 00·39 = 서기). 기본·티셔츠·여름 드레스(12-19 원본 추가) 차림
    "motion_heal_ball": ("A53_치유빛공", range(40), 0),
    "motion_burnt_cookie": ("A54_탄쿠키", range(40), 0),
    "motion_picnic_skip": ("A55_소풍스킵", range(40), 0),
}
OPTIONAL = {"motion_heal_ball", "motion_burnt_cookie", "motion_picnic_skip"}   # 원본 폴더가 없는 옷(앞으로 추가될 착장)은 건너뜀


def _folders(src=None) -> dict:
    """그 옷 원본에 있는 동작만(OPTIONAL 폴더가 없으면 뺌)."""
    src = src or SRC
    return {k: v for k, v in FOLDERS.items() if k not in OPTIONAL or (src / v[0]).is_dir()}
# 말하기 두 벌: 앞부분 → (소스 폴더, 기준 장, 몸, {입}, {고른 장}, 입 상자, 눈 상자)
TALKS = {
    # 가의 8~19번(눈 감고 웃음 포함)은 왼쪽 머리끝이 발 높이로 내려와 qa 발 띠가 22px 옆으로 잡힘(발은 같음) → 같은 머리 모양 20~29번에서
    "talk_a_": ("A5_말하기가", 0, 2, {"m1": 0, "m2": 21}, {"mid": 1, "emph": 23, "emph2": 26},
                (144, 176, 38, 30), (108, 148, 90, 28)),   # 둘레 여백판(+8px, 11-29)
    "talk_b_": ("A6_말하기나", 0, 8, {"m1": 12, "m2": 14}, {"mid": 4, "emph": 16, "emph2": 17},
                (146, 180, 36, 30), (108, 148, 90, 28)),
}
DRAW_SCALE: dict = {}
# 착장 말하기 장 바꿈(원본 폴더 → 앞부분 → {"body"·입·고르기 키: 장}) — 옷 영상마다 입 모양 장 번호가 다름
TALK_OVERRIDE: dict = {}


def talk_spec(prefix: str, src=None) -> tuple[int, dict, dict]:
    """(몸 장, {입: 장}, {고른 장: 장}) — TALK_OVERRIDE 반영."""
    _folder, _ref, body, mouths, picks, _mb, _eb = TALKS[prefix]
    over = TALK_OVERRIDE.get(src or SRC, {}).get(prefix, {})
    return (over.get("body", body), {k: over.get(k, i) for k, i in mouths.items()},
            {k: over.get(k, i) for k, i in picks.items()})


def frame_pad(src=None) -> dict[str, tuple[int, int, int, int]]:
    """폴더 → 기본 틀 대비 늘린 px [위, 아래, 왼쪽, 오른쪽](맞춤.json '장'.<폴더>.기본틀_대비 — 여름 드레스 밀짚모자, 기획 12-10).
    기본 틀 그림은 늘린 틀의 (왼쪽, 위) 자리에 그대로 — 기본 틀 좌표(입 상자)는 (왼쪽, 위)만큼 옮겨 씀. 없으면 {}."""
    path = (src or SRC) / "맞춤.json"
    if not path.is_file():
        return {}
    table = json.loads(path.read_text(encoding="utf-8")).get("장", {})
    return {k: tuple(v["기본틀_대비"]) for k, v in table.items() if isinstance(v, dict) and "기본틀_대비" in v}


def _shift(box: tuple, pad: tuple) -> tuple:
    x, y, w, h = box
    return x + pad[2], y + pad[0], w, h


def talk_boxes(src=None) -> dict[str, tuple[tuple, tuple]]:
    """말하기 앞부분 → (입 상자, 눈 상자) — 늘린 틀이면 그만큼 옮김."""
    pads = frame_pad(src)
    return {prefix: (_shift(mbox, pads.get(folder, (0, 0, 0, 0))), _shift(ebox, pads.get(folder, (0, 0, 0, 0))))
            for prefix, (folder, _r, _b, _m, _p, mbox, ebox) in TALKS.items()}


def stand_h(made: dict, src=None) -> int:
    """frames.json standH = 기본 틀 서기 키(늘린 위·아래는 빼서 — 앱 배율이 기본 옷과 같게)."""
    pad = frame_pad(src).get("stand", (0, 0, 0, 0))
    return int(made["stand_0"].shape[0]) - pad[0] - pad[1]


def _src(folder: str, index: int, src=None) -> np.ndarray:
    image = imread((src or SRC) / folder / f"{index:02d}.png", cv2.IMREAD_UNCHANGED)
    if image is None:
        raise SystemExit(f"{folder}/{index:02d}.png가 없어요")
    return image


def _sources(src) -> dict[str, list[tuple[str, np.ndarray]]]:
    """색 맞추기 무리(동작 폴더) → [(앱 장 이름, 원본 그림)] — 말하기는 몸·입·고르기 원본(입 합성 전, 이름 '@번호')."""
    out = {"stand": [(f"stand_{i}", imread(src / f"stand_{i:02d}.png", cv2.IMREAD_UNCHANGED)) for i in range(30)]}
    for prefix, (folder, indices, _ref) in _folders(src).items():
        out[prefix] = [(f"{prefix}_{i}", _src(folder, i, src)) for i in indices]
    for prefix, (folder, *_rest) in TALKS.items():
        body_i, mouths, picks = talk_spec(prefix, src)
        used = sorted({body_i, *mouths.values(), *picks.values()})
        out[prefix] = [(f"@{i}", _src(folder, i, src)) for i in used]
    return out


def recolor(sources: dict) -> dict:
    """동작 폴더마다 머리·피부를 서 있기(stand_00)에 맞춤(시트 색 맞추기, 부위 color_parts '아리아', 옷은 그대로) —
    폴더 첫 장에서 잰 차이를 그 폴더 모든 장에 같게(다래 프릴·레나 연구실과 같은 규칙)."""
    from scripts.color_parts import PARTS
    from scripts.sheet_colors import harmonize
    stand = sources["stand"][0][1]
    frames = {k: [im for _n, im in v] for k, v in sources.items()}
    groups = {(k, i): (k, 0) for k, v in frames.items() for i in range(1, len(v))}
    fixed = harmonize(frames, stand, PARTS["아리아"], groups)
    return {k: [(n, im) for (n, _old), im in zip(sources[k], fixed[k])] for k in sources}


def frames(src=None, colors: bool = False) -> dict[str, np.ndarray]:
    sources = _sources(src or SRC)
    if colors:
        sources = recolor(sources)
    out: dict[str, np.ndarray] = {n: im for k, items in sources.items() if k not in TALKS for n, im in items}
    boxes = talk_boxes(src)
    for prefix in TALKS:
        body_i, mouths, picks = talk_spec(prefix, src)
        mbox, ebox = boxes[prefix]
        talk = {int(n[1:]): im for n, im in sources[prefix]}
        body = talk[body_i]
        out[f"{prefix}base_0"] = body
        out[f"{prefix}blink_0"] = body   # 말하며 깜빡이는 장 없음 — base 그대로
        for key, index in mouths.items():
            out[f"{prefix}{key}_0"] = mouth_on(body, talk[index], mbox, ebox)
        out.update({f"{prefix}{key}_0": talk[index] for key, index in picks.items()})
    missing = [n for n, im in out.items() if im is None]
    if missing:
        raise SystemExit(f"소스가 없어요: {missing}")
    return out


def anchors(made: dict[str, np.ndarray], src=None) -> dict[str, tuple[int, int]]:
    """장 이름 → 놓는 오프셋(저장 px). 늘린 틀(frame_pad) 착장은 기본 옷 오프셋 + 틀 차이 — 그림이 기본 옷과 같은 자르기라
    몸이 기본 옷과 같은 자리(발 띠는 치마·모자 그림자에 흔들려 안 씀, 여름 드레스 12-10)."""
    pads = frame_pad(src)
    if pads:
        return _padded_anchors(made, pads)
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
    for prefix, (folder, ref, *_rest) in TALKS.items():
        by_prefix[prefix] = to_stand(_src(folder, ref, src))
    out: dict[str, tuple[int, int]] = {}
    for name in made:
        talk = next((p for p in TALKS if name.startswith(p)), None)
        key = talk or name.rsplit("_", 1)[0]
        if key in by_prefix:
            out[name] = by_prefix[key]
    return out


def _padded_anchors(made: dict[str, np.ndarray], pads: dict) -> dict[str, tuple[int, int]]:
    """앱은 장을 가로 가운데·아래 끝으로 놓음 → 늘린 틀의 기본 그림 자리 = 가운데에서 (왼쪽 − 오른쪽)/2, 아래에서 아래 값.
    서기와 같은 만큼만 옮겨 기본 옷 오프셋(anchors(made, SRC))에 더함."""
    base = anchors(made)
    folder_of = {"stand": "stand", **{p: f for p, (f, *_r) in FOLDERS.items()}, **{p: f for p, (f, *_r) in TALKS.items()}}
    st, sb, sl, sr = pads["stand"]
    out: dict[str, tuple[int, int]] = {}
    for name in made:
        prefix = next((p for p in TALKS if name.startswith(p)), None) or name.rsplit("_", 1)[0]
        t, b, l, r = pads[folder_of[prefix]]
        ax, ay = base.get(name, (0, 0))
        out[name] = (round(ax - (l - r) / 2 + (sl - sr) / 2), ay + b - sb)
    return out


def build(src=None, out=None, keep=KEEP, colors: bool = False, label: str = "아리아") -> None:
    """src(원본크기 폴더) → out(앱 폴더). 기본 옷: build(), 착장: build(TSHIRT_SRC, TSHIRT_OUT, {"card.png"}, colors=True)."""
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
    meta = {"standH": stand_h(made, src), **({"drawScale": DRAW_SCALE} if DRAW_SCALE else {})}
    (dest / "frames.json").write_text(json.dumps(meta) + "\n", encoding="utf-8")
    from mabinogi_addon.character import brain
    from scripts.drag_steady import steady
    steady(dest, brain.ARIA)   # 잡을 때 위로 튀지 않게(사용자 11-30) — 끌기 장 세로값만(착장도 같은 장 이름)
    add_below(dest)   # 끌기·착지 발이 창 아래로 나가는 만큼(QA 12-10)
    print(label, len(made), "anchors", sorted({tuple(v) for v in table.values()}))


# 착장 '티셔츠 차림'(기획 12-01, QA 11-30 '아리아 50착장까지 한번에'): 기본 옷 영상과 같은 폴더 구조·틀·배율·장 수
TSHIRT_SRC = ASSETS / "아리아" / "의상" / "티셔츠 차림" / "원본크기"
TSHIRT_OUT = OUT / "outfits" / "tshirt"


# 착장 '가벼운 여름 드레스'(♥150, 기획 12-10 A57): 기본 옷 영상의 옷만 바꾼 영상 — 장 쓰임 같음. 밀짚모자 때문에 틀이
# '기본 상자 ∪ 옷 실루엣'으로 커서(맞춤.json 기본틀_대비) 입 상자는 옮기고 standH는 기본 틀 키로(frame_pad).
SUMMER_SRC = ASSETS / "아리아" / "의상" / "가벼운 여름 드레스" / "원본크기"
SUMMER_OUT = OUT / "outfits" / "summer_dress"
# 여름 드레스 말하기(12-10): 가 0·1번이 입 다문 웃음이라 m1 7·m2 5·mid 3(벌린 입), 나 8번은 입 벌림 → 두 손 모은 채 입 다문 19번이 몸
TALK_OVERRIDE[SUMMER_SRC] = {"talk_a_": {"m1": 7, "m2": 5, "mid": 3}, "talk_b_": {"body": 19}}


def main() -> None:
    build()
    build(TSHIRT_SRC, TSHIRT_OUT, {"card.png"}, colors=True, label="아리아 티셔츠 차림")
    build(SUMMER_SRC, SUMMER_OUT, {"card.png"}, colors=True, label="아리아 가벼운 여름 드레스")


if __name__ == "__main__":
    main()
