"""오버레이 정지 단축키(사용자 결정 12-21 — 대화·컷신 숨기기 폐기의 대안). OS·Qt 없이 판정한다.

- 앱 안 Space와 같은 동작(전투 보조 정지/다시 시작)을 게임 화면에서 단축키로. 기본 Ctrl+Alt+P, 바꿀 수 있음.
- 규칙은 블랙박스 저장 단축키와 같다(blackbox_shortcut.check: Ctrl·Alt·Shift 하나 이상 + 키 하나, Win 조합 금지).
  블랙박스 저장 단축키와 같은 조합은 쓰지 않는다.
- 게임 창이나 이 앱이 앞일 때만 반응(다른 프로그램에서 타자 칠 때 안 걸리게).
"""
from __future__ import annotations

from .blackbox_shortcut import ALT, CTRL, hotkey_text, valid
from .blackbox_shortcut import DEFAULT as BLACKBOX_DEFAULT

DEFAULT = (CTRL | ALT, 0x50)  # Ctrl+Alt+P
SETTING = "pauseHotkey"  # config general: [수식, 키]
NOTICE_MS = 2000  # 화면 위 가운데 알약 안내
TAKEN_BY_BLACKBOX = "블랙박스 저장 단축키와 겹쳐요."
TAKEN_BY_PAUSE = "오버레이 정지 단축키와 겹쳐요."


def parse(value) -> tuple[int, int]:
    """저장값 [수식, 키] → (수식, 키). 없거나 규칙을 어기면 기본값."""
    if isinstance(value, (list, tuple)) and len(value) == 2 and all(type(v) is int for v in value):
        if valid(value[0], value[1]):
            return int(value[0]), int(value[1])
    return DEFAULT


def blackbox_hotkey(preferences: dict) -> tuple[int, int]:
    """지금 쓰는 블랙박스 저장 단축키(설정값, 없으면 제품 기본값)."""
    hotkey = preferences.get("hotkey") if isinstance(preferences, dict) else None
    return tuple(hotkey) if hotkey else BLACKBOX_DEFAULT


def should_toggle(game_front: bool, self_front: bool) -> bool:
    """단축키가 눌렸을 때 반응할지 — 게임 창이나 이 앱이 앞일 때만."""
    return bool(game_front or self_front)


def notice_text(paused: bool, hotkey) -> str:
    """정지/다시 시작 알약 문구(현재 단축키 글자로)."""
    if paused:
        return f"오버레이 정지 — {hotkey_text(*hotkey)}로 다시 시작"
    return "오버레이 다시 시작"
