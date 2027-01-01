"""보스바 이름 글자 그림 — 읽고 비교하는 곳은 `boss_read`.

번들: assets/boss/<id>/name.png(기준) · name_*.png(화면·글꼴이 달라 모양이 다른 것), assets/boss_auxiliary/erg.png(보스가 아닌 바 '어둠의 에르그').
표시 이름·패턴은 patterns.json(tracker/boss_catalog).
"""

from __future__ import annotations

import cv2
import numpy as np

from .. import paths
from ..image_io import imread

_BOSS_DIR = paths.resource_dir() / "boss"


def _load(path) -> np.ndarray | None:
    image = imread(path, cv2.IMREAD_GRAYSCALE)
    return None if image is None else cv2.threshold(image, 127, 255, cv2.THRESH_BINARY)[1]


def name_images() -> dict[str, list[np.ndarray]]:
    """{보스 id: 글자 그림들} — 흰 글자·검은 바탕."""
    out = {}
    for folder in sorted(p for p in _BOSS_DIR.iterdir() if p.is_dir()) if _BOSS_DIR.exists() else ():
        images = [image for path in (folder / "name.png", *sorted(folder.glob("name_*.png"))) if (image := _load(path)) is not None]
        if images:
            out[folder.name] = images
    return out


def auxiliary_images() -> dict[str, np.ndarray]:
    """보스가 아닌 바의 이름 {키: 글자 그림}."""
    image = _load(paths.resource_dir() / "boss_auxiliary/erg.png")
    return {} if image is None else {"erg": image}
