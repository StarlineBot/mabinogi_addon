"""게임 위 오버레이 공용 관리 부품(docs/overlay-host-spec.md 1단계 — 4절 테스트)."""

import ast
import itertools
import os
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QRect

from mabinogi_addon import config
from mabinogi_addon.ui import overlay_host
from mabinogi_addon.ui.overlay_host import LockFollows, LockStore, PosStore, Slot, View, decide, host, shows_unlocked

UI = Path(__file__).resolve().parents[1] / "src" / "mabinogi_addon" / "ui"
# 렌더 기준 그림은 늘 tests/render_px/<이름>/ — tests/data는 게임 스크린샷만(여러 테스트가 통째로 훑어 판독해 본다, QA 12-22)
PX = Path(__file__).resolve().parent / "render_px" / "overlay_host"


@pytest.fixture(autouse=True)
def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ---- 순수 판단 진리표(2-2의 1~7) --------------------------------------------------------------------
ROWS = [
    # (설명, View 값, 보임)
    ("잠김·내용·게임 앞", dict(content=True, game_front=True), True),
    ("잠김·내용·우리 앱 앞", dict(content=True, own_front=True), False),
    ("잠김·내용·우리 앱 앞·구역 보임 옵션", dict(content=True, own_front=True, own_front_shows=True), True),
    ("잠김·내용·둘 다 아님", dict(content=True), False),
    ("잠김·내용 없음·게임 앞", dict(game_front=True), False),
    ("잠김·기능 끔", dict(content=True, game_front=True, active=False), False),
    ("잠김·게이트 닫힘", dict(content=True, game_front=True, gate_open=False), False),
    ("잠김·일시정지", dict(content=True, game_front=True, paused=True), False),
    ("풀림·게임 앞", dict(locked=False, game_front=True), True),
    ("풀림·우리 앱 앞", dict(locked=False, own_front=True), True),
    ("풀림·둘 다 아님(바뀌는 동작 — 쿨다운 견본도 숨음)", dict(locked=False), False),
    ("풀림·둘 다 아님·끄는 중", dict(locked=False, dragging=True), True),
    ("풀림·기능 끔", dict(locked=False, game_front=True, active=False), False),
    ("풀림·게이트 닫힘(견본은 게이트 무관)", dict(locked=False, game_front=True, gate_open=False), True),
    ("풀림·일시정지", dict(locked=False, game_front=True, paused=True), False),
    ("편집·편집에서 풂·일시정지·기능 끔·내용 없음", dict(editing=True, edit_unlocked=True, paused=True, active=False), True),
    ("편집·안 풂·탭 풀림·게임 앞", dict(editing=True, locked=False, game_front=True), False),
    ("편집·안 풂·잠김·내용·게임 앞", dict(editing=True, content=True, game_front=True), False),
    ("편집에서 풂·안 쓰는 창", dict(editing=True, edit_unlocked=True, used=False), False),
    ("안 쓰는 창·풀림", dict(locked=False, game_front=True, used=False), False),
    ("미리보기·게임도 우리 앱도 뒤·기능 끔·내용 없음", dict(preview=True, active=False), True),
    ("미리보기·게이트 닫힘(보스바 없음)", dict(preview=True, content=True, game_front=True, gate_open=False), True),
    ("미리보기·일시정지", dict(preview=True, game_front=True, paused=True), False),
    ("미리보기·편집 중·안 풂", dict(preview=True, editing=True, game_front=True), False),
    ("미리보기·권한 없음", dict(preview=True, game_front=True, allowed=False), False),
    ("미리보기·종료 중", dict(preview=True, game_front=True, shutting_down=True), False),
    ("권한 없음", dict(content=True, game_front=True, allowed=False), False),
    ("편집에서 풂·권한 없음", dict(editing=True, edit_unlocked=True, allowed=False), False),
    ("종료 중", dict(content=True, game_front=True, shutting_down=True), False),
    # 견본 없는 창(생명바·단축바 조각·도르카): 풀려 있어도 게임·자기 화면에서 내용이 있을 때만
    ("견본 없는 창·풀림·내용 없음", dict(locked=False, unlocked_sample=False, game_front=True), False),
    ("견본 없는 창·풀림·내용 있음", dict(locked=False, unlocked_sample=False, content=True, game_front=True), True),
    ("견본 없는 창·풀림·딴 탭", dict(locked=False, unlocked_sample=False, content=True, own_front=True), False),
    ("견본 없는 창·풀림·자기 탭", dict(locked=False, unlocked_sample=False, content=True, own_front=True, own_front_shows=True), True),
    ("견본 없는 창·끄는 중", dict(locked=False, unlocked_sample=False, dragging=True, own_front=True), True),
    ("견본 없는 창·편집에서 풂", dict(unlocked_sample=False, editing=True, edit_unlocked=True), True),
]


