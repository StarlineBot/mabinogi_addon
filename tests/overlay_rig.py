"""오버레이 공용 부품 2단계 — '지금 동작 표'(docs/overlay-host-spec.md 6-2)를 재는 장치.

창을 옮기기 전·후 코드에서 똑같이 돌아야 하므로 창의 show/hide나 부품 내부를 직접 부르지 않는다:
기능을 켜고 → 앞 창·잠금·일시정지를 바꾸고 → 앱의 주기 타이머를 그대로 돌린 뒤 → 창이 보이는지만 읽는다.
"""

from __future__ import annotations

import numpy as np
from fake_bar import show_bar
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QStackedWidget, QTabWidget, QToolBox

from mabinogi_addon import config
from mabinogi_addon.ui import overlay_host

GAME, OWN_PAGE, OWN_OTHER, OTHER = "게임 앞", "그 탭", "딴 탭", "다른 프로그램"
BOX = {"x": 100, "y": 100, "w": 150, "h": 36}


def open_page(widget) -> None:
    """그 위젯이 든 화면을 연다(탭·쌓기 위젯을 바깥까지 맞춤)."""
    child, parent = widget, widget.parentWidget()
    while parent is not None:
        if isinstance(parent, (QTabWidget, QStackedWidget, QToolBox)) and parent.indexOf(child) >= 0:
            parent.setCurrentWidget(child)
        elif isinstance(parent, QStackedWidget) and isinstance(parent.parentWidget(), QTabWidget):
            pass
        child, parent = parent, parent.parentWidget()
        if isinstance(parent, QStackedWidget) and isinstance(parent.parentWidget(), QTabWidget):
            parent.parentWidget().setCurrentWidget(child)


