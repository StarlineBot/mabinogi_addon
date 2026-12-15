"""Starline ♥100 한 손 마법(S59) 효과 그림(기획 12-15 — docs/characters/assets/Starline/요청/S59_호감도100_한손마법/요청.md).

실행: uv run python -m scripts.build_magic_effect
- 소스: Starline/영상/원본크기/S59_한손마법_효과/<효과>/NN.png(RGBA — 기획이 투명도·색·가장자리 흐림까지 끝냄) + 효과.json.
  효과.json '장' 30개 = 동작 motion_hand_magic 장 i와 같은 번호, null = 그 장엔 효과 없음, pos = 그 장 캐릭터 그림
  (원본크기 틀 = 앱 저장 그림) 왼쪽 위 기준 효과 그림 왼쪽 위(저장 px, 음수 — 캐릭터 왼쪽·위로 나감).
- 앱: assets/effects/magic/<효과>/fx_NN.webp(화질 90, 알파 그대로) + meta.json
  {"motion": 동작 키, "effects": {효과: [null | [NN, x, y]] × 30}, "box": [왼쪽, 위, 오른쪽, 아래]}.
  앱(ui/pet_window)은 동작을 틀 때마다(brain) 셋 중 하나를 골라 캐릭터 **뒤**에 캐릭터와 같은 배율로 그림. box = 모든 효과 장이
  캐릭터 틀 왼쪽 위 기준으로 차지하는 범위(창 넓히기에 씀).
"""
from __future__ import annotations

import json

import cv2
import numpy as np

from scripts.build_dare_frames import imread
from scripts.build_outfit_frames import APP_ROOT, ASSETS

SRC = ASSETS / "Starline" / "영상" / "원본크기" / "S59_한손마법_효과"
OUT = APP_ROOT.parent / "effects" / "magic"
MOTION = "motion_hand_magic"
COUNT = 30
WEBP_QUALITY = 90


def plan() -> dict[str, list]:
    """효과 → 장 30개([NN, x, y] 또는 None)."""
    table = json.loads((SRC / "효과.json").read_text(encoding="utf-8"))["효과"]
    out: dict[str, list] = {}
    for name, spec in table.items():
        steps = spec["장"]
        if len(steps) != COUNT:
            raise SystemExit(f"{name}: 장 {len(steps)}개 — {COUNT}개여야 해요")
        out[name] = [None if s is None else [int(s["frame"].split(".")[0]), int(s["pos"][0]), int(s["pos"][1])]
                     for s in steps]
    return out


def main() -> None:
    effects = plan()
    left = top = 0
    right = bottom = 0
    for name, steps in effects.items():
        dest = OUT / name
        dest.mkdir(parents=True, exist_ok=True)
        for old in dest.glob("*.webp"):
            old.unlink()
        for step in steps:
            if step is None:
                continue
            index, x, y = step
            image = imread(SRC / name / f"{index:02d}.png", cv2.IMREAD_UNCHANGED)
            if image is None or image.ndim != 3 or image.shape[2] != 4:
                raise SystemExit(f"{name}/{index:02d}.png가 없거나 RGBA가 아니에요")
            ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, WEBP_QUALITY])
            if not ok:
                raise SystemExit(f"{name}/{index:02d} WebP로 못 바꿨어요")
            (dest / f"fx_{index:02d}.webp").write_bytes(data.tobytes())
            h, w = image.shape[:2]
            ys, xs = np.where(image[..., 3] > 8)   # 보이는 부분만(투명 가장자리는 창 넓히기에서 뺌)
            if len(xs):
                left, top = min(left, x + int(xs.min())), min(top, y + int(ys.min()))
                right, bottom = max(right, x + int(xs.max()) + 1), max(bottom, y + int(ys.max()) + 1)
    meta = {"motion": MOTION, "effects": effects, "box": [left, top, right, bottom]}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
    print("magic", {k: sum(s is not None for s in v) for k, v in effects.items()}, "box", meta["box"])


if __name__ == "__main__":
    main()
