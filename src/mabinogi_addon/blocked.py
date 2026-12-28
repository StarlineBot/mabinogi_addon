"""켜 둔 버프가 왜 안 나오는지 — 판단 한 곳(명세 docs/screen-edit-mode-spec.md 4부). OS·Qt 없이 값만 받는다.

기능 화면 상태 줄·홈(맨 위 카드와 버프 줄)·게임 위 카드·동행 '콕 집어 묻기'가 모두 이 판단과 문구를 쓴다.
앱이 아는 것은 '어느 단계에서 막혔나'까지다. 까닭(크기·글꼴)을 추측해 적거나 게임 설정을 바꾸라고 하지 않는다.
디버프는 못 알아본 것과 '안 걸림'이 구별되지 않아 여기 없다.
"""
from __future__ import annotations

from dataclasses import dataclass

UNREAD, MISSING, REFIND = "unread", "missing", "refind"
CARD_SEC = 30.0     # 이만큼 이어져야 카드(게임을 보고 있던 시간만)
MAX_STEP = 2.0      # 판단 간격이 벌어져도(앱이 멈칫함) 이만큼만 센다


@dataclass(frozen=True)
class Reason:
    key: str
    todo: str       # 할 일 한 줄(기능 화면 상태 줄도 이 글)
    button: str
    title: str = "버프를 읽지 못하고 있어요"


REASONS = {
    UNREAD: Reason(UNREAD, "자리는 찾았는데 내용을 읽지 못해요. 화면을 보내 주시면 고칠게요", "화면 보내기"),
    MISSING: Reason(MISSING, "게임에서 버프 목록 창을 켜 주세요", "방법 보기"),
    REFIND: Reason(REFIND, "자리를 다시 찾으면 나와요", "다시 찾기"),
}
HOME_ROW = "켜짐 · 읽지 못하고 있어요"


def buff_reason(*, missing: bool, auto: bool, engine) -> str | None:
    """missing = 게임 화면은 보이는데 자리를 못 찾음, auto = 자동으로 찾은 자리로 읽는 중, engine = 버프 엔진(없으면 None).
    걸린 버프가 없는 것·접속 전은 막힘이 아니다(None)."""
    if missing:
        return MISSING
    if engine is None:
        return None
    reader = getattr(engine, "favorites", None)
    if reader is not None and (reader.lost or getattr(reader, "top_cut", False)):
        return REFIND
    if not engine.anchor_seen:
        return UNREAD if auto and getattr(engine, "size_unreadable", False) else None
    return UNREAD if getattr(engine, "time_unreadable", False) else None


class BlockedWatch:
    """같은 이유가 CARD_SEC 이어졌나. 게임을 안 보는 동안(hold)은 마지막 판단을 그대로 둔다 — 홈은 그때 본다."""

    def __init__(self) -> None:
        self.reason: str | None = None   # 마지막 판단
        self._held = 0.0
        self._last: float | None = None

    @property
    def confirmed(self) -> str | None:
        return self.reason if self._held >= CARD_SEC else None

    def update(self, now: float, reason: str | None) -> None:
        if reason != self.reason:
            self.reason, self._held = reason, 0.0
        elif reason is not None and self._last is not None:
            self._held += min(max(0.0, now - self._last), MAX_STEP)
        self._last = now

    def hold(self) -> None:
        self._last = None

    def clear(self) -> None:
        self.__init__()
