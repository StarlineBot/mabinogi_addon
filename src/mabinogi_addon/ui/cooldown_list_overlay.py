"""쿨다운 목록 창 — 제목 '쿨다운 추적'(12-19 사용자 — 예전 '추적 중인 쿨다운') 아래 줄마다 아이콘·이름·남은 시간('120초 전'), 다 차면 초록 '가능'
(docs/collapse-cooldown-spec.md 12-17, 화면 오른쪽 목록 — 사용자 12-17).

보스 경고 창(PatternWarningOverlay)과 같은 규칙: 고정이면 클릭 통과·필요할 때만 뜸, 해제면 샘플을 띄워 끌어 옮김.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPixmap

from .. import perf_meter
from . import overlay_capture
from .pattern_overlay import _HEADER_H, _HINT, PatternWarningOverlay

_PAD_X, _PAD_Y, _GAP, _ROW_GAP = 10, 6, 8, 4
TITLE = '쿨다운 추적'
READY_COLOR = '#7CE0A0'
TEXT_COLOR = '#F2E8CB'


class CooldownListOverlay(PatternWarningOverlay):
    def __init__(self) -> None:
        super().__init__(sample='쿨다운 목록', font_scale=.5, bold=False, text_color=TEXT_COLOR)
        self._font_px = max(15, self._font_px)
        self._rows: list[tuple[QPixmap | None, str, str, bool]] = []
        self._sample_rows: list[tuple[QPixmap | None, str, str, bool]] = [(None, '쿨다운 항목', '120초 전', False)]

    def set_sample_rows(self, rows) -> None:
        self._sample_rows = list(rows) or self._sample_rows
        if not self._locked:
            self._relayout()
            self.update()

    def show_rows(self, rows, duration_ms: int = 1000) -> None:
        """rows = [(아이콘, 이름, '02:47' 또는 '가능', 다 참)]. 고정 상태에서만(위치 조정 중엔 샘플 유지)."""
        if self._paused or not self._locked:
            return
        self._rows = list(rows)
        if not self._rows:
            self._timer.stop()
            self.hide()
            return
        self._relayout()
        self.show()
        overlay_capture.raise_overlay(self)
        from ..system.clickthrough import set_click_through
        set_click_through(self, True)
        self._timer.start(duration_ms)
        self.update()

    def _on_timeout(self) -> None:
        self._rows = []
        super()._on_timeout()

    def set_locked(self, locked: bool) -> None:
        if locked:
            self._rows = []
        super().set_locked(locked)

    def set_paused(self, paused):
        self._rows = []
        super().set_paused(paused)

    def _current_rows(self):
        return self._rows or (self._sample_rows if not self._locked else [])

    def _font(self) -> QFont:
        font = QFont()
        font.setPixelSize(self._font_px)
        return font

    def _metrics(self):
        fm = QFontMetrics(self._font())
        bold = self._font()
        bold.setBold(True)
        bm = QFontMetrics(bold)
        rows = self._current_rows()
        icon = round(self._font_px * 1.7)
        name_w = max((fm.horizontalAdvance(r[1]) for r in rows), default=0)
        time_w = max([bm.horizontalAdvance(r[2]) for r in rows] + [bm.horizontalAdvance('000초 전')])
        row_h = max(icon, fm.height())
        title_w = bm.horizontalAdvance(TITLE)
        return icon, name_w, time_w, row_h, bold, title_w

    def _title_h(self):
        return QFontMetrics(self._font()).height() + _ROW_GAP

    def _relayout(self) -> None:
        rows = self._current_rows()
        icon, name_w, time_w, row_h, _, title_w = self._metrics()
        header = (0 if self._locked else _HEADER_H) + self._title_h()
        width = max(_PAD_X * 2 + icon + _GAP + name_w + _GAP * 2 + time_w, _PAD_X * 2 + title_w)
        if not self._locked:
            hint = QFont()
            hint.setPixelSize(11)
            width = max(width, QFontMetrics(hint).horizontalAdvance(_HINT) + _PAD_X * 2)
        height = _PAD_Y * 2 + len(rows) * row_h + max(0, len(rows) - 1) * _ROW_GAP + header
        self.resize(width, max(height, header + _PAD_Y * 2 + row_h))

    @perf_meter.timed("그리기·쿨다운 목록")
    def paintEvent(self, _event) -> None:
        rows = self._current_rows()
        if not rows:
            return
        icon, name_w, time_w, row_h, bold, _ = self._metrics()
        header = 0 if self._locked else _HEADER_H
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        band = self.rect().adjusted(0, header, 0, 0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 16, 24, 190))
        p.drawRoundedRect(band, 6, 6)
        if not self._locked:
            p.setPen(QColor(0, 209, 167))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(band, 6, 6)
            hint = QFont()
            hint.setPixelSize(11)
            p.setFont(hint)
            p.setPen(QColor(150, 200, 190))
            p.drawText(_PAD_X, 0, self.width() - _PAD_X, _HEADER_H,
                       int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), _HINT)
        y = header + _PAD_Y
        p.setFont(bold)
        p.setPen(QColor(TEXT_COLOR))
        p.drawText(QRect(_PAD_X, y, self.width() - _PAD_X * 2, self._title_h() - _ROW_GAP),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), TITLE)
        y += self._title_h()
        for pixmap, name, text, ready in rows:
            if pixmap is not None and not pixmap.isNull():
                p.drawPixmap(QRect(_PAD_X, y + (row_h - icon) // 2, icon, icon), pixmap)
            p.setFont(self._font())
            p.setPen(QColor(TEXT_COLOR))
            x = _PAD_X + icon + _GAP
            p.drawText(QRect(x, y, name_w, row_h), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), name)
            p.setFont(bold)
            p.setPen(QColor(READY_COLOR if ready else TEXT_COLOR))
            p.drawText(QRect(self.width() - _PAD_X - time_w, y, time_w, row_h),
                       int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), text)
            y += row_h + _ROW_GAP
        p.end()
