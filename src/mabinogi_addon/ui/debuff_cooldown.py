"""디버프 트래커 안 '쿨다운 알림' — 제작자 전용(docs/collapse-cooldown-spec.md 12-17 개편).

디버프 엔진이 이미 읽는 보스 디버프 줄에서 '새로 걸린' 순간부터 항목별 쿨다운을 센다(누가 썼든, 마지막 걸림 기준).
화면: 목록 위 공용 줄 '쿨다운 표시'(목록 창·경고 창 잠금, 미리보기), 항목 설정의 '쿨다운 알림' 상자.
창: 쿨다운 목록 하나(아이콘·이름·남은 시간/가능), 쿨다운 경고 하나(먼저 온 것부터 차례로).
일반 사용자에게는 상자·창·감지 모두 없다.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QPushButton, QVBoxLayout

from .. import config, feature_access
from ..feature_access import Recheck
from ..tracker.debuff_cooldown import (COLLAPSE, COOLDOWN_RANGE, COOLDOWN_TARGETS, LEAD_RANGE, OFFSET_RANGE, CooldownBoard,
                                       default_item, load_item, migrate, warning_text)
from .settings_layout import set_lock_text
from .widgets import SuffixSpinBox, checkbox, hint_label

CONFIG_KEY = "debuffCooldown"
SOUND_FILE = "쿨다운 알림.mp3"  # 모든 항목 공용(12-17 결정) — 파일은 사용자가 넣음, 없으면 조용히
BOSS_GONE_RESET_SEC = 60.0  # 모두 '가능'인 채 보스가 이만큼 안 보이면 전투가 끝난 것으로 보고 비운다(사용자 12-17)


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
        self._boss_present_fn = None
        self._watcher_fn = None
        self._shutting_down = False
        self._notifier = None
        self._requested = None
        self._boss_gone_since = None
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

        from .settings_layout import lock_button, name_label
        # 목록 위 공용 줄(시안 디버프탭_시안.png)
        self.display_box = QGroupBox('쿨다운 표시 (모든 추적 항목 공용)')
        row = QHBoxLayout(self.display_box)
        names = ('쿨다운 목록', '쿨다운 경고')
        self.list_lock = lock_button(True)
        self.warn_lock = lock_button(True)
        for name, button, overlay in ((names[0], self.list_lock, self._list), (names[1], self.warn_lock, self._warning)):
            row.addWidget(name_label(name, names))
            button.clicked.connect(lambda _=False, o=overlay, b=button: self._toggle_lock(o, b))
            row.addWidget(button)
        self.preview_alert = QPushButton('알림 미리보기')
        self.preview_alert.clicked.connect(self._preview)
        row.addWidget(self.preview_alert)
        # 목록 창을 띄울지 따로(사용자 12-17) — 꺼도 세기·가운데 경고·소리는 그대로
        self.list_check = checkbox('목록 표시')
        self.list_check.setChecked(section.get('listVisible') is not False)
        self.list_check.toggled.connect(self._save_list_visible)
        row.addWidget(self.list_check)
        row.addStretch()

        # 항목 설정 '쿨다운 알림' 상자('표시' 상자 아래)
        self.item_box = QGroupBox('쿨다운 알림')
        box = QVBoxLayout(self.item_box)
        box.setSpacing(6)
        self.on_check = checkbox('쿨다운 추적 (새로 걸린 순간부터 셈)')
        self.on_check.toggled.connect(self._on_toggled)
        box.addWidget(self.on_check)
        spins = ('쿨다운', '미리 알림', '시간 보정')

        def spin(lo_hi, suffix):
            widget = SuffixSpinBox()
            widget.setRange(*lo_hi)
            widget.setSuffix(suffix)
            widget.setFixedWidth(90)
            widget.valueChanged.connect(self._save_item)
            return widget

        self.cooldown_spin = spin(COOLDOWN_RANGE, ' 초')
        self.lead_spin = spin(LEAD_RANGE, ' 초 전')
        self.offset_spin = spin(OFFSET_RANGE, ' 초')
        for name, widget in zip(spins, (self.cooldown_spin, self.lead_spin, self.offset_spin)):
            line = QHBoxLayout()
            line.addWidget(name_label(name, spins))
            line.addWidget(widget)
            if widget is self.offset_spin:
                line.addWidget(hint_label('늦으면 +, 빠르면 −'))
            line.addStretch()
            box.addLayout(line)
        self.sound = checkbox('소리 알림')
        self.sound.toggled.connect(self._save_item)
        box.addWidget(self.sound)

        self.refresh_items()
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._apply_access()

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

    def _label(self, did):
        return self._tab._display_name(did)

    def _ids(self):
        return [did for did in self._tab._order if did in COOLDOWN_TARGETS]

    def _tracked(self, did):
        """'이 디버프 추적'을 켠 디버프만 센다(사용자 결정 12-17) — 끈 디버프는 저장값 on이어도 board에서 뺀다."""
        settings = self._tab._settings.get(did)
        return settings is not None and not settings.hidden

    def set_tracked(self, tracked):
        """추적을 끈 동안 상자 전체를 흐리게(값은 그대로 보존·표시 — 다시 켜면 그대로)."""
        self.item_box.setEnabled(bool(tracked))

    def refresh_items(self):
        """디버프 목록 순서·이름에 맞춰 추적 중이고 켠 항목을 다시 모은다."""
        section = read_section()
        items = [load_item(section, did, self._label(did)) for did in self._ids() if self._tracked(did)]
        self.board.set_items([item for item in items if item.on])
        self._icons.clear()
        self._list.set_sample_rows(self._sample_rows())

    def select(self, did):
        """고른 디버프 — 쿨다운 알림 대상(붕괴의 파동)일 때만 상자를 보임(사용자 12-17)."""
        self._current = did if did in COOLDOWN_TARGETS else None
        self.item_box.setVisible(bool(self._last_access) and self._current is not None)
        if self._current is None:
            return
        did = self._current
        item = load_item(read_section(), did, self._label(did))
        widgets = (self.on_check, self.cooldown_spin, self.lead_spin, self.offset_spin, self.sound)
        blockers = [QSignalBlocker(w) for w in widgets]
        self.on_check.setChecked(item.on)
        self.cooldown_spin.setValue(item.cooldown)
        self.lead_spin.setValue(item.lead)
        self.offset_spin.setValue(item.offset)
        self.sound.setChecked(item.sound)
        del blockers
        self._enable_fields(item.on)

    def _enable_fields(self, on):
        for widget in (self.cooldown_spin, self.lead_spin, self.offset_spin, self.sound):
            widget.setEnabled(on)

    def _on_toggled(self, on):
        did = self._current
        if did is None:
            return
        if on and did != COLLAPSE and did not in (read_section().get('items') or {}):
            # 처음 켜면 그 항목의 기본값(60초·5초 전·0)으로
            item = default_item(did, self._label(did))
            for widget, value in ((self.cooldown_spin, item.cooldown), (self.lead_spin, item.lead),
                                  (self.offset_spin, item.offset)):
                with QSignalBlocker(widget):
                    widget.setValue(value)
        self._enable_fields(on)
        self._save_item()

    def _save_item(self, _value=None):
        did = self._current
        if did is None:
            return
        values = dict(on=self.on_check.isChecked(), cooldown=self.cooldown_spin.value(), lead=self.lead_spin.value(),
                      offset=self.offset_spin.value(), sound=self.sound.isChecked())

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
        if not self._write(lambda section: section.__setitem__('listVisible', bool(on))):
            with QSignalBlocker(self.list_check):
                self.list_check.setChecked(not on)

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
            self.display_box.setVisible(allowed)
            self.item_box.setVisible(allowed and self._current is not None)
            self.access_changed.emit(allowed)
            if allowed:
                self.items_changed.emit()
        return allowed

    # ---- 창 ----
    def _icon(self, did):
        pixmap = self._icons.get(did)
        if pixmap is None:
            buff = self._tab._catalog.get(did)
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
        """처음 자리(사용자 12-17): 쿨다운 목록 = 화면 오른쪽, 경고 = 화면 가운데."""
        screen = self._list.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        if not self._positioned['listPos']:
            self._list._relayout()
            self._list.move(area.right() - self._list.width() - 60, area.y() + area.height() * 3 // 10)
        if not self._positioned['warnPos']:
            self._warning._relayout()
            self._warning.move(area.x() + (area.width() - self._warning.width()) // 2,
                               area.y() + area.height() * 2 // 5)

    def _toggle_lock(self, overlay, button):
        if not self._allowed():
            return
        self._place()
        overlay.set_locked(not overlay.locked)
        button.setChecked(overlay.locked)
        set_lock_text(button, overlay.locked)

    def _hide_live(self):
        previewing = self._now() < self._preview_until
        if not previewing:
            self._stop_audio()
        for overlay in (self._list, self._warning):
            if overlay.locked and not (overlay is self._warning and previewing):
                overlay._timer.stop()
                overlay.hide()

    def _preview_item(self):
        section = read_section()
        did = self._current if self._current is not None else COLLAPSE
        item = load_item(section, did, self._label(did))
        if not item.on and self.board.ids:
            did = self.board.ids[0]
            item = load_item(section, did, self._label(did))
        return item

    def _preview(self):
        if not self._allowed() or getattr(self._tab.window(), '_paused', False):
            return
        self._place()
        self._preview_until = self._now() + 2.5
        item = self._preview_item()
        self._warning.show_message(warning_text(item), 2500)
        if item.sound:
            self._play(preview=True)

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

    def _boss_present(self):
        """True/False = 보스바 신호, None = 보스바 영역이 없어 모름(그때는 디버프만 보고 센다)."""
        if self._boss_present_fn is not None:
            return self._boss_present_fn()
        boss = getattr(self._tab.window(), 'boss_tab', None)
        if boss is None or not boss.has_region():
            return None
        return bool(boss.is_boss_present())

    def _game_active(self):
        if self._watcher_fn is not None:
            return self._watcher_fn()
        watcher = getattr(self._tab.window(), '_watcher', None)
        return bool(watcher is not None and watcher.is_game_active())

    def wants_boss_presence(self):
        """보스 존재 판정이 필요한가 — 쿨다운 알림을 세는 중(제작자·켠 항목 있음)일 때."""
        return bool(self._last_access) and bool(self.board.ids)

    def _stop(self):
        engine = self._engine()
        if engine is not None and hasattr(engine, "row_visible"):
            engine.row_visible = None
        self.board.reset()
        self._boss_gone_since = None
        self._preview_until = float('-inf')
        self._stop_audio()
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
        engine = self._engine()
        if not ids or engine is None:
            self._hide_live()
            return
        # 보스 체력바가 안 보이는 동안(패턴 등)은 디버프 줄도 안 보임 → 엔진이 그 시간을 '빈틈'으로 세지 않게(QA 반려 12-17).
        engine.row_visible = self._boss_present()
        missing = tuple(did for did in ids if not engine.tracks(did))
        if missing:
            key = (id(engine), missing)
            if self._requested != key:
                self._requested = key
                self.tracking_needed.emit()
            self._hide_live()
            return
        now = self._now()
        # 보스 체력바가 패턴으로 사라져도 목록·경고·세기는 그대로(사용자 12-17 '계속 보이고 셈').
        # 비우기는 모든 항목이 '가능'인 채 보스바가 BOSS_GONE_RESET_SEC 넘게 안 보일 때만 — 세는 중에는 안 비움.
        rows, _fresh = self.board.observe(engine.onset, now)
        if self._boss_present() is False and rows and all(r.ready for r in rows):
            if self._boss_gone_since is None:
                self._boss_gone_since = now
            if now - self._boss_gone_since > BOSS_GONE_RESET_SEC:
                self.board.reset()
                self._boss_gone_since = None
                rows = []
        else:
            self._boss_gone_since = None
        if not rows or paused or not self._game_active():
            self._hide_live()
            return
        self._place()
        if self.list_check.isChecked():
            self._list.show_rows([(self._icon(r.item.debuff), r.item.label, r.text, r.ready) for r in rows], 1000)
        elif self._list.locked:
            self._list.hide()
        item, started = self.board.warning(now)
        if item is not None:
            if started:
                self._warning.show_message(warning_text(item), 3000)
                if item.sound:
                    self._play()
        elif self._warning.locked and now >= self._preview_until:
            self._warning.hide()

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
