"""버프 트래커 안 '파티원 빠짐 알림' — 제작자 전용(docs/party-buff-check-spec.md 12-17).

세바(세인트 바드)용: 파티 목록(왼쪽 스킬 단축바 아래)의 버프 아이콘으로 파티원에게서 전장의 서곡/비바체·행진곡이
빠지는 순간 화면 가운데에 '2번 · 행진곡 빠짐'을 띄우고 소리를 낸다. 디버프 트래커 쿨다운 알림(debuff_cooldown.py)과 같은 짜임.
화면(사용자 12-18 — 공용 줄 0개): 버프 탭 '영역 지정' 상태 줄 아래 파티 목록 상태 한 줄(status_label),
경고 위치는 버프 탭 '위치 잠금' 하나로(풀면 견본), 버프 설정 맨 아래 '파티원 빠짐 알림' 상자(알림·소리 + 안내).
파티 목록은 앱이 늘 게임 창 왼쪽 위에서 스스로 찾는다 — 영역 지정·저장 없음.
일반 사용자에게는 상자·줄·캡처·경고 모두 없다.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, QSignalBlocker, QTimer
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGroupBox, QLabel, QVBoxLayout

from .. import config, feature_access
from ..detect import party_buffs as detect
from ..feature_access import Recheck
from ..tracker.party_buffs import PARTY_VISIBLE, PartyWatch, load_item, wants_sound, warning_text
from .palette import color
from .widgets import checkbox, hint_label

CONFIG_KEY = "partyBuffAlert"
SOUND_FILE = "파티 버프 알림.mp3"  # 사용자가 넣음 — 없으면 소리 없이 경고만(12-17 결정)
TICK_MS = 250
FULL_SCAN_SEC = 2.0  # 체크 열을 못 찾을 때 영역 전체를 다시 훑는 최소 간격(마스크 맞춤이 비쌈)
# 파티 목록 찾기(사용자 12-18 '화면을 읽는 새 기능은 늘 스스로 찾기'): 게임 창 왼쪽 위 이 비율만 훑는다(파티창은 게임 안에서 고정).
SCAN_FRACTION = (1 / 3, 1 / 2)
SCAN_SEC = 2.0  # 못 찾았을 때 다시 찾는 간격(1회 ≈10ms, 2560×1440 기준)
WARN_MS = 3000
GUIDE = ("└ 파티 목록에서 있던 버프가 사라지면 화면 가운데에 '2번 · 행진곡 빠짐'처럼 알려요.\n"
         "   전장의 서곡과 비바체는 둘 중 하나만 있어도 받은 것으로 봐요. 보스 체력바가 보일 때만 알려요.\n"
         "   경고 위치는 위 '위치 잠금'을 풀면 버프 오버레이와 함께 옮길 수 있어요.")


def read_section() -> dict:
    section = config._read_local_config().get(CONFIG_KEY)
    return dict(section) if isinstance(section, dict) else {}

BELOW_HALO = 16  # 파티원 빠짐 경고 기본 자리 = 헤일로 경고 아래 +16px(docs/screen-edit-mode-spec.md 1-2)


class PartyBuffAlert(QObject):
    def __init__(self, tab, *, clock=time.monotonic, grab=None):
        super().__init__(tab)
        self._tab = tab
        self._now = clock
        self._grab_fn = grab  # 테스트: () → BGR 영역 그림
        self._boss_fn = None  # 테스트: () → (보스 영역 등록됨, 보임/None)
        self.below_fn = None  # () → 헤일로 경고 창(기본 자리를 그 아래 +16px로, 가운데 알림 정리 12-19) — main_window가 연결
        self._boss_open = False
        self._source = None
        self._source_region = None
        self._shutting_down = False
        self._notifier = None
        self._current = None
        self._col_x = None
        self._last_full = float("-inf")
        self._screen_fn = None  # 테스트: (fx, fy) → (게임 창 왼쪽 위 그림, left, top)
        self._region = None  # 찾은 파티 목록 자리(물리 좌표 x, y, w, h) — 저장하지 않음
        self._found_rows = 0
        self._last_scan = float("-inf")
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

        # 버프 탭 '영역 지정' 상태 줄 아래 한 줄(탭이 끼워 넣음) — 제작자이고 켠 칸이 있을 때만
        self.status_label = QLabel()
        self.status_label.setTextFormat(Qt.TextFormat.RichText)
        self.status_label.hide()

        # 버프 설정 맨 아래 상자
        self.item_box = QGroupBox("파티원 빠짐 알림")
        box = QVBoxLayout(self.item_box)
        box.setSpacing(6)
        self.on_check = checkbox("파티원에게서 이 버프가 빠지면 알림")
        self.on_check.toggled.connect(self._on_toggled)
        box.addWidget(self.on_check)
        self.sound = checkbox("소리 알림")
        self.sound.toggled.connect(self._on_sound_toggled)
        box.addWidget(self.sound)
        box.addWidget(hint_label(GUIDE))
        self._tab_locked = tab.lock_btn.isChecked()
        self._edit_unlocked = False  # 화면 편집에서 이 창만 풀기(탭 잠금과 따로)
        tab.lock_toggled.connect(self.set_tab_locked)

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
        if self._last_access is not None:
            self._apply_warning_lock()
            self._show_status()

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

    def _show_status(self):
        """파티 목록 상태 한 줄: N명 보는 중 / 안 보임 / 보스 체력바 기다림. 제작자이고 켠 칸이 있을 때만."""
        visible = bool(self._last_access) and bool(self.watch.slots)
        rows = self.watch.rows
        if not visible:
            status = None
        elif rows:
            status = (f"● 파티 목록 {rows}명 보는 중  <span style='color:{color('muted')}'>"
                      "— 게임 화면 왼쪽 위에서 알아서 찾아요</span>", color("ok"))
        elif self._region is not None and not self._boss_open:
            status = ("○ 보스 체력바 기다림", color("muted"))
        else:
            status = ("○ 파티 목록 안 보임", color("muted"))
        if status != self._status:
            self._status = status
            if status is not None:
                self.status_label.setText(status[0])
                self.status_label.setStyleSheet(f"color:{status[1]};")
        self.status_label.setVisible(status is not None)

    # ---- 목록 찾기 ----
    def _screen_part(self):
        if self._screen_fn is not None:
            return self._screen_fn(*SCAN_FRACTION)
        from .screen_grab import grab_game_part
        return grab_game_part(*SCAN_FRACTION)

    def _scan(self):
        """게임 창 왼쪽 위에서 파티 목록을 찾아 자리를 정한다(SCAN_SEC 간격). 못 찾으면 그대로."""
        now = self._now()
        if now - self._last_scan < SCAN_SEC:
            return False
        self._last_scan = now
        frame, ox, oy = self._screen_part()
        if frame is None:
            return False
        found = detect.find_party_list(frame)
        if found is None:
            return False
        (x, y, w, h), rows = found
        region = (int(x + ox), int(y + oy), int(w), int(h))
        self._found_rows = len(rows.ys)
        if region != self._region:
            self._region = region
            self._close_source()
            self._col_x = None
            self.watch.reset()
        return True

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
            self.item_box.setVisible(allowed and self._current is not None)
            self._apply_warning_lock()
            self._show_status()
        return allowed

    # ---- 경고·소리 ----
    def _place(self):
        """처음 자리: 헤일로 경고(보스 체력 바 → 패턴 경고 → 헤일로 카운트다운 → 헤일로 경고) 아래 +16px, 가운데
        (가운데 알림 정리 12-19, docs/screen-edit-mode-spec.md 1-2 — 예전 30%는 헤일로 경고와 겹침). 헤일로를 모르면 예전 30%."""
        if self._positioned:
            return
        screen = self._warning.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self._warning._relayout()
        x = area.x() + (area.width() - self._warning.width()) // 2
        above = self.below_fn() if self.below_fn is not None else None
        if above is not None:
            shown = above._text
            above._text = shown or getattr(above, "_sample", shown)  # 잠겨 빈 글자면 견본 높이로(경고가 뜰 때 높이)
            above._relayout()
            height = above.height()
            above._text = shown
            above._relayout()
            self._warning.move(x, above.y() + height - 1 + BELOW_HALO)  # 명세 1920×1080: 헤일로 경고 332~389 → 404
        else:
            self._warning.move(x, area.y() + area.height() * 3 // 10)

    def set_tab_locked(self, locked):
        """버프 탭 '위치 잠금' 하나로 경고 위치도(사용자 12-18): 풀면 견본이 나와 끌어 옮김, 잠그면 같이 고정."""
        self._tab_locked = bool(locked)
        self._apply_warning_lock()

    def set_edit_unlocked(self, on):
        """화면 편집(docs/screen-edit-mode-spec.md 2부): 탭 잠금과 따로 경고 창만 풀기. 끄면 탭 잠금 상태로."""
        self._edit_unlocked = bool(on)
        self._apply_warning_lock()

    def _apply_warning_lock(self):
        from . import screen_edit
        tab_locked = self._tab_locked or screen_edit.active()  # 화면 편집 중엔 이 창 칸으로만(버프 목록 칸과 따로)
        locked = (tab_locked and not self._edit_unlocked) or not (self._last_access and (self.watch.slots or self._edit_unlocked))
        if locked != self._warning.locked:
            if not locked:
                self._place()
            self._warning.set_locked(locked)

    def _on_sound_toggled(self, on):
        self._save_item()
        if on:  # 소리 미리듣기 — 켜는 순간 한 번(파일 있을 때)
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
                self._source = create_live_source(Region(*region))
                self._source_region = region
            except Exception:  # noqa: BLE001 — 맥/개발(dxcam 없음)·캡처 실패: 판독 안 함
                self._source = None
                return None
        return self._source.grab()

    def _stop(self):
        self.watch.reset()
        self._col_x = None
        self._region = None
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
            return self.watch.observe(None, now)
        self._col_x = rows.x
        return self.watch.observe(detect.read_buffs(frame, rows, self._icons), now)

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
        return bool(self.watch.slots) and self._region is not None and self._allowed()

    def _tick_once(self):
        if not self._apply_access():
            self._stop()
            return
        paused = getattr(self._tab.window(), "_paused", False)
        if self._warning._paused != paused:
            self._warning.set_paused(paused)
        if not self.watch.slots or paused:
            self.watch.reset()
            if not self.watch.slots:
                self._close_source()
            self._show_status()
            return
        if not self._game_active():
            self._show_status()
            return
        if self._region is None:
            self._scan()  # 처음 찾기는 보스바와 무관(찾기만)
            self._show_status()
            if self._region is None:
                return
        if not self._boss_gate():  # 판독·매칭만 멈춤(기억 그대로)
            self._show_status()
            return
        frame = self._grab(self._region)
        if frame is None:
            return
        drops = self.read(frame)
        if self.watch.rows == 0 or self.watch.rows != self._found_rows:
            self._scan()  # 목록이 사라졌거나 줄 수가 바뀜 → 다시 찾기(찾았을 때만 자리 바꿈, 간격 SCAN_SEC)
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
