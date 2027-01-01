"""보스바가 지금 몇 번째 줄에 있나 — 전투 중 줄이 바뀌면 보스바·디버프 줄이 함께 한두 줄 오르내린다(QA 2027-01-01).

다른 바(고대의 의지·어둠의 에르그 등)가 아래에 생기면 보스바와 그 위 디버프 줄이 33~37px, 아래 바에도 디버프가 걸리면 약 70px 올라간다.
등록 영역은 그대로라 디버프를 모두 '안 걸림'으로 보거나 보스바가 없는 것으로 봤다. 줄은 **여기 한 곳**에서만 정하고
보스 탭(이름·체력·존재 신호)과 디버프 캡처가 같은 값을 쓴다.

글자를 읽지 않고 바의 **검은 테두리 두 줄**(위·아래, 바 폭 전체가 한 색, 간격 36~48px)로 찾는다. 글자가 가려지거나 체력이 적어도
보이고, 한 번에 0.2ms(키운 화면 1.5ms) 안팎이라 틱마다 본다. tests/data 보스 화면 82장 중 79장에서 등록 자리와 1px 이내, 나머지 3장은 못 찾음(= 그대로 둠).
"""
from __future__ import annotations

import cv2
import numpy as np

from . import bar_scale

REACH = 80            # 등록 자리에서 위아래로 보는 거리(100% px) — 두 줄(약 70px)까지
_GAP = (35, 49)       # 테두리 두 줄의 간격: 겹쳐 쌓인 바 36~37, 바 하나 40~41, 레이드 보스 48
_STAY = 12            # 이만큼 안이면 같은 줄 — 등록 자리 그대로(손으로 잡은 영역의 몇 px 어긋남은 판독이 알아서 한다). 줄 간격은 33px부터
_ICONS = (35, 18)     # 디버프 아이콘이 있는 높이: 보스바 윗변에서 위로 35~18px


def _frames(strip: np.ndarray, native: bool) -> list[tuple[int, int]]:
    """조각(바 폭, 100% 크기) 안 바의 (윗줄, 아랫줄) — 위에서부터."""
    w = strip.shape[1]
    gray = cv2.cvtColor(strip[:, w // 10:w - w // 10], cv2.COLOR_BGR2GRAY)  # 영역이 바보다 조금 넓거나 좁아도 되게 가운데만
    dark, flat, edge = (30, 24, 2) if native else (75, 75, 3)  # 키운 화면은 100%로 줄이면 줄이 옆과 섞여 옅어진다
    line = (gray.mean(axis=1) <= dark) & (np.ptp(gray, axis=1) <= flat)
    rows = np.flatnonzero(line)

    def inside(row: int) -> bool:  # 테두리 안쪽 줄: 어둡지 않고, 글자가 없어 옆 칸과 색이 같다(바닥·하늘은 조금씩 다르다)
        values = gray[row].astype(np.int16)
        return values.mean() > 30 and float((np.abs(np.diff(values)) <= 1).mean()) > 0.9
    found = []
    for top in rows:
        if top + _GAP[0] >= len(gray) or line[top + 1] or not inside(top + edge):  # 어두운 바닥이 이어지면 바에 가장 가까운 줄
            continue
        for bottom in rows[(rows >= top + _GAP[0]) & (rows <= top + _GAP[1])]:
            if inside(bottom - edge):
                found.append((int(top), int(bottom)))
                break
    return found


def find(strip: np.ndarray, middle: float, scale: float = 1.0) -> int | None:
    """strip(등록 영역 + 위아래 여유, 폭은 바 그대로)에서 보스바가 등록 자리(세로 중심 middle)보다 몇 px 아래(+)·위(−)에 있나.
    여러 줄이면 맨 윗줄이 보스. 바가 안 보이면 None(지난 줄 그대로)."""
    if strip is None or strip.ndim != 3 or strip.shape[1] < 100:
        return None
    if abs((bar_scale.of_width(strip.shape[1]) or scale) - scale) > 0.08:
        return None  # 영역 폭이 다른 인터페이스 크기 — 크기를 맞춘 뒤에(다른 간격의 테두리를 바로 잘못 본다)
    # 키운 화면은 줄이면서 얇은 테두리가 두 줄에 나뉘어 옅어질 때가 있다 — 시작 줄을 바꿔 가며(픽셀이 다르게 나뉘게) 모두 보고 맨 윗줄.
    # 먼저 찾은 것을 쓰면 윗줄을 놓친 회차에 아랫줄을 보스로 고른다
    offsets = []
    for skip in (0,) if scale == 1.0 else (0, 2, 4, 6):
        for top, bottom in _frames(bar_scale.resize(strip[skip:], scale), scale == 1.0):
            offset = (top + bottom + 1) / 2 * scale + skip - middle
            if abs(offset) <= REACH * scale:
                offsets.append(offset)
    if not offsets:
        return None
    offset = min(offsets)
    return 0 if abs(offset) <= _STAY * scale else round(offset)


def debuff_shift(debuff, boss, row: int, scale: float = 1.0) -> int:
    """디버프 영역을 몇 px 옮겨 찍나. debuff·boss = 쓰는 영역 (x, y, w, h), row = 보스바가 boss보다 몇 px 아래.
    두 영역을 같은 화면에서 잡았으면(보통) row 그대로. 따로 잡아 줄이 어긋나 있으면 지금 보스바 위 아이콘이 들어올 만큼만.
    저장된 영역은 바꾸지 않는다."""
    if debuff is None or boss is None:
        return 0
    top, bottom = debuff[1], debuff[1] + debuff[3]
    if min(debuff[0] + debuff[2], boss[0] + boss[2]) - max(debuff[0], boss[0]) < boss[2] / 4:
        return 0  # 보스바 위가 아닌 곳(직접 지정)
    up, down = (round(v * scale) for v in _ICONS)
    if top <= boss[1] - up and bottom >= boss[1] - down:
        return row
    icons_top, icons_bottom = boss[1] + row - up, boss[1] + row - down
    if icons_bottom - icons_top > debuff[3]:
        return 0
    move = icons_top - top if icons_top < top else max(0, icons_bottom - bottom)
    return move if abs(move) <= REACH * scale else 0
