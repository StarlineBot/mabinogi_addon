"""다래 영상판 프레임(기획 11-28 — docs/status.md '다래 영상판 원본크기·DEV 넘김', 사용자 지시 '다래 레나까지 한번에').

실행: uv run python -m scripts.build_dare_video
- 소스: docs/characters/assets/다래/영상/원본크기/ — 기획이 Starline 원본크기와 같은 px 체계로 만든 투명 PNG(서 있기 상자 키 412 =
  Starline × 0.787), 0.1초 간격. 동작 폴더마다 30장이 같은 상자(카메라 고정) — 장마다 다시 맞추지 않고 상자째 놓음.
- 그림은 원본 그대로(WebP 화질 90, 말하기 장만 무손실). 말하기만 Starline처럼 입 다문 몸(0번)에 작은 입(25번)·큰 입(26번)을 얼굴로 맞춰 붙임.
- 놓는 자리(anchors.json, 저장 px): 그 동작의 기준 장(서 있는 장) 발이 서 있기(stand_00) 발 자리에 오게. 엎드려 자기는 첫 장이
  구석 졸기 끝 장과 같은 자세 → 그 장 자리에 겹치게(알파 겹침이 가장 큰 자리).
- 기본 옷만 영상판. 착장(outfits/) 그림·card.png·frame.png·frame.json·lines.json은 그대로 두고, 예전 기본 옷 PNG는 지움.
"""
from __future__ import annotations

import json

import cv2
import numpy as np

from scripts.build_dare_frames import imread
from scripts.build_outfit_frames import APP_ROOT, ASSETS
from scripts.frame_below import add_below

SRC = ASSETS / "다래" / "영상" / "원본크기"
OUT = APP_ROOT / "다래"
KEEP = {"card.png", "frame.png", "frame.json", "lines.json"}
WEBP_QUALITY = 90
# 앱 이름 앞부분 → (소스 폴더, 쓸 장 번호, 기준 장 — 그 장 발을 서 있기 발 자리에)
FOLDERS = {
    "walk": ("W_걷기2", range(12, 28), None),         # 새 걷기(링 닫힌 고리, 기획 11-29) 오른쪽 보는 옆모습(왼쪽은 창이 뒤집음), 12~27 반복
    "surprise": ("1_놀람", range(30), 0),
    "pet": ("2_쓰다듬기", range(30), 0),
    "drag": ("3_끌기", range(34), 0),               # D17 새 끌기(11-30, 40장): 0~13 옷깃에 들려 올라감, 14~33 매달려 좌우 흔들림 반복
    "land": ("4_착지", range(8, 40), 39),             # D18 새 판(11-30, 40장): 8 = 다리 들고 떨어지는 장(0~7 안 씀), 9~39 엉덩방아→눈 비빔→일어남
    "crouch": ("5_구석졸기", range(28), 0),           # 0~20 웅크리기, 21~27 졸기 반복
    "sleep": ("6_엎드려자기", range(28), "crouch"),   # 첫 장 = 구석 졸기 끝 장 자세 → 그 장 자리에
    "sleepup": ("7B_엎드려깨기", range(30), 29),
    "wake": ("7_깨기", range(30), 29),                # 앉아 졸다 깨기·일어나기 모두 0~29
    "motion_sheep_doll": ("9_양인형", range(30), 0),
    "motion_bubbles": ("10_비눗방울", range(30), 0),
    # 서 있기 대기 넷(기획 12-08 — 각 40장 0.1초, 00·39 = 서기, 프릴 잠옷도 같은 이름·같은 상자)
    "nod": ("11_졸다깸", range(40), 0),             # 서서 꾸벅 졸다 깜짝 깸
    "fidget": ("12_두손머뭇", range(40), 0),         # 가슴에 두 손 얹고 머뭇머뭇
    "stretch": ("13_기지개", range(40), 0),          # 크게 기지개
    "candy": ("14_사탕", range(40), 0),              # 사탕 입에 쏙 넣고 우물우물
    # 호감도 모션 ♥100·125·150(기획 12-14 — 40장 0.1초 한 번, 00·39 = 서기, 기본·프릴·하얀 오프숄더 모두 같은 이름·같은 상자)
    "motion_dream_cloud": ("15_꿈구름", range(40), 0),   # ♥100
    "motion_key_door": ("16_열쇠문", range(40), 0),      # ♥125(이벤트)
    "motion_sunshade": ("17_햇살차양", range(40), 0),    # ♥150
    "joy": ("D64_기쁨", range(40), 0),   # 기쁨(기획 12-23 — 미니게임 완료·보스 처치 때 한 번, 00·끝 = 서기, 대기 무작위 아님)
}
OPTIONAL = {"joy"}   # 원본 폴더가 없는 옷은 건너뜀


