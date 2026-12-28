"""화면 편집 모드(docs/screen-edit-mode-spec.md 2부)."""

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from mabinogi_addon import config, feature_access, setup_state
from mabinogi_addon.ui import grid, screen_edit, screen_edit_targets
from test_navigation import window

pytestmark = pytest.mark.autofind_default  # 줄 스위치 = 기능 사용 값(기본 실행 그대로)


def set_creator(monkeypatch, w, on=True):
    user = ({'id': feature_access.CREATOR_DISCORD_ID, 'tier': 'creator', 'name': 'c'} if on
            else {'id': '1', 'tier': 'user', 'name': 'u'})
    monkeypatch.setattr(config, 'load_discord_user', lambda: user)
    w._refresh_screen_edit_access()
    w.debuff_tab.cooldown._tick()
    w.buff_tab.party_alert._tick()


def start(w, app):
    w.start_screen_edit()
    app.processEvents()
    return w.screen_edit


def expand(ed):
    """'다른 기능 켜기'를 펼친다(꺼진 기능 줄까지)."""
    if not ed.expanded:
        ed.toggle_fold()


def put(ed, key, on=True):
    """줄 스위치를 누른 것과 같게."""
    key = {'boss_warn': 'boss'}.get(key, key)
    if key not in ed.panel.rows:
        expand(ed)
    ed.panel.rows[key].switch.setChecked(on)


def put_all(ed):
    expand(ed)
    for key in list(ed.panel.rows):
        put(ed, key)


def toasts(monkeypatch):
    shown = []
    import mabinogi_addon.ui.toast as toast
    monkeypatch.setattr(toast, 'show_toast', lambda *a, **k: shown.append(a))
    return shown


def test_non_creator_sees_button_menu_and_edits(window, monkeypatch):
    """0.75.0 모두 공개(사용자 결정 12-20): 비제작자도 홈 옆 버튼·트레이 메뉴·편집 시작, 0.78.0부터 쿨다운 추적도 목록에(사용자 12-25)."""
    w, app = window
    set_creator(monkeypatch, w, False)
    menu = w._build_tray_menu()  # 오프스크린엔 트레이가 없어 메뉴만 만들어 봄
    w._refresh_screen_edit_access()
    assert not w._edit_btn.isHidden() and w._edit_act.isVisible()
    menu.deleteLater()
    ed = start(w, app)
    try:
        assert screen_edit.active()
        expand(ed)
        app.processEvents()
        assert 'cooldown' in ed.panel.rows and 'dorcha' in ed.panel.rows
    finally:
        ed.finish()
    assert not screen_edit.active()


