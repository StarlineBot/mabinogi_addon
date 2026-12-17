"""파티 목록(왼쪽 스킬 단축바 아래)에서 파티원 줄과 줄마다 받은 버프 찾기 — docs/party-buff-check-spec.md.

줄마다 같은 x에 금색 체크 표시가 있고, 그 오른쪽에 받은 버프 아이콘(앱 버프 아이콘과 같은 16px, 배율 1.0)이 늘어선다.
- 줄: 체크 표시 틀(templates/party/check.png, 원 모양 마스크)로 찾고, 같은 x에 고른 간격으로 선 것만 한 목록으로 본다.
- 버프: 줄의 아이콘 띠에서 TM_CCOEFF_NORMED 최고값이 문턱을 넘으면 '있음'(1080p: 전장의 서곡 0.983·행진곡 0.929·상태지원
  1.000, 다른 버프 ≤0.65). 닉네임은 읽지 않는다(줄 번호만).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .. import image_io

CHECK_PATH = Path(__file__).parent / "templates" / "party" / "check.png"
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

    @property
    def count(self) -> int:
        return len(self.ys)


_check_cache: tuple[np.ndarray, np.ndarray] | None = None


def check_template() -> tuple[np.ndarray, np.ndarray]:
    global _check_cache
    if _check_cache is None:
        rgba = image_io.imread(CHECK_PATH, cv2.IMREAD_UNCHANGED)
        _check_cache = (np.ascontiguousarray(rgba[..., :3]), cv2.merge([rgba[..., 3]] * 3))
    return _check_cache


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
    template, mask = check_template()
    if image is None or image.ndim != 3 or image.shape[0] < template.shape[0] or image.shape[1] < template.shape[1]:
        return None
    score = cv2.matchTemplate(np.ascontiguousarray(image[..., :3]), template, cv2.TM_CCOEFF_NORMED, mask=mask)
    return np.nan_to_num(score, nan=0.0, posinf=0.0, neginf=0.0)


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


def find_rows(image: np.ndarray, near_x: int | None = None) -> PartyRows | None:
    """영역 안 파티 줄(체크 표시). 하나도 없으면 None(목록 닫힘·가림).
    near_x(지난번 체크 열 x)를 주면 그 열 둘레 띠만 본다 — 마스크 맞춤이 영역 전체면 12ms, 띠면 1ms 안팎."""
    if image is None or image.ndim != 3:
        return None
    left = 0
    if near_x is not None:
        left = max(0, near_x - BAND)
        image = image[:, left:near_x + check_template()[0].shape[1] + BAND]
    score = _check_score(image)
    if score is None:
        return None
    columns = _columns(_peaks(score, CHECK_THRESHOLD, check_template()[0].shape[0]))
    if not columns:
        return None
    return PartyRows(columns[0].x + left, columns[0].ys)


def find_party_list(frame: np.ndarray) -> tuple[tuple[int, int, int, int], PartyRows] | None:
    """화면 전체에서 파티 목록 자동 찾기 → ((x, y, w, h) 프레임 좌표, 줄). 2줄 이상 고른 간격일 때만."""
    score = _check_score(frame)
    if score is None:
        return None
    columns = [c for c in _columns(_peaks(score, CHECK_THRESHOLD, check_template()[0].shape[0])) if c.count >= 2]
    if not columns:
        return None
    rows = columns[0]
    pitch = rows.ys[1] - rows.ys[0]
    height, width = frame.shape[:2]
    x0 = max(0, rows.x - AREA_LEFT)
    x1 = min(width, rows.x + check_template()[0].shape[1] + AREA_RIGHT)
    y0 = max(0, rows.ys[0] - AREA_TOP)
    y1 = min(height, rows.ys[0] + pitch * (MAX_ROWS - 1) + check_template()[0].shape[0] + AREA_TOP)
    local = PartyRows(rows.x - x0, tuple(y - y0 for y in rows.ys))
    return (x0, y0, x1 - x0, y1 - y0), local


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


def _block_scores(image: np.ndarray, rows: PartyRows, icon: np.ndarray) -> list[float]:
    """모든 줄의 아이콘 띠를 한 덩어리로 한 번 맞춘 뒤 줄마다 최고 점수(줄마다 따로 맞추는 것보다 빠름)."""
    width = check_template()[0].shape[1]
    x0 = max(0, rows.x + width + STRIP_LEFT)
    y0 = max(0, rows.ys[0] + STRIP_TOP)
    block = image[y0:rows.ys[-1] + STRIP_TOP + STRIP_HEIGHT, x0:x0 + STRIP_WIDTH]
    if block.shape[0] < ICON_SIZE or block.shape[1] < ICON_SIZE:
        return [0.0] * rows.count
    score = np.nan_to_num(cv2.matchTemplate(block, icon, cv2.TM_CCOEFF_NORMED), nan=0.0)
    out = []
    for y in rows.ys:
        top = max(0, y + STRIP_TOP - y0)
        part = score[top:top + STRIP_HEIGHT - ICON_SIZE + 1]
        out.append(float(part.max()) if part.size else 0.0)
    return out


def read_buffs(image: np.ndarray, rows: PartyRows, icons: dict[str, np.ndarray],
               threshold: float = ICON_THRESHOLD) -> list[frozenset[str]]:
    """줄마다 있는 버프 id 집합(위에서부터)."""
    found = [set() for _ in rows.ys]
    bgr = np.ascontiguousarray(image[..., :3])
    for bid, icon in icons.items():
        for index, value in enumerate(_block_scores(bgr, rows, icon)):
            if value >= threshold:
                found[index].add(bid)
    return [frozenset(f) for f in found]


def best_scores(image: np.ndarray, rows: PartyRows, icons: dict[str, np.ndarray]) -> list[dict[str, float]]:
    """줄마다 버프별 최고 점수(진단·테스트용)."""
    bgr = np.ascontiguousarray(image[..., :3])
    per = {bid: _block_scores(bgr, rows, icon) for bid, icon in icons.items()}
    return [{bid: per[bid][i] for bid in icons} for i in range(rows.count)]
