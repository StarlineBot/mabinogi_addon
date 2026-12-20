"""끌어서 옮기는 게임 위 오버레이의 '잠금 풀림' 모양 — 모든 창이 이 함수만 쓴다(QA 반려 12-20, 사용자 '통일된 느낌도 없고').

잠금 풀림: ① 창 전체 옅은 검정(0,0,0,120) — Windows는 레이어드 창의 완전 투명 픽셀을 클릭 통과시키므로,
빈 곳이 없어야 창 어디를 잡아도 끌린다 ② 민트 1px 점선 테두리 ③ 이동 커서(SizeAll).
잠금: 셋 다 없음(화살표·채우기 없음·테두리 없음 = 게임 위 실제 표시 그대로).

쓰는 법: set_locked에서 apply_cursor, paintEvent 맨 처음 paint_back(내용 아래), 맨 끝 paint_border(내용 위).
새 오버레이도 이 셋을 쓰지 않으면 tests/test_overlay_unlocked.py가 실패한다.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen

SHADE = QColor(0, 0, 0, 120)
MINT = QColor(0, 209, 167)


def apply_cursor(widget, locked: bool) -> None:
    widget.setCursor(Qt.CursorShape.ArrowCursor if locked else Qt.CursorShape.SizeAllCursor)


def paint_back(painter: QPainter, rect: QRect) -> None:
    """내용 아래 깔 옅은 바탕(잠금 풀림일 때만 부른다)."""
    painter.save()
    painter.setOpacity(1.0)
    painter.fillRect(rect, SHADE)
    painter.restore()


def paint_border(painter: QPainter, rect: QRect) -> None:
    """내용 위에 그릴 민트 점선 테두리(잠금 풀림일 때만 부른다)."""
    painter.save()
    painter.setOpacity(1.0)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    painter.setPen(QPen(MINT, 1, Qt.PenStyle.DashLine))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(QRect(rect).adjusted(0, 0, -1, -1))
    painter.restore()
