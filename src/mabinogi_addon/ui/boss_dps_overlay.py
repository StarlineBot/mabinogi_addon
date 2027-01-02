"""보스 DPS 창(docs/boss-dps-spec.md 4절) — 글자만 그린다. 보이기·잠금·자리는 공용 부품(overlay_host)이 맡는다.

전투 중 한 줄(`추정 366만/초 · 4:12`)과 처치 결과 두세 줄이 같은 창·같은 자리라, 창 크기는 결과 크기로 고정하고
글자 둘레만 어둡게 칠한다(가운데 위 맞춤).
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter

from .. import perf_meter
from . import overlay_unlocked
from .overlay_base import MovableOverlay

BASE_W, BASE_H = 400, 84
TEXT, SUB = QColor(255, 255, 255), QColor(205, 210, 220)
EXAMPLE = ("추정 330만/초 · 4:12",)
BIG, SMALL, GAP, PAD = 20, 15, 3, 7


class BossDpsOverlay(MovableOverlay):
    def __init__(self, scale_percent: int = 100) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._locked = True
        self._lines: tuple[str, ...] = ()
        self._stale = False
        self.set_scale(scale_percent)

    def set_lines(self, lines, stale: bool = False) -> None:
        """첫 줄은 크게, 나머지는 작게. 바뀔 때만 다시 그린다."""
        state = tuple(lines), bool(stale)
        if state != (self._lines, self._stale):
            self._lines, self._stale = state
            self.update()

    def state(self) -> tuple:
        return self._lines, self._stale

    def set_scale(self, percent) -> None:
        self._scale = max(50, min(300, int(percent))) / 100
        self.resize(round(BASE_W * self._scale), round(BASE_H * self._scale))
        self.update()

    def set_opacity(self, percent) -> None:
        self.setWindowOpacity(int(percent) / 100)

    def set_locked(self, locked: bool) -> None:
        self._apply_lock(locked)
        self.update()

    def _fonts(self, lines) -> list[QFont]:
        """줄마다 글꼴 — 창보다 넓은 줄은 들어갈 만큼 줄인다."""
        room, fonts = self.width() - 4 * PAD * self._scale, []
        for i, text in enumerate(lines):
            font = QFont()
            font.setBold(i == 0)
            size = (SMALL if i else BIG) * self._scale
            font.setPixelSize(max(8, round(size)))
            width = QFontMetrics(font).horizontalAdvance(text)
            if width > room:
                font.setPixelSize(max(8, int(size * room / width)))
            fonts.append(font)
        return fonts

    @perf_meter.timed("그리기·보스 DPS")
    def paintEvent(self, _event) -> None:
        lines = self._lines or (() if self._locked else EXAMPLE)
        if not lines:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._locked:
            overlay_unlocked.paint_back(p, self.rect())
        if self._stale and self._lines:
            p.setOpacity(0.5)
        s, fonts = self._scale, self._fonts(lines)
        metrics = [QFontMetrics(f) for f in fonts]
        width = max(m.horizontalAdvance(t) for m, t in zip(metrics, lines)) + 4 * PAD * s
        height = sum(m.height() for m in metrics) + GAP * s * (len(lines) - 1) + 2 * PAD * s
        box = QRectF((self.width() - width) / 2, 1, width, min(height, self.height() - 2))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(28, 28, 32, 205))
        p.drawRoundedRect(box, 6 * s, 6 * s)
        y = box.top() + PAD * s
        for i, (text, font, m) in enumerate(zip(lines, fonts, metrics)):
            p.setFont(font)
            p.setPen(SUB if i else TEXT)
            p.drawText(QRectF(0, y, self.width(), m.height()), Qt.AlignmentFlag.AlignCenter, text)
            y += m.height() + GAP * s
        if not self._locked:
            overlay_unlocked.paint_border(p, self.rect())
        p.end()
