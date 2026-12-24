"""동행 탭 카드 메뉴 — 부탁·추억·옷장·스티커·시험(기획 12-03 — docs/pet-game-awareness-spec.md 8-2절).

카드에 0.3초 머물면 카드 아래쪽(이름 위)에 둥근 버튼 줄. 버튼을 누르면 착장 서랍과 같은 자리(카드 옆, 간격 16)에 칸이 열림 —
한 번에 하나, 마우스가 카드·칸을 벗어나면 닫힘(탭의 _maybe_close_drawer) — 시험 칸만 따로(X·같은 카드 '시험'으로만 닫힘, 12-16). 칸:
- 옷장: 예전 착장 서랍(character_tab.OutfitDrawer).
- 부탁 말풍선(BubblePanel): 함께하는 캐릭터가 아니거나 펫이 꺼져 있을 때 퀘스트 대사를 카드 옆에서(누르면 다음 줄).
- 추억(MemoryPanel): 완료 그림 → 25 모션 → 75 모션 칸(112×140). 그림 칸 누르면 그림 3초 + 그 뒤 대사, 모션 칸은 함께하는 캐릭터만.
- 스티커(StickerPanel, 퍼즐이 보이는 사람만 — 지금은 제작자): 여섯 장, 받기 전에는 잠긴 모양 + 칸 수, 받은 뒤에는 PNG로 저장(minigame-spec 16-1절).
- 시험(TestPanel, 제작자): 그 캐릭터 구간 전부 × 상태 맞추기(열리기 직전·이벤트 ! 직전 한 칸 줄 포함), 완료 그림 바로 보기, 시험 전으로 되돌리기, 호감도 숫자·구간 버튼, 모션 바로 보기.
"""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import config, paths
from ..character import memories, quests, roster, stickers
from .palette import color

_log = logging.getLogger(__name__)

MENU = (("ask", "부탁"), ("memory", "추억"), ("wardrobe", "옷장"), ("sticker", "스티커"), ("test", "시험"))
CREATOR_MENU = ("sticker", "test")   # 스티커는 퍼즐(미니게임 탭)과 같은 사람에게만 — 퍼즐을 공개할 때 여기서 같이 뺌
MENU_H = 28
MENU_GAP = 4
MENU_ROW = 4              # 한 줄에 네 개까지 — 액자 띠에 가리지 않게, 넘치면 윗줄
MENU_BG = QColor(20, 22, 28, 170)
PANEL_BG = "#3a3d44"
PANEL_GAP = 16          # 카드와 칸 사이(착장 서랍과 같음)
PANEL_OPEN_MS = 170
SAVED_READ_MS = 2500
CELL_W, CELL_H = 112, 140
CELL_GAP = 10
MEMORY_CAPTION_H = 36
NOT_COMPANION = "함께할 때 볼 수 있어요"
TESTING = "시험 중 — 되돌리기 전까지 실제 호감도 대신 시험 값"
TEST_COLOR = "#e8892b"
TEST_LABELS = {"offer": "받기 전 !", "progress": "진행 중 ?", "done": "완료 직전 ?"}
ONE_LABELS = {"free": "열리기 직전", "event": "이벤트 ! 직전"}   # 한 칸짜리 줄(세 칸을 합쳐 한 버튼)
BUBBLE_W = 240


# ---- 버튼 줄 ------------------------------------------------------------------------------------
class MenuButton(QPushButton):
    """둥근 메뉴 버튼 — 어두운 반투명 바탕·흰 1.5px 테두리·흰 굵은 글, 연 버튼은 캐릭터 색."""

    def __init__(self, kind: str, text: str, tint: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.kind = kind
        self.tint = QColor(tint)
        self.active = False
        self.dim = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        font = QFont(self.font())
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.Bold)
        self.setFont(font)
        self.setFixedHeight(MENU_H)
        self.fit(18)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def fit(self, pad: int) -> None:
        self.setFixedWidth(round(QFontMetricsF(self.font()).horizontalAdvance(self.text())) + pad)

    def set_active(self, on: bool) -> None:
        if on != self.active:
            self.active = on
            self.update()

    def set_dim(self, on: bool, tip: str = "") -> None:
        self.dim = on
        self.setToolTip(tip if on else "")
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        p.setOpacity(0.45 if self.dim else 1.0)
        p.setPen(QPen(QColor("#ffffff"), 1.5))
        p.setBrush(self.tint if self.active else MENU_BG)
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        p.setPen(QColor("#ffffff"))
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), self.text())
        p.end()


