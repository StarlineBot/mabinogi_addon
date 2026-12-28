"""사용 준비 상태. 저장된 좌표의 존재와 현재 검출 성공은 구분한다."""

from dataclasses import dataclass

from . import config


@dataclass(frozen=True)
class Feature:
    key: str
    name: str
    section: str
    default_enabled: bool
    guidance: str
    automatic: bool = True
    beta: bool = False


FEATURES = (
    Feature("buff", "버프 트래커", "buffTracker", True,
            "상태목록창 맨 위(즐겨찾기 칸 포함)부터 기준 버프와 추적할 버프의 아이콘·남은 시간이 들어오는지 확인하세요."),
    Feature("debuff", "디버프 트래커", "debuffTracker", True,
            "보스바 위 디버프 줄이 들어오는지 확인하세요. 아이콘이 없어도 등록할 수 있어요."),
    Feature("tuarim", "투아림 알림", "tuarim", False,
            "숫자와 %가 모두 들어오는지 확인하세요. 판독값은 적용 후 도르카·투아림 탭에서 확인하세요."),
    Feature("dorcha", "도르카", "dorcha", False,
            "도르카 숫자가 들어오는지 확인하세요. 투아림과 함께 선택하면 한 번에 찾아요.",beta=True),
    Feature("boss", "보스 패턴 알림", "bossPattern", False,
            "보스 이름과 체력 비율이 모두 들어오는지 확인하세요."),
    Feature('halo_timer', '1분 헤일로 알림', 'haloTimer', False,
            '상단 타임어택의 분:초가 모두 들어오는지 확인하세요. 회한 보스 식별 후 안내해요.', beta=True),
    Feature("stat_bars", "체력바", "statBars", False,
            "생명력·마나·스태미나가 들어오고 경험치 바는 빠졌는지 확인하세요.", beta=True),
    Feature("skillbar", "단축바", "skillbar", False,
            "첫 칸부터 마지막 그룹까지 잘리지 않았는지 확인하세요. 그룹별 복제는 유지돼요.", beta=True),
    Feature("custom", "커스텀 오버레이", "customOverlay", True,
            "개별 설정에서 복제할 영역을 직접 추가하세요.", automatic=False),
    Feature("memo", "메모", "memo", True,
            "개별 설정에서 표시 위치와 너비를 직접 지정하세요.", automatic=False),
)
BY_KEY = {feature.key: feature for feature in FEATURES}


START_ON = ("buff", "debuff", "boss")  # 새 설치에서 켜진 채 시작


def initialize_new_user(path=None):
    path = config.LOCAL_CONFIG_PATH if path is None else path
    # 누락된 enabled 값이나 손상된 본 파일을 신규 사용자로 해석하지 않는다.
    if path.exists() or path.with_name(path.name + ".bak").exists() or config._read_local_config(path):
        return
    data = {feature.section: {"enabled": False} for feature in FEATURES}
    # 처음부터 켜 둘 것(사용자 확정 12-28, 화면 편집 명세 3부 3번): 안내에서 '다음'만 눌러도 뭔가 나오게. 나머지는 꺼짐.
    from .autofind_regions import USE_KEYS
    data["autofindV2"] = {"use": {key: key in START_ON for key in USE_KEYS}}
    data["general"] = {"firstUse": "pending"}  # 첫 사용 안내 v3는 새 설치에만(first-use-v3 4절)
    config._write_local_config(data, path)


def section(raw, name):
    value = raw.get(name)
    return value if isinstance(value, dict) else {}


def valid_box(value):
    return (isinstance(value, dict)
            and all(type(value.get(k)) is int for k in ("x", "y", "w", "h"))
            and value["w"] > 0 and value["h"] > 0)


def enabled(key, raw=None):
    from . import autofind_regions
    if autofind_regions.active() and key in autofind_regions.USE_KEYS:
        return autofind_regions.use_on(key)  # 자동 찾기 v2: 영역과 별개인 사용 값(2.1절)
    raw = config._read_local_config() if raw is None else raw
    return region_enabled(key, raw)


