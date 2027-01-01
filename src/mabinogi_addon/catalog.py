"""버프 카탈로그 (기획서 3.1 / 6).

매칭용 아이콘 폴더(icon/)와 오버레이 표시용 이미지 폴더(image/)를 훑어
버프 목록(BuffDef)을 만든다. 파일명(확장자·_enable 접미사 제거)을 키로 짝짓는다.
- matchIcon: 상태창에서 탐지할 16px 아이콘 (필수)
- displayImage: 오버레이에 표시할 이미지 (없으면 matchIcon으로 대체)

지금은 개발 데이터가 tests/data에 있다. 배포 때는 패키지 자산으로 옮긴다.
"""

from __future__ import annotations

import shutil
import struct
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from . import paths
from .image_io import imread

# 번들(기본) 자산 — 읽기전용, exe에 포함
DEFAULT_ICON_DIR = paths.resource_dir() / "buff" / "icon"
DEFAULT_IMAGE_DIR = paths.resource_dir() / "buff" / "image"
DEFAULT_DEBUFF_ICON_DIR = paths.resource_dir() / "debuff" / "icon"
# 사용자 커스텀 자산 — 쓰기 가능(사용자가 추가한 버프/디버프)
USER_ICON_DIR = paths.user_data_dir() / "buff" / "icon"
USER_IMAGE_DIR = paths.user_data_dir() / "buff" / "image"
USER_DEBUFF_ICON_DIR = paths.user_data_dir() / "debuff" / "icon"
# 새 버프/디버프 등록 시 쓰는 빈(none) placeholder
NONE_MATCH_ICON = paths.resource_dir() / "placeholder" / "none.png"
NONE_DISPLAY_IMAGE = paths.resource_dir() / "placeholder" / "none_enable.png"

# 기본(번들) 버프의 한글 표시 이름. 아이콘 파일명은 영문 id라, 디버프(한글 파일명)와
# 표기를 통일하려면 여기서 한글 이름을 매긴다. 사용자가 GUI에서 바꾼 이름이 있으면
# 그쪽이 우선한다(_display_name). 목록에 없는 id(사용자 추가 버프)는 id 그대로 표시.
DEFAULT_BUFF_NAMES: dict[str, str] = {
    "premium_battle": "프리미엄 배틀 멤버십",
    "sharp": "상태지원",
    "magi": "마기그래프",
    "overture_of_the_battlefield": "전장의 서곡",
    "vivace": "비바체",
    "march": "행진곡",
    "tuan": "투안",
    "voice_of_vitality": "활력의 목소리",
    "han_adrenaline": "햄 버닝",
    "melee_attack": "물리 공격력 증가",
    "magic_attack": "마법 공격력 증가",
    "magic_speed": "마법 시전 속도 증가",
    "music_boost": "음악 부스트 포션",
    "speed": "이동 속도 증가 포션",
    # 제작자 11-05: 요새화 — 등록 안 된 요새화 줄을 비바체로 오인(아이콘 0.735 닮음)하던 것을 막으려 기본 버프로
    "fortification": "요새화",
    # 12-19 사용자: 세바 스킬 '수호의 축복'(쿨다운 추적용). 0.78.0부터 모든 사용자(12-25 결정)
    "guardian_blessing": "수호의 축복",
}

# 처음 설치·업데이트 때 '오버레이 표시 꺼짐'이 기본인 버프(사용자 11-05). 켜면 그때 표시.
DEFAULT_HIDDEN_BUFFS: frozenset[str] = frozenset({"fortification"})
# 처음(저장 설정 없음) '지속시간 표시'가 켜진 버프(사용자 12-21 '수호의 축복 기본 사양도 지속시간 표시까지'). 그 밖은 꺼짐.
DEFAULT_DURATION_BUFFS: frozenset[str] = frozenset({"guardian_blessing"})
# 표시를 꺼도 판독은 하는 버프 — 자기 줄을 차지해 비슷한 아이콘의 다른 버프가 그 줄을 가져가지 못하게(요새화 ↔ 비바체 오인, 11-05).
DETECT_ALWAYS_BUFFS: frozenset[str] = frozenset({"fortification"})