@pytest.mark.parametrize("name,values,visible", ROWS, ids=[r[0] for r in ROWS])
def test_decide_truth_table(name, values, visible):
    assert decide(View(**values)) is visible


def test_pinned_window_is_never_unlocked_shape():
    """자동 자리에 붙은 창(요리 바): 설정·화면 편집과 상관없이 잠금 모양, 보이기 규칙은 그대로."""
    for values in (dict(locked=False, game_front=True, content=True, unlocked_sample=False), dict(edit_unlocked=True, editing=True)):
        assert shows_unlocked(View(**values)) and not shows_unlocked(View(pinned=True, **values))
        assert decide(View(pinned=True, **values)) is decide(View(**values)) is True


def test_decide_rules_hold_for_every_combination():
    """2-2 규칙을 모든 조합에서: 1·2는 늘 숨김, 3 편집에서 푼 창은 늘 보임, 4 일시정지는 편집 풀기 말고 숨김."""
    keys = [k for k in View.__dataclass_fields__]
    for bits in itertools.product((False, True), repeat=len(keys)):
        v = View(**dict(zip(keys, bits)))
        got = decide(v)
        if v.shutting_down or not v.allowed or not v.used:
            assert not got
        elif v.edit_unlocked:
            assert got
        elif v.editing or v.paused:
            assert not got
        elif v.preview:
            assert got
        elif not v.locked and v.dragging:
            assert got
        elif v.locked or not v.unlocked_sample:
            assert got == (v.active and v.content and v.gate_open and (v.game_front or v.own_front and v.own_front_shows))
        else:
            assert got == (v.active and (v.game_front or v.own_front))


# ---- 부품 ----------------------------------------------------------------------------------------
class _Store:
    def __init__(self, locked=True, pos=None):
        self.locked, self.pos, self.saved_pos = locked, pos, []

    def lock(self):
        return LockStore(lambda: self.locked, lambda v: setattr(self, "locked", v))

    def place(self):
        def save(point):
            self.pos = QPoint(point)
            self.saved_pos.append((point.x(), point.y()))
            return True
        return PosStore(lambda: self.pos, save)


def _slot(store, **kw):
    from mabinogi_addon.ui.cooldown_list_overlay import CooldownListOverlay
    ov = CooldownListOverlay()
    front = kw.pop("front", (True, False))
    return ov, Slot("t", "시험 창", overlay_host.COMBAT, overlay=ov, lock=kw.pop("lock", store.lock()),
                    pos=store.place(), front=lambda: front, **kw)


def test_register_restores_saved_position_and_drop_saves_same_format():
    store = _Store(pos=QPoint(123, 45))
    ov, slot = _slot(store, default_pos=lambda o: QPoint(9, 9))
    host().register(slot)
    assert (ov.x(), ov.y()) == (123, 45)  # 저장 자리 복원(기본 자리 아님)
    ov.move(300, 200)
    ov.moved.emit()  # 끌어 놓음
    assert store.saved_pos == [(300, 200)]


