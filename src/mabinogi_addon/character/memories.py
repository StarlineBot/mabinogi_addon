"""동행 탭 '추억'·'시험' 데이터(기획 12-03 — docs/pet-game-awareness-spec.md 8-2절). 화면 없는 순수 계산.

추억: 연 것을 모음 — 완료 그림(퀘스트 순) → 25 모션 → 75 모션(150은 나중). 못 연 칸은 잠김.
화면 글은 호감도 숫자 대신 차수(사용자 12-04 — 그림·옷끼리 1차·2차, 모션끼리 1차·2차, 있는 것만 세서 번호).
시험: 그 캐릭터 호감도를 ♥구간 × (받기 전 ! · 진행 중 ?(조건 하나) · 완료 직전 ?(조건 다))로 맞춘 dict.
줄은 그 캐릭터 구간 전부(사용자 12-16 — 다래 25~150 여섯, 베르타 50·100·200·300, 비요른 150·200·300):
퀘스트 구간은 세 칸, 퀘스트 없이 열리는 구간은 '열리기 직전' 한 칸, ♥125 이벤트 구간은 '이벤트 ! 직전' 한 칸, 나머지는 잠김.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import motions, quests
from .affinity import STAGES, Affinity, event_for, free_for, stages_for

TEST_KINDS = ("offer", "progress", "done")
ONE_KINDS = ("free", "event")   # 한 칸짜리 줄 — 열리기 직전(퀘스트 없이 열리는 구간)·이벤트 ! 직전(♥125)
TEST_STAGES = STAGES[1:]   # 기본 표(키 없는 시험) — 캐릭터별은 test_rows


@dataclass(frozen=True)
class TestRow:
    stage: int
    mode: str      # 'quest'(세 칸) · 'free' · 'event'(한 칸) · 'locked'(잠김)
    reason: str = ""   # 잠김 이유 — 'quest'(퀘스트가 아직 없음) · 'outfit'(옷 그림이 아직 없음)
    number: int = 0    # 퀘스트 순서(그 캐릭터 QUESTS 표 구간 오름차순, 옷 준비와 무관) — 퀘스트 없는 줄은 0

    def label(self) -> str:
        """줄 이름(화면 글만, 사용자 12-16) — '퀘스트 1 · ♥25' · '♥75 바로 열림' · '♥125 이벤트' · '♥150'(퀘스트 없음)."""
        if self.number:
            return f"퀘스트 {self.number} · ♥{self.stage}"
        return {"free": f"♥{self.stage} 바로 열림", "event": f"♥{self.stage} 이벤트"}.get(self.mode, f"♥{self.stage}")


def test_rows(folder: str, key: str | None) -> list[TestRow]:
    """시험 표 줄 — 그 캐릭터 구간 전부(첫 0 빼고). 퀘스트 → 세 칸, 퀘스트 없이 열림 → 한 칸, 이벤트 → 한 칸, 그 밖은 잠김."""
    rows = []
    table = quests.QUESTS.get(folder, {25: quests.FIRST})
    order = {stage: n for n, stage in enumerate(sorted(table), 1)}
    for stage in stages_for(key)[1:]:
        if quests.of(folder, stage) is not None:
            rows.append(TestRow(stage, "quest", number=order.get(stage, 0)))
        elif stage in table:   # 퀘스트는 있는데 입힐 옷 그림이 아직 없음(비요른 150 셔츠 등)
            rows.append(TestRow(stage, "locked", "outfit", order[stage]))
        elif stage == event_for(key):
            rows.append(TestRow(stage, "event"))
        elif stage in free_for(key):
            rows.append(TestRow(stage, "free"))
        else:
            rows.append(TestRow(stage, "locked", "quest"))
    return rows


@dataclass(frozen=True)
class Memory:
    kind: str           # 'picture' | 'motion'
    stage: int
    title: str
    sub: str            # 아래 작은 글
    unlocked: bool
    quest: quests.Quest | None = None
    motion: motions.Motion | motions.Reveal | None = None
    event: bool = False  # ♥125 이벤트 모션 칸 — 누르면 이벤트 다시 보기(말풍선 ①② → 모션 → ③④, 기획 12-14)
    order: int = 0      # 차수 — 그림끼리·모션끼리 따로 1, 2(호감도 숫자는 화면에 안 씀)

    def locked_text(self) -> str:
        """잠긴 칸 툴팁 — 예: '2차 옷은 더 친해지면 열려요', '1차 모션은 더 친해지면 열려요'."""
        return f"{self.order}차 {'옷' if self.kind == 'picture' else '모션'}은 더 친해지면 열려요"


def memories(folder: str, affinity: Affinity | None) -> list[Memory]:
    """완료 그림 50 → 25 모션 → 75 모션 → 완료 그림 150."""
    stage = affinity.stage if affinity is not None else 0
    stages = affinity.stages if affinity is not None else STAGES
    done_stage = stages[affinity.cleared] if affinity is not None else 0   # 깬 구간(표마다 번호가 달라 값으로 비교)
    out: list[Memory] = []
    pictures = [q for q in sorted(quests.QUESTS.get(folder, {}).values(), key=lambda q: q.stage)
                if q.picture and (quests.ready(folder, q) or done_stage >= q.stage)]   # 이미 깬 그림은 그대로
    for order, quest in enumerate(pictures, 1):
        done = done_stage >= quest.stage
        out.append(Memory("picture", quest.stage, quest.memory or quest.label(folder),
                          "그림·이야기" if done else f"{order}차", done, quest=quest, order=order))
    shown = [m for m in sorted(motions.of(folder), key=lambda m: m.stage) if m.stage < 150]
    shown += motions.reveals(folder)   # 원래 동작이 호감도로 섞이는 캐릭터(모나·베르타·비요른)
    for order, m in enumerate(shown, 1):
        event = affinity is not None and affinity.event == m.stage
        out.append(Memory("motion", m.stage, motions.title(m), f"{order}차 모션", stage >= m.stage, motion=m, order=order,
                          event=event))
    return sorted(out, key=lambda m: m.stage if not (m.kind == "picture" and m.stage <= 50) else 0)


def testable(folder: str, stage: int) -> bool:
    """그 구간에 퀘스트가 있어야 시험 줄이 열림."""
    return quests.of(folder, stage) is not None


def arrange(raw, folder: str, stage: int, kind: str, key: str | None = None) -> dict:
    """시험 맞추기 — 값 = 구간 끝(stage−1), 그 앞 구간까지 깸, kind대로 받음·진행. 오늘 값·떠남 기록은 그대로.
    kind 'free'(열리기 직전)·'event'(이벤트 ! 직전)는 받은 퀘스트 없이 값·깬 구간만.
    key = 캐릭터 저장 키(구간 표가 캐릭터마다 — 다섯 캐릭터 150 앞은 125까지 깬 것으로, 이벤트도 본 것으로)."""
    if kind not in TEST_KINDS + ONE_KINDS or stage not in (stages_for(key)[1:] if key else TEST_STAGES):
        raise ValueError((stage, kind))
    a = Affinity.load(raw, key=key)
    if stage not in a.stages:   # 그 캐릭터 표에 없는 구간 — 예전처럼 기본 표로
        a = Affinity.load(raw)
    i = a.stages.index(stage)
    a.cleared, a.value = i - 1, stage - 1
    a.event_seen = a.event_seen or (a.event is not None and a.event < stage)
    a.taken, a.progress, a.progress_day = kind not in ("offer",) + ONE_KINDS, {}, ""
    quest = quests.of(folder, stage)
    if stage < a.first_quest():   # 첫 퀘스트보다 먼저 열리는 구간(베르타 25) — 첫 퀘스트는 아직 하나도 안 한 채로
        a.quest = {"days": 0, "day": "", "today": []}
    elif kind in ONE_KINDS:   # 열리기 직전·이벤트 ! 직전 — 받을 퀘스트 없음(이벤트는 안 본 상태로 남음)
        a.quest = {"days": a.rules.quest_days, "day": "", "today": []}
    elif stage == a.first_quest() and (quest is None or not quest.goals):   # 첫 퀘스트 — 하루 할 일을 다 한 날 0·1·2일
        days = {"offer": 0, "progress": 1, "done": a.rules.quest_days}[kind]
        a.quest = {"days": days, "day": "", "today": []}
    else:
        a.quest = {"days": a.rules.quest_days, "day": "", "today": []}
        goals = quest.goals if quest is not None else ()
        if len(goals) == 1 and kind == "progress":   # 칸 하나짜리 — 한 번 센 상태(1/5)
            a.progress = {goals[0][0]: 1}
        else:
            chosen = {"offer": (), "progress": goals[:1], "done": goals}[kind]
            a.progress = {k: n for k, n in chosen}
    return a.to_dict()
