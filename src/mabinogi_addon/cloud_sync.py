"""설정 동기화(서버) — 계정 관리 명세 3.3. 로그인한 사용자만, 작업 스레드에서.

코드 → 런타임 동작:
- 올릴 묶음 = `config.export_bundle`과 같은 ZIP(설정 + 직접 집은 아이콘)에서 **PC마다 다른 값**을 뺀 것 + `sync.json`(해상도·PC 이름).
- 바뀌었는지는 '뺀 뒤 내용'의 해시로 본다 → 동기화 기록·자동 찾기 지난 자리처럼 빼는 값만 바뀐 저장은 올리지 않는다.
- 받을 때: 이 PC의 빼는 값은 그대로 두고, **해상도가 다르면 위치 값(오버레이·읽기 영역·창 위치·직접 지정 고정)도 이 PC 것 유지**,
  그 뒤 `config.import_bundle`(가져오기와 같은 검사 — 비밀값·장치 값 유지, 아이콘 경로 확인)로 적용한다.
- 동기화 기록: config `settingsSync {enabled, rev, hash, at, device}` — 마지막으로 서버와 맞춘 rev와 그때 내용 해시.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import time
import zipfile
from pathlib import Path

from . import config, paths

MAX_BYTES = 2 * 1024 * 1024  # 서버 상한(명세 3.3 제안)
SYNC_KEY = "settingsSync"
META_NAME = "sync.json"
# 빼는 값(명세 3.3): 비밀·장치 값(_SECRET_KEYS·_MACHINE_KEYS — export가 이미 뺌) + 아래
# 최적화 사용 요약(봇 !현황 보기용, 사용자 12-16): 올릴 묶음에만 넣고 지문·받아 적용에선 뺌(PC마다 달라 지문에 넣으면
# 두 PC가 서로 '바뀜'으로 보고 번갈아 올림). 원본 optimizationSelection(_MACHINE_KEYS)은 그대로 안 올림.
USAGE_KEY = "optimizationUsage"
USAGE_BOOLS = ("cpu", "priority", "tcp", "rss", "auto", "advanced", "graphics")
EXCLUDE_TOP = ("installId", "discordUser", "discordAccount", SYNC_KEY, USAGE_KEY)
EXCLUDE_NESTED = {"general": ("lastSeenVersion", "firstUse", "firstUseGuideShown", "tourShown",
                              "nonKoreanNoticeShown", "blockedClosed"),  # 해외 클라이언트 안내를 본 기록 — 이 PC 것(11-18)
                  "autofindV2": ("last",),
                  "character": ("stickerFolder",)}   # 스티커를 저장한 폴더 — PC마다 다른 경로
# 해상도가 다르면 이 PC 것을 유지하는 값 — 좌표 dict({x, y}·{x, y, w, h}) 전부 + 직접 지정 고정 목록(영역과 한 묶음)
POSITION_LISTS = {"autofindV2": ("fixed",)}


# ---- 내용 다루기(순수) ----------------------------------------------------------------------------
def strip_for_sync(doc: dict) -> dict:
    """올릴 설정에서 PC마다 다른 값을 뺀다."""
    # 비밀값·장치 값(config._LOCAL_ONLY_KEYS)은 내보내기가 이미 빼므로 지문에서도 뺀다 — 서버 묶음 지문과 같은 계산(0.48.0)
    out = {k: copy.deepcopy(v) for k, v in doc.items() if k not in EXCLUDE_TOP and k not in config._LOCAL_ONLY_KEYS}
    for section, keys in EXCLUDE_NESTED.items():
        sec = out.get(section)
        if isinstance(sec, dict):
            out[section] = {k: v for k, v in sec.items() if k not in keys}
    gen = out.get("general")
    if isinstance(gen, dict) and "gameExe" in gen:  # 게임이 아닌 이름(앱 자신·브라우저 등)은 올리지 않음
        from .system.window_watcher import is_acceptable_game_exe
        if not (isinstance(gen["gameExe"], str) and is_acceptable_game_exe(gen["gameExe"])):
            out["general"] = {k: v for k, v in gen.items() if k != "gameExe"}
    return out


def _is_geometry(value) -> bool:
    return (isinstance(value, dict) and {"x", "y"} <= value.keys() and set(value) <= {"x", "y", "w", "h"}
            and all(isinstance(value[k], (int, float)) and not isinstance(value[k], bool) for k in value))


def _has_geometry(value) -> bool:
    if _is_geometry(value):
        return True
    if isinstance(value, dict):
        return any(_has_geometry(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_geometry(v) for v in value)
    return False


_MISSING = object()


def _keep_local_positions(incoming, local):
    """incoming 안의 좌표 값을 local 것으로(없으면 뺀다). 좌표가 섞인 목록은 길이가 다르면 local 목록 통째로."""
    if _is_geometry(incoming):
        return copy.deepcopy(local) if _is_geometry(local) else _MISSING
    if isinstance(incoming, dict):
        out = {}
        for key, value in incoming.items():
            got = _keep_local_positions(value, local.get(key, _MISSING) if isinstance(local, dict) else _MISSING)
            if got is not _MISSING:
                out[key] = got
        if isinstance(local, dict):  # 이 PC에만 있는 좌표(예: 이 PC에서만 옮긴 오버레이)도 유지
            for key, value in local.items():
                if key not in out and _is_geometry(value):
                    out[key] = copy.deepcopy(value)
        return out
    if isinstance(incoming, list) and _has_geometry(incoming):
        if isinstance(local, list) and len(local) == len(incoming):
            kept = [_keep_local_positions(a, b) for a, b in zip(incoming, local)]
            return [v for v in kept if v is not _MISSING]
        return copy.deepcopy(local) if isinstance(local, list) else _MISSING
    return copy.deepcopy(incoming)


def merge_incoming(incoming: dict, local: dict, *, same_resolution: bool) -> dict:
    """받은 설정 + 이 PC의 빼는 값(+해상도가 다르면 위치 값) → 적용할 설정."""
    merged = strip_for_sync(incoming)
    if not same_resolution:
        merged = _keep_local_positions(merged, local)
        if merged is _MISSING:
            merged = {}
        for section, keys in POSITION_LISTS.items():
            for key in keys:
                sec_local = local.get(section) if isinstance(local.get(section), dict) else {}
                sec = merged.setdefault(section, {}) if isinstance(merged.get(section, {}), dict) else None
                if sec is None:
                    continue
                if key in sec_local:
                    sec[key] = copy.deepcopy(sec_local[key])
                else:
                    sec.pop(key, None)
    for key in EXCLUDE_TOP:
        if key in local:
            merged[key] = copy.deepcopy(local[key])
    for section, keys in EXCLUDE_NESTED.items():
        sec_local = local.get(section)
        if not isinstance(sec_local, dict):
            continue
        sec = merged.get(section)
        sec = dict(sec) if isinstance(sec, dict) else {}
        for key in keys:
            if key in sec_local:
                sec[key] = copy.deepcopy(sec_local[key])
        if sec or section in merged:   # 받은 설정에 없던 칸을 빈 칸으로 만들지 않음
            merged[section] = sec
    _keep_local_game_exe(merged, incoming, local)
    from .feature_usage import keep_local
    keep_local(merged, local)  # 사용 기능 날짜(명세 3.4.2): 올리긴 하지만 받을 때는 이 PC 값 유지
    return merged


def _keep_local_game_exe(merged: dict, incoming: dict, local: dict) -> None:
    """게임창 등록(gameExe, 실행파일 이름 — PC마다 같음)은 따라온다(0.46.0). 받은 값이 없거나 게임이 아닌
    이름(브라우저·탐색기·메신저·앱 자신)이면 무시하고 이 PC 값을 그대로 둔다(없으면 넣지도 지우지도 않음)."""
    from .system.window_watcher import is_acceptable_game_exe
    inc = (incoming.get("general") or {}).get("gameExe") if isinstance(incoming.get("general"), dict) else None
    if isinstance(inc, str) and is_acceptable_game_exe(inc):
        return
    loc = (local.get("general") or {}).get("gameExe") if isinstance(local.get("general"), dict) else None
    gen = merged.get("general")
    gen = dict(gen) if isinstance(gen, dict) else {}
    if loc is not None:
        gen["gameExe"] = copy.deepcopy(loc)
    else:
        gen.pop("gameExe", None)
    if gen or "general" in merged:
        merged["general"] = gen


def content_hash(doc: dict, assets: list[tuple[str, int]]) -> str:
    """빼는 값을 뺀 설정 + 아이콘 파일(이름·크기)로 만든 지문 — 바뀌었는지 판단."""
    h = hashlib.sha256(json.dumps(strip_for_sync(doc), ensure_ascii=False, sort_keys=True).encode("utf-8"))
    for name, size in sorted(assets):
        h.update(f"\n{name}:{size}".encode("utf-8"))
    return h.hexdigest()


def blob_hash(blob: bytes) -> str | None:
    """서버 묶음의 내용 지문(이 PC `local_state`의 지문과 같은 계산 — 설정은 빼는 값을 뺀 것, 아이콘은 이름·크기)."""
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            doc = json.loads(z.read(config._BUNDLE_CONFIG_NAME).decode("utf-8"))
            assets = [(i.filename[len(config._BUNDLE_USERDATA_PREFIX):], i.file_size) for i in z.infolist()
                      if i.filename.startswith(config._BUNDLE_USERDATA_PREFIX) and not i.filename.endswith("/")]
    except Exception:  # noqa: BLE001
        return None
    return content_hash(doc, assets) if isinstance(doc, dict) else None


# ---- 동기화 기록 ----------------------------------------------------------------------------------
def record(raw: dict) -> dict:
    sec = raw.get(SYNC_KEY)
    return dict(sec) if isinstance(sec, dict) else {}


def enabled(raw: dict) -> bool:
    """로그인하면 기본 켬(명세 3.3)."""
    return record(raw).get("enabled", True) is not False


def save_record(path: Path = None, **values) -> None:
    path = config.LOCAL_CONFIG_PATH if path is None else path
    with config._CONFIG_LOCK:  # 작업 스레드가 주인인 칸 — 화면 스레드의 옛 내용 쓰기가 되돌리지 못하게(0.48.0)
        sec = record(config._read_local_config(path))
        sec.update(values)
        config.write_owned_section(SYNC_KEY, sec, path)


# ---- 묶음 만들기·적용(작업 스레드) -------------------------------------------------------------------
def _assets(user_dir: Path) -> list[tuple[str, int]]:
    out = []
    for path in config._iter_user_files(user_dir, ""):
        out.append((path.relative_to(user_dir).as_posix(), path.stat().st_size))
    return out


def local_state(path: Path = None, user_dir: Path = None) -> tuple[dict, str]:
    """(설정 원본, 지금 내용 지문)."""
    path = config.LOCAL_CONFIG_PATH if path is None else path
    user_dir = paths.user_data_dir() if user_dir is None else Path(user_dir)
    raw = config._read_local_config(path)
    return raw, content_hash(raw, _assets(user_dir))


def optimization_usage(path: Path) -> dict:
    """최적화 탭 선택 요약 — 켜고 끈 값(bool)과 CPU 배치 이름만. 어댑터 이름(PC 특정 가능)·코어 수는 뺌.
    탭을 한 번도 안 연 사용자는 {}."""
    selection = config.load_optimization_selection(path)
    usage = {k: selection[k] for k in USAGE_BOOLS if k in selection}
    if "layout" in selection:
        usage["layout"] = selection["layout"]
    return usage


def _with_usage(strip, usage: dict):
    """내보낼 설정에 빼는 값 빼기 + 최적화 요약 넣기(transform)."""
    return lambda doc: {**strip(doc), USAGE_KEY: usage}


def build_blob(path: Path = None, user_dir: Path = None, *, resolution: str, device: str, app_version: str = "") -> tuple[bytes, str]:
    """올릴 ZIP(빼는 값 없음 + sync.json)과 내용 지문. 2MB를 넘으면 ValueError."""
    path = config.LOCAL_CONFIG_PATH if path is None else path
    user_dir = paths.user_data_dir() if user_dir is None else Path(user_dir)
    raw, digest = local_state(path, user_dir)
    blob = config.export_bundle_bytes(path, user_dir, transform=_with_usage(strip_for_sync, optimization_usage(path)),
                                      extra={META_NAME: json.dumps({"resolution": resolution, "device": device,
                                                                    "app": app_version, "created": time.time()},
                                                                   ensure_ascii=False)})
    if len(blob) > MAX_BYTES:
        raise ValueError(f"설정 묶음이 {MAX_BYTES // (1024 * 1024)}MB를 넘어요(아이콘이 너무 많음).")
    return blob, digest


# ---- 비로그인 설정 올리기(사용 현황 보기용, 계정 명세 3.4.3 — 사용자 결정 11-23) ------------------------------
_ABS_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")  # 드라이브 문자(C:\ · C:/) 또는 \\서버 — 윈도우 사용자 이름이 들어갈 수 있음


def _drop_abs_paths(value):
    """절대 경로 문자열을 키와 상관없이 뺀다(dict는 그 키를 없앰, list는 그 항목을 없앰)."""
    if isinstance(value, dict):
        return {k: _drop_abs_paths(v) for k, v in value.items()
                if not (isinstance(v, str) and _ABS_PATH.match(v))}
    if isinstance(value, list):
        return [_drop_abs_paths(v) for v in value if not (isinstance(v, str) and _ABS_PATH.match(v))]
    return value


def strip_for_guest(doc: dict) -> dict:
    """비로그인 묶음: 로그인 묶음(strip_for_sync)에서 메모 섹션 전체·절대 경로 문자열 전부를 더 뺀다."""
    out = strip_for_sync(doc)
    out.pop("memo", None)
    return _drop_abs_paths(out)


def build_guest_blob(path: Path | None = None, user_dir: Path | None = None, *, resolution: str, app_version: str = "") -> tuple[bytes, str]:
    """비로그인 올릴 ZIP(PC 이름 빈 값)과 그 내용 지문(같으면 다시 안 올림). 2MB를 넘으면 ValueError."""
    path = config.LOCAL_CONFIG_PATH if path is None else path
    user_dir = paths.user_data_dir() if user_dir is None else Path(user_dir)
    usage = optimization_usage(path)
    doc = {**strip_for_guest(config._read_local_config(path)), USAGE_KEY: usage}   # 비로그인은 받기가 없어 요약도 지문에(바뀌면 다시 올림)
    digest = hashlib.sha256(json.dumps(doc, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    blob = config.export_bundle_bytes(path, user_dir, transform=_with_usage(strip_for_guest, usage),
                                      extra={META_NAME: json.dumps({"resolution": resolution, "device": "",
                                                                    "app": app_version, "created": time.time()},
                                                                   ensure_ascii=False)})
    if len(blob) > MAX_BYTES:
        raise ValueError(f"설정 묶음이 {MAX_BYTES // (1024 * 1024)}MB를 넘어요(아이콘이 너무 많음).")
    return blob, digest


def read_meta(blob: bytes) -> dict:
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            return json.loads(z.read(META_NAME).decode("utf-8")) if META_NAME in z.namelist() else {}
    except Exception:  # noqa: BLE001
        return {}


def apply_blob(blob: bytes, path: Path = None, user_dir: Path = None, *, resolution: str) -> bool:
    """받은 묶음을 이 PC에 적용 → 해상도가 같아 위치까지 적용했으면 True.
    이 PC의 빼는 값은 유지, 해상도가 다르면 위치 값도 유지, 적용은 import_bundle(가져오기와 같은 검사)."""
    import tempfile
    path = config.LOCAL_CONFIG_PATH if path is None else path
    user_dir = paths.user_data_dir() if user_dir is None else Path(user_dir)
    if len(blob) > MAX_BYTES or not zipfile.is_zipfile(io.BytesIO(blob)):
        raise ValueError("서버 설정 묶음 형식이 올바르지 않아요.")
    meta = read_meta(blob)
    same = bool(meta.get("resolution")) and meta.get("resolution") == resolution
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = z.namelist()
        if config._BUNDLE_CONFIG_NAME not in names:
            raise ValueError("서버 설정 묶음에 설정이 없어요.")
        incoming = json.loads(z.read(config._BUNDLE_CONFIG_NAME).decode("utf-8"))
        if not isinstance(incoming, dict):
            raise ValueError("서버 설정 형식이 올바르지 않아요.")
        local = config._read_local_config(path)
        merged = merge_incoming(incoming, local, same_resolution=same)
        with tempfile.TemporaryDirectory() as tmp:
            staged = Path(tmp) / "sync.zip"
            with zipfile.ZipFile(staged, "w", zipfile.ZIP_DEFLATED) as out:
                out.writestr(config._BUNDLE_CONFIG_NAME, json.dumps(merged, ensure_ascii=False))
                for name in names:
                    if name.startswith(config._BUNDLE_USERDATA_PREFIX) and not name.endswith("/"):
                        out.writestr(name, z.read(name))
            config.import_bundle(staged, path, user_dir)
    # import_bundle은 최상위 키 단위로 합친다 — 받은 설정에 없는 최상위 키도 지우지 않는다(이 PC 값 유지)
    return same


def device_name() -> str:
    import platform
    return platform.node() or "PC"
