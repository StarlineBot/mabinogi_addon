"""No network on input edits; results retain their exact request/input identity."""

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame, QLabel

from mabinogi_addon.market.fee import calc_distribution
from mabinogi_addon.ui.distribution_tab import DistributionTab
from mabinogi_addon.ui.exchange_tab import ExchangeTab


def test_distribution_edits_and_out_of_order_results(monkeypatch):
    QApplication.instance() or QApplication([])
    requests = []

    class Thread:
        def __init__(self, *, target, args, daemon):
            self.args = args

        def start(self):
            requests.append(self.args)

    monkeypatch.setattr("mabinogi_addon.ui.distribution_tab.threading.Thread", Thread)
    tab = DistributionTab()
    try:
        tab.price_spin.setValue(100)
        tab.count_spin.setValue(4)
        assert requests == []
        tab._on_calc()
        first = requests[-1]
        tab.price_spin.setValue(200)
        assert "입력이 변경됨" in tab.result_status.text()
        assert len(requests) == 1
        tab._on_calc()
        second = requests[-1]

        def payload(request):
            serial, sale, count, membership = request
            return serial, calc_distribution(sale, count, membership, {}), sale, count, membership, ""

        tab._show(payload(second))
        before = tab._result_input
        tab._show(payload(first))
        assert tab._result_input == before == (2000000, 4, True)
        assert tab.result_status.text() == "계산 완료"
        tab.count_spin.setValue(5)
        assert tab.result_status.text() == "입력 변경됨 · 아래는 이전 계산 결과"
        assert len(requests) == 2
        tab.count_spin.setValue(4)
        assert tab.result_status.text() == "계산 완료"
        tab._on_calc()
        third = requests[-1]
        tab.price_spin.setValue(0)
        tab._on_calc()
        tab._show(payload(third))
        assert tab._result_input is None
    finally:
        tab.close()


@pytest.fixture
def shown():
    """계산 결과까지 채운 탭 — calc(판매가 만, 인원)로 다시 계산(네트워크 없음)."""
    app = QApplication.instance() or QApplication([])
    app.clipboard().setText("원래 것")
    tab = DistributionTab()
    tab.resize(560, 520)

    def calc(man, count=4, prices=None):
        tab.price_spin.setValue(man)
        tab.count_spin.setValue(count)
        sale, count, membership = tab._inputs()
        result = calc_distribution(sale, count, membership, prices or {})
        tab._request_id += 1
        tab._show((tab._request_id, result, sale, count, membership, ""))
        tab.show()
        app.processEvents()
        return result["best"]

    def cards():
        return [w for i in range(tab.grid.count()) if (w := tab.grid.itemAt(i).widget()).objectName() == "card"]

    def best_card():
        return next(c for c in cards() if c.findChildren(QLabel)[0].text().startswith("⭐"))

    yield tab, calc, cards, best_card, app.clipboard()
    tab.close()


def coupons(cheap):
    """쿠폰 시세 — cheap이면 50% 쿠폰이 가장 이득."""
    from mabinogi_addon.market import fee
    return {c["name"]: (1000 if cheap and c["pct"] == .5 else 500_000_000) for c in fee.COUPONS if c["name"]}


@pytest.mark.parametrize("man, cheap", [(10_000, True), (1_000, False)])   # 쿠폰이 ⭐ · '쿠폰 없음'이 ⭐
def test_best_card_copies_plain_number(shown, man, cheap):
    tab, calc, _cards, best_card, clipboard = shown
    best = calc(man, 4, coupons(cheap))
    assert (best["name"] is not None) == cheap
    card = best_card()
    assert card.cursor().shape() == Qt.CursorShape.PointingHandCursor and card.toolTip() == "누르면 1인당 금액을 복사해요"
    want = str(best["per_person"])
    assert want.isdigit()
    spots = [QPoint(3, 3), QPoint(card.width() - 3, card.height() - 3), *(x.geometry().center() for x in card.findChildren(QLabel))]
    for spot in spots:   # 가장자리도 글자 위도 — 실제 마우스처럼 그 자리에 있는 위젯에 보냄
        clipboard.setText("원래 것")
        target = card.childAt(spot) or card
        QTest.mouseClick(target, Qt.MouseButton.LeftButton, pos=target.mapFrom(card, spot))
        assert clipboard.text() == want, spot
    assert tab.result_status.text() == f"1인당 {best['per_person']:,} 복사했어요"
    clipboard.setText("원래 것")
    QTest.mouseClick(card, Qt.MouseButton.RightButton)
    QTest.mousePress(card, Qt.MouseButton.LeftButton)
    QTest.mouseRelease(card, Qt.MouseButton.LeftButton, pos=QPoint(card.width() + 40, 5))   # 밖에서 떼면 취소
    assert clipboard.text() == "원래 것"


