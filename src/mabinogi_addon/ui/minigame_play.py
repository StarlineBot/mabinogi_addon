"""미니게임 게임 위 창(docs/minigame-spec.md 5·6·8절) — 규칙 카드 → 연습 → 풀기 → 완료. 세 게임이 이 한 벌을 같이 쓰고 판만 바뀐다.

여는 길은 `MinigamePlay.open(게임, 난이도)` 하나(탭 버튼도 이것을 부른다). 창이 닫히면 `finished(게임, 다 풀었는지)`를 알린다 —
나중에 동행 캐릭터 퀘스트에서 그대로 부르려고 탭에 묶지 않았다(명세 12절).

흐름: open → 처음이면 규칙, 아니면 판 만들기(작업 스레드, Qt를 건드리지 않고 큐로만 넘김) → 풀기 → 완료.
동행의 부탁(`open_request`, 15-2절)으로 열면 짧은 판 하나만: 풀던 판 저장을 읽지도 덮지도 않고(창 안에만 둠), ✕ 옆에 건너뛰기.
시간은 창이 보이고 푸는 중일 때만 흐른다(PlayWindow.ticked). 누를 때마다·5초마다·숨을 때·닫을 때 저장.
"""
from __future__ import annotations

import copy
import logging
import queue
import random
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from ..minigame import fence, number_fill, seats
from ..minigame.common import EASY, LEVELS, NORMAL, SHORT, Cancelled, clock, josa
from ..minigame.games import GAMES, practice_total
from ..minigame.store import Store
from .companion_joy import CompanionJoy
from .minigame_boards import BoardView, Look, draw_face, ring_color
from .palette import color
from .play_window import PlayWindow

_log = logging.getLogger(__name__)
WIDTH, HEIGHT, SIDE = 820, 580, 270
UNDO_MAX = 300
SAVE_EVERY = 5.0
HOW = {"num": "칸을 누르고 숫자를 눌러요.", "fen": "왼쪽 클릭은 선, 오른쪽 클릭은 ×예요.",
       "sea": "칸을 누를 때마다 × → 동행 → 빈칸으로 바뀌어요."}


def _qss() -> str:
    """게임 위 창은 앱 테마와 관계없이 어둡다(홈과 같은 방식 — palette의 다크 값)."""
    mint, on_mint, soft, muted = (color(n, True) for n in ("accent", "on-accent", "accent-soft", "muted"))
    return f"""
#playPanel {{ background:#1b1e24; border:1px solid #3a414d; border-radius:12px; }}
#playPanel QLabel {{ color:#e8ebf0; font-size:13px; background:transparent; }}
#playPanel QLabel[role="title"] {{ font-size:17px; font-weight:700; }}
#playPanel QLabel[role="head"] {{ font-size:15px; font-weight:700; }}
#playPanel QLabel[role="muted"] {{ color:{muted}; font-size:12px; }}
#playPanel QLabel[role="name"] {{ font-size:11px; }}
#playPanel QLabel[role="say"] {{ background:#232831; border-radius:8px; padding:9px 11px; font-size:13px; }}
#playPanel QLabel[role="dots"] {{ color:{soft}; letter-spacing:2px; }}
#playPanel QFrame[role="card"] {{ background:#232831; border-radius:8px; }}
#playPanel QPushButton {{ color:#e8ebf0; background:#2b313b; border:1px solid #434b58; border-radius:6px;
    padding:0 10px; min-height:32px; font-size:13px; }}
#playPanel QPushButton:hover:enabled {{ border-color:#6a7484; }}
#playPanel QPushButton:disabled {{ color:#6b7482; background:#232831; border-color:#323843; }}
#playPanel QPushButton[role="go"]:enabled {{ background:{mint}; border-color:{mint}; color:{on_mint}; font-weight:700; }}
#playPanel QPushButton[on="true"] {{ border-color:{mint}; color:{soft}; }}
#playPanel QPushButton[role="pad"] {{ font-size:18px; min-height:38px; padding:0; }}
#playPanel QPushButton[role="slim"] {{ min-height:28px; }}
#playPanel QPushButton[role="close"] {{ border:none; background:transparent; font-size:17px; min-height:30px; }}
#playPanel QPushButton[role="close"]:hover {{ background:#2b313b; }}
#playPanel QCheckBox {{ color:#e8ebf0; font-size:12px; background:transparent; }}
"""


