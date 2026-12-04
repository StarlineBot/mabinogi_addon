"""자동 업데이트 (기획: 공개 저장소의 version.json 확인 → exe 전면 교체).

배포본(onefile exe)은 통째로 교체한다(델타 아님). 실행 중인 exe는 Windows에서
'삭제/덮어쓰기'는 막혀도 '이름 변경(rename)'은 허용되므로, 아래 **B안(이름 트릭)**을
쓴다:

1. 현재 exe 를 ``<exe>.old`` 로 rename (실행 중이어도 가능)
2. 내려받은 새 exe 를 원래 이름으로 옮김
3. 새 exe 재실행 후 현재 프로세스 종료
4. 다음 실행 때 ``.old`` 정리(cleanup_old)

- 확인 주소: 공개 저장소 main 의 version.json (raw).
- 공개 호스팅이라 앱에 토큰이 필요 없다(다운로드도 공개 URL).
- 개발(uv, __version__=="0.0.0")에선 동작하지 않는다(can_update=False).

Windows 전용 동작이지만, 네트워크 확인(check_latest)은 OS 무관하게 돈다.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sys
import urllib.request
from pathlib import Path

from .. import paths
from ..version import __version__

_log = logging.getLogger("mabinogi_addon.updater")

# 공개 저장소 main 의 version.json (저장소를 바꾸면 여기만 고치면 된다).
VERSION_URL = (
    "https://raw.githubusercontent.com/"
    "StarlineBot/mabinogi_addon-releases/main/version.json"
)
_UA = {"User-Agent": "mabinogi-addon-updater"}

_ssl_ctx = None


def _ssl_context():
    """certifi의 CA 번들로 SSL 컨텍스트를 만든다(한 번 만들어 재사용).

    왜: 일부 PC는 Windows 신뢰 저장소에 깃허브 인증서의 발급자(중간 CA)가 없어
    기본 검증이 CERTIFICATE_VERIFY_FAILED로 터진다(업데이트 다운로드 실패). 앱이
    함께 담은 certifi 번들을 쓰면 머신 저장소 상태와 무관하게 검증된다. certifi가
    없으면 None(기본 컨텍스트)으로 폴백한다.
    """
    global _ssl_ctx
    if _ssl_ctx is None:
        try:
            import ssl

            import certifi

            _ssl_ctx = ssl.create_default_context(cafile=certifi.where())
        except Exception:  # noqa: BLE001 — certifi 없거나 실패 시 기본 컨텍스트
            _ssl_ctx = False  # None과 구분(재시도 안 하게): urlopen엔 None으로 넘김
    return _ssl_ctx or None


def can_update() -> bool:
    """배포본(exe)이고 버전이 실제 릴리스 버전일 때만 업데이트를 시도한다."""
    return paths.is_frozen() and __version__ != "0.0.0"


# 설정 초기화·가져오기·서버 설정 불러오기 뒤 자기 자신을 다시 켤 때 새 프로세스에 넘기는 표시(0.46.0).
# 이 표시가 있으면 새 프로세스는 옛 프로세스가 끝날 때까지 단일 인스턴스 자리를 잠깐 기다리고,
# '트레이로 시작'이어도 창을 보여준다.
RESTART_ARG = "--restart"


def can_relaunch_self() -> bool:
    """자기 자신 다시 실행이 되는 실행인지(배포본 exe만 — 개발 실행은 안내 문구로 대신)."""
    return paths.is_frozen()


def relaunch_self() -> None:
    """지금 exe를 다시 켜기 표시와 함께 띄운다(업데이트 재실행과 같은 길: _MEI 상속 끊기·관리자 권한 이어받기)."""
    _relaunch(Path(sys.executable), args=(RESTART_ARG,))


def _parse(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def is_newer(latest: str, current: str) -> bool:
    return _parse(latest) > _parse(current)


def check_latest() -> dict | None:
    """version.json 을 읽어 현재보다 새 버전이면 그 정보(dict)를, 아니면 None.

    네트워크·파싱 오류는 전부 조용히 None(업데이트는 부가 기능이라 앱 실행을 막지 않음).
    """
    try:
        # 캐시 무효화: raw.githubusercontent는 CDN(Fastly)이 엣지별로 ~5분 캐시해,
        # 릴리스 직후엔 지역에 따라 옛 version.json이 돌아온다(실행 중/시작 시 감지 지연).
        # 매번 다른 쿼리(?t=epoch) + no-cache 헤더로 엣지 캐시를 건너뛰고 원본을 받는다.
        import time

        bust = f"{VERSION_URL}?t={int(time.time())}"
        headers = {**_UA, "Cache-Control": "no-cache", "Pragma": "no-cache"}
        req = urllib.request.Request(bust, headers=headers)
        with urllib.request.urlopen(req, timeout=10, context=_ssl_context()) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        _log.info("업데이트 확인 실패(무시): %r", exc)
        return None
    latest = str(data.get("version", "")).strip()
    if latest and latest == skipped_version():   # 이 PC에서 켜지지 않아 되돌린 버전(0.64.3) — 그다음 버전부터 다시 받음
        _log.info("새 버전 %s는 이전에 깨져 되돌린 버전이라 건너뜀", latest)
        return None
    if latest and is_newer(latest, __version__):
        _log.info("새 버전 발견: %s (현재 %s)", latest, __version__)
        return data
    return None


def just_updated() -> bool:
    """방금 업데이트로 교체돼 실행된 exe인지(``<exe>.old``가 남아 있음 — cleanup_old 전에 본다).

    0.55.8: 단일 인스턴스 가드를 업데이트 확인보다 앞에 두면서, 업데이트 재실행된 새 프로세스는
    옛 프로세스(.old로 실행 중)가 끝날 때까지 자리를 기다려야 한다. 옛 버전(0.55.7 이하)이 새 exe를
    띄울 때는 표시 인자를 넘기지 않으므로, 인자 대신 .old 파일로 판정한다.
    """
    if not paths.is_frozen():
        return False
    try:
        return Path(sys.executable + ".old").exists()
    except OSError:
        return False


def cleanup_old() -> None:
    """교체 후 남은 ``<exe>.old``(이전 정상 버전)와 ``<exe>.bad``(되돌린 깨진 버전)를 지운다.

    0.64.3(사용자 12-02 '실패하면 패치도 못 받는데 순서가 이상'): 새 버전이 '제대로 뜬 뒤'(메인 창 표시 후 CLEANUP_DELAY초)에만
    부른다 — 그 전에 지우면 새 exe가 Qt 초기화에서 죽을 때 되돌릴 exe가 없다(0.64.1 사고)."""
    if not paths.is_frozen():
        return
    for leftover in (Path(sys.executable + ".old"), Path(sys.executable + ".bad")):
        try:
            if leftover.exists():
                leftover.unlink()
                _log.info("이전 버전 정리: %s", leftover.name)
        except OSError as exc:
            _log.info("이전 버전 정리 실패(무시): %r", exc)


CLEANUP_DELAY = 10.0   # 메인 창이 뜬 뒤 이만큼 지나 .old 정리(새 버전이 제대로 떴다고 봄)
DOWNLOAD_PAGE = "https://github.com/StarlineBot/mabinogi_addon-releases/releases/latest"
SKIP_SUFFIX = ".skip"  # 되돌린 깨진 버전 번호를 적어 두는 파일(<exe>.skip) — 그 버전으로는 다시 업데이트하지 않음
# exe 안(_MEIPASS)에 꼭 있어야 할 파일 — packaging/build_windows.REQUIRED_BUNDLE과 같은 목록(테스트로 묶음).
# 0.64.1: 이것들이 빠진 exe는 QApplication에서 qFatal('no Qt platform plugin')로 죽어 업데이트도 못 받음
REQUIRED_RUNTIME = (
    "PySide6/plugins/platforms/qwindows.dll",
    "PySide6/plugins/imageformats/qwebp.dll",
    "PySide6/plugins/styles/qmodernwindowsstyle.dll",
    "PySide6/plugins/tls/qschannelbackend.dll",
    "PySide6/plugins/multimedia/windowsmediaplugin.dll",
    "PySide6/plugins/multimedia/ffmpegmediaplugin.dll",
    "PySide6/Qt6Multimedia.dll",
    "cv2/cv2.pyd",
    "blackbox/ffmpeg.exe",
    "blackbox/mabinogi_blackbox.dll",
    "blackbox/corresponding-source.zip",
)


def missing_runtime(base: Path) -> list[str]:
    """번들 폴더(base = sys._MEIPASS)에 없는 필수 파일."""
    return [name for name in REQUIRED_RUNTIME if not (base / name).is_file()]


def skipped_version() -> str:
    """되돌린 깨진 버전 번호(없으면 "")."""
    if not paths.is_frozen():
        return ""
    try:
        return Path(sys.executable + SKIP_SUFFIX).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def rollback_bad_update(bad_version: str) -> bool:
    """방금 교체된 새 exe가 깨졌을 때 이전 exe(<exe>.old)로 되돌리고 다시 띄운다. 되돌렸으면 True.

    실행 중인 exe는 이름을 바꿀 수 있다(Windows) — 지금 exe → <exe>.bad, <exe>.old → <exe>, 깨진 버전 번호는 <exe>.skip에
    적어 두어(이 기능이 있는 버전부터) 그 버전으로 다시 업데이트하지 않는다. 다시 띄울 땐 RESTART_ARG로 이번 실행의 업데이트
    확인을 건너뛴다(옛 버전도 0.46.0부터 이 인자를 앎 — 같은 실행에서 곧바로 다시 받아 되풀이하지 않음)."""
    if not paths.is_frozen():
        return False
    exe = Path(sys.executable)
    old, bad = Path(str(exe) + ".old"), Path(str(exe) + ".bad")
    if not old.exists():
        return False
    try:
        _safe_unlink(bad)
        os.replace(exe, bad)
        os.replace(old, exe)
    except OSError as exc:
        _log.warning("깨진 업데이트 되돌리기 실패: %r", exc)
        return False
    try:
        Path(str(exe) + SKIP_SUFFIX).write_text(bad_version, encoding="utf-8")
    except OSError:
        pass
    _log.warning("깨진 업데이트(v%s)를 이전 버전으로 되돌림 — 다시 실행", bad_version)
    try:
        _relaunch(exe, args=(RESTART_ARG,))
    except Exception as exc:  # noqa: BLE001 — 되돌리기는 끝났으니 사용자가 다시 켜면 이전 버전이 뜸
        _log.warning("되돌린 뒤 다시 실행 실패: %r", exc)
    return True


def show_broken_install() -> None:
    """Qt 없이(플러그인이 없어 Qt 창을 못 띄움) Windows 메시지 상자로 다시 받기를 안내."""
    text = ("설치 파일이 손상돼 앱을 시작할 수 없어요.\n아래 주소에서 최신 버전을 다시 받아 주세요.\n\n" + DOWNLOAD_PAGE)
    if sys.platform != "win32":
        _log.error(text)
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "섯다라인 애드온", 0x10)   # MB_ICONERROR
    except Exception:  # noqa: BLE001
        _log.error(text)


def runtime_ok(version: str) -> bool:
    """QApplication 전에 자기 점검(배포본만). 필수 파일이 없으면 이전 버전으로 되돌리거나(방금 업데이트) 다시 받기를 안내하고 False."""
    if not paths.is_frozen():
        return True
    missing = missing_runtime(Path(getattr(sys, "_MEIPASS", "")))
    if not missing:
        return True
    _log.error("설치 파일 손상 — 빠진 파일: %s", missing)
    if just_updated() and rollback_bad_update(version):
        return False
    show_broken_install()
    return False


def _enough_disk(need_bytes: int, where: Path) -> bool:
    try:
        free = shutil.disk_usage(where).free
    except OSError:
        return True  # 확인 실패 시엔 막지 않는다(다운로드 중 오류로 처리)
    return free > need_bytes


def download(info: dict, progress_cb=None) -> Path:
    """새 exe 를 ``<exe>.new`` 로 받고 sha256 검증 후 경로 반환.

    progress_cb(pct:int) 가 있으면 0~100 진행률 콜백. 실패 시 예외.
    """
    exe = Path(sys.executable)
    dest = Path(str(exe) + ".new")
    url = info["url"]
    want = str(info.get("sha256", "")).lower()
    size = int(info.get("size") or 0)

    # 교체는 현재 exe 옆에 새 파일을 만들었다가 rename 하므로, 같은 볼륨에 여유가
    # 필요하다. 새 exe(size) + 잠깐 .old 가 공존하므로 넉넉히 2배로 본다.
    if size and not _enough_disk(size * 2, exe.parent):
        raise OSError("디스크 여유 공간이 부족합니다(약 "
                      f"{size * 2 // (1024 * 1024)}MB 필요).")

    sha = hashlib.sha256()
    req = urllib.request.Request(url, headers=_UA)
    try:
        with urllib.request.urlopen(
            req, timeout=30, context=_ssl_context()
        ) as r, open(dest, "wb") as f:
            total = int(r.headers.get("Content-Length") or size or 0)
            got = 0
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                sha.update(chunk)
                got += len(chunk)
                if total and progress_cb:
                    progress_cb(min(100, int(got * 100 / total)))
    except Exception:
        _safe_unlink(dest)
        raise

    if want and sha.hexdigest().lower() != want:
        _safe_unlink(dest)
        raise ValueError("내려받은 파일 검증(sha256) 실패 — 다시 시도해 주세요.")
    return dest


class RelaunchError(OSError):
    """교체는 끝났지만 새 exe를 띄우지 못했다(관리자 승인 거부 등). 사용자가 앱을 다시 실행해야 한다."""


def apply_update(new_path: Path) -> None:
    """B안(이름 트릭)으로 교체하고 새 exe 를 재실행한다. 호출 측은 곧 앱을 종료.

    이 함수가 성공해 돌아오면 디스크의 exe 는 이미 새 버전이고, 새 프로세스가 떠 있다.
    """
    import subprocess

    exe = Path(sys.executable)
    old = Path(str(exe) + ".old")

    _safe_unlink(old)  # 이전 .old 잔재 제거(있어도 rename이 덮지만 안전하게)
    os.replace(exe, old)  # 실행 중 exe 를 .old 로 rename (Windows 허용)
    try:
        os.replace(new_path, exe)  # 새 exe 를 원래 이름으로
    except OSError:
        os.replace(old, exe)  # 롤백: 원래 exe 복구
        raise

    try:
        _relaunch(exe)
    except Exception as exc:  # noqa: BLE001 — 설치는 끝났으니 다시 실행 안내로 바꾼다
        raise RelaunchError(f"새 버전을 자동으로 시작하지 못했어요({exc}).") from exc


def _relaunch(exe: Path, args: tuple[str, ...] = ()) -> None:
    """새 exe를 띄운다. 새 exe는 관리자 권한 필요(requireAdministrator)라, 일반 권한 부모의
    CreateProcess(Popen)는 ERROR_ELEVATION_REQUIRED(740)로 실패한다(0.11.3 실측: 업데이트 후
    재실행 안 됨 — 0.11.2 이하 일반 권한으로 실행 중이던 앱이 업데이트한 경우). 관리자가 아니거나
    740이면 ShellExecuteEx(runas)로 UAC 승인을 받아 띄운다. 관리자면 그대로 권한을 이어받는다."""
    import subprocess

    # 0.55.8: 새 프로세스가 단일 인스턴스 자리를 바로 잡게 먼저 비운다(호출 측은 곧 종료한다).
    from .single_instance import release_held

    release_held()
    if sys.platform == "win32" and not _is_admin():
        _launch_elevated(exe, *([args] if args else []))
        return
    creationflags = 0x00000008 if sys.platform == "win32" else 0  # DETACHED_PROCESS
    try:
        subprocess.Popen(  # 고정 경로(자기 자신), 사용자 입력 없음
            [str(exe), *args],
            close_fds=True,
            creationflags=creationflags,
            env=_relaunch_env(),
        )
    except OSError as exc:
        if getattr(exc, "winerror", None) != 740:
            raise
        _launch_elevated(exe, *([args] if args else []))


def _is_admin() -> bool:
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001 — 판정 불가면 승격 경로로(안전한 쪽)
        return False


def _launch_elevated(exe: Path, args: tuple[str, ...] = ()) -> None:
    """ShellExecuteEx(runas). 환경을 따로 넘길 수 없어, 자식이 옛 _MEI 폴더를 재사용하지 않도록
    현재 프로세스 환경에서 PyInstaller 내부 변수를 먼저 지운다(이 프로세스는 곧 종료한다)."""
    import ctypes
    from ctypes import wintypes as W

    for key in list(os.environ):
        if key == "_MEIPASS2" or key.startswith("_PYI"):
            os.environ.pop(key, None)

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [("cbSize", W.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", W.HWND),
                    ("lpVerb", W.LPCWSTR), ("lpFile", W.LPCWSTR), ("lpParameters", W.LPCWSTR),
                    ("lpDirectory", W.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", W.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", W.LPCWSTR), ("hkeyClass", W.HKEY),
                    ("dwHotKey", W.DWORD), ("hIconOrMonitor", W.HANDLE), ("hProcess", W.HANDLE)]

    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000100  # SEE_MASK_NOASYNC: 반환 전에 실행 요청을 끝낸다(곧 종료하므로)
    info.lpVerb = "runas"
    info.lpFile = str(exe)
    info.lpParameters = " ".join(args) or None
    info.lpDirectory = str(exe.parent)
    info.nShow = 1  # SW_SHOWNORMAL
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
    shell.ShellExecuteExW.restype = W.BOOL
    # ShellExecuteEx는 셸 확장을 쓸 수 있어 호출 스레드에 COM(STA) 초기화를 권장한다(작업 스레드에서 호출됨).
    ole = ctypes.WinDLL("ole32")
    initialized = ole.CoInitializeEx(None, 0x2 | 0x4) in (0, 1)  # APARTMENTTHREADED|DISABLE_OLE1DDE, S_OK/S_FALSE
    try:
        if not shell.ShellExecuteExW(ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())  # 1223 = 사용자가 UAC 승인을 취소
    finally:
        if initialized:
            ole.CoUninitialize()


def _relaunch_env() -> dict[str, str]:
    """자식(새 exe)이 '부모의 _MEI 추출 폴더'를 재사용하지 않도록 PyInstaller 내부
    환경변수를 제거한 환경을 만든다.

    onefile 부트로더는 _MEIPASS2(구버전)·_PYI_*(신버전) 환경변수로 '이미 풀었음(=재실행
    자식)'을 판단한다. 업데이트가 새 exe를 Popen으로 띄울 때 이 값이 그대로 상속되면,
    새 프로세스가 자기 에셋을 새로 풀지 않고 '종료 예정인 옛 프로세스의 _MEI'를 가리킨다.
    옛 프로세스가 그 폴더를 지우면 → 번들 아이콘·템플릿이 사라지고('아이콘 없어짐'),
    'Failed to remove temporary directory' 경고가 뜬다. 그래서 상속을 끊는다.
    """
    env = os.environ.copy()
    for key in list(env):
        if key == "_MEIPASS2" or key.startswith("_PYI"):
            env.pop(key, None)
    return env


def _safe_unlink(p: Path) -> None:
    try:
        p.unlink(missing_ok=True)
    except OSError:
        pass