def test_button_next_to_home_and_tray_under_open(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    assert w._edit_btn.isVisible() and w._edit_btn.text().strip() == '화면 편집'
    layout = w._home_btn.parentWidget().layout()
    assert layout.indexOf(w._edit_btn) == layout.indexOf(w._home_btn) + 1
    menu = w._build_tray_menu()
    w._refresh_screen_edit_access()
    actions = [a for a in menu.actions() if a.text()]
    names = [a.text() for a in actions]
    assert names[names.index('열기') + 1] == '화면 편집' and w._edit_act.isVisible()
    menu.deleteLater()


def test_start_pauses_quietly_snaps_and_finish_restores(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    shown = toasts(monkeypatch)
    assert not w._paused and not grid.enabled()
    ed = start(w, app)
    assert ed.running and screen_edit.active() and w._paused and grid.enabled()
    assert ed.backdrop.isVisible() and ed.panel.isVisible()
    ed.finish()
    assert not ed.running and not screen_edit.active() and not w._paused and not grid.enabled()
    assert shown == []  # 편집이 멈출 때·되돌릴 때 '전투 보조 일시정지' 알림은 안 띄움


def test_paused_before_edit_stays_paused(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    toasts(monkeypatch)
    w._set_paused(True)
    ed = start(w, app)
    ed.finish()
    assert w._paused


def test_esc_on_panel_or_backdrop_finishes(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    for which in ('panel', 'backdrop'):
        ed = start(w, app)
        widget = getattr(ed, which)
        widget.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        assert not ed.running and not w._paused


def with_memo(w):
    """메모 표시 자리를 정해 둠(자리가 없으면 목록에 줄이 없다)."""
    config.save_capture_region(100, 120, 300, 200, 'memoTracker')
    w._apply_memo_region()


def with_fps(w, monkeypatch):
    """프레임 측정은 Windows 전용 — 켜기 스위치만 켜지게."""
    tools = w.optimization_tools
    monkeypatch.setattr(tools, 'start_frames', lambda: setattr(tools, 'frames', True))
    monkeypatch.setattr(tools, 'stop_frames', lambda message=None: setattr(tools, 'frames', False))
    tools.panel.frames_toggle.setEnabled(True)


def lock_all(w):
    """버튼 경로로 다 잠근 상태에서 시작(기본 설정은 일부가 풀림)."""
    for t in screen_edit_targets.build(w):
        if t.unlocked():
            t.set_unlocked(True)   # 공용 부품 창은 편집에서 풀었다가 끝내야 잠금 저장(편집 시작 → 끝내기와 같은 순서)
            t.set_unlocked(False)


def test_check_unlocks_like_tab_button_and_finish_locks_and_saves(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    setup_state.save_enabled('debuff', False)
    ed = start(w, app)
    expand(ed)
    for key in ('boss_warn', 'buff', 'boss_bar', 'halo'):
        put(ed, key, True)
    app.processEvents()
    assert w.buff_tab.lock_btn.isChecked() and not w.buff_overlay.locked
    assert config.load_overlay_state('buffTracker')['locked'] is True
    assert w.boss_tab.warn_lock_btn.isChecked() and config.load_boss_pattern().get('warnLocked') is True
    assert not w.boss_tab._overlay.locked
    # 버프·보스 체력 바·보스 패턴 경고·헤일로는 공용 부품(overlay_host) 창 — 편집 풀기는 탭 잠금 값·버튼을 안 건드림(docs/overlay-host-spec.md 2-3)
    assert w.boss_tab.bar_section._cfg['locked'] and w.boss_tab.bar_section.lock_btn.isChecked()
    assert not w.boss_tab.bar_section._overlay.locked
    # 일시정지 중이어도 견본은 보임
    assert w.boss_tab._overlay.isVisible() and w.buff_overlay.isVisible()
    assert w.boss_tab.halo_capture._countdown.isVisible() and w.boss_tab.halo_capture._warning.isVisible()
    assert w.boss_tab.bar_section._overlay.isVisible()
    # 안 고른 창(디버프)은 잠긴 채 숨김
    assert w.debuff_overlay.locked and not w.debuff_overlay.isVisible()
    put(ed, 'buff', False)  # 해제 = 다시 숨김(잠금)
    assert w.buff_tab.lock_btn.isChecked() and not w.buff_overlay.isVisible()
    ed.finish()
    assert w.boss_tab.warn_lock_btn.isChecked() and w.boss_tab._overlay.locked
    assert config.load_boss_pattern().get('warnLocked') is True
    assert w.boss_tab.bar_section._cfg['locked'] and config.load_boss_bar_overlay()['locked']
    assert w.boss_tab.halo_capture._countdown.locked and w.boss_tab.halo_capture._warning.locked


def test_already_unlocked_starts_checked_and_finish_locks(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    with_memo(w)
    w.memo_tab.lock_btn.click()  # 탭에서 미리 풀어 둠
    ed = start(w, app)
    assert 'memo' in ed.checked
    expand(ed)
    assert ed.panel.rows['memo'].switch.isChecked()
    ed.finish()
    assert w.memo_tab.lock_btn.isChecked() and w.memo_overlay.locked


def test_list_shows_used_only_until_unfolded(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    ed = start(w, app)
    enabled = {k for k, t in ed._targets.items() if t.enabled()}
    assert set(ed.panel.rows) == enabled
    expand(ed)
    assert set(ed.panel.rows) == set(ed._targets)
    groups = {t.group for t in ed._targets.values()}
    assert groups == {screen_edit.COMBAT, screen_edit.CONVENIENCE}
    ed.finish()


@pytest.mark.parametrize("creator", [False, True])
def test_cooldown_listed_for_everyone(window, monkeypatch, creator):
    w, app = window
    set_creator(monkeypatch, w, creator)
    keys = {t.key for t in screen_edit_targets.build(w) if t.allowed()}
    assert 'cooldown' in keys and 'party_alert' not in keys  # 파티원 빠짐은 파티창에 붙어 다님(1-3)


def test_cooldown_unlocks_alone_without_tab_lock(window, monkeypatch):
    """탭 잠금은 잠긴 채, 편집에서 그 창만 풂(끈 기능이어도 자리 잡기) → 끝내면 다시 잠김."""
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    ed = start(w, app)
    expand(ed)
    cd = w.debuff_tab.cooldown
    cd.list_check.setChecked(True)
    put(ed, 'cooldown', True)
    assert w.debuff_tab.lock_btn.isChecked()
    assert not cd._list.locked and cd._warning.locked  # 목록 창을 켠 사람은 목록만
    assert cd._list.isVisible()
    ed.finish()
    assert cd._list.locked and cd._warning.locked


def test_cooldown_list_off_unlocks_center_warning_instead(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    cd = w.debuff_tab.cooldown
    cd.list_check.setChecked(False)
    ed = start(w, app)
    expand(ed)
    put(ed, 'cooldown', True)
    assert cd._list.locked and not cd._warning.locked and cd._warning.isVisible()
    ed.finish()


def test_reset_moves_only_checked_to_part1_defaults_stacked(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    boss, halo = w.boss_tab, w.boss_tab.halo_capture
    bar = boss.bar_section._ensure_overlay()
    for ov in (bar, boss._overlay, halo._countdown, halo._warning, w.buff_overlay):
        ov.move(5, 5)
    ed = start(w, app)
    expand(ed)
    for key in ('boss_bar', 'boss_warn', 'halo'):
        put(ed, key, True)
    ed.panel.reset_btn.click()
    rects = [o.frameGeometry() for o in (bar, boss._overlay, halo._countdown, halo._warning)]
    for upper, lower in zip(rects, rects[1:]):
        assert lower.top() > upper.bottom()  # 위에서부터 겹치지 않게
    assert (w.buff_overlay.x(), w.buff_overlay.y()) == (5, 5)  # 체크 안 한 것·기본 자리 없는 것은 그대로
    ed.finish()
    assert config.load_boss_pattern()['warnPos'] == {'x': boss._overlay.x(), 'y': boss._overlay.y()}


def test_backdrop_grid_centered_and_covers_screen(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    monkeypatch.setattr(grid, 'size', lambda: 32)
    ed = start(w, app)
    b = ed.backdrop
    assert (b.width(), b.height()) == (1600, 1100)
    xs, ys = b.lines()
    assert 800 in xs and 550 in ys and xs[1] - xs[0] == 32
    assert not b.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)  # 클릭은 막이 받음
    ed.finish()


def test_login_change_while_editing_keeps_editing(window, monkeypatch):
    """0.75.0 모두 공개: 편집 중 로그아웃해도 화면 편집은 그대로(버튼도 보임), 끝내면 원래대로."""
    w, app = window
    set_creator(monkeypatch, w)
    ed = start(w, app)
    try:
        set_creator(monkeypatch, w, False)
        assert ed.running and not w._edit_btn.isHidden()
    finally:
        ed.finish()
    assert not ed.running and not w._paused


# ---- QA 반려 12-19(0.75.0 후보 50505551864, 사용자 Windows 다중 모니터) ----

def test_backdrop_never_takes_focus_and_press_raises_panel_and_samples(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    ed = start(w, app)
    try:
        assert ed.backdrop.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
        assert ed.backdrop.focusPolicy() == Qt.FocusPolicy.NoFocus
        raised = []
        monkeypatch.setattr(ed.panel, 'raise_', lambda: raised.append('panel'))
        ed.backdrop.pressed.emit()  # 막을 누르면
        assert raised == ['panel']
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QMouseEvent
        ev = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5), Qt.MouseButton.LeftButton,
                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        ed.backdrop.mousePressEvent(ev)
        assert raised == ['panel', 'panel']
        assert ed._hold_timer is not None and ed._hold_timer.isActive()  # 늦게 뜬 견본도 주기적으로 막 위로
    finally:
        ed.finish()


def test_samples_show_without_game_window(window, monkeypatch):
    """도르카·FPS·요리 게이지: 마비노기 창이 없어도 편집 중 체크하면 견본이 보임."""
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    with_fps(w, monkeypatch)
    w.cooking_tab.set_overlay(True)
    monkeypatch.setattr(w._watcher, 'is_game_active', lambda: False)
    monkeypatch.setattr(w._watcher, 'is_self_active', lambda: False)
    w.dorcha_tab._region = None
    ed = start(w, app)
    try:
        expand(ed)
        for key in ('dorcha', 'fps', 'cooking'):
            put(ed, key, True)
        app.processEvents()
        dorcha = w.dorcha_tab
        dorcha._sync_overlay()
        assert dorcha._overlay is not None and dorcha._overlay.isVisible()
        fps = w.optimization_tools
        fps._hide_overlay()  # 게임 없음·비활성 경로에서 숨기려 해도 견본은 그대로
        assert fps.overlay.isVisible() and fps.overlay._items
        w.cooking_tab._sync_overlay()
        assert w.cooking_tab.overlay.isVisible()
    finally:
        ed.finish()
        w.cooking_tab.set_overlay(False)
    assert not w.optimization_tools.overlay.isVisible() or w.optimization_tools.frames


def test_cooldown_default_place_stays_on_game_monitor(window, monkeypatch):
    """다중 모니터: 저장 자리 없는 쿨다운 목록 견본은 게임 모니터(가짜 왼쪽 모니터) 오른쪽 — 다른 모니터로 안 감."""
    from PySide6.QtCore import QRect
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    cd = w.debuff_tab.cooldown
    left = QRect(-1920, 0, 1920, 1040)
    from mabinogi_addon.ui.overlay_host import host
    monkeypatch.setattr(host(), 'game_area', lambda full=False: left)
    for key in ('cooldown_list', 'cooldown_warn'):
        host().forget_position(key)
    cd._list.move(3000, 100)  # 숨은 창이 다른 모니터 쪽에 있어도
    cd.list_check.setChecked(True)
    ed = start(w, app)
    try:
        expand(ed)
        put(ed, 'cooldown', True)
        geo = cd._list.frameGeometry()
        assert left.contains(geo.center()) and geo.right() <= left.right()
    finally:
        ed.finish()


def test_debuff_sample_movable_above_backdrop(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    ed = start(w, app)
    try:
        expand(ed)
        put(ed, 'debuff', True)
        ov = w.debuff_overlay
        assert ov.isVisible() and not ov.locked
        assert not ov.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)  # 끌 수 있음
        assert ov.cursor().shape() != Qt.CursorShape.ArrowCursor or not ov.locked
    finally:
        ed.finish()
    assert w.debuff_overlay.locked


def test_tab_lock_buttons_keep_look_while_editing(window, monkeypatch):
    """체크·모두 보기가 앱 탭 '위치 잠금됨' 버튼을 '위치 잠금'으로 바꿔 보이지 않게 — 끝내기 뒤 잠김."""
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    with_memo(w)
    buttons = (w.memo_tab.lock_btn, w.alarm_tab.lock_btn, w.part_time_tab.lock_btn,
               w.boss_tab.warn_lock_btn, w.buff_tab.lock_btn, w.debuff_tab.lock_btn)  # 공용 부품 창 — 편집이 탭 버튼을 아예 안 건드리니 얼릴 것도 없음
    before = [b.text() for b in buttons]
    assert all(b.isChecked() for b in buttons) and before[0] == '위치 잠금됨'
    ed = start(w, app)
    try:
        expand(ed)
        put_all(ed)
        app.processEvents()
        assert not w.memo_overlay.locked and not w.alarm_tab._overlay.locked and not w.part_time_tab._overlay.locked  # 창은 풀림(견본)
        assert [b.text() for b in buttons] == before  # 보이는 글자는 그대로
        assert all(b.isChecked() and b.text() == '위치 잠금됨' for b in buttons)
        assert not w.boss_tab._overlay.locked and not w.buff_overlay.locked and not w.debuff_overlay.locked
        ed._hold()
        assert [b.text() for b in buttons] == before
    finally:
        ed.finish()
    assert all(b.isChecked() for b in buttons) and [b.text() for b in buttons] == before
    assert not any(b.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) for b in buttons)
    assert w.buff_overlay.locked and w.debuff_overlay.locked


def test_enabled_features_start_checked(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    ed = start(w, app)
    try:
        enabled = {k for k, t in ed._targets.items() if t.enabled()}
        assert enabled and ed.checked == enabled
        assert all(ed.panel.rows[k].switch.isChecked() for k in enabled)
        assert all(ed._targets[k].unlocked() for k in enabled)
        assert not ed.expanded
    finally:
        ed.finish()
    assert not any(t.unlocked() for t in screen_edit_targets.build(w) if t.key in enabled)


def test_stat_bar_sample_shows_without_region(window, monkeypatch):
    w, *_ = window
    """판독 영역을 아직 안 잡았어도 편집 중엔 체력바 견본이 뜬다(QA 반려 12-19)."""
    from mabinogi_addon.ui import screen_edit
    tab = w.stat_bars_tab
    tab._region = None
    for cfg in tab._bars_cfg.values():
        cfg["show"] = True
        cfg["locked"] = False
    monkeypatch.setattr(screen_edit, "_active", True)
    from mabinogi_addon.ui.overlay_host import host
    host().set_edit_unlocked("stat_bars", True)  # 편집 목록 체크
    tab._apply_visibility()
    try:
        assert tab._overlays and all(ov.isVisible() for ov in tab._overlays.values())
    finally:
        for ov in tab._overlays.values():
            ov.hide()


def test_panel_grid_size_saves_redraws_and_syncs_settings(window, monkeypatch):
    """편집 패널 격자 크기 = 설정 격자 크기(QA 반려 12-19): 저장·막 격자·끌기 맞춤·설정 콤보가 같이 바뀐다."""
    from mabinogi_addon.ui import grid
    w, app = window
    set_creator(monkeypatch, w)
    ed = start(w, app)
    combo = ed.panel.grid_size
    assert combo.currentData() == config.load_grid_size() == ed.backdrop.cell
    combo.setCurrentIndex(combo.findData(48))
    assert config.load_grid_size() == 48 and grid.size() == 48 and ed.backdrop.cell == 48
    settings = w.settings_tab
    assert settings._grid_size.currentData() == 48
    settings._grid_size.setCurrentIndex(settings._grid_size.findData(16))
    assert ed.panel.grid_size.currentData() == 16 and ed.backdrop.cell == 16
    ed.finish()
    grid.set_size(24)  # 끝낸 뒤 알림이 닫힌 패널로 가지 않는다
    assert config.load_grid_size() == 24


def _drive_timers(w, app, ms=3000, step=50):
    """창·견본의 반복 QTimer를 제 주기대로 timeout.emit() — 편집 중 틱이 견본을 숨기는지(QA 반려 12-19 재현 방식)."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    owners = [w, *QApplication.topLevelWidgets()]
    timers = {id(t): t for o in owners for t in o.findChildren(QTimer)
              if t.interval() >= 50 and not t.isSingleShot()}
    for now in range(step, ms + step, step):
        for t in list(timers.values()):
            if now % t.interval() < step:
                t.timeout.emit()
        app.processEvents()


class _HideCount(__import__('PySide6.QtCore', fromlist=['QObject']).QObject):
    def __init__(self):
        super().__init__()
        self.hides = {}

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Hide:
            self.hides[id(obj)] = self.hides.get(id(obj), 0) + 1
        return False


def _samples_survive_ticks(w, app, monkeypatch, game, own):
    monkeypatch.setattr(w._watcher, 'is_game_active', lambda: game)
    monkeypatch.setattr(w._watcher, 'is_self_active', lambda: own)
    ed = start(w, app)
    expand(ed)
    put_all(ed)
    for _ in range(3):
        app.processEvents()
    shown = ed._sample_windows()
    must = {'도르카': w.dorcha_tab._overlay, '다음 패턴 목록': w.boss_tab._upcoming,
            '알바 메모': w.part_time_tab._overlay, '알람 목록': w.alarm_tab._overlay}
    for name, ov in must.items():
        assert ov is not None and ov.isVisible(), name
    counter = _HideCount()
    for ov in shown:
        ov.installEventFilter(counter)
    _drive_timers(w, app)
    hidden = [type(ov).__name__ for ov in shown if counter.hides.get(id(ov)) or not ov.isVisible()]
    for ov in shown:
        ov.removeEventFilter(counter)
    ed.finish()
    assert hidden == []


def test_samples_never_hide_on_ticks_default_settings_game_front(window, monkeypatch):
    """기본 설정(영역 없음)·게임 앞: 편집 중 모든 타이머가 돌아도 체크한 견본이 한 번도 숨지 않는다(QA 반려 12-19)."""
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    w.boss_tab.show_upcoming.setChecked(True)
    _samples_survive_ticks(w, app, monkeypatch, game=True, own=False)


def test_samples_never_hide_on_ticks_nothing_front(window, monkeypatch):
    """게임·앱 둘 다 앞이 아닐 때도 같음(Windows 실측 — 도르카·다음 패턴 목록 깜빡임)."""
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    w.boss_tab.show_upcoming.setChecked(True)
    _samples_survive_ticks(w, app, monkeypatch, game=False, own=False)


def test_part_time_and_alarm_samples_show_with_float_off(window, monkeypatch):
    """알바 메모·알람 '게임 위에 띄우기'를 꺼 둬도 편집에서 켜면 견본이 뜬다(메모와 같게, QA 반려 12-19)."""
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    w.part_time_tab._cfg['overlay']['show'] = False
    w.alarm_tab._cfg['overlay']['show'] = False
    ed = start(w, app)
    expand(ed)
    for key in ('part_time', 'alarm'):
        put(ed, key, True)
    app.processEvents()
    assert w.part_time_tab._overlay is not None and w.part_time_tab._overlay.isVisible()
    assert w.alarm_tab._overlay is not None and w.alarm_tab._overlay.isVisible()
    ed.finish()
    w.part_time_tab._refresh_overlay()
    w.alarm_tab._update_overlay(w.alarm_tab._now())
    # 0.79.0: 편집의 스위치 = 기능 값이라 켠 채로 남는다 — 알바는 바로 보이고, 알람 목록은 다가오는 알람이 있을 때
    assert w.part_time_tab._cfg['overlay']['show'] and w.alarm_tab._cfg['overlay']['show'] and w.alarm_tab.enable.isChecked()


def test_hold_raises_only_newly_shown_samples(window, monkeypatch):
    """주기 _hold는 이미 올린 견본을 다시 올리지 않고, 새로 뜬 창만 한 번(Windows 깜빡임, QA 반려 12-19)."""
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    with_memo(w)
    ed = start(w, app)
    expand(ed)
    put(ed, 'buff', True)
    app.processEvents()
    raised = []
    monkeypatch.setattr(type(w.buff_overlay), 'raise_', lambda self: raised.append(self), raising=False)
    for _ in range(5):
        ed._hold()
    assert w.buff_overlay not in raised
    put(ed, 'memo', False)
    w.memo_overlay.hide()
    app.processEvents()
    ed._hold()
    raised.clear()
    monkeypatch.setattr(type(w.memo_overlay), 'raise_', lambda self: raised.append(self), raising=False)
    w.memo_overlay.show()
    ed._hold()
    ed._hold()
    assert raised.count(w.memo_overlay) == 1
    ed.finish()


def test_dorcha_and_cooking_unlocked_drag_anywhere_with_move_cursor(window):
    """도르카·요리 게이지: 잠금 풀면 SizeAll 커서 + 창 전체가 옅게 칠해져(알파≥100) 빈 곳·여백도 잡힘.
    Windows는 레이어드 창의 완전 투명 픽셀을 클릭 통과시킨다(QA 반려 3). 잠그면 화살표·여백 투명."""
    from PySide6.QtCore import Qt
    from mabinogi_addon.ui.cooking_gauge import CookingBarOverlay
    from mabinogi_addon.ui.dorcha_overlay import DorchaOverlay
    for overlay in (DorchaOverlay(), CookingBarOverlay()):
        overlay.set_locked(False)
        assert overlay.cursor().shape() == Qt.CursorShape.SizeAllCursor
        image = overlay.grab().toImage()
        corners = [(0, 0), (image.width() - 1, 0), (0, image.height() - 1), (image.width() - 1, image.height() - 1)]
        assert min(image.pixelColor(x, y).alpha() for x, y in corners) >= 100, type(overlay).__name__
        overlay.set_locked(True)
        assert overlay.cursor().shape() == Qt.CursorShape.ArrowCursor
        image = overlay.grab().toImage()
        assert image.pixelColor(0, 0).alpha() == 0, type(overlay).__name__


def test_fps_sample_shows_all_enabled_metrics_with_full_values(window, monkeypatch):
    """FPS 견본: 켠 항목 그대로(FPS·CPU·GPU·메모리·시계), 값은 실제 값 또는 꽉 찬 견본 — '—' 없음(QA 반려 3)."""
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    with_fps(w, monkeypatch)
    fps = w.optimization_tools
    for key in ('fps', 'cpu', 'gpu', 'memory', 'clock'):
        fps._metrics[key] = True
    ed = start(w, app)
    try:
        expand(ed)
        put(ed, 'fps', True)
        app.processEvents()
        items = fps.overlay._items
        assert [item[0] for item in items] == ['FPS', '게임 CPU', 'GPU', '게임 메모리', '현재 시각']
        assert all(item[1] != '—' for item in items)
        assert items[0][1] == '144' and items[3][1:3] == ('12.3', 'GB')
        # 실제 측정값이 있으면 그것을 쓰고, 없는 항목만 견본 값
        mixed = fps.edit_sample_items(60, {'cpu': 7})
        assert [item[1] for item in mixed[:4]] == ['60', '7', '100', '12.3']
    finally:
        ed.finish()