def enabled_now(key, saved_region):
    """enabled()와 같은 값을 설정 파일 없이 — 화면이 메모리에 든 저장 영역(autofind_regions.saved_of)으로 답한다.
    0.25초마다 도는 오버레이 판단(ui/overlay_host)용. 저장 영역 하나로 켜지는 기능(버프·디버프·보스 패턴·1분 헤일로)만."""
    from . import autofind_regions
    if autofind_regions.active() and key in autofind_regions.USE_KEYS:
        return autofind_regions.use_on(key)
    return valid_box(saved_region)


def region_enabled(key, raw):
    """지금(v2 꺼짐) 규칙: 버프·디버프·보스 패턴·1분 헤일로·단축바는 영역이 있으면 켜짐."""
    feature = BY_KEY[key]
    if key == "memo":
        return memo_used(raw) and valid_box(section(raw, "memoTracker").get("captureRegion"))
    if key in ("buff", "debuff", "boss", "halo_timer", "stat_bars", "skillbar"):
        target = section(raw, feature.section)
        if key == "skillbar":
            anchor = target.get("anchor")
            return isinstance(anchor, dict) and all(type(anchor.get(k)) is int for k in ("x", "y"))
        return valid_box(target.get("captureRegion" if key in ("buff", "debuff") else "box"))
    return bool(section(raw, feature.section).get("enabled", feature.default_enabled))


def memo_used(raw) -> bool:
    """메모 사용 값(memoTracker.use). 저장된 적이 없으면 예전 규칙 — 표시 자리가 있으면 켜짐(이미 쓰던 사람은 켜진 채)."""
    target = section(raw, "memoTracker")
    use = target.get("use")
    return use if isinstance(use, bool) else valid_box(target.get("captureRegion"))


def selected(key, raw=None):
    raw = config._read_local_config() if raw is None else raw
    choices = section(section(raw, "general"), "setupSelection")
    return choices.get(key) is True


def save_selection(key, value):
    if key not in BY_KEY:
        raise KeyError(key)
    raw = config._read_local_config()
    general = dict(section(raw, "general"))
    choices = dict(section(general, "setupSelection"))
    choices[key] = bool(value)
    general["setupSelection"] = choices
    previous = general.get("setupOrder", [])
    order = [k for k in previous if isinstance(k, str) and k in BY_KEY and k != key] if isinstance(previous, list) else []
    if value:
        order.append(key)
    general["setupOrder"] = order
    raw["general"] = general
    config._write_local_config(raw)


def save_enabled(key, value):
    from . import autofind_regions
    if autofind_regions.active() and key in autofind_regions.USE_KEYS:
        config.save_autofind_v2_use(key, value)
        autofind_regions.set_use(key, value)
        return
    raw = config._read_local_config()
    if key == "memo":
        raw["memoTracker"] = {**section(raw, "memoTracker"), "use": bool(value)}
        config._write_local_config(raw)
        return
    feature = BY_KEY[key]
    target = dict(section(raw, feature.section))
    target["enabled"] = bool(value)
    raw[feature.section] = target
    config._write_local_config(raw)


def _initial_use(key, raw) -> bool:
    """사용 값 처음 값 = 업데이트 전 동작 그대로. 체력바는 저장된 영역이 있고 표시할 바가 하나라도 켜져 있을 때만(바별 show 기본 True라 영역만으론 안 됨)."""
    if key == "stat_bars":
        bars = section(section(raw, "statBars"), "bars")
        shown = any(section(bars, sid).get("show", True) is not False for sid in ("hp", "mp", "sta"))
        return bool(region_enabled(key, raw)) and shown
    return bool(region_enabled(key, raw))


def autofind_v2_use_values():
    """v2 사용 값. 처음 생길 때 한 번 '지금 영역이 있으면 켜짐'으로 채운다(업데이트 뒤 동작 그대로)."""
    from . import autofind_regions
    raw = config._read_local_config()
    sec = section(raw, "autofindV2")
    use = section(sec, "use")
    if all(isinstance(use.get(k), bool) for k in autofind_regions.USE_KEYS):
        return {k: use[k] for k in autofind_regions.USE_KEYS}
    filled = {k: (use[k] if isinstance(use.get(k), bool) else _initial_use(k, raw))
              for k in autofind_regions.USE_KEYS}
    sec = dict(sec)
    sec["use"] = filled
    raw["autofindV2"] = sec
    config._write_local_config(raw)
    return filled


