"""펫 동작 상태 머신(명세 2절 표) — Qt 없이 시각(초)·좌표만 받는다. 창(ui/pet_window.py)이 0.05초마다 tick.

좌표는 화면 논리 픽셀(Qt 좌표), pos = 발 밑 가운데. 키는 FIGURE_H(190, 화면 배율은 Qt 논리 픽셀이 이미 반영).

흐름
- 게임이 앞에 없으면(roam): 바닥(작업 표시줄 위)에서 서 있다가 가끔 걷는다.
- 게임이 앞이면(corner): 끌어서 정한 구석(없으면 바닥 오른쪽 끝)으로 걸어가 쪼그려 앉아 존다(졸림 ↔ 꾸벅 졸기(Zzz) ↔ 반쯤 뜸).
- 게임이 뒤로 가면 일어나 다시 돌아다닌다.
- 클릭: 서 있으면 놀람, 앉아 있으면 알아챔, 졸 때(Zzz)는 깜짝 깨어 일어남.
- 끌기: 끌려 다니기 → 놓으면 떨어져 착지 → 앉기 → 일어나기. 게임이 앞일 때 놓은 자리는 새 구석(저장).
- 쓰다듬기: 서 있을 때 머리 위를 좌우로 문지르면 알아챔 → 깜짝 → 부끄 → (문지르는 동안 반복) → 손 떼면 삐침.
- 알림: 앉아 있으면 알아챔, 서 있으면 알아챔(!) 한 번 + 말풍선.
- 말하기: 서 있을 때 말풍선이 뜨면 글자가 다 나올 때까지 분위기별 그림(보통=입 3단계·설명=손짓·생각=턱에 손·
  기쁨=웃음) → 말 끝 다묾 잠시 → 서 있기. 앉아 있으면 그림 그대로 말풍선만.
tick·입력은 사건 목록을 돌려준다: ("say", 상황) / ("say_text", 글) / ("click",) / ("pet_done",) /
("corner_minute",) / ("doze_pet",) — 말풍선·호감도·저장은 창이 처리한다. 몸 누름은 퀘스트 표시가 떠 있어도 언제나 평소 클릭
(퀘스트는 창이 머리 위 표시·말풍선 누름으로 — 사용자 12-29). 졸 때(Zzz) 머리를 문지르면 ("doze_pet",)
(깨지 않음 — 다래 50 퀘스트 칸).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field, replace

from . import egg as egg_mod
from . import floor_space

FIGURE_H = 190
WALK_SPEED = 45.0          # 논리 px/초(캐릭터 값이 없을 때)
# 캐릭터별 걷기(사용자 11-24 '걷기가 미끄러짐'): 속도 = 걷기 그림 한 바퀴 이동 거리 / 한 바퀴 시간이 되게.
# 한 바퀴 거리는 걷기 6장의 발 간격(접지 때 가장 넓은 폭 − 가장 좁은 폭, 190px 기준) × 2로 잼(11-24):
#   다래 48.7 → 97px, 아리아 60.0 → 120px, 이안 v2(11-24 다시 그림) 33.3 → 67px, 레나 60.0 → 120px.
# 걷기 8장(11-26): 한 바퀴 시간(다래 1.2초·나머지 1.32초)과 빠르기는 그대로, 장 수만 6 → 8
DARE_WALK_FRAME, DARE_WALK_SPEED = 0.15, 100.0   # 새 걷기 시트(11-25) 디딘 발이 장마다 약 31px(예전 25px — 80) → 100
ARIA_WALK_FRAME, ARIA_WALK_SPEED = 0.165, 90.0    # 1.32초 × 90 = 119px
IAN_WALK_FRAME, IAN_WALK_SPEED = 0.15, 66.0      # v3 걷기 8장(11-25) 1.2초 × 66 = 79px — 디딘 발이 한 바퀴에 원본 약 120px(그리기 80px)
# 캐릭터별 그리기 배율(사용자 11-24 B안 — 눈 사이 간격 Starline 45·이안 47·다래·아리아 53·레나 57로 얼굴이 달라 보임).
# 그림이 커지면 보폭도 커져 걷기 속도도 같은 배율(발 미끄러짐 방지).
STARLINE_SCALE, LENA_SCALE = 1.15, 0.95
LENA_WALK_FRAME, LENA_WALK_SPEED = 0.165, round(90.0 * LENA_SCALE, 1)    # 발 간격 60.0 → 120px(×0.95 = 114px), 1.32초 × 85.5
# 영상 걷기 14장 0.1초(11-27): 두 발 다 디딘 장(4·11)의 발 사이 47~64px(앞꿈치끼리 51~72) → 한 걸음 약 56px, 한 바퀴(1.4초)
# 두 걸음 약 112px × 1.15 = 129px → 92px/초
STARLINE_WALK_FRAME, STARLINE_WALK_SPEED = 0.1, round(112.0 * STARLINE_SCALE / 1.4, 1)
GRAVITY = 1800.0           # 떨어질 때 px/초²
DRAG_START = 6.0           # 이만큼 움직이면 클릭이 아니라 끌기
FRONT_DELAY = 1.0          # 게임이 앞으로 온 뒤 이만큼 지나야 구석으로(잠깐 전환 무시)
BACK_DELAY = 1.5
# 쓰다듬기 시작(사용자 11-24 '마우스만 지나가도 쓰다듬는 모션 — 최소 2번 이상 흔들어야'): 머리 위에서 한 방향으로
# RUB_MIN 이상 움직인 뒤 돌아설 때만 전환 1번(손 떨림 무시), 전환 RUB_REVERSALS번(좌→우→좌→우 = 왕복 2번)이 RUB_WINDOW 안
RUB_MIN = 20.0             # 논리 px(펫 키 190 기준)
RUB_REVERSALS = 3
RUB_WINDOW = 2.0
RUB_STOP = 0.9             # 이만큼 안 문지르면 손 뗀 것
IDLE_LINE = (240.0, 480.0)  # 혼잣말 간격(초) — 몇 분에 한 번
# 드문 기본 동작(기획 11-25 — 아리아 기지개·레나 마법 펑·Starline 재채기): 게임 밖 서 있기에서만 3~6분에 한 번, 1바퀴.
# 혼잣말·대기 동작과 겹치면 다음 차례로 미룸. 숫자는 설정(character.idle.rareGap)으로 바꿀 수 있음
RARE_GAP = (180.0, 360.0)
# 순간이동 '뿅'(기획 12-08 P2 — docs/characters/assets/공용/요청/P2_뿅/요청.md, 사용자 12-08 알파로 얹음): 돌아다니다 가끔 그 자리에서
# 뿅(가장 밝은 장에서 사라짐) → 같은 화면 무작위 자리에 뿅(가장 밝은 장에서 나타남). 효과 그림은 assets/effects/teleport(빌드
# scripts/build_teleport_effect — 12fps 8~56장, swap 24). 공중에 나타나면 Profile.teleport 방식대로(Starline 둥실·레나 떨어짐).
TP_FRAMES = tuple(range(8, 58, 2))
TP_FRAME = 1 / 12
TP_LEN = len(TP_FRAMES) * TP_FRAME                 # 효과 한 번 ≈2.1초
TP_SWAP_T = TP_FRAMES.index(24) * TP_FRAME          # 가장 밝은 장(24) — 출발은 여기서 숨김, 도착은 여기서 보임
TELEPORT_GAP = (180.0, 360.0)                       # 순간이동 간격(초, 무작위 — 3~6분, 사용자 12-08)
TP_AIR_CHANCE = 0.4                                 # 공중에 나타날 확률
TP_AIR = (0.4, 1.1)                                 # 공중 높이 = 그리는 서기 키(FIGURE_H × 배율) × 이 범위
TP_FLOAT_SPEED = 70.0                               # Starline 둥실 내려오기(논리 px/초)
TP_CLOUD_H = 1.1                                    # 그리는 구름 지름 = 서기 키 × 이 값(사용자 확인 렌더 12-08)
TP_CLOUD_Y = 0.6                                    # 구름 가운데 = 발 위 서기 키 × 이 값
TELEPORTING = ("tp_out", "tp_in", "tp_float")       # 순간이동 중(누르기·끌기 안 받음)
RARE_DEFER = 30.0          # 혼잣말이 곧 나올 차례면 이만큼 미룸
# 다래 엎드려 자기(기획 11-25 정정 — '구석에서는 자주 보이게'): 구석에 앉아 있는 동안 3~6분에 한 번 엎드려
# 20~40초 숨쉬다 다시 앉음(설정 character.idle.sleepGap·sleepHold)
SLEEP_GAP = (180.0, 360.0)
SLEEP_HOLD = (20.0, 40.0)
SLEEPING = ("sleep_down", "sleep_loop", "sleep_up")
SIT_ALT = ("crouch", "sit_loop", "sit_notice", "rise")
# 서서 하다 바닥에 앉아 쉬는 대기(아리아 옆으로 앉기, 사용자 12-01 '구석 말고 돌아다니다 가끔'): 앉기 → 앉아 있기(반복, Profile.idle_sit 초)
# → 일어나기 → 서기. 앉아 있는 중 클릭은 그때 장 그대로 말풍선만(sidesit_notice), 게임이 앞으로 오면 바로 일어나 구석으로
IDLE_SIT = ("sidesit", "sidesit_loop", "sidesit_notice", "sidesit_rise")   # 두 번째 앉는 자세가 있으면 '2' 짝으로 바꿔 그리는 상태
JOY_WAIT = 30.0             # 보스 처치 기쁨: 이 안에 서 있게 되지 못하면 조용히 넘김(기획 12-23)
LONG_HUNT = 7200.0         # 오래 사냥 중(앉아서 2시간마다)

# 동작 → (프레임, 한 장 시간(초)). loop=True면 반복
ANIMS: dict[str, tuple[tuple[str, ...], tuple[float, ...], bool]] = {
    "stand": (("stand_0",), (1.0,), True),
    "walk": (tuple(f"walk_{i}" for i in range(8)), (DARE_WALK_FRAME,) * 8, True),   # GPT 워크 8장(11-26 — 양발·팔 번갈아)
    "surprise": (("surprise_0", "surprise_1", "surprise_0", "surprise_1"), (0.22,) * 4, False),
    "drag": (tuple(f"drag_{i}" for i in range(4)), (0.18,) * 4, True),
    "fall": (("drag_0",), (1.0,), True),
    "land": (("land_0", "land_1", "land_2"), (0.2, 0.35, 0.6), False),
    "getup": (("getup_0", "getup_1", "getup_2"), (0.4, 0.3, 0.5), False),
    "pet_in": (("pet_0", "pet_1", "pet_2"), (0.45, 0.45, 0.5), False),
    "pet_loop": (("pet_3", "pet_4"), (0.45, 0.45), True),
    "pet_out": (("pet_5",), (1.6,), False),
    "alert": (("pet_0",), (1.5,), False),
    "crouch": (("crouch_0", "crouch_1", "crouch_2"), (0.25,) * 3, False),
    "sit_drowsy": (("sit_drowsy_0",), (5.0,), False),
    "sit_doze": (("sit_doze_0",), (8.0,), False),
    # 엎드려 자기(기획 11-25): 0 무릎 안고 졺 → 1 기울어짐 → 2 엎드림 → 3·4·5 숨쉬기 반복 → (게임 끝) 6 눈 비빔 → 7 하품 → 8 앉음
    "sleep_down": (("sleep_0", "sleep_1", "sleep_2"), (0.8, 0.7, 0.8), False),
    "sleep_loop": (("sleep_3", "sleep_4", "sleep_5", "sleep_4"), (1.3, 1.0, 1.3, 1.0), True),
    "sleep_up": (("sleep_6", "sleep_7", "sleep_8"), (0.8, 1.0, 0.8), False),
    "sit_half": (("sit_half_0",), (2.5,), False),
    "sit_notice": (("sit_notice_0",), (1.6,), False),
    "rise": (("rise_0", "rise_1", "rise_2"), (0.25,) * 3, False),
    "wake": (("wake_0", "wake_1", "wake_2", "wake_3"), (0.3, 0.5, 0.3, 0.6), False),
    # 말하기(사용자 11-24): 글자가 나오는 동안 분위기별 그림 → 다 나오면 말 끝 다묾 잠시 → 서 있기
    "talk_think": (("talk_think_0",), (1.0,), True),     # 생각·기쁨은 예전 그림 그대로(사용자 11-24)
    "talk_happy": (("talk_smile_0",), (1.0,), True),
}
TYPE_SECONDS = 0.07        # 말풍선 글자 한 자가 나오는 시간(창이 같은 값으로 한 글자씩 보여 줌)
READ_GAP = 0.6             # 앞 말풍선이 사라진 뒤 짧은 틈 — 그 전엔 다음 쓰다듬기 대사로 덮지 않음(QA 11-28, 사용자 12-06)
TALKING = ("talk", "talk_think", "talk_happy", "talk_end")
# 제작자 '모션 보기'(기획 12-09): 한 항목 = 이 상태들 그림을 차례로(있는 것만), 반복 상태는 PREVIEW_LOOPS번
PREVIEW_CHAIN = {"pet": ("pet_in", "pet_loop", "pet_out"), "talk": ("talk", "talk_end"), "drag": ("drag_in", "drag"),
                 "drag2": ("drag_in2", "drag2"), "crouch2": ("crouch2", "sit_loop2"),
                 "crouch": ("crouch", "sit_loop"), "sit_doze": ("sit_drowsy", "sit_doze"),
                 "sleep": ("sleep_down", "sleep_loop", "sleep_up"), "sidesit": ("sidesit", "sidesit_loop", "sidesit_rise")}
PREVIEW_LOOPS = 3
VISIT_HOLD = 6.0        # 화면 끝에 기대기를 보여 줄 때 기대 있는 시간(초)
PREVIEW_LONG = 4.0      # 한 바퀴가 이보다 긴 반복(아리아 말하기 14초 등)은 한 번만
PREVIEW_WALK = 160.0    # 걷기 보기 — 이만큼(논리 px) 걷고 섬
PREVIEW_DROP = 220.0    # 떨어지기·용 변신 보기 — 바닥 위 이 높이에서 시작
# 새 말하기(사용자 11-24 '말할 때 모션이 어색' — docs/character-pet-spec.md '말하기 모션 어색함'):
# 서 있기 → 사이(0.2초) → 입만 바꾸기(m1·m2·m1·base 0.2초씩, m2 때 1px 끄덕임) → 강조(한 문장 최대 1번) → base → 사이 → 서 있기.
# 그림은 늘 바로 바뀜(예전 덮기 전환은 포즈가 다른 두 그림이 겹쳐 잔상 — 사용자 11-24, QA ghost_survey로 없앰).
TALK_KEYS = ("base", "m1", "m2", "emph", "emph2", "blink", "mid")
MID_SECONDS = 0.2
MOUTH_SECONDS = 0.2
MOUTH_ORDER = ("m1", "m2", "m1", "base")
EMPH_SECONDS = (0.4, 0.2)   # 강조 손짓 → 완화
EMPH_MIN_CHARS = 12
BLINK_SECONDS = 0.13
BLINK_GAP = (3.0, 5.0)
END_BASE_SECONDS = 0.3
END_STEP_SECONDS = 0.2      # 말 끝 두 장(레나 end1·end2) 한 장 시간
SHAKE_SECONDS = 0.13        # 참는 중 좌우 1px 떨림 한 칸(레나)


def talk_set(prefix: str = "talk_") -> dict[str, str]:
    """말하기 한 벌(빌드 build_talk_frames의 이름) — base·m1·m2·emph·emph2·blink·mid."""
    return {key: f"{prefix}{key}_0" for key in TALK_KEYS}


def _end_steps(s: dict) -> tuple[tuple[str, float], ...]:
    """말 끝 시간표 — base 잠시 → 사이(기본) 또는 끝 두 장(레나 end1 → end2, 서기와 같은 자세)."""
    if "end1" in s:
        return (("base", END_BASE_SECONDS), ("end1", END_STEP_SECONDS), ("end2", END_STEP_SECONDS))
    return (("base", END_BASE_SECONDS), ("mid", MID_SECONDS))


def _talk_anims(sets) -> dict:
    """load_frames가 말하기 그림을 모두 읽게 하는 자리(재생은 Brain._talk_frame이 시간표로)."""
    names = tuple(name for s in sets for name in s.values())
    steps = [(s[k], d) for s in sets for k, d in _end_steps(s)]
    return {"talk": (names, (1.0,) * len(names), True),
            "talk_end": (tuple(n for n, _ in steps), tuple(d for _, d in steps), False)}


def _talk_preview(s: dict) -> tuple[tuple[str, ...], tuple[float, ...], bool]:
    """말하기 한 벌을 한 번 보여 주는 표(추억 칸·모션 보기 'talk2' — 상태 아님): 사이 → 입 두 바퀴 → 강조 → 깜빡 → 끝.
    둘째 벌 그림을 읽게 하는 자리이기도 함."""
    steps = [(s["mid"], MID_SECONDS), *((s[k], MOUTH_SECONDS) for k in MOUTH_ORDER * 2), (s["emph"], EMPH_SECONDS[0]),
             (s["emph2"], EMPH_SECONDS[1]), (s["base"], MOUTH_SECONDS), (s["blink"], BLINK_SECONDS),
             *((s[k], d) for k, d in _end_steps(s))]
    return tuple(n for n, _ in steps), tuple(d for _, d in steps), False


DARE_TALK = (talk_set(),)
ANIMS.update(_talk_anims(DARE_TALK))
SITTING = ("crouch", "sit_drowsy", "sit_doze", "sit_half", "sit_notice") + SLEEPING
STANDING = ("stand", "walk", "hairstroke", "watch", "flame", "laugh", "chin", "rampage", "tidy", "tidy2", "think", "neck", "ahem", "stretch", "nod", "fidget", "candy", "spell", "memo", "papers", "yawn", "behind", "wave", "hum", "magic", "sneeze", "motion",
            "lookup", "bird", "cross", "cross2",
            "whisper", "lullaby", "knit", "babywave", "handwarm", "holdsneeze", "breath", "rift", "hips", "caught", "snack", "boo", "cheer", "mimic", "tease_snack")   # 서서 대기 동작(아리아 머리 쓰다듬기·이안 시계 보기)도 서 있는 것
# 그 동작 동안만 펫 창을 키우는 동작(Starline 차원 균열 — 기획 12-11 S4, 균열이 키의 약 1.7배·발 밑 55px): 평소 창 크기·클릭 자리는
# 그대로(ui/pet_window._big_size, scripts/frame_below가 below에서 뺌)
BIG_STATES = ("rift",)
UPRIGHT = STANDING + TALKING   # 서 있는 자세(클릭 놀람·쓰다듬기·알림 알아챔이 되는 상태)
# 한 번 도는 동작이 끝나면 다음 동작
_NEXT = {"surprise": "stand", "land": "getup", "getup": "stand", "pet_in": "pet_loop", "pet_out": "stand",
         "alert": "stand", "crouch": "sit_drowsy", "sit_drowsy": "sit_doze", "sit_doze": "sit_half",
         "sleep_down": "sleep_loop", "sleep_up": "rise",
         "sit_half": "sit_drowsy", "sit_notice": "sit_drowsy", "rise": "stand", "wake": "stand",
         "talk_end": "stand"}


@dataclass(frozen=True)
class Profile:
    """캐릭터마다 다른 것 — 그림(동작 → 프레임), 다음 동작, 앉은 상태들, 졸기 유무, 서서 대기 동작(아리아 머리 쓰다듬기)."""
    anims: dict
    next_map: dict
    sitting: tuple[str, ...]
    sit_state: str                        # 쪼그려 앉은 뒤 들어가는 앉아 있기 상태
    doze_state: str | None = None         # Zzz를 그리고 클릭하면 깜짝 깨는 상태(없으면 졸지 않음)
    idle_extra: str | None = None         # 가만히 서 있는 동안 가끔 하는 동작(서 있기와 번갈아)
    idle_variants: tuple[str, ...] = ()   # 그 동작 대신 고를 다른 대기 동작들(Starline 영상판 웃음·턱괴기 — 셋 중 무작위, 11-27)
    idle_gap: tuple[float, float] = (8.0, 15.0)   # 그 동작 사이 간격(초, 무작위)
    idle_laps: tuple[int, int] = (1, 2)            # 한 번에 몇 바퀴
    talk_after_surprise: bool = False     # 클릭 반응(짧은 그림) 뒤 말풍선이 아직 나오는 중이면 말하기로 이어감
    click_talks: bool = False             # 서서 클릭 = 놀람 그림 없이 바로 말하기(이안, 사용자 11-24)
    walk_speed: float = WALK_SPEED        # 걷는 빠르기(논리 px/초) — 걷기 그림 한 바퀴 거리에 맞춤
    talk_sets: tuple = ()                 # 말하기 그림 벌(아리아는 A·B — 말 한 번마다 무작위)
    talk2_stage: int = 0                  # 둘째 말하기 벌부터 섞이기 시작하는 호감도 구간(베르타 25·비요른 50) — 그 전엔 첫 벌만
    pet_shake: bool = False               # 쓰다듬기 참는 중 좌우 1px 떨림(레나)
    pet_finish: bool = False              # 쓰다듬기 끝(pet_out = 한 회차 전체)을 지금 반복 장부터 이어 끝까지(베르타 R10-3 — 기획 12-06)
    rare_extra: str | None = None         # 드문 기본 동작(게임 밖 서 있기에서 3~6분에 한 번, 1바퀴)
    rare_gap: tuple[float, float] = RARE_GAP
    rare_say: tuple[int, str] | None = None   # 드문 동작 그 프레임에서 말풍선 상황(Starline 재채기 4번 '누가 내 욕하나?')
    idle_say_alt: dict | None = None   # 같은 동작에서 다른 장면에 맞는 말 — (장 번호, 상황, 나올 확률). 한 번 재생에 idle_say와 둘 중 하나만(모나 과자 메롱)
    idle_say: dict | None = None   # 대기 동작 → (그 장 번호, 말풍선 상황) — 한 번 재생에 한 번, 동작은 끊기지 않음(Starline 힘 폭주 11-30)
    idle_sit: tuple[float, float] | None = None   # 바닥에 앉아 쉬는 대기(IDLE_SIT)의 앉아 있는 시간(초, 무작위) — anims에 sidesit 있을 때
    sleep_gap: tuple[float, float] | None = None    # 다래: 구석에 앉아 있는 동안 엎드려 자기 간격(없으면 안 함)
    sleep_hold: tuple[float, float] = SLEEP_HOLD    # 엎드려 숨쉬는 시간
    sit_settle: tuple | None = None       # 앉은 반복 들어갈 때 아래(앉기 끝 높이)에서 서서히 제자리로: (내려 둔 px — 키 190 기준, 초).
    #                                       Starline 영상판 — 앉은 장은 일어나기 첫 장 높이에 그려 두고 들어갈 때만 서서히 뜸(QA 11-28)
    sit_float: tuple | None = None        # 앉아 있을 때 떠 있기(레나 마법, 사용자 11-26): (올림 px, 둥둥 ±px, 주기 초, 오르내림 초) — 키 190 기준
    notice_holds: bool = False            # 앉아서 클릭(sit_notice) 동안 그때 보이던 장 그대로, 끝나면 반복을 멈춘 자리부터(Starline
    #                                       영상판 — 마법진 왕복 중 떠 있는 높이가 장마다 달라 처음부터 다시 하면 28px 튐, QA 11-27)
    walk_faces_left: bool = False         # 걷기 그림이 왼쪽을 봄(오른쪽으로 갈 때 뒤집음) — 지금 다섯 캐릭터 모두 오른쪽 보는 그림
    egg: bool = False                     # 따라다니는 알(베르타, 기획 12-05 — character/egg.py)
    egg_idle: bool = False                # 대기 동작 후보에 앉아서 알 쓰다듬기(베르타 R18 — 기획 12-06, ♥300은 R18-0 알 없이 앉아 쉬기)
    # 호감도 반응 문턱(affinity.WARM_BY_KEY — 비요른 ♥200, 기획 12-07): 넘으면 이 동작 표로 바꾸고(쓰다듬기 B9 → B9-2) 대기 후보에
    # warm_idle 중 그림이 있는 것을 더함. 구간이 아니라 오름 연출 없음. warmed()가 만들고 cool에 원래 것을 둠(값이 내려가면 되돌림)
    warm_anims: dict | None = None
    warm_idle: tuple[str, ...] = ()
    warm: bool = False
    cool: tuple | None = None             # (anims, idle_variants) — 문턱 넘기 전 것
    teleport: tuple[str, str] | None = None   # 순간이동(효과 색 assets/effects/teleport/<색>, 공중 등장 'float' 둥실·'fall' 떨어짐)
    # 호감도 구간 뒤에만 섞이는 대기 동작(베르타 R20~R23 — 기획 12-11): (상태, 그 구간) — Brain.stage(그 구간 퀘스트를 깸)가 닿아야 고름
    stage_idle: tuple[tuple[str, int], ...] = ()
    edge_lean: bool = False               # 구석 두 번째 자세가 화면 끝에 등을 기대는 것(모나) — 끝에 붙어 서고 왼쪽 끝에서는 뒤집음
    # 구석·끌기의 두 번째 그림('2' 짝)이 무작위로 섞이기 시작하는 호감도 구간(모나 ♥75 기대기·♥150 늘어짐 — 기획 12-28, 교체가 아니라 섞음)
    alt_sit_stage: int = 0
    alt_drag_stage: int = 0
    land2_say: int = 0                    # 두 번째 착지(land2)에서 '놓았을 때' 말을 하는 장 번호 — 비틀거림이 끝나 두 발로 선 뒤(모나 MO26)
    # 두 번째 착지에서 튈 때마다 옆으로 — (발이 뜬 첫 장, 다시 닿는 장, 그 사이 움직일 x px·오른쪽 +). 발이 닿은 장에서는 안 움직임
    land2_hops: tuple[tuple[int, int, float], ...] = ()
    lying_click_up: bool = False          # 엎드려 자는 중 클릭 = 엎드려 깨기(sleep_up) — 다래 영상판(사용자 12-10), 시트판은 깨기
    scale: float = 1.0                    # 그리기 배율(사용자 11-24 B안 — 얼굴 크기 맞춤: Starline 1.15·레나 0.95). 그림 파일은 그대로

    @property
    def idle_states(self) -> tuple[str, ...]:
        return (self.idle_extra, *self.idle_variants) if self.idle_extra else ()

    def warmed(self, on: bool) -> Profile:
        """호감도 문턱 위(on)/아래 프로필 — warm_anims가 없으면 그대로. 대기 동작(warm_idle)은 그림이 있는 것만 더함(영상 오기 전엔 자리만)."""
        from dataclasses import replace
        if not self.warm_anims or on == self.warm:
            return self
        if not on:
            anims, variants = self.cool
            return replace(self, anims=anims, idle_variants=variants, warm=False, cool=None)
        anims = {**self.anims, **self.warm_anims}
        extra = tuple(s for s in self.warm_idle if s in anims and s not in self.idle_variants)
        return replace(self, anims=anims, idle_variants=(*self.idle_variants, *extra) if self.idle_extra else self.idle_variants,
                       warm=True, cool=(self.anims, self.idle_variants))

    def with_timing(self, raw) -> Profile:
        """설정 값(config character.idle {gap: [최소, 최대], laps: [최소, 최대]})으로 대기 동작 시간 덮어쓰기."""
        from dataclasses import replace

        def pair(value, kind, low):
            if (isinstance(value, list) and len(value) == 2
                    and all(isinstance(v, (int, float)) and not isinstance(v, bool) and v >= low for v in value)
                    and value[0] <= value[1]):
                return (kind(value[0]), kind(value[1]))
            return None
        if not isinstance(raw, dict):
            return self
        gap, laps = pair(raw.get("gap"), float, 1.0), pair(raw.get("laps"), int, 1)
        rare, sleep = pair(raw.get("rareGap"), float, 30.0), pair(raw.get("sleepGap"), float, 30.0)
        hold = pair(raw.get("sleepHold"), float, 5.0)
        return replace(self, idle_gap=gap or self.idle_gap, idle_laps=laps or self.idle_laps,
                       rare_gap=rare or self.rare_gap,
                       sleep_gap=(sleep or self.sleep_gap) if self.sleep_gap else None,
                       sleep_hold=hold or self.sleep_hold)


# 예전 시트 그림 다래 — 착장(프릴 잠옷·오프숄더)은 영상판 그림이 없어 이 프로필 그대로(기획 11-28, profile_for)
DARE_SHEET = Profile(ANIMS, _NEXT, SITTING, "sit_drowsy", doze_state="sit_doze", walk_speed=DARE_WALK_SPEED,
                     talk_sets=DARE_TALK, sleep_gap=SLEEP_GAP)

# 아리아(docs/characters/아리아.md): 졸기·자다 깨기 없음 — 구석에서 머리를 안고 앉아 웃음(0 길게 → 3 → 0 → 1 → 2 → 0),
# 앉아서 클릭 = 웃음 프레임. 서 있기 두 자세 번갈아 + 가만히 서 있는 동안 가끔 머리 쓰다듬기(사용자 11-24).
ARIA_ANIMS = {
    "stand": (("stand_0", "stand_1"), (2.2, 2.2), True),
    "walk": (tuple(f"walk_{i}" for i in range(8)), (ARIA_WALK_FRAME,) * 8, True),   # GPT 워크 8장(11-26 — 양발·팔 번갈아)
    "surprise": (tuple(f"surprise_{i}" for i in range(4)), (0.22,) * 4, False),
    "drag": (("drag_0", "drag_1"), (0.25, 0.25), True),
    "fall": (("drag_1",), (1.0,), True),
    "land": (("land_0", "land_1", "land_2"), (0.2, 0.35, 0.6), False),
    "getup": (("getup_0", "getup_1", "getup_2"), (0.4, 0.3, 0.5), False),
    "pet_in": (("pet_0", "pet_1"), (0.45, 0.45), False),
    "pet_loop": (("pet_2", "pet_3", "pet_4"), (0.45,) * 3, True),
    "pet_out": (("pet_5",), (1.6,), False),
    "alert": (("pet_0",), (1.5,), False),
    "crouch": (("crouch_0", "crouch_1", "crouch_2"), (0.25,) * 3, False),
    "sit_loop": (("sit_0", "sit_3", "sit_0", "sit_1", "sit_2", "sit_0"), (3.0, 0.6, 1.5, 0.8, 0.8, 1.5), True),
    "sit_notice": (("sit_1",), (1.6,), False),
    "rise": (("rise_0", "rise_1", "rise_2"), (0.25,) * 3, False),
    "hairstroke": (("hair_0", "hair_1", "hair_2", "hair_3"), (0.9, 0.33, 0.33, 0.34), True),
    "talk_happy": (("talk_happy_0", "talk_happy_1", "talk_laugh_0"), (0.3,) * 3, True),  # 기쁨은 예전 그림
    "stretch": (tuple(f"stretch_{i}" for i in range(6)), (0.5, 0.5, 1.0, 0.7, 0.6, 0.5), False),   # 기지개(11-25)
}
ARIA_TALK = (talk_set("talk_a_"), talk_set("talk_b_"))   # 머리 다발 잡고 말하기(A)·두 손 모음(B)
ARIA_ANIMS.update(_talk_anims(ARIA_TALK))
# 예전 시트 그림 아리아 — 착장(티셔츠·여름 드레스)은 영상판 그림이 없어 이 프로필 그대로(기획 11-29, profile_for)
ARIA_SHEET = Profile(ARIA_ANIMS,
               {"surprise": "stand", "land": "getup", "getup": "stand", "pet_in": "pet_loop", "pet_out": "stand",
                "alert": "stand", "crouch": "sit_loop", "sit_notice": "sit_loop", "rise": "stand", "talk_end": "stand",
                "stretch": "stand"},
               ("crouch", "sit_loop", "sit_notice"), "sit_loop", idle_extra="hairstroke",
               walk_speed=ARIA_WALK_SPEED, talk_sets=ARIA_TALK, rare_extra="stretch")
# 이안(docs/characters/이안.md): 졸기 없음·놀람 그림 없음(서서 클릭 = 바로 말하기 — 사용자 11-24),
# 서 있기 ↔ 시계 보기 번갈아, 떨어지면 두 발 착지 → 바로 서기(엉덩방아·일어나기 없음), 알림 = 시계 가리키며 말함.
IAN_ANIMS = {
    "stand": (("stand_1",), (1.0,), True),
    "walk": (tuple(f"walk_{i}" for i in range(8)), (IAN_WALK_FRAME,) * 8, True),   # v3 8장(11-25 — 양발 번갈아)
    "surprise": (("pet_0",), (0.5,), False),
    "drag": (tuple(f"drag_{i}" for i in range(4)), (0.18,) * 4, True),
    "fall": (("fall_0",), (1.0,), True),  # 사용자 11-24: 두 장을 번갈면 두근거려 보여 한 장만
    "land": (("land_0", "land_1", "land_2"), (0.2, 0.3, 0.4), False),
    "pet_in": (("pet_0", "pet_1"), (0.45, 0.45), False),
    "pet_loop": (("pet_2", "pet_3", "pet_4"), (0.45,) * 3, True),
    "pet_out": (("pet_5",), (1.6,), False),
    "alert": (tuple(f"talk_alert_{i}" for i in range(6)), (0.3,) * 6, False),
    "crouch": (("crouch_0", "crouch_1", "crouch_2"), (0.25,) * 3, False),
    "sit_loop": (("sit_0", "sit_1", "sit_2", "sit_3"), (3.0, 0.8, 0.8, 0.8), True),
    "sit_notice": (("sit_0",), (1.2,), False),
    "rise": (("rise_0", "rise_1", "rise_2"), (0.25,) * 3, False),
    "watch": (("watch_0", "watch_1", "watch_2", "watch_3"), (0.25, 0.25, 1.0, 0.25), True),
}
IAN_TALK = ({**talk_set(), "end1": "talk_end1_0", "end2": "talk_end2_0"},)   # v2: 말 끝 두 장(레나와 같은 틀)
IAN_ANIMS.update(_talk_anims(IAN_TALK))
# 예전 시트 그림 이안 — 착장(넥타이 조끼·길드 정복)은 영상판 그림이 없어 이 프로필 그대로(기획 11-29, profile_for)
IAN_SHEET = Profile(IAN_ANIMS,
              {"surprise": "stand", "land": "stand", "pet_in": "pet_loop", "pet_out": "stand", "alert": "stand",
               "crouch": "sit_loop", "sit_notice": "sit_loop", "rise": "stand", "talk_end": "stand"},
              ("crouch", "sit_loop", "sit_notice"), "sit_loop", idle_extra="watch", idle_laps=(1, 1),
              click_talks=True, walk_speed=IAN_WALK_SPEED, talk_sets=IAN_TALK)
# 레나(docs/characters/레나.md·기획 11-24): 졸기·대기 동작 없음, 서서 클릭 = 바로 말하기(이안과 같음),
# 떨어지기 한 장 → 착지 4장(엎어짐·일으킴·옷 털기·팔짱) → 서기, 쓰다듬기 참는 중 1px 떨림 → '흥' → 서기,
# 앉아 있기 0 길게 + 가끔 발끝 까딱·한숨·깜빡임, 말 끝은 사이 대신 끝 두 장.
LENA_ANIMS = {
    "stand": (("stand_0",), (1.0,), True),
    "magic": (tuple(f"magic_{i}" for i in range(6)), (0.5, 0.6, 0.6, 0.8, 0.7, 0.6), False),   # 마법 연습 펑(11-25)
    "walk": (tuple(f"walk_{i}" for i in range(8)), (LENA_WALK_FRAME,) * 8, True),   # GPT 워크 8장(11-26 — 양발·팔 번갈아)
    "surprise": (("stand_0",), (0.3,), False),   # click_talks라 쓰지 않음(자리만)
    "drag": (tuple(f"drag_{i}" for i in range(4)), (0.18,) * 4, True),
    "fall": (("fall_0",), (1.0,), True),
    "land": (("land_0", "land_1", "land_2", "land_3"), (0.6, 0.35, 0.5, 0.8), False),
    "pet_in": (("pet_0", "pet_1"), (0.4, 0.4), False),
    "pet_loop": (("pet_2", "pet_3", "pet_4"), (0.45,) * 3, True),
    "pet_out": (("pet_5",), (1.6,), False),
    "alert": (("talk_emph_0",), (1.5,), False),   # 손가락으로 짚으며 알림
    "crouch": (("crouch_0", "crouch_1", "crouch_2"), (0.25,) * 3, False),
    # 눈을 옆으로 흘기는 sit_2는 뺌(사용자 11-25 '눈이 움직인다' → '3프레임째만 빼면') — 그 시간은 앞뒤 sit_0에 합쳐 주기 15초 그대로
    # 윙크(sit_3)는 한 주기에 한 번 0.8초(사용자 11-26 '휙 지나간다 — 몇 프레임 보여 주면 자연스러울 것')
    "sit_loop": (("sit_0", "sit_1", "sit_0", "sit_3", "sit_0"),
                 (3.5, 0.8, 3.0, 0.8, 6.9), True),
    "sit_notice": (("sit_0",), (1.2,), False),    # 앉아서 클릭 = 그림 그대로(말풍선만)
    "rise": (("rise_0", "rise_1", "rise_2"), (0.25,) * 3, False),
}
LENA_TALK = ({**talk_set(), "end1": "talk_end1_0", "end2": "talk_end2_0"},)
LENA_ANIMS.update(_talk_anims(LENA_TALK))
# 예전 시트 그림 레나 — 착장(빨간 원피스·연구실 차림)은 영상판 그림이 없어 이 프로필 그대로(기획 11-28, profile_for)
LENA_SHEET = Profile(LENA_ANIMS,
               {"surprise": "stand", "land": "stand", "pet_in": "pet_loop", "pet_out": "stand", "alert": "stand",
                "crouch": "sit_loop", "sit_notice": "sit_loop", "rise": "stand", "talk_end": "stand", "magic": "stand"},
               ("crouch", "sit_loop", "sit_notice"), "sit_loop", click_talks=True, walk_speed=LENA_WALK_SPEED,
               talk_sets=LENA_TALK, pet_shake=True, scale=LENA_SCALE, sit_float=(14.0, 3.0, 2.4, 0.4), rare_extra="magic")
# Starline(docs/characters/Starline.md, 기획 11-24): 졸기 없음, 서 있기 한 장(B안 긴 체형), 가만히 서 있으면 가끔
# 손바닥 불꽃(아리아 머리 쓰다듬기·이안 시계와 같은 틀), 서서 클릭 = 바로 말하기, 착지 3장 → 서기,
# 쓰다듬기 귀 젖힘 → 걷어내기 반복 → 손 털고 씩, 구석은 앉기 → 마법진 돌리기 반복 → 일어나기, 말 끝 두 장.
V = 0.1   # Starline 영상판(11-27) — 모든 장 0.1초 간격으로 만들어짐
# 앉은 반복(sit_*) 발은 일어나기 첫 장 높이(저장 px −75)에 그려 둠 — 앉기 끝(crouch_15, −28)과 47 저장 px 차이 → 키 190 기준
# 47 × 190 / 524(저장 서기 키) ≈ 17px를 들어갈 때 1.5초에 걸쳐 올라감(scale 1.15는 float_offset에서 곱함)
STARLINE_SIT_DROP = round(47 * 190 / 524, 2)


def _v(prefix: str, indices) -> tuple[tuple[str, ...], tuple[float, ...]]:
    names = tuple(f"{prefix}_{i}" for i in indices)
    return names, (V,) * len(names)


STARLINE_ANIMS = {
    "stand": (*_v("stand", range(30)), True),   # 숨쉬기·흔들림·깜빡임 30장 반복
    "walk": (*_v("walk", range(14)), True),     # 영상 걷기 14장(한 바퀴 1.4초)
    "surprise": (("stand_0",), (0.3,), False),   # click_talks라 쓰지 않음(자리만)
    "drag": (*_v("drag", (6, 7, 8, 9, 14, 15, 16, 17)), True),   # 10~13은 귀 끝이 잘려 뺌
    "fall": (("land_4",), (1.0,), True),
    "land": (*_v("land", range(12, 30)), False),
    "pet_in": (*_v("pet", range(7)), False),
    "pet_loop": (*_v("pet", range(7, 21)), True),
    "pet_out": (*_v("pet", range(21, 30)), False),
    "alert": (("talk_emph_0",), (1.5,), False),   # 손가락 튕기며 알림
    "crouch": (*_v("crouch", range(16)), False),   # 웅크려 앉아 손가락 듦
    "sit_loop": (*_v("sit", range(30)), True),   # 마법진 한 바퀴 반복 영상 8b 00→29(기획 11-28 — 예전 crouch 16→29→17 왕복은 한 바퀴가 안 돎)
    "sit_notice": (("sit_0",), (1.2,), False),    # 앉아서 클릭 = 그림 그대로(말풍선만, notice_holds로 그때 장)
    "rise": (*_v("rise", range(30)), False),   # 첫 장 = 앉기 끝 장
    "flame": (*_v("flame", range(30)), False),   # 대기 불꽃·웃음·턱괴기(서기 → 서기) 셋 중 무작위
    "laugh": (*_v("laugh", range(30)), False),
    "chin": (*_v("chin", range(30)), False),
    "rampage": (*_v("rampage", range(30)), False),   # 새 대기(11-30): 힘이 폭주하는 척하다 '장난이야~'(서기 → 서기)
    "tidy": (*_v("tidy", range(30)), False),         # 옷매무새 — 어깨 금장(대기, 12-08)
    "tidy2": (*_v("tidy2", range(30)), False),       # 옷매무새 — 소매·팔찌(대기, 12-08)
    "rift": (*_v("rift", range(30)), False),         # 차원 균열 장난(대기, 기획 12-11 S4 — 이 동안만 창이 큼, BIG_STATES)
    # 큰 재채기: 22번(두리번 시작)에서 말풍선 '누가 내 욕하나?'
    "sneeze": (*_v("sneeze", range(30)), False),
    "joy": (*_v("joy", range(30)), False),   # 기쁨 S61(기획 12-23 — 미니게임 완료·보스 처치 때 한 번, 대기 무작위 아님 — 다른 캐릭터도 같음)
}
STARLINE_TALK = ({**talk_set(), "end1": "talk_end1_0", "end2": "talk_end2_0"},)
STARLINE_ANIMS.update(_talk_anims(STARLINE_TALK))
STARLINE_ANIMS.update({k: STARLINE_ANIMS["stand"] for k in TELEPORTING})   # 순간이동 중 보이는 동안은 서 있기 그림
STARLINE = Profile(STARLINE_ANIMS,
                   {"surprise": "stand", "land": "stand", "pet_in": "pet_loop", "pet_out": "stand", "alert": "stand",
                    "crouch": "sit_loop", "sit_notice": "sit_loop", "rise": "stand", "talk_end": "stand",
                    "sneeze": "stand", "flame": "stand", "laugh": "stand", "chin": "stand",
                    "rampage": "stand", "tidy": "stand", "tidy2": "stand", "rift": "stand", "joy": "stand"},
                   ("crouch", "sit_loop", "sit_notice"), "sit_loop", idle_extra="flame",
                   idle_variants=("laugh", "chin", "rampage", "tidy", "tidy2", "rift"),
                   idle_laps=(1, 1),   # 대기 불꽃·웃음(새 영상 11-28)·턱괴기 셋 중 무작위
                   click_talks=True, walk_speed=STARLINE_WALK_SPEED, talk_sets=STARLINE_TALK, scale=STARLINE_SCALE,
                   rare_extra="sneeze", rare_say=(22, "sneeze"), notice_holds=True, teleport=("gold", "fall"),
                   # 힘 폭주 대사(사용자 11-30): 0.07초/자 — 2번 장(0.2초)에서 시작하면 '라고'(19자 뒤)가 15번 장(표정 풀림 15~17)
                   idle_say={"rampage": (2, "rampage"), "rift": (2, "rift")},   # 차원 균열도 2번 장(손 들며 부르는 척, 12-11)
                   sit_settle=(STARLINE_SIT_DROP, 1.5))
# 다래 영상판(기획 11-28 — docs/status.md '다래 영상판 원본크기·DEV 넘김', scripts/build_dare_video): 원본크기 30장 0.1초.
# 그리기 배율은 Starline과 같음 — 화면 px/저장 px = 190 × 1.15 / 524(Starline 서기 상자)이 되게 다래 서기 상자 412에 맞춤
# (다래 키 ≈ Starline × 0.787, 머리 크기 같음). 걷기(새 W_걷기2, 링 닫힌 고리 — 기획 11-29): 디딘 발 가운데가 장마다 약
# 10.4 저장 px 뒤로(Starline 같은 잼 19.2) → Starline 걷기 빠르기 × 10.4/19.2.
DARE_STAND_H = 412
DARE_SCALE = round(STARLINE_SCALE * DARE_STAND_H / 524, 4)
DARE_WALK_V_SPEED = round(STARLINE_WALK_SPEED * 10.4 / 19.2, 1)


def _r(prefix: str, a: int, b: int) -> tuple[int, ...]:
    """a → b → a 쪽으로 되돌아오는 왕복 반복(끝 장 두 번 안 겹침): 4~21 → 4…21, 20…5."""
    return (*range(a, b + 1), *range(b - 1, a, -1))


DARE_ANIMS = {
    "stand": (*_v("stand", range(30)), True),
    "walk": (*_v("walk", range(12, 28)), True),        # 오른쪽 보는 옆모습 16장(왼쪽은 창이 뒤집음) — 새 걷기 W_걷기2(11-29)
    "surprise": (*_v("surprise", range(30)), False),
    "alert": (*_v("surprise", range(30)), False),
    "pet_in": (*_v("pet", range(4)), False),
    "pet_loop": (*_v("pet", _r("pet", 4, 21)), True),
    "pet_out": (*_v("pet", range(22, 30)), False),
    "drag_in": (*_v("drag", range(14)), False),        # D17 새 끌기(11-30): 옷깃에 들려 올라가 자리 잡음(한 번) → drag
    "drag": (*_v("drag", range(14, 34)), True),        # 옷깃에 대롱대롱 매달려 좌우 흔들림 반복(끝→처음 차 19.6 < 이웃 21.2)
    "fall": (("land_8",), (1.0,), True),               # D18 새 착지(11-30): 다리 들고 놀라 떨어지는 장
    "land": (*_v("land", range(9, 40)), False),        # 엉덩방아 → 앉아 눈 비빔 → 일어남(31장 3.1초)
    "crouch": (*_v("crouch", range(21)), False),
    "sit_loop": (*_v("crouch", range(21, 28)), True),   # 구석에서 꾸벅 졸기 반복(Zzz·클릭하면 깨기)
    "sit_notice": (("crouch_21",), (1.2,), False),      # 앉아서 알림 = 그때 장 그대로(notice_holds), 말풍선만
    "sleep_down": (*_v("sleep", range(20)), False),
    "sleep_loop": (*_v("sleep", range(20, 28)), True),
    "sleep_up": (*_v("sleepup", range(30)), False),     # 엎드려 있다 깨어 일어나 섬
    "wake": (*_v("wake", range(30)), False),            # 앉아 졸다 깨어 일어나 섬
    "rise": (*_v("wake", range(30)), False),            # 게임 끝 — 졸다 깨어 일어남(기획 11-28 DEV 질문 답: 20~29는 자세가 툭 바뀜)
    # 서 있기 대기 넷(기획 12-08 — 40장 4초, 첫·끝 = 서기, 기본·프릴 잠옷 같은 이름) — 넷 중 무작위 한 번
    "nod": (*_v("nod", range(40)), False),
    "fidget": (*_v("fidget", range(40)), False),
    "stretch": (*_v("stretch", range(40)), False),
    "candy": (*_v("candy", range(40)), False),
    "joy": (*_v("joy", range(40)), False),   # 기쁨 D64
}
DARE_V_TALK = (talk_set(),)
DARE_ANIMS.update(_talk_anims(DARE_V_TALK))
DARE = Profile(DARE_ANIMS,
               {"surprise": "stand", "alert": "stand", "land": "stand", "pet_in": "pet_loop", "pet_out": "stand",
                "crouch": "sit_loop", "sit_notice": "sit_loop", "sleep_down": "sleep_loop", "sleep_up": "stand",
                "wake": "stand", "rise": "stand", "talk_end": "stand",
                "nod": "stand", "fidget": "stand", "stretch": "stand", "candy": "stand", "joy": "stand"},
               ("crouch", "sit_loop", "sit_notice") + SLEEPING, "sit_loop", doze_state="sit_loop",
               idle_extra="nod", idle_variants=("fidget", "stretch", "candy"), idle_laps=(1, 1),
               walk_speed=DARE_WALK_V_SPEED, talk_sets=DARE_V_TALK, sleep_gap=SLEEP_GAP, notice_holds=True,
               lying_click_up=True, scale=DARE_SCALE)
# 레나 영상판(기획 11-28 — docs/status.md '레나 원본크기', scripts/build_lena_video): 원본크기 30장 0.1초, 그리기 배율은
# Starline·다래와 같은 화면 px/저장 px(예전 LENA_SCALE 0.95는 착장 시트만). 걷기: 디딘 발 가운데가 장마다 약 11.3 저장 px
# 뒤로(Starline 같은 잼 19.2) → Starline 걷기 빠르기 × 11.3/19.2.
LENA_STAND_H = 407
LENA_V_SCALE = round(STARLINE_SCALE * LENA_STAND_H / 524, 4)
LENA_V_WALK_SPEED = round(STARLINE_WALK_SPEED * 11.3 / 19.2, 1)
LENA_V_ANIMS = {
    "stand": (*_v("stand", _r("stand", 0, 29)), True),   # 0→29→1 왕복(끝 장 머리가 3px 낮아 0→29 반복은 이음이 튐)
    "walk": (*_v("walk", range(10, 25)), True),         # 오른쪽 보는 옆모습 15장
    "surprise": (("stand_0",), (0.3,), False),          # click_talks라 쓰지 않음(자리만)
    "alert": (("talk_alert_0",), (1.5,), False),        # 검지 세운 장(L3 14번)
    "pet_in": (*_v("pet", range(6)), False),
    "pet_loop": (*_v("pet", range(6, 12)), True),        # 눈 질끈 감고 떠는 구간(영상이 떨어서 pet_shake 끔)
    "pet_out": (*_v("pet", range(12, 30)), False),
    "drag_in": (*_v("drag", range(8)), False),           # 잡히면 한 번(매달리기 시작) → drag
    "drag": (*_v("drag", _r("drag", 8, 29)), True),       # 다리 걷어차며 매달림 왕복
    "fall": (("land_7",), (1.0,), True),
    "land": (*_v("land", range(8, 30)), False),
    "crouch": (*_v("crouch", range(30)), False),         # 살짝 떠올라 다리 꼬고 팔짱 끼며 앉음
    "sit_loop": (*_v("sit", range(30)), True),
    "sit_notice": (("sit_0",), (1.2,), False),           # 그때 장 그대로(notice_holds), 말풍선만
    "rise": (*_v("rise", range(30)), False),             # 구석에서 내려오기
    "magic": (*_v("magic", range(30)), False),           # 가끔 마법 펑(드문 동작)
    # 서 있기 대기(기획 12-08 — 40장 4초, 첫·끝 = 서기, 영상판 착장 같은 이름)
    "tidy": (*_v("tidy", range(40)), False),
    "spell": (*_v("spell", range(40)), False),
    "joy": (*_v("joy", range(40)), False),   # 기쁨 L50
}
LENA_V_TALK = ({**talk_set(), "end1": "talk_end1_0", "end2": "talk_end2_0"},)
LENA_V_ANIMS.update(_talk_anims(LENA_V_TALK))
LENA_V_ANIMS.update({k: LENA_V_ANIMS["stand"] for k in TELEPORTING})
LENA = Profile(LENA_V_ANIMS,
               {"surprise": "stand", "land": "stand", "pet_in": "pet_loop", "pet_out": "stand", "alert": "stand",
                "crouch": "sit_loop", "sit_notice": "sit_loop", "rise": "stand", "talk_end": "stand", "magic": "stand",
                "tidy": "stand", "spell": "stand", "joy": "stand"},
               ("crouch", "sit_loop", "sit_notice"), "sit_loop", idle_extra="tidy", idle_variants=("spell",), idle_laps=(1, 1),
               click_talks=True, walk_speed=LENA_V_WALK_SPEED,
               talk_sets=LENA_V_TALK, scale=LENA_V_SCALE, sit_float=(14.0, 3.0, 2.4, 0.4), rare_extra="magic",
               notice_holds=True, teleport=("red", "fall"))
# 아리아 영상판(기획 11-29 — docs/status.md 아리아 '원본크기', scripts/build_aria_video): 원본크기 30장 0.1초, 그리기 배율은
# Starline·다래·레나와 같은 화면 px/저장 px. 걷기: 디딘 발 가운데가 장마다 약 11.1 저장 px 뒤로(Starline 같은 잼 19.2).
ARIA_STAND_H = 409   # 서 있기 상자 키(둘레 투명 여백판, 기획 11-29 — 그림 키는 391 그대로)
ARIA_V_SCALE = round(STARLINE_SCALE * ARIA_STAND_H / 524, 4)
ARIA_V_WALK_SPEED = round(STARLINE_WALK_SPEED * 11.1 / 19.2, 1)
ARIA_V_ANIMS = {
    "stand": (*_v("stand", range(30)), True),
    "walk": (*_v("walk", range(4, 20)), True),           # 오른쪽 보는 옆모습 16장
    "hairstroke": (*_v("hair", range(30)), False),       # 가끔 머리 쓰다듬기(서기 → 서기)
    "surprise": (*_v("surprise", range(30)), False),
    "talk_happy": (*_v("happy", range(30)), True),       # 기쁨 대사 — 기쁨 웃음 영상
    "alert": (("pet_3",), (1.5,), False),                # 알아채는 장
    "pet_in": (*_v("pet", range(11)), False),
    "pet_loop": (*_v("pet", _r("pet", 11, 18)), True),    # 눈 감고 고개 기울이기 왕복
    "pet_out": (*_v("pet", range(19, 30)), False),
    "stretch": (*_v("stretch", range(30)), False),       # 가끔 기지개(드문 동작)
    "drag_in": (*_v("drag", range(17)), False),          # 새 끌기(11-30): 곧게 떠올라 팔 붙여 늘어짐 한 번 → drag
    "drag": (*_v("drag", range(17, 31)), True),           # 공중에서 대롱대롱 반복(끝→처음 차 18.9 < 이웃 27.8)
    "fall": (("land_10",), (1.0,), True),                # 새 착지(11-30): 무릎 접고 치마 누른 채 떨어지는 장
    "land": (*_v("land", range(11, 40)), False),         # 털썩 앉음 → 눈 뜨고 일어나며 치마 털고 웃음(29장 2.9초)
    "crouch": (*_v("crouch", range(19)), False),         # 쪼그려 앉아 머리 다발 안기
    "sit_loop": (*_v("crouch", _r("crouch", 19, 29)), True),
    "sit_notice": (("crouch_19",), (1.2,), False),       # 그때 장 그대로(notice_holds)
    "rise": (*_v("rise", range(30)), False),
    # 구석 두 번째 자세(crouch2·sit_loop2·sit_notice2·rise2)는 뺌(사용자 11-30 '옆으로 앉기가 아니라 무릎앉기라서 폐기하고 새로') —
    # 새 자세가 들어오면 여기 다시 넣으면 Brain._sit_alt 장치가 그대로 무작위로 고름
    # 옆으로 앉기는 구석 대신 대기 동작으로(사용자 12-01, 기획 A36·A37): 머리 쓰다듬기와 둘 중 무작위, 앉아 4~8초 쉬고 일어남
    "sidesit": (*_v("sidesit", range(31)), False),                    # 서기 → 옆으로 앉음(3.1초)
    "sidesit_loop": (*_v("sidesit", _r("sidesit", 31, 39)), True),     # 앉은 채 눈 깜빡 왕복
    "sidesit_notice": (("sidesit_31",), (1.2,), False),               # 앉은 채 클릭 = 그때 장 그대로(말풍선만)
    "sidesit_rise": (*_v("sidesit_rise", range(40)), False),          # 일어나기(살짝 뿅 뜨는 장 그대로 — 사용자 12-01 '오리지널로')
    # 서 있기 대기(기획 12-08 — 40장 4초, 첫·끝 = 서기, 영상판 착장 같은 이름)
    "hum": (*_v("hum", range(40)), False),
}
ARIA_V_TALK = (talk_set("talk_a_"), talk_set("talk_b_"))   # 팔 내린 말하기(가)·두 손 모은 말하기(나) — 말 한 번마다 무작위
ARIA_V_ANIMS.update(_talk_anims(ARIA_V_TALK))
ARIA = Profile(ARIA_V_ANIMS,
               {"surprise": "stand", "land": "stand", "pet_in": "pet_loop", "pet_out": "stand", "alert": "stand",
                "crouch": "sit_loop", "sit_notice": "sit_loop", "rise": "stand", "talk_end": "stand", "stretch": "stand",
                "hairstroke": "stand", "sidesit": "sidesit_loop", "sidesit_notice": "sidesit_loop", "sidesit_rise": "stand", "hum": "stand"},
               ("crouch", "sit_loop", "sit_notice"), "sit_loop", idle_extra="hairstroke", idle_variants=("sidesit", "hum"),
               idle_laps=(1, 1), walk_speed=ARIA_V_WALK_SPEED, talk_sets=ARIA_V_TALK, rare_extra="stretch", notice_holds=True,
               scale=ARIA_V_SCALE, idle_sit=(4.0, 8.0))
# 이안 영상판(기획 11-29 — docs/status.md 이안 '이안 영상 전부 받음', scripts/build_ian_video): 원본크기 30장 0.1초, 그리기 배율은
# 넷과 같은 화면 px/저장 px(이안 전용 배율 없음 — 키 맞춤 1차 그대로라 Starline보다 약간 큼). 걷기는 오른쪽 보는 옆걸음 12장 —
# 두 발 디딘 장(10·16)의 발 가운데 사이 약 116 저장 px, 한 바퀴 두 걸음 → 장마다 19.3(Starline 같은 잼 19.2).
IAN_STAND_H = 530
IAN_V_SCALE = round(STARLINE_SCALE * IAN_STAND_H / 524, 4)
IAN_V_WALK_SPEED = round(STARLINE_WALK_SPEED * 19.3 / 19.2, 1)
IAN_V_ANIMS = {
    "stand": (*_v("stand", range(30)), True),
    "walk": (*_v("walk", range(10, 22)), True),         # 오른쪽 보는 옆걸음(다른 넷과 같음 — 왼쪽으로 갈 때 뒤집음)
    "watch": (*_v("watch", range(30)), False),          # 가끔 시계 보기(서기 → 서기)
    "surprise": (("stand_0",), (0.3,), False),          # click_talks라 쓰지 않음(자리만)
    "alert": (*_v("alert", range(30)), False),          # 시계 보며 알림
    "pet_in": (*_v("pet", range(7)), False),
    "pet_loop": (*_v("pet", range(7, 26)), True),
    "pet_out": (*_v("pet", range(26, 30)), False),
    "drag_in": (*_v("drag", range(22)), False),         # 새 끌기(11-30): 목덜미 잡혀 들림 한 번 → drag
    "drag": (*_v("drag", range(22, 39)), True),          # 상체 꼿꼿·다리만 대롱 반복(끝→처음 차 10.2 < 이웃 16.5)
    "fall": (("land_9",), (1.0,), True),                 # 새 착지(11-30): 꼿꼿이 떨어지는 장
    "land": (*_v("land", range(10, 40)), False),         # 두 발 착지 → 무릎 받고 바로 섬(30장 3.0초)
    "crouch": (*_v("crouch", range(23)), False),
    "sit_loop": (*_v("crouch", _r("crouch", 23, 29)), True),
    "sit_notice": (("crouch_23",), (1.2,), False),      # 그때 장 그대로(notice_holds)
    "rise": (*_v("rise", range(30)), False),
    # 서 있기 대기(기획 12-08 — 40장 4초, 첫·끝 = 서기, 영상판 착장 같은 이름)
    "memo": (*_v("memo", range(40)), False),
    "papers": (*_v("papers", range(40)), False),
    "yawn": (*_v("yawn", range(40)), False),
    "joy": (*_v("joy", range(40)), False),   # 기쁨 I53
}
IAN_V_TALK = ({**talk_set(), "end1": "talk_end1_0", "end2": "talk_end2_0"},)
IAN_V_ANIMS.update(_talk_anims(IAN_V_TALK))
IAN = Profile(IAN_V_ANIMS,
              {"surprise": "stand", "land": "stand", "pet_in": "pet_loop", "pet_out": "stand", "alert": "stand",
               "crouch": "sit_loop", "sit_notice": "sit_loop", "rise": "stand", "talk_end": "stand", "watch": "stand",
               "memo": "stand", "papers": "stand", "yawn": "stand", "joy": "stand"},
              ("crouch", "sit_loop", "sit_notice"), "sit_loop", idle_extra="watch", idle_variants=("memo", "papers", "yawn"),
              idle_laps=(1, 1), click_talks=True, walk_speed=IAN_V_WALK_SPEED, talk_sets=IAN_V_TALK, notice_holds=True,
              scale=IAN_V_SCALE)
# 시엘 영상판(기획 12-01 — docs/status.md 시엘 '원본크기', scripts/build_ciel_video): 원본크기 40장 0.1초(Flow 24fps → 10fps),
# 그리기 배율은 다섯과 같은 화면 px/저장 px(서 있기 그림 키 450 — 이안 504보다 작게, 사용자 11-30). 걷기는 오른쪽 보는 옆걸음 32장 —
# 한 걸음 약 90 저장 px를 약 7.75장에 → 장마다 11.6(Starline 같은 잼 19.2).
CIEL_STAND_H = 463   # 서 있기 상자 키(둘레 10px 투명 — 그림 키는 450)
CIEL_V_SCALE = round(STARLINE_SCALE * CIEL_STAND_H / 524, 4)
CIEL_V_WALK_SPEED = round(STARLINE_WALK_SPEED * 11.6 / 19.2, 1)
CIEL_V_ANIMS = {
    "stand": (*_v("stand", range(40)), True),           # 40장 반복(39→0 차 4.4 < 이웃 5.3)
    "walk": (*_v("walk", range(32)), True),             # 오른쪽 보는 옆걸음(왼쪽으로 갈 때 뒤집음)
    "lookup": (*_v("lookup", range(40)), False),        # 가끔 하늘 올려다보기(서기 → 서기)
    "bird": (*_v("bird", range(40)), False),            # 가끔 작은 새가 손가락에 앉았다 감(서기 → 서기)
    "surprise": (*_v("surprise", range(40)), False),    # 서서 클릭 = 놀람(다래·아리아처럼)
    "alert": (*_v("alert", range(40)), False),          # 손바닥을 살며시 내밀며 알림
    "pet_in": (*_v("pet", range(12)), False),           # 깜짝 → 볼 붉힘
    "pet_loop": (*_v("pet", _r("pet", 12, 24)), True),  # 눈 내리깔고 받는 구간 왕복
    "pet_out": (*_v("pet", range(25, 40)), False),
    "drag_in": (*_v("drag", range(17)), False),         # 들려 올라감 한 번 → drag
    "drag": (*_v("drag", range(17, 33)), True),          # 대롱 반복
    "fall": (("land_12",), (1.0,), True),                # 무릎 접고 떨어지는 장
    "land": (*_v("land", range(13, 40)), False),         # 착지 → 섬(27장 2.7초)
    "crouch": (*_v("crouch", range(28)), False),
    # 앉아 있기: 고개를 좌우로 크게(머리 21 저장 px) 움직이는 장이라 0.1초면 빨라 보임(사용자 12-01 '고개가 너무 빨리 움직여')
    # → 장 0.25초. 고개가 오른쪽 끝까지 가는 34번은 뺌(사용자 12-01 '오른쪽 끝까지 안 넘어가게 한 프레임만 빼면') — 11장 2.75초
    "sit_loop": (tuple(f"crouch_{i}" for i in range(28, 40) if i != 34), (0.25,) * 11, True),
    "sit_notice": (("crouch_28",), (1.2,), False),      # 그때 장 그대로(notice_holds)
    "rise": (*_v("rise", range(40)), False),
    # 서 있기 대기(기획 12-08 — 40장 4초, 첫·끝 = 서기, 영상판 착장 같은 이름)
    "behind": (*_v("behind", range(40)), False),
    "wave": (*_v("wave", range(40)), False),
    "joy": (*_v("joy", range(40)), False),   # 기쁨 C59
}
CIEL_V_TALK = ({**talk_set(), "end1": "talk_end1_0", "end2": "talk_end2_0"},)
CIEL_V_ANIMS.update(_talk_anims(CIEL_V_TALK))
CIEL = Profile(CIEL_V_ANIMS,
               {"surprise": "stand", "land": "stand", "pet_in": "pet_loop", "pet_out": "stand", "alert": "stand",
                "crouch": "sit_loop", "sit_notice": "sit_loop", "rise": "stand", "talk_end": "stand", "lookup": "stand",
                "bird": "stand", "behind": "stand", "wave": "stand", "joy": "stand"},
               ("crouch", "sit_loop", "sit_notice"), "sit_loop", idle_extra="lookup", idle_variants=("bird", "behind", "wave"),
               idle_laps=(1, 1), walk_speed=CIEL_V_WALK_SPEED, talk_sets=CIEL_V_TALK, notice_holds=True,
               scale=CIEL_V_SCALE)
# 베르타 영상판(기획 12-05 — docs/status.md 베르타 '개발 묶음 DEV에 보냄', scripts/build_berta_video): 영상 24fps → 12fps(장 이름 = 원본
# 장 번호, 짝수 장 — R13·R17은 홀수), 그리기 배율은 여섯과 같은 화면 px/저장 px(서 있기 상자 585 — 그림 키 560, 뿔 끝까지).
# 걷기: 디딘 발이 원본 장마다 약 5.3 영상 px 뒤로 → 0.1초에 10.2 저장 px(Starline 같은 잼 19.2).
# 놓으면 용(R13 0~69 변신 → 70~95 날갯짓 왕복하며 창이 내려감) → 바닥 가까이 R13 95 → R17 3 펑 → 사람(구석 착지 없음).
BERTA_STAND_H = 585
BERTA_V_SCALE = round(STARLINE_SCALE * BERTA_STAND_H / 524, 4)
BERTA_WALK_SPEED = round(STARLINE_WALK_SPEED * 10.2 / 19.2, 1)
B = 1 / 12
# 베르타 변신(사용자 12-06 — 새캐릭터_SD.md '변신', scripts/build_berta_video smoke·wing): 펑 연기(smoke_*)를 캐릭터 위에 얹고
# 연기가 가장 짙은 24장에서 그림을 바꿈(사람 → 용 날갯짓, 바닥에서 용 → 서기). 연기는 Brain.smoke가 시각으로 고르고 창이 그 위에 그림.
SMOKE = tuple(f"smoke_{i}" for i in range(8, 76, 2))   # 8장부터 연기가 보임(그 앞은 빈 화면 — 빌드가 안 만듦)
SMOKE_SWAP_TIME = (12 - 8) / 2 * B   # 연기 첫 장 → 12장(섬광 가장 밝음, 두 장에 한 장 12fps) ≈ 0.17초 — 그동안만 그때 장(held), '펑 하면 바로'(사용자 12-06)
SMOKE_AFTER_SPEED = 2.0   # 바꾼 뒤(12장부터) 연기 배속 — 장은 그대로 끝까지, 장마다 B / 이 값(사용자 12-06 '좀 더 빨리 사라져도')
SMOKE_SWAP_INDEX = round(SMOKE_SWAP_TIME / B)
SMOKE_END = SMOKE_SWAP_TIME + (len(SMOKE) - SMOKE_SWAP_INDEX) * B / SMOKE_AFTER_SPEED   # 연기 끝 ≈ 1.5초
FLY_DESCENT = 70.0         # 용이 날갯짓하며 내려오는 빠르기(논리 px/초)
GRAB_EASE = 0.25           # 끌기 잡는 자리를 알 위로 옮기는 시간 상수(초)
DRAG_EGG_WAIT = 0.6        # (예전) 끌기 시작 때 알이 발치로 오는 걸 기다리는 최대 시간 — 12-05부터 기다리지 않음(drag_egg 안 씀)
# 끌기 시작 장면 빠르기(사용자 12-05 후보 '이미 위로 올렸는데 알이 올라오고 있는 게 이상 — 앞 모션을 빠르게'):
# R12(알 판 0~44)·R12-0(알 없는 판 0~48) 시작 구간 장은 그대로(이웃 장 이음 유지 — qa_frame_check) 모두 DRAG_IN_TIME초에
# (펫 창 50ms마다 그림 → 약 9장이 보임) — 잡자마자 품에 안고 떠 있음.
DRAG_IN_TIME = 0.45
DRAG_LAND_SNAP = 20.0      # 끌기 시작 장면 중 바닥 근처에서 놓으면(그냥 클릭에 가까움) 용으로 안 바뀌고 서기(논리 px)
# 베르타 앉아서 알 쓰다듬기(기획 12-06 R18·R18-2): 대기 동작으로 고르면 따라다니는 알이 발치 오른쪽(영상 알 자리)으로 통통 와서
# 멈춘 뒤 앉기 → 쓰다듬는 구간(세트 frames.json eggPetLoop [시작, 끝])을 합 EGG_PET_MIN초 이상 될 때까지 통째로 → 끝 장~94 → 일어나기.
EGG_PET_MIN = 6.0          # 쓰다듬는 반복 합(초) — 사용자 '원래보다 좀 더 오래 하고 일어나기'
EGG_PET_LOOP = (44, 84)    # 기본 알 세트 반복 구간(창이 세트 값으로 덮어씀)
EGG_PET_WAIT = 4.0         # 알이 자리에 못 오면 이만큼 뒤 그냥 앉음(알은 숨겨지고 끝나면 그 자리에 나타남)
EGG_PET_NEAR = 12.0        # 알이 이미 이만큼 안이면 뛰지 않고 그 자리로 붙이고 바로 앉음(논리 px)
EGG_PET_STATES = ("eggpet_go", "eggpet", "eggrise")


def _b(prefix: str, indices) -> tuple[tuple[str, ...], tuple[float, ...]]:
    names = tuple(f"{prefix}_{i}" for i in indices)
    return names, (B,) * len(names)


def _fast(prefix: str, last: int) -> tuple[tuple[str, ...], tuple[float, ...]]:
    """끌기 시작 장면 빠르게 — 0~last 짝수 장 모두, 합쳐 DRAG_IN_TIME초(마지막 장 = 반복 첫 장 바로 앞)."""
    names = tuple(f"{prefix}_{i}" for i in range(0, last + 1, 2))
    return names, (DRAG_IN_TIME / len(names),) * len(names)


def _egg_pet_laps(start: int, end: int, step: int = 2, lap: float | None = None) -> tuple[tuple[int, ...], float, int]:
    cycle = tuple(range(start, end, step))
    each = lap / len(cycle) if lap else B
    return cycle, each, max(1, math.ceil(EGG_PET_MIN / (len(cycle) * each) - 1e-9))


def egg_pet_indices(start: int, end: int, step: int = 2, lap: float | None = None) -> tuple[int, ...]:
    """R18 장 순서: 0 ~ 시작 전 짝수 → [시작 ~ 끝 전](step 간격)을 합 EGG_PET_MIN초 이상 되는 가장 적은 횟수 → 끝 ~ 94 짝수.
    step 1·lap(한 바퀴 초)은 손 왕복이 짧은 영상(♥100 금감 — QA 12-07 '너무 빠르게 쓰다듬음')을 홀수 장까지 넣어 천천히."""
    cycle, _each, laps = _egg_pet_laps(start, end, step, lap)
    return (*range(0, start, 2), *cycle * laps, *range(end + end % 2, 96, 2))


def egg_pet_times(start: int, end: int, step: int = 2, lap: float | None = None) -> tuple[float, ...]:
    """egg_pet_indices 장마다 시간 — 반복 구간만 한 바퀴 lap초를 나눔(없으면 B), 앉기·끝은 B."""
    cycle, each, laps = _egg_pet_laps(start, end, step, lap)
    return (B,) * len(range(0, start, 2)) + (each,) * (len(cycle) * laps) + (B,) * len(range(end + end % 2, 96, 2))


def _r2(a: int, b: int) -> tuple[int, ...]:
    """두 장 간격 왕복: 46~94 → 46,48…94,92…48(끝 장 두 번 안 겹침)."""
    return (*range(a, b + 1, 2), *range(b - 2, a, -2))



# R3-2 걷기 원본 영상은 38장(= 0장 자세)에서 한 바퀴가 끝나고 38~54를 다시 걷다가 56에서 처음 자세로 되감김(걸음 중간에 컷 —
# QA·사용자 12-20 '나갔던 오른발부터 다시 시작해서 끊김') → 0~36(한 바퀴 19장) + 56~94(한 바퀴, 94 → 0 이음)만 쓴다.
# 이음 36 → 56 차 10.4(보통 이웃 장 6~13). 장마다 발 이동은 그대로라 걷는 빠르기 BERTA_WALK_SPEED는 바꾸지 않음.
BERTA_WALK = (*range(0, 38, 2), *range(56, 96, 2))


BERTA_RISE2_TIME = 4.0   # 의자에서 일어나기 61장을 이 시간에 — 바닥 앉기에서 일어나기(R15 4초)보다 길지 않게(기획 12-30)

BERTA_ANIMS = {
    "stand": (*_b("stand", _r2(0, 94)), True),          # R1 왕복(끝 → 처음 2px 차)
    "walk": (*_b("walk", BERTA_WALK), True),            # R3-2 오른쪽 보는 제자리 옆걸음(두 바퀴, 원본 컷 구간 뺌)
    "cross": (*_b("cross", range(0, 96, 2)), False),    # 대기 R4 가·나(다리 꼬기)·R11 기지개 셋 중
    "cross2": (*_b("cross2", range(0, 96, 2)), False),
    "stretch": (*_b("stretch", range(0, 96, 2)), False),
    # 호감도 구간 뒤에 하나씩 섞이는 대기 동작(기획 12-11 — R20 ♥50·R21 ♥100·R22 ♥200·R23 ♥300, Profile.stage_idle) — 한 번
    "whisper": (*_b("whisper", range(0, 96, 2)), False),     # R20 알에게 속삭이기(알이 발치 왼쪽 — egg.WHISPER)
    "lullaby": (*_b("lullaby", range(0, 96, 2)), False),     # R21 자장가
    "knit": (*_b("knit", range(0, 96, 2)), False),           # R22 뜨개질
    "babywave": (*_b("babywave", range(0, 96, 2)), False),   # R23 새끼 용에게 손 흔들기(새끼 용이 오른쪽 위로 — egg.PERCH)
    "surprise": (*_b("surprise", range(0, 96, 2)), False),   # R7
    "alert": (*_b("alert", range(0, 96, 2)), False),         # R9 알림 말하기
    "sneeze": (*_b("sneeze", range(0, 96, 2)), False),       # R19 재채기 — 가린 손 양옆 불꽃 펑(드문 동작, 사용자 12-06)
    # R10-3 살랑(사용자 12-06 '쓰다듬기는 원본으로' — 기획): 0 → 94 앞으로만 반복(94 → 0 이음), 손 떼면 그 회차를 94까지 → 서기
    "pet_in": (*_b("pet", range(0, 12, 2)), False),         # 알아채는 앞부분(0.5초) — 대사는 pet_loop부터
    "pet_loop": (*_b("pet", (*range(12, 96, 2), *range(0, 12, 2))), True),
    "pet_out": (*_b("pet", range(0, 96, 2)), False),         # pet_finish — 지금 장부터 이어서
    "drag_egg": (("stand_0",), (1.0,), True),                # (예전) 알이 발치로 오는 동안 서 있기 — 12-05부터 안 씀
    "drag_in": (*_fast("drag", 44), False),                  # R12 알이 떠서 품으로·몸이 떠오름 — 빠르게 한 번(DRAG_IN_TIME)
    "drag": (*_b("drag", _r2(46, 94)), True),                # 품에 안고 떠서 왕복
    "fly": (("drag_94",), (SMOKE_SWAP_TIME,), False),       # 놓은 그때 끌기 장 그대로(held) + 연기 → 섬광 때 용으로
    "fly_loop": (*_b("wing", range(0, 96, 2)), True),       # F2 용 날갯짓 0 → 95 반복(시작 = 끝 그림, 창이 내려감)
    "poof": (("wing_0",), (SMOKE_SWAP_TIME,), False),        # 바닥에서 그때 날갯짓 장 그대로(held) + 연기 → 서기
    "smoke": (SMOKE, (B,) * len(SMOKE), False),              # 연기 그림 읽기용(상태 아님 — 재생은 Brain.smoke)
    "crouch": (*_b("crouch", range(0, 56, 2)), False),       # R14 앉기(12~48 내림은 anchors) — 48~54는 치맛자락·꼬리가 자리 잡는 중
    "sit_loop": (*_b("crouch", _r2(56, 94)), True),          # 앉아 있기 왕복(아무 장 → R15 첫 장 이음 QA)
    "sit_notice": (("crouch_56",), (1.2,), False),           # 그때 장 그대로(notice_holds)
    "rise": (*_b("rise", range(0, 96, 2)), False),           # R15
    # 앉아서 알 쓰다듬기(R18·R18-2 — 기획 12-06): 알이 오는 동안 서 있기 → 앉아 쓰다듬기(반복은 세트 eggPetLoop — Brain._anim) → 일어나기
    "eggpet_go": (*_b("stand", _r2(0, 94)), True),
    "eggpet": (*_b("eggpet", egg_pet_indices(*EGG_PET_LOOP)), False),
    "eggrise": (*_b("eggrise", range(0, 96, 2)), False),
    "joy": (*_b("joy", range(0, 96, 2)), False),   # 기쁨 R31(박수)
    # 둘째 앉기(♥75 — 기획 12-30 R34): 의자에 앉아 다리를 꼬고 뜨개감을 꺼냄 → 뜨개질 반복(끝 → 처음 이음은 이웃 장 차 수준) → 거꾸로
    "sit_loop2": (*_b("chair", range(54, 90, 2)), True),
    "sit_notice2": (("chair_54",), (1.2,), False),           # 그때 장 그대로(notice_holds)
    **egg_mod.ANIMS,
}
for _state, _names, _seconds in (
        ("crouch2", (*(f"chairsit_{i}" for i in range(0, 68, 2)), *(f"chair_{i}" for i in range(0, 54, 2))), None),
        ("rise2", (*(f"chair_{i}" for i in range(52, -1, -2)), *(f"chairsit_{i}" for i in range(66, -1, -2))), BERTA_RISE2_TIME)):
    BERTA_ANIMS[_state] = (_names, (_seconds / len(_names) if _seconds else B,) * len(_names), False)
BERTA_TALK = tuple({**talk_set(p), "end1": f"{p}end1_0", "end2": f"{p}end2_0"} for p in ("talk_", "talk_b_"))
BERTA_ANIMS.update(_talk_anims(BERTA_TALK[:1]))
BERTA_ANIMS["talk2"] = _talk_preview(BERTA_TALK[1])
BERTA = Profile(BERTA_ANIMS,
                {"surprise": "stand", "alert": "stand", "pet_in": "pet_loop", "pet_out": "stand", "crouch": "sit_loop",
                 "sit_notice": "sit_loop", "rise": "stand", "talk_end": "stand", "cross": "stand", "cross2": "stand",
                 "talk2": "stand", "stretch": "stand", "fly": "fly_loop", "poof": "stand", "eggpet": "eggrise", "eggrise": "stand",
                 "sneeze": "stand", "whisper": "stand", "lullaby": "stand", "knit": "stand", "babywave": "stand", "joy": "stand"},
                ("crouch", "sit_loop", "sit_notice"), "sit_loop", idle_extra="cross",
                idle_variants=("cross2", "stretch", "whisper", "lullaby", "knit", "babywave"),
                stage_idle=(("whisper", 50), ("lullaby", 100), ("knit", 200), ("babywave", 300)),
                # 말풍선만(녹음 없음, 기획 12-11 베르타_대사.md): 속삭이기 입 움직이기 시작(원본 28장)·자장가 눈 감고 흥얼(원본 12장)
                idle_say={"whisper": (14, "whisper"), "lullaby": (6, "lullaby")},
                idle_laps=(1, 1), walk_speed=BERTA_WALK_SPEED, talk_sets=BERTA_TALK, notice_holds=True,
                talk2_stage=25, alt_sit_stage=75,   # 기획 12-30
                scale=BERTA_V_SCALE, egg=True, pet_finish=True, egg_idle=True,
                rare_extra="sneeze")   # 게임 밖 서 있기에서 3~6분에 한 번 재채기(Starline처럼, 말풍선 없음 — 기획 12-07)
# ♥300 부화 뒤(기획 12-05 — 새캐릭터_SD.md '알 없는 판 장 번호', stages/300 세트, scripts/build_berta_video HATCHED):
# 끌기만 알 없는 판(hdrag). 용 날갯짓은 같은 이름 wing_*(stages/300 = F2-3 빈손 용), 연기·흐름은 알 판과 같음.
# 앉아 쉬기(eggpet·eggrise 이름 그대로 — 기획 12-07 R18-0 알 없이 앉기·R18-0-2 일어나기, 사용자 12-06 '알 없을 땐 무릎 감싸 앉음'):
# 알 오기 기다림 없이 바로 앉음, 새끼 용은 그대로 떠다님(holds False — 숨기지 않음).
BERTA_HATCHED = replace(BERTA, anims={
    **BERTA_ANIMS,
    "drag_in": (*_fast("hdrag", 48), False),                 # R12-0 무릎 안고 떠오름 — 빠르게 한 번
    "drag": (*_b("hdrag", _r2(50, 94)), True),               # 떠 있기 왕복(50~94 — 이웃 장 차 2~17, 끊김 없음)
    "fly": (("hdrag_94",), (SMOKE_SWAP_TIME,), False),
})
STAGE_PROFILES = {("베르타", "hatched"): BERTA_HATCHED}

# 비요른 쓰다듬기(기획 12-07 — scripts/build_bjorn_video petLoop·petWarmPingPong). 캐릭터 프로필은 나머지 동작이 온 뒤(노출 전):
# ♥200 아래 B9 무심(0 → 50~88 반복 → 88~94), ♥200 이상 B9-2 발그레(0 → 40~66 왕복 → 66~94) — Profile.warm_anims로 바꿈.
BJORN_PET = {
    "pet_in": (*_b("pet", range(0, 50, 2)), False),
    "pet_loop": (*_b("pet", range(50, 88, 2)), True),
    "pet_out": (*_b("pet", range(88, 96, 2)), False),
}
BJORN_PET_WARM = {
    "pet_in": (*_b("petwarm", range(0, 40, 2)), False),
    "pet_loop": (*_b("petwarm", _r2(40, 66)), True),
    "pet_out": (*_b("petwarm", range(66, 96, 2)), False),
}
BJORN_WARM_IDLE = ("handwarm", "holdsneeze", "breath")   # ♥200 퀘스트 뒤에만 섞이는 대기 동작(B14 손난로·B15 재채기 참기·B16 입김 — 기획 12-11)

# 비요른 영상판(기획 12-07 공개 — scripts/build_bjorn_video, 영상 24fps 짝수 장 = 12fps B초): 서 있기 상자 키 599(그림 키 약 580),
# 그리기 배율은 베르타처럼 Starline 기준(STARLINE 524). 걷기는 0.1초에 디딘 발 25.2 저장 px(Starline 19.2와 같은 잼).
BJORN_STAND_H = 599
BJORN_V_SCALE = round(STARLINE_SCALE * BJORN_STAND_H / 524, 4)
BJORN_WALK_SPEED = round(STARLINE_WALK_SPEED * 25.2 / 19.2, 1)
BJORN_ANIMS = {
    "stand": (*_b("stand", range(0, 96, 2)), True),      # B1(94 → 0 이음 1.98 / 이웃 1.83)
    "walk": (*_b("walk", range(18, 48, 2)), True),       # B3 오른쪽 보는 제자리 걸음 — 팔 한 주기 18~46(48 ≈ 18, QA 12-07: 0~94는 이음에서 팔이 두 번 휘두름)
    # B4 팔짱(사용자 12-07 '가끔 팔짱 끼고 서 있기'): 0~22 끼기 → 24~40 두 번(팔짱 낀 채 숨쉬기) → 42~94 풀고 서기
    "cross": (*_b("cross", (*range(0, 24, 2), *range(24, 42, 2), *range(24, 42, 2), *range(42, 96, 2))), False),
    "stretch": (*_b("stretch", range(0, 92, 2)), False),  # B12 기지개(91장 판) — 팔짱과 번갈아 대기
    "watch": (*_b("watch", range(0, 96, 2)), False),     # B17 경계 살피기 — 대기(12-08)
    "think": (*_b("think", range(0, 96, 2)), False),     # B18 생각에 잠기기 — 대기(12-08)
    "neck": (*_b("neck", range(0, 96, 2)), False),       # B61 목 풀기 — 대기(기획 12-15, 모든 호감도)
    "joy": (*_b("joy", range(0, 72, 2)), False),         # 기쁨 B69(끄덕, 72장 3초)
    "ahem": (*_b("ahem", range(0, 96, 2)), False),       # B62 헛기침·자세 — 대기(기획 12-15, 모든 호감도)
    "handwarm": (*_b("handwarm", range(0, 96, 2)), False),       # B14 손난로 몰래(♥200 뒤 — warm_idle)
    "holdsneeze": (*_b("holdsneeze", range(0, 96, 2)), False),   # B15 재채기 참기(♥200 뒤)
    "breath": (*_b("breath", range(0, 96, 2)), False),           # B16 입김 움츠리기(♥200 뒤, 움찔할 때 발 뜸은 영상 그대로)
    "surprise": (*_b("surprise", range(0, 90, 2)), False),  # B8 놀람(90장 판)
    "alert": (*_b("alert", range(0, 96, 2)), False),     # B11 알림 말하기
    **BJORN_PET,                                          # B9 무심(♥200 이상은 warm_anims B9-2)
    "drag_in": (*_fast("drag", 62), False),               # B7 깃 잡혀 들림 한 번(빠르게) → 매달림 반복
    "drag": (*_b("drag", range(64, 84, 2)), True),        # 체념한 매달림 64~82(84 ≈ 64)
    "fall": (("fall_8",), (1.0,), True),                  # B13 떨어지는 장(끌기 얼굴 자리 그대로)
    "land": (*_b("land", range(16, 69, 2)), False),       # 무릎 받고 서기(68 → 서 있기 이음 1.71)
    "crouch": (*_b("crouch", range(0, 48, 2)), False),    # B5 한쪽 무릎 앉기
    "sit_loop": (*_b("crouch", _r2(48, 68)), True),       # 앉아 있기 왕복(머리 흔들림 ≤ 6 저장 px)
    "sit_notice": (("crouch_58",), (1.2,), False),        # 그때 장 그대로(notice_holds)
    "rise": (*_b("rise", range(0, 96, 2)), False),        # B6(0장 = B5 58장 — 왕복 어느 장에서도 머리 차 작음)
    # 둘째 앉기 책상다리(♥100 — 기획 12-30 B72): 0~64 앉기 → 66~94 왕복(눈 감고 숨쉬기) → 64~0 거꾸로 일어나기
    "crouch2": (*_b("legs", range(0, 66, 2)), False),
    "sit_loop2": (*_b("legs", _r2(66, 94)), True),
    "sit_notice2": (("legs_66",), (1.2,), False),
    "rise2": (*_b("legs", range(64, -1, -2)), False),
}
BJORN_TALK = tuple({**talk_set(p), "end1": f"{p}end1_0", "end2": f"{p}end2_0"} for p in ("talk_", "talk_b_"))
BJORN_ANIMS.update(_talk_anims(BJORN_TALK[:1]))
BJORN_ANIMS["talk2"] = _talk_preview(BJORN_TALK[1])   # 둘째 말하기(♥50 — 기획 12-30 B70)
BJORN = Profile(BJORN_ANIMS,
                {"surprise": "stand", "alert": "stand", "land": "stand", "pet_in": "pet_loop", "pet_out": "stand",
                 "crouch": "sit_loop", "sit_notice": "sit_loop", "rise": "stand", "talk_end": "stand", "cross": "stand",
                 "stretch": "stand", "watch": "stand", "think": "stand", "handwarm": "stand", "holdsneeze": "stand", "breath": "stand",
                 "neck": "stand", "ahem": "stand", "joy": "stand", "talk2": "stand"},
                ("crouch", "sit_loop", "sit_notice"), "sit_loop", idle_extra="cross",
                idle_variants=("stretch", "watch", "think", "neck", "ahem"),
                idle_say={"neck": (16, "neck"), "ahem": (19, "ahem")},   # 목 풀기 32장·헛기침 38장(짝수 장 16·19번째, 기획 12-15)
                idle_laps=(1, 1), walk_speed=BJORN_WALK_SPEED, talk_sets=BJORN_TALK, notice_holds=True,
                talk2_stage=50, alt_sit_stage=100,   # 기획 12-30
                scale=BJORN_V_SCALE, warm_anims=BJORN_PET_WARM, warm_idle=BJORN_WARM_IDLE)


# 모나 영상판(기획 12-27 공개 — scripts/build_mona_video, 12fps B초): 서 있기 그림 키 380(다래 408과 같은 자). 졸기·잠 없음,
# 말하기 세 벌, 구석 두 자세 — 게임하기(기본) / 화면 끝에 기대기('2' 짝, edge_lean).
MONA_STAND_H = 392   # 서 있기 상자(그림 380 + 여백)
MONA_V_SCALE = round(STARLINE_SCALE * MONA_STAND_H / 524, 4)
MONA_WALK_SPEED = round(STARLINE_WALK_SPEED * 14.3 / 19.2, 1)


def _laps(start: int, end: int) -> tuple[int, ...]:
    """홀수 장짜리 한 바퀴를 2장 간격으로 두 바퀴(24fps 원본을 12fps로 — 이음에서도 간격이 같음)."""
    return (*range(start, end + 1, 2), *range(start + 1, end + 1, 2))


MONA_ANIMS = {
    "stand": (*_b("stand", range(0, 96, 2)), True),       # MO1 살랑살랑
    "walk": (*_b("walk", _laps(0, 28)), True),            # MO3 오른쪽 보는 제자리 걸음(한 주기 29장)
    "surprise": (*_b("surprise", (6, 8, *range(16, 88, 2))), False),   # MO7 딱콩 — 서서 클릭: 누르자마자 맞는 장(앞·끝의 멀쩡한 장과 중간 10~14는 뺌)
    "pet_in": (*_b("pet", range(0, 44, 2)), False),       # MO8 이 악물기 → 참기 → 머리 정리·발 구르기(떨림은 그림에 있음)
    "pet_loop": (*_b("pet", _laps(44, 54)), True),
    "pet_out": (*_b("pet", range(56, 96, 2)), False),
    "alert": (("talk_c_emph_0",), (1.5,), False),         # 알아챔 = 말하기 셋째(검지) 한 장(사용자 12-16 '말하기 그림 돌려 쓰기')
    "drag": (*_b("drag", range(0, 85, 2)), True),         # MO9 바둥바둥
    "fall": (("fall_14",), (1.0,), True),                 # MO10 — 양갈래가 위로 솟은 장
    "land": (*_b("land", range(18, 90, 2)), False),       # 비틀 → 버티고 양갈래 휙
    "crouch": (*_b("crouch", range(0, 96, 2)), False),    # MO13 사탕 물고 쪼그려 앉아 게임기 꺼내기
    "sit_loop": (*_b("game", range(4, 90, 2)), True),     # MO14 게임하기
    "sit_notice": (("game_4",), (1.2,), False),           # 그때 장 그대로(notice_holds)
    "rise": (*_b("rise", range(0, 96, 2)), False),        # MO15
    "crouch2": (*_b("lean", range(0, 70, 2)), False),     # MO11 화면 끝에 기대기
    "sit_loop2": (*_b("lean", _r2(70, 94)), True),
    "sit_notice2": (("lean_70",), (1.2,), False),
    "rise2": (*_b("leave", range(0, 96, 2)), False),      # MO12
    "hips": (*_b("hips", range(0, 96, 2)), False),        # MO16 허리 손
    "stretch": (*_b("stretch", range(0, 96, 2)), False),  # MO17 시원한 기지개
    "caught": (*_b("caught", range(0, 96, 2)), False),    # MO18 들킨 기지개
    "snack": (*_b("snack", range(0, 96, 2)), False),      # MO19 과자
    "joy": (*_b("joy", range(0, 96, 2)), False),          # MO20 기쁨
    "boo": (*_b("boo", range(0, 96, 2)), False),          # MO21 우우 야유
    "cheer": (*_b("cheer", (*range(0, 16, 2), 15, *range(18, 72, 2), 71, *range(74, 96, 2))), False),   # MO23 거꾸로 응원(♥100)
    "mimic": (*_b("mimic", (*range(0, 72, 2), 73, *range(74, 96, 2))), False),                       # MO24 네 흉내(♥125)
    "tease_snack": (*_b("tease_snack", range(0, 192, 2)), False),   # MO25 줄 듯 말 듯 → 메롱 → 자기가 먹음(♥175)
    "land2": (*_b("wobble", range(0, 89, 2)), False),     # MO26 한 발로 통통 → 비틀비틀 → 섬(바둥바둥하다 놓았을 때)
    "drag_in2": (*_b("droop", range(0, 36, 2)), False),   # MO22 바둥대다 포기(♥150) 한 번 → 늘어짐 왕복
    "drag2": (*_b("droop", _r2(36, 94)), True),
}
MONA_TALK = tuple({**talk_set(f"talk_{x}_"), "end1": f"talk_{x}_end1_0", "end2": f"talk_{x}_end2_0"} for x in "abc")
MONA_ANIMS.update(_talk_anims(MONA_TALK))
MONA = Profile(MONA_ANIMS,
               {"surprise": "stand", "alert": "stand", "land": "stand", "pet_in": "pet_loop", "pet_out": "stand",
                "crouch": "sit_loop", "sit_notice": "sit_loop", "rise": "stand", "talk_end": "stand", "hips": "stand",
                "stretch": "stand", "caught": "stand", "snack": "stand", "joy": "stand",
                "boo": "stand", "cheer": "stand", "mimic": "stand", "tease_snack": "stand"},
               ("crouch", "sit_loop", "sit_notice"), "sit_loop", idle_extra="hips",
               idle_variants=("stretch", "snack", "boo", "caught", "cheer", "mimic", "tease_snack"),
               stage_idle=(("caught", 50), ("cheer", 100), ("mimic", 125), ("tease_snack", 175)), alt_sit_stage=75, alt_drag_stage=150, land2_say=31,
               land2_hops=((2, 5, 40.0), (7, 11, 26.0), (15, 17, -16.0)),   # 딛고 선 발 쪽으로 크게·작게, 셋째는 다른 발로 넘어가는 쪽
               # 말풍선 때(원본 장 / 2): 허리 손 18·팔 내리고 쳐다봄 66·손가락질 52·오물오물 48·엄지 콕 24·깃발 30·한쪽 눈 54
               idle_say={"hips": (9, "hips"), "stretch": (33, "stretch"), "caught": (26, "caught"), "snack": (24, "snack"),
                         "boo": (12, "boo"), "cheer": (15, "cheer"), "mimic": (27, "mimic"), "tease_snack": (15, "tease_snack")},   # 건네며 기다릴 때(30)
               idle_say_alt={"tease_snack": (43, "tease_snack2", 1 / 3)},   # 혀를 내미는 순간(86) — 세 줄이 고르게
               idle_laps=(1, 1), walk_speed=MONA_WALK_SPEED, talk_sets=MONA_TALK, notice_holds=True,
               scale=MONA_V_SCALE, edge_lean=True)


def stage_profile(folder: str, variant: str, profile: Profile) -> Profile:
    """호감도 단계 세트가 동작 표를 바꾸면(egg_stages.variant — 베르타 ♥300 'hatched') 그 프로필, 아니면 그대로."""
    return STAGE_PROFILES.get((folder, variant), profile) if variant else profile


PROFILES = {"다래": DARE, "아리아": ARIA, "이안": IAN, "레나": LENA, "Starline": STARLINE, "시엘": CIEL, "베르타": BERTA, "비요른": BJORN,
            "모나": MONA}
SHEET_PROFILES = {"다래": DARE_SHEET, "레나": LENA_SHEET, "아리아": ARIA_SHEET, "이안": IAN_SHEET}   # 착장(영상판 그림 없음)을 입었을 때


def profile_for(folder: str, dressed: bool = False) -> Profile:
    """그 캐릭터 프로필 — 착장 폴더 그림을 입었고(dressed) 그 캐릭터가 영상판이면 예전 시트 프로필."""
    if dressed and folder in SHEET_PROFILES:
        return SHEET_PROFILES[folder]
    return PROFILES.get(folder, DARE)


@dataclass
class Floor:
    left: float
    right: float
    y: float          # 바닥(작업 표시줄 위 끝) — 발 밑 y

    def clamp_x(self, x: float, half: float = 150.0) -> float:  # 창 폭(300)의 절반 — 말풍선이 화면 밖으로 안 잘리게
        return max(self.left + half, min(self.right - half, x))


@dataclass
class Brain:
    floor: Floor
    corner: tuple[float, float] | None = None
    rng: random.Random = field(default_factory=random.Random)
    profile: Profile = DARE
    state: str = "stand"
    pos: tuple[float, float] = (0.0, 0.0)
    facing_left: bool = False
    _t0: float = 0.0                 # 지금 동작 시작 시각
    _last: float | None = None
    _target: tuple[float, float] | None = None
    _next_walk: float = 0.0
    _next_idle: float = 0.0
    _warm_wanted: bool | None = None   # 호감도 문턱이 바뀌었는데 그 동작(쓰다듬기·대기) 중이라 미뤄 둔 값 — 다음 동작으로 넘어갈 때 바꿈
    _goal: str = "roam"              # roam / corner
    _front: bool = False
    _front_since: float = 0.0
    _game_front: bool = False        # 진짜 게임 포그라운드(호감도 구석 시간은 이것만) — _front는 '빈 바닥 없음'도 포함
    _front_by_game: bool = False     # 구석으로 간 까닭이 게임이었나(빈 바닥이 없어서면 게임 대사 안 함)
    # 보스 체력바(기획 12-02 — docs/pet-game-awareness-spec.md 2절): 창이 틱마다 넣음. None = 모름(보스 영역 없음·감지 꺼짐) → 게임 중
    # 늘 구석(예전 그대로). False = 게임 중이어도 보스가 없으니 돌아다님, True = 구석. 게임 시작·끝 대사는 보스를 알 때 진짜 게임 전환에
    boss: bool | None = None
    _in_game: bool = False           # 게임 시작 대사를 한 뒤(끝 대사 짝) — 진짜 게임 포그라운드 기준
    _real_front: bool = False
    _real_since: float = 0.0
    _spans: tuple | None = None      # 빈 바닥(보이는 게임 화면을 뺀 x 구간) — None이면 바닥 전체
    quest_hold: bool = False         # 퀘스트 그림·모션을 끝까지 보여 주는 중 — 창이 몸 누름을 받지 않음(사용자 12-15)
    quest_motion: str | None = None  # 퀘스트 대화가 끝나기를 기다리는 모션(사용자 12-15) — 끝나면 ("quest_motion_done",)
    _press: tuple[float, float] | None = None
    _grab: tuple[float, float] = (0.0, 0.0)
    _dragging: bool = False
    _vy: float = 0.0
    _rub_x: float | None = None
    _rub_dir: int = 0
    _rub_turns: list = field(default_factory=list)
    _rub_from: float = 0.0           # 지금 방향으로 움직이기 시작한 x
    _last_rub: float = 0.0
    _pet_reached_loop: bool = False
    _corner_time: float = 0.0
    _hunt_time: float = 0.0
    _speed: float = WALK_SPEED
    _walk_rate: float = 1.0
    _talk_until: float = 0.0
    _next_extra: float = 0.0
    motions: dict = field(default_factory=dict)          # 열린 호감도 모션 key → character.motions.Motion
    motion_weights: dict = field(default_factory=dict)   # key → 고를 무게(새로 열린 것 2배)
    _motion_seq: tuple = ()                              # 지금 하는 모션 (프레임, 초) 순서
    _motion_loop: tuple | None = None                    # 반복 구간(시작, 한 바퀴 장 수, 뒤 장 수) — hurry(말풍선이 기다릴 때)
    motion_key: str | None = None
    motion_fx: str = ""   # 이번 재생에 뒤에 그릴 효과(Starline 한 손 마법 — 틀 때마다 셋 중 하나, 기획 12-15)
    preview_key: str | None = None   # 제작자 '모션 보기'로 재생 중인 키(motion 상태로 장만 돌릴 때 — 알 숨김 판단에 씀)
    _queued_motion: str | None = None
    _debut: str | None = None         # 막 열린 호감도 동작(motions.REVEALS — 모나): 다음 차례에 무작위 대신 이것부터 한 번
    _visit: bool = False              # 게임이 아닌데 화면 끝에 기대러 간 중(열린 기대기 보여 주기) — _visit_until까지
    _visit_until: float = 0.0
    _joy: tuple[str, float] | None = None   # 보스 처치 뒤 서 있게 되면 할 기쁨 (동작 상태, 이때까지)
    _float_since: float = 0.0                            # 앉아 떠 있기 시작(레나)
    _float_from: float = 0.0                             # 일어나기 시작 때 떠 있던 높이                    # 구간 오름 대사를 말하는 중 → 끝나고 서면 바로
    _next_rare: float = 0.0
    _rare_said: bool = False
    _idle_said: str | None = None   # 이번 대기 동작 재생에서 대사를 이미 띄움(그 상태 이름)
    _idle_alt: bool = False         # 이번 재생은 idle_say_alt 쪽 말
    _motion_quiet: bool = False     # 지금 모션은 말풍선 없이(♥125 이벤트 첫 재생 — 기획 12-14)
    _motion_said: bool = False      # 이번 모션 재생에서 동작 말풍선을 이미 띄움
    _sleep_next: float = 0.0         # 다래: 다음 엎드려 자기 시각(구석에 앉으면 정함)
    _sleep_until: float = 0.0
    _extra_until: float = 0.0
    _held: str | None = None          # 앉아서 클릭 동안 그대로 둘 장(Profile.notice_holds)·변신 연기 동안 그때 장
    _smoke_t0: float | None = None    # 베르타 변신 연기 시작 시각(Brain.smoke)
    _edge_left: bool = False          # 이번 구석이 왼쪽 화면 끝인지
    lean_half: float = 70.0           # 기대는 그림의 발 → 화면 끝 쪽 끝(논리 px — 창이 frames.json leanRight로 채움)
    _sit_alt: bool = False            # 이번 구석은 두 번째 앉는 자세(아리아 옆으로 앉기 — anims crouch2·sit_loop2·sit_notice2·rise2)
    _drag_alt: bool = False           # 이번 끌기는 두 번째 그림(모나 늘어짐 — anims drag_in2·drag2), 잡는 순간 정해 놓을 때까지 그대로
    _land_alt: bool = False           # 이번 떨어지기·착지는 두 번째 그림(모나 — 바둥바둥하다 놓으면 land2, 늘어져 있다 놓거나 끌지 않은 떨어짐은 land)
    _land_flip: bool = False          # 이번 land2는 좌우로 뒤집음(튈 쪽에 자리가 없음)
    _hop_done: float = 0.0            # 이번 land2에서 지금까지 튄 거리(land2_hops 기준, 뒤집기·화면 끝 적용 전)
    _land_say: bool = False           # land2가 다 선 뒤 할 말이 남음(다시 잡거나 누르면 없던 일)
    _bubble_until: float = 0.0        # 지금 말풍선이 사라지는 시각(창 say가 알려 줌 — 타이핑 + 떠 있는 시간)
    _pet_during_at: float = 0.0       # 쓰다듬기 시작 대사를 띄운 시각(0 = 없음) — 그 말풍선이 다 나온 뒤 '쓰다듬는 중' 대사
    _loop_phase: float | None = None  # 그때 반복이 어디까지 왔는지(초)
    _queued_talk: tuple | None = None
    _talk_set: dict | None = None
    _emph_at: float | None = None
    _blinks: tuple = ()
    _edge: tuple[float, float] | None = None   # 끌어서 정한 구석이 없을 때 이번 게임에 앉을 화면 끝
    egg: egg_mod.Egg | None = None    # 따라다니는 알(Profile.egg — 베르타)
    wing_feet: dict = field(default_factory=dict)   # 베르타 날갯짓 장 → 발이 놓는 자리보다 아래인 만큼(화면 px, 창이 frames.json wingFeet로 넣음)
    _next_tp: float = 0.0             # 다음 순간이동 시각(Profile.teleport — 0 = 아직 안 정함)
    _tp_dest: tuple[float, float] | None = None   # 순간이동 도착 자리(발)
    _tp_fx: tuple[float, float, float] | None = None   # 지금 효과 (시작 시각, 발 x, 발 y) — 캐릭터가 떨어져도 효과는 그 자리
    _tp_fall: bool = False            # 순간이동 공중 등장으로 떨어지는 중(Starline·레나 — 착지 때 dropped 대사 없음)
    _smoke_dy: float = 0.0            # 착지 펑 뒤 서기로 발을 바닥에 붙인 만큼 — 연기는 착지 자리에 그대로(창이 위로 옮겨 그림)
    egg_pet_loop: tuple = EGG_PET_LOOP     # 앉아서 알 쓰다듬기 반복 구간(창이 세트 frames.json eggPetLoop로 넣음)
    grab_target: tuple[float, float] | None = None   # 끌기 잡는 자리(펫 발 기준 — 베르타 알 위, 창이 넣음)
    _cursor: tuple[float, float] | None = None
    _grab_at: float = 0.0
    stage: int = 0                    # 호감도 구간(깬 구간 퀘스트 — 컨트롤러가 넣음): Profile.stage_idle 고르기
    STANDING_STATES = STANDING        # 알이 혼자 돌아다니는 상태(egg.py)

    def __post_init__(self) -> None:
        if self.pos == (0.0, 0.0):
            self.pos = (self.floor.clamp_x((self.floor.left + self.floor.right) / 2), self.floor.y)
        if self.profile.egg and self.egg is None:
            self.egg = egg_mod.Egg(self.pos[0] + egg_mod.SPOT, rng=self.rng)

    def walk_speed_now(self) -> float:
        return self._speed if self._goal == "corner" else self.profile.walk_speed

    # ---- 보이는 것 ----------------------------------------------------------------------------
    def frame(self, now: float) -> str:
        if self.state == "motion":
            t = now - self._t0
            for name, d in self._motion_seq:
                if t < d:
                    return name
                t -= d
            return self._motion_seq[-1][0] if self._motion_seq else self.profile.anims["stand"][0][0]
        if self.state in ("sit_notice", "sidesit_notice", "fly", "poof") and self._held is not None:
            return self._held
        if self.state == "talk" and self._talk_set is not None:
            return self._talk_frame(now)
        if self.state == "talk_end" and self._talk_set is not None:  # base 잠시 → 사이(또는 끝 두 장) → (서 있기)
            t = now - self._t0
            steps = _end_steps(self._talk_set)
            for key, d in steps:
                if t < d:
                    return self._talk_set[key]
                t -= d
            return self._talk_set[steps[-1][0]]
        frames, times, loop = self._anim(self.state)
        t = now - self._t0
        drag_in = self._drag_in() if self.state == "drag" else None
        if drag_in is not None:   # 잡히면 시작 장 한 번 → 반복(레나 영상판)
            in_frames, in_times, _ = drag_in
            if t < sum(in_times):
                frames, times, loop = in_frames, in_times, False
            else:
                t -= sum(in_times)
        if self.state == "walk":
            t *= self._walk_rate
        total = sum(times)
        if loop:
            t = t % total
        for name, d in zip(frames, times):
            if t < d:
                return name
            t -= d
        return frames[-1]

    def walk_flipped(self) -> bool:
        """걷기 그림을 좌우로 뒤집어 그리는지 — 가는 쪽과 그림이 보는 쪽이 다를 때."""
        return self.facing_left != self.profile.walk_faces_left

    def flipped(self) -> bool:
        """지금 그림을 좌우로 뒤집어 그리는지 — 걷기, 또는 왼쪽 화면 끝에 기대는 동안(그림은 오른쪽으로 기댐)."""
        if self.state == "walk":
            return self.walk_flipped()
        if self.state == "land" and self._land_alt:
            return self._land_flip
        return self.profile.edge_lean and self._sit_alt and self._edge_left and self.state in SIT_ALT

    def shake(self, now: float) -> int:
        """쓰다듬기 참는 중 좌우 떨림(논리 px) — 0.13초마다 0 → +1 → 0 → −1. 떨림 없는 캐릭터·다른 동작은 0."""
        if not self.profile.pet_shake or self.state != "pet_loop":
            return 0
        return (0, 1, 0, -1)[int((now - self._t0) / SHAKE_SECONDS) % 4]

    def bubble_until(self, until: float) -> None:
        """창이 말풍선을 띄우거나 지울 때 — 말풍선이 사라지는 시각(쓰다듬는 중 대사가 떠 있는 앞 대사를 덮지 않게, 사용자 12-06)."""
        self._bubble_until = until

    def _motion_lift(self, now: float) -> float:
        """호감도 모션이 떠오르는 동안(레나 영상판 공중 앉기, 사용자 11-28 '앉기에서 위로 띄우기만 하면 공중 앉기'): 첫 구간(앉기)
        동안 0 → 올림, 가운데 둥둥, 끝 구간(내려오기) 동안 올림 → 0. 논리 px, 음수 = 위."""
        motion = self.motions.get(self.motion_key) if self.motion_key else None
        lift = getattr(motion, "lift", None)
        if not lift or not self._motion_seq:
            return 0.0
        height, amp, period, up_n, down_n = lift
        t = now - self._t0
        times = [d for _n, d in self._motion_seq]
        total, up, down = sum(times), sum(times[:up_n]), sum(times[-down_n:])
        if t < up:
            r, bob = t / up, 0.0
        elif t > total - down:
            r, bob = max(0.0, (total - t) / down), 0.0
        else:
            r, bob = 1.0, amp * math.sin(2 * math.pi * (t - up) / period)
        return -(height * r + bob) * self.profile.scale

    def float_offset(self, now: float) -> float:
        """앉아 떠 있는 높이(논리 px, 음수 = 위) — 레나: 앉으면 0.4초에 걸쳐 14px 올라 ±3px 둥둥(2.4초), 일어나며 0.4초에 내려옴.
        떠 있기 없는 캐릭터·다른 동작은 0."""
        if self.state == "motion":
            return self._motion_lift(now)
        if self.profile.sit_settle and self.state in ("sit_loop", "sit_notice"):
            drop, ease = self.profile.sit_settle
            r = min(1.0, max(0.0, (now - self._float_since) / ease))
            return drop * (1.0 - r) * (1.0 - r) * self.profile.scale   # 처음엔 빠르게, 끝엔 천천히(제곱 감속)
        if self.profile.sit_settle and self.state == "rise":   # 다 뜨기 전에 일어나면 남은 만큼 이어받아 0.4초에 걸쳐 0으로(QA 11-28)
            return self._float_from * max(0.0, 1.0 - (now - self._t0) / 0.4)
        if not self.profile.sit_float:
            return 0.0
        lift, amp, period, ease = self.profile.sit_float
        k = self.profile.scale
        if self.state in ("sit_loop", "sit_notice"):
            t = now - self._float_since
            r = min(1.0, max(0.0, t / ease))
            return -(lift * r + amp * r * math.sin(2 * math.pi * t / period)) * k
        if self.state == "rise":
            return self._float_from * max(0.0, 1.0 - (now - self._t0) / ease)
        return 0.0

    def zzz(self) -> bool:
        """꾸벅 조는 동안만 Zzz(코드로 그림). 졸지 않는 캐릭터는 없음."""
        return self.profile.doze_state is not None and (self.state == self.profile.doze_state
                                                         or self.state in ("sleep_down", "sleep_loop"))

    def home(self) -> tuple[float, float]:
        """게임 중 앉을 자리 — 끌어서 정한 구석이 있으면 그곳, 없으면 가까운 화면 끝(사용자 11-24 — 왼쪽일 수도)."""
        if self._visit and self._edge is not None:   # 기대기 보여 주기는 정한 구석이 있어도 화면 끝에서
            return self._edge
        if self.corner is not None:   # 예전(0.56~0.63) 게임 중 공중에서 놓아 저장된 구석도 바닥에 앉게(y = 바닥)
            return (self.corner[0], self.floor.y)
        if self._edge is not None:
            return self._edge
        return (self.floor.clamp_x(self.floor.right), self.floor.y)

    def _pick_edge(self) -> None:
        """구석으로 출발하는 순간 한 번만 정함 — 바닥 가운데보다 왼쪽이면 왼쪽 끝, 아니면 오른쪽 끝(앉은 동안 유지)."""
        middle = (self.floor.left + self.floor.right) / 2
        self._edge_left = self.pos[0] < middle
        x = self.floor.left if self._edge_left else self.floor.right
        if self.profile.edge_lean and self.state not in SIT_ALT:   # 기댈지는 출발할 때 정함(서는 자리가 달라서 — 일어나는 중이면
            # 그 자세 그대로). 끌어서 정한 구석은 끝이 아니라 기대지 않음
            first = self._debut == "crouch2"   # 막 열렸으면 이번엔 꼭 기대기
            self._sit_alt = (self.corner is None and self.stage >= self.profile.alt_sit_stage
                             and (first or self.rng.random() < 0.5))
            if first and self._sit_alt:
                self._debut = None
        self._edge = (self.floor.clamp_x(x, self.lean_half) if self.profile.edge_lean and self._sit_alt else self.floor.clamp_x(x),
                      self.floor.y)

    # ---- 내부 -------------------------------------------------------------------------------
    def set_warm(self, on: bool) -> None:
        """호감도 문턱(affinity.warm) — 쓰다듬기·대기 동작 중이면 끝나고 다음 동작으로 갈 때 바꿈(그림 표가 장 수부터 다름)."""
        if on == self.profile.warm or not self.profile.warm_anims:
            self._warm_wanted = None
        elif self._warm_busy(self.state):
            self._warm_wanted = on
        else:
            self.profile, self._warm_wanted = self.profile.warmed(on), None

    def _warm_busy(self, state: str) -> bool:
        table = self.profile.warm_anims or {}
        return state in table or state in self.profile.idle_states

    def _go(self, state: str, now: float) -> None:
        if self._warm_wanted is not None and not self._warm_busy(state):
            self.profile, self._warm_wanted = self.profile.warmed(self._warm_wanted), None
        if state != self.state:
            if state not in ("fall", "land"):
                self._land_alt = self._land_say = False
            self._idle_said = None   # 새로 들어가는 대기 동작은 대사를 다시 띄울 수 있음
            other = (self.profile.idle_say_alt or {}).get(state)
            self._idle_alt = other is not None and self.rng.random() < other[2]
        if self.state == "poof" and state != "poof" and self.pos[1] < self.floor.y:
            # 착지 펑(발이 닿은 그때 장, 놓는 자리는 바닥 위) → 사람은 바닥에 섬, 연기는 그 자리에 남음(smoke_offset)
            self._smoke_dy += self.floor.y - self.pos[1]
            self.pos = (self.pos[0], self.floor.y)
        if self.profile.sit_float or self.profile.sit_settle:
            afloat = ("sit_loop", "sit_notice")
            if state in afloat and self.state not in afloat:
                self._float_since = now
            elif state == "rise" and self.state in afloat:
                self._float_from = self.float_offset(now)
        if self.profile.notice_holds:
            if state == "sit_notice" and self.state != "sit_notice":
                self._held = self.frame(now)
                self._loop_phase = now - self._t0 if self.state == "sit_loop" else None
            elif state == "sit_loop" and self.state == "sit_notice" and self._loop_phase is not None:
                self.state, self._t0, self._held = state, now - self._loop_phase, None
                return
            elif state != "sit_notice":
                self._held = None
        if state == "sidesit_notice" and self.state != "sidesit_notice":   # 바닥에 앉아 쉬다 클릭 — 그때 장 그대로, 끝나면 멈춘 자리부터
            self._held = self.frame(now)
            self._loop_phase = now - self._t0 if self.state == "sidesit_loop" else None
        elif state == "sidesit_loop" and self.state == "sidesit_notice":
            phase, self._held = self._loop_phase, None
            self.state, self._t0 = state, now - (phase or 0.0)
            return
        elif state == "sidesit_loop" and self.state == "sidesit" and self.profile.idle_sit:
            self._extra_until = now + self.rng.uniform(*self.profile.idle_sit)   # 앉아 쉬는 시간
        if state == "crouch" and "crouch2" in self.profile.anims and not self.profile.edge_lean and not self._visit:
            first = self._debut == "crouch2"   # 구석에 갈 때마다 두 자세 중 무작위(일어날 때도 같은 쪽), 막 열렸으면 이번엔 꼭 둘째
            self._sit_alt = self.stage >= self.profile.alt_sit_stage and (first or self.rng.random() < 0.5)
            if first and self._sit_alt:
                self._debut = None
        self.state, self._t0 = state, now
        if state == "land" and self._land_alt:
            self._start_hops()
        if state == "pet_loop":
            self._pet_reached_loop = True

    def _anim(self, state: str):
        """그 상태의 그림 — 이번 구석이 두 번째 자세면 앉기·앉아 있기·알아챔·일어나기는 '2' 짝(기획 11-29 아리아 옆으로 앉기)."""
        if self._sit_alt and state in SIT_ALT and state + "2" in self.profile.anims:
            return self.profile.anims[state + "2"]
        if self._land_alt and state == "land":
            return self.profile.anims["land2"]
        if self._drag_alt and state == "drag":
            return self.profile.anims["drag2"]
        if state == "eggpet" and self.egg_pet_loop != EGG_PET_LOOP:   # 알 단계 세트마다 쓰다듬는 구간이 다름
            return (tuple(f"eggpet_{i}" for i in egg_pet_indices(*self.egg_pet_loop)), egg_pet_times(*self.egg_pet_loop), False)
        return self.profile.anims[state]

    def tumbling(self, now: float) -> bool:
        """떨어지는 중이거나 두 번째 착지에서 아직 비틀거리는 중(두 발로 서기 전)."""
        return self.state == "fall" or (self.state == "land" and self._land_alt
                                        and now - self._t0 < sum(self._anim("land")[1][:self.profile.land2_say]))

    def _hop_limits(self) -> tuple[float, float]:
        """튀며 옮겨 갈 수 있는 x 범위 — 지금 선 빈 바닥 안(보이는 게임 화면·화면 끝을 안 넘게). 이미 밖이면 더 나가지만 않음."""
        x = self.pos[0]
        for lo, hi in self._centers():
            if lo - 1.0 <= x <= hi + 1.0:
                break
        else:
            lo, hi = self.floor.clamp_x(self.floor.left), self.floor.clamp_x(self.floor.right)
        return min(lo, x), max(hi, x)

    def _start_hops(self) -> None:
        """land2 시작 — 튈 쪽에 자리가 모자라고 반대쪽이 더 넓으면 그림째 뒤집음."""
        self._hop_done = 0.0
        (lo, hi), x = self._hop_limits(), self.pos[0]
        self._land_flip = hi - x < sum(dx for _a, _b, dx in self.profile.land2_hops if dx > 0) and x - lo > hi - x

    def _hop(self, now: float) -> None:
        """land2에서 발이 뜬 장 동안만 옆으로. 누르고 있는 동안은 안 움직임(잡은 자리가 어긋나지 않게)."""
        ends, total = [0.0], 0.0
        for seconds in self._anim("land")[1]:
            ends.append(ends[-1] + seconds)
        for up, down, dx in self.profile.land2_hops:
            total += dx * max(0.0, min(1.0, (now - self._t0 - ends[up]) / (ends[down] - ends[up])))
        step, self._hop_done = total - self._hop_done, total
        if step and self._press is None:
            lo, hi = self._hop_limits()
            self.pos = (max(lo, min(hi, self.pos[0] + (-step if self._land_flip else step))), self.pos[1])

    def _say_dropped(self, events: list) -> None:
        """놓았을 때 말 — 닿는 순간, 두 번째 착지는 다 선 뒤(land2_say)로 미룸."""
        if self._land_alt:
            self._land_say = True
        else:
            events.append(("say", "dropped"))

    def _drag_in(self):
        """이번 끌기의 시작 장면(한 번) — 없으면 None."""
        return self.profile.anims.get("drag_in2" if self._drag_alt else "drag_in")

    def _done(self, now: float) -> bool:
        if self.state == "motion":
            return now - self._t0 >= sum(d for _n, d in self._motion_seq)
        if self.state == "talk_end" and self._talk_set is not None:
            return now - self._t0 >= sum(d for _, d in _end_steps(self._talk_set))
        frames, times, loop = self._anim(self.state)
        return not loop and now - self._t0 >= sum(times)

    def _talk_frame(self, now: float) -> str:
        """말하는 동안 시간표 — 사이 → 입만 바꾸기(m1·m2·m1·base), 강조 1번, 3~5초마다 깜빡임."""
        s = self._talk_set
        t = now - self._t0
        if t < MID_SECONDS:
            return s["mid"]
        if self._emph_at is not None:
            e = now - self._emph_at
            if 0 <= e < EMPH_SECONDS[0]:
                return s["emph"]
            if EMPH_SECONDS[0] <= e < sum(EMPH_SECONDS):
                return s["emph2"]
        if any(0 <= now - b < BLINK_SECONDS for b in self._blinks):
            return s["blink"]
        return s[MOUTH_ORDER[int((t - MID_SECONDS) / MOUTH_SECONDS) % len(MOUTH_ORDER)]]

    def _start_talk(self, now: float, until: float, mood: str, chars: int) -> None:
        sets = self.profile.talk_sets
        if self.stage < self.profile.talk2_stage:
            sets = sets[:1]
        elif self._debut == "talk2" and len(sets) > 1:   # 막 열렸으면 구간 오름 말부터 새 자세로
            sets, self._debut = sets[1:], None
        self._talk_set = self.rng.choice(sets) if sets else None  # 아리아 A/B 무작위(직전과 같아도 됨)
        self._talk_until = until
        mood_state = f"talk_{mood}"
        if mood in ("think", "happy") and mood_state in self.profile.anims:
            self._go(mood_state, now)  # 생각·기쁨 그림이 있는 캐릭터는 그 그림 그대로
            return
        if self._talk_set is None:
            return
        speak = now + MID_SECONDS
        self._talk_until = max(until + MID_SECONDS, speak + MOUTH_SECONDS * 2)  # 사이 프레임만큼 늦게 끝내 글자 끝까지 입이 움직임
        if mood == "explain":
            self._emph_at = speak  # 설명은 첫머리에 한 번
        elif chars >= EMPH_MIN_CHARS:
            self._emph_at = speak + max(0.0, (self._talk_until - speak) / 2 - sum(EMPH_SECONDS) / 2)
        else:
            self._emph_at = None
        blinks, t = [], speak
        while t < speak + 120:
            t += self.rng.uniform(*BLINK_GAP)
            blinks.append(t)
        self._blinks = tuple(blinks)
        self._go("talk", now)

    def _walk_to(self, target: tuple[float, float], now: float) -> None:
        self._target = target
        self._speed = max(self.profile.walk_speed * 2.0, math.dist(self.pos, target) / 3.0)
        self.facing_left = target[0] < self.pos[0]
        self._go("walk", now)

    def _schedule_walk(self, now: float) -> None:
        self._next_walk = now + self.rng.uniform(3.0, 9.0)

    def _schedule_extra(self, now: float) -> None:
        """서서 대기 동작(아리아 머리 쓰다듬기) 다음 차례 — 8~15초 뒤 무작위(설정 값)."""
        if self.profile.idle_extra or self.motion_weights:
            self._next_extra = now + self.rng.uniform(*self.profile.idle_gap)

    # ---- 호감도 모션(25·75 보상, 호감도_모션.md '앱 동작') ------------------------------------------
    def set_motions(self, specs: dict, weights: dict) -> None:
        """열린 모션(key → Motion)과 고를 무게. 서 있는 동안 대기 번갈아 후보에 더해짐."""
        self.motions = dict(specs)
        self.motion_weights = {k: w for k, w in weights.items() if k in self.motions}

    def settle(self, now: float) -> None:
        """클릭 놀람·쓰다듬기·알아챔 그림을 끝내고 바로 서기 — 그 직후 퀘스트 말·모션을 틀 수 있게(사용자 12-29)."""
        if self.state in ("surprise", "pet_in", "pet_loop", "pet_out", "alert") and not self._dragging:
            self._go("stand", now)

    def show_motion(self, key: str, now: float) -> None:
        """구간이 오른 순간 새 모션 한 번 — 지금 말하는 중이면(구간 오름 대사) 말이 끝나고 서 있게 되면 바로."""
        if not self.play_motion(key, now) and key in self.motions and self.state in TALKING:
            self._queued_motion = key

    # ---- 호감도로 섞이는 원래 동작(motions.REVEALS — 모나 12-28 사용자 '호감도에 따른 모션 적용이 안 된 것 같다') ----
    def debut(self, state: str, now: float) -> None:
        """구간이 오른 순간 — 새 동작을 무작위 차례를 기다리지 않고 먼저 한 번. 구간 오름 말풍선이 사라진 뒤 서 있으면 바로,
        게임 중이거나 바쁘면 다음에 서 있을 때. 늘어지기는 다음에 들어 올릴 때."""
        self._debut = state
        self._hurry_debut(now)

    def _hurry_debut(self, now: float) -> None:
        if self._debut is not None and self._debut not in ("drag2", "talk2"):   # 들어 올릴 때·말할 때 나오는 것은 기다림
            self._next_extra = max(now, self._bubble_until)
            self._next_walk = max(self._next_walk, self._next_extra + 0.5)

    def show_stage(self, state: str, now: float) -> bool:
        """추억 칸 누름 — 서 있을 때만(다른 동행 모션과 같음). 대기 동작은 말풍선까지 평소처럼, 기대기는 화면 끝으로 가서,
        늘어지기는 그 자리에서 그림만."""
        if self._goal != "roam" or self._dragging or self.state not in ("stand", "motion", *self.profile.idle_states):
            return False
        if state == "crouch2":
            return self._visit_edge(now)
        if state in self.profile.idle_states:
            self._go("stand", now)   # 같은 동작을 다시 눌러도 처음부터
            self._start_idle(state, now)
            return True
        return self.preview(state, now)

    def _start_idle(self, state: str, now: float) -> None:
        self._target = None
        laps = self.rng.randint(*self.profile.idle_laps)
        self._extra_until = now + laps * sum(self.profile.anims[state][1])
        self._go(state, now)

    def _visit_edge(self, now: float) -> bool:
        """게임이 아닐 때 가까운 화면 끝으로 걸어가 기대 있다가 돌아옴. 그 끝이 게임 화면에 가려 있으면 안 함."""
        left = self.pos[0] < (self.floor.left + self.floor.right) / 2
        x = self.floor.left if left else self.floor.right
        x = self.floor.clamp_x(x, self.lean_half) if self.profile.edge_lean else self.floor.clamp_x(x)
        if self._front or not self._allowed(x):
            return False
        self._goal, self._visit, self._sit_alt = "corner", True, True
        self._edge_left, self._edge = left, (x, self.floor.y)
        self._walk_to(self._edge, now)
        walk = math.dist(self.pos, self._edge) / self._speed
        self._visit_until = now + walk + sum(self.profile.anims["crouch2"][1]) + VISIT_HOLD
        return True

    def _end_visit(self, now: float) -> None:
        if self._visit:
            self._visit, self._goal = False, "roam"
            self._schedule_walk(now)

    def play_motion(self, key: str, now: float, quiet: bool = False, cut_talk: bool = False) -> bool:
        """모션을 바로 한 번. 서 있을 때만 — 구석·걷기·끌기·말하기 중이면 안 함.
        quiet = 동작 말풍선 없이(♥125 이벤트 첫 재생), cut_talk = 말하는 중이면 말하기 그림을 끝내고 바로(이벤트 ② 뒤 — 말풍선은 그대로)."""
        motion = self.motions.get(key)
        if cut_talk and motion is not None and self.state in TALKING and not self._dragging and self._goal == "roam":
            self._go("stand", now)
        if (motion is None or self._goal != "roam" or self._dragging
                or self.state not in ("stand", "motion", *self.profile.idle_states) or self.state in IDLE_SIT):
            return False
        self._motion_seq = motion.sequence(self.rng)
        # 반복 구간(시작, 한 바퀴 장 수, 뒤 장 수) — 말풍선이 기다리면 hurry가 이번 바퀴에서 끊음
        self._motion_loop = (motion.loop[0], motion.loop[1] - motion.loop[0], motion.count - motion.loop[1]) if motion.loop else None
        self.motion_key, self.preview_key = key, None
        self._motion_quiet, self._motion_said = quiet, False
        from .motions import effect_variants
        variants = effect_variants(getattr(motion, "effect", ""))
        self.motion_fx = self.rng.choice(variants) if variants else ""
        length = sum(d for _n, d in self._motion_seq)
        self._target = None
        self._next_walk = max(self._next_walk, now + length + 1.0)   # 끝까지 하고 걷기
        self._next_extra = max(self._next_extra, now + length + 1.0)
        self._go("motion", now)
        return True

    def play_joy(self, state: str, now: float, cut_talk: bool = False) -> bool:
        """기쁨 모션(joy, 아리아는 talk_happy)을 바로 한 번 — 호감도 모션처럼 motion 상태로 장을 끝까지 돌리고 서기로, 말풍선 없음.
        서 있을 때만. cut_talk = 말하는 중이면 말하기 그림을 끝내고 바로(미니게임 '고마워' — 말풍선은 그대로)."""
        if cut_talk and self.state in TALKING and not self._dragging and self._goal == "roam":
            self._go("stand", now)
        if state not in self.profile.anims or self.state != "stand" or self._goal != "roam" or self._dragging:
            return False
        frames, times, _loop = self.profile.anims[state]
        self._motion_seq, self._motion_loop = tuple(zip(frames, times)), None
        self.motion_key, self.preview_key, self.motion_fx = None, None, ""
        self._joy = None
        length = sum(times)
        self._target = None
        self._next_walk = max(self._next_walk, now + length + 1.0)   # 끝까지 하고 걷기
        self._next_extra = max(self._next_extra, now + length + 1.0)
        self._go("motion", now)
        return True

    def celebrate(self, state: str | None, now: float) -> None:
        """보스 처치 — JOY_WAIT 안에 서 있게 되면 기쁨 한 번(구석·끌기·말하기·다른 동작은 끊지 않고 끝나길 기다림). None = 취소."""
        self._joy = (state, now + JOY_WAIT) if state else None

    def _joy_due(self, now: float) -> bool:
        if self._joy is not None and now >= self._joy[1]:
            self._joy = None
        return self._joy is not None

    def effect_frame(self, now: float) -> tuple[str, int] | None:
        """지금 그릴 뒤 효과(효과 이름, 동작 장 번호) — 효과가 있는 모션을 하는 동안만."""
        if self.state != "motion" or not self.motion_fx or not self.motion_key:
            return None
        name, prefix = self.frame(now), self.motion_key + "_"
        if not name.startswith(prefix) or not name[len(prefix):].isdigit():
            return None
        return self.motion_fx, int(name[len(prefix):])

    def preview(self, key: str, now: float) -> bool:
        """제작자 '모션 보기'(기획 12-09 — character/motion_catalog 키): 지금 자리에서 그 동작을 한 번 보여 줌.
        보통 동작은 그림 장만 차례로(motion 상태 — 반복 동작은 PREVIEW_LOOPS번), 실제 움직임이 있는 것은 진짜 흐름으로:
        걷기는 몇 걸음, 떨어지기는 공중에서 떨어져 착지, 용 변신은 공중에서 변신해 내려옴, 순간이동·새끼 용 날기·알 팽이·
        앉아서 알 쓰다듬기는 평소처럼 바로 시작. 끌기·떨어지는 중·순간이동 중이면 안 함."""
        if self._dragging or self.state in (*TELEPORTING, "fall", "fly", "fly_loop", "poof"):
            return False
        anims, x = self.profile.anims, self.pos[0]
        if key.startswith("motion_"):
            return self.play_motion(key, now)
        self._target, self._goal = None, "roam"
        self._next_walk = max(self._next_walk, now + 1.0)
        if key == "walk":
            side = -1.0 if x > (self.floor.left + self.floor.right) / 2 else 1.0   # 넓은 쪽으로
            self._walk_to((self.floor.clamp_x(x + side * PREVIEW_WALK), self.floor.y), now)
            self._speed = self.profile.walk_speed
            return True
        if key in ("fall", "fly"):
            if key == "fly" and "fly" not in anims:
                return False
            self.pos = (x, self.floor.y - PREVIEW_DROP)
            if key == "fall":
                self._vy, self._tp_fall = 0.0, True   # 대사 없이(제작자 확인용)
                self._go("fall", now)
            else:
                self._transform("fly", now)
            return True
        if key == "teleport":
            if self.profile.teleport is None:
                return False
            self._go("stand", now)
            self._start_teleport(now)
            return True
        egg = self.egg
        if key in ("babydash", "egg_spin", "eggpet") and egg is None:
            return False
        if key == "babydash":
            if not egg.can_dash:
                return False
            egg._next_dash, egg._next_wander = now, max(egg._next_wander, now + 5.0)
            self._go("stand", now)
            return True
        if key == "egg_spin":
            egg._next_spin, egg._next_wander = now, max(egg._next_wander, now + 5.0)
            self._go("stand", now)
            return True
        if key == "eggpet":
            self._go("stand", now)
            self._start_egg_pet(now)
            return True
        seq: list[tuple[str, float]] = []
        for state in PREVIEW_CHAIN.get(key, (key,)):
            if state not in anims:
                continue
            # 구석·끌기는 마지막에 고른 자세와 상관없이 고른 항목 그대로('2' 짝은 따로 있는 항목)
            frames, times, loop = anims[state] if state in (*SIT_ALT, "drag") else self._anim(state)
            seq += list(zip(frames, times)) * (PREVIEW_LOOPS if loop and sum(times) <= PREVIEW_LONG else 1)
        if not seq:
            return False
        self._motion_seq = seq
        self._motion_loop = None
        self.motion_key, self.preview_key = None, key
        self.motion_fx = ""
        length = sum(d for _n, d in seq)
        self._next_walk = max(self._next_walk, now + length + 1.0)
        self._next_extra = max(self._next_extra, now + length + 1.0)
        self._go("motion", now)
        return True

    def _pick_idle(self, now: float) -> None:
        """대기 번갈아 — 원래 대기 동작(무게 1)과 열린 모션(새 것 2배) 중 무작위."""
        first = self._debut
        if first in self.profile.idle_states:
            self._debut = None
            self._start_idle(first, now)
            return
        if first == "crouch2" and self._visit_edge(now):
            self._debut = None
            return
        options = ([(None, 1.0)] if self.profile.idle_extra else []) + list(self.motion_weights.items())
        if not options:
            return
        choice = self.rng.choices([k for k, _w in options], [w for _k, w in options])[0]
        if choice is not None and self.play_motion(choice, now):
            return
        if self.profile.idle_extra:
            states = tuple(s for s in self.profile.idle_states if self._idle_ok(s))
            states += ("eggpet_go",) if self._egg_idle_ok() else ()
            state = self.rng.choice(states) if len(states) > 1 else self.profile.idle_extra
            if state == "eggpet_go":
                self._start_egg_pet(now)
                return
            self._start_idle(state, now)
        else:
            self._schedule_extra(now)

    def _idle_ok(self, state: str) -> bool:
        """대기 동작 후보인가 — 구간 조건(Profile.stage_idle)이 닿았고, 알·새끼 용이 필요한 동작이면 그 자리가 됨."""
        need = dict(self.profile.stage_idle).get(state)
        if need is None:
            return True
        if self.stage < need:
            return False
        egg = self.egg
        if state == egg_mod.WHISPER:   # 알에게 속삭이기 — 알(부화 전)이 보이고 발치 왼쪽 자리가 화면 안
            return (egg is not None and egg.kind == "egg" and egg.holds and egg.visible
                    and self.pos[0] - egg.spot - 40 >= self.floor.left)
        if state == egg_mod.PERCH:     # 새끼 용 손 흔들기 — 부화 뒤, 빠르게 날기 중 아님
            return egg is not None and egg.kind == "baby" and egg.dash is None
        return True

    def _egg_idle_ok(self) -> bool:
        """앉아서 알 쓰다듬기를 고를 수 있나 — 알 판 세트(알이 그림에 들어 있음)이고 바닥의 알이 보일 때."""
        egg = self.egg
        if not (self.profile.egg_idle and "eggpet" in self.profile.anims and egg is not None):
            return False
        if not egg.holds:   # ♥300 알 없는 판(R18-0) — 알 자리 필요 없음, 새끼 용은 그대로
            return True
        return egg.kind == "egg" and egg.visible and self.pos[0] + egg.spot + 40 <= self.floor.right   # 알 자리가 화면 안

    def _start_egg_pet(self, now: float) -> None:
        """알이 발치 오른쪽(영상 알 자리) 가까이면 그 자리에 붙이고 바로 앉음, 아니면 알이 통통 오는 동안 서서 기다림(eggpet_go)."""
        self._target = None
        egg = self.egg
        if not egg.holds:   # ♥300 알 없이 앉기 — 알 기다림 없이 바로
            self._go("eggpet", now)
            return
        spot = self.pos[0] + egg.spot
        if abs(egg.x - spot) <= EGG_PET_NEAR and egg.state == "stop":
            egg.x, egg.facing_left, egg._target = spot, False, None
            self._go("eggpet", now)
        else:
            self._go("eggpet_go", now)

    # ---- 시간 --------------------------------------------------------------------------------
    # ---- 빈 바닥(진짜 창모드 — 보이는 게임 화면 피하기, QA 11-26) --------------------------------------
    def _centers(self) -> list[tuple[float, float]]:
        """빈 구간마다 펫 가운데가 설 수 있는 x 범위(창 폭 절반씩 안쪽)."""
        half = floor_space.PET_WIDTH / 2
        return [(lo + half, hi - half) for lo, hi in self._spans or ()]

    def _allowed(self, x: float) -> bool:
        return self._spans is None or any(a - 1.0 <= x <= b + 1.0 for a, b in self._centers())

    def _nearest_free(self, x: float) -> float:
        """막힌 구간 안이면 가장 가까운 빈 구간 안쪽 점."""
        return min((min(b, max(a, x)) for a, b in self._centers()), key=lambda c: abs(c - x))

    def _roam_x(self) -> float:
        """돌아다닐 다음 목표 x — 빈 바닥이 정해져 있으면 지금 선 빈 구간 안에서만(막힌 구간을 건너가지 않음)."""
        if self._spans is None:
            return self.floor.clamp_x(self.rng.uniform(self.floor.left, self.floor.right))
        x = self.pos[0]
        here = [(a, b) for a, b in self._centers() if a - 1.0 <= x <= b + 1.0]
        if not here:
            return self._nearest_free(x)
        a, b = here[0]
        return self.rng.uniform(a, b)

    def tick(self, now: float, game_front: bool, blocked=()) -> list[tuple]:
        """blocked: 보이는 게임 화면이 바닥 띠와 겹치는 x 구간(논리 px, 게임이 포그라운드가 아닐 때만 의미)."""
        events = self._tick(now, game_front, blocked)
        if self.egg is not None:
            self.egg.tick(now, self)
        if self.quest_motion is not None and self._quest_motion_over():
            self.quest_motion = None
            events.append(("quest_motion_done",))
        return events

    def _quest_motion_over(self) -> bool:
        """기다리던 퀘스트 모션이 끝남 — 하는 중도, 말 끝에 하려고 미뤄 둔 것도 아님. 미뤘는데 말이 끝나 서지 못하고
        (끌기·구석 등) 다른 상태가 되면 그 모션은 버리고 끝난 것으로."""
        key = self.quest_motion
        if self.state == "motion" and self.motion_key == key:
            return False
        if self._queued_motion == key:
            if self.state in TALKING:
                return False
            self._queued_motion = None
        return True

    def _tick(self, now: float, game_front: bool, blocked=()) -> list[tuple]:
        events: list[tuple] = []
        self._game_front = bool(game_front)
        corner_game = self._game_front and self.boss is not False   # 보스가 없다고 알면 게임 중에도 돌아다님(12-02)
        spans = floor_space.free_spans(self.floor, blocked) if blocked and not corner_game else None
        self._spans = tuple(spans) if spans else None   # 빈 바닥이 없으면 아래 '구석에서 졸기'가 맡음
        game_front = corner_game or (spans is not None and not spans)   # 설 빈 바닥이 없으면 게임 때처럼 구석에서 졸기
        dt = 0.0 if self._last is None else max(0.0, min(0.5, now - self._last))
        self._last = now
        if self._next_idle == 0.0:
            self._next_idle = now + self.rng.uniform(*IDLE_LINE)
            self._schedule_extra(now)
        if self.profile.rare_extra and self._next_rare == 0.0:
            self._next_rare = now + self.rng.uniform(*self.profile.rare_gap)
        if self.profile.teleport and self._next_tp == 0.0:
            self._next_tp = now + self.rng.uniform(*TELEPORT_GAP)
        if game_front != self._front:
            self._front, self._front_since = game_front, now
        if self._front and self._game_front:
            self._front_by_game = True
        if self._front and now - self._front_since >= FRONT_DELAY and (self._goal != "corner" or self._visit):
            self._goal, self._visit = "corner", False
            self._hunt_time = 0.0
            self._pick_edge()
            self._front_by_game = self._game_front
            if self._front_by_game and self.boss is None:
                self._in_game = True
            if not self._dragging and self.state in STANDING:
                if self._front_by_game and self.boss is None:   # 보스를 알면 게임 대사는 아래 진짜 게임 전환에서
                    events.append(("say", "game_enter"))
                if self.state == "walk":  # 돌아다니던 걸음을 구석 쪽으로 바꿈(빠르기도 다시 정함)
                    self._walk_to(self.home(), now)
        elif not self._front and now - self._front_since >= BACK_DELAY and self._goal != "roam" and not (
                self._visit and now < self._visit_until):
            self._goal, self._visit = "roam", False
            if self.state in self.profile.sitting:
                # 엎드려 자던 다래는 눈 비비며 일어나 앉은 뒤(6·7·8) 일어나기
                self._go("sleep_up" if self.state in ("sleep_down", "sleep_loop") else "rise", now)
                if self._front_by_game and self.boss is None:
                    events.append(("say", "game_exit"))
            if self._front_by_game and self.boss is None:
                self._in_game = False
            self._front_by_game = False
            self._schedule_walk(now)
        # 게임 시작·끝 대사 = 진짜 게임 포그라운드 전환(보스가 없어 돌아다녀도, 12-02) — 게임 밖에선 창이 보스를 '모름'으로 넘기므로
        # 돌아다니던 게임(구석 아님)에서 나갈 때도 이쪽이 끝 대사를 맡음
        if self.boss is not None or (self._in_game and not self._front_by_game):
            if self._game_front != self._real_front:
                self._real_front, self._real_since = self._game_front, now
            if self._real_front and not self._in_game and now - self._real_since >= FRONT_DELAY:
                self._in_game = True
                self._hunt_time = 0.0   # 두 시간 사냥 대사는 이번 게임부터
                if not self._dragging and self.state in STANDING:
                    events.append(("say", "game_enter"))
            elif not self._real_front and self._in_game and now - self._real_since >= BACK_DELAY:
                self._in_game = False
                if not self._dragging:
                    events.append(("say", "game_exit"))

        if self._dragging:
            if self.state == "drag_egg" and (self.egg is None or self.egg.arrived(self) or now - self._t0 >= DRAG_EGG_WAIT):
                self._go("drag", now)   # 알이 발치에 닿음 → 끌기 그림(알이 품으로 — 따로 그린 알은 숨김)
                self._grab_at = now
            self._follow_grab(now)
            return events
        if self.state == "fly_loop":   # 용 날갯짓하며 내려옴 → 바닥에 닿자마자 그때 장 위에 연기 → 서기(사용자 12-06 '늦게 나옴')
            # 발(wing_feet — 장마다 놓는 자리 아래 d)이 바닥에 닿으면 펑(사용자 12-06 '꼬리 말고 다리가 닿기 직전') — 꼬리·날개 끝은 바닥 아래
            touch = self.floor.y - self.wing_feet.get(self.frame(now), 0.0)
            y = min(self.floor.y, self.pos[1] + FLY_DESCENT * dt)
            if y >= touch:
                y = max(self.pos[1], touch)
            self.pos = (self.pos[0], y)
            if y >= touch:
                self._transform("poof", now)
                if not self._front:
                    events.append(("say", "dropped"))
            return events
        if self.state == "fall":
            self._vy += GRAVITY * dt
            y = min(self.floor.y, self.pos[1] + self._vy * dt)
            self.pos = (self.pos[0], y)
            if y >= self.floor.y:
                self._go("land", now)
                if not self._front and not self._tp_fall:   # 게임 중엔 대사 없음(게임 중 놓기는 예전처럼 조용히)·순간이동
                    self._say_dropped(events)               # 공중 등장으로 떨어진 착지도 없음(나타날 때 teleport_air — 12-08)
                self._tp_fall = False
            return events
        if self.state in TELEPORTING:
            self._tick_teleport(now, dt, events)
            return events
        if self.state == "land" and self._land_alt:
            self._hop(now)
        if self.state in TALKING and self.state != "talk_end" and now >= self._talk_until:
            self._go("talk_end", now)  # 글자가 다 나옴 → 입 다묾 잠시
        if self.state == "sidesit_loop" and (now >= self._extra_until or self._goal == "corner"):
            self._go("sidesit_rise", now)   # 다 쉼(또는 게임이 앞으로 옴) → 일어나기 → 서기(구석은 그 뒤)
        if self.state == "eggpet_go" and (self.egg is None or self.egg.settled_at(self.pos[0] + self.egg.spot)
                                          or now - self._t0 >= EGG_PET_WAIT):
            self._go("eggpet", now)   # 알이 영상 알 자리에 멈춤 → 앉기(그때부터 영상 속 알 — 따라다니는 알 숨김)
        if self.state in self.profile.idle_states and self.state not in IDLE_SIT and now >= self._extra_until:
            self._go("stand", now)  # 대기 동작(머리 쓰다듬기·시계 보기) 끝 → 서 있기
            self._schedule_extra(now)
        if self.state == "pet_loop" and now - self._last_rub > RUB_STOP:
            self._pet_during_at = 0.0   # 멈추면 미뤄 둔 쓰다듬는 중 대사 없이 끝 대사만
            current = self.frame(now)
            self._go("pet_out", now)
            out = self._anim("pet_out")[0]
            if self.profile.pet_finish and current in out:   # 그 회차를 끊지 않고 지금 장부터 끝까지(0장 = 막 한 바퀴 끝 → 끝 장만)
                i = out.index(current) or len(out) - 1
                self._t0 = now - sum(self._anim("pet_out")[1][:i]) - 1e-6   # 소수 오차로 앞 장이 한 번 더 보이지 않게
            events.append(("say", "pet_end"))
            events.append(("pet_done",))
            return events
        if self._done(now):
            nxt = "stand" if self.state == "motion" else self.profile.next_map[self.state]
            queued, self._queued_talk = self._queued_talk, None
            if self.state == "surprise" and queued is not None and now < queued[0]:
                self._start_talk(now, queued[0], queued[1], queued[2])  # 클릭 반응 뒤 이어서 말함(이안)
                nxt = self.state
            if self.state == "getup" and self._goal == "corner" and self._near(self.home()):
                nxt = "crouch"  # 게임 중 구석에 놓였으면 그 자리에서 다시 앉는다
            if self.state == "sleep_up" and self._goal == "corner":
                # 게임 중이면 다시 구석 앉아 있기로(게임이 끝났으면 일어나기). 다래 영상판은 깨어 일어서며 끝나 → 다시 웅크려 앉기
                nxt = "crouch" if nxt == "stand" else self.profile.sit_state
            if nxt != self.state:
                self._go(nxt, now)
            if nxt == "stand":
                self._schedule_walk(now)
                self._schedule_extra(now)
                self._hurry_debut(now)
                queued_motion, self._queued_motion = self._queued_motion, None
                if queued_motion is not None:
                    self.play_motion(queued_motion, now)
            elif nxt == "pet_loop" and now - self._last_rub <= RUB_STOP / 3:   # 지금도 문지르는 중일 때만(막 손 뗐으면 끝 대사만)
                # 쓰다듬기 대사는 쓰다듬기 모션이 나올 때만(사용자 11-28): 시작 대사는 pet_loop 첫 장에서, 쓰는 중 대사는 그 말풍선이
                # 사라지고 짧은 틈 뒤 아직 쓰다듬는 중일 때 — pet_in(알아채는 앞부분) 동안은 대사 없음
                events.append(("say", "pet_start"))
                self._pet_during_at = now
        if self._pet_during_at:
            if self.state != "pet_loop":
                self._pet_during_at = 0.0
            elif now >= max(self._bubble_until, self._pet_during_at) + READ_GAP:   # 창 say()가 시작 말풍선이 사라지는 시각을 알려 줌
                events.append(("say", "pet_during"))
                self._pet_during_at = 0.0

        if self._land_say and self._press is None and not self.tumbling(now):
            self._land_say = False
            if not self._front:
                events.append(("say", "dropped"))
        said = ((self.profile.idle_say_alt if self._idle_alt else self.profile.idle_say) or {}).get(self.state)
        if said and self._idle_said != self.state and self.frame(now) == self.profile.anims[self.state][0][said[0]]:
            self._idle_said = self.state
            events.append(("say", said[1]))
        motion = self.motions.get(self.motion_key) if self.state == "motion" and self.motion_key else None
        if (motion is not None and motion.lines and not self._motion_quiet and not self._motion_said
                and self.frame(now) == motion.names()[min(motion.line_at, len(motion.names()) - 1)]):
            self._motion_said = True   # 동작 말풍선(기획 12-14) — 한 번 재생에 한 줄 무작위, 동작은 끊기지 않음
            events.append(("say_text", self.rng.choice(motion.lines)))
        rare = self.profile.rare_extra
        if rare and self.state == rare and self.profile.rare_say and not self._rare_said:
            index, situation = self.profile.rare_say
            if self.frame(now) == self.profile.anims[rare][0][index]:
                self._rare_said = True
                events.append(("say", situation))
        if self.profile.sleep_gap:
            if self.state in self.profile.sitting and self._front:
                if self._sleep_next == 0.0:
                    self._sleep_next = now + self.rng.uniform(*self.profile.sleep_gap)
                if self.state in ("sit_drowsy", "sit_doze", "sit_half", "sit_loop") and now >= self._sleep_next:
                    down = sum(self.profile.anims["sleep_down"][1])
                    self._sleep_until = now + down + self.rng.uniform(*self.profile.sleep_hold)
                    self._go("sleep_down", now)   # 엎드려 자기
                elif self.state == "sleep_loop" and now >= self._sleep_until:
                    self._go("sleep_up", now)     # 숨쉬다 다시 앉음
                    self._sleep_next = now + self.rng.uniform(*self.profile.sleep_gap)
            elif self.state not in self.profile.sitting:
                self._sleep_next = 0.0

        # 호감도 '같이 게임하기'는 진짜 게임 중일 때만(빈 바닥 없음은 안 셈) — 보스가 없어 게임 중 돌아다닐 때도 셈(12-02)
        if self._game_front and (self.state in self.profile.sitting or self.boss is False) and not self._dragging:
            self._corner_time += dt
            self._hunt_time += dt
            if self._corner_time >= 60.0:  # 1분마다 — 호감도(30분마다 +1·퀘스트 누적 분)는 창 쪽에서
                self._corner_time -= 60.0
                events.append(("corner_minute",))
            if self._hunt_time >= LONG_HUNT and self.state != self.profile.doze_state and self.state not in SLEEPING:
                self._hunt_time = 0.0
                events.append(("say", "long_hunt"))

        if self._goal == "roam" and self._spans is not None and not self._dragging:
            if self.state == "walk" and self._target is not None and not self._allowed(self._target[0]):
                self._walk_to((self._roam_x(), self.floor.y), now)    # 걷는 중 그 앞이 막힘 → 지금 빈 구간 안으로
            elif self.state == "stand" and not self._allowed(self.pos[0]):   # 대기 동작·모션 중이면 끝나고(사용자 11-28)
                self._walk_to((self._nearest_free(self.pos[0]), self.floor.y), now)   # 막힌 곳에 서 있음 → 가까운 빈 곳으로
        if self.state == "walk":
            self._step(dt, now)
        elif self.state != "stand" and self.state in (rare, "motion", *self.profile.idle_states, *EGG_PET_STATES):
            pass   # 대기·드문 동작·모션은 끝까지 — 걷기(돌아다니기·구석 가기)는 서 있기로 돌아온 뒤(사용자 11-28 'idle 중에는 끝나고 걷게')
        elif self.state == "stand":
            if self._goal == "corner":
                if self._near(self.home()):
                    self._go("crouch", now)
                else:
                    self._walk_to(self.home(), now)
            elif self._joy_due(now) and self.play_joy(self._joy[0], now):
                pass   # 보스 처치 기쁨 — 걷기·대기 동작보다 먼저
            elif self._teleport_due(now):
                self._start_teleport(now)
            elif now >= self._next_walk:
                self._walk_to((self._roam_x(), self.floor.y), now)
            elif self.state == "stand" and rare and now >= self._next_rare > 0:
                if self._next_idle - now < RARE_DEFER:   # 혼잣말이 곧 나올 차례 → 드문 동작은 다음 차례로
                    self._next_rare = now + RARE_DEFER
                else:
                    length = sum(self.profile.anims[rare][1])
                    self._next_rare = now + self.rng.uniform(*self.profile.rare_gap)
                    self._next_walk = max(self._next_walk, now + length + 1.0)       # 한 바퀴 다 하고 걷기
                    self._next_extra = max(self._next_extra, now + length + 1.0)     # 대기 동작과 안 겹침
                    self._rare_said = False
                    self._go(rare, now)
            elif self.state == "stand" and (self.profile.idle_extra or self.motion_weights) and now >= self._next_extra > 0:
                self._pick_idle(now)
            elif self.state == "stand" and self.motion_weights and self._next_extra == 0.0:
                self._schedule_extra(now)

        if now >= self._next_idle and rare and self.state == rare:
            self._next_idle = now + RARE_DEFER   # 드문 동작 중엔 혼잣말을 미룸
        if now >= self._next_idle:
            self._next_idle = now + self.rng.uniform(*IDLE_LINE)
            quiet = self.state in self.profile.sitting and self.state not in (
                "crouch", "sit_notice", self.profile.doze_state) + SLEEPING
            if self.state in STANDING or quiet or self.state == "sidesit_loop":
                events.append(("say", "idle"))
        return events

    # ---- 순간이동 '뿅'(기획 12-08 P2) -------------------------------------------------------------
    def _teleport_due(self, now: float) -> bool:
        """돌아다니는 중 순간이동 차례 — 게임·보스 구석 오가기 아님, 말풍선이 떠 있지 않을 때(대사 중 사라지지 않게)."""
        return (self.profile.teleport is not None and not self._front and self._goal != "corner" and self.egg is None
                and now >= self._next_tp > 0 and now >= self._bubble_until)

    def _start_teleport(self, now: float) -> None:
        """그 자리에 뿅 → 가장 밝은 장에서 사라짐 → 효과가 끝나면 도착 자리(같은 바닥 무작위 x, 가끔 공중)에 뿅."""
        self._next_tp = now + self.rng.uniform(*TELEPORT_GAP)
        x = self._roam_x()
        lift = 0.0
        if self.rng.random() < TP_AIR_CHANCE:
            lift = self.rng.uniform(*TP_AIR) * FIGURE_H * self.profile.scale
        self._tp_dest = (x, self.floor.y - lift)
        self._target = None
        self._tp_fx = (now, *self.pos)
        self._go("tp_out", now)

    def _tick_teleport(self, now: float, dt: float, events: list) -> None:
        t = now - self._t0
        if self.state == "tp_out":
            if t >= TP_LEN:   # 출발 효과 끝 → 도착 자리에서 다시 뿅
                self.pos = self._tp_dest or self.pos
                self.facing_left = self.rng.random() < 0.5
                self._tp_fx = (now, *self.pos)
                self._go("tp_in", now)
            return
        if self.state == "tp_in":
            air = self.pos[1] < self.floor.y - 1
            if air and t >= TP_SWAP_T:   # 공중에 나타남 → 대사 한 줄 + Starline 둥실·레나 떨어짐(효과는 나타난 자리에 계속)
                events.append(("say", "teleport_air"))
                if self.profile.teleport and self.profile.teleport[1] == "fall":
                    self._vy, self._tp_fall = 0.0, True
                    self._go("fall", now)
                else:
                    self._go("tp_float", now)
            elif not air and t >= TP_LEN:
                self._go("stand", now)
                self._schedule_walk(now)
            return
        y = min(self.floor.y, self.pos[1] + TP_FLOAT_SPEED * dt)   # tp_float — 서 있는 그림 그대로 천천히 바닥까지
        self.pos = (self.pos[0], y)
        if y >= self.floor.y:
            self._go("stand", now)
            self._schedule_walk(now)

    def teleport_hidden(self, now: float) -> bool:
        """순간이동으로 캐릭터를 안 그리는 동안(출발 가장 밝은 장부터 ~ 도착 가장 밝은 장 전)."""
        if self.state == "tp_out":
            return now - self._t0 >= TP_SWAP_T
        return self.state == "tp_in" and now - self._t0 < TP_SWAP_T

    def teleport_fx(self, now: float) -> tuple[str, float, float] | None:
        """지금 얹을 효과 장(tp_<원본 장>)과 지금 발 자리 기준 효과 자리(dx, dy) — 없으면 None."""
        if self._tp_fx is None:
            return None
        t0, x, y = self._tp_fx
        k = int((now - t0) / TP_FRAME)
        if k < 0 or k >= len(TP_FRAMES):
            if self.state not in ("tp_out", "tp_in"):
                self._tp_fx = None
            return None
        return f"tp_{TP_FRAMES[k]}", x - self.pos[0], y - self.pos[1]

    def _near(self, point: tuple[float, float]) -> bool:
        return math.dist(self.pos, point) < 2.0

    def _step(self, dt: float, now: float) -> None:
        if self._goal == "corner":
            self._target = self.home()
        target = self._target or self.pos
        dx, dy = target[0] - self.pos[0], target[1] - self.pos[1]
        dist = math.hypot(dx, dy)
        # 게임에 들어가면 서둘러 구석으로 — 멀어도 약 3초 안에 닿게(출발할 때 정한 빠르기)
        speed = self._speed if self._goal == "corner" else self.profile.walk_speed
        self._walk_rate = speed / self.profile.walk_speed  # 빨리 걸을 땐 걸음 그림도 그만큼 빨리(미끄러짐 줄임)
        if dist <= speed * dt or dist < 1.0:
            self.pos = target
            self._target = None
            if self._goal == "corner" and self._near(self.home()):
                self._go("crouch", now)
            else:
                self._go("stand", now)
                self._schedule_walk(now)
            return
        if abs(dx) > 0.5:
            self.facing_left = dx < 0
        self.pos = (self.pos[0] + dx / dist * speed * dt, self.pos[1] + dy / dist * speed * dt)

    # ---- 마우스 ------------------------------------------------------------------------------
    def press(self, now: float, x: float, y: float) -> None:
        """캐릭터 위에서 눌렀다(화면 좌표)."""
        self._press = (x, y)
        self._cursor = None
        self._grab = (x - self.pos[0], y - self.pos[1])

    def move(self, now: float, x: float, y: float) -> list[tuple]:
        if self._press is None:
            return []
        events: list[tuple] = []
        self._cursor = (x, y)
        if not self._dragging and self.state in TELEPORTING:
            return []   # 순간이동 중엔 안 잡힘(사라진 동안·둥실 내려오는 몇 초)
        if not self._dragging and math.dist(self._press, (x, y)) >= DRAG_START:
            self._dragging = True
            # 베르타(사용자 12-05): 알을 불러들이며 기다리지 않고 바로 끌기 그림 — 따로 그린 알은 drag 동안 숨고 R12 그림 속 알이 품으로.
            # 부화 뒤(알 없는 판 세트, egg.holds False) 새끼 용은 그 자리 공중에서 기다림
            self._drag_alt = ("drag2" in self.profile.anims and self.stage >= self.profile.alt_drag_stage
                              and (self._debut == "drag2" or self.rng.random() < 0.5))
            if self._drag_alt and self._debut == "drag2":
                self._debut = None
            self._end_visit(now)
            self._go("drag", now)
            self._grab_at = now
            # 잡힌 순간 하던 말은 끊음(창 말풍선·대사 목소리 — 사용자 11-28 '말하고 있을 때 잡으면 앞 말풍선이 안 사라짐')
            events.append(("drag_start",))
            events.append(("say", "drag2" if self._drag_alt else "drag"))   # 잡을 때마다 늘 한마디(사용자 11-28 '잡을 때마다 항상 나오게')
        if self._dragging:
            self._follow_grab(now)
        return events

    def _follow_grab(self, now: float) -> None:
        """끄는 중 펫 자리 = 커서 − 잡은 자리. 베르타는 끌기 그림 동안 잡은 자리를 알 바로 위(grab_target)로 부드럽게 옮김
        (사용자 12-05 '머리 쪽이 아니고 알 위쪽 — 몸이 가운데')."""
        if self._cursor is None:
            return
        if self.grab_target is not None and self.state == "drag":
            a = 1.0 - math.exp(-max(0.0, now - self._grab_at) / GRAB_EASE)
            self._grab = (self._grab[0] + (self.grab_target[0] - self._grab[0]) * a,
                          self._grab[1] + (self.grab_target[1] - self._grab[1]) * a)
        self._grab_at = now
        x, y = self._cursor
        self.pos = (x - self._grab[0], y - self._grab[1])

    def _drag_starting(self, now: float) -> bool:
        """끌기 시작 장면(drag_in) 재생 중인지."""
        drag_in = self._drag_in() if self.state == "drag" else None
        return drag_in is not None and now - self._t0 < sum(drag_in[1])

    def _transform(self, state: str, now: float) -> None:
        """변신 시작(fly = 사람 → 용, poof = 용 → 사람): 그때 장을 그대로 두고(held) 연기를 처음부터."""
        held = self.frame(now)
        self._go(state, now)
        self._held, self._smoke_t0, self._smoke_dy = held, now, 0.0

    def smoke(self, now: float) -> str | None:
        """지금 얹을 펑 연기 장(smoke_*) — 변신 시작부터 SMOKE 끝까지, 아니면 None(끌고 있으면 None)."""
        if self._smoke_t0 is None or self._dragging:
            return None
        dt = now - self._smoke_t0
        if dt < SMOKE_SWAP_TIME:
            i = int(dt / B)
        else:   # 바꾼 뒤는 배속(SMOKE_AFTER_SPEED)
            i = SMOKE_SWAP_INDEX + int((dt - SMOKE_SWAP_TIME) * SMOKE_AFTER_SPEED / B)
        if i >= len(SMOKE):
            self._smoke_t0 = None
            return None
        return SMOKE[i]

    def smoke_offset(self) -> float:
        """연기를 지금 놓는 자리에서 위로 옮겨 그릴 만큼(화면 px) — 착지 펑 뒤 서기로 내려앉은 만큼(연기는 착지 자리에)."""
        return self._smoke_dy if self._smoke_t0 is not None else 0.0

    def will_fly(self, now: float | None = None) -> bool:
        """지금 놓으면 용으로 내려오는지(베르타 — 창이 놓는 순간 R12 끝 → R13 첫 장 이음만큼 자리를 옮김).
        now를 주면 끌기 시작 장면 중 바닥 근처(놓으면 그냥 서기)는 False."""
        if not (self._press is not None and self._dragging and self.state == "drag" and "fly" in self.profile.anims):
            return False
        return now is None or not (self._drag_starting(now) and self.pos[1] >= self.floor.y - DRAG_LAND_SNAP)

    def will_fall(self) -> bool:
        """지금 놓으면 떨어지기(fall)로 가는지 — 끄는 중·바닥 위(게임 중에도, 사용자 11-30 — 펫 창이 놓는 순간 그림 자리를 맞출 때)."""
        return self._press is not None and self._dragging and self.pos[1] < self.floor.y - 1

    def release(self, now: float) -> list[tuple]:
        if self._press is None:
            return []
        self._press = None
        events: list[tuple] = []
        if not self._dragging and self.state in TELEPORTING:
            return events   # 순간이동 중 클릭은 받지 않음
        if self._dragging:
            self._dragging = False
            self._target = None
            self._land_alt = "land2" in self.profile.anims and not self._drag_alt   # 끌던 자세가 착지까지 이어짐
            if "fly" in self.profile.anims:   # 베르타: 놓은 자리에서 용으로 변신해 날갯짓하며 내려옴(공중·바닥 모두)
                if self._front:
                    self.corner = None
                    self._pick_edge()
                    self._goal = "corner"
                if self.state == "drag_egg" or (self._drag_starting(now) and self.pos[1] >= self.floor.y - DRAG_LAND_SNAP):
                    # 끌기 시작 장면 중 바닥 근처에서 놓음(거의 클릭) — 용으로 안 바뀌고 그대로 서기
                    self.pos = (self.pos[0], self.floor.y)
                    self._go("stand", now)
                    self._schedule_walk(now)
                else:
                    self.pos = (self.pos[0], min(self.floor.y, self.pos[1]))
                    self._transform("fly", now)
                return events
            if self._front:  # 게임 중 놓음 → 떨어져 착지한 뒤 가까운 화면 끝으로 가서 앉기(사용자 11-30 '근처 구석으로 가게 해줘' —
                # 놓은 자리를 구석으로 저장하지 않음, 공중에 앉지 않음)
                self.corner = None
                self._pick_edge()   # 놓은 x 기준 가까운 끝(가운데보다 왼쪽이면 왼쪽 끝)
                self._goal = "corner"
                if self.pos[1] < self.floor.y - 1:   # 공중에서 놓음 → 게임 밖처럼 떨어져 착지
                    self._vy = 0.0
                    self._go("fall", now)
                else:
                    self.pos = (self.pos[0], self.floor.y)
                    self._go("land", now)
            elif self.pos[1] < self.floor.y - 1:
                self._vy = 0.0
                self._go("fall", now)
            else:
                self.pos = (self.pos[0], self.floor.y)
                self._go("land", now)
                self._say_dropped(events)
            return events
        events.append(("click",))
        self._land_say = False   # 비틀거리는 중 누르면 착지 말은 안 함
        if self.state in UPRIGHT:
            stroking = self.profile.idle_extra is not None and self.state == self.profile.idle_extra
            self._target = None
            # 이안: 클릭 반응 그림(쓰다듬기 첫 장)은 머리 크기가 달라 튀어 보여(사용자 11-24) 바로 말하기 — 말풍선이 뜨면
            # talk가 사이 → 입으로 시작
            self._go("stand" if self.profile.click_talks else "surprise", now)
            self._schedule_extra(now)
            events.append(("say", "idle_extra_click" if stroking else "click_stand"))
        elif self.profile.doze_state is not None and (self.state == self.profile.doze_state
                                                      or self.state in ("sleep_down", "sleep_loop")):
            # 엎드려 자는 중이면 엎드린 자세에서 일어나는 영상으로(사용자 12-10 '잘 때에서 깨기로 바뀔 때 위치가 바뀜' — 앉아 졸다
            # 깨기 첫 장은 앉은 자세라 엎드린 장에서 한 장에 바뀜). 엎드리는 중 앞 절반은 아직 앉은 자세에 가까워 깨기 그대로
            lying = self.state == "sleep_loop" or (
                self.state == "sleep_down" and now - self._t0 >= sum(self._anim("sleep_down")[1]) / 2)
            self._go("sleep_up" if lying and self.profile.lying_click_up else "wake", now)
            events.append(("say", "click_sleep"))
        elif self.state in self.profile.sitting:
            self._go("sit_notice", now)
            events.append(("say", "click_sit2" if self.profile.edge_lean and self._sit_alt else "click_sit"))   # 기대 있을 때 말이 따로(모나)
        elif self.state in IDLE_SIT:   # 바닥에 앉아 쉬는 중 — 일어나지 않고 말풍선만(앉아 있기는 그때 장 그대로)
            if self.state == "sidesit_loop":
                self._go("sidesit_notice", now)
            events.append(("say", "click_sit"))
        return events

    def hover(self, now: float, x: float, on_head: bool) -> list[tuple]:
        """누르지 않은 채 캐릭터 위를 움직임. 머리 위를 좌우로 2번 이상 왕복(한 번에 RUB_MIN 이상)하면 쓰다듬기."""
        if self._press is not None or not on_head:
            self._rub_x, self._rub_dir, self._rub_turns = None, 0, []   # 머리를 벗어나면 처음부터 셈
            return []
        if self.state in ("pet_in", "pet_loop"):
            self._last_rub = now
            return []
        if self.zzz():   # 졸 때 머리 문지르기 — 깨우지 않고 알리기만(다래 50 퀘스트 '졸 때 쓰다듬기', 12-03)
            return [("doze_pet",)] if self._rubbed(now, x - self.pos[0]) else []
        if self.state not in UPRIGHT:
            return []
        if self._rubbed(now, x - self.pos[0]):
            self._target = None
            self._pet_reached_loop = False
            self._last_rub = now
            self._go("pet_in", now)
        return []   # 쓰다듬기 대사는 쓰다듬기 모션(pet_loop)이 시작될 때(사용자 11-28)

    def _rubbed(self, now: float, x: float) -> bool:
        """머리 위 좌우 왕복을 셈 — RUB_REVERSALS번 돌아서면 True(그때 셈은 처음부터).
        x는 펫 기준 x — 걷는 중 펫 이동이 더해져 왕복 폭이 모자라지 않게(QA 11-26 '걸을 때 쓰다듬기 안 됨')."""
        if self._rub_x is None:
            self._rub_x, self._rub_dir, self._rub_from = x, 0, x
            return False
        d = x - self._rub_x
        if d == 0:
            return False
        direction = 1 if d > 0 else -1
        if self._rub_dir and direction != self._rub_dir:  # 돌아섬 — 지난 방향으로 충분히 움직였을 때만 전환 1번
            if abs(self._rub_x - self._rub_from) >= RUB_MIN:
                self._rub_turns = [t for t in self._rub_turns if now - t <= RUB_WINDOW] + [now]
                if self.state == "walk":   # 걷다가 머리 위에서 손이 왔다 갔다 → 멈춰 서서 손을 기다림
                    self._target = None
                    self._go("stand", now)
                    self._schedule_walk(now)
            self._rub_from = self._rub_x
        elif not self._rub_dir:
            self._rub_from = self._rub_x
        self._rub_dir = direction
        self._rub_x = x
        if len(self._rub_turns) >= RUB_REVERSALS:
            self._rub_turns = []
            return True
        return False

    def notify(self, now: float) -> None:
        """목소리 알림 — 앉아 있으면 알아챔, 서 있으면 알아챔(!) 한 번(말풍선은 창이 띄움)."""
        if self.state in self.profile.sitting:
            self._go("sit_notice", now)
        elif self.state in UPRIGHT and not self.talk_waits():   # 대기 동작·모션 중이면 끝까지(말풍선은 끝난 뒤, 사용자 12-10)
            self._target = None
            self._go("alert", now)

    def talk(self, now: float, chars: int, mood: str = "normal") -> bool:
        """말풍선이 뜸 — 서 있으면(걷던 중이면 멈추고) 말하기: 글자가 다 나올 때까지 분위기별 그림.
        앉아 있거나 다른 동작 중이면 그림은 그대로(말풍선만). 말하기로 바꿨으면 True."""
        if self.state == "surprise" and self.profile.talk_after_surprise and not self._dragging:
            self._queued_talk = (now + max(0.6, chars * TYPE_SECONDS), mood, chars)  # 클릭 반응이 끝나면 이어서 말함
            return False
        if self.state not in UPRIGHT or self._dragging:
            return False
        if self.talk_waits():
            return False   # 대기 동작·모션은 끝까지 — 창(PetWindow.say)이 말풍선을 끝난 뒤로 미룸(사용자 12-10)
        if self.profile.rare_extra and self.state == self.profile.rare_extra:
            return False   # 드문 동작 중 말풍선(Starline 재채기 '누가 내 욕하나?')은 그림 위에만 — 동작은 끝까지(QA 11-25)
        if self.state in (self.profile.idle_say or {}) or self._motion_talks():
            return False   # 대사가 있는 대기 동작(Starline 힘 폭주)·호감도 모션도 말풍선은 그림 위에만 — 동작은 끝까지
        self._target = None
        # 그 분위기 그림이 없는 캐릭터(아리아 '생각', 이안 생각·기쁨)는 보통 말하기로
        self._start_talk(now, now + max(0.6, chars * TYPE_SECONDS), mood, chars)
        return True

    def talk_waits(self) -> bool:
        """서서 하는 대기 동작·호감도 모션 중 — 말풍선(혼잣말·알림·퀘스트 대사)은 동작이 끝난 뒤에(사용자 12-10 '동작은 끝까지,
        말풍선은 끝난 뒤'). 드문 동작·대사 있는 대기 동작(말풍선만 그림 위)·끌기 중은 아님 — 클릭·끌기는 예전처럼 바로 끊음."""
        if self._dragging or self.state in ("stand", "walk") or self.state not in STANDING:
            return False
        if self.profile.rare_extra and self.state == self.profile.rare_extra:
            return False
        return self.state not in (self.profile.idle_say or {}) and not self._motion_talks()

    def _motion_talks(self) -> bool:
        """동작 말풍선이 있는 호감도 모션 중(♥100·125·150 — 말풍선은 그림 위에, 동작은 끝까지). 이벤트 첫 재생(quiet)은 아님
        — 그때 오는 말풍선(이벤트 ③)은 동작이 끝난 뒤."""
        if self.state != "motion" or self._motion_quiet or not self.motion_key:
            return False
        motion = self.motions.get(self.motion_key)
        return bool(motion is not None and getattr(motion, "lines", ()))

    def hurry(self, now: float) -> None:
        """말풍선이 기다리면 반복 구간이 긴 모션(레나 공중 앉기 10~20초)은 이번 바퀴에서 반복을 끝내고 마무리로.
        여러 바퀴 도는 대기 동작(laps)도 이번 바퀴 끝에서 서기로."""
        if self.state in self.profile.idle_states and self.state not in IDLE_SIT:
            _frames, times, loop = self._anim(self.state)
            lap = sum(times)
            if loop and lap > 0:
                laps = math.floor((now - self._t0) / lap) + 1
                self._extra_until = min(self._extra_until, self._t0 + laps * lap)
            return
        if self.state != "motion" or self._motion_loop is None:
            return
        start, size, tail = self._motion_loop
        seq = list(self._motion_seq)
        t, i = now - self._t0, 0
        while i < len(seq) and t >= seq[i][1]:
            t -= seq[i][1]
            i += 1
        loop_end = len(seq) - tail
        if i >= loop_end:
            return
        cut = start + ((max(i, start) - start) // size + 1) * size
        if cut < loop_end:
            self._motion_seq = tuple(seq[:cut] + seq[loop_end:])

    def hold_talk(self, until: float) -> None:
        """대사 목소리가 글자보다 길면 말하기 그림을 소리 끝까지 유지(입 움직임). 짧으면 글자 기준 그대로."""
        if self.state in TALKING and self.state != "talk_end":
            self._talk_until = max(self._talk_until, until)

    def dragging(self) -> bool:
        return self._dragging
