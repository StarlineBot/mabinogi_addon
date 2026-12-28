"""보스 체력바 영역 자동 찾기 (전체 화면에서 위치 검출).

보스바는 채움 색이 HP 단계별로 바뀌고(보라>파랑>노랑>빨강 …) 보스마다 이름·폭이 달라서
'색'으로는 못 잡는다. 대신 **구조**로 구분한다 — 화면 하단 메뉴바 위에 뜨는,
**하나의 연속된 솔리드 가로 바**다. 자동 찾기는 설정 시 1회만, 보스 첫 노출(고HP) 때
쓰므로 그걸로 충분하다.

왜 '채도 덩어리(연결 컴포넌트)'가 아니라 '행(行) 특징'으로 바꿨나 — 보스바 옆에 추가
단축바·채팅창·버프 아이콘이 붙으면, 채도 마스크를 가로로 이어(close) 연결 컴포넌트로
잡는 방식은 그것들이 바와 한 덩어리로 합쳐져 크기 필터에서 탈락한다(제보 화면: 바+단축바가
h=85로 묶여 None). 그래서 **주변 UI 배치와 무관하게** 바 '자체 특징'으로 찾는다:

1. 화면 하단(y > 72%)에서 **행마다 '채도 픽셀의 최장 가로 연속 길이'**를 구한다.
2. 그 길이가 화면폭 18% 이상인 행 = 바의 **가장자리 행**(글자가 없어 한 줄로 쭉 이어짐).
   아이콘·단축바·채팅은 이런 긴 가로 연속이 없어 씨앗이 되지 않는다.
3. 씨앗 행의 좌우 범위 안에서 **채움 비율 ≥ 0.45 인 연속 행**을 위아래로 확장 = 바 높이
   (글자 행도 바 색이 비쳐 ≥0.45라 포함, 아래 다른 바(펠롬 에르그)와는 얇은 경계 행에서 끊김).
4. 그 띠의 가장자리 행들(최장 연속 ≥ 띠 최대의 90%)의 시작/끝 **중앙값**으로 좌우 끝을 정한다
   (글자·채팅이 섞인 행에 휘둘리지 않음).
5. 높이·납작 비율 필터 → 높이 정규화 → make_validator(이름 글자 + % 판독) 검증.

여러 개면 폭 큰 것 우선(같으면 위쪽 = 보스 HP바가 에르그 바 위). 없으면 None.
"""

from __future__ import annotations

import cv2
import numpy as np

from .. import paths
from ..image_io import imread


def auxiliary_name_templates() -> dict[str, np.ndarray]:
    image = imread(paths.resource_dir() / "boss_auxiliary/erg.png", cv2.IMREAD_GRAYSCALE)
    return {} if image is None else {"erg": cv2.threshold(image, 127, 255, cv2.THRESH_BINARY)[1]}


_AUXILIARY_NAMES = auxiliary_name_templates()
_AUXILIARY_NAME_THRESHOLD = .8
_AUXILIARY_STEP = 34 / 1440


def _is_auxiliary_bar(sub, names) -> bool:
    gray = cv2.cvtColor(sub[:, :int(sub.shape[1] * .60)], cv2.COLOR_BGR2GRAY)
    binary = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY)[1]
    return any(template.shape[0] <= binary.shape[0] and template.shape[1] <= binary.shape[1]
               and float(cv2.matchTemplate(binary, template, cv2.TM_CCOEFF_NORMED).max()) >= _AUXILIARY_NAME_THRESHOLD
               for template in names.values())

