"""호감도 구간 퀘스트 데이터(기획 12-03 — docs/pet-game-awareness-spec.md 8절·8-1절).

캐릭터마다 구간(25·50·75·150) → Quest. 퀘스트가 없는 구간은 그 끝(49·74·149)에서 멈추고 표시(! ?)도 없음.
25 = 모든 캐릭터 같은 퀘스트(2일 연속 쓰다듬기·찔러 보기·같이 게임하기 — 셈은 affinity.quest, 받기 전에도 미리 셈).
50 이상은 캐릭터마다(받은 뒤부터 셈): goals = ((칸 종류, 횟수), ...). 다른 캐릭터 50 퀘스트가 오면 여기 데이터만 더한다.
대사는 lines.json `quest_offer`·`quest_progress`·`quest_thanks`(줄의 stage = 그 구간, 여러 줄이면 "lines" 목록).

칸 종류:
- erinn_night — 게임 중 에린의 밤(에린 18:00이 되는 순간 캐릭터가 떠 있고 게임이 앞)
- late_night — 현실 밤 10시 넘어 함께(앱 켜짐) — 하루 한 번
- doze_pet — 구석에서 졸 때(Zzz) 쓰다듬기
"""
from __future__ import annotations

from dataclasses import dataclass

from .affinity import _has_final

GOAL_KINDS = ("erinn_night", "late_night", "doze_pet")
DAILY_GOALS = ("late_night",)
LATE_HOUR = 22


@dataclass(frozen=True)
class Quest:
    stage: int
    title: str = ""                  # 진행 글 앞부분(비면 '<이름>와/과 친해지기')
    goals: tuple = ()                # ((종류, 횟수), ...) — 비면 25 퀘스트(affinity.quest)
    outfit: str | None = None        # 끝낼 때 열고 바로 입히는 옷(착장 key)
    picture: str | None = None       # 끝낼 때 화면 가운데 3초 그림(assets 기준 상대 경로)
    reveal_after: int = 1            # quest_thanks 몇 줄 뒤에 옷·그림(그림 뒤 남은 줄)
    memory: str = ""                 # 동행 탭 추억 칸 이름(완료 그림이 있는 퀘스트, 8-2절)

    def label(self, name: str) -> str:
        if self.title:
            return self.title
        return f"{name}{'과' if _has_final(name) else '와'} 친해지기"


FIRST = Quest(25)
QUESTS: dict[str, dict[int, Quest]] = {
    "다래": {25: FIRST,
             50: Quest(50, "다래와 조금 더 친해지기", (("erinn_night", 3), ("late_night", 2), ("doze_pet", 3)),
                       outfit="frill_pajama", picture="characters/다래/quest50.webp", memory="편한 옷으로")},
}


def of(folder: str, stage: int | None) -> Quest | None:
    """그 캐릭터의 그 구간 퀘스트(없으면 None). 25는 모든 캐릭터."""
    if stage is None:
        return None
    table = QUESTS.get(folder)
    if table is not None:
        return table.get(stage)
    return FIRST if stage == 25 else None


def state(affinity, folder: str) -> str | None:
    """표시: 'offer'(노란 !) · 'progress'(회색 ?) · 'done'(노란 ?) · None(표시 없음)."""
    if affinity is None:
        return None
    quest = of(folder, affinity.next_stage())
    if quest is None:
        return None
    if not affinity.taken:
        return "offer" if affinity.at_ceiling() else None
    return "done" if affinity.quest_complete(quest.goals) else "progress"


def progress_text(affinity, folder: str, name: str) -> str:
    """'다래와 조금 더 친해지기 1/3' — 받은 퀘스트(또는 받을 퀘스트)의 진행."""
    quest = of(folder, affinity.next_stage()) if affinity is not None else None
    if quest is None:
        return ""
    done, total = affinity.quest_count(quest.goals)
    return f"{quest.label(name)} {done}/{total}"


def card_text(affinity, folder: str, name: str) -> str:
    """동행 탭 카드의 퀘스트 한 줄(데이터 — 지금은 화면에 안 보임, 12-01): 25 퀘스트 전엔 그 진행, 받은 퀘스트는 진행 글,
    받을 퀘스트가 있으면 안내, 없으면 준비 중."""
    if affinity is None:
        return ""
    if affinity.cleared == 0 and not affinity.taken:
        return affinity.quest_text(name)
    quest = of(folder, affinity.next_stage())
    if quest is None:
        return "다음 이야기는 준비 중이에요"
    if affinity.taken:
        return progress_text(affinity, folder, name)
    return "새 이야기가 있어요 — 화면의 캐릭터를 눌러 보세요" if affinity.at_ceiling() else f"♥ {affinity.ceiling()}에서 다음 이야기"
