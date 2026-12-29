"""구간 퀘스트 대화 — ! 받기·회색 ? 진행·노란 ? 끝내기와 여러 줄(▼) 넘기기(기획 12-03 — docs/pet-game-awareness-spec.md 8절·8-1절·8-2절).

말하는 곳(바탕화면 펫·동행 탭 카드 옆 말풍선)이 달라도 흐름은 하나 — 말하는 쪽(host)이 아래를 준다:
    talk_affinity() → Affinity | None     talk_picker() → Picker | None   talk_folder() · talk_name() → str
    talk_save()                            talk_say(line, more, note)      talk_wear(옷 key)
    talk_claimed(stage)  # 구간이 오름(펫: 모션 목록 다시 — 구간 오름 말은 이 흐름이 순서대로 함)
    talk_motion(stage)   # 구간 오름 새 모션 한 번     talk_refresh()  # 표시(! ?) 다시
    talk_event_motion(stage)  # ♥125 이벤트 가운데 그 구간 모션 한 번(말풍선 없이 — 없거나 못 하면 말풍선만)
    (두 모션 함수는 모션을 틀었거나 말 끝에 틀도록 미뤘으면 'wait' — 모션이 끝나면 host가 motion_done()을 부름)
♥125 이벤트(기획 12-14): '!' 누름 → 이벤트 말풍선 ①② → 모션 한 번 → ③④ → 구간 열림(구간 오름 말 대신). 추억 칸에서 다시 보기.
남은 것(self.queue)은 줄(Line)과 끼워 둔 일(함수 — 'wait'를 돌려주면 그림 창이 닫히거나 모션이 끝날 때까지 멈춤).
보여 주는 것(그림·구간 모션·이벤트 모션)은 끝까지 나온 뒤에 다음으로 — 기다리는 동안 누름은 아무 일 없음(사용자 12-15).
"""
from __future__ import annotations

import dataclasses

from .. import paths
from ..character import quests
from ..character.lines import EVENT_SITUATION, Line


