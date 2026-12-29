"""가벼운 미니게임 창(docs/minigame-spec.md 15절) — 쏟은 것 담기·짝 맞추기·비눗방울 터뜨리기. 규칙은 `minigame/light.py`, 모습은 시험판 그대로.

기준 화면: 퍼즐 창(`minigame_play`, 게임 위 놀이 창 `play_window.PlayWindow`) — 판 크기·색·버튼·✕·건너뛰기·완료 때 동행 기쁨이 같다.
다른 점: 계속 움직이는 화면이라 타이머로 다시 그리고(보일 때만, 짝 맞추기는 뒤집는 동안만), 규칙 한 줄이라 규칙 카드·연습·난이도·기록이 없다.
여는 길은 퍼즐과 같은 `MinigamePlay.open / open_request` — 거기서 이 창으로 넘긴다.
"""
from __future__ import annotations

import logging
import math
import random
import time
from functools import lru_cache

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from .. import paths
from ..character import roster
from ..minigame import seats
from ..minigame.light import BASKET_Y, GROUND, ITEMS, LIGHT, POPUP, RULES, STAND, H, W
from ..minigame.plays import Tally
from .companion_joy import current, fit, joy_state
from .minigame_boards import draw_face, ring_color
from .minigame_style import button, dress, label
from .play_window import PlayWindow

_log = logging.getLogger(__name__)
FRAME_MS = 25
STEP_MAX = .05           # 화면이 잠깐 멈췄다 이어져도 한 번에 이만큼만 진행
BASKET = .75
CARD_W, CARD_H, CARD_GAP = 97, 110, 10
CARD_TOP = 14
# 바구니에 쌓이는 자리(아래 → 위)와 기울기
SPOTS = ((0, -3), (-24, -1), (23, -2), (-12, -8), (12, -9), (-34, -7), (34, -8), (0, -17), (-22, -17), (22, -18), (-10, -26), (11, -27), (0, -35))
TILTS = (-23, 17, 30, -35, 8, -12, 25, -30, 38, -6, 20, -28, 12)


@lru_cache(maxsize=16)
def art(name: str) -> QPixmap:
    return QPixmap(str(paths.resource_dir() / "minigame" / "light" / f"{name}.png"))


