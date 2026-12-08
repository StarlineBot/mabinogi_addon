"""순간이동 '뿅' 효과 그림(기획 12-08 P2 — docs/characters/assets/공용/요청/P2_뿅/요청.md, 사용자 12-08 '알파로').

실행: uv run python -m scripts.build_teleport_effect
- 소스: P2_뿅/결과.mp4 — 세로 720×1280 24fps 96장, 검은 배경에 흰·크림 빛 한 가지(캐릭터 없음). 8장부터 보이고 24장이 가장 밝음
  (여기서 캐릭터를 숨김/보임), 57장이 마지막으로 보이는 장.
- 짝수 장 8~56(25장, 앱은 12fps로 ≈2.1초). 오른쪽 아래 Flow 표시(별)는 지움, 영상 가장자리 60px는 바깥으로 갈수록 투명(기획 검증).
- 알파 얹기(사용자 12-08 — 더하기는 밝은 바탕화면에서 하얗게 날아감): 밝기 L(0~1)을 불투명도로(×ALPHA_GAIN), 색은 캐릭터 색으로
  물들임(아주 밝은 속만 조금 흰빛). 색마다 한 벌: assets/effects/teleport/<색>/tp_<장>.webp + meta.json.
- 크기: 24장 구름 몸통(밝기 > 0.8 가장 큰 덩어리 — 영상 약 547px, 화면 폭 3/4) 지름을 CLOUD px로 줄여 저장, 구름 가운데 기준으로
  가로 ±SIDE·위 UP·아래 DOWN(구름 지름 배)까지만 남기고 끝을 흐리게(옆·위 FADE, 아래 FADE_DOWN — 아래는 발 밑 바닥까지라 짧게).
  앱(brain TP_CLOUD_H)은 구름 지름 = 서기 키 × 1.1, 구름 가운데 = 발 위 서기 키 × 0.6으로 그리고 창 폭을 효과에 맞춰 넓힘.
"""
from __future__ import annotations

import json

import cv2
import numpy as np

from scripts.build_outfit_frames import APP_ROOT, ASSETS

SRC = ASSETS / "공용" / "요청" / "P2_뿅" / "결과.mp4"
OUT = APP_ROOT.parent / "effects" / "teleport"
FRAMES = tuple(range(8, 58, 2))
BRIGHTEST = 24
STAR = (570, 1130, 630, 1190)   # Flow 표시(x0, y0, x1, y1 — 기획 검증 x 576~623·y 1136~1183)
EDGE = 60                       # 영상 가장자리 흐림(영상 px)
CLOUD = 200                     # 저장 구름 지름(px)
SIDE, UP, DOWN = 0.8, 0.9, 0.55  # 남길 범위(구름 지름 배 — 가운데에서)
FADE, FADE_DOWN = 0.2, 0.12      # 그 끝 흐림 폭(구름 지름 배)
ALPHA_GAIN = 1.25
CORE = 0.93                     # 이보다 밝은 속은 흰빛을 조금 섞음
COLORS = {"gold": (255, 205, 110), "red": (255, 95, 120)}   # RGB — Starline 금빛·레나 붉은빛
WEBP_QUALITY = 90


def read_video(path=SRC) -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(path))
    out = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        out.append(frame)
    if len(out) < FRAMES[-1] + 1:
        raise SystemExit(f"{path}: {len(out)}장 — {FRAMES[-1] + 1}장 넘게 있어야 해요")
    return out


def brightness(frame: np.ndarray) -> np.ndarray:
    """밝기 0~1(채널 최대) — 별 표시 지움, 가장자리 EDGE px 흐림."""
    h, w = frame.shape[:2]
    light = frame.max(2).astype(np.float32) / 255
    x0, y0, x1, y1 = STAR
    light[y0:y1, x0:x1] = 0
    ramp = lambda n: np.clip(np.minimum(np.arange(n), n - 1 - np.arange(n)) / EDGE, 0, 1)   # noqa: E731
    return light * np.minimum(ramp(h)[:, None], ramp(w)[None, :])


