"""미니게임 판 그리기·누르기(docs/minigame-spec.md 8·9절, 모양 기준은 체험판). 규칙은 minigame/ 순수 모듈."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from .. import paths
from ..minigame import fence, light, number_fill, seats

MINT, SOFT, RED = "#00c8a0", "#8fdccc", "#ff7b72"
ZONE = "#21403c"
INK = "#14171c"


@dataclass
class Look:
    """그릴 때만 쓰는 표시."""
    zone: set = field(default_factory=set)
    cells: set = field(default_factory=set)   # 점선으로 짚는 곳
    dots: set = field(default_factory=set)
    selected: int = -1
    auto: bool = True      # 자리: × 자동 표시
    fade: bool = False     # 자리: 짚은 곳 밖을 어둡게
    wrong: bool = False    # 짚은 곳이 틀린 칸
    marks: bool = True     # 규칙 어긴 곳 빨강


@lru_cache(maxsize=1)
def _faces() -> dict:
    folder = paths.resource_dir() / "minigame"
    return {name: QPixmap(str(folder / f"{name}.png")) for name in light.ITEMS}   # 자리 찾기 여덟 + 짝 맞추기만 나오는 모나


def face(name: str) -> QPixmap:
    return _faces()[name]


def ring_color(name: str) -> str:
    """얼굴 목록 테두리 — 어두운 Starline은 금색(roster 외곽선)."""
    return "#d8aa5e" if name == "Starline" else seats.color(name)


def draw_face(p: QPainter, rect: QRectF, name: str, ring: str = "#ffffff", width: float = 2.5) -> None:
    clip = QPainterPath()
    clip.addEllipse(rect)
    p.save()
    p.setClipPath(clip, Qt.ClipOperation.IntersectClip)
    p.fillRect(rect, QColor(INK))
    pix = face(name)
    size = rect.size() * p.transform().m11() * p.device().devicePixelRatioF()
    small = _small(name, max(1, round(size.width())), pix)   # 부드럽게 미리 줄인 그림(그릴 때 줄이면 거칠다)
    p.drawPixmap(rect, small, QRectF(small.rect()))
    p.restore()
    p.setPen(QPen(QColor(ring), width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(rect)


_SMALL: dict = {}


def _small(name: str, px: int, pix: QPixmap) -> QPixmap:
    if (name, px) not in _SMALL:
        if len(_SMALL) > 64:
            _SMALL.clear()
        _SMALL[name, px] = pix.scaled(px, px, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return _SMALL[name, px]


def _pen(color: str, width: float, dash=None, cap=Qt.PenCapStyle.FlatCap) -> QPen:
    pen = QPen(QColor(color), width)
    pen.setCapStyle(cap)
    if dash:
        pen.setDashPattern([d / width for d in dash])   # Qt는 선 굵기 단위
    return pen


def _text(p: QPainter, rect: QRectF, text: str, px: int, color: str, bold: bool) -> None:
    font = QFont(p.font())
    font.setPixelSize(px)
    font.setBold(bold)
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


def _dark(color: str) -> bool:
    c = QColor(color)
    return (c.red() * .3 + c.green() * .59 + c.blue() * .11) / 255 < .45


# ---- 숫자 채우기(칸 60) ----
def _number_size(board):
    return board["n"] * 60, 3   # 한 변, 둘레 여백


def _draw_number(p, board, state, look: Look) -> None:
    n, c = board["n"], 60
    wrong = number_fill.bad(board, state) if look.marks else set()
    for i in range(n * n):
        rect = QRectF(i % n * c, i // n * c, c, c)
        given, v = board["g"][i] != "0", state["v"][i]
        fill = "#1b6a5c" if i == look.selected else ZONE if i in look.zone else "#2b303a" if given else "#20242c"
        p.setPen(QPen(QColor("#454c59"), 1))
        p.setBrush(QColor(fill))
        p.drawRect(rect)
        if v:
            _text(p, rect, str(v), 32, RED if i in wrong else "#ffffff" if given else "#3fe0bd", given)
        else:
            for k in range(n):
                if state["m"][i] >> k & 1:
                    _text(p, QRectF(rect.x() + 4 + k % 3 * 17.5, rect.y() + 4 + k // 3 * 17.5, 17, 17), str(k + 1), 14, "#aab3c1", False)
        if i in look.cells:
            p.setPen(_pen(SOFT, 3, (7, 5)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(rect.adjusted(4, 4, -4, -4))
    p.setPen(_pen("#aeb6c6", 3, cap=Qt.PenCapStyle.SquareCap))
    for i in range(n + 1):
        if i % board["bw"] == 0:
            p.drawLine(QPointF(i * c, 0), QPointF(i * c, n * c))
        if i % board["bh"] == 0:
            p.drawLine(QPointF(0, i * c), QPointF(n * c, i * c))


def _cell_at(board, x, y) -> int:
    n = board["n"]
    c, r = int(x // 60), int(y // 60)
    return r * n + c if 0 <= c < n and 0 <= r < n else -1


# ---- 울타리 잇기(칸 70) ----
U = 70


def _fence_size(board):
    return board["n"] * U, 30


def _ends(board, i):
    a, b = fence.shape(board["n"]).ends[i]
    m = board["n"] + 1
    return QPointF(a % m * U, a // m * U), QPointF(b % m * U, b // m * U)


def _draw_fence(p, board, state, look: Look) -> None:
    n, shape, x = board["n"], fence.shape(board["n"]), state["e"]
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#20242c"))
    p.drawRoundedRect(QRectF(-30, -30, n * U + 60, n * U + 60), 10, 10)
    for i, k in enumerate(board["c"]):
        rect = QRectF(i % n * U, i // n * U, U, U)
        if i in look.zone:
            p.fillRect(rect, QColor(ZONE))
        if k != ".":
            on = sum(x[j] == fence.LINE for j in shape.cell[i])
            _text(p, rect, k, 31, RED if on > int(k) else "#7c8596" if on == int(k) else "#ffffff", True)
    for i, v in enumerate(x):
        a, b = _ends(board, i)
        color = RED if look.wrong and i in look.cells else None
        if i in look.cells and not v:
            p.setPen(_pen(SOFT, 4, (7, 7)))
            p.drawLine(a, b)
        if v == fence.LINE:
            p.setPen(_pen(color or MINT, 8, cap=Qt.PenCapStyle.RoundCap))
            p.drawLine(a, b)
        elif v == fence.CROSS:
            _cross(p, (a + b) / 2, 6, color or "#8892a3", 2.5)
    p.setPen(Qt.PenStyle.NoPen)
    for i in range((n + 1) ** 2):
        p.setBrush(QColor(SOFT if i in look.dots else "#c9cfda"))
        r = 9 if i in look.dots else 5
        p.drawEllipse(QPointF(i % (n + 1) * U, i // (n + 1) * U), r, r)


def _cross(p, center: QPointF, r: float, color: str, width: float) -> None:
    p.setPen(_pen(color, width))
    p.drawLine(center + QPointF(-r, -r), center + QPointF(r, r))
    p.drawLine(center + QPointF(-r, r), center + QPointF(r, -r))


def _line_at(board, x, y) -> int:
    """누른 자리에서 가장 가까운 선 — 선을 감싼 마름모(폭 30) 안. 눈에 보이는 선보다 넓게."""
    best, near = -1, 1.0
    for i in range(len(fence.shape(board["n"]).ends)):
        a, b = _ends(board, i)
        mid = (a + b) / 2
        along, across = (x - mid.x(), y - mid.y()) if a.y() == b.y() else (y - mid.y(), x - mid.x())
        d = abs(along) / (U / 2) + abs(across) / 30
        if d <= near:
            best, near = i, d
    return best


# ---- 동행 자리 찾기(칸 60) ----
GRAY = "#2a2f39"   # 규칙 그림(구역 없는 판)


def _draw_seats(p, board, state, look: Look) -> None:
    n, c, x, regions = board["n"], 60, state["x"], board["R"]
    gray = bool(board.get("gray"))
    wrong = seats.bad(board, state) if look.marks else set()
    auto = seats.blocked(board, state) if look.auto and not gray else set()
    names = [seats.NAMES[int(w)] for w in board["w"]]

    def name_of(i):
        return names[int(regions[i])]

    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    for i in range(n * n):   # 바탕 먼저(칸 사이 틈 없이)
        rect = QRectF(i % n * c, i // n * c, c, c)
        p.fillRect(rect, QColor(GRAY if gray else seats.color(name_of(i))))
        if look.fade and look.zone and i not in look.zone and i not in look.cells:
            p.fillRect(rect, QColor(15, 17, 21, 140))
    p.setPen(QPen(QColor(0, 0, 0, 85), 1))
    for i in range(1, n):
        p.drawLine(QPointF(i * c, 0), QPointF(i * c, n * c))
        p.drawLine(QPointF(0, i * c), QPointF(n * c, i * c))
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    edges, gold = QPainterPath(), QPainterPath()

    def line(path, x1, y1, x2, y2):
        path.moveTo(x1, y1)
        path.lineTo(x2, y2)

    if not gray:
        for i in range(n * n):
            r, q = divmod(i, n)
            left, top = q * c, r * c
            near = {"r": i + 1 if q + 1 < n else -1, "l": i - 1 if q else -1, "d": i + n if r + 1 < n else -1, "u": i - n if r else -1}
            other = {k: j < 0 or regions[j] != regions[i] for k, j in near.items()}
            if other["r"]:
                line(edges, left + c, top, left + c, top + c)
            if other["d"]:
                line(edges, left, top + c, left + c, top + c)
            if name_of(i) == "Starline":   # 검은 경계선과 구분되게 금색 안쪽 선
                a, b = 3.5, c - 3.5
                x1, x2 = left + (a if other["l"] else 0), left + (b if other["r"] else c)
                y1, y2 = top + (a if other["u"] else 0), top + (b if other["d"] else c)
                if other["r"]:
                    line(gold, left + b, y1, left + b, y2)
                if other["l"]:
                    line(gold, left + a, y1, left + a, y2)
                if other["d"]:
                    line(gold, x1, top + b, x2, top + b)
                if other["u"]:
                    line(gold, x1, top + a, x2, top + a)
        line(edges, 0, 0, 0, n * c)
        line(edges, 0, 0, n * c, 0)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen("#d8aa5e", 2))
    p.drawPath(gold)
    p.setPen(_pen("#0c0e12", 5, cap=Qt.PenCapStyle.SquareCap))
    if gray:
        p.drawRect(QRectF(0, 0, n * c, n * c))
    p.drawPath(edges)
    for i in range(n * n):   # 표시는 경계선 위에
        rect = QRectF(i % n * c, i // n * c, c, c)
        mark = "#ffffff" if gray or _dark(seats.color(name_of(i))) else INK
        if x[i] == seats.SEAT:
            draw_face(p, rect.adjusted(5, 5, -5, -5), name_of(i))
        elif x[i] == seats.CROSS or i in auto:
            p.setOpacity(.95 if x[i] == seats.CROSS else .5)
            _cross(p, rect.center(), 7, mark, 3)
            p.setOpacity(1)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if i in wrong:
            p.setPen(_pen("#ff4d43", 5))
            p.drawRect(rect.adjusted(5, 5, -5, -5))
        if i in look.cells:
            p.setPen(_pen(mark, 3, (7, 5)))
            p.drawRoundedRect(rect.adjusted(6, 6, -6, -6), 4, 4)


_DRAW = {"num": (_draw_number, _number_size, _cell_at), "fen": (_draw_fence, _fence_size, _line_at),
         "sea": (_draw_seats, _number_size, _cell_at)}


class BoardView(QWidget):
    """판 하나. live면 누를 수 있다 — 누르고 같은 자리에서 떼면 pressed(자리, 오른쪽?), 누른 채 끌면 dragged(자리들)."""
    pressed = Signal(int, bool)
    dragged = Signal(list, bool)   # (새로 지나간 자리들, 이번 끌기의 첫 신호인지)
    drag_done = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.key, self.board, self.state, self.look, self.live = "", None, None, Look(), False
        self._down = None   # (자리, 오른쪽?)
        self._last, self._moved = -1, False

    def show_board(self, key: str, board: dict, state: dict, look: Look | None = None, *, live: bool = False) -> None:
        self.key, self.board, self.state, self.look, self.live = key, board, state, look or Look(), live
        self.setCursor(Qt.CursorShape.PointingHandCursor if live else Qt.CursorShape.ArrowCursor)
        self.update()

    def _fit(self) -> tuple[float, float, float]:
        side, pad = _DRAW[self.key][1](self.board)
        k = min(self.width(), self.height()) / (side + 2 * pad)
        return k, (self.width() - side * k) / 2, (self.height() - side * k) / 2

    def spot(self, pos) -> int:
        """화면 자리 → 칸/선 번호(없으면 -1)."""
        if self.board is None:
            return -1
        k, dx, dy = self._fit()
        return _DRAW[self.key][2](self.board, (pos.x() - dx) / k, (pos.y() - dy) / k)

    def point(self, i: int) -> QPointF:
        """칸/선 번호 → 화면 가운데 자리(테스트용)."""
        k, dx, dy = self._fit()
        if self.key == "fen":
            a, b = _ends(self.board, i)
            mid = (a + b) / 2
        else:
            n = self.board["n"]
            mid = QPointF(i % n * 60 + 30, i // n * 60 + 30)
        return QPointF(mid.x() * k + dx, mid.y() * k + dy)

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self.board is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        k, dx, dy = self._fit()
        p.translate(dx, dy)
        p.scale(k, k)
        _DRAW[self.key][0](p, self.board, self.state, self.look)
        p.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        event.accept()
        if not self.live or event.button() not in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            return
        i = self.spot(event.position())
        self._down = (i, event.button() == Qt.MouseButton.RightButton) if i >= 0 else None
        self._last, self._moved = i, False

    mouseDoubleClickEvent = mousePressEvent   # 빠르게 두 번 누르기(× → 동행)도 두 번 누름으로

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        event.accept()
        if self._down is None or self._down[1] or self.key != "sea":
            return
        i = self.spot(event.position())
        if i < 0 or i == self._last:
            return
        self.dragged.emit([i] if self._moved else [self._down[0], i], not self._moved)
        self._last, self._moved = i, True

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        event.accept()
        down, self._down = self._down, None
        if down is None:
            return
        if self._moved:
            self.drag_done.emit()
        elif self.live and self.spot(event.position()) == down[0]:
            self.pressed.emit(*down)