_SAT_MIN = 90
_VAL_MIN = 80
# 크기 기준은 화면 높이와 무관한 고정 픽셀(기준 2560×1440 값). 게임 UI는 화면 크기에 따라 커지거나
# 작아지지 않는다 — 4K(0.30.1 QA)·2560×1440·1410 창·1080 화면 창 모드(0.31.2 QA, image01) 모두 보스바 521×37.
# 예전엔 화면 비율이라 4K에서 최소 폭 691px(후보 0개), 0.30.1~0.31.1은 1440 미만만 비율이라 1080 화면에서
# 바를 28px로 줄여 HP를 못 읽었다(보스 패턴 알림 안 뜸).
_REF_H, _REF_W = 1440, 2560
_MIN_W_FRAC = 0.18  # 기준 화면(2560) 폭 대비 최소 바 폭(= 가장자리 행 '씨앗' 판정의 최장 연속 하한) → 461px
_MIN_H_FRAC = 0.014  # 기준 화면 높이 대비 최소 바 높이 → 20px
_MAX_H_FRAC = 0.06  # 최대(너무 두꺼운 건 바 아님) → 86px
# 색조 나눠 찾기(채도 마스크가 바닥과 한 덩어리일 때만): OpenCV 색조 0~179를 30씩 겹쳐 45 폭으로.
_HUE_STEP, _HUE_WIDTH = 30, 45
_VALUE_SPLITS = (230, 200)  # 그다음 밝기 상한으로 나눠(밝은 바닥 제외)
# 자동 찾기 검증: HP% 기본 판독의 최저 자리 점수 하한(실제 보스바 0.69~1.0, 위치가 어긋난 4K 판독 0.48)
# — 실행 중 판독(read_percent)도 0.31.0부터 같은 하한(boss_hp_reader.VALUE_MIN_SCORE)
from .boss_hp_reader import VALUE_MIN_SCORE as _VALIDATE_SCORE  # noqa: E402
_FLAT_RATIO = 6  # w > h * 이것 (납작한 가로 바)
_BOTTOM_FRAC = 0.72  # 이 아래(하단)에서만
_FILL_ROW = 0.45  # 바 높이 확장: 씨앗 좌우 범위 안 '채움 행' 비율 하한(글자 행도 통과)
_EDGE_FRAC = 0.90  # 좌우 끝 확정에 쓸 '가장자리 행' 기준(띠 내 최장 연속의 이 비율 이상)
# 이름 글자(흰색) 판정: 채도 낮고 밝은 픽셀. 바 채움은 고채도라 제외된다.
_NAME_SAT_MAX = 90
_NAME_VAL_MIN = 170
_NAME_COV_MIN = 0.012  # 박스 왼쪽 60%에서 흰 글자 최소 비율(실제 보스 ≥0.027, 여유 둠)


def ui_scale(H: int) -> float:
    """물리 화면 높이 H에서 게임 UI 배율. 화면 크기와 무관하게 1(0.31.2: 1440 미만도 UI가 안 작아짐)."""
    return 1.0


def _has_name_text(sub: np.ndarray) -> bool:
    """보스바 박스 왼쪽에 이름 글자(흰 텍스트)가 있는지 — '누구'인지는 보지 않는다."""
    w = sub.shape[1]
    left = sub[:, : int(w * 0.60)]
    hsv = cv2.cvtColor(left, cv2.COLOR_BGR2HSV)
    glyph = (hsv[:, :, 1] < _NAME_SAT_MAX) & (hsv[:, :, 2] > _NAME_VAL_MIN)
    return float(glyph.mean()) >= _NAME_COV_MIN


