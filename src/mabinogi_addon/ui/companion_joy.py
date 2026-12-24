"""지금 동행의 기쁨 모션(없으면 서 있기) — 고르기(joy_state)는 미니게임 완료 화면·부탁 '고마워'·보스 처치가 같이 씀,
그리기(CompanionJoy)는 미니게임 완료 화면(docs/minigame-spec.md 6절)."""
from __future__ import annotations

import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from .. import config
from ..character import roster

STAND_H = 190   # 서 있는 키(px)


def joy_state(profile, frames=None) -> str:
    """기쁨 동작 이름 — joy(기획 12-23 일곱 명), 없으면 '기쁨' 그림(happy_*)으로 된 말하기(아리아), 그것도 없으면 stand.
    frames(지금 옷 그림)를 주면 그 그림이 다 있을 때만 — 기쁨이 아직 없는 착장은 기본 옷으로 대신하지 않고 서 있기."""
    for state, mark in (("joy", "joy_"), ("talk_happy", "happy_")):
        anim = profile.anims.get(state)
        if anim and all(name.startswith(mark) and (frames is None or name in frames) for name in anim[0]):
            return state
    return "stand"


def companion() -> roster.Character:
    """지금 동행 = 고른 캐릭터(화면에 나와 있는 것도 늘 이 캐릭터). 고른 캐릭터가 없으면(기본 녹음) 아리아."""
    return roster.by_pack(config.load_voice_pack()) or roster.by_pack("부드러운 여성")


def current() -> tuple:
    """지금 동행 → (캐릭터, 동작 프로필, 지금 옷 그림)."""
    from ..character.brain import profile_for
    from .pet_window import dressed, load_frames
    character = companion()
    folder, outfit = roster.folder(character), config.load_outfit(character.key)
    profile = profile_for(folder, dressed(folder, outfit))
    return character, profile, load_frames(folder, profile, outfit)


def fit(frames, name: str, height: float, dpr: float) -> tuple | None:
    """그 장을 서 있는 키 height로 줄인 (그림, 놓을 네모 — 발 가운데가 0, 0). 배율·자리 규칙은 pet_window와 같음. 없는 장은 None."""
    from .pet_window import FRAME_DIR_H
    image = frames.get(name)
    if image is None:
        return None

    def scale(attr):   # 동작마다의 그리기 배율
        table = getattr(frames, attr, None) or {}
        return table.get(name, table.get(name.rsplit("_", 1)[0], 1.0))

    k = height / getattr(frames, "frame_h", FRAME_DIR_H) * scale("draw_scale")
    kx = k * scale("draw_scale_x")
    dx = dy = 0.0
    if image.text("anchor"):
        ax, ay = (float(v) for v in image.text("anchor").split(","))
        dx, dy = ax * kx, ay * k
    w, h = image.width() * kx, image.height() * k
    small = image.scaled(round(w * dpr), round(h * dpr), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return small, QRectF(dx - w / 2, dy - h, w, h)


class CompanionJoy(QWidget):
    def __init__(self, parent=None, clock=time.monotonic) -> None:
        super().__init__(parent)
        self._clock, self._frames, self._anim = clock, None, None
        self.state = ""
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self.update)

    def load(self) -> None:
        """지금 고른 동행으로."""
        self.character, profile, self._frames = current()
        self.state = joy_state(profile, self._frames)
        self._anim, self._stand = profile.anims[self.state], profile.anims["stand"]
        self._from = self._clock()

    def showEvent(self, event) -> None:  # noqa: N802
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def clear(self) -> None:
        self._frames = None   # 원본 그림을 오래 들고 있지 않게

    def frame(self) -> str:
        names, times = self._anim[0], self._anim[1]
        t = self._clock() - self._from
        if self.state == "joy" and t >= sum(times):   # 기쁨은 한 번(끝 장 = 서기) → 서 있기
            t -= sum(times)
            names, times = self._stand[0], self._stand[1]
        t %= max(.001, sum(times))
        for name, seconds in zip(names, times):
            t -= seconds
            if t < 0:
                return name
        return names[-1]

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self._frames:
            return
        got = fit(self._frames, self.frame(), STAND_H, self.devicePixelRatioF())
        if got is None:
            return
        image, rect = got
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(rect.translated(self.width() / 2, self.height() - 4), image)
