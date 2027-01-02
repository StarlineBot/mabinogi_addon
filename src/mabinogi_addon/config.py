"""설정·비밀 로더.

- 넥슨 API 키: `.env`(개발) 또는 `config.local.json`(배포판 설정 입력)에서 읽는다.
  둘 다 git에 커밋되지 않는다.
- 파티 키워드·제외 목록: `config.local.json`에 저장(없으면 기본값).
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import paths

# src/mabinogi_addon/config.py → 프로젝트 루트
PROJECT_ROOT = paths.project_root()
ENV_PATH = PROJECT_ROOT / ".env"
# 설정 파일: 개발=repo 루트(기존 유지), exe=사용자 데이터 폴더(paths.config_path).
LOCAL_CONFIG_PATH = paths.config_path()

# 앱 식별 정보(창 제목·트레이·제작자 표기)
APP_NAME = "섯다라인 마비노기 애드온"
CREATOR_NAME = "HP Starline"


def _load_env() -> None:
    """`.env`를 환경변수로 로드. python-dotenv 있으면 사용, 없으면 간단 파싱."""
    try:
        from dotenv import load_dotenv

        load_dotenv(ENV_PATH)
    except ImportError:
        if ENV_PATH.exists():
            for raw in ENV_PATH.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())


def _read_local_config_document(path: Path) -> dict | None:
    # 본 파일이 깨졌으면(.bak) 백업으로 복구 시도 → 전원차단 등으로 손상돼도 설정 보존.
    for p in (path, path.with_name(path.name + ".bak")):
        try:
            text = p.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        if not text.strip():
            continue  # 빈 파일(쓰다 중단) → 다음 후보로
        try:
            data = json.loads(text)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return None


def _read_local_config(path: Path = LOCAL_CONFIG_PATH) -> dict:
    data = _read_local_config_document(path)
    return data if data is not None else {}


# 설정 파일 잠금(0.48.0, 0.46.0부터 있던 거짓 '설정 불러올까요?' — QA 997c8a7): 화면 스레드와 동기화 작업 스레드가
# 같은 파일을 읽고-고치고-쓴다. 쓰기(임시 파일 config.json.tmp 포함)는 늘 이 잠금 안에서 하고, 작업 스레드가 고치는 칸
# (동기화 기록)은 '주인 값'으로 기억해 다른 쪽이 옛 내용을 통째로 써도 되돌아가지 않게 한다.
import threading as _threading
from contextlib import contextmanager as _contextmanager

_CONFIG_LOCK = _threading.RLock()
_OWNED: dict[tuple[str, str], object] = {}  # (파일, 최상위 키) → 그 칸의 주인이 마지막으로 쓴 값(None = 지움)


@_contextmanager
def editing(path: Path = LOCAL_CONFIG_PATH):
    """읽고-고치고-쓰기를 한 잠금 안에서: `with config.editing() as data: data[...] = ...`."""
    with _CONFIG_LOCK:
        data = _read_local_config(path)
        yield data
        _write_local_config(data, path)


def write_owned_section(key: str, value, path: Path = LOCAL_CONFIG_PATH) -> None:
    """작업 스레드가 주인인 최상위 칸(동기화 기록)을 쓴다. 이후 다른 쓰기가 옛 값을 담아 와도 이 값을 지킨다."""
    import copy
    with _CONFIG_LOCK:
        _OWNED[(str(path), key)] = copy.deepcopy(value)
        data = _read_local_config(path)
        if value is None:
            data.pop(key, None)
        else:
            data[key] = copy.deepcopy(value)
        _write_local_config(data, path)


def forget_owned() -> None:
    """설정을 통째로 바꿀 때(초기화 등) 주인 값도 잊는다 — 지운 기록이 되살아나지 않게."""
    with _CONFIG_LOCK:
        _OWNED.clear()


def _write_local_config(data: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    """원자적 저장: 임시 파일에 쓰고 flush+fsync 후 os.replace로 교체한다. 쓰는
    도중 전원이 끊겨도 본 파일은 '이전 정상본' 아니면 '새 완본'이라 절대 깨지지
    않는다(빈 파일로 초기화되던 문제 방지). 교체 직전 직전본을 .bak로 보존한다."""
    with _CONFIG_LOCK:
        _write_local_config_locked(data, path)


def _write_local_config_locked(data: dict, path: Path) -> None:
    owned = {key: value for (p, key), value in _OWNED.items() if p == str(path)}
    if owned:
        import copy
        data = dict(data)
        for key, value in owned.items():  # 옛 읽기로 만든 내용이 동기화 기록을 되돌리지 않게
            if value is None:
                data.pop(key, None)
            elif data.get(key) != value:
                data[key] = copy.deepcopy(value)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    if path.exists():
        try:
            # Never replace a good recovery copy with the corrupt primary being repaired.
            if isinstance(json.loads(path.read_text(encoding="utf-8")), dict):
                backup_tmp = path.with_name(path.name + ".bak.tmp")
                shutil.copyfile(path, backup_tmp)
                os.replace(backup_tmp, path.with_name(path.name + ".bak"))
        except (OSError, ValueError):  # 백업 실패해도 본 저장은 진행
            pass
    os.replace(tmp, path)  # 원자적 교체
    for listener in list(_WRITE_LISTENERS):  # 설정 동기화: 바뀌면 30초 모아 올리기(cloud_sync_controller)
        try:
            listener(path)
        except Exception:  # noqa: BLE001 — 알림 실패가 저장을 막지 않게
            pass


_WRITE_LISTENERS: list = []


def add_write_listener(fn) -> None:
    """fn(path) — 설정 파일을 쓸 때마다(어느 스레드에서든). 가볍게: 화면 쪽으로 신호만 보낼 것."""
    if fn not in _WRITE_LISTENERS:
        _WRITE_LISTENERS.append(fn)


def remove_write_listener(fn) -> None:
    if fn in _WRITE_LISTENERS:
        _WRITE_LISTENERS.remove(fn)


# 내보내기에서 제외할 비밀값(공유·이동 시 유출 방지). 가져올 때도 덮어쓰지 않음.
_SECRET_KEYS = ("nexonApiKey", "inquiryWebhookUrl", "configWebhookUrl")


# 이 PC의 장치에 묶인 값(다른 PC로 옮기면 뜻이 달라짐). 내보내기에서 빼고 가져올 때도 덮어쓰지 않는다.
_MACHINE_KEYS = ("optimizationSelection",)

# 이 PC의 계정·설치 값(0.46.0, QA 866817b): 로그인 토큰·예전 로그인 기록·동기화 기록·설치 ID.
# 내보내기(파일·DM 백업)에서 빼고, 가져오기 때는 이 PC 값을 그대로 둔다(없으면 넣지도 지우지도 않음) —
# 묶음에 든 토큰으로 다른 PC가 로그인되거나, 이 PC 로그인이 바뀌지 않게.
_ACCOUNT_KEYS = ("discordAccount", "discordUser", "settingsSync", "installId")
_LOCAL_ONLY_KEYS = _SECRET_KEYS + _MACHINE_KEYS + _ACCOUNT_KEYS


def config_json_for_export(path: Path = LOCAL_CONFIG_PATH) -> str:
    """내보낼 설정 JSON 문자열(비밀값·장치 고유 값 제외). 파일 저장·디스코드 전송 공용."""
    data = {k: v for k, v in _read_local_config(path).items() if k not in _LOCAL_ONLY_KEYS}
    return json.dumps(data, ensure_ascii=False, indent=2)


def _merge_config_text(text: str, path: Path) -> None:
    """설정 JSON 문자열을 병합(비밀값은 기존 유지). 형식 오류면 ValueError."""
    incoming = json.loads(text)
    if not isinstance(incoming, dict):
        raise ValueError("설정 파일 형식이 올바르지 않습니다")  # noqa: TRY004
    data = _read_local_config(path)
    local_exe = (data.get("general") or {}).get("gameExe") if isinstance(data.get("general"), dict) else None
    local_usage = {k: data[k] for k in ("featureUsage",) if k in data}
    for key, value in incoming.items():
        if key not in _LOCAL_ONLY_KEYS:
            data[key] = value
    from .feature_usage import keep_local
    keep_local(data, local_usage)  # 사용 기능 날짜(명세 3.4.2)는 이 PC 값 유지 — 다른 PC 기록으로 덮지 않음
    # 0.48.0: 들어온 게임창 등록이 게임이 아닌 이름(앱 자신·브라우저 등)이면 이 PC 값 유지(동기화 받기와 같은 규칙)
    general = data.get("general")
    if isinstance(general, dict) and isinstance(incoming.get("general"), dict) and "gameExe" in incoming["general"]:
        from .system.window_watcher import is_acceptable_game_exe
        got = incoming["general"]["gameExe"]
        if not (isinstance(got, str) and is_acceptable_game_exe(got)):
            general = dict(general)
            if local_exe is not None:
                general["gameExe"] = local_exe
            else:
                general.pop("gameExe", None)
            data["general"] = general
    _write_local_config(data, path)


def import_config(src: Path, path: Path = LOCAL_CONFIG_PATH) -> None:
    """단일 JSON 파일에서 설정을 가져와 병합(레거시). 비밀값은 기존 것 유지."""
    _merge_config_text(Path(src).read_text(encoding="utf-8"), path)


# ---- 전체 백업(zip): 설정 + 사용자 자산(커스텀 버프·디버프 아이콘 등) ----
# 설정 JSON만으론 부족하다. 버프 목록·순서·고정은 '아이콘 파일'(카탈로그)이 있어야
# 복원되는데, 그 파일들은 사용자 데이터 폴더에 있고 config.local.json엔 없다.
# 그래서 다른 PC(특히 exe)로 옮길 땐 설정 + 자산 파일을 zip 하나로 묶는다.
_BUNDLE_CONFIG_NAME = "config.json"
_BUNDLE_USERDATA_PREFIX = "userdata/"


# Explicit restoration assets. Diagnostic captures, logs, local settings copies and
# future recordings are deliberately outside this list; do not walk the data root.
_BUNDLE_ASSET_DIRS = ('buff/icon', 'buff/image', 'debuff/icon')


@dataclass(frozen=True)
class BundleLimits:
    max_files: int = 4096
    max_config_bytes: int = 1024 * 1024
    max_source_bytes: int = 64 * 1024 * 1024
    max_zip_bytes: int = 64 * 1024 * 1024
    max_seconds: float = 30.0


class BundleCancelled(RuntimeError):
    pass


class _BundleBudget:
    def __init__(self, limits, cancelled):
        import time
        self.limits, self.cancelled = limits, cancelled
        self.deadline = time.monotonic() + limits.max_seconds

    def check(self):
        import time
        if self.cancelled and self.cancelled(): raise BundleCancelled('설정 내보내기를 취소했어요.')
        if time.monotonic() > self.deadline: raise ValueError('설정 백업 준비 시간 한도를 넘었어요.')


def _is_link(path):
    import stat
    st = path.lstat()
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, 'st_file_attributes', 0) & 0x400)


def _iter_user_files(user_dir: Path, config_name: str, *, budget=None):
    """Only direct PNG catalog assets; never follow symlinks or Windows reparse points."""
    import stat
    budget = budget or _BundleBudget(BundleLimits(), None)
    if not user_dir.exists(): return
    if _is_link(user_dir): raise ValueError('연결된 사용자 폴더는 백업하지 않아요.')
    visited = 0
    for rel in _BUNDLE_ASSET_DIRS:
        directory = user_dir
        for part in rel.split('/'):
            budget.check()
            directory = directory / part
            try:
                if _is_link(directory): raise ValueError('연결된 자산 폴더는 백업하지 않아요.')
            except FileNotFoundError:
                break
        else:
            with os.scandir(directory) as entries:
                for entry in entries:
                    budget.check()
                    visited += 1
                    if visited > budget.limits.max_files * 2:
                        raise ValueError('설정 자산 폴더의 항목 수 한도를 넘었어요.')
                    if not entry.name.endswith('.png'): continue
                    path = Path(entry.path)
                    st = path.lstat()
                    if _is_link(path) or st.st_nlink > 1:
                        raise ValueError('연결된 자산 파일은 백업하지 않아요.')
                    if stat.S_ISREG(st.st_mode): yield path


class _BundleSink:
    def __init__(self, raw, budget): self.raw, self.budget = raw, budget
    def write(self, data):
        self.budget.check()
        if self.raw.tell() + len(data) > self.budget.limits.max_zip_bytes:
            raise ValueError('설정 ZIP 크기 한도를 넘었어요.')
        return self.raw.write(data)
    def __getattr__(self, name): return getattr(self.raw, name)


def _write_bundle(raw, path, user_dir, limits, cancelled, transform=None, extra=None):
    import stat
    import zipfile
    budget = _BundleBudget(limits, cancelled)
    budget.check()
    # Atomic settings writes make this a coherent document. No settings are read on UI.
    for candidate in (path, path.with_name(path.name + '.bak')):
        if candidate.exists() and candidate.stat().st_size > min(limits.max_config_bytes,limits.max_source_bytes):
            raise ValueError('설정 원본 크기 한도를 넘었어요.')
    document = config_json_for_export(path)
    if transform is not None:  # 서버 동기화: PC마다 다른 값 빼기(cloud_sync.strip_for_sync)
        document = json.dumps(transform(json.loads(document)), ensure_ascii=False, indent=2)
    document = document.encode('utf-8')
    files = []
    total = len(document)
    for asset in _iter_user_files(user_dir, path.name, budget=budget):
        budget.check()
        st = asset.lstat()
        total += st.st_size
        if len(files) >= limits.max_files or total > limits.max_source_bytes:
            raise ValueError('설정 자산의 개수·원본 크기 한도를 넘었어요.')
        files.append((asset, st))
    if total > limits.max_source_bytes: raise ValueError('설정 원본 크기 한도를 넘었어요.')
    sink = _BundleSink(raw, budget)
    with zipfile.ZipFile(sink, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(_BUNDLE_CONFIG_NAME, document)
        for name, text in (extra or {}).items():  # 동기화 정보(sync.json) — import_bundle은 모르는 이름을 무시
            archive.writestr(name, text)
        for asset, before in files:
            budget.check()
            flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
            with os.fdopen(os.open(asset, flags), 'rb') as source:
                opened = os.fstat(source.fileno())
                identity = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
                if (not stat.S_ISREG(opened.st_mode) or identity(opened) != identity(before)
                        or opened.st_nlink > 1):
                    raise ValueError('백업 준비 중 자산 파일이 바뀌었어요. 다시 시도해 주세요.')
                name = _BUNDLE_USERDATA_PREFIX + asset.relative_to(user_dir).as_posix()
                read = 0
                with archive.open(name, 'w') as dest:
                    while True:
                        budget.check()
                        chunk = source.read(64 * 1024)
                        if not chunk: break
                        read += len(chunk)
                        if read > before.st_size: raise ValueError('백업 중 자산 크기가 바뀌었어요.')
                        dest.write(chunk)
                if read != before.st_size or identity(os.fstat(source.fileno())) != identity(before):
                    raise ValueError('백업 중 자산 내용이 바뀌었어요.')
    budget.check()


def export_bundle_bytes(path: Path = LOCAL_CONFIG_PATH, user_dir: Path | None = None,
                        *, limits: BundleLimits | None = None, cancelled=None, transform=None, extra=None) -> bytes:
    """Bounded compatibility API; production file/DM exports use disk ZIPs."""
    import tempfile
    user_dir = paths.user_data_dir() if user_dir is None else Path(user_dir)
    limits = limits or BundleLimits()
    with tempfile.SpooledTemporaryFile(max_size=1024*1024) as raw:
        _write_bundle(raw, Path(path), user_dir, limits, cancelled, transform, extra)
        raw.seek(0)
        return raw.read(limits.max_zip_bytes + 1)


def export_bundle(dest: Path, path: Path = LOCAL_CONFIG_PATH, user_dir: Path | None = None,
                  *, limits: BundleLimits | None = None, cancelled=None) -> None:
    """Write a temporary bounded ZIP beside the destination, then atomically replace."""
    import tempfile
    dest, path = Path(dest), Path(path)
    if any(dest.resolve() == path.with_name(path.name + suffix).resolve()
           for suffix in ('','.bak','.tmp','.bak.tmp')):
        raise ValueError('설정 원본이나 복구 파일에 ZIP을 덮어쓰지 않아요.')
    user_dir = paths.user_data_dir() if user_dir is None else Path(user_dir)
    limits = limits or BundleLimits()
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, prefix='.settings-export-',suffix='.tmp',delete=False) as raw:
            temporary = Path(raw.name)
            _write_bundle(raw, path, user_dir, limits, cancelled)
            raw.flush()
            os.fsync(raw.fileno())
        if cancelled and cancelled(): raise BundleCancelled('설정 내보내기를 취소했어요.')
        os.replace(temporary, dest)
    finally:
        if temporary is not None: temporary.unlink(missing_ok=True)


def _safe_extract_path(base: Path, rel: str) -> Path | None:
    """zip 멤버 경로를 base 안으로만 풀도록 검증(zip slip 방지). 벗어나면 None."""
    base = base.resolve()
    target = (base / rel).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return None
    return target


def import_bundle(
    src: Path, path: Path = LOCAL_CONFIG_PATH, user_dir: Path | None = None
) -> None:
    """백업을 가져온다. zip(설정+자산) 또는 단일 JSON(레거시) 모두 수용."""
    import zipfile

    src = Path(src)
    if not zipfile.is_zipfile(src):
        import_config(src, path)  # 레거시 단일 JSON
        return
    if user_dir is None:
        user_dir = paths.user_data_dir()
    with zipfile.ZipFile(src) as z:
        config_text: str | None = None
        for name in z.namelist():
            if name.endswith("/"):
                continue
            if name == _BUNDLE_CONFIG_NAME:
                config_text = z.read(name).decode("utf-8")
            elif name.startswith(_BUNDLE_USERDATA_PREFIX):
                rel = name[len(_BUNDLE_USERDATA_PREFIX):]
                # Legacy ZIPs may contain diagnostics or raw config recovery copies.
                # Restore only the same catalog assets exported by current versions.
                from pathlib import PurePosixPath
                member = PurePosixPath(rel)
                if member.parent.as_posix() not in _BUNDLE_ASSET_DIRS or member.suffix != '.png':
                    continue
                dest = _safe_extract_path(user_dir, rel)
                if dest is None:
                    continue  # 경로 탈출 시도 멤버는 건너뛴다
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(name))
        if config_text is None:
            raise ValueError("백업 파일에 설정(config.json)이 없습니다")
        _merge_config_text(config_text, path)


def reset_config(path: Path = LOCAL_CONFIG_PATH) -> None:
    """모든 사용자 설정을 지운다(비밀값은 유지해 API 키·웹훅은 보존)."""
    with _CONFIG_LOCK:
        forget_owned()  # 초기화는 동기화 기록도 지운다(다음 시작 때 '불러올까요?')
        data = _read_local_config(path)
        kept = {k: v for k, v in data.items() if k in _SECRET_KEYS}
        _write_local_config(kept, path)


def _bundled(name: str) -> str | None:
    """빌드 시 번들된 비밀값(개발 땐 빈 값). 없으면 None."""
    try:
        from . import _bundled as b

        v = getattr(b, name, "")
        return v.strip() if isinstance(v, str) and v.strip() else None
    except Exception:  # noqa: BLE001 — 번들 모듈 없음/깨짐 → 폴백 없음
        return None


def get_nexon_api_key() -> str | None:
    """키 탐색 순서: `.env`/환경변수 → `config.local.json` → 번들(배포 exe)."""
    _load_env()
    key = os.environ.get("NEXON_API_KEY")
    if key and key.strip():
        return key.strip()
    key = _read_local_config().get("nexonApiKey")
    if isinstance(key, str) and key.strip():
        return key.strip()
    return _bundled("NEXON_API_KEY")


def get_inquiry_webhook_url() -> str | None:
    """문의 전송용 Discord 웹훅 URL.

    탐색 순서: `.env`/환경변수(INQUIRY_WEBHOOK_URL) → `config.local.json`의
    inquiryWebhookUrl. 넥슨 API 키와 같은 '앱이 보관하는 비밀' — git에 커밋하지 않고
    배포 때 번들한다.
    """
    _load_env()
    url = os.environ.get("INQUIRY_WEBHOOK_URL")
    if url and url.strip():
        return url.strip()
    url = _read_local_config().get("inquiryWebhookUrl")
    if isinstance(url, str) and url.strip():
        return url.strip()
    return _bundled("INQUIRY_WEBHOOK_URL")


def get_config_webhook_url() -> str | None:
    """설정 백업(디스코드 DM 릴레이)용 웹훅 URL.

    탐색 순서: `.env`/환경변수(CONFIG_WEBHOOK_URL) → `config.local.json`의
    configWebhookUrl → 번들. 봇이 이 채널을 보고 첨부된 설정을 작성자에게 DM한다.
    """
    _load_env()
    url = os.environ.get("CONFIG_WEBHOOK_URL")
    if url and url.strip():
        return url.strip()
    url = _read_local_config().get("configWebhookUrl")
    if isinstance(url, str) and url.strip():
        return url.strip()
    return _bundled("CONFIG_WEBHOOK_URL")


def load_discord_user(path: Path = LOCAL_CONFIG_PATH) -> dict | None:
    """로그인한 Discord 사용자 {id, name, tier} 또는 None(비로그인).

    0.46.0부터 서버가 서명한 토큰(`discordAccount`)으로만 판정한다(계정 관리 명세 3.2) — 서명·만료·마지막 확인 7일.
    예전 `discordUser {id, name}`(서명 없음)은 로그인으로 보지 않는다(파일을 고쳐 로그인·제작자 흉내 차단).
    권한 판정은 이 함수를 직접 부르지 말고 feature_access(current_user·is_logged_in·is_creator)로."""
    from . import account
    return account.user_from_config(_read_local_config(path))


def load_account_token(path: Path = LOCAL_CONFIG_PATH) -> str | None:
    """보관 중인 서버 토큰(서명 확인 전 문자열) — /me·동기화 요청에만 쓴다."""
    from . import account
    return account.token_from_config(_read_local_config(path))


def save_account_token(token: str, path: Path = LOCAL_CONFIG_PATH, *, now: float | None = None) -> None:
    """서명을 확인한 토큰 + 지금을 '마지막 확인'으로 저장(로그인·/me 새 토큰)."""
    from . import account
    _write_local_config(account.store(_read_local_config(path), token, now=now), path)


def clear_discord_user(path: Path = LOCAL_CONFIG_PATH) -> None:
    """로그아웃 — 토큰·예전 로그인 기록을 지운다."""
    from . import account
    _write_local_config(account.forget(_read_local_config(path)), path)


def _clean_word_list(value) -> list[str]:
    """목록이 아니면 버리고, 각 항목은 앞뒤 공백을 떼고 빈 값은 뺀다(중복도 처음 것만).

    0.30.4 QA: 저장값이 [""]·[" "]이면 빈 키워드가 모든 모집글에 걸리고, 목록 대신 문자열("레이드")이면
    글자 하나하나('레','이','드')가 키워드가 되어 키워드가 없는데도 알림이 울렸다(화면엔 빈 칩)."""
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        if not isinstance(item, (str, int, float)) or isinstance(item, bool):
            continue
        word = str(item).strip()
        if word and word not in out:
            out.append(word)
    return out


def load_party_lists() -> tuple[list[str], list[str]]:
    """(keywords, excludeLeaders)를 로컬 설정에서 읽는다(잘못된 저장값은 정리)."""
    data = _read_local_config()
    party = data.get("party", {}) if isinstance(data.get("party"), dict) else {}
    return _clean_word_list(party.get("keywords", [])), _clean_word_list(party.get("excludeLeaders", []))


def load_party_server(path: Path = LOCAL_CONFIG_PATH) -> str:
    """파티모집 현황을 조회할 서버(기본 하프). 알 수 없는 값이면 하프로."""
    from .party.client import DEFAULT_SERVER, SERVERS

    data = _read_local_config(path)
    party = data.get("party", {}) if isinstance(data.get("party"), dict) else {}
    v = party.get("server")
    return v if v in SERVERS else DEFAULT_SERVER


def save_party_server(server: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    from .party.client import DEFAULT_SERVER, SERVERS

    data = _read_local_config(path)
    party = data.get("party")
    if not isinstance(party, dict):
        party = {}
    party["server"] = server if server in SERVERS else DEFAULT_SERVER
    data["party"] = party
    _write_local_config(data, path)


def load_party_alert_sound(path: Path = LOCAL_CONFIG_PATH) -> bool:
    """키워드 알림 효과음 사용 여부(기본 켜짐)."""
    data = _read_local_config(path)
    party = data.get("party", {}) if isinstance(data.get("party"), dict) else {}
    v = party.get("alertSound")
    return bool(v) if isinstance(v, bool) else True


def save_party_alert_sound(on: bool, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    party = data.get("party")
    if not isinstance(party, dict):
        party = {}
    party["alertSound"] = bool(on)
    data["party"] = party
    _write_local_config(data, path)


# 목소리 팩 저장 형식 판. 11-30(사용자 '이안을 차분한 남성, 시엘을 부드러운 남성으로'): 이안 녹음 팩 '부드러운 남성' → '차분한 남성',
# '부드러운 남성'은 시엘 팩이 됨. 판 표시(voice.v)가 없는 예전 값은 이안을 고른 것('부드러운 남성' — 11-25~11-30,
# '차분한 남성' — 11-25 전 TTS 시절)이라 한 번만 '차분한 남성'으로 옮겨 v=2와 함께 저장 — 그 뒤 '부드러운 남성'은 시엘 그대로.
VOICE_VERSION = 2
_VOICE_BEFORE_V2 = {"부드러운 남성": "차분한 남성"}
# 없앤 팩(판과 무관하게 볼 때마다) → 기본 목소리(빈 값)로 한 번 옮겨 저장: 자연스러운 남성(??? 후보, 12-07 폐기 — 폴더가 없어
# 알림이 기본 녹음으로 폴백은 되지만 고른 값이 목록에 없는 팩으로 남지 않게)
_VOICE_RETIRED = frozenset({"자연스러운 남성"})


def load_voice_pack(path: Path = LOCAL_CONFIG_PATH) -> str:
    """알림 목소리 팩 폴더 이름. 빈 문자열이면 기본(녹음본). 예전 판 값이면 옮겨 저장(한 번)."""
    v = _read_local_config(path).get("voice")
    pack = v.get("pack") if isinstance(v, dict) else None
    pack = pack if isinstance(pack, str) else ""
    if pack and not (isinstance(v, dict) and v.get("v") == VOICE_VERSION):
        pack = _VOICE_BEFORE_V2.get(pack, pack)
        try:
            save_voice_pack(pack, path)
        except OSError:
            pass
    if pack in _VOICE_RETIRED:
        pack = ""
        try:
            save_voice_pack(pack, path)
        except OSError:
            pass
    return pack


def save_voice_pack(pack: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    data["voice"] = {"pack": pack or "", "v": VOICE_VERSION}
    _write_local_config(data, path)


# 앱 테마: system(시스템 따름) / light / dark / custom(개인화). 기본값은 다크(앱 디자인 기준 톤).
THEME_NAMES = ("system", "light", "dark", "custom")


def load_theme(path: Path = LOCAL_CONFIG_PATH) -> str:
    v = _read_local_config(path).get("theme")
    return v if v in THEME_NAMES else "dark"


def save_theme(name: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    data["theme"] = name if name in THEME_NAMES else "dark"
    _write_local_config(data, path)


# 테마 개인화 값(테마 개인화 명세 6절): customTheme = {background, accent, content}. 다른 테마로 바꿔도 남긴다.
# 잘못된 값은 기본값(되돌리기 값: 그레이 #202020 · 민트 #00C9A2 · 자동)으로 읽는다.
def load_custom_theme(path: Path = LOCAL_CONFIG_PATH) -> dict:
    from .theme_colors import CONTENT_TONES, DEFAULT, normalize
    raw = _read_local_config(path).get("customTheme")
    raw = raw if isinstance(raw, dict) else {}
    content = raw.get("content")
    return {"background": normalize(raw.get("background"), DEFAULT["background"]),
            "accent": normalize(raw.get("accent"), DEFAULT["accent"]),
            "content": content if content in CONTENT_TONES else DEFAULT["content"]}


def save_custom_theme(values: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    data["customTheme"] = {k: values[k] for k in ("background", "accent", "content")}
    _write_local_config(data, path)


# 토스트 표시 모서리: br=우하단(기본) tr=우상단 bl=좌하단 tl=좌상단
TOAST_CORNERS = ("br", "tr", "bl", "tl")


def load_toast_corner(path: Path = LOCAL_CONFIG_PATH) -> str:
    """토스트 알림이 뜰 화면 모서리(기본 우하단)."""
    sec = _read_local_config(path).get("toast")
    corner = sec.get("corner") if isinstance(sec, dict) else None
    return corner if corner in TOAST_CORNERS else "br"


def save_toast_corner(corner: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    data["toast"] = {"corner": corner if corner in TOAST_CORNERS else "br"}
    _write_local_config(data, path)


def save_party_lists(keywords: list[str], excludes: list[str]) -> None:
    """키워드·제외 목록을 로컬 설정에 저장(다른 설정은 보존)."""
    data = _read_local_config()
    party = data.get("party", {})
    if not isinstance(party, dict):
        party = {}
    party["keywords"] = _clean_word_list(list(keywords))
    party["excludeLeaders"] = _clean_word_list(list(excludes))
    data["party"] = party
    _write_local_config(data)


# ---- 버프별 설정 (기획서 6 buffTracker.buffs) ----


@dataclass
class AlertConfig:
    enabled: bool = False  # 기본: 종료 알림 꺼짐(사용자가 필요한 버프만 켬)
    before_sec: int = 30
    sound: bool = True
    enabled2: bool = False  # 2차 알림(놓침·오독 대비 재알림) 사용 여부
    before_sec2: int = 5  # 2차 알림 기준(만료 N초 전)
    # 사라짐 경고: 추적 중이던 버프가 사라지면 오버레이에 그 자리를 잠깐(3초) 빨간
    # 테두리+X로 표시. 종료 알림(enabled)과 독립 — 소리 없이 시각으로만 알린다.
    warn_gone: bool = False


@dataclass
class BuffSettings:
    """버프 하나의 사용자 설정. 카탈로그(아이콘·이미지)와 별개로 id로 연결된다."""

    id: str
    name: str = ""  # 표시 이름(비우면 id 사용)
    show_duration: bool = False  # 기본: 지속시간 표시 꺼짐(오버레이 표시만 기본 ON)
    hidden: bool = False  # 오버레이에서 숨김(목록엔 남김)
    alert: AlertConfig = field(default_factory=AlertConfig)


def _settings_from_dict(raw: dict) -> BuffSettings:
    alert = raw.get("alert") or {}
    return BuffSettings(
        id=str(raw.get("id", "")),
        name=str(raw.get("name", "")),
        show_duration=bool(raw.get("showDuration", False)),
        hidden=bool(raw.get("hidden", False)),
        alert=AlertConfig(
            enabled=bool(alert.get("enabled", False)),
            before_sec=int(alert.get("beforeSec", 30)),
            sound=bool(alert.get("sound", True)),
            enabled2=bool(alert.get("enabled2", False)),
            before_sec2=int(alert.get("beforeSec2", 5)),
            warn_gone=bool(alert.get("warnGone", False)),
        ),
    )


def _settings_to_dict(s: BuffSettings) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "showDuration": s.show_duration,
        "hidden": s.hidden,
        "alert": {
            "enabled": s.alert.enabled,
            "beforeSec": s.alert.before_sec,
            "sound": s.alert.sound,
            "enabled2": s.alert.enabled2,
            "beforeSec2": s.alert.before_sec2,
            "warnGone": s.alert.warn_gone,
        },
    }


def _load_settings(section: str, key: str, path: Path) -> list[BuffSettings]:
    raw = (_read_local_config(path).get(section) or {}).get(key) or []
    return [_settings_from_dict(b) for b in raw if b.get("id")]


def _save_settings(
    items: list[BuffSettings], section: str, key: str, path: Path
) -> None:
    data = _read_local_config(path)
    sec = data.get(section)
    if not isinstance(sec, dict):
        sec = {}
    sec[key] = [_settings_to_dict(s) for s in items]
    data[section] = sec
    _write_local_config(data, path)


def load_buff_settings(path: Path = LOCAL_CONFIG_PATH) -> list[BuffSettings]:
    """저장된 버프 설정을 순서대로 반환(목록 표시 순서 = 저장 순서)."""
    return _load_settings("buffTracker", "buffs", path)


def save_buff_settings(items: list[BuffSettings], path: Path = LOCAL_CONFIG_PATH) -> None:
    _save_settings(items, "buffTracker", "buffs", path)


def migrate_default_buff_names(path: Path | None = None) -> bool:
    """Rename exact legacy IDs once; preserve the raw document and commit the marker atomically."""
    from .catalog import DEFAULT_BUFF_NAMES

    path = LOCAL_CONFIG_PATH if path is None else path
    data = _read_local_config_document(path)
    if data is None:
        return False  # Do not replace unreadable settings with a marker-only document.
    marker = "defaultBuffNamesKoreanMigrated"
    if data.get(marker) is True:
        return True
    section = data.get("buffTracker")
    buffs = section.get("buffs") if isinstance(section, dict) else None
    if isinstance(buffs, list):
        for item in buffs:
            if not isinstance(item, dict):
                continue
            bid = item.get("id")
            if isinstance(bid, str) and bid in DEFAULT_BUFF_NAMES and item.get("name") == bid:
                item["name"] = DEFAULT_BUFF_NAMES[bid]
    data[marker] = True
    try:
        _write_local_config(data, path)
    except OSError:
        logging.getLogger(__name__).warning("기본 버프 이름 이관 저장 실패; 다음 실행에서 재시도")
        return False
    return True


def migrate_default_debuff_icons(path: Path | None = None, *, user_dir: Path | None = None,
                                 default_ids: set[str] | None = None,
                                 marker: str = "defaultDebuffIconsNativeMigrated",
                                 backup_name: str = "icon_backup_0.24.0") -> bool:
    """기본 디버프 일회 이관: 기본 디버프와 같은 이름의 사용자 아이콘을 치워 기본(게임 원본 16px)을 쓰게 한다.

    0.24.0: 기본 전체(표시 defaultDebuffIconsNativeMigrated, `icon_backup_0.24.0`).
    0.30.0: 새로 기본이 된 디버프만(migrate_new_default_debuff_icons — 표시·백업 폴더를 따로).
    사용자 아이콘은 같은 이름의 기본 아이콘을 덮어쓰므로(catalog._collect), 예전에 직접 등록한 그림이
    남아 있으면 새 기본이 적용되지 않는다. 지우지 않고 `debuff/<backup_name>`으로 옮긴다(목록에서는 빠짐).
    표시 이름·순서·알림 등 설정(config)은 id가 같아 그대로 이어진다. 하나라도 못 옮기면 표시를 남기지 않고 다음 실행에서 다시 한다."""
    from .catalog import USER_DEBUFF_ICON_DIR, default_debuff_ids

    path = LOCAL_CONFIG_PATH if path is None else path
    user_dir = USER_DEBUFF_ICON_DIR if user_dir is None else user_dir
    default_ids = default_debuff_ids() if default_ids is None else default_ids
    data = _read_local_config_document(path)
    if data is None:
        return False  # 읽지 못한 설정을 표시만 있는 문서로 바꾸지 않는다.
    if data.get(marker) is True:
        return True
    log = logging.getLogger(__name__)
    backup = user_dir.parent / backup_name
    ok = True
    for icon in sorted(user_dir.glob("*.png")) if user_dir.is_dir() else []:
        if icon.stem not in default_ids:
            continue  # 사용자가 새로 만든 디버프는 그대로
        try:
            backup.mkdir(parents=True, exist_ok=True)
            target = backup / icon.name
            n = 2
            while target.exists():
                target = backup / f"{icon.stem} ({n}).png"
                n += 1
            shutil.move(str(icon), str(target))
            log.info("기본 디버프 아이콘 이관: %s → %s", icon.name, target)
        except OSError:
            ok = False
            log.warning("기본 디버프 아이콘 이관 실패: %s(다음 실행에서 재시도)", icon.name, exc_info=True)
    if not ok:
        return False
    data[marker] = True
    try:
        _write_local_config(data, path)
    except OSError:
        log.warning("기본 디버프 아이콘 이관 표시 저장 실패; 다음 실행에서 재시도")
        return False
    return True


# 0.30.0에 새로 기본이 된 디버프(2026-10-30 사용자 결정: 같은 이름으로 직접 등록한 아이콘은 한 번 치움)
NEW_DEFAULT_DEBUFFS_0_30 = frozenset({"와이어웹"})


def migrate_new_default_debuff_icons(path: Path | None = None, *, user_dir: Path | None = None) -> bool:
    """0.30.0 일회 이관: '와이어웹.png' 사용자 아이콘만 `icon_backup_0.30.0`으로(0.24.0 표시가 있어도 따로 돈다)."""
    return migrate_default_debuff_icons(path, user_dir=user_dir, default_ids=set(NEW_DEFAULT_DEBUFFS_0_30),
                                        marker="defaultDebuffWirewebMigrated", backup_name="icon_backup_0.30.0")


def seed_warn_gone_defaults(
    sound_ids: set[str], path: Path = LOCAL_CONFIG_PATH
) -> None:
    """최초 1회: '기본 음성알림 있는 버프'에 사라짐 경고를 켜 둔다(기존 사용자 이관).

    사라짐 경고는 새 기능이라 기존 설정엔 전부 꺼짐(기본값)으로 로드된다. 사용자가
    원하는 기본값('소리 있는 버프만 켜짐')을 한 번만 적용하고, 이후엔 사용자가 켜고
    끈 값을 존중한다(warnGoneSeeded 플래그로 재적용 방지).
    """
    data = _read_local_config(path)
    if data.get("warnGoneSeeded"):
        return
    items = load_buff_settings(path)
    for s in items:
        if s.id in sound_ids:
            s.alert.warn_gone = True
    save_buff_settings(items, path)
    data = _read_local_config(path)  # 위 저장 이후 파일 상태로 다시 읽어 플래그만 추가
    data["warnGoneSeeded"] = True
    _write_local_config(data, path)


def load_capture_region(
    section: str = "buffTracker", path: Path = LOCAL_CONFIG_PATH
) -> dict | None:
    """저장된 캡처 영역 {x,y,w,h} 또는 None."""
    sec = _read_local_config(path).get(section) or {}
    region = sec.get("captureRegion")
    return region if isinstance(region, dict) else None


def save_capture_region(
    x: int, y: int, w: int, h: int,
    section: str = "buffTracker",
    path: Path = LOCAL_CONFIG_PATH,
) -> None:
    data = _read_local_config(path)
    sec = data.get(section)
    if not isinstance(sec, dict):
        sec = {}
    sec["captureRegion"] = {"x": x, "y": y, "w": w, "h": h}
    sec.pop("favoritesSeparator", None)  # 영역이 바뀌면 저장한 즐겨찾기 구분선은 무효(0.33.0)
    data[section] = sec
    _write_local_config(data, path)


def load_favorites_separator(path: Path = LOCAL_CONFIG_PATH) -> int | None:
    """버프 영역 기준으로 저장한 즐겨찾기 구분선 y(0.33.0). 저장 때 영역과 지금 영역이 다르면 None."""
    sec = _read_local_config(path).get("buffTracker") or {}
    saved = sec.get("favoritesSeparator") if isinstance(sec, dict) else None
    region = sec.get("captureRegion") if isinstance(sec, dict) else None
    if not isinstance(saved, dict) or not isinstance(region, dict) or saved.get("region") != region:
        return None
    y = saved.get("y")
    return y if isinstance(y, int) and not isinstance(y, bool) and y > 0 else None


def save_favorites_separator(y: int | None, path: Path = LOCAL_CONFIG_PATH) -> None:
    """확인된 구분선 y를 지금 버프 영역과 함께 저장(None이면 지움). 다음 실행 첫 프레임부터 쓴다."""
    data = _read_local_config(path)
    sec = data.get("buffTracker")
    if not isinstance(sec, dict) or not isinstance(sec.get("captureRegion"), dict):
        return
    if y is None:
        if sec.pop("favoritesSeparator", None) is None:
            return
    else:
        sec["favoritesSeparator"] = {"y": int(y), "region": dict(sec["captureRegion"])}
    data["buffTracker"] = sec
    _write_local_config(data, path)


def load_overlay_state(
    section: str = "buffTracker", path: Path = LOCAL_CONFIG_PATH
) -> dict | None:
    """저장된 오버레이 상태 {x,y,locked} 또는 None."""
    sec = _read_local_config(path).get(section) or {}
    state = sec.get("overlay")
    return state if isinstance(state, dict) else None


def save_overlay_state(
    x: int,
    y: int,
    locked: bool,
    section: str = "buffTracker",
    path: Path = LOCAL_CONFIG_PATH,
) -> None:
    data = _read_local_config(path)
    sec = data.get(section)
    if not isinstance(sec, dict):
        sec = {}
    sec["overlay"] = {"x": x, "y": y, "locked": locked}
    data[section] = sec
    _write_local_config(data, path)


def load_overlay_scales(path: Path = LOCAL_CONFIG_PATH) -> tuple[int, int]:
    """(버프 배율%, 디버프 배율%). 기본 150 / 100."""
    s = _read_local_config(path).get("overlay") or {}
    return int(s.get("buffScale", 150)), int(s.get("debuffScale", 100))


def save_overlay_scales(
    buff_scale: int, debuff_scale: int, path: Path = LOCAL_CONFIG_PATH
) -> None:
    data = _read_local_config(path)
    s = data.get("overlay")
    if not isinstance(s, dict):
        s = {}
    s["buffScale"] = buff_scale
    s["debuffScale"] = debuff_scale
    data["overlay"] = s
    _write_local_config(data, path)


def load_general_flag(
    key: str, default: bool = False, path: Path = LOCAL_CONFIG_PATH
) -> bool:
    """general 섹션의 불리언 설정(없으면 default)."""
    g = _read_local_config(path).get("general") or {}
    v = g.get(key)
    return bool(v) if isinstance(v, bool) else default


def save_general_flag(key: str, value: bool, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    g = data.get("general")
    if not isinstance(g, dict):
        g = {}
    g[key] = bool(value)
    data["general"] = g
    _write_local_config(data, path)


def load_pause_hotkey(path: Path = LOCAL_CONFIG_PATH) -> tuple[int, int]:
    """오버레이 정지 단축키(수식, 키) — 없거나 잘못된 값이면 기본 Ctrl+Alt+P(사용자 결정 12-21)."""
    from .pause_hotkey import SETTING, parse
    return parse((_read_local_config(path).get("general") or {}).get(SETTING))


def save_pause_hotkey(hotkey, path: Path = LOCAL_CONFIG_PATH) -> None:
    from .blackbox_shortcut import valid
    from .pause_hotkey import SETTING
    modifiers, vk = int(hotkey[0]), int(hotkey[1])
    if not valid(modifiers, vk):
        raise ValueError("pause hotkey must be Ctrl/Alt/Shift + one key")
    data = _read_local_config(path)
    g = data.get("general")
    if not isinstance(g, dict):
        g = {}
    g[SETTING] = [modifiers, vk]
    data["general"] = g
    _write_local_config(data, path)


def save_general_value(key: str, value, path: Path = LOCAL_CONFIG_PATH) -> None:
    """general 섹션의 값 하나(문자열 등)."""
    data = _read_local_config(path)
    g = data.get("general")
    if not isinstance(g, dict):
        g = {}
    g[key] = value
    data["general"] = g
    _write_local_config(data, path)


def load_window_pos(path: Path = LOCAL_CONFIG_PATH) -> dict | None:
    """메인 창 위치 {x,y}. 없으면 None(→ 중앙 배치)."""
    g = _read_local_config(path).get("general") or {}
    p = g.get("windowPos")
    if isinstance(p, dict) and "x" in p and "y" in p:
        return {"x": int(p["x"]), "y": int(p["y"])}
    return None


def save_window_pos(x: int, y: int, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    g = data.get("general")
    if not isinstance(g, dict):
        g = {}
    g["windowPos"] = {"x": int(x), "y": int(y)}
    data["general"] = g
    _write_local_config(data, path)


_AUTOSTART_KEY = "autostart"  # general 섹션: Windows 시작 시 자동 실행 '의도'


def load_autostart_intent(path: Path = LOCAL_CONFIG_PATH) -> bool | None:
    """자동 실행 의도. 한 번도 설정 안 했으면 None(기존 작업 상태를 이어받도록)."""
    g = _read_local_config(path).get("general") or {}
    v = g.get(_AUTOSTART_KEY)
    return v if isinstance(v, bool) else None


def save_autostart_intent(on: bool, path: Path = LOCAL_CONFIG_PATH) -> None:
    save_general_flag(_AUTOSTART_KEY, on, path)


_LAST_SEEN_VERSION_KEY = "lastSeenVersion"  # general: 마지막으로 업데이트 노트를 본 버전


def load_last_seen_version(path: Path = LOCAL_CONFIG_PATH) -> str | None:
    """마지막으로 업데이트 노트를 띄운 앱 버전. 한 번도 없으면 None."""
    g = _read_local_config(path).get("general") or {}
    v = g.get(_LAST_SEEN_VERSION_KEY)
    return v if isinstance(v, str) and v else None


def save_last_seen_version(version: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    g = data.get("general")
    if not isinstance(g, dict):
        g = {}
    g[_LAST_SEEN_VERSION_KEY] = str(version)
    data["general"] = g
    _write_local_config(data, path)


GRID_SIZES = (8, 16, 24, 32, 48, 64)  # 격자 크기 선택지(px) — 설정 콤보와 같음


def load_grid_size(path: Path = LOCAL_CONFIG_PATH) -> int:
    """오버레이 격자 칸 크기(px). 기본 32. 작을수록 미세, 클수록 큼직한 이동.

    목록에 없는 저장값(11-19 잠깐 있던 11·19 등)은 목록에서 가장 가까운 값(같은 거리면 작은 쪽) —
    설정 콤보 표시와 실제 스냅이 같게.
    """
    g = _read_local_config(path).get("general") or {}
    v = g.get("gridSize")
    if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
        return 32
    return min(GRID_SIZES, key=lambda s: (abs(s - v), s))


def save_grid_size(px: int, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    g = data.get("general")
    if not isinstance(g, dict):
        g = {}
    g["gridSize"] = int(px)
    data["general"] = g
    _write_local_config(data, path)


_bad_game_exe_logged: set[str] = set()


def load_game_exe_raw(path: Path = LOCAL_CONFIG_PATH) -> str | None:
    """저장된 게임창 등록 값 그대로(검사 전). 없으면 None."""
    g = _read_local_config(path).get("general") or {}
    exe = g.get("gameExe") if isinstance(g, dict) else None
    return exe.strip().lower() if isinstance(exe, str) and exe.strip() else None


def invalid_game_exe(path: Path = LOCAL_CONFIG_PATH) -> str | None:
    """저장된 값이 게임이 아닌 이름(앱 자신·브라우저·탐색기·메신저)이면 그 이름, 아니면 None."""
    from .system.window_watcher import is_acceptable_game_exe
    exe = load_game_exe_raw(path)
    return exe if exe is not None and not is_acceptable_game_exe(exe) else None


def load_game_exe(path: Path = LOCAL_CONFIG_PATH) -> str | None:
    """포그라운드 판정에 쓸 게임 실행파일명(basename). 없으면 None(제목 폴백).

    0.48.0: 저장값이 게임이 아닌 이름(0.46.0 전 3초 방식으로 저장된 앱 자신·브라우저, 가져오기로 들어온 값)이면
    읽을 때만 무시하고 None(미등록) — 제목 폴백으로 동작해 오버레이가 보인다. 저장값은 지우지 않는다(다시 등록하면 덮어씀)."""
    exe = load_game_exe_raw(path)
    bad = invalid_game_exe(path) if exe is not None else None
    if bad is not None:
        if bad not in _bad_game_exe_logged:
            _bad_game_exe_logged.add(bad)
            logging.getLogger("mabinogi_addon.config").warning(
                "[게임창] 등록된 값 %s는 게임이 아니라 무시 — 다시 등록 필요", bad)
        return None
    return exe


def save_game_exe(exe: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    g = data.get("general")
    if not isinstance(g, dict):
        g = {}
    g["gameExe"] = exe
    data["general"] = g
    _write_local_config(data, path)
    try:  # 도르카 등 대상 창 조회 캐시(몇 초)를 바로 비운다
        from .system.window_capture import clear_target_cache
        clear_target_cache()
    except Exception:
        pass


def load_game_image_path(path: Path = LOCAL_CONFIG_PATH) -> str | None:
    """마지막으로 본 게임 실행 파일 전체 경로(13.6: 드라이버 프로필을 폴더까지 맞춰 찾기용). 없으면 None."""
    g = _read_local_config(path).get("general") or {}
    value = g.get("gameImagePath")
    return value if isinstance(value, str) and 0 < len(value) <= 1024 and value.lower().endswith(".exe") else None


def save_game_image_path(image: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    g = data.get("general")
    if not isinstance(g, dict):
        g = {}
    if g.get("gameImagePath") == image:
        return
    g["gameImagePath"] = image
    data["general"] = g
    _write_local_config(data, path)


# 오버레이 불투명도(안내·도움말 명세 15절, 0.31.0): 100%(기본, 예전과 같음) ~ 20%, 10%씩. 0%는 사라져 보여 막는다.
OPACITY_MIN, OPACITY_MAX, OPACITY_STEP = 20, 100, 10


def _clamp_opacity(value) -> int:
    try:
        pct = int(value)
    except (TypeError, ValueError):
        return OPACITY_MAX
    pct = max(OPACITY_MIN, min(OPACITY_MAX, pct))
    return pct - (pct - OPACITY_MIN) % OPACITY_STEP  # 10%씩(직접 편집한 값도 칸에 맞춤)


def load_overlay_opacities(path: Path = LOCAL_CONFIG_PATH) -> tuple[int, int]:
    """(버프 불투명도%, 디버프 불투명도%). 기본 100 / 100, 범위 20~100."""
    s = _read_local_config(path).get("overlay") or {}
    if not isinstance(s, dict):
        s = {}
    return _clamp_opacity(s.get("buffOpacity", OPACITY_MAX)), _clamp_opacity(s.get("debuffOpacity", OPACITY_MAX))


def _set_overlay_value(key: str, value, path: Path) -> None:
    data = _read_local_config(path)
    s = data.get("overlay")
    if not isinstance(s, dict):
        s = {}
    s[key] = value
    data["overlay"] = s
    _write_local_config(data, path)


def set_buff_opacity(pct: int, path: Path = LOCAL_CONFIG_PATH) -> None:
    _set_overlay_value("buffOpacity", _clamp_opacity(pct), path)


def set_debuff_opacity(pct: int, path: Path = LOCAL_CONFIG_PATH) -> None:
    _set_overlay_value("debuffOpacity", _clamp_opacity(pct), path)


def load_overlay_windows(path: Path = LOCAL_CONFIG_PATH) -> tuple[bool, bool]:
    """(버프, 디버프) 오버레이 창 보이기. 기본 켜짐. 끄면 창만 숨고 탐지·알림은 계속(0.32.0)."""
    s = _read_local_config(path).get("overlay") or {}
    if not isinstance(s, dict):
        s = {}
    return s.get("buffWindowVisible", True) is not False, s.get("debuffWindowVisible", True) is not False


def set_buff_window_visible(visible: bool, path: Path = LOCAL_CONFIG_PATH) -> None:
    _set_overlay_value("buffWindowVisible", bool(visible), path)


def set_debuff_window_visible(visible: bool, path: Path = LOCAL_CONFIG_PATH) -> None:
    _set_overlay_value("debuffWindowVisible", bool(visible), path)


def set_buff_scale(pct: int, path: Path = LOCAL_CONFIG_PATH) -> None:
    _, debuff = load_overlay_scales(path)
    save_overlay_scales(pct, debuff, path)


def set_debuff_scale(pct: int, path: Path = LOCAL_CONFIG_PATH) -> None:
    buff, _ = load_overlay_scales(path)
    save_overlay_scales(buff, pct, path)


def load_memo(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """메모 상태 {text, locked, fontSize}. 없으면 빈 dict."""
    m = _read_local_config(path).get("memo")
    return m if isinstance(m, dict) else {}


def save_memo(
    text: str,
    locked: bool,
    font_size: int,
    enabled: bool = True,
    path: Path = LOCAL_CONFIG_PATH,
) -> None:
    data = _read_local_config(path)
    data["memo"] = {
        "text": text,
        "locked": locked,
        "fontSize": font_size,
        "enabled": enabled,
    }
    _write_local_config(data, path)


def load_removed_defaults(
    section: str = "buffTracker", path: Path = LOCAL_CONFIG_PATH
) -> set[str]:
    """사용자가 '지운' 기본(번들) id 집합. 목록에서 걸러내는 데 쓴다."""
    sec = _read_local_config(path).get(section) or {}
    r = sec.get("removedDefaults")
    return {str(x) for x in r} if isinstance(r, list) else set()


def add_removed_default(
    item_id: str, section: str = "buffTracker", path: Path = LOCAL_CONFIG_PATH
) -> None:
    """기본 id를 '지움' 목록에 추가(배포돼도 계속 숨김 유지)."""
    removed = load_removed_defaults(section, path)
    removed.add(item_id)
    data = _read_local_config(path)
    sec = data.get(section)
    if not isinstance(sec, dict):
        sec = {}
    sec["removedDefaults"] = sorted(removed)
    data[section] = sec
    _write_local_config(data, path)


def load_tuarim(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """투아림 설정. {enabled, box:{x,y,w,h,locked}, thresholds:[int], sounds:[bool,bool]}."""
    sec = _read_local_config(path).get("tuarim")
    sec = sec if isinstance(sec, dict) else {}
    box = sec.get("box") if isinstance(sec.get("box"), dict) else None
    thresholds = sec.get("thresholds")
    # % 판독이 90% 이상에서만 신뢰 가능(밝은 배경 저대비)하고, 투아림 알림의 목적도
    # 100% 직전 경고이므로 임계는 90~99로 제한한다(옛 설정값은 90으로 끌어올림).
    thresholds = (
        [min(99, max(90, int(x))) for x in thresholds]
        if isinstance(thresholds, list)
        else [90, 95]
    )
    sounds = sec.get("sounds")
    sounds = [bool(x) for x in sounds] if isinstance(sounds, list) else [True, True]
    return {
        "enabled": bool(sec.get("enabled", False)),
        "box": box,
        "thresholds": thresholds,
        "sounds": sounds,
    }


def save_tuarim(data: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    cfg = _read_local_config(path)
    sec = cfg.get("tuarim")
    if not isinstance(sec, dict):
        sec = {}
    sec.update(data)
    cfg["tuarim"] = sec
    _write_local_config(cfg, path)


def load_boss_pattern(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """보스 패턴 경고 설정. (베타 — 디스코드 로그인 게이팅)

    {enabled, box:{x,y,w,h}, showUpcoming, upcomingLocked, upcomingPos:{x,y},
     warnLocked, warnPos:{x,y}}
    - showUpcoming: 왼쪽 '다음 패턴 목록' 오버레이 사용
    - upcomingLocked/upcomingPos: 그 목록의 고정 여부·위치
    - warnLocked/warnPos: 중앙 경고의 고정 여부·위치(없으면 기본 위치)
    """
    sec = _read_local_config(path).get("bossPattern")
    sec = sec if isinstance(sec, dict) else {}
    box = sec.get("box") if isinstance(sec.get("box"), dict) else None
    pos = sec.get("upcomingPos") if isinstance(sec.get("upcomingPos"), dict) else None
    warn_pos = sec.get("warnPos") if isinstance(sec.get("warnPos"), dict) else None
    return {
        "enabled": bool(sec.get("enabled", False)),
        "box": box,
        "showUpcoming": bool(sec.get("showUpcoming", False)),
        "upcomingLocked": bool(sec.get("upcomingLocked", False)),
        "upcomingPos": pos,
        "warnLocked": bool(sec.get("warnLocked", True)),
        "warnPos": warn_pos,
    }


def save_boss_pattern(data: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    cfg = _read_local_config(path)
    sec = cfg.get("bossPattern")
    if not isinstance(sec, dict):
        sec = {}
    sec.update(data)
    cfg["bossPattern"] = sec
    _write_local_config(cfg, path)


_DEBUFF_GATE_MODES = ("off", "band", "percent")


def load_debuff_runtime_mode(path: Path = LOCAL_CONFIG_PATH) -> str:
    """새 기본값은 자동. 기존 강제 방식은 덮어쓰지 않고 진단 선택으로 보존한다."""
    general = _read_local_config(path).get("general")
    if not isinstance(general, dict) or general.get("debuffAutoGate") is not False:
        return "auto"
    return load_debuff_gate_mode(path)


def save_debuff_runtime_mode(mode: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    general = data.get("general")
    if not isinstance(general, dict):
        general = {}
    general["debuffAutoGate"] = mode == "auto"
    if mode != "auto":
        general["debuffGateMode"] = mode if mode in _DEBUFF_GATE_MODES else "off"
    data["general"] = general
    _write_local_config(data, path)


def load_debuff_gate_mode(path: Path = LOCAL_CONFIG_PATH) -> str:
    """디버프 탐지 방식: off(1차)/band(2차)/percent(3차). 기본 off.

    하위호환: 예전 불리언 general.debuffBarGating=True 는 band(2차)로 읽는다.
    """
    g = _read_local_config(path).get("general")
    if not isinstance(g, dict):
        g = {}
    m = g.get("debuffGateMode")
    if m in _DEBUFF_GATE_MODES:
        return m
    if g.get("debuffBarGating") is True:
        return "band"
    return "off"


def save_debuff_gate_mode(mode: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    """디버프 탐지 방식 저장(general.debuffGateMode)."""
    if mode not in _DEBUFF_GATE_MODES:
        mode = "off"
    data = _read_local_config(path)
    g = data.get("general")
    if not isinstance(g, dict):
        g = {}
    g["debuffGateMode"] = mode
    data["general"] = g
    _write_local_config(data, path)


def load_mirror_force_capture(path: Path = LOCAL_CONFIG_PATH) -> bool:
    """커스텀 오버레이 '호환 캡처 모드'. True면 DWM 썸네일 대신 항상 캡처(dxcam/mss)로
    그린다 — 게임이 '전체창 모드'라 DWM 미러가 검정/멈춤으로 나올 때 켠다. 기본 False."""
    g = _read_local_config(path).get("general") or {}
    return bool(g.get("mirrorForceCapture", False))


def save_mirror_force_capture(on: bool, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    g = data.get("general")
    if not isinstance(g, dict):
        g = {}
    g["mirrorForceCapture"] = bool(on)
    data["general"] = g
    _write_local_config(data, path)


def load_boss_bar_region(path: Path = LOCAL_CONFIG_PATH) -> dict | None:
    """보스 HP바 영역(보스패턴알림 ↔ 디버프 3차 '공유'). 소스는 bossPattern.box 하나다.

    어느 탭에서 지정해도 같은 곳에 저장돼 두 기능이 함께 쓴다. 미지정이면 None.
    """
    box = load_boss_pattern(path).get("box")
    if isinstance(box, dict) and all(k in box for k in ("x", "y", "w", "h")):
        return {k: int(box[k]) for k in ("x", "y", "w", "h")}
    return None


def save_boss_bar_region(
    x: int, y: int, w: int, h: int, path: Path = LOCAL_CONFIG_PATH
) -> None:
    """보스 HP바 영역을 공용(bossPattern.box)에 저장 — 보스패턴알림·디버프 3차가 공유."""
    save_boss_pattern(
        {"box": {"x": int(x), "y": int(y), "w": int(w), "h": int(h)}}, path
    )


def migrate_tuarim_alpha(path: Path = LOCAL_CONFIG_PATH) -> None:
    """Persist the one-time display reset and its marker in the same write."""
    data = _read_local_config(path)
    section = data.get("dorcha")
    section = dict(section) if isinstance(section, dict) else {}
    if type(section.get("tuarimAlphaReset")) is int and section["tuarimAlphaReset"] == 1:
        return
    section.update(showTuarim=False, tuarimAlphaReset=1)
    data["dorcha"] = section
    _write_local_config(data, path)


def load_dorcha(path: Path = LOCAL_CONFIG_PATH) -> dict:
    sec = _read_local_config(path).get("dorcha")
    sec = sec if isinstance(sec, dict) else {}
    box = sec.get("box")
    if not (isinstance(box, dict) and all(type(box.get(k)) is int for k in ("x", "y", "w", "h"))
            and box["w"] > 0 and box["h"] > 0):
        box = None
    pos = sec.get("pos")
    if not (isinstance(pos, dict) and all(type(pos.get(k)) is int for k in ("x", "y"))):
        pos = None
    scale = sec.get("scale", 150)
    scale = scale if type(scale) is int and 50 <= scale <= 300 else 150
    return {"enabled": sec.get("enabled") is True, "showTuarim": sec.get("showTuarim") is True,
            "box": box, "pos": pos, "scale": scale,
            "locked": sec["locked"] if type(sec.get("locked")) is bool else True}


def save_dorcha(data: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    cfg = _read_local_config(path)
    sec = cfg.get("dorcha")
    sec = dict(sec) if isinstance(sec, dict) else {}
    sec.update(data)
    cfg["dorcha"] = sec
    _write_local_config(cfg, path)


def load_stat_bars(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """체력/마나/스태미나 바 오버레이 설정.

    {enabled, box:{x,y,w,h}|None, scale:int(%),
     bars:{hp:{show,locked,pos:{x,y}|None}, mp:{...}, sta:{...}}}
    - box: 게임 하단 3바를 감싸는 읽기 영역(경험치 바는 제외)
    - scale: 세 바 공통 표시 배율
    - bars.*.pos: 각 바 오버레이의 화면 위치(없으면 기본 배치)
    """
    sec = _read_local_config(path).get("statBars")
    sec = sec if isinstance(sec, dict) else {}
    box = sec.get("box") if isinstance(sec.get("box"), dict) else None
    bars_in = sec.get("bars") if isinstance(sec.get("bars"), dict) else {}
    bars: dict[str, dict] = {}
    for sid in ("hp", "mp", "sta"):
        b = bars_in.get(sid) if isinstance(bars_in.get(sid), dict) else {}
        pos = b.get("pos") if isinstance(b.get("pos"), dict) else None
        al = b.get("alert") if isinstance(b.get("alert"), dict) else {}
        pct = al.get("pct", 30)
        try:
            pct = int(pct)
        except (TypeError, ValueError):
            pct = 30
        bars[sid] = {
            "show": bool(b.get("show", True)),
            "locked": bool(b.get("locked", False)),
            "pos": pos,
            # 저값 경고: on=켬, pct=임계(이하일 때 알림, 사용자 지정·기본 30).
            "alert": {"on": bool(al.get("on", False)), "pct": max(1, min(99, pct))},
        }
    align = sec.get("align")
    align = align if align in ("left", "center", "right") else "left"
    return {
        "enabled": bool(sec.get("enabled", False)),
        "box": box,
        "scale": int(sec.get("scale", 150)),
        "align": align,
        "bars": bars,
        "alertSound": bool(sec.get("alertSound", True)),
    }


def save_stat_bars(data: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    cfg = _read_local_config(path)
    sec = cfg.get("statBars")
    if not isinstance(sec, dict):
        sec = {}
    sec.update(data)
    cfg["statBars"] = sec
    _write_local_config(cfg, path)


def load_skillbar(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """단축바 미러 설정(베타).

    {enabled, scale:int(%), anchor:{x,y}|None,
     chunks:{ "<key>": {show,locked,pos:{x,y}|None, cells:[bool,bool,bool,bool]} }}
    - anchor: 단축바 첫 아이콘(블록1·윗줄·1번째)의 좌상단 화면 좌표
    - chunks: 그룹(4칸)별 표시/고정/위치/칸표시
    """
    sec = _read_local_config(path).get("skillbar")
    sec = sec if isinstance(sec, dict) else {}
    anchor = sec.get("anchor") if isinstance(sec.get("anchor"), dict) else None
    chunks_in = sec.get("chunks") if isinstance(sec.get("chunks"), dict) else {}
    chunks: dict[str, dict] = {}
    for key, c in chunks_in.items():
        if not isinstance(c, dict):
            continue
        pos = c.get("pos") if isinstance(c.get("pos"), dict) else None
        cells = c.get("cells")
        cells = (
            [bool(x) for x in cells][:4]
            if isinstance(cells, list)
            else [True, True, True, True]
        )
        while len(cells) < 4:
            cells.append(True)
        chunks[key] = {
            "show": bool(c.get("show", True)),
            "locked": bool(c.get("locked", False)),
            "pos": pos,
            "cells": cells,
        }
    ct = sec.get("centerTopY")
    center_top = int(ct) if isinstance(ct, (int, float)) else None
    return {
        "enabled": bool(sec.get("enabled", False)),
        "scale": int(sec.get("scale", 100)),
        "anchor": anchor,
        "center_top": center_top,  # 중앙 2단 프리셋의 윗단 top y(사용자가 맞춘 하한)
        "chunks": chunks,
    }


def save_skillbar(data: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    cfg = _read_local_config(path)
    sec = cfg.get("skillbar")
    if not isinstance(sec, dict):
        sec = {}
    sec.update(data)
    cfg["skillbar"] = sec
    _write_local_config(cfg, path)


def _custom_section(path: Path) -> dict:
    sec = _read_local_config(path).get("customOverlay")
    return sec if isinstance(sec, dict) else {}


def load_custom_overlays(path: Path = LOCAL_CONFIG_PATH) -> list[dict]:
    """현재 커스텀 오버레이(미러) 목록."""
    items = _custom_section(path).get("overlays")
    return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def save_custom_overlays(items: list[dict], path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    sec = data.get("customOverlay")
    if not isinstance(sec, dict):
        sec = {}
    sec["overlays"] = items
    data["customOverlay"] = sec
    _write_local_config(data, path)


def save_custom_edit(
    items: list[dict], preset: str | None = None,
    previous_preset: str | None = None, path: Path = LOCAL_CONFIG_PATH,
) -> None:
    """Commit the current composition and explicit edit targets in one replacement."""
    data = _read_local_config(path)
    sec = data.get("customOverlay")
    sec = dict(sec) if isinstance(sec, dict) else {}
    presets = sec.get("presets")
    presets = dict(presets) if isinstance(presets, dict) else {}
    for name in (previous_preset, preset):
        if name is not None:
            presets[name] = items
    sec.update(overlays=items, presets=presets)
    data["customOverlay"] = sec
    _write_local_config(data, path)


def load_custom_presets(path: Path = LOCAL_CONFIG_PATH) -> dict[str, list[dict]]:
    """저장된 프리셋 {이름: [오버레이...]}."""
    presets = _custom_section(path).get("presets")
    if not isinstance(presets, dict):
        return {}
    return {
        str(k): [x for x in v if isinstance(x, dict)]
        for k, v in presets.items()
        if isinstance(v, list)
    }


def save_custom_preset(
    name: str, items: list[dict], path: Path = LOCAL_CONFIG_PATH
) -> None:
    data = _read_local_config(path)
    sec = data.get("customOverlay")
    if not isinstance(sec, dict):
        sec = {}
    presets = sec.get("presets")
    if not isinstance(presets, dict):
        presets = {}
    presets[name] = items
    sec["presets"] = presets
    data["customOverlay"] = sec
    _write_local_config(data, path)


def delete_custom_preset(name: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    sec = data.get("customOverlay")
    if not isinstance(sec, dict):
        return
    presets = sec.get("presets")
    if isinstance(presets, dict) and name in presets:
        del presets[name]
        sec["presets"] = presets
    # 자동 불러오기로 지정된 프리셋이 삭제되면 지정도 해제한다.
    if sec.get("autoPreset") == name:
        sec.pop("autoPreset", None)
    data["customOverlay"] = sec
    _write_local_config(data, path)


def load_auto_preset(path: Path = LOCAL_CONFIG_PATH) -> str | None:
    """시작 시 자동 불러올 프리셋 이름(없으면 None)."""
    name = _custom_section(path).get("autoPreset")
    return name if isinstance(name, str) and name else None


def save_auto_preset(name: str | None, path: Path = LOCAL_CONFIG_PATH) -> None:
    """시작 시 자동 불러올 프리셋 지정(None이면 해제)."""
    data = _read_local_config(path)
    sec = data.get("customOverlay")
    if not isinstance(sec, dict):
        sec = {}
    if name:
        sec["autoPreset"] = name
    else:
        sec.pop("autoPreset", None)
    data["customOverlay"] = sec
    _write_local_config(data, path)


def load_debuff_settings(path: Path = LOCAL_CONFIG_PATH) -> list[BuffSettings]:
    """디버프 설정(이름·노출 여부·순서). 지속시간·알림은 쓰지 않는다."""
    return _load_settings("debuffTracker", "debuffs", path)


def load_optimization_selection(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """최적화 탭 선택값(명세 13.1). 형식이 틀린 값은 버린다. auto(13.10 자동 적용 체크, 기본 꺼짐)가 켜져 있을 때만
    앱이 게임을 기다렸다가 프로세스 항목을 적용한다."""
    raw = _read_local_config(path).get("optimizationSelection")
    raw = raw if isinstance(raw, dict) else {}
    result = {key: raw[key] for key in ("cpu", "priority", "tcp", "rss", "auto", "advanced", "graphics") if type(raw.get(key)) is bool}
    if type(raw.get("count")) is int and raw["count"] > 0:
        result["count"] = raw["count"]
    adapter = raw.get("adapter")
    if isinstance(adapter, str) and 0 < len(adapter) <= 64:
        result["adapter"] = adapter
    layout = raw.get("layout")  # 13.11 CPU 배치 이름 키(예: focus, none)
    if isinstance(layout, str) and layout.replace("_", "").isalnum() and len(layout) <= 32:
        result["layout"] = layout
    return result


def save_optimization_selection(selection: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    data["optimizationSelection"] = {k: v for k, v in selection.items()
                                     if k in ("cpu", "priority", "tcp", "rss", "auto", "advanced", "graphics", "count", "adapter", "layout") and v is not None}
    _write_local_config(data, path)


def load_blackbox_enabled(path: Path = LOCAL_CONFIG_PATH) -> bool:
    """녹화 상태와 별개인 사용자 체크. 손상/문자열 값으로 자동 활성화하지 않는다."""
    section = _read_local_config(path).get("blackbox")
    return isinstance(section, dict) and section.get("enabled") is True


def save_blackbox_enabled(enabled: bool, path: Path = LOCAL_CONFIG_PATH) -> None:
    if type(enabled) is not bool:
        raise ValueError("enabled must be a boolean")
    data = _read_local_config(path)
    section = data.get("blackbox")
    section = dict(section) if isinstance(section, dict) else {}
    section["enabled"] = enabled
    data["blackbox"] = section
    _write_local_config(data, path)


def save_debuff_settings(
    items: list[BuffSettings], path: Path = LOCAL_CONFIG_PATH
) -> None:
    _save_settings(items, "debuffTracker", "debuffs", path)


def load_blackbox_profile(path: Path = LOCAL_CONFIG_PATH) -> dict | None:
    """알파 검증용 명시적 설정. 미정 수치를 자동 생성하지 않는다."""
    section = _read_local_config(path).get('blackbox')
    profile = section.get('validationProfile') if isinstance(section, dict) else None
    from .paths import is_frozen
    if is_frozen():
        from .blackbox_bundle import load_product_profile
        return load_product_profile()
    return dict(profile) if isinstance(profile, dict) else None


def load_blackbox_preferences(path: Path = LOCAL_CONFIG_PATH) -> dict:
    section = _read_local_config(path).get('blackbox')
    section = section if isinstance(section, dict) else {}
    result = {}
    minutes = section.get('retentionMinutes')
    if type(minutes) is int and minutes > 0:
        # 1~15분(0.16.0). 예전 자유 입력의 15 초과 값은 15로 맞춘다(실효 상한 약 17분이라 30을 넣어도 조용히 17분만 보관했다).
        from .blackbox import MAX_RETENTION_MINUTES
        result['retentionMinutes'] = min(minutes, MAX_RETENTION_MINUTES)
    from .blackbox_shortcut import valid
    hotkey = (section.get('hotkeyModifiers'), section.get('hotkeyVk'))
    if valid(*hotkey):
        result['hotkey'] = hotkey  # 저장 단축키(0.16.0). 규칙을 어긴 값은 무시하고 기본값을 쓴다.
    folder = section.get('outputFolder')
    if isinstance(folder, str) and folder and Path(folder).is_absolute():
        result['outputFolder'] = folder
    if section.get('recordMode') in ('always', 'combat'):
        result['recordMode'] = section['recordMode']  # 녹화 방식(명세 12.2): 평소 / 전투
    return result


def save_blackbox_preference(key, value, path: Path = LOCAL_CONFIG_PATH) -> None:
    if key == 'retentionMinutes':
        from .blackbox import MAX_RETENTION_MINUTES
        if type(value) is not int or not 1 <= value <= MAX_RETENTION_MINUTES:
            raise ValueError(f'retention must be 1..{MAX_RETENTION_MINUTES} whole minutes')
    elif key == 'hotkey':
        from .blackbox_shortcut import valid
        if not (isinstance(value, (tuple, list)) and len(value) == 2 and valid(*value)):
            raise ValueError('hotkey must be Ctrl/Alt/Shift + one key')
    elif key == 'outputFolder':
        if not isinstance(value, str) or not Path(value).is_absolute():
            raise ValueError('absolute output folder required')
    elif key == 'recordMode':
        if value not in ('always', 'combat'):
            raise ValueError('record mode must be always or combat')
    else:
        raise ValueError('unknown blackbox preference')
    data = _read_local_config(path)
    section = data.get('blackbox')
    section = dict(section) if isinstance(section, dict) else {}
    if key == 'hotkey':
        section['hotkeyModifiers'], section['hotkeyVk'] = int(value[0]), int(value[1])
    else:
        section[key] = value
    data['blackbox'] = section
    _write_local_config(data, path)


def load_sketch_dir(path: Path = LOCAL_CONFIG_PATH) -> str | None:
    """그림대화 저장 위치(사용자가 바꾼 경우만). 없으면 None → 문서\\마비노기\\그림대화."""
    sec = _read_local_config(path).get("sketch")
    value = sec.get("dir") if isinstance(sec, dict) else None
    return value if isinstance(value, str) and value.strip() else None


def save_sketch_dir(folder: str | None, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    sec = data.get("sketch")
    if not isinstance(sec, dict):
        sec = {}
    if folder:
        sec["dir"] = str(folder)
    else:
        sec.pop("dir", None)
    data["sketch"] = sec
    _write_local_config(data, path)


def load_cursor_fx(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """마우스 커서 표시 설정(원본 dict — cursor_fx.clean_settings로 정리해서 쓴다)."""
    sec = _read_local_config(path).get("cursorFx")
    return dict(sec) if isinstance(sec, dict) else {}


def save_cursor_fx(values: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    data["cursorFx"] = dict(values)
    _write_local_config(data, path)


def clamp_alert_volume(value) -> int:
    """전체 알림 음량(%)을 0~100 정수로. 숫자가 아니면 100(지금과 같은 크기)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 100
    return int(min(100, max(0, round(value))))