def test_default_position_until_saved_then_fixed():
    store = _Store()
    ov, slot = _slot(store, default_pos=lambda o: QPoint(7, 8), content=lambda: True)
    host().register(slot)
    assert (ov.x(), ov.y()) == (7, 8)
    host().refresh("t")
    assert ov.isVisible() and (ov.x(), ov.y()) == (7, 8)
    ov.move(50, 60)
    ov.moved.emit()
    host().refresh("t")
    assert (ov.x(), ov.y()) == (50, 60)  # 저장 뒤엔 기본 자리로 안 돌아감


def test_window_never_shows_itself_only_host_does():
    """잠금을 풀어도 창이 스스로 뜨지 않는다 — 부품이 판단해 띄움."""
    store = _Store(locked=False)
    ov, slot = _slot(store, front=(False, False))
    host().register(slot)
    host().refresh("t")
    assert not ov.isVisible()  # 게임도 우리 앱도 앞이 아님 → 견본도 숨김
    ov.set_locked(False)
    assert not ov.isVisible()
    slot.front = lambda: (True, False)
    host().refresh("t")
    assert ov.isVisible() and not ov.locked


def test_edit_unlock_does_not_touch_tab_lock_and_finish_saves_lock():
    store = _Store(locked=True)
    ov, slot = _slot(store)
    host().register(slot)
    host().set_edit_unlocked("t", True)
    assert store.locked is True  # 탭 잠금 값 그대로
    assert ov.isVisible() and not ov.locked  # 편집 견본
    store.locked = False  # 탭에서 풀어 둔 창을 편집에서 체크했다가 끝냄
    host().set_edit_unlocked("t", False)
    assert store.locked is True  # 끝내기 = 잠금으로 저장
    assert ov.locked


def test_lock_follows_is_never_saved():
    tab = {"locked": False}
    store = _Store()
    ov, slot = _slot(store, lock=LockFollows(lambda: tab["locked"]))
    host().register(slot)
    host().set_edit_unlocked("t", True)
    host().set_edit_unlocked("t", False)
    assert tab["locked"] is False  # 따르는 잠금은 부품이 바꾸지 않음


def test_shutdown_closes_registered_windows():
    store = _Store()
    ov, slot = _slot(store, content=lambda: True)
    host().register(slot)
    host().refresh("t")
    assert ov.isVisible()
    host().shutdown()
    assert not ov.isVisible() and host().slot("t") is None


def test_edit_targets_group_one_row_per_edit_key():
    store = _Store()
    _, a = _slot(store, edit_key="pair")
    a.key = "a"
    host().register(a)
    _, b = _slot(store, edit_key="pair")
    b.key = "b"
    host().register(b)
    rows = host().edit_targets()
    assert [t.key for t in rows] == ["pair"]


# ---- 앱 연결(보스 체력 바·쿨다운) -------------------------------------------------------------------
from test_navigation import window  # noqa: E402,F401
from test_screen_edit import lock_all, set_creator, start  # noqa: E402


def test_shutdown_saves_edit_lock_for_boss_bar(window, monkeypatch):
    """화면 편집 끝내기 = 체크한 보스 체력 바 잠금 저장(탭 버튼 모양도), 편집 중엔 탭 값·버튼 그대로."""
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    bar = w.boss_tab.bar_section
    ed = start(w, app)
    ed.panel.show_off.setChecked(True)
    ed.panel.boxes["boss_bar"].setChecked(True)
    assert bar._cfg["locked"] and bar.lock_btn.isChecked() and config.load_boss_bar_overlay()["locked"]
    assert bar._overlay.isVisible() and not bar._overlay.locked
    ed.finish()
    assert bar._overlay.locked and bar.lock_btn.isChecked() and config.load_boss_bar_overlay()["locked"]


class _Screen:
    """QScreen 대신: 논리 자리·크기와 배율(Qt6 Windows처럼 시작점은 물리 그대로, 크기만 나눔)."""

    def __init__(self, x, y, w, h, dpr=1.0):
        self._g, self._dpr = QRect(x, y, w, h), dpr

    def geometry(self):
        return QRect(self._g)

    availableGeometry = geometry

    def devicePixelRatio(self):
        return self._dpr