def _folders(src=None) -> dict:
    """그 옷 원본에 있는 동작만(OPTIONAL 폴더가 없으면 뺌)."""
    src = src or SRC
    return {k: v for k, v in FOLDERS.items() if k not in OPTIONAL or (src / v[0]).is_dir()}


# 그리기 배율(그림 파일은 그대로 — Starline 착지와 같은 방식): 원본크기는 서 있는 장 머리로 맞춰 앉은 자세에선 7_깨기가 5_구석졸기보다
# 약 3.5% 크게 찍힘(뿔·헤일로 폭 223 → 231) → 깨기·일어나기를 0.98로: 졸기 → 깨기 첫 장 0.97~0.98, 깨기 끝 → 서기 머리 0.98·키 0.973
# (두 끝 다 통과하는 값은 0.98뿐 — 기획 11-28 DEV 질문 답)
DRAW_SCALE = {"wake": 0.98,
              # 새 걷기(W_걷기2, 11-29)는 얼굴은 옛 걷기와 같은데 몸이 약 5% 길게 그려짐(발→눈 245 vs 서기 233) → 0.965로 키·얼굴
              # 차이를 나눔(키 평균 +2.7%·얼굴 −3.5%, 기획 11-29 DEV 질문 답 — 기준 키 ±3%·얼굴 ±5%)
              "walk": 0.965}
CROUCH_END = 29                 # 구석 졸기 끝 장(엎드려 자기 첫 장과 같은 자세)
TALK = "8_말하기"
TALK_BODY = 0                   # 입 다문 장 = talk_base(몸)
TALK_MOUTH = {"m1": 25, "m2": 26}   # 작은 입·큰 입
TALK_PICK = {"mid": 3, "emph": 11, "emph2": 8}   # 사이(팔 내리는 중)·강조(손 올려 입 벌림)·완화(손 가슴)
MOUTH_BOX = (146, 194, 32, 24)  # (x, y, w, h) 0번 입 둘레(저장 px)
EYES_BOX = (115, 172, 90, 26)   # 얼굴 맞춤 기준(눈 줄)


def _src(folder: str, index: int, src=None) -> np.ndarray:
    image = imread((src or SRC) / folder / f"{index:02d}.png", cv2.IMREAD_UNCHANGED)
    if image is None:
        raise SystemExit(f"{folder}/{index:02d}.png가 없어요")
    return image


def _shift(src: np.ndarray, base: np.ndarray, eyes_box=None) -> tuple[int, int]:
    """src 눈 줄을 base에서 찾아 (dx, dy) — src 좌표 + 이 값 = base 좌표."""
    x, y, w, h = eyes_box or EYES_BOX
    g = lambda im: cv2.cvtColor(np.ascontiguousarray(im[..., :3]), cv2.COLOR_BGR2GRAY)
    t = g(src)[y:y + h, x:x + w]
    pad = 12
    area = g(base)[y - pad:y + h + pad, x - pad:x + w + pad]
    _, _, _, (bx, by) = cv2.minMaxLoc(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED))
    return bx - pad, by - pad


