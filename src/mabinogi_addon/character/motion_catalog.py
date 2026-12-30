"""제작자 시험 칸 '모션 보기' 목록(기획 12-09 — docs/pet-game-awareness-spec.md 8-2절) — Qt 없이 이름·묶음만.

코드 → 런타임 동작 → 시스템 영향
- entries()가 캐릭터 프로필(brain.Profile 동작 표)·호감도 모션(motions)·지금 입은 옷에 있는 그림 이름으로
  (묶음, 키, 글) 줄을 만든다. 그림이 하나라도 빠진 동작은 넣지 않음. 시험 칸을 열 때 한 번 — 문자열 몇십 개라 영향 없음.
- 키는 재생 쪽이 알아듣는 이름: 동작 상태 이름(nod·surprise …), 호감도 모션 key(motion_*), 특수 'teleport'·'babydash'.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable

GROUPS = ("대기", "이동", "반응", "구석", "호감도 모션", "특수")

# 동작 상태 → 한국어 이름(만든 영상과 짝 찾기 쉽게). 캐릭터마다 다른 것은 BY_FOLDER가 이김. 없는 이름은 앱 이름만.
NAMES = {
    "stretch": "기지개", "sneeze": "재채기", "magic": "마법 연습 펑", "watch": "시계 보기", "hairstroke": "머리 쓰다듬기",
    "flame": "불꽃 놀이", "laugh": "웃음", "chin": "턱 괴기", "rampage": "힘 폭주하는 척", "rift": "차원 균열 장난", "tidy": "어깨 금장 정돈",
    "tidy2": "소매 팔찌 정돈", "nod": "꾸벅 졸다 깸", "fidget": "두 손 머뭇머뭇", "candy": "사탕 먹기", "spell": "마법 성공",
    "memo": "수첩 일정 체크", "papers": "서류 정리", "yawn": "하품 참기", "lookup": "하늘 올려다보기", "bird": "작은 새",
    "behind": "뒷짐 까딱", "wave": "손 흔들기", "hum": "콧노래 빙글", "sidesit": "옆으로 앉아 쉬기", "cross": "다리 꼬기",
    "cross2": "다리 꼬기 2", "think": "생각 잠김", "neck": "목 풀기", "ahem": "헛기침",
    "whisper": "알에게 속삭이기", "lullaby": "자장가", "knit": "뜨개질", "babywave": "새끼 용에게 손 흔들기",
    "hips": "허리 손", "caught": "들킨 기지개", "snack": "과자 먹기", "boo": "우우 야유", "cheer": "거꾸로 응원",
    "mimic": "네 흉내", "tease_snack": "과자 메롱", "drag2": "끌기 2", "land2": "착지 2", "talk2": "말하기 2", "crouch2": "구석 자세 2", "rise2": "구석 자세 2에서 일어나기",
    "handwarm": "손난로 몰래", "holdsneeze": "재채기 참기", "breath": "입김 움츠리기", "eggpet": "앉아서 알 쓰다듬기",
    "walk": "걷기", "surprise": "깜짝 놀람", "pet": "쓰다듬기", "talk": "말하기", "talk_happy": "기쁘게 말하기", "talk_think": "생각하며 말하기",
    "alert": "알림 말하기", "joy": "기뻐하기", "drag": "끌기", "fall": "떨어지기 착지",
    "crouch": "구석에 앉기", "sit_notice": "앉아서 알아챔", "rise": "일어나기", "sit_doze": "앉아서 졸기", "wake": "앉아 졸다 깨기",
    "sleep": "엎드려 자기·깨기", "getup": "일어나기(시트)",
    "teleport": "순간이동", "babydash": "새끼 용 빠르게 날기", "fly": "용 변신", "egg_spin": "알 팽이",
}
BY_FOLDER = {("비요른", "watch"): "경계 살피기", ("레나", "tidy"): "옷 정돈 확인", ("모나", "surprise"): "딱콩", ("모나", "drag2"): "늘어져 끌리기", ("모나", "land2"): "비틀비틀 착지",
             ("모나", "crouch2"): "화면 끝에 기대기", ("모나", "rise2"): "기대다 일어나기",
             ("베르타", "talk2"): "뺨에 손끝 대고 말하기", ("베르타", "crouch2"): "의자에 앉아 뜨개질", ("베르타", "rise2"): "의자에서 일어나기",
             ("비요른", "talk2"): "주머니에 손 넣고 말하기", ("비요른", "crouch2"): "책상다리로 앉기", ("비요른", "rise2"): "책상다리에서 일어나기"}
MOTION_NAMES = {   # 호감도 모션 key → 이름
    "motion_sheep_doll": "양 인형 안기", "motion_bubbles": "비눗방울", "motion_flame_shot": "손가락 불꽃",
    "motion_hat_magic": "모자 마술", "motion_grimoire": "마법서", "motion_float_sit": "공중 앉기", "motion_tidy": "정리하기",
    "motion_tea": "차 마시기", "motion_bow": "인사", "motion_kneel": "무릎 꿇기", "motion_water": "물 주기",
    "motion_wreath": "화관 쓰기",
}
# 한 항목 = 이 동작들 그림이 다 있어야(첫 상태나 항목 이름과 같은 상태가 있으면 넣음 — 나머지는 있으면 같이 재생.
# 끌기는 시작 장면 drag_in이 없는 캐릭터도 있음: 모나 바둥바둥)
REACT = (("surprise", ("surprise",)), ("pet", ("pet_in", "pet_loop", "pet_out")), ("talk", ("talk", "talk_end")), ("talk2", ("talk2",)),
         ("talk_happy", ("talk_happy",)), ("talk_think", ("talk_think",)), ("alert", ("alert",)), ("joy", ("joy",)),
         ("drag", ("drag_in", "drag")), ("drag2", ("drag_in2", "drag2")), ("fall", ("fall", "land")),
         ("land2", ("land2",)))
CORNER = (("crouch", ("crouch", "sit_loop")), ("sit_notice", ("sit_notice",)), ("rise", ("rise",)),
          ("crouch2", ("crouch2", "sit_loop2")), ("rise2", ("rise2",)),
          ("sit_doze", ("sit_drowsy", "sit_doze")), ("wake", ("wake",)), ("sleep", ("sleep_down", "sleep_loop", "sleep_up")),
          ("getup", ("getup",)))


def label(folder: str, key: str) -> str:
    """'한국어 이름 (앱 이름)' — 이름이 없으면 앱 이름만."""
    name = BY_FOLDER.get((folder, key)) or NAMES.get(key) or MOTION_NAMES.get(key)
    return f"{name} ({key})" if name else key


def entries(folder: str, profile, motion_list: Iterable, has: Callable[[str], bool],
            extra: Iterable[str] = (), hatched: bool = False) -> list[tuple[str, str, str]]:
    """(묶음, 키, 글) — GROUPS 순서, 묶음 안은 프로필 순서. has(장 이름)는 지금 옷에 그 그림이 있는지.
    extra = 특수 칸에 더 넣을 키(창이 아는 것 — 베르타 새끼 용 'babydash' 등). hatched = 베르타 ♥300 부화 뒤(알 없음 —
    알 끌기·알 팽이 없음, 앉아 쉬기는 알 없이)."""
    anims = profile.anims

    def ok(*states: str) -> bool:
        return all(s in anims and all(has(n) for n in anims[s][0]) for s in states)

    out: list[tuple[str, str, str]] = []
    idle = [*profile.idle_states, *(s for s in profile.warm_idle if s in anims)]
    if profile.rare_extra:
        idle.append(profile.rare_extra)
    if profile.egg_idle:
        idle.append("eggpet")
    seen: set[str] = set()
    for state in idle:
        if state not in seen and ok(state if state != "eggpet" else "eggpet"):
            seen.add(state)
            text = "알 없이 앉아 쉬기 (eggpet)" if state == "eggpet" and hatched else label(folder, state)
            out.append(("대기", state, text))
    if ok("walk"):
        out.append(("이동", "walk", label(folder, "walk")))
    for group, table in (("반응", REACT), ("구석", CORNER)):
        for key, states in table:
            if (ok(states[0]) or ok(key)) and all(ok(s) for s in states if s in anims):
                out.append((group, key, label(folder, key)))
    for m in motion_list:
        if all(has(n) for n in m.names()):
            out.append(("호감도 모션", m.key, f"♥{m.stage} {label(folder, m.key)}"))
    special = []
    if profile.teleport is not None and ok("tp_out", "tp_in"):
        special.append("teleport")
    if profile.egg:
        special += [s for s in ("fly",) if ok(s)]
        if not hatched:
            special.append("egg_spin")   # 알이 혼자 도는 동작(알 그림 — 베르타 프로필 동작 표가 아님)
    special += list(extra)
    for key in special:
        out.append(("특수", key, label(folder, key)))
    from .motions import reveals
    stages = {r.state: r.stage for r in reveals(folder)}   # 호감도로 섞이는 원래 동작(모나) — 호감도 묶음으로 옮기고 구간을 붙임
    if stages:
        moved = sorted(((stages[k], k, text) for _g, k, text in out if k in stages))
        rest = [row for row in out if row[1] not in stages]
        at = sum(1 for g, _k, _t in rest if GROUPS.index(g) <= GROUPS.index("호감도 모션"))
        out = rest[:at] + [("호감도 모션", k, f"♥{n} {text}") for n, k, text in moved] + rest[at:]
    return out
