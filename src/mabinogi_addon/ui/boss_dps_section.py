"""전투 보조 › 보스의 '보스 DPS' 구역(docs/boss-dps-spec.md) — 제작자 전용, 기본 꺼짐.

흐름(코드 → 동작): 켜면 보스 탭에 `add_bar_reader`로 연결 → 보스 탭이 0.3초마다 읽은 보스바 값 하나를 보스바 오버레이와 나눠 받는다
(캡처·판독은 늘지 않음, 오버레이가 꺼져 있어도 동작) → `boss_bar_value`로 확정한 값을 `boss_dps`에 넣어 시간을 잰다 →
전투 중 값·처치 결과를 공용 부품(overlay_host)에 등록한 창에 그린다.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QHeaderView, QLabel, QSpinBox, QTableWidgetItem, QVBoxLayout

from .. import config, feature_access, paths
from ..tracker import boss_dps
from ..tracker.boss_bar_value import BossBarValue
from .settings_layout import data_table, lock_button, opacity_spin, set_lock_text
from .widgets import hint_label, switch

KEY = "boss_dps"
FILE = "boss_dps.json"
HINT = "보스 체력(추정)을 잡은 시간으로 나눈 파티 전체 평균이에요. 쫄이나 헤일로에 넣은 대미지는 빠져요."


class BossDpsSection(QGroupBox):
    def __init__(self, boss_tab, parent=None, *, now=time.monotonic) -> None:
        super().__init__("보스 DPS", parent)
        self._tab, self._now = boss_tab, now
        self._cfg = config.load_boss_dps()
        self._creator = feature_access.Recheck(lambda: feature_access.is_creator())
        self._paused = self._shutting_down = False
        self._records: boss_dps.Records | None = None
        self.meter = boss_dps.BossDps(self._hp_of)
        self.reset()

        v = QVBoxLayout(self)
        v.addWidget(hint_label(HINT))
        self.enable = switch("보스 DPS 사용")
        self.enable.setChecked(self._cfg["enabled"])
        self.enable.toggled.connect(self._on_enable)
        v.addWidget(self.enable)
        row = QHBoxLayout()
        row.addWidget(QLabel("배율"))
        self.scale_spin = QSpinBox()
        self.scale_spin.setRange(50, 300)
        self.scale_spin.setSingleStep(10)
        self.scale_spin.setSuffix(" %")
        self.scale_spin.setValue(self._cfg["scale"])
        self.scale_spin.valueChanged.connect(self._on_scale)
        row.addWidget(self.scale_spin)
        self.opacity_spin = opacity_spin(self._cfg["opacity"])
        self.opacity_spin.valueChanged.connect(self._on_opacity)
        row.addWidget(self.opacity_spin)
        self.lock_btn = lock_button(self._cfg["locked"])
        self.lock_btn.clicked.connect(self._on_lock)
        row.addWidget(self.lock_btn)
        row.addStretch(1)
        v.addLayout(row)
        v.addWidget(QLabel("지난 기록"))
        self.empty_label = hint_label("아직 기록이 없어요")
        v.addWidget(self.empty_label)
        self.table = data_table(["보스", "지난번", "가장 빠름"])
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        v.addWidget(self.table)

        boss_tab.add_bar_reader(self.wanted, self.feed)
        self._register()
        if self.allowed():
            self._fill_records()
        else:
            self.hide()
        self._timer = QTimer(self)
        self._timer.setInterval(250)   # 보이기·갱신 시각만 — 판독은 보스 탭 작업 스레드
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ---- 공용 부품 등록 ----
    def _register(self) -> None:
        from .overlay_host import COMBAT, LockStore, PosStore, Slot, host

        def load_pos():
            pos = self._cfg["pos"]
            return QPoint(pos["x"], pos["y"]) if pos else None

        host().register(Slot(
            KEY, "보스 DPS", COMBAT, overlay=self._make_overlay,
            lock=LockStore(lambda: self._cfg["locked"], self._save_locked),
            pos=PosStore(load_pos, lambda point: self._save(pos={"x": point.x(), "y": point.y()})),
            default_pos=self._default_point, allowed=self.allowed,
            active=self.used, content=lambda: bool(self.lines()[0]),
            own_front=self.isVisible, fill=lambda ov: ov.set_lines(*self.lines()),
            edit_enabled=self.used, set_used=self.enable.setChecked,
        ))

    def _make_overlay(self):
        from .boss_dps_overlay import BossDpsOverlay
        ov = BossDpsOverlay(self._cfg["scale"])
        ov.set_opacity(self._cfg["opacity"])
        return ov

    @property
    def _overlay(self):
        from .overlay_host import host
        return host().overlay(KEY, create=False)

    def _default_point(self, ov):
        """처음 자리: 보스바 오버레이 기본 자리의 오른쪽 옆 — 위에는 게임의 전투 제한 시간, 아래에는 패턴 경고가 있다."""
        from .boss_bar_overlay import default_rect
        from .overlay_host import host
        area = host().game_area(full=True)
        if area is None:
            return None
        bar = default_rect(area, self._tab.bar_section._cfg["scale"])
        return QPoint(min(bar.right() + 8, area.right() - ov.width()), bar.y())

    # ---- 상태 ----
    def allowed(self) -> bool:
        return bool(self._creator())

    def used(self) -> bool:
        return self._cfg["enabled"] and self.allowed()

    def wanted(self) -> bool:
        """보스 탭이 보스바 판독을 이어 가야 하나(보스바 오버레이와 같은 연결)."""
        return not self._shutting_down and not self._paused and self.used()

    def _hp_of(self, boss: str) -> tuple:
        found = self._tab._bosses.get(boss)
        return found.hp if found is not None else ()

    def _boss_name(self, boss: str) -> tuple[str, str]:
        found = self._tab._bosses.get(boss)
        return (found.name, found.hp_note) if found is not None else (boss, "")

    def reset(self) -> None:
        """재던 전투와 결과를 버린다(기록은 그대로)."""
        self.value = BossBarValue()
        self.meter.reset()
        self._result: tuple[tuple[str, ...], float] = ((), 0.0)   # (글자, 언제까지)

    @property
    def records(self) -> boss_dps.Records:
        if self._records is None:
            self._records = boss_dps.Records(paths.user_data_dir() / FILE)
        return self._records

    # ---- 판독 반영(화면 스레드) ----
    def feed(self, reading: dict) -> None:
        if not self.wanted():
            return
        now = self._now()
        seen = bool(reading.get("seen"))
        value, boss = (reading.get("value") if seen else None), reading.get("boss")
        shown = self.value.update(value, boss, now)
        fresh = value is not None and shown.value == value and not shown.stale
        kill = self.meter.step(seen, boss, None if seen and value is None else shown.value,
                               reading.get("frac") if fresh else None, now, stale=not fresh)
        if kill is not None:
            self._finish(kill, now)
        self._show()

    def _finish(self, kill, now: float) -> None:
        name, note = self._boss_name(kill.boss)
        before = self.records.last(kill.boss)
        self.records.add(kill.boss, kill.seconds, time.time())
        compare = boss_dps.compare_text(kill.seconds, before)
        second = f"추정 {boss_dps.dps_text(kill.dps)}" + (f" · {compare}" if compare else "")
        lines = (f"{name} {boss_dps.time_text(kill.seconds)}", second) + ((note,) if note else ())
        self._result = lines, now + boss_dps.RESULT_SEC
        self._fill_records()

    def lines(self) -> tuple[tuple[str, ...], bool]:
        """지금 창에 그릴 (줄들, 흐림). 없으면 빈 것."""
        now = self._now()
        live = self.meter.live(now)
        if live is not None:
            return (f"추정 {boss_dps.dps_text(live.dps)} · {boss_dps.clock_text(live.seconds)}",), live.stale
        lines, until = self._result
        return (lines if now < until else ()), False

    def _show(self) -> None:
        from .overlay_host import host
        host().refresh(KEY)

    def _tick(self) -> None:
        self._sync_access()
        self._show()

    def _sync_access(self) -> None:
        """로그인이 바뀌면 다음 틱에 — 제작자가 아니면 구역을 감추고 재던 것도 버린다."""
        allowed = self.allowed()
        if not allowed and not self.isHidden():
            self.reset()
        elif allowed and self._records is None:
            self._fill_records()
        if self.isHidden() == allowed:
            self.setVisible(allowed)

    # ---- 지난 기록 ----
    def _fill_records(self) -> None:
        order = [boss for boss in self._tab._bosses if self._hp_of(boss) and self.records.best(boss) is not None]
        self.empty_label.setVisible(not order)
        self.table.setVisible(bool(order))
        self.table.setRowCount(len(order))
        for row, boss in enumerate(order):
            name, note = self._boss_name(boss)
            total = boss_dps.total_hp(self._hp_of(boss))
            texts = [f"{name} ({note})" if note else name]
            for seconds in (self.records.last(boss), self.records.best(boss)):
                texts.append("-" if seconds is None else
                             f"{boss_dps.time_text(seconds)} · {boss_dps.dps_text(total / seconds)}")
            for column, text in enumerate(texts):
                self.table.setItem(row, column, QTableWidgetItem(text))
        header = self.table.horizontalHeader()
        for column in range(3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents if column
                                        else QHeaderView.ResizeMode.Stretch)
        rows = sum(self.table.rowHeight(i) for i in range(len(order)))
        self.table.setFixedHeight(header.sizeHint().height() + rows + 2 * self.table.frameWidth() + 2)

    # ---- 옵션 ----
    def _save(self, **data) -> None:
        self._cfg.update(data)
        config.save_boss_dps(data)

    def _save_locked(self, locked: bool) -> None:
        self._save(locked=bool(locked))
        self.lock_btn.setChecked(bool(locked))
        set_lock_text(self.lock_btn, bool(locked))

    def _on_enable(self, on: bool) -> None:
        self._save(enabled=bool(on))
        self.reset()
        self._show()

    def _on_scale(self, value: int) -> None:
        self._save(scale=int(value))
        if self._overlay is not None:
            self._overlay.set_scale(value)

    def _on_opacity(self, value: int) -> None:
        self._save(opacity=int(value))
        if self._overlay is not None:
            self._overlay.set_opacity(value)

    def _on_lock(self) -> None:
        self._save_locked(not self._cfg["locked"])
        self._show()

    # ---- 메인 연동 ----
    def set_paused(self, paused: bool) -> None:
        """멈춘 동안은 판독이 오지 않을 뿐, 재던 시간은 이어 간다(명세 3절)."""
        self._paused = bool(paused)
        self._show()

    def shutdown(self) -> None:
        self._shutting_down = True
        self._timer.stop()
        from .overlay_host import host
        slot = host().slot(KEY)
        if slot is not None and slot.active == self.used:   # 새 탭이 다시 등록했으면 그대로
            host().release(KEY)