def _label(text="", role="", wrap=False) -> QLabel:
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        w.setProperty("role", role)
    w.setWordWrap(wrap)
    return w


def _button(text, slot, role="") -> QPushButton:
    b = QPushButton(text)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)   # 키보드는 게임에 그대로
    if role:
        b.setProperty("role", role)
    b.clicked.connect(lambda _=False: slot())
    return b


def _set_on(button, on: bool) -> None:
    if button.property("on") != bool(on):
        button.setProperty("on", bool(on))
        button.style().unpolish(button)
        button.style().polish(button)


def _row(*widgets, stretch=False) -> QWidget:
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)
    for w in widgets:
        lay.addWidget(w, 1 if stretch else 0)
    if not stretch:
        lay.addStretch(1)
    return box


class _Faces(QWidget):
    """이 판의 동행 얼굴 — 앉은 동행은 또렷하게, 아직이면 흐리게."""

    def __init__(self) -> None:
        super().__init__()
        self._board = self._state = None

    def show_board(self, board, state) -> None:
        self._board, self._state = board, state
        self.setFixedHeight(66 * ((len(board["w"]) + 3) // 4))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._board is None:
            return
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        found = {int(self._board["R"][i]) for i in seats.seated(self._state)}
        font = p.font()
        font.setPixelSize(11)
        w = self.width() / 4
        for k, who in enumerate(self._board["w"]):
            name, x, y = seats.NAMES[int(who)], k % 4 * w, k // 4 * 66
            p.setOpacity(1 if k in found else .35)
            draw_face(p, QRectF(x + w / 2 - 22, y + 2, 44, 44), name, ring_color(name), 2)
            p.setFont(font)
            p.setPen(QColor("#e8ebf0"))
            p.drawText(QRectF(x, y + 48, w, 16), Qt.AlignmentFlag.AlignCenter, name)


class _RuleCard(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setProperty("role", "card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(6)
        self.view = BoardView()
        self.view.setFixedSize(200, 200)
        self.title, self.text = _label(role="head"), _label(wrap=True)
        lay.addWidget(self.view, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(6)
        lay.addWidget(self.title)
        lay.addWidget(self.text)
        lay.addStretch(1)


def rule_page(key: str) -> tuple:
    """(머리글, [(판, 상태, 표시, 제목, 설명)×3], 아래 한 줄) — 문구는 체험판 그대로."""
    game = GAMES[key]
    b = game.practice
    if key == "num":
        units = number_fill.units(b["n"], b["bh"], b["bw"])

        def shown(k):
            cells = units[k][1]
            g = "".join(b["s"][i] if i in cells else "0" for i in range(36))
            board = {**b, "g": g}
            return board, number_fill.init(board), Look(zone=set(cells))
        return ("빈칸에 1부터 6까지 숫자를 채워요. 지킬 것은 세 가지예요.",
                [(*shown(1), "가로줄", "한 줄에 같은 숫자가 두 번 나오면 안 돼요."),
                 (*shown(8), "세로줄", "위아래 한 줄도 마찬가지예요."),
                 (*shown(15), "굵은 상자", "굵은 선 안의 여섯 칸도 모두 달라야 해요.")],
                "9×9 판은 1부터 9까지, 상자는 3×3 칸이에요.")
    if key == "fen":
        mid = fence.shape(3).cell[4]

        def small(clue, inside, lines, mark, zone=()):
            board = {"n": 3, "c": clue, "s": inside}
            state = fence.init(board)
            for i in lines:
                state["e"][i] = mark
            return board, state, Look(zone=set(zone))
        ring = "110111011"
        around = [i for i, v in enumerate(fence.answer({"n": 3, "s": ring})) if v == fence.LINE]
        return ("점과 점 사이를 이어 울타리 하나를 만들어요.",
                [(*small("....3....", "000010000", mid[:3], fence.LINE, [4]), "숫자는 선의 개수", "3이면 그 칸 둘레 네 곳 중 세 곳에 선이 있어요."),
                 (*small(".........", ring, around, fence.LINE), "울타리는 하나", "끊기거나 갈라지지 않고 한 바퀴로 이어져요."),
                 (*small("....0....", "000000000", mid, fence.CROSS, [4]), "없는 곳은 ×", "선이 없는 곳에 ×를 적어 두면 편해요.")],
                "숫자가 없는 칸은 선이 몇 개든 괜찮아요.")
    full = seats.init(b)
    for r, c in enumerate(b["p"]):
        full["x"][r * 4 + int(c)] = seats.SEAT
    gray = {"n": 4, "gray": 1, "R": "0" * 16, "p": "1111", "w": "1"}

    def around_seat(cells):
        state = seats.init(gray)
        state["x"][5] = seats.SEAT
        for i in cells:
            state["x"][i] = seats.CROSS
        return gray, state, Look()
    return ("색 구역마다 그 색의 동행이 한 명씩 있어요. 먼저 4명으로 알아볼게요.",
            [(b, full, Look(), "구역마다 한 명", "같은 색 안에는 한 명만 앉아요."),
             (*around_seat([4, 6, 7, 1, 9, 13]), "한 줄에 한 명", "가로줄과 세로줄에도 한 명씩만 앉아요."),
             (*around_seat([0, 1, 2, 4, 6, 8, 9, 10]), "붙어 앉지 않아요", "대각선까지, 바로 옆 여덟 칸은 비어 있어요.")],
            "이 세 가지를 모두 지키는 자리는 한 가지뿐이에요.")


class PlayPanel(QFrame):
    """820×580 판. 무엇을 보일지는 MinigamePlay가 정하고, 여기는 위젯만 갖는다."""

    def __init__(self, play: "MinigamePlay") -> None:
        super().__init__()
        self.setObjectName("playPanel")
        self.setFixedSize(WIDTH, HEIGHT)
        pal = self.palette()   # 체크 표시 등 스타일이 그리는 부분도 어둡게
        for role, value in ((QPalette.ColorRole.Window, "#1b1e24"), (QPalette.ColorRole.Base, "#232831"),
                            (QPalette.ColorRole.Button, "#2b313b"), (QPalette.ColorRole.WindowText, "#e8ebf0"),
                            (QPalette.ColorRole.Text, "#e8ebf0"), (QPalette.ColorRole.ButtonText, "#e8ebf0")):
            pal.setColor(role, QColor(value))
        self.setPalette(pal)
        self.setStyleSheet(_qss())
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 10, 18, 16)
        root.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title, self.sub = _label(role="title"), _label(role="muted")
        self.close_btn = _button("✕", play.close, "close")
        self.close_btn.setFixedWidth(38)
        self.close_btn.setAccessibleName("닫기")
        head.addWidget(self.title)
        head.addWidget(self.sub)
        head.addStretch(1)
        self.request_skip = _button("건너뛰기", play.close, "slim")   # 동행의 부탁으로 열었을 때만
        self.request_skip.hide()
        head.addWidget(self.request_skip)
        head.addWidget(self.close_btn)
        root.addLayout(head)
        body = QWidget()
        self.pages = QStackedLayout(body)
        self.pages.setContentsMargins(0, 0, 0, 0)
        root.addWidget(body, 1)
        self.pages.addWidget(self._rule_page(play))
        self.pages.addWidget(self._board_page(play))
        self.waiting = _label("새 판을 만들고 있어요…", "head")
        self.waiting.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pages.addWidget(self.waiting)

    def _rule_page(self, play) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.rule_head, self.rule_foot = _label(role="head"), _label(role="muted")
        lay.addWidget(self.rule_head)
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.cards = [_RuleCard() for _ in range(3)]
        for c in self.cards:
            cards.addWidget(c, 1)
        lay.addLayout(cards)
        lay.addWidget(self.rule_foot)
        lay.addStretch(1)
        self.rule_skip = _button("연습 건너뛰기", play.skip)
        self.rule_go = _button("직접 해 보기", play.practice, "go")
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(self.rule_skip)
        foot.addWidget(self.rule_go)
        lay.addLayout(foot)
        return page

    def _board_page(self, play) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(22)
        self.view = BoardView()
        self.view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay.addWidget(self.view, 1)
        side = QWidget()
        side.setFixedWidth(SIDE)
        s = QVBoxLayout(side)
        s.setContentsMargins(0, 4, 0, 0)
        s.setSpacing(9)
        lay.addWidget(side)
        self.left, self.right = _label(role="head"), _label(role="head")
        self.dots = _label(role="dots")
        top = QHBoxLayout()
        top.addWidget(self.left)
        top.addStretch(1)
        top.addWidget(self.dots)
        top.addWidget(self.right)
        s.addLayout(top)
        self.stats, self.unlocked = _label(wrap=True), _label("이제 보통도 풀 수 있어요.", "muted")
        s.addWidget(self.stats)
        s.addWidget(self.unlocked)
        self.joy = CompanionJoy()
        self.joy.setFixedHeight(230)
        s.addWidget(self.joy)
        self.faces = _Faces()
        s.addWidget(self.faces)
        self.say = _label(role="say", wrap=True)
        self.say.setMinimumHeight(56)
        s.addWidget(self.say)
        self.pad = QWidget()
        grid = QGridLayout(self.pad)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.pad_buttons = []
        for k in range(1, 10):
            b = _button(str(k), lambda k=k: play.number(k), "pad")
            grid.addWidget(b, (k - 1) // 3, (k - 1) % 3)
            self.pad_buttons.append(b)
        s.addWidget(self.pad)
        self.memo_btn, self.erase_btn = _button("메모", play.toggle_memo), _button("지우기", lambda: play.number(0))
        self.edit_row = _row(self.memo_btn, self.erase_btn, stretch=True)
        s.addWidget(self.edit_row)
        self.undo_btn, self.hint_btn = _button("되돌리기", play.undo), _button("힌트", play.hint)
        self.wipe_btn = _button("모두 지우기", play.wipe)
        self.tool_row = _row(self.undo_btn, self.hint_btn, self.wipe_btn, stretch=True)
        s.addWidget(self.tool_row)
        self.auto = QCheckBox("앉을 수 없는 칸에 × 자동 표시")
        self.auto.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.auto.toggled.connect(play.set_auto)
        s.addWidget(self.auto)
        s.addStretch(1)
        self.how = _label(role="muted", wrap=True)
        s.addWidget(self.how)
        self.rule_btn, self.new_btn = _button("규칙", play.rule_again), _button("새 판", play.new_board)
        self.play_row = _row(self.rule_btn, self.new_btn)
        s.addWidget(self.play_row)
        self.back_btn, self.skip_btn = _button("규칙", play.show_rule), _button("건너뛰기", play.skip)
        self.next_btn = _button("다음", play.next_step, "go")
        self.practice_row = _row(self.back_btn, self.skip_btn, self.next_btn, stretch=True)
        s.addWidget(self.practice_row)
        self.up_btn, self.again_btn = _button("", play.next_level), _button("", play.new_board, "go")
        self.done_btn = _button("닫기", play.close, "go")   # 부탁은 한 판이면 끝
        self.clear_row = _row(self.up_btn, self.again_btn, self.done_btn, stretch=True)
        s.addWidget(self.clear_row)
        self.view.pressed.connect(play.press)
        self.view.dragged.connect(play.drag)
        self.view.drag_done.connect(play.save)
        return page


class MinigamePlay(QObject):
    finished = Signal(str, bool)   # 창이 닫힘 (게임, 이번에 한 판이라도 다 풀었는지)
    changed = Signal()             # 기록·풀던 판이 바뀜(탭 다시 그리기)

    def __init__(self, *, front=None, game_area=None, home_area=None, store: Store | None = None, parent=None,
                 clock_fn=time.monotonic, seed=None) -> None:
        super().__init__(parent)
        self._front = front or (lambda: (False, True))
        self._game_area, self._home_area = game_area or (lambda: None), home_area or (lambda: None)
        self.store = store or Store()
        self._clock, self._rng_seed = clock_fn, seed
        self.window: PlayWindow | None = None
        self.panel: PlayPanel | None = None
        self.view = ""       # "" 닫힘 · rule · practice · loading · play · clear
        self.game = None
        self.level = EASY
        self._after: int | None = EASY   # 규칙·연습이 끝나면 시작할 난이도(None = 풀던 판으로)
        self._solved = False
        self.requested = False         # 동행의 부탁으로 열었는지
        self._kept: dict | None = None  # 부탁 판 — 저장하지 않고 여기만(규칙을 보고 돌아올 때)
        self.board = self.state = self.shown = None
        self.time = 0.0
        self._undo: list = []
        self._selected, self._memo, self._step, self._total = -1, False, 1, 1
        self._message = ""
        self._last_tick = None
        self._saved_at = 0.0
        self._jobs = queue.Queue()
        self._cancel = threading.Event()
        self._poll = QTimer(self)
        self._poll.setInterval(30)
        self._poll.timeout.connect(self._receive)

    # ---- 여닫기 ------------------------------------------------------------------------------------
    def open(self, key: str, level: int | None = None) -> None:
        """게임 위에 띄운다. level이 None이면 풀던 판(없으면 쉬움). 처음인 게임은 규칙·연습부터."""
        self._begin(key)
        if not self.store.known(key):
            self._after = level if level is not None else (None if self.store.saved(key) else EASY)
            self.show_rule()
        elif level is None:
            self._resume()
        else:
            self._start(level)

    def open_rule(self, key: str) -> None:
        """규칙 · 연습 다시 하기 — 끝나면 풀던 판으로(없으면 쉬움)."""
        self._begin(key)
        self._after = None
        self.show_rule()

    def open_request(self, key: str, cover) -> None:
        """동행의 부탁 — 짧은 판(처음인 게임은 규칙·연습부터). cover = 게임 창이 없을 때 덮을 모니터."""
        self._begin(key, cover)
        if self.store.known(key):
            self._start(SHORT)
        else:
            self._after = SHORT
            self.show_rule()

    def _begin(self, key: str, cover=None) -> None:
        if self.requested:
            self.close()   # 부탁 판을 두고 다른 판을 엶 — 그 부탁은 거기서 끝
        self._stop_job()
        if self.view:
            self.save()
        if self.window is None:
            self.panel = PlayPanel(self)
            self.window = PlayWindow(self.panel, front=self._front, game_area=self._game_area, home_area=self._home_area)
            self.window.ticked.connect(self._tick)
        self.game, self._solved, self.view = GAMES[key], False, "rule"
        self.requested, self._kept, self.window.cover = cover is not None, None, cover
        self.panel.request_skip.setVisible(self.requested)
        self.panel.skip_btn.setText("연습 넘기기" if self.requested else "건너뛰기")   # 위의 건너뛰기(부탁)와 헷갈리지 않게
        self._last_tick = None
        self.panel.auto.blockSignals(True)
        self.panel.auto.setChecked(self.store.auto)
        self.panel.auto.blockSignals(False)
        self.window.open()

    def close(self) -> None:
        if not self.view:
            return
        self._stop_job()
        self.save()
        self.view, key, solved = "", self.game.key, self._solved
        self.board = self.state = self.shown = self._kept = None
        self.requested, self.window.cover = False, None
        self.window.dismiss()
        self.panel.joy.clear()
        self.finished.emit(key, solved)
        self.changed.emit()

    def shutdown(self) -> None:
        """앱 종료 — 풀던 판 저장, 창 없앰."""
        self.close()
        if self.window is not None:
            self.window.close()
            self.window.deleteLater()
            self.window = self.panel = None

    # ---- 시간 ---------------------------------------------------------------------------------------
    def _tick(self, visible: bool) -> None:
        now = self._clock()
        before, self._last_tick = self._last_tick, now if visible else None
        if self.view != "play":
            return
        if not visible:
            if before is not None:   # 막 숨음(앱을 끄지 않아도 남게)
                self.save()
            return
        if before is not None:
            self.time += max(0.0, min(2.0, now - before))   # PC가 잠들었다 깨어난 시간은 안 셈
        self.panel.right.setText(clock(self.time))
        if now - self._saved_at >= SAVE_EVERY:
            self.save()

    def save(self) -> None:
        if self.view == "play" and self.board is not None:
            self._saved_at = self._clock()
            if self.requested:
                self._kept = {"level": self.level, "board": self.board, "state": self.state, "time": self.time}
            else:
                self.store.save(self.game.key, self.level, self.board, self.state, self.time)

    # ---- 규칙·연습 -------------------------------------------------------------------------------------
    def show_rule(self) -> None:
        self.view, self.shown = "rule", None
        p = self.panel
        p.title.setText(self.game.name)
        p.sub.setText("규칙")
        head, cards, foot = rule_page(self.game.key)
        p.rule_head.setText(head)
        p.rule_foot.setText(foot)
        for card, (board, state, look, title, text) in zip(p.cards, cards):
            card.view.show_board(self.game.key, board, state, look)
            card.title.setText(title)
            card.text.setText(text)
        p.pages.setCurrentIndex(0)

    def rule_again(self) -> None:
        """푸는 중에 규칙 보기 — 끝나면 그 판으로."""
        self.save()
        self._after = None
        self.show_rule()

    def practice(self) -> None:
        self.view, self.board = "practice", self.game.practice
        self.state = self.game.rules.init(self.board)
        self._step, self._total, self._undo, self._message = 1, practice_total(self.game), [], ""
        self._ask()

    def _ask(self) -> None:
        self.shown = self.game.rules.hint(self.board, self.state)
        self._selected = self.shown.cells[0] if self.game.key == "num" else -1
        self._message = ""
        self._draw()

    def step_done(self) -> bool:
        h, key = self.shown, self.game.key
        if key == "num":
            return all(self.state["v"][i] == h.value for i in h.cells)
        if key == "fen":
            return all(self.state["e"][i] == (fence.LINE if h.action == "line" else fence.CROSS) for i in h.cells)
        return all(self.state["x"][i] == (seats.SEAT if h.action == "seat" else seats.CROSS) for i in h.cells)

    def next_step(self) -> None:
        if self._step >= self._total:
            self.skip()
            return
        self._step += 1
        self._ask()

    def skip(self) -> None:
        self.store.set_known(self.game.key)
        if self._after is None:
            self._resume()
        else:
            self._start(SHORT if self.requested else max(EASY, self._after))   # 연습 다음은 쉬움부터(명세 6절), 부탁은 짧은 판

    # ---- 풀기 -----------------------------------------------------------------------------------------
    def _resume(self) -> None:
        saved = self._kept if self.requested else self.store.saved(self.game.key)
        if saved is None:
            self._start(SHORT if self.requested else EASY)
            return
        self._enter(saved["level"], saved["board"], saved["state"], saved["time"])

    def _start(self, level: int) -> None:
        """새 판 — 만드는 일은 작업 스레드에서. 만들어질 때까지 풀던 판 저장은 그대로 둔다."""
        if level == NORMAL and not self.store.opened(self.game.key):
            level = EASY
        self._stop_job()
        self.save()
        self.view, self.level, self.shown = "loading", level, None
        self.panel.title.setText(self.game.name)
        self.panel.sub.setText("")
        self.panel.pages.setCurrentIndex(2)
        cancel, jobs, rules = self._cancel, self._jobs, self.game.rules
        rng = random.Random(self._rng_seed)

        def work():
            try:
                jobs.put((cancel, rules.make(level, rng, cancel.is_set)))
            except Cancelled:
                pass
            except Exception:  # noqa: BLE001
                _log.exception("미니게임 판 만들기 실패")
                jobs.put((cancel, None))

        threading.Thread(target=work, name="minigame-make", daemon=True).start()
        self._poll.start()

    def _stop_job(self) -> None:
        self._cancel.set()
        self._cancel = threading.Event()
        self._poll.stop()

    def _receive(self) -> None:
        try:
            token, board = self._jobs.get_nowait()
        except queue.Empty:
            return
        if token is not self._cancel or self.view != "loading":
            return   # 그사이 닫았거나 다른 판을 시작함
        self._poll.stop()
        if board is None:
            self.close()
            return
        self._enter(self.level, board, self.game.rules.init(board), 0.0)

    def _enter(self, level, board, state, seconds) -> None:
        self.view, self.level, self.board, self.state, self.time = "play", level, board, state, seconds
        self._undo, self.shown, self._selected, self._memo = [], None, -1, False
        self.save()
        self._draw()

    def new_board(self) -> None:
        self._start(self.level)

    def next_level(self) -> None:
        self._start(self.level + 1)

    def set_auto(self, on: bool) -> None:
        self.store.set_auto(on)
        if self.view == "play":
            self.shown = None
            self._draw()

    def toggle_memo(self) -> None:
        self._memo = not self._memo
        self._draw()

    def _push(self) -> None:
        self._undo.append(copy.deepcopy(self.state))
        del self._undo[:-UNDO_MAX]

    def undo(self) -> None:
        if self.view == "play" and self._undo:
            self.state, self.shown = self._undo.pop(), None
            self.save()
            self._draw()

    def wipe(self) -> None:
        if self.view != "play":
            return
        fresh = self.game.rules.init(self.board)
        if fresh != self.state:
            self._push()
        self.state, self.shown = fresh, None
        self.save()
        self._draw()

    def hint(self) -> None:
        """처음 누르면 이유 한 줄과 점선, 한 번 더 누르면 채운다."""
        if self.view != "play":
            return
        if self.shown is None:
            self.shown = self.game.rules.hint(self.board, self.state, self.store.auto)
            self._selected = -1
            self._draw()
            return
        self._push()
        self.game.rules.apply(self.board, self.state, self.shown)
        self._after_move()

    def _after_move(self) -> None:
        self._message = ""
        if self.view == "practice":
            self._draw()
            return
        self.shown = None
        if self.game.rules.done(self.board, self.state):
            self._clear()
            return
        self.save()
        self._draw()

    def _clear(self) -> None:
        self._solved = True
        record, opened = self.store.finish(self.game.key, self.level, self.time, keep_save=self.requested)
        self.view, self._selected = "clear", -1
        self.panel.stats.setText(f"{LEVELS[self.level]} · 걸린 시간 {clock(self.time)}" + ("\n가장 빠른 기록이에요." if record else ""))
        self.panel.unlocked.setVisible(opened)
        try:
            self.panel.joy.load()
        except Exception:  # noqa: BLE001 — 그림이 없어도 완료 화면은 뜸
            _log.warning("동행 그림 읽기 실패", exc_info=True)
            self.panel.joy.clear()
        self._draw()
        self.changed.emit()

    # ---- 누르기 ---------------------------------------------------------------------------------------
    def press(self, i: int, right: bool) -> None:
        practising = self.view == "practice"
        if self.view not in ("practice", "play") or practising and self.step_done():
            return
        if practising and i not in self.shown.cells:
            self._tell("점선으로 표시한 곳을 눌러 주세요.")
            return
        key = self.game.key
        if key == "num":
            if not practising:
                self.shown = None
            self._selected = i
            self._draw()
            return
        if key == "fen":
            mark = fence.CROSS if right else fence.LINE
            want = fence.LINE if practising and self.shown.action == "line" else fence.CROSS
            if practising and mark != want:
                self._tell("여기는 왼쪽 클릭으로 선을 그어요." if want == fence.LINE else "여기는 오른쪽 클릭으로 ×를 적어요.")
                return
            self._push()
            self.state["e"][i] = 0 if self.state["e"][i] == mark else mark
        else:
            self._push()
            seats.press(self.board, self.state, i, right, practising or self.store.auto)
        self._after_move()

    def drag(self, cells: list, first: bool) -> None:
        """자리 찾기: 누른 채 끌면 지나간 빈칸에 ×(되돌리기 한 번에 한 번의 끌기)."""
        if self.view != "play" or self.game.key != "sea":
            return
        empty = [i for i in cells if not self.state["x"][i]]
        if first:
            self._drag_pushed = False
        if not empty:
            return
        if not self._drag_pushed:
            self._push()
            self._drag_pushed = True
        for i in empty:
            self.state["x"][i] = seats.CROSS
        self.shown = None
        self._draw()

    def number(self, k: int) -> None:
        i = self._selected
        if i < 0 or self.game.key != "num" or self.board["g"][i] != "0":
            return
        if self.view == "practice":
            if self.step_done():
                return
            if k != self.shown.value:
                if k:
                    self._tell(f"{josa(k, '은', '는')} 이미 다른 칸에 있어요. 다시 찾아보세요.")
                return
        elif self.view != "play":
            return
        self._push()
        if number_fill.put(self.board, self.state, i, k, self._memo and self.view == "play"):
            self._after_move()
        else:
            self._undo.pop()

    def _tell(self, text: str) -> None:
        self._message = text
        self._draw()

    # ---- 그리기 ---------------------------------------------------------------------------------------
    def _draw(self) -> None:
        p, key, board, state, h = self.panel, self.game.key, self.board, self.state, self.shown
        practising, clear = self.view == "practice", self.view == "clear"
        done = practising and self.step_done()
        look = Look(selected=self._selected, auto=self.store.auto or practising)
        if h is not None and not done:
            look.zone, look.cells, look.dots = set(h.zone), set(h.cells), set(h.dots)
            look.fade, look.wrong = key == "sea", h.action == "clear"
        elif key == "num" and self._selected >= 0:
            look.zone = set(number_fill.peers(board)[self._selected])
        p.title.setText(self.game.name)
        p.sub.setText("연습" if practising else "완료" if clear else "")
        p.view.show_board(key, board, state, look, live=not clear)
        playing = self.view == "play"
        p.left.setText(f"연습 {self._step} / {self._total}" if practising else "다 풀었어요!" if clear
                       else f"{LEVELS[self.level]} · {board['n']}×{board['n']}")
        p.right.setVisible(playing)
        p.right.setText(clock(self.time))
        p.dots.setVisible(practising)
        p.dots.setText("●" * self._step + "○" * (self._total - self._step))
        p.stats.setVisible(clear)
        if not clear:
            p.unlocked.setVisible(False)
        p.joy.setVisible(clear)
        p.faces.setVisible(key == "sea" and not clear)
        if key == "sea":
            p.faces.show_board(board, state)
        p.say.setVisible(practising or playing and h is not None)
        if practising:
            p.say.setText("잘했어요! 다음으로 넘어가 볼게요." if done else h.text + (f"\n\n{self._message}" if self._message else ""))
        elif h is not None:
            p.say.setText(h.text)
        p.pad.setVisible(key == "num" and not clear)
        for k, b in enumerate(p.pad_buttons, 1):
            b.setVisible(k <= board["n"])
        p.edit_row.setVisible(key == "num" and playing)
        _set_on(p.memo_btn, self._memo)
        p.tool_row.setVisible(playing)
        p.undo_btn.setEnabled(bool(self._undo))
        p.hint_btn.setText("힌트" if h is None else "지워 주기" if h.action == "clear" else "대신 채우기")
        _set_on(p.hint_btn, h is not None)
        p.auto.setVisible(key == "sea" and playing)
        p.how.setVisible(not clear)
        p.how.setText(HOW[key] + ("" if practising else (" 누른 채 끌면 ×가 이어져요." if key == "sea" else "") + ("\n언제든 건너뛰어도 괜찮아요." if self.requested else "\n닫아도 풀던 판은 남아요.")))
        p.play_row.setVisible(playing)
        p.practice_row.setVisible(practising)
        p.next_btn.setText("연습 끝" if self._step == self._total else "다음")
        p.next_btn.setEnabled(done)
        p.clear_row.setVisible(clear)
        up = self.level + 1
        p.up_btn.setVisible(clear and not self.requested and (up == EASY or up == NORMAL and self.store.opened(key)))
        if up <= NORMAL:
            p.up_btn.setText(f"{LEVELS[up]} 풀기")
        p.again_btn.setVisible(not self.requested)
        p.done_btn.setVisible(self.requested)
        p.request_skip.setVisible(self.requested and not clear)
        p.again_btn.setText(f"{LEVELS[self.level]} 한 판 더")
        p.pages.setCurrentIndex(1)


__all__ = ["MinigamePlay", "PlayPanel", "SHORT", "EASY", "NORMAL", "rule_page"]
