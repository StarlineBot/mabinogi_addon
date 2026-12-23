"""파티 목록(왼쪽 스킬 단축바 아래)에서 파티원 줄과 줄마다 받은 버프 찾기 — docs/party-buff-check-spec.md.

줄마다 같은 x에 금색 체크 표시가 있고, 그 오른쪽에 받은 버프 아이콘(앱 버프 아이콘과 같은 16px, 배율 1.0)이 늘어선다.
- 줄: 체크 표시 틀(templates/party/check.png)의 원 안쪽 9×9(바탕이 안 섞임 — 흰·노랑·검정 바탕 모두 1.0)를 흑백으로
  찾고, 같은 x에 고른 간격으로 선 것만 한 목록으로 본다(마스크 맞춤 0.66ms → 흑백 안쪽 0.03ms 안팎, QA 12-17).
- 버프: 줄의 아이콘 띠에서 흑백으로 후보 자리를 찾고(빠름), 그 자리만 색(BGR) TM_CCOEFF_NORMED로 다시 재 문턱을 넘으면 '있음'
  (1080p: 전장의 서곡 0.983·행진곡 0.929·상태지원 1.000, 다른 버프 ≤0.65 — 흑백만 쓰면 다른 버프가 0.8 가까이 올라 색으로 확인).
  닉네임은 읽지 않는다(줄 번호만).
- 두 열 배치(12-19 사용자 — 필드를 나눠 사냥하는 한 던전, 최대 8명 4줄씩 두 열, 체크 표시·번호 없음): 줄마다 이름 오른쪽의
  필드 아이콘(templates/party/field_left·right.png, 16px)을 기준으로 줄을 찾고, 그 줄 이름 아래 띠에서 버프를 읽는다.
  두 열을 모두 읽는다(12-19 사용자 결정: 아이디·번호가 없어 '내 열'을 고르지 않음). 멀리 있는 사람은 아이콘 줄이 통째로 안 보이고
  가까이 오면 보이므로(사용자 12-23 오알림), 줄마다 아이콘이 하나라도 있는지(rows_with_icons)를 함께 읽어
  '빠짐'과 '안 보임'을 가른다 — 판단은 tracker.party_buffs.PartyWatch.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .. import image_io

CHECK_PATH = Path(__file__).parent / "templates" / "party" / "check.png"
FIELD_PATHS = tuple(Path(__file__).parent / "templates" / "party" / f"field_{side}.png" for side in ("left", "right"))
FRAME_PATH = Path(__file__).parent / "templates" / "party" / "icon_frame.png"  # 버프 아이콘 바깥 1px 테두리(모든 아이콘 공통)
FRAME_MAX_DIFF = 25      # 테두리 평균 색 차 — 실측(네 장 15줄): 아이콘 있는 칸 0.0, 없는 칸 52.8 이상
FIELD_THRESHOLD = 0.85
SPLIT_STRIP_LEFT = -94   # 필드 아이콘 왼쪽 → 버프 띠 시작(첫 아이콘이 이름 아래 x−92, 2560 실측 220220·230523)
SPLIT_STRIP_TOP = 28     # 필드 아이콘 위 → 버프 띠 위(아이콘이 +30, 이름·HP바 아래 줄)
SPLIT_PITCH = 52         # 두 열 배치 줄 간격(2560 실측)
SPLIT_ROWS = 4           # 열마다 최대 줄
SPLIT_COLUMN_GAP = 175   # 두 열 사이(필드 아이콘 x 차, 2560 실측) — 줄 다시 찾기는 이 자리 둘레 띠만
SPLIT_STRIP_WIDTH = 170  # 열 간격(175)보다 좁게 — 왼쪽 열 띠가 오른쪽 열 버프(같은 높이)를 읽지 않게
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
    split_xs: tuple[int, ...] | None = None  # 두 열 배치면 줄마다 필드 아이콘 x(ys와 짝), 체크 배치면 None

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
    """두 열 배치 목록 영역: 열마다 4줄·버프 띠까지(사람이 늘어도 영역 안)."""
    height, width = frame.shape[:2]
    x0 = max(0, min(rows.split_xs) + SPLIT_STRIP_LEFT - 4)
    x1 = min(width, max(rows.split_xs) + SPLIT_STRIP_LEFT + SPLIT_STRIP_WIDTH + 4)
    top = min(rows.ys)
    y0 = max(0, top - AREA_TOP)
    y1 = min(height, top + SPLIT_PITCH * (SPLIT_ROWS - 1) + SPLIT_STRIP_TOP + STRIP_HEIGHT + AREA_TOP)
    local = PartyRows(rows.x - x0, tuple(y - y0 for y in rows.ys), tuple(x - x0 for x in rows.split_xs))
    return (x0, y0, x1 - x0, y1 - y0), local


def find_party_list(frame: np.ndarray) -> tuple[tuple[int, int, int, int], PartyRows] | None:
    """화면 전체에서 파티 목록 자동 찾기 → ((x, y, w, h) 프레임 좌표, 줄). 2줄 이상 고른 간격일 때만.
    체크 표시 목록이 없으면 두 열 배치(필드 아이콘, 두 열 합쳐 2줄 이상)."""
    score = _check_score(frame)
    if score is None:
        return None
    columns = [c for c in _columns(_peaks(score, CHECK_THRESHOLD, check_template()[0].shape[0])) if c.count >= 2]
    if not columns:
        split = find_split_rows(frame)
        if split is None or split.count < 2:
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
MARK_GAP = 8            # 테두리·파티창 오른쪽 끝 → 알약


def mark_box(rows: PartyRows, row: int) -> tuple[int, int, int, int]:
    """row(1부터) 줄 버프 아이콘 줄 앞쪽 테두리(영역 안 물리 px x, y, w, h) — 판독 띠와 같은 자리."""
    i = row - 1
    if rows.split_xs is not None:
        x, y = rows.split_xs[i] + SPLIT_STRIP_LEFT, rows.ys[i] + SPLIT_STRIP_TOP
    else:
        x, y = rows.x + check_template()[0].shape[1] + STRIP_LEFT, rows.ys[i] + STRIP_TOP
    return max(0, x), max(0, y), MARK_ICONS * MARK_PITCH + 2, STRIP_HEIGHT


def mark_pill_x(rows: PartyRows, box: tuple[int, int, int, int]) -> int:
    """알약 왼쪽 x(영역 안) — 두 열이면 파티창 오른쪽 바깥(왼쪽 열 알약이 오른쪽 열을 가리지 않게), 한 열이면 테두리 바로 옆."""
    if rows.split_xs is not None:
        return max(rows.split_xs) + SPLIT_STRIP_LEFT + SPLIT_STRIP_WIDTH + MARK_GAP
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


def _split_block(image: np.ndarray, rows: PartyRows):
    """두 열 배치: 줄마다 이름 아래 띠(STRIP_HEIGHT × SPLIT_STRIP_WIDTH)를 위아래로 쌓은 한 덩어리(BGR, 흑백)."""
    strips = []
    for x, y in zip(rows.split_xs, rows.ys):
        x0, y0 = max(0, x + SPLIT_STRIP_LEFT), max(0, y + SPLIT_STRIP_TOP)
        strip = np.zeros((STRIP_HEIGHT, SPLIT_STRIP_WIDTH, 3), np.uint8)
        part = image[y0:y0 + STRIP_HEIGHT, x0:x0 + SPLIT_STRIP_WIDTH, :3]
        strip[:part.shape[0], :part.shape[1]] = part
        strips.append(strip)
    block = np.ascontiguousarray(np.vstack(strips))
    return block, _gray(block)


def _split_scores(block: np.ndarray, gray: np.ndarray, count: int, icon: np.ndarray) -> list[float]:
    """쌓은 띠를 흑백 한 번 맞춘 뒤 줄마다 최고 자리만 색으로 다시 잼(체크 배치 _block_scores와 같은 방식)."""
    score = np.nan_to_num(cv2.matchTemplate(gray, _gray(icon), cv2.TM_CCOEFF_NORMED), nan=0.0)
    out = []
    for index in range(count):
        top = index * STRIP_HEIGHT
        part = score[top:top + STRIP_HEIGHT - ICON_SIZE + 1]  # 띠 경계를 넘는 자리는 안 봄
        py, px = np.unravel_index(int(np.argmax(part)), part.shape)
        best = float(part[py, px])
        if best >= PREFILTER:
            py += top
            patch = block[max(top, py - 1):min(top + STRIP_HEIGHT, py + ICON_SIZE + 1), max(0, px - 1):px + ICON_SIZE + 1]
            best = float(np.nan_to_num(cv2.matchTemplate(patch, icon, cv2.TM_CCOEFF_NORMED), nan=0.0).max())
        out.append(best)
    return out


def read_buffs(image: np.ndarray, rows: PartyRows, icons: dict[str, np.ndarray],
               threshold: float = ICON_THRESHOLD) -> list[frozenset[str]]:
    """줄마다 있는 버프 id 집합(위에서부터 — 두 열 배치면 왼쪽 열 다음 오른쪽 열)."""
    found = [set() for _ in rows.ys]
    if rows.split_xs is not None:
        block, gray = _split_block(image, rows)
        for bid, icon in icons.items():
            for index, value in enumerate(_split_scores(block, gray, rows.count, icon)):
                if value >= threshold:
                    found[index].add(bid)
        return [frozenset(f) for f in found]
    block, y0 = _block(image, rows)
    gray = _gray(block) if block.size else block
    for bid, icon in icons.items():
        for index, value in enumerate(_block_scores(block, gray, y0, rows, icon)):
            if value >= threshold:
                found[index].add(bid)
    return [frozenset(f) for f in found]


_frame_cache: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None


def _icon_frame() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(테두리 색 N×3, 그 픽셀의 y, x) — y·x는 [밀림 9가지, 칸, N]: 띠(1px 여유) 안에서 볼 자리."""
    global _frame_cache
    if _frame_cache is None:
        rgba = image_io.imread(FRAME_PATH, cv2.IMREAD_UNCHANGED)
        ys, xs = (v[::3] for v in np.nonzero(rgba[..., 3]))  # 세 픽셀에 하나면 충분(있음 0.0 / 없음 50 안팎)
        shift = np.array([(dy, dx) for dy in range(3) for dx in range(3)])
        slots = np.arange((SPLIT_STRIP_WIDTH - 2) // MARK_PITCH) * MARK_PITCH
        y = np.broadcast_to(shift[:, None, None, 0] + ys, (len(shift), len(slots), len(ys)))
        _frame_cache = rgba[ys, xs, :3].astype(np.int16), y, shift[:, None, None, 1] + slots[None, :, None] + xs
    return _frame_cache


def rows_with_icons(image: np.ndarray, rows: PartyRows) -> list[bool] | None:
    """두 열 배치: 줄마다 버프 아이콘이 하나라도 있는지 — 켠 버프가 아니라 아무 아이콘이든(공통 테두리로 봄).
    맨 앞 아이콘이 깜빡여 꺼진 순간도 있으니 띠의 모든 칸을 본다. 체크 표시 배치면 None(가르지 않음)."""
    if rows.split_xs is None:
        return None
    colors, ys, xs = _icon_frame()
    out = []
    for x, y in zip(rows.split_xs, rows.ys):
        x0, y0 = x + SPLIT_STRIP_LEFT + 1, y + SPLIT_STRIP_TOP + 1  # 첫 아이콘(+2, +2)에서 1px 여유
        strip = np.zeros((ICON_SIZE + 2, SPLIT_STRIP_WIDTH, 3), np.int16)
        part = image[max(0, y0):y0 + strip.shape[0], max(0, x0):x0 + strip.shape[1], :3]
        top, left = max(0, -y0), max(0, -x0)
        strip[top:top + part.shape[0], left:left + part.shape[1]] = part[:strip.shape[0] - top, :strip.shape[1] - left]
        diff = np.abs(strip[ys, xs] - colors).mean(axis=(2, 3))
        out.append(bool(diff.min() <= FRAME_MAX_DIFF))
    return out


def best_scores(image: np.ndarray, rows: PartyRows, icons: dict[str, np.ndarray]) -> list[dict[str, float]]:
    """줄마다 버프별 점수(진단·테스트용 — read_buffs와 같은 계산)."""
    if rows.split_xs is not None:
        block, gray = _split_block(image, rows)
        per = {bid: _split_scores(block, gray, rows.count, icon) for bid, icon in icons.items()}
        return [{bid: per[bid][i] for bid in icons} for i in range(rows.count)]
    block, y0 = _block(image, rows)
    gray = _gray(block) if block.size else block
    per = {bid: _block_scores(block, gray, y0, rows, icon) for bid, icon in icons.items()}
    return [{bid: per[bid][i] for bid in icons} for i in range(rows.count)]
