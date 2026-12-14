"""퀘스트 표시 ! · ? 그리기(기획 12-03 — docs/pet-game-awareness-spec.md 8절).

그림은 assets/quest_marks/<종류>/00~40.webp(12fps 반복, scripts/build_quest_marks.py) — 종류 offer(노란 !)·progress(회색 ?)·
done(노란 ?). anchors.json의 꼬리 끝(원본 px)을 받은 점에 맞춰 그린다(펫 머리 위·카드 얼굴 쪽). 화면 크기 = 원본 × SCALE
(말풍선 폭 112 → 56px). 한 번에 한 종류만 읽어 둔다(바뀌면 그 종류로 다시 — 메모리 약 3MB).
"""
from __future__ import annotations

import json

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QPainter

from .. import paths

SCALE = 0.5
KINDS = ("offer", "progress", "done", "event")
LOOKS = {"event": "offer"}   # ♥125 이벤트 '!'(기획 12-14)는 받기 전 !와 같은 그림


def _root():
    return paths.resource_dir() / "quest_marks"


class QuestMarks:
    """한 종류의 프레임을 들고 있다가 지금 시각 장을 그림."""

    def __init__(self) -> None:
        self.kind: str | None = None
        self._frames: list[QImage] = []
        self._tail = (0.0, 0.0)
        self._fps = 12
        try:
            self._meta = json.loads((_root() / "anchors.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._meta = {}

    def set_kind(self, kind: str | None) -> None:
        if kind == self.kind:
            return
        self.kind = kind if kind in KINDS else None
        self._frames = []
        look = LOOKS.get(self.kind or "", self.kind or "")
        meta = self._meta.get(look)
        if not meta:
            self.kind = None
            return
        folder = _root() / look
        frames = [QImage(str(folder / f"{i:02d}.webp")) for i in range(int(meta.get("frames", 0)))]
        self._frames = [f for f in frames if not f.isNull()]
        self._tail = tuple(float(v) for v in meta.get("tail", (0, 0)))
        self._fps = int(meta.get("fps", 12)) or 12
        if not self._frames:
            self.kind = None

    def index(self, now: float) -> int:
        return int(now * self._fps) % len(self._frames) if self._frames else -1

    def rect(self, tail: QPointF, now: float = 0.0) -> QRectF:
        """꼬리 끝을 tail에 맞춘 그림 자리(없으면 빈 사각형)."""
        if not self._frames:
            return QRectF()
        image = self._frames[max(0, self.index(now))]
        return QRectF(tail.x() - self._tail[0] * SCALE, tail.y() - self._tail[1] * SCALE,
                      image.width() * SCALE, image.height() * SCALE)

    def paint(self, p: QPainter, tail: QPointF, now: float) -> QRectF:
        """지금 장을 그리고 그린 자리를 돌려줌(누르기 판정용)."""
        if not self._frames:
            return QRectF()
        rect = self.rect(tail, now)
        p.drawImage(rect, self._frames[self.index(now)])
        return rect


_SHARED: dict[str, QuestMarks] = {}


def shared(kind: str | None) -> QuestMarks | None:
    """종류마다 하나만 읽어 여러 카드가 같이 씀(동행 탭)."""
    if kind not in KINDS:
        return None
    marks = _SHARED.get(kind)
    if marks is None:
        marks = _SHARED[kind] = QuestMarks()
        marks.set_kind(kind)
    return marks if marks.kind else None
