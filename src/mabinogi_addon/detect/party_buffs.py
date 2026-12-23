"""파티 목록(왼쪽 스킬 단축바 아래)에서 파티원 줄과 줄마다 받은 버프 찾기 — docs/party-buff-check-spec.md.

줄마다 같은 x에 금색 체크 표시가 있고, 그 오른쪽에 받은 버프 아이콘(앱 버프 아이콘과 같은 16px, 배율 1.0)이 늘어선다.
- 줄: 체크 표시 틀(templates/party/check.png)의 원 안쪽 9×9(바탕이 안 섞임 — 흰·노랑·검정 바탕 모두 1.0)를 흑백으로
  찾고, 같은 x에 고른 간격으로 선 것만 한 목록으로 본다(마스크 맞춤 0.66ms → 흑백 안쪽 0.03ms 안팎, QA 12-17).
- 버프: 줄의 아이콘 띠에서 흑백으로 후보 자리를 찾고(빠름), 그 자리만 색(BGR) TM_CCOEFF_NORMED로 다시 재 문턱을 넘으면 '있음'
  (1080p: 전장의 서곡 0.983·행진곡 0.929·상태지원 1.000, 다른 버프 ≤0.65 — 흑백만 쓰면 다른 버프가 0.8 가까이 올라 색으로 확인).
  문턱에 못 미치면 게임 안내 문구 등에 가려진 것인지 남은 픽셀로 다시 본다(read_rows, 12-23).
  닉네임은 읽지 않는다(줄 번호만).
- 두 열 배치(12-19 — 필드를 나눠 사냥하는 한 던전, 최대 8명 4줄씩 두 열, 체크 표시·번호 없음): 줄마다 이름 오른쪽의
  필드 아이콘(templates/party/field_left·right.png, 16px)으로 '두 열이다'만 알아본다. 버프는 읽지 않는다
  (사용자 12-23 '이런 양갈래 상태에서 알림을 안 받는 게 나을 거 같은데' — 12-19 두 열 지원 결정 대체).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import cv2
import numpy as np

from .. import image_io

CHECK_PATH = Path(__file__).parent / "templates" / "party" / "check.png"
FIELD_PATHS = tuple(Path(__file__).parent / "templates" / "party" / f"field_{side}.png" for side in ("left", "right"))
FIELD_THRESHOLD = 0.85
SPLIT_PITCH = 52         # 두 열 배치 줄 간격(2560 실측)
SPLIT_ROWS = 4           # 열마다 최대 줄
SPLIT_COLUMN_GAP = 175   # 두 열 사이(필드 아이콘 x 차, 2560 실측) — 줄 다시 찾기는 이 자리 둘레 띠만
CHECK_THRESHOLD = 0.8
ICON_THRESHOLD = 0.8
ICON_SIZE = 16
STRIP_TOP = -4          # 체크 틀 위 → 아이콘 띠 위(틀 13px, 아이콘 16px이 같은 줄 가운데)
STRIP_HEIGHT = 21
STRIP_LEFT = -2         # 체크 틀 오른쪽 끝 → 아이콘 띠 시작(첫 아이콘이 틀 끝 바로 옆 — 2px 여유)
STRIP_WIDTH = 220       # 아이콘 12개 안팎
COLUMN_TOLERANCE = 2    # 같은 열로 볼 x 차
PITCH_TOLERANCE = 2     # 줄 간격 차
MAX_ROWS = 8
BAND = 6                # find_rows near_x 둘레 띠(px)
# 자동 찾기 영역(목록 줄이 1080p에서 x0–280: 체크 왼쪽 133px에 번호·이름, 오른쪽에 아이콘 띠)
AREA_LEFT = 135
AREA_RIGHT = 150
AREA_TOP = 8


@dataclass(frozen=True)
class PartyRows:
    """체크 표시 왼쪽 위 좌표(영역 안) — 위에서부터 줄 번호 1, 2, …"""
    x: int
    ys: tuple[int, ...]
    split_xs: tuple[int, ...] | None = None  # 두 열 배치면 줄마다 필드 아이콘 x(ys와 짝 — 버프는 안 읽음), 체크 배치면 None

    @property
    def count(self) -> int:
        return len(self.ys)


_check_cache: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None
CORE = 2  # 틀 가장자리에서 안쪽 9×9까지(원 반지름 6.3 안 — 바탕 없음)


def check_template() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(틀 BGR 13×13, 원 마스크, 안쪽 9×9 흑백)."""
    global _check_cache
    if _check_cache is None:
        rgba = image_io.imread(CHECK_PATH, cv2.IMREAD_UNCHANGED)
        bgr = np.ascontiguousarray(rgba[..., :3])
        core = np.ascontiguousarray(cv2.cvtColor(bgr[CORE:-CORE, CORE:-CORE], cv2.COLOR_BGR2GRAY))
        _check_cache = (bgr, cv2.merge([rgba[..., 3]] * 3), core)
    return _check_cache


