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


# 원본 영상 자체가 서기보다 머리가 ≈2~3.5% 크게 찍힌 동작(사용자 제보 12-15 '레나 ♥100 이후 모션 하면 서 있기로 돌아올 때 머리
# 크기가 바뀜', '레나 전체적으로 점검', QA 12-15 SIFT 잼) — 동작 이름 앞부분 drawScale로 서기 머리 크기에 맞춤(그림 파일은 그대로,
# 앱 _frame_rect가 크기·기준점을 같이 곱해 발은 그대로). 말하기(±1.5% 안)·마법서(장별 이음 배율)는 그대로.
HEAD_MATCH = ("walk", "pet", "drag", "land", "crouch", "sit", "rise", "magic", "tidy", "spell",
              "motion_circle_check", "motion_first_magic", "motion_toast")
# 구석 앉기 → 공중 앉기 → 내려오기는 이어진 한 영상 줄기 — 한 배율(이음 자리·sit 앵커(_overlap_anchor)가 그대로 맞게)
HEAD_GROUP = {"crouch": "corner", "sit": "corner", "rise": "corner"}
HEAD_STEP = 3          # 잴 장 간격(+ 끝 장)
HEAD_INLIERS = 20      # 이만큼 RANSAC 짝이 맞은 장만(옆모습 걷기·손이 얼굴 가린 장은 짝이 4~9개라 배율이 엉뚱함)
HEAD_KEEP = 0.005      # 이보다 작은 차는 그대로(착지 1.000)
# 서기와 이어지는 장(0 = 첫 장 — 서기에서 들어옴, -1 = 끝 장 — 서기로 돌아감, 걷기는 아무 장에서나 멈춤 — 정해진 이음 없음)과 그 키·머리 실루엣 차 한도(qa_frame_check 서기 이음
# ±3%보다 조금 안쪽). 서기 머리끝(정수리 머리칼)이 이 동작들보다 높게 찍혀 머리를 맞추면 키가 ≈3% 작아짐 — 한도에 걸리면 1 쪽으로
STAND_ENDS = {"walk": (), "drag": (0,), "land": (-1,), "crouch": (0,), "sit": (), "rise": (-1,)}   # 나머지는 첫·끝 둘 다
STAND_EDGE = (0.029, 0.02)


def sift_head(stand: np.ndarray, other: np.ndarray, frac: float = 0.33) -> tuple[float, int]:
    """(other 머리 크기 ÷ stand 머리 크기, RANSAC 짝 수) — 그림 위 frac(머리)를 흰 바탕 흑백 3배로 키워 SIFT 짝(비 0.75)을
    찾고 RANSAC(4px) 닮음 변환의 배율(QA 12-15 잼과 같은 방식). 짝이 모자라면 (1.0, 0)."""
    def prep(image: np.ndarray) -> np.ndarray:
        top = image[:round(image.shape[0] * frac)]
        a = top[..., 3:4].astype(np.float32) / 255
        rgb = (top[..., :3].astype(np.float32) * a + 255 * (1 - a)).astype(np.uint8)
        return cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_BGR2GRAY), None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)

    sift = cv2.SIFT_create()
    ka, da = sift.detectAndCompute(prep(stand), None)
    kb, db = sift.detectAndCompute(prep(other), None)
    if da is None or db is None or len(ka) < 2 or len(kb) < 2:
        return 1.0, 0
    good = [m for m, n in (p for p in cv2.BFMatcher().knnMatch(da, db, k=2) if len(p) == 2) if m.distance < 0.75 * n.distance]
    if len(good) < 6:
        return 1.0, 0
    pa = np.float32([ka[m.queryIdx].pt for m in good])
    pb = np.float32([kb[m.trainIdx].pt for m in good])
    mat, inl = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=4)
    if mat is None:
        return 1.0, 0
    return float(np.hypot(mat[0, 0], mat[1, 0])), int(inl.sum())


def _indices(dest, prefix: str) -> list[int]:
    return sorted(int(p.stem.rsplit("_", 1)[1]) for p in dest.glob(f"{prefix}_*.webp")
                  if p.stem.rsplit("_", 1)[0] == prefix and p.stem.rsplit("_", 1)[1].isdigit())


def _webp(dest, name: str) -> np.ndarray:
    return imread(dest / f"{name}.webp", cv2.IMREAD_UNCHANGED)