def game_on(monkeypatch, w, rect, screens):
    """게임 창이 rect(물리)에 있고 모니터가 screens인 것으로."""
    from mabinogi_addon.ui import dpi
    real = dpi.window_logical
    monkeypatch.setattr(w._watcher, "game_window_rect", lambda: rect, raising=False)
    monkeypatch.setattr(dpi, "window_logical", lambda r, _=None: real(r, screens))


def test_game_window_maps_to_its_monitor_with_mixed_scaling():
    """주 150%(2560×1440) + 오른쪽 보조 100% + 왼쪽 보조 125%: 시작점에는 배율을 곱하지 않는다."""
    from mabinogi_addon.ui.dpi import window_logical
    main, right, left = _Screen(0, 0, 1707, 960, 1.5), _Screen(2560, 0, 1920, 1080), _Screen(-2560, 0, 2048, 1152, 1.25)
    screens = [main, right, left]
    assert window_logical((0, 0, 2560, 1440), screens) == (main, QRect(0, 0, 1707, 960))
    assert window_logical((2660, 90, 3860, 990), screens) == (right, QRect(2660, 90, 1200, 900))
    assert window_logical((-2435, 125, -935, 1125), screens) == (left, QRect(-2460, 100, 1200, 800))
    assert window_logical((9000, 0, 9100, 100), screens) == (None, None)


def test_reset_on_secondary_game_monitor_keeps_all_six_windows_there(window, monkeypatch):
    """고칠 것 1: 게임이 보조 모니터(왼쪽 -1920)면 '체크한 창 기본 자리로' 뒤 여섯 창 모두 그 모니터 안(예전엔 넷이 기본 모니터로)."""
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    left = QRect(-1920, 0, 1920, 1080)
    game_on(monkeypatch, w, (-1800, 100, -200, 1000), [_Screen(0, 0, 1707, 960, 1.5), _Screen(-1920, 0, 1920, 1080)])
    assert host().game_area() == left   # game_area를 바꿔치기하지 않고 실제 길로(게임 창 물리 좌표 → 모니터)
    boss, halo, cd = w.boss_tab, w.boss_tab.halo_capture, w.debuff_tab.cooldown
    ed = start(w, app)
    try:
        ed.panel.show_off.setChecked(True)
        for key in ("boss_bar", "boss_warn", "halo", "cooldown"):
            ed.panel.boxes[key].setChecked(True)
        ed.panel.reset_btn.click()
        windows = {"보스 체력 바": boss.bar_section._overlay, "보스 패턴 경고": boss._overlay,
                   "헤일로 카운트다운": halo._countdown, "헤일로 경고": halo._warning,
                   "쿨다운 목록": cd._list, "쿨다운 경고": cd._warning}
        for name, ov in windows.items():
            geo = ov.frameGeometry()
            assert left.contains(geo.topLeft()) and left.contains(geo.bottomRight()), (name, geo)
    finally:
        ed.finish()


def test_single_monitor_default_spots_unchanged(window, monkeypatch):
    """한 모니터(1920×1080)에서의 기본 자리는 그대로(명세: 바 129~186 → 경고 197)."""
    w, app = window
    one = QRect(0, 0, 1920, 1080)
    monkeypatch.setattr(host(), "game_area", lambda full=False: one)
    boss = w.boss_tab
    host().reset_position("boss_bar")
    bar = boss.bar_section._overlay
    assert (bar.x(), bar.y(), bar.y() + bar.height()) == ((1920 - bar.width()) // 2, 129, 186)
    host().reset_position("boss_warn")
    assert boss._overlay.y() == 197


# ---- 모양 그대로(바꾸기 전 렌더와 픽셀 비교) ---------------------------------------------------------
def _image(widget):
    from PySide6.QtGui import QColor, QImage
    img = QImage(widget.size(), QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    widget.render(img)
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    arr = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)
    return arr[:, :img.width()].copy()


def _baseline(name):
    from PySide6.QtGui import QImage
    img = QImage(str(PX / f"{name}.png")).convertToFormat(QImage.Format.Format_RGBA8888)
    arr = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)
    return arr[:, :img.width()].copy()


