"""호감도 구간 퀘스트 데이터(기획 12-03 — docs/pet-game-awareness-spec.md 8절·8-1절).

캐릭터마다 구간(25·50·75·150, 베르타 50·100·200·300, 비요른 150·200·300) → Quest. 퀘스트가 없는 구간은 그 끝(49·74·149)에서 멈추고 표시(! ?)도 없음.
25 = 모든 캐릭터 같은 첫 퀘스트(하루에 쓰다듬기 + 찔러 보기 × 서로 다른 날 2일 — 8-4절, 셈은 affinity.quest, 받기 전에도 미리 셈).
50 이상은 캐릭터마다(받은 뒤부터 셈): goals = ((칸 종류, 횟수), ...). 다른 캐릭터 50 퀘스트가 오면 여기 데이터만 더한다.
대사는 lines.json `quest_offer`·`quest_progress`·`quest_thanks`(줄의 stage = 그 구간, 여러 줄이면 "lines" 목록).

칸 종류:
- erinn_night — 게임 중 에린의 밤(에린 19:00이 되는 순간 캐릭터가 떠 있고 게임이 앞)
- late_night — 현실 밤 10시 넘어 함께(앱 켜짐) — 하루 한 번
- doze_pet — 구석에서 졸 때(Zzz) 쓰다듬기
- corner_30m — 게임 중 구석에서 함께 30분(시엘, 8-3절)
- app_day — 앱을 켠 날(서로 다른 날, 연속 아니어도 됨 — 이안)
- pet — 쓰다듬기 끝까지, 하루 2칸까지(아리아)
- voice_alert — 그 캐릭터 목소리 버프 알림 받기(레나)

끝낼 때 입힐 옷이 영상판 한 벌이 아닌 단계(시엘 150 니트 머플러, 예전 시트판인 나머지 150 옷 — 12-04)는 퀘스트가 없는 것처럼 — ! 없이 구간 끝에서 멈춤(8-3절).
"""
from __future__ import annotations

from dataclasses import dataclass

from .. import paths
from .affinity import _has_final

GOAL_KINDS = ("erinn_night", "late_night", "doze_pet", "corner_30m", "app_day", "pet", "voice_alert", "egg_pet", "click",
              "any_touch")
DAILY_GOALS = {"late_night": 1, "app_day": 1, "pet": 2, "egg_pet": 2}   # 하루에 셀 수 있는 칸 수(종류 공통 — 퀘스트마다 Quest.daily로 더)
# 진행 목록 할 일 이름(8-4절 — 하루 제한은 daily_label이 이름 뒤 괄호로, voice_alert는 {name})
GOAL_LABELS = {"erinn_night": "게임 중 에린의 밤 맞이하기", "late_night": "밤 10시 넘어 함께 있기",
               "doze_pet": "졸 때 쓰다듬기", "corner_30m": "게임 중 구석에서 30분 함께", "app_day": "앱 켠 날",
               "pet": "쓰다듬기", "voice_alert": "{name} 목소리로 버프 알림 받기", "egg_pet": "알 쓰다듬기",
               "click": "찔러 보기(캐릭터 누르기)", "any_touch": "쓰다듬기 또는 찔러 보기 또는 알 만지기"}
LATE_HOUR = 22
CORNER_MINUTES = 30


@dataclass(frozen=True)
class Quest:
    stage: int
    title: str = ""                  # 진행 글 앞부분(비면 '<이름>와/과 친해지기')
    goals: tuple = ()                # ((종류, 횟수), ...) — 비면 25 퀘스트(affinity.quest)
    daily: tuple = ()                # ((종류, 하루 수), ...) — 이 퀘스트만의 하루 제한(8-5절, 없으면 DAILY_GOALS)
    outfit: str | None = None        # 끝낼 때 열고 바로 입히는 옷(착장 key)
    picture: str | None = None       # 끝낼 때 화면 가운데 3초 그림(assets 기준 상대 경로)
    reveal_after: int = 1            # quest_thanks 몇 줄 뒤에 옷·그림(그림 뒤 남은 줄)
    memory: str = ""                 # 동행 탭 추억 칸 이름(완료 그림이 있는 퀘스트, 8-2절)

    def daily_limit(self, kind: str) -> int:
        """그 칸을 하루에 셀 수 있는 수(0 = 제한 없음) — 퀘스트 값 먼저, 없으면 종류 공통."""
        return dict(self.daily).get(kind, DAILY_GOALS.get(kind, 0))

    def label(self, name: str) -> str:
        if self.title:
            return self.title
        return f"{name}{'과' if _has_final(name) else '와'} 친해지기"


