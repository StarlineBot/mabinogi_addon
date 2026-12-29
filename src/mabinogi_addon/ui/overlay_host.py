"""게임 위 오버레이 공용 관리 부품(docs/overlay-host-spec.md, 사용자 결정 12-22 '3단계 구조 정리' 1단계).

기능(탭·컨트롤러)은 **무엇을 그릴지**만 맡고, 창마다 따로 짜던 일은 여기 한곳이 맡는다:
- 보이기 판단: Qt 없는 순수 함수 `decide` 하나(docs/ui-rules.md 9절 '언제 보이나' + 화면 편집 + 보스바 게이트).
- show/hide·set_locked: 등록한 창은 이 부품만 부른다(창은 잠금이 풀려도 스스로 뜨지 않는다).
- 자리: 저장 자리 복원, 끌어 놓으면 저장(기존 설정 키·형식 그대로 — 기능이 준 어댑터), 기본 자리(게임 모니터 영역), '기본 자리로'.
- 화면 편집: 편집용 풀기는 부품의 별도 상태(탭 잠금 값·버튼을 건드리지 않음), 끝내기에서 잠금 저장, 편집 목록 줄(`edit_targets`).
- 일시정지·종료.

흐름(코드 → 동작): 기능이 `host().register(Slot(...))`로 창을 등록 → 내용이 바뀌면 `host().refresh(key)` →
부품이 지금 상태(앞 창·일시정지·편집·잠금·내용)를 모아 `decide`로 보일지 정하고, 필요할 때만 창을 만들고(show 전에 `fill`) 띄운다.
앞 창·일시정지 변화는 부품 타이머(0.25초)가 반영한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from PySide6.QtCore import QPoint, QRect

from .overlay_base import by_host

COMBAT, CONVENIENCE = "전투 보조", "편의 기능"  # screen_edit 묶음 이름과 같음
TICK_MS = 250


# ---- 보이기 판단(순수) ----------------------------------------------------------------------------------
@dataclass(frozen=True)
class View:
    """한 창의 지금 상태. 모두 단순 값(진리표 테스트)."""
    shutting_down: bool = False
    allowed: bool = True        # 제작자 전용 등
    used: bool = True           # 이 창을 쓰는 설정인가
    editing: bool = False       # 화면 편집 중
    edit_unlocked: bool = False  # 화면 편집에서 이 창을 풂
    paused: bool = False
    locked: bool = True         # 탭 잠금(저장값 또는 따르는 잠금)
    active: bool = True         # 기능을 켰나
    content: bool = False       # 지금 실제로 보여 줄 것이 있나
    game_front: bool = False
    own_front: bool = False     # 우리 앱이 앞
    own_front_shows: bool = False  # 슬롯 옵션: 우리 앱이 앞일 때도 잠긴 내용 표시(보스 체력바 — 구역이 보이는 동안)
    dragging: bool = False
    gate_open: bool = True      # 보스바 게이트(없으면 늘 열림)
    unlocked_sample: bool = True  # 탭에서 풀면 내용이 없어도 견본(False = 풀려 있어도 잠김과 같은 규칙, 끄는 중만 유지)
    pinned: bool = False        # 기능이 정한 자리에 붙어 있음(요리 바의 자동 찾은 자리) — 설정·편집과 상관없이 잠금 모양
    preview: bool = False       # 사용자가 누른 '알림 미리보기'가 아직 떠 있을 시간


def decide(v: View) -> bool:
    """docs/overlay-host-spec.md 2-2의 1~7(+ 알림 미리보기)."""
    if v.shutting_down or not v.allowed:                         # 1
        return False
    if not v.used:                                               # 2
        return False
    if v.edit_unlocked:                                          # 3 편집에서 푼 창
        return True
    if v.editing:                                                # 3 그 밖의 창
        return False
    if v.paused:                                                 # 4
        return False
    if v.preview:                                                # 알림 미리보기 — 게임이 뒤거나 기능이 꺼져 있어도
        return True
    if not v.locked and v.dragging:                              # 끄는 중엔 유지
        return True
    if not v.locked and v.unlocked_sample:                       # 5 탭에서 풀림 = 견본
        return v.active and (v.game_front or v.own_front)
    return (v.active and v.content and v.gate_open               # 6 잠김 = 실제 내용
            and (v.game_front or v.own_front and v.own_front_shows))   #   (견본 없는 창은 풀려 있어도 여기로)


def shows_unlocked(v: View) -> bool:
    """창을 잠금 풀림 모양(견본·끌기)으로 둘지 — 보이는 견본일 때만. 그 밖에는 잠금(클릭 통과)."""
    if v.shutting_down or not v.allowed or not v.used or v.pinned:
        return False
    if v.edit_unlocked:
        return True
    return not v.editing and not v.locked and v.active


# ---- 저장 어댑터 ------------------------------------------------------------------------------------
@dataclass
class LockStore:
    """자기 잠금 값 — load() → bool, save(locked)(탭 버튼 글자도 기능이 같이 맞춤)."""
    load: Callable[[], bool]
    save: Callable[[bool], None]


@dataclass
class LockFollows:
    """다른 잠금을 따름(쿨다운 → 디버프 탭 '위치 잠금', 사용자 12-18). 부품은 저장하지 않는다."""
    load: Callable[[], bool]


@dataclass
class PosStore:
    """자리 저장 — load() → QPoint | None(창 왼쪽 위), save(QPoint). 1·2단계는 기존 설정 키·형식 그대로(기능의 어댑터)."""
    load: Callable[[], QPoint | None]
    save: Callable[[QPoint], Any]


@dataclass
class Slot:
    key: str
    label: str
    group: str
    overlay: Any                                   # 창, 또는 창 클래스·창을 만드는 함수(처음 필요할 때 만듦)
    lock: LockStore | LockFollows
    pos: PosStore | None = None
    default_pos: Callable[[Any], QPoint | None] | None = None   # (창) → 기본 자리(game_area 기준), 없으면 None
    active: Callable[[], bool] = lambda: True
    used: Callable[[], bool] = lambda: True
    content: Callable[[], bool] = lambda: False
    allowed: Callable[[], bool] = lambda: True
    boss_gate: Callable[[], bool] | None = None    # 보스바가 보일 때만(공용 DebuffOverlayGate의 지금 값)
    preview: Callable[[], bool] | None = None      # 알림 미리보기가 떠 있을 시간인가(버튼이 있는 창만)
    own_front: Callable[[], bool] | None = None    # 우리 앱이 앞일 때도 잠긴 내용 표시
    front: Callable[[], tuple] | None = None       # () → (게임 앞, 우리 앱 앞) — 없으면 부품 기본(main_window watcher)
    unlocked_sample: bool = True                   # False: 잠금 기본값이 풀림인 창(생명바 등) — 풀려 있어도 자기 화면·게임에서 내용이 있을 때만
    pauses: bool = True                            # False: 전투 보조 일시정지와 무관(편의 기능 — 요리·알람 목록·알바 메모)
    pinned: Callable[[], bool] | None = None       # 자동 자리에 붙어 있는 동안 늘 잠금(클릭 통과)
    on_show: Callable[[Any], None] | None = None   # 뜬 직후 한 번(창 핸들이 있어야 하는 일)
    fill: Callable[[Any], None] | None = None      # 띄우기 직전 내용 넣기(창이 처음 만들어질 때도)
    edit_key: str | None = None                    # 화면 편집 한 줄로 묶음(쿨다운 목록·경고 = 'cooldown')
    resettable: bool = True                        # '체크한 창 기본 자리로' 대상인가(default_pos가 있을 때)
    edit_enabled: Callable[[], bool] | None = None  # 편집 목록 '사용 중' 판단 = 스위치 값(없으면 active)
    set_used: Callable[[bool], Any] | None = None  # 편집 목록 스위치가 바꾸는 값(홈·기능 화면과 같은 경로, 명세 3부)
    set_ok: Callable[[], bool] | None = None       # 그 값을 지금 바꿀 수 있나(자동 찾기 비상 꺼짐이면 사용 값이 없음)
    edit_hint: str | Callable[[], str] = ""        # 편집 목록 이름 아래 한 줄 — 언제 보이나
    edit_blocked: Callable[[], str] | None = None  # 지금은 편집 스위치로 켤 수 없는 까닭(없으면 "")
    edit_sample: Callable[[], bool] | None = None  # 켜져 있어도 띄울 창이 없는 상태(소리로만 알림)면 False
    in_edit: bool = True                           # False: 화면 편집 목록에 줄이 없는 창(옮기지 않는 안내 카드)
    listed: Callable[[], bool] | None = None       # 만들어 둔 것이 있나(메모 자리·스킬) — 없으면 줄도 없음
    # 부품 상태
    _widget: Any = field(default=None, repr=False)
    _saved: bool = field(default=False, repr=False)
    _released: bool = field(default=False, repr=False)

    @property
    def widget(self):
        return self._widget

    @property
    def edit_group(self) -> str:
        return self.edit_key or self.key


def _safe(fn, default=False):
    try:
        return fn()
    except Exception:  # noqa: BLE001 — 한 기능 상태 읽기 실패가 다른 창 판단을 막지 않게
        return default


def _hint(slot: Slot) -> str:
    text = _safe(slot.edit_hint, "") if callable(slot.edit_hint) else slot.edit_hint
    from .screen_edit_targets import HINTS
    return text or HINTS.get(slot.edit_group, "")


class OverlayHost:
    def __init__(self) -> None:
        self._slots: dict[str, Slot] = {}
        self._edit_unlocked: set[str] = set()
        self._shutting_down = False
        self._front_fn: Callable[[], tuple] | None = None
        self._paused_fn: Callable[[], bool] = lambda: False
        self._screen_fn: Callable[[], Any] | None = None
        self._timer = None

    # ---- 설정(main_window) ----
    def configure(self, *, front=None, paused=None, screen=None) -> None:
        """front: () → (게임 앞, 우리 앱 앞), paused: () → 전투 보조 일시정지, screen: () → 게임 모니터 QScreen."""
        self._shutting_down = False
        if front is not None:
            self._front_fn = front
        if paused is not None:
            self._paused_fn = paused
        if screen is not None:
            self._screen_fn = screen
        self._ensure_timer()

    def _ensure_timer(self) -> None:
        if self._timer is None:
            from PySide6.QtCore import QTimer
            self._timer = QTimer()
            self._timer.setInterval(TICK_MS)
            self._timer.timeout.connect(self.refresh)
        if not self._timer.isActive():
            self._timer.start()

    # ---- 등록 ----
    def register(self, slot: Slot) -> Slot:
        old = self._slots.pop(slot.key, None)
        if old is not None and old._widget is not None and old._widget is not slot.overlay:
            self._close(old)
        if not callable(slot.overlay):     # 이미 만든 창. 함수·창 클래스면 처음 필요할 때 만듦
            self._adopt(slot, slot.overlay)
        self._slots[slot.key] = slot
        return slot

    def release(self, key: str) -> None:
        """기능이 끝남(탭 종료) — 창을 닫고 목록에서 뺌."""
        slot = self._slots.pop(key, None)
        if slot is not None:
            self._close(slot)

    def slot(self, key: str) -> Slot | None:
        return self._slots.get(key)

    def slots(self) -> list[Slot]:
        return list(self._slots.values())

    def visible_windows(self) -> list:
        """지금 보이는 등록 창(화면 편집이 막 위로 올릴 견본)."""
        return [s._widget for s in self._slots.values() if s._widget is not None and s._widget.isVisible()]

    def overlay(self, key: str, *, create: bool = True):
        """창(필요하면 만듦) — 기능이 내용을 넣거나 크기를 읽을 때."""
        slot = self._slots.get(key)
        if slot is None:
            return None
        if slot._widget is None and create:
            self._adopt(slot, slot.overlay())
        return slot._widget

    def _adopt(self, slot: Slot, widget) -> None:
        slot._widget = widget
        widget.moved.connect(lambda s=slot: self._on_moved(s))
        point = _safe(slot.pos.load, None) if slot.pos is not None else None
        slot._saved = point is not None
        if point is not None:
            widget.move(point)
        else:
            self._place_default(slot)
        widget.set_locked(True)
        if slot.fill is not None:
            slot.fill(widget)

    # ---- 상태 ----
    def game_screen(self):
        if self._screen_fn is not None:
            screen = _safe(self._screen_fn, None)
            if screen is not None:
                return screen
        from PySide6.QtGui import QGuiApplication
        return QGuiApplication.primaryScreen()

    def game_area(self, *, full: bool = False) -> QRect | None:
        """기본 자리 기준 = 게임 모니터(모르면 기본 모니터). full=True면 모니터 전체, 아니면 작업 영역."""
        screen = self.game_screen()
        if screen is None:
            return None
        return screen.geometry() if full else screen.availableGeometry()

    def editing(self) -> bool:
        from . import screen_edit
        return screen_edit.active()

    def paused(self) -> bool:
        return bool(_safe(self._paused_fn, False))

    def _front(self, slot: Slot) -> tuple:
        fn = slot.front or self._front_fn
        if fn is None:
            return False, False
        got = _safe(fn, (False, False))
        return bool(got[0]), bool(got[1])

    def locked(self, key: str) -> bool:
        """탭 잠금 값(편집 풀기와 따로)."""
        slot = self._slots.get(key)
        return True if slot is None else bool(_safe(slot.lock.load, True))

    def view(self, slot: Slot) -> View:
        game, own = self._front(slot)
        widget = slot._widget
        return View(
            shutting_down=self._shutting_down or slot._released,
            allowed=bool(_safe(slot.allowed)),
            used=bool(_safe(slot.used)),
            editing=self.editing(),
            edit_unlocked=slot.edit_group in self._edit_unlocked,
            paused=slot.pauses and self.paused(),
            locked=self.locked(slot.key),
            active=bool(_safe(slot.active)),
            content=bool(_safe(slot.content)),
            game_front=game,
            own_front=own,
            own_front_shows=bool(slot.own_front is not None and _safe(slot.own_front)),
            dragging=bool(widget is not None and widget.dragging),
            unlocked_sample=slot.unlocked_sample,
            gate_open=True if slot.boss_gate is None else bool(_safe(slot.boss_gate, True)),
            pinned=bool(slot.pinned is not None and _safe(slot.pinned)),
            preview=bool(slot.preview is not None and _safe(slot.preview)),
        )

    # ---- 반영 ----
    def refresh(self, *keys: str) -> None:
        """지금 상태로 창 보이기·잠금을 맞춘다(키를 주면 그 창만)."""
        for slot in [self._slots[k] for k in keys if k in self._slots] if keys else list(self._slots.values()):
            self._apply(slot)

    def _apply(self, slot: Slot) -> None:
        v = self.view(slot)
        visible = decide(v)
        unlocked = shows_unlocked(v)
        widget = slot._widget
        if widget is None:
            if not visible:
                return
            widget = self.overlay(slot.key)
        if widget.locked == unlocked:
            widget.set_locked(not unlocked)
        if not visible:
            if widget.isVisible():
                with by_host():
                    widget.hide()
            return
        if slot.fill is not None:
            slot.fill(widget)
        if not slot._saved and not widget.dragging:
            self._place_default(slot)  # 저장 자리 없으면 지금 크기·게임 모니터 기준 기본 자리(따라감)
        if not widget.isVisible():
            with by_host():
                widget.show()
            from . import overlay_capture
            overlay_capture.raise_overlay(widget)
            if widget.locked and widget.CLICK_THROUGH:
                from ..system.clickthrough import set_click_through
                set_click_through(widget, True)  # 게임 조작 막지 않게(처음 뜰 때 창 핸들이 생김)
            if slot.on_show is not None:
                _safe(lambda: slot.on_show(widget))

    # ---- 자리 ----
    def _place_default(self, slot: Slot) -> None:
        if slot.default_pos is None or slot._widget is None:
            return
        point = _safe(lambda: slot.default_pos(slot._widget), None)
        if point is not None:
            slot._widget.move(point)

    def _on_moved(self, slot: Slot) -> None:
        if slot.pos is None or slot._widget is None:
            return
        if _safe(lambda: slot.pos.save(slot._widget.pos())) is not False:
            slot._saved = True

    def follow_default(self, key: str) -> None:
        """저장 자리가 없으면 지금 기본 자리로(숨어 있어도) — 이 창 자리에 기대는 다른 창의 기본 자리를 계산하기 전에."""
        slot = self._slots.get(key)
        if slot is not None and not slot._saved and slot._widget is not None and not slot._widget.dragging:
            self._place_default(slot)

    def reload_position(self, *keys: str) -> None:
        """설정의 저장 자리를 다시 읽어 옮김(기본 배치 단추처럼 기능이 자리를 직접 저장한 뒤). 저장 자리가 없으면 다시 기본 자리를 따라감."""
        for slot in [self._slots[k] for k in keys if k in self._slots]:
            point = _safe(slot.pos.load, None) if slot.pos is not None else None
            slot._saved = point is not None
            if slot._widget is None:
                continue
            if point is not None:
                slot._widget.move(point)
            else:
                self._place_default(slot)

    def forget_position(self, key: str) -> None:
        """저장 자리 없음으로(다음 반영 때 기본 자리) — '기본 자리로'와 테스트."""
        slot = self._slots.get(key)
        if slot is not None:
            slot._saved = False

    def reset_position(self, key: str) -> None:
        """'기본 자리로': 기본 자리로 옮기고 그 자리를 저장(예전 화면 편집 동작 그대로)."""
        slot = self._slots.get(key)
        if slot is None or slot.default_pos is None:
            return
        self.overlay(key)
        if slot.fill is not None:
            slot.fill(slot._widget)
        slot._saved = False
        self._place_default(slot)
        self._on_moved(slot)

    # ---- 화면 편집 ----
    def edit_unlocked(self, group: str) -> bool:
        return group in self._edit_unlocked

    def set_edit_unlocked(self, group: str, on: bool) -> None:
        """편집용 풀기 — 탭 잠금 값·버튼은 그대로. 끌 때(편집 끝내기·체크 해제) 자기 잠금을 가진 창은 잠금으로 저장."""
        if on:
            self._edit_unlocked.add(group)
        else:
            was = group in self._edit_unlocked
            self._edit_unlocked.discard(group)
            if was:
                for slot in self._group(group):
                    if isinstance(slot.lock, LockStore) and not self.locked(slot.key):
                        _safe(lambda s=slot: s.lock.save(True))
        self.refresh(*[s.key for s in self._group(group)])

    def _group(self, group: str) -> list[Slot]:
        return [s for s in self._slots.values() if s.edit_group == group]

    def edit_targets(self) -> list:
        """화면 편집 목록 줄(등록 순서, 같은 edit_key는 한 줄)."""
        from .screen_edit import Target
        targets, seen = [], set()
        for slot in self._slots.values():
            group = slot.edit_group
            if group in seen or not slot.in_edit:
                continue
            seen.add(group)
            members = self._group(group)
            first = members[0]

            def enabled(first=first):
                fn = first.edit_enabled or first.active
                return bool(_safe(fn))

            def allowed(members=members):
                return any(_safe(s.allowed) and (s.listed is None or _safe(s.listed)) for s in members)

            def unlocked(members=members, group=group):
                # 편집에서 풀었거나 탭에서 이미 풀어 둔 창(편집 시작 때 처음 체크 — 화면 편집은 체크마다 set_unlocked를 부름)
                return group in self._edit_unlocked or any(_safe(s.allowed) and not self.locked(s.key) for s in members)

            resettable = [s for s in members if s.default_pos is not None and s.resettable]

            def reset(resettable=resettable):
                for s in resettable:
                    self.reset_position(s.key)
            targets.append(Target(group, first.label, first.group, enabled, unlocked,
                                  lambda on, group=group: self.set_edit_unlocked(group, on),
                                  allowed=allowed, reset=reset if resettable else None, set_used=first.set_used if first.set_ok is None or _safe(first.set_ok) else None,
                                  hint=lambda first=first: _hint(first),
                                  blocked=lambda first=first: (_safe(first.edit_blocked, "") or "") if first.edit_blocked else "",
                                  sample=lambda first=first: first.edit_sample is None or bool(_safe(first.edit_sample))))
        return targets

    # ---- 일시정지·종료 ----
    def set_paused(self, _paused: bool | None = None) -> None:
        """일시정지 값은 configure(paused=...)로 읽는다 — 바뀌면 한 번 반영."""
        self.refresh()

    def shutdown(self) -> None:
        self._shutting_down = True
        self._edit_unlocked.clear()
        if self._timer is not None:
            self._timer.stop()
        for slot in list(self._slots.values()):
            self._close(slot)
        self._slots.clear()

    def _close(self, slot: Slot) -> None:
        slot._released = True
        widget, slot._widget = slot._widget, None
        if widget is not None:
            try:
                with by_host():
                    widget.close()
            except RuntimeError:
                pass


_HOST: OverlayHost | None = None


def host() -> OverlayHost:
    global _HOST
    if _HOST is None:
        _HOST = OverlayHost()
    return _HOST


def reset_for_tests() -> None:
    """새 부품으로(테스트 사이 등록이 남지 않게)."""
    global _HOST
    if _HOST is not None:
        _HOST.shutdown()
    _HOST = None