CI_FONTS = Path(os.environ.get("FONTCONFIG_FILE", "")).name == "fonts-ci.conf"


def _same(widget, name):
    if not CI_FONTS:  # 기준 그림은 CI 글꼴(배포 검사·CI와 같은 packaging/fonts-ci.conf)로 그림 — 다른 글꼴이면 크기부터 다름
        pytest.skip("CI 글꼴(FONTCONFIG_FILE=packaging/fonts-ci.conf)에서만 — 배포 검사가 돌림")
    got, want = _image(widget), _baseline(name)
    assert got.shape == want.shape, (name, got.shape, want.shape)
    diff = np.abs(got.astype(int) - want.astype(int)).max(axis=2)
    assert (diff > 8).mean() < 0.002, name  # 바꾸기 전(12-22) 렌더와 같음 — 글꼴 미세 차이만 허용


@pytest.mark.parametrize("locked", [True, False])
def test_boss_bar_render_same_as_before(locked):
    from mabinogi_addon.ui.boss_bar_overlay import BossBarOverlay
    b = BossBarOverlay(100)
    b.set_state("펠롬", 47, False, (90, 60, 30), "58")
    b.set_locked(locked)
    _same(b, f"bar_{locked}")
    e = BossBarOverlay(130)
    e.set_locked(locked)
    _same(e, f"bar_empty_{locked}")
    b.close()
    e.close()


@pytest.mark.parametrize("locked", [True, False])
def test_cooldown_list_render_same_as_before(locked):
    from PySide6.QtGui import QColor, QPixmap
    from mabinogi_addon.ui.cooldown_list_overlay import CooldownListOverlay
    pm = QPixmap(64, 64)
    pm.fill(QColor(200, 80, 40))
    ov = CooldownListOverlay()
    ov.set_sample_rows([(pm, "붕괴의 파동", "120초 전", False), (pm, "수호의 축복", "가능", True)])
    ov.set_locked(locked)
    if locked:
        ov._rows = [(pm, "붕괴의 파동", "8초", "soon"), (None, "수호의 축복", "가능", True), (pm, "스노우스톰", "120초 전", False)]
        ov.ready_since = {"수호의 축복": -1e9}
        ov._relayout()
    _same(ov, f"list_{locked}")
    ov.close()


@pytest.mark.parametrize("locked", [True, False])
def test_cooldown_warning_render_same_as_before(locked):
    """공용 부품 방식(on_change)으로 만든 쿨다운 경고도 예전 경고 창과 같은 그림."""
    from mabinogi_addon.ui.pattern_overlay import PatternWarningOverlay
    ov = PatternWarningOverlay(sample="붕괴의 파동 가능 10초 전", font_scale=.85, bold=False, text_color="#F2E8CB",
                               on_change=lambda: None)
    ov.set_locked(locked)
    if locked:
        ov.show_message("붕괴의 파동 가능 5초 전")
    assert not ov.isVisible()  # 스스로 뜨지 않음
    _same(ov, f"warn_{locked}")
    ov.close()


@pytest.mark.parametrize("locked", [True, False])
@pytest.mark.parametrize("name", ["boss_warn", "halo_warning", "halo_countdown"])
def test_group_a_alert_render_same_as_before(name, locked):
    """2단계 A: 공용 부품 방식으로 바꾼 보스 패턴 경고·헤일로 2개도 옮기기 전과 같은 그림."""
    from mabinogi_addon.ui.pattern_overlay import PatternWarningOverlay
    halo = dict(font_scale=.85, bold=False, text_color="#F2E8CB")
    kw, text = {"boss_warn": ({}, "고목의 페타크 85% 패턴 준비"),
                "halo_warning": (dict(sample="헤일로 5초 전", **halo), "헤일로 5초 전"),
                "halo_countdown": (dict(sample="다음 헤일로 00:51", **halo), "다음 헤일로 00:37")}[name]
    ov = PatternWarningOverlay(on_change=lambda: None, **kw)
    ov.set_locked(locked)
    if locked:
        ov.show_message(text)
    assert not ov.isVisible()
    _same(ov, f"{name}_{locked}")
    ov.close()


