"""보스 체력바 인식 — 찾기와 읽기가 한 단계(docs/boss-read-spec.md, 사용자 01-01 '아예 새로 만든다면').

화면 아래 가운데의 좁은 띠에서 '%' 글자를 찾고, 그 왼쪽 숫자(정수 1~3자리 . 소수 두 자리)와 이름을 읽는다. 숫자가 읽히면 그 자리가 보스바다.
바 색·기억한 영역에 기대지 않으므로 체력이 0%여도, 바가 한두 줄 오르내려도 같은 방법으로 읽힌다.
모양이 다르거나 한 글자라도 애매하면 그 바는 없는 것으로 본다(틀린 값보다 안전).

`find`는 그림 한 장만 보는 함수(상태 없음), `BossReader`는 어디를 찍을지·배율·이름을 기억하는 쪽. 오버레이·패턴 알림·'보스바가 보일 때만'·
디버프 줄 자리·자동 찾기가 모두 이 결과 하나를 쓴다.
"""
from __future__ import annotations

from functools import lru_cache
from typing import NamedTuple

import cv2
import numpy as np

from .. import paths
from ..image_io import imread
from . import bar_scale, boss_name_matcher, boss_row

BAR_W, BAR_H = bar_scale.BAR_W, bar_scale.BAR_H
SIDE = 24            # 바가 화면 가운데에서 벗어날 수 있는 거리(100% px, 실측 ±6)
BOTTOM = 0.45        # 화면 아래 이만큼에서 찾는다(실측: 아래에서 182~263px × 배율)
UP = 340             # 그리고 적어도 이만큼(100% px — 바 윗변 263 + 위로 밀려난 두 줄)
PERCENT_MIN = 0.60   # '%' 글자 닮은 정도 — 낮게 두고 숫자 모양으로 거른다
PERCENT_RIGHT = 80   # '%'는 띠 오른쪽 끝에서 이 안(100% px)
EDGE = 6             # 조각이 바 위아래를 이만큼 잘라도 읽는다
ROW_GAP = 12         # 같은 바의 '%'로 보는 세로 거리
MAX_BARS = 6

# ---- 숫자 ----
INK_V = (150, 125, 110)     # 흰 글자 밝기(가장자리 흐림 때문에 여러 값으로 보고 닮은 정도를 평균)
INK_LEVELS = (0.50, 0.60, 0.70)  # 그 조각의 바탕(중앙값)~가장 밝은 값 사이 — 흰 막·이펙트가 덮여도 글자만 남는다
SAT_MAX = 110
TEXT_W = 100                # 바 오른쪽 끝에서 '100.00 %'까지 + 여유(실측 92)
GLYPH_H = (12.0, 16.5)      # 숫자 높이(실측 13~15). 배율은 왼쪽 테두리로 확인하므로 여기서는 넉넉히
ACCEPT, MARGIN = 0.70, 0.06
_CANVAS = (24, 18)

# ---- 이름 ----
NAME_MIN = 0.60
NAME_LONGER = 0.93          # 최고 점수의 이만큼 안이면 더 긴 이름(레넨의 미이르 / 레넨의 미이르: 회한)
NAME_INK = (0.01, 0.5)      # 이름 칸에서 글자가 차지하는 비율 — 글자가 없으면 보스바가 아니다

BORDER_MIN = 20             # 왼쪽 끝 세로 테두리가 안쪽보다 이만큼 어두우면 그 배율이 맞다(맞는 배율 24 이상, 틀린 배율 거의 14 이하)


