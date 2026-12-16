"""캐릭터 목록(명세 1절·3절 4번). 카드 순서 = 이 목록 순서.

목소리 팩(assets/sounds/<팩>/)마다 캐릭터 하나. 이름이 정해진 캐릭터는 다래(조용한 여성)·
아리아(부드러운 여성, 11-24 알파 포함)·베르타(자연스러운 여성, 12-05), 나머지는 실루엣 + `???`(사용자 제작 예정). 미정 캐릭터도 고르면 그 목소리 팩이 그대로 쓰인다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

UNKNOWN_NAME = "???"


@dataclass(frozen=True)
class Character:
    key: str          # 저장 키(호감도 등) — 목소리 팩 이름과 같게 둔다(팩이 곧 캐릭터)
    name: str         # 카드에 보이는 이름
    pack: str         # 알림 목소리 팩 폴더
    color: str        # 캐릭터 색(이름 글자·Zzz 등 코드로 그리는 장식)
    card: str         # 카드 그림(assets/characters/ 아래 경로)
    known: bool       # False면 실루엣을 테마 회색으로 칠해 씀
    has_pet: bool     # 화면을 돌아다니는 SD 펫 그림이 있는지(알파는 다래만)
    outline: str = "#FFFFFF"   # 이름 글자 외곽선·말풍선 바깥선(Starline 금 — 진한 메인색이 어두운 배경에 묻히지 않게)
    coming_soon: bool = False  # 준비 중(카드만 보여 줌 — 고를 수 없음, 목소리 팩·호감도·옷 없음)
    dev_only: bool = False     # 개발 중(목록에 숨김 — 환경 변수 DEV_CHARACTERS_ENV=1일 때만 카드가 보이고 고를 수 있음)
    max_affinity: int = 150    # 호감도 최대(캐릭터별 — 베르타 300, 기획 12-05 character-pet-spec §3-2)


DARE = Character("조용한 여성", "다래", "조용한 여성", "#B48CE6", "다래/card.png", True, True)

_ARIA = Character("부드러운 여성", "아리아", "부드러운 여성", "#F5A25D", "아리아/card.png", True, True)
# 자연스러운 여성(예전 TTS 알림 12개뿐인 이름 없는 실루엣 후보)은 12-05 베르타 목소리로 다시 녹음해 베르타 팩이 됨 — 카드에서 뺌.
# 그 팩을 고른 사람은 by_pack으로 그대로 베르타가 됨(저장값 voice.pack '자연스러운 여성' 그대로, 옮기기 없음).
_LENA = Character("화난 여성", "레나", "화난 여성", "#5B6BC9", "레나/card.png", True, True)
# 이안: 사용자 녹음 팩 '차분한 남성'(11-30 이름 바꿈 — 11-25~11-30엔 '부드러운 남성'이었음, config.load_voice_pack이 한 번 옮김).
# 저장 키도 '차분한 남성'(호감도·옷·기록이 이어지게)
_IAN = Character("차분한 남성", "이안", "차분한 남성", "#3B5B9A", "이안/card.png", True, True)
# 예전 이안 TTS 팩 '자연스러운 남성'(이름 없는 ??? 후보, 11-25)은 12-07 폐기(사용자 '자연스러운 남성은 이제 폐기') — 카드·팩 폴더 뺌.
# 그 팩을 골랐던 저장값은 config.load_voice_pack이 기본 목소리(빈 값)로 한 번 옮김(_VOICE_RETIRED).
# Starline(11-24): 이름은 영어 그대로, 이름 글자 금 외곽선
_STARLINE = Character("장난스러운 남성", "Starline", "장난스러운 남성", "#3A0729", "Starline/card.png", True, True,
                      outline="#D8AA5E")

# 시엘: 11-30 '준비 중' 카드(사용자 '컨셉 이미지만 공개하고 선택 안 되게' B안) → 12-01 공개(사용자 'SD만 나오면 바로 공개', 기획 영상판).
# 목소리 팩 '부드러운 남성'(11-30 녹음). 저장 키는 '시엘' — 예전 이안 팩 이름('부드러운 남성')으로 남은 값과 섞이지 않게
CIEL = Character("시엘", "시엘", "부드러운 남성", "#8FB8DE", "시엘/card.png", True, True)

# 베르타(기획 12-05): 영상판·따라다니는 알·호감도 최대 300. 12-05 공개(사용자 '후보 만들어줘 — 목소리까지 들어오면').
# 목소리 팩 = '자연스러운 여성'을 베르타 목소리로 다시 녹음한 것(docs/characters/베르타_대사.md). 저장 키는 '베르타'
DEV_CHARACTERS_ENV = "MABINOGI_DEV_CHARACTERS"
BERTA = Character("베르타", "베르타", "자연스러운 여성", "#6B7A2E", "베르타/card.png", True, True, outline="#D8AA5E",
                  max_affinity=300)
# 비요른(기획 12-07 공개): 영상판·호감도 최대 300(♥200 반응 문턱 — affinity.WARM_BY_KEY). 목소리 팩 '무뚝뚝한 남성'(14개), 저장 키 '비요른'.
# 색은 액자(검은 강철·붉은 보석·서리)에 맞춘 회청색 + 서리빛 외곽선
BJORN = Character("비요른", "비요른", "무뚝뚝한 남성", "#5B6B7F", "비요른/card.png", True, True, outline="#C9D6E2",
                  max_affinity=300)
# 모나(기획 12-15): '준비 중' 카드(사용자 '시엘 컨셉만 있을 때처럼 선택 불가로 컨셉만 먼저') — 고를 수 없음,
# 목소리 팩 폴더 없음(팩 이름 '모나'는 자리만). 바깥선 검보라(사용자 12-16 '검보라로')
MONA = Character("모나", "모나", "모나", "#E8478F", "모나/card.png", True, True, outline="#2A1830",
               coming_soon=True, max_affinity=300)
# 공개 전 캐릭터(dev_only=True) — 지금은 없음. 새 캐릭터를 숨겨 넣을 땐 여기와 packaging/build_windows DEV_ONLY_ASSETS에 함께 넣음
DEV_ONLY: tuple[Character, ...] = ()


def dev_enabled() -> bool:
    return os.environ.get(DEV_CHARACTERS_ENV, "") not in ("", "0")


def _bundled(character: Character) -> bool:
    """그 캐릭터 그림 폴더가 있는지 — 배포 exe는 개발 중 캐릭터 폴더를 빼고 만듦(packaging/build_windows DEV_ONLY_ASSETS,
    QA 12-05) → 배포본에서 환경 변수를 켜도 그림 없는 캐릭터가 목록에 나와 깨지지 않게."""
    from .. import paths
    return (paths.resource_dir() / "characters" / character.card.split("/")[0] / "frames.json").is_file()


def dev_characters() -> tuple[Character, ...]:
    """목록에 더할 개발 중 캐릭터 — 환경 변수가 켜져 있고 그림 폴더가 있을 때만."""
    return tuple(c for c in DEV_ONLY if dev_enabled() and _bundled(c))


# 카드 순서(사용자 11-24, 시엘 11-30, 베르타 12-05, 비요른 12-07, 모나 12-15): Starline → 레나 → 다래 → 이안 → 아리아 → 시엘 → 베르타 → 비요른 → 모나
# (자연스러운 남성 12-07 폐기).
# 베르타는 예전 '자연스러운 여성' 실루엣 자리(시엘 다음). 저장 키는 순서와 무관.
ROSTER: tuple[Character, ...] = (_STARLINE, _LENA, DARE, _IAN, _ARIA, CIEL, BERTA, BJORN, MONA) + dev_characters()


def playable() -> tuple[Character, ...]:
    """고를 수 있는 캐릭터(준비 중 빼고) — 목소리 팩·호감도·옷이 있는 쪽."""
    return tuple(c for c in ROSTER if not c.coming_soon)


def by_key(key: str) -> Character | None:
    """config 호감도·옷 key(= 목소리 팩 이름)로."""
    return next((c for c in ROSTER if c.key == key), None)


def by_pack(pack: str) -> Character | None:
    """그 목소리 팩의 캐릭터(없으면 None — 기본 녹음 등). 준비 중 캐릭터는 팩이 없어 걸리지 않음."""
    return next((c for c in playable() if c.pack == pack), None)


def folder(character: Character) -> str:
    """그림·대사 폴더 이름(assets/characters/<폴더>/) — 카드 그림 경로의 첫 칸."""
    return character.card.split("/")[0]
