"""1분 헤일로 안내(모든 사용자, 2026-10-28 기능 공개 정책 7절)와 제작자 전용 원본 수집."""

from .. import perf_meter
import math
import time
from PySide6.QtCore import QPoint, QSignalBlocker, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import QFrame, QGroupBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
import numpy as np

from .settings_layout import set_lock_text
from .. import config, feature_access, paths
from ..feature_access import Recheck, is_creator
from ..halo_capture import CaptureSession, MAX_PIXELS, MAX_SHOTS, MAX_BYTES
from ..setup_state import enabled_now, valid_box
from ..version import __version__
from ..detect.halo_timer import read_seconds
from ..tracker.halo import HaloTracker
from .dpi import to_physical
from .region_registration import connect_selection
from .settings_layout import disclosure
from .use_switch import UseSwitch, dim_when_off, save_use, switchable
from .widgets import FeatureHeader, CapturePathLabel, checkbox, wrapping_row, hint_label

COUNTDOWN_KEY, WARNING_KEY, EDIT_KEY = "halo_countdown", "halo_warning", "halo"  # 공용 부품(overlay_host) 창 키·화면 편집 한 줄
STACK_GAP = 8  # 기본 자리: 보스 패턴 경고 → 카운트다운 → 경고로 이어 붙는 간격


