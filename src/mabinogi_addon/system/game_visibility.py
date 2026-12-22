"""게임 창 중 다른 창에 가려지지 않고 보이는 부분(Windows 전용, QA 11-26 펫 '보이는 게임 화면 피하기').

진짜 창모드에서 게임이 포그라운드가 아니어도 화면에 보이는 게임 창 위로 펫이 지나가지 않게, 보이는 사각형을 구한다.
- 게임 창: 등록 실행파일(없으면 제목 폴백 — window_watcher와 같은 규칙)의 보이는 top-level 창 중 가장 큰 것. 최소화·숨김·cloaked 제외.
- 영역은 DWMWA_EXTENDED_FRAME_BOUNDS(그림자 제외). Z 순서에서 그보다 위의 보이는 창 영역을 뺀다
  (cloaked 창, 클릭 통과 투명 오버레이 WS_EX_TRANSPARENT+LAYERED, 우리 앱의 도구 창 WS_EX_TOOLWINDOW — 펫·오버레이 — 는 가리지 않는 것으로.
  우리 앱 메인 창·대화상자는 실제로 화면을 덮으므로 다른 앱 창처럼 뺀다 — QA 11-26: 전체창 게임 위에 애드온 창을 띄우면 roam).
- 주 화면 안으로 자른 물리 px (left, top, right, bottom) 목록. 판정 실패면 None(호출 쪽이 '막힌 곳 없음'으로).
화면을 읽기만 한다(키·클릭 없음). 1초에 한 번, 게임이 포그라운드가 아닐 때만 부른다.
"""
from __future__ import annotations

import sys

from .dialogue_visibility import subtract

WS_EX_TRANSPARENT, WS_EX_LAYERED, WS_EX_TOOLWINDOW = 0x20, 0x80000, 0x80
DWMWA_EXTENDED_FRAME_BOUNDS, DWMWA_CLOAKED = 9, 14


def _bounds(win32gui, ctypes, wintypes, hwnd):
    rect = wintypes.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                                  ctypes.byref(rect), ctypes.sizeof(rect)) == 0:
        return rect.left, rect.top, rect.right, rect.bottom
    return tuple(win32gui.GetWindowRect(hwnd))


def _cloaked(ctypes, wintypes, hwnd) -> bool:
    value = wintypes.DWORD()
    result = ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CLOAKED,
                                                        ctypes.byref(value), ctypes.sizeof(value))
    return result == 0 and bool(value.value)


def _clip(rect, area):
    l, t, r, b = max(rect[0], area[0]), max(rect[1], area[1]), min(rect[2], area[2]), min(rect[3], area[3])
    return (l, t, r, b) if l < r and t < b else None


def _find_game(game_exe, titles, own_pid):
    """(위쪽 창부터의 hwnd 순서, 게임 창 순번, 게임 창 영역, 보임 판정) — 가장 큰 게임 창. 없으면 순번·영역이 None."""
    import ctypes
    from ctypes import wintypes

    import win32gui
    import win32process

    from .window_watcher import _exe_basename_of_pid, is_game_title

    order: list[int] = []
    win32gui.EnumWindows(lambda h, _: order.append(h) or True, None)   # 위(앞) 창부터
    exes: dict[int, str] = {}

    def exe_of(pid):
        if pid not in exes:
            exes[pid] = _exe_basename_of_pid(pid)
        return exes[pid]

    def shown(h):
        return win32gui.IsWindowVisible(h) and not win32gui.IsIconic(h) and not _cloaked(ctypes, wintypes, h)

    game, found, best = None, None, 0
    for index, h in enumerate(order):
        if not shown(h):
            continue
        pid = win32process.GetWindowThreadProcessId(h)[1]
        if not pid or pid == own_pid:
            continue
        if game_exe:
            hit = exe_of(pid) == game_exe
        else:
            title = win32gui.GetWindowText(h) or ""
            hit = any(t in title.lower() for t in titles) and is_game_title(title, exe_of(pid), titles)
        if not hit:
            continue
        rect = _bounds(win32gui, ctypes, wintypes, h)
        area = max(0, rect[2] - rect[0]) * max(0, rect[3] - rect[1])
        if area > best:
            game, found, best = index, rect, area
    return order, game, found, shown


def game_window_rect(game_exe: str | None, titles: tuple[str, ...], own_pid: int) -> tuple | None:
    """게임 창 **전체** 영역(물리 px, 어느 모니터든 · 가려졌어도). 없거나 최소화·실패면 None.
    visible_game_rects는 주 화면으로 자르고 가린 부분을 빼므로(펫용) '게임이 있는 모니터'를 정하는 데 쓰면 안 된다."""
    if sys.platform != "win32":
        return None
    try:
        return _find_game(game_exe, titles, own_pid)[2]
    except Exception:  # noqa: BLE001
        return None


def visible_game_rects(game_exe: str | None, titles: tuple[str, ...], own_pid: int) -> list[tuple] | None:
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        import win32api
        import win32gui
        import win32process

        order, index, rect, shown = _find_game(game_exe, titles, own_pid)
        if index is None:
            return []
        monitor = win32api.GetMonitorInfo(win32api.MonitorFromPoint((0, 0), 1))["Monitor"]   # 주 화면(펫 바닥과 같은 화면)
        start = _clip(rect, monitor)
        pieces = [start] if start else []
        for h in order[:index]:
            if not pieces:
                break
            if not shown(h):
                continue
            style = win32gui.GetWindowLong(h, -20)
            if style & WS_EX_TRANSPARENT and style & WS_EX_LAYERED:   # 클릭 통과 투명 오버레이(다른 앱 HUD·우리 오버레이)
                continue
            if style & WS_EX_TOOLWINDOW and win32process.GetWindowThreadProcessId(h)[1] == own_pid:
                continue   # 우리 펫·오버레이(Qt.Tool) — 게임을 가리는 창이 아님
            cover = _bounds(win32gui, ctypes, wintypes, h)
            if cover[2] <= cover[0] or cover[3] <= cover[1]:
                continue
            pieces = [p for piece in pieces for p in subtract(piece, cover)]
        return pieces
    except Exception:  # noqa: BLE001 — 권한·API 오류는 '막힌 곳 없음'(지금 동작 그대로)
        return None