FIRST = Quest(25)


def _pic(folder: str, stage: int) -> str:
    return f"quest_pictures/{folder}/{stage}.webp"   # 캐릭터 프레임 폴더와 따로(프레임 목록 검사에 안 섞이게)


QUESTS: dict[str, dict[int, Quest]] = {
    "다래": {25: FIRST,
             50: Quest(50, "다래와 조금 더 친해지기", (("erinn_night", 3), ("late_night", 2), ("doze_pet", 3)),
                       outfit="frill_pajama", picture=_pic("다래", 50), memory="편한 옷으로"),
             150: Quest(150, "다래가 잠 깰 시간 기다리기", (("erinn_night", 10),),
                        outfit="white_offshoulder", picture=_pic("다래", 150), memory="잠 깬 날")},
    # 8-3절(사용자 12-03 확정, 이안·아리아 횟수는 형평성 조정 — 이안 2·3일, 아리아 3·5칸) — 시엘 옷 key는 SD 그림이 들어올 때 그 폴더 이름으로(지금은 card.png가 없어 잠김)
    "시엘": {25: FIRST,
             50: Quest(50, "시엘과 호흡 맞추기", (("corner_30m", 5),),
                       outfit="hood_coat", picture=_pic("시엘", 50), memory="임무 복장"),
             150: Quest(150, "시엘과 함께하는 조용한 시간", (("corner_30m", 10),),
                        outfit="knit_muffler", picture=_pic("시엘", 150), memory="조용한 휴일")},
    "이안": {25: FIRST,
             50: Quest(50, "이안의 일정 기록 점검", (("app_day", 2),),
                       outfit="vest_tie", picture=_pic("이안", 50), memory="업무 차림"),
             150: Quest(150, "전담 파트너 최종 점검", (("app_day", 3),),
                        outfit="guild_uniform", picture=_pic("이안", 150), memory="공식 정복")},
    "아리아": {25: FIRST,
               50: Quest(50, "아리아와 여유롭게 시간 보내기", (("pet", 3),),
                         outfit="tshirt", picture=_pic("아리아", 50), memory="가벼운 차림"),
               150: Quest(150, "아리아와 함께하는 휴식", (("pet", 5),),
                          outfit="summer_dress", picture=_pic("아리아", 150), memory="소풍 가는 날")},
    # Starline(사용자 12-08 정정, 8-7절): 25 첫 퀘스트만 — 50·75는 값이 닿으면 바로 열림(affinity.FREE_BY_KEY), 150은 퀘스트가 없어 149에서 막힘
    "Starline": {25: FIRST},
    "레나": {25: FIRST,
             50: Quest(50, "레나의 패턴 분석 협조", (("voice_alert", 5),), daily=(("voice_alert", 3),),   # 하루 3번(8-5절)
                       outfit="lab", picture=_pic("레나", 50), reveal_after=2, memory="분석 시간"),
             150: Quest(150, "수석 마법사의 특별 점검", (("voice_alert", 10),),
                        outfit="red_dress", picture=_pic("레나", 150), reveal_after=2, memory="마탑 연회")},
    # 베르타(기획 12-05·12-07 docs/characters/베르타_대사.md 퀘스트): 첫 구간이 50 — 다른 캐릭터 25와 같은 퀘스트(2일 연속 세 가지, goals 없음).
    # 100 니트·300 금빛 드레스(부화도 300 구간)는 옷 SD(frames.json) 전엔 ready가 막음 → 99에서 멈춤(사용자 12-07). 완료 그림 아직 없음.
    "베르타": {50: Quest(50),
               100: Quest(100, "베르타의 편한 하루", (("app_day", 3),), outfit="knit"),
               200: Quest(200, "알에게 온기 나눠 주기", (("egg_pet", 5),)),   # 알 쓰다듬기 하루 2번 → 최소 3일(8-6절)
               # 300 용족의 연회 준비(12-08): 그날 쓰다듬기·찔러 보기·알 누르기·알 쓰다듬기 중 아무거나 → 하루 1, 5번(최소 5일)
               300: Quest(300, "용족의 연회 준비", (("any_touch", 5),), daily=(("any_touch", 1),), outfit="gold_gown",
                          reveal_after=2)},
    # 비요른(기획 12-07 docs/characters/비요른_대사.md '호감도·퀘스트'): 구간 150·200·300만. 셔츠 SD 전엔 149에서 멈춤(ready).
    "비요른": {150: Quest(150, "비요른의 경계 근무", (("voice_alert", 5),), daily=(("voice_alert", 2),), outfit="shirt"),   # 하루 2번(8-5절)
               200: Quest(200, "손을 떼지 마라", (("pet", 5), ("click", 5)), daily=(("pet", 1), ("click", 1))),   # 칸마다 하루 1 → 최소 5일(12-08)
               300: Quest(300, "북부 대공의 예우", (("late_night", 5),), outfit="formal")},
    # 모나(기획 12-29 docs/characters/모나_의상.md '♥200 퀘스트'): 50~175는 퀘스트 없이 열림. 300은 옷(고스로리) 영상 전이라 퀘스트 없음 → 299에서 멈춤.
    # 구석에서 게임하기·화면 끝에 기대기 둘 다 corner_30m에 셈.
    "모나": {200: Quest(200, "모나의 관객 되기", (("corner_30m", 3), ("late_night", 2)), outfit="hoodie")},
}


