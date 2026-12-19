"""화면 편집 모드(docs/screen-edit-mode-spec.md 2부, 제작자 전용 먼저)."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from mabinogi_addon import config, feature_access
from mabinogi_addon.ui import grid, screen_edit, screen_edit_targets
from test_navigation import window


def set_creator(monkeypatch, w, on=True):
    user = ({'id': feature_access.CREATOR_DISCORD_ID, 'tier': 'creator', 'name': 'c'} if on
            else {'id': '1', 'tier': 'user', 'name': 'u'})
    monkeypatch.setattr(config, 'load_discord_user', lambda: user)
    w._refresh_screen_edit_access()
    w.debuff_tab.cooldown.login_refresh()
    w.buff_tab.party_alert.login_refresh()


def start(w, app):
    w.start_screen_edit()
    app.processEvents()
    return w.screen_edit


def toasts(monkeypatch):
    shown = []
    import mabinogi_addon.ui.toast as toast
    monkeypatch.setattr(toast, 'show_toast', lambda *a, **k: shown.append(a))
    return shown


def test_non_creator_has_no_button_menu_or_mode(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w, False)
    menu = w._build_tray_menu()  # 오프스크린엔 트레이가 없어 메뉴만 만들어 봄
    w._refresh_screen_edit_access()
    assert w._edit_btn.isHidden() and not w._edit_act.isVisible()
    menu.deleteLater()
    w.start_screen_edit()
    assert getattr(w, 'screen_edit', None) is None and not screen_edit.active()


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


def lock_all(w):
    """버튼 경로로 다 잠근 상태에서 시작(기본 설정은 일부가 풀림)."""
    for t in screen_edit_targets.build(w):
        if t.unlocked():
            t.set_unlocked(False)


def test_check_unlocks_like_tab_button_and_finish_locks_and_saves(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    ed = start(w, app)
    ed.panel.show_off.setChecked(True)
    for key in ('boss_warn', 'buff', 'boss_bar', 'halo'):
        ed.panel.boxes[key].setChecked(True)
    app.processEvents()
    # 탭 버튼과 같은 상태·저장
    assert not w.boss_tab.warn_lock_btn.isChecked() and not w.boss_tab._overlay.locked
    assert config.load_boss_pattern().get('warnLocked') is False
    assert not w.buff_tab.lock_btn.isChecked() and not w.buff_overlay.locked
    assert config.load_overlay_state('buffTracker')['locked'] is False
    assert not w.boss_tab.bar_section._cfg['locked']
    # 일시정지 중이어도 견본은 보임
    assert w.boss_tab._overlay.isVisible() and w.buff_overlay.isVisible()
    assert w.boss_tab.halo_capture._countdown.isVisible() and w.boss_tab.halo_capture._warning.isVisible()
    assert w.boss_tab.bar_section._overlay.isVisible()
    # 안 고른 창(디버프)은 잠긴 채 숨김
    assert w.debuff_overlay.locked and not w.debuff_overlay.isVisible()
    ed.panel.boxes['buff'].setChecked(False)  # 해제 = 다시 숨김(잠금)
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
    w.memo_tab.lock_btn.click()  # 탭에서 미리 풀어 둠
    ed = start(w, app)
    assert 'memo' in ed.checked
    ed.panel.show_off.setChecked(True)
    assert ed.panel.boxes['memo'].isChecked()
    ed.finish()
    assert w.memo_tab.lock_btn.isChecked() and w.memo_overlay.locked


def test_list_shows_enabled_only_until_show_off(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    ed = start(w, app)
    enabled = {k for k, t in ed._targets.items() if t.enabled()}
    assert set(ed.panel.boxes) == enabled
    ed.panel.show_off.setChecked(True)
    assert set(ed.panel.boxes) == set(ed._targets)
    groups = {t.group for t in ed._targets.values()}
    assert groups == {screen_edit.COMBAT, screen_edit.CONVENIENCE}
    ed.finish()


def test_creator_only_items_hidden_for_others(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w, False)
    keys = {t.key for t in screen_edit_targets.build(w) if t.allowed()}
    assert 'cooldown' not in keys and 'party_alert' not in keys
    set_creator(monkeypatch, w)
    keys = {t.key for t in screen_edit_targets.build(w) if t.allowed()}
    assert {'cooldown', 'party_alert'} <= keys


def test_cooldown_and_party_unlock_alone_without_tab_lock(window, monkeypatch):
    """탭 잠금은 잠긴 채, 편집에서 그 창만 풂(끈 기능이어도 자리 잡기) → 끝내면 다시 잠김."""
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    ed = start(w, app)
    ed.panel.show_off.setChecked(True)
    cd, party = w.debuff_tab.cooldown, w.buff_tab.party_alert
    cd.list_check.setChecked(True)
    for key in ('cooldown', 'party_alert'):
        ed.panel.boxes[key].setChecked(True)
    assert w.debuff_tab.lock_btn.isChecked() and w.buff_tab.lock_btn.isChecked()
    assert not cd._list.locked and cd._warning.locked  # 목록 창을 켠 사람은 목록만
    assert cd._list.isVisible() and not party._warning.locked and party._warning.isVisible()
    ed.finish()
    assert cd._list.locked and cd._warning.locked and party._warning.locked


def test_cooldown_list_off_unlocks_center_warning_instead(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    cd = w.debuff_tab.cooldown
    cd.list_check.setChecked(False)
    ed = start(w, app)
    ed.panel.show_off.setChecked(True)
    ed.panel.boxes['cooldown'].setChecked(True)
    assert cd._list.locked and not cd._warning.locked and cd._warning.isVisible()
    ed.finish()


def test_show_all_hide_all(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    ed = start(w, app)
    ed.panel.show_off.setChecked(True)
    ed.panel.all_btn.click()
    assert ed.checked == set(ed.panel.boxes)
    assert all(box.isChecked() for box in ed.panel.boxes.values())
    ed.panel.none_btn.click()
    assert ed.checked == set() and not any(box.isChecked() for box in ed.panel.boxes.values())
    assert w.buff_tab.lock_btn.isChecked() and w.boss_tab.warn_lock_btn.isChecked()
    ed.finish()


def test_reset_moves_only_checked_to_part1_defaults_stacked(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    lock_all(w)
    boss, halo, party = w.boss_tab, w.boss_tab.halo_capture, w.buff_tab.party_alert
    bar = boss.bar_section._ensure_overlay()
    for ov in (bar, boss._overlay, halo._countdown, halo._warning, party._warning, w.buff_overlay):
        ov.move(5, 5)
    ed = start(w, app)
    ed.panel.show_off.setChecked(True)
    for key in ('boss_bar', 'boss_warn', 'halo', 'party_alert'):
        ed.panel.boxes[key].setChecked(True)
    ed.panel.reset_btn.click()
    rects = [o.frameGeometry() for o in (bar, boss._overlay, halo._countdown, halo._warning, party._warning)]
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


def test_login_lost_while_editing_finishes(window, monkeypatch):
    w, app = window
    set_creator(monkeypatch, w)
    ed = start(w, app)
    set_creator(monkeypatch, w, False)
    assert not ed.running and not w._paused and w._edit_btn.isHidden()
