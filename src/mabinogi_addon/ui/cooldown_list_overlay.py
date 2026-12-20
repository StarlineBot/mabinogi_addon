"""쿨다운 목록 창 — 제목 '쿨다운 추적'(12-19 사용자 — 예전 '추적 중인 쿨다운') 아래 줄마다 아이콘·이름·남은 시간('120초 전'), 다 차면 초록 '가능'
(docs/collapse-cooldown-spec.md 12-17, 화면 오른쪽 목록 — 사용자 12-17).
가운데 알림 정리(12-19, docs/screen-edit-mode-spec.md 1-1): 미리 알림 구간 줄은 주황 띠 + 크고 굵은 남은 시간, 가능 줄은 초록 띠 + 큰 '가능',
창 테두리 3px도 그 색(가능이 하나라도 있으면 초록, 아니면 곧 가능이 있으면 주황).
가능 줄(띠·'가능' 글자)과 초록 테두리는 가능해진 뒤 blink.BLINK_SEC 동안 그림 투명도로 깜빡인다(0.75.1 — 창 hide/show 아님).

보스 경고 창(PatternWarningOverlay)과 같은 규칙: 고정이면 클릭 통과·필요할 때만 뜸, 해제면 샘플을 띄워 끌어 옮김.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap

from .. import perf_meter
from . import overlay_capture
from .pattern_overlay import _HEADER_H, _HINT, PatternWarningOverlay
from . import blink, overlay_unlocked

_PAD_X, _PAD_Y, _GAP, _ROW_GAP = 10, 6, 8, 4
TITLE = '쿨다운 추적'
READY_COLOR = '#7CE0A0'
SOON_COLOR = '#FFB340'
BIG_SCALE = 1.35  # 강조 줄 남은 시간 글자 배율
BAND_ALPHA = 64
TEXT_COLOR = '#F2E8CB'


class CooldownListOverlay(PatternWarningOverlay):
    def __init__(self) -> None:
        super().__init__(sample='쿨다운 목록', font_scale=.5, bold=False, text_color=TEXT_COLOR)
        self._font_px = max(15, self._font_px)
        self._rows: list[tuple[QPixmap | None, str, str, bool]] = []
        self._sample_rows: list[tuple[QPixmap | None, str, str, bool]] = [(None, '쿨다운 항목', '120초 전', False)]
        self.ready_since: dict[str, float] = {}  # 이름 → 가능해진 시각(깜빡임 시작)
        self.blinker = blink.Ticker(self)

    def set_sample_rows(self, rows) -> None:
        self._sample_rows = list(rows) or self._sample_rows
        if not self._locked:
            self._relayout()
            self.update()

    def show_rows(self, rows, duration_ms: int = 1000) -> None:
        """rows = [(아이콘, 이름, '120초 전' 또는 '가능', 표시)] — 표시: True 가능 · 'soon' 곧 가능(미리 알림 구간) · False 보통.
        고정 상태에서만(위치 조정 중엔 샘플 유지)."""
        if self._paused or not self._locked:
            return
        self._rows = list(rows)
        t = blink.now()
        self.ready_since = {r[1]: self.ready_since.get(r[1], t) for r in self._rows if r[3] is True}
        self.blinker.sync(lambda: any(blink.blinking(v) for v in self.ready_since.values()))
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

    def hideEvent(self, event) -> None:
        self.blinker.stop()
        super().hideEvent(event)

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

    def _big(self) -> QFont:
        font = self._font()
        font.setPixelSize(round(self._font_px * BIG_SCALE))
        font.setBold(True)
        return font

    def _metrics(self):
        fm = QFontMetrics(self._font())
        bold = self._font()
        bold.setBold(True)
        bm = QFontMetrics(bold)
        big = QFontMetrics(self._big())
        rows = self._current_rows()
        icon = round(self._font_px * 1.7)
        name_w = max((fm.horizontalAdvance(r[1]) for r in rows), default=0)
        # 강조 글자 폭을 늘 잡아 둔다 — 곧 가능·가능으로 바뀌어도 창 폭이 튀지 않게
        time_w = max([(big if r[3] else bm).horizontalAdvance(r[2]) for r in rows] + [big.horizontalAdvance('000초 전')])
        row_h = max(icon, big.height())
        title_w = bm.horizontalAdvance(TITLE)
        return icon, name_w, time_w, row_h, bold, title_w

    def row_center_y(self, index: int) -> int:
        """index(0부터) 줄 세로 가운데(창 안 y) — '사용 가능!' 알약 자리(1-3)."""
        row_h = self._metrics()[3]
        header = (0 if self._locked else _HEADER_H) + _PAD_Y + self._title_h()
        return header + index * (row_h + _ROW_GAP) + row_h // 2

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
        if not self._locked:
            overlay_unlocked.paint_back(p, self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 16, 24, 190))
        p.drawRoundedRect(band, 6, 6)
        if not self._locked:
            hint = QFont()
            hint.setPixelSize(11)
            p.setFont(hint)
            p.setPen(QColor(150, 200, 190))
            p.drawText(_PAD_X, 0, self.width() - _PAD_X, _HEADER_H,
                       int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), _HINT)
        marks = [r[3] for r in rows]
        edge = READY_COLOR if True in marks else (SOON_COLOR if 'soon' in marks else None)
        if edge is not None and self._locked:
            if edge == READY_COLOR:
                p.setOpacity(max((blink.alpha(self.ready_since.get(r[1])) for r in rows if r[3] is True), default=1.0))
            pen = QPen(QColor(edge))
            pen.setWidth(3)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(band).adjusted(1.5, 1.5, -1.5, -1.5), 6, 6)
            p.setOpacity(1.0)
        y = header + _PAD_Y
        p.setFont(bold)
        p.setPen(QColor(TEXT_COLOR))
        p.drawText(QRect(_PAD_X, y, self.width() - _PAD_X * 2, self._title_h() - _ROW_GAP),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), TITLE)
        y += self._title_h()
        for pixmap, name, text, mark in rows:
            color = READY_COLOR if mark is True else (SOON_COLOR if mark == 'soon' else None)
            flash = blink.alpha(self.ready_since.get(name)) if mark is True else 1.0
            if color is not None:
                p.setOpacity(flash)
                fill = QColor(color)
                fill.setAlpha(BAND_ALPHA)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(fill)
                p.drawRoundedRect(QRect(_PAD_X // 2, y - _ROW_GAP // 2, self.width() - _PAD_X, row_h + _ROW_GAP), 4, 4)
                p.setOpacity(1.0)
            if pixmap is not None and not pixmap.isNull():
                p.drawPixmap(QRect(_PAD_X, y + (row_h - icon) // 2, icon, icon), pixmap)
            p.setFont(self._font())
            p.setPen(QColor(TEXT_COLOR))
            x = _PAD_X + icon + _GAP
            p.drawText(QRect(x, y, name_w, row_h), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), name)
            p.setFont(self._big() if color is not None else bold)
            p.setPen(QColor(color or TEXT_COLOR))
            p.setOpacity(flash)
            p.drawText(QRect(self.width() - _PAD_X - time_w, y, time_w, row_h),
                       int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), text)
            p.setOpacity(1.0)
            y += row_h + _ROW_GAP
        if not self._locked:
            overlay_unlocked.paint_border(p, self.rect())
        p.end()
