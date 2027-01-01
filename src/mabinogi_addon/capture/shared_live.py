"""공유 라이브 카메라 (Windows, dxcam).

dxcam은 한 모니터(출력)에 카메라 1개만 허용하고, grab()은 새 프레임이 없으면
None을 돌려준다. 버프·디버프처럼 서로 다른 두 영역을 각각 잡으면 한쪽이 프레임을
굶게 된다. 그래서 전체 프레임을 한 번만 잡아(짧은 캐시) 각 영역이 잘라 쓰게 한다.

- _SharedLiveCamera: dxcam 카메라 1개를 참조카운트로 공유. full_frame()은 최대
  max_age마다 한 번만 실제 grab(변화 없으면 직전 프레임 유지)해 두 영역이 같은
  프레임을 쓰게 한다.
- 멈춤 복구(QA 2027-01-01): 카메라가 오류 없이 새 화면을 안 주면 버프·디버프만 옛 화면을 끝없이 읽는다(보스바는 mss로 따로
  찍어 창은 살아 있다). 화면이 정말 안 바뀔 때도 None이 정상이라 None만으로는 모르고, 보스 탭이 따로 찍은 화면이 바뀌었는데
  (note_screen_moved) 그 사이 3초 넘게 새 화면이 없으면 뒤에서 카메라를 다시 만들고 app.log에 한 줄 남긴다.
  카메라가 예외를 3초 넘게 내면(정상일 때는 없는 일) 화면이 바뀌었는지와 상관없이 같은 길로 다시 만든다.
- RegionView(FrameSource): 특정 영역을 전체 프레임에서 잘라 돌려준다.

Windows 전용이라 dxcam import는 지연한다(맥/CI에선 create_region_view 미호출).
"""

from __future__ import annotations

import logging
import threading
import time

import cv2
import numpy as np

from .base import FrameSource, Region

_log = logging.getLogger("mabinogi_addon.capture")

# 전체 프레임을 다시 잡는 최소 간격(초). 두 영역이 한 틱 안에서 같은 프레임을 쓰게 한다.
_MAX_AGE = 0.08
# 화면은 바뀌는데 새 프레임이 이만큼(초) 없으면 멈춘 것 — 보스 탭은 0.3초마다 찍으므로 열 번 넘게 어긋난 뒤
STALL_SECONDS = 3.0
# 멈춤 때 카메라를 다시 만드는 최소 간격(초)
REBUILD_EVERY = 10.0
# 이보다 오래 아무도 안 찍었으면(게임이 뒤에 있었음) 멈춤 시간을 처음부터 센다
_POLL_BREAK = 1.0
# 카메라가 실제로 프레임을 잡는지 검증할 때의 재시도(정적 화면이어도 첫 프레임은 옴).
_PROBE_TRIES = 6
_PROBE_GAP = 0.05
# 폴백으로 시도할 (device_idx, output_idx) 조합 범위(하이브리드 GPU·멀티모니터).
_PROBE_DEVICES = 2
_PROBE_OUTPUTS = 4


def _grab_works(camera) -> bool:
    """카메라가 실제로 프레임을 돌려주는지 확인. 하이브리드 GPU에서 DuplicateOutput이
    DXGI_ERROR_UNSUPPORTED(0x887A0004)로 실패하면 create는 성공해도 grab이 영원히
    None/예외다 — 그 '죽은' 카메라를 걸러낸다."""
    for _ in range(_PROBE_TRIES):
        try:
            if camera.grab() is not None:
                return True
        except Exception:  # noqa: BLE001 — 복제 실패 카메라는 grab에서 터짐 → 탈락
            return False
        time.sleep(_PROBE_GAP)
    return False


def _create_working_camera():
    """실제로 캡처되는 dxcam 카메라를 만든다. 기본(주 출력)을 먼저 시도하고, 안 되면
    GPU/출력 조합을 순회한다. 하이브리드 GPU 노트북은 화면을 그리는 GPU가 dxcam이
    기본으로 고른 GPU와 달라 기본 생성이 실패/무효가 되기 때문. 성공한 조합을 로그에
    남긴다. 전부 실패하면 None."""
    import dxcam

    attempts: list[tuple[int | None, int | None]] = [(None, None)]
    attempts += [
        (d, o) for d in range(_PROBE_DEVICES) for o in range(_PROBE_OUTPUTS)
    ]
    for dev, out in attempts:
        try:
            cam = (
                dxcam.create(output_color="BGR")
                if dev is None
                else dxcam.create(device_idx=dev, output_idx=out, output_color="BGR")
            )
        except Exception as exc:  # noqa: BLE001 — 없는 조합 등 → 다음 조합
            _log.debug("dxcam.create(device=%s,output=%s) 예외: %s", dev, out, exc)
            continue
        if cam is None:
            continue
        if _grab_works(cam):
            _log.info("dxcam 카메라 선택: device=%s output=%s", dev, out)
            return cam
        # 생성은 됐지만 캡처 안 됨(복제 실패) → 해제하고 다음 조합
        try:
            cam.release()
        except Exception:  # noqa: BLE001, S110 — 해제 실패는 무시
            pass
    return None