def make_menu(card: QWidget, creator: bool) -> list[MenuButton]:
    tint = card.character.color
    menu = [MenuButton(kind, text, tint, card) for kind, text in MENU if creator or kind not in CREATOR_MENU]
    if any(button.kind == "sticker" for button in menu):   # 스티커까지 네 개가 액자 안쪽(약 186)에 — '시험'은 윗줄(_place_menu)
        for button in menu:
            button.fit(14)
    return menu


# ---- 칸 공통 --------------------------------------------------------------------------------------
class SidePanel(QWidget):
    """카드 옆 칸 — 둥근 어두운 바탕·강조색 3px 테두리(착장 서랍과 같은 모양). 마우스가 나가면 탭이 닫을지 봄."""
    kind = ""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.card = None
        self.opens_left = False
        self._anim = QPropertyAnimation(self, b"geometry", self)
        self._anim.setDuration(PANEL_OPEN_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.hide()

    def place(self, card, width: int, height: int, animate: bool = True) -> None:
        """카드 옆(오른쪽, 맨 오른쪽 줄은 왼쪽)에 펼침 — 탭 밖으로 안 나가게."""
        from .character_tab import COLUMNS
        tab = self.parentWidget()
        rect = card.card_rect().translated(QPointF(card.mapTo(tab, QPoint(0, 0)))).toAlignedRect()
        cards = getattr(tab, "cards", [])
        column = cards.index(card) % COLUMNS if card in cards else 0
        self.opens_left = column == COLUMNS - 1
        left = rect.left() - PANEL_GAP - width if self.opens_left else rect.right() + PANEL_GAP
        target = QRect(left, rect.top(), width, height)
        target.moveLeft(max(2, min(target.left(), tab.width() - width - 2)))
        target.moveTop(max(2, min(target.top(), tab.height() - height - 2)))   # 맨 아래 줄 카드의 높은 칸
        if self.card is not None and self.card is not card:
            self.card.set_keep_bright(False)
        self.card = card
        card.set_keep_bright(True)
        self.raise_()
        self.show()
        self._anim.stop()
        if animate:
            start = QRect(target.right() - 20, target.top(), 20, height) if self.opens_left \
                else QRect(target.left(), target.top(), 20, height)
            self._anim.setStartValue(start)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self.setGeometry(target)

    def close_drawer(self) -> None:
        self._anim.stop()
        if self.card is not None:
            self.card.set_keep_bright(False)
        self.card = None
        self.hide()

    def leaveEvent(self, event) -> None:  # noqa: N802
        parent = self.parentWidget()
        if hasattr(parent, "_maybe_close_drawer"):
            QTimer.singleShot(60, parent._maybe_close_drawer)
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(1.5, 1.5, self.width() - 3, self.height() - 3)
        p.setPen(QPen(QColor(color("accent")), 3))
        p.setBrush(QColor(PANEL_BG))
        p.drawRoundedRect(rect, 10, 10)
        p.end()


# ---- 부탁 말풍선 -------------------------------------------------------------------------------------
class BubblePanel(SidePanel):
    """함께하지 않는 캐릭터의 부탁 — 카드 옆 흰 말풍선(꼬리가 카드 쪽). 누르면 next(다음 줄)."""
    kind = "ask"
    clicked = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.text = ""
        self.more = False
        self.note = ""
        self.tint = QColor("#888888")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def show_line(self, card, text: str, more: bool, note: str) -> None:
        self.text, self.more, self.note = text, more, note
        self.tint = QColor(card.character.color)
        font = QFont(self.font())
        font.setPixelSize(13)
        box = QFontMetricsF(font).boundingRect(QRectF(0, 0, BUBBLE_W - 40, 400),
                                               int(Qt.TextFlag.TextWordWrap), text)
        height = round(box.height() + 30 + self._note_h())
        self.place(card, BUBBLE_W, height, animate=not self.isVisible() or self.card is not card)
        self.update()

    def _note_font(self) -> QFont:
        small = QFont(self.font())
        small.setPixelSize(11)
        return small

    def _note_h(self) -> float:
        """진행 목록(여러 줄, 넓으면 접음) 높이 + 위 간격 — 없으면 0."""
        if not self.note:
            return 0.0
        box = QFontMetricsF(self._note_font()).boundingRect(QRectF(0, 0, BUBBLE_W - 40, 400),
                                                            int(Qt.TextFlag.TextWordWrap), self.note)
        return box.height() + 4

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        tail = 10
        body = QRectF(tail + 1, 1, self.width() - tail - 2, self.height() - 2) if not self.opens_left \
            else QRectF(1, 1, self.width() - tail - 2, self.height() - 2)
        path = QPainterPath()
        path.addRoundedRect(body, 10, 10)
        arrow = QPainterPath()
        y = min(body.bottom() - 12, 26.0)
        if self.opens_left:
            arrow.moveTo(body.right() - 1, y - 7)
            arrow.lineTo(self.width() - 1, y)
            arrow.lineTo(body.right() - 1, y + 7)
        else:
            arrow.moveTo(body.left() + 1, y - 7)
            arrow.lineTo(1, y)
            arrow.lineTo(body.left() + 1, y + 7)
        path = path.united(arrow)
        p.setPen(QPen(self.tint, 2))
        p.setBrush(QColor(255, 255, 255, 250))
        p.drawPath(path)
        font = QFont(self.font())
        font.setPixelSize(13)
        p.setFont(font)
        p.setPen(QColor("#2b2d33"))
        note_h = self._note_h()
        inner = body.adjusted(12, 9, -12, -9 - note_h)
        p.drawText(inner, int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), self.text)
        if self.more:
            tri = QPainterPath()
            cx, cy = inner.right() - 3, inner.bottom() - 5
            tri.moveTo(cx - 4, cy - 3)
            tri.lineTo(cx + 4, cy - 3)
            tri.lineTo(cx, cy + 2)
            tri.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.tint)
            p.drawPath(tri)
        if self.note:
            p.setFont(self._note_font())
            p.setPen(QColor("#8a8f98"))
            p.drawText(QRectF(inner.left(), inner.bottom() + 4, inner.width() + 1, note_h),
                       int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), self.note)
        p.end()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