def make_validator(*, templates=None, diagnostics: dict | None = None, auxiliary_names=None, bright_samples=None,
                   return_percent: bool = False, with_frac: bool = False):
    """박스가 진짜 보스바인지 검증하는 콜백 — HP% 판독이 되고(오른쪽에 'XXX.XX%'),
    왼쪽에 **이름 글자가 있을 때**만 True. (지난 커밋은 등록된 5개 보스만 식별(identify)해
    통과시켜, 글라스 기브넨 등 미등록 보스에선 자동 찾기가 안 됐다. 디버프 트래커는 모든
    보스에서 써야 하므로, '누구인지'가 아니라 '이름 글자 + %가 있는 바'인지로 바꾼다.)

    이걸로 거르는 것: 펠롬 2단 바 등 % 판독 실패(read_percent None), 글자 없는 솔리드 밴드.
    """
    from .boss_hp_reader import main_path_score, read_percent, read_percent_frac
    auxiliary_names = _AUXILIARY_NAMES if auxiliary_names is None else auxiliary_names

    def validate(sub: np.ndarray):
        """보스바면 True(return_percent=True면 그 정수 %), 아니면 False(None)."""
        ok = _validate(sub)
        if with_frac:  # (정수, 소수 두 자리|None) 또는 None — 보스바 오버레이(미등록 보스 소수 표시)
            return ok if ok is not False else None
        if return_percent:
            return ok if ok is not False else None
        return ok is not False

    def _validate(sub: np.ndarray):
        if sub is None or sub.size == 0 or sub.shape[1] < 20:
            return False
        if _is_auxiliary_bar(sub, auxiliary_names):
            if diagnostics is not None:
                diagnostics.setdefault("validation", []).append({"percent": None, "rejection": "auxiliary_bar"})
            return False
        frac = None
        if with_frac:
            percent, frac = read_percent_frac(sub, templates, bright_samples=bright_samples)
        else:
            percent = read_percent(sub, templates, bright_samples=bright_samples)
        if percent is None:
            if diagnostics is not None:
                diagnostics.setdefault("validation", []).append({"percent": None, "rejection": "percent_unreadable"})
            return False
        score = main_path_score(sub, templates)
        if score is not None and score < _VALIDATE_SCORE:
            # 겨우 맞춘 판독(글자 위치·모양이 기준과 다른 화면)은 보스바로 확정하지 않는다 — 틀린 HP로 패턴 알림이 울리지 않게
            if diagnostics is not None:
                diagnostics.setdefault("validation", []).append({"percent": percent, "score": round(score, 3),
                                                                 "rejection": "percent_low_confidence"})
            return False
        has_name = _has_name_text(sub)
        if diagnostics is not None:
            diagnostics.setdefault("validation", []).append({"percent": percent, "rejection": None if has_name else "name_text_missing"})
        if not has_name:
            return False
        return (percent, frac) if with_frac else percent

    return validate