class Rig:
    """모든 기능을 켠 메인 창 하나."""

    def __init__(self, w, app, monkeypatch, *, enabled=True):
        self.w, self.app, self.mp = w, app, monkeypatch
        self.front = GAME
        self.content = True   # 실제로 보여 줄 내용이 있나(판독 값·버프·알람·요리창·보스바)
        monkeypatch.setattr(w._watcher, "is_game_active", lambda: self.front == GAME)
        monkeypatch.setattr(w._watcher, "is_self_active", lambda: self.front in (OWN_PAGE, OWN_OTHER))
        dps = w.boss_tab.dps_section   # 제작자 전용 구역도 잰다
        monkeypatch.setattr(dps, "allowed", lambda: True)
        overlay_host.host().slot("boss_dps").allowed = dps.allowed
        dps._sync_access()
        if enabled:
            self._enable()

    # ---- 기능 켜기 ----
    def _enable(self):
        self._boss()
        self._halo()
        self._buffs()
        self._combat()
        self._convenience()
        self._fps()

    def _boss(self):
        from mabinogi_addon.tracker.boss_pattern import PatternAlert
        from mabinogi_addon.ui import boss_tab as module
        boss = self.w.boss_tab
        config.save_boss_bar_region(*BOX.values())
        boss._region = dict(BOX)
        boss.show_upcoming.setChecked(True)
        mp = self.mp
        mp.setattr(boss, "_grab_rect", lambda *a: np.zeros((max(1, a[3]), max(1, a[2]), 3), np.uint8))
        mp.setattr(boss, "_show_preview", lambda *a: None)
        mp.setattr(boss, "_play", lambda *a: None)
        show_bar(boss, lambda: ("lenen_miir", 90) if self.content else None)
        real = module.make_tracker

        def tracker(spec):
            made = real(spec)
            alert = PatternAlert.__new__(PatternAlert)
            object.__setattr__(alert, "text", "80% 패턴 준비")
            object.__setattr__(alert, "sound", "pre")
            made.observe = lambda hp: [alert]   # 읽는 틱마다 경고(실제 내용이 있는 상태)
            return made
        mp.setattr(module, "make_tracker", tracker)
        bar = boss.bar_section
        bar._cfg["enabled"] = True
        from types import SimpleNamespace
        mp.setattr(bar.value, "shown", lambda *a, **k: SimpleNamespace(
            value=50.0 if self.content else None, stale=False, boss=None))
        mp.setattr(boss, "_bar_overlay_wanted", None)
        dps = boss.dps_section   # 보스 DPS — 전투 중 값이 있는 상태
        dps._cfg["enabled"] = True
        mp.setattr(dps, "lines", lambda: (("추정 366만/초 · 4:12",) if self.content else (), False))
        boss._bar_readers.clear()

    def _halo(self):
        from mabinogi_addon.tracker.halo import HaloState
        halo = self.w.boss_tab.halo_capture
        halo._persist(dict(BOX))
        mp = self.mp
        frame = np.zeros((36, 150, 3), np.uint8)
        # 실제 _capture도 게임이 앞일 때만 찍는다
        mp.setattr(halo, "_capture", lambda: frame if halo._watcher.is_game_active() else None)
        mp.setattr("mabinogi_addon.ui.halo_capture_section.read_seconds", lambda _f: 300 if self.content else None)
        mp.setattr(halo, "_target_boss_active", lambda: True)
        mp.setattr(halo._clock, "observe", lambda raw, now, **k: (
            HaloState("synced", 300, 51, 1) if raw is not None else HaloState("uncertain")))
        mp.setattr(halo, "set_boss_context", lambda boss_id: None)
        halo._boss_id = "lenen_miir_hoehan"

    def _buffs(self):
        from mabinogi_addon.ui.buff_controller import BuffController
        w = self.w
        for name, overlay, section in (("buff", w.buff_overlay, "buffTracker"), ("debuff", w.debuff_overlay, "debuffTracker")):
            config.save_capture_region(10, 20, 300, 80, section)
            w._reload_buff_region(name)
            controller = BuffController(overlay, {}, {}, watcher=w._watcher, name="버프" if name == "buff" else "디버프",
                                        on_change=lambda name=name: w._refresh_buff_overlay(name))
            overlay.paintEvent = lambda _e: None   # 내용 그림은 이 표와 무관
            setattr(w, name + "_controller", controller)
        for name in ("_start_buff_tracking", "_start_debuff_tracking"):   # 켜고 끌 때 진짜 캡처를 열지 않게(위 컨트롤러를 그대로 씀)
            self.mp.setattr(w, name, lambda: None)
        w._debuff_boss_only = True
        self.mp.setattr(w.boss_tab, "is_boss_present", lambda: self.content)

    def _combat(self):
        w, mp = self.w, self.mp
        dorcha = w.dorcha_tab
        dorcha._cfg["enabled"], dorcha._region = True, dict(BOX)
        dorcha.enable.setChecked(True)
        mp.setattr(dorcha, "_grab_rect", lambda *a, **k: None)
        stat = w.stat_bars_tab
        stat._region = dict(BOX)
        mp.setattr(stat, "_grab_rect", lambda *a: np.zeros((36, 150, 3), np.uint8))
        mp.setattr(stat, "_show_preview", lambda *a: None)
        from types import SimpleNamespace
        mp.setattr("mabinogi_addon.ui.stat_bars_tab.read_stat_bars", lambda *a, **k: (
            [SimpleNamespace(stat_id=sid, ratio=0.5) for sid in stat._bars_cfg] if self.content else []))
        mp.setattr("mabinogi_addon.ui.stat_bars_tab._complete_readings", lambda r: bool(r))
        skill = w.skillbar_tab
        skill._anchor = {"x": 50, "y": 50}
        config._write_local_config({**config._read_local_config(), "skillbar": {
            **config._read_local_config().get("skillbar", {}), "anchor": {"x": 50, "y": 50}}})
        mp.setattr(skill, "_capture", lambda: SimpleNamespace(clear=lambda *a: None, set_request=lambda *a, **k: None))
        cd = skill.cooldown
        cd._cfg["enabled"] = True
        cd._cfg["slots"] = [{"id": "s1", "label": "1", "rect": [10, 10, 40, 40], "set": 1}]
        mp.setattr(cd, "_tick", lambda: cd._show_row())
        cd._sync_slots()  # 칸을 직접 넣었으니 등록도(앱에서는 register()가)
        w.custom_overlay_tab.enable.setChecked(True)
        w.custom_overlay_tab._mgr.add({"x": 10, "y": 10, "w": 40, "h": 40})
        mp.setattr(w.custom_overlay_tab._mgr, "_grab_full", lambda: None)

    def _convenience(self):
        w, mp = self.w, self.mp
        config.save_capture_region(200, 200, 300, 80, "memoTracker")
        w._apply_memo_region()
        alarm = w.alarm_tab
        alarm.enable.setChecked(True)
        alarm._cfg["overlay"]["show"] = True
        mp.setattr(alarm, "overlay_lines", lambda now: [("12:00", "점심", "")] if self.content else [])
        w.part_time_tab._cfg["overlay"]["show"] = True
        cooking = w.cooking_tab
        cooking.select(next(iter(cooking._by_name)))
        cooking.set_overlay(True)
        mp.setattr(cooking, "_auto_tick", lambda: None)
        mp.setattr(cooking.overlay, "isActiveWindow", lambda: False)   # offscreen은 뜬 창을 활성 창으로 친다

    def _fps(self):
        fps = self.w.optimization_tools
        self.mp.setattr(fps, "start_frames", lambda: setattr(fps, "frames", True))   # 켜기 스위치(화면 편집·홈)용
        # 프레임 측정(PresentMon)은 Windows 전용 — 표시 부분만
        self.fps_tick = lambda: self._fps_tick(fps)

    def _fps_tick(self, fps):
        """_frame_tick의 표시 부분: 게임이 앞이고 측정값이 있으면 항목을 넘기고, 아니면 비운다."""
        fps.frames = True   # 'FPS 표시' 켬
        fps.context = (self.front == GAME, None)
        if self.front != GAME or fps.paused or not self.content:
            fps._hide_overlay()
            return
        fps._show_items(fps.overlay_items(fps._display_fps(60, 0.0)[0], fps.sampler.latest))

    # ---- 상태 바꾸기 ----
    def lock_all(self, locked):
        """탭 '위치 잠금' 버튼으로(버튼이 이미 그 상태면 그대로)."""
        w, boss = self.w, self.w.boss_tab
        halo = boss.halo_capture
        buttons = [w.buff_tab.lock_btn, w.debuff_tab.lock_btn, boss.bar_section.lock_btn, boss.dps_section.lock_btn, boss.warn_lock_btn,
                   boss.upcoming_lock_btn, halo.warn_lock, halo.countdown_lock, w.dorcha_tab.lock_chk,
                   w.stat_bars_tab.lock_btn, w.skillbar_tab.lock_all_btn, w.skillbar_tab.cooldown.lock_btn,
                   w.memo_tab.lock_btn, w.alarm_tab.lock_btn, w.part_time_tab.lock_btn,
                   w.custom_overlay_tab.lock_all_btn, w.optimization_tools.panel.lock]
        for button in buttons:
            if button.isChecked() != locked:
                button.click()
        w.cooking_tab._set_locked(locked)

    def settle(self, ms=1600, step=100, *, expire=True):
        """앱의 주기 타이머를 제 주기대로 돌린다(작업 스레드가 보내는 앞 창 신호 포함)."""
        from mabinogi_addon.ui.overlay_host import host
        w, app = self.w, self.app
        game, own = w._watcher.is_game_active(), w._watcher.is_self_active()
        halo = w.boss_tab.halo_capture
        for warning in (w.boss_tab._overlay, halo._warning, halo._countdown):
            if expire and warning._timer.isActive():   # 이미 뜬 알림의 표시 시간이 끝남(표는 다 지난 뒤의 상태)
                warning._timer.stop()
                warning._timer.timeout.emit()
        if not self.content:
            w.boss_tab._unidentified = w.boss_tab._UPCOMING_GONE_FRAMES + 1   # 보스가 사라진 지 유예(약 2초)도 지남
        w.cooking_tab.auto_state = "manual" if self.content else "closed"
        w.skillbar_tab.cooldown.row.row[:] = ["s1"] if self.content else []
        for controller in (w.buff_controller, w.debuff_controller):
            if controller is not None:
                controller._items = [object()] if self.content else []
                controller._on_foreground_changed(game, own)
        w._update_debuff_gate()
        timers = [t for t in w.findChildren(QTimer) if t.interval() >= 50 and not t.isSingleShot()]
        for now in range(step, ms + step, step):
            for t in timers:
                if now % max(step, t.interval() // step * step) == 0:
                    t.timeout.emit()
            if now % 200 == 0:
                w.dorcha_tab._sync_overlay()
                w.alarm_tab._update_overlay(w.alarm_tab._now())
                w.custom_overlay_tab._mgr._tick()
                if hasattr(self, "fps_tick"):
                    self.fps_tick()
                host().refresh()
            app.processEvents()

    # ---- 읽기 ----
    def windows(self):
        w, boss = self.w, self.w.boss_tab
        halo, stat = boss.halo_capture, w.stat_bars_tab
        return {
            "버프 목록": [w.buff_overlay], "디버프 목록": [w.debuff_overlay],
            "보스 체력 바": [boss.bar_section._overlay], "보스 DPS": [boss.dps_section._overlay],
            "보스 패턴 경고": [boss._overlay], "다음 패턴 목록": [boss._upcoming],
            "헤일로 카운트다운": [halo._countdown], "헤일로 경고": [halo._warning],
            "도르카": [w.dorcha_tab._overlay], "생명·마나·스태미나 바": list(stat._overlays.values()),
            "단축바 조각": list(w.skillbar_tab._overlays.values()),
            "스킬 쿨다운": list(w.skillbar_tab.cooldown._overlays.values()),
            "메모": [w.memo_overlay], "알람 목록": [w.alarm_tab._overlay], "알바 메모": [w.part_time_tab._overlay],
            "요리 게이지": [w.cooking_tab.overlay], "사용자 오버레이": list(w.custom_overlay_tab._mgr.overlays()),
            "FPS 표시": [w.optimization_tools._overlay],
        }

    def page(self, name):
        w, boss = self.w, self.w.boss_tab
        return {
            "버프 목록": w.buff_tab, "디버프 목록": w.debuff_tab, "보스 체력 바": boss.bar_section,
            "보스 DPS": boss.dps_section,
            "보스 패턴 경고": boss.warn_lock_btn, "다음 패턴 목록": boss.upcoming_lock_btn,
            "헤일로 카운트다운": boss.halo_capture, "헤일로 경고": boss.halo_capture,
            "도르카": w.dorcha_tab._view, "생명·마나·스태미나 바": w.stat_bars_tab, "단축바 조각": w.skillbar_tab,
            "스킬 쿨다운": w.skillbar_tab.cooldown, "메모": w.memo_tab, "알람 목록": w.alarm_tab,
            "알바 메모": w.part_time_tab, "요리 게이지": w.cooking_tab, "사용자 오버레이": w.custom_overlay_tab,
            "FPS 표시": w.optimization_tools.panel,
        }[name]

    def shown(self):
        out = {}
        for name, windows in self.windows().items():
            states = {ov is not None and ov.isVisible() for ov in windows} or {False}
            assert len(states) == 1, (name, states)
            out[name] = "O" if states.pop() else "-"
        return out

    # ---- 표 ----
    def table(self):
        """창마다 '게임 앞·그 탭·딴 탭·다른 프로그램' 네 글자."""
        w = self.w
        names = list(self.windows())
        cells = {name: {} for name in names}
        settings = w._tabs.widget(w._tabs.count() - 1)
        for front in (GAME, OTHER, OWN_OTHER):
            self.front = front
            if front == OWN_OTHER:
                w._tabs.setCurrentWidget(settings)
            self.settle()
            for name, mark in self.shown().items():
                cells[name][front] = mark
        self.front = OWN_PAGE
        for name in names:
            open_page(self.page(name))
            self.app.processEvents()
            assert self.page(name).isVisible(), name
            self.settle(700)
            cells[name][OWN_PAGE] = self.shown()[name]
        return {name: "".join(cells[name][f] for f in (GAME, OWN_PAGE, OWN_OTHER, OTHER)) for name in names}
