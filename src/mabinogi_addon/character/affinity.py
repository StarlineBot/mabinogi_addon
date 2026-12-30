"""호감도 2차 규칙(명세 3-2절 '하루 점수'·'구간 퀘스트'·'줄어들기'·'캐릭터 바꾸기', 사용자 11-25·11-26 게이지 배포 확정).

0~150(A안 12-03, 구간 0·25·50·75·150), **하루 최대 10**(자정 = 이 PC 날짜 초기화). 오를 때 따로 표시하지 않음 — 동행 탭 숫자만 바뀌고 구간 오름만 연출.
① 같이 게임하기(게임 중 구석에서 함께) 30분마다 +1, 하루 최대 4.
② 행동(앱 켜기·클릭·쓰다듬기·말풍선 대사·그 캐릭터 목소리 알림)마다 확률 25%로 +1, 한 번 오르면 5분간 안 오름, 하루 최대 6.
③ 너무 자주 누르기(10초 안 5번)·오늘 쓰다듬기 3번을 채운 뒤 또 → −1 + 짜증 대사(1분에 한 번).

구간 퀘스트: 점수가 차도 퀘스트 전엔 구간 끝(24·49·74·149)에서 멈춤(퀘스트 진행은 미리 셈).
  25 = 세 개 다 — 2일 연속 쓰다듬기 · 2일 연속 찔러 보기(클릭) · 2일 연속 같이 게임하기(그날 30분 이상).
  50 퀘스트는 다래만(12-03, character/quests.py) — 퀘스트가 없는 구간은 그 끝에서 멈춤. 제작자가 직접 올린 값은 끌어내리지 않음.
  받기(12-03 8절): 구간 끝에서 ! → 누르면 받음(take) → 채우면 노란 ? → 눌러야 끝(claim: 구간 열고 값 = 구간 시작). 저절로 끝나지 않음.
구간(stage) = 깬 퀘스트 구간까지 중 값이 닿은 곳(25 퀘스트를 깨고 값이 25가 되는 순간 25 — 구간 대사·모션은 이 값으로 연다).
줄어들기: 앱을 3일 넘게 안 켜면 4일째부터 하루 −1. 캐릭터 바꾸기: `이 캐릭터로 적용`으로 떠나는 캐릭터 −3(하루 한 번).
바닥 = 퀘스트를 깬 구간(25 깼으면 25 아래로 안 내려감, 안 깼으면 0) — 바닥보다 이미 낮으면 그대로(올리지 않음).
숫자는 Rules(설정 값 config `character.rules`). 저장은 캐릭터마다 dict 하나(`character.affinity.<캐릭터>`, 동기화 대상).
"""
from __future__ import annotations

import datetime
import random
from collections import deque
from dataclasses import dataclass, field, fields

# A안(사용자 12-03 — docs/pet-game-awareness-spec.md 8절): 오르는 규칙은 그대로, 최대 150 — 구간 0·25·50·75·150(100 해금이 150으로)
MAX_VALUE = 150
# 호감도 쌓기 스위치 — 11-26 게이지 배포로 켬(베타 동안은 False였음). False면 점수·퀘스트·줄어들기가 모두 멈춤.
GROWTH = True
STAGES = (0, 25, 50, 75, 150)
SEGMENT = 25    # 첫 구간(25 퀘스트 이전 판단용) — 구간 사이 폭은 STAGES 표로
# 캐릭터별 최대(기획 12-05 — character-pet-spec §3-2 첫 사례): 베르타 300, 구간 0·50·100(1차 옷)·150·300(2차 옷, 알 부화).
# 화면은 비율(값 / 최대)로만 보여 줌 — 숫자는 어디에도 안 보임. 나머지 캐릭터는 그대로 150.
# 베르타(사용자 12-07): 0·50·100(금 간 알, 1차 옷)·200(빛 새는 알)·300(부화, 2차 옷) — 구간마다 퀘스트(quests.QUESTS).
# 비요른(사용자 12-07): 0·150(셔츠)·200·300(예복) — 비워 뒀던 50·100은 12-30에 퀘스트 없이 열리는 구간으로 넣음.
# 다섯 캐릭터 ♥100·125(사용자 12-14 '해금까지 한 번에', 기획 12-14): 0·25·50·75·100·125·150 — 100은 닿으면 바로 열림,
# 125는 퀘스트 없이 124에서 멈춤(이벤트가 있는 다래·레나·이안은 머리 위 '!' → 이벤트로 열림, 아리아·시엘은 '!' 없이 멈춤).
# Starline·베르타·비요른은 그대로(기본 STAGES는 Starline 표로 남음).
DEEP_STAGES = (0, 25, 50, 75, 100, 125, 150)
DEEP_KEYS = ("조용한 여성", "부드러운 여성", "화난 여성", "차분한 남성", "시엘",   # 다래·아리아·레나·이안·시엘(roster key)
             "장난스러운 남성")   # Starline(기획 12-15 — 다른 다섯과 같은 구간, 150은 퀘스트 없어 149에서 멈춤 그대로)
