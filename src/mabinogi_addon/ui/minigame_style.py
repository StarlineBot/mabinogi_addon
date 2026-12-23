"""미니게임 게임 위 창의 공용 모양 — 판 크기·어두운 색·글자·버튼(퍼즐 `minigame_play`와 가벼운 게임 `minigame_light`가 같이 씀)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from .palette import color

WIDTH, HEIGHT = 820, 580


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


def label(text="", role="", wrap=False) -> QLabel:
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        w.setProperty("role", role)
    w.setWordWrap(wrap)
    return w


def button(text, slot, role="") -> QPushButton:
    b = QPushButton(text)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)   # 키보드는 게임에 그대로
    if role:
        b.setProperty("role", role)
    b.clicked.connect(lambda _=False: slot())
    return b


def dress(panel: QWidget) -> None:
    """놀이 판 크기·이름·색 — 체크 표시 등 스타일이 그리는 부분도 어둡게."""
    panel.setObjectName("playPanel")
    panel.setFixedSize(WIDTH, HEIGHT)
    pal = panel.palette()
    for role, value in ((QPalette.ColorRole.Window, "#1b1e24"), (QPalette.ColorRole.Base, "#232831"),
                        (QPalette.ColorRole.Button, "#2b313b"), (QPalette.ColorRole.WindowText, "#e8ebf0"),
                        (QPalette.ColorRole.Text, "#e8ebf0"), (QPalette.ColorRole.ButtonText, "#e8ebf0")):
        pal.setColor(role, QColor(value))
    panel.setPalette(pal)
    panel.setStyleSheet(_qss())
