"""캐릭터 스티커 108장(docs/characters/assets/<캐릭터>/요청/T1_스티커*/스티커/*.png) → 앱 그림(WebP 품질 95, 투명도 100).

실행: uv run python -m scripts.build_stickers   (docs/minigame-spec.md 16-1절)
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from mabinogi_addon.character.stickers import NAMES, SIZE

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs/characters/assets"
OUT = ROOT / "src/mabinogi_addon/assets/stickers"


def source(folder: str, name: str, text: bool) -> Path:
    request = "T1_스티커_견본" if folder == "레나" else "T1_스티커"
    return SOURCE / folder / "요청" / request / "스티커" / f"{folder}_{name}{'_글자' if text else ''}.png"


def main() -> None:
    total = 0
    for folder, names in NAMES.items():
        (OUT / folder).mkdir(parents=True, exist_ok=True)
        for name in names:
            for text in (False, True):
                raw = np.frombuffer(source(folder, name, text).read_bytes(), np.uint8)
                image = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
                assert image.shape == (SIZE, SIZE, 4), (folder, name, image.shape)
                _ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, 95])   # 투명도는 늘 손실 없이
                (OUT / folder / f"{name}{'_글자' if text else ''}.webp").write_bytes(data.tobytes())
                total += len(data)
    print(f"{total / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
