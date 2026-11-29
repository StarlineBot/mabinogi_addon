"""펫 창 진단(QA 11-28 — 사용자 제보 '게임에서 알트탭하면 캐릭터도 사라짐', 간헐·재현 안 됨).

게임 앞/뒤가 바뀔 때 펫 창이 Windows에서 실제로 어떤 상태인지(보임·최소화·맨 위·겹친 창)를 읽는다. 읽기만 한다.
맥/리눅스나 실패하면 {"win32": "없음"} 같은 짧은 값.
"""
from __future__ import annotations

import os
import sys

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000


_API = None


def real_api():
    """진짜 win32 함수 묶음 — 맥/리눅스·pywin32 없음이면 None."""
    global _API
    if _API is not None or sys.platform != "win32":
        return _API
    try:
        import win32gui
        import win32process

        from .window_watcher import _exe_basename_of_pid

        class _Api:
            IsWindowVisible = staticmethod(win32gui.IsWindowVisible)
            IsIconic = staticmethod(win32gui.IsIconic)
            GetWindowLong = staticmethod(win32gui.GetWindowLong)
            WindowFromPoint = staticmethod(win32gui.WindowFromPoint)
            GetAncestor = staticmethod(win32gui.GetAncestor)
            GetClassName = staticmethod(win32gui.GetClassName)
            GetWindowThreadProcessId = staticmethod(win32process.GetWindowThreadProcessId)
            GetForegroundWindow = staticmethod(win32gui.GetForegroundWindow)
            GetWindowText = staticmethod(win32gui.GetWindowText)
            GetWindowRect = staticmethod(win32gui.GetWindowRect)
            exe_of_pid = staticmethod(_exe_basename_of_pid)

            @staticmethod
            def EnumWindows():  # noqa: N802 — 위(앞)에서 아래 순서 hwnd 목록
                out: list[int] = []
                win32gui.EnumWindows(lambda h, acc: acc.append(h) or True, out)
                return out
        _API = _Api
    except Exception:  # noqa: BLE001 — 진단은 앱을 멈추지 않음
        _API = None
    return _API


def foreground(api=None) -> tuple[int, str, int]:
    """지금 포그라운드 창 (hwnd, 제목, pid) — 싸게 자주 부를 수 있게 exe는 안 읽음. 모르면 (0, "", 0)."""
    api = api or real_api()
    if api is None:
        return 0, "", 0
    try:
        hwnd = int(api.GetForegroundWindow() or 0)
        if not hwnd:
            return 0, "", 0
        return hwnd, str(api.GetWindowText(hwnd) or ""), int(api.GetWindowThreadProcessId(hwnd)[1])
    except Exception:  # noqa: BLE001
        return 0, "", 0


def exe_of(pid: int, api=None) -> str:
    api = api or real_api()
    try:
        return str(api.exe_of_pid(pid)) if api is not None and pid else ""
    except Exception:  # noqa: BLE001
        return ""


def windows_above(hwnd: int, rect: tuple[int, int, int, int], api=None, limit: int = 8) -> list[dict]:
    """EnumWindows 순서(위 → 아래)로 펫 창보다 위에 있는 보이는 창 — hwnd·exe·클래스·TOPMOST·보임·펫 창과 겹침(물리 px)."""
    api = api or real_api()
    if api is None:
        return []
    out: list[dict] = []
    try:
        for h in api.EnumWindows():
            if int(h) == hwnd:
                break
            if not api.IsWindowVisible(h):
                continue
            left, top, right, bottom = api.GetWindowRect(h)
            over = left < rect[2] and right > rect[0] and top < rect[3] and bottom > rect[1]
            pid = int(api.GetWindowThreadProcessId(h)[1])
            out.append({"hwnd": int(h), "exe": exe_of(pid, api), "class": api.GetClassName(h),
                        "topmost": bool(int(api.GetWindowLong(h, GWL_EXSTYLE)) & WS_EX_TOPMOST), "visible": True,
                        "over": over})
            if len(out) >= limit:
                break
    except Exception as exc:  # noqa: BLE001
        out.append({"error": type(exc).__name__})
    return out


def probe(hwnd: int, point: tuple[int, int], api=None) -> dict:
    """hwnd 펫 창, point 펫 가운데(물리 px 화면 좌표). api는 테스트용 가짜(win32gui·win32process 같은 함수들)."""
    if api is None:
        api = real_api()
        if api is None:
            return {"win32": "없음"}
    out: dict = {}
    try:
        out["visible"] = bool(api.IsWindowVisible(hwnd))
        out["iconic"] = bool(api.IsIconic(hwnd))
        ex = int(api.GetWindowLong(hwnd, GWL_EXSTYLE))
        out["topmost"] = bool(ex & WS_EX_TOPMOST)
        out["layered"] = bool(ex & WS_EX_LAYERED)
        out["toolwindow"] = bool(ex & WS_EX_TOOLWINDOW)
        hit = int(api.WindowFromPoint(point) or 0)
        top = int(api.GetAncestor(hit, 2) or hit) if hit else 0   # GA_ROOT
        pid = int(api.GetWindowThreadProcessId(top)[1]) if top else 0
        out["at_center"] = {"ours": top == hwnd, "pid": pid, "own_pid": pid == os.getpid(),
                            "class": api.GetClassName(top) if top else ""}
    except Exception as exc:  # noqa: BLE001
        out["error"] = type(exc).__name__
    return out


def line(info: dict) -> str:
    """한 줄 기록(app.log '[펫 창]') — key=value를 정해진 순서로."""
    order = ("why", "after", "shown", "logical", "physical", "screen", "offscreen", "win32", "above", "state", "pos",
             "goal", "blocked", "fg_before", "fg_now")
    parts = [f"{k}={info[k]}" for k in order if k in info]
    parts += [f"{k}={v}" for k, v in info.items() if k not in order]
    return "[펫 창] " + " ".join(parts)
