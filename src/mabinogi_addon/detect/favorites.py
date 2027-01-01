"""상태목록창 즐겨찾기 칸 읽기 (기획서 3.1.1).

상태목록창 위쪽, 얇은 가로 구분선 위가 즐겨찾기 칸이다. 즐겨찾기한 버프는 아래 목록에서 빠져
위 칸에 고정되고, 꺼지면 줄이 남은 채 회색(이름 글자가 회색)이 된다.

- 경계는 **구분선 자체**로만 정한다. 줄 밝기로 즐겨찾기 끝을 추정하면 목록 맨 위 버프가
  30초 이하에서 점멸·반투명일 때 흐린 즐겨찾기 줄로 오인한다(사용자 지적).
- 구분선 위치는 기억하고, 그 자리에서 선이 안 보일 때만 다시 찾는다. 새 위치로 옮기는 것은
  여러 프레임 연속 같은 위치가 보일 때만(맵 이동·이펙트로 화면이 순간 까매지거나 하얘지는 프레임 대비).
- 즐겨찾기 줄 → 버프는 처음 한 번 아이콘으로 맞춰 기억하고, 매 판독은 그 줄의 켜짐/꺼짐만 본다.
  줄 아이콘이 기억과 맞지 않으면(게임에서 순서를 바꿈) 자동으로 다시 맞춘다.
- 켜짐/꺼짐은 이름 글자색으로 본다: 켜짐 = 흰 글자(255), 꺼짐 = 회색 글자(최대 127). 반투명 배경이
  밝아도(사막) 회색 글자는 127을 넘지 않아 아이콘 밝기보다 안정적이다(tests/data 실측).

모두 순수 함수/클래스(맥에서 테스트 가능). 이미지 처리는 numpy 벡터 연산만 쓴다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import cv2
import numpy as np

from .buff_detector import inner_ok
from .icon_matcher import match_icon
from .slot_grid import BUFF, BuffColumn, IconSheet

_log = logging.getLogger("mabinogi_addon.favorites")

# 구분선: 위·아래 배경보다 어두운(약 40%) 1~2px 가로선이 영역 너비 대부분을 가로지른다.
_LINE_RATIO = 0.75  # 선 밝기 ≤ 주변 × 이 값
_LINE_MIN_DIFF = 1.5  # 아주 어두운 장면의 잡음 배제(가로 평균 후 밝기 차)
_LINE_MIN_FRAC = 0.8  # 가운데 너비 중 이 비율 이상이 어두워야 선
_LINE_SPAN = (0.08, 0.92)  # 선을 보는 가로 범위(영역 양끝 여백 제외)
_VISIBLE_BG = 20.0  # 주변이 이보다 밝은데 선이 없으면 '선이 정말 없음'(그보다 어두우면 판단 보류)

FAV_MATCH_THRESHOLD = 0.7  # 꺼진(회색) 아이콘도 켜진 템플릿과 0.79~1.0으로 맞음(실측) → 목록보다 낮게
VERIFY_THRESHOLD = 0.6  # 기억한 줄 아이콘이 이 아래면 순서가 바뀐 것으로 보고 다시 맞춤
# 켜짐 인정(0.49.2): 이름 글자가 흰색이어도 그 순간 아이콘이 목록 기준(0.80) 이상일 때만 켜짐. 줄 위치 기억은 0.70이라 꺼진 회색
# '정화의 고동'이 마나 피어스로 0.714에 맞아 기억되고, 정화의 고동이 켜지면 '마나 피어스 켜짐', 꺼지면 '사라짐'이 됐다
# (001307·213313, 사용자 경고 그림 0.721). 켜진 진짜 줄은 0.95 이상.
ON_THRESHOLD = 0.8
_ON_LEVEL = 200  # 이름 글자 최대 채널이 이 이상인 픽셀 = 흰 글자
_ON_MIN_PIXELS = 6
_TEXT_WIDTH = 100  # 아이콘 오른쪽 이름 영역 너비(오른쪽 남은 시간 숫자는 제외)


def _gray(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img


def _line_scores(gray: np.ndarray, ys: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """행 ys마다 (선 판정 비율, 주변 밝기 중앙값). ys는 4 ≤ y < h-6 범위."""
    g = cv2.blur(gray.astype(np.float32), (9, 1))
    w = g.shape[1]
    c = g[:, int(w * _LINE_SPAN[0]):max(int(w * _LINE_SPAN[0]) + 1, int(w * _LINE_SPAN[1]))]
    line = np.minimum(c[ys], (c[ys] + c[ys + 1]) / 2)  # 1px·2px 선 모두
    above = (c[ys - 4] + c[ys - 3] + c[ys - 2]) / 3
    below = (c[ys + 3] + c[ys + 4] + c[ys + 5]) / 3
    nb = np.minimum(above, below)
    dark = (line <= nb * _LINE_RATIO) & (nb - line >= _LINE_MIN_DIFF)
    return dark.mean(axis=1), np.median(nb, axis=1)


def find_separators(gray: np.ndarray) -> list[int]:
    """구분선 후보의 y(선 윗줄) 목록, 위에서부터. 붙은 행은 하나로 묶는다."""
    gray = _gray(gray)
    h = gray.shape[0]
    if h < 12 or gray.shape[1] < 20:
        return []
    ys = np.arange(4, h - 6)
    frac, _ = _line_scores(gray, ys)
    hits = ys[frac >= _LINE_MIN_FRAC]
    if hits.size == 0:
        return []
    out: list[int] = []
    group = [int(hits[0])]
    for y in hits[1:]:
        if y - group[-1] <= 2:
            group.append(int(y))
        else:
            out.append(_best(group, frac, ys))
            group = [int(y)]
    out.append(_best(group, frac, ys))
    return out


def _best(group: list[int], frac: np.ndarray, ys: np.ndarray) -> int:
    return max(group, key=lambda y: (frac[y - ys[0]], -y))


def line_state(gray: np.ndarray, y: int) -> bool | None:
    """기억한 y(±1)에 선이 보이면 True, 주변이 밝은데 선이 없으면 False, 너무 어두워 모르면 None."""
    gray = _gray(gray)
    h = gray.shape[0]
    ys = np.array([v for v in (y - 1, y, y + 1) if 4 <= v < h - 6])
    if ys.size == 0:
        return False
    top = int(ys[0]) - 4  # 가로 평균만 쓰므로 선 주변 몇 줄만 잘라 계산(매 프레임 비용 최소)
    frac, nb = _line_scores(gray[top:int(ys[-1]) + 7], ys - top)
    if float(frac.max()) >= _LINE_MIN_FRAC:
        return True
    return False if float(nb.max()) >= _VISIBLE_BG else None


MAX_ROWS = 16  # 즐겨찾기 칸 최대 줄 수(테두리 탐색 범위)


def panel_top(gray: np.ndarray, bottom: int, pitch: int = 24) -> int | None:
    """구분선(bottom) 위 MAX_ROWS줄 안에서 상태목록창 위 테두리(위는 밝고 아래는 어두워지는 가로 경계) y.
    안 보이면 None(어두운 맵에서 멀리 있는 다른 경계를 테두리로 잡지 않게 범위를 제한)."""
    gray = _gray(gray)
    if bottom < 8 or gray.shape[1] < 20:
        return None
    hits = _border_rows(gray[:bottom], bottom - MAX_ROWS * pitch - 4, bottom - 4)
    return hits[-1] if hits else None


def _border_rows(gray: np.ndarray, lo: int, hi: int) -> list[int]:
    """lo~hi 사이에서 상태목록창 위 테두리처럼 위는 밝고 아래는 어두워지는 가로 경계 y들."""
    g = cv2.blur(gray.astype(np.float32), (9, 1))
    w = g.shape[1]
    c = g[:, int(w * _LINE_SPAN[0]):int(w * _LINE_SPAN[1])]
    ys = np.arange(max(4, lo), min(hi, g.shape[0] - 4))
    if ys.size == 0:
        return []
    above = (c[ys - 4] + c[ys - 3] + c[ys - 2]) / 3
    below = (c[ys + 1] + c[ys + 2] + c[ys + 3]) / 3
    frac = ((below <= above * 0.8) & (above - below >= 3)).mean(axis=1)
    return [int(y) for y in ys[frac >= 0.8]]


def count_rows(gray: np.ndarray, bottom: int, rows: dict, pitch: int) -> int | None:
    """즐겨찾기 칸 줄 수. 창 위 테두리가 보이면 (구분선 − 테두리) ÷ 줄 간격, 안 보이면 기억한 맨 윗줄까지.
    둘 다 없으면 None(너무 어두워 모름)."""
    top = panel_top(gray, bottom, pitch)
    # 0.31.1: 기억한 즐겨찾기 줄이 '테두리'보다 위에 있으면 그건 테두리가 아니다(창 모드 wireweb_3: 칸 안 바닥 금을
    # 테두리로 잡아 1줄) — 줄 기준으로 센다.
    if top is not None and not any(row.y < top for row in rows.values()):
        return max(0, (bottom - top) // pitch)
    if rows:
        return max(round((bottom - row.y) / pitch) for row in rows.values())
    return None


def row_is_on(region: np.ndarray, x: int, y: int, size: int) -> bool:
    """아이콘(x,y,크기) 오른쪽 이름 글자가 흰색이면 켜짐."""
    if region.ndim != 3:
        return False
    text = region[max(0, y):y + size, x + size + 2:x + size + 2 + round(_TEXT_WIDTH * size / 16)]
    if text.size == 0:
        return False
    return int(np.count_nonzero(text.max(axis=2) >= _ON_LEVEL)) >= _ON_MIN_PIXELS


@dataclass(frozen=True)
class FavoriteRow:
    buff_id: str
    x: int
    y: int
    size: int


_GRID_TOL = 3  # 줄 격자 허용(px) — tests/data 실측 1~2px 어긋남
MAP_MAX_ROWS = 24  # 줄 맞춤 범위(구분선 위 줄 수). 즐겨찾기 17줄 이상 화면(1080 행진곡 장면 — 맨 윗줄이 구분선 위 21줄)
_BELOW_OFFSET = 9 / 16  # 가로선 바로 아래 첫 줄: 선 + 아이콘 크기 × 이 값(16px 아이콘 = 9px, tests/data 실측 8~9)


def _grid_dist(d: int, pitch: int) -> int:
    d %= pitch
    return min(d, pitch - d)


def _on_grid(lines: list[int], y: int, size: int) -> bool:
    """줄 격자 위인가 — 바로 아래 가로선 기준 '선 − 1 − k×줄 간격', 또는 바로 위 가로선 기준 '선 + 오프셋 + k×줄 간격'.
    0.49.2 QA(1080 행진곡 장면): 화면에 가로선이 둘(678 즐겨찾기 구분선·797 상태목록창 아래 끝)이라 맨 아래 선 하나로 재면
    두 선 사이 목록 줄(비바체·굳건한 의지 — 예전엔 이 경로로 켜짐)이 13px 어긋나 빠졌다."""
    pitch = max(8, round(size * 1.5))
    below = [line for line in lines if line > y]
    above = [line for line in lines if line < y]
    if below and _grid_dist(min(below) - 1 - y, pitch) <= _GRID_TOL:
        return True
    return bool(above) and _grid_dist(y - max(above) - round(size * _BELOW_OFFSET), pitch) <= _GRID_TOL


def map_rows(gray: np.ndarray, templates: dict[str, np.ndarray], icon_column: tuple[int, int],
             bottom: int, threshold: float = FAV_MATCH_THRESHOLD, inner: bool = False) -> dict[str, FavoriteRow]:
    """구분선 위 즐겨찾기 칸의 줄을 등록 버프 아이콘과 맞춘다. 등록 안 된 줄은 무시, 한 줄에 버프 하나.

    0.49.2(사용자 거짓 '사라짐' 경고·안 건 피닉스 표시): 구분선 위 띠 전체를 훑으면 상태목록창 위 게임 장면의 아이콘까지
    맞췄다(225848 + 위로 넓은 영역 → 화면 y=188에 피닉스). 이제 칸 안에서만 — 구분선 위 MAP_MAX_ROWS줄 안, 줄 격자 위
    (구분선과 그 위 가로선들 기준), 창 위 테두리가 보이면 그 아래. 다만 테두리 위에서 목록 기준(0.80) 이상으로 맞는 줄이
    있으면 그 '테두리'는 칸 안 바닥 금·다른 가로선을 잘못 잡은 것이라(창 모드 wireweb_3, 1080 행진곡) 자르지 않는다."""
    gray = _gray(gray)
    x0, x1 = icon_column
    bottom = max(0, bottom)
    lines = sorted({*[line for line in find_separators(gray[:bottom]) if line < bottom - 4], bottom})
    found: list[tuple[float, str, int, int, int]] = []
    for bid, template in templates.items():
        t = _gray(template)
        size = t.shape[0]
        pitch = max(8, round(size * 1.5))
        lo = max(0, bottom - MAP_MAX_ROWS * pitch - _GRID_TOL - 1)
        strip = gray[lo:bottom, x0:x1]
        if strip.shape[0] < t.shape[0] or strip.shape[1] < t.shape[1]:
            continue
        result = match_icon(strip, t)
        y = lo + result.y
        if result.score >= threshold and _on_grid(lines, y, size) and (
                not inner or inner_ok(gray, t, x0 + result.x, y)):
            found.append((result.score, bid, x0 + result.x, y, size))
    if found:
        pitch = max(8, round(found[0][4] * 1.5))
        top = panel_top(gray, bottom, pitch)
        if top is not None and not any(score >= ON_THRESHOLD and y < top - _GRID_TOL for score, _b, _x, y, _s in found):
            found = [f for f in found if f[3] >= top - _GRID_TOL]
    rows: dict[str, FavoriteRow] = {}
    for score, bid, x, y, size in sorted(found, reverse=True):
        if all(abs(row.y - y) >= size // 2 for row in rows.values()):
            rows[bid] = FavoriteRow(bid, x, y, size)
    return rows


class FavoritesReader:
    """매 프레임: 구분선 위치 유지 → 선 위 줄의 켜짐/꺼짐. 선이 없으면 즐겨찾기 없음(전체가 목록)."""

    CONFIRM_FRAMES = 4  # 새 선 위치를 받아들이기 전 연속 확인 프레임
    FORGET_FRAMES = 40  # 밝은 배경에서 기억한 자리에 선이 이만큼 연속으로 없으면 잊음(즐겨찾기 모두 해제)
    SCAN_EVERY = 5  # 기억한 선이 안 보일 때 전체 탐색 간격(프레임)
    # 0.40.0(사용자 실게임·app.log): 종료 직전 깜빡이는 프레임에 다시 맞추면 그 줄이 빠지고, 남은 줄이 멀쩡하면 다시 넣지 않아
    # 그 사이 연장해도 종료 처리됐다. 새로 못 찾은 기억 줄은 이만큼(약 2초) 유지하고, 빈 결과로 전체를 지우지 않는다.
    HOLD_FRAMES = 10
    # 유지 시간을 넘겨 빠진 줄은 자리를 기억해 두고(_dropped) 그 자리에 아이콘이 다시 보이면 바로 넣는다 — 구분선이 바뀔 때까지.
    # 줄이 옮겨 갔을 수 있으니 이만큼은 전체도 다시 맞춘다(5프레임마다). 그 뒤엔 게임이 다시 앞에 오거나 기준 버프가 다시 보일 때만
    # (recheck). 12-28 사용자: 알트탭으로 즐겨찾기 줄이 오래 가려지면 돌아와도 마나 실드가 꺼진 것처럼 보임 — 예전엔 이 프레임 뒤
    # 빠진 줄을 아예 잊어, 다른 줄이 흔들려 다시 맞출 때까지 안 돌아왔다.
    # 앱이 모르는 버프가 즐겨찾기에 섞여 '기억 줄 < 칸 수'가 늘 참인 경우에는 다시 맞추지 않는다(0.40.0 QA: map_rows 9~13ms 상시 실행).
    GIVE_UP_FRAMES = 150
    HOME_MARGIN = 0.05  # 원래 자리가 옮겨 간 자리보다 이만큼 더 잘 맞으면 되돌림(제 줄 0.95 이상, 비슷한 줄 0.7~0.81)
    RECHECK_FRAMES = (0, 10)  # recheck 뒤 전체 다시 맞춤을 할 프레임(돌아온 순간엔 다른 창이 아직 남아 있을 수 있어 한 번 더)
    # 0.42.0(사용자 app.log 0.40.2 21:29~21:31): 같은 자리에서 빠졌다 다시 찾기를 되풀이하는 줄(아이콘이 오래 깜빡임)은
    # 다시 찾을 때 포기 시계가 처음부터라 GIVE_UP_FRAMES가 걸리지 않아, 2분 넘게 '다시 맞춤'이 0.3~0.5초마다 반복됐다
    # (재현: 014744에서 비바체 아이콘 2.4초 주기 깜빡임 2분 → 다시 맞춤 로그 50줄·map_rows 288회).
    # 같은 자리로 이만큼 돌아온 줄은 '깜빡이는 진짜 줄'로 보고 붙잡아 둔다(빼지 않고 그 줄 때문에 다시 맞추지 않음).
    STICKY_RETURNS = 2

    def __init__(self, templates: dict[str, np.ndarray], icon_column: tuple[int, int],
                 separator: int | None = None, icon_size: int = 16,
                 sheet: IconSheet | None = None, column: BuffColumn | None = None) -> None:
        self._templates = templates
        self._sheet = sheet  # 켜진 줄의 그림 확인을 칸 비교(slot_grid)로 — 없으면 0.78까지의 점수(ON_THRESHOLD)
        self._icon_column = icon_column
        self._column = column  # 목록의 아이콘 열 — 줄 맞춤은 그 열에서만, 파티창 줄은 빼고
        self._size = icon_size  # 게임이 그리는 아이콘 크기(16 = 인터페이스 100%) — 줄을 아직 모를 때의 줄 간격·안쪽 확인
        # separator: 지난 실행에서 확인해 영역 기준으로 저장한 구분선 y(0.33.0). 첫 프레임부터 쓴다 —
        # 아주 어두운 맵에서 켜면 선을 못 찾아 전체를 목록으로 읽고 꺼진 즐겨찾기를 '있음'으로 보던 한계 대비.
        # 그 자리에 선이 계속 안 보이면 평소처럼 잊는다(FORGET_FRAMES).
        self.separator: int | None = separator
        self.rows: dict[str, FavoriteRow] = {}
        self.on: dict[str, bool] = {}
        self.row_count: int | None = 0
        self._pending: int | None = None
        self._pending_count = 0
        self._gone = 0
        self._frame = 0
        self._missing: dict[str, int] = {}  # 다시 맞춤에서 못 찾은 기억 줄 → 연속 프레임 수(HOLD_FRAMES까지 유지)
        self._dropped: dict[str, tuple[FavoriteRow, int]] = {}  # 유지 시간을 넘겨 빠진 줄 → (자리, 빠진 프레임). 다시 보이면 지움
        self._recheck: tuple[int, ...] = ()  # 전체를 다시 맞출 프레임 번호(recheck)
        self._returns: dict[str, tuple[int, int]] = {}  # 빠졌다 같은 자리로 돌아온 줄 → (y, 횟수)
        self._sticky: dict[str, int] = {}  # 깜빡이는 진짜 줄(같은 자리로 STICKY_RETURNS번 돌아옴) → y. 구분선이 바뀌면 비움
        self._logged: dict[str, int] = {}  # 다시 맞춤 로그 결과 → 찍은 프레임(같은 결과 반복 억제)
        self._log_skipped = 0
        self.top_cut = False  # 맨 위 즐겨찾기 줄이 영역 위 끝에 걸림(아이콘 잘림 → 다른 버프로 오인) → 자동 찾기 다시 안내

    @property
    def boundary(self) -> int | None:
        """목록을 나눌 y: 확정된 선, 없으면 확인 중인 선(확정 전 몇 프레임 동안 회색 즐겨찾기를 켜진 목록 버프로 잡지 않게)."""
        return self.separator if self.separator is not None else self._pending

    @property
    def lost(self) -> bool:
        """선은 있는데 위에 즐겨찾기 줄이 하나도 안 보임 → 영역을 다시 지정해야 함."""
        return self.separator is not None and self.row_count == 0

    def adopt(self, templates: dict[str, np.ndarray], changed: set[str]) -> None:
        """직접 등록한 아이콘이 칸에 맞춘 그림으로 바뀜(IconSheet.adopt) — 그 줄은 자리·크기가 달라져 이번 프레임에 다시 맞춘다."""
        self._templates = templates
        for bid in changed:
            self.forget(bid)
        self._recheck = (*self._recheck, self._frame + 1)

    def recheck(self) -> None:
        """게임이 다시 앞에 왔거나 기준 버프가 다시 보임 — 가려진 동안 줄이 옮겨 갔을 수 있으니 전체를 다시 맞춘다."""
        self._recheck = tuple(self._frame + 1 + n for n in self.RECHECK_FRAMES)

    def forget(self, bid: str) -> None:
        """그 버프는 즐겨찾기가 아님(구분선 아래 목록에서 잡힘) — 줄도, 빠진 자리 기억도 지운다."""
        self.rows.pop(bid, None)
        self.on.pop(bid, None)
        self._dropped.pop(bid, None)

    def update(self, region: np.ndarray, list_ys: list[int]) -> int | None:
        """list_ys: 이번 프레임 목록에서 찾은 등록 버프 아이콘 y. 선은 그 아래 목록이 있을 때만 받아들인다
        (영역 아래 게임 화면의 가로선 오인 방지)."""
        gray = _gray(region)
        self._frame += 1
        before = self.separator
        self._track(gray, list_ys)
        if self.separator is None:
            self.rows, self.on, self.row_count = {}, {}, 0
            self._missing.clear()
            self._dropped.clear()
            self._returns.clear()
            self._sticky.clear()
            self.top_cut = False
            return None
        if self.separator != before:
            self._dropped.clear()  # 구분선이 바뀌면 칸이 새로 맞춰지므로 빠진 줄 기억도 비움
            self._returns.clear()
            self._sticky.clear()
        restored = self._restore(gray)
        # 다시 채움: 유지 중인 줄이나 유지 시간을 넘겨 빠진 지 얼마 안 된 줄이 있을 때만(앱이 모르는 즐겨찾기 때문에 늘 돌지 않게)
        refill = self._frame % self.SCAN_EVERY == 0 and (
            not self.rows or bool(self._missing)
            or any(self._frame - frame < self.GIVE_UP_FRAMES for _row, frame in self._dropped.values()))
        recheck = self._frame in self._recheck
        remapped = self.separator != before or restored or recheck or self._needs_remap(gray) or refill
        if remapped:
            self._remap(gray, reason="구분선 이동" if before is not None and self.separator != before else "줄 확인",
                        moved=self.separator != before)
        if remapped or self._frame % (self.SCAN_EVERY * 4) == 0:
            self.row_count = count_rows(gray, self.separator, self.rows, self._pitch())
        self.on = {bid: row_is_on(region, row.x, row.y, row.size) and self._is_icon(region, gray, bid, row)
                   for bid, row in self.rows.items()}
        return self.separator

    def _is_icon(self, region: np.ndarray, gray: np.ndarray, bid: str, row: FavoriteRow) -> bool:
        """이름 글자가 흰 줄(켜짐)만 그림을 본다 — 그 칸의 1등이 이 버프인가."""
        if self._sheet is None or region.ndim != 3:
            return self._row_score(gray, bid, row) >= ON_THRESHOLD
        size = self._sheet.size
        dy, dx = self._sheet.offset(self._sheet.ids.index(bid)) if bid in self._sheet.ids else (0, 0)  # 작게 잘라 등록한 그림은 칸 안쪽
        x = max(0, row.x - dx)
        slots = [region[y:y + size, x:x + size] for y in range(max(0, row.y - dy - 1), row.y - dy + 2)]
        slots = [s for s in slots if s.shape[:2] == (size, size)]
        if not slots:
            return False
        best, whole, inner, ok = self._sheet.judge(np.stack(slots), BUFF)
        return any(good and bid in self._sheet.names(k) for k, good in zip(best, ok))

    def _row_score(self, gray: np.ndarray, bid: str, row: FavoriteRow) -> float:
        """기억한 줄 자리(±3px)에서 그 버프 아이콘 점수."""
        t = _gray(self._templates[bid])
        win = gray[max(0, row.y - 3):row.y + row.size + 3, max(0, row.x - 3):row.x + row.size + 3]
        if win.shape[0] < t.shape[0] or win.shape[1] < t.shape[1]:
            return 0.0
        return match_icon(win, t).score

    def _restore(self, gray: np.ndarray) -> bool:
        """빠진(또는 비슷한 딴 줄로 옮겨 간) 줄의 원래 자리에 그 아이콘이 다시 보이면 되살린다. 보이는 줄 확인(_needs_remap)과 같은 한 자리 비교라 줄이 늘지 않은 것과 비용이 같다.
        켜짐/꺼짐은 여기서 정하지 않는다 — 되살린 뒤 평소처럼 글자색·점수로 본다(가려진 동안 꺼졌으면 꺼짐)."""
        back = []
        for bid, (row, _frame) in self._dropped.items():
            if row.y >= self.separator or any(o_bid != bid and abs(o.y - row.y) < row.size // 2 for o_bid, o in self.rows.items()):
                continue
            score = self._row_score(gray, bid, row)
            if score < FAV_MATCH_THRESHOLD:
                continue
            if bid in self.rows and score <= self._row_score(gray, bid, self.rows[bid]) + self.HOME_MARGIN:
                continue   # 옮겨 간 자리가 더(비슷하게) 잘 맞음 — 진짜로 순서를 바꾼 것
            if self._size != 16 and not inner_ok(gray, _gray(self._templates[bid]), row.x, row.y):
                continue
            back.append(bid)
        for bid in back:
            row, _frame = self._dropped.pop(bid)
            self.rows[bid] = row
            self._note_return(bid, row)
        if back:
            _log.info("가려졌던 즐겨찾기 줄이 다시 보임: %s", ", ".join(f"{b}@{self.rows[b].y}" for b in back))
        return bool(back)

    def _note_return(self, bid: str, row: FavoriteRow) -> None:
        """놓쳤던(유지 중·빠진) 줄이 돌아옴 — 같은 자리면 횟수를 센다. 되풀이하면 깜빡이는 진짜 줄로 붙잡아 둔다."""
        y, count = self._returns.get(bid, (row.y, 0))
        count = count + 1 if abs(y - row.y) <= 1 else 1
        self._returns[bid] = (row.y, count)
        if count >= self.STICKY_RETURNS and bid not in self._sticky:
            self._sticky[bid] = row.y
            _log.info("즐겨찾기 줄 %s@%s가 빠졌다 돌아오기를 반복해 붙잡아 둠(깜빡임)", bid, row.y)

    def _track(self, gray: np.ndarray, list_ys: list[int]) -> None:
        state = None
        if self.separator is not None:
            state = line_state(gray, self.separator)
            if state:
                self._pending, self._pending_count, self._gone = None, 0, 0
                return
            if state is False:
                self._gone += 1
                if self._gone >= self.FORGET_FRAMES:
                    _log.info("즐겨찾기 구분선이 사라져 잊음(y=%s)", self.separator)
                    self.separator, self._gone = None, 0
        if self.separator is None and self._pending is None and (self._frame - 1) % self.SCAN_EVERY:
            return  # 즐겨찾기를 안 쓰는 경우 전체 탐색은 가끔만
        # 목록에 가장 가까운(아래쪽) 선: 영역을 창 위 게임 화면부터 잡아도 그쪽 가로선을 고르지 않게
        separators = find_separators(gray)
        candidates = [y for y in separators if any(ly > y for ly in list_ys)]
        if not candidates:
            # 0.31.1: 선 아래 목록이 모두 미등록 버프면(창 모드 wireweb_1) 위 근거로 — 선 바로 위 한 줄에 등록 버프
            # 아이콘(즐겨찾기 줄)이 있으면 구분선. 영역 아래 게임 바닥선은 바로 위가 아이콘 줄이 아니라 걸리지 않는다.
            candidates = next(([y] for y in reversed(separators) if self._favorite_row_above(gray, y)), [])
        new = candidates[-1] if candidates else None
        if new is None:
            self._pending, self._pending_count = None, 0
            return
        if self._pending is not None and abs(new - self._pending) <= 1:
            self._pending_count += 1
        else:
            self._pending, self._pending_count = new, 1
        if self._pending_count >= self.CONFIRM_FRAMES:
            if self.separator != new:
                _log.info("즐겨찾기 구분선 %s → %s", self.separator, new)
            self.separator, self._pending, self._pending_count, self._gone = new, None, 0, 0

    def _favorite_row_above(self, gray: np.ndarray, y: int) -> bool:
        """구분선 후보 y 바로 위 한 줄(줄 간격 안)에 등록 버프 아이콘이 있는지. 그 띠만 봐서 가볍다(전체 줄 맞춤의 약 1/40)."""
        gray, (x0, x1) = self._list_only(gray)
        for template in self._templates.values():
            t = _gray(template)
            size = t.shape[0]
            band = gray[max(0, y - round(size * 1.5) - 4):y, x0:x1]
            if band.shape[0] < size or band.shape[1] < t.shape[1]:
                continue
            if match_icon(band, t).score >= FAV_MATCH_THRESHOLD:
                return True
        return False

    def _list_only(self, gray: np.ndarray) -> tuple[np.ndarray, tuple[int, int]]:
        """줄 맞춤에 쓸 (그림, 아이콘 열). 버프 영역이 파티창까지 덮으면 파티원의 버프 아이콘이 즐겨찾기 줄로 기억되고, 그 버프가
        내 목록에 떠도 한동안 안 보였다(01-01 테스터: 연주 직후 전장의 서곡·행진곡이 늦게 뜸)."""
        x0, x1 = self._icon_column
        if self._column is None or self._column.x is None:
            return gray, (x0, x1)
        x, size = x0 + self._column.x, self._size
        rows = self._column.party_rows(gray[:, x0:])
        if rows:
            gray = gray.copy()
            for y in rows:
                gray[max(0, y - 2):y + size + 2, x0:x1] = 0
        return gray, (max(x0, x - 2), min(x1, x + size + 2))

    def _pitch(self) -> int:
        size = next((row.size for row in self.rows.values()), self._size)
        return max(8, round(size * 1.5))  # 16px 아이콘 = 24px 줄 간격(실측)

    def _needs_remap(self, gray: np.ndarray) -> bool:
        for bid, row in self.rows.items():
            if self._sticky.get(bid) == row.y:
                continue  # 깜빡이는 진짜 줄 — 안 보인다고 매번 다시 맞추지 않는다
            t = _gray(self._templates[bid])
            win = gray[max(0, row.y - 3):row.y + row.size + 3, max(0, row.x - 3):row.x + row.size + 3]
            if match_icon(win, t).score < VERIFY_THRESHOLD:
                return True
        return False

    def _left_home(self, bid: str, row: FavoriteRow, found: dict[str, FavoriteRow]) -> tuple[FavoriteRow, int] | None:
        """found가 그 버프를 다른 줄에서 찾았고 원래 자리가 비어 있으면 (원래 자리, 떠난 프레임)."""
        home = self._dropped.get(bid) or ((self.rows[bid], self._frame) if bid in self.rows else None)
        if home is None or abs(home[0].y - row.y) < row.size // 2:
            return None
        if any(other != bid and abs(o.y - home[0].y) < row.size // 2 for other, o in found.items()):
            return None
        return home

    def _remap(self, gray: np.ndarray, *, reason: str, moved: bool = False) -> None:
        gray, icon_column = self._list_only(gray)
        found = map_rows(gray, self._templates, icon_column, self.separator, inner=self._size != 16)
        # 딴 줄로 옮겨 간 버프는 떠난 자리도 기억한다(_restore) — 제 줄이 가려진 사이 비슷한 다른 줄에 맞은 것일 수 있다.
        # 12-28(wireweb_2): 기준 버프(544)가 한 번 가려지자 앱이 모르는 꺼진 '야옹의 가호'(568, 0.81)로 옮겨 가 굳어, 다시 보여도
        # 기준 버프 '안 보임'이 이어졌다. 그 자리에 다른 버프가 왔거나 구분선이 옮겨진 것이면 진짜 이동이라 기억하지 않는다.
        left = {} if moved else {bid: home for bid, row in found.items() if (home := self._left_home(bid, row, found))}
        rows = dict(found)
        for bid, row in self.rows.items():
            if bid in found:
                continue
            # 못 찾은 기억 줄: 그 자리에서 다른 버프를 찾았거나(진짜 종료로 아래 줄이 올라옴) 구분선 아래면 바로 빼고,
            # 아니면 깜빡임·순간 가림일 수 있어 HOLD_FRAMES 동안 유지한다(빈 결과 한 프레임으로 전체가 지워지지 않게).
            taken = any(abs(other.y - row.y) < row.size // 2 for other in found.values())
            if not taken and self._sticky.get(bid) == row.y:
                rows[bid] = row  # 깜빡이는 진짜 줄은 붙잡아 둔다(다른 버프가 그 자리를 차지하면 그때 뺀다)
                continue
            misses = self._missing.get(bid, 0) + 1
            if not taken and row.y < (self.separator or 0) and misses < self.HOLD_FRAMES:
                rows[bid] = row
                self._missing[bid] = misses
            else:
                self._missing.pop(bid, None)
                if not taken and row.y < (self.separator or 0):
                    self._dropped[bid] = (row, self._frame)  # 오래 가려짐 — 아이콘이 돌아오면 다시 채운다
        for bid, row in found.items():
            held = self._missing.pop(bid, None) is not None
            if bid in left:
                self._dropped[bid] = left[bid]
            elif self._dropped.pop(bid, None) is not None or held:
                self._note_return(bid, row)
        for bid in list(self._sticky):
            if bid in found and found[bid].y != self._sticky[bid]:
                self._sticky.pop(bid)  # 줄이 다른 자리로 옮겨 감 — 붙잡기 해제
        if set(rows) != set(self.rows) or any(rows[b].y != self.rows[b].y for b in rows):
            self._log_remap(reason, ", ".join(f"{b}@{r.y}{'(유지)' if b in self._missing else ''}"
                                              for b, r in sorted(rows.items(), key=lambda i: i[1].y)) or "등록 버프 없음")
        self.rows = rows
        self._check_top_cut(gray)

    # 0.49.2(사용자 app.log): 줄 하나가 들어왔다 빠졌다 하면 같은 두 결과가 0.3~0.5초마다 수 분간 번갈아 찍혔다.
    # 같은 결과는 이 프레임 안에 다시 찍지 않고, 다음에 찍을 때 건너뛴 횟수를 붙인다.
    LOG_REPEAT_FRAMES = 240

    def _log_remap(self, reason: str, summary: str) -> None:
        last = self._logged.get(summary)
        if last is not None and self._frame - last < self.LOG_REPEAT_FRAMES:
            self._log_skipped += 1
            return
        self._logged = {k: f for k, f in self._logged.items() if self._frame - f < self.LOG_REPEAT_FRAMES}
        self._logged[summary] = self._frame
        extra = f" (그사이 같은 결과 반복 {self._log_skipped}번 생략)" if self._log_skipped else ""
        self._log_skipped = 0
        _log.info("즐겨찾기 줄 다시 맞춤(%s): %s%s", reason, summary, extra)

    _CUT_TEXTURE = 25.0  # 잘린 아이콘 띠의 밝기 편차(아이콘 37~40, 빈 칸 배경 12 안팎 — 010804 실측)

    def _check_top_cut(self, gray: np.ndarray) -> None:
        """맨 위 즐겨찾기 줄이 영역 위 끝에 걸리면 경고 — 예전 자동 찾기 영역에서 잘린 아이콘을 다른 버프로 오인하거나 빠뜨렸다.
        ① 맞춘 줄이 위 끝에 붙음(y < 아이콘 크기/2) ② 맨 위 줄 한 칸 위 자리가 위 끝에 반쯤 걸쳐 있고 그 띠에 아이콘 같은 무늬가 있음
        (상태목록창 위 테두리가 보이면 그 위는 창 밖이라 보지 않는다)."""
        kept = [row for bid, row in self.rows.items() if bid not in self._missing]
        cut = any(row.y < row.size // 2 for row in kept)
        if not cut and kept and self.separator is not None:
            top = min(kept, key=lambda r: r.y)
            above = top.y - self._pitch()
            visible = above + top.size
            if above < 0 < visible and visible >= 3 and panel_top(gray, self.separator, self._pitch()) is None:
                band = gray[0:visible, top.x:top.x + top.size]
                cut = band.size > 0 and float(band.std()) >= self._CUT_TEXTURE
        if cut and not self.top_cut:
            top = min(self.rows.values(), key=lambda r: r.y)
            _log.warning("즐겨찾기 맨 위 줄이 영역 위 끝에 걸려 있어요(맨 위 기억 줄 y=%s, 아이콘 %spx) — 버프 영역 자동 찾기를 다시 해 주세요",
                         top.y, top.size)
        self.top_cut = cut


def widen_to_favorites(frame: np.ndarray, box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """버프 자동 찾기 영역(프레임 좌표)의 위쪽을 즐겨찾기 칸 맨 위까지 넓힌다(0.33.0 전체 공개 — 탭 자동 찾기·첫 안내 자동설정 공용).
    즐겨찾기 칸이 없거나 기준 버프를 못 찾으면 그대로."""
    from .status_panel import anchor_template, find_anchor
    x, y, w, h = box
    hit = find_anchor(frame, anchor_template())
    top = favorites_top(frame, box, hit.y) if hit is not None else None
    if top is None:
        return box
    return (x, top, w, h + (y - top))


def favorites_top(frame: np.ndarray, box: tuple[int, int, int, int], anchor_y: int) -> int | None:
    """버프 자동 찾기 영역(box, 프레임 좌표)의 위쪽을 즐겨찾기 칸 맨 위까지 넓힐 y. 넓힐 필요가 없거나 모르면 None.
    기준 버프 바로 위의 구분선 → 그 위 상태목록창 테두리를 찾는다(기준 버프가 즐겨찾기에 있으면 선이 아래라 그대로 둠)."""
    x, y, w, _h = box
    strip = _gray(frame[:max(0, anchor_y), x:x + w])
    candidates = find_separators(strip)
    if not candidates:
        return None
    sep = candidates[-1]  # 기준 버프에 가장 가까운(아래쪽) 선
    if _border_rows(strip, sep + 6, strip.shape[0] - 4):
        # 그 선과 기준 버프 사이에 상태목록창 위 테두리가 있으면 선은 창 밖(스킬바 아래 선·전투 분석기 머리줄 등)이다 —
        # 기준 버프가 즐겨찾기 칸 안이거나 즐겨찾기가 없는 경우. 원래 자동 찾기 영역이 이미 창 맨 위를 포함하므로 넓히지 않는다
        # (0.33.0 QA: tests/data 81장 중 8장이 화면 위까지 넓어짐. 진짜 구분선 7장은 사이에 테두리 0).
        return None
    top = panel_top(strip, sep)
    if top is None or top >= y:
        return None
    return max(0, top - 6)  # 테두리 몇 줄 위부터(즐겨찾기 칸 줄 수 계산에 테두리가 보이게)