# 기본 버프 표시 순서(사용자가 순서를 바꾸기 전 초기값). 앵커(premium_battle)는
# 어차피 GUI에서 맨 위로 고정되지만, 목록 선두에 둬 catalog 순서도 자연스럽게.
# 여기 없는 id(사용자 추가 버프)는 뒤에 id 순으로 붙는다.
DEFAULT_BUFF_ORDER: tuple[str, ...] = (
    "premium_battle",
    "sharp",
    "magi",
    "overture_of_the_battlefield",
    "vivace",
    "march",
    "tuan",
    "voice_of_vitality",
    "han_adrenaline",
    "melee_attack",
    "magic_attack",
    "magic_speed",
    "music_boost",
    "speed",
    "fortification",
    "guardian_blessing",
)

# 기본 디버프 표시 순서(파일명=한글 이름 기준). 없는 이름은 뒤에 가나다순으로 붙는다.
DEFAULT_DEBUFF_ORDER: tuple[str, ...] = (
    "물리 방어력 보호 감소",
    "마법 방어력 보호 감소",
    "받는 대미지 증가",
    "프라가라흐(물리)",
    "프라가라흐(마법)",
    "불협화음",
    "크레센도",
    "붕괴의 파동",
    "물풍선",
    "모모",
    "야옹이",
    "케라",
    "쿤",
    "이면을 보는 눈",
    "방해 카드",
    # 0.24.0: 개발 데이터에만 있던 4종을 기본 제공으로(2026-10-26 사용자 결정)
    "공격력 감소",
    "마기그래프",
    "슈터스 아이",
    "집중 도발",
    # 0.30.0: 게임 줄에서도 맨 끝(2026-10-30 사용자 결정)
    "와이어웹",
)


def _ordered_keys(keys, order: tuple[str, ...]) -> list[str]:
    """keys를 order 순으로 정렬. order에 없는 키는 뒤에 이름순으로 붙인다."""
    rank = {k: i for i, k in enumerate(order)}
    return sorted(keys, key=lambda k: (rank.get(k, len(order)), k))


def _stem(path: Path) -> str:
    """파일명에서 확장자와 _enable 접미사를 떼어낸 키."""
    return path.stem.removesuffix("_enable")


@dataclass(frozen=True)
class BuffDef:
    id: str
    name: str  # 표시 이름(기본=id). GUI에서 한글로 바꿀 수 있다.
    match_icon: Path  # 탐지용 아이콘 (필수)
    display_image: Path | None  # 오버레이 표시용 (없으면 matchIcon 사용)


def _collect(dirs, key_fn) -> dict[str, Path]:
    """여러 폴더의 png를 key→경로로 모은다. 뒤 폴더(사용자)가 앞(기본)을 덮어쓴다."""
    out: dict[str, Path] = {}
    for directory in dirs:
        for path in directory.glob("*.png"):
            out[key_fn(path)] = path
    return out


def load_catalog(
    icon_dirs: tuple[Path, ...] = (DEFAULT_ICON_DIR, USER_ICON_DIR),
    image_dirs: tuple[Path, ...] = (DEFAULT_IMAGE_DIR, USER_IMAGE_DIR),
) -> list[BuffDef]:
    """번들 기본 + 사용자 커스텀을 합쳐, matchIcon 있는 버프만 기본 순서로 반환.

    이름/순서는 '초기값'일 뿐이다 — 사용자가 GUI에서 바꾼 이름·순서는 config(로컬)에
    저장돼 그쪽이 우선하므로, 여기 기본값을 바꿔도 로컬 설정을 덮어쓰지 않는다.
    """
    icons = _collect(icon_dirs, _stem)
    images = _collect(image_dirs, _stem)
    return [
        BuffDef(
            id=key,
            name=DEFAULT_BUFF_NAMES.get(key, key),
            match_icon=icons[key],
            display_image=images.get(key),
        )
        for key in _ordered_keys(icons, DEFAULT_BUFF_ORDER)
    ]


