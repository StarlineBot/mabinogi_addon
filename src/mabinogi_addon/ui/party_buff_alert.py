"""버프 트래커 안 '파티원 빠짐 알림'(docs/party-buff-check-spec.md 12-17). 0.78.0부터 모든 사용자, 처음엔 꺼짐(12-25 결정).

세바(세인트 바드)용: 파티 목록(왼쪽 스킬 단축바 아래)의 버프 아이콘으로 파티원에게서 전장의 서곡/비바체·행진곡이
빠지는 순간 화면 가운데에 '2번 · 행진곡 빠짐'을 띄우고 소리를 낸다. 디버프 트래커 쿨다운 알림(debuff_cooldown.py)과 같은 짜임.
화면(사용자 12-18 — 공용 줄 0개): 버프 탭 '영역 지정' 상태 줄 아래 파티 목록 상태 한 줄(status_label),
경고 위치는 버프 탭 '위치 잠금' 하나로(풀면 견본), 버프 설정 맨 아래 '파티원 빠짐 알림' 상자(알림·소리 + 안내).
파티 목록은 앱이 늘 게임 창 왼쪽 위에서 스스로 찾는다 — 영역 지정·저장 없음.
버프 트래커를 끄면 함께 멈춘다(사용자 12-29 — 화면 편집 명세 3부). '창 없이 소리로만 알림'은 켜진 상태라 그대로 울린다.
켠 버프가 없으면 상태 줄·캡처·찾기·보스 존재 확인이 모두 없다. 진단 PNG(다른 사람 캐릭터 이름이 찍힘)만 제작자 전용.
"""

from __future__ import annotations

import contextlib
import logging
import time
from collections import deque

from PySide6.QtCore import QObject, QSignalBlocker, QTimer
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGroupBox, QLabel, QVBoxLayout

from .. import config, feature_access
from ..detect import party_buffs as detect
from ..feature_access import Recheck
from ..tracker.party_buffs import PARTY_VISIBLE, PartyWatch, load_item, mark_text, wants_sound
from .palette import color
from .widgets import checkbox, hint_label

CONFIG_KEY = "partyBuffAlert"
SOUND_FILE = "파티 버프 알림.mp3"  # 사용자 12-20 고름(universfield error-notification-010, -1.8 dB로 -18.0 LUFS — 다른 알림음 가운데값에 맞춤) — 없으면 소리 없이 표시만(12-17 결정)
TICK_MS = 250
FULL_SCAN_SEC = 2.0  # 체크 열을 못 찾을 때 영역 전체를 다시 훑는 최소 간격(마스크 맞춤이 비쌈)
# 파티 목록 찾기(사용자 12-18 '화면을 읽는 새 기능은 늘 스스로 찾기'): 게임 창 왼쪽 위 이 비율만 훑는다(파티창은 게임 안에서 고정).
SCAN_FRACTION = (1 / 3, 1 / 2)
SCAN_SEC = 2.0  # 못 찾았을 때 다시 찾는 간격(1회 ≈10ms, 2560×1440 기준)
# 빠짐 확정 진단(QA 12-21 — '빠진 상태가 아닌데 빠짐'을 실측으로 가리려고): app.log 한 줄 + 파티 목록 원본 PNG
# (확정 순간·그 칸이 마지막으로 보인 판독) logs/party-drop/에 최근 DROP_KEEP번만. 버프 사라짐 진단(buff-gone)과 같은 방식.
DROP_KEEP = 10
DROP_HISTORY = 14  # 로그에 남길 직전 판독 수(그 칸 아이콘 최고 점수, 기준 미만이면 /남은 픽셀 비율) — 3.5초: 깜빡임 확정(3초)보다 길어 마지막 '있음'까지 보임
_diag_log = logging.getLogger("mabinogi_addon.party_drop")
GUIDE = ("└ 파티 목록에서 있던 버프가 사라지면 그 줄에 빨간 테두리와 '행진곡 빠짐!'을 띄워요(다시 받을 때까지).\n"
         "   전장의 서곡과 비바체를 둘 다 켜면 하나만 있어도 받은 것으로 봐요. 보스 체력바가 보일 때만 알려요.\n"
         "   파티창이 양쪽으로 나뉘는 던전에서는 알리지 않아요.")
