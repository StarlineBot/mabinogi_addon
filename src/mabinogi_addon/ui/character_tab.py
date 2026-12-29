"""캐릭터 탭(docs/character-pet-spec.md 1절·3절 1번) — 설정의 '알림 목소리 고르기'를 옮겨 온 캐릭터 고르기.

- 맨 위 `화면에 캐릭터 띄우기` 스위치(펫 창 켜기·끄기).
- 상반신 카드 한 줄 3개(탭 스크롤로 위아래). 이름은 캐릭터 색 + 흰 테두리, 미정 캐릭터는 실루엣을 테마 회색으로 칠하고 `???`.
- 카드를 누르면 그 목소리가 나오고 바로 선택(알림 목소리 팩 저장), 고른 카드는 둘레 강조.
- 카드 아래 ♥ 호감도 바(0~100) + 바 아래 한 줄 지금 구간 퀘스트와 진행(사용자 최종 규칙 11-24).
- 알파는 제작자 전용(11-24): 카드 아래 호감도 숫자 칸(0~100) + 구간 버튼(0/25/50/75/100)으로 바로 바꿈
  (하루 상한과 무관, 구간별 대사·반응 확인용).
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QPushButton, QSizePolicy, QSpinBox, QToolTip, QVBoxLayout,
                               QWidget)

from .. import config, paths
from ..character import outfits, quests, roster
from ..character.affinity import Affinity, Rules, max_for, stages_for
from .palette import color
from .widgets import VOICE_CREDIT, FeatureHeader, credit_label, hint_label, switch

DESCRIPTION = "고른 캐릭터가 알림을 말해 주고, 화면에서 함께 지내요."
CARD_W, CARD_H = 224, 280   # 카드(기획 11-25 — 4:5, 머리 위 20px)
PAD_TOP = 8      # 카드 위젯 위 여백 — 적용 대기 때 떠오르는 자리
PAD_BOTTOM = 16  # 아래 여백 — 명판이 반쯤 걸치고 그림자가 드리울 자리
FLOAT = 6        # 적용 대기 떠오름
HEAD_ROOM = 20   # 머리 위 여백(그림을 아래로)
ART_RADIUS = 13  # 그림 둥근 모서리(테두리 안쪽)
DIM_ALPHA = 64   # 쓰지 않는 카드 25% 어둡게
SOON_ALPHA = 150   # 준비 중 카드(시엘) 덮개 — 약 60%, 마우스·서랍과 무관하게 늘(기획 11-30 B안)
PLATE_W, PLATE_H = 76, 22
DRAWER_DELAY_MS = 300   # 카드에 0.3초 머물면 서랍(지나가는 마우스에 번쩍이지 않게)
DRAWER_GAP = 16         # 카드와 서랍 사이(테두리 장식이 넘치는 만큼)
# 이름을 테두리 띠 위로 올리는 양(기획 11-25)
# 카드 그림이 이미 카드 비율(224:260)이라 머리 위 20px 아래 높이에 꽉 맞추고 양옆을 자르지 않는 캐릭터(Starline 손 — 기획 11-25)
CARD_FIT_HEIGHT = {"Starline"}
NAME_LIFT = {"Starline": 12, "이안": 6, "다래": 4, "아리아": 2, "레나": 0}
BAR_H = 22
QUEST_H = 30   # (예전) 퀘스트 글 두 줄 자리 — 12-01 새 배치로 카드 아래 줄은 없앰
HEART = "#FF6B9A"
# 호감도 바(사용자 12-01 '마우스 올렸을 때만, 겉에 테두리 없게'): 카드 그림 안쪽 위, 카드 위에서 이만큼 아래(테두리 위 장식 밑) — 시안2 값
HOVER_BAR_TOP = {"Starline": 30, "레나": 16, "다래": 30, "이안": 22, "아리아": 18, "시엘": 20, "모나": 27}
HOVER_BAR_DEFAULT_TOP = 16   # 테두리 없는 카드(???)
HOVER_BAR_LEFT, HOVER_BAR_RIGHT = 20, 24   # 카드 왼쪽·오른쪽 안쪽 px
HOVER_HEART_PX, HOVER_TRACK_H = 14, 7
# 트랙 둘레 1px(사용자 12-01 '밝은 테마에서 호감도 바가 안 보여 — 바 테두리 선만'): 흰 바탕 카드(시엘)·밝은 그림에서도 빈 트랙이 보이게,
# 어두운 그림·다크 테마에서도 흰 트랙과 대비되는 반투명 어두운 회색
HOVER_TRACK_EDGE = QColor(0, 0, 0, 110)
ROW_GAP = 80   # 카드 그림 아래 끝 ~ 다음 줄 그림 위 끝(시엘 위 장식 64.5 + 윗줄 아래 장식 최대 15, 12-01)
COLUMNS = 3
APPLY_BOTTOM = 50   # 적용 버튼 아래(이름 자리) — 버튼은 이름 바로 위
# 퀘스트 표시 ! ?(기획 12-03 8절, 시안4): 카드 오른쪽 위, 꼬리가 얼굴 쪽(왼쪽 아래). 꼬리 끝 = 카드 가로 이 비율,
# 위는 ♥ 바(마우스를 올리면 보임) 바로 아래부터
MARK_TAIL_X = 0.70
MARK_TOP_GAP = 4
MARK_TICK_MS = 83   # 12fps


def card_pixmap(character: roster.Character, outfit: str = outfits.BASE) -> QPixmap:
    """카드 그림 — 착장을 입었으면 outfits/<key>/card.png(없으면 기본 카드)."""
    if outfit != outfits.BASE:
        dressed = paths.resource_dir() / "characters" / outfits.asset(roster.folder(character), outfit, "card.png")
        if dressed.is_file():
            return QPixmap(str(dressed))
    return QPixmap(str(paths.resource_dir() / "characters" / character.card))


def card_frame(character: roster.Character) -> tuple[QPixmap, QRectF] | None:
    """캐릭터 카드 테두리(기획 11-25) — (그림, 카드 왼쪽 위 기준 그릴 자리). 없으면 None(??? 등)."""
    import json

    if not character.known:
        return None
    base = paths.resource_dir() / "characters" / roster.folder(character)
    try:
        meta = json.loads((base / "frame.json").read_text(encoding="utf-8"))
        rect = QRectF(float(meta["x"]), float(meta["y"]), float(meta["w"]), float(meta["h"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    pixmap = QPixmap(str(base / "frame.png"))
    return None if pixmap.isNull() else (pixmap, rect)


def _dimmed(pixmap: QPixmap) -> QPixmap:
    """그림 픽셀에만 검정 25%(뒤 사각형 없이, 회색 변환 아님)."""
    out = QPixmap(pixmap)
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
    p.fillRect(out.rect(), QColor(0, 0, 0, DIM_ALPHA))
    p.end()
    return out


def draw_card_art(p: QPainter, rect: QRectF, art: QPixmap, fit_height: bool = False) -> None:
    """카드 그림 놓기(카드·서랍 칸 공용 — 4:5 칸): 머리 위 HEAD_ROOM(칸 폭 비례)을 띄우고, 양옆을 잘라 칸 높이를 채움
    (가운데 기준) — 아래는 그만큼 잘림. fit_height(이미 카드 비율인 그림 — Starline)면 머리 위 아래 높이에 꽉, 양옆 안 자름."""
    head = HEAD_ROOM * rect.width() / (CARD_W - 3)
    if fit_height:
        p.drawPixmap(QRectF(rect.left(), rect.top() + head, rect.width(), rect.height() - head + 3 * rect.width() / CARD_W),
                     art, QRectF(art.rect()))
        return
    src_w = min(art.width(), art.height() * rect.width() / rect.height())
    source = QRectF((art.width() - src_w) / 2, 0, src_w, art.height())
    p.drawPixmap(QRectF(rect.left(), rect.top() + head, rect.width(), rect.height()), art, source)


class CharacterCard(QWidget):
    """카드 하나 — 그림(카드 224×280, 머리 위 20px, 둥근 모서리로 자름) + 아래 ♥ 호감도 바(제작자). 누르면 clicked(인사 듣기).
    테두리·이름·`✓ 사용 중` 명판은 탭 위 CardFrameLayer가 그림(장식이 칸 밖으로 넘쳐도 잘리지 않게, 기획 11-25).
    - 쓰는 중(selected): 늘 밝게 + 아래 가운데 명판.
    - 쓰지 않음: 25% 어둡게 — 마우스를 올리거나(서랍이 열려 있거나) 적용 대기면 원래 밝기.
    - 대기(pending): 6px 떠오름 + 아래 그림자 + 이름 바로 위 `이 캐릭터로 적용`(누르면 applied)."""
    clicked = Signal(object)
    applied = Signal(object)
    hovered = Signal(object)   # 마우스가 카드에 들어옴(착장 서랍 — 0.3초 머물면 열림)
    left = Signal(object)      # 마우스가 카드를 나감(서랍 닫을지 확인)
    changed = Signal()         # 테두리 층을 다시 그려야 함(밝기·대기·옷)
    quest_clicked = Signal(object)   # 오른쪽 위 ! ? 누름(퀘스트 — 펫을 누른 것과 같이)
    menu_clicked = Signal(object, str)   # 카드 메뉴 버튼(부탁·추억·옷장·시험 — 8-2절)

    def __init__(self, character: roster.Character, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.character = character
        self.soon = character.coming_soon   # 준비 중(시엘): 덮개·'준비 중' 칸, 누르거나 올려도 아무 일 없음
        self.outfit = outfits.BASE
        self._art = card_pixmap(character)
        self.frame = card_frame(character)
        self._frame_dim = _dimmed(self.frame[0]) if self.frame else None
        self._selected = False
        self._affinity = 0
        self._quest = ""
        self._mark: str | None = None   # 퀘스트 표시 'offer'·'progress'·'done'·None
        self._details = True   # ♥ 호감도 바·퀘스트 줄(베타 11-24: 제작자만)
        self._pending = False  # 인사를 들은 뒤 '이 캐릭터로 적용' 대기
        self._hover = False
        self.keep_bright = False   # 그 카드 서랍이 열려 있는 동안(마우스가 서랍에 있어도 밝게)
        self.apply_button = QPushButton("이 캐릭터로 적용", self)
        self.apply_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_button.setStyleSheet(
            f"QPushButton {{ background:{color('accent')}; color:{color('on-accent')}; font-weight:600;"
            " border:none; border-radius:6px; padding:0 12px; }")
        from PySide6.QtWidgets import QGraphicsDropShadowEffect

        from .settings_layout import plain_button_height
        shadow = QGraphicsDropShadowEffect(self.apply_button)
        shadow.setBlurRadius(10)
        shadow.setOffset(0, 2)
        shadow.setColor(QColor(0, 0, 0, 110))
        self.apply_button.setGraphicsEffect(shadow)
        self.apply_button.setFixedHeight(plain_button_height())
        self.apply_button.adjustSize()
        self.apply_button.clicked.connect(lambda: self.applied.emit(self.character))
        self.apply_button.hide()
        self.menu: list = []          # 카드 메뉴 버튼(마우스를 0.3초 올리면 — 8-2절, set_menu로 만듦)
        self._menu_on = False
        self._place_button()
        self.setFixedSize(self.sizeHint())
        self.setCursor(Qt.CursorShape.ForbiddenCursor if self.soon else Qt.CursorShape.PointingHandCursor)
        self.setToolTip("준비 중이에요" if self.soon else
                        f"{character.name if character.known else '아직 이름이 없는 캐릭터'} — 목소리: {character.pack}")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    # ---- 자리 ----
    def card_rect(self) -> QRectF:
        """카드 사각형(이 위젯 좌표) — 대기 중엔 6px 떠오름."""
        lift = FLOAT if self._pending else 0
        return QRectF(1.5, PAD_TOP + 1.5 - lift, CARD_W - 3, CARD_H - 3)

    def name_lift(self) -> float:
        """이름을 올리는 양 — 테두리 띠 두께(캐릭터별). 적용 버튼은 이름 바로 위에 뜸(이름은 그대로)."""
        return NAME_LIFT.get(roster.folder(self.character), 0) if self.frame else 0

    def _place_button(self) -> None:
        card = self.card_rect()
        self.apply_button.move(round((CARD_W - self.apply_button.width()) / 2),
                               round(card.bottom() - APPLY_BOTTOM - self.apply_button.height()
                                     - NAME_LIFT.get(roster.folder(self.character), 0)))
        self._place_menu()

    # ---- 카드 메뉴(8-2절) ----
    def has_menu(self) -> bool:
        return self.character.has_pet and not self.soon

    def set_menu(self, creator: bool) -> None:
        """메뉴 버튼 만들기 — 부탁·추억·옷장·스티커(제작자는 시험 더). 준비 중·그림 없는 카드는 없음."""
        from .card_menu import make_menu
        for b in self.menu:
            b.deleteLater()
        self.menu = make_menu(self, creator) if self.has_menu() else []
        for b in self.menu:
            b.clicked.connect(lambda _=False, k=b.kind: self.menu_clicked.emit(self, k))
            b.hide()
        self._place_menu()
        self.show_menu(self._menu_on)

    def _place_menu(self) -> None:
        if not getattr(self, "menu", None):
            return
        from .card_menu import MENU_GAP, MENU_H, MENU_ROW
        y = round(self.card_rect().bottom() - APPLY_BOTTOM - MENU_H - NAME_LIFT.get(roster.folder(self.character), 0))
        for i in range(0, len(self.menu), MENU_ROW):
            row = self.menu[i:i + MENU_ROW]
            x = (CARD_W - sum(b.width() for b in row) - MENU_GAP * (len(row) - 1)) / 2
            for b in row:
                b.move(round(x), y - i // MENU_ROW * (MENU_H + MENU_GAP))
                x += b.width() + MENU_GAP

    def show_menu(self, on: bool) -> None:
        """버튼 줄 보이기(적용 대기 중엔 '이 캐릭터로 적용'이 그 자리)."""
        self._menu_on = bool(on) and self.has_menu()
        for b in self.menu:
            b.setVisible(self._menu_on and not self._pending)
            if not self._menu_on:
                b.set_active(False)

    def menu_visible(self) -> bool:
        return any(b.isVisible() for b in self.menu)

    def menu_button(self, kind: str):
        return next((b for b in self.menu if b.kind == kind), None)

    def set_menu_active(self, kind: str | None) -> None:
        for b in self.menu:
            b.set_active(b.kind == kind)

    def bar_visible(self) -> bool:
        """호감도 바 — 마우스를 올린 카드에만(어두워진 카드도 올리면 보임, 준비 중 카드는 없음)."""
        return self._hover and not self.soon

    def bright(self) -> bool:
        if self.soon:
            return False   # 준비 중은 늘 덮개(밝아지지 않음)
        return self._selected or self._pending or self._hover or self.keep_bright

    def set_keep_bright(self, on: bool) -> None:
        if bool(on) != self.keep_bright:
            self.keep_bright = bool(on)
            self._changed()

    def _changed(self) -> None:
        self.update()
        self.changed.emit()

    def set_outfit(self, key: str) -> None:
        """지금 입은 옷으로 카드 그림을 바꿈(기본 옷 = "")."""
        if key != self.outfit:
            self.outfit = key
            self._art = card_pixmap(self.character, key)
            self._changed()

    def affinity(self) -> int:
        return self._affinity

    def enterEvent(self, event) -> None:  # noqa: N802
        if self.soon:   # 서랍·밝아짐 없음
            super().enterEvent(event)
            return
        self._hover = True
        self._changed()
        self.hovered.emit(self)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self.soon:
            super().leaveEvent(event)
            return
        self._hover = False
        self._changed()
        self.left.emit(self)
        super().leaveEvent(event)

    def set_selected(self, on: bool) -> None:
        on = bool(on) and not self.soon
        if on != self._selected:
            self._selected = on
            if on:
                self.set_pending(False)
            self._changed()

    def set_affinity(self, value: int, quest: str = "", mark: str | None = None) -> None:
        self._affinity = max(0, min(max_for(self.character.key), int(value)))
        self._quest = quest
        if mark != self._mark:
            self._mark = mark
            self._changed()
        self.update()

    def mark(self) -> str | None:
        return self._mark

    def mark_rect(self, now: float = 0.0) -> QRectF:
        """! ? 자리(이 카드 위젯 좌표) — 없으면 빈 사각형."""
        from .quest_marks import shared
        marks = shared(self._mark) if not self.soon else None
        if marks is None:
            return QRectF()
        card = self.card_rect()
        top = self.bar_rect(card).bottom() + MARK_TOP_GAP
        probe = marks.rect(QPointF(0, 0), now)   # 꼬리 끝 기준 그림 자리 → 위 끝을 top에
        return marks.rect(QPointF(card.left() + card.width() * MARK_TAIL_X, top - probe.top()), now)

    def selected(self) -> bool:
        return self._selected

    def set_pending(self, on: bool) -> None:
        """'이 캐릭터로 적용' 대기(쓰는 중인 카드는 대기가 되지 않음)."""
        on = bool(on) and not self._selected and not self.soon
        if on != self._pending:
            self._pending = on
            self._place_button()
            self.apply_button.setVisible(on)
            self.show_menu(self._menu_on)
            self._changed()

    def pending(self) -> bool:
        return self._pending

    def set_details_visible(self, on: bool) -> None:
        """호감도 바·퀘스트 줄 보이기(제작자) / 숨기기(비제작자 — 카드 아래 자리도 줄임)."""
        if bool(on) != self._details:
            self._details = bool(on)
            self.setFixedSize(self.sizeHint())
            self._changed()

    def details_visible(self) -> bool:
        return self._details

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if (event.button() == Qt.MouseButton.LeftButton and self._mark is not None
                and self.mark_rect().contains(event.position())):
            self.quest_clicked.emit(self.character)
            return
        if (event.button() == Qt.MouseButton.LeftButton and not self.soon
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit(self.character)
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        card = self.card_rect()
        if self._pending:   # 떠오른 카드 아래 그림자
            for i, alpha in enumerate((40, 28, 18, 10)):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, alpha))
                p.drawRoundedRect(card.adjusted(2 - i, 4 + i * 2, -2 + i, 4 + i * 2), ART_RADIUS, ART_RADIUS)
        clip = QPainterPath()
        clip.addRoundedRect(card, ART_RADIUS, ART_RADIUS)
        p.fillPath(clip, self.palette().color(QPalette.ColorRole.Base))
        p.save()
        p.setClipPath(clip)
        self._paint_art(p, card)
        if self.soon:   # 준비 중 — 그림 위 늘 검정 덮개(약 60%)
            p.fillRect(card, QColor(0, 0, 0, SOON_ALPHA))
        elif not self.bright():   # 쓰지 않는 카드 25% 어둡게(카드 그림에만)
            p.fillRect(card, QColor(0, 0, 0, DIM_ALPHA))
        p.restore()
        if self.frame is None:   # 테두리 그림이 없는 카드(???)는 얇은 선
            p.setPen(QPen(self.palette().color(QPalette.ColorRole.Mid), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(card, ART_RADIUS, ART_RADIUS)
        if self.soon:
            self._paint_soon(p, card)
        p.end()

    def _soon_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.Bold)
        return font

    def soon_rect(self, card: QRectF) -> QRectF:
        """'준비 중' 알약 자리 — 메뉴 버튼 줄과 같은 높이·세로 자리(_place_menu), 가운데."""
        from .card_menu import MENU_H
        width = round(QFontMetricsF(self._soon_font()).horizontalAdvance("준비 중")) + 28
        y = round(card.bottom() - APPLY_BOTTOM - MENU_H - NAME_LIFT.get(roster.folder(self.character), 0))
        return QRectF(card.center().x() - width / 2, y, width, MENU_H)

    def _paint_soon(self, p: QPainter, card: QRectF) -> None:
        """'준비 중' 알약 — 카드 메뉴 버튼 줄(부탁·추억·옷장) 자리, 이름 바로 위(사용자 12-16 '얼굴 가리는 건 별로, 액자 하단
        옷장·서랍 버튼 있는 쪽'). 모양도 메뉴 버튼과 같게(어두운 반투명 바탕·흰 1.5px 테두리·흰 굵은 글)."""
        from .card_menu import MENU_BG
        font = self._soon_font()
        box = self.soon_rect(card).adjusted(0.75, 0.75, -0.75, -0.75)
        p.setPen(QPen(QColor("#ffffff"), 1.5))
        p.setBrush(MENU_BG)
        p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
        p.setFont(font)
        p.setPen(QColor("#ffffff"))
        p.drawText(box, int(Qt.AlignmentFlag.AlignCenter), "준비 중")

    def _paint_art(self, p: QPainter, card: QRectF) -> None:
        art = self._art
        if art.isNull():
            return
        if not self.character.known:  # 실루엣 → 테마 회색으로 칠함(그다음 같은 규칙으로 채움)
            tinted = QPixmap(art.size())
            tinted.fill(Qt.GlobalColor.transparent)
            tp = QPainter(tinted)
            tp.drawPixmap(0, 0, art)
            tp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            tp.fillRect(tinted.rect(), QColor("#4a4f58") if _dark() else QColor("#c4c8cf"))
            tp.end()
            art = tinted
        fit = roster.folder(self.character) in CARD_FIT_HEIGHT and self.outfit == outfits.BASE
        draw_card_art(p, card, art, fit)

    def paint_overlay(self, p: QPainter, origin: QPointF) -> None:
        """테두리 층이 부름 — 테두리 그림·이름·명판(origin = 이 카드 위젯의 왼쪽 위, 층 좌표)."""
        card = self.card_rect().translated(origin)
        if self.frame is not None:
            pixmap = self.frame[0] if self.bright() else self._frame_dim
            rect = self.frame[1].translated(card.topLeft() - QPointF(1.5, 1.5))
            p.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))
        self._paint_name(p, card)
        if self._selected:
            self._paint_plate(p, card)
        if self.bar_visible():
            self._paint_bar(p, card)
        if self._mark is not None and not self.soon:
            import time

            from .quest_marks import shared
            marks = shared(self._mark)
            if marks is not None:
                now = time.monotonic()
                rect = self.mark_rect(now).translated(origin)
                p.drawImage(rect, marks._frames[marks.index(now)])

    def _paint_plate(self, p: QPainter, card: QRectF) -> None:
        """`✓ 사용 중` 명판 — 테두리 아래 가운데에 반쯤 걸침(캐릭터 색 바탕, 흰 2px 테두리)."""
        font = QFont(self.font())
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.Bold)
        p.setFont(font)
        rect = QRectF(card.center().x() - PLATE_W / 2, card.bottom() - PLATE_H / 2, PLATE_W, PLATE_H)
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.setBrush(QColor(self.character.color if self.character.known else color("accent")))
        p.drawRoundedRect(rect, PLATE_H / 2, PLATE_H / 2)
        p.setPen(QColor("#ffffff"))
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "✓ 사용 중")

    def _paint_name(self, p: QPainter, card: QRectF) -> None:
        font = QFont(self.font())
        font.setPixelSize(30)
        font.setWeight(QFont.Weight.Black)
        path = QPainterPath()
        path.addText(QPointF(0, 0), font, self.character.name)
        box = path.boundingRect()
        path.translate(card.center().x() - box.center().x(), card.bottom() - 14 - self.name_lift() - box.bottom())
        # 이름: 캐릭터 색 + 캐릭터 외곽선(기본 흰색, Starline 금). 미정(???)은 흰 글자 + 어두운 테두리(시안 charsel_*)
        edge = self.character.outline if self.character.known else "#3a3d44"
        dim = not self.bright() and not self.soon   # 준비 중 이름은 덮개 위에 그대로(시안 B)
        edge_col = QColor(edge)
        fill_col = QColor(self.character.color if self.character.known else "#ffffff")
        if dim:   # 이름도 카드와 같이 25% 어둡게
            edge_col = edge_col.darker(133)
            fill_col = fill_col.darker(133)
        p.setPen(QPen(edge_col, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill_col)
        p.drawPath(path)

    def bar_rect(self, card: QRectF) -> QRectF:
        """호감도 바 자리(♥ + 트랙) — 카드 안쪽 위, 바탕 띠·상자 없이(12-01 시안2)."""
        top = HOVER_BAR_TOP.get(roster.folder(self.character), HOVER_BAR_DEFAULT_TOP) if self.frame else HOVER_BAR_DEFAULT_TOP
        return QRectF(card.left() + HOVER_BAR_LEFT, card.top() + top,
                      card.width() - HOVER_BAR_LEFT - HOVER_BAR_RIGHT, HOVER_HEART_PX)

    def _paint_bar(self, p: QPainter, card: QRectF) -> None:
        """♥(14px, 흰 외곽선 1px) + 흰 트랙(높이 7, 둥글게) + 채움(HEART). 퀘스트 글은 이번엔 어디에도 안 보임(데이터는 그대로)."""
        row = self.bar_rect(card)
        heart_col = QColor(HEART if self.character.known else color("muted"))
        font = QFont(self.font())
        font.setPixelSize(HOVER_HEART_PX + 2)
        path = QPainterPath()
        path.addText(QPointF(0, 0), font, "♥")
        box = path.boundingRect()
        path.translate(row.left() - box.left(), row.center().y() - box.center().y())
        p.setPen(QPen(QColor("#ffffff"), 1))
        p.setBrush(heart_col)
        p.drawPath(path)
        left = row.left() + box.width() + 6
        track = QRectF(left, row.center().y() - HOVER_TRACK_H / 2, row.right() - left, HOVER_TRACK_H)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(track, HOVER_TRACK_H / 2, HOVER_TRACK_H / 2)
        if self._affinity > 0:
            share = self._affinity / max_for(self.character.key)   # 비율만(최대가 캐릭터마다 — 숫자는 안 보임)
            fill = QRectF(track.left(), track.top(), max(HOVER_TRACK_H, track.width() * share),
                          track.height())
            p.setBrush(heart_col)
            p.drawRoundedRect(fill, HOVER_TRACK_H / 2, HOVER_TRACK_H / 2)
        edge = track.adjusted(-0.5, -0.5, 0.5, 0.5)   # 바 전체 둘레(빈 부분 포함) 1px
        p.setPen(QPen(HOVER_TRACK_EDGE, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(edge, edge.height() / 2, edge.height() / 2)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(CARD_W, PAD_TOP + CARD_H + PAD_BOTTOM)   # 카드 아래 ♥ 바·퀘스트 줄 없음(12-01 새 배치)


class CardFrameLayer(QWidget):
    """카드 테두리·이름·명판 층 — 탭 전체를 덮고 마우스는 통과(장식이 카드 칸 밖으로 넘쳐도 잘리지 않게)."""

    def __init__(self, parent: QWidget, cards: list[CharacterCard]) -> None:
        super().__init__(parent)
        self.cards = cards
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        for card in cards:
            card.changed.connect(self.update)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for card in self.cards:
            if card.isVisible():
                card.paint_overlay(p, QPointF(card.mapTo(self.parentWidget(), QPoint(0, 0))))
        p.end()


def _dark() -> bool:
    try:
        from .theme import is_dark
        return is_dark()
    except Exception:  # noqa: BLE001
        return True


# ---- 착장 서랍(기획 11-25, 시안 docs/characters/assets/공용/시안/카드_착장서랍.png) ----
DRAWER_BG = "#3a3d44"
CELL_W, CELL_H = 112, 140     # 칸 그림 — 카드와 같은 4:5(사용자 11-25 '서랍 칸 비율이 카드와 달라 그림 높낮이가 달라 보임')
CELL_GAP = 10
CAPTION_H = 22
DRAWER_W = CELL_GAP + 2 * (CELL_W + CELL_GAP)
DRAWER_OPEN_MS = 170


def _gray(pixmap: QPixmap) -> QPixmap:
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    gray = image.convertToFormat(QImage.Format.Format_Grayscale8).convertToFormat(QImage.Format.Format_ARGB32)
    # 투명도는 원래 그림 그대로
    alpha = image.convertToFormat(QImage.Format.Format_Alpha8)
    out = QImage(gray)
    painter = QPainter(out)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    painter.drawImage(0, 0, alpha)
    painter.end()
    return QPixmap.fromImage(out)


class OutfitCell(QWidget):
    """서랍 칸 하나 — 카드 그림(칸에 꽉, 위 기준) + 흰 3px 테두리·아래 그림자 + 아래 작은 글.
    잠김: 흑백 + 가운데 가로 띠 '해금'(사용자 11-25). 누르면 picked(옷)."""
    picked = Signal(object)

    def __init__(self, character: roster.Character, outfit: outfits.Outfit, unlocked: bool,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.outfit = outfit
        self.unlocked = unlocked
        self.folder = roster.folder(character)
        art = card_pixmap(character, outfit.key)
        self._art = art if unlocked or art.isNull() else _gray(art)
        self.setFixedSize(CELL_W, CELL_H + CAPTION_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor if unlocked else Qt.CursorShape.ForbiddenCursor)
        self.setToolTip("" if unlocked else self.locked_text())

    def order(self) -> int:
        """옷 차수(사용자 12-04 — 호감도 숫자 대신): 기본 옷을 뺀 그 캐릭터 착장 순서 1, 2."""
        levels = sorted(o.level for o in outfits.of(self.folder) if o.level > 0)
        return levels.index(self.outfit.level) + 1 if self.outfit.level in levels else 0

    def caption(self) -> str:
        if self.outfit.level == 0:
            return "기본"
        return f"{self.order()}차 · 입을 수 있음" if self.unlocked else f"{self.order()}차"

    def locked_text(self) -> str:
        return f"{self.order()}차 옷은 더 친해지면 열려요"

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.picked.emit(self.outfit)
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        frame = QRectF(2, 1, CELL_W - 4, (CELL_W - 4) * CARD_H / CARD_W)   # 4:5
        p.setPen(Qt.PenStyle.NoPen)   # 아래 그림자
        p.setBrush(QColor(0, 0, 0, 110))
        p.drawRoundedRect(frame.translated(0, 4), 8, 8)
        clip = QPainterPath()
        clip.addRoundedRect(frame, 8, 8)
        p.fillPath(clip, QColor("#ffffff"))
        if not self._art.isNull():   # 카드와 같은 규칙(머리 위 여백·양옆 자르기·아래 잘림)
            p.save()
            p.setClipPath(clip)
            draw_card_art(p, frame, self._art)
            if not self.unlocked:   # 가운데 가로 띠 '해금'(가슴 높이 62%)
                band = QRectF(frame.left(), frame.top() + frame.height() * 0.62 - 17, frame.width(), 34)
                p.fillRect(band, QColor(20, 20, 26, 190))
                p.fillRect(QRectF(band.left(), band.top(), band.width(), 3), QColor(HEART))
                p.fillRect(QRectF(band.left(), band.bottom() - 3, band.width(), 3), QColor(HEART))
                font = QFont(self.font())
                font.setPixelSize(16)
                font.setWeight(QFont.Weight.Bold)
                p.setFont(font)
                p.setPen(QColor("#ffffff"))
                p.drawText(band, int(Qt.AlignmentFlag.AlignCenter), "해금")
            p.restore()
        p.setPen(QPen(QColor("#ffffff"), 3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(frame, 8, 8)
        small = QFont(self.font())
        small.setPixelSize(11)
        p.setFont(small)
        p.setPen(QColor(HEART) if self.unlocked and self.outfit.level else QColor("#b8bcc4"))
        p.drawText(QRectF(0, CELL_H - 2, CELL_W, CAPTION_H), int(Qt.AlignmentFlag.AlignCenter), self.caption())
        p.end()


class OutfitDrawer(QWidget):
    """카드 옆에 겹쳐 뜨는 서랍 — 지금 입은 옷을 뺀 두 벌(기본 → 50 → 100 순서).
    열린 칸 누름 → chosen(카드, 옷 key), 잠긴 칸 누름 → 짧은 안내."""
    chosen = Signal(object, str)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.card: CharacterCard | None = None
        self.cells: list[OutfitCell] = []
        self.opens_left = False
        self.notice = ""
        self._anim = QPropertyAnimation(self, b"geometry", self)
        self._anim.setDuration(DRAWER_OPEN_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.hide()

    def open_for(self, card: "CharacterCard", animate: bool = True) -> None:
        folder = roster.folder(card.character)
        items = outfits.drawer(folder, card.outfit)
        if not items:
            self.close_drawer()
            return
        if self.card is not None and self.card is not card:
            self.card.set_keep_bright(False)
        self.card = card
        card.set_keep_bright(True)   # 서랍이 열린 카드는 원래 밝기
        self.notice = ""
        for cell in self.cells:
            cell.hide()   # deleteLater는 다음 이벤트 때 지워짐 — 그 전에 겹쳐 그려지지 않게
            cell.deleteLater()
        self.cells = []
        for i, outfit in enumerate(items):
            cell = OutfitCell(card.character, outfit, outfits.unlocked(outfit, card.affinity()), self)
            cell.move(CELL_GAP + i * (CELL_W + CELL_GAP), CELL_GAP)
            cell.picked.connect(self._picked)
            cell.show()
            self.cells.append(cell)
        tab = self.parentWidget()
        rect = card.card_rect().translated(QPointF(card.mapTo(tab, QPoint(0, 0)))).toAlignedRect()
        top_left = rect.topLeft()
        height = CELL_GAP * 2 + CELL_H + CAPTION_H   # 칸(4:5) + 아래 글
        right = QRect(rect.right() + DRAWER_GAP, top_left.y(), DRAWER_W, height)
        # 맨 오른쪽 줄은 왼쪽으로(창 밖으로 안 잘리게), 왼쪽·가운데 줄은 오른쪽으로
        cards = getattr(tab, "cards", [])
        column = cards.index(card) % COLUMNS if card in cards else 0
        self.opens_left = column == COLUMNS - 1
        target = QRect(rect.left() - DRAWER_GAP - DRAWER_W, top_left.y(), DRAWER_W, height) if self.opens_left else right
        target.moveLeft(max(2, min(target.left(), tab.width() - DRAWER_W - 2)))   # 창이 좁아도 탭 안에
        self.raise_()
        self.show()
        if animate:
            start = QRect(target.right() - 20, target.top(), 20, height) if self.opens_left \
                else QRect(target.left(), target.top(), 20, height)
            self._anim.stop()
            self._anim.setStartValue(start)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._anim.stop()
            self.setGeometry(target)

    def close_drawer(self) -> None:
        self._anim.stop()
        if self.card is not None:
            self.card.set_keep_bright(False)
        self.card = None
        self.hide()

    def _picked(self, outfit: outfits.Outfit) -> None:
        cell = next(c for c in self.cells if c.outfit is outfit)
        if not cell.unlocked:
            self.notice = cell.locked_text()
            QToolTip.showText(cell.mapToGlobal(QPoint(CELL_W // 2, CELL_H // 2)), self.notice, cell)
            return
        if self.card is not None:
            self.chosen.emit(self.card, outfit.key)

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
        p.setBrush(QColor(DRAWER_BG))
        p.drawRoundedRect(rect, 10, 10)
        p.end()


class AffinityEditor(QWidget):
    """제작자용 호감도 바로 바꾸기 — 숫자 칸 + 구간 버튼. 바꾸면 edited(캐릭터 키, 값)."""
    edited = Signal(str, int)

    def __init__(self, key: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self.setFixedWidth(CARD_W)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self.spin = QSpinBox()
        self.spin.setRange(0, max_for(key))
        self.spin.setToolTip("호감도(제작자 확인용 — 하루 상한과 무관하게 바로 저장)")
        self.spin.setKeyboardTracking(False)
        self.spin.setFixedWidth(54)
        self.spin.valueChanged.connect(lambda v: self.edited.emit(self.key, int(v)))
        row.addWidget(self.spin)
        self.buttons: list[QPushButton] = []
        self._row = row
        row.addStretch(1)
        self.set_key(key)

    def _pick(self, n: int) -> None:
        stages = stages_for(self.key)
        if n < len(stages):   # 숨은 버튼(구간이 적은 캐릭터)은 무시
            self.spin.setValue(stages[n])

    def set_key(self, key: str) -> None:
        """그 캐릭터 구간으로(베르타 0·50·100·150·300 — 최대가 캐릭터마다, 12-05). 구간 수만큼만 버튼을 보임
        (12-09 QA: 5구간 캐릭터 → 비요른(4구간)이면 5번째 버튼에 앞 캐릭터 값이 남아 '300' 두 번·안 눌림)."""
        self.key = key
        self.spin.setRange(0, max_for(key))
        stages = stages_for(key)
        while len(self.buttons) < len(stages):
            button = QPushButton()
            button.setFixedWidth(31)
            index = len(self.buttons)
            button.clicked.connect(lambda _c=False, n=index: self._pick(n))
            self._row.insertWidget(1 + len(self.buttons), button)   # 숫자 칸 뒤, 늘임 앞
            self.buttons.append(button)
        for i, button in enumerate(self.buttons):
            if i < len(stages):
                button.setText(str(stages[i]))
                button.setToolTip(f"호감도 {stages[i]}으로")
            button.setVisible(i < len(stages))

    def show_value(self, value: int) -> None:
        self.spin.blockSignals(True)
        self.spin.setValue(int(value))
        self.spin.blockSignals(False)


class CharacterTab(QWidget):
    """캐릭터 고르기 + 화면에 띄우기 스위치 + (제작자) 호감도 바·퀘스트·바로 바꾸기(베타 11-24 — 비제작자는 숨김)."""
    voice_pack_changed = Signal()
    alert_voice_changed = Signal()   # '캐릭터 목소리로 알림' 켬·끔 — 실행 중 알림 재생기만 갱신(캐릭터·펫은 그대로, 12-20)
    pet_toggled = Signal(bool)
    affinity_edited = Signal()
    ask_toggled = Signal(bool)     # '미니게임 부탁' 켬·끔
    outfit_changed = Signal(str)   # 캐릭터 key — 그 캐릭터 옷을 갈아입음
    motion_requested = Signal(str)   # 제작자: 호감도 모션 key — 펫이 바로 한 번(Windows 확인용, 기획 11-26)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        v.addWidget(FeatureHeader("캐릭터", DESCRIPTION))
        top = QHBoxLayout()
        self.pet_switch = switch("화면에 캐릭터 띄우기")
        self.pet_switch.setChecked(config.load_pet_on())
        self.pet_switch.toggled.connect(self._on_pet)
        top.addWidget(self.pet_switch)
        top.addStretch(1)
        v.addLayout(top)
        self.pet_hint = hint_label("")
        v.addWidget(self.pet_hint)
        # 대사 목소리(사용자 11-24): 말풍선 줄에 녹음이 있으면 소리로도 — 끄면 말풍선만(알림 목소리는 그대로)
        voice_row = QHBoxLayout()
        self.voice_switch = switch("대사 목소리")
        self.voice_switch.setChecked(config.load_voice_lines())
        self.voice_switch.toggled.connect(lambda on: config.save_character(voiceLines=bool(on)))
        voice_row.addWidget(self.voice_switch)
        voice_row.addStretch(1)
        v.addLayout(voice_row)
        v.addWidget(hint_label("캐릭터가 말할 때 녹음된 대사는 목소리로도 들려줘요. 버프 알림 목소리와는 따로예요."))
        ask_row = QHBoxLayout()
        self.ask_switch = switch("미니게임 부탁")   # 하루 한 번 저절로 뜨는 부탁(minigame-spec 15-3절)
        self.ask_switch.setChecked(config.load_minigame_ask())
        self.ask_switch.toggled.connect(self._on_ask)
        ask_row.addWidget(self.ask_switch)
        ask_row.addStretch(1)
        # 캐릭터 목소리로 알림(사용자 12-20 — '기본 목소리로' 버튼 자리, docs/alert-voice-split-spec.md): 끄면 고른 캐릭터·펫은
        # 그대로 두고 알림만 기본 녹음. 캐릭터를 안 골랐으면(팩 "") 흐리게.
        alert_row = QHBoxLayout()
        self.alert_voice_switch = switch("캐릭터 목소리로 알림")
        self.alert_voice_switch.setChecked(config.load_alert_character_voice())
        self.alert_voice_switch.toggled.connect(self._on_alert_voice)
        alert_row.addWidget(self.alert_voice_switch)
        alert_row.addStretch(1)
        v.addLayout(alert_row)
        v.addWidget(hint_label("끄면 캐릭터는 그대로 두고 알림만 기본 목소리로 들려줘요."))
        v.addLayout(ask_row)
        v.addWidget(hint_label("캐릭터가 가끔 미니게임을 같이 하자고 불러요. 꺼도 미니게임 탭에서는 할 수 있어요."))
        v.addSpacing(10)   # 첫 줄 테두리 장식이 위로 넘치는 자리
        grid = QGridLayout()
        grid.setContentsMargins(8, 0, 0, 0)   # 왼쪽 줄 장식(리본·꽃)이 탭 밖으로 안 잘리게
        grid.setHorizontalSpacing(24)
        # 줄 간격(12-01): 카드 그림 아래 끝 ~ 다음 줄 그림 위 끝 ROW_GAP — 카드 위젯 위·아래 여백(PAD_TOP·PAD_BOTTOM)을 뺀 만큼
        grid.setVerticalSpacing(ROW_GAP - PAD_TOP - PAD_BOTTOM)
        self.cards: list[CharacterCard] = []
        for i, character in enumerate(roster.ROSTER):
            cell = QVBoxLayout()
            cell.setSpacing(4)
            card = CharacterCard(character)
            card.clicked.connect(self.preview)   # 누르면 인사만(사용자 11-25 B안)
            card.applied.connect(self.choose)    # 카드 안 '이 캐릭터로 적용' → 선택
            card.hovered.connect(self._hover_card)
            card.left.connect(self._leave_card)
            card.quest_clicked.connect(self._quest_clicked)
            card.menu_clicked.connect(self.menu_pressed)
            cell.addWidget(card)
            grid.addLayout(cell, i // COLUMNS, i % COLUMNS, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            self.cards.append(card)
        grid.setColumnStretch(COLUMNS, 1)
        v.addLayout(grid)
        v.addSpacing(ROW_GAP - PAD_BOTTOM)   # 마지막 줄 아래 장식(시엘 58px)이 잘리지 않게
        v.addStretch(1)
        v.addWidget(credit_label(VOICE_CREDIT))   # 목소리 출처(ElevenLabs 무료 요금제 표기, 기획 11-26)
        self._preview = None
        self.frames = CardFrameLayer(self, self.cards)   # 테두리·이름·명판(카드 위, 서랍 아래)
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(DRAWER_DELAY_MS)
        self._hover_timer.timeout.connect(self._hover_elapsed)
        self._hover_target: CharacterCard | None = None
        self.drawer = OutfitDrawer(self)
        self.drawer.chosen.connect(self.wear)
        # 카드 메뉴 칸(8-2절) — 옷장(착장 서랍)·부탁 말풍선·추억·시험, 한 번에 하나
        from .card_menu import BubblePanel, MemoryPanel, StickerPanel, TestPanel
        self.bubble = BubblePanel(self)
        self.bubble.clicked.connect(self._bubble_clicked)
        self.memory = MemoryPanel(self)
        self.memory.picked.connect(self._memory_picked)
        self.sticker_panel = StickerPanel(self)
        self.test_panel = TestPanel(self)
        self.test_panel.arrange.connect(self.arrange_test)
        self.test_panel.picture.connect(self.show_test_picture)
        self.test_panel.restore.connect(self.restore_test)
        self.test_panel.closed.connect(self.close_test)
        self.test_panel.motion.connect(self.motion_requested.emit)
        self.test_panel.editor.edited.connect(self.set_affinity)
        self.panels = {"wardrobe": self.drawer, "ask": self.bubble, "memory": self.memory,
                       "sticker": self.sticker_panel, "test": self.test_panel}
        self._menu_card: CharacterCard | None = None
        self.memory_handler = None   # 메인 창이 넣음: (key, Quest | None=♥125 이벤트) → 펫이 했으면 True(컨트롤러 card_memory)
        self.companion_check = None  # 메인 창이 넣음: key → 함께하는 캐릭터이고 펫이 보이는지
        self._talks: dict = {}       # 캐릭터 key → 카드 옆 말풍선 퀘스트 대화(QuestTalk)
        self._picture = None
        self.quest_handler = None   # 메인 창이 넣음: key → 펫이 받았으면 True(컨트롤러 card_quest)
        self._mark_timer = QTimer(self)   # ! ? 움직임 — 표시가 있는 카드가 있고 탭이 보일 때만
        self._mark_timer.setInterval(MARK_TICK_MS)
        self._mark_timer.timeout.connect(self.frames.update)
        self.set_creator(False)
        self.refresh()

    def _on_ask(self, on: bool) -> None:
        config.save_character(minigameAsk=bool(on))
        self.ask_toggled.emit(bool(on))

    def set_creator(self, on: bool) -> None:
        """♥ 바는 모두에게(11-26 게이지 배포), 카드 메뉴 '시험'(호감도 숫자·구간 버튼·모션 바로 보기 포함)은 제작자만(8-2절)."""
        self._creator = bool(on)
        for card in self.cards:
            card.set_details_visible(True)
            card.set_menu(self._creator)
        if not self._creator and self.test_panel.isVisible():
            self.close_test()

    def motion_keys(self, character: roster.Character) -> list[tuple[str, str, str]]:
        """제작자 '모션 보기'(기획 12-09 8-2절) — 그 캐릭터·입은 옷에 그림이 다 있는 동작 전부 (묶음, 키, 글)."""
        from ..character import brain as brain_mod
        from ..character import egg as egg_mod
        from ..character import egg_stages, motion_catalog, motions
        from . import pet_window as pw
        if not character.has_pet:
            return []
        folder = roster.folder(character)
        outfit = outfits.wearing(folder, config.load_outfit(character.key))
        dressed = pw.dressed(folder, outfit)
        root = paths.resource_dir() / "characters"
        base = root / folder
        where = base / "outfits" / outfit if outfit and (base / "outfits" / outfit).is_dir() else base
        dirs = [where]
        if pw.staged(folder, outfit):   # 베르타 알 단계 세트(지금 호감도 구간 — 카드만 있는 옷도, load_frames와 같은 조건)
            value = self._affinity_of(character).value
            dirs = [*egg_stages.chain(egg_stages.set_dir(folder, value, root)), base]
        elif dressed and folder not in brain_mod.SHEET_PROFILES:   # 시트 그림 착장 — 없는 장은 기본 옷(load_frames와 같게)
            dirs.append(base)

        def has(name: str) -> bool:
            return any(pw.frame_file(d, name) is not None for d in dirs)
        profile = brain_mod.profile_for(folder, dressed)
        stage_set = next((d.name for d in dirs if d.parent.name == "stages"), "")
        hatched = stage_set.isdigit() and int(stage_set) >= egg_stages.HATCH_AT
        if hatched:
            profile = brain_mod.stage_profile(folder, "hatched", profile)
        extra = ["babydash"] if profile.egg and has(egg_mod.DASH[0]) and has(egg_mod.BABY[0]) else []
        return motion_catalog.entries(folder, profile, motions.of(folder, dressed), has, extra, hatched)

    def refresh(self) -> None:
        """고른 캐릭터 강조·호감도 바·안내 글을 저장 값으로 다시 맞춘다(적용 대기는 풀림)."""
        pack = config.load_voice_pack()
        for card in self.cards:
            card.set_pending(False)
        rules = Rules.from_dict(config.load_affinity_rules())
        for card in self.cards:
            if card.soon:   # 준비 중 — 선택·옷·호감도 없음
                continue
            card.set_selected(card.character.pack == pack)
            card.set_outfit(outfits.wearing(roster.folder(card.character), config.load_outfit(card.character.key)))
            affinity = Affinity.load(config.load_affinity(card.character.key), rules, key=card.character.key)
            folder = roster.folder(card.character)
            card.set_affinity(affinity.value, quests.card_text(affinity, folder, card.character.name),
                              quests.state(affinity, folder) if card.character.has_pet else None)
            self._sync_ask(card, affinity)
            if self.test_panel.card is card and self.test_panel.isVisible():
                self.test_panel.editor.show_value(affinity.value)
        self._sync_mark_timer()
        chosen = roster.by_pack(pack)
        if chosen is None:
            text = "카드를 누르면 인사를 들어 볼 수 있고, '이 캐릭터로 적용'을 누르면 그 목소리로 알림을 말해 줘요. 지금은 기본 녹음 목소리예요."
        elif not chosen.has_pet:
            text = "이 캐릭터는 아직 화면에 띄울 그림이 없어요. 목소리 알림만 바뀌어요."
        else:
            text = "게임 중엔 구석에서 조용히 기다리고, 게임 밖에선 화면 아래를 돌아다녀요. 끌어서 옮길 수 있어요."
        self.pet_hint.setText(text)
        self.alert_voice_switch.setEnabled(bool(pack))   # 캐릭터를 안 골랐으면 알림은 원래 기본 녹음

    def set_affinity(self, key: str, value: int) -> None:
        """제작자가 호감도를 바로 바꿈 → 값 + 그 값까지의 구간 퀘스트는 깬 것으로(오늘 횟수·누적은 그대로)."""
        affinity = Affinity.load(config.load_affinity(key), Rules.from_dict(config.load_affinity_rules()), key=key)
        affinity.set_value(value)
        config.save_character(affinity=(key, affinity.to_dict()))
        self.refresh()
        self.affinity_edited.emit()

    def _sync_mark_timer(self) -> None:
        on = self.isVisible() and any(c.mark() is not None for c in self.cards)
        if on and not self._mark_timer.isActive():
            self._mark_timer.start()
        elif not on:
            self._mark_timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_mark_timer()

    def _quest_clicked(self, character: roster.Character) -> None:
        """카드 ! ? 누름 — 그 캐릭터가 화면에 떠 있으면 펫이 이야기, 아니면 안내."""
        if self.quest_handler is not None and self.quest_handler(character.key):
            return
        QToolTip.showText(QCursor.pos(), "이 캐릭터로 적용하고 '화면에 캐릭터 띄우기'를 켠 뒤, 화면의 캐릭터를 눌러 보세요.", self)

    def resizeEvent(self, event) -> None:  # noqa: N802
        self.frames.setGeometry(self.rect())
        self.frames.raise_()
        for panel in getattr(self, "panels", {"wardrobe": self.drawer}).values():
            if panel.isVisible():
                panel.raise_()
        super().resizeEvent(event)

    # ---- 카드 메뉴(8-2절) ----------------------------------------------------------------------
    def _hover_card(self, card: CharacterCard) -> None:
        """카드에 마우스 → 0.3초 머물면 메뉴 버튼 줄(그 전에 나가면 안 뜸). 착장 서랍은 '옷장'을 눌러야 열림."""
        if self._menu_card is card and card.menu_visible():
            return
        self._hover_target = card
        self._hover_timer.start()

    def _hover_elapsed(self) -> None:
        card, self._hover_target = self._hover_target, None
        if card is None or not card.has_menu():
            return
        if self._menu_card is not None and self._menu_card is not card:
            self.close_panels()
            self._menu_card.show_menu(False)
        self._menu_card = card
        card.show_menu(True)

    def _leave_card(self, card: CharacterCard) -> None:
        if self._hover_target is card:
            self._hover_timer.stop()
            self._hover_target = None
        QTimer.singleShot(60, self._maybe_close_drawer)

    def open_panel(self) -> str | None:
        """지금 열린 칸 종류(없으면 None)."""
        return next((k for k, panel in self.panels.items() if panel.isVisible()), None)

    def close_panels(self) -> None:
        """옷장·추억·부탁 칸을 닫음 — 시험 칸(제작자)은 그대로(사용자 12-16: X나 같은 카드 '시험'을 다시 눌러야만 닫힘)."""
        for kind, panel in self.panels.items():
            if kind != "test" and (panel.isVisible() or panel.card is not None):
                panel.close_drawer()
        if self._menu_card is not None:
            self._menu_card.set_menu_active(None)

    def close_test(self) -> None:
        """시험 칸 닫기 — X·같은 카드 '시험' 다시 누름·제작자 끔에서만."""
        card = self.test_panel.card
        if self.test_panel.isVisible() or card is not None:
            self.test_panel.close_drawer()
        if card is not None:
            card.set_menu_active(None)

    def menu_pressed(self, card: CharacterCard, kind: str) -> None:
        """메뉴 버튼 — 그 칸을 열고(같은 버튼이면 닫음) 버튼은 캐릭터 색. 시험 칸은 따로 — 다른 카드 '시험'이면 그 캐릭터로 옮김."""
        if kind == "test":
            if self.test_panel.isVisible() and self.test_panel.card is card:
                self.close_test()
                return
            old = self.test_panel.card
            if old is not None and old is not card:
                old.set_menu_active(None)
            self._open_test(card, animate=not self.test_panel.isVisible())
            card.set_menu_active(kind)
            return
        if self.open_panel() == kind and self.panels[kind].card is card and kind != "ask":
            self.close_panels()
            return
        self._menu_card = card
        if kind == "ask":
            self.ask(card)
            return
        self.close_panels()
        if kind == "wardrobe":
            self.drawer.open_for(card)
            if not self.drawer.isVisible():
                QToolTip.showText(QCursor.pos(), "아직 갈아입을 옷이 없어요.", self)
                return
        elif kind == "memory":
            self.memory.open_for(card, self._affinity_of(card.character), self._companion(card.character))
        elif kind == "sticker":
            self.sticker_panel.open_for(card)
        card.set_menu_active(kind)

    def open_drawer(self, card: CharacterCard) -> None:
        """옷장 — 카드 옆 착장 서랍(착장 없는 캐릭터·미정 캐릭터는 안 열림)."""
        if self.drawer.card is card and self.drawer.isVisible():
            return
        self.close_panels()
        self._menu_card = card
        self.drawer.open_for(card)
        card.set_menu_active("wardrobe")

    def _maybe_close_drawer(self, pos: QPoint | None = None) -> None:
        """마우스가 카드·열린 칸 둘 다 밖이면 칸을 닫고 버튼 줄도 숨김(pos는 이 탭 좌표, 없으면 지금 커서).
        시험 칸은 닫지 않음(close_panels) — 마우스가 시험 칸 위면 다른 칸도 그대로."""
        if self.sticker_panel.saving:   # 저장할 곳을 고르는 중
            return
        card = next((p.card for k, p in self.panels.items() if k != "test" and p.isVisible() and p.card is not None),
                    self._menu_card)
        if card is None:
            return
        pos = self.mapFromGlobal(QCursor.pos()) if pos is None else pos
        card_rect = QRect(card.mapTo(self, QPoint(0, 0)), card.size())   # 카드 위젯(떠오른 자리 포함)
        if card_rect.contains(pos) or any(p.isVisible() and p.geometry().contains(pos) for p in self.panels.values()):
            return
        self.close_panels()
        card.show_menu(False)
        self._menu_card = None

    def _affinity_of(self, character: roster.Character) -> Affinity:
        return Affinity.load(config.load_affinity(character.key), Rules.from_dict(config.load_affinity_rules()),
                            key=character.key)

    def _companion(self, character: roster.Character) -> bool:
        return bool(self.companion_check is not None and self.companion_check(character.key))

    def _sync_ask(self, card: CharacterCard, affinity: Affinity) -> None:
        """부탁 버튼 — 지금 부탁(! ?)이 없으면 흐리게."""
        button = card.menu_button("ask")
        if button is not None:
            talk = self._talks.get(card.character.key)
            has = quests.state(affinity, roster.folder(card.character)) is not None or (talk is not None and talk.busy())
            button.set_dim(not has, "지금은 부탁이 없어요")

    # ---- 부탁 — 펫이 말하거나(함께하는 캐릭터·펫 켬) 카드 옆 말풍선 ----
    def ask(self, card: CharacterCard) -> None:
        button = card.menu_button("ask")
        talk = self._talks.get(card.character.key)
        if button is not None and button.dim and not (talk is not None and talk.busy()):
            return
        if self.quest_handler is not None and self.quest_handler(card.character.key):
            self.close_panels()
            return
        if self.open_panel() not in (None, "ask"):
            self.close_panels()
        self._talk(card).click()
        card.set_menu_active("ask" if self.bubble.isVisible() else None)

    def _talk(self, card: CharacterCard):
        from .quest_talk import QuestTalk
        talk = self._talks.get(card.character.key)
        if talk is None:
            talk = self._talks[card.character.key] = QuestTalk(_CardTalkHost(self, card))
        return talk

    def _bubble_clicked(self) -> None:
        card = self.bubble.card
        if card is not None:
            talk = self._talks.get(card.character.key)
            if talk is not None and talk.busy():
                talk.click()
            else:
                self.bubble.close_drawer()
                card.set_menu_active(None)

    # ---- 추억 ----
    def _memory_picked(self, card: CharacterCard, item) -> None:
        if not item.unlocked:
            QToolTip.showText(QCursor.pos(), item.locked_text(), self)
            return
        if item.kind == "motion" and item.event:   # ♥125 이벤트 다시 보기(기획 12-14) — 펫이면 모션까지, 아니면 카드 옆 말풍선만
            if self.memory_handler is not None and self.memory_handler(card.character.key, None):
                return
            self.close_panels()
            self._talk(card).replay_event()
            return
        if item.kind == "motion":
            if not self._companion(card.character):
                QToolTip.showText(QCursor.pos(), "함께할 때 볼 수 있어요", self)
                return
            self.motion_requested.emit(item.motion.key)
            return
        if self.memory_handler is not None and self.memory_handler(card.character.key, item.quest):
            return
        self.close_panels()
        self._talk(card).replay(item.quest)   # 그림 3초 → 카드 옆 말풍선으로 그 뒤 대사

    # ---- 시험(제작자) ----
    def _open_test(self, card: CharacterCard, animate: bool = True) -> None:
        folder = roster.folder(card.character)
        pictures = {stage for stage, q in quests.QUESTS.get(folder, {}).items() if q.picture}
        self.test_panel.open_for(card, self._affinity_of(card.character).value, self.testing(card.character.key),
                                 pictures, self.motion_keys(card.character), self._companion(card.character), animate)

    def testing(self, key: str) -> bool:
        return key in config.load_character_test_backup()

    def arrange_test(self, key: str, stage: int, kind: str) -> None:
        """시험 맞추기 — 처음이면 지금 호감도·옷을 저장해 두고(앱을 껐다 켜도 남음) 시험 값으로."""
        from ..character import memories
        character = roster.by_key(key)
        backups = config.load_character_test_backup()
        if key not in backups:
            backups[key] = {"affinity": config.load_affinity(key), "outfit": config.load_outfit(key)}
            config.save_character(testBackup=backups)
        raw = memories.arrange(config.load_affinity(key), roster.folder(character), stage, kind, key)
        config.save_character(affinity=(key, raw))
        self._after_test(key)

    def restore_test(self, key: str) -> None:
        """시험 전으로 — 저장해 둔 호감도 dict·옷을 그대로 돌려놓고 저장본을 지움."""
        backups = config.load_character_test_backup()
        saved = backups.pop(key, None)
        if saved is None:
            return
        config.save_character(affinity=(key, saved.get("affinity") or {}), outfit=(key, saved.get("outfit") or ""),
                              testBackup=backups)
        self.outfit_changed.emit(key)
        self._after_test(key)

    def _after_test(self, key: str) -> None:
        self._talks.pop(key, None)
        self.refresh()
        self.affinity_edited.emit()
        card = next((c for c in self.cards if c.character.key == key), None)
        if card is not None and self.test_panel.card is card and self.test_panel.isVisible():
            self._open_test(card, animate=False)

    def show_test_picture(self, key: str, stage: int = 50) -> None:
        """완료 그림 바로 보기(대사·옷 없이) — 그 구간 퀘스트 그림(옷 그림이 아직 없는 퀘스트도)."""
        from .quest_talk import QuestTalk
        character = roster.by_key(key)
        quest = quests.QUESTS.get(roster.folder(character), {}).get(stage)
        if quest is None or not quest.picture:
            return
        talk = QuestTalk(_CardTalkHost(self, next(c for c in self.cards if c.character.key == key)))
        if talk.show_picture(quest) == "wait":
            self._picture = talk   # 창이 닫힐 때까지 붙잡아 둠

    def wear(self, card: CharacterCard, key: str) -> None:
        """열린 옷 누름 → 바로 갈아입기(확인 창·호감도 감소 없음). 그 캐릭터 옷만 저장 — 고른 캐릭터·적용 대기는 그대로."""
        config.save_character(outfit=(card.character.key, key))
        card.set_outfit(key)
        self.drawer.open_for(card, animate=False)   # 서랍은 '지금 옷 뺀 두 벌'로 다시
        self.outfit_changed.emit(card.character.key)
        if self.test_panel.card is card and self.test_panel.isVisible():
            self._open_test(card, animate=False)   # 모션 보기 목록을 새 옷 그림으로

    def preview(self, character: roster.Character) -> None:
        """카드 누름 → 그 캐릭터 인사만 듣기(선택은 그대로). 쓰는 중이 아니면 그 카드에 '이 캐릭터로 적용'(한 번에 하나)."""
        if character.coming_soon:   # 준비 중(시엘) — 인사·적용 없음
            return
        self._play_sample(character.pack)
        current = config.load_voice_pack()
        for card in self.cards:
            card.set_pending(card.character is character and character.pack != current)
        leaving = roster.by_pack(current)
        if leaving is not None and character.pack != current:   # 확정 전 안내(호감도 2차 '캐릭터 바꾸기')
            from ..character.affinity import _has_final
            josa = "이" if _has_final(leaving.name) else "가"
            self.pet_hint.setText(f"'이 캐릭터로 적용'을 누르면 {leaving.name}{josa} 서운해할 거예요(♥ −3).")
        if self.drawer.isVisible() and self.drawer.card is not None:   # 떠오른 카드 자리에 맞춰 서랍도
            self.drawer.open_for(self.drawer.card, animate=False)
        for panel in (self.memory, self.test_panel, self.bubble):
            if panel.isVisible() and panel.card is not None:
                panel.place(panel.card, panel.width(), panel.height(), animate=False)

    def choose(self, character: roster.Character) -> None:
        """'이 캐릭터로 적용' → 알림 목소리 팩 저장(인사는 이미 들었으므로 다시 안 틂). 떠나는 캐릭터는 −3(하루 한 번)."""
        if character.coming_soon:
            return
        leaving = roster.by_pack(config.load_voice_pack())
        if leaving is not None and leaving.pack != character.pack:
            from .character_controller import today
            affinity = Affinity.load(config.load_affinity(leaving.key), Rules.from_dict(config.load_affinity_rules()),
                                     key=leaving.key)
            affinity.leave(today())
            config.save_character(affinity=(leaving.key, affinity.to_dict()))
        config.save_voice_pack(character.pack)
        self.refresh()
        self.voice_pack_changed.emit()

    def _on_alert_voice(self, on: bool) -> None:
        """'캐릭터 목소리로 알림' — 저장 + 미리듣기 한 번(켬 = 그 캐릭터 인사, 끔 = 기본 녹음) + 실행 중 알림 재생기 갱신."""
        config.save_character(alertCharacterVoice=bool(on))
        self._play_sample(config.load_voice_pack() if on else "")
        self.alert_voice_changed.emit()

    def _play_sample(self, pack: str) -> None:
        """그 팩 인사 듣기 — 인사.mp3·인사2~5.mp3 중 있는 것 무작위(연속 같은 것 없음), 없으면 투아림 알림."""
        from .notifier import SoundNotifier, greeting_path

        sample = greeting_path(pack)
        if not sample.exists():
            return
        if self._preview is None:
            self._preview = SoundNotifier({})
        self._preview.set_sounds({"preview": sample})
        self._preview.play("preview")

    def hideEvent(self, event) -> None:  # noqa: N802
        """탭을 떠나면 적용 대기는 풀림."""
        for card in self.cards:
            card.set_pending(False)
        self.close_panels()
        for card in self.cards:
            card.show_menu(False)
        self._menu_card = None
        self._mark_timer.stop()
        super().hideEvent(event)

    def _on_pet(self, on: bool) -> None:
        config.save_character(pet=bool(on))
        self.pet_toggled.emit(bool(on))


class _CardTalkHost:
    """카드 옆 말풍선으로 하는 퀘스트 대화(함께하지 않는 캐릭터·펫 꺼짐 — 8-2절 부탁). 호감도는 config에서 읽고 바로 저장."""

    def __init__(self, tab: CharacterTab, card: CharacterCard) -> None:
        self.tab, self.card = tab, card
        self.key = card.character.key
        self._affinity = tab._affinity_of(card.character)
        self._picker = None

    def talk_affinity(self):
        return self._affinity

    def talk_picker(self):
        if self._picker is None:
            from ..character.lines import Picker, read
            self._picker = Picker(read(paths.resource_dir() / "characters" / roster.folder(self.card.character) / "lines.json"))
        return self._picker

    def talk_folder(self) -> str:
        return roster.folder(self.card.character)

    def talk_name(self) -> str:
        return self.card.character.name

    def talk_save(self) -> None:
        config.save_character(affinity=(self.key, self._affinity.to_dict()))
        self.tab.refresh()
        self.tab.affinity_edited.emit()

    def talk_say(self, line, more: bool, note: str) -> None:
        self.tab.close_panels() if self.tab.open_panel() not in (None, "ask") else None
        self.tab.bubble.show_line(self.card, line.text if not isinstance(line, str) else line, more, note)
        self.card.set_menu_active("ask")

    def talk_wear(self, key: str) -> None:
        config.save_character(outfit=(self.key, key))
        self.card.set_outfit(key)
        self.tab.outfit_changed.emit(self.key)

    def talk_claimed(self, _stage: int) -> None:
        pass

    def talk_motion(self, _stage: int) -> None:
        pass

    def talk_event_motion(self, _stage: int) -> None:
        pass   # 카드 옆 말풍선 — 모션 없이 말풍선만

    def talk_refresh(self) -> None:
        self.tab.refresh()
