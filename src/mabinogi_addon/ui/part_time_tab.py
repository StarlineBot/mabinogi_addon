"""편의기능 › 알바도우미(docs/part-time-job-helper-spec.md 12-18, 12-19 모두 공개).

코드 → 동작:
- 왼쪽 묶음 셋의 라디오로 코스를 고르면(config partTimeJob.course) 오른쪽 코스 표·게임 위 표시가 바로 바뀐다.
- '게임 위에 띄우기'(켜기/끄기): 메모 오버레이(MemoOverlay)에 코스를 마크다운 표로 — 게임이 앞에 있을 때만 보이고,
  위치 잠금을 풀면 앱이 앞에 있어도 보여 끌어 옮긴다. 단계 넘기기·자동 강조는 없다(화면만 읽는 앱이라 한계 — 사용자 12-18).
  보이기 판정은 새 타이머 없이 최적화 화면의 0.25초 주기(tick)에서.
- '경매장 시세 보기'(누를 때만, 자동 반복 없음): 고른 코스의 가게 보상을 작업 스레드에서 넥슨 오픈 API로 조회 →
  pt당 골드(part_time_jobs.price_reward). 작업 스레드는 Qt를 건드리지 않고 큐로만 넘긴다(던전 입장 계산기와 같은 방식).
"""
from __future__ import annotations

import logging
import queue
import threading
import time
import urllib.error
import urllib.request

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QBoxLayout, QButtonGroup, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QRadioButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from .. import config
from .. import part_time_jobs as jobs
from ..market import auction
from .palette import color
from .widgets import NEXON_CREDIT, FeatureHeader, credit_label, hint_label

_log = logging.getLogger(__name__)

DESCRIPTION = "추천 코스를 골라 게임 위에 띄우고, 보고 시각에 맞춰 하나씩 따라가요."
NO_PRICE = "시세 없음"
FAILED = "조회 실패"
HINT_IDLE = "└ 코스 표에서 줄을 고르면 그 가게 보상을 모두 보여줘요. '경매장 시세 보기'를 누르면 pt당 골드를 채워요."
HINT_DONE = "└ 코스 표에서 줄을 고르면 그 가게 보상을 모두 보여줘요. 경매장 {stamp} 기준, 장난 매물은 거른 값."
HINT_BUSY = "└ 경매장 시세를 가져오는 중이에요…"
HINT_NO_KEY = "└ 넥슨 API 키가 없어 시세를 볼 수 없어요."
TITLE = "알바도우미"  # 탭·제목 이름(사용자 12-19 — 예전 '알바')
COURSE_COLUMNS = ("#", "NPC", "알바", "보고", "추천 보상", "pt당 골드")
SHOP_COLUMNS = ("보상", "개수", "포인트", "pt당 골드", "참고")
OVERLAY_WIDTH = 470  # 23회의 '(받기 14까지)'·'(책 2권↑ 13)'가 한 줄에 들어가게


def _api_fetch(key: str, deadline: float):
    """이름 → 매물 목록. 경매장에 없는 이름(400)은 NotListed."""
    def open_page(request, timeout):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("market request expired")
        return urllib.request.urlopen(request, timeout=min(timeout, remaining))

    def fetch(name):
        try:
            return auction.fetch_items_by_name(name, key, urlopen=open_page)
        except urllib.error.HTTPError as e:
            if e.code == 400:
                raise jobs.NotListed(name) from None
            raise
    return fetch


def _price_shops(shops, fetch, result, cancelled) -> None:
    """작업 스레드: 가게마다 보상 시세. 같은 이름은 한 번만 조회."""
    cache: dict[str, object] = {}

    def cached(name):
        if name not in cache:
            try:
                cache[name] = ("ok", fetch(name))
            except Exception as e:  # noqa: BLE001 — 예외도 기억해 같은 이름을 다시 부르지 않음
                cache[name] = ("err", e)
        kind, value = cache[name]
        if kind == "err":
            raise value
        return value

    out = {}
    try:
        for shop in shops:
            if cancelled.is_set():
                return
            out[shop] = [jobs.price_reward(r, cached) for r in jobs.shop_rewards(shop)]
    finally:
        result.put(out)


