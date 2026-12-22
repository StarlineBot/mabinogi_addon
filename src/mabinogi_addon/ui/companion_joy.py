"""지금 동행의 기쁨 모션(없으면 서 있기) — 미니게임 완료 화면(docs/minigame-spec.md 6절)."""
from __future__ import annotations

import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from .. import config
from ..character import roster

STAND_H = 190   # 서 있는 키(px)


def joy_state(profile) -> str:
    """'기쁨' 그림(happy_*)으로 된 동작이 있으면 그것, 없으면 서 있기 — 지금은 아리아만 있음(다른 캐릭터의 기쁨 대사는 말하기 그림)."""
    anim = profile.anims.get("talk_happy")
    return "talk_happy" if anim and all(name.startswith("happy_") for name in anim[0]) else "stand"


class CompanionJoy(QWidget):
    def __init__(self, parent=None, clock=time.monotonic) -> None:
        super().__init__(parent)
        self._clock, self._frames, self._anim = clock, None, None
        self.state = ""
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self.update)

    def load(self) -> None:
        """지금 고른 동행으로. 동행이 없으면(기본 녹음) 아리아."""
        from ..character.brain import profile_for
        from .pet_window import dressed, load_frames
        character = roster.by_pack(config.load_voice_pack()) or roster.by_pack("부드러운 여성")
        folder, outfit = roster.folder(character), config.load_outfit(character.key)
        self.character = character
        profile = profile_for(folder, dressed(folder, outfit))
        self.state = joy_state(profile)
        self._anim = profile.anims[self.state]
        self._frames = load_frames(folder, profile, outfit)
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
        t = (self._clock() - self._from) % max(.001, sum(times))
        for name, seconds in zip(names, times):
            t -= seconds
            if t < 0:
                return name
        return names[-1]

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self._frames:
            return
        from .pet_window import FRAME_DIR_H
        name = self.frame()
        image = self._frames.get(name)
        if image is None:
            return

        def scale(attr):   # 동작마다의 그리기 배율(pet_window와 같은 규칙)
            table = getattr(self._frames, attr, None) or {}
            return table.get(name, table.get(name.rsplit("_", 1)[0], 1.0))

        k = STAND_H / getattr(self._frames, "frame_h", FRAME_DIR_H) * scale("draw_scale")
        kx = k * scale("draw_scale_x")
        dx = dy = 0.0
        if image.text("anchor"):
            ax, ay = (float(v) for v in image.text("anchor").split(","))
            dx, dy = ax * kx, ay * k
        w, h = image.width() * kx, image.height() * k
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        dpr = self.devicePixelRatioF()
        small = image.scaled(round(w * dpr), round(h * dpr), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        p.drawImage(QRectF(self.width() / 2 - w / 2 + dx, self.height() - 4 - h + dy, w, h), small)