@lru_cache(maxsize=512)
def _bubble(color: str, r: int, dpr: float) -> QPixmap:
    """방울 하나 — 크기·색마다 한 번만 그려 두고 옮겨 찍음(매 장 그리면 방울 수만큼 느려짐)."""
    size = r * 2 + 4
    pix = QPixmap(round(size * dpr), round(size * dpr))
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(size / 2, size / 2)
    fill = QRadialGradient(QPointF(0, 0), r, QPointF(-r * .3, -r * .35))
    for at, value, alpha in ((0, "#ffffff", 0x55), (.7, color, 0x2e), (1, color, 0xb0)):
        c = QColor(value)
        c.setAlpha(alpha)
        fill.setColorAt(at, c)
    p.setBrush(fill)
    p.setPen(QPen(QColor(color), 1.6))
    p.drawEllipse(QPointF(0, 0), r, r)
    p.setPen(QPen(QColor(255, 255, 255, 204), max(2.0, r * .09), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawArc(QRectF(-r * .72, -r * .72, r * 1.44, r * 1.44), round(math.degrees(-4.5) * 16), round(math.degrees(.9) * 16))
    p.end()
    return pix


@lru_cache(maxsize=4)
def _ground(dpr: float) -> QPixmap:
    """밤 언덕 배경 — 배율마다 한 번만 그림."""
    pix = QPixmap(round(W * dpr), round(H * dpr))
    pix.setDevicePixelRatio(dpr)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    sky = QLinearGradient(0, 0, 0, H)
    for at, c in ((0, "#1f2a44"), (.75, "#4a5f7d"), (1, "#64788f")):
        sky.setColorAt(at, QColor(c))
    p.fillRect(QRectF(0, 0, W, H), sky)
    for y, high, wave, shift, c in ((GROUND - 105, 46, .006, 0, "#34506a"), (GROUND - 60, 26, .011, 2, "#2b4a4c")):
        p.setBrush(QColor(c))
        line = [QPointF(x, y + math.sin(x * wave + shift) * high) for x in range(0, W + 21, 20)]
        p.drawPolygon(QPolygonF([QPointF(0, H), *line, QPointF(W + 20, H)]))
    p.fillRect(QRectF(0, GROUND - 12, W, H), QColor("#24403a"))
    p.fillRect(QRectF(0, GROUND - 12, W, 5), QColor("#2f5247"))
    p.end()
    return pix


@lru_cache(maxsize=1)
def _clover() -> QPainterPath:
    leaf = QPainterPath(QPointF(0, -2))
    leaf.cubicTo(-20, -12, -17, -32, 0, -24)
    leaf.cubicTo(17, -32, 20, -12, 0, -2)
    return leaf


def _text(p: QPainter, rect: QRectF, text: str, px: int, color: str, bold=True, align=Qt.AlignmentFlag.AlignCenter) -> None:
    font = p.font()
    font.setPixelSize(px)
    font.setBold(bold)
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(rect, align, text)


class Companion:
    """놀이판에 서는 지금 동행 — 화면 크기로 줄인 장을 들고 있다가 창을 닫으면 버림."""

    def __init__(self) -> None:
        self.character, self.profile, self._frames = current()
        self.folder = roster.folder(self.character)
        self.item = ITEMS.get(self.folder, ITEMS["아리아"])
        self.item_art = self.folder if self.folder in ITEMS else "아리아"
        self.joy = joy_state(self.profile, self._frames)
        self._small: dict = {}
        self._front: float | None = None

    def image(self, name: str, dpr: float):
        if (name, dpr) not in self._small:
            self._small[name, dpr] = fit(self._frames, name, STAND, dpr)
        return self._small[name, dpr]

    def draw(self, p: QPainter, name: str, x: float, flip: float = 1.0) -> None:
        got = self.image(name, p.device().devicePixelRatioF())
        if got is None:
            return
        image, rect = got
        p.save()
        p.translate(x, GROUND)
        p.scale(flip, 1)
        p.drawImage(rect, image)
        p.restore()

    def walk(self, phase: float) -> str:
        names = self.profile.anims["walk"][0]
        return names[int(phase * len(names)) % len(names)]

    def front(self) -> float:
        """걷는 몸 앞쪽 끝(허리 높이) — 바구니를 안는 자리. 발 가운데에서 오른쪽으로 몇 px."""
        if self._front is None:
            self._front = 30.0
            got = self.image(self.walk(0), 1.0)
            if got is not None:
                image, rect = got
                y = min(image.height() - 1, max(0, round(-STAND * .32 - rect.top())))
                row = [x for x in range(image.width()) if image.pixelColor(x, y).alpha() > 40]
                self._front = rect.left() + row[-1] if row else 30.0
        return self._front

    def pose(self, t: float) -> str:
        """끝난 뒤 — 기쁨 한 번(아리아 등 joy가 없으면 되풀이), 그다음 서 있기. t < 0이면 서 있는 첫 장."""
        stand = self.profile.anims["stand"]
        if t < 0:
            return stand[0][0]
        names, times = self.profile.anims[self.joy][:2]
        if self.joy == "joy" and t >= sum(times):
            t, (names, times) = t - sum(times), stand[:2]
        t %= max(.001, sum(times))
        for name, seconds in zip(names, times):
            t -= seconds
            if t < 0:
                return name
        return names[-1]


def draw_item(p: QPainter, name: str, x: float, y: float, angle: float, scale: float = 1.0) -> None:
    p.save()
    p.translate(x, y)
    p.rotate(angle)
    pix = art(name)
    p.drawPixmap(QRectF(-24 * scale, -24 * scale, 48 * scale, 48 * scale), pix, QRectF(pix.rect()))
    p.restore()


@lru_cache(maxsize=32)
def _basket(item: str, n: int, dpr: float) -> QPixmap:
    """n개 담긴 바구니 — 뒤 → 물건 → 앞 순서로 한 번만 겹쳐 둠."""
    size = round(130 * BASKET)
    pix = QPixmap(round(size * dpr), round(size * dpr))
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.translate(size / 2, size / 2)
    p.scale(BASKET, BASKET)
    box = QRectF(-65, -65, 130, 130)
    p.drawPixmap(box, art("basket_back"), QRectF(art("basket_back").rect()))
    for (dx, dy), tilt in list(zip(SPOTS, TILTS))[:n]:
        draw_item(p, item, dx, dy, tilt)
    p.drawPixmap(box, art("basket_front"), QRectF(art("basket_front").rect()))
    p.end()
    return pix


def draw_basket(p: QPainter, item: str, n: int, x: float, y: float) -> None:
    pix = _basket(item, n, p.device().devicePixelRatioF())
    half = pix.deviceIndependentSize().width() / 2
    p.drawPixmap(QPointF(x - half, y - half), pix)


def _shadow(p: QPainter, x: float, w: float) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 0x44))
    p.drawEllipse(QPointF(x, GROUND + 1), w, 7)


