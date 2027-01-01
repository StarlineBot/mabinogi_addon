"""자동 찾기 v2 — 찾기 엔진의 순수 로직(제작자 테스트판, docs/autofind-v2-creator-spec.md 1~3절).

Qt·캡처와 분리된 상태 기계다. 시계·프레임·탐지기를 밖에서 넣어 맥에서 가짜로 시험한다.
- 처음 찾기(3.1): 한 번 찍은 화면 하나로 정해진 순서(지난 자리 → 단축바 → 체력바 → 버프 → 도르카·투아림 묶음)를 차례로,
  항목 사이 짧게 쉬고, CPU 상한을 넘으면 남은 항목은 '못 찾음'. 보스바·전투 시간은 보이면 찾고 아니면 '대기'.
- 안정(3.2): 찾기 0. 각 기능이 자기 판독 결과만 알려 준다(note_read) — 엔진이 따로 캡처해 확인하지 않는다
  (0.39.0 CPU 상승 원인: 안정 뒤에도 0.5초마다 움직이는 항목을 직접 찍어 판독하고, 대기 항목 전체 탐색을 돌렸다).
- 다시 찾기(3.3): 10초 넘게 못 읽은 켜진 항목만, 3번 연속 실패하면 1분 간격, 다시 읽히면 초기화. 게임이 앞에 없는 동안은 시간을 세지 않는다.
- 새 자리 확정: 새 자리에서 새 판독이 약 3초 연속 성공해야 확정(실패 한 번이면 처음부터, 10초 안에 못 하면 실패 1회).
  버프는 '아이콘 하나라도 보임'이 아니라 기준 버프(앵커)까지 보여야 성공으로 센다(strong — 0.52.0 후보 QA: 엉뚱한 자리 확정).
- 포커스 복귀 유예(0.52.0): 게임이 뒤에 갔다 앞에 오면 FOCUS_GRACE초 동안은 다시 찾기를 시작하지 않고 새 자리 시험도 세지 않는다
  (돌아오는 순간엔 다른 창이 남은 화면이 찍힐 수 있다). 그 사이 시작된 다시 찾기 결과는 버린다.
- 지난 자리로 돌아가 보기(0.52.0): 다시 찾기로 확정한 새 자리에서 LOST_SECONDS 넘게 못 읽으면, 화면 전체를 다시 찾기 전에
  바로 앞까지 잘 읽히던 자리를 먼저 시험(3초 연속이면 그 자리로 확정, 못 하면 실패 1회 → 보통 다시 찾기).
- 나타나면 찾기(3.4): 대기 항목은 예상 자리만 1초에 1번, 화면 전체는 60초에 1번.
  찾은 보스바도 10초 넘게 못 읽으면 예상 자리만 5초에 1번, 화면 전체는 5분에 1번 다시 본다(QA 2027-01-01).
- 게임 창 크기·재시작: 세대 번호를 올리고 진행 결과를 버린 뒤 처음 찾기부터.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

FIRST_ORDER = ("skillbar", "stat_bars", "buff", "resources")  # resources = 도르카·투아림 묶음(탐지기 하나)
RESOURCE_KEYS = ("dorcha", "tuarim")
APPEAR_KEYS = ("boss", "halo_timer")
KEYS = ("skillbar", "stat_bars", "buff", "dorcha", "tuarim", "boss", "halo_timer")
NAMES = {"skillbar": "단축바", "stat_bars": "체력바", "buff": "버프", "dorcha": "도르카", "tuarim": "투아림",
         "boss": "보스바", "halo_timer": "전투 시간"}

CPU_LIMIT = 20.0        # 처음 찾기 CPU 상한(초)
REST = 0.05             # 항목 사이 쉬기(초)
LOST_SECONDS = 10.0     # 이만큼 못 읽으면 다시 찾기
RETRY_SECONDS = 10.0
SLOW_RETRY_SECONDS = 60.0
SLOW_AFTER = 3          # 연속 실패 횟수 → 1분 간격
CONFIRM_SECONDS = 3.0
TRIAL_LIMIT = 10.0      # 새 자리 시험 상한
FOCUS_GRACE = 5.0      # 게임으로 돌아온 뒤 이만큼은 다시 찾기·새 자리 시험 없음(사라짐 경고 유예와 같은 5초)
APPEAR_SMALL_EVERY = 1.0
APPEAR_FULL_EVERY = 60.0
PENDING_FULL_EVERY = 300.0  # 지난 자리(확인 전) 보스바·전투 시간: 화면 전체 확인은 5분에 한 번(게임 UI 배율을 바꾼 경우 대비)
UNREAD_SECONDS = 10.0    # 찾은 보스바를 이만큼 못 읽으면(보스가 없거나 자리가 바뀜) 나타나면 찾기를 다시 — 예상 자리 5초에 한 번(1회 약 14ms), 화면 전체는 위와 같이 5분에 한 번
UNREAD_SMALL_EVERY = 5.0
SAME_BOX_TOLERANCE = 4  # 지난 자리 확인: 이만큼(px) 이내 차이는 같은 자리
# 탐지기로 지난 자리를 확인하는 항목 — 딱 맞는 조각이 아니라 둘레 여백을 둔 조각에 탐지기를 돌린다(QA 536ec7c: 딱 맞으면 단축바·체력바를 못 찾아
# 매번 화면 전체 탐지로 넘어감). 여백 max(96px, 높이): tests/data 125장에서 단축바·버프 전부, 체력바 111/113(32px은 105/113).
MARGIN_KEYS = ("skillbar", "stat_bars", "buff")
MARGIN_MIN = 96


def margin_rect(box, frame_w: int, frame_h: int) -> tuple[int, int, int, int]:
    """지난 자리 둘레 여백 조각(x0, y0, x1, y1) — 화면 밖은 자른다."""
    x, y, w, h = box
    m = max(MARGIN_MIN, h)
    return max(0, x - m), max(0, y - m), min(frame_w, x + w + m), min(frame_h, y + h + m)


def find_in_margin(frame, box, finder):
    """여백 조각에서 탐지기 — 찾은 자리(frame 좌표) 또는 None."""
    import numpy as np
    x0, y0, x1, y1 = margin_rect(box, frame.shape[1], frame.shape[0])
    if x1 <= x0 or y1 <= y0:
        return None
    got = finder(np.ascontiguousarray(frame[y0:y1, x0:x1]))
    return None if not got else (got[0] + x0, got[1] + y0, got[2], got[3])


def same_box(a, b) -> bool:
    return all(abs(p - q) <= SAME_BOX_TOLERANCE for p, q in zip(a, b))


# ---- 게임 인터페이스 크기가 바뀜(12-28) — 창 크기가 같아도 자리·크기가 모두 달라진다 ----
SIZE_KEYS = ("boss", "halo_timer", "dorcha", "tuarim")  # 크기가 바뀌면 지난 자리를 쓰지 않는 항목(나머지는 둘레에서 다시 찾아 확인한다)
SKILLBAR_H, STAT_BARS_W = 89, 104  # 100%에서


def size_differs(key: str, a, b) -> bool:
    """같은 항목을 두 번 찾은 상자의 크기가 인터페이스 크기가 바뀐 만큼 다른가(단축바 높이·체력바 폭)."""
    if a is None or b is None:
        return False
    if key == "skillbar":
        return abs(a[3] - b[3]) > SKILLBAR_H * 0.035
    if key == "stat_bars":
        return abs(a[2] - b[2]) > STAT_BARS_W * 0.08
    return False


def stale_after_resize(last: dict, seen: dict, *, resized: bool = False) -> set:
    """지난 자리 중 지금 인터페이스 크기와 맞지 않아 쓰면 안 되는 항목. seen = 방금 찾은 단축바·체력바.
    ① 단축바·체력바 크기가 지난번과 다름 ② 지난 보스바의 폭이 지금 단축바와 다른 배율(예전 판이 남긴 기록)
    ③ 지난 보스바의 폭·높이가 어느 배율에도 맞지 않음(예전 판은 125%에서도 높이를 37로 남겼다)."""
    from .detect import bar_scale
    changed = resized or any(size_differs(key, last.get(key), box) for key, box in seen.items())
    boss = last.get("boss")
    if not changed and boss and not bar_scale.fits(boss[2], boss[3]):
        changed = True
    if not changed and boss and seen.get("skillbar"):
        scale = seen["skillbar"][3] / SKILLBAR_H
        # 단축바만 따로 작게 쓰는 화면(76%)이 있다 — 보스바로 잴 수 있는 크기일 때만 견준다
        changed = scale >= bar_scale.MIN and abs(bar_scale.of_width(boss[2]) - scale) > 0.035
    return {key for key in SIZE_KEYS if key in last} if changed else set()


LAST_PENDING = "last_pending"  # 처음 찾기 출처: 지난 자리를 바로 씀(그 자리에서 아직 안 읽힘)
UI_RETRY_SECONDS = 2.5  # 로딩·로그인 화면: 'UI 보이나' 가벼운 확인 간격(수 ms) — 10초면 접속 뒤 늦게 찾았다(11-08, 명세 6.1 '계기')
UI_CHECK_EVERY = 2.5    # 안정 상태: 기능 판독이 이만큼 하나도 안 읽히면 'UI 보이나' 확인(UI가 통째로 안 보이는 동안은 실패로 세지 않음)

FOUND, MISSING, WAITING, PENDING, SEARCHING = "found", "missing", "waiting", "pending", "searching"


@dataclass
class Item:
    key: str
    status: str = PENDING
    box: tuple | None = None
    source: str = ""          # "last" | "search" | "appear" | "research" | "user"
    seconds: float = 0.0
    reason: str = ""
    lost: float = 0.0
    unhealthy: bool = False
    failures: int = 0
    next_try: float = 0.0
    candidate: "Trial | None" = None
    user: bool = False        # 이 실행 동안 사용자 지정이 이김
    pending: bool = False     # 지난 자리를 바로 씀 — 그 자리에서 아직 읽히지 않음(보스바·전투 시간, 나타나면 확인)
    bad_since: float = 0.0    # 못 읽기 시작한 시각
    hidden_since_ok: bool = False  # UI가 안 보이기 전에, 다른 것은 읽히는데 이것만 못 읽던 항목(다시 보여도 그대로 — 간격 유지)
    seen_at: float = float("-inf")  # 보스바: 찾은 자리에서 마지막으로 읽힌(또는 그 자리에 있는 걸 본) 시각
    fallback: tuple | None = None  # 다시 찾기로 새 자리를 확정하기 직전까지 쓰던 자리(새 자리에서 못 읽으면 먼저 돌아가 봄)

    def label(self, now: float | None = None) -> str:
        if self.user:
            return "직접 지정 고정"
        if self.candidate is not None:
            return "새 자리 확인 중"
        if self.pending:
            return "찾음 · 지난 자리(나타나면 확인)"
        if self.status == FOUND:
            return "찾음 · 지난 자리 그대로" if self.source == "last" else f"찾음 · {self.seconds:.1f}초"
        if self.status == WAITING:
            return "나타나면 찾기 (대기)"
        if self.status == SEARCHING:
            return "찾는 중…"
        if self.status == MISSING:
            wait = "" if now is None or self.next_try <= now else f" · 다음 시도 {round(self.next_try - now)}초 뒤"
            return f"못 찾음 · {self.reason or '화면에 없음'}{wait}"
        return "대기"


@dataclass
class Trial:
    """새 자리 확정 — 새 판독(같은 판독 번호 중복 제외)이 CONFIRM_SECONDS 연속 성공. 실패 한 번이면 처음부터."""
    box: tuple
    generation: int
    started: float
    elapsed: float = 0.0
    last_time: float | None = None
    last_frame: object = None

    def observe(self, *, frame_id, now: float, ok: bool) -> bool:
        if frame_id == self.last_frame:
            return False
        self.last_frame = frame_id
        if not ok:
            self.elapsed, self.last_time = 0.0, None
            return False
        if self.last_time is not None:
            self.elapsed += max(0.0, now - self.last_time)
        self.last_time = now
        return self.elapsed >= CONFIRM_SECONDS

    def pause(self) -> None:
        self.last_time = None  # 쉬는 동안의 시간은 세지 않는다


@dataclass
class InitialResult:
    boxes: dict = field(default_factory=dict)       # key → box(프레임 좌표)
    status: dict = field(default_factory=dict)      # key → FOUND/MISSING/WAITING
    seconds: dict = field(default_factory=dict)     # key → 걸린 시간
    source: dict = field(default_factory=dict)      # key → "last"/"search"
    wall: float = 0.0
    cpu: float = 0.0
    stopped_by_cap: bool = False


def run_initial(frame, finders: dict, *, last: dict | None = None, readers: dict | None = None,
                known: dict | None = None,
                cpu_clock=time.thread_time, clock=time.perf_counter, sleep=time.sleep,
                cpu_limit: float = CPU_LIMIT, rest: float = REST) -> InitialResult:
    """작업 스레드: 한 번 찍은 화면(frame) 하나로 처음 찾기. finders[key](frame) → box|None
    (resources는 {'dorcha': box, 'tuarim': box}), readers[key](crop) → bool(지난 자리 확인용, 판독기 항목).
    탐지기 항목(MARGIN_KEYS)의 지난 자리 확인은 finders[key]를 여백 조각에 — known[key]는 이미 여백 조각에서 찾은 자리(앞의 'UI 보이나' 확인 결과 재사용)."""
    last, readers, known = last or {}, readers or {}, known or {}
    out = InitialResult()
    wall0, cpu0 = clock(), cpu_clock()

    def over() -> bool:
        return cpu_clock() - cpu0 > cpu_limit

    # ① 지난 자리 확인 — 그 자리만 잘라 판독(수 ms), 탐지기 항목은 둘레 여백 조각에서 찾아 4px 이내면 '지난 자리 그대로'
    for key, box in last.items():
        if key in MARGIN_KEYS:
            finder = finders.get(key)
            if box is None or (finder is None and key not in known):
                continue
            t0 = clock()
            try:
                got = known[key] if key in known else find_in_margin(frame, box, finder)
            except Exception:  # noqa: BLE001 — 지난 자리 확인 실패는 찾기로 넘김
                got = None
            if got:
                # 쓰는 자리는 지금 찾은 자리. 4px 이내면 '지난 자리 그대로', 더 움직였으면 새 자리(찾음)
                out.boxes[key], out.status[key] = tuple(got), FOUND
                out.source[key] = "last" if same_box(got, box) else "search"
                out.seconds[key] = clock() - t0
            continue
        reader = readers.get(key)
        if reader is None or box is None:
            continue
        x, y, w, h = box
        crop = frame[y:y + h, x:x + w]
        if crop.shape[:2] == (h, w) and x >= 0 and y >= 0:
            t0 = clock()
            ok = False
            try:
                ok = bool(reader(crop))
            except Exception:  # noqa: BLE001 — 지난 자리 확인 실패는 찾기로 넘김
                ok = False
            if ok:
                out.boxes[key], out.status[key], out.source[key] = tuple(box), FOUND, "last"
                out.seconds[key] = clock() - t0
            elif key in APPEAR_KEYS:
                # 보스바·전투 시간은 앱 시작 땐 보통 안 보인다 — 같은 창 크기의 지난 자리를 바로 쓰고(확인 전), 나타나면 확인(사용자 11-07)
                out.boxes[key], out.status[key], out.source[key] = tuple(box), FOUND, LAST_PENDING
                out.seconds[key] = clock() - t0
    # ② 순서대로 찾기
    for group in FIRST_ORDER + APPEAR_KEYS:
        keys = RESOURCE_KEYS if group == "resources" else (group,)
        if all(out.status.get(k) == FOUND for k in keys):
            continue
        if over():
            out.stopped_by_cap = True
            for k in keys:
                out.status.setdefault(k, WAITING if k in APPEAR_KEYS else MISSING)
            continue
        finder = finders.get(group)
        if finder is None:
            continue
        t0 = clock()
        try:
            found = finder(frame)
        except Exception:  # noqa: BLE001 — 한 탐지기 실패가 나머지를 막지 않게
            found = None
        took = clock() - t0
        if group == "resources":
            found = found or {}
            for k in keys:
                if out.status.get(k) == FOUND:
                    continue
                box = found.get(k)
                out.status[k] = FOUND if box is not None else MISSING
                out.seconds[k] = took
                if box is not None:
                    out.boxes[k], out.source[k] = tuple(box), "search"
        else:
            key = group
            if found is not None:
                out.boxes[key], out.status[key], out.source[key] = tuple(found), FOUND, "search"
            else:
                out.status[key] = WAITING if key in APPEAR_KEYS else MISSING  # 보스바·전투 시간은 없을 수 있다
            out.seconds[key] = took
        sleep(rest)
    out.wall, out.cpu = clock() - wall0, cpu_clock() - cpu0
    return out


class Engine:
    """화면 스레드에서 상태만 다룬다(무거운 일은 밖의 작업 스레드). 모든 시각은 단조 시계(초)."""

    def __init__(self) -> None:
        self.generation = 0
        self.phase = "off"  # off | waiting_ui | initial | stable
        self.items = {k: Item(k) for k in KEYS}
        self.ui_retry_at = 0.0
        self.next_small = 0.0
        self.next_full = 0.0
        self.next_confirm = 0.0  # 지난 자리(확인 전)·오래 못 읽은 보스바의 화면 전체 확인 시각
        self.next_recheck = 0.0  # 오래 못 읽은 보스바의 예상 자리 확인 시각
        self.last_tick: float | None = None
        self.initial_summary = ""
        self.search_calls = 0  # 테스트·기록용(안정 상태에서 늘지 않아야 한다)
        # 명세 6.1 '계기': 게임 UI가 통째로 안 보이는 동안(로딩·로그인·캐릭터 선택)은 못 읽은 시간·실패를 세지 않고 다시 찾기도 하지 않는다
        self.ui_hidden = False
        self.last_ok = float("-inf")  # 기능 판독이 마지막으로 읽힌 시각(하나라도 읽히면 UI 보임)
        self.next_ui_check = 0.0
        self._away = False                   # 게임이 앞에 없던 적이 있음(돌아오면 유예 시작)
        self.resume_until = float("-inf")    # 포커스 복귀 유예 끝 시각
        self.resumes = 0                     # 게임으로 돌아온 횟수(그 사이 시작한 다시 찾기 결과를 버리는 기준)

    # ---- 단계 -------------------------------------------------------------------------------
    def reset(self, now: float, phase: str = "waiting_ui") -> None:
        """게임 창 크기·재시작·지금 다시 찾기: 세대를 올리고 결과를 버린 뒤 처음 찾기부터(사용자 지정은 유지)."""
        self.generation += 1
        users = {k: it for k, it in self.items.items() if it.user}
        self.items = {k: users.get(k) or Item(k) for k in KEYS}
        self.phase = phase
        self.ui_retry_at = now
        self.next_small, self.next_full = now, now + APPEAR_FULL_EVERY
        self.next_confirm = now + PENDING_FULL_EVERY
        self.last_tick = None

    def ui_not_ready(self, now: float) -> None:
        """로딩·로그인 화면: 처음 찾기를 미루고 UI_RETRY_SECONDS 뒤 가벼운 확인만."""
        self.phase = "waiting_ui"
        self.ui_retry_at = now + UI_RETRY_SECONDS

    def ready_for_initial(self, now: float) -> bool:
        return self.phase == "waiting_ui" and now >= self.ui_retry_at

    def begin_initial(self) -> int:
        self.phase = "initial"
        self.search_calls += 1
        for it in self.items.values():
            if not it.user:
                it.status = SEARCHING
        return self.generation

    def finish_initial(self, generation: int, result: InitialResult, now: float) -> bool:
        """처음 찾기 결과 반영. 세대가 바뀌었으면(창 크기 변경 등) 버린다."""
        if generation != self.generation:
            return False
        for key in KEYS:
            it = self.items[key]
            if it.user:
                continue
            it.status = result.status.get(key, WAITING if key in APPEAR_KEYS else MISSING)
            it.box = result.boxes.get(key)
            it.source = result.source.get(key, "")
            it.seconds = result.seconds.get(key, 0.0)
            it.reason = "CPU 상한" if result.stopped_by_cap and it.status == MISSING and key not in result.seconds else ""
            it.lost, it.unhealthy, it.failures = 0.0, False, 0
            it.next_try = now + RETRY_SECONDS if it.status == MISSING else 0.0
            it.pending = it.status == FOUND and it.source == LAST_PENDING
            it.seen_at = now
        self.phase = "stable"
        self.next_small, self.next_full = now, now + APPEAR_FULL_EVERY
        self.next_confirm = now + PENDING_FULL_EVERY
        counts = {s: sum(1 for it in self.items.values() if it.status == s) for s in (FOUND, WAITING, MISSING)}
        self.initial_summary = (f"처음 찾기 {result.wall:.1f}초(CPU {result.cpu:.1f}초) · 찾음 {counts[FOUND]} · "
                                f"대기 {counts[WAITING]} · 못 찾음 {counts[MISSING]}")
        return True

    # ---- 기능이 알려 주는 판독 결과 --------------------------------------------------------------
    def tick(self, now: float, running: bool) -> None:
        """0.5초쯤마다. 게임이 앞에 없으면 시간을 세지 않는다(못 읽은 시간·시험 시간 모두)."""
        if running and self.last_tick is None:
            self.next_ui_check = now  # 게임 창이 다시 앞에 옴 → 바로 'UI 보이나' 확인(명세 6.1 ③)
        if running and self._away:
            self._away = False
            self.resume_until = now + FOCUS_GRACE
            self.resumes += 1
        dt = 0.0 if self.last_tick is None else min(1.0, max(0.0, now - self.last_tick))
        self.last_tick = now if running else None
        if not running:
            self._away = True
            for it in self.items.values():
                if it.candidate is not None:
                    it.candidate.pause()
            return
        if self.ui_hidden:
            return  # UI가 통째로 안 보이는 동안 못 읽은 시간은 세지 않는다
        for it in self.items.values():
            if it.unhealthy and it.candidate is None:
                it.lost += dt

    def in_grace(self, now: float) -> bool:
        """게임으로 돌아온 직후 유예 중(다시 찾기·새 자리 시험 없음)."""
        return now < self.resume_until

    def note_read(self, key: str, ok: bool, now: float, frame_id=None, strong: bool | None = None) -> str | None:
        """기능의 판독 한 번. 시험 중이면 확정 판단 — 'confirmed'/'failed'/None.
        지난 자리(확인 전)에서 처음 읽히면 'confirmed_last'.
        strong: 그 기능의 '확실히 제자리' 신호(버프 = 기준 버프 보임). False면 ok여도 새 자리 시험에선 실패로 센다."""
        it = self.items.get(key)
        if it is None or self.phase == "off":
            return None
        if ok:
            self.last_ok = it.seen_at = now
        if it.candidate is not None:
            if it.candidate.generation != self.generation:
                it.candidate = None
                return None
            if self.in_grace(now):
                it.candidate.pause()  # 돌아온 순간의 화면은 세지 않는다
                return None
            if it.candidate.observe(frame_id=now if frame_id is None else frame_id, now=now,
                                    ok=ok and strong is not False):
                if it.candidate.box == it.fallback:
                    it.fallback = None  # 바로 앞 자리로 돌아와 확정(엉뚱했던 자리는 기억하지 않음)
                elif it.box is not None and tuple(it.box) != tuple(it.candidate.box) and it.status == FOUND:
                    it.fallback = tuple(it.box)  # 새 자리에서 못 읽으면 먼저 돌아가 볼 자리
                it.box, it.status, it.source = it.candidate.box, FOUND, "research"
                it.candidate = None
                it.lost, it.unhealthy, it.failures = 0.0, False, 0
                return "confirmed"
            if now - it.candidate.started > TRIAL_LIMIT:
                it.candidate = None
                self._failed(it, now, "새 자리에서 읽히지 않음")
                return "failed"
            return None
        if ok:
            it.lost, it.unhealthy, it.failures = 0.0, False, 0
            if it.status in (MISSING, WAITING) and it.box is not None:
                it.status = FOUND
            if it.pending and it.status == FOUND:
                it.pending, it.source = False, "last"
                return "confirmed_last"
        else:
            if not it.unhealthy:
                it.bad_since = now
            it.unhealthy = True
        return None

    def _failed(self, it: Item, now: float, reason: str) -> None:
        it.failures += 1
        it.reason = reason
        it.next_try = now + (SLOW_RETRY_SECONDS if it.failures >= SLOW_AFTER else RETRY_SECONDS)
        if it.status != FOUND or it.box is None:
            it.status = MISSING

    # ---- 다시 찾기 ---------------------------------------------------------------------------
    # ---- 'UI 보이나'(명세 6.1 계기) -------------------------------------------------------------
    def ui_check_due(self, now: float) -> bool:
        """안정 상태에서 기능 판독이 UI_CHECK_EVERY 동안 하나도 안 읽혔거나(또는 이미 안 보임) 게임이 다시 앞에 왔을 때 — 가벼운 확인."""
        if self.phase != "stable" or now < self.next_ui_check:
            return False
        if not self.ui_hidden and now - self.last_ok < UI_CHECK_EVERY:
            self.next_ui_check = now + UI_CHECK_EVERY
            return False  # 무엇이든 읽히고 있음 = UI 보임
        self.next_ui_check = now + UI_CHECK_EVERY
        return True

    def set_ui_visible(self, visible: bool, now: float) -> str | None:
        """'UI 보이나' 결과. 안 보이면 못 읽은 시간·다시 찾기를 멈춘다. 다시 보이면 그동안 생긴 '못 읽음'만 지운다
        (UI가 보이는데 없던 항목의 다시 찾기 간격은 그대로 — 로딩마다 화면 전체 찾기를 다시 하지 않게). 바뀌면 'hidden'/'visible'."""
        if not visible and not self.ui_hidden:
            self.ui_hidden = True
            for it in self.items.values():
                # 다른 것이 읽히던 때부터 이미 못 읽던 항목(상태창 닫음 등)은 그대로 둔다 — 로딩과 함께 못 읽게 된 것만 나중에 지운다
                it.hidden_since_ok = it.unhealthy and it.bad_since < self.last_ok
            return "hidden"
        if visible and self.ui_hidden:
            self.ui_hidden = False
            for it in self.items.values():
                if it.unhealthy and not it.hidden_since_ok:
                    it.unhealthy, it.lost = False, 0.0  # 안 보이는 동안 생긴 못 읽음 — 세지 않음
            self.next_ui_check = now + UI_CHECK_EVERY
            return "visible"
        return None

    def revert_due(self, now: float, wanted) -> list[tuple[str, tuple]]:
        """다시 찾기로 확정한 새 자리에서 LOST_SECONDS 넘게 못 읽은 항목 → 화면 전체를 찾기 전에 바로 앞 자리를 먼저 시험.
        시험을 시작한 (항목, 자리) 목록. 유예·UI 안 보임이면 없음."""
        if self.phase != "stable" or self.ui_hidden or self.in_grace(now):
            return []
        out = []
        for key, it in self.items.items():
            if (it.fallback is None or it.user or it.candidate is not None or not wanted(key)
                    or not (it.unhealthy and it.lost > LOST_SECONDS)):
                continue
            it.candidate = Trial(it.fallback, self.generation, now)
            out.append((key, it.fallback))
        return out

    def due(self, now: float, wanted) -> list[str]:
        """다시 찾을 항목(켜진 기능만): 10초 넘게 못 읽음, 또는 처음에 못 찾음 — 다음 시도 시각이 됐을 때.
        UI가 안 보이거나 게임으로 돌아온 직후(유예)면 없음."""
        if self.phase != "stable" or self.ui_hidden or self.in_grace(now):
            return []
        out = []
        for key, it in self.items.items():
            if key in APPEAR_KEYS or it.user or it.candidate is not None or not wanted(key) or now < it.next_try:
                continue
            if it.status == MISSING or (it.unhealthy and it.lost > LOST_SECONDS):
                out.append(key)
        return out

    def start_search(self, keys) -> int:
        self.search_calls += 1
        for k in keys:
            self.items[k].reason = ""
        return self.generation

    def search_result(self, generation: int, key: str, box, now: float) -> bool:
        """다시 찾기 결과. 찾으면 바로 쓰지 않고 시험(3초 연속 확정), 못 찾으면 실패 1회."""
        if generation != self.generation:
            return False
        it = self.items[key]
        if it.user:
            return False
        if box is None:
            if it.fallback is not None and it.box is not None:
                it.fallback = None  # 지난 자리도 못 읽었고 화면에도 없음 — 이후엔 보통 다시 찾기
            self._failed(it, now, "화면에서 못 찾음")
            return True
        if it.box is not None and tuple(box) == tuple(it.box):
            # 같은 자리 — 위치는 그대로(잠깐 가려졌던 것). 시험 없이 기다린다.
            it.lost, it.unhealthy = 0.0, False
            self._failed(it, now, "같은 자리에서 읽히지 않음")
            return True
        it.candidate = Trial(tuple(box), generation, now)
        return True

    # ---- 나타나면 찾기 ------------------------------------------------------------------------
    def appear_due(self, now: float, wanted) -> tuple[list[str], str] | None:
        """대기 중인 켜진 보스바·전투 시간: 예상 자리 작게(1초 1번) 또는 화면 전체(60초 1번).
        지난 자리(확인 전)로 쓰는 항목은 나타나면 찾기를 하지 않고, 게임 UI 배율이 바뀐 경우만 대비해
        화면 전체 확인을 5분에 한 번(사용자 11-07).
        찾은 보스바를 오래 못 읽으면(보스가 없거나, 자리가 바뀜 — 예전엔 그 실행 동안 다시 안 찾았다, QA 2027-01-01)
        예상 자리를 5초에 한 번, 화면 전체는 지난 자리와 같이 5분에 한 번."""
        if self.phase != "stable" or self.ui_hidden:
            return None
        usable = [k for k in APPEAR_KEYS if not self.items[k].user and wanted(k)]
        keys = [k for k in usable if self.items[k].status in (WAITING, MISSING)]
        pending = [k for k in usable if self.items[k].pending and self.items[k].status == FOUND]
        unread = [k for k in usable if self._unread(k, now)]
        pending += [k for k in unread if k not in pending]
        if pending and now >= self.next_confirm:
            self.next_confirm = now + PENDING_FULL_EVERY
            if keys and now >= self.next_full:
                self.next_full = now + APPEAR_FULL_EVERY
                self.next_small = now + APPEAR_SMALL_EVERY
            self.search_calls += 1
            return keys + pending, "full"
        if unread and now >= self.next_recheck:
            self.next_recheck = now + UNREAD_SMALL_EVERY
            return unread, "small"
        if not keys:
            return None
        if now >= self.next_full:
            self.next_full = now + APPEAR_FULL_EVERY
            self.next_small = now + APPEAR_SMALL_EVERY
            self.search_calls += 1
            return keys, "full"
        if now >= self.next_small:
            self.next_small = now + APPEAR_SMALL_EVERY
            return keys, "small"  # 작게 자른 확인은 '찾기 호출'로 세지 않는다(수 ms)
        return None

    def _unread(self, key: str, now: float) -> bool:
        """찾은 보스바를 UNREAD_SECONDS 넘게 못 읽었나. 지난 자리(확인 전)는 빼고 — 그쪽은 화면 전체 확인만 한다."""
        it = self.items[key]
        return key == "boss" and it.status == FOUND and not it.pending and now - it.seen_at > UNREAD_SECONDS

    def appear_result(self, generation: int, key: str, box, now: float) -> str | None:
        """나타나면 찾기·지난 자리 확인 결과 — 'found'(나타나서 찾음) / 'confirmed_last'(지난 자리 그대로) /
        'moved'(지난 자리와 다른 곳에 있음 → 새 자리로) / None(반영 없음)."""
        if generation != self.generation or box is None:
            return None
        it = self.items[key]
        if it.user:
            return None
        box = tuple(box)
        outcome = "found"
        if it.pending and it.box is not None:
            if all(abs(a - b) <= SAME_BOX_TOLERANCE for a, b in zip(box, it.box)):
                it.pending, it.source, it.seen_at = False, "last", now
                return "confirmed_last"  # 같은 자리 — 지난 자리 그대로(작은 차이는 무시)
            outcome = "moved"
        elif it.status == FOUND:
            if not self._unread(key, now):
                return None  # 이미 찾아 쓰는 항목은 덮지 않는다
            it.seen_at = now
            if it.box is not None and same_box(box, it.box):
                return None  # 그 자리에 그대로 있다
            outcome = "moved"
        it.seen_at = now
        it.box, it.status, it.source, it.pending = box, FOUND, "appear", False
        it.lost, it.unhealthy, it.failures = 0.0, False, 0
        return outcome

    # ---- 사용자 지정 ------------------------------------------------------------------------
    def user_override(self, key: str) -> None:
        """탭에서 직접 지정·자동 찾기 → 이번 실행 동안 v2가 그 항목을 덮지 않는다."""
        it = self.items.get(key)
        if it is not None:
            it.user, it.candidate = True, None

    def user_release(self, key: str, now: float) -> None:
        """`자동으로 돌아가기` — 고정을 풀고 바로 다시 찾기(나타나면 찾기 항목은 대기)."""
        it = self.items.get(key)
        if it is None or not it.user:
            return
        self.items[key] = Item(key, status=WAITING if key in APPEAR_KEYS else MISSING, next_try=now)
        if key in APPEAR_KEYS:
            self.next_small = self.next_full = now

    # ---- 표시 ---------------------------------------------------------------------------------
    def region(self, key: str):
        it = self.items.get(key)
        if it is None or it.user:
            return None
        if it.candidate is not None:
            return it.candidate.box  # 확정 전엔 새 자리로 읽어 보기만
        return it.box if it.status == FOUND or (it.box is not None and it.unhealthy) else None

    def summary(self, now: float, wanted=lambda k: True) -> str:
        if self.phase == "off":
            return "꺼짐"
        if self.phase == "waiting_ui":
            return "게임 화면을 기다리는 중(로딩·로그인 화면이면 2.5초마다 다시 확인)"
        if self.phase == "initial":
            done = sum(1 for it in self.items.values() if it.status not in (SEARCHING, PENDING))
            return f"처음 찾는 중 · {done}/{len(KEYS)}"
        busy = [NAMES[k] for k, it in self.items.items() if it.candidate is not None]
        if busy:
            return f"다시 찾는 중({'·'.join(busy)})"
        return f"안정 · 찾기 끝 ({self.initial_summary.split(' · ')[0] if self.initial_summary else ''})"
