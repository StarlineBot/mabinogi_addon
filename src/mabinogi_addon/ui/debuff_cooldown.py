"""디버프 트래커 안 '쿨다운 알림'(docs/collapse-cooldown-spec.md 12-17 개편). 0.78.0부터 모든 사용자(12-25 결정).

디버프 엔진이 이미 읽는 보스 디버프 줄에서 '새로 걸린' 순간부터 항목별 쿨다운을 센다(누가 썼든, 마지막 걸림 기준).
화면(사용자 12-18 — 공용 줄 0개): 항목 설정의 '쿨다운 알림' 상자(값·소리·목록 창 보이기 + 안내),
창 위치는 디버프 탭 '위치 잠금' 하나로(풀면 목록·경고 견본이 같이 나옴).
창: 쿨다운 목록 하나(아이콘·이름·남은 시간/가능), 쿨다운 경고 하나(먼저 온 것부터 차례로).

12-19(사용자): 버프 트래커의 '수호의 축복'도 같은 목록·경고 창 하나에(창이 늘지 않게). 버프 항목 설정에 같은 모양 상자,
버프 엔진의 '새로 나타난' 순간(BuffEngine.onset)부터 셈. 초기화(투아림 100%·보스 끝·재시도·HP 0)도 같다.
창 위치는 지금처럼 디버프 탭 '위치 잠금' 하나로(버프 오버레이를 옮길 때 견본이 끼어들지 않게).
"""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, QPoint, QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QVBoxLayout

from .. import config
from types import SimpleNamespace

from ..tracker.debuff_cooldown import (BUFF_COOLDOWN_TARGETS, COLLAPSE, COOLDOWN_RANGE, COOLDOWN_TARGETS, LEAD_RANGE,
                                       OFFSET_RANGE, CooldownBoard, default_item, load_item, migrate, warning_text)
from .widgets import SuffixSpinBox, checkbox, hint_label