class _SharedLiveCamera:
    _instance: _SharedLiveCamera | None = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        import dxcam  # Windows 전용 (지연 import)

        self._frame_lock = threading.Lock()
        self._last_frame: np.ndarray | None = None
        self._last_ts = 0.0
        self._refs = 0
        self._mss = None  # dxcam 전부 실패 시 폴백(GDI BitBlt). None이면 dxcam 사용 중.
        self._mss_monitor: dict | None = None
        self._moved_at: float | None = None  # 마지막 새 프레임 뒤, 다른 캡처에서 화면이 처음 바뀐 시각
        self._moved_last = 0.0  # …마지막으로 바뀐 시각
        self._empty_since: float | None = None  # 마지막 새 프레임 뒤, 계속 찍었는데 처음 빈손이었던 시각
        self._error_since: float | None = None  # 마지막 새 프레임 뒤 처음 예외가 난 시각
        self._error_last = self._error_logged = float("-inf")
        self._rebuilding = False
        self._next_rebuild = 0.0
        self._recover = False  # 멈춤 복구에 실패해 dxcam 없이 도는 중 — REBUILD_EVERY마다 다시 시도

        t = time.perf_counter()
        self._camera = _create_working_camera()
        _log.info("dxcam 카메라 준비 %.0fms", (time.perf_counter() - t) * 1000)
        if self._camera is not None:
            return
        # 어떤 GPU/출력 조합으로도 dxcam이 안 됨(하이브리드 GPU에서 Desktop Duplication
        # 미지원 DXGI_ERROR_UNSUPPORTED 등). 여기서 그냥 에러를 내면 노트북 사용자는
        # 라이브 캡처 자체를 못 쓴다 → mss(GDI BitBlt)로 폴백한다. Desktop Duplication을
        # 쓰지 않아 호환성이 넓다(대신 CPU가 다소 높다). mss도 안 되면 그때 에러.
        try:
            info = dxcam.output_info()
        except Exception as exc:  # noqa: BLE001 — 진단 로그용
            info = f"(output_info 실패: {exc})"
        _log.warning(
            "dxcam 라이브 캡처 실패(모든 GPU/출력 조합). 출력 목록:\n%s", info
        )
        if self._init_mss_fallback():
            return
        _log.error("mss 폴백도 실패 → 라이브 캡처 불가")
        raise RuntimeError(
            "라이브 캡처 카메라를 만들 수 없습니다(dxcam·mss 모두 실패). "
            "게임을 '테두리 없는 창(전체 창)' 모드로 두거나, 그래픽 드라이버/"
            "모니터 설정을 확인하세요."
        )

    def _init_mss_fallback(self) -> bool:
        """dxcam이 전부 실패했을 때 mss(GDI BitBlt)로 전체화면 캡처를 준비한다.
        Desktop Duplication을 쓰지 않아 하이브리드 GPU 노트북에서도 동작한다.
        한 번 실제로 grab 해 검증하고, 성공하면 True(이후 full_frame이 mss 사용).
        mss 미설치/헤드리스 등으로 안 되면 False."""
        try:
            import mss
        except Exception as exc:  # noqa: BLE001 — mss 미설치 등
            _log.error("mss import 실패: %s", exc)
            return False
        try:
            sct = mss.mss()
            # monitors[1]=주 모니터(원점 0,0 기준 — dxcam 기본 출력과 좌표계가 같다).
            # 영역 좌표는 주 모니터 좌상단 기준이라 여기 맞춘다.
            mons = sct.monitors
            mon = mons[1] if len(mons) > 1 else mons[0]
            sct.grab(mon)  # 실제 동작 검증(복제 API를 안 써 여기선 보통 성공)
        except Exception as exc:  # noqa: BLE001 — 캡처 불가(헤드리스 등)
            _log.error("mss 캡처 검증 실패: %s", exc)
            return False
        self._mss = sct
        self._mss_monitor = mon
        _log.warning(
            "dxcam 대신 mss(GDI) 폴백으로 라이브 캡처 (%dx%d). "
            "Desktop Duplication 미지원 환경 호환용 — CPU가 다소 높을 수 있어요.",
            mon["width"],
            mon["height"],
        )
        return True

    def _grab_mss(self) -> np.ndarray | None:
        """mss로 주 모니터 전체를 잡아 BGR(연속 배열)로 돌려준다. dxcam grab과 동일한
        포맷/좌표계라 RegionView·탐지 코드가 그대로 쓴다. (_frame_lock 하에서 호출)"""
        try:
            shot = self._mss.grab(self._mss_monitor)
        except Exception as exc:  # noqa: BLE001 — 일시적 캡처 실패 → 직전 프레임 유지
            _log.warning("mss grab 실패: %s", exc)
            return None
        arr = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(
            shot.height, shot.width, 4
        )
        return np.ascontiguousarray(arr[:, :, :3])  # BGRA → BGR(연속)

    @classmethod
    def acquire(cls) -> _SharedLiveCamera:
        with cls._lock:
            if cls._instance is None:
                cls._instance = _SharedLiveCamera()
            cls._instance._refs += 1
            return cls._instance

    def release(self) -> None:
        camera = None
        sct = None
        with _SharedLiveCamera._lock:
            self._refs -= 1
            if self._refs <= 0:
                camera = self._camera
                sct = self._mss
                self._camera = None
                self._mss = None
                _SharedLiveCamera._instance = None
        # mss(GDI) 해제는 빠르다 — 바로 닫는다.
        if sct is not None:
            try:
                sct.close()
            except Exception:  # noqa: BLE001, S110 — 해제 실패는 무시
                pass
        # dxcam 해제(DXGI)는 느릴 수 있어 데몬 스레드로 → 종료/재시작을 막지 않는다.
        if camera is not None:
            def _rel() -> None:
                t = time.perf_counter()
                camera.release()
                _log.info("dxcam release %.0fms", (time.perf_counter() - t) * 1000)

            threading.Thread(target=_rel, daemon=True).start()

    def full_frame(self) -> np.ndarray | None:
        """전체 프레임. max_age 안에선 캐시 재사용, 새 프레임 없으면 직전 유지."""
        with self._frame_lock:
            now = time.monotonic()
            if now - self._last_ts >= _MAX_AGE:
                if now - self._last_ts > _POLL_BREAK:
                    self._moved_at = self._empty_since = self._error_since = None
                if self._camera is not None:
                    t = time.perf_counter()
                    frame = None
                    try:
                        frame = self._camera.grab()  # 변화 없으면 None
                    except Exception as exc:  # noqa: BLE001 — 빈손으로 세어 같은 복구로
                        self._error_last = now
                        if self._error_since is None:
                            self._error_since = now
                            if now - self._error_logged >= 60:
                                self._error_logged = now
                                _log.warning("dxcam grab 예외: %r", exc)
                    dt = (time.perf_counter() - t) * 1000
                    if dt > 50:  # grab이 오래 걸리면(블로킹 의심) 경고
                        _log.warning("dxcam grab %.0fms (느림)", dt)
                    if frame is not None:
                        self._last_frame = frame
                        self._moved_at = self._empty_since = self._error_since = None
                    elif self._empty_since is None:
                        self._empty_since = now
                elif self._mss is not None:  # dxcam 실패 → mss(GDI) 폴백
                    frame = self._grab_mss()
                    if frame is not None:
                        self._last_frame = frame
                self._last_ts = now
                self._check_stall(now)
            return self._last_frame

    def note_moved(self) -> None:
        """다른 캡처(보스바, mss)에서 화면이 바뀐 것을 봄. 잠금 없이 — 카메라가 막혀도 보스 쪽이 기다리지 않게."""
        self._moved_last = time.monotonic()
        if self._moved_at is None:
            self._moved_at = self._moved_last

    def _check_stall(self, now: float) -> None:
        """멈췄으면 뒤에서 카메라를 다시 만든다(_frame_lock 안에서 부름). 그동안은 직전 화면 그대로."""
        if self._rebuilding or now < self._next_rebuild:
            return
        moved, empty = self._moved_at, self._empty_since
        # 바뀜이 3초에 걸쳐 이어질 때만 — 한 번 바뀌고 만 화면은 이쪽이 먼저 받고 보스 탭이 0.3초 늦게 알아챈 것일 수 있다
        stuck = moved is not None and empty is not None and min(self._moved_last - moved, now - empty) >= STALL_SECONDS
        failing = self._error_since is not None and now - self._error_last <= 1.0 and now - self._error_since >= STALL_SECONDS
        stalled = self._camera is not None and (stuck or failing)
        if not (stalled or self._recover):
            return
        self._rebuilding, self._next_rebuild = True, now + REBUILD_EVERY
        old, self._camera = self._camera, None  # dxcam은 출력마다 하나만 — 놓아야 새로 만들 수 있다
        _run_async(lambda: self._rebuild(old, now - empty if stalled else None))

    def _rebuild(self, old, stalled: float | None) -> None:
        started = time.perf_counter()
        camera = None
        try:
            if old is not None:
                old.release()
        except Exception as exc:  # noqa: BLE001 — 멈춘 카메라는 놓다가도 실패할 수 있다
            _log.debug("멈춘 dxcam release 실패: %s", exc)
        try:
            camera = _create_working_camera()
        except Exception as exc:  # noqa: BLE001 — 다음 차례(10초 뒤)에 다시
            _log.debug("dxcam 다시 만들기 예외: %s", exc)
        with self._frame_lock:
            unused = None
            with _SharedLiveCamera._lock:
                if self._refs <= 0:  # 만드는 사이 추적이 꺼졌다
                    unused, camera = camera, None
                elif camera is not None:
                    self._camera, unused, self._mss = camera, self._mss, None
            closed = self._refs <= 0
            if not closed and camera is None and self._mss is None:
                self._init_mss_fallback()
            self._recover = not closed and camera is None
            self._moved_at = self._empty_since = self._error_since = None
            self._rebuilding = False
        if unused is not None:
            try:
                (unused.release if hasattr(unused, "release") else unused.close)()
            except Exception:  # noqa: BLE001, S110 — 해제 실패는 무시
                pass
        if stalled is not None or camera is not None:  # 실패 뒤 10초마다의 재시도는 성공할 때만 적는다
            result = "성공" if camera is not None else "추적이 꺼짐" if closed else "실패 — mss로 계속" if self._mss is not None else "실패"
            _log.warning("화면 캡처 멈춤%s → 카메라 다시 만들기 %s (%.0fms)", "" if stalled is None else f" {stalled:.1f}초",
                         result, (time.perf_counter() - started) * 1000)