def head_ratios(dests) -> dict[str, float]:
    """HEAD_MATCH 동작(HEAD_GROUP은 묶음) → 머리 크기 ÷ 서기 머리 크기 — 세 옷을 모아 잰 중앙값.
    옷만 바꾼 같은 영상이라 옷끼리 같은 장 머리 크기는 0.3% 안(QA 12-15 잼) — 옷마다 따로 재면 옷 무늬에 SIFT가 ±1% 흔들림.
    걷기(옆모습)는 기본·연구실 옷에서 짝이 모자라 빨간 원피스 장만 남음(같은 영상이라 그 값이 세 옷 공통)."""
    found: dict[str, list[float]] = {}
    for dest in dests:
        stand = _webp(dest, "stand_0")
        for prefix in HEAD_MATCH:
            idx = _indices(dest, prefix)
            if not idx:
                continue
            for i in sorted({*idx[::HEAD_STEP], idx[-1]}):
                ratio, inliers = sift_head(stand, _webp(dest, f"{prefix}_{i}"))
                if inliers >= HEAD_INLIERS and 0.9 < ratio < 1.1:
                    found.setdefault(HEAD_GROUP.get(prefix, prefix), []).append(ratio)
    return {k: float(np.median(v)) for k, v in found.items()}


def _stand_safe(dest, prefix: str, k: float) -> bool:
    """k배로 그린 서기 이음 장(STAND_ENDS)이 서기 이음 검사(scripts.qa_frame_check 키·머리 실루엣 ±3%)를 안쪽 한도로 지나는지."""
    from scripts.qa_frame_check import shape
    from scripts.silhouette import best_scale
    stand = shape(_webp(dest, "stand_0"), (0, 0))
    idx = _indices(dest, prefix)
    for end in STAND_ENDS.get(prefix, (0, -1)):
        sh = shape(_webp(dest, f"{prefix}_{idx[end]}"), (0, 0))
        head = cv2.resize(sh.head, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        if (abs(sh.height * k / stand.height - 1) > STAND_EDGE[0]
                or abs(best_scale(stand.head, head, 0.85, 1.15, 31) - 1) > STAND_EDGE[1] + 1e-9):
            return False
    return True


def head_scale(dest, ratios: dict[str, float]) -> dict[str, float]:
    """dest 옷의 동작 → drawScale(1 ÷ 머리 비 — 서기 이음 한도(_stand_safe)에 걸리면 1 쪽으로 0.001씩, 묶음은 한 배율)."""
    out: dict[str, float] = {}
    groups: dict[str, list[str]] = {}
    for prefix in HEAD_MATCH:
        if _indices(dest, prefix):
            groups.setdefault(HEAD_GROUP.get(prefix, prefix), []).append(prefix)
    for key, members in groups.items():
        if key not in ratios:
            continue
        k = round(1 / ratios[key], 4)
        while abs(k - 1) > HEAD_KEEP and not all(_stand_safe(dest, m, k) for m in members):
            k = round(k + 0.001 if k < 1 else k - 0.001, 4)
        if abs(k - 1) > HEAD_KEEP:
            out.update({m: k for m in members})
    return out


def match_heads(dests) -> dict:
    """세 옷 frames.json drawScale에 머리 맞춤 배율을 넣음(마법서 장별 이음 배율은 그대로) + below 다시."""
    ratios = head_ratios(dests)
    out = {}
    for dest in dests:
        path = dest / "frames.json"
        meta = json.loads(path.read_text(encoding="utf-8"))
        keep = {k: v for k, v in (meta.get("drawScale") or {}).items() if k.startswith("motion_grimoire_")}
        scale = {**DRAW_SCALE, **keep, **head_scale(dest, ratios)}
        meta["drawScale"] = scale
        if not scale:
            meta.pop("drawScale")
        path.write_text(json.dumps(meta) + "\n", encoding="utf-8")
        add_below(dest)
        out[dest] = scale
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
    scale = {**DRAW_SCALE, **grimoire_scale(made)}   # 동작 머리 맞춤은 세 옷을 다 만든 뒤 match_heads(main)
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
    import sys
    dests = (OUT, LAB_OUT, RED_OUT)
    if "--meta" not in sys.argv:   # --meta: 그림·anchors 그대로 frames.json 머리 맞춤만 다시
        build()
        build(LAB_SRC, LAB_OUT, {"card.png"}, colors=True, label="레나 연구실 차림")
        build(RED_SRC, RED_OUT, {"card.png"}, colors=True, label="레나 빨간 원피스")
    for dest, scale in match_heads(dests).items():
        print(dest.relative_to(APP_ROOT), {k: v for k, v in scale.items() if not k.startswith("motion_grimoire_")})

if __name__ == "__main__":
    main()