def test_other_cards_are_not_clickable(shown):
    tab, calc, cards, best_card, clipboard = shown
    prices = coupons(True)
    prices[next(iter(prices))] = None   # 매물 없는 쿠폰 표시는 그대로
    calc(10_000, 4, prices)
    others = [c for c in cards() if c is not best_card()]
    assert len(others) == len(cards()) - 1 and any("쿠폰 가격 조회 안됨" in x.text() for c in others for x in c.findChildren(QLabel))
    for card in others:
        assert type(card) is QFrame and card.cursor().shape() == Qt.CursorShape.ArrowCursor and not card.toolTip()
        QTest.mouseClick(card, Qt.MouseButton.LeftButton)
    assert clipboard.text() == "원래 것" and tab.result_status.text() == "계산 완료"


def test_copy_after_edit_says_it_is_the_old_result(shown):
    tab, calc, _cards, best_card, clipboard = shown
    old = calc(10_000, 4)["per_person"]
    tab.count_spin.setValue(5)
    QTest.mouseClick(best_card(), Qt.MouseButton.LeftButton)
    assert clipboard.text() == str(old)
    assert tab.result_status.text() == f"이전 계산 결과 {old:,}을 복사했어요 · 입력 변경됨"
    tab.count_spin.setValue(6)
    assert tab.result_status.text() == "입력 변경됨 · 아래는 이전 계산 결과"
    new = calc(10_000, 6)["per_person"]
    QTest.mouseClick(best_card(), Qt.MouseButton.LeftButton)
    assert new != old and clipboard.text() == str(new)
    tab._copy(24_015_002)
    tab.count_spin.setValue(7)
    tab._copy(24_015_002)
    assert tab.result_status.text() == "이전 계산 결과 24,015,002를 복사했어요 · 입력 변경됨"


@pytest.mark.parametrize("amount, copied, text", [
    (99_999_999, "99999999", "1인당 99,999,999 복사했어요"),
    (100_000_000, "100000000", "1억 수표 1장 · 100,000,000 복사했어요"),
    (100_210_000, "210000", "1억 수표 1장 + 210,000 · 210,000 복사했어요"),
    (200_000_000, "100000000", "1억 수표 2장 · 100,000,000 복사했어요"),
    (250_000_000, "50000000", "1억 수표 2장 + 50,000,000 · 50,000,000 복사했어요")])
def test_copy_leaves_out_full_checks(shown, amount, copied, text):
    """인게임 수표가 한 장에 최대 1억 — 1억 단위는 빼고 나머지만(딱 떨어지면 1억), 카드 글은 전체 금액."""
    tab, calc, _cards, _best_card, clipboard = shown
    calc(10_000, 4)
    row = {"label": "쿠폰 없음", "available": True, "per_person": amount, "fee_after": 0, "pct": 0, "coupon_price": 0}
    card = tab._card(row, row, str)
    assert f"1인당 {amount:,}" in card.findChildren(QLabel)[1].text()
    QTest.mouseClick(card, Qt.MouseButton.LeftButton)
    assert clipboard.text() == copied and tab.result_status.text() == text
    tab.count_spin.setValue(5)
    QTest.mouseClick(card, Qt.MouseButton.LeftButton)
    stale = "이전 계산 결과 99,999,999를 복사했어요 · 입력 변경됨" if amount < 100_000_000 else f"이전 계산 결과 · {text} · 입력 변경됨"
    assert clipboard.text() == copied and tab.result_status.text() == stale


def test_copy_hint_shows_once_with_a_clickable_card(shown):
    from mabinogi_addon.ui.distribution_tab import COPY_HINT
    tab, calc, _cards, best_card, _clipboard = shown

    def hints():
        return [w for i in range(tab.grid.count()) if isinstance(w := tab.grid.itemAt(i).widget(), QLabel) and w.text() == COPY_HINT]

    assert not hints()
    calc(10_000, 4)
    calc(20_000, 4)
    assert len(hints()) == 1 and COPY_HINT.count("\n") == 1
    for width in (560, 300):   # 좁혀도 글이 잘리지 않게 접힘
        tab.resize(width, 700)
        QApplication.processEvents()
        label = hints()[0]
        assert label.height() >= label.heightForWidth(label.width()) and label.geometry().bottom() < best_card().geometry().top()
    tab.price_spin.setValue(0)
    tab._on_calc()
    assert not hints()


