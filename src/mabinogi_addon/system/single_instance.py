"""단일 인스턴스 가드.

앱이 두 번 떠서 트레이 아이콘이 둘이 되는 걸 막는다(같은 버전 중복 실행 방지).
QSharedMemory(QtCore) 한 조각을 만들어, 두 번째 인스턴스는 생성 실패로 '이미 실행 중'
임을 안다. QtNetwork 없이 QtCore만 쓰므로 배포본 번들 걱정이 없다.

0.55.8(사용자 11-24): 두 번째 실행은 조용히 꺼지지 않고, 같은 조각 첫 바이트에 '보여 줘' 표시를
남긴 뒤 종료한다(request_show). 첫 인스턴스는 0.5초 QTimer로 그 한 바이트만 보고 메인 창을
앞으로 꺼낸다(watch). 업데이트·다시 켜기로 새 exe를 띄우기 직전엔 release()로 자리를 먼저 비운다.

0.67.0(QA 12-06 — 후보를 새로 받아 실행해도 앞 exe가 뜸): 조각 뒤쪽에 실행 중인 exe 표식(경로·크기·수정 시각,
identity())을 적는다. 두 번째 실행의 표식이 다르면 '꺼 줘'(QUIT)를 남기고(request_handover) 앞 프로세스가 끝나
자리가 빌 때까지 기다려 자리를 잡는다 — 새 exe가 뜨고 autostart.reconcile이 자동 실행 대상을 새 exe로 바꾼다.
같은 exe이거나 표식이 없는 옛 버전(1바이트 조각)이면 지금처럼 '보여 줘'만.

주의: 가드가 **양쪽 다** 있어야 효과가 있다. 가드가 없던 구버전과 새 버전이 동시에
뜨는 경우(옛 자동실행 잔재 등)는 이걸로 못 막는다 — 그건 autostart 잔재 정리로 해결.
"""

from __future__ import annotations

import logging
import time

_log = logging.getLogger("mabinogi_addon.single")
_KEY = "StarlineMabinogiAddon.singleton"
SIZE = 512          # 조각 크기: [0] 명령, [1:3] 표식 길이(리틀 엔디언), [3:] 표식(UTF-8)
SHOW, QUIT = 1, 2   # [0] 명령 — 보여 줘 / 꺼 줘(다른 exe가 넘겨받음)
HANDOVER_WAIT = 20.0   # 다른 exe 넘겨받기: 앞 프로세스가 끄고 끝날 때까지 기다리는 최대 시간(초)


def identity() -> str:
    """이 실행 파일 표식 — 배포본은 exe 경로·크기·수정 시각(같은 경로에 새 후보를 덮어써도 다름), 소스 실행은 ''(넘겨받기 안 함)."""
    import sys
    from pathlib import Path

    from .. import paths

    if not paths.is_frozen():
        return ""
    try:
        exe = Path(sys.executable).resolve()
        st = exe.stat()
        return f"{exe}|{st.st_size}|{st.st_mtime_ns}"
    except OSError:
        return ""


class SingleInstance:
    """QSharedMemory 기반 단일 인스턴스 판정. 인스턴스를 살려 두는 동안만 유효하므로
    (가비지 컬렉션되면 세그먼트가 풀린다) 호출 측이 참조를 보관해야 한다."""

    def __init__(self, key: str = _KEY, ident: str = "") -> None:
        from PySide6.QtCore import QSharedMemory

        self._shm = QSharedMemory(key)
        # 비정상 종료로 세그먼트가 남았을 수 있다(주로 비-Windows). attach가 되면
        # 떼었다가 create로 '진짜 실행 중'인지 판정한다. Windows는 소유 프로세스가
        # 죽으면 세그먼트가 자동 해제돼 이 과정이 사실상 불필요하지만 무해하다.
        if self._shm.attach():
            self._shm.detach()
        self.already_running = not self._shm.create(SIZE)
        if self.already_running:
            _log.info("이미 실행 중인 인스턴스 감지 → 이 인스턴스는 종료")
        else:
            self._write(ident)
        self._timer = None

    def _write(self, ident: str) -> None:
        raw = ident.encode("utf-8")[:SIZE - 3]
        if self._shm.lock():
            try:
                data = memoryview(self._shm.data())
                data[0] = 0
                data[1:3] = len(raw).to_bytes(2, "little")
                data[3:3 + len(raw)] = raw
            finally:
                self._shm.unlock()

    def take_request(self) -> int:
        """두 번째 실행이 남긴 명령(SHOW·QUIT)을 읽고 지운다(없으면 0)."""
        if self.already_running or not self._shm.isAttached() or not self._shm.lock():
            return 0
        try:
            data = memoryview(self._shm.data())
            asked = data[0]
            data[0] = 0
            return asked
        finally:
            self._shm.unlock()

    def take_show_request(self) -> bool:
        """'보여 줘'였으면 True(읽으면 지움 — 다른 명령도 지워지니 watch는 take_request를 씀)."""
        return self.take_request() == SHOW

    def watch(self, on_show, interval_ms: int = 500, on_quit=None) -> None:
        """명령 바이트를 interval_ms마다 본다. 보여 줘 → on_show, 꺼 줘(다른 exe가 넘겨받음) → on_quit(없으면 on_show).
        로딩 중 들어온 요청은 시작할 때 한 번 반영."""
        from PySide6.QtCore import QTimer

        def tick() -> None:
            asked = self.take_request()
            if asked == QUIT and on_quit is not None:
                _log.info("다른 실행 파일이 넘겨받음 — 이 인스턴스 종료")
                on_quit()
            elif asked:
                _log.info("다시 실행 감지 — 메인 창 앞으로")
                on_show()

        self._timer = QTimer()
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(tick)
        self._timer.start()
        tick()

    def release(self) -> None:
        """자리를 비운다(새 exe를 띄우기 직전 — 새 프로세스가 기다리지 않고 자리를 잡게).

        앱 안 업데이트는 작업 스레드에서 부른다. 같은 조각을 메인 스레드의 watch 타이머(take_show_request)도
        만지므로, 다른 스레드에서 부르면 비우기를 메인 스레드로 넘긴다(0.55.9 — QA 11-24 지적). 새 프로세스는
        업데이트 직후(.old 남음)라 옛 자리가 비워질 때까지 RESTART_WAIT 동안 기다리므로 순서가 늦어도 된다.
        """
        import threading

        from PySide6.QtCore import QTimer

        if threading.current_thread() is not threading.main_thread():
            QTimer.singleShot(0, self._shm, self._detach)  # 조각이 사는 메인 스레드에서 실행
            return
        self._detach()

    def _detach(self) -> None:
        if self._shm.isAttached():
            self._shm.detach()