class QuestTalk:
    def __init__(self, host) -> None:
        self.host = host
        self.queue: list = []
        self.note = ""
        self.kind: str | None = None   # 지금 대화를 연 표시 — 줄이 남은 채 말풍선이 사라지면 다시 띄움(사용자 12-29)
        self.picture = None   # 완료 그림 창(떠 있는 동안 누름은 무시)
        self.motion_wait = False   # 구간·이벤트 모션이 끝나기를 기다림(그동안 누름은 무시, 사용자 12-15)

    # ---- 상태 ----
    def busy(self) -> bool:
        return bool(self.queue) or self.picture is not None or self.motion_wait

    def waiting(self) -> bool:
        """그림·모션이 끝나기를 기다리는 중(누름은 아무 일 없음)."""
        return self.picture is not None or self.motion_wait

    def state(self) -> str | None:
        return quests.state(self.host.talk_affinity(), self.host.talk_folder())

    def quest(self):
        affinity = self.host.talk_affinity()
        return quests.of(self.host.talk_folder(), affinity.next_stage()) if affinity is not None else None

    def note_text(self) -> str:
        from .. import config
        return quests.progress_text(self.host.talk_affinity(), self.host.talk_folder(), self.host.talk_name(),
                                    voice_on=config.load_alert_character_voice())

    def reset(self) -> None:
        self.queue, self.note, self.motion_wait = [], "", False

    # ---- 누름 ----
    def click(self) -> bool:
        """! → 받기 + quest_offer · 회색 ? → quest_progress · 노란 ? → 끝내기 · 남은 줄 → 다음 줄. 퀘스트 대화를 했으면 True."""
        if self.waiting():
            return True
        if self.queue:
            self.advance()
            return True
        affinity, picker, quest, state = self.host.talk_affinity(), self.host.talk_picker(), self.quest(), self.state()
        self.kind = state
        if state == "event" and affinity is not None and picker is not None:
            self.play_event(picker)
            return True
        if affinity is None or picker is None or quest is None or state is None:
            return False
        if state == "offer":
            affinity.take()
            self.host.talk_save()
            self.start(picker.quest("quest_offer", quest.stage), self.note_text())
        elif state == "progress":
            self.start(picker.quest("quest_progress", quest.stage), self.note_text())
        else:
            self.claim(quest, picker)
        return True

    def claim(self, quest, picker) -> None:
        """노란 ? — 고마워(여러 줄) → (옷·그림) → 구간 오름 대사 → 새 모션. 그림이 있는 퀘스트는 남은 대사가 구간 오름 말을 대신함."""
        thanks = picker.quest("quest_thanks", quest.stage)
        if not self.host.talk_affinity().claim(quest.goals):
            return
        self.host.talk_claimed(quest.stage)
        self.host.talk_save()
        items: list = self._lines(thanks)
        if quest.outfit or quest.picture:
            items.insert(min(quest.reveal_after, len(items)), lambda q=quest: self.reveal(q))
        if not quest.picture:
            up = picker.stage_up(quest.stage)
            if up is not None:
                items.append(up)
        items.append(lambda stage=quest.stage: self._motion(self.host.talk_motion, stage))
        self.queue, self.note = items, ""
        self.advance()

    def replay(self, quest) -> bool:
        """추억(8-2절): 완료 그림 3초 + 그림 뒤 대사 다시(옷·호감도는 그대로)."""
        picker = self.host.talk_picker()
        thanks = picker.quest("quest_thanks", quest.stage) if picker is not None else None
        if not quest.picture or self.picture is not None:
            return False
        rest = self._lines(thanks)[quest.reveal_after:]
        self.queue, self.note, self.kind = [lambda q=quest: self.show_picture(q), *rest], "", "done"
        self.advance()
        return True

    # ---- ♥125 이벤트(기획 12-14) ----
    def play_event(self, picker, replay: bool = False) -> bool:
        """이벤트 말풍선 ①② → 모션 한 번 → ③④ → (replay가 아니면) 구간 열림·봄 표시. 했으면 True."""
        affinity = self.host.talk_affinity()
        stage = getattr(affinity, "event", None)
        if stage is None or picker is None or self.picture is not None:
            return False
        items: list = self._lines(picker.quest(EVENT_SITUATION, stage))
        items.insert(min(2, len(items)), lambda s=stage: self._motion(self.host.talk_event_motion, s))
        if not replay:
            items.append(self._finish_event)
        self.queue, self.note, self.kind = items, "", "event"
        self.advance()
        return True

    def replay_event(self) -> bool:
        """추억 칸 — 이벤트 다시 보기(호감도는 그대로)."""
        if self.busy():
            return False
        return self.play_event(self.host.talk_picker(), replay=True)

    def _finish_event(self) -> None:
        affinity = self.host.talk_affinity()
        if affinity is None or not affinity.finish_event():
            return
        self.host.talk_claimed(affinity.event)   # 구간 오름 말·새 모션은 이벤트가 대신 — 저장 때 따로 안 하게 먼저 맞춤
        self.host.talk_save()

    # ---- 모션 기다리기(사용자 12-15 '모션이 나오기 전에 다음 대화로 넘어감') ----
    def _motion(self, play, stage) -> str | None:
        """모션을 틀게 함 — 틀었거나 미뤘으면(host가 'wait') 끝날 때까지 멈춤, 못 틀면 바로 다음."""
        if play(stage) == "wait":
            self.motion_wait = True
            return "wait"
        return None

    def motion_done(self) -> None:
        """기다리던 모션이 끝남(끌기·구석 등으로 끊기거나 끝내 못 틀게 된 때도) → 이어서."""
        if not self.motion_wait:
            return
        self.motion_wait = False
        self.advance()

    @staticmethod
    def _lines(line) -> list:
        if line is None:
            return []
        return [dataclasses.replace(line, text=t, more=()) for t in (line.text, *line.more)]

    def start(self, line, note: str = "") -> None:
        """여러 줄이면 첫 줄 + ▼, 남은 줄은 누를 때마다."""
        if line is None:
            self.host.talk_refresh()
            return
        self.queue, self.note = self._lines(line), note
        self.advance()

    def advance(self) -> None:
        """남은 것 하나 — 함수는 바로('wait'면 멈춤), 줄은 말함(뒤에 줄이 더 있으면 ▼). 마지막 줄 뒤 함수만 남으면 그것도 바로."""
        while self.queue:
            item = self.queue.pop(0)
            if callable(item):
                if item() == "wait":
                    break
                continue
            more = any(isinstance(i, Line) for i in self.queue)
            self.host.talk_say(item, more, self.note)
            while self.queue and not more:
                if self.queue.pop(0)() == "wait":
                    break
            break
        self.host.talk_refresh()

    # ---- 옷·그림 ----
    def reveal(self, quest) -> str | None:
        if quest.outfit:
            self.host.talk_wear(quest.outfit)
        return self.show_picture(quest)

    def show_picture(self, quest) -> str | None:
        """화면 가운데 그림 3초(크기·비율은 파일에서) — 띄웠으면 'wait'(닫히면 이어서)."""
        if not quest.picture:
            return None
        from PySide6.QtGui import QPixmap

        from . import quest_picture
        pixmap = QPixmap(str(paths.resource_dir() / quest.picture))
        if pixmap.isNull():
            return None
        self.picture = quest_picture.QuestPicture(pixmap)
        self.picture.closed.connect(self._picture_closed)
        self.picture.start()
        return "wait"

    def _picture_closed(self) -> None:
        picture, self.picture = self.picture, None
        if picture is not None:
            picture.deleteLater()
        self.advance()
