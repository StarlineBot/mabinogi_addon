"""미니게임을 동행의 부탁으로 해 보기(제작자 시험, docs/minigame-spec.md 15-2절).

탭 버튼 → 동행 머리 위 ! → 누르면 부탁 한마디 + 버튼 3개 → 도와줄게면 게임 위 창(짧은 판) → 닫히면 고마워/나머진 내가 할게.
펫 쪽은 구간 퀘스트와 같은 길을 쓴다: CharacterController가 머리 위 표시와 누름을 이 부탁에 먼저 물어본다(`request`).
호감도·퀘스트 진행은 건드리지 않는다. 구간 퀘스트 대화가 이어지는 중이면 그 대화가 끝난 뒤에 !가 뜬다.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QRect, Signal
from PySide6.QtGui import QGuiApplication

from ..character.lines import Line
from ..minigame.requests import SAYS, say_for

JOY_SECONDS = 3.0   # 고마워 — 기쁨 그림이 있는 동행은 이만큼 웃음


class MinigameRequest(QObject):
    changed = Signal()   # 지금 부탁할 수 있는지가 바뀜(탭 버튼)

    def __init__(self, play, companion, parent=None) -> None:
        """companion = CharacterController(펫 창·지금 캐릭터·말하기)."""
        super().__init__(parent)
        self.play, self.companion = play, companion
        self.state = ""      # "" 없음 · mark !가 떠 있음(말풍선이 떠 있는 동안도) · play 게임 창이 열림
        self.game = self._who = None
        companion.request = self
        play.finished.connect(self._finished)

    def available(self) -> bool:
        return self.companion.pet_visible() and self.companion.talk_folder() in SAYS

    def start(self, key: str) -> None:
        """이 게임을 부탁하게 함 — 하던 시험이 있으면 새 부탁으로 바꾼다."""
        self.cancel()
        if self.available():
            self.state, self.game, self._who = "mark", key, self.companion.talk_folder()
            self.companion.talk_refresh()

    def cancel(self) -> None:
        """말없이 거둠 — 로그아웃·캐릭터 바꿈·펫 끔·종료."""
        playing, self.state = self.state == "play", ""
        if playing:
            self.play.close()
        if self.companion.window is not None:
            self.companion.window.drop_buttons()
        self.companion.talk_refresh()

    def shutdown(self) -> None:
        self.cancel()
        self.companion.request = None

    # ---- CharacterController가 부름 ----
    def active(self) -> bool:
        return bool(self.state) and not self.companion.talk.busy()

    def mark(self) -> str | None:
        return "offer" if self.state == "mark" else None

    def window_replaced(self) -> None:
        """펫 창이 새로 만들어졌거나 닫힘 — 같은 동행이면(옷 갈아입기) 이어 가고, 아니면 거둔다."""
        if self.state and (self.companion.window is None or self.companion.talk_folder() != self._who):
            self.cancel()
        self.changed.emit()

    def click(self) -> None:
        window = self.companion.window
        if self.state == "mark" and window is not None and not window.asking():
            says = say_for(self._who, self.game)
            self.companion.request_say(Line(SAYS[self._who].ask[self.game]),
                                       (("help", says.help, True), ("later", "나중에", False), ("skip", "건너뛰기", False)))

    def answer(self, key: str) -> None:
        window = self.companion.window
        if self.state != "mark" or window is None:
            return
        window.drop_buttons()
        if key == "help":
            self.state = "play"
            self.play.open_request(self.game, self._monitor(window))
        else:
            self.state = "mark" if key == "later" else ""
            says = say_for(self._who, self.game)
            self.companion.request_say(Line(says.later if key == "later" else says.closed))
        self.companion.talk_refresh()

    # ---- 안쪽 ----
    @staticmethod
    def _monitor(window) -> QRect:
        """동행이 있는 모니터 전체(게임 창이 없을 때 덮을 곳)."""
        screen = QGuiApplication.screenAt(window.geometry().center()) or window.screen() or QGuiApplication.primaryScreen()
        return screen.geometry()

    def _finished(self, _key: str, solved: bool) -> None:
        if self.state != "play":
            return   # 탭에서 연 판이거나 이미 거둠
        self.state = ""
        says = say_for(self._who, self.game)
        self.companion.request_say(Line(says.thanks, mood="happy") if solved else Line(says.closed), joy=JOY_SECONDS if solved else 0.0)
        self.companion.talk_refresh()