class HaloCaptureSection(QWidget):
    from .. import autofind_regions as _afr
    _region = _afr.region_property("halo_timer")  # 자동 찾기 v2: 읽기 = 쓸 영역, 쓰기 = 저장 영역
    access_changed = Signal(bool)

    def __init__(self, watcher, grab, parent=None):
        super().__init__(parent)
        self._watcher, self._grab = watcher, grab
        self._pattern_warning = getattr(parent, '_overlay', None)
        self._shutting_down = False
        self._selector = self._highlight = None
        self._autofind_busy = False
        self._autofind_highlight = None
        self._autofind_target = None
        self._session = None
        self._region_generation = 0
        self._region_keys = ('halo_timer',)
        self._last_frame = None
        self._target = None
        self._clock = HaloTracker()
        self._battle_target = None
        self._notifier = None
        self._preview_until = float('-inf')
        self._boss_id = None
        self._boss_seen = float('-inf')
        from .pattern_overlay import PatternWarningOverlay
        self._warning = PatternWarningOverlay(sample='헤일로 5초 전', font_scale=.85,
                                              bold=False, text_color='#F2E8CB',
                                              on_change=lambda: self._refresh_overlay(WARNING_KEY))
        self._countdown = PatternWarningOverlay(sample='다음 헤일로 00:51', font_scale=.85,
                                                bold=False, text_color='#F2E8CB',
                                                on_change=lambda: self._refresh_overlay(COUNTDOWN_KEY))
        self._locks = {WARNING_KEY: True, COUNTDOWN_KEY: True}  # 저장하지 않음 — 앱을 켜면 늘 잠김
        self._root = paths.user_data_dir() / "halo_timer_shots"
        raw = config._read_local_config().get("haloTimer", {})
        self._region = raw.get("box") if isinstance(raw, dict) and valid_box(raw.get("box")) else None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        from .feature_copy import HELP
        from .help_dialog import help_button
        self.use_switch = UseSwitch("halo_timer", "1분 헤일로 알림")  # 홈·화면 편집과 같은 값
        v.addWidget(FeatureHeader("믿음의 균열의 1분 헤일로 알림", "게임의 남은 시간을 기준으로 다음 헤일로까지 표시하고, 발생 5초 전에 알려요.",
                                  help_button("1분 헤일로 사용법", HELP['1분 헤일로'], self),
                                  switches=(self.use_switch,)))
        self.state = QLabel("레넨의 미이르 : 회한 식별 대기")
        self.state.setWordWrap(True)
        # 화면 표시와 경고(명세 11.2): 1줄 다음 헤일로 잠금, 2줄 헤일로 경고 잠금·미리보기·소리
        display_group = QGroupBox('화면 표시와 경고')
        display_layout = QVBoxLayout(display_group)
        options = QHBoxLayout()
        from .settings_layout import lock_button, name_label
        names = ('다음 헤일로', '헤일로 경고')
        options.addWidget(name_label('헤일로 경고', names))  # 두 줄 잠금 버튼이 같은 세로선(명세 13.2)
        self.warn_lock = lock_button(True)
        self.warn_lock.clicked.connect(lambda: self._toggle_lock(WARNING_KEY))
        options.addWidget(self.warn_lock)
        self.preview_alert = QPushButton('알림 미리보기')
        self.preview_alert.clicked.connect(self._preview_warning)
        options.addWidget(self.preview_alert)
        self.sound = checkbox('소리 알림')
        self.sound.setChecked(isinstance(raw, dict) and raw.get('sound') is True)
        self.sound.toggled.connect(self._save_sound)
        options.addWidget(self.sound)
        options.addStretch()
        countdown_options = QHBoxLayout()
        countdown_options.addWidget(name_label('다음 헤일로', names))
        self.countdown_lock = lock_button(True)
        self.countdown_lock.clicked.connect(lambda: self._toggle_lock(COUNTDOWN_KEY))
        countdown_options.addWidget(self.countdown_lock)
        countdown_options.addStretch()
        dim_when_off(self.use_switch, self.warn_lock, self.countdown_lock)
        display_layout.addLayout(countdown_options)
        display_layout.addLayout(options)
        v.addWidget(QLabel("판독 영역 · 전투 제한 시간"))
        outer = v
        region_body = QWidget()  # 영역 묶음(명세 11절): 지정 후 '영역 다시 지정 · 판독 확인 ▸' 안으로
        v = QVBoxLayout(region_body)
        v.setContentsMargins(0, 0, 0, 0)
        self.region_label = QLabel()
        self.region_label.setWordWrap(True)
        v.addWidget(self.region_label)
        row = QHBoxLayout()
        self.auto_find_btn = QPushButton('자동 찾기')
        self.auto_find_btn.clicked.connect(self._on_auto_find)
        self.region_btn = QPushButton("직접 지정")
        self.view_btn = QPushButton("지정 영역 보기")
        self.clear_btn = QPushButton("지정 해제")
        for button in (self.auto_find_btn, self.region_btn, self.view_btn):
            row.addWidget(button)
        from .settings_layout import danger_style
        self.clear_btn.setStyleSheet(danger_style())
        commands = QHBoxLayout()
        commands.addStretch(1)
        commands.addWidget(self.clear_btn)
        self.region_row = wrapping_row(row, commands)
        v.addLayout(self.region_row)
        guide = hint_label('게임 상단의 남은 시간이 분·초까지 모두 들어오도록 지정해 주세요.')  # 안내 = 회색(명세 14.2)
        self.region_guide = guide
        v.addWidget(guide)
        self.region_btn.clicked.connect(self._pick)
        self.view_btn.clicked.connect(self._view)
        self.clear_btn.clicked.connect(self._clear)
        self.preview = QLabel("원본 미리보기 대기")
        self.preview.setFixedHeight(52)
        self.preview.setFixedWidth(120)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet('background:palette(base);border:1px solid palette(mid);')
        preview_row = QHBoxLayout()
        preview_row.addWidget(self.preview)
        self.reading = QLabel('판독 시간: —')
        preview_row.addWidget(self.reading)
        preview_row.addStretch()
        preview_group = QGroupBox('판독 미리보기')
        preview_layout = QVBoxLayout(preview_group)
        preview_layout.addLayout(preview_row)
        preview_layout.addWidget(self.state)
        v.addWidget(preview_group)
        from .region_section import RegionSection
        self.region_section = RegionSection(region_body, unset_text="지정하면 다음 헤일로까지 남은 시간을 보여주고 5초 전에 알려줘요",
                                            title="영역 다시 지정 · 판독 확인")
        self.region_section.set_guide(self.region_guide, '전투 시간은 화면에 보이면 앱이 알아서 찾아요. 틀리면 남은 시간이 분·초까지 들어오게 직접 지정하면 고정돼요.')  # 자동 찾기 켜짐: v3 안내(QA 0429c66 4)
        v = outer
        v.addWidget(self.region_section)
        v.addWidget(display_group)
        tools = QWidget()
        box = QVBoxLayout(tools)
        self.collect = checkbox("수집 모드")
        self.collect.toggled.connect(self._toggle)
        box.addWidget(self.collect)
        row = QHBoxLayout()
        self.snapshot = QPushButton("스냅샷 저장")
        self.folder = QPushButton("폴더 열기")
        row.addWidget(self.snapshot)
        row.addWidget(self.folder)
        row.addStretch()
        box.addLayout(row)
        self.snapshot.clicked.connect(self._snapshot)
        self.folder.clicked.connect(self._open_folder)
        self.saved = CapturePathLabel()
        box.addWidget(self.saved)
        hint = hint_label("레넨의 미이르 : 회한 식별 중 시간 값이 바뀌면 원본 PNG와 캡처 정보를 저장해요. 판독 불가 시 숫자 모양 변화를 기준으로 수집하므로 배경 변화가 포함될 수 있어요. 초당 최대 1장, 세션당 900장 또는 100MB까지 수집해요.")
        hint.setWordWrap(True)
        box.addWidget(hint)
        self.disclosure = disclosure("진단 · 시간 자료 수집", tools, v)
        self._register()
        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._refresh()

    # ---- 공용 부품 등록(docs/overlay-host-spec.md 2단계 A) — 창 보이기·잠금·자리·화면 편집은 부품이 ----
    def _register(self):
        from .overlay_host import COMBAT, LockStore, PosStore, Slot, host

        def pos_store(name):
            def load():
                raw = config._read_local_config().get('haloTimer')
                pos = raw.get(name) if isinstance(raw, dict) else None
                ok = isinstance(pos, dict) and all(type(pos.get(k)) is int for k in ('x', 'y'))
                return QPoint(pos['x'], pos['y']) if ok else None
            return PosStore(load, lambda point: self._save_overlay_position(name, point))

        def lock(key):
            return LockStore(lambda: self._locks[key], lambda locked: self._set_lock(key, locked))

        common = dict(active=lambda: self._feature_on() and not self._busy(), allowed=lambda: self._allowed(),
                      front=lambda: (bool(self._watcher.is_game_active()), bool(self._watcher.is_self_active())),
                      edit_key=EDIT_KEY, edit_enabled=self._feature_on,
                      set_used=lambda on: save_use('halo_timer', on), set_ok=lambda: switchable('halo_timer'))
        host().register(Slot(COUNTDOWN_KEY, '1분 헤일로', COMBAT, overlay=self._countdown, lock=lock(COUNTDOWN_KEY),
                             pos=pos_store('countdownPos'), default_pos=self._countdown_default,
                             content=self._countdown.has_message, **common))
        host().register(Slot(WARNING_KEY, '1분 헤일로', COMBAT, overlay=self._warning, lock=lock(WARNING_KEY),
                             pos=pos_store('warnPos'), default_pos=self._warning_default,
                             content=self._warning.has_message, preview=self._warning.previewing, **common))

    def _feature_on(self):
        """1분 헤일로를 켰나 — 화면 편집 목록 '켠 기능'과 같은 값(setup_state.enabled("halo_timer"))."""
        return enabled_now('halo_timer', self._afr.saved_of(self))

    def _busy(self):
        """자동 찾기·설정 안내가 화면을 읽는 동안은 견본도 비킨다."""
        return self._autofind_busy or getattr(self.window(), '_setup_busy', lambda: False)()

    @staticmethod
    def _refresh_overlay(*keys):
        from .overlay_host import host
        host().refresh(*(keys or (COUNTDOWN_KEY, WARNING_KEY)))

    def _countdown_default(self, _ov):
        """기본 자리: 보스 패턴 경고 바로 아래(왼쪽 끝 맞춤)."""
        from .boss_tab import WARN_KEY
        return self._below(WARN_KEY, self._pattern_warning)

    def _warning_default(self, _ov):
        """기본 자리: 카운트다운 바로 아래."""
        return self._below(COUNTDOWN_KEY, self._countdown)

    @staticmethod
    def _below(key, reference):
        if reference is None:
            return None
        from .overlay_host import host
        host().follow_default(key)  # 위 창이 숨어 있어 옛 기본 자리에 남아 있지 않게
        reference._relayout()
        return QPoint(reference.x(), reference.y() + reference.height() + STACK_GAP)

    def follow_default(self):
        """저장 자리 없는 창을 위에서부터 다시 이어 붙임(보스 체력 바 배율이 바뀜)."""
        from .overlay_host import host
        host().follow_default(WARNING_KEY)
        host().follow_default(COUNTDOWN_KEY)

    def set_boss_context(self, boss_id):
        """Only the existing name matcher supplies this context, never the timer OCR."""
        self._boss_id = boss_id
        self._boss_seen = time.monotonic()
        if boss_id is not None and boss_id != 'lenen_miir_hoehan':
            self._clock.stop()
            self._battle_target = None
            self._hide_live_overlays()

    def _hide_live_overlays(self):
        previewing = (time.monotonic() < self._preview_until and self._allowed()
                      and not getattr(self.window(), '_paused', False))
        if not previewing:
            self._stop_audio()
        if not previewing:
            self._warning.clear_message()
        self._countdown.clear_message()

    def _target_boss_active(self):
        return (self._boss_id == 'lenen_miir_hoehan'
                and time.monotonic() - self._boss_seen <= 1.5)

    def _stop_monitoring(self):
        self._clock.stop()
        self._battle_target = None
        self._preview_until = float('-inf')
        self._stop_audio()
        self._clear_messages()
        self.reading.setText('판독 시간: —')

    def _clear_messages(self):
        self._warning.clear_message()
        self._countdown.clear_message()
        self._refresh_overlay()  # 권한·지정이 바뀌었으면 풀어 둔 견본도

    def _set_lock(self, key, locked):
        """잠금 값 + 탭 버튼 모양(화면 편집 끝내기도 이 길)."""
        self._locks[key] = bool(locked)
        button = self.warn_lock if key == WARNING_KEY else self.countdown_lock
        button.setChecked(bool(locked))
        set_lock_text(button, bool(locked))

    def _toggle_lock(self, key):
        if not self._allowed():
            return
        self._set_lock(key, not self._locks[key])
        self._refresh_overlay(key)

    def _save_overlay_position(self, key, point):
        """부품이 부른다 — False면 저장 안 됨(기본 자리 그대로 따라감)."""
        if not self._allowed():
            return False
        raw = config._read_local_config()
        section = raw.get('haloTimer')
        section = dict(section) if isinstance(section, dict) else {}
        section[key] = dict(x=point.x(), y=point.y())
        raw['haloTimer'] = section
        try:
            config._write_local_config(raw)
        except OSError:
            self.state.setText('경고 위치를 저장하지 못했어요.')
            return False
        return True

    def _save_sound(self, checked):
        if not checked:
            self._stop_audio()
        if not self._allowed():
            return
        raw = config._read_local_config()
        section = raw.get('haloTimer')
        section = dict(section) if isinstance(section, dict) else {}
        previous = section.get('sound') is True
        section['sound'] = bool(checked)
        raw['haloTimer'] = section
        try:
            config._write_local_config(raw)
        except OSError:
            with QSignalBlocker(self.sound):
                self.sound.setChecked(previous)
            self.state.setText('소리 설정을 저장하지 못했어요.')

    def _stop_audio(self):
        notifier, self._notifier = self._notifier, None
        if notifier is not None:
            notifier.stop()
            notifier.deleteLater()

    def _preview_warning(self):
        if not self._allowed() or getattr(self.window(), '_paused', False):
            return
        self._preview_until = time.monotonic() + 2.5
        self._warning.show_message('헤일로 5초 전', 2500, preview=True)
        self._play_warning(preview=True)

    def _play_warning(self, *, preview=False):
        if (not self._allowed() or not self.sound.isChecked() or not preview and not self._locks[WARNING_KEY]
                or not preview and not self._watcher.is_game_active()
                or getattr(self.window(), '_paused', False)):
            return
        try:
            from .notifier import SoundNotifier
            sound = paths.resource_dir() / 'sounds' / '헤일로 알림.mp3'
            if not sound.is_file():
                return
            if self._notifier is None:
                self._notifier = SoundNotifier({'halo':sound}, parent=self, volume=0.8)
            if preview:
                self._notifier.play('halo', now=True)   # 미리보기 버튼은 알림 줄 밖(바로, 12-02)
            else:
                self._notifier.play('halo')
        except Exception:
            # Audio failure must not stop the independent clock or visual warning.
            self._stop_audio()

    @staticmethod
    def _time_text(seconds):
        value = max(0, math.ceil(seconds))
        return f'{value // 60:02}:{value % 60:02}'

    def _monitor(self, raw):
        paused = getattr(self.window(),'_paused',False)
        for overlay in (self._warning,self._countdown):
            if overlay._paused != paused: overlay.set_paused(paused)
        if paused: self._stop_audio()
        if not self._allowed():
            self._stop_monitoring()
            return
        now = time.monotonic()
        target = self._target[:2] if self._target else None
        if self._battle_target is not None and target != self._battle_target:
            self._stop_monitoring()
            self._boss_id = None
            self._boss_seen = float('-inf')
        context = (self._target_boss_active() or
                   self._battle_target is not None and target == self._battle_target and self._clock.armed)
        if context and not self._clock.armed:
            self._clock.arm()
        result = self._clock.observe(raw, now, eligible=context,
                                     target=target)
        if not context:
            self._hide_live_overlays()
            self.state.setText('레넨의 미이르 : 회한 식별 대기')
        elif result.phase == 'synced':
            self._battle_target = target
            following = ('다음 헤일로 없음' if result.until_halo is None else
                         f'다음 헤일로까지 {self._time_text(result.until_halo)}')
            self.state.setText(f'감시 중 · {following}')
            if result.until_halo is not None:
                self._countdown.show_message('다음 헤일로 ' + self._time_text(result.until_halo), 1500)
            else:
                self._countdown.clear_message()
            if result.warning is not None:
                self._warning.show_message('헤일로 5초 전', 5000)
                self._play_warning()
        else:
            if result.phase in ('stopped', 'ended'):
                self._battle_target = None
                self._boss_id = None
                self._boss_seen = float('-inf')
            self._hide_live_overlays()
            self.state.setText('시간 판독 확인 중 · 경고 보류')

    def set_paused(self, paused):
        for overlay in (self._warning, self._countdown):
            overlay.set_paused(paused)
        if paused:
            self._preview_until = float('-inf')
            self._stop_audio()

    def _login(self):
        """로그인·제작자 판정(config.json 읽기)을 500ms 타이머마다 하지 않고 1초 동안 재사용한다(0.17.2)."""
        checks = self.__dict__.get('_access_checks')
        if checks is None:
            checks = self.__dict__['_access_checks'] = (Recheck(lambda: feature_access.is_logged_in()),
                                                        Recheck(lambda: is_creator()))
        return checks

    def login_refresh(self):
        """로그인 변경(login_changed): 판정을 바로 다시 읽고 한 번 갱신한다."""
        for check in self._login():
            check.invalidate()
        self._tick()

    def _allowed(self):
        """1분 헤일로 알림·영역 지정: 모든 사용자(기능 공개 정책 7절). 헤일로 수집만 제작자(_collect_allowed)."""
        window = self.window()
        return (not self._shutting_down and not getattr(window, "_closing", False)
                and not getattr(window, "_config_pending_restart", False))

    def _collect_allowed(self):
        return self._allowed() and self._login()[1]()

    def _logged_in(self):
        return self._allowed()

    def _autofind_capture(self):
        from ..autofind_diagnostics import capture_info
        from .screen_grab import capture_for_autofind
        from .region_registration import editing_allowed
        result = capture_for_autofind(require_game=True, strict_game=True,
            restore_allowed=lambda:editing_allowed(self), capture_allowed=self._allowed,
            restore_widget_allowed=lambda widget:widget not in (self._warning,self._countdown))
        info = capture_info.get() or {}
        target = info.get('game_target')
        self._autofind_target = tuple(target) if target else None
        return result

    def _autofind_applicable(self):
        from ..system.window_capture import registered_game_target
        return (self._allowed() and self._autofind_target is not None
                and registered_game_target(self._autofind_target)==self._autofind_target)

    def _on_auto_find(self):
        if not self._allowed() or self._autofind_busy:
            return
        from .autofind_confirm import confirm_autofind
        self._stop()
        self._stop_monitoring()
        self._close_marks()
        confirm_autofind(self,'halo_timer','전투 제한 시간 (분:초)',self._save_region,
                         capture=self._autofind_capture,allowed=self._autofind_applicable)

    def _refresh(self):
        allowed = self._allowed()
        self.setVisible(allowed)
        self.access_changed.emit(allowed)
        from .region_section import unplaced_text
        self.region_label.setText(unplaced_text("halo_timer", "영역 미지정") if self._region is None else
            "등록 영역 {x}, {y} / {w} × {h}".format(**self._region))
        section = self.region_section  # 영역 묶음(명세 11절): 지정 후 한 줄 요약 + 접힘, 막 지정했으면 펼침
        registered = self._region is not None
        section.set_registered(registered, just_set=registered and not section.registered
                               and getattr(self, '_region_ready', False))
        self.region_label.setVisible(registered)
        if registered and not section.summary_label.text():
            section.set_summary('✓ 영역 지정됨 · 판독 시간 —')
        self._region_ready = True
        self.region_btn.setEnabled(allowed)
        self.auto_find_btn.setEnabled(allowed and not self._autofind_busy)
        for button in (self.view_btn, self.clear_btn):
            button.setEnabled(allowed and self._region is not None)
        collect_allowed = self._collect_allowed()
        self.collect.setEnabled(collect_allowed and self._region is not None)
        self.snapshot.setEnabled(collect_allowed and self._region is not None)
        self.folder.setEnabled(collect_allowed)
        self.disclosure.setVisible(collect_allowed)
        self.collect.parentWidget().setVisible(collect_allowed and self.disclosure.isChecked())
        self.sound.setEnabled(allowed)
        session = self._session
        self.saved.setText((f"저장 {session.count}장 · {session.bytes:,}바이트\n{session.path}" if session else
                            f"저장 0장\n{self._root}"))

    def _stop(self):
        with QSignalBlocker(self.collect):
            self.collect.setChecked(False)
        if self._session is not None:
            self._session.stop()
        self._last_frame = None

    def _toggle(self, checked):
        if not checked or not self._collect_allowed() or not self._region:
            self._stop()
            return
        if self._session is not None and self._session.thread is not None:
            self._stop()
            self.state.setText("이전 저장 작업이 끝난 뒤 다시 시작하세요.")
            return
        self._session = CaptureSession(self._root)
        self.state.setText("시간 원본 수집 중")
        self._refresh()

    def _save_region(self, x, y, w, h):
        if not self._allowed():
            return
        box = dict(x=x, y=y, w=w, h=h)
        if not valid_box(box) or w*h > MAX_PIXELS:
            self.state.setText("시간 숫자를 감싸는 작은 영역을 지정하세요.")
            return
        self._persist(box)

    def _persist(self, box):
        raw = config._read_local_config()
        section = raw.get("haloTimer")
        section = dict(section) if isinstance(section, dict) else {}
        section["box"] = box
        raw["haloTimer"] = section
        config._write_local_config(raw)
        from .region_registration import invalidate_region
        invalidate_region('halo_timer')
        self._afr.user_set("halo_timer")  # 직접 지정 고정(다음 실행에도) + 그 기능 사용 켬
        self._stop()
        self._stop_monitoring()
        self._region = box
        self._refresh_overlay()  # 지정 해제 = 기능 꺼짐 → 견본도 내림
        self._region_generation += 1
        self.preview.clear()
        self._refresh()

    def _pick(self):
        if not self._allowed():
            return
        from .region_selector import RegionSelector
        self._stop()
        self._close_marks()
        self._selector = RegionSelector()
        connect_selection(self, self._selector, self._save_region)
        self._selector.start()

    def _view(self):
        if not self._allowed() or not self._region:
            return
        from .region_highlight import RegionHighlight
        self._close_marks()
        self._highlight = RegionHighlight()
        self._highlight.flash(*(self._region[k] for k in ("x", "y", "w", "h")), "전투 제한 시간", "분:초 숫자와 구분자")

    def _clear(self):
        if not self._allowed() or not self._region:
            return
        from PySide6.QtWidgets import QMessageBox
        from .region_registration import confirm_clear
        stamp = self._region_generation
        if (confirm_clear(self, "시간 영역 지정 해제", "시간 영역만 해제해요. 기존 수집 파일과 보스 체력바 설정은 유지해요.")
                != QMessageBox.StandardButton.Yes or not self._allowed() or stamp != self._region_generation):
            return
        try:
            self._persist(None)
            self._close_marks()
        except OSError:
            self.state.setText("영역을 저장하지 못했어요. 기존 영역을 유지해요.")

    def _capture(self):
        if (not self._allowed() or not self._region or not self._watcher.is_game_active()
                or self._selector is not None and self._selector.isVisible()):
            return None
        rect = to_physical(self._region)
        if rect[2] * rect[3] > MAX_PIXELS:
            return None
        target = self._foreground_target()
        if target is None:
            return None
        _,_,left,top,width,height = target
        x,y,w,h = rect
        if not (left <= x and top <= y and x+w <= left+width and y+h <= top+height):
            return None
        frame = self._grab(*rect)
        if frame is None or frame.shape[:2] != (h,w) or self._foreground_target() != target:
            return None
        self._target = target
        return frame

    def _foreground_target(self):
        from ..system.window_capture import registered_game_target
        try:
            import win32gui
            target = registered_game_target(self._target)
            if target is not None and win32gui.GetForegroundWindow() == target[0] and not win32gui.IsIconic(target[0]):
                return target
        except Exception:
            pass
        return None

    def _store(self, frame, force=False):
        if not self._collect_allowed() or not self._target_boss_active():
            return
        if self._session is None or self._session.cancelled.is_set():
            if self._session is not None and self._session.thread is not None:
                return
            self._session = CaptureSession(self._root)
        self._session.submit(frame, {"region_logical": dict(self._region),
            "region_physical": list(to_physical(self._region)), "source":"foreground_game_region",
            "game_target":self._target, "backend":"mss", "app_version":__version__,
            "raw_time":read_seconds(frame), "read_status":"observed"}, force=force)

    def _snapshot(self):
        if not self._collect_allowed():
            return
        if not self._target_boss_active():
            self.state.setText('수집 대기 · 레넨의 미이르 : 회한 식별 필요')
            return
        try:
            frame = self._capture()
            if frame is None:
                self.state.setText("캡처 불가 · 게임창과 지정 영역을 확인하세요.")
                return
            self._store(frame, force=True)
        except Exception:
            self._stop()
            self.state.setText("수집을 중단했어요. 영역과 수집 한도를 확인하세요.")

    @perf_meter.timed("헤일로")  # 앱 CPU 절감 1단계: 기능별 처리 시간(측정만)
    def _tick(self):
        try:
            self._refresh()
            if not self._allowed():
                self._stop()
                self._stop_monitoring()
                self._close_marks()
                self.preview.clear()
                return
            if self._busy():
                self._stop_audio()
                self._clear_messages()
                return
            if not self._collect_allowed():
                self._stop()
            if self._session is not None:
                error = self._session.poll()
                if error and error != "cancelled":
                    self._stop()
                    self.state.setText(error)
                    self._refresh()
                    return
                elif self._session.count >= MAX_SHOTS or self._session.bytes >= MAX_BYTES:
                    self._stop()
                    self.state.setText("수집 한도에 도달해 중단했어요.")
                    self._refresh()
                    return
            if (not self.collect.isChecked() and not self.isVisible()
                    and not self._clock.armed and self._boss_id != 'lenen_miir_hoehan'):
                return
            frame = self._capture()
            if frame is None:
                self.preview.clear()
                self.reading.setText('판독 시간: —')
                self._monitor(None)
                self.state.setText("캡처 대기 · 게임창이 활성 상태인지 확인하세요.")
                return
            self._last_frame = frame
            raw_time = read_seconds(frame)
            if raw_time is not None:
                self._afr.report("halo_timer", True)  # 자동 찾기 v2(전투 시간은 나타나면 찾기)
            self.reading.setText('판독 시간: ' + ('—' if raw_time is None else self._time_text(raw_time)))
            self.region_section.set_summary('✓ 영역 지정됨 · 판독 시간 ' + ('—' if raw_time is None else self._time_text(raw_time))
                                            + (' · 레넨의 미이르 : 회한' if self._boss_id == 'lenen_miir_hoehan' else ''))
            self._monitor(raw_time)
            rgb = np.ascontiguousarray(frame[:,:,::-1])
            h,w = rgb.shape[:2]
            img = QImage(rgb.data,w,h,rgb.strides[0],QImage.Format.Format_RGB888).copy()
            pixmap = QPixmap.fromImage(img).scaled(360,48,Qt.AspectRatioMode.KeepAspectRatio)
            self.preview.setFixedSize(pixmap.width() + 2, pixmap.height() + 2)
            self.preview.setPixmap(pixmap)
            if self.collect.isChecked():
                self._store(frame)
            self._refresh()
        except Exception:
            self._stop()
            self._stop_monitoring()
            self.state.setText("캡처 또는 저장 실패로 수집을 중단했어요.")

    def _open_folder(self):
        if self._collect_allowed():
            target = self._session.path if self._session else self._root
            try:
                target.mkdir(parents=True, exist_ok=True)
                if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
                    self.state.setText("폴더를 열지 못했어요.")
            except OSError:
                self.state.setText("저장 폴더에 접근할 수 없어요.")

    def _close_marks(self):
        if self._autofind_highlight is not None:
            self._autofind_highlight.close()
        for mark in (self._selector, self._highlight):
            if mark is not None:
                mark.close()
                mark.deleteLater()
        self._selector = self._highlight = None

    def shutdown(self):
        self._stop_monitoring()
        from .overlay_host import host
        for key, overlay in ((WARNING_KEY, self._warning), (COUNTDOWN_KEY, self._countdown)):
            slot = host().slot(key)
            if slot is not None and slot.widget is overlay:  # 새 탭이 다시 등록했으면 그대로
                host().release(key)  # 창 닫기는 부품이
        self._shutting_down = True
        self._timer.stop()
        self._stop()
        self._close_marks()