def load_alert_volume(path: Path = LOCAL_CONFIG_PATH) -> int:
    """설정 › 일반 › 알림 음량(0~100, 기본 100). 0.38.0."""
    g = _read_local_config(path).get("general") or {}
    return clamp_alert_volume(g.get("alertVolume", 100))


def save_alert_volume(value, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    g = data.get("general")
    if not isinstance(g, dict):
        g = {}
    g["alertVolume"] = clamp_alert_volume(value)
    data["general"] = g
    _write_local_config(data, path)


def load_channel_cache(path: Path = LOCAL_CONFIG_PATH) -> dict | None:
    """서버별 채널 상태 지난 결과(하프 채널 명세 8절) — {fingerprint, measuredAt(ISO), recent{채널: [ms…]}} 또는 None."""
    sec = _read_local_config(path).get("channelStatus")
    if not isinstance(sec, dict) or not isinstance(sec.get("recent"), dict):
        return None
    return sec


def save_channel_cache(data: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    """회차가 끝날 때 한 번만 부른다(화면 스레드 부담·디스크 쓰기 최소)."""
    cfg = _read_local_config(path)
    cfg["channelStatus"] = data
    _write_local_config(cfg, path)


_COOLDOWN_MAX_SLOTS = 8  # 세트당(11-05 #194) — 전체는 세트 4개 × 8 = 32칸
_COOLDOWN_MAX_SETS = 4


def load_cooldown(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """쿨타임 오버레이(쿨타임 명세 10절, 제작자 테스트). 칸 좌표는 물리 픽셀.
    {enabled, slots[{id, rect[x,y,w,h], page_rect[..]|None, page str|None, label, row}], pos{x,y}|None,
     scale(%), opacity(%), locked, sound}"""
    sec = _read_local_config(path).get("cooldown")
    sec = sec if isinstance(sec, dict) else {}

    def rect(value):
        if isinstance(value, list) and len(value) == 4 and all(type(v) is int for v in value) and value[2] > 0 and value[3] > 0:
            return list(value)
        return None
    slots = []
    for item in sec.get("slots") if isinstance(sec.get("slots"), list) else []:
        if not isinstance(item, dict) or rect(item.get("rect")) is None or not isinstance(item.get("id"), str):
            continue
        set_no = item.get("set")
        slots.append({"id": item["id"], "rect": rect(item["rect"]), "page_rect": rect(item.get("page_rect")),
                      "page": item.get("page") if isinstance(item.get("page"), str) else None,
                      "label": str(item.get("label") or "스킬"), "row": int(item.get("row", 0)) if isinstance(item.get("row"), int) else 0,
                      # 세트(사용자 11-05, 최대 4) — 예전 설정의 칸은 모두 1세트
                      "set": set_no if type(set_no) is int and 1 <= set_no <= _COOLDOWN_MAX_SETS else 1,
                      # 목록 아이콘을 '사용 가능' 상태에서 다시 저장했는지(등록 순간은 쿨 중일 수 있음, #195)
                      "icon_ok": item.get("icon_ok") is True,
                      # 키 단축바(블록) 기준 페이지 확인(11-06): 칸 블록, 등록 때 키 블록, 두 선택기 자리(물리 좌표)
                      "block": item.get("block") if type(item.get("block")) is int else None,
                      "page_block": item.get("page_block") if type(item.get("page_block")) is int else None,
                      "page_rects": ({str(k): rect(v) for k, v in item["page_rects"].items() if rect(v)}
                                     if isinstance(item.get("page_rects"), dict) else None) or None})

    def point(value):
        return {"x": int(value["x"]), "y": int(value["y"])} if isinstance(value, dict) and all(type(value.get(k)) is int for k in ("x", "y")) else None
    pos = point(sec.get("pos"))
    raw_sets = sec.get("setPos") if isinstance(sec.get("setPos"), dict) else {}
    positions = {n: point(raw_sets.get(str(n))) for n in range(1, _COOLDOWN_MAX_SETS + 1)}
    if positions[1] is None:
        positions[1] = pos  # 예전 오버레이 위치 = 1세트 위치

    def clamp(key, default, lo, hi):
        value = sec.get(key)
        return max(lo, min(hi, value)) if type(value) is int else default
    per_set: dict[int, int] = {}
    kept = []
    for slot in slots:  # 세트마다 앞에서 8칸까지
        per_set[slot["set"]] = per_set.get(slot["set"], 0) + 1
        if per_set[slot["set"]] <= _COOLDOWN_MAX_SLOTS:
            kept.append(slot)
    return {"enabled": sec.get("enabled") is True, "slots": kept, "pos": pos, "positions": positions,
            "scale": clamp("scale", 100, 50, 300), "opacity": clamp("opacity", 100, 30, 100),
            "locked": sec.get("locked") is not False,
            "sound": sec.get("sound") is True}  # 알림음 기본 꺼짐(11-05) — 칸마다 울리면 잦다, 민트 강조로 충분


def save_cooldown(data: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    cfg = _read_local_config(path)
    sec = cfg.get("cooldown")
    sec = dict(sec) if isinstance(sec, dict) else {}
    sec.update(data)
    cfg["cooldown"] = sec
    _write_local_config(cfg, path)


def load_boss_bar_overlay(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """보스바 오버레이(보스바 오버레이 명세, 제작자 테스트). {enabled, pos{x,y}|None, scale(%), opacity(%), locked}"""
    sec = _read_local_config(path).get("bossBarOverlay")
    sec = sec if isinstance(sec, dict) else {}
    pos = sec.get("pos")
    pos = {"x": int(pos["x"]), "y": int(pos["y"])} if isinstance(pos, dict) and all(type(pos.get(k)) is int for k in ("x", "y")) else None

    def clamp(key, default, lo, hi):
        value = sec.get(key)
        return max(lo, min(hi, value)) if type(value) is int else default
    scale = clamp("scale", 100, 50, 300)
    if type(sec.get("scale")) is int and sec.get("scaleBase") != 2:
        # 11-05 기본 크기 변경(예전 100% = 360×26 → 새 100% = 640×39): 예전 배율은 같은 높이가 되게 환산(예전 150% → 새 100%)
        scale = max(50, min(300, round(sec["scale"] * 26 / 39)))
    return {"enabled": sec.get("enabled") is True, "pos": pos, "scale": scale,
            "opacity": clamp("opacity", 100, 30, 100), "locked": sec.get("locked") is not False}


def save_boss_bar_overlay(data: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    if "scale" in data:
        data = {**data, "scaleBase": 2}  # 새 기준(640×39 = 100%)으로 저장한 배율
    cfg = _read_local_config(path)
    sec = cfg.get("bossBarOverlay")
    sec = dict(sec) if isinstance(sec, dict) else {}
    sec.update(data)
    cfg["bossBarOverlay"] = sec
    _write_local_config(cfg, path)


def load_boss_dps(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """보스 DPS 오버레이(docs/boss-dps-spec.md, 제작자 전용). {enabled, pos{x,y}|None, scale(%), opacity(%), locked}"""
    sec = _read_local_config(path).get("bossDps")
    sec = sec if isinstance(sec, dict) else {}
    pos = sec.get("pos")
    pos = {"x": pos["x"], "y": pos["y"]} if isinstance(pos, dict) and all(type(pos.get(k)) is int for k in ("x", "y")) else None

    def clamp(key, default, lo, hi):
        value = sec.get(key)
        return max(lo, min(hi, value)) if type(value) is int else default
    return {"enabled": sec.get("enabled") is True, "pos": pos, "scale": clamp("scale", 100, 50, 300),
            "opacity": clamp("opacity", OPACITY_MAX, OPACITY_MIN, OPACITY_MAX), "locked": sec.get("locked") is not False}


def save_boss_dps(data: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    cfg = _read_local_config(path)
    sec = cfg.get("bossDps")
    cfg["bossDps"] = {**(sec if isinstance(sec, dict) else {}), **data}
    _write_local_config(cfg, path)


# ---- 자동 찾기 v2(제작자 테스트판, docs/autofind-v2-creator-spec.md) ----
def _autofind_v2_section(data: dict) -> dict:
    sec = data.get("autofindV2")
    return sec if isinstance(sec, dict) else {}


def load_autofind_v2_enabled(path: Path = LOCAL_CONFIG_PATH) -> bool:
    """제작자 설정 '자동 찾기 v2' 스위치(기본 꺼짐). 바꾸면 다음 실행부터."""
    return _autofind_v2_section(_read_local_config(path)).get("enabled") is True


def save_autofind_v2_enabled(on: bool, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    sec = dict(_autofind_v2_section(data))
    sec["enabled"] = bool(on)
    data["autofindV2"] = sec
    _write_local_config(data, path)


def load_autofind_disabled(path: Path = LOCAL_CONFIG_PATH) -> bool:
    """숨은 비상 값 `autofind.disabled`(문의 응대용·화면 없음, first-use-v3 6절 7) — true면 자동 찾기를 끄고 저장 영역 그대로."""
    sec = _read_local_config(path).get("autofind")
    return isinstance(sec, dict) and sec.get("disabled") is True


def load_autofind_fixed(path: Path = LOCAL_CONFIG_PATH) -> list[str]:
    """직접 지정 고정 항목(autofindV2.fixed) — 기능 화면에서 직접 지정한 기능은 자동이 덮지 않는다(다음 실행에도)."""
    fixed = _autofind_v2_section(_read_local_config(path)).get("fixed")
    return [k for k in fixed if isinstance(k, str)] if isinstance(fixed, list) else []


def save_autofind_fixed(keys, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    sec = dict(_autofind_v2_section(data))
    sec["fixed"] = sorted(set(keys))
    data["autofindV2"] = sec
    _write_local_config(data, path)


def save_autofind_v2_use(key: str, on: bool, path: Path = LOCAL_CONFIG_PATH) -> None:
    """v2 사용 값 한 개(2.1절) — 저장 영역은 건드리지 않는다."""
    data = _read_local_config(path)
    sec = dict(_autofind_v2_section(data))
    use = dict(sec.get("use") or {}) if isinstance(sec.get("use"), dict) else {}
    use[key] = bool(on)
    sec["use"] = use
    data["autofindV2"] = sec
    _write_local_config(data, path)


def load_debuff_boss_only(path: Path = LOCAL_CONFIG_PATH) -> bool:
    """디버프 오버레이를 보스바가 보일 때만 표시(기본 켬, 2026-11-06). 보스 체력바 영역이 없으면 항상 표시."""
    s = _read_local_config(path).get("overlay") or {}
    return not isinstance(s, dict) or s.get("debuffBossOnly", True) is not False


def set_debuff_boss_only(on: bool, path: Path = LOCAL_CONFIG_PATH) -> None:
    _set_overlay_value("debuffBossOnly", bool(on), path)


def load_debuff_display_mode(path: Path = LOCAL_CONFIG_PATH) -> str:
    """디버프 오버레이 표시 방식: 'missing'(안 걸린 것, 기본) | 'all'(한눈에 보기 — 0.50.0 모든 사용자 베타).
    예전 'applied'(걸린 것 + 시간, 0.50.0에서 한눈에 보기에 합침)는 'all'로 읽는다 — 설정 동기화로 받은 옛 값도 같은 규칙."""
    s = _read_local_config(path).get("overlay") or {}
    mode = s.get("debuffDisplay") if isinstance(s, dict) else None
    if mode == "applied":
        return "all"
    return mode if mode in ("missing", "all") else "missing"


def set_debuff_display_mode(mode: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    mode = "all" if mode == "applied" else mode
    _set_overlay_value("debuffDisplay", mode if mode in ("missing", "all") else "missing", path)


# ---- 잡담 기능 추천·디스코드 권유(잡담 명세 17절, 0.47.0) — 설정 동기화 대상 ----
def load_discord_invite(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """{'joined': bool, 'declinedAt': 초, 'shownAt': 초}."""
    value = _read_local_config(path).get("discordInvite")
    return dict(value) if isinstance(value, dict) else {}


def save_discord_invite(path: Path = LOCAL_CONFIG_PATH, **changes) -> None:
    data = _read_local_config(path)
    value = data.get("discordInvite")
    value = dict(value) if isinstance(value, dict) else {}
    value.update(changes)
    data["discordInvite"] = value
    _write_local_config(data, path)


def load_login_invite(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """잡담 로그인 권유 기록(잡담 명세 17.8, 0.52.0) {'declinedAt': 초, 'shownAt': 초} — 설정 동기화 대상(디스코드 권유와 같음)."""
    value = _read_local_config(path).get("loginInvite")
    return dict(value) if isinstance(value, dict) else {}


def save_login_invite(path: Path = LOCAL_CONFIG_PATH, **changes) -> None:
    data = _read_local_config(path)
    value = data.get("loginInvite")
    value = dict(value) if isinstance(value, dict) else {}
    value.update(changes)
    data["loginInvite"] = value
    _write_local_config(data, path)


def load_dialogue_tip_day(path: Path = LOCAL_CONFIG_PATH) -> str | None:
    value = _read_local_config(path).get("dialogueTips")
    day = value.get("day") if isinstance(value, dict) else None
    return day if isinstance(day, str) else None


def save_dialogue_tip_day(day: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    value = data.get("dialogueTips")
    value = dict(value) if isinstance(value, dict) else {}
    if value.get("day") == day:
        return
    value["day"] = day
    data["dialogueTips"] = value
    _write_local_config(data, path)


def load_blocked_closed(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """막혔을 때 카드를 ✕로 닫은 날 {이유: 'YYYY-MM-DD'} — 같은 이유는 그날 다시 안 띄움(이 PC 것)."""
    value = (_read_local_config(path).get("general") or {}).get("blockedClosed")
    return {k: v for k, v in value.items() if isinstance(v, str)} if isinstance(value, dict) else {}


def save_blocked_closed(reason: str, day: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    save_general_value("blockedClosed", {**load_blocked_closed(path), reason: day}, path)


def load_failing_asked(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """잡담 콕 집어 묻기(17.7)를 기능별로 마지막에 물은 날 {기능: 'YYYY-MM-DD'} — 같은 기능은 하루 1번까지."""
    value = _read_local_config(path).get("dialogueTips")
    asked = value.get("asked") if isinstance(value, dict) else None
    return {k: v for k, v in asked.items() if isinstance(v, str)} if isinstance(asked, dict) else {}


def save_failing_asked(feature: str, day: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    value = data.get("dialogueTips")
    value = dict(value) if isinstance(value, dict) else {}
    asked = value.get("asked")
    asked = dict(asked) if isinstance(asked, dict) else {}
    asked[feature] = day
    value["asked"] = asked
    data["dialogueTips"] = value
    _write_local_config(data, path)


def load_opened_tools(path: Path = LOCAL_CONFIG_PATH) -> set[str]:
    """한 번이라도 연 도구 화면(메모·계산기·그림대화 만들기·서버별 채널 상태, 17.3)."""
    value = _read_local_config(path).get("openedTools")
    return {k for k, v in value.items() if v is True} if isinstance(value, dict) else set()


def mark_tool_opened(key: str, path: Path = LOCAL_CONFIG_PATH) -> bool:
    """처음 열 때만 기록(이미 있으면 쓰지 않음). 기록했으면 True."""
    data = _read_local_config(path)
    value = data.get("openedTools")
    value = dict(value) if isinstance(value, dict) else {}
    if value.get(key) is True:
        return False
    value[key] = True
    data["openedTools"] = value
    _write_local_config(data, path)
    return True


# ---- 알람(편의기능 › 알람, docs/alarm-spec.md, 0.48.0) — 설정 동기화 대상 ----
def load_alarms(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """{enabled, items[list of dict], overlay{show, pos{x,y}|None, scale, opacity, locked}, erinnOffsetMinutes}.
    erinnOffsetMinutes: 에린 시각 사용자 보정(에린 분, −180~180, 10분 단위 — docs/alarm-spec.md 6절, 제작자 화면에서만 바꿈)."""
    sec = _read_local_config(path).get("alarms")
    sec = sec if isinstance(sec, dict) else {}
    items = sec.get("items")
    ov = sec.get("overlay")
    ov = ov if isinstance(ov, dict) else {}
    pos = ov.get("pos")
    pos = {"x": int(pos["x"]), "y": int(pos["y"])} if isinstance(pos, dict) and all(type(pos.get(k)) is int for k in ("x", "y")) else None

    def clamp(key, default, lo, hi):
        value = ov.get(key)
        return max(lo, min(hi, value)) if type(value) is int else default
    offset = sec.get("erinnOffsetMinutes")
    offset = max(-180, min(180, offset // 10 * 10)) if type(offset) is int else 0
    return {"enabled": sec.get("enabled") is not False, "erinnOffsetMinutes": offset,
            "items": [d for d in items if isinstance(d, dict)] if isinstance(items, list) else [],
            "overlay": {"show": ov.get("show") is True, "pos": pos, "scale": clamp("scale", 100, 50, 300),
                        "opacity": clamp("opacity", 100, 30, 100), "locked": ov.get("locked") is not False}}


ERINN_OFFSET_RESET = 1   # 기본 보정 45초 → 0초(12-12): 저장된 사용자 보정을 한 번 0으로(−30이 겹치면 30분 늦어짐)


def reset_erinn_offset_once(path: Path = LOCAL_CONFIG_PATH) -> bool:
    """alarms.erinnOffsetReset이 ERINN_OFFSET_RESET보다 작으면 erinnOffsetMinutes를 0으로 하고 표시를 남김(한 번만 —
    그 뒤 제작자가 다시 맞춘 값은 그대로). 바꿨으면 True."""
    cfg = _read_local_config(path)
    sec = cfg.get("alarms")
    sec = dict(sec) if isinstance(sec, dict) else {}
    done = sec.get("erinnOffsetReset")
    if type(done) is int and done >= ERINN_OFFSET_RESET:
        return False
    sec["erinnOffsetMinutes"] = 0
    sec["erinnOffsetReset"] = ERINN_OFFSET_RESET
    cfg["alarms"] = sec
    _write_local_config(cfg, path)
    return True


def save_alarms(*, enabled: bool | None = None, items: list | None = None, overlay: dict | None = None,
                erinn_offset: int | None = None, path: Path = LOCAL_CONFIG_PATH) -> None:
    cfg = _read_local_config(path)
    sec = cfg.get("alarms")
    sec = dict(sec) if isinstance(sec, dict) else {}
    if enabled is not None:
        sec["enabled"] = bool(enabled)
    if items is not None:
        sec["items"] = list(items)
    if erinn_offset is not None:
        sec["erinnOffsetMinutes"] = int(erinn_offset)
    if overlay is not None:
        ov = sec.get("overlay")
        ov = dict(ov) if isinstance(ov, dict) else {}
        ov.update(overlay)
        sec["overlay"] = ov
    cfg["alarms"] = sec
    _write_local_config(cfg, path)


# ---- 제작 재료 계산기(docs/craft-material-calculator-spec.md, 0.50.0) — 설정 내보내기·동기화 대상 ----
def load_craft_owned(path: Path = LOCAL_CONFIG_PATH) -> dict[str, int]:
    """재료 이름별 보유 개수(무기끼리 공유). 0·잘못된 값은 빼고 돌려준다."""
    raw = _read_local_config(path).get("craftOwned")
    if not isinstance(raw, dict):
        return {}
    out = {}
    for name, value in raw.items():
        if isinstance(name, str) and isinstance(value, int) and not isinstance(value, bool) and 0 < value <= 9999:
            out[name] = value
    return out


def set_craft_owned(name: str, count: int, path: Path = LOCAL_CONFIG_PATH) -> None:
    """재료 하나의 보유 개수(0~9999). 0이면 지운다."""
    data = _read_local_config(path)
    owned = data.get("craftOwned") if isinstance(data.get("craftOwned"), dict) else {}
    count = max(0, min(9999, int(count)))
    if count:
        owned[name] = count
    else:
        owned.pop(name, None)
    data["craftOwned"] = owned
    _write_local_config(data, path)


def load_craft_hide_done(path: Path = LOCAL_CONFIG_PATH) -> bool:
    raw = _read_local_config(path).get("craftCalculator")
    return isinstance(raw, dict) and raw.get("hideDone") is True


def set_craft_hide_done(on: bool, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    sec = data.get("craftCalculator") if isinstance(data.get("craftCalculator"), dict) else {}
    sec["hideDone"] = bool(on)
    data["craftCalculator"] = sec
    _write_local_config(data, path)


def load_craft_choice(series: str, item: str, parts: int, default_processes: int,
                      path: Path = LOCAL_CONFIG_PATH) -> tuple[list[bool], int]:
    """공정형 세트(더스크 바운드)의 체크한 부위·공정 횟수(명세 5절, config craftChoice). 없으면 모두 체크·기본 공정."""
    raw = _read_local_config(path).get("craftChoice")
    sec = raw.get(series, {}).get(item) if isinstance(raw, dict) and isinstance(raw.get(series), dict) else None
    checked = [True] * parts
    processes = default_processes
    if isinstance(sec, dict):
        got = sec.get("parts")
        if isinstance(got, list) and len(got) == parts and all(isinstance(v, bool) for v in got):
            checked = list(got)
        p = sec.get("processes")
        if isinstance(p, int) and not isinstance(p, bool) and 1 <= p <= 30:
            processes = p
    return checked, processes


def set_craft_choice(series: str, item: str, parts: list[bool], processes: int, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    raw = data.get("craftChoice") if isinstance(data.get("craftChoice"), dict) else {}
    sec = raw.get(series) if isinstance(raw.get(series), dict) else {}
    sec[item] = {"parts": [bool(v) for v in parts], "processes": max(1, min(30, int(processes)))}
    raw[series] = sec
    data["craftChoice"] = raw
    _write_local_config(data, path)


def load_craft_last(path: Path = LOCAL_CONFIG_PATH) -> tuple[str, dict[str, str]]:
    """제작 재료 계산기 마지막 선택: (시리즈 이름, {시리즈: 장비 이름})."""
    raw = _read_local_config(path).get("craftCalculator")
    if not isinstance(raw, dict):
        return "", {}
    items = raw.get("lastItem") if isinstance(raw.get("lastItem"), dict) else {}
    return (raw.get("lastSeries") if isinstance(raw.get("lastSeries"), str) else "",
            {k: v for k, v in items.items() if isinstance(k, str) and isinstance(v, str)})


def set_craft_last(series: str, item: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    sec = data.get("craftCalculator") if isinstance(data.get("craftCalculator"), dict) else {}
    items = sec.get("lastItem") if isinstance(sec.get("lastItem"), dict) else {}
    items[series] = item
    sec["lastSeries"], sec["lastItem"] = series, items
    data["craftCalculator"] = sec
    _write_local_config(data, path)


# ---- 음악 버프 계산기(docs/music-buff-calculator-spec.md, 0.52.0) — 설정 내보내기·동기화 대상 ----
def load_music_buff(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """입력 원본(dict). 표에 없는 값 정리는 계산 쪽 `market.music_buff.normalize`가 한다."""
    raw = _read_local_config(path).get("musicBuff")
    return raw if isinstance(raw, dict) else {}


def save_music_buff(state: dict, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    data["musicBuff"] = state
    _write_local_config(data, path)


# ---- 사용 기능 보고(docs/account-management-spec.md 3.4.2, 사용자 결정 11-18) — 설정 동기화 대상 ----
def load_feature_usage(path: Path = LOCAL_CONFIG_PATH) -> dict[str, str]:
    from .feature_usage import clean
    return clean(_read_local_config(path).get("featureUsage"))


def save_feature_usage(updates: dict[str, str], path: Path = LOCAL_CONFIG_PATH) -> None:
    """{키: 날짜}를 featureUsage에 더한다(다른 키는 그대로)."""
    data = _read_local_config(path)
    sec = data.get("featureUsage") if isinstance(data.get("featureUsage"), dict) else {}
    sec = dict(sec)
    sec.update(updates)
    data["featureUsage"] = sec
    _write_local_config(data, path)


# ---- 요리 즐겨찾기(docs/cooking-spec.md 3절, 사용자 결정 11-21) — 요리 이름 목록(추가 순서), 설정 내보내기·동기화 대상 ----
def load_cooking_favorites(path: Path = LOCAL_CONFIG_PATH) -> list[str]:
    raw = _read_local_config(path).get("cooking")
    favs = raw.get("favorites") if isinstance(raw, dict) else None
    return [n for n in favs if isinstance(n, str)] if isinstance(favs, list) else []


def load_cooking_last_dish(path: Path = LOCAL_CONFIG_PATH) -> str | None:
    """마지막으로 고른 요리 이름(사용자 보고 11-21 — 다음 실행에 그대로)."""
    raw = _read_local_config(path).get("cooking")
    name = raw.get("lastDish") if isinstance(raw, dict) else None
    return name if isinstance(name, str) and name else None


def save_cooking_last_dish(name: str, path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    raw = data.get("cooking") if isinstance(data.get("cooking"), dict) else {}
    data["cooking"] = {**raw, "lastDish": str(name)}
    _write_local_config(data, path)


def load_cooking_overlay_on(path: Path = LOCAL_CONFIG_PATH) -> bool:
    """'게임 위에 이 바 띄우기' 켬 상태(cooking.overlay.on, 사용자 보고 11-21)."""
    raw = _read_local_config(path).get("cooking")
    sec = raw.get("overlay") if isinstance(raw, dict) and isinstance(raw.get("overlay"), dict) else {}
    return sec.get("on") is True


def save_cooking_favorites(names: list[str], path: Path = LOCAL_CONFIG_PATH) -> None:
    data = _read_local_config(path)
    raw = data.get("cooking") if isinstance(data.get("cooking"), dict) else {}
    data["cooking"] = {**raw, "favorites": [str(n) for n in names]}
    _write_local_config(data, path)


# ---- 요리 계산기(docs/cooking-spec.md 6절) — 게임 위 비율 바 위치·배율·잠금(설정 동기화 대상, 위치는 해상도별 규칙) ----
COOKING_OPACITY_DEFAULT = 50   # 처음부터 게임 게이지가 비쳐 보이게(사용자 11-24)
def load_cooking_overlay(path: Path = LOCAL_CONFIG_PATH) -> dict:
    raw = _read_local_config(path).get("cooking")
    sec = raw.get("overlay") if isinstance(raw, dict) and isinstance(raw.get("overlay"), dict) else {}
    pos = sec.get("pos")
    if not (isinstance(pos, dict) and all(type(pos.get(k)) is int for k in ("x", "y"))):
        pos = None
    scale = sec.get("scale")
    # 저장된 배율이 없으면 None — 첫 크기는 화면 배율로 정한다(cooking_tab, 게임 바 물리 245×10)
    scale = float(scale) if isinstance(scale, (int, float)) and not isinstance(scale, bool) and 0.5 <= scale <= 3.0 else None
    # 바 불투명도(사용자 11-24 '게임바를 완전히 가려서 차는 걸 볼 수 없어' — 0.56.1): 20~100 %, 없거나 잘못되면 50
    opacity = sec.get("opacity")
    opacity = (opacity if type(opacity) is int and OPACITY_MIN <= opacity <= OPACITY_MAX
               else COOKING_OPACITY_DEFAULT)
    return {"pos": pos, "scale": scale, "locked": sec.get("locked") is True, "opacity": opacity}


def save_cooking_overlay(path: Path = LOCAL_CONFIG_PATH, **fields) -> None:
    """pos({x, y})·scale·locked·opacity 중 준 것만 바꾼다."""
    data = _read_local_config(path)
    raw = data.get("cooking") if isinstance(data.get("cooking"), dict) else {}
    sec = dict(raw.get("overlay") or {}) if isinstance(raw.get("overlay"), dict) else {}
    sec.update(fields)
    data["cooking"] = {**raw, "overlay": sec}
    _write_local_config(data, path)


# ---- 캐릭터·데스크톱 펫(docs/character-pet-spec.md) — 설정 동기화 대상(구석 위치는 해상도별 규칙) ----
def _character(path: Path) -> dict:
    raw = _read_local_config(path).get("character")
    return raw if isinstance(raw, dict) else {}


def load_pet_on(path: Path = LOCAL_CONFIG_PATH) -> bool:
    """'화면에 캐릭터 띄우기'(기본 꺼짐)."""
    return _character(path).get("pet") is True


def load_pet_corner(path: Path = LOCAL_CONFIG_PATH) -> tuple[int, int] | None:
    """게임 중 앉아 있을 구석(발 밑 가운데, 끌어서 정함). 없으면 None(바닥 오른쪽 끝)."""
    pos = _character(path).get("corner")
    if isinstance(pos, dict) and all(type(pos.get(k)) is int for k in ("x", "y")):
        return pos["x"], pos["y"]
    return None


def load_affinity(key: str, path: Path = LOCAL_CONFIG_PATH) -> dict:
    raw = _character(path).get("affinity")
    item = raw.get(key) if isinstance(raw, dict) else None
    return item if isinstance(item, dict) else {}


def load_affinity_rules(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """호감도 숫자 덮어쓰기(명세 3절 3번 — 설정 값으로 빼 둠). 없으면 {}(기본 규칙)."""
    raw = _character(path).get("rules")
    return raw if isinstance(raw, dict) else {}


def load_pet_idle(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """서서 대기 동작(아리아 머리 쓰다듬기) 시간 덮어쓰기 {gap: [최소, 최대]초, laps: [최소, 최대]} — 없으면 {}(8~15초·1~2바퀴)."""
    raw = _character(path).get("idle")
    return raw if isinstance(raw, dict) else {}


def load_alert_character_voice(path: Path = LOCAL_CONFIG_PATH) -> bool:
    """동행 탭 '캐릭터 목소리로 알림'(기본 켬, docs/alert-voice-split-spec.md 12-20) — 끄면 고른 캐릭터·펫은 그대로, 알림만 기본 녹음."""
    return _character(path).get("alertCharacterVoice") is not False


def load_alert_voice_pack(path: Path | None = None) -> str:
    """알림 소리에 쓸 팩 — 고른 캐릭터 팩(load_voice_pack)인데 '캐릭터 목소리로 알림'을 끄면 ""(기본 녹음).
    카드 인사·대사 목소리·펫은 load_voice_pack 그대로. (path 없으면 인자 없이 불러 테스트의 load_voice_pack 대역도 그대로 통함)"""
    pack = load_voice_pack() if path is None else load_voice_pack(path)
    return pack if pack and (load_alert_character_voice() if path is None else load_alert_character_voice(path)) else ""


def load_voice_lines(path: Path = LOCAL_CONFIG_PATH) -> bool:
    """'대사 목소리'(기본 켬) — 끄면 펫 말풍선만, 알림 목소리에는 영향 없음."""
    return _character(path).get("voiceLines") is not False


def load_minigame_ask(path: Path = LOCAL_CONFIG_PATH) -> bool:
    """'미니게임 부탁'(기본 켬) — 동행이 하루 한 번 저절로 부탁하는지."""
    return _character(path).get("minigameAsk") is not False


def load_minigame_ask_day(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """그날 부탁 상태(minigame/daily.Day) — 없으면 {}."""
    raw = _character(path).get("minigameAskDay")
    return raw if isinstance(raw, dict) else {}


def load_minigame_plays(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """게임마다 얼마나 했는지(minigame/plays.py) — 없으면 {}."""
    raw = _character(path).get("minigamePlays")
    return raw if isinstance(raw, dict) else {}


def load_outfit(key: str, path: Path = LOCAL_CONFIG_PATH) -> str:
    """그 캐릭터가 입은 옷 key(착장 — 기획 11-25). 없으면 ""(기본 옷)."""
    raw = _character(path).get("outfit")
    value = raw.get(key) if isinstance(raw, dict) else None
    return value if isinstance(value, str) else ""


def load_stickers(key: str, path: Path = LOCAL_CONFIG_PATH) -> dict:
    """그 캐릭터 스티커 칸 {"count": int, "got": bool}(character/stickers.py) — 없으면 {}."""
    raw = _character(path).get("stickers")
    item = raw.get(key) if isinstance(raw, dict) else None
    return item if isinstance(item, dict) else {}


def load_sticker_folder(path: Path = LOCAL_CONFIG_PATH) -> str:
    """스티커를 마지막으로 저장한 폴더(이 PC 것 — cloud_sync에서 뺌). 없으면 ""."""
    v = _character(path).get("stickerFolder")
    return v if isinstance(v, str) else ""


def load_character_test_backup(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """동행 탭 '시험'(제작자, 기획 12-03 8-2절) — 처음 맞추기 직전의 캐릭터별 {"affinity": dict, "outfit": str}. 되돌리면 지움."""
    raw = _character(path).get("testBackup")
    return {k: dict(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, dict)} if isinstance(raw, dict) else {}


def load_pet_last_seen(path: Path = LOCAL_CONFIG_PATH) -> str:
    """마지막으로 앱을 켠 날(YYYY-MM-DD) — '오랜만에 켰을 때' 인사."""
    v = _character(path).get("lastSeen")
    return v if isinstance(v, str) else ""


def save_character(path: Path = LOCAL_CONFIG_PATH, **fields) -> None:
    """pet(bool)·corner({x, y})·lastSeen 중 준 것만, affinity=(key, dict)면 그 캐릭터 호감도만, outfit=(key, 옷 key)면 그 캐릭터 옷만,
    stickers=(key, dict)면 그 캐릭터 스티커 칸만 바꾼다."""
    data = _read_local_config(path)
    sec = dict(_character(path))
    outfit = fields.pop("outfit", None)
    if outfit is not None:   # (캐릭터 key, 옷 key) — 그 캐릭터 옷만 바꿈
        table = dict(sec.get("outfit") or {}) if isinstance(sec.get("outfit"), dict) else {}
        table[outfit[0]] = outfit[1]
        sec["outfit"] = table
    affinity = fields.pop("affinity", None)
    if affinity is not None:
        key, value = affinity
        table = dict(sec.get("affinity") or {}) if isinstance(sec.get("affinity"), dict) else {}
        table[key] = value
        sec["affinity"] = table
    stickers = fields.pop("stickers", None)
    if stickers is not None:
        table = dict(sec.get("stickers") or {}) if isinstance(sec.get("stickers"), dict) else {}
        table[stickers[0]] = stickers[1]
        sec["stickers"] = table
    sec.update(fields)
    data["character"] = sec
    _write_local_config(data, path)


def load_part_time_job(path: Path = LOCAL_CONFIG_PATH) -> dict:
    """알바 탭(docs/part-time-job-helper-spec.md 12-18, 제작자 전용): {course, overlay{show, locked, fontSize, pos{x,y,w}|None}}."""
    sec = _read_local_config(path).get("partTimeJob")
    sec = sec if isinstance(sec, dict) else {}
    ov = sec.get("overlay")
    ov = ov if isinstance(ov, dict) else {}
    pos = ov.get("pos")
    pos = ({k: int(pos[k]) for k in ("x", "y", "w")}
           if isinstance(pos, dict) and all(type(pos.get(k)) is int for k in ("x", "y", "w")) else None)
    font = ov.get("fontSize")
    course = sec.get("course")
    return {"course": course if isinstance(course, str) else None,
            "overlay": {"show": ov.get("show") is True, "locked": ov.get("locked") is not False,
                        "fontSize": max(8, min(48, font)) if type(font) is int else 14, "pos": pos}}


def save_part_time_job(*, course: str | None = None, overlay: dict | None = None,
                       path: Path = LOCAL_CONFIG_PATH) -> None:
    cfg = _read_local_config(path)
    sec = cfg.get("partTimeJob")
    sec = dict(sec) if isinstance(sec, dict) else {}
    if course is not None:
        sec["course"] = course
    if overlay is not None:
        ov = sec.get("overlay")
        ov = dict(ov) if isinstance(ov, dict) else {}
        ov.update(overlay)
        sec["overlay"] = ov
    cfg["partTimeJob"] = sec
    _write_local_config(cfg, path)
