"""동행 탭 '추억'·'시험' 데이터(기획 12-03 — docs/pet-game-awareness-spec.md 8-2절). 화면 없는 순수 계산.

추억: 연 것을 모음 — 완료 그림(퀘스트 순) → 25 모션 → 75 모션(150은 나중). 못 연 칸은 잠김.
화면 글은 호감도 숫자 대신 차수(사용자 12-04 — 그림·옷끼리 1차·2차, 모션끼리 1차·2차, 있는 것만 세서 번호).
시험: 그 캐릭터 호감도를 ♥구간 × (받기 전 ! · 진행 중 ?(조건 하나) · 완료 직전 ?(조건 다))로 맞춘 dict.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import motions, quests
from .affinity import QUEST_KINDS, STAGES, Affinity

TEST_KINDS = ("offer", "progress", "done")
TEST_STAGES = STAGES[1:]


@dataclass(frozen=True)
class Memory:
    kind: str           # 'picture' | 'motion'
    stage: int
    title: str
    sub: str            # 아래 작은 글
    unlocked: bool
    quest: quests.Quest | None = None
    motion: motions.Motion | None = None
    order: int = 0      # 차수 — 그림끼리·모션끼리 따로 1, 2(호감도 숫자는 화면에 안 씀)

    def locked_text(self) -> str:
        """잠긴 칸 툴팁 — 예: '2차 옷은 더 친해지면 열려요', '1차 모션은 더 친해지면 열려요'."""
        return f"{self.order}차 {'옷' if self.kind == 'picture' else '모션'}은 더 친해지면 열려요"


def memories(folder: str, affinity: Affinity | None) -> list[Memory]:
    """완료 그림 50 → 25 모션 → 75 모션 → 완료 그림 150."""
    stage = affinity.stage if affinity is not None else 0
    cleared = affinity.cleared if affinity is not None else 0
    out: list[Memory] = []
    pictures = [q for q in sorted(quests.QUESTS.get(folder, {}).values(), key=lambda q: q.stage)
                if q.picture and (quests.ready(folder, q) or cleared >= STAGES.index(q.stage))]   # 이미 깬 그림은 그대로
    for order, quest in enumerate(pictures, 1):
        done = cleared >= STAGES.index(quest.stage)
        out.append(Memory("picture", quest.stage, quest.memory or quest.label(folder),
                          "그림·이야기" if done else f"{order}차", done, quest=quest, order=order))
    shown = [m for m in sorted(motions.of(folder), key=lambda m: m.stage) if m.stage < 150]
    for order, m in enumerate(shown, 1):
        out.append(Memory("motion", m.stage, motions.title(m), f"{order}차 모션", stage >= m.stage, motion=m, order=order))
    return sorted(out, key=lambda m: m.stage if not (m.kind == "picture" and m.stage <= 50) else 0)


def testable(folder: str, stage: int) -> bool:
    """그 구간에 퀘스트가 있어야 시험 줄이 열림."""
    return quests.of(folder, stage) is not None


def arrange(raw, folder: str, stage: int, kind: str) -> dict:
    """시험 맞추기 — 값 = 구간 끝(stage−1), 그 앞 구간까지 깸, kind대로 받음·진행. 오늘 값·떠남 기록은 그대로."""
    if stage not in TEST_STAGES or kind not in TEST_KINDS:
        raise ValueError((stage, kind))
    a = Affinity.load(raw)
    i = STAGES.index(stage)
    a.cleared, a.value = i - 1, stage - 1
    a.taken, a.progress, a.progress_day = kind != "offer", {}, ""
    quest = quests.of(folder, stage)
    if stage == STAGES[1]:
        filled = {"offer": (), "progress": QUEST_KINDS[:1], "done": QUEST_KINDS}[kind]
        a.quest = {k: {"last": "", "run": a.rules.quest_days, "done": True} for k in filled}
    else:
        a.quest = {k: {"last": "", "run": a.rules.quest_days, "done": True} for k in QUEST_KINDS}
        goals = quest.goals if quest is not None else ()
        if len(goals) == 1 and kind == "progress":   # 칸 하나짜리 — 한 번 센 상태(1/5)
            a.progress = {goals[0][0]: 1}
        else:
            chosen = {"offer": (), "progress": goals[:1], "done": goals}[kind]
            a.progress = {k: n for k, n in chosen}
    return a.to_dict()
