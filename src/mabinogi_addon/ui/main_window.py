"""메인 창 (기획서 5.1).

탭(버프 / 디버프 / 설정) + 오른쪽 위 실행 상태 표시.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QPoint, QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QSystemTrayIcon,
    QTabBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .palette import color, subtab_underline
from .palette import custom as palette_custom, on_frame
from .. import autofind_regions, config, paths
from ..capture import Region, create_live_source
from ..catalog import DEFAULT_HIDDEN_BUFFS, DETECT_ALWAYS_BUFFS, available_catalog, available_debuff_catalog, build_templates
from ..system.window_watcher import create_window_watcher
from ..tracker.debuff_engine import DebuffEngine
from ..tracker.engine import BuffEngine
from .bead_split_tab import BeadSplitTab
from .boss_tab import BossTab
from .buff_controller import BuffController
from .buff_tab import ANCHOR_ID, BuffTab
from .custom_overlay_tab import CustomOverlayTab
from .debuff_tab import DebuffTab
from .distribution_tab import DistributionTab
from .exchange_tab import ExchangeTab
from .dungeon_cost_tab import DungeonCostTab
from .memo_overlay import MemoOverlay
from .memo_tab import MemoTab
from .notifier import SoundNotifier, default_sound_map, second_sound_map
from .overlay import BuffOverlay
from .party_tab import PartyTab
from .settings_tab import SettingsTab
from .skillbar_tab import SkillbarTab
from .stat_bars_tab import StatBarsTab
from .dorcha_tab import DorchaTab
from .resource_tab import ResourceTab
from .tuarim_tab import TuarimTab

# 번들 경로 사용(exe=_MEIPASS/assets). __file__ 기준은 frozen에서 어긋난다.
LOGO_PATH = paths.resource_dir() / "logo.png"
CHANNEL_TAB_TITLE = "서버별 채널 상태"  # 0.42.0: 옛 이름 하프 채널 연결
CHANNEL_STARTUP_DELAY_MS = 1000  # 창이 뜬 뒤 채널 상태 첫 측정까지 — 하프 채널 8절 3항: 4→1초(시작 화면 직후 순간은 피함)
_log = logging.getLogger("mabinogi_addon.close")
_cap_log = logging.getLogger("mabinogi_addon.capture")  # 라이브 캡처 시작 진단
_up_log = logging.getLogger("mabinogi_addon.updater")  # 업데이트 확인 진단(계기·스로틀·결과)
_notes_log = logging.getLogger("mabinogi_addon.notes")  # 업데이트 노트 표시 진단


def app_icon() -> QIcon:
    """앱 로고 아이콘(창·작업표시줄)."""
    return QIcon(str(LOGO_PATH))


class _VScroll(QScrollArea):
    """세로 스크롤 영역: 가로는 뷰포트 폭에 맞추되, 세로는 내용의 '자연 높이'를 지킨다.

    그냥 setWidgetResizable(True)만 쓰면, 내용이 뷰포트보다 크면 눌리고(압축) 작으면
    늘어나(확대) 버튼 등이 찌그러진다. 내용 위젯의 최소 높이를 '현재 폭에서 실제로
    필요한 높이'로 고정해, 넘칠 때 '압축' 대신 '스크롤'이 생기게 한다.

    높이는 폭과 무관한 sizeHint().height() 대신 heightForWidth(현재 폭)로 구한다.
    sizeHint는 워드랩 라벨을 좁은 기본 폭 기준으로 과대 계산해, 실제 내용이 끝난
    뒤에도 빈 공간만큼 스크롤이 더 내려가는 문제가 있었다(예: 설정 탭 ~150px).
    """

    def _fit_content(self):
        inner = self.widget()
        if inner is not None:
            w = self.viewport().width()
            if hasattr(inner, "fit_width"):
                inner.fit_width(w)
            lay = inner.layout()
            h = lay.heightForWidth(w) if lay is not None and lay.hasHeightForWidth() else -1
            if h <= 0:
                h = inner.sizeHint().height()
            inner.setMinimumHeight(h)

    def resizeEvent(self, event) -> None:
        self._fit_content()
        super().resizeEvent(event)

    def eventFilter(self, watched, event):
        if (watched is self.widget() and event.type() == QEvent.Type.LayoutRequest
                and hasattr(watched, "fit_width")):
            self._fit_content()
        return super().eventFilter(watched, event)


def _scrolled(widget: QWidget) -> QScrollArea:
    """위젯을 세로 스크롤 영역으로 감싼다(창 높이 고정 시 내용 잘림·찌그러짐 방지)."""
    area = _VScroll()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    # 줄바꿈 후 모든 탭이 창 폭에 들어오므로 가로 스크롤은 끈다(미세 잔차로 생기는
    # 얇은 가로 스크롤바 방지 — 세로만 스크롤).
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(widget)
    return area


TAB_WIDTH, TAB_WIDTH_NARROW = 96, 86   # 1단 탭 최소 폭 — 8개(미니게임이 있을 때, 제작자)면 좁혀 기본 창 790px에 화살표 없이 다 보이게


def _tab_qss(dark: bool, width: int = TAB_WIDTH) -> str:
    """상위 탭 스타일. 선택=민트(양쪽 공통), 호버는 테마별."""
    custom = palette_custom()
    if custom is not None:
        return _custom_tab_qss(custom, width)
    pane = "#2a2f3a" if dark else "#d5d7dd"
    hover = "#cfd3da" if dark else "#1f2124"
    return (
        f"QTabWidget::pane {{ border: none; border-top: 1px solid {pane}; }}"
        "QTabBar { qproperty-drawBase: 0; }"
        f"QTabBar::tab {{ background: transparent; color: {color('muted', dark)}; padding: 9px 4px;"
        f" min-width: {width}px; border: none; border-bottom: 2px solid transparent;"
        " font-size: 13px; }"
        f"QTabBar::tab:hover {{ color: {hover}; }}"
        f"QTabBar::tab:selected {{ color: {color('accent', dark)}; font-weight: 800;"
        f" border-bottom: 2px solid {color('accent', dark)}; }}"
    )


def _custom_tab_qss(custom: dict, width: int = TAB_WIDTH) -> str:
    """테마 개인화의 1단 탭(테마 개인화 명세 5절): 탭 줄은 틀(고른 색 그대로) 위, 아래 페이지(pane)는 내용 칸."""
    # 1단 탭(#mainTabs)과 그 바로 아래 탭 줄에만 걸리게 좁힌다 — 틀 칠하기와 함께 중앙 위젯 한 곳에 두어
    # 미리보기 1회에 화면 전체 다시 꾸미기(polish)가 한 번만 일어나게(QA: 두 번이면 약 400ms).
    frame = custom["on_frame"]
    bar = "QTabWidget#mainTabs > QTabBar"
    return (
        f"QTabWidget#mainTabs::pane {{ border: none; border-top: 1px solid {custom['roles']['mid']};"
        f" background: {custom['roles']['window']}; }}"
        f"{bar} {{ qproperty-drawBase: 0; background: transparent; }}"
        f"{bar}::tab {{ background: transparent; color: {frame['muted']}; padding: 9px 4px;"
        f" min-width: {width}px; border: none; border-bottom: 2px solid transparent;"
        " font-size: 13px; }"
        f"{bar}::tab:hover {{ color: {custom['frame_text']}; }}"
        f"{bar}::tab:selected {{ color: {frame['accent']}; font-weight: 800;"
        f" border-bottom: 2px solid {frame['accent']}; }}"
    )


def _set_qss(widget, qss: str) -> None:
    """같은 스타일이면 다시 넣지 않는다(넣을 때마다 아래 위젯 전체를 다시 꾸미므로)."""
    if widget.styleSheet() != qss:
        widget.setStyleSheet(qss)


class _CombatTabBar(QTabBar):
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(QPen(self.palette().mid().color(), 1))
        for index in (3, 5):
            rect = self.tabRect(index)
            painter.drawLine(rect.left() + 1, rect.top() + 9, rect.left() + 1, rect.bottom() - 9)
        painter.end()


def _subtab_qss(dark: bool, scope: str = "") -> str:
    """2단(기능 탭: 전투 보조·편의기능·최적화의 하위 탭). 선택 = 연한 민트(명세 14.1 A안), 안 된 탭은 회색."""
    return _level_qss(dark, color("accent-soft", dark), subtab_underline(dark), scope)


def _tertiary_qss(dark: bool) -> str:
    """3단(보스 패턴의 '체력별 패턴'/'1분 헤일로'): 지금 회색 그대로 — 2단 스타일을 물려받지 않게 따로 지정."""
    sel = "#cfd3da" if dark else "#1f2124"  # 다크=은은한 회색(흰색 아님), 라이트=어두움
    underline = "#5a6270" if dark else "#b2b5bc"
    return _level_qss(dark, sel, underline)


def _level_qss(dark: bool, sel: str, underline: str, scope: str = "") -> str:
    """scope('QTabWidget#이름'): 그 탭에만 걸리게 좁힌 규칙(개인화 때 중앙 위젯 스타일 한 곳에 모을 때)."""
    pane = "#2a2f3a" if dark else "#d5d7dd"
    hover = "#cfd3da" if dark else "#1f2124"
    bar = f"{scope} > QTabBar" if scope else "QTabBar"
    return (
        f"{scope or 'QTabWidget'}::pane {{ border: none; border-top: 1px solid {pane}; }}"
        f"{bar} {{ qproperty-drawBase: 0; }}"
        f"{bar}::tab {{ background: transparent; color: {color('muted', dark)}; padding: 6px 14px;"
        " min-width: 0px; border: none; border-bottom: 2px solid transparent;"
        " font-size: 12px; }"
        f"{bar}::tab:hover {{ color: {hover}; }}"
        f"{bar}::tab:selected {{ color: {sel}; font-weight: 700;"
        f" border-bottom: 2px solid {underline}; }}"
    )


# 2단 탭(개인화 색을 따라 바뀌는 것). 개인화 중에는 이 규칙을 중앙 위젯 스타일로 옮긴다.
_SUBTABS = ("trackerTabs", "convenienceTabs", "optimizationTabs", "minigameTabs")


def _custom_subtab_qss(dark: bool) -> str:
    qss = "".join(_subtab_qss(dark, f"QTabWidget#{name}") for name in _SUBTABS)
    return qss + "QTabWidget#trackerTabs > QTabBar::tab { padding:6px 9px; }"



def _game_window_size():
    """연결한 게임 창 크기(물리 픽셀) — 첫 사용 1단계 '<창 이름> (<해상도>)'."""
    from ..system.window_capture import registered_game_target
    target = registered_game_target()
    return None if target is None else (target[4], target[5])


def _feature_region(key: str):
    """기능이 쓸 영역 — 자동 찾기 v2가 켜져 있으면 이번 실행에서 찾은 자리, 아니면 저장 영역(autofind_regions)."""
    from .. import autofind_regions
    saved = {"buff": lambda: config.load_capture_region("buffTracker"),
             "debuff": lambda: config.load_capture_region("debuffTracker"),
             "boss": config.load_boss_bar_region}[key]()
    return autofind_regions.region_for(key, saved)

DEBUFF_TIME_SHOT_LIMIT = 20  # 실행당 저장 상한
_debuff_time_shots = [0]


def save_debuff_time_suspect(bid: str, game: str, region, box, folder=None) -> "Path | None":
    """디버프 '한눈에 보기'에서 초 카운트다운 중 'NM'이 읽힌 순간(작업 스레드) — 아이콘·아래 띠와 디버프 영역 전체를 PNG로, app.log 한 줄.
    제작자 수집 폴더(user_data/debuff_time_shots), 실행당 DEBUFF_TIME_SHOT_LIMIT장까지."""
    import logging
    import re
    from datetime import datetime

    from .. import image_io, paths
    if _debuff_time_shots[0] >= DEBUFF_TIME_SHOT_LIMIT or region is None or getattr(region, "size", 0) == 0:
        return None
    _debuff_time_shots[0] += 1
    folder = Path(folder) if folder is not None else paths.user_data_dir() / "debuff_time_shots"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    name = re.sub(r"[^\w가-힣()]+", "_", bid)
    base = folder / f"{stamp}_{_debuff_time_shots[0]:02d}_{name}_{game}"  # 같은 밀리초에도 덮어쓰지 않게 번호
    if box is not None:
        x, y, w, h = box
        crop = region[max(0, y - 2):y + h + 16, max(0, x - 20):x + w + 20]
        image_io.imwrite(Path(f"{base}_icon.png"), crop)
    image_io.imwrite(Path(f"{base}_region.png"), region)
    logging.getLogger(__name__).info("디버프 시간 초→분 의심 판독 저장: %s '%s' 자리 %s → %s", bid, game, box, base.name)
    return base


def _debuff_cooldown_ids() -> list[str]:
    """쿨다운 추적을 켠 디버프(docs/collapse-cooldown-spec.md 12-17)."""
    from .debuff_cooldown import enabled_ids
    return enabled_ids()


class MainWindow(QMainWindow):
    # 백그라운드 스레드(업데이트 확인/다운로드)에서 UI 스레드로 안전하게 넘기는 신호.
    _update_found = Signal(dict)  # 새 버전 발견 → 배너 표시
    _update_progress = Signal(int)  # 다운로드 진행률(0~100)
    _update_result = Signal(bool, str)  # (성공?, 메시지) 교체 끝

    def __init__(self) -> None:
        super().__init__()
        from ..version import display_version
        from .widgets import install_wheel_guard

        install_wheel_guard()  # 앱 시작에서 이미 걸었으면 그대로(테스트·다른 진입도 같은 동작)

        self.setWindowTitle(f"{config.APP_NAME}  {display_version()}")
        self.setWindowIcon(app_icon())
        # 고정 크기(크기 변경 비활성). 내용이 넘치면 각 탭이 스크롤로 처리한다.
        # (resize 가능 상태로 두면 가장자리에 리사이즈 커서만 뜨고 실제론 안 줄던 혼란.)
        # 고정 크기(크기 변경 비활성). 안내문 줄바꿈 후 탭 최대 폭이 ≈700이라 790이면
        # 가로 스크롤 없이 모두 들어온다. 높이 800이면 뷰포트가 ≈724px라 버프(≈493)·
        # 파티(≈612)·커스텀(≈718)이 스크롤 없이 들어오고, 길이가 압도적인 설정 탭
        # (≈1265)만 세로 스크롤로 본다(_VScroll이 눌림 방지).
        self.setFixedSize(790, 800)
        # 진단(0.34.0): Windows 종료 신호(WM_QUERYENDSESSION → Qt commitDataRequest)를 받은 시각을 app.log에 남긴다.
        app = QApplication.instance()
        if app is not None and hasattr(app, "commitDataRequest"):
            app.commitDataRequest.connect(lambda *_: _log.info("Windows 종료 신호 받음"))
        from ..setup_state import initialize_new_user
        initialize_new_user()
        config.migrate_default_buff_names()
        config.migrate_default_debuff_icons()  # 0.24.0: 같은 이름 사용자 아이콘 → 새 기본(원본 16px)
        config.migrate_new_default_debuff_icons()  # 0.30.0: 와이어웹 기본 추가 — 같은 이름 사용자 아이콘 한 번 치움
        self._restore_window_pos()  # 저장된 창 위치 복원(없으면 화면 중앙)

        # 포그라운드 감지(맥=항상 활성). 저장된 게임 실행파일로 판정(없으면 제목 폴백).
        self._watcher = create_window_watcher(game_exe=config.load_game_exe())
        # 게임 위 오버레이 공용 관리 부품(docs/overlay-host-spec.md) — 앞 창·일시정지·게임 모니터를 한곳에서 읽는다
        from .overlay_host import host as overlay_host
        overlay_host().configure(front=lambda: (self._watcher.is_game_active(), self._watcher.is_self_active()),
                                 paused=lambda: getattr(self, "_paused", False), screen=self._game_screen)
        # 게임 종료·재시작(프로세스 기준) 감지 → 내부 시계 추적기 전부 초기화(2026-10-25 사용자 결정 A)
        from ..tracker.game_session import GameSession
        self._game_session = GameSession()
        self._game_probe = None
        self._restoring = False  # 복원 중엔 상태 저장 안 함
        # 부팅(생성~복원 완료) 구간엔 저장을 전부 막는다. 이 사이에 위젯 구성·레이아웃에서
        # 파생된 신호(예: 에디터 textChanged)가 _save_memo를 불러, '기본 해제 상태'로
        # 저장된 잠금을 덮어쓰던 버그 방지. start() 끝에서 해제.
        self._booting = True
        # 설정 가져오기/초기화 후: 이 세션의 (가져오기 전) 낡은 오버레이·메모 상태가
        # 종료 시 방금 가져온 설정을 덮어쓰지 않도록 저장을 막는다. 다음 실행에서 반영.
        self._config_pending_restart = False
        self._relaunch_on_exit = False  # 적용 뒤 다시 켜기: 종료 정리 끝에 자기 자신 실행
        self._closing = False
        self._started = False
        self._status_timer = None
        self._force_quit = False  # 트레이 '종료'로 진짜 종료할 때만 True
        self._paused = False  # 오버레이 일시정지(사냥 안 할 때 잠깐 끄기) — 세션 한정
        self._tray = self._build_tray()

        # 최초 1회: 기본 음성알림 있는 버프에 '사라짐 경고' 기본 켜짐(기존 사용자 이관).
        config.seed_warn_gone_defaults(set(default_sound_map()))

        self.buff_tab = BuffTab()
        self.debuff_tab = DebuffTab()
        self.party_tab = PartyTab()
        self.party_tab.activate_requested.connect(self._focus_party_tab)
        self.memo_tab = MemoTab()
        self.tuarim_tab = TuarimTab(self._watcher)
        self.boss_tab = BossTab(self._watcher)  # 베타(디스코드 로그인 게이팅)
        # 보스 HP바 영역은 디버프 3차와 공유 — 보스 탭에서 바꾸면 디버프 추적도 재시작.
        self.boss_tab.bar_region_changed.connect(self._on_boss_bar_region_changed)
        # 보스 탭 자동 찾기가 디버프 영역도 지정 → 디버프 추적 재시작 + 디버프 탭 표시 갱신.
        self.boss_tab.debuff_region_changed.connect(self._on_boss_debuff_region_changed)
        self.custom_overlay_tab = CustomOverlayTab(self._watcher)
        self.stat_bars_tab = StatBarsTab(self._watcher)
        self.boss_tab.bar_region_changed.connect(self.stat_bars_tab.refresh_boss_region)
        self.debuff_tab.bar_region_changed.connect(self.stat_bars_tab.refresh_boss_region)
        self.dorcha_tab = DorchaTab(self._watcher)
        self.resource_tab = ResourceTab(self.dorcha_tab, self.tuarim_tab)
        # 체력바 저체력 알림은 '보스전 중'일 때만 울린다 — 보스 탭의 보스바 존재 신호를 연결.
        self.stat_bars_tab.set_boss_presence_source(self.boss_tab.is_boss_present)
        # 반대로, 저체력 경고가 하나라도 켜져 있을 때만 보스 탭이 존재 판정을 돌리게 연결.
        # 블랙박스 '전투 녹화'가 켜져 있을 때도 존재 판정이 필요하다(명세 12.2).
        self.boss_tab.set_presence_consumer(
            lambda: self.stat_bars_tab.has_active_alert()
            or bool(getattr(getattr(self, "blackbox_tools", None), "wants_boss_presence", lambda: False)())
            or self._debuff_gate_wants_presence()
            or getattr(self, "_blocked", None) is not None and self._blocked.confirmed is not None  # 막힘 카드: 보스전 중엔 안 띄움
            or bool(getattr(getattr(self, "_debuff_engine", None), "wants_presence", False))  # 디버프 '사라짐 경고'(12-23)
            or self.buff_tab.party_alert.wants_boss_presence()  # 파티원 빠짐 알림: 보스바 보일 때만(12-17)
            or self.debuff_tab.cooldown.wants_boss_presence()  # 쿨다운 알림: 체력바 안 보인 동안은 빈틈 아님(12-17)
            or bool(getattr(getattr(self, "character_tools", None), "wants_boss_presence", lambda: False)()))
        # 이름 없는 보스도 '전투 끝·새 보스'를 HP로 알아보게(12-23) — 존재 확인에서 이미 읽는 값을 받기만 한다
        self.boss_tab.set_bar_hp_consumer(lambda: self.debuff_tab.cooldown.wants_boss_presence()
                                          or self.buff_tab.party_alert.wants_boss_presence())
        # 투아림 100%면 파티 전원 쿨타임 초기화 → 붕괴 쿨다운을 바로 '가능'으로(사용자 12-18). 쿨다운 알림 중엔 투아림도 읽는다.
        self.tuarim_tab._reset_requested = self.debuff_tab.cooldown.wants_tuarim
        self.tuarim_tab.full_reached.connect(self.debuff_tab.cooldown.tuarim_full)
        self.skillbar_tab = SkillbarTab(self._watcher)
        self.settings_tab = SettingsTab(self._watcher)
        from .optimization_controller import OptimizationController
        self.optimization_tools = OptimizationController(self)
        self.settings_tab.theme_changed.connect(self.optimization_tools.apply_theme)
        self.settings_tab.login_changed.connect(self.optimization_tools.refresh_access)
        self.settings_tab.config_imported.connect(self._on_config_imported)
        self.settings_tab.restart_requested.connect(self._restart_app)
        # 계정(서버 경유 로그인 + 설정 동기화, 계정 관리 명세 3.2·3.3) — 네트워크는 작업 스레드, 비로그인은 통신 0회
        from ..version import __version__
        from .account_controller import AccountController
        self._account = AccountController(self, app_version=__version__)
        self._account.ask.connect(self._on_account_ask)
        self._account.applied.connect(self._on_account_applied)
        self._account.logged_out.connect(lambda: self.settings_tab.login_changed.emit())
        self.settings_tab.attach_account(self._account)
        QTimer.singleShot(5000, self._account.start)  # 트레이로 시작해 창이 안 떠도(첫 표시 때 이미 시작했으면 아무것도 안 함)
        self.settings_tab.voice_pack_changed.connect(self._on_voice_pack_changed)
        # 캐릭터(docs/character-pet-spec.md): 알림 목소리 고르기를 옮겨 온 탭 + 화면 펫. 알파는 제작자 전용(11-24) —
        # 캐릭터 베타(11-24): 모든 사용자 — 호감도 바·조절은 제작자만(_refresh_character_access)
        from .character_controller import CharacterController
        from .character_tab import CharacterTab
        self.character_tab = CharacterTab()
        self.character_tools = CharacterController(self._watcher, self)
        # 게임 중 보스가 없으면 돌아다니기(기획 12-02): 보스 탭 존재 신호 — 영역 없음이면 None(예전처럼 구석).
        # 전투 보조 정지(Space·단축키·화면 편집) 중엔 False = 보스 없을 때처럼 돌아다님(사용자 결정 12-21 — 정지하면 구석으로 가던 버그)
        self.character_tools.set_boss_source(
            lambda: None if not self.boss_tab.has_region() else False if self._paused
            else self.boss_tab.is_boss_present() if self.boss_tab.presence_known() else None)
        self.character_tools.set_boss_life_source(self._boss_life)
        self.character_tab.voice_pack_changed.connect(self._on_voice_pack_changed)
        self.character_tab.alert_voice_changed.connect(self._on_voice_pack_changed)   # 알림 소리만 다시(12-20)
        self.character_tab.voice_pack_changed.connect(self.character_tools.voice_changed)
        self.character_tab.voice_pack_changed.connect(self.settings_tab.sync_voice_choice)
        self.settings_tab.voice_pack_changed.connect(self.character_tools.voice_changed)
        self.settings_tab.voice_pack_changed.connect(self.character_tab.refresh)
        self.character_tab.pet_toggled.connect(lambda _on: self.character_tools.sync_window())
        self.character_tab.affinity_edited.connect(self.character_tools.reload_affinity)
        self.character_tab.outfit_changed.connect(self.character_tools.outfit_changed)
        self.character_tab.motion_requested.connect(self.character_tools.preview_motion)
        self.character_tools.affinity_changed.connect(self.character_tab.refresh)
        self.character_tab.quest_handler = self.character_tools.card_quest   # 카드 ! ? → 펫 퀘스트(기획 12-03 8절)
        self.character_tab.memory_handler = self.character_tools.card_memory   # 카드 메뉴 추억 → 펫(8-2절)
        self.character_tab.companion_check = self.character_tools.companion
        self.settings_tab.replay_tour.connect(self._replay_tour)
        self.settings_tab.theme_changed.connect(self._apply_tab_styles)
        # Keep the full editor width: one combat tab row, without a sidebar.
        self._tracker_tabs = QTabWidget()
        self._tracker_tabs.setObjectName("trackerTabs")
        self._tracker_tabs.setTabBar(_CombatTabBar())
        self._combat_pages = {}
        for key, title, panel in (
            ("buff", "버프", self.buff_tab), ("debuff", "디버프", self.debuff_tab),
            ("boss", "보스 패턴 알림", self.boss_tab),
            ("stat_bars", "체력바", self.stat_bars_tab), ("dorcha", "도르카·투아림", self.resource_tab),
            ("custom", "커스텀 오버레이", self.custom_overlay_tab),
            ("skillbar", "단축바", self.skillbar_tab), ("memo", "메모", self.memo_tab),
        ):
            scroll = _scrolled(panel)
            self._combat_pages[key] = scroll
            self._tracker_tabs.addTab(scroll, title)

        # Legacy setup requests keep addressing the same page, not a second tab.
        self._combat_pages["tuarim"] = self._combat_pages["dorcha"]

        self.distribution_tab = DistributionTab()
        self.exchange_tab = ExchangeTab()
        self.bead_split_tab = BeadSplitTab()
        self.dungeon_cost_tab = DungeonCostTab()
        # 0.37.0(사용자 결정 안 A): 편의기능 2단 한 줄 — 탭 이름 = 화면 제목, 계산기 단계(3단) 없음.
        from .sketch_tab import SketchTab
        self.sketch_tab = SketchTab()
        self._sketch_scroll = _scrolled(self.sketch_tab)
        self._convenience_tabs = QTabWidget()
        self._convenience_tabs.setObjectName("convenienceTabs")
        # 제작 재료 계산기(docs/craft-material-calculator-spec.md, 0.50.0 모든 사용자): 환전비율·던전 입장 사이(사용자 결정 11-15)
        from .craft_tab import CraftTab
        self.craft_tab = CraftTab()
        # 음악 버프 계산기(docs/music-buff-calculator-spec.md, 0.52.0 모든 사용자): 계산기 줄 끝(던전 입장 다음)
        from .music_buff_tab import MusicBuffTab
        self.music_buff_tab = MusicBuffTab()
        # 요리 계산기(docs/cooking-spec.md, 사용자 확정 11-19): 계산기 줄 끝
        from .cooking_tab import CookingTab
        self.cooking_tab = CookingTab(self._watcher)
        self.cooking_tab.cooking_opened.connect(self.character_tools.cooking)   # 요리창 열림 → 동행 한마디(기획 12-03 7절)
        # 0.52.0(사용자 요청 11-16 '계산기 3단으로'): 편의기능 2단 = 계산기 · 그림대화 만들기 · 알람, 계산기 6종은 3단(회색 탭)
        self._calculator_tabs = QTabWidget()
        self._calculator_tabs.setObjectName("calculatorTabs")
        for page, title in ((self.distribution_tab, "분배 계산기"), (self.bead_split_tab, "구슬 분배 계산기"),
                            (self.exchange_tab, "환전비율 계산기"), (self.craft_tab, "제작 재료 계산기"),
                            (self.dungeon_cost_tab, "던전 입장 계산기"), (self.music_buff_tab, "음악 버프 계산기"),
                            (self.cooking_tab, "요리")):
            self._calculator_tabs.addTab(_scrolled(page), title)
        self._convenience_tabs.addTab(self._calculator_tabs, "계산기")
        self._convenience_tabs.addTab(self._sketch_scroll, "그림대화 만들기")
        # 알람(alarm-spec, 0.48.0): PC 시계 기준. 판정은 최적화 화면의 0.25초 주기에서(아래 tick_hooks)
        from .alarm_tab import AlarmTab
        self.alarm_tab = AlarmTab(self._watcher)
        self._alarm_scroll = _scrolled(self.alarm_tab)
        self._convenience_tabs.addTab(self._alarm_scroll, "알람")
        # 알바도우미(docs/part-time-job-helper-spec.md 12-18, 12-19 모두 공개): 알람 앞 — 알람이 늘 마지막(사용자 12-19)
        from .part_time_tab import PartTimeTab, TITLE as PART_TIME_TITLE
        self.part_time_tab = PartTimeTab(self._watcher)
        self._part_time_scroll = _scrolled(self.part_time_tab)
        self._convenience_tabs.insertTab(self._convenience_tabs.indexOf(self._alarm_scroll), self._part_time_scroll,
                                         PART_TIME_TITLE)
        # 마우스 커서 표시(마우스 커서 명세): 0.37.0부터 최적화 2단 세 번째(`최적화 · FPS 측정 · 마우스 커서`), 모두에게 공개.
        # 오버레이(CursorFx)는 창과 함께 살며 최적화 시작·종료와 무관하게 켜는 즉시 동작한다.
        from .cursor_overlay import CursorFx
        from .cursor_tab import CursorTab
        self.cursor_fx = CursorFx(self._watcher, self)
        self.cursor_tab = CursorTab(self.cursor_fx)
        self._cursor_scroll = _scrolled(self.cursor_tab)
        self.optimization_tools.panel.tabs.addTab(self._cursor_scroll, "마우스 커서")
        # 서버별 채널 상태(docs/harp-channel-tcp-spec.md): 최적화 2단 네 번째, 0.42.0부터 모두에게 공개.
        from .harp_tab import HarpChannelTab
        self.harp_tab = HarpChannelTab()
        # 앱 CPU 절감 1단계: 기능별 처리 시간을 1분마다 app.log에 한 줄(측정만, perf_meter)
        from .. import perf_meter
        self._perf_reporter = perf_meter.Reporter(self)
        self._perf_reporter.start()
        # 문의 일원화: 비정상 종료로 남은 문의 임시 폴더 중 24시간 넘은 것만 지운다(수동 수집 폴더는 건드리지 않음)
        try:
            from .. import inquiry_session
            inquiry_session.cleanup_stale()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).warning("문의 임시 폴더 정리 실패", exc_info=True)
        self._harp_scroll = _scrolled(self.harp_tab)
        self._refresh_harp_access()
        self._autofind_v2 = None
        self._setup_autofind_v2()

        tabs = QTabWidget()
        tabs.setObjectName("mainTabs")
        self._tabs = tabs  # 온보딩 투어에서 탭 전환에 사용
        tabs.addTab(self._tracker_tabs, "전투 보조")
        self._party_scroll = _scrolled(self.party_tab)  # 토스트 클릭 시 이 탭으로 전환
        tabs.addTab(self._party_scroll, "파티 모집")
        tabs.addTab(self._convenience_tabs, "편의기능")
        # 탭 순서 … · 최적화 · 블랙박스 · 캐릭터 · 설정(명세 3절 1번) — 최적화·블랙박스는 _tail_anchor() 앞에 끼운다.
        # 캐릭터 탭은 설정 바로 앞에(_refresh_character_access)
        self._character_scroll = _scrolled(self.character_tab)
        self._settings_scroll = _scrolled(self.settings_tab)
        tabs.addTab(self._settings_scroll, "설정")
        self.optimization_tools.refresh_access()
        self.optimization_tools.apply_theme()
        self.optimization_tools.tick_hooks.append(self.alarm_tab.tick)
        from ..blocked import BlockedWatch
        self._blocked = BlockedWatch()  # 켜 둔 버프가 막혔나(명세 4부)
        self._failing_since: dict[str, float] = {}  # 잡담 콕 집어 묻기(17.7): 켜 둔 기능이 못 찾음·못 읽음이 된 시각
        self._failing_sampled = 0.0
        self.optimization_tools.tick_hooks.append(self._sample_failing)
        from .blackbox_controller import BlackboxController
        self.blackbox_tools = BlackboxController(self)
        self.settings_tab.login_changed.connect(self.blackbox_tools.refresh_access)
        self.settings_tab.login_changed.connect(self._refresh_character_access)
        self.minigame_tab = self.minigame = self.minigame_request = None   # 제작자만(_refresh_minigame_access)
        self._refresh_character_access()
        self._apply_tab_styles()  # 테마에 맞는 탭 색 적용(테마 변경 시 재적용)

        # 중앙: 상단 업데이트 배너(기본 숨김) + 탭
        central = QWidget()
        cv = QVBoxLayout(central)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        self._update_banner = self._build_update_banner()
        self._pending_update: dict | None = None  # 확인된 새 버전 정보
        self._update_found.connect(self._on_update_found)
        cv.addWidget(self._update_banner)
        cv.addWidget(self._build_status_bar())  # 탭 위 최상단: 재생/일시정지 + 상태
        self.settings_tab.login_changed.connect(self._refresh_screen_edit_access)  # 화면 편집: 로그인 바뀌면 버튼·메뉴·목록 다시(지금은 모두 공개)
        self._refresh_screen_edit_access()
        # 오버레이 정지 단축키(사용자 결정 12-21): 게임 화면에서 앱 안 Space와 같은 정지/다시 시작
        from .pause_hotkey_control import PauseHotkeyControl
        self.pause_hotkey = PauseHotkeyControl(config.load_pause_hotkey(), self._on_pause_hotkey, parent=self)
        self._pause_notice = None
        self.settings_tab.pause_hotkey_changed.connect(self.pause_hotkey.set_hotkey)
        # 첫 사용 안내 v3(docs/first-use-v3-spec.md 2절): 1 시작 · 2 쓸 기능 켜기 · 3 준비 끝 — 영역 지정 단계 없음
        from .first_use import FirstUseGuide
        from ..system.window_watcher import list_windows
        self.first_use = FirstUseGuide(state_fn=self._first_use_state, windows_fn=list_windows, game_fn=config.load_game_exe,
                                       size_fn=_game_window_size)
        self._pages = QStackedWidget()
        self._pages.addWidget(tabs)
        self._pages.addWidget(self.first_use)
        cv.addWidget(self._pages)
        self.first_use.feature_toggled.connect(self._home_switch)  # 홈 스위치와 같은 값·같은 경로
        self.first_use.game_connected.connect(self._first_use_game)
        self.first_use.later.connect(lambda: self._finish_first_use("later"))
        self.first_use.finished.connect(lambda: self._finish_first_use("done"))
        self.settings_tab.reopen_setup.connect(self._open_guide)
        self.settings_tab.reopen_guide.connect(self._open_guide)
        self.settings_tab.login_changed.connect(self.dorcha_tab.login_refresh)
        self.settings_tab.login_changed.connect(self.boss_tab.halo_capture.login_refresh)
        cooldown = self.debuff_tab.cooldown  # 디버프 트래커 안 쿨다운 알림
        # 버프 트래커 '수호의 축복'도 같은 쿨다운 알림(12-19) — 같은 목록·경고 창 하나
        cooldown.attach_buff_tab(self.buff_tab)
        cooldown.tracking_needed.connect(self._start_debuff_tracking)
        cooldown.items_changed.connect(self._on_debuff_tracking_changed)
        self.settings_tab.login_changed.connect(self._refresh_harp_access)
        self.setCentralWidget(central)
        # 홈(탐색 구조 명세 12절): 상위 탭이 아니라 앱 창 전체(상태 줄·탭 포함)를 덮는 중앙 위젯의 자식.
        from .home_page import HomePage
        from .. import autofind_regions as _afr
        self.home_page = HomePage(central, extra_switches=self._HOME_V2_SWITCHES if _afr.active() else ())
        self.home_page.hide()
        central.installEventFilter(self)
        self.home_page.menu_requested.connect(self._hide_home)
        self.home_page.edit_requested.connect(self.start_screen_edit)
        self.home_page.open_feature.connect(self._home_open_feature)
        self.home_page.open_region.connect(self._home_open_region)
        self.home_page.open_combat_tab.connect(self._home_open_combat_tab)
        self.home_page.switch_toggled.connect(self._home_switch)
        self.home_page.combat_toggled.connect(lambda on: self._set_paused(not on))
        self.home_page.refind_requested.connect(self._home_refind)
        self.home_page.blocked_pressed.connect(lambda: self._blocked_action(self._blocked.reason))
        self.home_page.channel_refresh.connect(self._home_refresh_channels)
        self.harp_tab.summary_changed.connect(self._home_channel_changed)
        self._refresh_cursor_access()

        # 버프 오버레이
        self.buff_overlay = BuffOverlay()
        self.buff_controller: BuffController | None = None
        self._engine: BuffEngine | None = None
        self._notifier = SoundNotifier(default_sound_map())  # 1차
        self._notifier2 = SoundNotifier(second_sound_map())  # 2차(막차 경고)
        self._sound_ids: set[str] = set()  # 소리 알림 켠 버프(알림 때 재생)
        self.buff_tab.lock_toggled.connect(self._on_overlay_lock)
        self.buff_tab.tracking_changed.connect(self._on_tracking_changed)
        self.buff_tab.catalog_changed.connect(self._on_catalog_changed)

        # 디버프 오버레이
        self.debuff_overlay = BuffOverlay(placeholder_name="디버프")
        self.debuff_controller: BuffController | None = None
        self._debuff_engine = None
        self.debuff_tab.lock_toggled.connect(self._on_debuff_lock)
        self.debuff_tab.tracking_changed.connect(self._on_debuff_tracking_changed)
        self.debuff_tab.catalog_changed.connect(self._on_debuff_catalog_changed)
        self.debuff_tab.gate_mode_changed.connect(self._on_debuff_gate_mode)
        self.debuff_tab.display_mode_changed.connect(self._on_debuff_display_mode)
        # 디버프 탭에서 보스 HP바 영역을 바꾸면 보스패턴알림(메모리)도 즉시 반영(양방향 공유).
        self.debuff_tab.bar_region_changed.connect(self.boss_tab.reload_region)

        # 메모 오버레이: 위치·크기는 영역 지정, 고정=클릭통과. 게임 활성 시만 표시.
        memo = config.load_memo()
        self.memo_overlay = MemoOverlay(font_size=int(memo.get("fontSize", 16)))
        self.memo_overlay.set_markdown(str(memo.get("text", "")))
        self.memo_tab.lock_toggled.connect(self._on_memo_lock)
        self.memo_tab.region_changed.connect(self._on_memo_region_picked)
        self.memo_tab.use_changed.connect(self._set_memo_use)
        self.memo_tab.font_changed.connect(self._on_memo_font)
        self.memo_tab.text_changed.connect(self._on_memo_text)
        self._memo_locked = bool(memo.get("locked", False))
        from .. import setup_state
        self._memo_use = setup_state.memo_used(config._read_local_config())
        self._memo_region = config.load_capture_region("memoTracker")  # 표시 판단용(0.25초 판단이 설정 파일을 읽지 않게)
        self._register_memo_overlay()

        # 오버레이 배율(각 탭): 저장값 적용 + 변경 시 즉시 반영.
        buff_pct, debuff_pct = config.load_overlay_scales()
        self.buff_overlay.set_scale(buff_pct / 100)
        self.debuff_overlay.set_scale(debuff_pct / 100)
        self.buff_tab.scale_changed.connect(
            lambda pct: self.buff_overlay.set_scale(pct / 100)
        )
        self.debuff_tab.scale_changed.connect(
            lambda pct: self.debuff_overlay.set_scale(pct / 100)
        )
        # 불투명도(명세 15절): 저장값으로 시작, 바꾸면 즉시
        buff_opacity, debuff_opacity = config.load_overlay_opacities()
        self.buff_overlay.set_opacity(buff_opacity)
        self.debuff_overlay.set_opacity(debuff_opacity)
        self.buff_tab.opacity_changed.connect(self.buff_overlay.set_opacity)
        self.debuff_tab.opacity_changed.connect(self.debuff_overlay.set_opacity)
        self._register_buff_overlays()
        self._register_blocked_card()
        # 오버레이 창 보이기(0.32.0): 끄면 창만 숨김(추적·알림 계속).
        self.buff_tab.window_visible_changed.connect(lambda _on: self._refresh_buff_overlay("buff"))
        self.debuff_tab.window_visible_changed.connect(lambda _on: self._refresh_buff_overlay("debuff"))
        self._debuff_boss_only = config.load_debuff_boss_only()
        self.debuff_tab.boss_only_changed.connect(self._on_debuff_boss_only)

        self._feature_checks = {
            "tuarim": self.tuarim_tab.enable,
            "custom": self.custom_overlay_tab.enable,
        }
        for key, check in self._feature_checks.items():
            check.toggled.connect(lambda _value, key=key: self._feature_changed(key))
        from ..setup_state import needs_start_screen
        if needs_start_screen():
            # 실제 첫 표시에 노트를 먼저 처리하고 안내를 활성화한다.
            self._pages.setCurrentWidget(self.first_use)
        from .creator_dialogue import CreatorDialogue
        self.creator_dialogue = CreatorDialogue(self)
        # 도구 화면을 처음 열면 기록(잡담 기능 추천 17.3 — 연 적 있는 도구는 추천하지 않음)
        for tabs in (self._tabs, self._tracker_tabs, self._convenience_tabs, self._calculator_tabs,
                     self.optimization_tools.panel.tabs):
            tabs.currentChanged.connect(self._record_tool_opened)
        self._apply_frame_colors()  # 저장된 테마(개인화면 틀/내용 칸)로 처음 칠하기
        if not needs_start_screen():
            self._show_home()  # 앱을 새로 띄우면 홈부터(명세 12.1). 안내가 먼저면 안내·둘러보기 뒤에 홈.

    # ---- 홈(탐색 구조 명세 12절) ----
    # 홈 줄 키 → 기존 화면 키(_open_setup_feature)와 설정 필요 판정 키(setup_state)
    _HOME_FEATURES = {"buff": "buff", "debuff": "debuff", "boss": "boss", "halo": "halo_timer",
                      "stat_bars": "stat_bars", "dorcha": "dorcha", "tuarim": "tuarim", "custom": "custom",
                      "skillbar": "skillbar", "memo": "memo"}
    _HOME_NAMES = {"buff": "버프", "debuff": "디버프", "boss": "보스 패턴 알림", "halo": "1분 헤일로",
                   "stat_bars": "체력바", "dorcha": "도르카 표시", "tuarim": "투아림 알림",
                   "custom": "커스텀 오버레이", "skillbar": "단축바", "memo": "메모"}

    # 자동 찾기 v2(제작자, 2.1절): 영역과 별개인 사용 값 스위치를 붙이는 홈 줄
    _HOME_V2_SWITCHES = ("buff", "debuff", "boss", "halo", "skillbar", "stat_bars")

    def home_visible(self) -> bool:
        home = getattr(self, "home_page", None)
        return home is not None and not home.isHidden()

    def _show_home(self, *, for_tour: bool = False) -> None:
        if self._closing or self._config_pending_restart:
            return
        tour = getattr(self, "_tour", None)
        if tour is not None and not for_tour:  # 둘러보기 중에는 그 화면을 가리지 않는다(홈을 가리키는 단계만 예외)
            return
        self.home_page.setGeometry(self._home_rect())
        self.home_page.update_state(self._home_state())
        self.home_page.show()
        self.home_page.raise_()
        self._raise_creator()
        self._sync_creator_fill()
        self.creator_dialogue.refresh()

    def _hide_home(self) -> None:
        if not self.home_visible():
            return
        self.home_page.hide()
        self._sync_creator_fill()
        self.creator_dialogue.refresh()

    def _raise_creator(self) -> None:
        # 제작자 캐릭터·말풍선은 홈 위에 둔다(명세 12.4: 홈에서도 같은 위치·모양, 잡담이 그대로 뜸)
        dialogue = getattr(self, "creator_dialogue", None)
        if dialogue is not None:
            dialogue.footer.raise_()
            dialogue.bubble.raise_()

    def _home_rect(self):
        """홈이 덮는 영역 = 중앙 위젯에서 위쪽 업데이트 배너(보일 때)를 뺀 곳(0.31.1 시안 A: 홈에서도 배너가 보이고 눌림)."""
        central = self.centralWidget()
        area = central.rect()
        banner = getattr(self, "_update_banner", None)
        if banner is not None and not banner.isHidden():
            if central.layout() is not None:
                central.layout().activate()  # 방금 보인 배너도 자리(높이)가 정해진 뒤 잰다
            area.setTop(banner.geometry().bottom() + 1)
        if getattr(self, "home_page", None) is not None:
            self.home_page.set_tight(area.top() > 0)
        return area

    def _place_home(self) -> None:
        if self.home_visible():
            self.home_page.setGeometry(self._home_rect())
            self._raise_creator()

    def eventFilter(self, watched, event):
        if watched is self.centralWidget() and event.type() == QEvent.Type.Resize and self.home_visible():
            self._place_home()
        return super().eventFilter(watched, event)

    def _home_open_feature(self, key) -> None:
        """줄·› 누름: 홈을 닫고 그 화면으로."""
        if key in self._HOME_FEATURES:
            self._open_setup_feature(self._HOME_FEATURES[key])  # 성공하면 홈을 닫는다
            return
        if self._setup_busy() or self._config_pending_restart:
            return
        self._hide_home()
        self._pages.setCurrentWidget(self._tabs)
        if key in ("opt", "fps"):
            self.optimization_tools._open_tab()
            self.optimization_tools.panel.tabs.setCurrentIndex(1 if key == "fps" else 0)
        elif key == "blackbox":
            self.blackbox_tools._open_tab()
        elif key == "keywords":
            self._tabs.setCurrentWidget(self._party_scroll)
        elif key == "cursor":
            self.optimization_tools._open_tab()
            self.optimization_tools.panel.tabs.setCurrentWidget(self._cursor_scroll)
        elif key == "channels":
            self.optimization_tools._open_tab()
            self.optimization_tools.panel.tabs.setCurrentWidget(self._harp_scroll)

    # ---- 잡담 기능 추천(잡담 명세 17절, 0.47.0) ----
    def _current_tool(self):
        """지금 보이는 도구 화면 키(memo·calc·sketch·harp) 또는 None."""
        if self.home_visible() or self._pages.currentWidget() is not self._tabs:
            return None
        tab = self._tabs.currentWidget()
        if tab is self._tracker_tabs:
            return "memo" if self._tracker_tabs.currentWidget() is self._combat_pages["memo"] else None
        if tab is self._convenience_tabs:
            current = self._convenience_tabs.currentWidget()
            if current is self._sketch_scroll:
                return "sketch"
            if current is self._calculator_tabs and self._calculator_tabs.currentIndex() == self._cooking_tab_index():
                return "cooking"  # 요리 탭(계산기 사용으로도 함께 기록 — _record_tool_opened)
            if current in (getattr(self, "_alarm_scroll", None), getattr(self, "_part_time_scroll", None)):
                return None
            return "calc"
        panel = getattr(self.optimization_tools, "panel", None)
        if panel is not None and tab is panel:
            return "harp" if panel.tabs.currentWidget() is self._harp_scroll else None
        return None

    def _cooking_tab_index(self) -> int:
        for i in range(self._calculator_tabs.count()):
            if self._calculator_tabs.tabText(i) == "요리":
                return i
        return -1

    def _record_tool_opened(self, *_args) -> None:
        tool = self._current_tool()
        if tool is None:
            return
        try:
            for key in (("cooking", "calc") if tool == "cooking" else (tool,)):
                if config.mark_tool_opened(key):
                    logging.getLogger(__name__).info("[잡담 추천] 도구 화면 처음 열기: %s", key)
        except OSError:
            logging.getLogger(__name__).debug("도구 열기 기록 실패", exc_info=True)

    def feature_in_use(self, key: str) -> bool:
        """기능을 지금 쓰는지(17.3) — 켜고 끄는 기능은 홈 스위치·사용 값과 같은 기준, 도구는 연 적 있는지."""
        from .. import setup_state
        from ..creator_dialogue import TOOL_FEATURES
        if key in TOOL_FEATURES:
            return key in config.load_opened_tools()
        if key in ("dorcha", "tuarim", "custom"):
            return {"dorcha": self.dorcha_tab, "tuarim": self.tuarim_tab, "custom": self.custom_overlay_tab}[key].enable.isChecked()
        if key == "stat_bars":
            return self._home_feature_on("stat_bars")
        if key in self._HOME_FEATURES:
            return bool(setup_state.enabled(self._HOME_FEATURES[key]))
        if key == "opt":
            return bool(self.optimization_tools.home_state()[2])
        if key == "fps":
            return self.optimization_tools.panel.frames_toggle.isChecked()
        if key == "cursor":
            return self.cursor_fx.is_enabled()
        if key == "blackbox":
            return bool(self.blackbox_tools.home_state()[2])
        if key == "keywords":
            return bool(self.party_tab._keywords)
        return True  # 모르는 키는 추천하지 않음

    # 잡담 콕 집어 묻기(17.7): 켜 둔 기능이 이만큼 계속 '못 찾음·못 읽음'이면 다음 추천 차례에 물어본다
    FAILING_SEC = 600
    FAILING_SAMPLE_SEC = 30
    _INQUIRY_CARDS = {"buff": "buff", "debuff": "buff", "boss": "boss", "halo": "boss", "stat_bars": "stat",
                      "dorcha": "dorcha", "tuarim": "dorcha", "skillbar": "autofind"}

    def _failing_now(self) -> set:
        """지금 '못 찾음·못 읽음'인 켜 둔 기능(게임이 앞에 있을 때만 판단). 자동 찾기 '못 찾음' + 버프가 막힘(blocked)."""
        failing = set()
        if autofind_regions.active():
            for home_key, key in self._HOME_PLACE_KEYS.items():
                try:
                    on = self._home_feature_on(home_key)
                except Exception:  # noqa: BLE001
                    on = False
                if on and autofind_regions.place(key) == "missing":
                    failing.add(home_key)
        if self._buff_blocked() is not None:
            failing.add("buff")
        return failing

    # ---- 켰는데 안 나올 때(명세 docs/screen-edit-mode-spec.md 4부) ----
    def _buff_blocked(self) -> str | None:
        """지금 막힌 이유(blocked.UNREAD·MISSING·REFIND) — 상태 줄·홈·카드·콕 집어 묻기가 함께 쓴다."""
        from .. import blocked
        place = autofind_regions.place("buff")
        return blocked.buff_reason(missing=place == "missing" and autofind_regions.wanted("buff"),
                                   auto=autofind_regions.source("buff") == "auto",
                                   engine=self._engine if _feature_region("buff") else None)

    def _buff_used(self) -> bool:
        from .. import setup_state
        if self._paused:
            return False
        return self._home_feature_on("buff") if autofind_regions.active() else setup_state.enabled("buff")

    def _game_ui_hidden(self) -> bool:
        """로딩·접속 전처럼 게임 UI가 통째로 안 보임(자동 찾기가 앎)."""
        controller = getattr(self, "_autofind_v2", None)
        return bool(controller is not None and controller.engine.ui_hidden)

    def _update_blocked(self, now: float | None = None) -> None:
        """상태 타이머(0.7초)마다. 게임을 안 보는 동안은 마지막 판단을 둔다."""
        import time
        now = time.monotonic() if now is None else now
        if not self._buff_used():
            self._blocked.clear()
        elif not self._watcher.is_game_active() or self._game_ui_hidden():
            self._blocked.hold()
        else:
            self._blocked.update(now, self._buff_blocked())
        self._update_blocked_gate(now)
        from .overlay_host import host
        host().refresh("blocked")

    def _update_blocked_gate(self, now: float) -> None:
        """보스바가 보이는 동안은 안 띄움 — 판단은 공용 게이트(보스바 자리를 모르면 안 보이는 것으로)."""
        from ..debuff_gate import DebuffOverlayGate
        gate = self.__dict__.setdefault("_blocked_gate", DebuffOverlayGate())
        known = self.boss_tab.has_region()
        present = bool(self.boss_tab.is_boss_present()) if self._watcher.is_game_active() else None
        visible = gate.update(now, enabled=True, registered=known, present=present)
        self._blocked_boss = known and visible

    def _blocked_card_reason(self) -> str | None:
        """게임 위 카드로 보여 줄 이유(오늘 ✕를 누른 이유는 빼고)."""
        import datetime
        reason = self._blocked.confirmed
        if reason is None or self._game_ui_hidden() or self._blocked_closed.get(reason) == datetime.date.today().isoformat():
            return None
        return reason

    def _close_blocked(self, reason: str) -> None:
        import datetime
        day = datetime.date.today().isoformat()
        self._blocked_closed[reason] = day
        config.save_blocked_closed(reason, day)
        self._refresh_buff_overlay("blocked")

    def _register_blocked_card(self) -> None:
        from .blocked_card import BlockedCard, card_pos
        from .overlay_host import COMBAT, LockStore, Slot, host
        self._blocked_closed = config.load_blocked_closed()
        self._blocked_boss = False

        def make():
            card = BlockedCard()
            card.closed.connect(self._close_blocked)
            card.pressed.connect(self._blocked_card_pressed)
            return card

        def place(card):
            buff = host().overlay("buff")
            host().follow_default("buff")
            return card_pos(card.size(), buff.geometry(), buff.isVisible(), host().game_area())

        host().register(Slot(
            "blocked", "버프를 읽지 못함", COMBAT, overlay=make, lock=LockStore(lambda: True, lambda _v: None), default_pos=place,
            content=lambda: self._blocked_card_reason() is not None, boss_gate=lambda: not self._blocked_boss,
            fill=lambda card: card.set_reason(self._blocked_card_reason()), in_edit=False))

    def _blocked_card_pressed(self, reason: str) -> None:
        from .. import blocked
        if reason == blocked.UNREAD:
            self._close_blocked(reason)  # 보내기로 했으니 오늘은 게임 위에서 그만(홈에는 남음)
        self._blocked_action(reason)

    def _blocked_action(self, reason) -> None:
        """카드·홈 단추 — 이유마다 하나."""
        from .. import blocked
        if reason == blocked.UNREAD:
            self.open_inquiry_for("buff")
        elif reason == blocked.MISSING:
            from .blocked_card import HowToDialog
            dialog = self._how_to = HowToDialog()
            dialog.inquiry.connect(lambda: self.open_inquiry_for("buff"))
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
        elif reason == blocked.REFIND:
            if not autofind_regions.active():   # 자동 찾기 비상 꺼짐: 영역을 다시 잡는 화면으로
                self._home_open_region("buff")
                return
            autofind_regions.auto_return("buff")  # 직접 지정해 둔 자리가 막힌 것 — 자동으로 찾은 자리로
            self._home_refind()
            self._blocked.clear()                 # 카드를 접고 다시 30초 본다
            self._refresh_buff_overlay("blocked")

    def _sample_failing(self) -> None:
        import time as _time
        now = _time.monotonic()
        if now - self._failing_sampled < self.FAILING_SAMPLE_SEC:
            return
        self._failing_sampled = now
        try:
            if not self._watcher.is_game_active():
                return  # 게임을 안 보는 동안은 판단하지 않음(기록 유지)
            current = self._failing_now()
        except Exception:  # noqa: BLE001
            return
        for key in current:
            self._failing_since.setdefault(key, now)
        for key in [k for k in self._failing_since if k not in current]:
            del self._failing_since[key]

    def failing_tip_features(self) -> set:
        import time as _time
        now = _time.monotonic()
        return {k for k, since in self._failing_since.items() if now - since >= self.FAILING_SEC}

    def open_inquiry_for(self, feature) -> None:
        """잡담 [문의하기]: 일반은 문의 창, 콕 집어 묻기는 그 기능의 문제 신고 칸으로."""
        self.open_inquiry()
        card = self._INQUIRY_CARDS.get(feature) if feature else None
        if card is not None:
            self._inquiry.preselect(card)

    def open_account(self) -> None:
        """잡담 [로그인하러 가기](17.8): 설정 › 계정 — 로그인 버튼이 보이게."""
        if self._setup_busy() or self._config_pending_restart:
            return
        self._hide_home()
        self._pages.setCurrentWidget(self._tabs)
        self._tabs.setCurrentWidget(self._settings_scroll)
        button = self.settings_tab._login_btn
        self._settings_scroll.ensureWidgetVisible(button)
        button.setFocus()

    def unused_tip_features(self) -> set:
        from ..creator_dialogue import TIP_FEATURES
        return {key for key in TIP_FEATURES if not self.feature_in_use(key)}

    def open_tip_feature(self, key: str) -> None:
        """잡담 '보러 가기' → 그 기능 화면(홈 줄을 누른 것과 같은 길)."""
        if key in ("calc", "cooking"):
            if self._setup_busy() or self._config_pending_restart:
                return
            self._hide_home()
            self._pages.setCurrentWidget(self._tabs)
            self._tabs.setCurrentWidget(self._convenience_tabs)
            self._convenience_tabs.setCurrentIndex(0)
            if key == "cooking":  # 편의기능 › 계산기 › 요리
                self._convenience_tabs.setCurrentWidget(self._calculator_tabs)
                self._calculator_tabs.setCurrentIndex(self._cooking_tab_index())
        elif key == "sketch":
            if self._setup_busy() or self._config_pending_restart:
                return
            self._hide_home()
            self._pages.setCurrentWidget(self._tabs)
            self._tabs.setCurrentWidget(self._convenience_tabs)
            self._convenience_tabs.setCurrentWidget(self._sketch_scroll)
        else:
            self._home_open_feature("channels" if key == "harp" else key)
        self._record_tool_opened()

    def _home_open_region(self, key) -> None:
        """설정 필요 상자의 '영역 지정': 그 화면의 영역 지정 상자(0.27.0)로."""
        if not self._open_setup_feature(self._HOME_FEATURES.get(key, key)):
            return
        tab = {"buff": self.buff_tab, "debuff": self.debuff_tab, "boss": self.boss_tab,
               "halo": self.boss_tab.halo_capture, "stat_bars": self.stat_bars_tab,
               "dorcha": self.resource_tab, "tuarim": self.resource_tab}.get(key)
        section = getattr(tab, "region_section", None)
        page = self._tracker_tabs.currentWidget()
        if section is not None and isinstance(page, QScrollArea):
            page.ensureWidgetVisible(section)

    def _home_open_combat_tab(self) -> None:
        if self._setup_busy() or self._config_pending_restart:
            return
        self._hide_home()
        self._pages.setCurrentWidget(self._tabs)
        self._tabs.setCurrentWidget(self._tracker_tabs)

    def _home_switch(self, key, on) -> None:
        """홈 스위치 = 해당 화면의 기존 설정(양쪽 동기화). 새 켜기/끄기 기능은 만들지 않는다(명세 12.3)."""
        if key == "stat_bars":
            self.stat_bars_tab.set_used(on)  # 켰는데 표시할 바가 하나도 없으면 세 바 모두(바별 선택은 체력바 화면에서)
        elif key == "memo":
            self._set_memo_use(on)
        elif key in ("dorcha", "tuarim", "custom"):
            check = {"dorcha": self.dorcha_tab, "tuarim": self.tuarim_tab, "custom": self.custom_overlay_tab}[key].enable
            if check.isChecked() != on:
                check.setChecked(on)
        elif key == "opt":
            self.optimization_tools.set_home_enabled(on)
        elif key == "fps":
            self.optimization_tools.set_frames_used(on)
        elif key == "blackbox":
            self.blackbox_tools.set_home_enabled(on)
        elif key == "cursor":
            self.cursor_tab.set_enabled(on)  # 마우스 커서 화면 '커서 표시'와 같은 값
        elif key in self._HOME_V2_SWITCHES and autofind_regions.active():
            from .use_switch import save_use
            save_use(self._HOME_FEATURES[key], on)  # v2 사용 값(영역은 그대로) → 해당 기능 다시 시작
        self.home_page.update_state(self._home_state())

    def _refresh_harp_access(self, *_args) -> None:
        """서버별 채널 상태 탭(0.42.0부터 모두에게 공개 — 로그인과 무관하게 늘 있다)."""
        tabs = self.optimization_tools.panel.tabs
        if tabs.indexOf(self._harp_scroll) < 0:
            tabs.addTab(self._harp_scroll, CHANNEL_TAB_TITLE)

    def showEvent(self, event):
        super().showEvent(event)
        # 0.42.0: 창이 처음 뜬 뒤 몇 초 있다가 채널 상태를 백그라운드로 3회(스플래시·시작 속도와 무관).
        # '트레이로 시작'이면 창을 처음 열 때 잰다.
        if not getattr(self, "_channel_startup_armed", False):
            self._channel_startup_armed = True
            QTimer.singleShot(CHANNEL_STARTUP_DELAY_MS, self._startup_channel_measure)

    def open_inquiry(self) -> None:
        """문의하기 새 창(문의 일원화). 한 번에 하나 — 열려 있으면 앞으로."""
        from .inquiry_window import InquiryWindow
        win = getattr(self, "_inquiry", None)
        if win is None or not win.isVisible():
            if win is not None:
                win.shutdown()
            win = self._inquiry = InquiryWindow(self._watcher)
        win.showNormal()
        win.raise_()
        win.activateWindow()

    def _startup_channel_measure(self) -> None:
        if getattr(self, "_closing", False):
            return
        from .harp_tab import BURST_ROUNDS
        self.harp_tab.measure_background(BURST_ROUNDS)

    def _home_refresh_channels(self) -> None:
        self.harp_tab.measure_background(1)
        self.home_page.update_state(self._home_state())

    def _refresh_cursor_access(self) -> None:
        """마우스 커서 표시 공개 범위 반영(0.37.0부터 모두 공개 — 탭·홈 칸은 늘 보인다)."""
        from .. import feature_access

        self.cursor_fx.set_allowed(feature_access.cursor_fx_available())

    def _home_state(self) -> dict:
        """홈 상태(명세 12.2·12.3). 각 화면의 기존 상태·설정만 쓰고 새로 판독하지 않는다. 숫자(판독 값)는 넣지 않는다."""
        from .. import setup_state

        raw = config._read_local_config()
        game = self._watcher.is_game_active()
        paused = bool(self._paused)
        waiting_game = ("대기 중 · 게임 대기", "muted")
        rows = {}

        def missing(key):
            return bool(setup_state.missing(self._HOME_FEATURES[key], raw))

        def shown(key, on=True, active="표시 중"):
            if missing(key):
                return ("영역 지정 필요", "warn")
            if not on:
                return ("꺼짐", "muted")
            if paused:
                return ("대기 중 · 일시정지", "muted")
            return (active, "ok") if game else waiting_game

        def tracked(status):
            kind = status[2]
            if kind == "region":
                return ("영역 지정 필요", "warn")
            if paused:
                return ("대기 중 · 일시정지", "muted")
            if kind == "ok":
                return ("추적 중", "ok")
            if kind == "anchor":
                return ("대기 중 · 기준 버프 찾는 중", "muted")
            return waiting_game if kind == "inactive" else ("대기 중 · 화면 준비 중", "muted")

        rows["buff"] = tracked(self._buff_status())
        rows["debuff"] = tracked(self._debuff_status())
        if missing("boss"):
            rows["boss"] = ("영역 지정 필요", "warn")
        elif paused:
            rows["boss"] = ("대기 중 · 일시정지", "muted")
        else:
            rows["boss"] = (("추적 중", "ok") if self.boss_tab.is_boss_present()
                            else ("대기 중 · 보스가 보이면 동작", "muted"))
        if missing("halo"):
            rows["halo"] = ("영역 지정 필요", "warn")
        elif paused:
            rows["halo"] = ("대기 중 · 일시정지", "muted")
        else:
            armed = getattr(getattr(self.boss_tab.halo_capture, "_clock", None), "armed", False)
            rows["halo"] = ("추적 중", "ok") if armed else ("대기 중 · 회한 보스가 보이면 동작", "muted")
        stat_on = self.stat_bars_tab.any_shown()
        rows["stat_bars"] = (*shown("stat_bars", stat_on), stat_on)
        for key, tab, active in (("dorcha", self.dorcha_tab, "표시 중"), ("tuarim", self.tuarim_tab, "감시 중"),
                                 ("custom", self.custom_overlay_tab, "표시 중")):
            on = tab.enable.isChecked()
            rows[key] = (*shown(key, on, active), on)
        rows["skillbar"] = shown("skillbar")
        memo_on = setup_state.memo_used(raw)
        rows["memo"] = (*(shown("memo") if memo_on else ("꺼짐", "muted")), memo_on)
        locations = None
        if autofind_regions.active():
            self._home_v2_rows(rows, paused, game)
            locations = self._home_locations()
        used = self._buff_used()
        if used and self._blocked.reason is not None:  # '위치 찾음'으로 덮지 않는다(명세 4부)
            from ..blocked import HOME_ROW
            rows["buff"] = (HOME_ROW, "warn", *rows["buff"][2:])
        rows["opt"] = self.optimization_tools.home_state()
        frames = self.optimization_tools.panel.frames_toggle.isChecked()
        rows["fps"] = ("표시 중" if frames else "꺼짐", "ok" if frames else "muted", frames)
        rows["blackbox"] = self.blackbox_tools.home_state()
        rows["keywords"] = (("감시 중", "ok") if self.party_tab._keywords else ("대기 중 · 키워드 없음", "muted"))
        cursor_on = self.cursor_fx.is_enabled()
        rows["cursor"] = (("꺼짐", "muted") if not cursor_on else ("대기 중 · 일시정지", "muted") if paused
                          else ("표시 중", "ok") if game else waiting_game) + (cursor_on,)
        # 설정 필요: 사용자가 쓰기로 고른 기능 중 영역이 없는 것만(명세 12.2-3). 자동 찾기 켜짐이면 없음 — 위치 요약·줄 상태로 대신(first-use-v3 4.1)
        needs = [] if locations is not None else [
            (key, self._HOME_NAMES[key]) for key in self._HOME_FEATURES
            if setup_state.selected(self._HOME_FEATURES[key], raw) and missing(key)]
        working = sum(1 for key in self._HOME_FEATURES if rows[key][1] == "ok")
        title = "paused" if paused else "running" if game else "waiting"
        state = {"title": title, "combat_on": not paused, "working": working, "needs": needs, "rows": rows,
                 "channel": self.harp_tab.home_summary()}
        if used and self._blocked.confirmed is not None:
            from ..blocked import REASONS
            state["blocked"] = REASONS[self._blocked.confirmed]
        if locations is not None:
            state["locations"] = locations
        return state

    # 화면을 읽는 기능(홈 줄 키 → 자동 찾기 키). 디버프 줄은 보스바에서 계산 — 위치로는 보스바 하나로 센다.
    _HOME_PLACE_KEYS = {"buff": "buff", "debuff": "boss", "boss": "boss", "halo": "halo_timer",
                        "stat_bars": "stat_bars", "skillbar": "skillbar", "dorcha": "dorcha", "tuarim": "tuarim"}

    def _home_locations(self) -> dict:
        """상태 카드 위치 요약 — 켜진 기능 기준(first-use-v3 6절 8). 같은 자리(디버프·보스 패턴 = 보스바)는 한 곳."""
        counts = {"found": 0, "wait": 0, "missing": 0}
        seen = set()
        for home_key, key in self._HOME_PLACE_KEYS.items():
            if not self._home_feature_on(home_key) or key in seen:
                continue
            seen.add(key)
            state = autofind_regions.place(key)
            if state in ("found", "user", "v1"):
                counts["found"] += 1
            elif state in ("wait", "hidden"):
                counts["wait"] += 1
            elif state == "missing":
                counts["missing"] += 1
        controller = getattr(self, "_autofind_v2", None)
        counts["busy"] = bool(controller is not None and controller.busy)
        return counts

    def _home_feature_on(self, home_key: str) -> bool:
        if home_key in self._HOME_V2_SWITCHES:
            return autofind_regions.use_on(self._HOME_FEATURES[home_key])
        if home_key == "stat_bars":
            return self.stat_bars_tab.any_shown()  # 자동 찾기 꺼짐(비상 값): 예전처럼 바별 표시
        return {"dorcha": self.dorcha_tab, "tuarim": self.tuarim_tab}[home_key].enable.isChecked()

    def _home_refind(self) -> None:
        """홈 '위치 다시 찾기' — 처음 찾기 한 번 더(도는 동안 버튼 비활성, 끝나면 요약 한 줄)."""
        controller = getattr(self, "_autofind_v2", None)
        if controller is None or controller.busy:
            return
        controller.restart()
        if self.home_visible():
            self.home_page.update_state(self._home_state())

    def _home_v2_rows(self, rows: dict, paused: bool, game: bool) -> None:
        """자동 찾기(first-use-v3 1·4.1절): 줄 상태 = 켜짐/꺼짐 + 위치('꺼짐 · 위치 찾음' · '켜짐 · 동작 중' · '켜짐 · 화면에 보이면 찾아요' ·
        '켜짐 · 저장된 영역 사용' · '켜짐 · 못 찾음 — 기능 화면에서 맞추기'). 저장 영역 유무로 '영역 지정 필요'를 띄우지 않는다."""
        for home_key in (*self._HOME_V2_SWITCHES, "dorcha", "tuarim"):
            key = self._HOME_FEATURES[home_key]
            on = self._home_feature_on(home_key)
            text, kind = rows[home_key][:2]
            rows[home_key] = (*self._home_place_row(key, on, text, kind, paused), on)

    def _home_place_row(self, key: str, on: bool, text: str, kind: str, paused: bool) -> tuple[str, str]:
        place = self._autofind_place(key)
        state = autofind_regions.place(key)
        if not on:
            return f"꺼짐 · {place}", "muted"
        if paused:
            return "대기 중 · 일시정지", "muted"
        if kind == "ok":
            return "켜짐 · 동작 중", "ok"
        if state in ("wait", "hidden"):
            return "켜짐 · 화면에 보이면 찾아요", "muted"
        if state == "missing":
            return "켜짐 · 못 찾음 — 기능 화면에서 맞추기", "warn"
        if state == "v1":
            return "켜짐 · 저장된 영역 사용", "muted"
        if state == "searching":
            return "켜짐 · 위치 찾는 중", "muted"
        return (text, kind) if kind != "warn" else (f"켜짐 · {place}", "muted")

    def _autofind_place(self, key: str) -> str:
        """홈 상태 줄의 위치 문구(꺼진 줄 '꺼짐 · …')."""
        from .region_section import place_text
        text = place_text(key) or "위치 찾는 중"
        return {"찾는 중": "위치 찾는 중", "못 찾음": "위치 못 찾음"}.get(text, text)

    def _home_channel_changed(self) -> None:
        """채널 측정 결과가 바뀌면 홈 한 줄만 바로 다시(0.7초 상태 타이머를 기다리지 않음)."""
        if self.home_visible():
            self.home_page.set_channel(*self.harp_tab.home_summary())

    def _open_setup(self):
        self._open_guide()

    def nativeEvent(self, event_type, message):
        import sys
        dialogue = getattr(self, "creator_dialogue", None)
        if sys.platform == "win32" and dialogue is not None:
            import ctypes
            from ctypes import wintypes
            msg = ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents
            dialogue.system_message(msg.message, msg.wParam)
            blackbox = getattr(self, "blackbox_tools", None)
            if blackbox is not None:
                blackbox.system_message(msg.message, msg.wParam)
        return super().nativeEvent(event_type, message)

    def _leave_setup(self):
        if self._setup_busy():
            return
        self._tabs.setCurrentWidget(self._tracker_tabs)
        self._tracker_tabs.setCurrentIndex(0)
        self._hide_home()  # 다른 화면으로 가면 홈을 닫는다
        self._pages.setCurrentWidget(self._tabs)

    def _open_setup_feature(self, key):
        page = self._combat_pages.get('boss' if key == 'halo_timer' else "dorcha" if key == "tuarim" else key)
        if (page is None or self._setup_busy() or self._closing
                or self._config_pending_restart):
            return False
        self._hide_home()  # 다른 화면으로 가면 홈을 닫는다
        self._pages.setCurrentWidget(self._tabs)
        self._tabs.setCurrentWidget(self._tracker_tabs)
        self._tracker_tabs.setCurrentWidget(page)
        if key in ('boss','halo_timer'):
            self.boss_tab.pattern_tabs.setCurrentIndex(1 if key == 'halo_timer' else 0)
        if key == "tuarim":
            page.ensureWidgetVisible(self.tuarim_tab.threshold_box)
        return True

    def _feature_changed(self, key):
        if not self._booting:
            if key == "buff":
                self._start_buff_tracking()
            elif key == "debuff":
                self._start_debuff_tracking()

    def _setup_busy(self):
        return False  # 일괄 자동설정(영역 승인 창)은 첫 사용 v3와 함께 없앰 — 호출하는 곳의 막기 조건은 그대로 둔다

    def _open_guide(self, *, first_run=False):
        """첫 사용 안내 v3 열기(새 설치 첫 실행·설정 › 일반 '안내 다시 보기')."""
        if self._config_pending_restart or self._closing:
            return
        previous = getattr(self, "_tour", None)
        if previous is not None:
            previous.dismiss()
            self._tour = None
        self._hide_home()  # 다른 화면으로 가면 홈을 닫는다
        self._pages.setCurrentWidget(self.first_use)
        self.first_use.start()

    def _first_use_state(self) -> dict:
        """2단계 스위치 = 홈과 같은 값 + 화면을 읽는 8개 줄의 찾기 상태(autofind_regions.place)."""
        rows = self._home_state()["rows"]
        out = {}
        for key, value in rows.items():
            on = bool(value[2]) if len(value) > 2 else False
            place_key = self._HOME_PLACE_KEYS.get(key)
            out[key] = (on, autofind_regions.place(place_key) if place_key else None)
        return out

    def _first_use_game(self, exe: str) -> None:
        """첫 사용 1단계: 마비노기 창이 하나면 자동 연결·여러 개면 고른 창(D6)."""
        try:
            config.save_game_exe(exe)
        except OSError:
            _log.warning("게임 창 저장 실패", exc_info=True)
            return
        self._watcher.set_game_exe(exe)
        self.settings_tab.refresh_game_label()

    def _finish_first_use(self, outcome: str) -> None:
        """나중에 하기(later)·준비 끝(done) — 다시 저절로 뜨지 않는다(설정 › 일반 '안내 다시 보기'로 다시)."""
        self.first_use.stop()
        try:
            config.save_general_value("firstUse", outcome)
            config.save_general_flag("firstUseGuideShown", True)
        except OSError:
            _log.warning("첫 사용 안내 기록을 저장하지 못했습니다")
        self._leave_setup()
        self._show_home()
        if outcome == "done":
            self._show_edit_tip()

    def _show_edit_tip(self) -> None:
        """첫 안내를 마치고 홈이 열렸을 때 한 번 — 어둡게 하고 '화면 편집' 단추만 강조(화면 편집 명세 3부 2번)."""
        if config.load_general_flag("editTipShown", False) or not self.isVisible():
            return
        from .tour_overlay import TourOverlay, TourStep

        def done():
            self._tour = None

        try:
            config.save_general_flag("editTipShown", True)
        except OSError:
            _log.warning("화면 편집 안내 기록을 저장하지 못했습니다")
        self._tour = TourOverlay(
            self, [TourStep(self.home_page.edit_btn, "나온 창의 자리를 옮기려면 여기를 누르세요", "처음 한 번만 알려 드려요.")],
            on_done=done, done_text="알겠어요", on_target=self.start_screen_edit)
        self._tour.start()

    # ---- 상단 업데이트 배너(새 버전 있을 때만) ----
    def _build_update_banner(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("updateBar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 6, 8, 6)
        h.setSpacing(8)
        self._update_label = QLabel("새 버전이 있어요")
        self._update_label.setObjectName("updateMsg")
        h.addWidget(self._update_label)
        h.addStretch(1)
        btn = QPushButton("지금 업데이트")
        btn.setObjectName("updateBtn")
        btn.clicked.connect(self._on_update_clicked)
        h.addWidget(btn)
        close = QPushButton("✕")
        close.setObjectName("updateClose")
        close.setFixedWidth(26)
        close.setToolTip("이번만 숨기기")
        close.clicked.connect(self._update_banner_hide)
        h.addWidget(close)
        bar.setStyleSheet(
            f"#updateBar {{ background:#10402f; border-bottom:1px solid {color('accent')}; }}"
            "#updateMsg { color:#d1fae5; font-size:12px; }"
            f"#updateBtn {{ background:{color('accent')}; color:{color('on-accent')}; border:none;"
            " border-radius:4px; padding:4px 12px; font-weight:700; }"
            f"#updateBtn:hover {{ background:{color('accent')}; }}"
            "#updateClose { background:transparent; color:#9ae6c7; border:none;"
            " font-size:13px; }"
            "#updateClose:hover { color:#ffffff; }"
        )
        bar.hide()  # 기본 숨김 — 새 버전이 확인될 때만 show_update_banner로 표시
        return bar

    def show_update_banner(self, latest: str) -> None:
        """새 버전이 있을 때 상단 배너 표시(자동업데이트 확인에서 호출 예정)."""
        from ..version import __version__

        cur = __version__ if __version__ != "0.0.0" else "개발"
        self._update_label.setText(
            f"🔔 새 버전 v{latest} 가 나왔어요   (현재 {cur})"
        )
        self._update_banner.show()
        self._place_home()  # 홈 표시 중이면 배너 아래로

    def _update_banner_hide(self) -> None:
        self._update_banner.hide()
        self._place_home()  # 홈이 다시 창 전체

    # ---- 탭 위 최상단: 재생/일시정지 토글 + 상태 표시 ----
    def _build_status_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("statusBar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 6, 12, 6)
        h.setSpacing(10)
        # 홈(탐색 구조 명세 12.1): 상태 줄 왼쪽. 직접 그린 집 아이콘 + '홈'(이모지 금지). 누르면 홈이 창 전체를 덮는다.
        from .home_page import house_icon
        self._home_btn = QPushButton(" 홈")
        self._home_btn.setObjectName("homeButton")
        self._home_btn.setIcon(QIcon(house_icon(color('accent'))))
        self._home_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._home_btn.setToolTip("홈: 잘 돌고 있는지 확인하고 켜고 끄는 곳")
        self._home_btn.setStyleSheet("QPushButton#homeButton { font-size:12px; padding:3px 10px; border-radius:4px;"
                                     " border:1px solid rgba(128,128,128,0.45); }")
        self._home_btn.clicked.connect(self._show_home)
        h.addWidget(self._home_btn)
        # 화면 편집(docs/screen-edit-mode-spec.md 2부): 홈 바로 옆, 같은 모양·직접 그린 격자 아이콘. 0.75.0부터 모두에게 보임.
        from .grid import grid_icon
        self._edit_btn = QPushButton(" 화면 편집")
        self._edit_btn.setObjectName("screenEditButton")
        self._edit_btn.setIcon(QIcon(grid_icon(color('accent'))))
        self._edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._edit_btn.setToolTip("화면 편집: 게임 위 창들을 한 번에 띄워 자리를 옮겨요")
        self._edit_btn.setStyleSheet(self._home_btn.styleSheet().replace("#homeButton", "#screenEditButton"))
        self._edit_btn.clicked.connect(self.start_screen_edit)
        self._edit_btn.hide()
        h.addWidget(self._edit_btn)
        h.addStretch(1)  # 오른쪽 정렬: 상태·버튼을 우상단에 모은다.
        # 최적화 상태(명세 13.2, 제작자 전용). 작업이 없으면 숨기고, 누르면 최적화 탭으로 이동한다.
        self._optimization_badge = QPushButton()
        self._optimization_badge.setObjectName("optimizationBadge")
        self._optimization_badge.setFlat(True)
        self._optimization_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self._optimization_badge.setToolTip("최적화 상태예요. 성능 개선을 뜻하지 않아요. 누르면 최적화 탭으로 이동해요.")
        self._optimization_badge.hide()
        h.addWidget(self._optimization_badge)
        # 블랙박스 상태(블랙박스 명세 11.2, 0.16.0 로그인 사용자). '블랙박스 사용'이 꺼져 있으면 숨긴다.
        # 전투 보조 상태와 같은 모양: 평평한 버튼 · '● 상태' 한 색 · 밑줄 없음 · 손가락 커서. 누르면 블랙박스 탭으로 이동(0.17.2).
        self._blackbox_badge = QPushButton()
        self._blackbox_badge.setObjectName("blackboxBadge")
        self._blackbox_badge.setFlat(True)
        self._blackbox_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self._blackbox_badge.hide()
        h.addWidget(self._blackbox_badge)
        # 전투 보조 상태 = 일시정지 토글(0.16.0): 누르면 켜짐 ↔ 일시정지. 세션 한정, 트레이 메뉴와 양방향 동기화.
        self._combat_status = QPushButton("● 전투 보조: 켜짐")
        self._combat_status.setObjectName("combatStatus")
        self._combat_status.setFlat(True)
        self._combat_status.setCursor(Qt.CursorShape.PointingHandCursor)
        self._combat_status.setToolTip(self._COMBAT_TIPS[False])
        self._combat_status.setStyleSheet(self.status_style(self._STATUS_OK))
        self._combat_status.clicked.connect(self._on_combat_status)
        h.addWidget(self._combat_status)
        bar.setStyleSheet(
            "#statusBar { border-bottom:1px solid rgba(128,128,128,0.25); }"
        )
        return bar

    _COMBAT_TIPS = {False: "누르면 전투 보조의 오버레이와 소리 알림을 잠시 멈춰요. 파티 모집 알림은 계속 받을 수 있어요.",
                    True: "누르면 기존 설정에 따라 전투 보조의 표시와 알림을 다시 켜요."}

    @staticmethod
    def status_style(color: str) -> str:
        """상단 상태 버튼 공통 모양(전투 보조·블랙박스): 12px, 한 색, 테두리·밑줄 없음."""
        # 머리줄은 틀 위라 개인화 중이면 틀 대비로 맞춘 값(테마 개인화 명세 5절)
        return f"color:{on_frame(color)}; font-size:12px; border:none; padding:0 2px; text-decoration:none;"

    def _overlay_status(self) -> tuple[str, str]:
        """최상단 상태 한 줄 = 재생/일시정지 토글과 1:1(2상태).

        게임 포그라운드 여부는 성격이 다른 축이라 여기 섞지 않는다(각 탭의 진단
        상태 줄에 '게임 비활성' 안내가 따로 있음).
        """
        if self._paused:
            # 정지중은 빨간 ●로(동작중 초록 ●과 대비). 앞 글리프는 ⏸ 이모지가 아니라
            # 일반 원(●)이라 OS 이모지 폰트의 네모 박스 artifact가 없다.
            return ("● 전투 보조: 일시정지", self._STATUS_STOP)
        if not self._any_combat_used():   # 켠 것이 없는데 '켜짐'이라고 하지 않게(명세 3부 6번)
            return ("● 전투 보조: 켠 기능 없음", self._STATUS_MUTED)
        return ("● 전투 보조: 켜짐", self._STATUS_OK)

    def _any_combat_used(self) -> bool:
        """전투 보조에서 켜 둔 기능이 하나라도 있나(0.7초마다 — 화면이 가진 값만, 설정 파일은 읽지 않는다)."""
        if any(self._home_feature_on(key) for key in self._HOME_PLACE_KEYS):
            return True
        custom = self.custom_overlay_tab
        return bool((custom.enable.isChecked() and custom._mgr._overlays) or (self._memo_use and self._memo_region is not None)
                    or self.boss_tab.bar_section.enable.isChecked() or self.skillbar_tab.cooldown.enable.isChecked())

    def _on_combat_status(self) -> None:
        """일시정지·재개. 켠 기능이 없으면 켤 수 있는 홈으로."""
        if self._paused or self._any_combat_used():
            self._set_paused(not self._paused)
        else:
            self._show_home()

    def _update_header_status(self) -> None:
        text, color = self._overlay_status()
        self._combat_status.setText(text)  # 앞의 ● 가 상태 표시('상태:' 접두어 없음)
        self._combat_status.setStyleSheet(self.status_style(color))
        self._combat_status.setToolTip(self._COMBAT_TIPS[bool(self._paused)] if self._paused or self._any_combat_used()
                                       else "켠 기능이 없어요. 누르면 홈에서 켤 수 있어요.")

    # ---- 진단 상태 한 줄 ----
    # 색 이름(명세 14.6): 테마에 따라 값이 달라 쓰는 순간 고른다
    _STATUS_OK = property(lambda self: color("ok"))
    _STATUS_WARN = property(lambda self: color("warn"))
    _STATUS_STOP = property(lambda self: color("danger"))  # 정지중 빨간 ●
    _STATUS_MUTED = property(lambda self: color("muted"))

    def _tab_width(self) -> int:
        return TAB_WIDTH if self.minigame_tab is None else TAB_WIDTH_NARROW

    def _apply_tab_styles(self) -> None:
        """현재 테마(다크/라이트)에 맞춰 상·하위 탭 색을 적용. 테마 변경 시 재호출."""
        from .theme import is_dark

        dark = is_dark()
        # 개인화면 1·2단 탭 스타일은 중앙 위젯(틀 칠하기)에 함께 둔다(_apply_frame_colors) — 다시 꾸미기 1번
        custom = palette_custom() is not None
        sub = "" if custom else _subtab_qss(dark)
        _set_qss(self._tracker_tabs, sub and sub + "QTabBar::tab { padding:6px 9px; }")
        _set_qss(self._convenience_tabs, sub)
        _set_qss(self.boss_tab.pattern_tabs, _tertiary_qss(dark))  # 3단: 2단 색을 물려받지 않게
        _set_qss(self._calculator_tabs, _tertiary_qss(dark))
        _set_qss(self.optimization_tools.panel.tabs, sub)
        _set_qss(self._tabs, "" if custom else _tab_qss(dark, self._tab_width()))
        if self.minigame_tab is not None:
            _set_qss(self.minigame_tab, sub)
        self._apply_frame_colors()
        # 파티 현황판은 매칭 행 배경색이 셀에 박혀 있어, 테마가 바뀌면 다시 그려야
        # 새 테마 색으로 갱신된다(안 그러면 호버 전까지 옛 색으로 보임).
        self.party_tab.apply_theme()

    def _apply_frame_colors(self) -> None:
        """틀(머리줄·1단 탭 줄)·내용 칸 바탕과 홈을 지금 테마로 다시 칠한다(테마 개인화 명세 5·6절, 재시작 없이)."""
        from .home_page import house_icon
        custom = palette_custom()
        central = self.centralWidget()
        if central is None:
            return
        central.setObjectName("appCentral")
        central.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # 개인화: 틀 색 + 1단 탭을 한 스타일로. 앱 팔레트가 바뀌어도 스타일 아래 위젯은 다시 꾸며야 새 색을 받아서,
        # 화면 전체 다시 꾸미기는 여기 한 번으로 모은다.
        _set_qss(central, f"#appCentral {{ background:{custom['frame']}; }}" + _custom_tab_qss(custom, self._tab_width())
                 + _custom_subtab_qss(custom["tone"] == "dark") if custom else "")
        text = custom["frame_text"] if custom else None
        border = f"{text}66" if text else "rgba(128,128,128,0.45)"
        self._home_btn.setStyleSheet("QPushButton#homeButton { font-size:12px; padding:3px 10px; border-radius:4px;"
                                     f" border:1px solid {border};" + (f" color:{text}; background:transparent;" if text else "")
                                     + " }")
        self._home_btn.setIcon(QIcon(house_icon(on_frame(color("accent")) if not custom else custom["on_frame"]["accent"])))
        # 틀 위가 아닌 화면(첫 사용 안내 등)과 제작자 줄은 내용 칸 바탕
        self.first_use.setAutoFillBackground(custom is not None)
        self._sync_creator_fill()
        self._update_header_status()
        home = getattr(self, "home_page", None)
        if home is not None:
            home.apply_theme(custom)

    def _sync_creator_fill(self) -> None:
        """제작자 줄 바탕: 개인화 중 내용 칸 위에서만 칠한다. 홈 위에서는 홈 배경이 그대로 보이게(QA: 캐릭터 뒤 네모)."""
        dialogue = getattr(self, "creator_dialogue", None)
        if dialogue is not None:
            dialogue.footer.setAutoFillBackground(palette_custom() is not None and not self.home_visible())

    def _maybe_retry_live_capture(self) -> None:
        """라이브 캡처가 시작 실패로 비어 있으면 주기적으로 재시도한다.

        앱이 부팅 직후 자동실행되면 바탕화면 구성(Desktop Duplication)이 아직 준비 안 돼
        dxcam·mss가 '액세스 거부(0x80070005)'로 실패할 수 있고, 게임이 '전체화면(독점)'
        이면 캡처가 거부된다. 둘 다 '그 순간만' 안 되는 일시 상태라, 시작 때 한 번만
        시도하고 포기하면(기존) 나중에 캡처가 가능해져도 '추적 대기'로 영영 멈춘다.
        그래서 영역은 있는데 컨트롤러가 없으면 일정 간격으로 다시 붙여, 게임이 테두리
        없는 창으로 바뀌거나 바탕화면이 준비되면 자동으로 추적이 살아나게 한다.
        (실패 시 _start_*_tracking이 내부에서 로그만 남기고 조용히 되돌아오므로, 간격을
        충분히 둬 로그 폭주를 막는다.)
        """
        import time

        if self._closing or self._config_pending_restart:
            return
        now = time.monotonic()
        if now - getattr(self, "_last_cap_retry", 0.0) < 5.0:
            return
        need_buff = (
            self.buff_controller is None
            and bool(_feature_region("buff"))
        )
        need_debuff = (
            self.debuff_controller is None
            and bool(_feature_region("debuff"))
        )
        if not (need_buff or need_debuff):
            return
        self._last_cap_retry = now
        if need_buff:
            self._start_buff_tracking()
        if need_debuff:
            self._start_debuff_tracking()

    def _game_identity(self):
        """지금 게임 프로세스 (pid, 시작 시각) 또는 None. Windows가 아니면 None(초기화하지 않음)."""
        if self._game_probe is None:
            try:
                from ..system.game_process import GameProcessProbe
                self._game_probe = GameProcessProbe()
            except Exception:  # noqa: BLE001
                return None
        return self._game_probe.identity()

    def _check_game_process(self, now: float | None = None) -> None:
        """게임 종료·재시작 감지(약 1초 간격). 감지되면 내부 시계 추적기를 모두 처음 상태로 돌린다."""
        import time
        now = time.monotonic() if now is None else now
        if now < getattr(self, "_game_check_at", 0.0):
            return
        self._game_check_at = now + 1.0
        try:
            reason = self._game_session.update(self._game_identity(), now)
        except Exception:  # noqa: BLE001 — 판정 실패로 추적을 지우지 않는다
            _cap_log.debug("게임 프로세스 확인 실패", exc_info=True)
            return
        if reason is not None:
            self._reset_for_new_game(reason)

    def _reset_for_new_game(self, reason: str) -> None:
        """게임 종료('exit')·새 프로세스('restart'): 버프·디버프·보스 패턴·1분 헤일로·도르카·투아림 상태를 비우고
        오버레이를 숨긴다. 영역·설정은 그대로이며 새 게임에서 보이면 처음부터 읽는다(2026-10-25 사용자 결정 A)."""
        _cap_log.info("게임 %s 감지 · 추적 상태를 초기화해요", "종료" if reason == "exit" else "재시작")
        # 엔진·컨트롤러를 새로 만든다(설정 변경 때와 같은 경로) → 상태 ABSENT·앵커 기록 초기화
        self._blocked.clear()
        self._start_buff_tracking()
        self._start_debuff_tracking()
        for overlay in (self.buff_overlay, self.debuff_overlay):
            overlay.set_items([])
        self._refresh_buff_overlay("buff", "debuff")
        for tab in (self.boss_tab, self.tuarim_tab, self.dorcha_tab):
            try:
                tab.reset_for_new_game()
            except Exception:  # noqa: BLE001 — 한 탭 실패가 나머지 초기화를 막지 않게
                _cap_log.exception("게임 재시작 초기화 실패: %s", type(tab).__name__)

    # ---- 해외(영문 제목) 클라이언트 안내(사용자 결정 11-18) — 차단 없음, 처음 볼 때 한 번 ----
    # 북미(영문 제목) 클라이언트 경고(사용자 결정 11-18 — 자동 차단 폐기, 안내만 강화). '문의하기로 게임 화면 보내기' 권유는 뺌(실행을 권하게 됨).
    OVERSEAS_KO = ("한국 서버 전용 애드온이에요. 북미(NA) 클라이언트에서 애드온을 켠 채 보안 프로그램에 게임이 끊긴 사례가 있어요. "
                   "계정 보호를 위해 북미에서는 애드온을 끄고 플레이해 주세요.")
    OVERSEAS_EN = ("This addon is for the Korean server only. NA players have been disconnected by the anti-cheat while it "
                   "was running. To keep your account safe, please close the addon while playing on NA.")
    OVERSEAS_TRAY_TITLE = "한국 서버 전용 · Korean server only"
    # Windows 트레이 알림 본문은 약 255자에서 잘려 영문은 줄인 문장(210자)
    OVERSEAS_TRAY = (OVERSEAS_KO + "\n" + "Korean server only. NA anti-cheat has disconnected players while it was running. "
                     "Please close the addon on NA.")

    def _check_overseas_client(self) -> bool:
        """앞에 있는 게임 창 제목이 북미(정확히 'Mabinogi')면 홈 맨 위 띠 + 트레이 알림 — 앱 실행마다 한 번. 보이면 True.
        판독·기능은 그대로 둔다(차단 없음). 예전 general.nonKoreanNoticeShown(한 번 보면 영구히 안 뜸)은 쓰지 않는다 —
        0.52.2 안내를 본 북미 사용자도 바뀐 경고를 봐야 한다(사용자 결정 11-18)."""
        if getattr(self, "_overseas_done", False):
            return False
        try:
            if not self._watcher.is_game_active():
                return False
            title, exe = self._watcher.foreground_info()
        except Exception:  # noqa: BLE001 — 안내용 확인 실패가 상태 틱을 막지 않게
            return False
        from ..system.window_watcher import is_game_title, is_overseas_title
        if not (is_overseas_title(title) and is_game_title(title, exe)):
            return False
        self._overseas_done = True  # 이번 실행에서는 다시 안 띄움
        _cap_log.info("[해외 클라이언트] 게임 창 제목 %r — 북미 경고(이번 실행 1회)", title)
        self.home_page.show_notice(self.OVERSEAS_KO, self.OVERSEAS_EN)
        if self._tray is not None:
            self._tray.showMessage(self.OVERSEAS_TRAY_TITLE, self.OVERSEAS_TRAY, app_icon(), 15000)
        return True

    # ---- 사용 기능 보고 featureUsage(계정 명세 3.4.2, 사용자 결정 11-18) ----
    _USAGE_EVERY = 5.0  # 초 — 상태만 훑으므로 가볍다(판독·캡처 없음)

    def _note_feature_usage(self, now: float | None = None) -> list[str]:
        """게임 실행 중·일시정지 아님일 때, 오늘 처음 동작한 기능 키를 featureUsage에 적는다. 새로 적은 키."""
        import time

        from .. import feature_usage
        now = time.monotonic() if now is None else now
        if now < getattr(self, "_usage_at", 0.0):
            return []
        self._usage_at = now + self._USAGE_EVERY
        if getattr(self, "_usage", None) is None:
            self._usage = feature_usage.Recorder(config.load_feature_usage, config.save_feature_usage)
        # 게임 실행 중 = 게임 프로세스(등록 사용자 — 약 1초마다 갱신, Windows) 또는 창 판정상 게임 창이 앞에 있음.
        # 프로세스 쪽은 등록된 gameExe가 있어야 잡혀서, 미등록(제목 폴백) 사용자는 영영 기록되지 않았다(QA 11-19).
        running = self._game_session.identity is not None or self._watcher.is_game_active()
        if not running or self._paused:
            return []
        try:
            return self._usage.observe(self._feature_usage_active(), game_running=running, paused=bool(self._paused))
        except OSError:
            _cap_log.warning("사용 기능 기록 실패", exc_info=True)
            return []

    def _feature_usage_active(self) -> set[str]:
        """지금 '동작 중'인 기능 키(명세 3.4.2 표). 화면 상태만 읽고 새로 판독하지 않는다 — 한 항목 실패는 그 키만 뺀다."""

        def shown(*widgets) -> bool:
            return any(w is not None and w.isVisible() for w in widgets)

        checks = {
            "buff": lambda: self.buff_controller is not None and self.buff_controller.item_count > 0,
            "debuff": lambda: (self.debuff_controller is not None and self.debuff_controller.item_count > 0
                               and self.debuff_overlay.isVisible()),
            "boss": lambda: self.boss_tab._cur_boss is not None,
            "halo": lambda: bool(getattr(getattr(self.boss_tab.halo_capture, "_clock", None), "armed", False)),
            "tuarim": lambda: (self.tuarim_tab.enable.isChecked()
                               and getattr(self.tuarim_tab, "_stable_value", None) is not None),
            "dorcha": lambda: self.dorcha_tab.enable.isChecked() and shown(self.dorcha_tab._overlay),
            "stat_bars": lambda: shown(*self.stat_bars_tab._overlays.values()),
            "skillbar": lambda: shown(*self.skillbar_tab._overlays.values()),
            "custom": lambda: self.custom_overlay_tab.enable.isChecked() and shown(*self.custom_overlay_tab._mgr._overlays),
            "cooldown": lambda: shown(*self.skillbar_tab.cooldown._overlays.values()),
            "boss_bar": lambda: shown(self.boss_tab.bar_section._overlay),
            "fps": lambda: (self.optimization_tools.panel is not None
                            and self.optimization_tools.panel.frames_toggle.isChecked()
                            and shown(self.optimization_tools._overlay)),
            "opt": lambda: self.optimization_tools.home_state()[0] == "적용 중",
            "cursor": lambda: self.cursor_fx.is_enabled(),
            "blackbox": lambda: (self.blackbox_tools.service is not None
                                 and self.blackbox_tools.service.status == "recording"),
            "alarm": lambda: self.alarm_tab.enable.isChecked() and any(a.enabled for a in self.alarm_tab.clock.alarms),
            "keywords": lambda: bool(self.party_tab._keywords),
            "pet": lambda: self.character_tools.pet_visible(),
            "character_voice": lambda: self.character_tools.voice_used_today(),
        }
        active = set()
        for key, check in checks.items():
            try:
                if check():
                    active.add(key)
            except Exception:  # noqa: BLE001 — 기록용 상태 확인 실패가 추적 틱을 막지 않게
                _cap_log.debug("사용 기능 상태 확인 실패: %s", key, exc_info=True)
        return active

    def _update_tracking_status(self) -> None:
        if self._closing or self._config_pending_restart:
            return
        self._maybe_retry_live_capture()
        self._check_game_process()
        self._note_feature_usage()
        self._check_overseas_client()
        self._update_tray_tooltip()
        self._update_blocked()
        self.buff_tab.set_status(*self._buff_status())
        self.buff_tab.set_favorites_info(*self._favorites_info())
        self._remember_favorites_separator()
        self.debuff_tab.set_status(*self._debuff_status())
        self._update_debuff_gate()
        # 사라짐 경고 가능 여부 안내. 방식과 무관하게 '디버프 영역에서 띠를 한 번이라도
        # 봤는지'(bar_ever_seen)로 표시한다 — 보스가 잠깐 없어도 "인식됨"을 유지해, 영역이
        # 맞는데도 "안 보여요"가 깜빡이던 문제를 없앤다. 1차에서도 동일하게 동작.
        self.debuff_tab.set_bar_status(
            self._debuff_engine.bar_ever_seen
            if self._debuff_engine is not None
            else False
        )
        if self._debuff_engine is not None:
            self.debuff_tab.set_gate_status(self._debuff_engine.gate_diagnostics)
        self._update_header_status()
        if self.home_visible():
            self.home_page.update_state(self._home_state())
        self._maybe_tick_update_check()

    def _maybe_tick_update_check(self) -> None:
        """업데이트 확인을 '항상 도는' 상태 타이머(700ms)에 얹는다.

        전용 업데이트 타이머가 모종의 이유로 안 돌아도(시작 중 모달에 막히거나 등)
        백그라운드 감지가 보장된다. 상태 타이머는 상태 라벨이 갱신되는 것으로 실제
        동작이 눈에 확인된다. 자체 60초 게이트로 과호출·로그 스팸을 막는다
        (_maybe_check_update의 30초 스로틀과 별개).
        """
        import time

        now = time.monotonic()
        if now - getattr(self, "_last_bg_update_tick", 0.0) >= 60.0:
            self._last_bg_update_tick = now
            self._maybe_check_update("주기")

    # 상태 줄(2026-10-27 B안): (문구, 색, 아이콘 종류). 앞 기호는 글꼴 따라 이모지로 바뀌어 그린 아이콘(status_icon)으로 대체.
    _WAITING_TEXT = ("추적 대기 — 화면 캡처 준비 중 (게임이 '전체화면'이면 '테두리 없는 창'"
                     "으로 바꿔 주세요 · 자동 재시도 중)")
    _INACTIVE_TEXT = "게임 비활성 — 마비노기 창을 맨 앞으로 두면 추적해요"

    def _buff_status(self) -> tuple[str, str, str]:
        from .. import blocked
        front = self._watcher.is_game_active()
        # 앱을 보고 있는 동안에도 마지막으로 본 이유를 그대로(게임이 뒤라고 '게임 비활성'으로 덮지 않음)
        reason = MainWindow._buff_blocked(self) if front or not getattr(self, "_blocked", None) else self._blocked.reason
        if reason is not None and (reason == blocked.MISSING or self.buff_controller is not None):
            return (blocked.REASONS[reason].todo, self._STATUS_WARN, "region")
        if not _feature_region("buff"):
            from .region_section import unplaced_text
            text = unplaced_text("buff", "영역 미지정 — 버프 판독 영역의 '직접 지정'을 먼저 하세요")
            return (text, self._STATUS_WARN if autofind_regions.place("buff") in (None, "missing") else self._STATUS_MUTED, "region")
        if self.buff_controller is None:
            return (self._WAITING_TEXT, self._STATUS_MUTED, "waiting")
        if not front:
            return (self._INACTIVE_TEXT, self._STATUS_MUTED, "inactive")
        if self._engine is not None and not self._engine.anchor_seen:
            return ("기준 버프 미검출 — 영역에 ⚓ 프리미엄 배틀 멤버십이 보이나요?", self._STATUS_WARN, "anchor")
        n = self.buff_controller.item_count
        if n:
            return (f"추적 중 — 버프 {n}개 표시", self._STATUS_OK, "ok")
        return ("추적 중 — 지금 표시할 버프 없음", self._STATUS_OK, "ok")

    def _remember_favorites_separator(self) -> None:
        """확정된 구분선 위치가 바뀌면 버프 영역 기준으로 저장(0.33.0) — 다음 실행은 어두운 맵 첫 프레임부터 그 선을 쓴다.
        상태 폴링(0.7초, UI 스레드)에서만 저장해 작업 스레드가 설정 파일을 쓰지 않는다."""
        reader = getattr(self._engine, "favorites", None)
        if reader is None:
            return
        separator = reader.separator
        if separator != getattr(self, "_saved_favorites_separator", "unset"):
            self._saved_favorites_separator = separator
            if separator is not None or config.load_favorites_separator() is not None:
                try:
                    config.save_favorites_separator(separator)
                except OSError:
                    pass

    def _favorites_info(self) -> tuple[str, str]:
        """즐겨찾기 영역 인식 줄(기획서 3.1.1): 칸 줄 수 · 등록한 버프 켜짐/꺼짐."""
        reader = getattr(self._engine, "favorites", None)
        if reader is None:
            return ("즐겨찾기 칸 확인 대기 — 추적이 시작되면 구분선을 찾아요", self._STATUS_MUTED)
        if reader.separator is None:
            return ("즐겨찾기 칸 없음 — 구분선이 없으면 전체를 목록으로 읽어요", self._STATUS_MUTED)
        rows = sorted(reader.rows.values(), key=lambda row: row.y)
        listed = " · ".join(f"{self.buff_tab._display_name(row.buff_id)}({'켜짐' if reader.on.get(row.buff_id) else '꺼짐'})"
                            for row in rows)
        count = "?" if reader.row_count is None else reader.row_count
        text = f"즐겨찾기 칸 {count}줄 · 등록한 버프 {len(rows)}개"
        return (text + (f": {listed}" if listed else "") + " — 구분선 아래는 목록으로 읽어요", self._STATUS_OK)

    def _debuff_status(self) -> tuple[str, str, str]:
        if not _feature_region("debuff"):
            from .region_section import unplaced_text
            text = unplaced_text("debuff", "영역 미지정 — 디버프 판독 영역의 '직접 지정'을 먼저 하세요")
            return (text, self._STATUS_WARN if autofind_regions.place("debuff") in (None, "missing") else self._STATUS_MUTED, "region")
        if self.debuff_controller is None:
            return (self._WAITING_TEXT, self._STATUS_MUTED, "waiting")
        if not self._watcher.is_game_active():
            return (self._INACTIVE_TEXT, self._STATUS_MUTED, "inactive")
        n = self.debuff_controller.item_count
        if n:
            return (f"추적 중 — 안 걸린 디버프 {n}개 표시", self._STATUS_OK, "ok")
        return ("추적 중 — 표시할 디버프 없음", self._STATUS_OK, "ok")

    def _maybe_run_tour(self) -> None:
        """새 설치 첫 실행에만 첫 사용 안내 v3(needs_start_screen)."""
        from ..setup_state import needs_start_screen

        if not self.isVisible():
            return
        if not needs_start_screen():
            return
        first_run = not (config.load_general_flag("tourShown", False)
                         or config.load_general_flag("firstUseGuideShown", False))
        self._open_guide(first_run=first_run)

    def _maybe_show_release_notes(self) -> None:
        """버전이 바뀌었으면(마지막 본 버전 != 현재) 업데이트 노트를 띄운다.

        개발 빌드(0.0.0)·창 비표시·같은 버전은 건너뛴다. 이전엔 '투어 미노출=신규'로
        판단해 노트를 생략했는데, 투어 플래그가 환경마다 불안정해 기존 사용자에게도
        노트가 안 뜨는 원인이 됐다. 이제 그 게이트를 없애고, 진단 로그를 남긴다.
        """
        from ..version import __version__
        from .release_notes import ReleaseNotesDialog, notes_since

        if __version__ == "0.0.0":
            _notes_log.info("노트 생략: 개발 빌드(0.0.0)")
            return
        if not self.isVisible():
            _notes_log.info("노트 생략: 창이 아직 안 보임")
            return
        last_seen = config.load_last_seen_version()
        if last_seen == __version__:
            _notes_log.info("노트 생략: 이미 본 버전(%s)", last_seen)
            return
        body = notes_since(last_seen, __version__)
        config.save_last_seen_version(__version__)  # 재시도 방지로 먼저 기록
        _notes_log.info(
            "노트 판정: last_seen=%r cur=%s body=%d자 → %s",
            last_seen, __version__, len(body), "표시" if body else "내용없음",
        )
        if body:
            ReleaseNotesDialog(body, __version__, self).exec()

    def _replay_tour(self) -> None:
        if self._setup_busy() or self._config_pending_restart:
            return
        self._run_tour()

    def _run_tour(self) -> None:
        """단계별 설정과 구별되는 앱 둘러보기."""
        if self._setup_busy() or self._config_pending_restart:
            return
        self.creator_dialogue.dismiss()
        self._hide_home()  # 둘러보기는 탭 화면을 가리킨다
        if not self.isVisible():
            self.show()
        previous = getattr(self, "_tour", None)
        if previous is not None:
            previous.dismiss()
            self._tour = None
        from .tour_overlay import TourOverlay, TourStep

        entry = (self._tabs.currentWidget(), self._tracker_tabs.currentWidget(),
                 self._convenience_tabs.currentWidget())

        def go_tracker():
            self._open_setup_feature("buff")

        def go_buff_control(control):
            go_tracker()
            self._combat_pages["buff"].ensureWidgetVisible(control)

        def go_settings():
            self._hide_home()  # 다른 화면으로 가면 홈을 닫는다
            self._pages.setCurrentWidget(self._tabs)
            scroll = self._settings_scroll
            self._tabs.setCurrentWidget(scroll)
            settings_step.target = self.settings_tab.setup_btn
            settings_step.body = "‘설정 > 일반 > 안내 다시 보기’에서 첫 사용 안내와 앱 둘러보기를 다시 열 수 있어요."
            scroll.ensureWidgetVisible(settings_step.target)

        settings_step = TourStep(self.settings_tab.setup_btn, "다시 열기",
                                 "‘설정 > 일반 > 안내 다시 보기’에서 첫 사용 안내와 앱 둘러보기를 다시 열 수 있어요.",
                                 before=go_settings)

        def go_home():
            self._show_home(for_tour=True)

        def go_custom():
            self._open_setup_feature("custom")

        def go_tabs():
            self._hide_home()
            self._pages.setCurrentWidget(self._tabs)
            self._tabs.setCurrentWidget(self._tracker_tabs)

        def go_region():
            # 자리가 있으면 '영역 다시 지정' 버튼, 아직 없으면(펼친 영역 상자) 그 상자 — 숨은 버튼을 가리키지 않게
            section = self.buff_tab.region_section
            region_step.target = section.toggle if section.registered else section
            go_buff_control(region_step.target)

        region_step = TourStep(self.buff_tab.region_section.toggle, "위치가 틀릴 때",
                               "앱이 잘못 찾았으면 여기서 다시 찾거나 직접 맞출 수 있어요.", before=go_region)

        # 둘러보기 8단계(first-use-v3 3절)
        steps = [
            TourStep(self.home_page.combat_box, "기능 켜고 끄기",
                     "여기서 기능을 켜고 꺼요. 줄마다 지금 상태(동작 중·화면에 보이면 찾아요)가 보여요.", before=go_home),
            TourStep(self.home_page.rows["buff"], "세부 설정",
                     "줄을 누르면 그 기능 화면으로 가요. 알림 시간·소리·오버레이 크기를 바꿀 수 있어요.", before=go_home),
            region_step,
            TourStep(self.buff_tab.lock_btn, "오버레이 위치 잠금",
                     "오버레이를 원하는 곳에 옮긴 뒤 잠그면 클릭이 게임으로 통과해요.",
                     before=lambda: go_buff_control(self.buff_tab.lock_btn)),
            TourStep(self._tracker_tabs.tabBar(), "직접 고르는 기능",
                     "게임 화면 일부를 따로 띄우는 커스텀 오버레이와 메모는 원하는 곳을 직접 골라 써요.", before=go_custom),
            TourStep(self._tabs.tabBar(), "그 밖의 기능",
                     "파티 모집·편의기능(계산기·그림대화 만들기)·최적화·블랙박스도 둘러보세요.", before=go_tabs),
            TourStep(self._combat_status, "잠깐 쉬기",
                     "잠시 쉬고 싶다면 상단의 「● 전투 보조: 켜짐」을 눌러주세요. 전투 보조의 오버레이와 소리 알림만 멈추고, 다시 누르면 이어서 사용할 수 있어요.", before=go_tracker),
            settings_step,
        ]

        def done():
            self._tour = None
            config.save_general_flag("tourShown", True)
            if self._closing or self._config_pending_restart or not self.isVisible():
                return
            self._hide_home()  # 1·2단계는 홈을 가리킨다 — 둘러보기 전 화면으로
            self._pages.setCurrentWidget(self._tabs)
            self._tracker_tabs.setCurrentWidget(entry[1])
            self._convenience_tabs.setCurrentWidget(entry[2])
            self._tabs.setCurrentWidget(entry[0])

        self._tour = TourOverlay(self, steps, on_done=done)
        self._tour.start()

    def _maybe_prompt_game_window(self) -> None:
        """게임 창 인식이 안 돼 있으면 시작 시 '등록' 팝업을 띄운다(자동 찾기·오버레이에 필수).

        창이 보일 때만(트레이 시작 아님) + Windows + 아직 미등록일 때. 등록되기 전까지는
        매 실행 안내한다('다시 묻지 않기' 영구 숨김은 없앴다 — 이번 건너뛰기는 팝업의 '나중에').
        """
        import sys

        if not self.isVisible():
            return  # 트레이로 시작 등 창이 없으면 팝업도 생략
        if sys.platform != "win32":
            return  # 맥/리눅스는 포그라운드 개념이 없어(항상 활성) 불필요
        if config.load_game_exe():
            return  # 이미 등록됨 → 더 안 묻는다
        # '게임 창 인식'은 자동 찾기·오버레이 정확도에 필요(필수)하므로, 등록되기 전까지는
        # 매 실행 시 안내한다('다시 묻지 않기' 영구 숨김은 제거). 이번 실행 건너뛰기는 '나중에'.

        from .game_window_dialog import GameWindowDialog

        dlg = GameWindowDialog(self._watcher, self)
        dlg.exec()
        self.settings_tab.refresh_game_label()  # 지정했으면 설정 라벨도 갱신

    # 업데이트 확인 최소 간격(초). 포커스 얻을 때마다 확인하되 이 간격으론 과호출 방지.
    # 활성화(앱으로 돌아옴) 시 확인의 최소 간격. 너무 길면(2~3분) 자주 들락거리는
    # 실사용에서 돌아올 때마다 스로틀에 막혀 '포커스 확인'이 무용지물이 된다(로그로 확인).
    # 30초면 빠른 alt-tab 연타만 묶고, 30초 지나 돌아오면 바로 최신을 확인한다.
    _UPDATE_CHECK_MIN_GAP = 30.0

    def _maybe_check_update(self, reason: str = "?") -> None:
        """백그라운드로 새 버전 확인(시작 시·주기·창 활성화 시). 실패는 조용히 무시.

        여러 계기에서 호출되므로 최소 간격으로 스로틀한다(짧은 간격 중복 호출 무시).
        진단 로그: 어떤 계기로 호출됐고, 스로틀에 막혔는지, check_latest가 뭘 받았는지
        남겨 '릴리스~감지 지연'의 실제 원인(이벤트 미발생/스로틀/raw 전파 지연)을 가린다.
        """
        import threading
        import time

        from ..system import updater

        if not updater.can_update():
            _up_log.info("업데이트 확인 안 함(%s): 배포본 아님", reason)
            return
        now = time.monotonic()
        gap = now - getattr(self, "_last_update_check", 0.0)
        if gap < self._UPDATE_CHECK_MIN_GAP:
            _up_log.debug(  # 자주 울려 DEBUG(버그리포트 버퍼엔 남고 평소엔 조용히)
                "업데이트 확인 건너뜀(%s): %.0f초 전 확인함(스로틀 %.0f초)",
                reason, gap, self._UPDATE_CHECK_MIN_GAP,
            )
            return
        self._last_update_check = now
        _up_log.info("업데이트 확인 시작(%s)", reason)

        def work() -> None:
            from ..version import __version__

            try:
                info = updater.check_latest()
            except Exception as exc:  # noqa: BLE001 — 확인 실패는 무시(진단만 남김)
                _up_log.info("업데이트 확인 예외(%s): %r", reason, exc)
                return
            if info:
                _up_log.info("업데이트 확인 결과(%s): 새 버전 %s", reason, info.get("version"))
                self._update_found.emit(info)  # UI 스레드로 전달 → 배너
            else:
                _up_log.info("업데이트 확인 결과(%s): 새 버전 없음(현재 %s)", reason, __version__)

        threading.Thread(target=work, daemon=True).start()

    def _on_update_found(self, info: dict) -> None:
        ver = str(info.get("version", "?"))
        self._pending_update = info
        self.show_update_banner(ver)
        # 처음 감지한 버전일 때만 토스트+소리(주기 확인이 같은 버전을 반복해도 1회만).
        if ver != getattr(self, "_announced_update", None):
            self._announced_update = ver
            from .notifier import play_update_sound
            from .toast import show_toast

            # 토스트 클릭 → 창을 띄워(트레이·최소화 상태에서도) [지금 업데이트]를 누를 수 있게.
            show_toast(
                "새 버전 v" + ver,
                "눌러서 앱을 열고 상단의 [지금 업데이트]로 받으세요",
                6000,
                on_click=self._show_from_tray,
            )
            play_update_sound()

    def _on_update_clicked(self) -> None:
        """A안 상태 화면에서 비동기 다운로드·교체 후 재실행한다.

        성공 시 종료하고 실패 시 본 창을 복원한다. 일반 시작과 화면은 공유하지만
        수동 업데이트에서는 대사 타이핑 없이 실제 상태·퍼센트만 표시한다.
        """
        import threading

        from PySide6.QtWidgets import QMessageBox

        from ..system import updater
        from .update_splash import UpdateSplash

        info = self._pending_update
        if not info or getattr(self, "_update_splash", None) is not None:
            return

        ver = info.get("version", "?")
        import time
        retry_until = getattr(self, "_update_retry_until", None)
        if retry_until is None and QMessageBox.question(
            self, "업데이트",
            f"새 버전 v{ver} 을(를) 받아 교체하고 다시 시작해요.\n진행할까요?",
        ) != QMessageBox.StandardButton.Yes:
            return

        # 교체 helper를 시작하기 전에 접수된 저장/복구를 마친다.
        # 다운로드 thread에서 Qt/blackbox 상태를 만지지 않는다.
        if not self.blackbox_tools.prepare_close():
            capture_only = getattr(self.blackbox_tools, "closing_capture_only", lambda: False)()
            if capture_only and (retry_until is None or time.monotonic() < retry_until):
                # 녹화 중지만 진행 중: 다시 묻지 않고 잠시 뒤 자동으로 이어서 업데이트한다(0.14.1).
                self._update_retry_until = retry_until or time.monotonic() + 15
                QTimer.singleShot(200, self._on_update_clicked)
                return
            self._update_retry_until = None
            QMessageBox.information(self, '업데이트 대기',
                '블랙박스 저장·정리가 끝난 뒤 지금 업데이트를 다시 눌러 주세요.')
            return
        self._update_retry_until = None
        # 업데이트 교체 전에 FPS 수집기를 정리한다. 남겨 두면 새 버전이 이전 세션 정리(pending) 때문에
        # FPS 표시를 복원하지 못했다(0.14.1). 저장된 표시 설정(frameMeter.display)은 바꾸지 않는다.
        tools = getattr(self, "optimization_tools", None)
        if tools is not None and getattr(tools, "frames", False):
            tools.stop_frames()

        splash = UpdateSplash(ver)
        splash.center_on_screen()
        splash.show()
        self._update_splash = splash  # 재생 중 GC 방지(모듈 아닌 self에 보관)
        self.hide()

        self._update_progress.connect(self._on_update_progress)
        self._update_result.connect(self._on_update_result)

        def work() -> None:
            try:
                new_path = updater.download(
                    info, progress_cb=lambda p: self._update_progress.emit(p)
                )
                splash.prepare_apply()
                updater.apply_update(new_path)  # 교체 + 새 exe 실행
            except updater.RelaunchError as exc:
                # 설치는 끝났다. 새 버전을 자동으로 띄우지 못했을 뿐이라 다시 실행 안내 후 종료.
                self._update_result.emit(True, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 — 사용자에게 사유 표시
                self._update_result.emit(False, str(exc))
                return
            self._update_result.emit(True, "")

        threading.Thread(target=work, daemon=True).start()

    def _on_update_progress(self, pct: int) -> None:
        splash = getattr(self, "_update_splash", None)
        if splash is not None:
            splash.download_progress(pct)

    def _on_update_result(self, ok: bool, msg: str) -> None:
        from PySide6.QtWidgets import QMessageBox

        # 재시도(실패 후 다시 클릭) 시 신호가 중복 연결되지 않게 정리.
        for sig in (self._update_progress, self._update_result):
            try:
                sig.disconnect()
            except (TypeError, RuntimeError):
                pass
        splash = getattr(self, "_update_splash", None)
        if splash is not None:
            splash.close()
            self._update_splash = None
        if ok:
            if msg:  # 설치는 됐지만 새 버전을 자동으로 시작하지 못함(관리자 승인 거부 등)
                QMessageBox.information(
                    self, "업데이트 설치 완료",
                    f"새 버전을 설치했어요. {msg}\n앱을 다시 실행해 주세요.",
                )
            # 새 exe 가 이미 떠 있으니 현재(구버전) 프로세스는 완전히 종료.
            self._force_quit = True
            QApplication.quit()
            return
        # 실패 → 저장된 설정으로 새 녹화 실행을 준비하고 본 창을 복원.
        self.blackbox_tools.resume_after_update_failure()
        self.show()
        QMessageBox.warning(
            self, "업데이트 실패",
            f"업데이트에 실패했습니다.\n{msg}\n\n나중에 다시 시도해 주세요.",
        )

    # ---- 버프·디버프 오버레이(공용 부품 등록 — docs/overlay-host-spec.md 2단계 B) ----
    _BUFF_SECTIONS = {"buff": "buffTracker", "debuff": "debuffTracker"}

    def _register_buff_overlays(self) -> None:
        """창마다 한 번만 등록. 추적을 다시 시작하면 컨트롤러가 새로 만들어지므로 내용·앞 창은 '지금 컨트롤러'에서 읽는다."""
        from .. import setup_state
        from .overlay_host import COMBAT, LockStore, PosStore, Slot, host

        self._buff_locks = {"buff": False, "debuff": False}  # start()에서 저장값으로
        # 켜짐 판단용 저장 영역 — 추적을 (다시) 시작할 때마다 다시 읽음(0.25초 판단이 설정 파일을 읽지 않게)
        self._buff_regions = {key: config.load_capture_region(s) for key, s in self._BUFF_SECTIONS.items()}

        from .use_switch import switchable

        def slot(key, label, overlay, tab, **kw):
            section = self._BUFF_SECTIONS[key]

            def controller():
                return getattr(self, key + "_controller")

            def load():
                state = config.load_overlay_state(section)
                return QPoint(int(state["x"]), int(state["y"])) if state and "x" in state and "y" in state else None

            def front():
                c = controller()
                return c.front if c is not None else (self._watcher.is_game_active(), self._watcher.is_self_active())

            host().register(Slot(
                key, label, COMBAT, overlay=overlay,
                lock=LockStore(lambda: self._buff_locks[key], lambda locked: self._save_buff_lock(key, tab, locked)),
                pos=PosStore(load, lambda _point: self._save_overlay(key)),
                active=lambda: setup_state.enabled_now(key, self._buff_regions[key]) and tab.window_on(),
                content=lambda: controller() is not None and controller().item_count > 0,
                edit_enabled=lambda: setup_state.enabled(key), set_used=tab.set_used_in_edit,
                set_ok=lambda: switchable(key), edit_hint=tab.edit_hint,
                edit_sample=tab.window_on, front=front, **kw))

        slot("buff", "버프 목록", self.buff_overlay, self.buff_tab)
        slot("debuff", "디버프 목록", self.debuff_overlay, self.debuff_tab,
             boss_gate=lambda: getattr(self.__dict__.get("_debuff_gate"), "visible", True))

    def _reload_buff_region(self, key: str) -> None:
        self._buff_regions[key] = config.load_capture_region(self._BUFF_SECTIONS[key])
        self._refresh_buff_overlay(key)

    @staticmethod
    def _refresh_buff_overlay(*keys) -> None:
        from .overlay_host import host
        host().refresh(*keys)

    def _save_buff_lock(self, key: str, tab, locked: bool) -> None:
        """화면 편집 끝내기 — 탭 버튼과 같은 길로(버튼 모양·저장)."""
        tab.set_lock_state(bool(locked))

    def _apply_lock(self, key: str, locked: bool) -> None:
        self._buff_locks[key] = bool(locked)
        self._refresh_buff_overlay(key)
        self._save_overlay(key)

    def _save_overlay(self, key: str) -> None:
        """자리 + 잠금 설정값. 창의 locked는 읽지 않는다(숨은 동안 부품이 잠금 모양으로 둠)."""
        if self._restoring or self._booting or self._config_pending_restart:
            return
        pos = getattr(self, key + "_overlay").pos()
        config.save_overlay_state(pos.x(), pos.y(), self._buff_locks[key], self._BUFF_SECTIONS[key])

    def _restore_overlay(self, key: str, tab) -> None:
        self._restoring = True
        try:
            overlay = getattr(self, key + "_overlay")
            overlay.set_items([])  # 플레이스홀더 크기 확정
            state = config.load_overlay_state(self._BUFF_SECTIONS[key])
            if state and "x" in state and "y" in state:
                overlay.move(int(state["x"]), int(state["y"]))
            tab.set_lock_state(bool(state.get("locked")) if state else False)  # 버튼 동기화 + lock_toggled(→ 잠금 값)
        finally:
            self._restoring = False

    def _on_overlay_lock(self, locked: bool) -> None:
        self._apply_lock("buff", locked)

    def _save_overlay_state(self) -> None:
        self._save_overlay("buff")

    def _on_debuff_lock(self, locked: bool) -> None:
        self._apply_lock("debuff", locked)

    def _save_debuff_overlay_state(self) -> None:
        self._save_overlay("debuff")

    def _refresh_character_access(self) -> None:
        """캐릭터 베타(11-24): 모든 사용자에게 캐릭터 탭(설정 바로 앞)·펫·인사, 알림 목소리는 캐릭터 탭에서만 고름(설정 줄 숨김).
        제작자만 카드 아래 호감도 바·퀘스트·조절 칸(로그인 바뀔 때 다시 판정)."""
        from ..feature_access import is_creator
        try:
            creator = bool(is_creator())
        except Exception:  # noqa: BLE001 — 판정 실패는 비제작자로
            creator = False
        tabs = self._tabs
        if tabs.indexOf(self._character_scroll) < 0:
            tabs.insertTab(tabs.indexOf(self._settings_scroll), self._character_scroll, "동행")
        self.settings_tab.set_voice_visible(False)
        self.character_tab.set_creator(creator)
        self.character_tools.set_enabled(True)
        self._refresh_minigame_access(creator)

    def _refresh_minigame_access(self, creator: bool) -> None:
        """미니게임 탭(제작자 전용, docs/minigame-spec.md) — 동행과 설정 사이. 제작자가 아니면 탭도 창도 만들지 않는다."""
        if creator == (self.minigame_tab is not None):
            return
        if creator:
            from .minigame_play import MinigamePlay
            from .minigame_request import MinigameRequest
            from .minigame_tab import TITLE, MinigameTab
            self.minigame = MinigamePlay(
                front=lambda: (self._watcher.is_game_active(), self._watcher.is_self_active()),
                game_area=lambda: self._game_window()[1],
                home_area=lambda: self.screen().availableGeometry(), parent=self)
            self.minigame_request = MinigameRequest(self.minigame, self.character_tools, self)
            self.minigame_tab = MinigameTab(self.minigame, self.minigame_request)
            self._tabs.insertTab(self._tabs.indexOf(self._settings_scroll), self.minigame_tab, TITLE)
        else:
            tab, play, request = self.minigame_tab, self.minigame, self.minigame_request
            self.minigame_tab = self.minigame = self.minigame_request = None
            request.shutdown()   # 띄워 둔 !·부탁 말풍선부터 거둠
            request.deleteLater()
            self._tabs.removeTab(self._tabs.indexOf(tab))
            play.shutdown()
            tab.deleteLater()
            play.deleteLater()
        self._apply_tab_styles()

    def _tail_anchor(self):
        """최적화·블랙박스 탭을 끼울 자리(그 앞에) — 캐릭터 탭(없으면 설정)."""
        page = getattr(self, "_character_scroll", None)
        return page if page is not None and self._tabs.indexOf(page) >= 0 else self._settings_scroll

    def start(self) -> None:
        """탐지/폴링 시작. 실제 앱 실행(main)에서만 호출한다(스크린샷 렌더 땐 미호출)."""
        if self._closing or self._config_pending_restart or self._started:
            return
        self._started = True
        self.creator_dialogue.start()
        self.character_tools.start()  # 그날 처음 켜기 호감도 +3, 펫 띄우기·인사
        from ..system import autostart

        # 자동실행: 저장된 '의도'대로 현재 exe에 강제 동기화(신버전 실행=자동실행 대상).
        # 기존 사용자(의도 미저장)는 현재 작업 상태를 의도로 이어받아 한 번 저장한다.
        intent = config.load_autostart_intent()
        if intent is None:
            intent = autostart.is_enabled()
            config.save_autostart_intent(intent)
        if autostart.reconcile(intent) is False:
            # 등록·해제 실패를 로그에만 남기면 사용자는 자동 실행이 왜 안 되는지 알 수 없다.
            from .toast import show_toast

            show_toast(
                "자동 실행 설정 실패",
                "관리자 권한이 없어 Windows 시작 시 자동 실행을 맞추지 못했어요. "
                "앱을 관리자 권한으로 다시 실행해 주세요.",
                8000,
            )
        self.party_tab.start_polling()
        self._restore_overlay("buff", self.buff_tab)
        self._restore_overlay("debuff", self.debuff_tab)
        self._restore_memo()
        self._start_buff_tracking()
        self._start_debuff_tracking()
        self._maybe_check_update("시작")
        # 타이머들을 모달(게임창 안내/투어)보다 '먼저' 시작한다. 안 그러면 그 모달이
        # exec()로 열려 있는 동안 start()가 그 줄에서 멈춰, 주기 업데이트 확인·상태 갱신
        # 타이머가 영영 시작되지 않는다(자동실행 직후 등 '백그라운드 감지 안 됨'의 원인).
        # 모달 exec() 중에도 이미 start()된 타이머는 그 이벤트 루프에서 계속 돈다.
        # 진단 상태 한 줄(추적 중/게임 비활성/영역 미지정 등) 주기 갱신.
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(700)
        self._status_timer.timeout.connect(self._update_tracking_status)
        self._status_timer.start()
        self._update_tracking_status()
        # 실행 중 업데이트 감지: 시작 1회·창 활성화 외에, 위 상태 타이머(_maybe_tick_
        # update_check)가 60초마다 확인한다. 전용 타이머 대신 '항상 도는' 상태 타이머에
        # 얹어, 시작 중 무엇이 막아도 백그라운드 감지가 보장되게 한다(캐시무효화로 최신 수신).
        # 모달 안내는 타이머 시작 '뒤'에(위 이유). 이게 떠 있어도 감지는 계속 돈다.
        # 노트·투어는 창이 '실제로 처음 보일 때'(showEvent) 띄운다. start()는 window.show()
        # '전'에 불리고(진입점 순서), 트레이로 시작하거나 업데이트 후 재실행되는 등 경로가
        # 다양해, start() 시점에 쏘면 isVisible=False라 놓친다. showEvent 로 옮겨 어느
        # 경로든 창이 보이는 순간 한 번 확실히 뜨게 한다.
        self._booting = False  # 부팅 끝 — 이제부터 사용자 변경을 저장

    def showEvent(self, event) -> None:
        """창이 처음 보일 때 업데이트 노트·온보딩 투어를 한 번 띄운다.

        최소화→복원 등으로 여러 번 불리므로 플래그로 1회만. 이벤트 루프로 한 틱 미뤄
        창이 완전히 뜬 뒤 그 위에 올라오게 한다.
        """
        super().showEvent(event)
        if getattr(self, "_post_show_done", False) or self._booting:
            return
        self._post_show_done = True
        QTimer.singleShot(0, self._on_first_shown)

    def _on_first_shown(self) -> None:
        if self._closing or self._config_pending_restart:
            return
        self._maybe_show_release_notes()  # 버전 바뀌었으면 업데이트 노트
        self._maybe_run_tour()  # 단계별 베타 준비 안내
        self._account.start()  # 로그인했으면 토큰 새로 받기·설정 동기화(작업 스레드)

    def _compute_tracking(
        self, catalog
    ) -> tuple[
        list[str],
        dict[str, bool],
        dict[str, int],
        dict[str, int | None],
    ]:
        """저장 설정으로 (순서, 지속시간, 1차초, 2차초[없으면 None])를 만든다."""
        catalog_by = {b.id: b for b in catalog}
        saved = {s.id: s for s in config.load_buff_settings()}

        order: list[str] = []
        for s in config.load_buff_settings():
            if s.id in catalog_by and s.id != ANCHOR_ID and not s.hidden:
                order.append(s.id)
        for b in catalog:
            if b.id != ANCHOR_ID and b.id not in order:
                if b.id in saved:
                    if not saved[b.id].hidden:
                        order.append(b.id)
                elif b.id not in DEFAULT_HIDDEN_BUFFS:  # 처음 보는 버프: 기본 표시 꺼짐 목록이면 숨김으로 시작
                    order.append(b.id)

        show_duration = {
            b.id: (saved[b.id].show_duration if b.id in saved else True)
            for b in catalog
        }
        alert_before = {
            b.id: (saved[b.id].alert.before_sec if b.id in saved else 30)
            for b in catalog
        }
        # 2차 알림 기준초: '종료 알림'+'2차 알림'을 모두 켠 버프만, 아니면 None(없음).
        alert_before2 = {
            b.id: (
                saved[b.id].alert.before_sec2
                if (
                    b.id in saved
                    and saved[b.id].alert.enabled
                    and saved[b.id].alert.enabled2
                )
                else None
            )
            for b in catalog
        }
        return order, show_duration, alert_before, alert_before2

    def _start_buff_tracking(self) -> None:
        """저장된 영역이 있으면 라이브 캡처(dxcam)로 버프 추적 시작(재시작 포함)."""
        if self._closing or self._config_pending_restart:
            return
        if self.buff_controller is not None:
            self.buff_controller.stop()
            self.buff_controller = None
            self._engine = None

        from ..setup_state import enabled
        self._reload_buff_region("buff")
        if not enabled("buff"):
            return

        region = _feature_region("buff")
        if not region:
            return
        try:
            from .dpi import to_physical

            source = create_live_source(Region(*to_physical(region)))
        except ImportError:
            return  # dxcam 없음(맥/개발) → 라이브 미시작(정상)
        except Exception as exc:  # noqa: BLE001 — Windows에서 실제 실패 시 진단 로그
            _cap_log.error("버프 라이브 캡처 시작 실패: %s", exc)
            return

        catalog = available_catalog()
        catalog_by = {b.id: b for b in catalog}
        order, show_duration, alert_before, alert_before2 = (
            self._compute_tracking(catalog)
        )
        self._sound_ids = self._sound_enabled_ids()
        # 앵커 게이팅: 앵커(프리미엄 전투)가 보이는 프레임만 '정상'으로 보고,
        # 안 보이면 상태를 동결(내부 시계로 버팀)하다 다시 보이면 동기화한다.
        # 단 앵커가 영역에 애초에 없으면(한 번도 안 보이면) 게이팅하지 않아
        # 기존 동작과 동일 — 엔진 쪽 anchor_seen 안전장치가 처리한다.
        # 표시(오버레이 ON)된 버프 + 앵커만 매칭한다. 숨긴 버프까지 전부 매칭하면
        # 아이콘 탐지(매 틱)가 템플릿 수에 비례해 느려진다. 앵커는 프레임 게이팅에 필요.
        tracked_ids = self._detect_ids(order, catalog)
        tracked = [b for b in catalog if b.id in tracked_ids]
        self._buff_tracked_ids = tracked_ids  # 실행 중 '오버레이에 표시' 변경 시 비교(0.32.0)
        self._engine = BuffEngine(
            build_templates(tracked),
            order,
            anchor_id=ANCHOR_ID,
            show_duration=show_duration,
            alert_before=alert_before,
            alert_before2=alert_before2,
            favorites=True,  # 즐겨찾기 칸 함께 읽기(기획서 3.1.1 — 0.33.0 전체 공개, 구분선 없으면 예전과 같음)
            favorites_separator=config.load_favorites_separator(),  # 지난 실행에서 확인한 구분선(첫 프레임부터)
        )
        self.buff_controller = BuffController(
            self.buff_overlay,
            catalog_by,
            show_duration,
            on_alert=self._on_buff_alert,
            watcher=self._watcher,
            on_alert2=self._on_buff_alert2,
            on_change=lambda: self._refresh_buff_overlay("buff"),
        )
        self.buff_controller.set_order(order)
        self.buff_controller.set_warn_gone_ids(self._warn_gone_ids())
        # 사라짐 소리 + 동행 캐릭터 말풍선 '{buff} 빠졌어'(기획 12-02 — docs/pet-game-awareness-spec.md 5절)
        self.buff_controller.on_gone = lambda ids: self.character_tools.buff_gone(
            [self.buff_tab.bubble_name(bid) for bid in ids])
        self.buff_controller.set_paused(self._paused)  # 재생성 시 일시정지 상태 유지
        # 아이콘 생성/소멸을 빠르게 캐치(50ms=20fps). 시간 판독은 엔진이 throttle하고,
        # 매칭 대상도 표시된 버프만이라 비용이 낮아 이 주기가 감당된다.
        self.buff_controller.start(source, self._engine, interval_ms=50)

    @staticmethod
    def _detect_ids(order, catalog) -> set[str]:
        """판독할 버프 = 표시 중인 버프 + 앵커 + 표시를 꺼도 판독하는 버프(요새화 — 자기 줄 차지, 오버레이엔 안 나옴)."""
        return set(order) | {ANCHOR_ID} | {b.id for b in catalog if b.id in DETECT_ALWAYS_BUFFS}

    def _sound_enabled_ids(self) -> set[str]:
        """'종료 알림'과 '소리'를 모두 켠 버프 id 집합(알림 시 사운드 재생 대상). 표시를 끈 버프는 빼기 —
        판독만 하는 버프(요새화)가 숨김 상태에서 알림을 내지 않게."""
        return {
            s.id
            for s in config.load_buff_settings()
            if s.alert.enabled and s.alert.sound and not s.hidden
        }

    def _warn_gone_ids(self) -> set[str]:
        """'사라짐 경고'를 켠 버프 id 집합(사라지면 빨간 테두리+X+소리)."""
        return {s.id for s in config.load_buff_settings() if s.alert.warn_gone and not s.hidden}

    def _on_buff_alert(self, buff_ids) -> None:
        """엔진이 만료임박(1차) 알림을 올리면, 소리 켠 버프만 사운드 재생."""
        if self._paused:
            return
        to_play = [b for b in buff_ids if b in self._sound_ids]
        if to_play:
            self._notifier.alert(to_play)

    def _on_buff_alert2(self, buff_ids) -> None:
        """2차(막차) 알림 — 소리 켠 버프만 '연장2.mp3'(없으면 1차 폴백) 재생."""
        if self._paused:
            return
        to_play = [b for b in buff_ids if b in self._sound_ids]
        if to_play:
            self._notifier2.alert(to_play)

    def _on_tracking_changed(self) -> None:
        """순서·노출·지속시간·알림 변경을 실행 중 엔진에 즉시 반영(재시작 없이)."""
        if self._engine is None or self.buff_controller is None:
            return
        order, show_duration, alert_before, alert_before2 = (
            self._compute_tracking(available_catalog())
        )
        if self._detect_ids(order, available_catalog()) != getattr(self, "_buff_tracked_ids", None):
            # 0.32.0: '오버레이에 표시'를 바꾸면 재시작 뒤와 같게 — 끈 버프는 탐지 템플릿·알림·사라짐 경고에서 빠지고,
            # 켠 버프는 템플릿에 들어온다. 예전엔 실행 중엔 표시만 숨고 시작 때 만든 상태 기계로 알림이 계속 울렸다.
            self._start_buff_tracking()
            return
        self._engine.set_order(order)
        self._engine.set_show_duration(show_duration)
        self._engine.set_alert_before(alert_before)
        self._engine.set_alert_before2(alert_before2)
        self.buff_controller.set_show_duration(show_duration)
        self.buff_controller.set_order(order)
        self.buff_controller.set_warn_gone_ids(self._warn_gone_ids())
        self._sound_ids = self._sound_enabled_ids()

    def _on_catalog_changed(self) -> None:
        """버프 추가·삭제·아이콘 변경 → 템플릿 재구성을 위해 추적 재시작."""
        if self.buff_controller is not None:
            self._start_buff_tracking()

    # ---- 디버프 추적 ----
    def _debuff_order(self, catalog) -> list[str]:
        """저장 순서(숨김 제외) + 새 디버프. 등록 순서대로 표시."""
        catalog_by = {b.id: b for b in catalog}
        saved = {s.id: s for s in config.load_debuff_settings()}
        order: list[str] = []
        for s in config.load_debuff_settings():
            if s.id in catalog_by and not s.hidden:
                order.append(s.id)
        for b in catalog:
            if b.id not in order and (b.id not in saved or not saved[b.id].hidden):
                order.append(b.id)
        return order

    def _start_debuff_tracking(self) -> None:
        """저장된 디버프 영역이 있으면 라이브로 디버프 추적 시작(재시작 포함)."""
        if self._closing or self._config_pending_restart:
            return
        if self.debuff_controller is not None:
            self.debuff_controller.stop()
            self.debuff_controller = None
            self._debuff_engine = None

        from ..setup_state import enabled
        self._reload_buff_region("debuff")
        if not enabled("debuff"):
            return

        region = _feature_region("debuff")
        if not region:
            return
        try:
            from .dpi import to_physical

            source = create_live_source(Region(*to_physical(region)))
        except ImportError:
            return  # dxcam 없음(맥/개발) → 라이브 미시작(정상)
        except Exception as exc:  # noqa: BLE001 — Windows에서 실제 실패 시 진단 로그
            _cap_log.error("디버프 라이브 캡처 시작 실패: %s", exc)
            return

        catalog = available_debuff_catalog()
        catalog_by = {b.id: b for b in catalog}
        order = self._debuff_order(catalog)
        # 표시(숨기지 않은) 디버프만 매칭 — 버프와 동일하게 비용 절감.
        tracked = [b for b in catalog if b.id in set(order)]
        # 쿨다운 알림은 추적 중인 디버프만 센다(사용자 결정 12-17) → 따로 매칭에 넣지 않음.
        reference_ids = DebuffEngine.reference_ids(order)
        references = [b for b in catalog if b.id in reference_ids]
        gate_mode = self.debuff_tab.effective_gate_mode()
        self._debuff_engine = DebuffEngine(
            build_templates(tracked),
            order,
            gate_mode=gate_mode,
            reference_templates=build_templates(references),
        )
        self._debuff_engine.set_warn_gone_ids(self._debuff_warn_gone_ids())
        from ..detect import bar_scale
        self._debuff_engine.scale_fn = bar_scale.current
        self._debuff_engine.presence_fn = self.boss_tab.presence_signal  # 사라짐 경고·쿨다운 빈틈이 같은 신호를 씀
        mode = getattr(self.debuff_tab, "effective_display_mode", lambda: "missing")()
        self._debuff_engine.set_display_mode(mode)  # 0.45.0부터 모든 사용자(기본 안 걸린 것)
        from .. import feature_access
        if feature_access.is_creator():  # 초 → 분으로 바뀌려는 판독 자동 저장(제작자 진단, QA f5ba724)
            self._debuff_engine.on_time_suspect = save_debuff_time_suspect
        # 3차(percent): 보스 HP바 영역(보스패턴알림과 공유)을 따로 캡처해 넘긴다.
        bar_source = None
        if gate_mode in ("percent", "auto"):
            bar_region = _feature_region("boss")
            if bar_region:
                try:
                    from .dpi import to_physical

                    bar_source = create_live_source(Region(*to_physical(bar_region)))
                except ImportError:
                    bar_source = None  # dxcam 없음(맥/개발)
                except Exception as exc:  # noqa: BLE001
                    _cap_log.error("보스 바 라이브 캡처 시작 실패: %s", exc)
                    bar_source = None
        # 지속시간·알림·점멸 없음 → show_duration 전부 False.
        self.debuff_controller = BuffController(
            self.debuff_overlay,
            catalog_by,
            {b.id: False for b in catalog},
            on_alert=self._on_debuff_gone,  # 디버프 떨어짐 확정 → 사라짐 경고음
            watcher=self._watcher,
            name="디버프",
            on_change=lambda: self._refresh_buff_overlay("debuff"),
        )
        self.debuff_controller.set_paused(self._paused)  # 재생성 시 일시정지 상태 유지
        # 보스에서 떨어진 디버프(재적용 필요)를 빨리 캐치하도록 150ms 주기.
        # 표시한 것만 매칭이라 비용은 낮다(시간 판독도 없음).
        self.debuff_controller.start(
            source, self._debuff_engine, interval_ms=150, bar_source=bar_source
        )

    # ---- 디버프 오버레이: 보스바가 보일 때만(2026-11-06) ----
    def _debuff_gate_wants_presence(self) -> bool:
        """보스 존재 판정이 필요한가 — 디버프 오버레이가 켜져 있고 '보스바가 보일 때만'이 켜졌을 때."""
        return (bool(getattr(self, "_debuff_boss_only", False)) and getattr(self, "debuff_controller", None) is not None
                and self.debuff_tab.window_on())

    def _boss_life(self) -> tuple:
        """동행의 보스 처치 판단(기획 12-23): (보스바 보임, 확정 HP). 영역 없음·정지·게임이 앞이 아니면(보스 탭이 판정을 쉼) 모름."""
        boss = self.boss_tab
        if not boss.presence_known() or self._paused or not self._watcher.is_game_active():
            return None, None
        present = bool(boss.is_boss_present())
        return present, boss.stable_hp() if present else None

    def _on_debuff_boss_only(self, on: bool) -> None:
        self._debuff_boss_only = bool(on)
        self._update_debuff_gate()

    def _update_debuff_gate(self) -> None:
        """상태 타이머(0.7초)마다: 보스바 신호 → 디버프 오버레이 창 보이기(탐지는 계속)."""
        import time

        from ..debuff_gate import DebuffOverlayGate
        gate = self.__dict__.get("_debuff_gate")
        if gate is None:
            gate = self._debuff_gate = DebuffOverlayGate()
        present = bool(self.boss_tab.is_boss_present()) if self._watcher.is_game_active() else None
        before = gate.visible
        visible = gate.update(time.monotonic(), enabled=bool(getattr(self, "_debuff_boss_only", False)),
                              registered=self.boss_tab.has_region(), present=present)
        if visible != before:
            self._refresh_buff_overlay("debuff")

    def _debuff_cooldown_ids(self) -> list[str]:
        return _debuff_cooldown_ids()

    def _on_debuff_tracking_changed(self) -> None:
        if self._debuff_engine is None:
            return
        order = self._debuff_order(available_debuff_catalog())
        if not self._debuff_engine.can_track(order + _debuff_cooldown_ids()):
            self._start_debuff_tracking()
            return
        self._debuff_engine.set_order(order)
        self._debuff_engine.set_warn_gone_ids(self._debuff_warn_gone_ids())

    def _on_boss_bar_region_changed(self) -> None:
        """보스 탭에서 보스 HP바 영역이 바뀜 → 디버프 3차가 쓰면 새 영역으로 재시작."""
        self.debuff_tab._refresh_method_ui()
        if not self._booting and self.debuff_tab.effective_gate_mode() in ("percent", "auto"):
            self._start_debuff_tracking()

    def _on_debuff_gate_mode(self, _mode: str) -> None:
        """탐지 방식(1/2/3차) 또는 보스 바 영역 변경 → 디버프 추적 재구성.

        3차(percent)는 '보스 바 영역' 캡처 소스를 따로 붙여야 하므로, 라이브 전환이 아니라
        _start_debuff_tracking으로 재시작한다(엔진·바 소스를 현재 설정으로 다시 만든다).
        """
        if not self._booting:
            self._start_debuff_tracking()

    def _on_debuff_display_mode(self, _mode: str) -> None:
        """표시 방식 전환 — 엔진은 그대로 두고 보이는 것만 바꾼다(다음 틱부터)."""
        if self._debuff_engine is not None:
            self._debuff_engine.set_display_mode(self.debuff_tab.effective_display_mode())

    def _debuff_warn_gone_ids(self) -> set[str]:
        """'사라짐 경고'를 켠 디버프 id 집합(보스에서 떨어지면 빨간 테두리+X+소리)."""
        return {s.id for s in config.load_debuff_settings() if s.alert.warn_gone}

    def _on_debuff_gone(self, _ids) -> None:
        """디버프 떨어짐 확정 → 디버프 사라짐 경고음(버프 사라짐과 다른 소리, 사용자 11-08 — 여러 개 동시 확정돼도 한 번)."""
        from .notifier import play_debuff_gone_sound

        play_debuff_gone_sound()

    def _on_debuff_catalog_changed(self) -> None:
        self._start_debuff_tracking()

    def _on_boss_debuff_region_changed(self) -> None:
        """보스 탭 자동 찾기가 디버프 영역을 지정 → 디버프 추적 재시작(모드 무관) + 표시 갱신."""
        self.debuff_tab.refresh_region_hint()
        if not self._booting:
            self._start_debuff_tracking()

    # ---- 메모 오버레이 ----
    def _apply_memo_region(self) -> None:
        """저장된 메모 영역에서 위치·너비를 적용. 높이는 내용에 맞춰 자동."""
        region = config.load_capture_region("memoTracker")
        self._memo_region = region
        from ..setup_state import memo_used
        self._memo_use = memo_used(config._read_local_config())
        self.memo_tab.use_switch.refresh()
        from .overlay_host import host
        if region:
            self.memo_overlay.resize(region["w"], region["h"])
        host().reload_position("memo")
        if region:
            self.memo_overlay.autosize()  # 높이는 내용에 맞춰(드래그 높이 무시)
        self.memo_tab._update_region_hint()
        host().refresh("memo")

    def _on_memo_region_picked(self) -> None:
        """메모 화면에서 자리를 지정함 = 쓰려는 것 → 사용도 켠다(다른 기능의 '직접 지정'과 같은 규칙)."""
        self._apply_memo_region()
        if self._memo_region is not None and not self._memo_use:
            self._set_memo_use(True)
        else:
            self.memo_tab.use_switch.refresh()

    def _set_memo_use(self, on: bool) -> None:
        """메모 사용 값(memoTracker.use) — 홈·메모 화면 제목 옆·화면 편집이 모두 여기로."""
        from .overlay_host import host
        from .use_switch import save_use
        if save_use("memo", on):
            self._memo_use = bool(on)
        self.memo_tab.use_switch.refresh()
        host().refresh("memo")
        if self.home_visible():
            self.home_page.update_state(self._home_state())

    def _on_memo_moved(self, _point=None) -> bool:
        """드래그로 옮긴 메모 위치를 저장(크기는 유지). 저장하지 않았으면 False."""
        if (self._restoring or self._booting or self._closing or self._config_pending_restart
                or config.load_capture_region("memoTracker") is None):
            return False
        pos = self.memo_overlay.pos()
        config.save_capture_region(
            pos.x(), pos.y(),
            self.memo_overlay.width(), self.memo_overlay.height(),
            "memoTracker",
        )
        self._memo_region = {"x": pos.x(), "y": pos.y(),
                             "w": self.memo_overlay.width(), "h": self.memo_overlay.height()}
        return True

    def _on_memo_lock(self, locked: bool) -> None:
        from .overlay_host import host
        self._memo_locked = bool(locked)
        host().refresh("memo")
        self._save_memo()

    def _on_memo_font(self, px: int) -> None:
        self.memo_overlay.set_font_size(px)
        self._save_memo()

    def _on_memo_text(self, md: str) -> None:
        self.memo_overlay.set_markdown(md)  # 입력 즉시 오버레이에 렌더
        self._save_memo()

    def _save_memo(self) -> None:
        if self._restoring or self._booting or self._config_pending_restart:
            return
        config.save_memo(
            self.memo_overlay.text(),
            self._memo_locked,
            self.memo_tab.font_spin.value(),
            bool(config.load_memo().get("enabled",True)),
        )

    def _register_memo_overlay(self) -> None:
        """메모 표시 규칙: 영역 등록 + 전체 재개 + 게임 포그라운드면 표시. 해제(편집) 상태면
        우리 앱에서도 표시(위치/입력). 보이기·잠금·자리는 공용 부품(overlay_host)이 맡는다."""
        from .. import setup_state
        from .overlay_host import CONVENIENCE, LockStore, PosStore, Slot, host

        def load():
            region = self._memo_region
            return QPoint(region["x"], region["y"]) if region else None

        host().register(Slot(
            "memo", "메모", CONVENIENCE, overlay=self.memo_overlay,
            lock=LockStore(lambda: self._memo_locked, self.memo_tab.set_lock_state),
            pos=PosStore(load, self._on_memo_moved),
            allowed=lambda: not self._closing and not self._config_pending_restart,
            active=lambda: self._memo_use and self._memo_region is not None, content=lambda: True,
            front=lambda: (self._watcher.is_game_active(), self._watcher.is_self_active()),
            edit_enabled=lambda: self._memo_use, set_used=self._set_memo_use,
            listed=lambda: self._memo_region is not None))   # 자리를 정한 적이 없으면 줄도 없음

    def _restore_memo(self) -> None:
        self._restoring = True
        try:
            self._apply_memo_region()
            memo = config.load_memo()
            locked = bool(memo.get("locked", False))
            self.memo_tab.set_lock_state(locked)  # 버튼 동기화 + 잠금 값
        finally:
            self._restoring = False

    # ---- 시스템 트레이 ----
    def _build_tray(self) -> QSystemTrayIcon | None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        tray = QSystemTrayIcon(app_icon(), self)
        tray.setToolTip(config.APP_NAME)
        tray.setContextMenu(self._build_tray_menu())
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        return tray

    def _build_tray_menu(self) -> QMenu:
        menu = QMenu()
        # 2026-10-27 사용자 결정: 맨 위 상태 줄(상단 배지와 같은 문구·색), 앞 점은 직접 그린 색 원. 아이콘 왼쪽 여백(렌더 선택).
        menu.setStyleSheet("QMenu::icon{margin-left:12px;}")
        self._tray_status_acts = []
        self._tray_status_sep = menu.addSeparator()
        menu.aboutToShow.connect(self._refresh_tray_menu)
        open_act = QAction("열기", self)
        open_act.triggered.connect(self._show_from_tray)
        # 글자가 상태를 말하므로 체크표시 대신 라벨을 토글(⏸ 정지 ↔ ▶ 다시 시작).
        self._pause_act = QAction("전투 보조 일시정지", self)
        self._pause_act.setToolTip(
            "전투 보조의 오버레이와 소리 알림을 잠시 멈춰요. 파티 모집 알림은 계속 받을 수 있어요."
        )
        self._pause_act.triggered.connect(lambda: self._set_paused(not self._paused))
        quit_act = QAction("종료", self)
        quit_act.triggered.connect(self._quit_from_tray)
        self._edit_act = QAction("화면 편집", self)  # 화면 편집 명세 2부: '열기' 아래(0.75.0부터 모두)
        self._edit_act.triggered.connect(self.start_screen_edit)
        self._edit_act.setVisible(self.screen_edit_allowed())
        menu.addAction(open_act)
        menu.addAction(self._edit_act)
        menu.addAction(self._pause_act)
        menu.addSeparator()
        menu.addAction(quit_act)
        return menu

    def _tray_status_lines(self) -> list[tuple[str, str, str]]:
        """트레이 상태 줄 (키, 문구, 색): 전투 보조는 항상, 블랙박스·최적화는 상단 배지가 보일 때만(같은 문구·색)."""
        import re
        text, color = self._overlay_status()
        lines = [("combat", text.removeprefix("● "), color)]
        for key, badge in (("blackbox", getattr(self, "_blackbox_badge", None)),
                           ("optimization", getattr(self, "_optimization_badge", None))):
            if badge is None or badge.isHidden() or not badge.text():
                continue
            found = re.search(r"color:\s*(#[0-9a-fA-F]{6})", badge.styleSheet())
            lines.append((key, badge.text().removeprefix("● "), found.group(1) if found else self._STATUS_MUTED))
        return lines

    @staticmethod
    def _dot_icon(color: str) -> QIcon:
        """메뉴 상태 줄 앞 색 원(글꼴의 ● 대신 직접 그림 — 이모지 글꼴 대체 방지)."""
        from PySide6.QtGui import QColor, QPixmap
        pixmap = QPixmap(32, 32)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(9, 9, 14, 14)
        painter.end()
        return QIcon(pixmap)

    def _refresh_tray_menu(self) -> None:
        """메뉴를 열 때 상태 줄을 새로 만든다(맨 위, 구분선 앞). 누르면 창을 열고 해당 탭으로."""
        if self._tray is None:
            return
        menu = self._tray.contextMenu()
        for act in self._tray_status_acts:
            menu.removeAction(act)
            act.deleteLater()
        self._tray_status_acts = []
        for key, text, color in self._tray_status_lines():
            act = QAction(self._dot_icon(color), text, menu)
            act.triggered.connect(lambda _=False, key=key: self._open_status_tab(key))
            menu.insertAction(self._tray_status_sep, act)
            self._tray_status_acts.append(act)

    def _open_status_tab(self, key: str) -> None:
        self._show_from_tray()
        if key == "blackbox":
            self.blackbox_tools._open_tab()
        elif key == "optimization":
            self.optimization_tools._open_tab()
        else:
            self._tabs.setCurrentIndex(0)  # 전투 보조

    def _update_tray_tooltip(self) -> None:
        """마우스 올림 툴팁: 앱 이름 + 보이는 상태 줄(줄바꿈). 바뀔 때만 설정한다."""
        if self._tray is None:
            return
        tip = "\n".join([config.APP_NAME] + [text for _key, text, _color in self._tray_status_lines()])
        if tip != getattr(self, "_tray_tip", None):
            self._tray_tip = tip
            self._tray.setToolTip(tip)

    def _tray_minimized_message(self) -> str:
        """트레이로 숨길 때 알림 본문: 실제로 계속 도는 것만 알린다."""
        running = []
        tools = getattr(self, "blackbox_tools", None)
        if getattr(getattr(tools, "service", None), "enabled", False):
            running.append("블랙박스 보관")
        badge = getattr(self, "_optimization_badge", None)
        if badge is not None and not badge.isHidden() and badge.text():
            running.append("최적화")
        lines = ["트레이로 최소화했어요."]
        if running:
            lines.append(f"{'과 '.join(running) if len(running) == 2 else running[0]}{'는' if running[-1] == '최적화' else '은'} 계속 동작해요.")
        lines.append("트레이 아이콘을 누르면 다시 열려요.")
        return "\n".join(lines)

    def _on_tray_activated(self, reason) -> None:
        # 트레이 아이콘 클릭·더블클릭 → 창 복귀
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._show_from_tray()

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        # 트레이 복원은 '사용자가 앱을 보려는' 명백한 신호. Windows는 백그라운드
        # 프로세스의 포그라운드 강탈을 막아 activateWindow()가 실제 활성화를 못 해
        # changeEvent(활성화)가 안 울릴 수 있으므로, 여기서 직접 업데이트 확인을 돈다.
        self._maybe_check_update("트레이복원")

    def _focus_party_tab(self) -> None:
        """파티 알림 토스트 클릭 → 창을 띄우고 파티 모집 탭으로 전환."""
        self._show_from_tray()
        self._hide_home()
        self._tabs.setCurrentWidget(self._party_scroll)

    def _quit_from_tray(self) -> None:
        self._force_quit = True
        self.close()

    # ---- 오버레이 일시정지(사냥 안 할 때 잠깐 끄기) ----
    # ---- 화면 편집(docs/screen-edit-mode-spec.md 2부, 0.75.0 모두 공개) ----
    def screen_edit_allowed(self) -> bool:
        return True  # 0.75.0 모두에게 공개(사용자 결정 12-20). 목록 안 제작자 전용 대상은 Target.allowed가 따로 가린다

    def _refresh_screen_edit_access(self) -> None:
        allowed = self.screen_edit_allowed()
        btn = getattr(self, "_edit_btn", None)
        if btn is not None and btn.isHidden() == allowed:
            btn.setVisible(allowed)
        act = getattr(self, "_edit_act", None)
        if act is not None:
            act.setVisible(allowed)
        editor = getattr(self, "screen_edit", None)
        if not allowed and editor is not None and editor.running:
            editor.finish()

    def start_screen_edit(self) -> None:
        if not self.screen_edit_allowed() or self._closing:
            return
        if getattr(self, "screen_edit", None) is None:
            from . import screen_edit_targets
            from .screen_edit import ScreenEdit
            self.screen_edit = ScreenEdit(lambda: screen_edit_targets.build(self),
                                          pause=lambda on: self._set_paused(on, quiet=True),
                                          is_paused=lambda: self._paused, screen_fn=self._screen_edit_geometry)
        self.screen_edit.start()

    def _screen_edit_geometry(self):
        """막을 띄울 모니터 = 게임 창이 있는 모니터(모르면 기본 모니터)."""
        from PySide6.QtCore import QRect
        screen = self._game_screen()
        return screen.geometry() if screen is not None else QRect(0, 0, 1920, 1080)

    @staticmethod
    def _shutdown_overlay_host():
        from .overlay_host import host as overlay_host
        overlay_host().shutdown()

    def _game_window(self):
        """(게임이 있는 QScreen, 게임 창 논리 QRect). 게임이 없으면 (None, None)."""
        from .dpi import window_logical
        try:
            rect = self._watcher.game_window_rect()   # 물리 px, 어느 모니터든(가려졌어도)
        except Exception:  # noqa: BLE001
            rect = None
        return window_logical(rect) if rect else (None, None)

    def _game_screen(self):
        """게임 창이 있는 모니터(모르면 기본 모니터)."""
        from PySide6.QtGui import QGuiApplication
        return self._game_window()[0] or QGuiApplication.primaryScreen()

    def _set_paused(self, paused: bool, *, quiet: bool = False) -> None:
        """사냥용 오버레이(버프·디버프·커스텀)를 끄거나(True) 다시 켠다(False).

        추적 스레드는 그대로 두고 표시·알림만 토글하므로, 다시 켜면 재시작 없이
        즉시 현재 상태가 보인다. 세션 한정(저장 안 함) — 재실행하면 항상 켜진 상태.
        모든 전투 표시·소리를 멈추고, FPS는 수집을 이어가며 표시만 숨긴다.
        """
        self._paused = paused
        self.optimization_tools.set_paused(paused)
        self.character_tools.set_paused(paused)  # 대사 목소리도 멈춤
        for c in (self.buff_controller, self.debuff_controller):
            if c is not None:
                c.set_paused(paused)
        self.custom_overlay_tab.set_paused(paused)
        self.stat_bars_tab.set_paused(paused)
        self.dorcha_tab.set_paused(paused)
        self.skillbar_tab.set_paused(paused)
        self.boss_tab.set_paused(paused)
        self.debuff_tab.cooldown.set_paused(paused)
        from .overlay_host import host as overlay_host
        overlay_host().set_paused(paused)  # 등록한 창은 부품이 한 번에
        self.buff_tab.party_alert.set_paused(paused)
        self.tuarim_tab.set_paused(paused)
        self.cursor_fx.set_paused(paused)
        self.harp_tab.set_paused(paused)
        if paused:
            for player in (self._notifier, self._notifier2):
                if player is not None:
                    player.stop()
            from .notifier import stop_warn_gone_sound
            stop_warn_gone_sound()
        tip = ("기존 설정에 따라 전투 보조의 표시와 알림을 다시 켜요." if paused else
               "전투 보조의 오버레이와 소리 알림을 잠시 멈춰요. 파티 모집 알림은 계속 받을 수 있어요.")
        # 트레이 라벨·툴팁 + 상단 상태 버튼 동기화(어느 쪽에서 눌러도 둘 다 반영).
        if getattr(self,'_pause_act',None) is not None:
            self._pause_act.setToolTip(tip)
            self._pause_act.setText("전투 보조 재개" if paused else "전투 보조 일시정지")
        self._update_header_status()
        self._update_tray_tooltip()
        from .toast import show_toast

        if quiet:  # 화면 편집이 판독을 잠깐 멈출 때는 알림 띄우지 않음
            return
        if paused:
            show_toast("전투 보조 일시정지", "전투 보조의 오버레이와 소리 알림을 잠시 껐어요.", 2500)
        else:
            show_toast("전투 보조 재개", "전투 보조를 재개했어요. 기존 설정에 따라 표시와 알림이 동작해요.", 2000)

    def _on_pause_hotkey(self) -> None:
        """오버레이 정지 단축키 눌림 — 게임 창이나 이 앱이 앞일 때만 Space와 같은 토글 + 화면 위 가운데 알약(2초).
        단축키 변경 창이 떠 있으면(그 창에서 누른 조합) 반응하지 않는다. 화면 편집 중에도 반응하지 않는다(편집이 정지를 쓰므로)."""
        from PySide6.QtWidgets import QApplication

        from .. import pause_hotkey
        from . import screen_edit
        from .blackbox_hotkey_dialog import HotkeyDialog
        if self._closing or screen_edit.active() or isinstance(QApplication.activeModalWidget(), HotkeyDialog):
            return
        if not pause_hotkey.should_toggle(self._watcher.is_game_active(), self._watcher.is_self_active()):
            return
        paused = not self._paused
        self._set_paused(paused, quiet=True)  # 토스트 대신 게임 위 알약(게임 화면을 보고 있으니)
        self._show_pause_notice(paused)

    def _show_pause_notice(self, paused: bool) -> None:
        from .. import pause_hotkey
        from .alarm_tab import _find_game_hwnd
        from .game_notice import GameNotice, screen_rect_for_hwnd
        if self._pause_notice is None:
            self._pause_notice = GameNotice(size="normal", show_ms=pause_hotkey.NOTICE_MS)
        hwnd = _find_game_hwnd()
        rect = screen_rect_for_hwnd(hwnd) if hwnd else None
        self._pause_notice.show_message(pause_hotkey.notice_text(paused, self.pause_hotkey.hotkey), screen_rect=rect)

    def _on_voice_pack_changed(self) -> None:
        """설정에서 알림 목소리 팩이 바뀌면 실행 중 재생기들을 새 팩으로 갱신(바로 적용)."""
        from .notifier import default_sound_map, second_sound_map

        if self._notifier is not None:
            self._notifier.set_sounds(default_sound_map())  # 버프 1차
        if self._notifier2 is not None:
            self._notifier2.set_sounds(second_sound_map())  # 버프 2차(막차)
        self.tuarim_tab.refresh_sound()
        # 파티 알림음은 보이스팩과 무관(기본 소리 고정)이라 갱신 불필요.

    def _on_account_ask(self, info: dict, reason: str) -> None:
        """서버에 저장된 설정이 있어요(새 PC·재설치·둘 다 바뀜·충돌) → 불러오기 / 이 PC 설정 쓰기."""
        if self._closing or self._config_pending_restart:
            return
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(self)
        box.setWindowTitle("설정 동기화")
        box.setText(account_ask_text(info, reason))
        load = box.addButton("불러오기", QMessageBox.ButtonRole.AcceptRole)
        keep = box.addButton("이 PC 설정 쓰기", QMessageBox.ButtonRole.ActionRole)
        # X·Esc = 아무것도 안 함(QA 866817b — RejectRole이던 '이 PC 설정 쓰기'로 처리돼 서버를 덮었다).
        # 보이지 않는 닫기 버튼을 Esc 버튼으로 두고, 이번 실행 동안 올리기를 멈춘다(다음 시작 때 다시 물음).
        closer = box.addButton(QMessageBox.StandardButton.Cancel)
        closer.hide()
        box.setEscapeButton(closer)
        box.exec()
        clicked = box.clickedButton()
        self._account.resolve("load" if clicked is load else "keep" if clicked is keep else None)

    def _on_account_applied(self, positions: bool) -> None:
        """서버 설정을 적용함 — 가져오기와 같게 저장을 막고 다시 켜기 안내."""
        if not positions:
            _log.info("[동기화] 화면 해상도가 달라 오버레이 위치는 이 PC 것을 그대로 씀")
        self.settings_tab._applied_restart("설정 동기화", "서버에 저장된 설정을 불러왔어요.")

    def _on_config_imported(self) -> None:
        """설정 가져오기·초기화·서버 설정 불러오기 직후: 종료 때 낡은 상태로 덮어쓰거나 동기화로 올리지 않게 막는다.
        이어서 _restart_app이 정상 종료 경로로 정리하고 자기 자신을 다시 실행한다."""
        self._config_pending_restart = True
        self.custom_overlay_tab.suspend_for_config_replacement()
        from .overlay_host import host
        host().refresh("memo")  # 다시 시작할 때까지 숨김
        self.first_use.setEnabled(False)

    def _restart_app(self, title: str, msg: str) -> None:
        """적용 뒤 바로 다시 켜기(0.46.0): 트레이 '종료'와 같은 정리(최적화 원복·블랙박스·오버레이 닫기) →
        closeEvent 끝에서 자기 자신을 다시 켜기 표시와 함께 실행. 새 프로세스는 이 프로세스가 끝날 때까지
        단일 인스턴스 자리를 기다린다. 개발 실행(exe 아님)은 다시 켤 수 없어 안내 문구로 대신한다."""
        from PySide6.QtWidgets import QMessageBox

        from ..system import updater
        if self._closing:
            return
        if not updater.can_relaunch_self():
            QMessageBox.information(self, title, f"{msg}\n\n개발 실행이라 자동으로 다시 켜지 않아요. 앱을 종료한 뒤 다시 실행하세요.")
            return
        _log.info("[다시 켜기] %s — 정리 뒤 다시 실행", title)
        self._relaunch_on_exit = True
        self._force_quit = True
        QTimer.singleShot(0, self.close)

    def _relaunch_after_cleanup(self) -> None:
        """정리를 마친 뒤 새 프로세스 실행. 실패하면(UAC 취소 등) 직접 다시 켜 달라고 안내한다."""
        from PySide6.QtWidgets import QMessageBox

        from ..system import updater
        try:
            updater.relaunch_self()
            _log.info("[다시 켜기] 새 프로세스 실행함")
        except Exception as exc:  # noqa: BLE001 — 설정은 이미 적용됨, 안내로 대신
            _log.warning("[다시 켜기] 실패: %s", exc)
            QMessageBox.information(None, "다시 켜기", RELAUNCH_FAILED_TEXT)

    def _close_wait(self, name: str, ok: bool) -> bool:
        """종료 앞쪽 prepare_close 대기 기록: [처음 기다린 시각, 다시 시도 횟수, 기다린 초]."""
        import time
        waits = self.__dict__.setdefault("_close_waits", {})
        now = time.perf_counter()
        if not ok:
            rec = waits.setdefault(name, [now, 0, 0.0])
            rec[1] += 1
            rec[2] = now - rec[0]
        elif name in waits:
            waits[name][2] = now - waits[name][0]
        return ok

    def _minimize_to_tray_enabled(self) -> bool:
        return self._tray is not None and config.load_general_flag(
            "minimizeToTray", True
        )

    def changeEvent(self, event) -> None:
        # 창을 앞으로 가져올 때(포커스 얻기) 새 버전 확인 — 실행 중 감지를 30분 주기만
        # 기다리지 않고, 사용자가 앱을 볼 때 바로 잡는다(_maybe_check_update가 스로틀).
        from PySide6.QtCore import QEvent

        if event.type() == QEvent.Type.ActivationChange:
            active = self.isActiveWindow()
            _up_log.debug("창 활성화 변경: active=%s", active)  # 자주 울려 DEBUG(버퍼엔 남음)
            if active:
                self._maybe_check_update("창활성화")
        super().changeEvent(event)

    def keyPressEvent(self, event) -> None:
        # Space: 오버레이 정지/시작 토글(오디오 앱처럼). 앱이 앞일 때만 — 키 이벤트는
        # 포커스 창에만 오므로 전역이 아니다(게임엔 아무 영향 없음, 읽기전용 철학 유지).
        # 입력칸(이름·키워드·메모 등)에 포커스면 글자가 먹히게 토글하지 않는다.
        from PySide6.QtCore import Qt

        if (
            event.key() == Qt.Key.Key_Space
            and not event.isAutoRepeat()
            and not self._is_text_input_focused()
        ):
            self._set_paused(not self._paused)
            event.accept()
            return
        super().keyPressEvent(event)

    @staticmethod
    def _is_text_input_focused() -> bool:
        """현재 포커스가 글자를 입력받는 위젯인가(그러면 Space는 그쪽에 양보)."""
        from PySide6.QtWidgets import (
            QAbstractSpinBox,
            QComboBox,
            QLineEdit,
            QPlainTextEdit,
            QTextEdit,
        )

        w = QApplication.focusWidget()
        if w is None:
            return False
        if isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)):
            return True
        return isinstance(w, QComboBox) and w.isEditable()

    def _restore_window_pos(self) -> None:
        """저장된 창 위치로 복원. 저장값이 없거나 연결된 화면 밖이면 주 화면 중앙에
        둔다(자동 업데이트 재실행 등으로 좌상단 0,0에 뜨던 문제 방지)."""
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QGuiApplication

        pos = config.load_window_pos()
        if pos is not None:
            r = QRect(pos["x"], pos["y"], self.width(), self.height())
            if any(s.availableGeometry().intersects(r) for s in QGuiApplication.screens()):
                self.move(pos["x"], pos["y"])
                return
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            g = screen.availableGeometry()
            self.move(
                g.x() + (g.width() - self.width()) // 2,
                g.y() + (g.height() - self.height()) // 2,
            )

    def _save_window_pos(self) -> None:
        if self._restoring or self._booting or self._config_pending_restart:
            return
        p = self.pos()
        try:
            config.save_window_pos(p.x(), p.y())
        except OSError:
            _log.warning('창 위치를 저장하지 못했습니다. 종료 정리를 계속합니다.', exc_info=True)

    def hideEvent(self, event) -> None:
        tour = getattr(self, "_tour", None)
        if tour is not None:
            self._tour = None
            tour.dismiss()
        super().hideEvent(event)

    # ---- 자동 찾기(0.45.0부터 모든 사용자·항상 켬, docs/first-use-v3-spec.md 4.1·6절) ----
    def _setup_autofind_v2(self) -> None:
        """앱 시작 때 한 번. 숨은 비상 값 config `autofind.disabled`가 true일 때만 꺼짐(저장 영역 그대로 — 예전 동작)."""
        from .. import autofind_regions, feature_access
        try:
            on = not config.load_autofind_disabled()
        except Exception:  # noqa: BLE001
            on = True
        try:
            fixed = config.load_autofind_fixed() if on else []
        except Exception:  # noqa: BLE001
            fixed = []
        autofind_regions.activate(on, fixed)
        autofind_regions.set_fixed_saver(config.save_autofind_fixed)
        autofind_regions.set_use_saver(config.save_autofind_v2_use)
        try:
            creator = feature_access.is_creator()
        except Exception:  # noqa: BLE001
            creator = False
        if not on:
            logging.getLogger("mabinogi_addon.autofind").warning("[자동 찾기] 비상 설정(autofind.disabled)으로 꺼짐 — 저장된 영역으로 읽어요")
            if creator:
                from .autofind_v2_section import AutofindV2Section
                self.settings_tab.attach_autofind_v2(AutofindV2Section(None))
            return
        from .. import setup_state
        from .autofind_v2_controller import AutofindV2Controller
        autofind_regions.set_use_values(setup_state.autofind_v2_use_values(), boss_extra=lambda: (
            self.stat_bars_tab.has_active_alert()
            or bool(getattr(getattr(self, "blackbox_tools", None), "wants_boss_presence", lambda: False)())))
        autofind_regions.subscribe(self._on_autofind_region)
        from .use_switch import refresh_use
        refresh_use()  # 화면은 자동 찾기보다 먼저 만들어짐 — 사용 값이 정해진 지금 제목 옆 스위치를 띄움
        for key, tab in (("buff", self.buff_tab), ("debuff", self.debuff_tab), ("boss", self.boss_tab),
                         ("halo_timer", self.boss_tab.halo_capture), ("skillbar", self.skillbar_tab),
                         ("stat_bars", self.stat_bars_tab)):
            tab.region_section.set_autofind_key(key)  # 탭 표시 '자동(v2)'
        resources = {"dorcha": self.dorcha_tab, "tuarim": self.tuarim_tab}
        autofind_regions.set_tab_use({key: tab.enable.isChecked for key, tab in resources.items()})
        for key, tab in resources.items():
            tab.enable.toggled.connect(lambda _on, key=key: self._on_resource_switch(key))
            tab._update_region_label()
        self.resource_tab.region_section.set_autofind_keys({"dorcha": "도르카", "tuarim": "투아림"})  # 맨 위 한 줄(접어도 보임)
        self._autofind_v2 = AutofindV2Controller(self._watcher, self._autofind_wanted, parent=self)
        if creator:  # 진단 구역은 제작자만(맨 아래 접힘)
            from .autofind_v2_section import AutofindV2Section
            self.settings_tab.attach_autofind_v2(AutofindV2Section(self._autofind_v2))
        self._autofind_v2.changed.connect(self._on_autofind_changed)
        self._autofind_v2.start()

    def _on_resource_switch(self, key: str) -> None:
        """도르카·투아림 스위치 → 위치 문구만 다시(찾기 엔진은 다음 확인 때 스위치를 읽음)."""
        from .region_section import refresh_autofind
        {"dorcha": self.dorcha_tab, "tuarim": self.tuarim_tab}[key]._update_region_label()
        refresh_autofind(key)

    def _on_autofind_changed(self) -> None:
        """찾기 상태가 바뀜 → 탭 '자동(v2)' 줄·홈 위치 상태 갱신(가벼운 화면 일만)."""
        from .region_section import refresh_autofind
        refresh_autofind()
        if self.home_visible():
            self.home_page.update_state(self._home_state())

    def _autofind_wanted(self, key: str) -> bool:
        """다시 찾기·나타나면 찾기는 켜진 기능만(사용 값, 2.1절). 0.5초마다 불려 설정 파일은 읽지 않는다."""
        from .. import autofind_regions
        if key == "stat_bars":
            return autofind_regions.wanted(key) and self.stat_bars_tab.any_shown()
        if key in ("dorcha", "tuarim"):
            return autofind_regions.switched_on(key)
        return autofind_regions.wanted(key)

    def _on_autofind_region(self, key: str, user: bool) -> None:
        """v2 자리가 바뀜 → 그 기능을 새 자리로 다시 시작(탭이 매 틱 읽는 기능은 할 일 없음)."""
        if self._closing:
            return
        from .region_section import refresh_autofind
        refresh_autofind(key)
        from .use_switch import refresh_use
        refresh_use(key)
        if self.home_visible():
            self.home_page.update_state(self._home_state())  # 화면 편집·기능 화면에서 켜고 끈 것도 홈 스위치에 바로
        self._update_header_status()
        if key == "buff":
            self._start_buff_tracking()
        elif key == "skillbar":
            self.skillbar_tab._update_anchor_label()
            self.skillbar_tab._apply_visibility()
        elif key in ("debuff", "boss"):
            if self.debuff_controller is not None or _feature_region("debuff"):
                self._start_debuff_tracking()
        elif key == "dorcha":
            self.dorcha_tab._invalidate_search()
            self.dorcha_tab._update_region_label()  # 찾기 전 '영역 미지정'이 남지 않게
            self.resource_tab.refresh_registration()  # 맨 위 '✓ 영역 지정됨' 요약도
        elif key == "tuarim":
            self.tuarim_tab._update_region_label()
            self.resource_tab.refresh_registration()

    def closeEvent(self, event) -> None:
        import time

        if self._closing:
            event.accept()
            return
        if not self.custom_overlay_tab.flush_pending():
            event.ignore()
            self._force_quit = False
            self._hide_home()  # 다른 화면으로 가면 홈을 닫는다
            self._pages.setCurrentWidget(self._tabs)
            self._tabs.setCurrentWidget(self._tracker_tabs)
            self._tracker_tabs.setCurrentWidget(self._combat_pages["custom"])
            self.show()
            return
        self.first_use.stop()
        tour = getattr(self, "_tour", None)
        if tour is not None:
            self._tour = None
            tour.dismiss()
        self._save_window_pos()  # 트레이 최소화·완전 종료 모두에서 현재 위치 기억

        # 트레이 최소화: X를 눌러도 종료하지 않고 트레이로 숨긴다(백그라운드 계속 동작).
        # 단, 설정 가져오기·초기화·불러오기 후엔(보통 바로 다시 켜지지만, 개발 실행·다시 켜기 실패 때)
        # 낡은 인스턴스가 남지 않게 X로도 완전 종료한다.
        if (
            self._minimize_to_tray_enabled()
            and not self._force_quit
            and not self._config_pending_restart
        ):
            event.ignore()
            self.hide()
            if self._tray is not None:
                self._tray.showMessage(
                    config.APP_NAME,
                    self._tray_minimized_message(),
                    app_icon(),
                    2000,
                )
            return

        # 종료 기록(0.49.0): '종료 요청 → 끝' 전체와 앞쪽 대기(블랙박스·설정·최적화 prepare_close — 0.2초마다 다시 시도)
        if getattr(self, "_close_requested_at", None) is None:
            self._close_requested_at = time.perf_counter()
            self._close_waits = {}

        if not self._close_wait("블랙박스", self.blackbox_tools.prepare_close()):
            event.ignore()
            self._force_quit = True
            # 녹화 중지만 진행 중이면 창 없이 자동 재시도(0.14.1: 녹화 중 종료마다 복구 창+종료 취소 회귀).
            # 저장 대기·실패 자료는 복구 창에서 사용자가 결정한다(자동으로 대신하거나 강제 종료하지 않음).
            import time
            deadline = getattr(self, '_blackbox_close_deadline', None)
            if deadline is None:
                deadline = self._blackbox_close_deadline = time.monotonic() + 15
            if self.blackbox_tools.closing_capture_only() and time.monotonic() < deadline:
                QTimer.singleShot(200, self.close)
            else:
                if self.blackbox_tools.closing_capture_only():
                    self.blackbox_tools.show_recovery()  # 상한 시간 안에 안 끝나면 상태를 보여준다
                self._blackbox_close_deadline = None
            return
        self._blackbox_close_deadline = None

        if not self._close_wait("설정", self.settings_tab.prepare_close()):
            event.ignore()
            self._force_quit = True
            QTimer.singleShot(200, self.close)
            return

        if not self._close_wait("최적화", self.optimization_tools.prepare_close()):
            event.ignore()
            self._force_quit = True
            QTimer.singleShot(200, self.close)
            return

        editor = getattr(self, "screen_edit", None)
        if editor is not None and editor.running:
            editor.finish()  # 화면 편집 중 종료: 끝내기와 같이 잠그고 저장
        # 종료 정리 중 Qt 이벤트가 처리되어도 새 캡처/워커를 만들지 않는다.
        self._closing = True
        if self._autofind_v2 is not None:
            self._autofind_v2.shutdown()
        self.creator_dialogue.shutdown()
        self.dungeon_cost_tab.shutdown()
        self.craft_tab.shutdown()
        self.music_buff_tab.shutdown()
        self.cooking_tab.shutdown()
        self.cursor_fx.shutdown()
        self.pause_hotkey.shutdown()
        self.harp_tab.shutdown()
        self.alarm_tab.shutdown()
        self.part_time_tab.shutdown()
        self.character_tools.shutdown()
        inquiry = getattr(self, "_inquiry", None)
        if inquiry is not None:  # 문의 회차 정리(모은 자료·진행 표시)
            inquiry.shutdown()
            inquiry.close()
        self._perf_reporter.stop()
        if self._status_timer is not None:
            self._status_timer.stop()

        def _step(name, fn):
            # 한 단계가 실패해도 나머지(특히 '오버레이 닫기')는 반드시 실행되게 감싼다.
            t = time.perf_counter()
            try:
                fn()
            except Exception:  # noqa: BLE001 — 종료 중 오류로 오버레이가 남지 않게
                _log.exception("종료 단계 '%s' 실패", name)
            _log.info("종료 단계 '%s' %.0fms", name, (time.perf_counter() - t) * 1000)

        total = time.perf_counter()
        self.first_use.stop()
        _step("공통 자원 설정 정지",self.resource_tab.shutdown)
        _step("메모 설정 정지",self.memo_tab.shutdown)
        _step("상태 저장", lambda: (
            self._save_overlay_state(),
            self._save_debuff_overlay_state(),
            self._save_memo(),
        ))
        # 설정 동기화(0.49.0): 마지막 상태까지 저장한 바로 다음에 올리기를 작업 스레드에서 '시작'만 하고, 아래 다른 정리와 겹친 뒤
        # 맨 끝에서 남은 시간만 기다린다(시작부터 최대 5초 — 올림이 끝나기 전에 꺼지지 않음). 서버 설정을 막 받았으면 올리지 않음
        _step("설정 동기화 시작", lambda: self._account.begin_shutdown(flush=not self._config_pending_restart))
        _step("파티 폴링 정지", lambda: self.party_tab.stop_polling(wait_ms=600))
        _step("진단 UI 정지", self.settings_tab.shutdown)
        # 두 캡처 워커에 먼저 정지 신호를 보내고, '공유 마감시한'으로 대기를 겹친다.
        # (각각 600ms씩 순차로 기다리면 합산 ~1.2초. 둘 다 dxcam grab에 물려도 abandon은
        #  안전하므로, 전체 0.7초 안에서 나눠 기다려 총 종료를 1초 밑으로.)
        for c in (self.buff_controller, self.debuff_controller):
            if c is not None:
                c.request_stop()
        deadline = time.perf_counter() + 0.7
        for name, c in (
            ("버프 추적 정지", self.buff_controller),
            ("디버프 추적 정지", self.debuff_controller),
        ):
            if c is not None:
                remaining = max(0, deadline - time.perf_counter())
                _step(
                    name,
                    lambda c=c, ms=int(remaining * 1000): c.stop(timeout_ms=ms),
                )
        _step("오버레이 닫기", lambda: (
            self.custom_overlay_tab.shutdown(),
            self.tuarim_tab.shutdown(),
            self.boss_tab.shutdown(),
            self.debuff_tab.cooldown.shutdown(),
            self._shutdown_overlay_host(),
            self.minigame_request.shutdown() if self.minigame_request is not None else None,
            self.minigame.shutdown() if self.minigame is not None else None,
            self.buff_tab.party_alert.shutdown(),
            self.stat_bars_tab.shutdown(),
            self.dorcha_tab.shutdown(),
            self.skillbar_tab.shutdown(),
        ))
        sync_wait = [0.0]
        _step("설정 동기화 기다림", lambda: sync_wait.__setitem__(0, self._account.finish_shutdown()))
        if self._tray is not None:
            self._tray.hide()
        _log.info("종료 총 %.0fms", (time.perf_counter() - total) * 1000)
        _log.info(close_summary(time.perf_counter() - self._close_requested_at, self._close_waits, sync_wait[0]))
        super().closeEvent(event)
        if self._relaunch_on_exit:  # 정리를 다 마친 뒤 — 새 프로세스는 이 프로세스가 끝날 때까지 기다린다
            self._relaunch_after_cleanup()
        # 남은 워커(파티/캡처 좀비)가 grab·HTTP에 막혀 아직 돌고 있으면, 인터프리터 teardown에서
        # Qt가 '실행 중인 QThread'를 파괴하며 프로세스를 abort(rc=134)시킨다. 상태 저장·정지
        # 신호는 위에서 끝냈으니, 로그만 flush하고 **정리 없이 즉시 종료**해 abort를 원천 차단한다.
        # (다시 켜기는 위에서 새 프로세스를 이미 띄웠고, 그쪽이 이 프로세스 종료를 기다린다.) 단 테스트 중엔 프로세스를 죽이면
        # 안 되므로 종전처럼 quit만 한다.
        import sys as _sys

        if "pytest" in _sys.modules:
            QApplication.quit()
            return
        import logging as _logging
        import os as _os

        _logging.shutdown()
        _os._exit(0)


RELAUNCH_FAILED_TEXT = "설정을 적용했어요.\n앱이 자동으로 다시 켜지지 못했어요. 앱을 다시 실행해 주세요."


def close_summary(total_sec: float, waits: dict, sync_wait_ms: float) -> str:
    """'종료 요청 → 끝 2310ms · 블랙박스 대기 410ms(다시 시도 2번) · 설정 대기 0ms · 최적화 대기 0ms · 동기화 남은 기다림 120ms'."""
    parts = [f"종료 요청 → 끝 {total_sec * 1000:.0f}ms"]
    for name in ("블랙박스", "설정", "최적화"):
        wait = waits.get(name)
        if wait is None:
            parts.append(f"{name} 대기 0ms")
        else:
            parts.append(f"{name} 대기 {wait[2] * 1000:.0f}ms(다시 시도 {wait[1]}번)")
    parts.append(f"동기화 남은 기다림 {sync_wait_ms:.0f}ms")
    return " · ".join(parts)


def account_ask_text(info: dict, reason: str) -> str:
    """'서버에 저장된 설정이 있어요 (마지막 저장: 11월 9일 · <PC 이름>). 불러올까요?'(명세 3.3)."""
    import datetime
    import urllib.parse
    parts = []
    updated = info.get("updated")
    try:  # 서버는 UTC ISO8601('2026-11-11T01:02:03Z') → 현지 시각으로
        when = datetime.datetime.fromtimestamp(float(updated)) if isinstance(updated, (int, float)) else \
            datetime.datetime.fromisoformat(str(updated).replace("Z", "+00:00")) if updated else None
        if when is not None and when.tzinfo is not None:
            when = when.astimezone()
    except (ValueError, OSError):
        when = None
    if when is not None:
        parts.append(f"{when.month}월 {when.day}일")
    device = urllib.parse.unquote(str(info.get("device") or "")).strip()
    if device:
        parts.append(device)
    head = "서버에 저장된 설정이 있어요" + (f" (마지막 저장: {' · '.join(parts)})" if parts else "") + "."
    if reason in ("both_changed", "conflict"):
        head += "\n이 PC에도 아직 올리지 않은 변경이 있어요."
    from .settings_tab import RESTART_NOTICE
    return head + "\n불러올까요?\n" + RESTART_NOTICE["load"]
