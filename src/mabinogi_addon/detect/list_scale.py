"""버프 목록이 그려진 크기(게임 인터페이스 배율) 재기 — 100%가 아닐 때(12-28).

아이콘 한 변은 100%에서 16px, 줄 간격 24px이고 배율만큼 함께 커진다(4K 125% = 20px·30px). 게임이 아이콘을 늘려 그리므로 등록 아이콘을
같은 크기로 늘려 비교하면 100%와 같은 점수가 나온다. 한 틱에 크기 하나씩만 재서 틱 비용을 늘리지 않는다.
같은 방식: detect/skillbar_anchor '작은 인터페이스'(기본 크기 먼저, 안 될 때만 다른 크기).
"""
from __future__ import annotations

import cv2
import numpy as np

from .buff_detector import Detection, detect_buffs
from .icon_matcher import DEFAULT_THRESHOLD
from .slot_grid import likely_cell

ICON = 16
# 자동 찾기(status_panel.find_anchor)가 찾는 크기와 같은 범위. 많이 쓰는 125%·150%부터 가까운 크기 순.
SIZES = (20, 24, 18, 22, 19, 21, 17, 23, 25, 26, 27, 14, 13, 12, 15)
SURE = 0.9          # 이만큼 맞는 아이콘이 있으면 그 크기(목록 아이콘은 0.95~1.0, 다른 크기로는 0.8대)
BETTER = 0.04       # 지금 크기보다 이만큼은 나아야 바꾼다
WAIT_TICKS = 3      # 지금 크기로 이만큼 연속 확실한 아이콘이 없으면 재기 시작
REST_TICKS = 40     # 다 재도 없으면(목록 없음·접힘) 이만큼 쉰다


def resize_templates(templates: dict[str, np.ndarray], size: int, taken: dict[str, float] | None = None) -> dict[str, np.ndarray]:
    """taken: 직접 등록한 그림을 자를 때의 인터페이스 크기(slot_grid.IconSheet와 같은 규칙)."""
    def fit(bid: str, icon: np.ndarray) -> np.ndarray:
        k = size / likely_cell(icon, (taken or {}).get(bid), size)
        return icon if k == 1 else cv2.resize(icon, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k < 1 else cv2.INTER_LINEAR)
    return {bid: fit(bid, t) for bid, t in templates.items()}


def _taken_large(template: np.ndarray) -> bool:
    """사용자가 큰 인터페이스 화면에서 그대로 잘라 등록한 아이콘(100%는 16px) — 이미 그 크기라 늘리지 않는다."""
    return template.shape[0] >= ICON + 2


def text_scales(size: int) -> tuple[float, ...]:
    """아이콘이 이 크기로 보이는 인터페이스 배율(5% 단위) — 글자 크기는 배율로 정해진다."""
    return tuple(n / 20 for n in range(10, 40) if round(ICON * n / 20) == size) or (size / ICON,)


class ScaleFinder:
    def __init__(self, templates: dict[str, np.ndarray], icon_column: tuple[int, int],
                 hand_cut: frozenset[str] = frozenset(), taken: dict[str, float] | None = None) -> None:
        """hand_cut: 직접 등록한 아이콘 — 어느 크기에서 잘랐는지 몰라 지금 크기의 근거로 쓰지 않는다."""
        self._templates, self._column, self._taken = templates, icon_column, taken
        self._unsure = frozenset(bid for bid, t in templates.items() if bid in hand_cut or _taken_large(t))
        self.known: int | None = None  # 기본 아이콘이 확실하게 맞은 마지막 크기
        self._cache: dict[int, dict[str, np.ndarray]] = {ICON: templates if not taken else resize_templates(templates, ICON, taken)}
        self._weak = 0
        self._rest = 0
        self._todo: list[int] = []
        self._best = (0.0, ICON)
        self.failed_sweeps = 0  # 모든 크기를 재도 아이콘이 없던 횟수(크기를 찾으면 0)

    def searching(self, size: int) -> bool:
        """읽고 있는 크기가 맞는지 아직 모르나 — 기본 아이콘으로 확인한 적이 없고, 크기를 한 바퀴 다 재 보기 전."""
        return self.known != size and not self.failed_sweeps and not self._rest

    def templates(self, size: int) -> dict[str, np.ndarray]:
        if size not in self._cache:
            self._cache[size] = resize_templates(self._templates, size, self._taken)
        return self._cache[size]

    def column(self, size: int) -> tuple[int, int]:
        return tuple(round(x * size / ICON) for x in self._column)

    def _score(self, region: np.ndarray, size: int) -> float:
        x0, x1 = self.column(size)
        if region.shape[1] < x0 + size:
            return 0.0
        templates = {bid: t for bid, t in self.templates(size).items()
                     if t.std() > 0 and bid not in self._unsure}  # 무늬 없는 그림은 어디에나 1.0
        found = detect_buffs(region, templates, (x0, x1), DEFAULT_THRESHOLD, inner=size != ICON)
        return max((d.score for d in found), default=0.0)

    def update(self, region: np.ndarray, size: int, detections: list[Detection]) -> int:
        """지금 크기로 찾은 결과를 받고 다음부터 쓸 크기를 돌려준다."""
        # 큰 화면에서 자른 등록 아이콘은 100% 기준에서도 1.0으로 맞아 크기를 말해 주지 않는다
        now = max((d.score for d in detections if d.buff_id not in self._unsure), default=0.0)
        if now >= SURE:
            self.known = size
            self._weak, self._rest, self._todo, self.failed_sweeps = 0, 0, [], 0
            return size
        self._weak += 1
        if self._weak < WAIT_TICKS:
            return size
        if self._rest > 0:
            self._rest -= 1
            return size
        if not self._todo:
            self._todo = [s for s in ((ICON,) + SIZES) if s != size]
            self._best = (0.0, size)
        candidate = self._todo.pop(0)
        self._best = max(self._best, (self._score(region, candidate), candidate))
        score, best = self._best
        if score >= SURE:
            # 이웃 크기가 더 잘 맞을 수 있다(19px 0.9 ↔ 20px 1.0) — 바로 옆만 더 보고 정한다
            for near in (best - 1, best + 1):
                self._best = max(self._best, (self._score(region, near), near))
            score, best = self._best
            self._todo = []
            if score >= now + BETTER:
                self._weak = self.failed_sweeps = 0
                return best
            self._rest = REST_TICKS
        elif not self._todo:
            self._rest = REST_TICKS
            if not any(d.score >= SURE for d in detections):  # 직접 등록한 아이콘이 잘 보이면 못 읽는 크기는 아니다
                self.failed_sweeps += 1
        return size
