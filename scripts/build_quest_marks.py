"""퀘스트 표시(! ?) 그림과 다래 50 완료 그림을 앱 자산으로 옮긴다(기획 12-03 — docs/pet-game-awareness-spec.md 8절·8-1절).

    uv run python -m scripts.build_quest_marks

- docs/assets/pet-game-awareness/퀘스트표시/{느낌표,물음표_진행,물음표_완료}/00~40.png → assets/quest_marks/<kind>/00~40.webp
  + anchors.json(종류마다 꼬리 끝 x·y — 원본 px, 첫 장 기준. 화면에선 이 점을 머리 위·카드 얼굴 쪽에 맞춤)
- docs/characters/assets/다래/다래해금50.png(워터마크 범위 밖으로 자른 16:9 — 크기는 앱이 파일에서 읽음) → assets/characters/다래/quest50.webp
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "assets" / "pet-game-awareness" / "퀘스트표시"
OUT = ROOT / "src" / "mabinogi_addon" / "assets" / "quest_marks"
KINDS = {"offer": "느낌표", "progress": "물음표_진행", "done": "물음표_완료"}
PICTURE_SRC = ROOT / "docs" / "characters" / "assets" / "다래" / "다래해금50.png"   # 워터마크 없는 판(8-1절) — 바꿔 끼우면 이 스크립트만 다시
PICTURE_OUT = ROOT / "src" / "mabinogi_addon" / "assets" / "characters" / "다래" / "quest50.webp"


def _read(path: Path, flags: int = cv2.IMREAD_UNCHANGED) -> np.ndarray:
    return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), flags)


def _write(path: Path, image: np.ndarray, quality: int) -> None:
    ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, quality])
    assert ok, path
    path.write_bytes(data.tobytes())


def tail_tip(image: np.ndarray) -> tuple[int, int]:
    """꼬리 끝 — 말풍선 왼쪽 절반에서 가장 아래 불투명 줄의 가운데."""
    alpha = image[..., 3]
    left = alpha[:, : alpha.shape[1] // 2] > 128
    rows = np.flatnonzero(left.any(1))
    y = int(rows[-1])
    xs = np.flatnonzero(left[y])
    return int(xs.mean()), y


def main() -> None:
    anchors = {}
    for kind, folder in KINDS.items():
        files = sorted((SRC / folder).glob("*.png"))
        out = OUT / kind
        out.mkdir(parents=True, exist_ok=True)
        for old in out.glob("*.webp"):
            old.unlink()
        for path in files:
            _write(out / (path.stem + ".webp"), _read(path), 92)
        first = _read(files[0])
        x, y = tail_tip(first)
        anchors[kind] = {"frames": len(files), "fps": 12, "tail": [x, y], "size": [first.shape[1], first.shape[0]]}
    (OUT / "anchors.json").write_text(json.dumps(anchors, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    _write(PICTURE_OUT, _read(PICTURE_SRC, cv2.IMREAD_COLOR), 88)
    print(json.dumps(anchors, ensure_ascii=False))


if __name__ == "__main__":
    main()