def cloud(light: np.ndarray) -> tuple[float, float, float]:
    """가장 밝은 장 구름 몸통(밝기 > 0.8 — 둘레 빛무리 빼고) — (가운데 x, 가운데 y, 지름) 영상 px."""
    mask = (light > 0.8).astype(np.uint8)
    n, _lab, stats, cents = cv2.connectedComponentsWithStats(mask)
    k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    w, h = stats[k, cv2.CC_STAT_WIDTH], stats[k, cv2.CC_STAT_HEIGHT]
    return float(cents[k][0]), float(cents[k][1]), float((w + h) / 2)


def window(shape, cx: float, cy: float, d: float) -> tuple[tuple[int, int, int, int], np.ndarray]:
    """남길 상자(영상 px)와 그 안 흐림 가중(0~1)."""
    h, w = shape[:2]
    x0, x1 = max(0, round(cx - SIDE * d)), min(w, round(cx + SIDE * d))
    y0, y1 = max(0, round(cy - UP * d)), min(h, round(cy + DOWN * d))
    xs, ys = np.arange(x0, x1) - cx, np.arange(y0, y1) - cy
    fx = np.clip((SIDE * d - np.abs(xs)) / (FADE * d), 0, 1)
    fy = np.clip(np.where(ys < 0, (UP * d + ys) / (FADE * d), (DOWN * d - ys) / (FADE_DOWN * d)), 0, 1)
    return (x0, y0, x1, y1), np.minimum(fy[:, None], fx[None, :])


def paint(light: np.ndarray, rgb: tuple[int, int, int]) -> np.ndarray:
    """밝기 → BGRA(알파 = 밝기 × ALPHA_GAIN, 색 = 캐릭터 색 + 아주 밝은 속만 흰빛 조금)."""
    colour = np.array(rgb[::-1], np.float32)[None, None] / 255
    core = (np.clip((light - CORE) / (1 - CORE), 0, 1) * 0.6)[..., None]
    bgr = colour * (1 - core) + core
    alpha = np.clip(light * ALPHA_GAIN, 0, 1)[..., None]
    out = np.concatenate([bgr, alpha], 2)
    out[alpha[..., 0] == 0] = 0
    return np.round(out * 255).astype(np.uint8)


def build(path=SRC, out=OUT) -> dict:
    frames = read_video(path)
    lights = {i: brightness(frames[i]) for i in FRAMES}
    cx, cy, d = cloud(lights[BRIGHTEST])
    (x0, y0, x1, y1), weight = window(lights[BRIGHTEST].shape, cx, cy, d)
    scale = CLOUD / d
    size = (round((x1 - x0) * scale), round((y1 - y0) * scale))
    meta = {"frames": list(FRAMES), "fps": 12, "swap": BRIGHTEST, "cloud": CLOUD,
            "centre": [round((cx - x0) * scale, 1), round((cy - y0) * scale, 1)], "size": list(size)}
    for key, rgb in COLORS.items():
        dest = out / key
        dest.mkdir(parents=True, exist_ok=True)
        for old in dest.glob("tp_*.webp"):
            old.unlink()
        for i in FRAMES:
            part = cv2.resize(lights[i][y0:y1, x0:x1] * weight, size, interpolation=cv2.INTER_AREA)
            ok, data = cv2.imencode(".webp", paint(part, rgb), [cv2.IMWRITE_WEBP_QUALITY, WEBP_QUALITY])
            if not ok:
                raise SystemExit(f"tp_{i} webp 저장 실패")
            (dest / f"tp_{i}.webp").write_bytes(data.tobytes())
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")
    print("순간이동 효과", meta, "구름 영상 지름", round(d, 1))
    return meta


def main() -> None:
    build()


if __name__ == "__main__":
    main()