def mouth_on(base: np.ndarray, src: np.ndarray, mouth_box=None, eyes_box=None) -> np.ndarray:
    """base 몸에 src 입만 — 입 둘레 타원(가장자리 흐림)으로 섞음(Starline build_starline_video.mouth_on과 같은 방식).
    상자는 이 모듈 값(다래), 다른 캐릭터(레나 build_lena_video)는 넘겨서."""
    dx, dy = _shift(src, base, eyes_box)
    x, y, w, h = mouth_box or MOUTH_BOX
    sx, sy = x - dx, y - dy             # src에서 base 입 자리에 해당하는 곳
    patch = src[sy:sy + h, sx:sx + w].astype(np.float32)
    mask = np.zeros((h, w), np.float32)
    cv2.ellipse(mask, (w // 2, h // 2), (w // 2 - 4, h // 2 - 4), 0, 0, 360, 1.0, -1)
    mask = cv2.GaussianBlur(mask, (7, 7), 0)[..., None]
    out = base.astype(np.float32)
    region = out[y:y + h, x:x + w]
    out[y:y + h, x:x + w] = region * (1 - mask) + patch * mask
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def foot(image: np.ndarray) -> tuple[float, float]:
    """(그림 아래 → 알파 바닥 줄 px, 바닥 띠(아래 10%) 가운데 − 그림 가운데) — scripts.qa_frame_check.shape와 같은 잼."""
    alpha = image[..., 3] > 128
    rows = np.where(alpha.any(1))[0]
    h, w = alpha.shape
    top, bottom = rows[0], rows[-1]
    band = alpha[max(top, bottom - max(2, (bottom - top) // 10)):bottom + 1]
    xs = np.where(band.any(0))[0]
    return float(h - 1 - bottom), float(xs.mean() - w / 2)


def _overlap_anchor(image: np.ndarray, ref: np.ndarray, ref_anchor: tuple[int, int]) -> tuple[int, int]:
    """image를 ref(ref_anchor로 놓인)에 알파가 가장 많이 겹치는 자리 — 둘 다 아래 가운데 기준 오프셋."""
    a = (image[..., 3] > 128).astype(np.uint8)
    b = (ref[..., 3] > 128).astype(np.uint8)
    best, where = -1.0, (0, 0)
    pad = 60
    hb, wb = b.shape
    canvas = np.zeros((hb + 2 * pad + 200, wb + 2 * pad + 200), np.uint8)
    H, W = canvas.shape
    # ref를 바닥 가운데(W/2, H-pad) + ref_anchor에 놓음
    rx, ry = W // 2 - wb // 2 + ref_anchor[0], H - pad - hb + ref_anchor[1]
    canvas[ry:ry + hb, rx:rx + wb] = b
    ha, wa = a.shape
    for dy in range(-40, 41, 2):
        for dx in range(-40, 41, 2):
            x0, y0 = W // 2 - wa // 2 + dx, H - pad - ha + dy
            inter = float((canvas[y0:y0 + ha, x0:x0 + wa] & a).sum())
            union = float(a.sum() + b.sum() - inter)
            if inter / union > best:
                best, where = inter / union, (dx, dy)
    return where


def _sources(src, only=None) -> dict[str, list[tuple[int, np.ndarray]]]:
    """동작 앞부분 → [(장 번호, 원본 그림)] — 서 있기·동작·말하기(몸·입·고르기 장). only = 이 동작들만(서기 0번·말하기는 늘 포함)."""
    out = {"stand": [(i, imread(src / f"stand_{i:02d}.png", cv2.IMREAD_UNCHANGED))
                     for i in range(30 if only is None or "stand" in only else 1)]}
    for prefix, (folder, indices, _ref) in _folders(src).items():
        if only is not None and prefix not in only:
            continue
        out[prefix] = [(i, _src(folder, i, src)) for i in indices]
    talk = sorted({TALK_BODY, *TALK_MOUTH.values(), *TALK_PICK.values()})
    out["talk"] = [(i, _src(TALK, i, src)) for i in talk]
    return out


def recolor(sources: dict[str, list[tuple[int, np.ndarray]]]) -> dict[str, list[tuple[int, np.ndarray]]]:
    """동작 폴더마다 머리색을 서 있기(stand_00)에 맞춤(시트 색 맞추기 scripts/sheet_colors, 부위 color_parts '다래' = 크림 머리만,
    옷은 그대로) — 폴더 첫 장에서 잰 차이를 그 폴더 모든 장에 같게(장마다 따로 재면 한 동작 안에서 색이 흔들림).
    착장(프릴 잠옷, 기획 11-30): 영상마다 Flow가 다시 그려 머리색이 서 있기와 ΔE 2~4 다름."""
    from scripts.color_parts import PARTS
    from scripts.sheet_colors import harmonize
    stand = sources["stand"][0][1]
    frames = {k: [im for _i, im in v] for k, v in sources.items()}
    groups = {(k, i): (k, 0) for k, v in frames.items() for i in range(1, len(v))}
    fixed = harmonize(frames, stand, PARTS["다래"], groups)
    return {k: [(i, im) for (i, _old), im in zip(sources[k], fixed[k])] for k in sources}


def frames(src=None, colors: bool = False, only=None) -> dict[str, np.ndarray]:
    """only: 이 동작들만 만듦(검사용 — 머리색은 폴더마다 따로 재므로 나온 장은 전부 만들 때와 같음)."""
    sources = _sources(src or SRC, only)
    if colors:
        sources = recolor(sources)
    out: dict[str, np.ndarray] = {f"{prefix}_{i}": im for prefix, items in sources.items() if prefix != "talk" for i, im in items}
    talk = dict(sources["talk"])
    body = talk[TALK_BODY]
    out["talk_base_0"] = body
    out["talk_blink_0"] = body   # 영상에 말하며 깜빡이는 장이 없음 — base 그대로(Starline과 같음)
    for key, index in TALK_MOUTH.items():
        out[f"talk_{key}_0"] = mouth_on(body, talk[index])
    out.update({f"talk_{key}_0": talk[index] for key, index in TALK_PICK.items()})
    missing = [n for n, im in out.items() if im is None]
    if missing:
        raise SystemExit(f"소스가 없어요: {missing}")
    return out


def anchors(made: dict[str, np.ndarray], src=None) -> dict[str, tuple[int, int]]:
    """동작 앞부분 → 놓는 오프셋(저장 px)."""
    sy, sx = foot(made["stand_0"])
    out: dict[str, tuple[int, int]] = {}

    def to_stand(image: np.ndarray) -> tuple[int, int]:
        fy, fx = foot(image)
        return round(sx - fx), round(fy - sy)

    for prefix, (folder, indices, ref) in _folders(src).items():
        if isinstance(ref, int):
            out[prefix] = to_stand(_src(folder, ref, src))
        elif ref is None:   # 걷기: 기준 장이 없음 — 14장 발 평균을 서 있기 발 자리에
            feet = [foot(_src(folder, i, src)) for i in indices]
            fy, fx = float(np.mean([f[0] for f in feet])), float(np.mean([f[1] for f in feet]))
            out[prefix] = (round(sx - fx), round(fy - sy))
    out["talk"] = to_stand(made["talk_base_0"])
    end = _src(FOLDERS["crouch"][0], CROUCH_END, src)
    out["sleep"] = _overlap_anchor(_src(FOLDERS["sleep"][0], 0, src), end, out["crouch"])
    return out


def body_dx(image: np.ndarray, anchor: tuple[int, int], stand: np.ndarray) -> float:
    """image를 anchor(아래 가운데 기준)에 놓았을 때 서기(stand, 오프셋 0) 몸 윗부분(머리·후광·몸통) 대비 가로 차(저장 px, +면 오른쪽).

    발 띠 가운데(foot)는 치마 밑단 모양이 바뀌면 틀림(12-09 프릴 잠옷 기지개 첫 장) — 윗몸 알파 위상 상관으로 잰다.
    """
    def place(im: np.ndarray, ax: int, ay: int) -> np.ndarray:
        canvas = np.zeros((900, 900), np.float32)
        h, w = im.shape[:2]
        x0, y0 = 450 - w // 2 + ax, 900 - 60 - h + ay
        canvas[y0:y0 + h, x0:x0 + w] = im[..., 3] / 255.0
        return canvas

    a, b = place(image, *anchor), place(stand, 0, 0)
    rows = np.where(b.max(1) > 0.5)[0]
    top, mid = rows[0], rows[0] + (rows[-1] - rows[0]) // 2
    (dx, _dy), _ = cv2.phaseCorrelate(b[top:mid], a[top:mid])
    return float(dx)


# 서기 → 서기 대기 동작: 발 띠로 잰 오프셋이 첫 장·끝 장에서 DRIFT_MAX 넘게 다르면 발 띠 잼이 옷 모양에 속은 것 —
# 윗몸 기준(body_dx)으로 첫 장·끝 장을 서기에 맞춘 한 값으로 바꾼다(12-09 QA: 프릴 잠옷 기지개 첫 장 치마 밑단 때문에 −9로 잼,
# 몸 기준 −2.5/−2.6). 넘지 않는 동작(기본 옷 넷 모두)은 예전 값 그대로.
DRIFT = ("nod", "fidget", "stretch", "candy", "motion_dream_cloud", "motion_key_door", "motion_sunshade", "joy")
DRIFT_MAX = 2.0
# 서기에서 바로 시작하는 반응·모션을 윗몸으로 놓는 옷(build body_all=True — 12-10 QA 반려: 하얀 오프숄더 쓰다듬기·비눗방울·양 인형·
# 놀람·기지개·사탕이 발 띠 잼으로는 맞는데 윗몸이 서기보다 −1.7~−3.2 저장 px 옆). 서기로 돌아오는 동작은 첫·끝 장 평균, 놀람은
# 끝 자세가 서기와 달라 첫 장만. 기본·프릴은 그대로(DRIFT 규칙만).
BODY_CHECK = {"pet": True, "surprise": False, "motion_bubbles": True, "motion_sheep_doll": True,
              "nod": True, "fidget": True, "stretch": True, "candy": True,
              "motion_dream_cloud": True, "motion_key_door": True, "motion_sunshade": True, "joy": True}


def body_fix(made: dict[str, np.ndarray], by_prefix: dict[str, tuple[int, int]], body_all: bool = False) -> dict[str, tuple[int, int]]:
    """DRIFT 동작 중 발 띠 잼이 첫 장·끝 장에서 어긋난 것, BODY_CHECK 동작 중 윗몸이 서기와 BODY_MAX 넘게 옆인 것
    → 윗몸 기준 한 (x, y) 오프셋."""
    stand = made["stand_0"]
    _sy, sx = foot(stand)
    out: dict[str, tuple[int, int]] = {}
    for prefix, both_ends in BODY_CHECK.items():
        names = sorted((n for n in made if n.rsplit("_", 1)[0] == prefix), key=lambda n: int(n.rsplit("_", 1)[1]))
        if not names or prefix not in by_prefix:
            continue
        x0, y0 = by_prefix[prefix]
        _fy, fx = foot(made[names[-1]])
        if not body_all and not (prefix in DRIFT and abs((sx - fx) - x0) > DRIFT_MAX):
            continue
        ends = (names[0], names[-1]) if both_ends else (names[0],)
        xs = [x0 - body_dx(made[n], (x0, y0), stand) for n in ends]
        out[prefix] = (round(sum(xs) / len(xs)), y0)
    return out


CROUCH_LOOP = range(21, 28)   # 구석 졸기 반복(brain DARE sit_loop) — 여기 아무 장에서 깨기 첫 장으로 감
SLIDE_MIN = 5                # 저장 px — 이보다 작은 차이는 그대로(기본·프릴은 4 — qa 발 높이 한도 4×412/285 ≈ 5.8 안이라 예전 값 그대로)


def wake_slide(made: dict[str, np.ndarray], by_prefix: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
    """깨기(wake)는 끝 장을 서기 발에 맞춤(ref 29) — 첫 장 앉은 발 높이가 구석 졸기 반복과 SLIDE_MIN 넘게 다르면
    장마다 세로 오프셋을 첫 장 = 졸기 발 높이 → 끝 장 = 원래 값으로 고르게 옮김(30장 3초 동안 조금씩, 화면 1px 안팎씩).
    하얀 오프숄더(12-10): Flow 깨기 첫 장 앉은 바닥이 졸기보다 6 저장 px 높음 → 졸다 깰 때 툭(qa 4px)."""
    if "wake" not in by_prefix or "crouch" not in by_prefix:
        return {}
    cy = by_prefix["crouch"][1]
    sit = float(np.mean([foot(made[f"crouch_{i}"])[0] for i in CROUCH_LOOP])) - cy   # 놓인 바닥 틈(저장 px)
    names = sorted((n for n in made if n.rsplit("_", 1)[0] == "wake"), key=lambda n: int(n.rsplit("_", 1)[1]))
    wx, wy = by_prefix["wake"]
    need = foot(made[names[0]])[0] - sit   # 첫 장 세로 오프셋이 이 값이면 졸기와 같은 바닥
    if abs(need - wy) < SLIDE_MIN:
        return {}
    last = len(names) - 1
    return {n: (wx, round(wy + (need - wy) * (1 - i / last))) for i, n in enumerate(names)}


# 서기로 돌아가는 구간(쓰다듬기 끝 pet_out 12~29·깨기 0~29): 끝 장 머리가 서기보다 작게 찍힘(QA 12-10 — 하얀 오프숄더 pet_29 0.985·
# wake_29 0.98, 기본·프릴도 0.98~0.99) → 그 구간 장마다 drawScale을 첫 장 배율에서 끝 장 = 서기 머리 크기까지 고르게 올림.
# 발 밑 가운데 기준으로 키우므로 윗몸 높이도 같이 맞음(윗몸 dy ≈ 머리 차 × 키). 첫 장 배율은 그대로(깨기 첫 장 = 졸기에 맞춘 값).
END_MATCH = {"pet": range(12, 30), "wake": range(30)}
END_MIN = 0.003   # 이보다 작은 차이는 그대로


def end_scale(made: dict[str, np.ndarray], scale: dict[str, float]) -> dict[str, float]:
    """END_MATCH 구간 장 이름 → 그리기 배율(첫 장 = 동작 배율, 끝 장 = 서기 머리에 맞춘 배율)."""
    from scripts.silhouette import head_size

    out: dict[str, float] = {}
    for prefix, indices in END_MATCH.items():
        first = scale.get(prefix, 1.0)
        last = 1 / head_size(made["stand_0"], made[f"{prefix}_{indices[-1]}"])
        if abs(last - first) < END_MIN:
            continue
        n = len(indices) - 1
        out.update({f"{prefix}_{i}": round(first + (last - first) * j / n, 4) for j, i in enumerate(indices)})
    return out


END_LIFT_MAX = 2.0   # 저장 px — 끝 장 윗몸이 서기와 이보다 위아래로 다르면 구간 세로 오프셋을 고르게 옮김


def body_dy(image: np.ndarray, anchor: tuple[int, int], scale: float, stand: np.ndarray) -> float:
    """image를 anchor·그리기 배율(발 밑 가운데 기준)로 놓았을 때 서기 윗몸(머리끝~키 절반) 대비 세로 차(저장 px, +면 아래)."""
    def place(im: np.ndarray, ax: float, ay: float, k: float) -> np.ndarray:
        canvas = np.zeros((1000, 1000), np.float32)
        if k != 1.0:
            im = cv2.resize(im, (round(im.shape[1] * k), round(im.shape[0] * k)), interpolation=cv2.INTER_AREA)
        h, w = im.shape[:2]
        x0, y0 = 500 - w // 2 + round(ax * k), 1000 - 60 - h + round(ay * k)
        canvas[y0:y0 + h, x0:x0 + w] = im[..., 3] / 255.0
        return canvas

    a, b = place(image, *anchor, scale), place(stand, 0, 0, 1.0)
    rows = np.where(b.max(1) > 0.5)[0]
    top, mid = rows[0], rows[0] + (rows[-1] - rows[0]) // 2
    (_dx, dy), _ = cv2.phaseCorrelate(b[top:mid], a[top:mid])
    return float(dy)


def end_lift(made: dict[str, np.ndarray], table: dict[str, list], draw: dict[str, float]) -> dict[str, tuple[int, int]]:
    """END_MATCH 구간 끝 장 윗몸이 서기와 END_LIFT_MAX 넘게 위아래로 다르면 구간 장마다 세로 오프셋을 첫 장 0 → 끝 장 −차로 고르게
    (QA 12-10 — 하얀 오프숄더 깨기 끝 윗몸 +5 저장 px 아래, 서기로 바뀔 때 툭)."""
    out: dict[str, tuple[int, int]] = {}
    for prefix, indices in END_MATCH.items():
        last = f"{prefix}_{indices[-1]}"
        anchor = tuple(table.get(last, (0, 0)))
        dy = body_dy(made[last], anchor, draw.get(last, draw.get(prefix, 1.0)), made["stand_0"])
        if abs(dy) <= END_LIFT_MAX:
            continue
        n = len(indices) - 1
        for j, i in enumerate(indices):
            name = f"{prefix}_{i}"
            x, y = table.get(name, (0, 0))
            out[name] = (x, round(y - dy * j / n))
    return out


# 착지 연기(4_착지 12~16장 무렵): 원본 상자 끝까지 번져 좌우 끝이 세로 일자로 잘림(사용자 12-10 '양옆 가기 전에 안 보이는 게 나을 듯')
# → 아래 SMOKE_BAND 줄의 연기 빛깔(옅은 무채색) 픽셀만 상자 좌우 끝 SMOKE_EDGE 안에서 끝으로 갈수록 알파를 0까지(이안 길드 착지 먼지와
# 같은 방식). 인물(검은 신발·옷·진한 색)은 그대로 — 연기가 없는 장은 바뀌는 픽셀 없음.
SMOKE_BAND = 130
SMOKE_EDGE = 56
SMOKE_GAP = 8   # 상자 끝 여백(원본 상자 끝 = 그림 끝 8px 안)


def smoke_mask(image: np.ndarray) -> np.ndarray:
    """연기로 보고 옅게 할 픽셀 — 아래 띠의 옅은 무채색 덩어리 중 상자 끝(SMOKE_GAP + 8 안)까지 닿은 것만, 좌우 끝 SMOKE_EDGE 안.
    (다래 머리도 옅은 무채색이라 끝에 안 닿는 머리 끝은 그대로 — 연기가 없는 장은 바뀌는 픽셀 없음.)"""
    h, w = image.shape[:2]
    hsv = cv2.cvtColor(np.ascontiguousarray(image[..., :3]), cv2.COLOR_BGR2HSV)
    dist = np.minimum(np.arange(w), w - 1 - np.arange(w))[None, :]
    band = (np.arange(h) >= h - SMOKE_BAND)[:, None]
    pale = (hsv[..., 1] < 70) & (hsv[..., 2] > 110) & band & (image[..., 3] > 8)
    count, labels = cv2.connectedComponents(pale.astype(np.uint8))
    touching = np.unique(labels[pale & (dist < SMOKE_GAP + 8)])
    touching = touching[touching > 0]
    return np.isin(labels, touching) & (dist < SMOKE_EDGE) & (image[..., 3] > 0) if touching.size else np.zeros_like(pale)


def smoke_fade(image: np.ndarray) -> np.ndarray:
    w = image.shape[1]
    mask = smoke_mask(image)
    if not mask.any():
        return image
    dist = np.minimum(np.arange(w), w - 1 - np.arange(w)).astype(np.float32)
    ramp = np.broadcast_to(np.clip((dist - SMOKE_GAP) / (SMOKE_EDGE - SMOKE_GAP), 0, 1)[None, :], mask.shape)
    out = image.copy()
    alpha = out[..., 3].astype(np.float32)
    alpha[mask] *= ramp[mask]
    out[..., 3] = alpha.round().astype(np.uint8)
    return out


def sleepup_slide(made: dict[str, np.ndarray], by_prefix: dict[str, tuple[int, int]]) -> tuple[dict, dict]:
    """엎드려 깨기(sleepup, 끝 장 = 서기 발)는 첫 장이 엎드려 자기 장보다 ≈2.5% 크고 15 저장 px 옆·14 위에 놓여 자다 깰 때
    한 장에 자리가 바뀜(사용자 12-10 '잘 때에서 깨기로 바뀔 때 위치가 바뀜' — 클릭·시간 다 됨 둘 다 이 이음). 첫 장을
    자는 반복 끝 장(sleep_27)에 실루엣이 가장 잘 겹치는 배율·자리로 놓고 끝 장까지 고르게 원래 값으로(3초, wake_slide와 같은 방식).
    반환: (장 이름 → 놓는 오프셋, 장 이름 → 그리기 배율)."""
    from scripts.silhouette import best_scale

    if "sleepup" not in by_prefix or "sleep" not in by_prefix:
        return {}, {}
    names = sorted((n for n in made if n.rsplit("_", 1)[0] == "sleepup"), key=lambda n: int(n.rsplit("_", 1)[1]))
    ref = made[f"sleep_{FOLDERS['sleep'][1][-1]}"]
    first = made[names[0]]
    k0 = round(best_scale(ref, first, 0.85, 1.15, 61), 4)
    scaled = cv2.resize(first, (round(first.shape[1] * k0), round(first.shape[0] * k0)), interpolation=cv2.INTER_AREA)
    ox, oy = (v / k0 for v in _overlap_anchor(scaled, ref, by_prefix["sleep"]))
    wx, wy = by_prefix["sleepup"]
    last = len(names) - 1
    offsets = {n: (round(ox + (wx - ox) * j / last), round(oy + (wy - oy) * j / last)) for j, n in enumerate(names)}
    scales = {n: round(k0 + (1.0 - k0) * j / last, 4) for j, n in enumerate(names) if j < last}
    return offsets, scales


def talk_fix(made: dict[str, np.ndarray], talk: tuple[int, int]) -> dict[str, tuple[int, int]]:
    """말하기 고른 장(TALK_PICK)이 몸 장(talk_base)과 발 가로가 DRIFT_MAX 넘게 다르면 그 장만 몸 장 발 자리로(저장 px).
    하얀 오프숄더(12-10): Flow가 8·11번 장을 몸 장보다 9~10 저장 px 옆에 그림 → 말하다 옆으로 툭. 기본·프릴은 차이 ≤ 1.5라 그대로."""
    _by, bx = foot(made["talk_base_0"])
    out: dict[str, tuple[int, int]] = {}
    for key in TALK_PICK:
        name = f"talk_{key}_0"
        _fy, fx = foot(made[name])
        if abs(fx - bx) > DRIFT_MAX:
            out[name] = (talk[0] + round(bx - fx), talk[1])
    return out


def build(src=None, out=None, keep=KEEP, colors: bool = False, label: str = "다래", scale: dict | None = None,
          body_all: bool = False) -> None:
    """src(원본크기 폴더) → out(앱 폴더). 기본 옷: build(), 착장: build(FRILL_SRC, FRILL_OUT, {"card.png"}, colors=True)."""
    src, dest = src or SRC, out or OUT
    made = frames(src, colors)
    made.update({n: smoke_fade(im) for n, im in made.items() if n.startswith("land_")})
    for old in [*dest.glob("*.png"), *dest.glob("*.webp")]:
        if old.name not in keep:
            old.unlink()
    for name, image in sorted(made.items()):
        # 말하기 장은 무손실(101) — 입만 바뀌는 장끼리 몸 픽셀이 똑같아야 말할 때 몸이 지글거리지 않음
        quality = 101 if name.startswith("talk_") else WEBP_QUALITY
        ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, quality])
        if not ok:
            raise SystemExit(f"{name} WebP로 못 바꿨어요")
        (dest / f"{name}.webp").write_bytes(data.tobytes())
    by_prefix = anchors(made, src)
    by_prefix.update(body_fix(made, by_prefix, body_all))
    table = {}
    for name in sorted(made):
        prefix = name.rsplit("_", 1)[0]
        key = "talk" if prefix.startswith("talk_") else prefix
        if key in by_prefix and by_prefix[key] != (0, 0):
            table[name] = list(by_prefix[key])
    for name, offset in {**talk_fix(made, by_prefix.get("talk", (0, 0))), **wake_slide(made, by_prefix)}.items():
        table[name] = list(offset)
    draw = {**DRAW_SCALE, **(scale or {})}
    draw.update(end_scale(made, draw))
    up_offsets, up_scales = sleepup_slide(made, by_prefix)
    draw.update(up_scales)
    for name, offset in up_offsets.items():
        table[name] = list(offset)
    for name, offset in end_lift(made, table, draw).items():
        table[name] = list(offset)
    (dest / "anchors.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    stand_h = int(made["stand_0"].shape[0])   # 저장 그림 서 있는 키 — 앱(ui/pet_window)이 여기서 한 번만 줄임
    (dest / "frames.json").write_text(json.dumps({"standH": stand_h, "drawScale": draw}) + "\n", encoding="utf-8")
    from mabinogi_addon.character import brain
    from scripts.drag_steady import steady
    steady(dest, brain.DARE)   # 잡을 때 위로 튀지 않게(사용자 11-30) — 끌기 장 세로값만(착장도 같은 장 이름)
    add_below(dest)   # 끌기·착지 발이 창 아래로 나가는 만큼(QA 12-10)
    print(label, len(made), "anchors", {k: v for k, v in by_prefix.items()})


# 착장 '프릴 잠옷 원피스'(기획 11-30, 사용자 '기존 애니메이션을 옷만 바꿔'): 기본 옷 영상과 같은 폴더 구조·틀·인물 자리 → 같은 규칙으로
FRILL_SRC = ASSETS / "다래" / "의상" / "프릴 잠옷 원피스" / "원본크기"
FRILL_OUT = OUT / "outfits" / "frill_pajama"
# 착장 '하얀 오프숄더 프릴 원피스'(♥150, 기획 12-10 D27 — 기본 옷과 같은 상자·배율·틀). colors: 깨기 머리 잿빛(Flow) → 서 있기 머리색으로
WS_SRC = ASSETS / "다래" / "의상" / "하얀 오프숄더 프릴 원피스" / "원본크기"
WS_OUT = OUT / "outfits" / "white_offshoulder"
# 깨기 그리기 배율: 이 옷 깨기 영상은 끝 장(선 자세)이 서기보다 약 1.4% 작게 그려짐 — 기본 0.98이면 깨기 끝 → 서기 키 0.966(±3% 밖).
# 졸기 → 깨기 첫 장 머리(0.99부터 0.95)와 둘 다 통과하는 0.986~0.988의 가운데(12-10)
WS_SCALE = {"wake": 0.987}


def main() -> None:
    build()
    build(FRILL_SRC, FRILL_OUT, {"card.png"}, colors=True, label="다래 프릴 잠옷")
    build(WS_SRC, WS_OUT, {"card.png"}, colors=True, label="다래 하얀 오프숄더", scale=WS_SCALE, body_all=True)


if __name__ == "__main__":
    main()