def card_rect(i: int) -> QRectF:
    left = (W - 4 * CARD_W - 3 * CARD_GAP) / 2
    return QRectF(left + i % 4 * (CARD_W + CARD_GAP), CARD_TOP + i // 4 * (CARD_H + CARD_GAP), CARD_W, CARD_H)


def _draw_card(p: QPainter, card, rect: QRectF) -> None:
    half = card.turn < .5
    up = card.up != half   # 앞 절반은 뒤집기 전 면
    wide = abs(1 - card.turn * 2)
    p.save()
    p.translate(rect.center())
    p.scale(max(.02, wide), 1)
    box = QRectF(-CARD_W / 2, -CARD_H / 2, CARD_W, CARD_H)
    if card.found >= 0:   # 찾은 짝은 0.42초 뒤 흐려짐
        p.setOpacity(1 - .58 * min(1.0, max(0.0, (card.found - .42) / .3)))
    p.setPen(Qt.PenStyle.NoPen)
    shape = QPainterPath()
    shape.addRoundedRect(box, 10, 10)
    if not up:
        p.fillPath(shape, QColor("#1b6a5c"))
        p.setPen(QPen(QColor("#8fdccc"), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box.adjusted(6, 6, -6, -6), 7, 7)
        for _ in range(4):
            p.fillPath(_clover(), QColor("#8fdccc"))
            p.rotate(90)
    else:
        p.fillPath(shape, QColor("#f4efe6"))
        p.setClipRect(QRectF(box.left(), box.top(), CARD_W, CARD_H * .34))
        p.fillPath(shape, QColor("#3A0729" if card.who == "Starline" else seats.color(card.who)))
        p.setClipping(False)
        size = CARD_W * .68
        draw_face(p, QRectF(-size / 2, box.top() + 13, size, size), card.who, ring_color(card.who), 3)
        _text(p, QRectF(box.left(), box.bottom() - 26, CARD_W, 20), card.who, 13, "#26221c")
    p.restore()


def draw_scene(p: QPainter, key: str, rules, companion: Companion | None, end: float = -1.0) -> None:
    """놀이판 한 장(W×H). end = 끝난 뒤 지난 시간(-1 = 하는 중)."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    dpr = p.device().devicePixelRatioF()
    p.drawPixmap(0, 0, _ground(dpr))
    item = companion.item_art if companion is not None else "아리아"
    if end >= 0:
        x = W / 2 - (44 if key == "catch" else 0)
        _shadow(p, x, 62)
        if companion is not None:
            companion.draw(p, companion.pose(end), x)
        if key == "catch":
            draw_basket(p, item, rules.pile(), x + 138, GROUND - 38)
        return
    if key == "pairs":
        p.fillRect(QRectF(0, 0, W, H), QColor(16, 21, 28, 0xb0))
        for i, card in enumerate(rules.cards):
            _draw_card(p, card, card_rect(i))
        return
    if key == "catch":
        body = rules.x - rules.facing * ((companion.front() if companion is not None else 30) + 16)
        _shadow(p, body, 56)
        if companion is not None:
            flip = rules.facing if abs(rules.facing) >= .08 else .08
            companion.draw(p, companion.walk(rules.phase) if rules.phase else companion.walk(0), body, flip)
        bob = math.sin(rules.phase * 4 * math.pi) * 1.5 if rules.phase else 0
        draw_basket(p, item, rules.pile(), rules.x, BASKET_Y + bob)
        for i in rules.items:
            p.setOpacity(max(0.0, 1 - i.rest / rules.REST))
            draw_item(p, item, i.x, i.y, i.angle, 1.05)
        p.setOpacity(1)
    else:
        _shadow(p, W / 2, 62)
        if companion is not None:
            companion.draw(p, companion.pose(-1), W / 2)
        for b in rules.bubbles:
            p.setOpacity(b.alpha)
            r = round(b.r)
            p.drawPixmap(QPointF(b.x - r - 2, b.y - r - 2), _bubble(b.color, r, dpr))
        p.setOpacity(1)
    for f in rules.popups:
        p.setOpacity(max(0.0, 1 - f.t / POPUP))
        if f.r:
            p.setPen(QPen(QColor(f.color), 2.5))
            for a in range(8):
                way = QPointF(math.cos(a * math.pi / 4), math.sin(a * math.pi / 4))
                near = f.r * (.8 + f.t)
                p.drawLine(QPointF(f.x, f.y) + way * near, QPointF(f.x, f.y) + way * (near + 7))
        else:
            _text(p, QRectF(f.x - 40, f.y - f.t * 46 - 22, 80, 26), "+1", 20, "#ffffff")
    p.setOpacity(1)


def preview_pixmap(key: str, width: int, dpr: float) -> QPixmap:
    """탭 견본 — 조금 하고 난 모습 한 장."""
    rules = RULES[key](random.Random(5))
    if key == "pairs":
        rules = RULES[key](random.Random(5), tuple(ITEMS)[:8])   # 견본에 쓰는 얼굴이 늘 있게(판은 매번 여덟 명 무작위)
        cards = rules.cards
        for who in ("시엘", "레나"):
            for i, card in enumerate(cards):
                if card.who == who:
                    rules.press(i)
        rules.press(next(i for i, card in enumerate(cards) if card.who == "아리아"))
        for _ in range(40):
            rules.step(.05)
    else:
        for _ in range(170):
            if key == "catch" and rules.items:
                rules.point(max(rules.items, key=lambda i: i.y).x)
            rules.step(.05)
    try:
        companion = Companion()
    except Exception:  # noqa: BLE001 — 그림이 없어도 견본은 나옴
        _log.warning("동행 그림 읽기 실패", exc_info=True)
        companion = None
    scale = width / W * dpr
    full = QPixmap(W * 2, H * 2)
    full.setDevicePixelRatio(2)
    p = QPainter(full)
    draw_scene(p, key, rules, companion)
    p.end()
    small = full.scaled(round(W * scale), round(H * scale), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    small.setDevicePixelRatio(dpr)
    return small


class LightView(QWidget):
    """놀이판 — 그리기와 마우스만. 진행은 LightPlay가 한다."""

    def __init__(self, play: "LightPlay") -> None:
        super().__init__()
        self._play = play
        self.setFixedSize(W, H)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def showEvent(self, event) -> None:  # noqa: N802
        self._play.resume()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._play.pause()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._play.rules is not None:
            draw_scene(QPainter(self), self._play.key, self._play.rules, self._play.companion, self._play.end)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        event.accept()
        if event.button() == Qt.MouseButton.LeftButton:
            self._play.press(event.position())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        event.accept()
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._play.rub(event.position())


class _TimeBar(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(150, 8)
        self.left = 1.0

    def set(self, left: float) -> None:
        if round(left * self.width()) != round(self.left * self.width()):
            self.update()
        self.left = left

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2b313b"))
        p.drawRoundedRect(self.rect(), 4, 4)
        p.setBrush(QColor("#00c8a0"))
        p.drawRoundedRect(QRectF(0, 0, self.width() * self.left, 8), 4, 4)


class LightPanel(QFrame):
    def __init__(self, play: "LightPlay") -> None:
        super().__init__()
        dress(self)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 10, 18, 16)
        root.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title, self.tip = label(role="title"), label(role="muted")
        self.score, self.bar = label(role="head"), _TimeBar()
        self.request_skip = button("건너뛰기", play.close, "slim")   # 동행의 부탁으로 열었을 때만
        self.close_btn = button("✕", play.close, "close")
        self.close_btn.setFixedWidth(38)
        self.close_btn.setAccessibleName("닫기")
        for w in (self.title, self.tip):
            head.addWidget(w)
        head.addStretch(1)
        for w in (self.score, self.bar, self.request_skip, self.close_btn):
            head.addWidget(w)
        root.addLayout(head)
        self.view = LightView(play)
        root.addWidget(self.view)
        self.result = QFrame(self.view)   # 끝나면 동행 머리 위에
        self.result.setProperty("role", "card")
        lay = QVBoxLayout(self.result)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(12)
        self.message = label(role="title")
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.again_btn, self.done_btn = button("한 판 더", play.again, "go"), button("닫기", play.close, "go")   # 부탁은 한 판이면 끝
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.again_btn)
        row.addWidget(self.done_btn)
        row.addStretch(1)
        lay.addWidget(self.message)
        lay.addLayout(row)
        self.result.hide()

    def show_result(self, text: str) -> None:
        self.message.setText(text)
        self.result.adjustSize()
        self.result.move((W - self.result.width()) // 2, 56)
        self.result.show()


class LightPlay(QObject):
    finished = Signal(str, bool)   # 창이 닫힘 (게임, 끝까지 했는지)

    def __init__(self, *, front, game_area, home_area, parent=None, clock_fn=time.monotonic, seed=None) -> None:
        super().__init__(parent)
        self._front, self._game_area, self._home_area = front, game_area, home_area
        self._clock, self._seed = clock_fn, seed
        self.window: PlayWindow | None = None
        self.panel: LightPanel | None = None
        self.key, self.rules, self.companion = "", None, None
        self.end = -1.0          # 끝난 뒤 지난 시간(-1 = 하는 중)
        self.requested, self._solved = False, False
        self._last: float | None = None
        self._tally: Tally | None = None   # 얼마나 했는지(15-4절)
        self._seen: float | None = None    # 보이는 채 지난번에 시간을 잰 때
        self.timer = QTimer(self)
        self.timer.setInterval(FRAME_MS)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.frame)

    # ---- 여닫기 ----
    def open(self, key: str, cover=None, trial: bool = False) -> None:
        """게임 위에 띄움. cover = 동행의 부탁으로 열 때 게임 창이 없으면 덮을 모니터. trial = 제작자 시험(안 셈)."""
        self.close()
        if self.window is None:
            self.panel = LightPanel(self)
            self.window = PlayWindow(self.panel, front=self._front, game_area=self._game_area, home_area=self._home_area)
            self.window.ticked.connect(self._measure)
        self._tally, self._seen = Tally(key, asked=cover is not None, counted=not trial), None
        try:
            self.companion = Companion()
        except Exception:  # noqa: BLE001 — 그림이 없어도 놀이는 됨
            _log.warning("동행 그림 읽기 실패", exc_info=True)
            self.companion = None
        self.key, self._solved, self.requested, self.window.cover = key, False, cover is not None, cover
        p, game = self.panel, LIGHT[key]
        p.title.setText(game.name)
        p.tip.setText(game.tip)
        p.again_btn.setVisible(not self.requested)
        p.done_btn.setVisible(self.requested)
        self.again()
        self.window.open()

    def _measure(self, visible: bool) -> None:
        """한 시간 — 판이 보이고 끝나기 전까지. 짝 맞추기는 누를 때까지 그림 타이머가 쉬므로 창의 0.25초 확인으로 잰다."""
        now = self._clock()
        before, self._seen = self._seen, now if visible else None
        if visible and before is not None and self.rules is not None and self.end < 0:
            self._tally.play(max(0.0, min(2.0, now - before)))   # PC가 잠들었다 깨어난 시간은 안 셈

    def again(self) -> None:
        self._tally.start()
        self.rules, self.end, self._last = RULES[self.key](random.Random(self._seed)), -1.0, None
        p = self.panel
        p.result.hide()
        p.request_skip.setVisible(self.requested)
        p.bar.setVisible(self.rules.left is not None)
        p.view.setCursor(Qt.CursorShape.BlankCursor if self.key == "catch" else Qt.CursorShape.PointingHandCursor)
        self._draw()
        self.resume()

    def close(self) -> None:
        if self.rules is None:
            return
        self.timer.stop()
        self._measure(self.window.isVisible())
        self._tally.write()
        key, solved, self.rules, self.companion = self.key, self._solved, None, None
        self.requested, self.window.cover = False, None
        self.window.dismiss()
        self.finished.emit(key, solved)

    def shutdown(self) -> None:
        self.close()
        if self.window is not None:
            self.window.close()
            self.window.deleteLater()
            self.window = self.panel = None

    # ---- 진행 ----
    def resume(self) -> None:
        """보이고 움직일 것이 있을 때만 타이머를 돌림."""
        if self.rules is not None and self.panel.view.isVisible() and not self.timer.isActive():
            self._last = self._clock()
            self.timer.start()

    def pause(self) -> None:
        self.timer.stop()

    def pointer(self) -> float:
        """마우스 가로 자리(놀이판 기준) — 판 밖으로 나가도 따라가게 커서 위치를 읽음."""
        return self.panel.view.mapFromGlobal(QCursor.pos()).x()

    def frame(self) -> None:
        now = self._clock()
        d = min(STEP_MAX, max(0.0, now - (self._last if self._last is not None else now)))
        self._last = now
        if self.end >= 0:
            self.end += d
        else:
            if self.key == "catch":
                self.rules.point(self.pointer())
            self.rules.step(d)
            if self.rules.done:
                self._finish()
        self._draw()
        if self.key == "pairs" and self.end < 0 and not self.rules.moving:
            self.timer.stop()   # 누를 때까지 그릴 것이 없음

    def _finish(self) -> None:
        self._measure(self.window.isVisible())
        self._tally.done()
        self._tally.write()
        self._solved, self.end = True, 0.0
        p = self.panel
        p.request_skip.hide()
        p.bar.hide()
        p.view.unsetCursor()
        p.show_result(self.rules.result(self._item()))

    def _item(self) -> str:
        return self.companion.item if self.companion is not None else ITEMS["아리아"]

    def _draw(self) -> None:
        p = self.panel
        p.score.setText(self.rules.score(self._item()))
        if self.rules.left is not None:
            p.bar.set(self.rules.left)
        p.view.update()

    # ---- 누르기 ----
    def press(self, pos: QPointF) -> None:
        if self.rules is None or self.end >= 0:
            return
        if self.key == "pairs":
            i = next((i for i in range(len(self.rules.cards)) if card_rect(i).contains(pos)), None)
            if i is not None and self.rules.press(i):
                self._draw()
                self.resume()
        else:
            self.rub(pos)

    def rub(self, pos: QPointF) -> None:
        if self.rules is not None and self.key == "pop" and self.end < 0 and self.rules.press(pos.x(), pos.y()):
            self._draw()


__all__ = ["LightPlay", "LightPanel", "draw_scene", "Companion"]
