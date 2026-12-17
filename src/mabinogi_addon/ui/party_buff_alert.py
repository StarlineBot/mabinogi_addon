"""버프 트래커 안 '파티원 빠짐 알림' — 제작자 전용(docs/party-buff-check-spec.md 12-17).

세바(세인트 바드)용: 파티 목록(왼쪽 스킬 단축바 아래)의 버프 아이콘으로 파티원에게서 전장의 서곡/비바체·행진곡이
빠지는 순간 화면 가운데에 '2번 · 행진곡 빠짐'을 띄우고 소리를 낸다. 디버프 트래커 쿨다운 알림(debuff_cooldown.py)과 같은 짜임.
화면: 목록 위 공용 줄(파티 목록 자동 찾기·직접 지정·지정 영역 보기·인원, 경고 위치 잠금, 알림 미리보기),
버프 설정 맨 아래 '파티원 빠짐 알림' 상자(이 버프가 빠지면 알림·소리 알림).
일반 사용자에게는 상자·줄·캡처·경고 모두 없다.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, QSignalBlocker, QTimer
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from .. import config, feature_access
from ..detect import party_buffs as detect
from ..feature_access import Recheck
from ..tracker.party_buffs import PARTY_VISIBLE, PartyWatch, load_item, wants_sound, warning_text
from .palette import color
from .settings_layout import set_lock_text
from .widgets import checkbox, hint_label

CONFIG_KEY = "partyBuffAlert"
SOUND_FILE = "파티 버프 알림.mp3"  # 사용자가 넣음 — 없으면 소리 없이 경고만(12-17 결정)
TICK_MS = 250
FULL_SCAN_SEC = 2.0  # 체크 열을 못 찾을 때 영역 전체를 다시 훑는 최소 간격(마스크 맞춤이 비쌈)
WARN_MS = 3000
PREVIEW_TEXT = "2번 · 행진곡 빠짐"
GUIDE = ("파티 목록에서 있던 버프가 사라지면 화면 가운데에 '2번 · 행진곡 빠짐'처럼 알려요.\n"
         "전장의 서곡과 비바체는 둘 중 하나만 있어도 받은 것으로 봐요.\n"
         "보스 체력바가 보일 때만 알려요.")


def read_section() -> dict:
    section = config._read_local_config().get(CONFIG_KEY)
    return dict(section) if isinstance(section, dict) else {}


def load_region(section: dict | None = None) -> dict | None:
    region = (read_section() if section is None else section).get("region")
    if isinstance(region, dict) and all(type(region.get(k)) is int for k in ("x", "y", "w", "h")) \
            and region["w"] > 0 and region["h"] > 0:
        return {k: region[k] for k in ("x", "y", "w", "h")}
    return None


class PartyBuffAlert(QObject):
    def __init__(self, tab, *, clock=time.monotonic, grab=None):
        super().__init__(tab)
        self._tab = tab
        self._now = clock
        self._grab_fn = grab  # 테스트: () → BGR 영역 그림
        self._boss_fn = None  # 테스트: () → (보스 영역 등록됨, 보임/None)
        self._boss_open = False
        self._source = None
        self._source_region = None
        self._shutting_down = False
        self._notifier = None
        self._current = None
        self._col_x = None
        self._last_full = float("-inf")
        self._icons: dict = {}
        self._last_access = None
        self._status = None
        self.watch = PartyWatch()
        section = read_section()

        from .pattern_overlay import PatternWarningOverlay
        self._warning = PatternWarningOverlay(sample="2번·4번 · 전장/비바체 빠짐", font_scale=.85,
                                              bold=False, text_color="#F2E8CB")
        self._warning.moved.connect(self._save_position)
        pos = section.get("warnPos")
        self._positioned = isinstance(pos, dict) and all(type(pos.get(k)) is int for k in ("x", "y"))
        if self._positioned:
            self._warning.move(pos["x"], pos["y"])

        from .settings_layout import lock_button
        # 목록 위 공용 줄(시안 설정_시안2.png)
        self.display_box = QGroupBox("파티원 빠짐 알림 (모든 항목 공용)")
        row = QHBoxLayout(self.display_box)
        row.addWidget(QLabel("파티 목록"))
        self.auto_btn = QPushButton("자동 찾기")
        self.auto_btn.clicked.connect(self._auto_find)
        self.pick_btn = QPushButton("직접 지정")
        self.pick_btn.clicked.connect(self._pick_region)
        self.view_btn = QPushButton("지정 영역 보기")
        self.view_btn.clicked.connect(self._flash_region)
        for button in (self.auto_btn, self.pick_btn, self.view_btn):
            row.addWidget(button)
        self.count_label = QLabel()
        row.addWidget(self.count_label)
        row.addSpacing(12)
        row.addWidget(QLabel("경고"))
        self.warn_lock = lock_button(True)
        self.warn_lock.clicked.connect(self._toggle_lock)
        row.addWidget(self.warn_lock)
        self.preview_btn = QPushButton("알림 미리보기")
        self.preview_btn.clicked.connect(self._preview)
        row.addWidget(self.preview_btn)
        row.addStretch()

        # 버프 설정 맨 아래 상자
        self.item_box = QGroupBox("파티원 빠짐 알림")
        box = QVBoxLayout(self.item_box)
        box.setSpacing(6)
        self.on_check = checkbox("파티원에게서 이 버프가 빠지면 알림")
        self.on_check.toggled.connect(self._on_toggled)
        box.addWidget(self.on_check)
        self.sound = checkbox("소리 알림")
        self.sound.toggled.connect(self._save_item)
        box.addWidget(self.sound)
        box.addWidget(hint_label(GUIDE))

        self.refresh_items()
        self._show_status()
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._apply_access()

    # ---- 설정 ----
    def _write(self, update) -> bool:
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
            return False

    def _label(self, bid):
        return self._tab._display_name(bid)

    def _ids(self):
        from .buff_tab import ANCHOR_ID
        return [bid for bid in self._tab._order if bid != ANCHOR_ID and bid in PARTY_VISIBLE]

    def _tracked(self, bid):
        """'이 버프 추적'을 켠 버프만 감시(QA 반려 12-17) — 끈 버프는 저장값 on이어도 칸에 넣지 않는다."""
        settings = self._tab._settings.get(bid)
        return settings is not None and not settings.hidden

    def refresh_items(self):
        """버프 목록 순서·이름·아이콘에 맞춰 추적 중이고 켠 항목을 다시 모은다(판독 상태는 처음부터)."""
        section = read_section()
        self.watch.set_items([load_item(section, bid, self._label(bid)) for bid in self._ids()
                              if self._tracked(bid)])
        self._icons = {}
        for slot in self.watch.slots:
            for bid in slot.buffs:
                buff = self._tab._catalog.get(bid)
                icon = detect.load_icon(buff.match_icon) if buff is not None else None
                if icon is not None:
                    self._icons[bid] = icon

    def select(self, bid):
        """버프 설정에서 고른 버프 — 파티 목록에 보이는 네 버프일 때만 상자를 보임(사용자 12-17)."""
        self._current = bid if bid in PARTY_VISIBLE else None
        self.item_box.setVisible(bool(self._last_access) and self._current is not None)
        if self._current is None:
            return
        item = load_item(read_section(), bid, self._label(bid))
        with QSignalBlocker(self.on_check), QSignalBlocker(self.sound):
            self.on_check.setChecked(item.on)
            self.sound.setChecked(item.sound)
        self.sound.setEnabled(item.on)

    def _on_toggled(self, on):
        self.sound.setEnabled(on)
        self._save_item()

    def _save_item(self, _value=None):
        bid = self._current
        if bid is None:
            return
        values = dict(on=self.on_check.isChecked(), sound=self.sound.isChecked())

        def update(section):
            items = section.get("items")
            items = dict(items) if isinstance(items, dict) else {}
            items[bid] = values
            section["items"] = items
        if self._write(update):
            self.refresh_items()

    def _save_position(self):
        point = dict(x=self._warning.x(), y=self._warning.y())
        if self._write(lambda section: section.__setitem__("warnPos", point)):
            self._positioned = True

    def _save_region(self, x, y, w, h):
        region = dict(x=int(x), y=int(y), w=int(w), h=int(h))
        if not self._write(lambda section: section.__setitem__("region", region)):
            raise OSError("party region")
        self._close_source()
        self._col_x = None
        self.watch.reset()
        self._show_status()
        self._flash_region()

    # ---- 영역 ----
    def _auto_find(self):
        if not self._allowed():
            return
        from .dpi import to_logical
        from .screen_grab import capture_for_autofind
        frame, ox, oy = capture_for_autofind()
        if frame is None:
            QMessageBox.warning(self._tab, "자동 찾기", "화면 캡처에 실패했어요.")
            return
        found = detect.find_party_list(frame)
        if found is None:
            QMessageBox.information(self._tab, "자동 찾기 — 못 찾음",
                                    "파티 목록을 찾지 못했어요.\n\n"
                                    "• 파티 목록(왼쪽 스킬 단축바 아래)이 화면에 보이나요?\n"
                                    "• 파티원이 2명 이상인가요? (줄마다 있는 금색 체크 표시로 찾아요)\n\n"
                                    "다시 시도하거나 '직접 지정'으로 잡으세요.")
            return
        (x, y, w, h), _rows = found
        try:
            self._save_region(*to_logical(x + ox, y + oy, w, h))
        except OSError:
            QMessageBox.warning(self._tab, "영역 저장 실패", "기존 등록 영역을 유지해요.")

    def _pick_region(self):
        if not self._allowed():
            return
        from .region_registration import connect_selection
        from .region_selector import RegionSelector
        self._selector = RegionSelector()  # 참조 유지(GC 방지)
        connect_selection(self._tab, self._selector, self._save_region)
        self._selector.start()

    def _flash_region(self):
        region = load_region()
        if region is None:
            return
        from .region_highlight import RegionHighlight
        self._highlight = RegionHighlight()  # 참조 유지(GC 방지)
        self._highlight.flash(region["x"], region["y"], region["w"], region["h"],
                              "파티 목록", "줄마다 금색 체크 표시와 버프 아이콘이 들어가야 해요")

    def _show_status(self):
        """찾은 인원(`● 5명`) / 안 보임 / 지정 안 됨."""
        region = load_region()
        rows = self.watch.rows
        if region is None:
            status = ("○ 지정 안 됨", color("muted"))
        elif rows:
            status = (f"● {rows}명", color("ok"))
        elif not self._boss_open:
            status = ("● 보스 체력바 기다림", color("muted"))
        else:
            status = ("● 안 보임", color("muted"))
        self.view_btn.setEnabled(region is not None)
        if status != self._status:
            self._status = status
            self.count_label.setText(status[0])
            self.count_label.setStyleSheet(f"color:{status[1]};")

    # ---- 권한 ----
    def _creator(self):
        check = self.__dict__.get("_creator_check")
        if check is None:
            check = self._creator_check = Recheck(lambda: feature_access.is_creator())
        return check()

    def login_refresh(self):
        check = self.__dict__.get("_creator_check")
        if check is not None:
            check.invalidate()
        self._tick()

    def _allowed(self):
        window = self._tab.window()
        return (not self._shutting_down and not getattr(window, "_closing", False)
                and not getattr(window, "_config_pending_restart", False) and self._creator())

    def _apply_access(self):
        allowed = self._allowed()
        if allowed != self._last_access:
            self._last_access = allowed
            self.display_box.setVisible(allowed)
            self.item_box.setVisible(allowed and self._current is not None)
        return allowed

    # ---- 경고·소리 ----
    def _place(self):
        """처음 자리: 화면 가운데(쿨다운 경고와 같은 높이보다 조금 위 — 둘이 겹치지 않게)."""
        if self._positioned:
            return
        screen = self._warning.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self._warning._relayout()
        self._warning.move(area.x() + (area.width() - self._warning.width()) // 2,
                           area.y() + area.height() * 3 // 10)

    def _toggle_lock(self):
        if not self._allowed():
            return
        self._place()
        self._warning.set_locked(not self._warning.locked)
        self.warn_lock.setChecked(self._warning.locked)
        set_lock_text(self.warn_lock, self._warning.locked)

    def _preview(self):
        if not self._allowed() or getattr(self._tab.window(), "_paused", False):
            return
        self._place()
        self._warning.show_message(PREVIEW_TEXT, 2500)
        self._play(preview=True)

    def _sound_path(self):
        from .notifier import sound_path
        return sound_path(SOUND_FILE)

    def _play(self, *, preview=False):
        if (not self._allowed() or getattr(self._tab.window(), "_paused", False)
                or not preview and not self._warning.locked):
            return
        try:
            sound = self._sound_path()
            if not sound.is_file():
                return
            from .notifier import SoundNotifier
            if self._notifier is None:
                self._notifier = SoundNotifier({"party": sound}, parent=self, volume=0.8)
            self._notifier.play("party", now=preview)
        except Exception:
            self._stop_audio()  # 소리 실패가 판독·화면 경고를 멈추지 않게

    def _stop_audio(self):
        notifier, self._notifier = self._notifier, None
        if notifier is not None:
            notifier.stop()
            notifier.deleteLater()

    # ---- 감시 ----
    def _game_active(self):
        watcher = getattr(self._tab.window(), "_watcher", None)
        return self._grab_fn is not None or bool(watcher is not None and watcher.is_game_active())

    def _close_source(self):
        source, self._source, self._source_region = self._source, None, None
        if source is not None:
            try:
                source.close()
            except Exception:  # noqa: BLE001, S110 — 닫기 실패는 무시
                pass

    def _grab(self, region):
        if self._grab_fn is not None:
            return self._grab_fn()
        if self._source is None or self._source_region != region:
            self._close_source()
            try:
                from ..capture import Region, create_live_source
                from .dpi import to_physical
                self._source = create_live_source(Region(*to_physical(region)))
                self._source_region = region
            except Exception:  # noqa: BLE001 — 맥/개발(dxcam 없음)·캡처 실패: 판독 안 함
                self._source = None
                return None
        return self._source.grab()

    def _stop(self):
        self.watch.reset()
        self._col_x = None
        self._stop_audio()
        self._close_source()
        self._warning._timer.stop()
        self._warning.hide()

    def _tick(self):
        try:
            self._tick_once()
        except Exception:
            self._stop()

    def read(self, frame):
        """영역 그림 한 장 → 이번에 확정된 빠짐(테스트에서도 직접 부름)."""
        rows = detect.find_rows(frame, near_x=self._col_x) if self._col_x is not None else None
        now = self._now()
        if rows is None and now - self._last_full >= FULL_SCAN_SEC:
            self._last_full = now
            rows = detect.find_rows(frame)
        if rows is None:  # 체크 열은 기억(목록이 같은 자리에 다시 뜸) — 옮겨졌으면 다음 전체 훑기가 찾음
            return self.watch.observe(None)
        self._col_x = rows.x
        return self.watch.observe(detect.read_buffs(frame, rows, self._icons))

    def _boss(self):
        """(보스 체력바 영역 등록됨, 보임 True/False·게임 비활성이면 None) — 디버프 '보스바가 보일 때만'과 같은 신호."""
        if self._boss_fn is not None:
            return self._boss_fn()
        boss = getattr(self._tab.window(), "boss_tab", None)
        if boss is None or not boss.has_region():
            return False, None
        watcher = getattr(self._tab.window(), "_watcher", None)
        active = watcher is not None and watcher.is_game_active()
        return True, (bool(boss.is_boss_present()) if active else None)

    def _boss_gate(self):
        """보스 체력바가 보일 때만 판독(사용자 12-17). 영역 미등록 → 늘 봄, 판정 불가(게임 비활성) → 직전 상태 유지.
        닫혀도 줄·칸 기억은 그대로(일시정지 — 페이즈 전환으로 잠깐 안 보인 사이 죽은 사람을 다시 보일 때 바로 알림,
        기획 12-17 고침). 기억을 지우는 때는 줄 수 바뀜·목록 통째로 사라짐·기능 끔뿐."""
        registered, present = self._boss()
        if not registered:
            self._boss_open = True
        elif present is not None:
            self._boss_open = bool(present)
        return self._boss_open

    def wants_boss_presence(self):
        """보스 존재 판정이 필요한가 — 제작자이고 영역·켠 칸이 있을 때(main_window가 보스 탭에 알림)."""
        return bool(self.watch.slots) and load_region() is not None and self._allowed()

    def _tick_once(self):
        if not self._apply_access():
            self._stop()
            return
        paused = getattr(self._tab.window(), "_paused", False)
        if self._warning._paused != paused:
            self._warning.set_paused(paused)
        region = load_region()
        if region is None or not self.watch.slots or paused:
            self.watch.reset()
            if region is None or not self.watch.slots:
                self._close_source()
            self._show_status()
            return
        if not self._game_active() or not self._boss_gate():  # 판독·매칭만 멈춤(기억 그대로)
            self._show_status()
            return
        frame = self._grab(region)
        if frame is None:
            return
        drops = self.read(frame)
        self._show_status()
        if drops:
            self._place()
            self._warning.show_message(warning_text(drops), WARN_MS)
            if wants_sound(drops):
                self._play()

    def set_paused(self, paused):
        self._warning.set_paused(paused)
        if not paused and not self._warning.locked and self._allowed():
            self._warning.set_locked(False)
        if paused:
            self._stop_audio()

    def shutdown(self):
        self._stop()
        self._shutting_down = True
        self._timer.stop()
        self._warning.close()
