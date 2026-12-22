"""미니게임 탭(제작자 전용, docs/minigame-spec.md 4절) — 2단 탭마다 게임 하나: 판 견본·난이도·이어서 풀기·규칙.

여기서는 고르기만 하고, 실제로 푸는 곳은 게임 위 창(`minigame_play.MinigamePlay.open`)이다.
"""
from __future__ import annotations

from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget

from ..minigame.common import EASY, LEVELS, NORMAL, clock
from ..minigame.games import GAMES, TITLE, preview_state
from .minigame_boards import BoardView
from .widgets import FeatureHeader, hint_label, section_label

PREVIEW = 300


class GamePage(QWidget):
    def __init__(self, game, play) -> None:
        super().__init__()
        self._game, self._play = game, play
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


class MinigameTab(QTabWidget):
    def __init__(self, play) -> None:
        super().__init__()
        self.setObjectName("minigameTabs")
        self.pages = {key: GamePage(game, play) for key, game in GAMES.items()}
        for key, page in self.pages.items():
            scroll = QScrollArea()   # 낮은 창에서 견본이 잘리지 않게(다른 2단 탭과 같음)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidget(page)
            self.addTab(scroll, GAMES[key].name)
        play.changed.connect(self.refresh)

    def refresh(self) -> None:
        for page in self.pages.values():
            page.refresh()


__all__ = ["MinigameTab", "TITLE"]