def _gray(image: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(cv2.cvtColor(np.ascontiguousarray(image[..., :3]), cv2.COLOR_BGR2GRAY))


def _peaks(score: np.ndarray, threshold: float, size: int) -> list[tuple[int, int, float]]:
    """문턱 넘는 자리 중 이웃(size 안) 최대값만 — (x, y, 점수), 점수 높은 순."""
    ys, xs = np.nonzero(score >= threshold)
    if not len(xs):
        return []
    order = np.argsort(-score[ys, xs])
    kept: list[tuple[int, int, float]] = []
    for i in order:
        x, y = int(xs[i]), int(ys[i])
        if all(abs(x - kx) >= size or abs(y - ky) >= size for kx, ky, _ in kept):
            kept.append((x, y, float(score[y, x])))
    return kept


def _check_score(image: np.ndarray) -> np.ndarray | None:
    """체크 표시 점수 — 자리(y, x)는 13px 틀의 왼쪽 위(안쪽 9×9 점수를 CORE만큼 당겨 맞춤)."""
    template, _mask, core = check_template()
    size = template.shape[0]
    if image is None or image.ndim != 3 or image.shape[0] < size or image.shape[1] < size:
        return None
    score = cv2.matchTemplate(_gray(image), core, cv2.TM_CCOEFF_NORMED)
    score = np.nan_to_num(score, nan=0.0, posinf=0.0, neginf=0.0)
    return score[CORE:CORE + image.shape[0] - size + 1, CORE:CORE + image.shape[1] - size + 1]


def _columns(peaks) -> list[PartyRows]:
    """같은 x에 고른 간격으로 선 체크 표시 묶음(2줄 이상) — 줄 수 많은 순."""
    groups: list[list[tuple[int, int, float]]] = []
    for peak in sorted(peaks, key=lambda p: (p[0], p[1])):
        for group in groups:
            if abs(group[0][0] - peak[0]) <= COLUMN_TOLERANCE:
                group.append(peak)
                break
        else:
            groups.append([peak])
    out = []
    for group in groups:
        ys = sorted(p[1] for p in group)
        # 위에서부터 고른 간격으로 이어지는 줄만(첫 간격 기준)
        run = [ys[0]]
        for y in ys[1:]:
            if len(run) == 1 or abs((y - run[-1]) - (run[1] - run[0])) <= PITCH_TOLERANCE:
                run.append(y)
            else:
                break
        x = round(sum(p[0] for p in group) / len(group))
        out.append(PartyRows(x, tuple(run[:MAX_ROWS])))
    return sorted(out, key=lambda r: -r.count)


_field_cache: tuple[np.ndarray, ...] | None = None


def field_templates() -> tuple[np.ndarray, ...]:
    global _field_cache
    if _field_cache is None:
        _field_cache = tuple(np.ascontiguousarray(image_io.imread(p, cv2.IMREAD_COLOR)) for p in FIELD_PATHS)
    return _field_cache


def _field_peaks(image: np.ndarray, gray: np.ndarray, template: np.ndarray, near_x: int | None):
    """필드 아이콘 자리(x, y, 점수). near_x를 주면 그 열·옆 열(±SPLIT_COLUMN_GAP) 둘레 띠만 — 영역 전체 15ms → 1ms 안팎."""
    if near_x is None:
        bands = [(0, image.shape[1])]
    else:
        # 영역 밖 열(왼쪽 열이면 그 왼쪽)은 버림 — 끝이 음수면 슬라이스가 '끝에서부터'가 되어 영역 거의 전체를 보게 됨
        bands = [(max(0, cx - BAND), min(image.shape[1], cx + ICON_SIZE + BAND))
                 for cx in (near_x - SPLIT_COLUMN_GAP, near_x, near_x + SPLIT_COLUMN_GAP)]
        bands = [(left, right) for left, right in bands if right - left >= ICON_SIZE]
    peaks = []
    gray_template = _gray(template)
    for left, right in bands:
        part = image[:, left:right]
        # 흑백으로 후보(빠름 — 색 맞춤은 8배 느림) → 후보 자리만 색으로 다시 잼
        score = np.nan_to_num(cv2.matchTemplate(gray[:, left:right], gray_template, cv2.TM_CCOEFF_NORMED), nan=0.0)
        for x, y, _v in _peaks(score, FIELD_THRESHOLD, ICON_SIZE):
            patch = part[max(0, y - 1):y + ICON_SIZE + 1, max(0, x - 1):x + ICON_SIZE + 1]
            value = float(np.nan_to_num(cv2.matchTemplate(patch, template, cv2.TM_CCOEFF_NORMED), nan=0.0).max())
            if value >= FIELD_THRESHOLD:
                peaks.append((x + left, y, value))
    return peaks


def find_split_rows(image: np.ndarray, near_x: int | None = None) -> PartyRows | None:
    """두 열 배치 줄(필드 아이콘) — 열마다 같은 x에 SPLIT_PITCH 간격. 왼쪽 열 위→아래, 오른쪽 열 위→아래 차례.
    아이콘 색(BGR)으로 맞춰 다른 화면의 비슷한 무늬를 거른다. 하나도 없으면 None."""
    if image is None or image.ndim != 3 or image.shape[0] < ICON_SIZE or image.shape[1] < ICON_SIZE:
        return None
    image = np.ascontiguousarray(image[..., :3])
    gray = _gray(image)
    columns = []
    for template in field_templates():
        peaks = _field_peaks(image, gray, template, near_x)
        if not peaks:
            continue
        x = min(peaks, key=lambda p: (p[1], p[0]))[0]  # 맨 위 줄의 x
        ys = sorted(p[1] for p in peaks if abs(p[0] - x) <= COLUMN_TOLERANCE)
        run = [ys[0]]
        for y in ys[1:]:
            if abs(y - run[-1] - SPLIT_PITCH) <= PITCH_TOLERANCE and len(run) < SPLIT_ROWS:
                run.append(y)
        columns.append((x, run))
    if not columns:
        return None
    if len(columns) == 2 and abs(columns[0][1][0] - columns[1][1][0]) > PITCH_TOLERANCE:
        return None  # 두 열은 같은 높이에서 시작한다(아니면 다른 무늬)
    columns.sort(key=lambda c: c[0])
    xs = tuple(x for x, run in columns for _ in run)
    ys = tuple(y for _, run in columns for y in run)
    return PartyRows(xs[0], ys, split_xs=xs)


def find_rows(image: np.ndarray, near_x: int | None = None) -> PartyRows | None:
    """영역 안 파티 줄(체크 표시). 하나도 없으면 None(목록 닫힘·가림).
    near_x(지난번 체크 열 x)를 주면 그 열 둘레 띠만 본다 — 마스크 맞춤이 영역 전체면 12ms, 띠면 1ms 안팎.
    체크 표시가 없으면 두 열 배치(필드 아이콘)로 찾는다(영역이 작아 1ms 안팎)."""
    if image is None or image.ndim != 3:
        return None
    left = 0
    full = image
    if near_x is not None:
        left = max(0, near_x - BAND)
        image = image[:, left:near_x + check_template()[0].shape[1] + BAND]
    score = _check_score(image)
    columns = [] if score is None else _columns(_peaks(score, CHECK_THRESHOLD, check_template()[0].shape[0]))
    if not columns:
        return find_split_rows(full, near_x)
    return PartyRows(columns[0].x + left, columns[0].ys)


def _split_area(frame: np.ndarray, rows: PartyRows) -> tuple[tuple[int, int, int, int], PartyRows]:
    """두 열 배치에서 계속 지켜볼 영역 — 두 열 필드 아이콘 네 줄이 들어가는 만큼(한 열만 보여도 옆 열 자리까지)."""
    height, width = frame.shape[:2]
    x0 = max(0, min(rows.split_xs) - SPLIT_COLUMN_GAP - BAND)
    x1 = min(width, max(rows.split_xs) + SPLIT_COLUMN_GAP + ICON_SIZE + BAND)
    top = min(rows.ys)
    y0 = max(0, top - AREA_TOP)
    y1 = min(height, top + SPLIT_PITCH * (SPLIT_ROWS - 1) + ICON_SIZE + AREA_TOP)
    local = PartyRows(rows.x - x0, tuple(y - y0 for y in rows.ys), tuple(x - x0 for x in rows.split_xs))
    return (x0, y0, x1 - x0, y1 - y0), local


def find_party_list(frame: np.ndarray) -> tuple[tuple[int, int, int, int], PartyRows] | None:
    """화면 전체에서 파티 목록 자동 찾기 → ((x, y, w, h) 프레임 좌표, 줄). 2줄 이상 고른 간격일 때만.
    체크 표시 목록이 없으면 두 열 배치(필드 아이콘 — 혼자여도, 알리지 않을 배치임을 알아보는 용도)."""
    score = _check_score(frame)
    if score is None:
        return None
    columns = [c for c in _columns(_peaks(score, CHECK_THRESHOLD, check_template()[0].shape[0])) if c.count >= 2]
    if not columns:
        split = find_split_rows(frame)
        if split is None:
            return None
        return _split_area(frame, split)
    rows = columns[0]
    pitch = rows.ys[1] - rows.ys[0]
    height, width = frame.shape[:2]
    x0 = max(0, rows.x - AREA_LEFT)
    x1 = min(width, rows.x + check_template()[0].shape[1] + AREA_RIGHT)
    y0 = max(0, rows.ys[0] - AREA_TOP)
    y1 = min(height, rows.ys[0] + pitch * (MAX_ROWS - 1) + check_template()[0].shape[0] + AREA_TOP)
    local = PartyRows(rows.x - x0, tuple(y - y0 for y in rows.ys))
    return (x0, y0, x1 - x0, y1 - y0), local


MARK_ICONS = 6          # 빠짐 표시 테두리 폭 = 아이콘 이만큼(줄 앞쪽 — 시안 12-19)
MARK_PITCH = 18         # 아이콘 간격(16px + 2)
MARK_GAP = 8            # 테두리 → 알약


def mark_box(rows: PartyRows, row: int) -> tuple[int, int, int, int]:
    """row(1부터) 줄 버프 아이콘 줄 앞쪽 테두리(영역 안 물리 px x, y, w, h) — 판독 띠와 같은 자리."""
    x, y = rows.x + check_template()[0].shape[1] + STRIP_LEFT, rows.ys[row - 1] + STRIP_TOP
    return max(0, x), max(0, y), MARK_ICONS * MARK_PITCH + 2, STRIP_HEIGHT


def mark_pill_x(box: tuple[int, int, int, int]) -> int:
    """알약 왼쪽 x(영역 안) — 테두리 바로 옆."""
    return box[0] + box[2] + MARK_GAP


def load_icon(path: Path | None) -> np.ndarray | None:
    """앱 버프 아이콘(찾을 아이콘) → BGR. 16px 아니면 16px로."""
    if path is None:
        return None
    image = image_io.imread(path, cv2.IMREAD_COLOR)
    if image is None:
        return None
    if image.shape[:2] != (ICON_SIZE, ICON_SIZE):
        image = cv2.resize(image, (ICON_SIZE, ICON_SIZE), interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(image)


PREFILTER = 0.7   # 흑백 최고값이 이보다 낮으면 '없음'(색으로 다시 안 잼) — 흑백 점수: 있는 버프 ≥0.92, 다른 버프 ≤0.80


def _block(image: np.ndarray, rows: PartyRows):
    width = check_template()[0].shape[1]
    x0 = max(0, rows.x + width + STRIP_LEFT)
    y0 = max(0, rows.ys[0] + STRIP_TOP)
    block = np.ascontiguousarray(image[y0:rows.ys[-1] + STRIP_TOP + STRIP_HEIGHT, x0:x0 + STRIP_WIDTH, :3])
    return block, y0


def _block_scores(block: np.ndarray, gray: np.ndarray, y0: int, rows: PartyRows, icon: np.ndarray) -> list[float]:
    """모든 줄의 아이콘 띠를 한 덩어리로 흑백 한 번 맞춘 뒤, 줄마다 후보 자리만 색으로 다시 잰 최고 점수."""
    if block.shape[0] < ICON_SIZE or block.shape[1] < ICON_SIZE:
        return [0.0] * rows.count
    score = np.nan_to_num(cv2.matchTemplate(gray, _gray(icon), cv2.TM_CCOEFF_NORMED), nan=0.0)
    out = []
    for y in rows.ys:
        top = max(0, y + STRIP_TOP - y0)
        part = score[top:top + STRIP_HEIGHT - ICON_SIZE + 1]
        if not part.size:
            out.append(0.0)
            continue
        # 흑백 최고 자리 하나만 색으로 다시 잼 — 있는 버프는 흑백에서도 다른 버프보다 높아(≥0.92 대 ≤0.80) 그 자리가 곧 그 아이콘
        py, px = np.unravel_index(int(np.argmax(part)), part.shape)
        best = float(part[py, px])
        if best >= PREFILTER:
            py += top
            patch = block[max(0, py - 1):py + ICON_SIZE + 1, max(0, px - 1):px + ICON_SIZE + 1]
            best = float(np.nan_to_num(cv2.matchTemplate(patch, icon, cv2.TM_CCOEFF_NORMED), nan=0.0).max())
        out.append(best)
    return out


# ---- 가려진 아이콘(12-23 — 게임 안내 문구가 아이콘 줄을 덮어 행진곡 1.00 → 0.82, 어두워진 아이콘이면 0.63까지.
# 실제 예는 두 열 파티창이지만 기본 파티창도 인원이 많으면 문구 자리와 아래쪽 줄이 겹친다) ----
# 문구가 덮은 픽셀은 버리고 '남은 픽셀이 그 아이콘인가'를 본다: 칸 안쪽 12×12에서 색이 KEPT_DIFF 안으로 맞는 픽셀 비율.
# 아이콘은 남은 시간만큼 위에서부터 어두워지므로(실측 0.486v+19.7) 원래 색·어두운 색 중 하나와 맞으면 센다.
KEPT_DIFF = 20
KEPT_THRESHOLD = 0.45   # 있는 버프(문구에 가려진 것 포함) 최저 0.52, 없는 버프 최고 0.25(기본 파티창 실측 12-23)
KEPT_INSET = 2
DIM_SCALE, DIM_ADD = 0.486, 19.7


class Reading(NamedTuple):
    score: float         # 색 맞춤 최고 점수
    kept: float | None   # 남은 픽셀 비율 — 점수가 ICON_THRESHOLD 미만일 때만 잼

    @property
    def present(self) -> bool:
        return self.score >= ICON_THRESHOLD or (self.kept is not None and self.kept >= KEPT_THRESHOLD)


def _slot_pixels(image: np.ndarray, rows: PartyRows) -> np.ndarray:
    """줄마다 아이콘 칸 안쪽 픽셀 (줄, 칸, 144, 3) — 칸은 MARK_PITCH 간격. 열 x가 1px 어긋날 수 있어 칸마다 세 자리를 봄."""
    inner = ICON_SIZE - 2 * KEPT_INSET
    left = rows.x + check_template()[0].shape[1] + STRIP_LEFT + 8   # 첫 아이콘
    steps = np.array([k * MARK_PITCH + s for k in range((STRIP_WIDTH - 10) // MARK_PITCH) for s in (-1, 0, 1)])
    xs = steps[:, None] + KEPT_INSET + np.arange(inner)                    # (칸, 12)
    height, full = image.shape[:2]
    out = np.zeros((rows.count, len(steps), inner, inner, 3), np.uint8)
    cols = xs + left
    ok = (cols[:, 0] >= 0) & (cols[:, -1] < full)
    for i, y in enumerate(rows.ys):
        top = y + STRIP_TOP + 4 + KEPT_INSET
        if top < 0 or top + inner > height:
            continue
        out[i, ok] = image[top:top + inner, :, :3][:, cols[ok]].swapaxes(0, 1)
    return out.reshape(rows.count, len(steps), inner * inner, 3)


def _kept_ratios(slots: np.ndarray, icon: np.ndarray) -> np.ndarray:
    """줄마다 그 아이콘이 가장 많이 남은 칸의 비율."""
    count, places, size = slots.shape[:3]
    flat = slots.reshape(count * places, size, 3)
    inside = icon[KEPT_INSET:-KEPT_INSET, KEPT_INSET:-KEPT_INSET].reshape(1, -1, 3).astype(np.float32)
    ok = None
    for color in (inside, inside * DIM_SCALE + DIM_ADD):
        low, high = (np.repeat(np.clip(np.rint(color + d), 0, 255).astype(np.uint8), len(flat), axis=0)
                     for d in (-KEPT_DIFF, KEPT_DIFF))
        match = cv2.inRange(flat, low, high)
        ok = match if ok is None else cv2.bitwise_or(ok, match)
    return (cv2.reduce(ok, 1, cv2.REDUCE_SUM, dtype=cv2.CV_32S).reshape(count, places) / (255.0 * size)).max(axis=1)


def read_rows(image: np.ndarray, rows: PartyRows, icons: dict[str, np.ndarray]) -> list[dict[str, Reading]]:
    """줄마다 버프별 판독 — 점수가 기준 이상이면 그대로 있음, 모자라면 남은 픽셀 비율로 다시 봄."""
    scores = best_scores(image, rows, icons)
    out: list[dict[str, Reading]] = [{} for _ in scores]
    slots = None
    for bid, icon in icons.items():
        weak = [i for i, row in enumerate(scores) if row[bid] < ICON_THRESHOLD]
        kept: dict[int, float] = {}
        if weak:
            if slots is None:
                slots = _slot_pixels(image, rows)
            kept = dict(zip(weak, _kept_ratios(slots[weak], icon).tolist()))
        for i, row in enumerate(scores):
            out[i][bid] = Reading(row[bid], kept.get(i))
    return out


def read_buffs(image: np.ndarray, rows: PartyRows, icons: dict[str, np.ndarray]) -> list[frozenset[str]]:
    """줄마다 있는 버프 id 집합(위에서부터)."""
    return [frozenset(bid for bid, r in row.items() if r.present) for row in read_rows(image, rows, icons)]


def best_scores(image: np.ndarray, rows: PartyRows, icons: dict[str, np.ndarray]) -> list[dict[str, float]]:
    """줄마다 버프별 점수(가려진 픽셀은 따지지 않음 — 있음 판정은 read_rows)."""
    block, y0 = _block(image, rows)
    gray = _gray(block) if block.size else block
    per = {bid: _block_scores(block, gray, y0, rows, icon) for bid, icon in icons.items()}
    return [{bid: per[bid][i] for bid in icons} for i in range(rows.count)]