# 12-30(docs/characters/둘째동작.md): 베르타 25(둘째 말하기)·75(의자 앉기), 비요른 50(둘째 말하기)·100(책상다리) — 퀘스트 없이 닿으면 열림.
STAGES_BY_KEY = {"베르타": (0, 25, 50, 75, 100, 200, 300), "비요른": (0, 50, 100, 150, 200, 300), "모나": (0, 50, 75, 100, 125, 150, 175, 200, 300),   # 모나(12-28) — 200은 옷 퀘스트(12-29), 300은 퀘스트·옷이 와야 열림(299에서 멈춤)
                 **{k: DEEP_STAGES for k in DEEP_KEYS}}
# ♥125 이벤트(기획 12-14): 124에서 '!' → 누르면 이벤트 말풍선 ①② → 125 모션 → ③④ → 125 열림. 125 모션이 있는 캐릭터만.
EVENT_BY_KEY = {k: 125 for k in DEEP_KEYS}   # 다래·레나·이안(12-14) + 아리아·시엘·Starline(기획 12-15)
EVENT_OPENS = 125   # 12-14 전 저장에서 값이 이만큼(또는 150 퀘스트를 받은 상태)이면 이 구간까지 열린 것으로(값 유지)
# 퀘스트 없이 열리는 구간(사용자 12-08, 8-7절): 값이 닿으면 바로 열림(멈춤·! 없음, stage_up·모션·줄·추억은 그대로).
# 기본 표는 75만, Starline(장난스러운 남성)은 50·75.
FREE_STAGES = (75,)
FREE_BY_KEY = {**{k: (75, 100) for k in DEEP_KEYS}, "장난스러운 남성": (50, 75, 100),
               "모나": (50, 75, 100, 125, 150, 175), "베르타": (25, 75), "비요른": (50, 100)}   # Starline: 25 첫 퀘스트는 그대로, 50 퀘스트 없음 → 바로 열림, 150은 퀘스트 없어 149 막힘(사용자 12-08 정정)
# 반응 문턱(기획 12-07 비요른 ♥200): 이 구간을 깨면(200 퀘스트 끝 — 값 문턱 아님) 반응이 바뀜 — 쓰다듬기 그림·대기 동작.
WARM_BY_KEY = {"비요른": 200}


# 구간 표 가운데에 칸이 늘어난 캐릭터의 예전 표 — 저장 cleared(표 번호)는 늘 이 표로 읽고 씀(옛 앱과 주고받아도 깬 퀘스트가 안 밀림)
LEGACY_BY_KEY = {"베르타": (0, 50, 100, 200, 300), "비요른": (0, 150, 200, 300)}


def stages_for(key: str | None) -> tuple[int, ...]:
    """그 캐릭터(저장 키)의 구간 — 표에 없으면 기본(0·25·50·75·150)."""
    return STAGES_BY_KEY.get(key or "", STAGES)


def free_for(key: str | None) -> tuple[int, ...]:
    """그 캐릭터의 퀘스트 없이 열리는 구간 — FREE_BY_KEY에 없고 구간 표만 따로 정한 캐릭터는 없음."""
    if key in FREE_BY_KEY:
        return FREE_BY_KEY[key]
    return () if key in STAGES_BY_KEY else FREE_STAGES


