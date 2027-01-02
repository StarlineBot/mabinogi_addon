"""전투 보조 › 보스의 '보스바 오버레이' 구역(보스바 오버레이 명세). 0.45.0부터 모든 사용자(사용자 결정 11-10, 노트에 베타 표기).

기본 꺼짐(`bossBarOverlay.enabled=False`) — 켜기 전엔 늘린 캡처·판독 추가·오버레이가 없다(보스 탭 판독은 예전 그대로).
보스 HP바 수집(진단)은 보스 탭에서 제작자 전용 그대로.

흐름(코드 → 동작):
- 켜면 보스 탭에 `set_bar_overlay`로 연결 → 보스 탭 작업 스레드(0.3초)가 등록 영역을 위아래로 조금 늘려 한 번 찍고,
  등록 보스는 숫자 칸 판독, 미등록 보스는 존재 확인에서 이미 읽는 %를 넘긴다(높이·한 칸 위 보스바 확인 포함).
- 화면 스레드는 받은 값을 `tracker.boss_bar_value`(오르는 값 2회 확인·못 읽으면 흐림→1.8초 뒤 숨김)에 넣고,
  그릴 내용이 바뀔 때만 오버레이를 다시 그린다.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QLabel, QSpinBox, QVBoxLayout

from .. import config
from ..tracker.boss_bar_value import BossBarValue
from .widgets import hint_label, switch

KEY = "boss_bar"


class BossBarSection(QGroupBox):
    def __init__(self, boss_tab, parent=None) -> None:
        super().__init__("보스바 오버레이", parent)
        self._tab = boss_tab
        self._cfg = config.load_boss_bar_overlay()
        self.value = BossBarValue()
        self._paused = False
        self._shutting_down = False
        self._allowed = None

        v = QVBoxLayout(self)
        v.addWidget(hint_label("보스 체력 %를 읽어 원하는 자리에 보스 체력바를 따로 그려요. 못 읽으면 흐리게 두었다가 숨겨요."))
        self.enable = switch("보스바 오버레이 사용")
        self.enable.setChecked(self._cfg["enabled"])
        self.enable.toggled.connect(self._on_enable)
        v.addWidget(self.enable)
        opts = QHBoxLayout()
        opts.addWidget(QLabel("배율"))
        self.scale_spin = QSpinBox()
        self.scale_spin.setRange(50, 300)
        self.scale_spin.setSingleStep(10)
        self.scale_spin.setSuffix(" %")
        self.scale_spin.setValue(self._cfg["scale"])
        self.scale_spin.valueChanged.connect(self._on_scale)
        opts.addWidget(self.scale_spin)
        opts.addWidget(QLabel("불투명도"))
        self.opacity_spin = QSpinBox()
        self.opacity_spin.setRange(30, 100)
        self.opacity_spin.setSingleStep(5)
        self.opacity_spin.setSuffix(" %")
        self.opacity_spin.setValue(self._cfg["opacity"])
        self.opacity_spin.valueChanged.connect(self._on_opacity)
        opts.addWidget(self.opacity_spin)
        from .settings_layout import lock_button
        self.lock_btn = lock_button(self._cfg["locked"])
        self.lock_btn.clicked.connect(self._on_lock)
        opts.addWidget(self.lock_btn)
        opts.addStretch(1)
        v.addLayout(opts)

        boss_tab.set_bar_overlay(self.wanted, self.feed)
        self._frac = None
        self._register()
        self._timer = QTimer(self)
        self._timer.setInterval(250)  # 보이기·숨김 시각만(가벼움) — 판독은 보스 탭 작업 스레드
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ---- 공용 부품 등록(docs/overlay-host-spec.md 1단계) — 창 보이기·잠금·자리는 부품이 맡는다 ----
    def _register(self) -> None:
        from .overlay_host import COMBAT, LockStore, PosStore, Slot, host

        def load_pos():
            pos = self._cfg.get("pos")
            if not pos:
                return None
            ov = host().overlay(KEY, create=False)
            # 저장 위치 = 바 위쪽(눈금 글자 줄 추가 전과 같은 자리)
            return QPoint(pos["x"], pos["y"] - (ov._scale_h() if ov is not None else self._scale_h()))

        def save_pos(point):
            self._save(pos={"x": point.x(), "y": point.y() + self._overlay._scale_h()})

        host().register(Slot(
            KEY, "보스 체력 바", COMBAT, overlay=self._make_overlay,
            lock=LockStore(lambda: self._cfg["locked"], self._save_locked),
            pos=PosStore(load_pos, save_pos), default_pos=self._default_point,
            active=self.wanted,
            content=lambda: self.value.shown().value is not None,
            # 우리 앱이 앞이어도 이 구역이 보이는 동안은 표시(보스 탭에서 값을 보며 맞출 때) — 지금 동작 그대로
            own_front=self.isVisible,
            front=self._front, fill=self._fill,
            edit_enabled=lambda: self._cfg["enabled"], set_used=self.enable.setChecked,
        ))

    @property
    def _overlay(self):
        from .overlay_host import host
        return host().overlay(KEY, create=False)

    def _make_overlay(self):
        from .boss_bar_overlay import BossBarOverlay
        ov = BossBarOverlay(self._cfg["scale"])
        ov.set_opacity(self._cfg["opacity"])
        return ov

    def _ensure_overlay(self):
        from .overlay_host import host
        return host().overlay(KEY)

    def _scale_h(self) -> int:
        from .boss_bar_overlay import SCALE_H, UNIT
        return round(SCALE_H * UNIT * max(50, min(300, int(self._cfg["scale"]))) / 100)

    def _default_point(self, ov):
        """처음 위치: 게임 모니터 위쪽 가운데(게임 보스바는 아래쪽) — 화면 좌표로 저장."""
        from .overlay_host import host
        area = host().game_area(full=True)
        if area is None:
            return None
        from .boss_bar_overlay import default_rect
        return default_rect(area, round(ov._scale * 100)).topLeft()

    def _front(self):
        return self._game_active(), self._self_active()

    def _fill(self, ov) -> None:
        shown = self.value.shown()
        boss = self._tab._bosses.get(shown.boss) if shown.boss else None
        frac = self._frac if not shown.stale else None
        ov.set_state(boss.name if boss else "보스", shown.value, shown.stale, boss.thresholds if boss else (), frac)

    # ---- 상태 ----
    def allowed(self) -> bool:
        """0.45.0부터 모든 사용자(예전 제작자 전용 조건 — 호출하는 곳은 그대로 둔다)."""
        return True

    def wanted(self) -> bool:
        """보스 탭이 오버레이용 판독(늘린 캡처·존재 확인 %)을 할지. 작업 스레드 계획 단계(화면 스레드)에서 부른다."""
        return not self._shutting_down and not self._paused and self._cfg["enabled"] and self.allowed()

    def _game_active(self) -> bool:
        try:
            return bool(self._tab._watcher.is_game_active())
        except Exception:  # noqa: BLE001
            return False

    def _self_active(self) -> bool:
        try:
            return bool(self._tab._watcher.is_self_active())
        except Exception:  # noqa: BLE001
            return False

    def _display_active(self) -> bool:
        """판독 값을 이어 갈지: 게임이 앞이거나 우리 앱이 앞(보스 탭에서 맞추는 중 — 오버레이를 누르면 같은 프로세스인 우리 창이 앞)."""
        return self._game_active() or self._self_active()

    # ---- 판독 반영(화면 스레드) ----
    def feed(self, reading: dict):
        """판독 한 번 반영. 그린 상태(Shown)를 돌려준다(보스 탭 수집이 표시값·이유 태그로 씀). 꺼져 있으면 None."""
        if not self.wanted():
            return None
        value = reading.get("value") if reading.get("seen") else None
        shown = self.value.update(value, reading.get("boss"), time.monotonic())
        # 소수는 표시용: 이번 판독 정수가 그린 값과 같고 흐림이 아닐 때만(값 규칙은 정수 기준, 틀린 소수 금지)
        self._frac = reading.get("frac") if (value is not None and shown.value == value and not shown.stale) else None
        self._show()
        return shown

    def _show(self, _shown=None) -> None:
        """그릴 내용이 바뀜 → 부품이 보일지 정하고 내용을 넣는다."""
        from .overlay_host import host
        host().refresh(KEY)

    def _tick(self) -> None:
        allowed = self.allowed()
        if self.isHidden() == allowed:  # 로그인이 바뀌면 다음 틱에 반영
            self.setVisible(allowed)
        if not self.wanted() or not self._display_active():
            self.value.reset()
        else:
            self.value.tick(time.monotonic())  # 판독이 멈춰도(영역 없음 등) 1.8초 뒤 숨김
        self._show()

    # ---- 옵션 ----
    def _save(self, **data) -> None:
        self._cfg.update(data)
        config.save_boss_bar_overlay(data)

    def _save_locked(self, locked: bool) -> None:
        """잠금 저장 + 탭 버튼 모양(화면 편집 끝내기도 이 길)."""
        self._save(locked=bool(locked))
        from .settings_layout import set_lock_text
        if self.lock_btn.isChecked() != bool(locked):
            self.lock_btn.setChecked(bool(locked))
        set_lock_text(self.lock_btn, bool(locked))

    def _on_enable(self, on: bool) -> None:
        self._save(enabled=bool(on))
        self.value.reset()
        self._tab._afr.boss_users_changed()
        self._show()

    def _on_scale(self, value: int) -> None:
        self._save(scale=int(value))
        ov = self._overlay
        if ov is not None:
            bar_top = ov.y() + ov._scale_h()
            ov.set_scale(value)
            ov.move(ov.x(), bar_top - ov._scale_h())  # 배율이 바뀌어도 바 위쪽 자리는 그대로(눈금 글자 줄 높이만 바뀜)
        follow = getattr(self._tab, '_follow_bar_default', None)
        if follow is not None:
            follow()  # 보스 패턴 경고(저장 자리 없을 때)가 체력 바 아래를 따라감

    def _on_opacity(self, value: int) -> None:
        self._save(opacity=int(value))
        if self._overlay is not None:
            self._overlay.set_opacity(value)

    def _on_lock(self) -> None:
        self._save_locked(not self._cfg["locked"])
        self._show()

    # ---- 메인 연동 ----
    def set_paused(self, paused: bool) -> None:
        self._paused = bool(paused)
        if paused:
            self.value.reset()
        self._show()

    def shutdown(self) -> None:
        self._shutting_down = True
        self._timer.stop()
        from .overlay_host import host
        slot = host().slot(KEY)
        if slot is not None and slot.active == self.wanted:  # 내가 등록한 창일 때만(새 탭이 다시 등록했으면 그대로)
            host().release(KEY)