OFF_NOTE = "버프 트래커를 켜면 알려요"  # 흐려진 까닭 — '이 버프 추적'은 바로 위에 있어 없어도 되지만 이 스위치는 화면 맨 위라서


def read_section() -> dict:
    section = config._read_local_config().get(CONFIG_KEY)
    return dict(section) if isinstance(section, dict) else {}



class PartyBuffAlert(QObject):
    def __init__(self, tab, *, clock=time.monotonic, grab=None):
        super().__init__(tab)
        self._tab = tab
        self._now = clock
        self._grab_fn = grab  # 테스트: () → BGR 영역 그림
        self._boss_fn = None  # 테스트: () → (보스 영역 등록됨, 보임/None)
        self._boss_open = False
        self._boss_hp_fn = None  # 테스트: () → 보스 확정 HP(%) 또는 None
        from ..tracker.boss_gone import BossGone
        self._boss_gone = BossGone()  # 보스바가 오래 안 보이면 기억 비움(쿨다운 추적과 같은 기준, 12-21)
        # 판독 여부는 디버프 오버레이 '보스바가 보일 때만'과 같은 게이트(12-21 — 같은 신호를 따로 짜지 않게)
        from ..debuff_gate import DebuffOverlayGate
        self._gate = DebuffOverlayGate()
        self._gate.visible = False  # 처음엔 보스바를 볼 때까지 닫힘(판정 불가면 직전 상태 유지)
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
        self._split = False  # 지금 두 열(양쪽으로 나뉜) 파티창 — 알리지 않음(사용자 12-23)
        self._split_region = False  # _region이 두 열 파티창 자리(기본 파티창 줄이 다 안 들어감)
        self._rows = None  # 마지막 판독 줄 자리(영역 안) — 빠짐 표시 자리
        self._last_scan = float("-inf")
        self._icons: dict = {}
        self._last_access = None
        self._status = None
        self._tracking = True  # 고른 버프의 '이 버프 추적'
        self._last_used = None
        self.watch = PartyWatch()
        self.drop_png_dir = None  # 테스트: 진단 PNG 폴더(없으면 logs/party-drop)
        self._scores = deque(maxlen=DROP_HISTORY)  # 직전 판독의 줄마다 버프별 판독(점수·남은 픽셀)
        self._present_frames: dict = {}  # (줄 index, 칸 key) → 그 칸이 마지막으로 보인 판독 그림
        self._gate_note = "보스바 판정 전"
        section = read_section()

        # 빠짐은 게임 파티창 그 줄에 표시(1-3, 12-19) — 화면 가운데 경고·위치 잠금 견본·저장 자리(warnPos)는 없앰
        from .inplace_marks import PartyMarkOverlay
        self._marks = PartyMarkOverlay()
        if "warnPos" in section:  # 예전 경고 저장 자리 — 한 번 지움
            raw = config._read_local_config()
            if isinstance(raw.get(CONFIG_KEY), dict):
                raw[CONFIG_KEY] = {k: v for k, v in raw[CONFIG_KEY].items() if k != "warnPos"}
                with contextlib.suppress(OSError):
                    config._write_local_config(raw)

        # 버프 탭 '영역 지정' 상태 줄 아래 한 줄(탭이 끼워 넣음) — 켠 칸이 있을 때만
        self.status_label = QLabel()
        self.status_label.setTextFormat(Qt.TextFormat.RichText)
        self.status_label.hide()

        # 버프 설정 맨 아래 상자
        self.item_box = QGroupBox("파티원 빠짐 알림")
        box = QVBoxLayout(self.item_box)
        box.setSpacing(6)
        self.off_note = hint_label(OFF_NOTE)
        self.off_note.hide()
        box.addWidget(self.off_note)
        self.on_check = checkbox("파티원에게서 이 버프가 빠지면 알림")
        self.on_check.toggled.connect(self._on_toggled)
        box.addWidget(self.on_check)
        self.sound = checkbox("소리 알림")
        self.sound.toggled.connect(self._on_sound_toggled)
        box.addWidget(self.sound)
        box.addWidget(hint_label(GUIDE))

        self.refresh_items()
        self._show_status()
        tab.use_switch.toggled.connect(self._apply_used)  # 홈·화면 편집에서 바꿔도 이 스위치가 따라 움직임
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

    def _show_status(self):
        """파티 목록 상태 한 줄: N명 보는 중 / 안 보임 / 보스 체력바 기다림. 켠 칸이 있을 때만."""
        visible = bool(self._last_access) and bool(self.watch.slots) and self._used()
        rows = self.watch.rows
        if not visible:
            status = None
        elif rows:
            status = (f"● 파티 목록 {rows}명 보는 중  <span style='color:{color('muted')}'>"
                      "— 게임 화면 왼쪽 위에서 알아서 찾아요</span>", color("ok"))
        elif self._region is not None and not self._boss_open:
            status = ("○ 보스 체력바 기다림", color("muted"))
        elif self._split:
            status = ("○ 양쪽으로 나뉜 파티창에서는 알리지 않아요", color("muted"))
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
        self._split = self._split_region = rows.split_xs is not None
        if region != self._region:
            self._region = region
            self._close_source()
            self._col_x = None
            self.watch.reset()
        return True

    # ---- 권한 ----
    def _creator(self):
        """진단 PNG만 제작자 — 파티 목록에 다른 사람 캐릭터 이름이 찍힌다."""
        check = self.__dict__.get("_creator_check")
        if check is None:
            check = self._creator_check = Recheck(lambda: feature_access.is_creator())
        return check()

    def _allowed(self):
        window = self._tab.window()
        return (not self._shutting_down and not getattr(window, "_closing", False)
                and not getattr(window, "_config_pending_restart", False))

    def _apply_access(self):
        allowed = self._allowed()
        if allowed != self._last_access:
            self._last_access = allowed
            self.item_box.setVisible(allowed and self._current is not None)
            if not allowed:
                self._marks.set_marks(None, [])
            self._show_status()
        return allowed

    # ---- 버프 트래커 스위치 ----
    def _used(self):
        """버프 트래커가 켜져 있나 — 홈·제목 옆·화면 편집과 같은 값 하나."""
        from .. import autofind_regions
        return autofind_regions.use_on("buff")

    def _apply_used(self, _on=None):
        """꺼지면 표시·소리·판독·찾기를 바로 멈추고 기억도 비운다(다시 켜자마자 울리지 않게). 체크 값은 그대로."""
        used = self._used()
        if used != self._last_used:
            self._last_used = used
            self.off_note.setVisible(not used)
            self._apply_box_enabled()
            if not used:
                self._stop()
            self._show_status()
        return used

    def set_tracked(self, tracked):
        self._tracking = bool(tracked)
        self._apply_box_enabled()

    def _apply_box_enabled(self):
        self.item_box.setEnabled(self._tracking and self._used())

    # ---- 경고·소리 ----
    def _on_sound_toggled(self, on):
        self._save_item()
        if on:  # 소리 미리듣기 — 켜는 순간 한 번(파일 있을 때)
            self._play(preview=True)

    def _sound_path(self):
        from .notifier import sound_path
        return sound_path(SOUND_FILE)

    def _play(self, *, preview=False):
        if (not self._allowed() or getattr(self._tab.window(), "_paused", False)
):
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
        self._forget_frames()
        self._col_x = None
        self._region = None
        self._split = self._split_region = False
        self._stop_audio()
        self._close_source()
        self._rows = None
        self._marks.set_marks(None, [])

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
        self._split = rows is not None and rows.split_xs is not None
        if self._split or (rows is not None and self._split_region):
            # 두 열이면 버프를 읽지 않고 기억·표시를 비움. 두 열 자리에서 기본 파티창이 보이면 줄이 잘릴 수 있어 자리부터 다시 찾음.
            self._col_x = rows.x
            self._rows = None
            self._forget_frames()
            self.watch.reset()
            return []
        if rows is None:  # 체크 열은 기억(목록이 같은 자리에 다시 뜸) — 옮겨졌으면 다음 전체 훑기가 찾음
            self._rows = None
            self._forget_frames()
            return self.watch.observe(None, now)
        self._col_x = rows.x
        self._rows = rows
        # 한 번 재서 판독·진단 둘 다(read_buffs와 같은 판정)
        scores = detect.read_rows(frame, rows, self._icons)
        found = [frozenset(bid for bid, reading in row.items() if reading.present) for row in scores]
        count = self.watch.rows
        drops = self.watch.observe(found, now)
        if self.watch.rows != count:
            self._forget_frames()  # 줄 수가 바뀜 → 줄 번호가 밀려 예전 그림은 다른 사람
        self._scores.append((now, scores))
        if drops:
            self._log_drops(drops, frame, now)
        self._keep_present(found, frame)
        return drops

    # ---- 빠짐 진단(QA 12-21) ----
    def _forget_frames(self):
        self._present_frames.clear()
        self._scores.clear()

    def _keep_present(self, found, frame):
        """칸마다 마지막으로 '있음'이던 판독 그림(빠짐 확정 때 비교용 — 한 판독에 한 장만 복사). 저장할 제작자만."""
        if not self._creator():
            return
        snap = None
        for index, ids in enumerate(found):
            for slot in self.watch.slots:
                if ids & slot.buffs:
                    if snap is None:
                        snap = frame.copy()
                    self._present_frames[(index, slot.key)] = snap

    def _log_drops(self, drops, frame, now):
        for drop in drops:
            key = (drop.row - 1, drop.slot.key)
            history = []
            for _, scores in self._scores:
                row = scores[drop.row - 1] if drop.row - 1 < len(scores) else {}
                values = [row[bid] for bid in drop.slot.buffs if bid in row]
                best = max(values, key=lambda r: (r.present, r.kept or 0.0, r.score), default=None)
                history.append("-" if best is None else f"{best.score:.2f}" + ("" if best.kept is None else f"/{best.kept:.2f}"))
            seen = self.watch._seen.get(key)
            since = "없음" if seen is None else f"{now - seen:.2f}초"
            pngs = self._save_drop_pngs(drop, frame, self._present_frames.pop(key, None))
            _diag_log.info(
                "[파티 빠짐] %d번 %s(%s): 마지막으로 보인 뒤 %s · 직전 %d판독 최고 점수 [%s] (기준 %.2f, 점수/남은 픽셀 %.2f) · %s · "
                "줄 %d개 · 영역 %s · PNG=%s",
                drop.row, drop.slot.label, "/".join(sorted(drop.slot.buffs)), since, len(history),
                " ".join(history), detect.ICON_THRESHOLD, detect.KEPT_THRESHOLD, self._gate_note, self.watch.rows, self._region,
                ", ".join(pngs) or "없음")

    def _drop_dir(self):
        from pathlib import Path

        from .. import paths
        return Path(self.drop_png_dir) if self.drop_png_dir is not None else paths.user_data_dir() / "logs" / "party-drop"

    def _save_drop_pngs(self, drop, frame, before):
        """확정 순간 파티 목록 원본(_drop)과 그 칸이 마지막으로 보인 판독(_before) — 제작자만, 최근 DROP_KEEP번."""
        if not (self._allowed() and self._creator()):
            return []
        from datetime import datetime

        from .. import image_io
        try:
            folder = self._drop_dir()
            folder.mkdir(parents=True, exist_ok=True)
            stem = f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{drop.row}번_{drop.slot.key}"
            saved = []
            for suffix, image in (("before", before), ("drop", frame)):
                if image is not None and image_io.imwrite(folder / f"{stem}_{suffix}.png", image):
                    saved.append(f"{stem}_{suffix}.png")
            events = sorted({png.name.rsplit("_", 1)[0] for png in folder.glob("*.png")})
            for old in events[:-DROP_KEEP]:
                for png in folder.glob(f"{old}_*.png"):
                    png.unlink(missing_ok=True)
            return saved
        except OSError:
            return []  # 진단 저장 실패가 판독·표시를 멈추지 않게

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
        기획 12-17 고침). 단 보스바가 오래 안 보이면(45초 계속·죽은 보스 5초 — 쿨다운 추적과 공용 tracker/boss_gone) 전투가
        끝난 것으로 보고 기억을 비운다(QA 반려 12-21 — 지난 전투의 '있었음'이 다음 보스전 시작에 빠짐·소리가 되던 것).
        그 밖에 기억을 지우는 때는 줄 수 바뀜·목록 통째로 사라짐·기능 끔."""
        registered, present = self._boss()
        self._boss_open = self._gate.update(self._now(), enabled=True, registered=registered, present=present)
        if not registered:
            self._gate_note = "보스 영역 없음(늘 봄)"
        elif present is not None:
            hp = self._boss_hp() if present else None
            if self._boss_gone.step(bool(present), hp, self._now()):
                self.watch.reset()
                self._forget_frames()
            self._gate_note = f"보스바 {'보임' if present else '안 보임'} HP={'?' if hp is None else hp}"
        else:
            self._gate_note = f"보스바 판정 불가(직전 {'열림' if self._boss_open else '닫힘'})"
        return self._boss_open

    def _boss_hp(self):
        if self._boss_hp_fn is not None:
            return self._boss_hp_fn()
        boss = getattr(self._tab.window(), "boss_tab", None)
        return boss.bar_hp() if boss is not None and hasattr(boss, "bar_hp") else None

    def wants_boss_presence(self):
        """보스 존재 판정이 필요한가 — 영역·켠 칸이 있을 때(main_window가 보스 탭에 알림)."""
        return bool(self.watch.slots) and self._region is not None and self._allowed() and self._used()

    def _tick_once(self):
        if not self._apply_access():
            self._stop()
            return
        if not self._apply_used():
            return
        paused = getattr(self._tab.window(), "_paused", False)
        if not self.watch.slots or paused:
            self._marks.set_marks(None, [])
            self.watch.reset()
            if not self.watch.slots:
                self._close_source()
            self._show_status()
            return
        if not self._game_active():  # 게임이 앞에 없으면 표시만 숨김(기억 그대로 — 돌아오면 다시 그림)
            self._marks.set_marks(None, [])
            self._show_status()
            return
        if self._region is None:
            self._scan()  # 처음 찾기는 보스바와 무관(찾기만)
            self._show_status()
            if self._region is None:
                return
        if not self._boss_gate():  # 판독·매칭만 멈춤(기억 그대로) — 보스바가 다시 보여 판독하면 표시도 다시
            self._marks.set_marks(None, [])
            self._show_status()
            return
        frame = self._grab(self._region)
        if frame is None:
            return
        region = self._region
        drops = self.read(frame)
        self._show_marks(region)
        if not self._split and (self.watch.rows == 0 or self.watch.rows != self._found_rows):
            self._scan()  # 목록이 사라졌거나 줄 수가 바뀜 → 다시 찾기(찾았을 때만 자리 바꿈, 간격 SCAN_SEC)
        self._show_status()
        if drops and wants_sound(drops):  # 소리는 빠지는 순간 한 번(표시는 다시 받을 때까지 그대로)
            self._play()

    def _show_marks(self, region):
        """빠진 줄 표시(1-3) — 이번 판독 줄 자리 기준. 줄이 없으면(목록 사라짐) 표시도 없음."""
        rows = self._rows
        if rows is None or region is None:
            self._marks.set_marks(None, [])
            return
        marks = []
        for row, slots in self.watch.marks().items():
            if row > len(rows.ys):
                continue
            box = detect.mark_box(rows, row)
            marks.append((box, detect.mark_pill_x(box), mark_text(slots)))
        self._marks.set_marks(region, marks)

    def set_paused(self, paused):
        if paused:
            self._marks.set_marks(None, [])
            self._stop_audio()

    def shutdown(self):
        self._stop()
        self._shutting_down = True
        self._timer.stop()
        self._marks.close()
