"""영상판 캐릭터 frames.json 'below' — 그리는 장이 발 밑(서기 발 줄)으로 내려가는 가장 큰 만큼(저장 px, drawScale 포함).
앱(pet_window)은 창을 그만큼 발 밑으로 늘려 끌기에 매달린 발·착지 발끝이 창 아래에서 잘리지 않게 함(QA 12-10 — 다래 끌기
발 ≈11px·레나 착지 ≈8px 잘림). 빌드 스크립트가 frames.json을 쓴 뒤 add_below(dest)를 부름 — 따로 돌리면 모든 영상판 폴더.

    uv run --frozen python -m scripts.frame_below
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from mabinogi_addon import image_io
from mabinogi_addon.character.brain import BIG_STATES

CHARS = Path(__file__).resolve().parents[1] / "src/mabinogi_addon/assets/characters"
SKIP = ("베르타",)   # 베르타는 빌드가 용·연기까지 넣어 직접 셈(extent·below)
# 그 동작 동안만 창을 키우는 동작(brain.BIG_STATES — Starline 차원 균열 12-11): 평소 창(below)에는 넣지 않음


def need_below(dest: Path) -> float:
    """dest 폴더 장들이 발 줄 아래로 나가는 가장 큰 만큼(저장 px, 알파 > 8, 장·동작 drawScale 적용)."""
    meta = json.loads((dest / "frames.json").read_text(encoding="utf-8"))
    scale = meta.get("drawScale", {}) or {}
    anchors = json.loads((dest / "anchors.json").read_text(encoding="utf-8")) if (dest / "anchors.json").exists() else {}
    out = 0.0
    for path in dest.glob("*.webp"):
        name = path.stem
        if name == "card" or name.rsplit("_", 1)[0] in BIG_STATES:
            continue
        image = image_io.imread(path, cv2.IMREAD_UNCHANGED)
        if image is None or image.ndim < 3 or image.shape[2] < 4:
            continue
        rows = np.nonzero((image[..., 3] > 8).any(1))[0]
        if not rows.size:
            continue
        dy = float(anchors.get(name, (0, 0))[1])
        k = scale.get(name, scale.get(name.rsplit("_", 1)[0], 1.0))
        out = max(out, (rows[-1] + 1 - image.shape[0] + dy) * k)
    return round(out, 1)


def add_below(dest: Path) -> float:
    """frames.json에 below를 넣음(0이면 뺌) — 넣은 값."""
    path = dest / "frames.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    below = need_below(dest)
    if meta.get("below", 0) == below:
        return below   # 그대로(파일 안 건드림)
    if below > 0:
        meta["below"] = below
    else:
        meta.pop("below", None)
    path.write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
    return below


def video_folders() -> list[Path]:
    out = []
    for char in sorted(CHARS.iterdir()):
        if not char.is_dir() or char.name in SKIP:
            continue
        for dest in [char, *sorted((char / "outfits").glob("*"))]:
            if (dest / "frames.json").exists() and any(dest.glob("*.webp")):
                out.append(dest)
    return out


def main() -> None:
    for dest in video_folders():
        print(dest.relative_to(CHARS), add_below(dest))


if __name__ == "__main__":
    main()
