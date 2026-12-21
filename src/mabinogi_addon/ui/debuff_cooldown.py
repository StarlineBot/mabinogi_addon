"""디버프 트래커 안 '쿨다운 알림' — 제작자 전용(docs/collapse-cooldown-spec.md 12-17 개편).

디버프 엔진이 이미 읽는 보스 디버프 줄에서 '새로 걸린' 순간부터 항목별 쿨다운을 센다(누가 썼든, 마지막 걸림 기준).
화면(사용자 12-18 — 공용 줄 0개): 항목 설정의 '쿨다운 알림' 상자(값·소리·목록 창 보이기 + 안내),
창 위치는 디버프 탭 '위치 잠금' 하나로(풀면 목록·경고 견본이 같이 나옴).
창: 쿨다운 목록 하나(아이콘·이름·남은 시간/가능), 쿨다운 경고 하나(먼저 온 것부터 차례로).
일반 사용자에게는 상자·창·감지 모두 없다.

12-19(사용자): 버프 트래커의 '수호의 축복'도 같은 목록·경고 창 하나에(창이 늘지 않게). 버프 항목 설정에 같은 모양 상자,
버프 엔진의 '새로 나타난' 순간(BuffEngine.onset)부터 셈. 초기화(투아림 100%·보스 끝·재시도·HP 0)도 같다.
창 위치는 지금처럼 디버프 탭 '위치 잠금' 하나로(버프 오버레이를 옮길 때 견본이 끼어들지 않게).
"""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QVBoxLayout

from .. import config, feature_access
from ..feature_access import Recheck
from types import SimpleNamespace

from ..tracker.debuff_cooldown import (BUFF_COOLDOWN_TARGETS, COLLAPSE, COOLDOWN_RANGE, COOLDOWN_TARGETS, LEAD_RANGE,
                                       OFFSET_RANGE, CooldownBoard, default_item, load_item, migrate, warning_text)
from .widgets import SuffixSpinBox, checkbox, hint_label

CONFIG_KEY = "debuffCooldown"
SOUND_FILE = "쿨다운 알림.mp3"  # 모든 항목 공용(12-17 결정) — 사용자 12-20 고름(universfield level-up, -1.8 dB로 -18.1 LUFS — 다른 알림음에 맞춤), 없으면 조용히
# 던전이 끝나면 쿨이 안 보이게(사용자 12-18 '끝났는데도 계속 돌아감'). 보스바 '없음'은 이미 ~1.8초 유예 뒤 신호다.
# 보스바 사라짐 비우기 기준은 파티원 빠짐 알림과 공용(tracker/boss_gone.py, 12-21): 45초 계속 없음 · 죽은 보스(HP ≤3%) 5초
from ..tracker.boss_gone import BOSS_DEAD_HP, BOSS_DEAD_RESET_SEC, BOSS_GONE_RESET_SEC  # noqa: E402,F401
from ..tracker.boss_gone import expired as boss_gone_expired  # noqa: E402
BOSS_RETRY_TICKS = 2  # HP가 낮아졌던 보스가 다시 100%로 이만큼 연속 확정되면 재시도(새 전투)로 보고 비운다(사용자 12-18)
READY_PILL_SEC = 5.0  # 목록 창 옆 '사용 가능!' 알약 — 가능해진 순간부터(docs/screen-edit-mode-spec.md 1-3)


def read_section() -> dict:
    """저장값(0.74.0 형식이면 새 형식으로 읽음 — 파일은 화면이 처음 뜰 때 한 번 옮김)."""
    return migrate(config._read_local_config().get(CONFIG_KEY))[0]


def tracked_debuff_ids() -> set[str]:
    """'이 디버프 추적'을 켠(지우지도 숨기지도 않은) 디버프."""
    from ..catalog import available_debuff_catalog
    hidden = {s.id for s in config.load_debuff_settings() if s.hidden}
    return {b.id for b in available_debuff_catalog() if b.id not in hidden}


def enabled_ids() -> list[str]:
    """쿨다운 추적을 켠 디버프 — 제작자이고, 그 디버프를 추적 중일 때만(사용자 결정 12-17 '추적 켤 때만')."""
    if not feature_access.is_creator():
        return []
    section = read_section()
    items = section.get("items") if isinstance(section.get("items"), dict) else {}
    tracked = tracked_debuff_ids()
    return [did for did in dict.fromkeys([COLLAPSE, *items])
            if did in COOLDOWN_TARGETS and did in tracked and load_item(section, did).on]


