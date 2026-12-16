"""붕괴의 파동 쿨다운 알림 — 제작자 전용(docs/collapse-cooldown-spec.md, 기획 12-16).

디버프 탭의 디버프 엔진이 이미 읽는 보스 디버프 줄에서 붕괴의 파동이 '새로 걸린' 순간부터
쿨다운을 센다(누가 썼든, 마지막 걸림 기준). 화면은 1분 헤일로와 같은 틀(창 두 개·잠금·미리보기·소리).
"""

from __future__ import annotations

import time

from PySide6.QtCore import QSignalBlocker, QTimer, Signal
from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import config, feature_access
from ..feature_access import Recheck
from ..tracker.debuff_cooldown import (COOLDOWN_RANGE, DEFAULT_ITEMS, LEAD_RANGE, OFFSET_RANGE,
                                       CooldownClock, clamp_item, time_text)
from .settings_layout import set_lock_text
from .widgets import FeatureHeader, SuffixSpinBox, checkbox, hint_label

CONFIG_KEY = "debuffCooldown"
SOUND_FILE = "붕괴 알림.mp3"
BOSS_GONE_RESET_SEC = 15.0  # 보스가 이만큼 안 보이면 전투가 끝난 것으로 보고 시계를 비운다


class DebuffCooldownSection(QWidget):
    access_changed = Signal(bool)
    tracking_needed = Signal()  # 디버프 엔진이 이 디버프를 안 보고 있음 → 다시 구성(목록에서 꺼 둔 경우 등)

    def __init__(self, watcher, parent=None, *, engine=None, boss_present=None, clock=time.monotonic):
        super().__init__(parent)
        self._watcher = watcher
        self._engine_fn = engine
        self._boss_present_fn = boss_present
        self._now = clock
        self._shutting_down = False
        self._pattern_warning = getattr(parent, '_overlay', None)
        self._notifier = None
        self._requested_for = None
        self._boss_gone_since = None
        self._preview_until = float('-inf')
        raw = self._section()
        self.item = clamp_item(DEFAULT_ITEMS[0], (raw.get('items') or {}).get(DEFAULT_ITEMS[0].debuff)
                               if isinstance(raw.get('items'), dict) else None)
        self.clock = CooldownClock(self.item)
        from .pattern_overlay import PatternWarningOverlay
        label = self.item.label
        self._countdown = PatternWarningOverlay(sample=f'다음 {label} 02:47', font_scale=.85,
                                                bold=False, text_color='#F2E8CB')
        self._warning = PatternWarningOverlay(sample=f'{label} 가능 {self.item.lead}초 전', font_scale=.85,
                                              bold=False, text_color='#F2E8CB')
        self._countdown.moved.connect(lambda: self._save_position(self._countdown, 'countdownPos'))
        self._warning.moved.connect(lambda: self._save_position(self._warning, 'warnPos'))
        self._positioned = {}
        for overlay, key in ((self._countdown, 'countdownPos'), (self._warning, 'warnPos')):
            pos = raw.get(key)
            ok = isinstance(pos, dict) and all(type(pos.get(k)) is int for k in ('x', 'y'))
            self._positioned[key] = ok
            if ok:
                overlay.move(pos['x'], pos['y'])

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.header = FeatureHeader('붕괴의 파동 쿨다운 알림', self._description())
        v.addWidget(self.header)
        self.state = QLabel()
        self.state.setWordWrap(True)
        v.addWidget(self.state)

        from .settings_layout import lock_button, name_label
        display = QGroupBox('화면 표시와 경고')
        dl = QVBoxLayout(display)
        names = (f'다음 {label}', f'{label} 경고')
        row = QHBoxLayout()
        row.addWidget(name_label(names[0], names))
        self.countdown_lock = lock_button(True)
        self.countdown_lock.clicked.connect(lambda: self._toggle_lock(self._countdown, self.countdown_lock))
        row.addWidget(self.countdown_lock)
        row.addStretch()
        dl.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(name_label(names[1], names))
        self.warn_lock = lock_button(True)
        self.warn_lock.clicked.connect(lambda: self._toggle_lock(self._warning, self.warn_lock))
        row.addWidget(self.warn_lock)
        self.preview_alert = QPushButton('알림 미리보기')
        self.preview_alert.clicked.connect(self._preview)
        row.addWidget(self.preview_alert)
        self.sound = checkbox('소리 알림')
        self.sound.setChecked(raw.get('sound') is True)
        self.sound.toggled.connect(self._save_sound)
        row.addWidget(self.sound)
        row.addStretch()
        dl.addLayout(row)
        v.addWidget(display)

        times = QGroupBox('시간')
        tl = QVBoxLayout(times)
        tn = ('쿨다운', '미리 알림', '시간 보정')

        def spin(lo_hi, value, suffix):
            box = SuffixSpinBox()
            box.setRange(*lo_hi)
            box.setValue(value)
            box.setSuffix(suffix)
            box.setFixedWidth(90)
            box.valueChanged.connect(self._save_times)
            return box

        self.cooldown_spin = spin(COOLDOWN_RANGE, self.item.cooldown, ' 초')
        self.lead_spin = spin(LEAD_RANGE, self.item.lead, ' 초 전')
        self.offset_spin = spin(OFFSET_RANGE, self.item.offset, ' 초')
        for name, box, hint in (('쿨다운', self.cooldown_spin, '붕괴의 파동 재사용 대기 시간'),
                                ('미리 알림', self.lead_spin, '이만큼 남았을 때 경고와 소리'),
                                ('시간 보정', self.offset_spin, '표시가 늦으면 +, 빠르면 −')):
            row = QHBoxLayout()
            row.addWidget(name_label(name, tn))
            row.addWidget(box)
            row.addWidget(hint_label(hint))
            row.addStretch()
            tl.addLayout(row)
        v.addWidget(times)
        v.addWidget(hint_label('디버프 탭에서 지정한 디버프 영역을 그대로 써요. 누가 썼든 보스에 새로 걸리면 다시 세요.'))

        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._tick()

    # ---- 설정 ----
    def _description(self):
        return (f'보스에 붕괴의 파동이 걸린 순간부터 다음 붕괴까지 남은 시간을 표시하고, '
                f'{self.item.lead}초 전에 알려요.')

    @staticmethod
    def _section():
        raw = config._read_local_config().get(CONFIG_KEY)
        return dict(raw) if isinstance(raw, dict) else {}

    def _write(self, update):
        if not self._allowed():
            return False
        raw = config._read_local_config()
        section = raw.get(CONFIG_KEY)
        section = dict(section) if isinstance(section, dict) else {}
        update(section)
        raw[CONFIG_KEY] = section
        try:
            config._write_local_config(raw)
            return True
        except OSError:
            self.state.setText('설정을 저장하지 못했어요.')
            return False

    def _save_times(self, _value=None):
        values = dict(cooldown=self.cooldown_spin.value(), lead=self.lead_spin.value(),
                      offset=self.offset_spin.value())
        self.item = clamp_item(self.item, values)
        self.clock.set_item(self.item)
        self.header.description.setText(self._description())
        self._warning._sample = f'{self.item.label} 가능 {self.item.lead}초 전'

        def update(section):
            items = section.get('items')
            items = dict(items) if isinstance(items, dict) else {}
            items[self.item.debuff] = values
            section['items'] = items
        self._write(update)

    def _save_sound(self, checked):
        if not checked:
            self._stop_audio()
        if not self._write(lambda section: section.__setitem__('sound', bool(checked))):
            with QSignalBlocker(self.sound):
                self.sound.setChecked(not checked)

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
        window = self.window()
        return (not self._shutting_down and not getattr(window, '_closing', False)
                and not getattr(window, '_config_pending_restart', False) and self._creator())

    # ---- 창 ----
    def _place(self):
        if not self._positioned['countdownPos'] and self._pattern_warning is not None:
            self._pattern_warning._relayout()
            ref = self._pattern_warning
            self._countdown.move(ref.x(), ref.y() + ref.height() + 8)
        if not self._positioned['warnPos']:
            self._countdown._relayout()
            self._warning.move(self._countdown.x(), self._countdown.y() + self._countdown.height() + 8)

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
        for overlay in (self._countdown, self._warning):
            if overlay.locked and not (overlay is self._warning and previewing):
                overlay._timer.stop()
                overlay.hide()

    def _preview(self):
        if not self._allowed() or getattr(self.window(), '_paused', False):
            return
        self._place()
        self._preview_until = self._now() + 2.5
        self._warning.show_message(f'{self.item.label} 가능 {self.item.lead}초 전', 2500)
        self._play(preview=True)

    # ---- 소리(파일이 없으면 조용히 넘어감 — 효과음은 사용자가 넣음) ----
    def _sound_path(self):
        from .notifier import sound_path
        return sound_path(SOUND_FILE)

    def _play(self, *, preview=False):
        if (not self._allowed() or not self.sound.isChecked() or getattr(self.window(), '_paused', False)
                or not preview and (not self._warning.locked or not self._watcher.is_game_active())):
            return
        try:
            sound = self._sound_path()
            if not sound.is_file():
                return
            from .notifier import SoundNotifier
            if self._notifier is None:
                self._notifier = SoundNotifier({'collapse': sound}, parent=self, volume=0.8)
            self._notifier.play('collapse', now=preview)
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
        return getattr(self.window(), '_debuff_engine', None)

    def _boss_present(self):
        """True/False = 보스바 신호, None = 보스바 영역이 없어 모름(그때는 디버프만 보고 센다)."""
        return None if self._boss_present_fn is None else self._boss_present_fn()

    def _stop(self):
        self.clock.reset()
        self._boss_gone_since = None
        self._preview_until = float('-inf')
        self._stop_audio()
        for overlay in (self._countdown, self._warning):
            overlay._timer.stop()
            overlay.hide()

    def _tick(self):
        try:
            self._tick_once()
        except Exception:
            self._hide_live()
            self.state.setText('붕괴의 파동 감시 중 오류가 나 이번 판단을 건너뛰었어요.')

    def _tick_once(self):
        allowed = self._allowed()
        if allowed != self.__dict__.get('_last_access'):
            self._last_access = allowed
            self.setVisible(allowed)
            self.access_changed.emit(allowed)
        if not allowed:
            self._stop()
            return
        paused = getattr(self.window(), '_paused', False)
        for overlay in (self._countdown, self._warning):
            if overlay._paused != paused:
                overlay.set_paused(paused)
        engine = self._engine()
        if engine is None:
            self._stop()
            self.state.setText('디버프 탭에서 디버프 영역을 지정하고 디버프 표시를 켜면 시작해요.')
            return
        name = self.item.debuff
        if not engine.tracks(name):
            if self._requested_for is not engine:
                self._requested_for = engine
                self.tracking_needed.emit()
            self._hide_live()
            self.state.setText('붕괴의 파동을 찾을 준비 중이에요.')
            return
        now = self._now()
        boss = self._boss_present()
        if boss is False:
            if self._boss_gone_since is None:
                self._boss_gone_since = now
            if now - self._boss_gone_since >= BOSS_GONE_RESET_SEC:
                self.clock.reset()
        else:
            self._boss_gone_since = None
        result = self.clock.observe(engine.onset(name), now)
        if result.phase == 'idle':
            self._hide_live()
            self.state.setText('붕괴의 파동 대기 · 보스 디버프 줄에서 찾는 중')
            return
        if boss is False or paused or not self._watcher.is_game_active():
            self._hide_live()
            self.state.setText('보스 없음 · 붕괴 표시 쉬는 중' if boss is False else '게임 화면 대기 · 붕괴 표시 쉬는 중')
            return
        self._place()
        countdown = self.clock.countdown_text(result)
        warning = self.clock.warning_text(result)
        if countdown:
            self._countdown.show_message(countdown, 1000)
        elif self._countdown.locked:
            self._countdown.hide()
        if warning:
            self._warning.show_message(warning, 1000)
        elif self._warning.locked and self._now() >= self._preview_until:
            self._warning.hide()
        if result.warn_now:
            self._play()
        self.state.setText('감시 중 · ' + (f'다음 {self.item.label}까지 {time_text(result.remaining)}'
                                          if result.phase != 'ready' else f'{self.item.label} 가능'))

    def set_paused(self, paused):
        for overlay in (self._countdown, self._warning):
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
        self._countdown.close()
        self._warning.close()