def remember_order(key, checked):
    raw = config._read_local_config()
    general = dict(section(raw, "general"))
    previous = general.get("setupOrder")
    previous = previous if isinstance(previous, list) else [f.key for f in FEATURES if enabled(f.key, raw) and f.key != key]
    order = [item for item in previous if isinstance(item, str) and item in BY_KEY and item != key]
    if checked:
        order.append(key)
    if previous == order:
        return
    general["setupOrder"] = order
    raw["general"] = general
    config._write_local_config(raw)


def missing(key, raw=None):
    raw = config._read_local_config() if raw is None else raw
    target = section(raw, BY_KEY[key].section)
    if key == 'halo_timer':
        return ([] if valid_box(section(raw,'bossPattern').get('box')) else ['boss']) + (
                [] if valid_box(target.get('box')) else ['halo_timer'])
    if key in ("buff", "debuff"):
        result = [] if valid_box(target.get("captureRegion")) else [key]
        general = section(raw, "general")
        if (key == "debuff" and general.get("debuffAutoGate") is False
                and general.get("debuffGateMode") == "percent"):
            if not valid_box(section(raw, "bossPattern").get("box")):
                result.append("boss")
        return result
    if key == "skillbar":
        anchor = target.get("anchor")
        return [] if (isinstance(anchor, dict)
                      and all(type(anchor.get(k)) is int for k in ("x", "y"))) else [key]
    if key == "custom":
        items = target.get("overlays")
        return [] if isinstance(items, list) and any(valid_box(item) for item in items) else [key]
    if key == "memo":
        box = section(raw, "memoTracker").get("captureRegion")
    else:
        box = target.get("box")
    result = [] if valid_box(box) else [key]
    if key == "stat_bars":
        bars = section(target, "bars")
        if any(
            section(a, "alert").get("on") for a in bars.values() if isinstance(a, dict)
        ) and not valid_box(section(raw, "bossPattern").get("box")):
            result.append("boss")
    return result


def pending(raw=None, *, automatic_only=False, feature_keys=None):
    raw = config._read_local_config() if raw is None else raw
    result = []
    saved_order = section(raw, "general").get("setupOrder")
    order = [key for key in saved_order if isinstance(key, str) and key in BY_KEY] if isinstance(saved_order, list) else []
    order += [feature.key for feature in FEATURES if feature.key not in order]
    for key in order:
        if feature_keys is not None and key not in feature_keys:
            continue
        feature = BY_KEY[key]
        if selected(feature.key, raw):
            for key in missing(feature.key, raw):
                if key not in result and (not automatic_only or BY_KEY[key].automatic):
                    result.append(key)
    return result


def needs_start_screen(raw=None):
    raw = config._read_local_config() if raw is None else raw
    # 첫 사용 안내 v3(first-use-v3 4절): 새 설치(처음 만든 설정에 firstUse=pending)에만. 기존 사용자·나중에 하기·끝냄은 다시 띄우지 않는다.
    return section(raw, "general").get("firstUse") == "pending"


# 일괄 자동설정에서 제외할(접근이 제한된) 기능. 2026-10-28 기능 공개 정책 7절: 1분 헤일로 포함 모두 로그인 없이 → 비어 있음.
# 제한 기능이 다시 생기면 여기에 넣는다(일괄 설정의 '권한으로 제외' 경로는 그대로 동작).
RESTRICTED: frozenset = frozenset()


def batch_allowed(key):
    return key not in RESTRICTED


def batch_pending(raw=None, *, feature_keys=None):
    scope = tuple(f.key for f in FEATURES) if feature_keys is None else tuple(feature_keys)
    return pending(raw, automatic_only=True, feature_keys=tuple(k for k in scope if batch_allowed(k)))


def needs_boss_preparation(raw=None, *, feature_keys=None):
    raw = config._read_local_config() if raw is None else raw
    if valid_box(section(raw, 'bossPattern').get('box')):
        return False
    # 디버프 탐색도 공유 보스 체력바를 기준으로 줄 위치를 찾는다.
    return bool(set(batch_pending(raw, feature_keys=feature_keys)) & {'boss', 'debuff'})


BOSS_PREPARATION = ('보스 체력바를 찾으려면 연습 모드에 들어가 체력바가 보이는 상태에서 자동설정을 눌러주세요. '
                    '지금 준비하기 어렵다면 다른 기능부터 설정하고 나중에 다시 시도해도 돼요.')
