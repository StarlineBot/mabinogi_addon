"""버프·디버프 트래커: 오른쪽 설정 칸만 스크롤, 숫자 칸은 클릭한 뒤에만 휠(12-19 사용자 결정 — 0.75.0 후보 반려).

- '＋ 추가' 단추가 스크롤해야 보이던 문제: 쿨다운 알림·파티원 빠짐 알림 상자로 오른쪽 칸이 길어져 페이지 전체가 늘어났다.
  → 왼쪽 목록과 '＋ 추가' 줄은 창 높이에 맞게 늘 보이고, 오른쪽 설정 칸만 자기 안에서 스크롤.
- 스크롤하다 '수호의 축복' 120초가 122초로 바뀜: 포커스 없는 숫자 칸이 휠을 받았다 → 앱 전체에서 클릭한 칸만 휠로 바뀜.
"""

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox, QGroupBox, QScrollArea, QSpinBox, QVBoxLayout, QWidget

from mabinogi_addon.tracker.debuff_cooldown import COLLAPSE, GUARDIAN
from mabinogi_addon.ui.widgets import SuffixSpinBox, install_wheel_guard
from test_debuff_cooldown import set_creator
from test_navigation import window


def _as(window, monkeypatch, creator):
    w, app = window
    set_creator(monkeypatch, creator)
    w.settings_tab.login_changed.emit()  # 버프 목록 다시 읽음(수호의 축복은 제작자만)
    w.debuff_tab.cooldown.login_refresh()
    w._tabs.setCurrentIndex(0)
    return w, app


def _pick(w, app, kind, bid):
    if kind == "buff":
        w._tracker_tabs.setCurrentIndex(0)
        tab = w.buff_tab
        tab.buff_list.setCurrentRow(tab._order.index(bid) + 1)  # 맨 위는 기준 버프
    else:
        w._tracker_tabs.setCurrentIndex(1)
        tab = w.debuff_tab
        tab.debuff_list.setCurrentRow(tab._order.index(bid))
    for _ in range(4):
        app.processEvents()
    return tab


@pytest.mark.parametrize("creator", [True, False])
def test_add_button_visible_without_page_scroll(window, monkeypatch, creator):
    w, app = _as(window, monkeypatch, creator)
    first_buff = next(b for b in w.buff_tab._order if b != GUARDIAN)
    picks = [("buff", first_buff), ("debuff", COLLAPSE)] + ([("buff", GUARDIAN)] if creator else [])
    for kind, bid in picks:
        tab = _pick(w, app, kind, bid)
        page = w._tracker_tabs.currentWidget()
        bottom = tab.add_btn.mapTo(page.viewport(), QPoint(0, tab.add_btn.height())).y()
        state = (kind, bid, w.width(), w.height(), page.verticalScrollBar().maximum(), bottom, page.viewport().height())
        assert (w.width(), w.height()) == (790, 864), state
        assert not tab._columns.stacked, state
        assert page.verticalScrollBar().maximum() == 0, state  # 페이지 전체 스크롤 없음
        assert 0 < bottom <= page.viewport().height(), state  # '＋ 추가' 줄이 늘 보임
        side = tab._columns.right_scroll
        assert side.widget() is tab.form_panel
        if creator and bid in (GUARDIAN, COLLAPSE):  # 쿨다운·파티원 상자로 길어진 설정은 오른쪽 칸만 스크롤
            assert side.verticalScrollBar().maximum() > 0, state


def test_right_column_scrolls_to_reveal_last_box(window, monkeypatch):
    w, app = _as(window, monkeypatch, True)
    tab = _pick(w, app, "buff", GUARDIAN)
    side = tab._columns.right_scroll
    editor = tab.form_panel.findChildren(QGroupBox)
    box = max((b for b in editor if b.isVisibleTo(tab.form_panel)), key=lambda b: b.mapTo(tab.form_panel, QPoint()).y())  # 맨 아래 상자
    side.verticalScrollBar().setValue(side.verticalScrollBar().maximum())
    app.processEvents()
    bottom = box.mapTo(side.viewport(), QPoint(0, box.height())).y()
    assert 0 < bottom <= side.viewport().height()  # 맨 아래 상자 끝까지 보임
    assert tab.form_panel.width() >= tab.form_panel.minimumSizeHint().width()  # 스크롤 막대 자리 때문에 잘리지 않음


# ---- 휠: 클릭한 칸만 ----

def _wheel(widget, steps=1):
    centre = QPointF(widget.width() / 2, widget.height() / 2)
    events = []
    for _ in range(steps):
        event = QWheelEvent(centre, QPointF(widget.mapToGlobal(centre.toPoint())), QPoint(0, 0), QPoint(0, 120),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(widget, event)
        events.append(event)
    return events


def _page():
    app = QApplication.instance() or QApplication([])
    install_wheel_guard(app)
    area = QScrollArea()
    area.setWidgetResizable(True)
    inner = QWidget()
    layout = QVBoxLayout(inner)
    spin = SuffixSpinBox()
    spin.setRange(0, 999)
    spin.setValue(120)
    plain, double, combo = QSpinBox(), QDoubleSpinBox(), QComboBox()
    plain.setValue(5)
    double.setValue(1.0)
    combo.addItems(["가", "나", "다"])
    for widget in (spin, plain, double, combo):
        layout.addWidget(widget)
        layout.addSpacing(400)
    area.setWidget(inner)
    area.resize(300, 300)
    area.show()
    app.processEvents()
    spin.clearFocus()  # 창이 뜨면 첫 칸이 포커스를 받는다 — '클릭 안 한 칸'으로 시작
    app.processEvents()
    return app, area, spin, plain, double, combo


def test_unfocused_number_boxes_ignore_wheel_and_page_scrolls():
    app, area, spin, plain, double, combo = _page()
    try:
        for widget in (spin, plain, double, combo):
            assert widget.focusPolicy() != Qt.FocusPolicy.WheelFocus  # 휠로 포커스를 가져가지 않음
        assert not any(widget.hasFocus() for widget in (spin, plain, double, combo))
        before = (spin.value(), plain.value(), double.value(), combo.currentIndex())
        events = _wheel(spin, 2) + _wheel(plain) + _wheel(double) + _wheel(combo)
        app.processEvents()
        assert (spin.value(), plain.value(), double.value(), combo.currentIndex()) == before  # 120 → 122 안 됨
        # 받지 않음 → 실제(시스템) 휠은 Qt가 부모(페이지 스크롤)로 넘긴다(test_blackbox_public 보관 시간 칸과 같은 확인)
        assert not any(event.isAccepted() for event in events)
        assert not spin.hasFocus()
    finally:
        area.close()


def test_focused_number_box_changes_with_wheel():
    app, area, spin, plain, double, combo = _page()
    try:
        area.activateWindow()
        spin.setFocus(Qt.FocusReason.MouseFocusReason)  # 클릭한 칸
        app.processEvents()
        assert spin.hasFocus()
        _wheel(spin, 2)
        assert spin.value() == 122
    finally:
        area.close()