def legacy_stages(key: str | None) -> tuple[int, ...]:
    """저장의 cleared(구간 표 번호)가 가리키던 표 — 다섯 캐릭터는 예전 기본 0·25·50·75·150, 베르타·비요른은 12-30 전 표."""
    if key in LEGACY_BY_KEY:
        return LEGACY_BY_KEY[key]
    return STAGES if key in DEEP_KEYS else stages_for(key)


def event_for(key: str | None) -> int | None:
    return EVENT_BY_KEY.get(key or "")


def max_for(key: str | None) -> int:
    return stages_for(key)[-1]


def warm(key: str | None, stage: int) -> bool:
    """그 캐릭터의 반응 문턱 구간(WARM_BY_KEY)을 열었나(stage = Affinity.stage — 그 구간 퀘스트를 깸) — 문턱이 없는 캐릭터는 늘 False."""
    limit = WARM_BY_KEY.get(key or "")
    return limit is not None and stage >= limit
QUEST_KINDS = ("pet", "click")             # 첫 퀘스트(25, 베르타 50) 하루 할 일 두 가지 — 둘 다 한 날 × 서로 다른 날 2일(8-4절)
ACTIONS = ("launch", "click", "pet", "speech", "alert")   # 확률로 오르는 행동


@dataclass(frozen=True)
class Rules:
    daily_cap: int = 10
    game_minutes: int = 30          # 같이 게임하기 이만큼마다 +1
    game_cap: int = 4
    action_chance: float = 0.25
    action_cooldown: float = 300.0  # 행동으로 오른 뒤 이 초 동안은 안 오름
    action_cap: int = 6
    quest_days: int = 2             # 첫 퀘스트 — 하루 할 일을 다 한 날 수(서로 다른 날, 연속 아니어도 됨 — 8-4절)
    pet_times: int = 3              # 쓰다듬기 하루 이만큼 넘으면 짜증
    repeat_clicks: int = 5          # 이 횟수 이상이면
    repeat_window: float = 10.0     # 이 초 안에
    penalty: int = 1
    penalty_gap: float = 60.0       # −1은 이 초에 한 번만
    decay_after_days: int = 3       # 이만큼 넘게 안 켜면 그다음 날부터 하루 −1
    leave_penalty: int = 3          # 캐릭터 바꾸기(떠나는 캐릭터)

    @classmethod
    def from_dict(cls, raw) -> Rules:
        """설정 값으로 덮어쓰기(모르는 키·잘못된 값은 무시)."""
        if not isinstance(raw, dict):
            return cls()
        kinds = {f.name: f.type for f in fields(cls)}
        out = {}
        for key, value in raw.items():
            if key in kinds and isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
                out[key] = float(value) if kinds[key] in ("float", float) else int(value)
        return cls(**out)


QUEST_LABELS = {"pet": "쓰다듬기", "click": "찔러 보기(캐릭터 누르기)"}
READINGS = {"Starline": "스타라인"}   # 영어 이름의 읽는 소리(조사 고르기용)


def _has_final(word: str) -> bool:
    """마지막 글자에 받침이 있는지(한글이 아니면 없음으로, 영어 이름은 READINGS의 읽는 소리로)."""
    word = READINGS.get(word, word)
    if not word:
        return False
    code = ord(word[-1]) - 0xAC00
    return 0 <= code <= 11171 and code % 28 != 0


def _int(value, default: int = 0) -> int:
    return int(value) if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else default


def _str(value) -> str:
    return value if isinstance(value, str) else ""


def days_between(earlier: str, later: str) -> int:
    """날짜 차(later − earlier). 모르면 0."""
    try:
        return (datetime.date.fromisoformat(later) - datetime.date.fromisoformat(earlier)).days
    except ValueError:
        return 0


