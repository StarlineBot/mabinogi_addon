"""미니게임 탭(docs/minigame-spec.md 4절) — 2단 탭마다 게임 하나: 판 견본·난이도·이어서 풀기·규칙.

여기서는 고르기만 하고, 실제로 푸는 곳은 게임 위 창(`minigame_play.MinigamePlay.open`)이다.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget

from ..minigame.common import EASY, LEVELS, NORMAL, clock
from ..minigame.games import GAMES, TITLE, preview_state
from ..minigame.light import LIGHT, H, W
from ..minigame.plays import text as plays_text
from .minigame_boards import BoardView
from .minigame_light import preview_pixmap
from .widgets import FeatureHeader, hint_label, section_label

PREVIEW = 300


class GamePage(QWidget):
    def __init__(self, game, play, request=None) -> None:
        super().__init__()
        self._game, self._play, self._request = game, play, request
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)
        root.addWidget(FeatureHeader(game.name, game.about))
        body = QHBoxLayout()
        body.setSpacing(24)
        root.addLayout(body)
        root.addStretch(1)
        self.preview = BoardView()
        self.preview.setFixedSize(PREVIEW, PREVIEW)
        self.preview.show_board(game.key, game.preview, preview_state(game))
        body.addWidget(self.preview)
        right = QVBoxLayout()
        right.setSpacing(8)
        body.addLayout(right, 1)
        right.addWidget(section_label("난이도"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        self.levels, self.notes = [], []
        for i, name in enumerate(LEVELS):
            button, note = QPushButton(name), hint_label("")
            button.setMinimumWidth(84)
            button.clicked.connect(lambda _=False, i=i: play.open(game.key, i))
            grid.addWidget(button, i, 0)
            grid.addWidget(note, i, 1)
            self.levels.append(button)
            self.notes.append(note)
        right.addLayout(grid)
        right.addSpacing(8)
        self.resume, self.resume_note = QPushButton("이어서 풀기"), hint_label("")
        self.resume.clicked.connect(lambda _=False: play.open(game.key))
        self.rule = QPushButton("규칙 · 연습 다시 하기")
        self.rule.clicked.connect(lambda _=False: play.open_rule(game.key))
        line = QHBoxLayout()
        line.setSpacing(12)
        line.addWidget(self.resume)
        line.addWidget(self.resume_note, 1)
        right.addLayout(line)
        rule_line = QHBoxLayout()
        rule_line.addWidget(self.rule)
        rule_line.addStretch(1)
        right.addLayout(rule_line)
        self.plays = hint_label("")
        right.addWidget(self.plays)
        self.ask, self.ask_note = ask_row(right, request, game.key)
        right.addStretch(1)
        self.refresh()

    def refresh(self) -> None:
        key, store = self._game.key, self._play.store
        for i, (button, note) in enumerate(zip(self.levels, self.notes)):
            locked, best = i == NORMAL and not store.opened(key), store.best(key, i)
            button.setEnabled(not locked)
            note.setText(f"{self._game.sizes[i]} · " + (f"{LEVELS[EASY]}을 한 판 풀면 열려요" if locked
                         else f"가장 빠른 기록 {clock(best)}" if best else "아직 풀지 않았어요"))
        saved = store.saved(key)
        self.resume.setVisible(saved is not None)
        self.resume_note.setVisible(saved is not None)
        if saved is not None:
            self.resume_note.setText(f"{LEVELS[saved['level']]} · {clock(saved['time'])}까지 풀었어요")
        show_plays(self)
        show_ready(self)


def ask_row(right: QVBoxLayout, request, key: str) -> tuple:
    """'동행의 부탁' 줄 — 실제처럼 띄워 보기(15-2절, 제작자만 보임 — `MinigameTab.set_creator`). 부탁을 안 쓰는 화면이면 (None, None)."""
    if request is None:
        return None, None
    box = QWidget()
    box.hide()
    right.addWidget(box)
    right = QVBoxLayout(box)
    right.setContentsMargins(0, 8, 0, 0)
    right.setSpacing(8)
    right.addWidget(section_label("동행의 부탁"))
    ask, note = QPushButton("동행 부탁으로 해 보기"), hint_label("")
    ask.clicked.connect(lambda _=False: request.start(key))
    line = QHBoxLayout()
    line.setSpacing(12)
    line.addWidget(ask)
    line.addWidget(note, 1)
    right.addLayout(line)
    return ask, note


def show_plays(page) -> None:
    """얼마나 했는지 한 줄(15-4절) — 한 번도 안 했으면 없음."""
    said = plays_text(page._game.key)
    page.plays.setText(said)
    page.plays.setVisible(bool(said))


def show_ready(page) -> None:
    if page.ask is not None:
        ready = page._request.available()
        page.ask.setEnabled(ready)
        page.ask_note.setText("동행 머리 위에 !가 떠요. 누르면 부탁해요." if ready else "동행을 화면에 꺼내면 해 볼 수 있어요")


class LightPage(QWidget):
    """가벼운 게임 한 장(15절) — GamePage와 같은 배치. 난이도·규칙·이어서 풀기가 없는 게임이라 '하기'와 부탁만."""

    def __init__(self, game, play, request=None) -> None:
        super().__init__()
        self._game, self._request = game, request
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)
        root.addWidget(FeatureHeader(game.name, game.about))
        body = QHBoxLayout()
        body.setSpacing(24)
        root.addLayout(body)
        root.addStretch(1)
        self.preview = QLabel()
        self.preview.setFixedSize(PREVIEW, round(PREVIEW * H / W))
        body.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
        right = QVBoxLayout()
        right.setSpacing(8)
        body.addLayout(right, 1)
        right.addWidget(section_label("하기"))
        self.start = QPushButton("시작")
        self.start.setMinimumWidth(84)
        self.start.clicked.connect(lambda _=False: play.open(game.key))
        line = QHBoxLayout()
        line.setSpacing(12)
        line.addWidget(self.start)
        line.addWidget(hint_label(game.length), 1)
        right.addLayout(line)
        self.plays = hint_label("")
        right.addWidget(self.plays)
        self.ask, self.ask_note = ask_row(right, request, game.key)
        right.addStretch(1)
        self.refresh()

    def showEvent(self, event) -> None:  # noqa: N802
        """견본은 지금 동행으로 — 탭을 볼 때 그림(동행·옷이 바뀌었을 수 있음)."""
        self.preview.setPixmap(preview_pixmap(self._game.key, PREVIEW, self.devicePixelRatioF()))
        super().showEvent(event)

    def refresh(self) -> None:
        show_plays(self)
        show_ready(self)


class MinigameTab(QTabWidget):
    def __init__(self, play, request=None) -> None:
        super().__init__()
        self.setObjectName("minigameTabs")
        self.pages = {key: GamePage(game, play, request) for key, game in GAMES.items()}
        self.pages |= {key: LightPage(game, play, request) for key, game in LIGHT.items()}
        for page in self.pages.values():
            scroll = QScrollArea()   # 낮은 창에서 견본이 잘리지 않게(다른 2단 탭과 같음)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidget(page)
            self.addTab(scroll, page._game.name)
        play.changed.connect(self.refresh)
        if request is not None:
            request.changed.connect(self.refresh)

    def set_creator(self, on: bool) -> None:
        """시험 버튼(동행 부탁으로 해 보기)은 제작자만."""
        for page in self.pages.values():
            if page.ask is not None:
                page.ask.parentWidget().setVisible(bool(on))

    def refresh(self) -> None:
        for page in self.pages.values():
            page.refresh()


__all__ = ["MinigameTab", "TITLE"]
