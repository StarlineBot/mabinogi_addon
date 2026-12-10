"""끌기·착지 발이 창 아래에서 잘리지 않음(QA 12-10 — 다래 끌기 발 ≈11px·레나 착지 ≈8px 잘림): frames.json below =
그 폴더 장이 발 줄 아래로 나가는 가장 큰 만큼, 앱은 창을 그만큼 발 밑으로 늘림."""
from __future__ import annotations

import json
import os
import random

import numpy as np
import pytest

from scripts import frame_below as fb


@pytest.mark.parametrize("dest", fb.video_folders(), ids=lambda d: str(d.relative_to(fb.CHARS)))
def test_frames_json_below_covers_every_frame(dest):
    meta = json.loads((dest / "frames.json").read_text(encoding="utf-8"))
    assert meta.get("below", 0) == fb.need_below(dest)


def _bottom(image) -> int:
    a = image.convertToFormat(image.Format.Format_RGBA8888)
    w, h = a.width(), a.height()
    arr = np.frombuffer(a.constBits(), np.uint8).reshape(h, a.bytesPerLine())[:, :w * 4].reshape(h, w, 4)[..., 3]
    rows = np.nonzero((arr > 8).any(1))[0]
    return int(rows[-1] + 1) if rows.size else 0


@pytest.mark.parametrize("folder,outfit", [("다래", ""), ("다래", "frill_pajama"), ("다래", "white_offshoulder"),
                                           ("레나", ""), ("레나", "red_dress"), ("Starline", "")])
def test_drag_and_land_feet_stay_inside_window(folder, outfit):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from mabinogi_addon.character import brain as br
    from mabinogi_addon.ui import pet_window as pw

    frames = pw.load_frames(folder, outfit=outfit)
    profile = br.profile_for(folder, pw.dressed(folder, outfit))
    w = pw.PetWindow(br.Brain(br.Floor(0, 1000, 700), rng=random.Random(1), profile=profile), frames, "#888888")
    try:
        names = [n for n in frames if n.startswith(("drag", "land", "stand"))]
        for name in names:
            image = frames[name]
            r = w._rect(name)
            bottom = r.top() + _bottom(image) * r.height() / image.height()
            assert bottom <= w._wh, (name, bottom, w._wh)
            assert r.top() >= 0, name
        stand = w._rect(profile.anims["stand"][0][0])
        assert stand.bottom() <= w._wh - pw.FOOT + 1e-6   # 서기 발 밑 = 창 아래에서 _foot
    finally:
        w.close()
