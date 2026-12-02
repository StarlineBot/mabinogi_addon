"""앱 시작 단계 시간(QA 12-02 — 사용자 '집 와서 실행하는데 평소보다 오래 걸렸어', 0.65.1).

app.log에 한 줄: 프로세스 생성 → 파이썬 _main 진입(onefile 풀기·백신 검사) → QApplication → 메인 창 생성 → 창 표시(또는 트레이)
각 경과 ms + 버전·업데이트 직후·번들 파일 수. '문의 보내기' 묶음(app.log·로그 버퍼)에 같이 들어간다.
"""
from __future__ import annotations

import logging
import os
import sys
import time

_log = logging.getLogger("mabinogi_addon.startup")
STEPS = (("main", "풀기·검사"), ("qapp", "QApplication"), ("window", "메인 창"), ("shown", "표시"))


def process_created() -> float | None:
    """이 프로세스가 만들어진 시각(time.time() 기준 초). Windows는 GetProcessTimes, 그 밖은 /proc. 모르면 None."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if not ctypes.windll.kernel32.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited),
                                                          ctypes.byref(kernel), ctypes.byref(user)):
                return None
            ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime   # 1601-01-01부터 100ns
            return ticks / 1e7 - 11644473600.0
        with open(f"/proc/{os.getpid()}/stat", encoding="ascii") as f:
            start_ticks = int(f.read().rsplit(")", 1)[1].split()[19])
        with open("/proc/uptime", encoding="ascii") as f:
            uptime = float(f.read().split()[0])
        return time.time() - uptime + start_ticks / os.sysconf("SC_CLK_TCK")
    except Exception:  # noqa: BLE001 — 진단이라 실패해도 앱은 돈다
        return None


def bundle_files() -> int | None:
    """onefile이 풀어 놓은 파일 수(_MEIPASS). 소스 실행이면 None."""
    base = getattr(sys, "_MEIPASS", None)
    if not base:
        return None
    count = 0
    for _root, _dirs, files in os.walk(base):
        count += len(files)
    return count


class StartupTimer:
    def __init__(self, wall=time.time, created=process_created) -> None:
        self._wall = wall
        self._created = created()
        self._marks: dict[str, float] = {}

    def mark(self, step: str) -> None:
        self._marks.setdefault(step, self._wall())

    def line(self, *, version: str, just_updated: bool, tray: bool, files: int | None) -> str:
        parts, before = [], self._created
        for key, label in STEPS:
            at = self._marks.get(key)
            if key == "shown" and tray:
                label = "트레이"
            if at is None or before is None:
                parts.append(f"{label} ?")
            else:
                parts.append(f"{label} {round((at - before) * 1000)}ms")
            before = at if at is not None else before
        total = (f"{round((self._marks['shown'] - self._created) * 1000)}ms"
                 if self._created is not None and "shown" in self._marks else "?")
        return (f"시작 시간: {' · '.join(parts)} (합계 {total}, v{version}, 업데이트 직후 {'예' if just_updated else '아니오'}, "
                f"번들 파일 {'-' if files is None else files})")

    def log(self, **kw) -> str:
        text = self.line(**kw)
        _log.info(text)
        return text