_held: SingleInstance | None = None


def release_held() -> None:
    """이 프로세스가 잡은 자리를 비운다(없으면 아무것도 안 함). 업데이트·다시 켜기 재실행 직전에 부른다."""
    global _held
    guard, _held = _held, None
    if guard is not None:
        try:
            guard.release()
        except Exception:  # noqa: BLE001 — 못 비워도 새 프로세스가 RESTART_WAIT 동안 기다린다
            _log.info("단일 인스턴스 자리 비우기 실패(무시)", exc_info=True)


def request_show(key: str = _KEY) -> bool:
    """이미 켜진 인스턴스에 '메인 창 보여 줘'를 남긴다. 남겼으면 True."""
    from PySide6.QtCore import QSharedMemory

    _allow_foreground()
    shm = QSharedMemory(key)
    if not shm.attach():
        return False
    try:
        if not shm.lock():
            return False
        try:
            memoryview(shm.data())[0] = SHOW
        finally:
            shm.unlock()
        _log.info("이미 실행 중 — 기존 창 앞으로 요청")
        return True
    finally:
        shm.detach()


def running_identity(key: str = _KEY) -> str | None:
    """실행 중인 인스턴스의 exe 표식 — 켜진 게 없으면 None, 표식 없는 옛 버전(1바이트 조각)·소스 실행이면 ''."""
    from PySide6.QtCore import QSharedMemory

    shm = QSharedMemory(key)
    if not shm.attach():
        return None
    try:
        if shm.size() < 3 or not shm.lock():
            return ""
        try:
            data = bytes(memoryview(shm.data())[:shm.size()])
        finally:
            shm.unlock()
        n = int.from_bytes(data[1:3], "little")
        return data[3:3 + n].decode("utf-8", "replace")
    finally:
        shm.detach()


def request_handover(ident: str, key: str = _KEY) -> bool:
    """켜진 인스턴스가 다른 exe면 '꺼 줘'를 남긴다(남겼으면 True). 같은 exe·표식 없음(옛 버전·소스)·이 쪽 표식 없음이면 False."""
    from PySide6.QtCore import QSharedMemory

    running = running_identity(key)
    if not ident or not running or running == ident:
        return False
    shm = QSharedMemory(key)
    if not shm.attach():
        return False
    try:
        if not shm.lock():
            return False
        try:
            memoryview(shm.data())[0] = QUIT
        finally:
            shm.unlock()
        _log.info("다른 실행 파일이 켜져 있음 — 끄고 넘겨받기 요청(%s → %s)", running, ident)
        return True
    finally:
        shm.detach()


def _allow_foreground() -> None:
    """Windows는 백그라운드 프로세스의 창 앞으로 가져오기를 막는다. 방금 사용자가 실행한
    이 프로세스가 가진 권한을 아무 프로세스에나 넘겨(ASFW_ANY) 첫 인스턴스가 앞으로 나올 수 있게 한다."""
    import sys

    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
    except Exception:  # noqa: BLE001 — 실패하면 작업 표시줄 깜빡임으로만 보인다
        _log.info("AllowSetForegroundWindow 실패(무시)", exc_info=True)


def acquire(*, wait: float = 0.0, key: str = _KEY, interval: float = 0.25, ident: str = "",
            clock=time.monotonic, sleep=time.sleep) -> SingleInstance | None:
    """단일 인스턴스 자리를 잡는다. 잡으면 그 가드(참조 보관 필요), 못 잡으면 None.

    wait=0(평소 두 번째 실행) → 한 번만 보고 바로 포기. 다시 켜기(설정 초기화·가져오기·불러오기 뒤,
    0.46.0)는 옛 프로세스가 정리하고 끝날 때까지 wait초 동안 다시 시도한다.
    """
    global _held
    deadline = clock() + wait
    while True:
        guard = SingleInstance(key, ident)
        if not guard.already_running:
            _held = guard
            return guard
        if clock() >= deadline:
            return None
        sleep(interval)