def _video_outfit(base) -> bool:
    """착장 폴더가 영상판 한 벌(frames.json standH 100~2000 — ui.pet_window.video_outfit과 같은 기준, Qt 없이)."""
    import json

    try:
        value = json.loads((base / "frames.json").read_text(encoding="utf-8")).get("standH")
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 100 <= value <= 2000


def ready(folder: str, quest: Quest) -> bool:
    """그 퀘스트를 띄울 수 있음 — 끝낼 때 입힐 옷이 영상판 한 벌(frames.json)이고 카드 그림(card.png)도 있어야.
    예전 시트판 옷이나 영상 전 옷(비요른·베르타 착장, 12-04 QA)은 퀘스트가 없는 것처럼 구간 끝에서 멈춤(150 옷 다섯은 12-10 모두 영상판).
    이미 받은(taken) 저장값은 그대로 두고 표시만 없음 — 옷이 들어오면 이어서 진행. 이미 깬(cleared 4) 사용자는 그 옷 그대로."""
    if not quest.outfit:
        return True
    base = paths.resource_dir() / "characters" / folder / "outfits" / quest.outfit
    return (base / "card.png").exists() and _video_outfit(base)


def of(folder: str, stage: int | None) -> Quest | None:
    """그 캐릭터의 그 구간 퀘스트(없으면 None). 25는 모든 캐릭터."""
    if stage is None:
        return None
    table = QUESTS.get(folder)
    if table is not None:
        quest = table.get(stage)
        return quest if quest is not None and ready(folder, quest) else None
    return FIRST if stage == 25 else None


def state(affinity, folder: str) -> str | None:
    """표시: 'offer'(노란 !) · 'progress'(회색 ?) · 'done'(노란 ?) · 'event'(♥125 이벤트 !, 기획 12-14) · None(표시 없음).
    퀘스트 ! ?가 먼저 — 이벤트 !는 퀘스트 표시가 없을 때(124에서 멈춤, 또는 이미 연 125의 안 본 이벤트 한 번)."""
    if affinity is None:
        return None
    quest = of(folder, affinity.next_stage())
    if quest is not None:
        if affinity.taken:
            return "done" if affinity.quest_complete(quest.goals) else "progress"
        if affinity.at_ceiling():
            return "offer"
    pending = getattr(affinity, "event_pending", None)
    return "event" if pending is not None and pending() else None


def _today() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d")


def first_lines(affinity, today: str = "") -> list[str]:
    """첫 퀘스트 진행 목록(8-4절): 'n/2일 채움' + 오늘 한 것 ✓/☐, 그날 다 했으면 '오늘 몫 끝', 다 채웠으면 끝 한 줄."""
    from .affinity import QUEST_KINDS, QUEST_LABELS
    today = today or _today()
    days, goal = affinity.first_days(), affinity.rules.quest_days
    if days >= goal:
        return [f"다 채웠어요 — {goal}/{goal}일"]
    done = affinity.first_today(today)
    if len(done) == len(QUEST_KINDS):
        return [f"오늘 몫 끝 — 다른 날 한 번 더({days}/{goal}일)"]
    marks = "  ".join(f"{'✓' if k in done else '☐'} {QUEST_LABELS[k]}" for k in QUEST_KINDS)
    return [f"오늘 할 일 — {days}/{goal}일 채움", marks]


