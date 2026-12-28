"""버프 시간 글자 '원본 그림'(글자마다 16배 크기)을 만든다 → detect/templates/time_render/masters.npz.

게임 인터페이스 크기가 100%가 아니면 게임은 시간 글자를 그 크기로 새로 그린다(12-28, 4K 125% 화면으로 확인: 글꼴 11px × 1.25,
힌팅 없음, 글자마다 가로 소수 픽셀 자리). 그래서 배율마다 글자를 뜨는 대신 글꼴로 크게 한 번 그려 두고 실행 중에 줄여 쓴다
(detect/time_render.py). 글꼴 파일은 앱에 넣지 않는다.

  uv run --with pillow python -m scripts.build_time_masters 마비옛체.(ttf|woff2) NanumGothic-Regular.ttf
글꼴: 마비옛체 = npm @noonnu/mabinogi-classic-r, 나눔고딕 = Google Fonts.
"""
import sys
from pathlib import Path

import numpy as np

ZOOM, BASE = 16, 11  # 100%에서 글꼴 크기 11px
GLYPHS = {**{str(d): str(d) for d in range(10)}, "day": "일", "hour": "시간", "bun": "분", "cho": "초"}
OUT = Path(__file__).parents[1] / "src/mabinogi_addon/detect/templates/time_render/masters.npz"


def render(font_path: str) -> dict[str, np.ndarray]:
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(font_path, ZOOM * BASE, layout_engine=ImageFont.Layout.BASIC)
    out = {}
    for key, text in GLYPHS.items():
        image = Image.new("L", (ZOOM * BASE * 3, ZOOM * BASE * 2))
        ImageDraw.Draw(image).text((ZOOM * 4, ZOOM * BASE * 3 // 2), text, fill=255, font=font, anchor="ls")  # 밑줄 맞춤
        a = np.asarray(image) >= 128
        cols = np.flatnonzero(a.any(axis=0))
        out[key] = a[:, cols[0]:cols[-1] + 1]  # 가로만 자르고 세로는 글자끼리 같은 밑줄을 유지
    return out


if __name__ == "__main__":
    data = {}
    for name, path in zip(("classic", "nanum"), sys.argv[1:3], strict=True):
        data.update({f"{name}/{key}": np.packbits(a, axis=1) for key, a in render(path).items()})
        data.update({f"{name}/{key}/w": np.int32(a.shape[1]) for key, a in render(path).items()})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(OUT, **data)
    print(OUT, OUT.stat().st_size)