@pytest.mark.parametrize("name,label,scale", [("buff", "버프", 1.5), ("debuff", "디버프", 1.0)])
@pytest.mark.parametrize("content,locked", [("items", True), ("items", False), ("empty", False)])
def test_group_b_list_render_same_as_before(name, label, scale, content, locked):
    """2단계 B: 버프·디버프 목록(아이콘·1분 미만·사라짐 칸)과 빈 견본."""
    from PySide6.QtGui import QColor, QPixmap
    from mabinogi_addon.ui.overlay import BuffOverlay, OverlayItem
    pm = QPixmap(48, 48)
    pm.fill(QColor(200, 80, 40))
    ov = BuffOverlay(scale=scale, placeholder_name=label)
    ov.set_items([OverlayItem(pm, "4:30"), OverlayItem(pm, "12", warn=True), OverlayItem(pm, "", gone=True)]
                 if content == "items" else [])
    ov.set_locked(locked)
    _same(ov, f"{name}_{content}_{locked}")
    ov.close()


def _group_c_window(name):
    from PySide6.QtGui import QColor, QPixmap

    def pix(*rgb):
        pm = QPixmap(40, 40)
        pm.fill(QColor(*rgb))
        return pm
    if name == "dorcha":
        from mabinogi_addon.ui.dorcha_overlay import DorchaOverlay
        ov = DorchaOverlay(1.5)
        ov.set_elements(True, True)
        ov.set_value(7)
        ov.set_percent(42)
    elif name.startswith("stat_"):
        from mabinogi_addon.ui.stat_overlay import StatBarOverlay
        ov = StatBarOverlay(name[5:], scale=1.0)
        ov.set_align("center")
        ov.set_value(.47)
    elif name == "chunk":
        from mabinogi_addon.ui.skillbar_mirror import ChunkOverlay, group_defs
        ov = ChunkOverlay(group_defs()[0], scale=1.0)
        ov.set_cells([pix(200, 80, 40), None, pix(40, 80, 200), pix(40, 160, 80)])
        ov.set_hidden([True, True, False, True])
    else:
        from mabinogi_addon.ui.cooldown_overlay import CooldownOverlay
        ov = CooldownOverlay(100, 2 if name == "skillcd" else 1)
        if name == "skillcd":
            ov.set_items([("a", False), ("b", True)], {"a": pix(200, 80, 40), "b": pix(40, 80, 200)})
    return ov


@pytest.mark.parametrize("name,locked", [(n, k) for n in ("dorcha", "stat_hp", "stat_mp", "stat_sta", "chunk", "skillcd")
                                         for k in (True, False)] + [("skillcd_empty", False)])
def test_group_c_render_same_as_before(name, locked):
    """2단계 C: 도르카·생명바 3개·단축바 조각·스킬 쿨다운(빈 견본 포함)."""
    ov = _group_c_window(name)
    ov.set_locked(locked)
    _same(ov, f"{name}_{locked}")
    ov.close()