def _run_async(work) -> None:
    threading.Thread(target=work, name="capture-rebuild", daemon=True).start()


def note_screen_moved() -> None:
    """게임 화면이 바뀐 것을 공유 카메라 밖의 캡처가 봤다(보스 탭, 0.3초마다). 쓰는 카메라가 없으면 아무 일 없음."""
    camera = _SharedLiveCamera._instance
    if camera is not None:
        camera.note_moved()


class RegionView(FrameSource):
    """공유 카메라의 전체 프레임에서 지정 영역만 잘라 돌려준다."""

    def __init__(self, region: Region, shift=None, margin=None) -> None:
        self._region = region
        self._margin = margin  # () -> px: 위아래로 더 찍을 여유(없으면 0). 화면 밖은 검정으로 채워 자리가 밀리지 않게
        self._shift = shift  # () -> px: 지금 세로로 옮겨 찍을 만큼(없으면 그대로)
        self._camera = _SharedLiveCamera.acquire()

    def grab(self) -> np.ndarray | None:
        frame = self._camera.full_frame()
        if frame is None:
            return None
        left, top, right, bottom = self._region.ltrb
        move = 0 if self._shift is None else self._shift()
        top, bottom = top + move, bottom + move
        h, w = frame.shape[:2]
        margin = 0 if self._margin is None else self._margin()
        if margin:
            top, bottom, left, right = top - margin, bottom + margin, max(0, left), min(w, right)
            if right <= left or bottom <= 0 or top >= h:
                return None
            crop = frame[max(0, top):min(h, bottom), left:right]
            if top >= 0 and bottom <= h:
                return crop
            return cv2.copyMakeBorder(crop, max(0, -top), max(0, bottom - h), 0, 0, cv2.BORDER_CONSTANT)
        # 화면 경계로 클램프(영역이 화면 밖으로 조금 나가도 안전)
        left, top = max(0, left), max(0, top)
        right, bottom = min(w, right), min(h, bottom)
        if right <= left or bottom <= top:
            return None
        return frame[top:bottom, left:right]

    def close(self) -> None:
        if self._camera is not None:
            self._camera.release()
            self._camera = None