def load_debuff_catalog(
    icon_dirs: tuple[Path, ...] = (DEFAULT_DEBUFF_ICON_DIR, USER_DEBUFF_ICON_DIR),
) -> list[BuffDef]:
    """번들 기본 + 사용자 커스텀 디버프 목록.

    디버프는 파일명 자체가 한글이라 이름은 그대로 쓰고 순서만 기본값으로 맞춘다.
    사용자가 바꾼 순서는 로컬 config에 저장돼 우선한다(기본값을 덮어쓰지 않음).
    표시 그림은 따로 두지 않는다 — 오버레이·목록·사라짐 경고 모두 찾는 그림(게임 원본 16px, 사용자 아이콘이면 그 그림)을 쓴다
    (0.35.0 사용자 결정: 디버프 탭엔 '보여 줄 그림' 칸이 없다. 예전 28px 표시 그림 image/ 18종은 확대하면 뭉개지고
    크레센도는 찾는 그림과 달라 보였다).
    """
    icons = _collect(icon_dirs, lambda p: p.stem)
    return [
        BuffDef(id=key, name=key, match_icon=icons[key], display_image=None)
        for key in _ordered_keys(icons, DEFAULT_DEBUFF_ORDER)
    ]


def register_buff(
    name: str,
    match_icon_src: Path,
    display_image_src: Path | None = None,
    *,
    icon_dir: Path = USER_ICON_DIR,
    image_dir: Path = USER_IMAGE_DIR,
) -> str:
    """새 버프 등록: 고른 파일을 사용자 폴더에 {name}.png로 복사. 반환=버프 id."""
    name = name.strip()
    if not name:
        raise ValueError("이름이 비어 있습니다")
    icon_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(match_icon_src, icon_dir / f"{name}.png")
    if display_image_src is not None:
        image_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(display_image_src, image_dir / f"{name}.png")
    return name


def _delete_matching(directories, buff_id: str, key_fn) -> None:
    """여러 폴더에서 id가 일치하는 png 삭제. 읽기전용(번들/exe)이면 조용히 건너뜀."""
    for directory in directories:
        for path in directory.glob("*.png"):
            if key_fn(path) == buff_id:
                try:
                    path.unlink()
                except OSError:
                    pass  # 번들(읽기전용) 기본 아이콘 — 삭제 불가


#: 삭제 시 지울 폴더(사용자 폴더만). 번들 기본은 절대 파일 삭제하지 않는다 —
#  기본을 '지움'은 config의 removedDefaults로 기록해 목록에서 걸러낸다(배포돼도 유지).
_BUFF_DELETE_DIRS = (USER_ICON_DIR, USER_IMAGE_DIR)
DEBUFF_DELETE_DIRS = (USER_DEBUFF_ICON_DIR,)


def delete_buff(buff_id: str, *, dirs: tuple[Path, ...] = _BUFF_DELETE_DIRS) -> None:
    """사용자가 추가/덮어쓴 파일만 지운다(번들 기본은 건드리지 않음)."""
    _delete_matching(dirs, buff_id, _stem)


def default_buff_ids() -> set[str]:
    """번들(기본) 버프 id 집합."""
    return {_stem(p) for p in DEFAULT_ICON_DIR.glob("*.png")}


def default_debuff_ids() -> set[str]:
    """번들(기본) 디버프 id 집합."""
    return {p.stem for p in DEFAULT_DEBUFF_ICON_DIR.glob("*.png")}


def available_catalog() -> list[BuffDef]:
    """앱에서 실제로 쓰는 버프 목록(기본+커스텀 − 사용자가 지운 기본)."""
    from . import config

    removed = config.load_removed_defaults("buffTracker")
    return [b for b in load_catalog() if b.id not in removed]


def available_debuff_catalog() -> list[BuffDef]:
    """앱에서 실제로 쓰는 디버프 목록(기본+커스텀 − 사용자가 지운 기본)."""
    from . import config

    removed = config.load_removed_defaults("debuffTracker")
    return [b for b in load_debuff_catalog() if b.id not in removed]


def set_match_icon(buff_id: str, src: Path, *, icon_dir: Path = USER_ICON_DIR, scale: float | None = None) -> None:
    """버프의 매칭 아이콘을 사용자 폴더에 저장(기본 아이콘이면 덮어쓰기=override).
    scale: 화면에서 방금 자른 그림이면 그때의 게임 인터페이스 크기(1.25 = 125%). 모르거나 고른 파일이면 None."""
    icon_dir.mkdir(parents=True, exist_ok=True)
    data = src.read_bytes()
    (icon_dir / f"{buff_id}.png").write_bytes(data if scale is None else _note_scale(data, scale))