@dataclass
class Affinity:
    rules: Rules = field(default_factory=Rules)
    value: int = 0
    cleared: int = 0                                  # 깬 구간 번호(stages 안 — 저장은 clearedStage 값)
    day: str = ""
    gained: int = 0                                   # 오늘 오른 양(하루 상한 비교)
    game_points: int = 0                              # 오늘 같이 게임하기로 오른 양
    action_points: int = 0                            # 오늘 행동으로 오른 양
    game_minutes: int = 0                             # 오늘 같이 게임한 분
    pets_today: int = 0                               # 오늘 쓰다듬기 횟수(3번 넘으면 짜증)
    quest: dict = field(default_factory=dict)         # 첫 퀘스트: {"days": 다 한 날 수, "day": 오늘 날짜, "today": [오늘 한 종류]}
    taken: bool = False                               # 다음 구간 퀘스트를 받음(! 누름, 8절) — 받은 뒤엔 ? 표시
    progress: dict = field(default_factory=dict)      # 받은 뒤부터 세는 퀘스트 칸(다래 50 등) — 종류 → 횟수
    progress_day: str = ""                            # 하루 제한 칸을 센 기록 '종류@날짜'를 쉼표로(옛 저장은 날짜만 — 모든 종류에 셈)
    left_day: str = ""                                # 떠나서 −3 깎인 날(하루 한 번)
    sulky: bool = False                               # 떠났다가 다시 돌아오면 서운함 한 줄
    last_action: float = -1e18                        # 행동으로 오른 때(이 실행 안에서만 — 5분 쿨다운)
    last_penalty: float = -1e18
    rng: random.Random = field(default_factory=random.Random)
    _clicks: deque = field(default_factory=deque)
    stages: tuple = STAGES                            # 이 캐릭터 구간(stages_for)
    free: tuple = FREE_STAGES                         # 퀘스트 없이 열리는 구간(free_for — 8-7절)
    legacy: tuple = STAGES                            # 12-14 전 저장 cleared 번호의 표(legacy_stages) — 옛 앱과 주고받는 cleared
    event: int | None = None                          # ♥125 이벤트 구간(event_for — 다래·레나·이안)
    event_seen: bool = False                          # 이벤트를 봄(이미 125 이상이던 사용자는 안 본 '!' 한 번)

    @property
    def max_value(self) -> int:
        return self.stages[-1]

    def ratio(self) -> float:
        """게이지 비율(0~1) — 최대가 다른 캐릭터도 같은 바 길이로(숫자는 안 보임)."""
        return self.value / self.max_value if self.max_value else 0.0

    # ---- 저장 -------------------------------------------------------------------------------
    @classmethod
    def load(cls, raw, rules: Rules | None = None, rng: random.Random | None = None, key: str | None = None) -> Affinity:
        """key = 캐릭터 저장 키(구간·최대가 캐릭터마다 — stages_for)."""
        a = cls(rules or Rules())
        a.stages = stages_for(key)
        a.free = free_for(key)
        a.legacy = legacy_stages(key)
        a.event = event_for(key)
        if rng is not None:
            a.rng = rng
        if isinstance(raw, dict):
            v = raw.get("value")
            a.value = max(0, min(a.max_value, int(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0
            # 깬 구간: 12-14부터 clearedStage(구간 값)가 기준. 없으면(옛 저장·옛 앱이 다시 쓴 저장) cleared를 예전 표 번호로 읽어 옮김
            done = raw.get("clearedStage")
            old = None
            if type(done) is int and done in a.stages:
                a.cleared = a.stages.index(done)
            else:
                old = a.legacy[min(len(a.legacy) - 1, _int(raw.get("cleared")))]
                a.cleared = max(i for i, s in enumerate(a.stages) if s <= old)
            a.event_seen = raw.get("eventSeen") is True
            a.day = _str(raw.get("day"))
            a.left_day = _str(raw.get("leftDay"))
            a.sulky = raw.get("sulky") is True
            if raw.get("rules") == 2:   # 2차 규칙으로 저장된 오늘 값
                a.gained = _int(raw.get("gained"))
                a.game_points = _int(raw.get("gamePoints"))
                a.action_points = _int(raw.get("actionPoints"))
                a.game_minutes = _int(raw.get("gameMinutes"))
                a.pets_today = _int(raw.get("petsToday"))
                first = raw.get("first")
                if isinstance(first, dict):
                    today_kinds = first.get("today") if isinstance(first.get("today"), list) else []
                    a.quest = {"days": min(a.rules.quest_days, _int(first.get("days"))), "day": _str(first.get("day")),
                               "today": [k for k in QUEST_KINDS if k in today_kinds]}
                elif isinstance(raw.get("quest"), dict):   # 옛 저장(종류별 연속 날, 12-08 전) → 쓰다듬기·찔러 보기 중 작은 쪽을 채운 날로
                    a.quest = {"days": min(a._old_run(raw["quest"].get(k)) for k in QUEST_KINDS), "day": "", "today": []}
            else:   # 알파 규칙 저장 → 이전(점수 그대로, 25 이상이면 25 퀘스트 깬 것으로, 오늘 횟수는 새로)
                a.gained = 0
                a.day = ""
            if a.value >= a.stages[1]:
                a.cleared = max(a.cleared, 1)
            if old is not None and a.legacy != a.stages:
                a._migrate(old, raw.get("taken") is True)
            if raw.get("taken") is True:   # 퀘스트를 받아 둠 = 그 앞 구간은 다 지나옴 — 그 사이 새로 생긴 퀘스트 없는 구간(12-30 베르타 75)은
                while a.next_stage() in a.free:   # 먼저 열어, 받은 퀘스트·진행이 지워지지 않게
                    a.cleared += 1
            a.taken = raw.get("taken") is True and a.cleared < len(a.stages) - 1
            prog = raw.get("questProgress")
            if a.taken and isinstance(prog, dict):
                a.progress = {k: _int(v) for k, v in prog.items() if isinstance(k, str)}
                a.progress_day = _str(raw.get("questDay"))
            a._open_free()   # 값이 이미 닿은 퀘스트 없는 구간(제작자 값 등)
        return a

    def _migrate(self, old: int, taken: bool) -> None:
        """12-14 전 저장(구간 0·25·50·75·150) → 0·25·50·75·100·125·150. 75까지 깨고 값이 125 이상이거나 150 퀘스트를 받은
        사용자는 값 그대로 125까지 연 것으로(이벤트는 안 본 '!' 한 번 — 받은 150 퀘스트도 그대로)."""
        if EVENT_OPENS not in self.stages or old >= EVENT_OPENS:
            return
        target = self.stages.index(EVENT_OPENS)
        if self.cleared < target and (self.value >= EVENT_OPENS or (old == 75 and taken)):
            self.cleared = target   # 받은 150 퀘스트(taken·진행 칸)는 아래에서 그대로 읽음

    def to_dict(self) -> dict:
        return {"rules": 2, "value": self.value, "cleared": self.legacy_cleared(), "clearedStage": self.stages[self.cleared],
                "eventSeen": self.event_seen, "day": self.day, "gained": self.gained,
                "gamePoints": self.game_points, "actionPoints": self.action_points, "gameMinutes": self.game_minutes,
                "petsToday": self.pets_today, "first": {"days": self.first_days(), "day": self.quest.get("day", ""),
                                                        "today": list(self.quest.get("today", []))},
                "leftDay": self.left_day, "sulky": self.sulky, "taken": self.taken,
                "questProgress": dict(self.progress), "questDay": self.progress_day}

    def legacy_cleared(self) -> int:
        """저장 cleared — 옛 앱(구간 0·25·50·75·150)이 읽어도 맞게 예전 표 번호로(100·125를 깼으면 75)."""
        done = self.stages[self.cleared]
        return max(i for i, s in enumerate(self.legacy) if s <= done)

    # ---- 구간·퀘스트 ---------------------------------------------------------------------------
    @property
    def stage(self) -> int:
        """열린 구간 — 깬 퀘스트 구간까지 중 값이 닿은 곳."""
        return max(s for s in self.stages[:self.cleared + 1] if s <= self.value)

    def ceiling(self) -> int:
        """지금 멈추는 값 — 다음 퀘스트 구간을 깨기 전엔 그 구간 끝 바로 아래(24·49·149). 퀘스트 없는 구간(75 등)은 건너뜀."""
        i = self.cleared + 1
        while i < len(self.stages) and self.stages[i] in self.free:
            i += 1
        return self.max_value if i >= len(self.stages) else self.stages[i] - 1

    def _open_free(self) -> None:
        """값이 닿은 퀘스트 없는 구간을 바로 엶(8-7절) — 그 구간은 받을 퀘스트가 없으니 받은 상태도 비움."""
        while self.next_stage() in self.free and self.value >= self.next_stage():
            self.cleared += 1
            self.taken, self.progress, self.progress_day = False, {}, ""

    def floor(self) -> int:
        """줄어들기·바꾸기·반복 −1의 바닥 — 퀘스트를 깬 구간."""
        return self.stages[min(self.cleared, len(self.stages) - 1)]

    def next_stage(self) -> int | None:
        """다음에 열 구간(25·50·75·150), 다 열었으면 None."""
        return self.stages[self.cleared + 1] if self.cleared < len(self.stages) - 1 else None

    def at_ceiling(self) -> bool:
        """구간 끝에서 멈춤(다음 구간 퀘스트를 받아 끝내야 오름)."""
        return self.next_stage() is not None and self.value >= self.ceiling()

    def _old_run(self, item) -> int:
        if not isinstance(item, dict):
            return 0
        return self.rules.quest_days if item.get("done") is True else min(self.rules.quest_days, _int(item.get("run")))

    def first_days(self) -> int:
        """첫 퀘스트 — 하루 할 일(쓰다듬기 + 찔러 보기)을 다 한 날 수(0~quest_days)."""
        return min(self.rules.quest_days, int(self.quest.get("days", 0)))

    def first_today(self, today: str) -> tuple[str, ...]:
        """첫 퀘스트 — 오늘 한 종류(QUEST_KINDS 순서)."""
        if self.quest.get("day") != today:
            return ()
        done = self.quest.get("today", [])
        return tuple(k for k in QUEST_KINDS if k in done)

    def first_quest(self) -> int:
        """첫 퀘스트(쓰다듬기·찔러 보기 2일) 구간 — 퀘스트 없이 열리는 구간을 뺀 첫 구간(대개 25, 베르타 50)."""
        return next((s for s in self.stages[1:] if s not in self.free), self.max_value)

    def quest_text(self, name: str | None = None, today: str = "") -> str:
        """첫 퀘스트 진행 목록(8-4절 — quests.first_lines와 같은 글), 깬 뒤엔 다음 이야기 준비 중."""
        if self.stages[self.cleared] >= self.first_quest():
            return "다음 이야기는 준비 중이에요"
        from .quests import first_lines
        return "\n".join(first_lines(self, today))

    def _mark(self, kind: str, today: str) -> None:
        """첫 퀘스트 — 그날 그 종류를 함. 그날 두 가지를 다 하면 1일(서로 다른 날 quest_days일이면 끝, 연속 아니어도 됨)."""
        if kind not in QUEST_KINDS or self.first_days() >= self.rules.quest_days:
            return
        if self.quest.get("day") != today:
            self.quest = {"days": self.first_days(), "day": today, "today": []}
        done = self.quest["today"]
        if kind in done:
            return
        done.append(kind)
        if all(k in done for k in QUEST_KINDS):
            self.quest["days"] = self.first_days() + 1
        self._settle()

    def _settle(self) -> None:
        """25 퀘스트 셈은 미리 하지만 저절로 끝나지 않음(8절 — 노란 ?를 눌러 받기)."""

    # ---- 퀘스트 받기(8절) -----------------------------------------------------------------------
    def quest_complete(self, goals: tuple = ()) -> bool:
        """다음 구간 퀘스트 조건을 다 채웠는지. goals 없음 = 첫 퀘스트(하루 할 일 × 2일), 있으면 받은 뒤 센 칸."""
        if not goals:
            return self.first_days() >= self.rules.quest_days
        return all(self.progress.get(kind, 0) >= count for kind, count in goals)

    def quest_count(self, goals: tuple = ()) -> tuple[int, int]:
        """진행 글용 (채운 칸, 전체 칸)."""
        if not goals:
            return self.first_days(), self.rules.quest_days
        if len(goals) == 1:   # 칸 하나짜리(8-3절) — 센 횟수/목표('0/5')
            kind, count = goals[0]
            return min(count, self.progress.get(kind, 0)), count
        return sum(1 for kind, count in goals if self.progress.get(kind, 0) >= count), len(goals)

    def take(self) -> bool:
        """! 누름 — 다음 구간 퀘스트를 받음(받은 뒤부터 칸을 셈). 받았으면 True."""
        if self.taken or not self.at_ceiling() or self.event_open():   # ♥125 이벤트 구간은 받을 퀘스트 없음(12-14)
            return False
        self.taken, self.progress, self.progress_day = True, {}, ""
        return True

    def count(self, kind: str, goals: tuple, today: str = "", daily: int = 0) -> bool:
        """받은 퀘스트 칸 하나 셈(목표에 닿으면 더 안 셈). daily면 하루 그 수까지만(True = 1). 셌으면 True."""
        target = dict(goals).get(kind)
        if not self.taken or target is None or self.progress.get(kind, 0) >= target:
            return False
        if daily:
            if self.counted_today(kind, today) >= int(daily):
                return False
            days = self.progress_day.split(",") if self.progress_day else []
            self.progress_day = ",".join(days + [f"{kind}@{today}"])
        self.progress[kind] = self.progress.get(kind, 0) + 1
        return True

    def counted_today(self, kind: str, today: str) -> int:
        """오늘 그 칸을 하루 제한 안에서 센 수(칸마다 따로 — 비요른 200 쓰다듬기·찔러 보기, 12-08)."""
        days = self.progress_day.split(",") if self.progress_day else []
        return sum(1 for d in days if d == f"{kind}@{today}" or d == today)

    def claim(self, goals: tuple = ()) -> bool:
        """노란 ? 누름 — 퀘스트 끝: 구간을 열고 값을 그 구간 시작으로(구간 오름). 끝냈으면 True."""
        if not self.taken or not self.quest_complete(goals) or self.next_stage() is None:
            return False
        self.cleared += 1
        self.value = max(self.value, self.stages[self.cleared])
        self.taken, self.progress, self.progress_day = False, {}, ""
        return True

    # ---- ♥125 이벤트(기획 12-14) -----------------------------------------------------------------
    def event_open(self) -> bool:
        """이벤트로 열 차례 — 이벤트 구간 바로 아래(124)에서 멈춤."""
        return self.event is not None and self.next_stage() == self.event and self.at_ceiling()

    def event_unseen(self) -> bool:
        """이미 연 이벤트 구간인데 이벤트를 안 봄(12-14 전 125 이상·제작자 값) — '!' 한 번."""
        return (self.event is not None and self.event in self.stages and not self.event_seen
                and self.cleared >= self.stages.index(self.event))

    def event_pending(self) -> bool:
        return self.event_open() or self.event_unseen()

    def finish_event(self) -> bool:
        """이벤트를 끝까지 봄 — 열 차례였으면 구간을 열고 값을 그 구간 시작으로. 봄 표시. 바뀌었으면 True."""
        if self.event_open():
            self.cleared += 1
            self.value = max(self.value, self.stages[self.cleared])
            self.taken, self.progress, self.progress_day = False, {}, ""
            self.event_seen = True
            self._open_free()
            return True
        if self.event_unseen():
            self.event_seen = True
            return True
        return False

    def set_value(self, value: int) -> None:
        """제작자가 바로 바꿈 — 그 값까지의 구간 퀘스트는 깬 것으로(50 → 25·50 깸), 받은 퀘스트는 새로."""
        self.value = max(0, min(self.max_value, int(value)))
        self.cleared = max(i for i, s in enumerate(self.stages) if s <= self.value)
        self.taken, self.progress, self.progress_day = False, {}, ""

    # ---- 하루 ------------------------------------------------------------------------------
    def _roll(self, today: str) -> None:
        if today != self.day:   # 자정이 지났다 → 오늘 값 초기화(점수·퀘스트 연속은 그대로)
            self.day, self.gained, self.game_points, self.action_points = today, 0, 0, 0
            self.game_minutes, self.pets_today = 0, 0

    def _add(self, amount: int) -> int:
        """하루 상한·멈추는 값 안에서 올림 → 실제로 오른 양. 이미 멈추는 값보다 높으면(제작자 값) 안 오르고 안 내려감."""
        room = min(amount, self.rules.daily_cap - self.gained, self.ceiling() - self.value)
        if room <= 0:
            return 0
        self.value += room
        self.gained += room
        self._open_free()
        return room

    def reward(self, amount: int) -> int:
        """미니게임 부탁을 끝까지 도와줌(minigame-spec 15-3절) — 하루 상한과 별도(오늘 오른 양에 안 셈), 멈추는 값은 그대로."""
        room = min(amount, self.ceiling() - self.value)
        if not GROWTH or room <= 0:
            return 0
        self.value += room
        self._open_free()
        return room

    def _lower(self, amount: int) -> None:
        self.value = max(self.value - amount, min(self.value, self.floor()))

    # ---- 점수 ------------------------------------------------------------------------------
    def action(self, kind: str, now: float, today: str) -> int:
        """행동 하나 — 25% 확률로 +1(5분 쿨다운·하루 6)."""
        if kind not in ACTIONS:
            raise ValueError(kind)
        if not GROWTH:
            return 0
        self._roll(today)
        if self.action_points >= self.rules.action_cap or now - self.last_action < self.rules.action_cooldown:
            return 0
        if self.rng.random() >= self.rules.action_chance:
            return 0
        got = self._add(1)
        if got:
            self.action_points += got
            self.last_action = now
        return got

    def corner_minute(self, today: str) -> int:
        """게임 중 구석에서 함께 1분 — 30분마다 +1(하루 4). 첫 퀘스트 조건에선 빠짐(8-4절)."""
        if not GROWTH:
            return 0
        self._roll(today)
        self.game_minutes += 1
        got = 0
        if self.game_minutes % max(1, self.rules.game_minutes) == 0 and self.game_points < self.rules.game_cap:
            got = self._add(1)
            self.game_points += got
        return got

    def launched(self, now: float, today: str) -> int:
        return self.action("launch", now, today)

    def alerted(self, now: float, today: str) -> int:
        return self.action("alert", now, today)

    def spoke(self, now: float, today: str) -> int:
        """말풍선 대사가 나옴."""
        return self.action("speech", now, today)

    def poked(self, now: float, today: str) -> int:
        """캐릭터를 찔러 봄(클릭) — 25 퀘스트 '찔러 보기' + 행동 점수."""
        if not GROWTH:
            return 0
        self._roll(today)
        self._mark("click", today)
        return self.action("click", now, today)

    def decay(self, missed_days: int) -> int:
        """앱을 missed_days일 안 켬 → 3일 넘은 날마다 −1(바닥 아래 없음). 줄어든 양."""
        if not GROWTH:
            return 0
        before = self.value
        self._lower(max(0, missed_days - self.rules.decay_after_days))
        return before - self.value

    def leave(self, today: str) -> int:
        """`이 캐릭터로 적용`으로 이 캐릭터를 떠남 → −3(하루 한 번, 바닥 아래 없음). 다시 오면 서운함 한 줄."""
        if not GROWTH:
            return 0
        self.sulky = True
        if self.left_day == today:
            return 0
        self.left_day = today
        before = self.value
        self._lower(self.rules.leave_penalty)
        return before - self.value

    def take_sulk(self) -> bool:
        """돌아왔을 때 서운함 대사를 할 차례인지(한 번만)."""
        sulky, self.sulky = self.sulky, False
        return sulky

    def penalize(self, now: float) -> bool:
        """반복 행동 −1(1분에 한 번만, 바닥 아래 없음). 짜증 낼 차례면 True."""
        if now - self.last_penalty < self.rules.penalty_gap:
            return False
        self.last_penalty = now
        if GROWTH:
            self._lower(self.rules.penalty)
        return True   # 짜증 반응은 쌓기를 꺼도 그대로

    def click(self, now: float) -> bool:
        """클릭 하나 기록. 10초 안 5번 이상이면 −1(짜증) → True."""
        window = self.rules.repeat_window
        self._clicks.append(now)
        while self._clicks and now - self._clicks[0] > window:
            self._clicks.popleft()
        if len(self._clicks) >= self.rules.repeat_clicks:
            self._clicks.clear()
            return self.penalize(now)
        return False

    def petted(self, now: float, today: str) -> str:
        """쓰다듬기를 끝까지 함 → 'gain'(25 퀘스트·행동 점수) / 'annoyed'(오늘 3번 채운 뒤 또 → −1) / 'none'."""
        self._roll(today)
        if self.pets_today < self.rules.pet_times:
            self.pets_today += 1
            if GROWTH:
                self._mark("pet", today)
                self.action("pet", now, today)
            return "gain"
        return "annoyed" if self.penalize(now) else "none"
