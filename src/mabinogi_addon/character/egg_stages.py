"""베르타 알 단계 세트(기획 12-05 보탬 — docs/characters/새캐릭터_SD.md 알 단계, 영상작업.md '베르타 알 단계·부화 뒤').

코드 → 런타임 동작 → 시스템 영향
- 호감도 구간(0·50 / 100 / 200 / 300 — 사용자 12-07 빛 새는 알 ♥200)마다 알이 나오는 영상(R5·R6·R12·R13·R17)을 다른 폴더 그림으로 갈아 끼운다.
  ♥100·♥200 세트(E5·E6·E12 — 금 간 알·빛 새는 알)는 원본과 같은 카메라·장 번호라 장 이름 표를 함께 쓰고, 그 폴더에 있는
  장만 원본 대신 읽는다(놓는 자리는 세트 anchors.json). 세트에 없는 장은 아래 단계 세트(chain), 그래도 없으면 원본.
  알 뜀 고리 장은 세트 frames.json eggHop(영상마다 뜀 위치가 달라서 — egg.Egg.hop).
- ♥300(부화, scripts/build_berta_video build_hatched): 따라다니는 그림 = 새끼 용(baby_* — N3 날갯짓, egg.py kind baby),
  끌기·놓기 = 알 없는 판(hdrag·hfly·hpoof — 장 구간이 달라 이름 따로, frames.json anims "hatched" → brain.BERTA_HATCHED).
  holdsEgg false → 끌기·용 동안에도 새끼 용을 숨기지 않고 그 자리 공중에서 기다림. grab·release·extent도 이 세트 값.
- 판단은 폴더가 있는지 보는 것뿐(창을 만들 때 한 번) — 실행 중 CPU 영향 없음. 구간이 바뀌어 세트가 달라지면 컨트롤러가 펫 창을 다시 만듦.
"""
from __future__ import annotations

import json
from pathlib import Path

from .. import paths

SETS = {"베르타": (100, 200, 300)}   # 폴더 → 단계 세트가 있을 수 있는 구간(그보다 낮으면 원본 = 0·50)
DIR = "stages"
WOBBLE_FROM = 50                     # ♥50부터 서 있을 때 알이 가끔 톡톡 흔들림(그림 없음 — Egg.tilt)
HATCH_AT = 300                       # ♥300 부화 — 따라다니는 것이 새끼 용(Egg.kind "baby")


def set_dir(folder: str, stage: int, root: Path | None = None) -> Path | None:
    """그 구간에 쓸 단계 세트 폴더 — 구간 이하 중 폴더가 있는 가장 높은 것, 없으면 None(원본)."""
    base = (root or paths.resource_dir() / "characters") / folder / DIR
    for s in sorted((s for s in SETS.get(folder, ()) if s <= stage), reverse=True):
        if (base / str(s)).is_dir():
            return base / str(s)
    return None


def chain(chosen: Path | None) -> list[Path]:
    """고른 세트 + 그보다 낮은 단계 세트 폴더(높은 것부터) — 고른 세트에 없는 장·놓는 자리·frames.json 값은 바로 아래 세트에서
    (기획 12-06: ♥200 알 통통 E5-2가 아직이면 ♥100 세트 알), 어디에도 없으면 원본."""
    if chosen is None:
        return []
    out = [chosen]
    if chosen.name.isdigit():
        for s in sorted((s for s in SETS.get(chosen.parent.parent.name, ()) if s < int(chosen.name)), reverse=True):
            if (chosen.parent / str(s)).is_dir():
                out.append(chosen.parent / str(s))
    return out


def holds_egg(base: Path, chosen: Path | None) -> bool:
    """이 세트 그림(끌기·용·펑 앞부분)에 알이 들어 있는지 — 세트 frames.json holdsEgg, 없으면 원본 frames.json, 없으면 True."""
    for where in (chosen, base):
        if where is None:
            continue
        try:
            raw = json.loads((where / "frames.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(raw, dict) and isinstance(raw.get("holdsEgg"), bool):
            return raw["holdsEgg"]
    return True


def variant(chosen: Path | None) -> str:
    """세트가 바꾸는 동작 표 이름(세트 frames.json "anims" — 베르타 ♥300 'hatched' = brain.BERTA_HATCHED), 없으면 ''."""
    if chosen is None:
        return ""
    try:
        raw = json.loads((chosen / "frames.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    value = raw.get("anims", "") if isinstance(raw, dict) else ""
    return value if isinstance(value, str) else ""


def anchors_over(chosen: Path | None) -> dict[str, tuple[float, float]]:
    """세트 폴더(+ 아래 단계 세트, chain)에 anchors.json이 있으면 그 장만 원본 놓는 자리 대신 — 없으면 {}.
    단계 세트 anchors.json은 그 세트에 있는 장을 (0, 0)까지 모두 적음(아래 세트 값이 잘못 남지 않게)."""
    out: dict[str, tuple[float, float]] = {}
    for where in reversed(chain(chosen)):
        out.update(_anchors_in(where))
    return out


def _anchors_in(where: Path) -> dict[str, tuple[float, float]]:
    try:
        raw = json.loads((where / "anchors.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    if isinstance(raw, dict):
        for name, v in raw.items():
            if isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
                out[name] = (float(v[0]), float(v[1]))
    return out
