"""디버프 탭 (기획서 5.1 하단 / 3.2).

버프 탭과 같은 관리 방식이되 더 단순하다: 이름, 매칭 아이콘(파일 선택), 오버레이 노출.
지속시간·알림·앵커 없음. 목록·설정은 debuffTracker 섹션에 저장.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .palette import color
from .. import catalog as catalog_mod
from .. import config
from ..catalog import USER_DEBUFF_ICON_DIR, BuffDef, available_debuff_catalog
from .buff_tab import _capture_icon_to, _pixmap
from .help_dialog import tab_header
from .use_switch import UseSwitch, dim_when_off, save_use
from .widgets import TrackerColumns, checkbox, hint_label, icon_slot, section_label
from .settings_layout import lock_text, style_toggle, danger_style, disclosure

# 영역에 꼭 들어가야 하는 것(앱 힌트 ↔ 화면 점선 라벨이 같은 기준을 공유).
REGION_CRITERION = "디버프 아이콘 줄과 보스 체력바가 함께 들어오게 지정하세요"
HIGHLIGHT_TITLE = "디버프 영역 확인"
HIGHLIGHT_SUB = "디버프 아이콘이 점선 안에 다 들어왔나요?"

# 디버프 트래커 사용법(? 아이콘 → 새 창).
from .feature_copy import HELP

HELP_TITLE = '디버프 트래커 사용법'
HELP_HTML = HELP['디버프 트래커']


# 표시 방식(docs/debuff-applied-overlay-spec.md 5절, 0.50.0): [안 걸린 것 | 한눈에 보기(베타)] — 모든 사용자, 저장값 키 'all'.
DISPLAY_TEXT = {"missing": "안 걸린 것", "all": "한눈에 보기"}
DISPLAY_DESC = {"missing": "보스에게 아직 걸리지 않은 디버프를 보여줘요.",
                "all": "추적하는 디버프를 한눈에 보여줘요. 걸린 것은 남은 시간과 함께, 안 걸린 것은 흐리게요."}
DISPLAY_UNSET = {"missing": "지정하면 보스에게 아직 걸리지 않은 디버프를 보여줘요",
                 "all": "지정하면 추적하는 디버프를 한눈에 보여줘요"}


class DebuffTab(QWidget):
    lock_toggled = Signal(bool)  # 디버프 오버레이 고정 토글
    tracking_changed = Signal()  # 순서·노출 변경 → 라이브 반영
    catalog_changed = Signal()  # 디버프 추가·삭제·아이콘 변경 → 엔진 재구성
    scale_changed = Signal(int)  # 디버프 오버레이 배율(%) 변경
    opacity_changed = Signal(int)  # 오버레이 불투명도(%) 변경(명세 15절)
    window_visible_changed = Signal(bool)  # '오버레이 창 보이기'(0.32.0)
    boss_only_changed = Signal(bool)  # '보스바가 보일 때만 표시'(2026-11-06)
    display_mode_changed = Signal(str)  # 표시 방식 'missing'(안 걸린 것) | 'all'(한눈에 보기, 0.50.0)
    gate_mode_changed = Signal(str)  # 탐지 방식(1/2/3차) 변경 또는 바 영역 변경 → 재시작
    bar_region_changed = Signal()  # 보스 HP바 영역 지정 → 보스패턴알림도 반영(공유)

    def __init__(self) -> None:
        super().__init__()
        self._catalog: dict[str, BuffDef] = {
            b.id: b for b in available_debuff_catalog()
        }
        self._settings, self._order = self._load_state()
        self._current: str | None = None
        self._name_id: str | None = None
        self.interface_scale = lambda: None  # 지금 게임 인터페이스 크기(모르면 None) — main_window가 연결
        self._loading = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)
        self.use_switch = UseSwitch("debuff", "디버프 트래커")  # 홈·화면 편집과 같은 값
        self.header = tab_header("아직 안 걸린 디버프만 오버레이로 표시", HELP_TITLE, HELP_HTML, self, switches=(self.use_switch,))
        outer.addWidget(self.header)
        list_panel = self._build_list_panel()
        self.form_panel = self._build_form_panel()
        outer.addWidget(self.top_area)  # 공통 설정은 위 전체 폭(명세 17절)
        # 쿨다운 알림(docs/collapse-cooldown-spec.md 12-17·12-18): 항목 설정 상자만(공용 줄 없음, 창 위치는 탭 위치 잠금)
        from .debuff_cooldown import DebuffCooldown
        self.cooldown = DebuffCooldown(self)
        form = self.form_panel.layout()
        form.insertWidget(form.count() - 1, self.cooldown.item_box)
        self._columns = TrackerColumns(list_panel, self.form_panel)
        outer.addLayout(self._columns, 1)
        self.tracking_changed.connect(self.cooldown.refresh_items)
        self.catalog_changed.connect(self.cooldown.refresh_items)

        self._rebuild_list()
        if self.debuff_list.count():
            self.debuff_list.setCurrentRow(0)
        # 메인이 부팅 때 effective_gate_mode()로 엔진을 만드므로, 첫 showEvent가 불필요하게
        # 재시작하지 않도록 마지막 통지값을 현재 실제 방식으로 맞춰둔다.
        self._last_effective = self.effective_gate_mode()

    # ---- 상태 ----
    def _load_state(self) -> tuple[dict[str, config.BuffSettings], list[str]]:
        saved = config.load_debuff_settings()
        settings = {s.id: s for s in saved}
        for did in self._catalog:
            settings.setdefault(did, config.BuffSettings(id=did))
        order = [s.id for s in saved if s.id in self._catalog]
        for did in self._catalog:
            if did not in order:
                order.append(did)
        return settings, order

    def fit_width(self, width):
        self._columns.fit_width(width)

    def _save(self) -> None:
        shown = [self._settings[i] for i in self._order]
        # 아이콘이 (일시적으로) 없어 목록에 없는 설정도 보존한다. 업데이트 중 카탈로그가
        # 잠깐 비어도 자동저장이 사용자의 디버프를 영구 삭제하지 않도록(아이콘이 다시
        # 생기면 그대로 복원). 삭제(－)는 self._settings에서 직접 빼므로 의도대로 사라진다.
        others = [s for i, s in self._settings.items() if i not in self._order]
        config.save_debuff_settings([*shown, *others])

    def _display_name(self, did: str) -> str:
        s = self._settings.get(did)
        if s is not None and s.name:
            return s.name
        buff = self._catalog.get(did)
        return buff.name if buff else did

    # ---- 목록 ----
    def _build_list_panel(self) -> QWidget:
        from .widgets import MinWidthPanel
        panel = MinWidthPanel()
        v = QVBoxLayout(panel)
        v.setContentsMargins(0, 0, 0, 0)

        top = QHBoxLayout()
        top.setSpacing(6)
        region_btn = QPushButton("직접 지정")
        self.region_btn = region_btn
        region_btn.clicked.connect(self._pick_region)
        # 버프·디버프 잠금 줄은 한 줄 세 칸 '위치 잠금 │ 배율 │ 불투명도'(같은 너비, 안내·도움말 명세 15절 — 13절 9항 5:5 대체)
        self.lock_btn = style_toggle(QPushButton(lock_text(False)))
        self.lock_btn.setToolTip(
            "잠그면 오버레이 위치가 고정되고, 클릭이 통과돼 게임을 가리지 않아요.\n"
            "해제하면 드래그로 위치를 옮길 수 있어요."
        )
        self.lock_btn.toggled.connect(self._on_lock_toggled)
        top.addWidget(self.lock_btn, 1)
        self.scale_spin = QSpinBox()
        self.scale_spin.setRange(50, 300)
        self.scale_spin.setSingleStep(10)
        self.scale_spin.setPrefix("배율 ")  # 0.31.1: '표시 배율' → '배율'(세 칸 한 줄 최소 폭 줄이기)
        self.scale_spin.setSuffix(" %")
        self.scale_spin.setValue(config.load_overlay_scales()[1])
        self.scale_spin.valueChanged.connect(self._on_scale)
        top.addWidget(self.scale_spin, 1)
        from .settings_layout import opacity_spin
        self.opacity_spin = opacity_spin(config.load_overlay_opacities()[1])
        self.opacity_spin.valueChanged.connect(self._on_opacity)
        top.addWidget(self.opacity_spin, 1)
        from .settings_layout import equal_columns, lock_width
        equal_columns(self.lock_btn, self.scale_spin, self.opacity_spin, at_least=lock_width(self.lock_btn))

        hint_row = QHBoxLayout()
        hint_row.setSpacing(6)
        self.region_hint = hint_label("")
        hint_row.addWidget(self.region_hint, 1)
        self.view_region_btn = QPushButton("지정 영역 보기")
        self.view_region_btn.setToolTip("잡힌 영역을 화면에 점선으로 잠깐 표시")
        self.view_region_btn.clicked.connect(self._flash_region)
        self.auto_find_btn = QPushButton("자동 찾기")
        self.auto_find_btn.setToolTip(
            "보스 체력바를 찾아 그 위 디버프 영역을 자동 지정"
        )
        self.auto_find_btn.clicked.connect(self._on_auto_find)
        hint_row.addWidget(self.auto_find_btn)
        hint_row.addWidget(region_btn)
        hint_row.addWidget(self.view_region_btn)
        from .region_registration import clear_button
        self.clear_region_btn = clear_button(self, "debuff", self._region_cleared)
        hint_row.addWidget(self.clear_region_btn)
        # 영역 묶음(안내·도움말 명세 11절): 버튼·안내·보스 확인 줄·공유 보스 영역은 지정 후 '영역 다시 지정 ▸' 안으로
        outer = v
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.region_hint)
        hint_row.removeWidget(self.region_hint)
        hint_row.addStretch()
        v.addLayout(hint_row)
        self.region_guide = hint_label("자동 찾기는 디버프 줄과 보스 체력바를 함께, 직접 지정은 디버프 줄만 등록해요.")
        v.addWidget(self.region_guide)
        self.shared_region_hint = hint_label("")

        from .widgets import ElidedLabel
        # 진단 상태(추적 중/게임 비활성 등) = 지정 후 위 1줄 상태 문구 — 넘치면 '…' + 툴팁(명세 17절, QA 50a07f9)
        self.status_label = ElidedLabel("")
        self.status_label.setStyleSheet(f"color:{color('muted')};")

        # 일반 화면은 자동 판단. 기존 강제 방식은 접힌 진단 설정에 보존한다.
        auto_row = QHBoxLayout()
        self.mode_status = QLabel("보스 확인 · 자동")
        self.mode_status.setStyleSheet("font-weight:600;")
        auto_row.addWidget(self.mode_status, 1)
        self.diagnostic_button = QToolButton()
        self.diagnostic_button.setText("⚙")  # 2026-10-28 사용자 결정: 톱니 유지(앱 문구 명세 10절 '조정' 대체 철회)
        self.diagnostic_button.setToolTip("진단 방식 선택")
        self.diagnostic_button.setCheckable(True)
        self.diagnostic_button.setFixedSize(26, 26)
        auto_row.addWidget(self.diagnostic_button)
        v.addLayout(auto_row)
        v.addWidget(self.shared_region_hint)
        from .status_icon import status_row
        status, self.status_icon = status_row(self.status_label)  # B안: 앞 기호 대신 그린 아이콘
        summary = QWidget()
        summary.setLayout(status)
        self._method_row = QWidget()
        method_row = QHBoxLayout(self._method_row)
        method_row.setContentsMargins(0, 0, 0, 0)
        method_row.setSpacing(6)
        method_row.addWidget(section_label("진단 방식"))
        self.method_combo = QComboBox()
        for text, mode in (
            ("자동", "auto"),
            ("보스 확인 없이 탐지 (기본)", "off"),
            ("체력바 모양으로 보스 확인", "band"),
            ("체력 %로 보스 확인", "percent"),
        ):
            self.method_combo.addItem(text, mode)
        self.method_combo.setToolTip(
            "1차: 항상 탐지(기존). 바닥 오탐이 있을 수 있으나 보스 바 인식에 비의존.\n"
            "2차: 디버프 영역 안의 '평평한 띠'로 보스가 있을 때만 탐지.\n"
            "체력 %: 별도로 지정한 보스 체력바 숫자가 읽히는 동안 탐지해요."
        )
        cur = config.load_debuff_runtime_mode()
        idx = self.method_combo.findData(cur)
        self.method_combo.blockSignals(True)
        self.method_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.method_combo.blockSignals(False)
        self.method_combo.currentIndexChanged.connect(self._on_method_changed)
        method_row.addWidget(self.method_combo, 1)
        v.addWidget(self._method_row)
        self._method_row.hide()
        self.diagnostic_button.toggled.connect(self._method_row.setVisible)

        # 3차용: 보스 HP바 영역 지정(보스패턴알림과 공유).
        self._bar_region_row = QWidget()
        brl = QHBoxLayout(self._bar_region_row)
        brl.setContentsMargins(0, 0, 0, 0)
        brl.setSpacing(6)
        self.bar_region_btn = QPushButton("보스 HP바 영역 지정")
        self.bar_region_btn.setToolTip(
            "보스 이름~퍼센트가 다 들어오게 HP바를 가로로 감싸 드래그하세요.\n"
            "보스패턴알림과 같은 영역을 공유해요(한쪽에서 지정하면 양쪽이 사용)."
        )
        self.bar_region_btn.clicked.connect(self._pick_bar_region)
        from .region_registration import clear_button
        self.clear_bar_region_btn = clear_button(self, "boss", self._bar_region_cleared)
        brl.addWidget(self.clear_bar_region_btn)
        brl.addWidget(self.bar_region_btn)
        self.bar_region_status = hint_label("")
        brl.addWidget(self.bar_region_status, 1)
        self._bar_region_container = QWidget()
        bar_layout = QVBoxLayout(self._bar_region_container)
        bar_layout.setContentsMargins(0, 0, 0, 0)
        bar_layout.addWidget(hint_label("공유 보스 체력바는 보스 패턴 알림과 디버프 보스 판단에 사용해요. 변경·해제 시 공유 기능에도 반영돼요."))
        bar_layout.addWidget(self._bar_region_row)
        self.bar_view_btn = QPushButton("지정 영역 보기")
        self.bar_view_btn.clicked.connect(self._flash_bar_region)
        bar_layout.addWidget(self.bar_view_btn)
        self.bar_adjust_btn = disclosure("공유 보스 영역 개별 조정", self._bar_region_container, v)
        from .region_section import RegionSection
        self.region_section = RegionSection(body, unset_text="지정하면 보스에게 아직 걸리지 않은 디버프를 보여줘요",
                                            summary=summary, header_title="판독 영역 · 디버프 줄")
        self.region_section.set_guide(self.region_guide, "디버프 줄은 보스 체력바 위에서 앱이 알아서 찾아요. 틀리면 '자동 찾기'(디버프 줄 + 보스 체력바)나 '직접 지정'(디버프 줄만)으로 맞추면 고정돼요.")  # 자동 찾기 켜짐: v3 안내(QA 0429c66 4)
        v = outer
        # 위 전체 폭(명세 17절): 1줄 '판독 영역 · 디버프 줄' 상태 ⓘ [영역 다시 지정] / 2줄 잠금 세 칸 + 체크박스 / 구분선.
        # 그 아래 목록 | 고른 항목 설정이 같은 높이에서 시작한다(바깥 상자 없음).
        # '오버레이 창 보이기'(0.32.0): 끄면 창만 숨기고 탐지·알림은 계속 — 아이콘 없이 소리 알림만 쓰는 사람용.
        # 0.79.0(화면 편집 명세 3부): 이름을 뒤집음 — 저장값(창 보이기)은 그대로 두고 화면에서만 반대로 읽는다.
        self.sound_only = checkbox("창 없이 소리로만 알림")
        self.sound_only.setChecked(not config.load_overlay_windows()[1])
        self.sound_only.setToolTip("디버프 오버레이 창만 숨기고 추적·알림·소리는 그대로예요.\n"
                                   "일시정지와 달리 알림도 계속 울려요.")
        self.sound_only.toggled.connect(lambda on: self._on_window_visible(not on))
        # 보스바가 보일 때만 표시(2026-11-06): 마을 등 보스가 없을 때 디버프 목록이 뜨지 않게. 보스바 영역이 없으면 항상 표시.
        self.boss_only_check = checkbox("보스바가 보일 때만 표시")
        self.boss_only_check.setChecked(config.load_debuff_boss_only())
        self.boss_only_check.setToolTip("보스 체력바 영역이 없으면 항상 보여요. 보스 체력바가 사라지면 같이 숨고(2~3초 안), "
                                        "다시 보이면 바로 보여요. 숨겨진 동안에도 디버프는 계속 확인해요.")
        self.boss_only_check.toggled.connect(self._on_boss_only)
        from .widgets import EqualRow
        # 위 2줄에서는 세 칸 모두 같은 제 글자 폭(가장 넓은 칸 × 3) — 왼쪽 칸처럼 늘어나지 않아 '불투명도 100 %'가 잘렸다
        lock_trio = EqualRow(top, (self.lock_btn, self.scale_spin, self.opacity_spin))
        from .widgets import WrapRow, divider
        # 버프 탭과 같은 구성·같은 칸 폭(사용자 확정 11-10): [위치 잠금][배율][불투명도] ☑ 오버레이 창 보이기 —
        # 체크박스 2개였을 땐 줄바꿈돼 잠금 세 칸이 전체 폭으로 늘어났다. '보스바가 보일 때만 표시'는 아래 '표시' 줄로.
        self.controls_row = WrapRow(lock_trio, self.sound_only)  # 좁으면 체크박스만 다음 줄로(잠금 세 칸은 한 줄)
        dim_when_off(self.use_switch, self.controls_row)
        self._bar_gating_notice = hint_label("")
        self._bar_gating_notice.setStyleSheet(f"color:{color('warn')}; font-size:12px;")
        self.top_area = QWidget()
        top_area = QVBoxLayout(self.top_area)
        top_area.setContentsMargins(0, 0, 0, 0)
        top_area.setSpacing(4)  # 글꼴이 달라도 790×864에서 넘치지 않게 여유(CI 글꼴 2px 넘침, QA 644433c)
        top_area.addWidget(self.region_section)
        top_area.addWidget(self.controls_row)
        self.display_row = QWidget()  # '표시' 줄(아래에서 채움) — 잠금 줄 아래·구분선 위 전체 폭
        top_area.addWidget(self.display_row)
        top_area.addWidget(self._bar_gating_notice)
        top_area.addWidget(divider())
        self._update_region_hint()
        # 표시 방식(docs/debuff-applied-overlay-spec.md 5절): 목록 위 '표시 [안 걸린 것 | 한눈에 보기]', 기본 안 걸린 것.
        # 0.50.0부터 두 칸 모두 모든 사용자(한눈에 보기는 베타). 초→분 의심 자동 저장은 main_window에서 제작자 전용 그대로.
        from .cursor_tab import _Segments
        self.display_segments = _Segments(DISPLAY_TEXT)
        self.display_segments.set_value(self.effective_display_mode())
        self.display_segments.changed.connect(self._on_display_mode)
        # 위쪽 전체 폭 한 줄(사용자 확정 11-10): 표시 [안 걸린 것 | 한눈에 보기]   ☑ 보스바가 보일 때만 표시
        # (두 방식 모두 체크박스 켜진 상태로 쓸 수 있음). 아래 목록 | 상세는 같은 높이에서 시작.
        display_row = QHBoxLayout(self.display_row)
        display_row.setContentsMargins(0, 0, 0, 0)
        display_row.setSpacing(8)
        display_row.addWidget(QLabel("표시"))
        display_row.addWidget(self.display_segments)
        display_row.addSpacing(16)
        display_row.addWidget(self.boss_only_check)
        display_row.addStretch(1)
        self._apply_login_gate()
        self._refresh_method_ui()
        self._apply_display_texts()
        # 두 칸 → 한 칸 접힘 조건(명세 15절)은 그대로: 잠금 세 칸이 위로 갔어도 왼쪽 칸 최소 폭은 잠금 줄 폭
        panel.min_width = lambda: top.minimumSize().width()  # 예전 왼쪽 칸 안 잠금 줄의 최소 폭(세 칸 각자 최소의 합)

        self.debuff_list = QListWidget()
        self.debuff_list.setIconSize(QSize(32, 32))  # 버프 목록과 같은 칸 — 16px 그림 정수배 2배(28이면 1배 16px로 작게 보였다)
        self.debuff_list.currentRowChanged.connect(self._on_select)
        v.addWidget(self.debuff_list, 1)
        from .settings_layout import enable_drag_reorder
        enable_drag_reorder(self.debuff_list, self._on_dropped)  # 끌어서 순서 바꾸기(명세 15절 2항), ▲▼도 그대로

        order_row = QHBoxLayout()
        order_row.setSpacing(4)
        self.add_btn = add_btn = QPushButton("＋ 추가")
        add_btn.setToolTip("새 디버프 등록")
        add_btn.clicked.connect(self._on_register)
        del_btn = QPushButton("－ 삭제")
        del_btn.setToolTip("선택한 디버프 삭제")
        del_btn.clicked.connect(self._on_delete)
        up_btn = QPushButton("▲")
        up_btn.setToolTip("위로 (표시 순서)")
        up_btn.clicked.connect(lambda: self._move(-1))
        down_btn = QPushButton("▼")
        down_btn.setToolTip("아래로 (표시 순서)")
        down_btn.clicked.connect(lambda: self._move(1))
        for b in (add_btn, del_btn, up_btn, down_btn):
            order_row.addWidget(b, 1)
        v.addLayout(order_row)
        return panel

    def _on_scale(self, pct: int) -> None:
        config.set_debuff_scale(pct)
        self.scale_changed.emit(pct)

    def effective_display_mode(self) -> str:
        """엔진에 줄 표시 방식(기본 '안 걸린 것'). 0.50.0부터 '한눈에 보기'도 모든 사용자(명세 5절)."""
        if getattr(self, "display_segments", None) is None:
            return "missing"
        return config.load_debuff_display_mode()

    def _on_display_mode(self, mode: str) -> None:
        config.set_debuff_display_mode(mode)
        self._apply_display_texts()
        self.display_mode_changed.emit(mode)

    def _apply_display_texts(self) -> None:
        """탭 설명·영역 안내를 방식에 맞게."""
        if self.display_segments is None:
            return
        mode = self.effective_display_mode()
        self.display_segments.set_value(mode)
        self.boss_only_check.setEnabled(True)  # '보스바가 보일 때만 표시'는 두 방식 모두 쓸 수 있다
        self.header.description.setText(DISPLAY_DESC[mode])
        from .. import autofind_regions
        if autofind_regions.active():  # 자동 찾기 켜짐: 영역 상자 첫 줄은 위치 상태('아직 지정 안 됨' 대신, first-use v3)
            self.region_section.refresh_autofind()
            return
        unset = DISPLAY_UNSET[mode]
        self.region_section.unset_label.setText(
            f'<span style="color:{color("warn")}">●</span> 아직 지정 안 됨 — {unset}')

    def _on_boss_only(self, on: bool) -> None:
        config.set_debuff_boss_only(on)
        self.boss_only_changed.emit(on)

    def window_on(self) -> bool:
        """오버레이 창을 띄우나('창 없이 소리로만 알림'이 꺼짐)."""
        return not self.sound_only.isChecked()

    def set_used_in_edit(self, on: bool) -> None:
        """화면 편집의 스위치 — 켤 때는 창도 켠다(소리로만 쓰던 사람도 편집에서 켜면 창이 나오게, 명세 3부 표)."""
        if save_use("debuff", on) and on:
            self.sound_only.setChecked(False)

    def edit_hint(self) -> str:
        return "소리로만 알려요" if not self.window_on() else ("보스가 나오면 보여요" if self.boss_only_check.isChecked() else "늘 보여요")

    def _on_window_visible(self, visible: bool) -> None:
        config.set_debuff_window_visible(visible)
        self.window_visible_changed.emit(visible)

    def _on_opacity(self, pct: int) -> None:
        config.set_debuff_opacity(pct)
        self.opacity_changed.emit(pct)

    # ---- 탐지 방식(1/2/3차) ----
    @staticmethod
    def _logged_in() -> bool:
        from .. import feature_access
        return feature_access.is_logged_in()

    def _selected_mode(self) -> str:
        return self.method_combo.currentData() or "auto"

    def effective_gate_mode(self) -> str:
        """선택한 탐지 방식 그대로(2026-10-28 기능 공개 정책 7절: 2·3차도 로그인 없이)."""
        return self._selected_mode()

    def _apply_login_gate(self) -> None:
        """과거 강제 2·3차의 실제 적용이 제한되는 경우만 안내한다."""
        ok = self._logged_in()
        self.method_combo.setEnabled(True)
        # 미로그인인데 2·3차가 선택돼 있으면 안내를 띄운다(선택은 보존, 적용은 1차).
        self._bar_gating_notice.hide()

    def _bar_region_status_text(self) -> tuple[str, str]:
        r = config.load_boss_bar_region()
        if r:
            return f"공유됨 ✓  {r['w']}×{r['h']}", color('ok')
        return "미지정 · 아이콘 감시", color('muted')

    def _refresh_method_ui(self) -> None:
        """자동/퍼센트에서 선택적인 공유 HP 영역 상태를 갱신한다."""
        is_percent = self._selected_mode() in ("auto", "percent")
        self._bar_region_row.setVisible(is_percent)
        self.bar_adjust_btn.setVisible(is_percent)
        self._bar_region_container.setVisible(self.bar_adjust_btn.isVisibleTo(self) and self.bar_adjust_btn.isChecked())
        self.bar_view_btn.setEnabled(bool(config.load_boss_bar_region()))
        self.clear_bar_region_btn.setEnabled(bool(config.load_boss_bar_region()))
        self.shared_region_hint.setText("공유 보스 영역 · " + self._bar_region_status_text()[0])
        if is_percent:
            txt, color = self._bar_region_status_text()
            self.bar_region_status.setText(txt)
            self.bar_region_status.setStyleSheet(f"color:{color}; font-size:12px;")
        names = {"auto": "자동", "off": "아이콘 감시", "band": "체력바 모양", "percent": "체력 %"}
        self.mode_status.setText("보스 확인 · " + ("자동" if self._selected_mode() == "auto"
                                                else "진단 / " + names[self._selected_mode()]))

    def _emit_gate_mode(self) -> None:
        """현재 실제 방식을 엔진 쪽에 통지(재시작)하고, 마지막 통지값을 기록."""
        self._last_effective = self.effective_gate_mode()
        self.gate_mode_changed.emit(self._last_effective)

    def _on_method_changed(self, _idx: int) -> None:
        config.save_debuff_runtime_mode(self._selected_mode())
        self._apply_login_gate()
        self._refresh_method_ui()
        self._emit_gate_mode()

    def _pick_bar_region(self) -> None:
        from .region_selector import RegionSelector

        self._bar_selector = RegionSelector()  # 참조 유지(GC 방지)
        from .region_registration import connect_selection
        connect_selection(self, self._bar_selector, self._on_bar_region_selected)
        self._bar_selector.start()

    def _flash_bar_region(self):
        region = config.load_boss_bar_region()
        if region:
            from .region_highlight import RegionHighlight
            from shiboken6 import isValid
            previous = getattr(self, "_bar_highlight", None)
            if previous is not None and isValid(previous):
                previous.close()
            self._bar_highlight = RegionHighlight()
            self._bar_highlight.flash(region["x"], region["y"], region["w"], region["h"], "공유 보스 체력바")

    def _on_bar_region_selected(self, x: int, y: int, w: int, h: int) -> None:
        config.save_boss_bar_region(x, y, w, h)  # 보스패턴알림과 공유 저장
        from .. import autofind_regions
        autofind_regions.user_set("boss", enable="debuff")  # 공유 보스바 고정 — 보스 패턴 사용은 켜지 않음
        self._refresh_method_ui()
        from .region_highlight import RegionHighlight

        self._bar_highlight = RegionHighlight()  # 참조 유지
        self._bar_highlight.flash(x, y, w, h, "보스 HP바 영역", "이름~퍼센트가 다 들어왔나요?")
        self._emit_gate_mode()  # 새 영역으로 디버프 3차 재시작(영역이 실제로 바뀜)
        self.bar_region_changed.emit()  # 보스패턴알림도 새 영역 반영(양방향 공유)

    def _bar_region_cleared(self):
        self._refresh_method_ui()
        self._emit_gate_mode()
        self.bar_region_changed.emit()

    def showEvent(self, event) -> None:  # noqa: N802 (Qt 시그니처)
        super().showEvent(event)
        # 탭이 보일 때 로그인 상태·공유 영역 표시만 갱신한다. 재시작(gate_mode_changed)은
        # '실제 방식이 바뀌었을 때만' — 매번 재시작하면 디버프가 0.3초 깜빡이고 사라짐 경고
        # 대기가 취소되며 바 캡처 소스가 새로 열린다(누수·끊김). 로그아웃으로 effective가
        # 내려간 경우 등 변화가 있을 때만 통지한다.
        self._apply_login_gate()
        self._refresh_method_ui()
        if self.effective_gate_mode() != self._last_effective:
            self._emit_gate_mode()

    def set_status(self, text: str, color: str, icon: str | None = None) -> None:
        """진단 상태 한 줄 갱신(메인의 주기 폴링에서 호출). icon: status_icon 종류(B안)."""
        self.status_icon.set_kind(icon, color)
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color:{color};")

    def set_gate_status(self, diagnostics: dict) -> None:
        if self._selected_mode() != "auto":
            return
        names = {"boss_absent": "보스 부재 확인", "absence_pending": "부재 확인 중",
                 "conflicting_evidence": "근거 불일치 · 아이콘 감시", "boss_present": "보스 확인"}
        self.mode_status.setText("자동 · " + names.get(diagnostics.get("reason"), "아이콘 감시"))
        self.mode_status.setToolTip(str(diagnostics))

    # ---- 영역 지정 / 고정 ----
    def refresh_region_hint(self) -> None:
        """외부(보스 탭 자동 찾기 등)에서 디버프 영역이 바뀐 뒤 표시를 갱신한다."""
        self._update_region_hint()

    def _update_region_hint(self) -> None:
        region = config.load_capture_region("debuffTracker")
        self.clear_region_btn.setEnabled(region is not None)
        section = getattr(self, "region_section", None)
        if section is not None:  # 영역 묶음(명세 11절): 미지정이면 '영역 지정' 상자, 지정되면 요약 줄 + 접힘
            newly = bool(region) and not section.registered and getattr(self, "_region_ready", False)
            section.set_registered(bool(region), just_set=newly)
            self.region_hint.setVisible(bool(region))
            self._region_ready = True
        if region:
            self.region_hint.setText(
                f"등록됨 · {region['x']},{region['y']}  "
                f"{region['w']}×{region['h']}"
            )
            self.region_hint.setStyleSheet(f"color:{color('ok')};")
            self.view_region_btn.setEnabled(True)
            if section is not None:  # 한 줄 머리 ⓘ(명세 17절): 영역 자세히
                section.set_info(f"디버프 영역 {region['x']},{region['y']}  {region['w']}×{region['h']}\n"
                                 "자동 찾기는 디버프 줄과 보스 체력바를 함께, 직접 지정은 디버프 줄만 등록해요.")
        else:
            from .region_section import unplaced_text
            self.region_hint.setText(unplaced_text("debuff", "디버프 영역 미지정"))
            self.region_hint.setStyleSheet(f"color:{color('muted')};")
            self.view_region_btn.setEnabled(False)

    def _pick_region(self) -> None:
        from .region_selector import RegionSelector

        self._selector = RegionSelector()  # 참조 유지(GC 방지)
        from .region_registration import connect_selection
        connect_selection(self, self._selector, self._on_region_selected)
        self._selector.start()

    def _on_region_selected(self, x: int, y: int, w: int, h: int) -> None:
        config.save_capture_region(x, y, w, h, "debuffTracker")
        from .. import autofind_regions
        autofind_regions.user_set("debuff")  # 자동 찾기: 직접 지정 고정(다음 실행에도, 자동으로 돌아가기로 해제)
        self._update_region_hint()
        self._flash_region()  # 잡힌 영역을 화면에 점선으로 바로 확인
        self.catalog_changed.emit()  # 영역 생기면 추적 (재)시작

    def _region_cleared(self):
        self._update_region_hint()
        self.catalog_changed.emit()

    def _on_auto_find(self) -> None:
        from .region_registration import generation, save_boxes, editing_allowed
        stamp = generation(self)
        """보스 체력바를 찾아 그 위 디버프 영역을 자동 지정(모든 사용자). 확인 후에만 저장."""
        from .dpi import to_logical
        from .screen_grab import capture_for_autofind

        from ..autofind_diagnostics import perform_autofind
        frame, ox, oy, box = perform_autofind("debuff", capture_for_autofind)
        if frame is None:
            QMessageBox.warning(self, "자동 찾기", "화면 캡처에 실패했어요.")
            return
        if box is None:
            QMessageBox.information(
                self,
                "자동 찾기 — 못 찾음",
                "디버프 영역의 기준인 보스 체력바를 찾지 못했어요.\n\n"
                "• 보스 체력바가 지금 화면에 노출돼 있나요? (보스전 중 시도)\n"
                "• 하단 메뉴바가 최소화돼 있지 않나요?\n\n"
                "다시 시도하거나 디버프 판독 영역의 '직접 지정'으로 잡으세요.",
            )
            return
        x, y, w, h = box
        # 전역 물리픽셀 → 논리좌표.
        lx, ly, lw, lh = to_logical(x + ox, y + oy, w, h)
        strip = max(12, int(lh * 1.4))  # 디버프 띠 높이
        dy = max(0, ly - strip)
        # 디버프 영역 = 띠 + 보스바(dy ~ 바 아래). 바 포함해야 사라짐 경고·2차(띠) 동작.
        db = (lx, dy, lw, (ly + lh) - dy)
        from .region_highlight import RegionHighlight

        self._highlight = RegionHighlight()
        self._highlight.flash(
            db[0], db[1], db[2], db[3], "자동 찾기 결과",
            "디버프 영역 + 보스 HP바(3차 판독용) — 이 영역으로 지정할까요?", msec=4000,
        )
        ans = QMessageBox.question(
            self,
            "자동 찾기 — 확인",
            "민트 점선 영역으로 **디버프 영역 + 보스 HP바 영역**을 지정할까요?\n\n"
            "(디버프 3차 판독은 보스 HP바 영역도 필요해 함께 지정해요.)\n"
            "'아니오'를 누르면 기존 설정이 그대로 유지돼요.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        self._highlight.close()  # 확인 끝나면 민트 점선 즉시 닫기(4초 타이머에만 의존 안 함)
        if ans != QMessageBox.StandardButton.Yes or generation(self) != stamp or not editing_allowed(self):
            return
        if not save_boxes(self, {"boss": (lx, ly, lw, lh), "debuff": db}):
            return
        from .. import autofind_regions
        autofind_regions.user_set("debuff")  # 디버프 화면에서 고른 자리 — 디버프 사용 켬(보스 패턴은 그대로)
        # 디버프 영역(띠+바) 저장 + 추적 재시작
        self._update_region_hint()
        self.catalog_changed.emit()
        # 디버프 3차가 쓰는 보스 HP바 영역도 함께 저장(공유) + 3차 재시작
        self._refresh_method_ui()
        self._emit_gate_mode()
        self.bar_region_changed.emit()

    def _flash_region(self) -> None:
        """저장된 디버프 영역을 화면에 굵은 점선으로 잠깐 표시(아이콘 확인용)."""
        region = config.load_capture_region("debuffTracker")
        if not region:
            return
        from .region_highlight import RegionHighlight

        self._highlight = RegionHighlight()  # 참조 유지(GC 방지)
        self._highlight.flash(
            region["x"], region["y"], region["w"], region["h"],
            HIGHLIGHT_TITLE, HIGHLIGHT_SUB,
        )

    def _on_lock_toggled(self, locked: bool) -> None:
        self.lock_btn.setText(lock_text(locked))
        self.lock_toggled.emit(locked)

    def set_lock_state(self, locked: bool) -> None:
        self.lock_btn.blockSignals(True)
        self.lock_btn.setChecked(locked)
        self.lock_btn.blockSignals(False)
        self._on_lock_toggled(locked)

    def _rebuild_list(self) -> None:
        keep = self._current
        bar = self.debuff_list.verticalScrollBar()
        before = [self.debuff_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.debuff_list.count())]
        scroll = bar.value()  # 0.53.2: 같은 목록 구성이면 다시 만든 뒤에도 스크롤 자리 그대로
        self.debuff_list.blockSignals(True)
        self.debuff_list.clear()
        for did in self._order:
            item = QListWidgetItem(self._display_name(did))
            item.setData(Qt.ItemDataRole.UserRole, did)
            self.debuff_list.addItem(item)
            self._style_item(item, did)
        self.debuff_list.blockSignals(False)
        if keep in self._order:
            self.debuff_list.setCurrentRow(self._order.index(keep))
        elif self.debuff_list.count():
            self.debuff_list.setCurrentRow(0)
        if before == list(self._order):
            bar.setValue(scroll)

    def _restyle(self, did: str) -> None:
        for i in range(self.debuff_list.count()):
            item = self.debuff_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == did:
                self._style_item(item, did)
                return
        self._rebuild_list()

    def _style_item(self, item, did: str) -> None:
        """추적을 끈 디버프는 흐리게 + '추적 안 함'(버프 목록과 같은 구분, 0.32.0)."""
        from .settings_layout import style_tracked_item
        buff = self._catalog.get(did)
        settings = self._settings.get(did)
        pm = _pixmap(buff.display_image or buff.match_icon, 32) if buff is not None else None  # 목록 칸(32)과 같게
        style_tracked_item(item, self._display_name(did), pm, settings is not None and settings.hidden, "디버프")

    def _current_id(self) -> str | None:
        item = self.debuff_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    # ---- 등록/삭제/순서 ----
    def _new_id(self) -> str:
        n = 1
        while f"debuff_{n}" in self._catalog:
            n += 1
        return f"debuff_{n}"

    def _on_register(self) -> None:
        """빈 아이콘·이름 '-'로 하단에 추가, 오른쪽에서 설정."""
        new_id = self._new_id()
        catalog_mod.register_buff(
            new_id,
            catalog_mod.NONE_MATCH_ICON,
            None,
            icon_dir=USER_DEBUFF_ICON_DIR,
            image_dir=USER_DEBUFF_ICON_DIR,
        )
        self._catalog = {b.id: b for b in available_debuff_catalog()}
        self._settings, self._order = self._load_state()
        self._settings[new_id].name = "-"
        self._current = new_id
        self._save()
        self._rebuild_list()
        self.catalog_changed.emit()

    def _on_delete(self) -> None:
        did = self._current_id()
        if did is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle("디버프 삭제")
        is_default = did in catalog_mod.default_debuff_ids()
        box.setText(
            f"'{did}' 기본 디버프를 목록에서 뺄까요?\n(배포돼도 계속 숨겨져요)"
            if is_default
            else f"'{did}' 디버프를 삭제할까요?\n(매칭 아이콘 파일이 삭제돼요)"
        )
        yes = box.addButton("예", QMessageBox.ButtonRole.YesRole)
        box.addButton("아니오", QMessageBox.ButtonRole.NoRole)
        box.exec()
        if box.clickedButton() is not yes:
            return
        if is_default:
            config.add_removed_default(did, "debuffTracker")
        catalog_mod.delete_buff(did, dirs=catalog_mod.DEBUFF_DELETE_DIRS)
        self._settings.pop(did, None)
        if did in self._order:
            self._order.remove(did)
        self._current = None
        self._reload()

    def _reload(self, select: str | None = None) -> None:
        self._catalog = {b.id: b for b in available_debuff_catalog()}
        self._settings, self._order = self._load_state()
        self._current = select
        self._save()
        self._rebuild_list()
        self.catalog_changed.emit()

    def _move(self, delta: int) -> None:
        did = self._current_id()
        if did is None or did not in self._order:
            return
        i = self._order.index(did)
        j = i + delta
        if not (0 <= j < len(self._order)):
            return
        self._order[i], self._order[j] = self._order[j], self._order[i]
        self._current = did
        self._save()
        self._rebuild_list()
        self.tracking_changed.emit()

    def _on_dropped(self, order: list[str], dropped: str | None) -> None:
        """끌어서 놓은 순서를 ▲▼과 같은 경로로 저장하고 오버레이에 바로 반영."""
        if sorted(order) != sorted(self._order):  # 이동만(삭제·복제 없음)
            self._rebuild_list()
            return
        self._order = list(order)
        self._current = dropped if dropped in self._order else self._current
        self._save()
        self._rebuild_list()
        self.tracking_changed.emit()

    # ---- 폼 ----
    def _build_form_panel(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)

        # --- 그룹 1: 아이콘(이름 + 매칭 아이콘) ---
        icon_box = QGroupBox("아이콘")
        iv = QVBoxLayout(icon_box)
        iv.setSpacing(6)
        iv.addWidget(section_label("이름"))
        self.name_edit = QLineEdit()
        self.name_edit.editingFinished.connect(self._save_name)
        iv.addWidget(self.name_edit)

        iv.addWidget(section_label("찾을 아이콘"))
        match_row = QHBoxLayout()
        self.match_slot = icon_slot()
        match_row.addWidget(self.match_slot)
        self.match_capture_btn = QPushButton("영역에서 가져오기")
        self.match_capture_btn.setToolTip(
            "화면에서 아이콘을 드래그로 집어 매칭 아이콘으로 저장(돋보기 지원)"
        )
        self.match_capture_btn.clicked.connect(self._capture_match_icon)
        match_row.addWidget(self.match_capture_btn)
        file_btn = QPushButton("파일 선택")
        file_btn.clicked.connect(self._pick_match_icon)
        match_row.addWidget(file_btn)
        match_row.addStretch(1)
        iv.addLayout(match_row)
        self.match_note = hint_label("")  # 아이콘 집기: 저장하지 않은 이유(깜빡임·회색·가려짐) 한 줄
        self.match_note.setStyleSheet(f"color:{color('warn')};")
        self.match_note.hide()
        iv.addWidget(self.match_note)
        v.addWidget(icon_box)

        # --- 그룹 2: 표시 ---
        show_box = QGroupBox("표시")
        sv = QVBoxLayout(show_box)
        sv.setSpacing(6)
        # '이 디버프 추적'(0.32.0 — 예전 '오버레이에 표시', 자리 그대로·사용자 결정). 끄면 사라짐 경고는 흐리게.
        from .settings_layout import track_check
        self.display_check = track_check("디버프")
        self.display_check.toggled.connect(self._form_changed)
        sv.addWidget(self.display_check)
        self.warn_gone_check = checkbox("사라짐 경고 (보스에서 떨어지면 알림)")
        self.warn_gone_check.setToolTip(
            "걸어둔 디버프가 보스에서 떨어지면 오버레이에 빨간 테두리+X로 표시하고 "
            "소리로 알려요.\n※ 영역에 보스 체력바가 보여야 작동해요."
        )
        self.warn_gone_check.toggled.connect(self._form_changed)
        sv.addWidget(self.warn_gone_check)
        self.bar_status = hint_label("")
        sv.addWidget(self.bar_status)
        v.addWidget(show_box)

        v.addStretch(1)
        return panel

    def _on_select(self, _row: int) -> None:
        did = self._current_id()
        self._current = did
        cooldown = self.__dict__.get("cooldown")
        if cooldown is not None:
            cooldown.select(did)
        if did is None:
            return
        s = self._settings[did]
        buff = self._catalog.get(did)
        self._loading = True
        self._name_id = did
        self.name_edit.setText(self._display_name(did))
        self._set_slot(self.match_slot, buff.match_icon if buff else None, "▣")
        self.display_check.setChecked(not s.hidden)
        self.warn_gone_check.setChecked(s.alert.warn_gone)
        self.warn_gone_check.setEnabled(not s.hidden)
        if cooldown is not None:
            cooldown.set_tracked(not s.hidden)
        self._loading = False

    def _form_changed(self) -> None:
        if self._loading or self._current is None:
            return
        s = self._settings[self._current]
        s.hidden = not self.display_check.isChecked()  # '이 디버프 추적' 끔(config 키는 hidden 그대로)
        s.alert.warn_gone = self.warn_gone_check.isChecked()
        self.warn_gone_check.setEnabled(not s.hidden)
        cooldown = self.__dict__.get("cooldown")
        if cooldown is not None:
            cooldown.set_tracked(not s.hidden)
        item = self.debuff_list.currentItem()
        if item is not None and item.data(Qt.ItemDataRole.UserRole) == self._current:
            self._style_item(item, self._current)
        self._save()
        self.tracking_changed.emit()

    def set_bar_status(self, seen: bool) -> None:
        """사라짐 경고 가능 여부(영역에 보스 체력바가 인식됐는지)를 안내."""
        if seen:
            self.bar_status.setText("✓ 보스 체력바 인식됨 — 사라짐 경고 작동")
            self.bar_status.setStyleSheet(f"color:{color('ok')}; font-size:12px;")
        else:
            self.bar_status.setText(
                "체력바가 안 보여요 — 사라짐 경고를 쓰려면 영역에 보스 체력바를 포함하세요."
            )
            self.bar_status.setStyleSheet(f"color:{color('warn')}; font-size:12px;")

    def _save_name(self) -> None:
        if self._loading or self._name_id is None:
            return
        s = self._settings.get(self._name_id)
        if s is None or s.name == self.name_edit.text().strip():
            return
        s.name = self.name_edit.text().strip()
        self._save()
        self._restyle(self._name_id)  # 0.53.2: 다시 만들지 않고 그 줄만(버프와 같음)
        self.tracking_changed.emit()

    def _pick_match_icon(self) -> None:
        did = self._current
        if did is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "매칭 아이콘 선택", "", "이미지 (*.png)"
        )
        if not path:
            return
        catalog_mod.set_match_icon(did, Path(path), icon_dir=USER_DEBUFF_ICON_DIR)
        self._reload(select=did)

    def _capture_match_icon(self) -> None:
        """화면에서 아이콘을 드래그로 집어(돋보기 지원) 매칭 아이콘으로 저장."""
        did = self._current
        if did is None:
            return
        _capture_icon_to(self, did, self._on_match_captured)

    def _on_match_captured(self, did: str, tmp: Path, ok: bool) -> None:
        if not ok or not tmp.exists():
            return
        catalog_mod.set_match_icon(did, tmp, icon_dir=USER_DEBUFF_ICON_DIR, scale=self.interface_scale())
        self._reload(select=did)

    def _set_slot(self, slot, path: Path | None, placeholder: str) -> None:
        pm = _pixmap(path, 40)
        if pm is not None:
            slot.setPixmap(pm)
        else:
            slot.setText(placeholder)