def daily_label(kind: str, name: str, limit: int) -> str:
    """할 일 이름 + 하루 제한 괄호(8-4절 — '(하루 1번)'·'(하루 2번까지)')."""
    label = GOAL_LABELS.get(kind, kind).format(name=name)
    gap = " " if label.endswith(")") else ""   # '찔러 보기(캐릭터 누르기) (하루 1번)' — 괄호가 붙어 겹치지 않게
    if limit == 1:
        return f"{label}{gap}(하루 1번)"
    return f"{label}{gap}(하루 {limit}번까지)" if limit > 1 else label


VOICE_OFF_NOTE = "캐릭터 목소리를 켜면 진행돼요"   # 동행 탭 '캐릭터 목소리로 알림' 끔 — voice_alert 칸은 안 셈(12-20)


def goal_lines(affinity, quest: Quest, name: str, today: str = "", voice_on: bool = True) -> list[str]:
    """횟수 퀘스트 진행 목록(8-4절): 칸마다 '할 일 이름 한/목표 (n번 남음)' — 다 했으면 '(다 했어요)',
    하루 제한 칸을 오늘 다 셌으면 '오늘 몫 끝', 캐릭터 목소리 알림을 껐으면 목소리 칸에 VOICE_OFF_NOTE."""
    today = today or _today()
    out = []
    for kind, count in quest.goals:
        limit = quest.daily_limit(kind)
        label = daily_label(kind, name, limit)
        done = min(count, affinity.progress.get(kind, 0))
        if done >= count:
            out.append(f"{label} {count}/{count} (다 했어요)")
            continue
        line = f"{label} {done}/{count} ({count - done}번 남음)"
        if limit and affinity.counted_today(kind, today) >= limit:
            line += " · 오늘 몫 끝"
        elif kind == "voice_alert" and not voice_on:
            line += f" · {VOICE_OFF_NOTE}"
        out.append(line)
    return out


def progress_lines(affinity, folder: str, name: str, today: str = "", voice_on: bool = True) -> list[str]:
    """받은 퀘스트(또는 받을 퀘스트)의 진행 목록 — 퀘스트 대사 말풍선 아래 회색 작은 글(줄마다)."""
    quest = of(folder, affinity.next_stage()) if affinity is not None else None
    if quest is None:
        return []
    return goal_lines(affinity, quest, name, today, voice_on) if quest.goals else first_lines(affinity, today)


def progress_text(affinity, folder: str, name: str, today: str = "", voice_on: bool = True) -> str:
    """진행 목록을 줄바꿈으로 이은 글(말풍선 note)."""
    return "\n".join(progress_lines(affinity, folder, name, today, voice_on))


def card_text(affinity, folder: str, name: str) -> str:
    """동행 탭 카드의 퀘스트 한 줄(데이터 — 지금은 화면에 안 보임, 12-01): 25 퀘스트 전엔 그 진행, 받은 퀘스트는 진행 글,
    받을 퀘스트가 있으면 안내, 없으면 준비 중."""
    if affinity is None:
        return ""
    quest = of(folder, affinity.next_stage())
    if quest is not None and not quest.goals and not affinity.taken:   # 첫 퀘스트(베르타는 25가 먼저 열린 뒤의 50)
        return affinity.quest_text(name)
    pending = getattr(affinity, "event_pending", None)
    if pending is not None and pending() and not affinity.taken:
        return "새 이야기가 있어요 — 화면의 캐릭터를 눌러 보세요"   # ♥125 이벤트 !(12-14)
    if quest is None and affinity.next_stage() in getattr(affinity, "free", ()):   # 닿으면 열리는 구간 너머 멈추는 곳(12-14 100)
        stop = affinity.ceiling() + 1
        if stop <= affinity.max_value and (of(folder, stop) is not None or stop == getattr(affinity, "event", None)):
            return f"♥ {affinity.ceiling()}에서 다음 이야기"
    if quest is None:
        return "다음 이야기는 준비 중이에요"
    if affinity.taken:
        return progress_text(affinity, folder, name)
    return "새 이야기가 있어요 — 화면의 캐릭터를 눌러 보세요" if affinity.at_ceiling() else f"♥ {affinity.ceiling()}에서 다음 이야기"