_PNG_HEAD = 33  # PNG 표식 8 + 첫 조각(IHDR) 25
_SCALE_KEY = b"mabinogi-interface\0"


def _note_scale(data: bytes, scale: float) -> bytes:
    """PNG의 글 조각(tEXt)에 인터페이스 크기를 적는다 — 그림은 그대로이고, 파일을 지우거나 바꾸면 기록도 함께 사라진다."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return data
    chunk = b"tEXt" + _SCALE_KEY + f"{scale:g}".encode()
    return data[:_PNG_HEAD] + struct.pack(">I", len(chunk) - 4) + chunk + struct.pack(">I", zlib.crc32(chunk)) + data[_PNG_HEAD:]


def taken_scale(path: Path) -> float | None:
    """그 아이콘을 자를 때 적어 둔 인터페이스 크기. 없으면 None(예전에 등록했거나 파일로 고른 것)."""
    try:
        with path.open("rb") as file:
            head = file.read(_PNG_HEAD + 64)[_PNG_HEAD:]
        size = struct.unpack(">I", head[:4])[0]
        if head[4:8 + len(_SCALE_KEY)] != b"tEXt" + _SCALE_KEY:
            return None
        scale = float(head[8 + len(_SCALE_KEY):8 + size])
    except (OSError, ValueError, struct.error):
        return None
    return scale if 0.5 <= scale <= 3.0 else None


def taken_scales(catalog: list[BuffDef]) -> dict[str, float]:
    """{id: 자를 때의 인터페이스 크기} — 적혀 있는 것만."""
    found = {buff.id: taken_scale(buff.match_icon) for buff in catalog}
    return {bid: scale for bid, scale in found.items() if scale is not None}


def set_display_image(
    buff_id: str, src: Path, *, image_dir: Path = USER_IMAGE_DIR
) -> None:
    """버프의 표시 이미지를 사용자 폴더에 저장/추가."""
    image_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, image_dir / f"{buff_id}.png")


def clear_display_image(buff_id: str, *, image_dir: Path = USER_IMAGE_DIR) -> None:
    """버프의 표시 이미지 삭제(사용자·기본 양쪽, 오버레이는 매칭 아이콘 사용)."""
    _delete_matching({image_dir, DEFAULT_IMAGE_DIR}, buff_id, _stem)


def load_template(path: Path) -> np.ndarray | None:
    """매칭용 BGR 템플릿 로드(알파는 무시 — 아이콘은 모두 불투명).

    한글 경로도 읽히도록 유니코드 안전 로더 사용(Windows cv2.imread 한계 회피).
    """
    return imread(path, cv2.IMREAD_COLOR)


@lru_cache(maxsize=1)
def _bundled_pictures() -> dict[str, tuple[np.ndarray, ...]]:
    out: dict[str, tuple[np.ndarray, ...]] = {}
    for folder in (DEFAULT_ICON_DIR, DEFAULT_DEBUFF_ICON_DIR):
        for path in folder.glob("*.png"):
            picture = load_template(path)
            if picture is not None:
                for name in {_stem(path), path.stem}:
                    out[name] = (*out.get(name, ()), picture)
    return out


def hand_cut(templates: dict[str, np.ndarray]) -> frozenset[str]:
    """사용자가 직접 등록한(기본 그림과 다른) 아이콘 — 손으로 잘라 게임 칸과 몇 px 어긋나 있을 수 있다."""
    bundled = _bundled_pictures()
    return frozenset(bid for bid, t in templates.items() if not any(np.array_equal(t, b) for b in bundled.get(bid, ())))


def build_templates(catalog: list[BuffDef]) -> dict[str, np.ndarray]:
    """detect_buffs에 넘길 {buff_id: BGR 템플릿} 사전. 못 읽은 아이콘은 건너뛴다."""
    out: dict[str, np.ndarray] = {}
    for buff in catalog:
        template = load_template(buff.match_icon)
        if template is not None:
            out[buff.id] = template
    return out
