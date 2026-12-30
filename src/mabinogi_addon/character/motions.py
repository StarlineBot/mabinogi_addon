"""호감도 모션(25·75 보상, docs/characters/호감도_모션.md '앱 동작' — 사용자 11-26 확정; ♥100·125·150 다래·레나·이안 기획 12-14).

모션 하나 = 시작(소품 꺼냄) → 반복 구간 2~3번 → 끝(소품 치우고 서 있기 자세). 반복 구간은 그 문서의 프레임 설명
('A/B 번갈아 반복')으로 정함. 레나 공중 앉기만 반복을 길게(10~20초). 반복 설명이 없는 모션(이안 옷매무새·Starline)은 한 번.
그림 파일은 assets/characters/<폴더>/<key>_N.png(착장은 outfits/<옷>/ 같은 이름).
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass
from functools import lru_cache

FRAME = 0.3     # 한 장 시간(초)


@dataclass(frozen=True)
class Motion:
    stage: int                         # 열리는 호감도 구간
    key: str                           # 파일 이름 앞부분(motion_water → motion_water_0.png …)
    count: int                         # 장 수
    loop: tuple[int, int] | None       # 반복 구간 [시작, 끝) — 없으면 한 번
    long_loop: tuple[float, float] | None = None   # 반복을 이 초만큼(레나 공중 앉기)
    hold: tuple[tuple[int, float], ...] = ()       # 장마다 머무는 시간(번호, 초) — 없으면 FRAME(다래 양인형 안기 2.1초, 레나 마법서 이 악묾 0.6·'탁' 1.2초, 아리아 물주기 화분 들어 보이기·화관 쓴 장 2.0초, 11-26·11-30 · Starline 영상판 손가락 총 9번·모자에 손 넣기 7번 1.0초, 11-27)
    frame: float = FRAME                            # 한 장 시간(Starline 영상판 0.1초, 11-27)
    frames: tuple[str, ...] = ()                    # 장 이름을 직접(레나 영상판 공중 앉기 = 구석 앉기·가만히·내려오기 장 그대로)
    lift: tuple | None = None                       # 떠오르기(올림 px, 둥둥 ±px, 주기 초, 올라가는 장 수, 내려오는 장 수) — 키 190 기준
    lines: tuple[str, ...] = ()                     # 동작 말풍선(기획 12-14 ♥100·125·150) — 한 번 재생에 한 줄 무작위(녹음 없음)
    line_at: int = 0                                # 말풍선을 띄우는 장 번호(그 동작이 가장 잘 보이는 장)
    effect: str = ""                                # 뒤에 그리는 효과 묶음(assets/effects/<이름> — Starline 한 손 마법, 기획 12-15)

    def names(self) -> tuple[str, ...]:
        return self.frames or tuple(f"{self.key}_{i}" for i in range(self.count))

    def sequence(self, rng: random.Random) -> tuple[tuple[str, float], ...]:
        """(프레임, 초) 순서 — 반복 구간은 2~3번(긴 반복이면 그 시간만큼)."""
        names = self.names()
        held = dict(self.hold)
        dur = {name: held.get(i, self.frame) for i, name in enumerate(names)}
        if self.loop is None:
            return tuple((n, dur[n]) for n in names)
        a, b = self.loop
        part = names[a:b]
        if self.long_loop is not None:
            reps = max(2, round(rng.uniform(*self.long_loop) / (self.frame * len(part))))
        else:
            reps = rng.randint(2, 3)
        order = names[:a] + part * reps + names[b:]
        return tuple((n, dur[n]) for n in order)


MOTIONS: dict[str, tuple[Motion, ...]] = {
    # 아리아 영상판(기획 11-29): 물 주기 30장 0.1초, 화관 2차 영상 30장. 사용자 11-30 '화관은 마지막에 쓰고 좀 지속되게, 물주기도 마지막에
    # 화분 든 게 보일 수 있게'(기본옷·착장 공통): 화분 들어 보이는 23번(25번은 이미 화분 치운 장)·화관 쓰고 웃는 23번 2.0초.
    # 착장은 SHEET_MOTIONS로 예전 그림 그대로
    "아리아": (Motion(25, "motion_water", 30, None, hold=((23, 2.0),), frame=0.1),
              Motion(75, "motion_wreath", 30, None, hold=((23, 2.0),), frame=0.1),
              # ♥100·125·150(기획 12-15): 다래·레나·이안과 같은 규칙 — 40장 0.1초 한 번, 말풍선 한 줄 무작위
              Motion(100, "motion_heal_ball", 40, None, frame=0.1, line_at=12,
                     lines=("통, 통~ 치유빛 공놀이야!", "아픈 데 있으면 말해~ 바로 고쳐 줄게!", "헤헤, 이거 생각보다 재밌다~")),
              Motion(125, "motion_burnt_cookie", 40, None, frame=0.1, line_at=16,
                     lines=("짜잔~ …어? 아, 아무것도 아니야!", "이번엔 진짜 잘 구운 줄 알았는데~", "요리는 비밀! 치유 마법은 자신 있어!")),
              Motion(150, "motion_picnic_skip", 40, None, frame=0.1, line_at=12,
                     lines=("소풍 가자~! 빨리 와!", "도시락 챙겼어? 헤헤, 난 챙겼지~", "날씨 최고야! 얼른~!"))),
    # 양인형: 6번(인형을 안아 올림)은 2.1초 머묾(사용자 11-26 '껴안고 있는 프레임이 좀 유지되어야')
    # 다래 영상판(기획 11-28): 30장 0.1초 한 번 — 양 인형 15번(꼭 안음) 1.0초
    # ♥100·125·150(기획 12-14): 40장 0.1초 한 번(00·39 = 서기), 말풍선 한 줄 무작위 — 125는 이벤트로 열림(첫 재생은 말풍선 없이)
    "다래": (Motion(25, "motion_sheep_doll", 30, None, hold=((15, 1.0),), frame=0.1),
             Motion(75, "motion_bubbles", 30, None, frame=0.1),
             Motion(100, "motion_dream_cloud", 40, None, frame=0.1, line_at=10,
                    lines=("꿈 한 조각… 너한테 보내 줄게…", "후~ …좋은 꿈 꿔…", "몽글몽글… 이거, 내 꿈이야…")),
             Motion(125, "motion_key_door", 40, None, frame=0.1, line_at=20,
                    lines=("쉿… 꿈으로 가는 문이야…", "잠깐만 열어 볼게… 너만 봐…", "별빛 새어 나온다… 예쁘지…?")),
             Motion(150, "motion_sunshade", 40, None, frame=0.1, line_at=16,
                    lines=("눈부셔… 오늘은 일찍 깼어…", "햇살… 따뜻하다…", "날씨 좋네… 낮잠 자기 딱…"))),
    # 레나 영상판(기획 11-28): 마법서 = 펼치기 30장 → 덮기 30장(펼친 29번 1.0초), 공중 앉기 = 구석 앉기 → 가만히 반복 10~20초 →
    # 내려오기(구석과 같은 장) + 머리 하나 높이(키 190 기준 55px)로 떠오름·±5 둥둥(사용자 11-28 '앉기에서 위로 띄우기만 하면 공중 앉기')
    "레나": (Motion(25, "motion_grimoire", 60, None, hold=((29, 1.0),), frame=0.1),
             Motion(75, "motion_float_sit", 90, (30, 60), (10.0, 20.0), frame=0.1,
                    frames=(*(f"crouch_{i}" for i in range(30)), *(f"sit_{i}" for i in range(30)),
                            *(f"rise_{i}" for i in range(30))),
                    lift=(55.0, 5.0, 2.4, 30, 30)),
             Motion(100, "motion_circle_check", 40, None, frame=0.1, line_at=14,
                    lines=("하나, 둘, 셋. …완벽해. 당연하지.", "마법진 점검 끝. 흠잡을 데 없네.", "뭘 봐? 이 정도는 기본이거든.")),
             Motion(125, "motion_first_magic", 40, None, frame=0.1, line_at=18,
                    lines=("…처음 배운 마법이야. 비밀이다?", "유치하다고 웃으면 죽어.", "…예쁘지? 아, 아무것도 아냐!")),
             Motion(150, "motion_toast", 40, None, frame=0.1, line_at=10,
                    lines=("건배. …흥, 너 때문에 드는 거 아니거든.", "마탑 연회보다 여기가 낫네. …조금.", "한 모금만이야. 취하면 곤란하니까."))),
    # 이안 영상판(기획 11-29): 옷매무새·차 마시기 30장 0.1초 한 번
    "이안": (Motion(25, "motion_tidy", 30, None, frame=0.1), Motion(75, "motion_tea", 30, None, frame=0.1),
             Motion(100, "motion_stamp", 40, None, frame=0.1, line_at=8,
                    lines=("결재 완료입니다.", "승인. …다음 서류.", "쾅. 처리했습니다.")),
             Motion(125, "motion_clock", 40, None, frame=0.1, line_at=12,
                    lines=("5분 빠르게. 늦지 않으려면요.", "…시계는 늘 5분 앞에 둡니다.", "이건 비밀입니다. 아시죠?")),
             Motion(150, "motion_salute", 40, None, frame=0.1, line_at=10,
                    lines=("길드 사무관 이안, 근무 중입니다.", "정복을 입으면 자세도 바르게.", "경례. …오늘도 수고 많으십니다."))),
    # 시엘(기획 12-01, 사용자 '25는 왕족식 인사, 75는 무릎'): 40장 0.1초 — 가장 깊이 숙인 15번 1.0초, 무릎 꿇고 손 내민 20번 2.0초
    "시엘": (Motion(25, "motion_bow", 40, None, hold=((15, 1.0),), frame=0.1),
            Motion(75, "motion_kneel", 40, None, hold=((20, 2.0),), frame=0.1),
            # ♥100·125·150(기획 12-15)
            Motion(100, "motion_poem", 40, None, frame=0.1, line_at=10,
                   lines=("별은.. 밤마다 같은 자리에.. 좋은 구절이죠?", "시를 읽으면.. 마음이 조용해져요.", "부끄러우니까.. 너무 보지 마세요.")),
            Motion(125, "motion_violin", 40, None, frame=0.1, line_at=12,
                   lines=("조금만.. 들어 주실래요?", "검보다.. 이게 더 좋아요. 비밀이에요.", "서툴러도.. 웃지 마세요.")),
            Motion(150, "motion_mug", 40, None, frame=0.1, line_at=14,
                   lines=("후.. 따뜻해요.", "오늘은.. 조용한 휴일이네요.", "같이 한 잔.. 하실래요?"))),
    "Starline": (Motion(25, "motion_flame_shot", 30, None, hold=((9, 1.0),), frame=0.1),   # 영상판(11-27) 30장 0.1초
                  Motion(75, "motion_hat_magic", 30, None, hold=((7, 1.0),), frame=0.1),
                  # ♥100·125(기획 12-15 S59·S60): 30장 0.1초 한 번(00·29 = 서기). 한 손 마법은 틀 때마다 효과 셋 중 하나를 캐릭터 뒤에
                  Motion(100, "motion_hand_magic", 30, None, frame=0.1, line_at=12, effect="magic",
                         lines=("너한테만 보여 주는 거야. 이 정도는 한 손으로~", "크크, 놀랐어? 이건 몸풀기야.",
                                "쉿. 다른 애들한텐 비밀이다? 크크.")),
                  Motion(125, "motion_carrot", 30, None, frame=0.1, line_at=12,
                         lines=("당근? 치워. 토끼라고 다 좋아하는 줄 알아?", "누가 자꾸 당근을 주는 거야… 펑!",
                                "이 얘기 퍼뜨리면 저주야. 크크."))),
}


@dataclass(frozen=True)
class Reveal:
    """호감도로 섞이는 원래 동작(Profile.stage_idle·alt_sit_stage·alt_drag_stage — 모나 12-28). 따로 만든 motion_* 그림이 없어
    MOTIONS가 아니라 여기 적고, 구간이 오르면 한 번 바로 보여 주고 추억 칸에 넣는다."""
    stage: int
    state: str      # Brain 동작 이름
    title: str      # 추억 칸 이름
    still: str      # 추억 칸 대표 장

    @property
    def key(self) -> str:
        return SHOW + self.state

    def names(self) -> tuple[str, ...]:
        return (self.still,)


SHOW = "show_"   # 추억 칸에서 누른 Reveal — Brain.show_stage로(말풍선까지 평소처럼)
REVEALS: dict[str, tuple[Reveal, ...]] = {
    "모나": (Reveal(50, "caught", "들킨 기지개", "caught_52"), Reveal(75, "crouch2", "화면 끝에 기대기", "lean_70"),
             Reveal(100, "cheer", "거꾸로 응원", "cheer_30"), Reveal(125, "mimic", "네 흉내", "mimic_54"),
             Reveal(150, "drag2", "늘어지기", "droop_60"), Reveal(175, "tease_snack", "과자 메롱", "tease_snack_86")),
    # 둘째 말하기·둘째 앉기(기획 12-30 — docs/characters/둘째동작.md)
    "베르타": (Reveal(25, "talk2", "편한 이야기", "talk_b_m2_0"), Reveal(75, "crouch2", "의자와 뜨개질", "chair_64")),
    "비요른": (Reveal(50, "talk2", "주머니에 손", "talk_b_m1_0"), Reveal(100, "crouch2", "책상다리", "legs_72")),
}


def reveals(folder: str) -> tuple[Reveal, ...]:
    return REVEALS.get(folder, ())


# 동행 탭 '추억' 칸 이름(기획 12-03 8-2절)
TITLES = {
    "motion_water": "물 주기", "motion_wreath": "화관", "motion_sheep_doll": "양 인형", "motion_bubbles": "비눗방울",
    "motion_grimoire": "마법서", "motion_float_sit": "공중 앉기", "motion_tidy": "옷매무새", "motion_tea": "차 한 잔",
    "motion_bow": "인사", "motion_kneel": "무릎 꿇기", "motion_flame_shot": "손가락 불꽃", "motion_hat_magic": "모자 마술",
    "motion_dream_cloud": "꿈 구름", "motion_key_door": "열쇠 문", "motion_sunshade": "햇살 차양",
    "motion_circle_check": "마법진 점검", "motion_first_magic": "첫 마법", "motion_toast": "건배",
    "motion_stamp": "도장", "motion_clock": "5분 시계", "motion_salute": "거수경례",
    "motion_heal_ball": "치유빛 공", "motion_burnt_cookie": "탄 쿠키", "motion_picnic_skip": "소풍 스킵",
    "motion_poem": "시집", "motion_violin": "바이올린", "motion_mug": "머그잔",
    "motion_hand_magic": "한 손 마법", "motion_carrot": "당근",
}


@lru_cache(maxsize=None)
def effect_meta(group: str) -> dict:
    """뒤에 그리는 효과 묶음 meta.json(scripts/build_magic_effect) — 없거나 깨지면 {}(효과 없이 동작만)."""
    from .. import paths
    try:
        data = json.loads((paths.resource_dir() / "effects" / group / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and isinstance(data.get("effects"), dict) else {}


def effect_variants(group: str) -> tuple[str, ...]:
    """그 묶음에서 고를 효과 이름(정렬 — 같은 rng면 같은 효과)."""
    return tuple(sorted(effect_meta(group).get("effects", {}))) if group else ()


def title(m: Motion | Reveal) -> str:
    if isinstance(m, Reveal):
        return m.title
    return TITLES.get(m.key, m.key)


def poster(m: Motion | Reveal) -> str:
    """추억 칸 대표 장 — 오래 머무는 장(가장 긴 hold), 없으면 가운데 장."""
    names = m.names()
    if isinstance(m, Reveal):
        return m.still
    if m.hold:
        return names[max(m.hold, key=lambda h: h[1])[0]]
    return names[len(names) // 2]


# 착장(영상판 그림 없음)을 입었을 때 — 예전 시트 8장 모션(양인형 6번 2.1초: 사용자 11-26 '껴안고 있는 프레임이 좀 유지되어야')
SHEET_MOTIONS: dict[str, tuple[Motion, ...]] = {
    "이안": (Motion(25, "motion_tidy", 8, None), Motion(75, "motion_tea", 6, (2, 4))),
    "아리아": (Motion(25, "motion_water", 8, (2, 4), hold=((6, 2.0),)), Motion(75, "motion_wreath", 8, (2, 4), hold=((5, 2.0),))),
    "다래": (Motion(25, "motion_sheep_doll", 8, (2, 4), hold=((6, 2.1),)), Motion(75, "motion_bubbles", 8, (2, 4))),
    "레나": (Motion(25, "motion_grimoire", 8, (2, 4), hold=((4, 0.6), (5, 1.2))), Motion(75, "motion_float_sit", 8, (2, 5), (10.0, 20.0))),
}


def of(folder: str, dressed: bool = False) -> tuple[Motion, ...]:
    """그 캐릭터 모션 — 착장 폴더 그림을 입었고(dressed) 그 캐릭터가 영상판이면 예전 시트 모션."""
    if dressed and folder in SHEET_MOTIONS:
        return SHEET_MOTIONS[folder]
    return MOTIONS.get(folder, ())


def frame_names(folder: str, dressed: bool = False) -> set[str]:
    return {n for m in of(folder, dressed) for n in m.names()}


def unlocked(folder: str, stage: int, frames, dressed: bool = False) -> dict[str, float]:
    """열린 모션 → 고를 무게(지금 구간에서 새로 열린 것 2배). 그림이 다 있는 것만(입은 옷에 없으면 빠짐)."""
    out = {}
    for m in of(folder, dressed):
        if m.stage <= stage and all(n in frames for n in m.names()):
            out[m.key] = 2.0 if m.stage == stage else 1.0
    return out
