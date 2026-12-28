"""캐릭터 스티커(docs/minigame-spec.md 16·16-1절) — 동행마다 칸 5개, 다 차면 여섯 장을 한꺼번에 받아 PNG로 저장해 메신저에 쓴다.

세기: 퍼즐을 끝까지 풀면 `solved`(쉬움 1칸·보통 2칸). 받기는 `receive` 하나 — 나중에 다른 길(로그라이트 15층)도 이것을 부른다.
그림은 assets/stickers/<캐릭터>/<이름>.webp·<이름>_글자.webp(scripts/build_stickers.py), 저장할 때 320×320 투명 PNG.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .. import config, paths
from ..minigame.common import EASY, NORMAL
from . import roster

GOAL = 5
STEPS = {EASY: 1, NORMAL: 2}   # 짧은 판은 없음 = 안 셈
SIZE = 320
MAX_BYTES = 512 * 1024         # 디스코드 스티커 등록 조건
# 캐릭터 폴더 → 여섯 장 이름(보이는 순서 = docs/characters/assets/…/스티커.json의 칸 순서)
NAMES = {
    "레나": ("인사", "화남", "칭찬", "고마움", "사과", "답답함"),
    "Starline": ("인사", "칭찬", "고마움", "사과", "놀림", "거만"),
    "아리아": ("인사", "칭찬", "고마움", "사과", "걱정", "응원"),
    "다래": ("인사", "칭찬", "고마움", "사과", "졸림", "놀람"),
    "이안": ("인사", "칭찬", "고마움", "사과", "재촉", "확인"),
    "시엘": ("인사", "칭찬", "고마움", "사과", "부끄러움", "응원"),
    "베르타": ("인사", "칭찬", "고마움", "사과", "밥", "화남"),
    "비요른": ("인사", "칭찬", "고마움", "사과", "추움", "단호"),
    "모나": ("인사", "놀림", "인정", "고마움", "사과", "떼쓰기"),
}


@dataclass(frozen=True)
class Progress:
    count: int = 0
    got: bool = False


def names(character: roster.Character) -> tuple[str, ...]:
    """그 캐릭터의 스티커 이름들 — 스티커가 없는 캐릭터(준비 중 등)는 빈 묶음."""
    return NAMES.get(roster.folder(character), ())


def progress(key: str) -> Progress:
    raw = config.load_stickers(key)
    count = raw.get("count")
    got = raw.get("got") is True
    count = max(0, min(GOAL, count)) if type(count) is int else 0
    return Progress(GOAL if got else count, got)


def receive(character: roster.Character) -> Progress:
    """여섯 장을 바로 받음(칸 수와 상관없이)."""
    if names(character) and not progress(character.key).got:
        config.save_character(stickers=(character.key, {"count": GOAL, "got": True}))
    return progress(character.key)


def solved(character: roster.Character, level: int) -> Progress | None:
    """퍼즐 한 판을 끝까지 풀었을 때 — 바뀐 뒤의 칸. 안 세는 판·스티커가 없거나 이미 받은 동행이면 None(완료 화면에 줄 없음)."""
    step = STEPS.get(level)
    now = progress(character.key)
    if step is None or now.got or not names(character):
        return None
    count = now.count + step
    if count >= GOAL:
        return receive(character)
    config.save_character(stickers=(character.key, {"count": count, "got": False}))
    return Progress(count)


def solved_text(character: roster.Character, now: Progress) -> str:
    return f"{character.name} 스티커를 모두 받았어요. 동행 탭에서 저장할 수 있어요." if now.got \
        else f"{character.name} 스티커 {now.count}/{GOAL}"


# ---- 그림·저장 -----------------------------------------------------------------------------------
def image_path(character: roster.Character, name: str, text: bool) -> Path:
    return paths.resource_dir() / "stickers" / roster.folder(character) / f"{name}{'_글자' if text else ''}.webp"


def file_name(character: roster.Character, name: str, text: bool) -> str:
    return f"{character.name}_{name}{'_글자' if text else ''}.png"


def free_path(path: Path) -> Path:
    """같은 이름이 있으면 덮어쓰지 않고 ' (2)', ' (3)' … 을 붙인 자리."""
    n, out = 2, path
    while out.exists():
        out = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return out


def save_png(character: roster.Character, name: str, text: bool, target: Path) -> Path:
    """320×320 투명 PNG로 저장하고 실제로 쓴 자리를 돌려줌. 못 쓰면 OSError."""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage

    image = QImage(str(image_path(character, name, text))).convertToFormat(QImage.Format.Format_ARGB32)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if image.isNull() or not image.save(buffer, "PNG", 0):   # 0 = 가장 작게 압축
        raise OSError(f"스티커 그림을 만들지 못함: {name}")
    data = bytes(buffer.data())
    if target.suffix.lower() != ".png":
        target = target.with_name(target.name + ".png")
    while True:   # 'x' = 그 사이 같은 이름이 생겨도 덮어쓰지 않음
        out = free_path(target)
        try:
            with out.open("xb") as f:
                f.write(data)
            return out
        except FileExistsError:
            continue


def save_all(character: roster.Character, text: bool, folder: Path) -> list[Path]:
    return [save_png(character, name, text, folder / file_name(character, name, text)) for name in names(character)]