def _group_d_window(name):
    from PySide6.QtGui import QColor, QImage
    if name == "memo":
        from mabinogi_addon.ui.memo_overlay import MemoOverlay
        ov = MemoOverlay(font_size=16)
        ov.resize(300, 200)
        ov.set_markdown("# 할 일\n\n- 검은 구멍\n- **소환의 결계**")
    elif name.startswith("alarm"):
        from mabinogi_addon.ui.alarm_overlay import AlarmListOverlay
        ov = AlarmListOverlay(100, 100)
        ov.set_lines([("12:00", "점심", ""), ("18:30", "필드 보스", "")] if name == "alarm" else [])
    elif name == "cooking":
        from mabinogi_addon import cooking
        from mabinogi_addon.ui.cooking_gauge import CookingBarOverlay
        ov = CookingBarOverlay(1.0)
        ov.set_dish(cooking.load()[0])
    elif name == "mirror":
        from mabinogi_addon.ui.mirror_overlay import MirrorOverlay
        ov = MirrorOverlay({"x": 0, "y": 0, "w": 80, "h": 40, "name": "화면"})
        image = QImage(80, 40, QImage.Format.Format_RGB32)
        image.fill(QColor(200, 80, 40))
        ov.set_frame(image)
    else:
        from mabinogi_addon.ui.frame_overlay import FrameOverlay
        ov = FrameOverlay(100)
        ov.set_items([("FPS", "144", "", "", ("888", "", "")), ("GPU", "97", "%", "", ("100", "%", ""))])
    return ov


@pytest.mark.parametrize("name,locked", [(n, k) for n in ("memo", "alarm", "cooking", "mirror", "fps") for k in (True, False)]
                         + [("alarm_empty", False)])
def test_group_d_render_same_as_before(name, locked):
    """2단계 D: 메모(알바 메모와 같은 창)·알람 목록(빈 견본 포함)·요리 게이지·사용자 오버레이·FPS."""
    ov = _group_d_window(name)
    ov.set_locked(locked)
    _same(ov, f"{name}_{locked}")
    ov.close()


@pytest.mark.parametrize("locked", [True, False])
def test_upcoming_list_render_same_as_before(locked):
    from mabinogi_addon.ui.upcoming_overlay import UpcomingPatternsOverlay
    ov = UpcomingPatternsOverlay()
    ov.set_items([85, 60, 30] if locked else [])
    ov.set_locked(locked)
    _same(ov, f"upcoming_{locked}")
    ov.close()


# ---- 경계 강제(AST, 옮긴 창) --------------------------------------------------------------------
BOUNDARY = ("boss_bar_section.py", "debuff_cooldown.py", "cooldown_list_overlay.py",
            "boss_tab.py", "halo_capture_section.py", "buff_controller.py", "main_window.py",
            "dorcha_tab.py", "stat_bars_tab.py", "skillbar_tab.py", "cooldown_section.py",
            "alarm_tab.py", "part_time_tab.py", "cooking_tab.py", "mirror_manager.py", "custom_overlay_tab.py",
            "optimization_controller.py")
REGISTERED = {"buff_overlay", "debuff_overlay", "memo_overlay", "o", "_overlay", "_list", "_warning", "_countdown", "_upcoming", "ov", "overlay"}


@pytest.mark.parametrize("name", BOUNDARY)
def test_registered_windows_shown_only_by_host(name):
    tree = ast.parse((UI / name).read_text(encoding="utf-8"))
    editor_home = name == "main_window.py"  # 편집기를 여는 곳 — 참조는 허용, 보이기·잠금 규칙은 같음
    for node in ast.walk(tree):
        if not editor_home and isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
            assert not any("screen_edit" in n for n in names), f"{name}: screen_edit 참조는 부품(overlay_host)만"
        if not editor_home and isinstance(node, ast.Attribute):
            assert node.attr != "screen_edit", f"{name}: screen_edit 참조는 부품만"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr in ("show", "hide", "set_locked", "setVisible"):
            target = node.func.value
            label = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
            assert label not in REGISTERED and not (label == "self" and name == "cooldown_list_overlay.py"), \
                f"{name}:{node.lineno} 등록한 창의 {node.func.attr}()는 부품만 부른다"


def test_render_references_stay_out_of_screenshot_folder():
    data = Path(__file__).resolve().parent / "data"
    assert len(list(PX.glob("*.png"))) == 46
    assert not [p for p in data.rglob("*_px") if p.is_dir()]