# ---- 추억 -------------------------------------------------------------------------------------------
def _crop_fill(image: QImage, w: int, h: int) -> QImage:
    """가운데를 w:h로 잘라 채움."""
    if image.isNull():
        return image
    scale = max(w / image.width(), h / image.height())
    scaled = image.scaled(round(image.width() * scale), round(image.height() * scale),
                          Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return scaled.copy((scaled.width() - w) // 2, (scaled.height() - h) // 2, w, h)


def memory_image(folder: str, item: memories.Memory) -> QImage:
    if item.kind == "picture":
        return QImage(str(paths.resource_dir() / item.quest.picture))
    from .pet_window import frame_file
    path = frame_file(paths.resource_dir() / "characters" / folder, memories.motions.poster(item.motion))
    return QImage(str(path)) if path is not None else QImage()


def paint_cell(p: QPainter, back: str, draw, shade: QColor | None, height: int = CELL_H) -> None:
    """추억·스티커 칸의 그림 자리 — 둥근 칸·그림자·흰 테두리. draw(frame)로 그림을 그리고, 잠긴 칸은 shade로 어둡게."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    frame = QRectF(2, 1, CELL_W - 4, height - 4)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 110))
    p.drawRoundedRect(frame.translated(0, 4), 8, 8)
    clip = QPainterPath()
    clip.addRoundedRect(frame, 8, 8)
    p.fillPath(clip, QColor(back))
    p.save()
    p.setClipPath(clip)
    draw(frame)
    if shade is not None:
        p.fillRect(frame, shade)
    p.restore()
    p.setPen(QPen(QColor("#ffffff"), 3))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(frame, 8, 8)


def paint_cell_title(p: QPainter, font: QFont, y: float, title: str, unlocked: bool) -> None:
    bold = QFont(font)
    bold.setPixelSize(12)
    bold.setWeight(QFont.Weight.Bold)
    p.setFont(bold)
    p.setPen(QColor("#ffffff") if unlocked else QColor("#b8bcc4"))
    p.drawText(QRectF(0, y, CELL_W, 17), int(Qt.AlignmentFlag.AlignCenter), title)


LOCKED_SHADE = QColor(10, 10, 14, 170)


class MemoryCell(QWidget):
    """추억 칸 하나 — 그림(4:5 칸) + 아래 이름·작은 글. 잠김 = 어둡게, 함께하지 않는 모션 = 흐리게."""
    picked = Signal(object)

    def __init__(self, folder: str, item: memories.Memory, playable: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self.playable = playable
        self.dim = item.unlocked and item.kind == "motion" and not playable and not item.event   # 이벤트는 카드 옆 말풍선으로도
        image = memory_image(folder, item)
        dpr = 2
        if item.kind == "picture":
            self._art = _crop_fill(image, CELL_W * dpr, CELL_H * dpr)
        else:   # 모션 대표 장 — 위 기준으로 칸 폭에 맞춤
            self._art = image.scaledToWidth(round(CELL_W * dpr * 1.15), Qt.TransformationMode.SmoothTransformation) \
                if not image.isNull() else image
        self.setFixedSize(CELL_W, CELL_H + MEMORY_CAPTION_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor if item.unlocked and not self.dim
                       else Qt.CursorShape.ForbiddenCursor)
        if not item.unlocked:
            self.setToolTip(item.locked_text())
        elif self.dim:
            self.setToolTip(NOT_COMPANION)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.picked.emit(self.item)
        super().mouseReleaseEvent(event)

    def _draw_art(self, p: QPainter, frame: QRectF) -> None:
        if self._art.isNull():
            return
        if self.item.kind == "picture":
            p.drawImage(frame, self._art)
        else:
            w = self._art.width() / 2
            h = self._art.height() / 2
            p.drawImage(QRectF(frame.center().x() - w / 2, frame.top() - h * 0.04, w, h), self._art)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        shade = LOCKED_SHADE if not self.item.unlocked else QColor(40, 42, 48, 120) if self.dim else None
        paint_cell(p, "#e6e3ee" if self.item.kind == "motion" else "#ffffff", lambda frame: self._draw_art(p, frame), shade)
        paint_cell_title(p, self.font(), CELL_H + 1, self.item.title, self.item.unlocked)
        small = QFont(self.font())
        small.setPixelSize(11)
        p.setFont(small)
        p.setPen(QColor("#ff9ec0") if self.item.unlocked else QColor("#9a9ea8"))
        sub = ("♥" + self.item.sub[1:]) if self.item.sub.startswith("♥") else self.item.sub
        p.drawText(QRectF(0, CELL_H + 17, CELL_W, 16), int(Qt.AlignmentFlag.AlignCenter), sub)
        p.end()


class MemoryPanel(SidePanel):
    kind = "memory"
    picked = Signal(object, object)   # (카드, Memory)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.cells: list[MemoryCell] = []
        self.empty = QLabel("아직 모은 추억이 없어요", self)
        self.empty.setStyleSheet("color:#c8ccd4; font-size:12px;")
        self.empty.hide()

    def open_for(self, card, affinity, companion: bool, animate: bool = True) -> None:
        folder = roster.folder(card.character)
        items = memories.memories(folder, affinity)
        for cell in self.cells:
            cell.hide()
            cell.deleteLater()
        self.cells = []
        for i, item in enumerate(items):
            cell = MemoryCell(folder, item, companion, self)
            cell.move(CELL_GAP + i * (CELL_W + CELL_GAP), CELL_GAP)
            cell.picked.connect(lambda m, c=card: self.picked.emit(c, m))
            cell.show()
            self.cells.append(cell)
        self.empty.setVisible(not items)
        width = CELL_GAP + max(1, len(items)) * (CELL_W + CELL_GAP)
        height = CELL_GAP * 2 + CELL_H + MEMORY_CAPTION_H
        if not items:
            self.empty.setGeometry(0, 0, width, height)
            self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.place(card, width, height, animate)


# ---- 스티커 ------------------------------------------------------------------------------------------
STICKER_HOW = "퍼즐 쉬움·보통을 풀면 채워져요"
STICKER_COLUMNS = 3


class StickerCell(QWidget):
    """스티커 한 장 — 추억 칸과 같은 틀(정사각), 잠기면 어둡게. 받은 뒤에는 이름 아래 `저장`."""
    save = Signal(str)

    def __init__(self, character, name: str, unlocked: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.character, self.name, self.unlocked = character, name, unlocked
        self._art = QImage()
        self.button = MenuButton("save", "저장", character.color, self)
        self.setFixedSize(CELL_W, CELL_W + MEMORY_CAPTION_H + (14 if unlocked else -14))
        self.button.move((CELL_W - self.button.width()) // 2, CELL_W + 20)
        self.button.setVisible(unlocked)
        self.button.clicked.connect(lambda _=False: self.save.emit(self.name))

    def set_text(self, on: bool) -> None:
        self._art = QImage(str(stickers.image_path(self.character, self.name, on)))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        paint_cell(p, "#e6e3ee", lambda frame: p.drawImage(frame.adjusted(4, 4, -4, -4), self._art),
                   None if self.unlocked else LOCKED_SHADE, CELL_W)
        paint_cell_title(p, self.font(), CELL_W + 1, self.name, self.unlocked)
        p.end()


class StickerPanel(SidePanel):
    """여섯 장(3×2). 받기 전: 잠긴 모양 + 칸 수 + 여는 법. 받은 뒤: 글자 있음/없음 → 장마다 저장·모두 저장(PNG)."""
    kind = "sticker"

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.character = None
        self.text = True          # 글자 있음(열 때마다 처음은 있음)
        self.saving = False       # 저장할 곳을 고르는 중 — 마우스가 밖에 있어도 칸을 닫지 않음
        self.cells: list[StickerCell] = []
        self.buttons: list[MenuButton] = []
        self.with_text = self.without_text = self.all_button = None
        self.title, self.note = QLabel(self), QLabel(self)
        self.title.setStyleSheet("color:#ffffff; font-weight:700; font-size:14px;")
        self.note.setStyleSheet("color:#c8ccd4; font-size:12px;")
        self.note.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)

    def open_for(self, card, animate: bool = True) -> None:
        self.character = card.character
        now = stickers.progress(self.character.key)
        for widget in (*self.cells, *self.buttons):
            widget.hide()
            widget.deleteLater()
        self.cells, self.buttons = [], []
        width = CELL_GAP + STICKER_COLUMNS * (CELL_W + CELL_GAP)
        self.title.setText("스티커" if now.got else f"스티커 {now.count}/{stickers.GOAL}")
        self.title.setGeometry(CELL_GAP + 4, CELL_GAP, 110, MENU_H)
        top = CELL_GAP + MENU_H + 8
        for i, name in enumerate(stickers.names(self.character)):
            cell = StickerCell(self.character, name, now.got, self)
            cell.move(CELL_GAP + i % STICKER_COLUMNS * (CELL_W + CELL_GAP), top + i // STICKER_COLUMNS * (cell.height() + 8))
            cell.save.connect(self.save_one)
            cell.show()
            self.cells.append(cell)
        bottom = self.cells[-1].geometry().bottom() + 9 if self.cells else top
        if now.got:
            self.with_text, self.without_text = self._button("글자 있음"), self._button("글자 없음")
            self.without_text.move(width - CELL_GAP - self.without_text.width(), CELL_GAP)
            self.with_text.move(self.without_text.x() - MENU_GAP - self.with_text.width(), CELL_GAP)
            self.with_text.clicked.connect(lambda _=False: self.set_text(True))
            self.without_text.clicked.connect(lambda _=False: self.set_text(False))
            self.all_button = self._button("모두 저장")
            self.all_button.move(width - CELL_GAP - self.all_button.width(), bottom)
            self.all_button.clicked.connect(lambda _=False: self.save_every())
            self.note.setGeometry(CELL_GAP + 4, bottom, self.all_button.x() - CELL_GAP - 10, MENU_H)
            self._tell("PNG 그림으로 저장해요")
        else:
            self.with_text = self.without_text = self.all_button = None
            self.note.setGeometry(CELL_GAP + 4, bottom, width - CELL_GAP * 2 - 8, MENU_H)
            self._tell(STICKER_HOW)
        self.set_text(True)
        self.place(card, width, bottom + MENU_H + CELL_GAP, animate)

    def _button(self, text: str) -> MenuButton:
        button = MenuButton("", text, self.character.color, self)
        button.show()
        self.buttons.append(button)
        return button

    def set_text(self, on: bool) -> None:
        self.text = on
        for cell in self.cells:
            cell.set_text(on)
        if self.with_text is not None:
            self.with_text.set_active(on)
            self.without_text.set_active(not on)

    def _tell(self, text: str) -> None:
        self.note.setText(QFontMetricsF(self.note.font()).elidedText(text, Qt.TextElideMode.ElideMiddle, self.note.width()))
        self.note.setToolTip(text if self.note.text() != text else "")

    # ---- 저장 ----
    def save_one(self, name: str) -> None:
        """한 장 — 저장할 곳을 묻고(처음 자리 = 마지막 폴더), 같은 이름이 있으면 덮어쓰지 않고 (2)."""
        character, text = self.character, self.text
        start = stickers.free_path(self._folder() / stickers.file_name(character, name, text))

        def ask() -> str:
            return QFileDialog.getSaveFileName(self, "스티커 저장", str(start), "PNG 그림 (*.png)",
                                               options=QFileDialog.Option.DontConfirmOverwrite)[0]
        self._save(ask, lambda picked: [stickers.save_png(character, name, text, picked)], lambda picked: picked.parent)

    def save_every(self) -> None:
        """폴더를 고르면 지금 고른 글자 있음/없음 여섯 장."""
        character, text = self.character, self.text
        self._save(lambda: QFileDialog.getExistingDirectory(self, "스티커를 저장할 폴더", str(self._folder())),
                   lambda picked: stickers.save_all(character, text, picked), lambda picked: picked)

    @staticmethod
    def _folder() -> Path:
        """마지막으로 저장한 폴더 — 없어졌거나 처음이면 '사진'."""
        last = config.load_sticker_folder()
        if last and Path(last).is_dir():
            return Path(last)
        return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation) or Path.home())

    def _save(self, ask, write, folder_of) -> None:
        if self.saving:
            return
        self.saving = True
        try:
            picked = ask()
            if not picked:
                return
            picked = Path(picked)
            try:
                made = write(picked)
            except OSError:
                _log.warning("스티커 저장 실패", exc_info=True)
                self._tell("저장하지 못했어요. 다른 폴더를 골라 주세요.")
                return
            self._tell(f"{made[0].name} 저장했어요" if len(made) == 1 else f"{len(made)}장을 저장했어요")
            try:
                config.save_character(stickerFolder=str(folder_of(picked)))
            except OSError:
                _log.warning("스티커 저장 폴더 기억 실패", exc_info=True)
        finally:
            self.saving = False
            parent = self.parentWidget()
            if hasattr(parent, "_maybe_close_drawer"):   # 고르는 동안 마우스가 칸 밖으로 나갔을 수 있음 — 결과를 읽을 만큼 뒤에
                QTimer.singleShot(SAVED_READ_MS, parent._maybe_close_drawer)


# ---- 시험(제작자) ---------------------------------------------------------------------------------
class TestPanel(SidePanel):
    """퀘스트 시험 표 + 완료 그림 바로 보기 + 시험 전으로 되돌리기 + 호감도 숫자·구간 버튼 + 모션 바로 보기(제작자 도구 모음)."""
    kind = "test"
    arrange = Signal(str, int, str)    # 캐릭터 key, 구간, 상태
    picture = Signal(str, int)         # 캐릭터 key, 구간(그 캐릭터 퀘스트 중 그림 있는 구간)
    restore = Signal(str)
    motion = Signal(str)
    closed = Signal()                  # 오른쪽 위 X(사용자 12-16 — 시험 칸은 X·같은 '시험' 버튼으로만 닫힘)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setStyleSheet("QLabel { color:#e8eaee; } QPushButton { padding:3px 8px; }"
                           "QComboBox { background:#2b2f36; color:#e8eaee; border:1px solid #5a606b; border-radius:4px;"
                           " padding:3px 8px; }"
                           "QComboBox:disabled { color:#6b7079; border-color:#3a3f47; }"
                           "QComboBox QAbstractItemView { background:#23262c; color:#e8eaee; selection-background-color:#3d4552;"
                           " outline:0; }")
        self.title = QLabel(self)
        self.title.setStyleSheet("color:#ffffff; font-weight:700; font-size:14px;")
        self.close_button = QPushButton("✕")
        self.close_button.setFixedSize(26, 26)
        self.close_button.setToolTip("시험 칸 닫기")
        self.close_button.setStyleSheet("QPushButton { padding:0; font-size:14px; }")
        self.close_button.clicked.connect(self.closed.emit)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(6)
        self.grid.setVerticalSpacing(6)
        self.buttons: dict[tuple[int, str], QPushButton] = {}   # (구간, 'offer'·'progress'·'done'·'free'·'event')
        self.rows: list[memories.TestRow] = []
        for col, kind in enumerate(memories.TEST_KINDS, start=1):
            head = QLabel(TEST_LABELS[kind])
            head.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.grid.addWidget(head, 0, col)
        self._row_widgets: list[QWidget] = []
        self.locked_hint = QLabel()
        self.locked_hint.setStyleSheet("color:#a8adb6; font-size:12px;")
        self.locked_hint.setWordWrap(True)
        self.picture_buttons: dict[int, QPushButton] = {}   # 그 캐릭터 퀘스트 중 그림 있는 구간마다(open_for에서 다시)
        self.picture_row = QHBoxLayout()
        self.restore_button = QPushButton("시험 전으로 되돌리기")
        self.restore_button.clicked.connect(lambda: self.card and self.restore.emit(self.card.character.key))
        self.testing = QLabel(TESTING)
        self.testing.setStyleSheet(f"color:{TEST_COLOR}; font-size:12px;")
        self.testing.setWordWrap(True)
        from .character_tab import AffinityEditor
        self.editor = AffinityEditor("", self)
        self.editor.setMinimumWidth(0)
        self.editor.setMaximumWidth(16777215)   # 칸 폭만큼 — 구간 버튼은 글이 다 보이게(open_for → _fit_editor)
        # 모션 보기(기획 12-09 — 8-2절): 그 캐릭터·입은 옷의 동작 전부를 묶음별 선택 상자로, 고르면 바로 재생·'다시'는 한 번 더
        self.motion_row = QHBoxLayout()
        self.motion_row.setSpacing(6)
        self.motion_label = QLabel("모션 보기")
        self.motion_label.setStyleSheet("color:#a8adb6; font-size:12px;")
        self.motion_box = QComboBox()
        self.motion_box.setMaxVisibleItems(24)
        self.motion_box.setMinimumWidth(230)
        self.motion_box.activated.connect(self._pick_motion)   # 사용자가 고를 때만(키보드로 훑는 동안은 재생 안 함)
        self.again_button = QPushButton("다시")
        self.again_button.clicked.connect(self._again)
        self.motion_row.addWidget(self.motion_label)
        self.motion_row.addWidget(self.motion_box, 1)
        self.motion_row.addWidget(self.again_button)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(self.title, 1)
        head.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        v.addLayout(head)
        v.addLayout(self.grid)
        v.addWidget(self.locked_hint)
        self.picture_row.addWidget(self.restore_button)
        v.addLayout(self.picture_row)
        v.addWidget(self.testing)
        hint = QLabel("호감도 바로 바꾸기")
        hint.setStyleSheet("color:#a8adb6; font-size:12px;")
        v.addWidget(hint)
        v.addWidget(self.editor)
        v.addLayout(self.motion_row)

    def fill_motions(self, entries: list[tuple[str, str, str]], companion: bool) -> None:
        """(묶음, 키, 글) → 선택 상자. 묶음 제목은 고를 수 없는 칸, 첫 칸은 안내(고를 수 없음)."""
        box = self.motion_box
        box.clear()
        box.addItem("동작 고르기")
        model = box.model()
        heads = [0]
        group = None
        for g, key, text in entries:
            if g != group:
                group = g
                box.addItem(f"— {g} —")
                heads.append(box.count() - 1)
            box.addItem("   " + text, key)
        for row in heads:
            item = model.item(row)
            item.setEnabled(False)
            item.setSelectable(False)
        box.setCurrentIndex(0)
        tip = "" if companion else NOT_COMPANION
        for widget in (box, self.again_button, self.motion_label):
            widget.setEnabled(companion)
            widget.setToolTip(tip)
        self.again_button.setEnabled(False)
        for widget in (box, self.again_button, self.motion_label):
            widget.setVisible(bool(entries))

    def _pick_motion(self, index: int) -> None:
        key = self.motion_box.itemData(index)
        if key:
            self.again_button.setEnabled(True)
            self.motion.emit(key)

    def _again(self) -> None:
        key = self.motion_box.currentData()
        if key:
            self.motion.emit(key)

    def _arrange(self, stage: int, kind: str) -> None:
        if self.card is not None:
            self.arrange.emit(self.card.character.key, stage, kind)

    def _build_rows(self, rows: list[memories.TestRow]) -> None:
        """표 줄 = 그 캐릭터 구간 전부(사용자 12-16). 퀘스트 → 세 칸, 열리기 직전·이벤트 ! 직전 → 세 칸을 합친 한 버튼, 잠김 → 흐린 세 칸."""
        for widget in self._row_widgets:   # 바로 숨기고 떼어 냄(deleteLater는 이벤트 루프 뒤라 그 사이 겹쳐 보임)
            self.grid.removeWidget(widget)
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        self._row_widgets, self.buttons, self.rows = [], {}, list(rows)
        for r, row in enumerate(rows, start=1):
            label = QLabel(row.label())
            self.grid.addWidget(label, r, 0)
            self._row_widgets.append(label)
            if row.mode in memories.ONE_KINDS:
                button = QPushButton(ONE_LABELS[row.mode])
                button.clicked.connect(lambda _=False, s=row.stage, k=row.mode: self._arrange(s, k))
                self.grid.addWidget(button, r, 1, 1, len(memories.TEST_KINDS))
                self.buttons[(row.stage, row.mode)] = button
                self._row_widgets.append(button)
                continue
            for col, kind in enumerate(memories.TEST_KINDS, start=1):
                button = QPushButton("맞추기")
                button.setEnabled(row.mode == "quest")
                button.clicked.connect(lambda _=False, s=row.stage, k=kind: self._arrange(s, k))
                self.grid.addWidget(button, r, col)
                self.buttons[(row.stage, kind)] = button
                self._row_widgets.append(button)

    def _build_pictures(self, pictures: list[int]) -> None:
        for button in self.picture_buttons.values():
            self.picture_row.removeWidget(button)
            button.hide()
            button.setParent(None)
            button.deleteLater()
        self.picture_buttons = {}
        for i, stage in enumerate(pictures):   # 완료 그림 바로 보기 — 그림 있는 퀘스트 구간마다
            button = QPushButton(f"♥{stage} 그림 보기")
            button.clicked.connect(lambda _=False, s=stage: self.card and self.picture.emit(self.card.character.key, s))
            self.picture_row.insertWidget(i, button)
            self.picture_buttons[stage] = button

    def _fit_editor(self) -> None:
        """호감도 바로 바꾸기 구간 버튼 — 글('125'·'300')이 잘리지 않게 글 폭대로(7구간도 칸 안에)."""
        for button in self.editor.buttons:
            button.setFixedWidth(max(34, button.sizeHint().width()))

    def open_for(self, card, value: int, testing: bool, pictures: set[int], motion_keys: list[tuple[str, str]],
                 companion: bool, animate: bool = True) -> None:
        folder = roster.folder(card.character)
        self.title.setText(f"퀘스트 시험 — {card.character.name}")
        rows = memories.test_rows(folder, card.character.key)
        self._build_rows(rows)
        none = [r.stage for r in rows if r.mode == "locked" and r.reason == "quest"]
        no_outfit = [r.stage for r in rows if r.mode == "locked" and r.reason == "outfit"]   # 퀘스트는 있는데 옷 그림이 아직 없음
        parts = ([("·".join(map(str, none)) + "은 퀘스트가 아직 없어 잠김")] if none else []) + \
                ([("·".join(map(str, no_outfit)) + "은 옷 그림이 아직 없어 잠김")] if no_outfit else [])
        self.locked_hint.setText(" / ".join(parts))
        self.locked_hint.setVisible(bool(parts))
        self._build_pictures(sorted(pictures))
        self.restore_button.setEnabled(testing)
        self.testing.setVisible(testing)
        self.editor.set_key(card.character.key)
        self._fit_editor()
        self.editor.show_value(value)
        self.fill_motions(motion_keys, companion)
        self.layout().activate()
        size = self.sizeHint()
        self.place(card, max(340, size.width()), size.height(), animate)
