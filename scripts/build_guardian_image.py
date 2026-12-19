"""수호의 축복 기본 오버레이 그림(assets/buff/image/guardian_blessing_enable.png) 만들기.

실행: uv run python -m scripts.build_guardian_image
- 소스: tests/data/스크린샷 2026-12-20 082512.png(사용자 12-20, 118×60 — 왼쪽 게임 아이콘 + '수호의 축복' 글자).
- 게임 아이콘은 1px 검은 테두리(x 3·44, y 12·53)로 둘러싸인 40×40 — 테두리를 찾아 그 안쪽만 잘라 다른 *_enable.png와 같은 40×40 RGBA로.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from mabinogi_addon import image_io

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "tests" / "data" / "스크린샷 2026-12-20 082512.png"
OUT = ROOT / "src" / "mabinogi_addon" / "assets" / "buff" / "image" / "guardian_blessing_enable.png"
SIZE = 40
DARK = 50          # 테두리(검정) 밝기 상한
ICON_W = 50        # 왼쪽 아이콘이 있는 폭(글자 빼고)


def border_box(image: np.ndarray) -> tuple[int, int, int, int]:
    """검은 테두리 줄(가로·세로로 길게 이어진 어두운 줄)의 바깥 상자 (x0, y0, x1, y1) — 테두리 포함."""
    dark = image[:, :ICON_W, :3].max(-1) < DARK
    cols = [x for x in range(ICON_W) if dark[:, x].sum() >= SIZE]
    if len(cols) < 2:
        raise SystemExit("아이콘 세로 테두리를 못 찾았어요")
    x0, x1 = cols[0], cols[-1]
    # 가로 테두리 = 두 세로 테두리 사이를 끝까지 잇는 어두운 줄, 위아래 간격이 가로 간격과 같은 한 쌍(위 아이콘 밑줄 빼고)
    rows = [y for y in range(dark.shape[0]) if dark[y, x0:x1 + 1].all()]
    pairs = [(a, b) for a in rows for b in rows if b - a == x1 - x0]
    if not pairs:
        raise SystemExit("아이콘 가로 테두리를 못 찾았어요")
    y0, y1 = pairs[-1]
    return x0, y0, x1, y1


def crop_inner(image: np.ndarray) -> np.ndarray:
    x0, y0, x1, y1 = border_box(image)
    inner = image[y0 + 1:y1, x0 + 1:x1]
    if inner.shape[:2] != (SIZE, SIZE):
        inner = cv2.resize(inner, (SIZE, SIZE), interpolation=cv2.INTER_AREA)
    if inner.shape[2] == 3:
        inner = cv2.cvtColor(inner, cv2.COLOR_BGR2BGRA)
    inner = inner.copy()
    inner[..., 3] = 255
    return inner


def main() -> None:
    image = image_io.imread(SRC, cv2.IMREAD_UNCHANGED)
    if image is None:
        raise SystemExit(f"{SRC.name}이 없어요")
    out = crop_inner(image)
    ok, data = cv2.imencode(".png", out)
    if not ok:
        raise SystemExit("PNG로 못 바꿨어요")
    OUT.write_bytes(data.tobytes())
    print(OUT.name, out.shape, "테두리", border_box(image))


if __name__ == "__main__":
    main()