def _row_longest_runs(
    mask: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """각 행의 '1(채도) 픽셀 최장 가로 연속'의 (길이, 시작x, 끝x)를 돌려준다(같은 길이면 왼쪽 것).

    반복문 없이: 행마다 0을 덧대 차분 → 연속 시작/끝 위치 → 길이 → 행별 최댓값(첫 번째).
    (예전엔 열 단위 루프 W회 — 521px 박스 한 번에 약 3ms, 보스바 오버레이가 틱마다 여러 번 불러 바꿨다. 결과는 같다.)"""
    r, w = mask.shape
    best = np.zeros(r, np.int32)
    best_end = np.full(r, -1, np.int32)
    d = np.diff(np.pad(mask.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    rows, starts = np.nonzero(d == 1)
    _, ends = np.nonzero(d == -1)  # 행 우선 순서라 시작과 짝이 맞는다
    if rows.size:
        lengths = (ends - starts).astype(np.int32)
        order = np.lexsort((starts, -lengths, rows))  # 행마다 긴 것 → 왼쪽 것 먼저
        first = order[np.unique(rows[order], return_index=True)[1]]
        best[rows[first]] = lengths[first]
        best_end[rows[first]] = ends[first] - 1
    best_start = best_end - best + 1
    return best, best_start, best_end


# 보스바 오버레이(보스바 오버레이 명세 3절-3): 판독 영역 둘레의 바 채움 띠 높이. 보스바는 해상도 무관 37px, 얇은 일반 체력바는
# 그보다 훨씬 얇다. tests/data 실측: 일반 보스 37~38px, 궁극의 글라스 기브넨(미등록 레이드 보스)만 45px — 그래서 위쪽 한도는 넉넉히.
BAR_BAND_MIN, BAR_BAND_MAX = 34, 48


def bar_band_height(frame: np.ndarray, row: int, search: int = 12) -> int | None:
    """frame(영역 + 위아래 여유)에서 row 근처 바의 채움 띠 높이(px). 채움이 너무 짧아(8px 미만) 못 재면 None.

    자동 찾기 3단계와 같은 기준: 가장 긴 채도 가로 연속 행의 좌우 범위에서 채움 비율 ≥ 0.45인 행이 위아래로 이어진 수."""
    if frame is None or frame.ndim != 3 or frame.size == 0:
        return None
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    sat = (hsv[:, :, 1] > _SAT_MIN) & (hsv[:, :, 2] > _VAL_MIN)
    best, start, end = _row_longest_runs(sat)
    lo, hi = max(0, row - search), min(len(best), row + search + 1)
    if lo >= hi:
        return None
    seed = lo + int(np.argmax(best[lo:hi]))
    if best[seed] < 8:
        return None
    fill = sat[:, start[seed]:end[seed] + 1].mean(axis=1) >= _FILL_ROW
    gaps = np.flatnonzero(~fill)
    above, below = gaps[gaps < seed], gaps[gaps > seed]
    top = int(above.max()) + 1 if above.size else 0
    bottom = int(below.min()) if below.size else len(fill)
    return bottom - top


def has_wide_bar_row(frame: np.ndarray, frac: float = 0.70) -> bool:
    """프레임에 '채도 픽셀 최장 가로 연속 ≥ 폭×frac'인 행이 하나라도 있는지(값싼 사전 판정).

    보스바가 떠 있으면 가장자리 행이 바 폭만큼 쭉 이어진다. 보스바가 없으면(길바닥·UI)
    이런 긴 가로 연속이 없어 즉시 걸러진다. 보스 존재 판정에서 **비싼 make_validator
    (read_percent 포함, ~36ms)를 부르기 전** 이 ~1ms 컷으로 평상시 프레임을 빠르게 거른다.
    """
    if frame is None or frame.size == 0 or frame.shape[1] < 2:
        return False
    _, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    sat = (hsv[:, :, 1] > _SAT_MIN) & (hsv[:, :, 2] > _VAL_MIN)
    best, _, _ = _row_longest_runs(sat)
    return bool(best.size and int(best.max()) >= w * frac)


def _band_candidates(band, y_off, H, min_run, min_h, max_h, diagnostics, raw=None):
    """하단 마스크(band)에서 가장자리 행(긴 가로 연속) → 채움 행 확장으로 바 후보 상자들(높이 정규화). raw 목록을 주면 잰 높이 그대로도 담는다."""
    R = band.shape[0]
    best, bstart, bend = _row_longest_runs(band)
    seeds = np.flatnonzero(best >= min_run)  # 가장자리 행(긴 가로 연속) — 위→아래
    cands: list[tuple[int, int, int, int]] = []
    consumed = np.zeros(R, bool)  # 한 띠로 쓴 행은 다른 씨앗이 재사용하지 않게
    for r in seeds:
        if consumed[r]:
            continue
        x0, x1 = int(bstart[r]), int(bend[r])  # 씨앗 행의 바 좌우 범위
        row_fill = band[:, x0 : x1 + 1].mean(axis=1)  # 그 범위 안 행별 채움 비율
        top = r
        while top - 1 >= 0 and row_fill[top - 1] >= _FILL_ROW:
            top -= 1
        bot = r
        while bot + 1 < R and row_fill[bot + 1] >= _FILL_ROW:
            bot += 1
        consumed[top : bot + 1] = True
        # 띠의 '가장자리 행'(최장 연속 ≥ 띠 최대의 90%)들의 시작/끝 중앙값 = 좌우 끝.
        band_best = best[top : bot + 1]
        edge = np.flatnonzero(band_best >= _EDGE_FRAC * int(band_best.max()))
        left = int(np.median(bstart[top : bot + 1][edge]))
        right = int(np.median(bend[top : bot + 1][edge]))
        h = bot - top + 1
        w = right - left + 1
        if not (w >= min_run and min_h <= h <= max_h and w > h * _FLAT_RATIO):
            if diagnostics is not None:
                diagnostics["candidates"].append({"box": [left, y_off + int(top), w, int(h)], "rejection": "geometry_filter"})
            continue
        cands.append(normalize_box_height((left, y_off + top, w, h), H))
        if raw is not None:
            raw.append((left, int(y_off + top), w, int(h)))
    return cands


_ROW_STEPS = (34, 37, 39)  # 두 줄 보스바의 줄 간격(100% px): 펠롬 에르그 34, 보스 둘 37~39
_LARGE_BOTTOM_FRAC = 0.55  # 인터페이스를 키우면 바가 그만큼 위로 올라간다(1080 화면 125%에서 0.70)


def _is_row_above(middle: float, other, scale: float = 1.0) -> bool:
    """other가 세로 중심이 middle인 바의 한 줄 위(두 줄 보스바의 윗줄 자리)인가."""
    return _ROW_STEPS[0] - 4 <= (middle - other[1] - other[3] / 2) / scale <= _ROW_STEPS[-1] + 3


def _boss_row(frame, box, rows, validate) -> tuple[int, int, int, int] | None:
    """100% 보스바를 찾은 뒤: 두 줄이면 윗줄이 보스(키운 화면의 pick과 같은 규칙). 체력이 적은 윗줄은 띠로 안 잡히므로 직접 읽어 본다.
    윗줄 띠가 보이는데 못 읽으면(가려짐) None — 아랫줄을 보스로 잡으면 디버프가 모두 '안 걸림'이 된다."""
    from . import bar_scale
    x, y, w, h = box
    if bar_scale.of_width(w) != 1.0:
        return box  # 폭이 다른 바는 locate_boss_bar가 큰 쪽으로 본다
    middle, height = y + h / 2, bar_scale.BAR_H
    tops = [top for step in _ROW_STEPS if (top := round(middle - step - height / 2)) >= 0
            and validate(frame[top:top + height, x:x + w])]
    if tops:
        return (int(x), int(tops[len(tops) // 2]), int(w), int(height))
    return None if any(abs(o[0] - x) <= 5 and abs(o[2] - w) <= 5 and _is_row_above(middle, o) for o in rows) else box


def read_large_bar(crop: np.ndarray, scale: float) -> tuple[int, str] | None:
    """키운 인터페이스의 보스바 조각(그려진 크기 그대로)이 보스바면 (정수 %, 소수 두 자리), 아니면 None — make_validator와 같은 기준(이름 글자 + %)."""
    from . import bar_scale, boss_hp_large
    reading = boss_hp_large.read(crop, scale)
    if reading is None:
        return None
    small = bar_scale.resize(crop, scale)
    # 이름은 그려진 크기 그대로 본다 — 줄이면 획이 흐려져 두 글자 이름(펠롬)이 글자 없음으로 나온다
    return reading if _has_name_text(crop) and not _is_auxiliary_bar(small, _AUXILIARY_NAMES) else None


def validate_scaled(crop: np.ndarray, validate) -> float | None:
    """보스바 조각이 읽히는 배율 — 100%로 먼저, 안 되면 조각 크기로 정해지는 배율로. 안 읽히면 None."""
    from . import bar_scale
    if crop is None or crop.size == 0:
        return None
    scale = bar_scale.of_width(crop.shape[1])
    if scale not in (None, 1.0):
        if not bar_scale.fits(crop.shape[1], crop.shape[0]):
            return None  # 폭은 큰 화면인데 높이가 100% — 100% 판독에 넣으면 55%를 5%로 읽는다
        return scale if read_large_bar(crop, scale) is not None else None
    return 1.0 if validate(crop) else None


def _locate_large(frame, diagnostics) -> tuple[int, int, int, int] | None:
    """100%로 못 찾았을 때만: 폭이 다른 배율의 보스바인 띠를 확인한다. 상자는 화면에 그려진 크기 그대로."""
    from . import bar_scale
    H, W = frame.shape[:2]
    y_off = int(H * _LARGE_BOTTOM_FRAC)
    hsv = cv2.cvtColor(frame[y_off:], cv2.COLOR_BGR2HSV)
    sat = (hsv[:, :, 1] > _SAT_MIN) & (hsv[:, :, 2] > _VAL_MIN)
    min_run = int(min(W, _REF_W) * _MIN_W_FRAC)

    def bands(mask):
        raw: list[tuple[int, int, int, int]] = []
        _band_candidates(mask, y_off, H, min_run, int(_REF_H * _MIN_H_FRAC), int(_REF_H * _MAX_H_FRAC), None, raw)
        return [(box, scale) for box in sorted(raw, key=lambda b: b[1])
                if (scale := bar_scale.of_width(box[2])) not in (None, 1.0)]

    def pick(found, rows):
        """두 줄이면 윗줄이 보스 — 체력이 적은 윗줄은 띠로 안 잡히므로 한 줄 위부터 읽어 본다."""
        for (x, y, w, h), scale in found:
            height, middle = round(bar_scale.BAR_H * scale), y + h / 2
            if any(other == scale and _is_row_above(middle, (0, oy, w, oh), scale) for (_, oy, _, oh), other in rows):
                continue  # 윗줄이 보이는데 못 읽었다(가려짐) — 아랫줄을 보스로 잡으면 디버프가 모두 '안 걸림'이 된다
            for step in (*_ROW_STEPS, 0):
                top = min(round(middle - step * scale - height / 2), H - height)
                if top >= 0 and read_large_bar(frame[top:top + height, x:x + w], scale) is not None:
                    if diagnostics is not None:
                        diagnostics.update(rejection=None, interface_scale=scale)
                    return (int(x), int(top), int(w), int(height))
        return None

    found = bands(sat)
    if found:
        box = pick(found, found)
        if box is not None or any(scale > 1 for _, scale in found):
            return box
    if int(_row_longest_runs(sat)[0].max(initial=0)) < min_run:
        return None  # 바만큼 긴 줄이 아예 없음 — 나눠 봐야 소용없다(보스 없는 보통 화면)
    for _, _, keep in _color_splits(hsv):  # 바닥 색이 바와 이어짐 — 100%와 같은 방법으로 나눠 본다(나눈 조각이 윗줄처럼 보일 수 있어 줄 확인은 안 함)
        box = pick(bands(sat & keep), ())
        if box is not None:
            return box
    return None


def _color_splits(hsv):
    """채도 높은 바닥이 바와 한 덩어리일 때 나눠 볼 (종류, 기준, 마스크): 색조별 → 밝기 상한별."""
    hue, val = hsv[:, :, 0].astype(np.int16), hsv[:, :, 2]
    for lo in range(0, 180, _HUE_STEP):
        yield "hue", lo, ((hue - lo) % 180) < _HUE_WIDTH
    for hi in _VALUE_SPLITS:
        yield "value", hi, val < hi


def locate_boss_bar(
    frame: np.ndarray, validate=None, *, diagnostics: dict | None = None, auxiliary_names=None,
) -> tuple[int, int, int, int] | None:
    """보스 체력바 자리. 100% 크기로 먼저 찾고(예전 그대로), 없을 때만 키운 인터페이스로 본다(12-28)."""
    from . import bar_scale
    found = _locate_native(frame, validate, diagnostics=diagnostics, auxiliary_names=auxiliary_names)
    if found is not None and validate is not None and bar_scale.of_width(found[2]) != 1.0:
        # 폭이 100%가 아니면 100% 판독이 통과해도 그대로 믿지 않는다(55%를 5%로 읽음) — 큰 쪽으로 보고, 아니면 숫자 크기가 100%일 때만
        large = _locate_large(frame, diagnostics)
        if large is not None or _native_number(frame, found):
            return large or found
        if diagnostics is not None:
            diagnostics["rejection"] = "bar_width_unknown"
        return None
    if found is not None or validate is None or frame is None or frame.size == 0 or frame.shape[0] < 40 or frame.shape[1] < 80:
        return found
    return _locate_large(frame, diagnostics)


def _native_number(frame, box) -> bool:
    """상자 안 숫자가 100% 크기이고 두 판독기의 값이 같은가."""
    from . import boss_hp_large
    from .boss_hp_reader import read_percent
    x, y, w, h = box
    crop = frame[y:y + h, x:x + w]
    got = boss_hp_large.read(crop, 1.0)
    return got is not None and got[0] == read_percent(crop)


def _locate_native(
    frame: np.ndarray, validate=None, *, diagnostics: dict | None = None, auxiliary_names=None,
) -> tuple[int, int, int, int] | None:
    """전체 화면에서 보스 체력바 영역 (x,y,w,h)를 찾는다(없으면 None).

    주변 UI(단축바·채팅·버프 아이콘) 배치와 무관하게, 바 '자체 특징'(긴 가로 연속을 갖는
    가장자리 행 → 채움 행 확장)으로 찾는다(모듈 상단 설명 1~5). 보스바가 안 보이면 None.
    validate(sub_bgr)->bool 을 주면, 그 박스 안에서 검증(퍼센트·이름 판독)이 통과한 후보만
    채택한다(이름 없는 솔리드 밴드·% 판독 실패 등을 거른다).
    """
    if frame is None or frame.size == 0 or frame.shape[0] < 40 or frame.shape[1] < 80:
        return None
    H, W = frame.shape[:2]
    if diagnostics is not None:
        diagnostics.update(transforms=["BGR to HSV", "saturation mask", "row longest run", "height normalization",
                                       "auxiliary name exclusion", "validated upper companion strip"],
                           search_region=[0, int(H * _BOTTOM_FRAC), W, H - int(H * _BOTTOM_FRAC)],
                           thresholds={"saturation_min": _SAT_MIN, "value_min": _VAL_MIN,
                                       "min_width_fraction": _MIN_W_FRAC, "fill_row": _FILL_ROW,
                                       "min_height_fraction": _MIN_H_FRAC, "max_height_fraction": _MAX_H_FRAC,
                                       "flat_ratio": _FLAT_RATIO, "edge_fraction": _EDGE_FRAC,
                                       "auxiliary_name_score": _AUXILIARY_NAME_THRESHOLD,
                                       "companion_step_fraction": _AUXILIARY_STEP},
                           candidates=[], rejection="no_geometric_candidate")
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    sat = (hsv[:, :, 1] > _SAT_MIN) & (hsv[:, :, 2] > _VAL_MIN)
    y_off = int(H * _BOTTOM_FRAC)  # 하단 영역에서만 (바는 메뉴바 위)
    ui = ui_scale(H) * _REF_H  # UI 기준 높이(px): 화면과 무관하게 1440 기준 고정 픽셀
    min_run = int(min(W, ui * _REF_W / _REF_H) * _MIN_W_FRAC)
    min_h, max_h = int(ui * _MIN_H_FRAC), int(ui * _MAX_H_FRAC)
    cands = _band_candidates(sat[y_off:, :], y_off, H, min_run, min_h, max_h, diagnostics)
    split = not cands
    if not cands:
        # 채도 높은 바닥(파란 얼음 등)이 바와 한 덩어리가 되면 기하 조건에서 떨어진다(0.30.1 QA, 213520).
        # 색조별로 나눠 다시 찾는다 — 바 채움(초록·빨강 등)은 다른 색조의 바닥과 갈라진다.
        # 같은 색조(파란 바 + 파란 얼음)면 밝기로: 바닥은 매우 밝고(V 250) 바 채움은 어둡다(V 150~165).
        for kind, at, keep in _color_splits(hsv[y_off:]):
            cands = _band_candidates(sat[y_off:, :] & keep, y_off, H, min_run, min_h, max_h, diagnostics)
            if cands:
                if diagnostics is not None:
                    diagnostics["fallback_split"] = [kind, int(at)]
                break
    auxiliary_names = _AUXILIARY_NAMES if auxiliary_names is None else auxiliary_names
    filtered = []
    for bx, by, bw, bh in cands:
        if _is_auxiliary_bar(frame[by:by + bh, bx:bx + bw], auxiliary_names):
            # Pellom's auxiliary strip is a separate, fixed row below the HP strip.
            # It can supply geometry when low HP leaves no long saturated seed above.
            above = (bx, by - round(ui_scale(H) * _REF_H * _AUXILIARY_STEP), bw, bh)
            ax, ay, aw, ah = above
            if validate is not None and ay >= 0 and validate(frame[ay:ay + ah, ax:ax + aw]):
                filtered.append(above)
            if diagnostics is not None:
                diagnostics["candidates"].append({"box": [bx, by, bw, bh], "rejection": "auxiliary_bar"})
            continue
        filtered.append((bx, by, bw, bh))
    cands = sorted(set(filtered), key=lambda b: (-b[2], b[1]))
    if validate is not None:
        for bx, by, bw, bh in cands:
            accepted = validate(frame[by : by + bh, bx : bx + bw])
            if diagnostics is not None:
                diagnostics["candidates"].append({"box": [bx, by, bw, bh], "rejection": None if accepted else "percent_or_name_validation"})
                diagnostics["rejection"] = None if accepted else "all_candidates_failed_validation"
            if accepted:
                box = _boss_row(frame, (bx, by, bw, bh), () if split else cands, validate)
                if box is None and diagnostics is not None:
                    diagnostics["rejection"] = "upper_row_unreadable"
                return box
        return None  # 판독 검증을 통과한 후보가 없음
    return cands[0] if cands else None


# 보스바 높이는 보스마다 다르지만(레넨 37px, 글라스 기브넨 45px) **세로 중심과 이름·% 글자
# 크기·위치는 같다**. read_percent는 박스 높이(h/36)로 글자 크기를 스케일하므로, 높이가 큰
# 박스를 '공유 보스바 영역'에 저장하면 **다른 보스 HP가 1/10로 읽혀** 패턴 알림이 오작동한다.
# 그래서 찾은 바의 세로 중심만 쓰고 높이는 고정값으로 정규화한다(기준 2560×1440 → 37px).
# 0.30.1: 4K에서도 바는 37px(UI가 안 커짐) — 예전 화면 비율(4K 56px)은 100.00%를 1%로 읽었다.
# 0.31.2: 1440 미만 화면도 37px(1080 화면 창 모드 image01 — 비율이면 28px로 줄여 HP None). 물리 37px 고정.
# 자동 찾기뿐 아니라 **손으로 잡은 박스도 판독 직전 이 함수로 정규화**한다(예: 40px로 잡아
# 46%가 4로 읽히던 것). 화면 내용이 아니라 H(화면/프레임 높이) 기반 고정 계산이라 프레임마다
# 결과가 같다 → 판독이 흔들리지 않는다(매 프레임 채움행 트림은 흔들려서 안 쓴다).
_HEIGHT_FRAC = 0.0257


def normalize_box_height(
    box: tuple[int, int, int, int], H: int, scale: float = 1.0
) -> tuple[int, int, int, int]:
    """박스의 세로 중심은 유지하고 높이를 바 높이(물리 37px)로 맞춘다. x·w는 그대로.

    H는 box와 같은 좌표계의 화면/프레임 높이. scale은 그 좌표계 1px당 물리픽셀(자동 찾기는 물리
    프레임이라 1, 손으로 잡은 박스는 논리좌표라 화면 배율 dpr) — UI 크기는 물리 화면 높이로 정해진다."""
    x, y, w, h = box
    cy = y + h / 2
    scale = scale or 1.0
    nh = round(ui_scale(round(H * scale)) * _REF_H * _HEIGHT_FRAC / scale)
    ny = round(cy - nh / 2)
    ny = max(0, min(ny, H - nh))
    return (int(x), int(ny), int(w), int(nh))