class DebuffCooldown(QObject):
    access_changed = Signal(bool)
    tracking_needed = Signal()  # 디버프 엔진이 켠 항목을 안 보고 있음 → 다시 구성
    items_changed = Signal()  # 켠 항목이 바뀜 → 엔진 템플릿 확인

    def __init__(self, tab, *, clock=time.monotonic):
        super().__init__(tab)
        self._tab = tab
        self._now = clock
        self._engine_fn = None
        self._buff_engine_fn = None
        self._buff_tab = None  # attach_buff_tab — 버프 트래커(수호의 축복)
        self._boss_present_fn = None
        self._boss_hp_fn = None
        self._last_boss_hp = None  # 보스바가 보일 때 마지막으로 읽힌 확정 HP(%)
        self._boss_hp_dropped = False  # 이번 전투에서 확정 HP ≤99를 봄(재시도 판단용)
        self._boss_full_ticks = 0  # 그 뒤 확정 HP 100 연속 틱 수
        self._boss_zero_ticks = 0  # 확정 HP 0 연속 틱 수(보스 죽음 — 바로 비움)
        self._watcher_fn = None
        self._shutting_down = False
        self._notifier = None
        self._requested = None
        self._boss_gone_since = None
        # 보이기는 디버프 오버레이 '보스바가 보일 때만'과 같은 게이트(사용자 12-21 '보스 체력바 오버레이랑 같은 방식'):
        # 보스 영역이 있으면 보스바가 보일 때만 목록·경고, 안 보여도 세기는 계속. 영역 없으면 늘 보임.
        from ..debuff_gate import DebuffOverlayGate
        self._gate = DebuffOverlayGate()
        self._held_sound: set[str] = set()  # 숨은 동안 가능해진 항목(소리 켬) — 다시 보일 때 한 번
        self._preview_until = float('-inf')
        self._current = None
        self._icons: dict[str, QPixmap] = {}
        self._last_access = None
        self.board = CooldownBoard()
        self._migrate_once()
        section = read_section()

        from .cooldown_list_overlay import CooldownListOverlay
        from .pattern_overlay import PatternWarningOverlay
        self._list = CooldownListOverlay()
        from .inplace_marks import ReadyPillOverlay
        self._pills = ReadyPillOverlay()  # 목록 창 옆 '사용 가능!'(1-3, 12-19)
        self._ready_since: dict[str, float] = {}  # 가능해진 순간(줄이 가능인 동안만)
        self._area_fn = None  # () → 기본 자리 기준 화면 영역(게임 모니터 availableGeometry) — main_window가 연결
        self._warning = PatternWarningOverlay(sample='붕괴의 파동 가능 10초 전', font_scale=.85,
                                              bold=False, text_color='#F2E8CB')
        self._positioned = {}
        for overlay, key in ((self._list, 'listPos'), (self._warning, 'warnPos')):
            overlay.moved.connect(lambda o=overlay, k=key: self._save_position(o, k))
            pos = section.get(key)
            ok = isinstance(pos, dict) and all(type(pos.get(k)) is int for k in ('x', 'y'))
            self._positioned[key] = ok
            if ok:
                overlay.move(pos['x'], pos['y'])

        # 항목 설정 '쿨다운 알림' 상자('표시' 상자 아래) — 디버프 탭용. 버프 탭 상자는 attach_buff_tab에서 같은 모양으로.
        self._boxes = {'debuff': self._make_box('debuff', section)}
        debuff_box = self._boxes['debuff']
        self.item_box, self.on_check = debuff_box.item_box, debuff_box.on_check
        self.cooldown_spin, self.lead_spin, self.offset_spin = debuff_box.cooldown_spin, debuff_box.lead_spin, debuff_box.offset_spin
        self.sound, self.list_check = debuff_box.sound, debuff_box.list_check
        self.buff_box = None
        self._tab_locked = tab.lock_btn.isChecked()
        self._edit_unlocked = False  # 화면 편집에서 이 창만 풀기(탭 잠금과 따로)
        tab.lock_toggled.connect(self.set_tab_locked)

        self.refresh_items()
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._apply_access()

    def _make_box(self, kind, section, hint="└ 경고·목록 창 위치는 위 '위치 잠금'을 풀면 디버프 오버레이와 함께 옮길 수 있어요."):
        from .settings_layout import name_label
        b = SimpleNamespace(kind=kind, current=None)
        b.item_box = QGroupBox('쿨다운 알림')
        box = QVBoxLayout(b.item_box)
        box.setSpacing(6)
        b.on_check = checkbox('쿨다운 추적 (새로 걸린 순간부터 셈)' if kind == 'debuff' else '쿨다운 추적 (새로 나타난 순간부터 셈)')
        b.on_check.toggled.connect(lambda on, b=b: self._on_toggled(on, b))
        box.addWidget(b.on_check)
        spins = ('쿨다운', '미리 알림', '시간 보정')

        def spin(lo_hi, suffix):
            widget = SuffixSpinBox()
            widget.setRange(*lo_hi)
            widget.setSuffix(suffix)
            widget.setFixedWidth(90)
            widget.valueChanged.connect(lambda _v, b=b: self._save_item(b))
            return widget

        b.cooldown_spin = spin(COOLDOWN_RANGE, ' 초')
        b.lead_spin = spin(LEAD_RANGE, ' 초 전')
        b.offset_spin = spin(OFFSET_RANGE, ' 초')
        for name, widget in zip(spins, (b.cooldown_spin, b.lead_spin, b.offset_spin)):
            line = QHBoxLayout()
            line.addWidget(name_label(name, spins))
            line.addWidget(widget)
            if widget is b.offset_spin:
                line.addWidget(hint_label('늦으면 +, 빠르면 −'))
            line.addStretch()
            box.addLayout(line)
        b.sound = checkbox('소리 알림')
        b.sound.toggled.connect(lambda on, b=b: self._on_sound_toggled(on, b))
        box.addWidget(b.sound)
        # 목록 창을 띄울지 따로(사용자 12-17) — 꺼도 세기·가운데 경고·소리는 그대로. 창은 하나라 버프·디버프 상자가 같은 값
        b.list_check = checkbox('쿨다운 목록 창 보이기')
        b.list_check.setChecked(section.get('listVisible') is not False)
        b.list_check.toggled.connect(self._save_list_visible)
        box.addWidget(b.list_check)
        box.addWidget(hint_label(hint))
        b.item_box.setVisible(False)
        return b

    def attach_buff_tab(self, buff_tab):
        """버프 트래커에도 같은 상자(수호의 축복, 12-19) — 같은 목록·경고 창·같은 설정 section."""
        self._buff_tab = buff_tab
        b = self._boxes['buff'] = self._make_box(
            'buff', read_section(), "└ 붕괴의 파동과 같은 목록·경고 창이에요. 창 위치는 디버프 트래커의 '위치 잠금'을 풀면 옮길 수 있어요.")
        self.buff_box = b
        buff_tab.tracking_changed.connect(self.refresh_items)
        buff_tab.catalog_changed.connect(self.refresh_items)
        buff_tab.attach_cooldown(self)
        self.refresh_items()
        self._last_access = None
        self._apply_access()
        return b.item_box

    # ---- 설정 ----
    @staticmethod
    def _migrate_once():
        raw = config._read_local_config()
        section, changed = migrate(raw.get(CONFIG_KEY))
        if changed and raw.get(CONFIG_KEY) is not None:
            raw[CONFIG_KEY] = section
            try:
                config._write_local_config(raw)
            except OSError:
                pass  # 다음 실행에 다시 옮긴다(읽기는 늘 새 형식으로)

    def _write(self, update) -> bool:
        if not self._allowed():
            return False
        raw = config._read_local_config()
        section = migrate(raw.get(CONFIG_KEY))[0]
        update(section)
        raw[CONFIG_KEY] = section
        try:
            config._write_local_config(raw)
            return True
        except OSError:
            return False

    @staticmethod
    def _is_buff(did):
        return did in BUFF_COOLDOWN_TARGETS

    def _source_tab(self, did):
        return self._buff_tab if self._is_buff(did) else self._tab

    def _label(self, did):
        tab = self._source_tab(did)
        return did if tab is None else tab._display_name(did)

    def _ids(self):
        ids = [did for did in self._tab._order if did in COOLDOWN_TARGETS]
        if self._buff_tab is not None:
            ids += [bid for bid in self._buff_tab._order if bid in BUFF_COOLDOWN_TARGETS and bid in self._buff_tab._catalog]
        return ids

    def _tracked(self, did):
        """'이 디버프(버프) 추적'을 켠 항목만 센다(사용자 결정 12-17) — 끈 항목은 저장값 on이어도 board에서 뺀다."""
        tab = self._source_tab(did)
        settings = None if tab is None else tab._settings.get(did)
        return settings is not None and not settings.hidden

    def set_tracked(self, tracked, kind='debuff'):
        """추적을 끈 동안 상자 전체를 흐리게(값은 그대로 보존·표시 — 다시 켜면 그대로)."""
        box = self._boxes.get(kind)
        if box is not None:
            box.item_box.setEnabled(bool(tracked))

    def refresh_items(self):
        """디버프(·버프) 목록 순서·이름에 맞춰 추적 중이고 켠 항목을 다시 모은다."""
        section = read_section()
        items = [load_item(section, did, self._label(did)) for did in self._ids() if self._tracked(did)]
        self.board.set_items([item for item in items if item.on])
        self._icons.clear()
        self._list.set_sample_rows(self._sample_rows())
        if self._last_access is not None:
            self._apply_window_lock()

    def select(self, did, kind='debuff'):
        """고른 디버프(버프) — 쿨다운 알림 대상(붕괴의 파동·수호의 축복)일 때만 상자를 보임(사용자 12-17·12-19)."""
        b = self._boxes.get(kind)
        if b is None:
            return
        targets = BUFF_COOLDOWN_TARGETS if kind == 'buff' else COOLDOWN_TARGETS
        b.current = did if did in targets else None
        if kind == 'debuff':
            self._current = b.current
        b.item_box.setVisible(bool(self._last_access) and b.current is not None)
        if b.current is None:
            return
        did = b.current
        item = load_item(read_section(), did, self._label(did))
        widgets = (b.on_check, b.cooldown_spin, b.lead_spin, b.offset_spin, b.sound)
        blockers = [QSignalBlocker(w) for w in widgets]
        b.on_check.setChecked(item.on)
        b.cooldown_spin.setValue(item.cooldown)
        b.lead_spin.setValue(item.lead)
        b.offset_spin.setValue(item.offset)
        b.sound.setChecked(item.sound)
        del blockers
        self._enable_fields(item.on, b)

    def select_buff(self, bid):
        self.select(bid, 'buff')

    def _enable_fields(self, on, b=None):
        b = b or self._boxes['debuff']
        for widget in (b.cooldown_spin, b.lead_spin, b.offset_spin, b.sound):
            widget.setEnabled(on)

    def _on_toggled(self, on, b=None):
        b = b or self._boxes['debuff']
        did = b.current
        if did is None:
            return
        if on and did not in (COLLAPSE, *BUFF_COOLDOWN_TARGETS) and did not in (read_section().get('items') or {}):
            # 처음 켜면 그 항목의 기본값(60초·5초 전·0)으로
            item = default_item(did, self._label(did))
            for widget, value in ((b.cooldown_spin, item.cooldown), (b.lead_spin, item.lead),
                                  (b.offset_spin, item.offset)):
                with QSignalBlocker(widget):
                    widget.setValue(value)
        self._enable_fields(on, b)
        self._save_item(b)

    def _save_item(self, b=None):
        b = b if isinstance(b, SimpleNamespace) else self._boxes['debuff']
        did = b.current
        if did is None:
            return
        values = dict(on=b.on_check.isChecked(), cooldown=b.cooldown_spin.value(), lead=b.lead_spin.value(),
                      offset=b.offset_spin.value(), sound=b.sound.isChecked())

        def update(section):
            items = section.get('items')
            items = dict(items) if isinstance(items, dict) else {}
            items[did] = values
            section['items'] = items
        if self._write(update):
            self.refresh_items()
            self.items_changed.emit()

    def _save_list_visible(self, on):
        if not on and self._list.locked:
            self._list._timer.stop()
            self._list.hide()
        ok = self._write(lambda section: section.__setitem__('listVisible', bool(on)))
        for b in self._boxes.values():  # 창이 하나라 두 상자가 같은 값(실패면 되돌림)
            with QSignalBlocker(b.list_check):
                b.list_check.setChecked(bool(on) if ok else not on)
        self._apply_window_lock()  # 풀린 채 바꾸면 쓰는 창 견본도 바뀜

    def _save_position(self, overlay, key):
        point = dict(x=overlay.x(), y=overlay.y())
        if self._write(lambda section: section.__setitem__(key, point)):
            self._positioned[key] = True

    # ---- 권한 ----
    def _creator(self):
        check = self.__dict__.get('_creator_check')
        if check is None:
            check = self._creator_check = Recheck(lambda: feature_access.is_creator())
        return check()

    def login_refresh(self):
        check = self.__dict__.get('_creator_check')
        if check is not None:
            check.invalidate()
        self._tick()

    def _allowed(self):
        window = self._tab.window()
        return (not self._shutting_down and not getattr(window, '_closing', False)
                and not getattr(window, '_config_pending_restart', False) and self._creator())

    def _apply_access(self):
        allowed = self._allowed()
        if allowed != self._last_access:
            self._last_access = allowed
            for b in self._boxes.values():
                b.item_box.setVisible(allowed and b.current is not None)
            self._apply_window_lock()
            self.access_changed.emit(allowed)
            if allowed:
                self.items_changed.emit()
        return allowed

    # ---- 창 ----
    def _icon(self, did):
        pixmap = self._icons.get(did)
        if pixmap is None:
            tab = self._source_tab(did)
            buff = None if tab is None else tab._catalog.get(did)
            path = (buff.display_image or buff.match_icon) if buff is not None else None
            pixmap = QPixmap(str(path)) if path is not None else QPixmap()
            if not pixmap.isNull():
                pixmap = pixmap.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
            self._icons[did] = pixmap
        return pixmap

    def _sample_rows(self):
        ids = self.board.ids or [COLLAPSE]
        return [(self._icon(did), self._label(did), '가능' if i else '120초 전', bool(i)) for i, did in enumerate(ids)]

    def _place(self):
        """처음 자리(사용자 12-17): 쿨다운 목록 = 화면 오른쪽, 경고 = 화면 가운데.
        기준 모니터 = 게임 모니터(_area_fn, main_window가 연결) — 모르면 기본 모니터. 숨은 창의 screen()은 쓰지 않는다
        (다중 모니터에서 견본이 다른 모니터로 건너간 QA 반려 12-19)."""
        area = self._area()
        if area is None:
            return
        if not self._positioned['listPos']:
            self._list._relayout()
            self._list.move(area.right() - self._list.width() - 60, area.y() + area.height() * 3 // 10)
        if not self._positioned['warnPos']:
            self._warning._relayout()
            self._warning.move(area.x() + (area.width() - self._warning.width()) // 2,
                               area.y() + area.height() * 2 // 5)

    def _area(self):
        if self._area_fn is not None:
            try:
                area = self._area_fn()
            except Exception:  # noqa: BLE001 — 게임 창 조회 실패는 기본 모니터로
                area = None
            if area is not None:
                return area
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen is not None else None

    def set_tab_locked(self, locked):
        """디버프 탭 '위치 잠금' 하나로 쿨다운 목록·경고 창도(사용자 12-18): 풀면 견본이 나와 끌어 옮김, 잠그면 같이 고정."""
        self._tab_locked = bool(locked)
        self._apply_window_lock()

    def set_edit_unlocked(self, on):
        """화면 편집(docs/screen-edit-mode-spec.md 2부): 탭 잠금과 따로 이 창만 풀기 — 목록 창을 켠 사람은 목록만,
        끈 사람은 가운데 경고만(쓰는 창만). 끄면 탭 잠금 상태로 돌아감. 위치 저장은 탭과 같이 끌 때(moved)."""
        self._edit_unlocked = bool(on)
        self._apply_window_lock()

    def edit_unlocked(self):
        return not (self._list.locked and self._warning.locked)

    def _apply_window_lock(self):
        from . import screen_edit
        tab_locked = self._tab_locked or screen_edit.active()  # 화면 편집 중엔 이 창 칸으로만(디버프 목록 칸과 따로)
        locked = (tab_locked and not self._edit_unlocked) or not (self._last_access and (self.board.ids or self._edit_unlocked))
        # 탭 풀기·화면 편집 모두 '쓰는 창만'(QA 반려 12-21 — 목록 켠 사람은 가운데 경고를 안 쓰는데 탭 풀기에서 그 견본이 나옴):
        # 목록 창 켬 → 목록만, 끔 → 가운데 경고만.
        listed = self.list_check.isChecked()
        list_locked = locked or not listed
        warn_locked = locked or listed
        if list_locked != self._list.locked or warn_locked != self._warning.locked:
            self._list.set_sample_rows(self._sample_rows())
            self._list.set_locked(list_locked)
            self._warning.set_locked(warn_locked)
            if not locked:
                self._place()  # 풀린 견본 크기로 정한 뒤 자리(예전엔 잠긴 작은 폭으로 놓여 오른쪽 끝을 넘음)
            self._pills.set_pills(None, [])

    def _on_sound_toggled(self, on, b=None):
        self._save_item(b)
        if on:  # 소리 미리듣기 — 켜는 순간 한 번(파일 있을 때)
            self._play(preview=True)

    def _hide_live(self):
        previewing = self._now() < self._preview_until
        if not previewing:
            self._stop_audio()
        for overlay in (self._list, self._warning):
            if overlay.locked and not (overlay is self._warning and previewing):
                overlay._timer.stop()
                overlay.hide()
        self._pills.set_pills(None, [])

    # ---- 소리 ----
    def _sound_path(self):
        from .notifier import sound_path
        return sound_path(SOUND_FILE)

    def _play(self, *, preview=False):
        if (not self._allowed() or getattr(self._tab.window(), '_paused', False)
                or not preview and (not self._warning.locked or not self._game_active())):
            return
        try:
            sound = self._sound_path()
            if not sound.is_file():
                return
            from .notifier import SoundNotifier
            if self._notifier is None:
                self._notifier = SoundNotifier({'cooldown': sound}, parent=self, volume=0.8)
            self._notifier.play('cooldown', now=preview)
        except Exception:
            self._stop_audio()  # 소리 실패가 시계·화면 경고를 멈추지 않게

    def _stop_audio(self):
        notifier, self._notifier = self._notifier, None
        if notifier is not None:
            notifier.stop()
            notifier.deleteLater()

    # ---- 감시 ----
    def _engine(self):
        if self._engine_fn is not None:
            return self._engine_fn()
        return getattr(self._tab.window(), '_debuff_engine', None)

    def _buff_engine(self):
        if self._buff_engine_fn is not None:
            return self._buff_engine_fn()
        return getattr(self._tab.window(), '_engine', None)

    def _boss_present(self):
        """True/False = 보스바 신호, None = 보스바 영역이 없어 모름(그때는 디버프만 보고 센다)."""
        if self._boss_present_fn is not None:
            return self._boss_present_fn()
        boss = getattr(self._tab.window(), 'boss_tab', None)
        if boss is None or not boss.has_region():
            return None
        return bool(boss.is_boss_present())

    def _boss_hp(self):
        """보스 확정 HP(%) — 등록 보스만, 못 읽으면 None."""
        if self._boss_hp_fn is not None:
            return self._boss_hp_fn()
        boss = getattr(self._tab.window(), 'boss_tab', None)
        return None if boss is None else boss.stable_hp()

    def _game_active(self):
        if self._watcher_fn is not None:
            return self._watcher_fn()
        watcher = getattr(self._tab.window(), '_watcher', None)
        return bool(watcher is not None and watcher.is_game_active())

    def wants_boss_presence(self):
        """보스 존재 판정이 필요한가 — 쿨다운 알림을 세는 중(제작자·켠 항목 있음)일 때."""
        return bool(self._last_access) and bool(self.board.ids)

    def wants_tuarim(self):
        """투아림 판독이 필요한가 — 쿨다운 알림을 세는 중이면 100%(쿨타임 초기화)를 봐야 한다(사용자 12-18)."""
        return self.wants_boss_presence()

    def tuarim_full(self):
        """투아림 100%: 파티 전원 쿨타임 초기화 → 도는 줄을 바로 '가능'으로. 알림은 다음 틱의 경고 줄이 낸다."""
        if not self.wants_tuarim():
            return []
        return self.board.make_ready(self._now())

    def _stop(self):
        engine = self._engine()
        if engine is not None and hasattr(engine, "row_visible"):
            engine.row_visible = None
        self.board.reset()
        self._boss_gone_since = self._last_boss_hp = None
        self._boss_hp_dropped, self._boss_full_ticks = False, 0
        self._preview_until = float('-inf')
        self._stop_audio()
        self._ready_since.clear()
        self._held_sound.clear()
        self._pills.set_pills(None, [])
        for overlay in (self._list, self._warning):
            overlay._timer.stop()
            overlay.hide()

    def _tick(self):
        try:
            self._tick_once()
        except Exception:
            self._hide_live()

    def _tick_once(self):
        if not self._apply_access():
            self._stop()
            return
        paused = getattr(self._tab.window(), '_paused', False)
        for overlay in (self._list, self._warning):
            if overlay._paused != paused:
                overlay.set_paused(paused)
        ids = self.board.ids
        debuff_ids = [did for did in ids if not self._is_buff(did)]
        buff_ids = [did for did in ids if self._is_buff(did)]
        engine = self._engine() if debuff_ids else None
        buff_engine = self._buff_engine() if buff_ids else None
        if engine is not None:
            # 보스 체력바가 안 보이는 동안(패턴 등)은 디버프 줄도 안 보임 → 엔진이 그 시간을 '빈틈'으로 세지 않게(QA 반려 12-17).
            engine.row_visible = self._boss_present()
            missing = tuple(did for did in debuff_ids if not engine.tracks(did))
            if missing:
                key = (id(engine), missing)
                if self._requested != key:
                    self._requested = key
                    self.tracking_needed.emit()
                engine = None  # 디버프 쪽은 엔진이 다시 짜일 때까지 쉼(버프 쪽은 그대로)
        # 버프 엔진은 '이 버프 추적'을 켠 버프를 늘 판독한다(main _detect_ids) — 영역이 없거나 아직 다시 짜이는 중이면 쉼
        if buff_engine is not None and not all(buff_engine.tracks(bid) for bid in buff_ids):
            buff_engine = None
        if engine is None and buff_engine is None:
            self._hide_live()
            return
        now = self._now()

        def onset(did):
            source = buff_engine if self._is_buff(did) else engine
            return None if source is None else source.onset(did)
        # 보스 체력바가 패턴으로 사라져도 세기는 그대로(사용자 12-17), 보이기는 보스바와 같이(사용자 12-21 — 아래 _gate).
        # 던전이 끝나면 비운다(사용자 12-18): 죽은 보스(마지막 HP ≤BOSS_DEAD_HP)는 사라진 뒤 BOSS_DEAD_RESET_SEC,
        # 그 밖(HP 못 읽는 미등록 보스·살아 있음)은 BOSS_GONE_RESET_SEC 넘게 계속 없으면 — 세는 중이어도.
        # 수호의 축복(버프)도 같은 규칙(12-19).
        rows, _fresh = self.board.observe(onset, now)
        present = self._boss_present()
        if present:
            if self._boss_gone_since is not None:
                self._last_boss_hp = None  # 다시 보임 → 지금 보스 HP로 새로 판단(지난 보스 값 안 씀)
            hp = self._boss_hp()
            if hp is not None:
                self._last_boss_hp = hp
            self._boss_gone_since = None
            # 던전 재시도: 낮아졌던 보스 HP가 다시 100%(연속 확정) → 새 전투 시작과 같게 비움(알림 없음).
            # 처음부터 100%인 채 붕괴가 걸리는 건 그대로 센다(낮아진 적이 없으므로).
            # 보스 HP 0%(연속 확정) → 바가 사라지길 기다리지 않고 바로 비움(사용자 12-18 '0%가 되면 안 보이게').
            self._boss_zero_ticks = self._boss_zero_ticks + 1 if hp == 0 else 0
            if self._boss_zero_ticks >= BOSS_RETRY_TICKS:
                self.board.reset()
                self._boss_zero_ticks = 0
                rows = []
            if hp is not None and hp < 100:
                self._boss_hp_dropped, self._boss_full_ticks = True, 0
            elif hp == 100 and self._boss_hp_dropped:
                self._boss_full_ticks += 1
                if self._boss_full_ticks >= BOSS_RETRY_TICKS:
                    self.board.reset()
                    self._boss_hp_dropped, self._boss_full_ticks = False, 0
                    rows = []
        elif present is False:
            if self._boss_gone_since is None:
                self._boss_gone_since = now
            gone = now - self._boss_gone_since
            if rows and boss_gone_expired(gone, self._last_boss_hp):
                self.board.reset()
                self._boss_gone_since = self._last_boss_hp = None
                self._boss_hp_dropped, self._boss_full_ticks = False, 0
                rows = []
        else:
            self._boss_gone_since = None
        ready = {r.item.debuff for r in rows if r.ready}
        for did in list(self._ready_since):
            if did not in ready:
                del self._ready_since[did]  # 다시 씀(가능 아님) → 다음에 가능해지면 다시 알약
        became_ready = [r for r in rows if r.ready and r.item.debuff not in self._ready_since]
        for did in ready:
            self._ready_since.setdefault(did, now)
        game = self._game_active()
        shown = self._gate.update(now, enabled=True, registered=present is not None,
                                  present=present if game else None)
        if not rows:
            self._held_sound.clear()  # 비워짐(재시도·던전 끝) → 숨은 동안 가능해진 것도 안 울림
        if not rows or paused or not game:
            self._hide_live()
            return
        if not shown or self._boss_full_ticks:
            # 보스바 안 보임(또는 HP 다시 100% — 재시도 확인 중): 목록·경고·알약·소리 없이 세기만.
            # 가능해진 항목의 소리는 다시 보이고 비워지지 않았을 때 한 번, 미리 경고 글자는 버림(늦게 뜨지 않게).
            self._held_sound |= {r.item.debuff for r in became_ready if r.item.sound}
            self.board.drop_warnings()
            self._hide_live()
            return
        held = [r for r in rows if r.ready and r.item.debuff in self._held_sound]
        self._held_sound.clear()
        for r in held:
            self._ready_since[r.item.debuff] = now  # '사용 가능!' 알약도 다시 보인 때부터
        self._place()
        listed = self._boxes['debuff'].list_check.isChecked()
        if listed:
            self._list.show_rows([(self._icon(r.item.debuff), r.item.label, r.text, r.mark) for r in rows], 1000)
        elif self._list.locked:
            self._list.hide()
        self._show_pills(rows, now, listed)
        # 소리는 '사용 가능'이 되는 순간 한 번(QA 반려 12-21 — 사용자 '노랗게 됐을 때 소리가 남'; 고른 소리는 사용 가능 알림음).
        # 투아림 100%로 바로 가능해진 것(make_ready)도 같은 순간. 노란 미리 알림(가능 N초 전)은 소리 없이 표시만.
        if held or any(r.item.sound for r in became_ready):
            self._play()
        item, started = self.board.warning(now)
        if item is not None:
            if started:
                # 목록 창을 켠 사람은 가운데 글자 없이 목록 줄 강조로(가운데 알림 정리 12-19, screen-edit-mode-spec 1-1)
                if not listed:
                    self._warning.show_message(self.board.text or warning_text(item), 3000)
        elif self._warning.locked and now >= self._preview_until:
            self._warning.hide()

    def _show_pills(self, rows, now, listed):
        """가능해진 순간부터 READY_PILL_SEC 동안 그 줄 높이에 '사용 가능!'(1-3) — 목록 창이 떠 있을 때만(끈 사람은 1-1 가운데 경고)."""
        if not (listed and self._list.locked and self._list.isVisible()):
            self._pills.set_pills(None, [])
            return
        ys = [self._list.row_center_y(i) for i, r in enumerate(rows)
              if r.ready and now - self._ready_since.get(r.item.debuff, now) < READY_PILL_SEC]
        screen = self._list.screen()
        center = screen.geometry().center().x() if screen is not None else None
        self._pills.set_pills(self._list.geometry(), ys, screen_center_x=center)

    def set_paused(self, paused):
        for overlay in (self._list, self._warning):
            overlay.set_paused(paused)
            if not paused and not overlay.locked and self._allowed():
                overlay.set_locked(False)
        if paused:
            self._preview_until = float('-inf')
            self._stop_audio()

    def shutdown(self):
        self._stop()
        self._shutting_down = True
        self._timer.stop()
        self._list.close()
        self._warning.close()
        self._pills.close()
