"""잡을 때 그림이 위로 튀어 오르지 않게(사용자 11-30 '다래, 아리아는 잡으면 점프하듯 위로 튀어올라 — 조절 가능하면 조절').

끌기 영상은 '들어 올려지는' 장면이라 그림 속 인물이 위로 올라가는데, 앱에선 잡는 순간 커서가 손이라 인물이 커서에서
위로 튀어 보인다. 그림은 그대로 두고 놓는 자리(anchors.json 세로값)만 장마다 고친다:
- 잡히면 한 번(drag_in): 장마다 머리끝이 서 있기(stand_0) 머리끝 높이에 오게 — 들어 올림 상승을 모두 상쇄.
- 매달림 반복(drag): 반복 전체 머리끝 평균만큼 한 번에 내림 — 장끼리의 대롱대롱 출렁임은 그대로.
앱 놓기(ui/pet_window._frame_rect): y = 바닥 − 높이 + dy → 머리끝(화면) = −높이 + dy + 맨 윗 알파 줄.
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

ALPHA = 16


def _top(path: Path) -> tuple[int, int]:
    """(그림 높이, 맨 윗 알파 줄)."""
    image = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_UNCHANGED)
    rows = np.where((image[..., 3] > ALPHA).any(1))[0]
    return image.shape[0], int(rows[0])


def head_lift(folder: Path, anchors: dict, name: str) -> float:
    """그 장 머리끝이 서 있기 머리끝보다 얼마나 위(−)/아래(+)인지(저장 px, 지금 anchors로 놓았을 때)."""
    hs, ts = _top(folder / "stand_0.webp")
    sdx, sdy = anchors.get("stand_0", (0, 0))
    h, t = _top(folder / f"{name}.webp")
    dy = anchors.get(name, (0, 0))[1]
    return (-h + dy + t) - (-hs + sdy + ts)


def steady(folder: Path, profile) -> dict[str, float]:
    """folder/anchors.json의 끌기 장 세로값을 고쳐 씀. 반환: 장 이름 → 고친 뒤 남은 머리끝 이동(저장 px)."""
    path = folder / "anchors.json"
    anchors = {k: tuple(v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
    lift_in = list(dict.fromkeys(profile.anims["drag_in"][0])) if "drag_in" in profile.anims else []
    loop = list(dict.fromkeys(profile.anims["drag"][0]))
    lifts = {n: head_lift(folder, anchors, n) for n in lift_in + loop}
    mean_loop = float(np.mean([lifts[n] for n in loop]))
    fixed = {}
    for name in lift_in + loop:
        shift = lifts[name] if name in lift_in else mean_loop
        dx, dy = anchors.get(name, (0, 0))
        anchors[name] = (dx, int(round(dy - shift)))
        fixed[name] = head_lift(folder, anchors, name)
    table = {k: list(v) for k, v in sorted(anchors.items()) if tuple(v) != (0, 0)}
    path.write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return fixed