def test_zero_per_person_is_not_clickable(shown):
    tab, _calc, _cards, _best, _clipboard = shown
    row = {"label": "쿠폰 없음", "available": True, "per_person": 0, "fee_after": 0, "pct": 0, "coupon_price": 0}
    card = tab._card(row, row, str)
    assert type(card) is QFrame and card.cursor().shape() == Qt.CursorShape.ArrowCursor


def test_exchange_failure_is_not_left_as_loading():
    QApplication.instance() or QApplication([])
    tab = ExchangeTab()
    try:
        tab._pending = "test"
        tab.asof.setText("시세 확인 중")
        tab._show_fail(("test", "읽기 실패"))
        assert tab.asof.text() == "시세 조회 실패"
        assert tab.table.item(0, 0).text() == "읽기 실패"
    finally:
        tab.close()


def test_distribution_worker_signal_keeps_request_and_input_identity(monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr("mabinogi_addon.ui.distribution_tab.config.get_nexon_api_key", lambda: None)
    tab = DistributionTab()
    try:
        tab.price_spin.setValue(100)
        tab.count_spin.setValue(2)
        tab._request_id = 7
        tab._work(7, *tab._inputs())
        assert tab._result_input == tab._inputs()
        assert tab.result_status.text() == "계산 완료"
        assert "API 키" in tab.note_lbl.text()
    finally:
        tab.close()


def test_sidebar_font_growth_and_return_preserve_selection(monkeypatch):
    from PySide6.QtGui import QFont
    from mabinogi_addon.ui.dungeon_cost_tab import DungeonCostTab

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ExchangeTab, '_work', lambda *args: None)
    cost, exchange = DungeonCostTab(), ExchangeTab()
    sidebars = (cost.dungeons, exchange.region_list)
    try:
        for widget in (cost, exchange):
            widget.resize(790, 760)
            widget.show()
        for sidebar in sidebars:
            sidebar.setCurrentRow(1)
        measurements = []
        overflow = []
        for pixels in (12, 20, 28, 12):
            for sidebar in sidebars:
                font = QFont(sidebar.font())
                font.setFamily('Noto Sans CJK KR')
                font.setPixelSize(pixels)
                sidebar.setFont(font)
            for _ in range(10):
                app.processEvents()
            widths = [s.width() for s in sidebars]
            heights = [s.visualItemRect(s.item(0)).height() for s in sidebars]
            assert widths[0] == widths[1] >= 136
            assert heights[0] == heights[1]
            for sidebar in sidebars:
                assert sidebar.currentRow() == 1
                detail = (pixels, sidebar.width(), sidebar.viewport().width(),
                          sidebar.sizeHintForColumn(0), sidebar.horizontalScrollBar().maximum())
                print('SIDEBAR_WIDTH', detail)
                if sidebar.horizontalScrollBar().maximum():
                    sidebar.grab().save('/tmp/qa-sidebar-large-font-rounding.png')
                    overflow.append(detail)
            measurements.append((pixels, widths[0], heights[0]))
        assert measurements[0] == measurements[-1]
        print('SIDEBAR_FONT_ROUNDTRIP', measurements)
        assert not overflow, overflow
    finally:
        cost.shutdown()
        for widget in (cost, exchange):
            widget.close()
            widget.deleteLater()
        app.processEvents()


def test_exchange_opens_with_first_dungeon_only_when_first_shown(monkeypatch):
    # 명세 12절(2026-10-29): 던전 입장 계산기처럼 첫 던전이 선택된 채 열린다. 시세 조회는 탭이 처음 보일 때만
    # (앱 시작·탭 생성 때 미리 조회하지 않음), 사용자가 고른 던전은 그대로 둔다.
    calls = []
    monkeypatch.setattr(ExchangeTab, '_work', lambda self, region: calls.append(region))
    monkeypatch.setattr('mabinogi_addon.ui.exchange_tab.threading.Thread',
                        lambda target, args, daemon: type('T', (), {'start': lambda self: target(*args)})())
    tab = ExchangeTab()
    assert calls == [] and tab.region_list.currentItem() is None
    tab.show()
    first = tab.region_list.item(0).text()
    assert tab.region_list.currentItem().text() == first and calls == [first] and tab.title.text() == first
    tab.region_list.setCurrentRow(2)
    tab.hide()
    tab.show()
    assert tab.region_list.currentRow() == 2 and calls == [first, tab.region_list.item(2).text()]
    tab.close()