def _table(columns, *, selectable: bool) -> QTableWidget:
    """던전 입장 계산기와 같은 표 설정(줄 번호 숨김·편집 불가·줄 색 번갈아) + 줄 단위 선택."""
    t = QTableWidget(0, len(columns))
    t.verticalHeader().hide()
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection if selectable
                       else QAbstractItemView.SelectionMode.NoSelection)
    t.setHorizontalHeaderLabels(list(columns))
    t.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    t.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return t


def _cell(text: str, *, right: bool = False, muted: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    if right:
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    if muted:
        item.setForeground(QColor(color("muted")))
    return item


def _fit(table: QTableWidget, stretch: int) -> None:
    header = table.horizontalHeader()
    for c in range(table.columnCount()):
        header.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch if c == stretch
                                    else QHeaderView.ResizeMode.ResizeToContents)
    rows = sum(table.rowHeight(i) for i in range(table.rowCount()))
    table.setFixedHeight(header.sizeHint().height() + rows + 2 * table.frameWidth() + 2)


class PartTimeTab(QWidget):
    def __init__(self, watcher=None, parent=None, *, fetch_factory=None, now=time.time) -> None:
        super().__init__(parent)
        self._watcher = watcher
        self._fetch_factory = fetch_factory or _api_fetch   # (key, deadline) → fetch(name) — 테스트는 가짜
        self._now = now
        self._closed = False
        self._overlay = None
        self._prices: dict[str, list[jobs.Price]] = {}
        self._stamp: str | None = None
        self._hint = HINT_IDLE
        self._pending = None
        self._cancelled = threading.Event()
        self._poll = QTimer(self)
        self._poll.setInterval(100)
        self._poll.timeout.connect(self._receive)
        self._cfg = config.load_part_time_job()
        name = self._cfg["course"]
        self._course = jobs.COURSES.get(name) or jobs.COURSES[jobs.DEFAULT_COURSE]

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)
        root.addWidget(FeatureHeader(TITLE, DESCRIPTION))
        body = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        body.setSpacing(12)
        root.addLayout(body)
        self._body = body

        left = QVBoxLayout()
        left.setSpacing(8)
        self.group = QButtonGroup(self)
        self.radios: dict[str, QRadioButton] = {}
        for title, courses in jobs.COURSE_GROUPS:
            box = QGroupBox(title)
            bv = QVBoxLayout(box)
            bv.setSpacing(4)
            for course in courses:
                row = QHBoxLayout()
                radio = QRadioButton(course.name)
                radio.setChecked(course is self._course)
                radio.toggled.connect(lambda on, c=course: on and self._select_course(c))
                self.group.addButton(radio)
                self.radios[course.name] = radio
                detail = QLabel(course.detail)
                detail.setStyleSheet(f"color:{color('muted')};")
                row.addWidget(radio)
                row.addStretch()
                row.addWidget(detail)
                bv.addLayout(row)
            left.addWidget(box)
        left.addStretch()

        right = QVBoxLayout()
        right.setSpacing(6)
        top = QHBoxLayout()
        self.title = QLabel(self._course.name)
        self.title.setStyleSheet("font-weight:700;")
        top.addWidget(self.title)
        top.addStretch()
        self.price_btn = QPushButton("경매장 시세 보기")
        self.price_btn.clicked.connect(self.request_prices)
        top.addWidget(self.price_btn)
        from .settings_layout import lock_button, set_lock_text, style_toggle
        self.show_btn = style_toggle(QPushButton("게임 위에 띄우기"))
        self.show_btn.setChecked(self._cfg["overlay"]["show"])
        self.show_btn.toggled.connect(self._on_show)
        top.addWidget(self.show_btn)
        right.addLayout(top)

        # 띄웠을 때만: 글자 크기·위치 잠금(메모 오버레이와 같은 조작)
        self.overlay_row = QWidget()
        orow = QHBoxLayout(self.overlay_row)
        orow.setContentsMargins(0, 0, 0, 0)
        orow.addStretch()
        orow.addWidget(QLabel("글자 크기"))
        self.font_spin = QSpinBox()
        self.font_spin.setRange(8, 48)
        self.font_spin.setSuffix(" px")
        self.font_spin.setValue(self._cfg["overlay"]["fontSize"])
        self.font_spin.valueChanged.connect(self._on_font)
        orow.addWidget(self.font_spin)
        self.lock_btn = lock_button(self._cfg["overlay"]["locked"])
        self.lock_btn.setToolTip("잠그면 위치가 고정되고 클릭이 통과돼 게임을 가리지 않아요.\n"
                                 "풀면 테두리를 끌어 옮길 수 있어요.")
        self.lock_btn.toggled.connect(lambda on: (set_lock_text(self.lock_btn, on), self._on_lock(on)))
        orow.addWidget(self.lock_btn)
        self.overlay_row.setVisible(self.show_btn.isChecked())
        right.addWidget(self.overlay_row)

        self.course_table = _table(COURSE_COLUMNS, selectable=True)
        self.course_table.itemSelectionChanged.connect(self._show_shop)
        right.addWidget(self.course_table)
        self.shop_title = QLabel()
        self.shop_title.setStyleSheet("font-weight:700;")
        right.addWidget(self.shop_title)
        self.shop_table = _table(SHOP_COLUMNS, selectable=False)
        right.addWidget(self.shop_table)
        self.hint = hint_label(HINT_IDLE)
        right.addWidget(self.hint)
        right.addWidget(credit_label(NEXON_CREDIT))
        right.addStretch()
        body.addLayout(left, 9)
        body.addLayout(right, 12)
        self._left, self._right = left, right
        self._render_course()

    # ---- 코스 ----
    @property
    def course(self) -> jobs.Course:
        return self._course

    def fit_width(self, width: int) -> None:
        """두 칸(코스 목록 | 표)이 창 폭에 안 들어가면(큰 글꼴 등) 위아래로 접는다 — 가로 스크롤 없이(버프 탭 TrackerColumns와 같은 규칙)."""
        margins = self.layout().contentsMargins()
        need = (self._left.minimumSize().width() + self._right.minimumSize().width()
                + self._body.spacing() + margins.left() + margins.right())
        direction = QBoxLayout.Direction.TopToBottom if need > width else QBoxLayout.Direction.LeftToRight
        if direction != self._body.direction():
            self._body.setDirection(direction)

    def _select_course(self, course: jobs.Course) -> None:
        if course is self._course:
            return
        self._course = course
        try:
            config.save_part_time_job(course=course.name)
        except OSError:
            _log.warning("알바 코스 저장 실패", exc_info=True)
        self.title.setText(course.name)
        self._render_course()
        if self._overlay is not None:
            self._overlay.set_markdown(jobs.overlay_markdown(course))

    def _top(self, shop: str):
        prices = self._prices.get(shop)
        return jobs.rank(prices)[0] if prices else None

    def _render_course(self) -> None:
        t = self.course_table
        t.blockSignals(True)
        t.setRowCount(len(self._course.steps))
        for r, step in enumerate(self._course.steps):
            top = self._top(jobs.SHOP_OF_JOB[step.job.job])
            if top is None:
                best, gold, muted = "", "", False
            elif top.per_point is None:
                best, gold, muted = (FAILED if top.failed else NO_PRICE), "", True
            else:
                best, gold, muted = top.label, f"{top.per_point:,}", False
            for c, (text, right, gray) in enumerate((
                    (str(r + 1), True, False), (step.job.npc, False, False), (step.job.job, False, False),
                    (f"{step.job.report:02d}", True, False), (best, False, muted), (gold, True, False))):
                t.setItem(r, c, _cell(text, right=right, muted=gray))
        _fit(t, 4)
        t.blockSignals(False)
        row = t.currentRow()
        t.selectRow(row if 0 <= row < t.rowCount() else 0)
        self._show_shop()

    def _show_shop(self) -> None:
        rows = self.course_table.selectionModel().selectedRows() if self.course_table.selectionModel() else []
        if not rows:
            return
        step = self._course.steps[rows[0].row()]
        shop = jobs.SHOP_OF_JOB[step.job.job]
        self.shop_title.setText(f"{shop}({step.job.npc}) 보상 — pt당 골드 높은 순")
        prices = jobs.rank(self._prices[shop]) if shop in self._prices else None
        rewards = [p.reward for p in prices] if prices else jobs.shop_rewards(shop)
        t = self.shop_table
        t.setRowCount(len(rewards))
        for r, reward in enumerate(rewards):
            price = prices[r] if prices else None
            name = price.name if price else (reward.names[0] if reward.names else reward.label)
            if price is None:
                gold, gray, note = "", False, ""
            elif price.per_point is None:
                gold, gray, note = (FAILED if price.failed else NO_PRICE), True, ""
            else:
                gold, gray, note = f"{price.per_point:,}", False, price.note
            for c, (text, right, muted) in enumerate((
                    (name, False, False), (str(reward.count), True, False), (str(reward.points), True, False),
                    (gold, True, gray), (note, False, False))):
                t.setItem(r, c, _cell(text, right=right, muted=muted))
        _fit(t, 4)

    # ---- 경매장 시세 ----
    def request_prices(self) -> None:
        if self._pending is not None or self._closed:
            return
        key = config.get_nexon_api_key()
        if not key:
            self._set_hint(HINT_NO_KEY)
            return
        shops = jobs.course_shops(self._course)
        fetch = self._fetch_factory(key, time.monotonic() + 120)
        self._pending = queue.Queue(maxsize=1)
        self.price_btn.setEnabled(False)
        self._set_hint(HINT_BUSY)
        threading.Thread(target=_price_shops, args=(shops, fetch, self._pending, self._cancelled),
                         daemon=True).start()
        self._poll.start()

    def _receive(self) -> None:
        if self._pending is None:
            return
        try:
            got = self._pending.get_nowait()
        except queue.Empty:
            return
        self._pending = None
        self._poll.stop()
        if self._closed:
            return
        self.price_btn.setEnabled(True)
        self._prices.update(got)
        self._stamp = time.strftime("%H:%M", time.localtime(self._now()))
        self._set_hint(HINT_DONE.format(stamp=self._stamp))
        self._render_course()

    def _set_hint(self, text: str) -> None:
        self._hint = text
        self.hint.setText(text)

    # ---- 게임 위 표시 ----
    def _save_overlay(self, **data) -> None:
        self._cfg["overlay"].update(data)
        try:
            config.save_part_time_job(overlay=data)
        except OSError:
            _log.warning("알바 게임 위 표시 저장 실패", exc_info=True)

    def _on_show(self, on: bool) -> None:
        self.overlay_row.setVisible(on)
        self._save_overlay(show=bool(on))
        self.tick()

    def _on_font(self, px: int) -> None:
        self._save_overlay(fontSize=int(px))
        if self._overlay is not None:
            self._overlay.set_font_size(px)

    def _on_lock(self, locked: bool) -> None:
        self._save_overlay(locked=bool(locked))
        if self._overlay is not None:
            self._overlay.set_locked(locked)
        self.tick()

    def _ensure_overlay(self):
        if self._overlay is None:
            from .memo_overlay import MemoOverlay
            ov = self._cfg["overlay"]
            overlay = MemoOverlay(font_size=ov["fontSize"])
            pos = ov["pos"]
            if pos:
                overlay.setGeometry(pos["x"], pos["y"], pos["w"], 200)
            else:
                overlay.resize(OVERLAY_WIDTH, 200)
                from PySide6.QtGui import QGuiApplication
                screen = QGuiApplication.primaryScreen()
                if screen is not None:
                    g = screen.availableGeometry()
                    overlay.move(g.x() + 40, g.y() + int(g.height() * 0.2))
            overlay.set_markdown(jobs.overlay_markdown(self._course))
            overlay.set_locked(ov["locked"])
            overlay.moved.connect(lambda: self._save_overlay(
                pos={"x": overlay.x(), "y": overlay.y(), "w": overlay.width()}))
            self._overlay = overlay
        return self._overlay

    @staticmethod
    def _safe(fn) -> bool:
        try:
            return bool(fn())
        except Exception:  # noqa: BLE001
            return False

    def tick(self) -> None:
        """게임이 앞이면 보임, 위치 잠금을 풀었으면 앱이 앞일 때도(옮기기). '띄우기' 켬일 때만."""
        ov = self._cfg["overlay"]
        game = self._watcher is not None and self._safe(self._watcher.is_game_active)
        own = self._watcher is not None and self._safe(self._watcher.is_self_active)
        from . import screen_edit
        visible = not self._closed and (
            (ov["show"] and (game or (own and not ov["locked"])))
            or screen_edit.sample(ov["locked"]))  # 화면 편집 견본 — '띄우기'를 꺼 둬도 자리 미리 잡기(QA 반려 12-19)
        if not visible:
            if self._overlay is not None and self._overlay.isVisible():
                self._overlay.hide()
            return
        overlay = self._ensure_overlay()
        if not overlay.isVisible():
            overlay.show()

    def shutdown(self) -> None:
        self._closed = True
        self._cancelled.set()
        self._poll.stop()
        if self._overlay is not None:
            self._overlay.close()