class Bar(NamedTuple):
    x: int
    y: int
    w: int
    h: int
    whole: int
    frac: str
    boss: str | None = None      # 등록 보스 id(아니면 None)
    border: float = 0.0          # 왼쪽 테두리 진하기(배율 확인)

    @property
    def box(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.w, self.h


class _Percent(NamedTuple):
    image: np.ndarray
    right: int       # '%' 오른쪽 끝이 바 오른쪽 끝에서 떨어진 거리
    top: int         # '%' 윗변이 바 윗변에서 떨어진 거리
    text: float      # 글자 크기(보통 글자 = 1)


@lru_cache(maxsize=1)
def _percents() -> tuple[_Percent, ...]:
    folder = paths.resource_dir() / "boss_percent"
    out = []
    for name, right, top, text in (("normal.png", 10, 12, 1.0), ("small.png", 7, 10, 0.82)):
        image = imread(folder / name, cv2.IMREAD_GRAYSCALE)
        if image is not None:
            out.append(_Percent(image, right, top, text))
    return tuple(out)


def _darkest(image: np.ndarray) -> np.ndarray:
    """세 색 중 가장 어두운 값 — 흰 글자만 밝게 남는다."""
    b, g, r = cv2.split(image)
    return cv2.min(cv2.min(b, g), r)


def _fit(glyph: np.ndarray) -> np.ndarray:
    """글자 조각(0/1) → 비율을 지켜 같은 칸에 넣고 살짝 흐리게 한 단위 벡터."""
    h, w = glyph.shape
    scale = min(20 / h, 14 / w)
    nh, nw = max(1, round(h * scale)), max(1, round(w * scale))
    canvas = np.zeros(_CANVAS, np.float32)
    top, left = (_CANVAS[0] - nh) // 2, (_CANVAS[1] - nw) // 2
    canvas[top:top + nh, left:left + nw] = cv2.resize(glyph.astype(np.float32), (nw, nh), interpolation=cv2.INTER_AREA)
    flat = cv2.GaussianBlur(canvas, (5, 5), 1.2).ravel()
    flat -= flat.mean()
    return flat / (np.linalg.norm(flat) + 1e-6)


def digit_images() -> list[tuple[int, np.ndarray]]:
    """(숫자, 글자 그림) — assets/boss_hp_digits/gray_d<숫자>_<번호>.png."""
    out = []
    for path in sorted((paths.resource_dir() / "boss_hp_digits").glob("gray_d*_*.png")):
        image = imread(path, cv2.IMREAD_GRAYSCALE)
        if image is not None:
            out.append((int(path.stem[6]), image))
    return out


@lru_cache(maxsize=2)
def _references(small: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """흰 글자 숫자 표본(100% 화면에서 자른 것). small = 글자가 작게 그려지는 화면 — '1'에 받침이 있는 글꼴이라 그 표본을 더한다."""
    pairs = [(digit, _fit(sample > 127)) for digit, sample in digit_images()]
    serif = imread(paths.resource_dir() / "boss_percent" / "small_1.png", cv2.IMREAD_GRAYSCALE) if small else None
    if serif is not None:
        pairs.append((1, _fit(serif > 127)))
    return np.array([d for d, _ in pairs]), np.stack([v for _, v in pairs])


def _glyphs(ink: np.ndarray, scale: float):
    """글자 줄에서 왼쪽부터 (숫자 조각들, 점 앞 숫자 개수). '정수 . 소수 두 자리 %' 모양이 아니면 None."""
    rows = np.flatnonzero(ink.sum(axis=1) >= 2)
    if not rows.size:
        return None
    parts = np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1)
    line = max(parts, key=len)
    text = ink[max(0, line[0] - 1):line[-1] + 2]
    edges = np.diff(np.pad(text.any(axis=0).astype(np.int8), 1))
    boxes = []
    for x0, x1 in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
        ys = np.flatnonzero(text[:, x0:x1].any(axis=1))
        boxes.append((x0, x1, ys[0], ys[-1] + 1))
    kinds = []
    for x0, x1, y0, y1 in boxes:
        h, w = y1 - y0, x1 - x0
        if GLYPH_H[0] * scale <= h <= GLYPH_H[1] * scale and 2 * scale <= w <= 11 * scale:
            kinds.append("d")
        elif h <= 4.5 * scale and w <= 4.5 * scale and y1 >= text.shape[0] * 0.7:
            kinds.append(".")
        else:
            kinds.append("x")
    if kinds.count(".") != 1:
        return None
    dot = first = kinds.index(".")
    while first > 0 and kinds[first - 1] == "d" and boxes[first][0] - boxes[first - 1][1] <= 7 * scale:
        first -= 1
    if not 1 <= dot - first <= 3 or first > 0 and boxes[first][0] - boxes[first - 1][1] <= 9 * scale:
        return None  # 정수가 없거나, 바로 왼쪽에 알 수 없는 조각이 붙어 있음(앞자리를 빠뜨렸을 수 있음)
    if kinds[dot + 1:dot + 3] != ["d", "d"] or len(boxes) <= dot + 3:
        return None  # 소수 두 자리 뒤에 %가 있어야
    if boxes[dot + 3][0] - boxes[dot + 2][1] < 2.5 * scale:
        return None
    return [text[y0:y1, x0:x1] for x0, x1, y0, y1 in boxes[first:dot] + boxes[dot + 1:dot + 3]], dot - first


def _vote(inks, scale: float, small: bool) -> tuple[int, str] | None:
    labels, refs = _references(small)
    totals: dict[int, list] = {}
    for ink in inks:
        found = _glyphs(ink, scale)
        if found is None:
            continue
        glyphs, count = found
        scores = np.stack([_fit(g) for g in glyphs]) @ refs.T
        totals.setdefault(count, []).append(np.stack([scores[:, labels == d].max(axis=1) for d in range(10)], axis=1))
    if len(totals) != 1:
        return None  # 못 봤거나 기준마다 자릿수가 다름
    (count, parts), = totals.items()
    mean = np.mean(parts, axis=0)
    ranked = np.sort(mean, axis=1)
    if ranked[:, -1].min() < ACCEPT or (ranked[:, -1] - ranked[:, -2]).min() < MARGIN:
        return None
    text = "".join(map(str, mean.argmax(axis=1)))
    whole, frac = text[:count], text[count:]
    if count > 1 and whole[0] == "0" or int(whole) > 100 or int(whole) == 100 and frac != "00":
        return None
    return int(whole), frac


def read_digits(crop: np.ndarray, scale: float = 1.0, *, small: bool = False) -> tuple[int, str] | None:
    """보스바 조각(오른쪽 끝 = 바 오른쪽 끝, 그려진 크기 그대로) → (정수 %, 소수 두 자리). 두 밝기 기준이 다르게 읽으면 None."""
    if crop is None or crop.ndim != 3 or crop.size == 0:
        return None
    h = crop.shape[0]
    area = np.ascontiguousarray(crop[round(h * 0.12):round(h * 0.90), max(0, crop.shape[1] - round(TEXT_W * scale)):])
    hsv = cv2.cvtColor(area, cv2.COLOR_BGR2HSV)
    flat = hsv[:, :, 1] < SAT_MAX
    fixed = _vote([flat & (hsv[:, :, 2] >= value) for value in INK_V], scale, small)
    dark = _darkest(area).astype(np.float32)
    low, high = np.percentile(dark, (50, 99.3))
    fitted = None if high - low < 50 else _vote([dark >= low + (high - low) * level for level in INK_LEVELS], scale, small)
    if fixed is None or fitted is None:
        return fixed or fitted
    return fixed if fixed == fitted else None


@lru_cache(maxsize=1)
def _names() -> dict[str, list[np.ndarray]]:
    """등록 보스 이름 + 보스가 아닌 바(어둠의 에르그 — '-'로 시작)의 글자 그림."""
    samples = {**boss_name_matcher.name_images(), **{f"-{key}": [image] for key, image in boss_name_matcher.auxiliary_images().items()}}
    out = {}
    for key, images in samples.items():
        out[key] = []
        for image in images:
            ys, xs = np.nonzero(image > 127)
            tight = image[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
            out[key].append(cv2.GaussianBlur(cv2.copyMakeBorder(tight, 2, 2, 3, 3, cv2.BORDER_CONSTANT), (0, 0), 0.5))
    return out


def _name_image(bar: np.ndarray) -> np.ndarray | None:
    """이름 칸(100% 크기 바 조각의 왼쪽 60%)을 바탕~가장 밝은 값으로 맞춘 밝기 그림. 글자가 없으면 None."""
    left = _darkest(np.ascontiguousarray(bar[:, :int(bar.shape[1] * 0.60)])).astype(np.float32)
    low, high = np.percentile(left[6:-5], (50, 99))
    if high - low < 40:
        return None
    image = (np.clip((left - low) / (high - low), 0, 1) * 255).astype(np.uint8)
    return image if NAME_INK[0] < float((image[7:-6, 6:] > 150).mean()) < NAME_INK[1] else None


def _name_of(image: np.ndarray) -> str | None:
    best: dict[str, tuple[float, int]] = {}
    for key, samples in _names().items():
        for sample in samples:
            if sample.shape[0] <= image.shape[0] and sample.shape[1] <= image.shape[1]:
                score = float(cv2.matchTemplate(image, sample, cv2.TM_CCOEFF_NORMED).max())
                best[key] = max(best.get(key, (-1.0, 0)), (score, sample.shape[1]))
    if not best:
        return None
    top = max(score for score, _ in best.values())
    key = max((k for k in best if best[k][0] >= top * NAME_LONGER), key=lambda k: best[k][1])
    return key if best[key][0] >= NAME_MIN else None


def _border(strip: np.ndarray, right: int, y: int, scale: float) -> float:
    """바 왼쪽 끝 세로 테두리가 안쪽보다 얼마나 어두운가. 배율이 틀리면(5%에 26px) 그 자리에 줄이 없다."""
    h, reach, thick = round(BAR_H * scale), round(3 * scale), round(3 * scale)
    x, trim = right - round(BAR_W * scale), round(7 * scale)
    if x - reach - 1 < 0:
        return 0.0
    gray = cv2.cvtColor(np.ascontiguousarray(strip[y + trim:y + h - trim, x - reach - 1:x + reach + round(6 * scale)]),
                        cv2.COLOR_BGR2GRAY).astype(np.float32)
    mean, spread = gray.mean(axis=0), gray.std(axis=0)
    best = 0.0
    for j in range(1, 2 * reach + 2):
        inside = slice(j + 1 + round(scale), j + 1 + round(scale) + thick)
        if spread[j] < 12 and spread[inside].max() < 12:
            best = max(best, float(mean[inside].min() - mean[j]))
    return best


def find(strip: np.ndarray, scale: float = 1.0, *, names: bool = True) -> list[Bar]:
    """strip(바 오른쪽 끝이 strip 오른쪽 80px × 배율 안에 오는 조각)에서 보이는 보스바를 위에서부터. 좌표는 strip 기준.
    보스가 아닌 바(어둠의 에르그)는 뺀다. names=False면 이름을 보지 않는다(이때는 보조 바도 함께 나온다)."""
    if strip is None or strip.ndim != 3 or strip.shape[1] < 120 * scale or strip.shape[0] < 20 * scale:
        return []
    w, h = round(BAR_W * scale), round(BAR_H * scale)
    edge = round(EDGE * scale)  # 바 위아래가 몇 px 잘린 조각(영역이 바와 어긋남)도 글자만 다 있으면 읽는다
    strip = cv2.copyMakeBorder(strip, edge, edge, 0, 0, cv2.BORDER_REPLICATE)
    left = max(0, strip.shape[1] - round(PERCENT_RIGHT * scale))
    dark = _darkest(strip[:, left:])
    bars: list[Bar] = []
    for mark in _percents():
        image = mark.image if scale == 1.0 else cv2.resize(mark.image, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
        scores = cv2.matchTemplate(dark, image, cv2.TM_CCOEFF_NORMED)
        for _ in range(MAX_BARS):
            _, score, _, (px, py) = cv2.minMaxLoc(scores)
            if score < PERCENT_MIN:
                break
            scores[max(0, py - round(ROW_GAP * scale)):py + round(ROW_GAP * scale)] = -1
            right = left + px + image.shape[1] + round(mark.right * scale)
            y = py - round(mark.top * scale)
            if y < 0 or y + h > strip.shape[0] or any(abs(y - edge - b.y) < ROW_GAP * scale for b in bars):
                continue
            x = max(0, right - w)
            value = read_digits(strip[y:y + h, x:right], scale * mark.text, small=mark.text != 1.0)
            if value is None:
                continue
            boss = None
            if names:
                is_bar, boss = name_at(strip[y:y + h, x:right], scale)
                if not is_bar:
                    continue
            bars.append(Bar(x, y - edge, min(right, strip.shape[1]) - x, h, *value, boss, _border(strip, right, y, scale)))
    return sorted(bars, key=lambda b: b.y)


def name_at(crop: np.ndarray, scale: float = 1.0) -> tuple[bool, str | None]:
    """보스바 조각 → (보스바인가, 등록 보스 id). 이름 글자가 없거나 보조 바(어둠의 에르그)면 보스바가 아니다."""
    image = _name_image(bar_scale.resize(crop, scale, cv2.INTER_AREA))
    if image is None:
        return False, None
    boss = _name_of(image)
    return (False, None) if boss is not None and boss.startswith("-") else (True, boss)


# ---- 화면에서 --------------------------------------------------------------------------------------------------------
NEAR = 100                                  # 자리를 아는 동안 보는 위아래 거리(100% px) — 바가 두 줄(약 70px) 오르내려도 안
COARSE = (1.0, 1.15, 1.35, 1.6, 1.9)        # 배율을 모를 때 먼저 대 보는 크기(글자는 ±10%까지 읽힌다) → 읽히면 둘레를 5%씩 왼쪽 테두리로 확인
SCALES = tuple(round(bar_scale.MIN + bar_scale.STEP * i, 2)
               for i in range(round((bar_scale.MAX - bar_scale.MIN) / bar_scale.STEP) + 1))


def _strip(frame: np.ndarray, middle: float, scale: float, top: int = 0, bottom: int | None = None):
    """frame에서 바가 있을 세로 띠(가로 가운데 middle) → (조각, 왼쪽, 위쪽). find는 오른쪽 끝을 기준으로 보므로 오른쪽이 잘리면 안 된다."""
    half = (BAR_W / 2 + SIDE) * scale
    left, right = max(0, round(middle - half)), min(frame.shape[1], round(middle + half))
    return frame[max(0, top):bottom, left:right], left, max(0, top)


def _reach(height: int, scale: float) -> int:
    """화면 아래에서 얼마나 위까지 보나 — 낮은 화면에 인터페이스를 키우면 45%보다 위로 올라간다."""
    return min(height, round(max(height * BOTTOM, UP * scale)))


def _moved(bar: Bar, left: int, top: int) -> Bar:
    return bar._replace(x=bar.x + left, y=bar.y + top)


def _search(frame, middle, scale, names=True, top=0, bottom=None) -> list[Bar]:
    strip, left, above = _strip(frame, middle, scale, top, bottom)
    return [_moved(bar, left, above) for bar in find(strip, scale, names=names)]


def _sized(frame: np.ndarray, bar: Bar, scale: float, middle: float) -> tuple[float, Bar] | None:
    """scale로 읽은 바의 진짜 배율 — 그 크기로도 읽히고 왼쪽 테두리가 맞는 것. 테두리가 안 보이면 바가 화면 가운데(middle, 실측 ±6px)에
    오는 크기. 둘 다 아니면 None."""
    right, reach, best = bar.x + bar.w, 30 * scale, None
    for other in SCALES:
        if abs(other / scale - 1) > 0.16:
            continue
        for got in _search(frame, right - BAR_W * other / 2, other, top=round(bar.y - reach), bottom=round(bar.y + bar.h + reach)):
            off = abs(got.x + got.w / 2 - middle)
            bordered, centred = got.border >= BORDER_MIN, off <= BAR_W * bar_scale.STEP / 4  # 테두리 · 가운데(배율 반 칸 안)
            score = bordered + centred, centred, got.border if bordered else 0, -off
            if score[0] and (best is None or score > best[0]):
                best = score, other, got
    return None if best is None else best[1:]


def assets() -> dict[str, np.ndarray]:
    """자동 찾기 진단 기록용 — 이 인식이 쓰는 기준 그림."""
    out = {f"digit_{digit}_{i}": image for i, (digit, image) in enumerate(digit_images())}
    out.update({f"auxiliary_name_{key}": image for key, image in boss_name_matcher.auxiliary_images().items()})
    out.update({f"percent_{name}": mark.image for name, mark in zip(("normal", "small"), _percents())})
    return out


def locate(frame: np.ndarray, scale: float = 1.0, trace: dict | None = None, *, strip: bool = False) -> tuple[Bar, float] | None:
    """게임 화면 한 장(strip이면 `strip_area`로 찍은 띠)에서 보스바(맨 위)와 배율. 지금 배율 먼저, 안 보이면 다른 크기도. 보스바가 없으면 None. trace = 진단 기록."""
    found = _locate(frame, scale, strip)
    covered = found is not None and _row_above(frame, *found)
    if covered:
        found = None
    if trace is not None:
        trace.update(transforms=["darkest channel", "percent glyph match", "digit glyphs", "name text"],
                     thresholds={"percent_min": PERCENT_MIN, "digit_accept": ACCEPT, "digit_margin": MARGIN, "name_min": NAME_MIN,
                                 "border_min": BORDER_MIN},
                     candidates=[] if found is None else [{"box": list(found[0].box), "percent": f"{found[0].whole}.{found[0].frac}",
                                                           "boss": found[0].boss, "scale": found[1]}],
                     rejection="upper_row_unreadable" if covered else "no_percent_row" if found is None else None)
    return found


def _row_above(frame: np.ndarray, bar: Bar, scale: float) -> bool:
    """읽은 바 위에 글자를 못 읽은 바가 하나 더 있나 — 그것이 보스이고 디버프도 그 위에 있다. 아랫줄을 잡으면 안 된다."""
    edge = round(8 * scale)
    own = frame[max(0, bar.y - edge):bar.y + bar.h + edge, bar.x:bar.x + bar.w]
    if boss_row.find(own, own.shape[0] / 2, scale) is None:
        return False  # 이 바의 테두리부터 안 보이는 화면 — 테두리로는 줄을 알 수 없다
    top = max(0, round(bar.y - NEAR * scale))
    offset = boss_row.find(frame[top:bar.y + bar.h + round(NEAR * scale), bar.x:bar.x + bar.w], bar.y + bar.h / 2 - top, scale)
    return offset is not None and offset < -boss_row.STAY * scale


def _locate(frame, scale, strip=False) -> tuple[Bar, float] | None:
    if frame is None or frame.ndim != 3 or min(frame.shape[:2]) < 40:
        return None
    middle, height = frame.shape[1] / 2, frame.shape[0]
    for size in (scale, *(s for s in COARSE if s != scale)):
        bars = _search(frame, middle, size, top=0 if strip else height - _reach(height, size))
        if not bars:
            continue
        if bars[0].border >= BORDER_MIN and size == scale:
            return bars[0], size
        found = _sized(frame, bars[0], size, middle)
        if found is not None:
            return found[1], found[0]
        if size == scale:
            return bars[0], size  # 테두리가 안 보이는 화면(창 모드 1080 등) — 쓰던 배율 그대로
    return None


def strip_area(window, scale: float) -> tuple[int, int, int, int]:
    """게임 창(왼쪽, 위, 오른쪽, 아래)에서 보스바가 있을 수 있는 아래 가운데 띠(x, y, w, h) — scale 이하 크기가 모두 들게."""
    left, top, right, bottom = window
    half = min((right - left) / 2, (BAR_W / 2 + SIDE) * scale)
    start = max(top, bottom - _reach(bottom - top, scale))
    return round((left + right) / 2 - half), start, round(2 * half), bottom - start


class Reading(NamedTuple):
    bar: Bar | None = None      # 보스바(맨 위, 화면 좌표). 처음 나타난 첫 판독이면 None(unsure)
    unsure: bool = False        # 이번에 처음 읽힘 — 다음에도 같은 자리면 보인다
    hidden: bool = False        # 바 위에 못 읽은 바가 하나 더 있음(윗줄이 보스 — 아랫줄 값으로 내려가지 않는다)
    row: int = 0                # 보스바가 기준 자리보다 몇 px 아래인가
    scale: float | None = None  # 다른 배율로 확인됨


class _Name(NamedTuple):
    y: int
    whole: int
    boss: str | None
    looked: float    # 이름 칸을 본 때
    seen: float      # 이름이 마지막으로 읽힌 때


class BossReader:
    """틱마다: `look()`이 찍을 곳을 정하고 → 찍은 그림을 `read()`에. 찍기·스레드는 부르는 쪽 일(한 번에 하나씩만 부른다)."""

    WHOLE_EVERY = 3     # 안 보이는 동안 이만큼에 한 번은 띠 전체
    NAME_EVERY = 1.0    # 이름은 1초에 한 번(바가 나타나거나 움직이거나 값이 튀면 바로)
    KEEP = 1.8          # 이만큼 못 읽으면 사라진 것 — 다시 나타나면 두 번 확인. 이름도 그동안은 잠깐 가려진 것으로 본다
    SAME = 3            # 같은 자리(px)
    HOLD = 6.0          # 아랫줄에 이름 모르는 바만 보일 때 윗줄 보스를 기다리는 시간
    JUMP = 5            # 값이 이보다 크게 바뀌면 다른 바일 수 있다 → 이름을 다시 본다

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.spot: tuple[int, int] | None = None   # 마지막으로 읽은 보스바 (가로 가운데, 윗변)
        self.row = 0
        self._home = None
        self._misses = 0
        self._last_ok: float | None = None         # 확인된 보스바를 마지막으로 읽은 때
        self._boss: tuple[str | None, int, float] | None = None  # 그 보스바의 (이름, 값, 읽은 때)
        self._first: tuple[int, int] | None = None  # 한 번 읽힌 자리
        self._name: _Name | None = None
        self._count = 0
        self._turn = 0

    def wants_whole(self) -> bool:
        return self._misses % self.WHOLE_EVERY == 1

    def look(self, home, scale: float = 1.0, game=None) -> tuple[int, int, int, int]:
        """찍을 곳(x, y, w, h). home = 기준 자리, game = 게임 창(왼쪽, 위, 오른쪽, 아래) — 주면 띠 전체(가장 큰 배율까지 들게)."""
        if self._home != tuple(home):
            self.reset()
            self._home = tuple(home)
        x, y, w, h = home
        if game is not None and game[2] - game[0] >= 400:
            return strip_area(game, bar_scale.MAX)
        middle, top = self.spot or (x + w / 2, y + h / 2 - BAR_H * scale / 2 + self.row)
        half, reach = (BAR_W / 2 + SIDE) * scale, NEAR * scale
        start = max(0, round(top - reach))
        return max(0, round(middle - half)), start, round(2 * half), round(top + BAR_H * scale + reach) - start

    def read(self, frame: np.ndarray, area, scale: float, now: float, whole: bool = False) -> Reading:
        x0, y0 = area[:2]
        if self._last_ok is not None and now - self._last_ok > self.KEEP:
            self._last_ok = None
        middle = area[2] / 2
        if not whole and self.spot is not None:
            middle = self.spot[0] - x0
        elif not whole:
            middle = self._home[0] + self._home[2] / 2 - x0
        changed = None
        bars = self._named(frame, _search(frame, middle, scale, names=False), scale, now)
        if whole:
            if not bars:
                sizes = [s for s in COARSE if s != scale]
                self._turn += 1
                size = sizes[(self._turn - 1) % len(sizes)]  # 100%에 가까운(흔한) 크기부터
                other = _search(frame, middle, size)
                sized = _sized(frame, other[0], size, middle) if other else None
            else:
                sized = _sized(frame, bars[0], scale, middle) if bars[0].border < BORDER_MIN else None
            if sized is not None and sized[0] != scale:
                changed, bar = sized
                bars, scale = [bar], changed
        home_middle = self._home[1] + self._home[3] / 2 - y0
        top = bars[0] if bars else None
        hidden = False
        known = self.spot is not None and top is not None and abs(top.y + y0 - self.spot[1]) <= self.SAME
        if not known and changed is None:
            # 글자가 안 읽혀도 바 테두리로 줄은 안다. 읽은 바보다 위에 바가 하나 더 있으면 그것이 보스다
            upper = self._frame_row(frame, top, middle, home_middle, scale)
            if top is None:
                # 테두리만으로는 위로만 옮긴다 — 아래 바 테두리만 보이는 것은 윗바 테두리가 이펙트에 가려진 것일 수 있다(QA 01-01)
                self.row = self.row if upper is None else min(self.row, upper)
            elif upper is not None and upper < self._row_of(top, home_middle, scale) - boss_row.STAY * scale:
                hidden, self.row, top = True, upper, None
            elif changed is None and self._below(top, y0, scale, now):
                hidden, top = True, None
        if top is None:
            self._misses += 1
            self._first = None
            return Reading(hidden=hidden, row=self.row)
        self.row = self._row_of(top, home_middle, scale)
        bar = _moved(top, x0, y0)
        self.spot = (round(bar.x + bar.w / 2), bar.y)
        self._misses = 1 if top.border < BORDER_MIN and changed is None and self._last_ok is None and not whole else 0  # 배율을 띠 전체에서 확인
        near_first = self._first is not None and abs(self._first[1] - bar.y) <= self.SAME and abs(self._first[0] - self.spot[0]) <= self.SAME
        self._first = self.spot
        if self._last_ok is None and not near_first:
            return Reading(unsure=True, row=self.row, scale=changed)
        self._last_ok = now
        self._boss = bar.boss, bar.whole, now
        return Reading(bar, row=self.row, scale=changed)

    def _below(self, bar: Bar, y0: int, scale: float, now: float) -> bool:
        """읽던 보스바보다 아래에서만 읽힌 이 바가 다른 바(고대의 의지 등)인가 — 윗줄 보스가 가려진 것이니 내려가지 않는다.
        내려가는 근거: 등록된 보스 이름이거나, 이름 모르는 보스의 체력이 그대로 이어짐. 윗줄 보스가 끝난 뒤에는 HOLD가 지나면 받아들인다."""
        if self._boss is None or self.spot is None or bar.y + y0 - self.spot[1] <= boss_row.STAY * scale:
            return False
        boss, whole, at = self._boss
        if bar.boss is not None or boss is None and abs(bar.whole - whole) <= self.JUMP:
            return False
        return now - at <= self.HOLD

    @staticmethod
    def _row_of(bar: Bar, home_middle: float, scale: float) -> int:
        offset = bar.y + bar.h / 2 - home_middle
        return 0 if abs(offset) <= boss_row.STAY * scale else round(offset)

    @staticmethod
    def _frame_row(frame, bar, middle, home_middle, scale) -> int | None:
        w = round(BAR_W * scale)
        x = bar.x if bar is not None else max(0, round(middle - w / 2))
        return boss_row.find(frame[:, x:x + w], home_middle, scale)

    def _named(self, frame, bars: list[Bar], scale: float, now: float) -> list[Bar]:
        """위에서부터 이름을 확인해 맨 위 보스바 하나(없으면 빈 목록). 보조 바·글자 없는 것은 건너뛴다."""
        known, self._name = self._name if len(bars) == self._count else None, None
        self._count = len(bars)
        for bar in bars:
            same = known is not None and abs(known.y - bar.y) <= self.SAME and abs(known.whole - bar.whole) <= self.JUMP
            if same and now - known.looked < self.NAME_EVERY and known.seen == known.looked:
                boss, looked, seen = known.boss, known.looked, known.seen
            else:
                is_bar, boss = name_at(frame[max(0, bar.y):bar.y + bar.h, bar.x:bar.x + bar.w], scale)
                looked = seen = now
                if boss is None and same and known.boss is not None and now - known.seen <= self.KEEP:
                    is_bar, boss, seen = True, known.boss, known.seen  # 이펙트에 잠깐 가려짐 — 다음 틱에 다시 본다
                if not is_bar:
                    continue
            self._name = _Name(bar.y, bar.whole, boss, looked, seen)
            return [bar._replace(boss=boss)]
        return []