CONFIG_KEY = "debuffCooldown"
SOUND_FILE = "쿨다운 알림.mp3"  # 모든 항목 공용(12-17 결정) — 사용자 12-20 고름(universfield level-up, -1.8 dB로 -18.1 LUFS — 다른 알림음에 맞춤), 없으면 조용히
# 던전이 끝나면 쿨이 안 보이게(사용자 12-18 '끝났는데도 계속 돌아감'). 보스바 '없음'은 이미 ~1.8초 유예 뒤 신호다.
# 보스바 사라짐 비우기 기준은 파티원 빠짐 알림과 공용(tracker/boss_gone.py, 12-21): 45초 계속 없음 · 죽은 보스(HP ≤3%) 5초
from ..tracker.boss_gone import BOSS_DEAD_HP, BOSS_DEAD_RESET_SEC, BOSS_GONE_RESET_SEC, BossGone  # noqa: E402,F401
BOSS_NEW_RISE = 20  # 바가 사라졌다 다시 나타났을 때 첫 확정 HP가 이만큼(%p) 넘게 높으면 새 보스(12-23) — 99.99%도 99로 읽혀 100%를 못 볼 수 있음
BOSS_RETRY_TICKS = 2  # HP가 낮아졌던 보스가 다시 100%로 이만큼 연속 확정되면 재시도(새 전투)로 보고 비운다(사용자 12-18)
LIST_KEY, WARN_KEY, EDIT_KEY = "cooldown_list", "cooldown_warn", "cooldown"  # 공용 부품(overlay_host) 창 키·화면 편집 한 줄
OFF_NOTES = {"buff": "버프 트래커를 켜면 알려요", "debuff": "디버프 트래커를 켜면 알려요"}  # 흐려진 까닭(파티원 빠짐 상자와 같은 줄)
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
    """쿨다운 추적을 켠 디버프 — 그 디버프를 추적 중일 때만(사용자 결정 12-17 '추적 켤 때만')."""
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
        self._boss_hp_dropped = False  # 이번 전투에서 확정 HP ≤99를 봄(재시도 판단용)
        self._boss_left = False  # 낮아진 HP를 본 뒤 바가 사라졌었나(이름 없는 보스의 재시도·새 보스 판단용)
        self._boss_last_hp = None  # 마지막 확정 HP(바가 사라지기 전 값과 비교)
        self._boss_full_ticks = 0  # 그 뒤 확정 HP 100 연속 틱 수
        self._boss_zero_ticks = 0  # 확정 HP 0 연속 틱 수(보스 죽음 — 바로 비움)
        self._watcher_fn = None
        self._shutting_down = False
        self._notifier = None
        self._sound_preview = False  # 지금 나는 소리가 '소리 알림'을 켤 때의 미리듣기인가
        self._requested = None
        self._boss_gone = BossGone()  # 보스바 사라짐 비우기(파티원 빠짐과 공용 tracker/boss_gone)
        # 보이기는 디버프 오버레이 '보스바가 보일 때만'과 같은 게이트(사용자 12-21 '보스 체력바 오버레이랑 같은 방식'):
        # 보스 영역이 있으면 보스바가 보일 때만 목록·경고, 안 보여도 세기는 계속. 영역 없으면 늘 보임.
        from ..debuff_gate import DebuffOverlayGate
        self._gate = DebuffOverlayGate()
        self._held_sound: set[str] = set()  # 숨은 동안 가능해진 항목(소리 켬) — 다시 보일 때 한 번
        self._current = None
        self._icons: dict[str, QPixmap] = {}
        self._had_region: set[str] = set()
        self._last_used = None  # 마지막으로 본 (버프, 디버프) 트래커 켜짐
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
        self._warning = PatternWarningOverlay(sample='붕괴의 파동 가능 10초 전', font_scale=.85,
                                              bold=False, text_color='#F2E8CB',
                                              on_change=lambda: self._refresh(WARN_KEY))

        # 항목 설정 '쿨다운 알림' 상자('표시' 상자 아래) — 디버프 탭용. 버프 탭 상자는 attach_buff_tab에서 같은 모양으로.
        self._boxes = {'debuff': self._make_box('debuff', section)}
        debuff_box = self._boxes['debuff']
        self.item_box, self.on_check = debuff_box.item_box, debuff_box.on_check
        self.cooldown_spin, self.lead_spin, self.offset_spin = debuff_box.cooldown_spin, debuff_box.lead_spin, debuff_box.offset_spin
        self.sound, self.list_check = debuff_box.sound, debuff_box.list_check
        self.buff_box = None
        self._tab_locked = tab.lock_btn.isChecked()
        tab.lock_toggled.connect(self.set_tab_locked)
        self._register()

        self.refresh_items()
        tab.use_switch.toggled.connect(self._on_use_changed)  # 홈·화면 편집에서 바꿔도 이 스위치가 따라 움직임
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._apply_access()

    def _make_box(self, kind, section, hint="└ 경고·목록 창 위치는 위 '위치 잠금'을 풀면 디버프 오버레이와 함께 옮길 수 있어요."):
        from .settings_layout import name_label
        b = SimpleNamespace(kind=kind, current=None, tracked=True)
        b.item_box = QGroupBox('쿨다운 알림')
        box = QVBoxLayout(b.item_box)
        box.setSpacing(6)
        b.off_note = hint_label(OFF_NOTES[kind])
        b.off_note.hide()
        box.addWidget(b.off_note)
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
        buff_tab.use_switch.toggled.connect(self._on_use_changed)
        self._apply_boxes()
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
            box.tracked = bool(tracked)
            self._apply_boxes()

    # ---- 트래커를 끄면 딸린 쿨다운도 멈춤(사용자 12-29): 버프 → 수호의 축복, 디버프 → 붕괴의 파동 ----
    def _tracker_on(self, kind):
        """그 트래커의 사용 값(홈·제목 옆·화면 편집과 같은 값 하나). 일시정지·엔진이 다시 짜이는 중은 '켜짐' 그대로.
        자동 찾기 꺼짐(비상 값)은 사용 값이 없고, 있던 저장 영역을 지운 것이 끈 것(처음부터 없으면 엔진도 셀 것도 없음)."""
        from .. import autofind_regions
        if autofind_regions.active():
            return autofind_regions.use_on(kind)
        if (getattr(self._tab.window(), '_buff_regions', None) or {}).get(kind):  # 저장 영역(main_window가 메모리에 둠)
            self._had_region.add(kind)
            return True
        return kind not in self._had_region

    def _apply_boxes(self):
        """상자 흐림·까닭 한 줄. 스위치가 없는 비상 값에서는 흐리지 않는다(use_switch.dim_when_off와 같은 규칙)."""
        from .. import autofind_regions
        for kind, b in self._boxes.items():
            used = autofind_regions.use_on(kind)
            b.off_note.setHidden(used)
            b.item_box.setEnabled(b.tracked and used)

    def _apply_used(self):
        """켜짐이 바뀌었으면 항목을 다시 모음(꺼진 쪽만 빠지고 다른 쪽 시계는 이어짐). 바뀌었으면 True."""
        used = tuple(self._tracker_on(kind) for kind in ('buff', 'debuff'))
        if used == self._last_used:
            return False
        self._last_used = used
        self._apply_boxes()
        self.refresh_items()
        return True

    def _on_use_changed(self, _on=None):
        if self._apply_used():
            self._tick()  # 줄·경고를 바로 지움

    def _edit_blocked(self):
        """화면 편집 줄 — 켤 트래커가 없으면 스위치를 눌러도 안 켜지는 까닭."""
        if any(self._tracker_on(kind) for kind in ('buff', 'debuff')):
            return ''
        return '버프나 디버프 트래커를 켜면 보여요'

    def refresh_items(self):
        """디버프(·버프) 목록 순서·이름에 맞춰 켜진 트래커에서 추적 중이고 켠 항목을 다시 모은다."""
        section = read_section()
        items = [load_item(section, did, self._label(did)) for did in self._ids()
                 if self._tracked(did) and self._tracker_on('buff' if self._is_buff(did) else 'debuff')]
        self.board.set_items([item for item in items if item.on])
        for did in set(self._ready_since) | self._held_sound:
            if did not in self.board.ids:  # 뺀 항목의 기다리던 소리·'사용 가능!'
                self._ready_since.pop(did, None)
                self._held_sound.discard(did)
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
        ok = self._write(lambda section: section.__setitem__('listVisible', bool(on)))
        for b in self._boxes.values():  # 창이 하나라 두 상자가 같은 값(실패면 되돌림)
            with QSignalBlocker(b.list_check):
                b.list_check.setChecked(bool(on) if ok else not on)
        self._apply_window_lock()  # 풀린 채 바꾸면 쓰는 창 견본도 바뀜

    # ---- 공용 부품 등록(docs/overlay-host-spec.md 1단계) — 창 보이기·잠금·자리·화면 편집은 부품이 ----
    def _register(self):
        from .overlay_host import COMBAT, LockFollows, PosStore, Slot, host

        def pos_store(key):
            def load():
                pos = read_section().get(key)
                ok = isinstance(pos, dict) and all(type(pos.get(k)) is int for k in ('x', 'y'))
                return QPoint(pos['x'], pos['y']) if ok else None

            def save(point):
                return self._write(lambda section: section.__setitem__(key, dict(x=point.x(), y=point.y())))
            return PosStore(load, save)

        # 잠금은 디버프 탭 '위치 잠금'을 따름(사용자 12-18), 쓰는 창만(12-21): 목록 창 켬 → 목록만, 끔 → 가운데 경고만
        common = dict(lock=LockFollows(lambda: self._tab_locked), allowed=self._allowed,
                      active=lambda: bool(self._last_access) and bool(self.board.ids), front=self._front,
                      boss_gate=lambda: self._gate.visible, edit_key=EDIT_KEY, edit_blocked=self._edit_blocked,
                      edit_enabled=lambda: bool(self.board.ids), set_used=self.set_used)
        host().register(Slot(LIST_KEY, "쿨다운 추적", COMBAT, overlay=self._list, pos=pos_store('listPos'),
                             default_pos=self._list_default, used=self._listed, content=self._list.has_rows,
                             **common))
        host().register(Slot(WARN_KEY, "쿨다운 추적", COMBAT, overlay=self._warning, pos=pos_store('warnPos'),
                             default_pos=self._warning_default, used=lambda: not self._listed(),
                             content=self._warning.has_message, **common))

    def set_used(self, on):
        """화면 편집 스위치 — 항목 설정의 '쿨다운 추적'과 같은 값. 끄면 켜 둔 항목을 기억했다가, 켜면 그 항목을 다시 켠다
        (기억이 없으면 붕괴의 파동)."""
        section = read_section()
        ids = [did for did in self._ids() if self._tracked(did)]
        if on:
            saved = section.get('lastOn')
            wanted = [did for did in saved if did in ids] if isinstance(saved, list) else []
            wanted = wanted or [did for did in ids if did == COLLAPSE]
            usable = [did for did in ids if self._tracker_on('buff' if self._is_buff(did) else 'debuff')]
            if not set(wanted) & set(usable):
                wanted += usable  # 기억한 것이 모두 꺼진 트래커 쪽이면 켜진 쪽도 — 스위치가 켜지지 않고 되돌아가지 않게
        else:
            wanted = [did for did in ids if load_item(section, did, self._label(did)).on]
        if not wanted:
            return

        def update(section):
            items = dict(section['items']) if isinstance(section.get('items'), dict) else {}
            for did in wanted:
                item = load_item(section, did, self._label(did))
                items[did] = {**dict(cooldown=item.cooldown, lead=item.lead, offset=item.offset, sound=item.sound),
                              **(items[did] if isinstance(items.get(did), dict) else {}), 'on': bool(on)}
            section['items'] = items
            if not on:
                section['lastOn'] = wanted
        if self._write(update):
            for kind, box in self._boxes.items():
                if box.current is not None:
                    self.select(box.current, kind)
            self.refresh_items()
            self.items_changed.emit()

    def _refresh(self, *keys):
        from .overlay_host import host
        host().refresh(*(keys or (LIST_KEY, WARN_KEY)))

    def _listed(self):
        return self._boxes['debuff'].list_check.isChecked()

    def _front(self):
        window = self._tab.window()
        watcher = getattr(window, '_watcher', None)
        try:
            own = bool(watcher is not None and watcher.is_self_active())
        except Exception:  # noqa: BLE001
            own = False
        return self._game_active(), own

    # ---- 권한 ----
    def _allowed(self):
        window = self._tab.window()
        return (not self._shutting_down and not getattr(window, '_closing', False)
                and not getattr(window, '_config_pending_restart', False))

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

    @staticmethod
    def _list_default(overlay):
        """처음 자리(사용자 12-17): 쿨다운 목록 = 게임 모니터 오른쪽(다중 모니터, QA 반려 12-19 — 기준은 부품의 game_area)."""
        from .overlay_host import host
        area = host().game_area()
        if area is None:
            return None
        overlay._relayout()
        return QPoint(area.right() - overlay.width() - 60, area.y() + area.height() * 3 // 10)

    @staticmethod
    def _warning_default(overlay):
        """처음 자리: 쿨다운 경고 = 게임 모니터 가운데."""
        from .overlay_host import host
        area = host().game_area()
        if area is None:
            return None
        overlay._relayout()
        return QPoint(area.x() + (area.width() - overlay.width()) // 2, area.y() + area.height() * 2 // 5)

    def set_tab_locked(self, locked):
        """디버프 탭 '위치 잠금' 하나로 쿨다운 목록·경고 창도(사용자 12-18): 풀면 견본이 나와 끌어 옮김, 잠그면 같이 고정."""
        self._tab_locked = bool(locked)
        self._apply_window_lock()

    def set_edit_unlocked(self, on):
        """화면 편집(docs/screen-edit-mode-spec.md 2부): 탭 잠금과 따로 이 창만 풀기(쓰는 창만) — 부품의 편집 풀기."""
        from .overlay_host import host
        host().set_edit_unlocked(EDIT_KEY, bool(on))

    def edit_unlocked(self):
        from .overlay_host import host
        return host().edit_unlocked(EDIT_KEY)

    def _apply_window_lock(self):
        """잠금·쓰는 창·권한이 바뀜 → 견본 줄을 지금 항목으로, 보이기·잠금은 부품이."""
        self._list.set_sample_rows(self._sample_rows())
        self._refresh()
        if not self._list.locked:
            self._pills.set_pills(None, [])

    def _on_sound_toggled(self, on, b=None):
        self._save_item(b)
        if on:  # 소리 미리듣기 — 켜는 순간 한 번(파일 있을 때)
            self._play(preview=True)
        elif self._sound_preview:  # 끄면 미리듣기만 바로 멈춤(다른 항목의 실제 알림 소리는 그대로)
            self._stop_audio()

    def _hide_live(self):
        """실제 내용 비움(목록 줄·경고 글자) — 숨김은 부품이(잠금 풀린 견본은 그대로).
        세는 줄이 없으면 틱마다 불리므로 미리듣기 소리는 끝까지 둔다(소리 끄기·일시정지·종료는 각자 바로 멈춤)."""
        if not self._sound_preview:
            self._stop_audio()
        if self._list.has_rows():
            self._list.set_rows([])
        self._warning.clear_message()
        self._refresh()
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
            self._sound_preview = preview
            self._notifier.play('cooldown', now=preview)
        except Exception:
            self._stop_audio()  # 소리 실패가 시계·화면 경고를 멈추지 않게

    def _stop_audio(self):
        self._sound_preview = False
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
        """지금 보이는 보스바의 확정 HP(%) — 이름 없는 보스 포함(12-23), 못 읽으면 None."""
        if self._boss_hp_fn is not None:
            return self._boss_hp_fn()
        boss = getattr(self._tab.window(), 'boss_tab', None)
        return None if boss is None else boss.bar_hp()

    def _boss_registered(self):
        """지금 바가 등록 보스인가 — 이름 없는 보스는 HP 오독에 더 조심한다."""
        if self._boss_hp_fn is not None:
            return True
        boss = getattr(self._tab.window(), 'boss_tab', None)
        return boss is not None and boss.bar_registered()

    def _game_active(self):
        if self._watcher_fn is not None:
            return self._watcher_fn()
        watcher = getattr(self._tab.window(), '_watcher', None)
        return bool(watcher is not None and watcher.is_game_active())

    def wants_boss_presence(self):
        """보스 존재 판정이 필요한가 — 쿨다운 알림을 세는 중(켠 항목 있음)일 때.
        그 항목을 읽는 엔진이 없으면(영역 없음·추적 끔) 셀 것이 없어 시키지 않는다 — 기본 켜짐이라 안 쓰는 사람의 CPU(12-25)."""
        if not self._last_access:
            return False
        ids = self.board.ids
        return any((self._buff_engine() if self._is_buff(did) else self._engine()) is not None for did in ids)

    def wants_tuarim(self):
        """투아림 판독이 필요한가 — 쿨다운 알림을 세는 중이면 100%(쿨타임 초기화)를 봐야 한다(사용자 12-18)."""
        return self.wants_boss_presence()

    def tuarim_full(self):
        """투아림 100%: 파티 전원 쿨타임 초기화 → 도는 줄을 바로 '가능'으로. 알림은 다음 틱의 경고 줄이 낸다."""
        if not self.wants_tuarim():
            return []
        return self.board.make_ready(self._now())

    def _stop(self):
        self.board.reset()
        self._boss_gone = BossGone()
        self._boss_hp_dropped, self._boss_left, self._boss_full_ticks = False, False, 0
        self._ready_since.clear()
        self._held_sound.clear()
        self._stop_audio()
        self._hide_live()

    def _tick(self):
        try:
            self._tick_once()
        except Exception:
            self._hide_live()

    def _tick_once(self):
        if not self._apply_access():
            self._stop()
            return
        self._apply_used()
        paused = getattr(self._tab.window(), '_paused', False)
        ids = self.board.ids
        debuff_ids = [did for did in ids if not self._is_buff(did)]
        buff_ids = [did for did in ids if self._is_buff(did)]
        engine = self._engine() if debuff_ids else None
        buff_engine = self._buff_engine() if buff_ids else None
        if engine is not None:
            # 보스 체력바가 안 보이는 동안은 엔진이 '빈틈'으로 세지 않음(QA 반려 12-17) — 신호는 엔진이 보스 탭에서 직접 받음(presence_fn)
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
        # 그 밖(HP를 못 읽음·살아 있음)은 BOSS_GONE_RESET_SEC 넘게 계속 없으면 — 세는 중이어도.
        # 수호의 축복(버프)도 같은 규칙(12-19).
        rows, _fresh = self.board.observe(onset, now)
        present = self._boss_present()
        hp = self._boss_hp() if present else None
        if self._boss_gone.step(present, hp, now) and rows:
            self.board.reset()
            self._boss_gone = BossGone()  # 비운 뒤엔 다시 처음부터 잼(예전 동작 그대로)
            self._boss_hp_dropped, self._boss_left, self._boss_full_ticks = False, False, 0
            rows = []
        if present is False and self._boss_hp_dropped:
            self._boss_left = True
        if present:
            # 던전 재시도: 낮아졌던 보스 HP가 다시 100%(연속 확정) → 새 전투 시작과 같게 비움(알림 없음).
            # 이름 없는 보스는 그 사이 바가 사라졌던 때만(12-23): 100을 10으로 읽는 화면이 있어, 바가 계속 보이는데
            # 100으로 '돌아온' 것은 오독으로 본다. 앞 던전 보스 → 새 던전 보스는 늘 바가 사라졌다 나타난다.
            # 처음부터 100%인 채 붕괴가 걸리는 건 그대로 센다(낮아진 적이 없으므로).
            # 보스 HP 0%(연속 확정) → 바가 사라지길 기다리지 않고 바로 비움(사용자 12-18 '0%가 되면 안 보이게').
            self._boss_zero_ticks = self._boss_zero_ticks + 1 if hp == 0 else 0
            if self._boss_zero_ticks >= BOSS_RETRY_TICKS:
                self.board.reset()
                self._boss_zero_ticks = 0
                rows = []
            if hp is not None and self._boss_left and hp > self._boss_last_hp + BOSS_NEW_RISE:
                # 다시 나타난 바의 첫 확정 HP가 훨씬 높음 → 새 보스(등록·미등록 같게, 알림 없음)
                self.board.reset()
                self._boss_hp_dropped, self._boss_left, self._boss_full_ticks = False, False, 0
                rows = []
            if hp is not None:
                self._boss_last_hp = hp
            if hp is not None and hp < 100:
                self._boss_hp_dropped, self._boss_left, self._boss_full_ticks = True, False, 0
            elif hp == 100 and self._boss_hp_dropped and (self._boss_left or self._boss_registered()):
                self._boss_full_ticks += 1
                if self._boss_full_ticks >= BOSS_RETRY_TICKS:
                    self.board.reset()
                    self._boss_hp_dropped, self._boss_left, self._boss_full_ticks = False, False, 0
                    rows = []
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
        listed = self._listed()
        if listed:
            self._list.set_rows([(self._icon(r.item.debuff), r.item.label, r.text, r.mark) for r in rows])
        elif self._list.has_rows():
            self._list.set_rows([])
        self._refresh(LIST_KEY)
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
        else:
            self._warning.clear_message()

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
        if paused:
            self._stop_audio()
            self._hide_live()
        self._refresh()

    def shutdown(self):
        self._stop()
        self._shutting_down = True
        self._timer.stop()
        from .overlay_host import host
        for key, overlay in ((LIST_KEY, self._list), (WARN_KEY, self._warning)):
            slot = host().slot(key)
            if slot is not None and slot.widget is overlay:
                host().release(key)  # 창 닫기는 부품이
        self._pills.close()
