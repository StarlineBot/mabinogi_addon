"""미니게임을 동행이 부탁함(docs/minigame-spec.md 15-1~15-3절).

- 저절로(15-3절): 하루 한 번, 조건(minigame/daily.py)이 맞으면 머리 위 !만 뜬다. 그날 상태를 저장하고, 끝까지 도와주면 호감도.
- 시험(15-2절, 제작자): 탭 버튼(`start`)으로 바로. 호감도·하루 한 번·센 횟수를 건드리지 않고, 저절로 뜬 !보다 먼저.
흐름은 같다: ! → 누르면 부탁 한마디 + 버튼 3개 → 도와줄게면 게임 위 창(짧은 판) → 닫히면 고마워/나머진 내가 할게.
펫 쪽은 구간 퀘스트와 같은 길을 쓴다: CharacterController가 머리 위 표시와 누름을 이 부탁에 먼저 물어보고(`request`), 0.5초마다 `tick`을 부른다.
구간 퀘스트 대화가 이어지는 중이면 그 대화가 끝난 뒤에, 저절로 뜨는 것은 퀘스트 표시(! ?)까지 빈 뒤에 뜬다.
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QRect, Signal
from PySide6.QtGui import QGuiApplication

from .. import config
from ..character.lines import Line
from ..minigame.daily import PLAY_MINUTES, REWARD, Day, Quiet
from ..minigame.requests import SAYS, say_for

_log = logging.getLogger(__name__)
JOY_SECONDS = 3.0   # 고마워 — 기쁨 그림이 있는 동행은 이만큼 웃음


class MinigameRequest(QObject):
    changed = Signal()   # 지금 부탁할 수 있는지가 바뀜(탭 버튼)

    def __init__(self, play, companion, parent=None) -> None:
        """companion = CharacterController(펫 창·지금 캐릭터·말하기)."""
        super().__init__(parent)
        self.play, self.companion = play, companion
        self.state = ""      # "" 없음 · mark !가 떠 있음(말풍선이 떠 있는 동안도) · play 게임 창이 열림
        self.trial = False   # 제작자 시험인지
        self.game = self._who = self._key = None
        self._open = False   # 부탁으로 연 게임이 아직 안 닫힘(탭에서 연 판과 가름)
        self.on = config.load_minigame_ask()
        self.day = Day.load(config.load_minigame_ask_day())
        self._quiet = Quiet()
        self._stage_due = False   # 호감도가 오른 뒤 구간 오름 말은 고마워가 끝난 다음에
        companion.request = self
        play.finished.connect(self._finished)

    def available(self) -> bool:
        return self.companion.pet_visible() and self.companion.talk_folder() in SAYS

    def start(self, key: str) -> None:
        """시험 — 이 게임을 부탁하게 함. 하던 부탁이 있으면 새 것으로 바꾼다."""
        self.cancel()
        if self.available():
            self._raise(key, trial=True)

    def set_on(self, on: bool) -> None:
        """동행 탭 '미니게임 부탁' — 끄면 떠 있던 !도 바로 사라짐(시험·이미 연 게임은 그대로)."""
        self.on = bool(on)
        if not self.on and self.state == "mark" and not self.trial:
            self.cancel()

    def end_trial(self) -> None:
        """제작자가 로그아웃 — 떠 있던 시험 !만 거둠(열어 둔 게임 창은 그대로)."""
        if self.trial and self.state == "mark":
            self.cancel()

    def cancel(self) -> None:
        """말없이 거둠 — 캐릭터 바꿈·펫 끔·날이 바뀜·종료. 저절로 뜬 !는 저장에 남아 있어 다시 띄울 수 있다."""
        playing, self.state = self.state == "play", ""
        if playing:
            self.play.close()
        if self.companion.window is not None:
            self.companion.window.drop_buttons()
        self.companion.talk_refresh()

    def shutdown(self) -> None:
        self.cancel()
        self.companion.request = None

    # ---- 저절로 뜨기(15-3절) ----
    def tick(self, present: bool | None, now: float) -> None:
        """present = 보스 체력바 보임(True)·없음(False)·모름(None)."""
        calm = self._quiet.step(self.companion.game_front(), present, now)
        if self._stage_due and not self.companion.window.talking(now) and not self.companion.window.waiting():
            self._stage_due = False
            self.companion.request_stage()
        today = self.companion.today()
        if self.state == "mark" and not self.trial and self.day.on(today) != "up":
            self.cancel()   # 날이 바뀜
        if self.state or not self.on or self.day.on(today) == "done":
            return
        if self.day.on(today) == "up":   # 앱을 다시 켬·동행을 바꾸거나 다시 켬·시험이 끝남
            if self.available():
                self._raise(self.day.game)
        elif (calm and self.companion.game_minutes_today() >= PLAY_MINUTES and not self.play.busy()
              and self.companion.quest_state() is None and not self.companion.talk.busy() and self.available()):
            self.day = Day.load(config.load_minigame_ask_day())   # 그 사이 설정 동기화로 바뀌었을 수 있음(다른 PC에서 오늘 이미 함)
            if not self.day.on(today):
                self.day.rise(today)
                self._save()
                self._raise(self.day.game)

    def _raise(self, key: str, trial: bool = False) -> None:
        self.state, self.trial, self.game = "mark", trial, key
        self._who, self._key = self.companion.talk_folder(), self.companion.character.key
        self.companion.talk_refresh()

    def _end_day(self) -> None:
        if not self.trial:
            self.day.state = "done"
            self._save()

    def _save(self) -> None:
        try:
            config.save_character(minigameAskDay=self.day.to_dict())
        except OSError:
            _log.warning("미니게임 부탁 저장 실패", exc_info=True)

    # ---- CharacterController가 부름 ----
    def active(self) -> bool:
        """머리 위 표시와 누름을 이 부탁이 맡는지. 저절로 뜬 !는 구간 퀘스트·이벤트 표시가 생기면 비킨다."""
        if not self.state or self.companion.talk.busy():
            return False
        window = self.companion.window
        return (self.trial or self.state == "play" or self.companion.quest_state() is None
                or window is not None and window.asking())

    def mark(self) -> str | None:
        return "offer" if self.state == "mark" else None

    def window_replaced(self) -> None:
        """펫 창이 새로 만들어졌거나 닫힘 — 같은 동행이면(옷 갈아입기) 이어 가고, 아니면 거둔다(저절로 뜬 !는 새 동행이 잇는다)."""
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
        if key != "later":
            self._end_day()   # 건너뛰기 = 끝. 게임을 연 것도 여기서 끝으로 — 연 채 앱이 꺼져도 그날은 다시 안 뜸
        if key == "help":
            self.play.open_request(self.game, self._monitor(window), trial=self.trial)   # 탭에서 열어 둔 판이 있으면 여기서 닫힘
            self.state, self._open = "play", True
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
        if not self._open:
            return   # 탭에서 연 판
        self._open = False
        if solved and not self.trial:   # 다 풀어 놓고 앱·동행을 꺼도 오름
            self._stage_due = self.companion.request_reward(self._key, REWARD)
        if self.state != "play":
            return   # 이미 거둠 — 말은 안 함
        self.state = ""
        says = say_for(self._who, self.game)
        self.companion.request_say(Line(says.thanks, mood="happy") if solved else Line(says.closed), joy=JOY_SECONDS if solved else 0.0)
        self.companion.talk_refresh()
