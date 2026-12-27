"""가벼운 미니게임 그림(담는 것 9종·바구니 뒤/앞) — 시험판(docs/assets/minigame-20261223/trial/index.html)의 SVG를 그대로 PNG로 굽는다
(모나 과자만 여기 COOKIE — 기획 12-27, 대기 동작에서 먹는 동그란 갈색 과자).

앱은 QtSvg를 싣지 않아 미리 굽는다. 실행: QT_QPA_PLATFORM=offscreen uv run python -m scripts.build_minigame_light
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / "docs/assets/minigame-20261223/trial/index.html"
OUT = ROOT / "src/mabinogi_addon/assets/minigame/light"
NAMES = {"fl": "아리아", "or": "레나", "cd": "다래", "en": "이안", "bk": "시엘", "gm": "베르타", "lg": "비요른", "st": "Starline"}
SCALE = 3
COOKIE = ('<circle r="15.500" fill="#d08a3c" stroke="#7a4218" stroke-width="1.500"/>'
          '<circle r="11.500" fill="#eab25f" stroke="#a9682a" stroke-width="1.500"/>'
          '<path d="M-8-5.500Q-4-10.500 3-9.500" fill="none" stroke="#ffe0a3" stroke-width="2.200" stroke-linecap="round"/>'
          '<g fill="#8f5420"><circle cx="0" cy="0" r="1.300"/><circle cx="-5" cy="-3.5" r="1.300"/><circle cx="5" cy="-3.5" r="1.300"/><circle cx="-5" cy="4" r="1.300"/>'
          '<circle cx="5" cy="4" r="1.300"/><circle cx="0" cy="-7" r="1.300"/><circle cx="0" cy="7" r="1.300"/></g>')


def basket() -> tuple[str, str]:
    weave = "".join(f'<path d="M{-50 + k * 2.2} {8 + k * 9}H{50 - k * 2.2}"/>' for k in range(1, 5))
    weave += "".join(f'<path d="M{x} {20 - x * x / 130}L{x * .78} 50"/>' for x in range(-40, 41, 16))
    back = '<ellipse rx="54" ry="11" fill="#6b4220" stroke="#4d2e14" stroke-width="2"/>'
    front = ('<path d="M-54 0Q0 22 54 0L42 48Q0 60 -42 48Z" fill="#c98f4e" stroke="#5f3a1a" stroke-width="2"/>'
             f'<g stroke="#9a6530" stroke-width="2" fill="none" opacity=".8">{weave}</g>'
             '<path d="M-55 0Q0 23 55 0" fill="none" stroke="#e2b071" stroke-width="7" stroke-linecap="round"/>'
             '<path d="M-55 3.5Q0 26 55 3.5" fill="none" stroke="#5f3a1a" stroke-width="1.5"/>')
    return back, front


def bake(name: str, size: int, body: str) -> None:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
           f'viewBox="{-size / 2} {-size / 2} {size} {size}">{body}</svg>')
    image = QImage(size * SCALE, size * SCALE, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    image.save(str(OUT / f"{name}.png"))


def main() -> None:
    app = QGuiApplication.instance() or QGuiApplication([])
    OUT.mkdir(parents=True, exist_ok=True)
    symbols = json.loads(re.search(r"const SYM=(\{.*?\});\n", TRIAL.read_text(encoding="utf-8")).group(1))
    for key, name in NAMES.items():
        bake(name, 48, symbols[key])
    bake("모나", 48, COOKIE)
    for name, body in zip(("basket_back", "basket_front"), basket()):
        bake(name, 130, body)
    del app


if __name__ == "__main__":
    main()
