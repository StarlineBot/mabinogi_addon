"""기능 '사용' 스위치 하나 — 홈·기능 화면 맨 위·화면 편집이 같은 값(화면 편집 명세 3부, 단축바부터. QA 12-28)."""
import pytest

from mabinogi_addon import autofind_regions, config, setup_state
from mabinogi_addon.ui import use_switch
from mabinogi_addon.ui.skillbar_mirror import GROUP_W, ICON
from overlay_rig import GAME, Rig
from test_navigation import window  # noqa: F401
from test_screen_edit import expand, put, set_creator, start

pytestmark = pytest.mark.autofind_default


@pytest.fixture
def rig(window, monkeypatch):
    rig = Rig(*window, monkeypatch, enabled=False)
    set_creator(monkeypatch, rig.w, False)
    rig._combat()
    setup_state.save_enabled("skillbar", True)
    rig.front = GAME
    rig.settle()
    return rig


def shown(rig):
    return {k for k, ov in rig.w.skillbar_tab._overlays.items() if ov.isVisible()}


def values(rig):
    """홈 줄·단축바 화면 스위치·저장 값."""
    return (rig.w._home_state()["rows"]["skillbar"][-1], rig.w.skillbar_tab.use_switch.isChecked(),
            config._read_local_config()["autofindV2"]["use"]["skillbar"])


def test_turning_off_in_edit_stays_off_in_game(rig):
    """재현 순서: 편집에서 끔 → 끝내기 → 게임에서도 0개, 세 곳 값 일치. 다시 켜면 '표시'로 둔 묶음만 그 자리에."""
    tab = rig.w.skillbar_tab
    tab._set_show("b0r1c1", False)
    before = shown(rig)
    assert len(before) == 11 and values(rig) == (True, True, True)
    spots = {k: tab._overlays[k].pos() for k in before}

    edit = start(rig.w, rig.app)
    expand(edit)
    row = edit.panel.rows["skillbar"]
    assert row.switch.isChecked() and row.name.text() == "단축바" and shown(rig) == before
    row.switch.setChecked(False)
    rig.app.processEvents()
    assert shown(rig) == set() and values(rig) == (False, False, False)
    edit.finish()
    rig.settle()
    assert shown(rig) == set() and values(rig) == (False, False, False)

    edit = start(rig.w, rig.app)
    expand(edit)
    row = edit.panel.rows["skillbar"]   # 꺼져 있어도 줄은 있고 꺼져 있음
    assert not row.switch.isChecked() and shown(rig) == set()
    row.switch.setChecked(True)
    rig.app.processEvents()
    assert shown(rig) == before
    edit.finish()
    rig.settle()
    assert shown(rig) == before and values(rig) == (True, True, True)
    assert {k: tab._overlays[k].pos() for k in before} == spots
    assert config.load_skillbar()["chunks"]["b0r1c1"]["show"] is False


def test_off_with_unlocked_tab_is_not_checked(rig):
    """꺼진 단축바는 탭 잠금이 풀려 있어도 체크된 채 나오지 않는다."""
    rig.w.skillbar_tab._set_locked_all(False)
    setup_state.save_enabled("skillbar", False)
    edit = start(rig.w, rig.app)
    assert "skillbar" not in edit.checked and not edit._targets["skillbar"].enabled() and shown(rig) == set()
    edit.finish()
    rig.settle()
    assert shown(rig) == set() and values(rig) == (False, False, False)


def test_tab_and_home_switches_follow_each_other(rig):
    switch = rig.w.skillbar_tab.use_switch
    switch.click()
    rig.settle(300)
    assert values(rig) == (False, False, False) and shown(rig) == set() and not rig.w.skillbar_tab.scale_spin.isEnabled()
    rig.w._home_switch("skillbar", True)
    rig.settle(300)
    assert values(rig) == (True, True, True) and len(shown(rig)) == 12 and rig.w.skillbar_tab.scale_spin.isEnabled()


def test_row_is_there_from_the_start_even_when_off(window):
    """꺼진 채 앱을 켜도 스위치 줄이 바로 보인다(화면이 사용 값보다 먼저 만들어짐)."""
    switch = window[0].skillbar_tab.use_switch
    assert not setup_state.enabled("skillbar")
    assert not switch.isHidden() and not switch.isChecked()


def test_open_home_follows_the_other_switches(rig):
    rig.w._show_home()
    seen = []
    rig.mp.setattr(rig.w.home_page, "update_state", lambda state: seen.append(state["rows"]["skillbar"][-1]))
    rig.w.skillbar_tab.use_switch.click()
    assert seen and seen[-1] is False


def test_turned_on_before_found_shows_frames_to_place(rig):
    """원본 자리를 아직 못 찾았어도 편집에서는 빈 틀이 떠 자리를 잡고, 끝내면 찾을 때까지 안 보임."""
    tab = rig.w.skillbar_tab
    tab._anchor = None
    assert tab._anchor is None
    edit = start(rig.w, rig.app)
    assert len(shown(rig)) == 12
    assert {(ov.width(), ov.height()) for ov in tab._overlays.values()} == {(GROUP_W, ICON)}  # 기본 창 크기가 아님
    edit.finish()
    rig.settle(300)
    assert shown(rig) == set()


def test_save_failure_keeps_the_old_value(rig, monkeypatch):
    edit = start(rig.w, rig.app)

    def fail(*_a, **_k):
        raise OSError
    monkeypatch.setattr(config, "save_autofind_v2_use", fail)
    put(edit, "skillbar", False)
    assert edit._targets["skillbar"].enabled() and "바꾸지 못했어요" in edit.panel.notice.text()
    assert autofind_regions.use_on("skillbar") and len(shown(rig)) == 12
    edit.finish()


# ---- 디버프(QA 12-28): 새 설치에서 탭만 설정하고 편집에 들어가면 줄이 없던 일 ----

@pytest.fixture
def fresh(window, monkeypatch):
    """새 설치에서 디버프만 끔 — 보스·자리 없음."""
    rig = Rig(*window, monkeypatch, enabled=False)
    set_creator(monkeypatch, rig.w, False)
    rig.front = GAME
    setup_state.save_enabled("debuff", False)
    rig.settle(300)
    assert not setup_state.enabled("debuff")
    return rig


def debuff_values(rig):
    return (rig.w._home_state()["rows"]["debuff"][-1], rig.w.debuff_tab.use_switch.isChecked(),
            setup_state.enabled("debuff"))


@pytest.mark.parametrize("locked", [True, False])
def test_off_debuff_stays_listed_whatever_the_lock(fresh, locked):
    """꺼진 디버프 줄은 탭 '위치 잠금'과 상관없이 늘 있고 꺼진 채 — 편집을 끝냈다 다시 열어도 같음."""
    w = fresh.w
    if w.debuff_tab.lock_btn.isChecked() != locked:
        w.debuff_tab.lock_btn.click()
    for _ in range(2):
        edit = start(w, fresh.app)
        expand(edit)
        row = edit.panel.rows["debuff"]
        assert row.name.text() == "디버프 목록" and not row.switch.isChecked() and not w.debuff_overlay.isVisible()
        edit.finish()
        assert debuff_values(fresh) == (False, False, False)


def test_debuff_can_be_turned_on_and_off_in_edit_without_a_boss(fresh):
    w = fresh.w
    edit = start(w, fresh.app)
    put(edit, "debuff", True)
    fresh.app.processEvents()
    assert w.debuff_overlay.isVisible() and debuff_values(fresh) == (True, True, True)
    edit.finish()
    assert debuff_values(fresh) == (True, True, True)
    edit = start(w, fresh.app)
    assert edit._targets["debuff"].enabled()
    put(edit, "debuff", False)
    edit.finish()
    fresh.settle(300)
    assert debuff_values(fresh) == (False, False, False) and not w.debuff_overlay.isVisible()


@pytest.mark.parametrize("where", ["home", "tab", "region"])
def test_debuff_turned_on_elsewhere_is_on_in_edit(fresh, where):
    """홈·디버프 화면 스위치·직접 지정 어디로 켜도 편집에서 켜져 있음(보스·자리 없어도)."""
    w = fresh.w
    if where == "home":
        w._home_switch("debuff", True)
    elif where == "tab":
        w.debuff_tab.use_switch.click()
    else:
        autofind_regions.user_set("debuff")
    assert debuff_values(fresh) == (True, True, True)
    edit = start(w, fresh.app)
    assert edit._targets["debuff"].enabled() and w.debuff_overlay.isVisible()
    edit.finish()



# ---- 같은 값 = 모든 기능(명세 3부 표) ----

TITLE_SWITCHES = {"buff": lambda w: w.buff_tab.use_switch, "debuff": lambda w: w.debuff_tab.use_switch,
                  "boss": lambda w: w.boss_tab.use_switch, "halo": lambda w: w.boss_tab.halo_capture.use_switch,
                  "stat_bars": lambda w: w.stat_bars_tab.show_switch, "dorcha": lambda w: w.dorcha_tab.enable,
                  "skillbar": lambda w: w.skillbar_tab.use_switch, "custom": lambda w: w.custom_overlay_tab.enable,
                  "cursor": lambda w: w.cursor_tab.switch,
                  "tuarim": lambda w: w.tuarim_tab.enable}


@pytest.mark.parametrize("key", [k for k in TITLE_SWITCHES if k != "cursor"])
def test_home_and_title_switch_are_one_value(fresh, key):
    w = fresh.w
    switch = TITLE_SWITCHES[key](w)
    for on in (True, False, True):
        w._home_switch(key, on)
        assert switch.isChecked() is on and w._home_state()["rows"][key][-1] is on
    switch.click()
    assert w._home_state()["rows"][key][-1] is False


@pytest.mark.parametrize("key", ["buff", "boss", "halo", "stat_bars", "dorcha", "boss_bar", "alarm", "part_time", "cooldown"])
def test_edit_switch_changes_the_real_value_and_shows_at_once(fresh, key):
    """편집에서 켜면 바로 뜨고 끝내도 켜진 채, 끄면 끝내도 꺼진 채."""
    w = fresh.w
    edit = start(w, fresh.app)
    if edit._targets[key].enabled():
        put(edit, key, False)
    before = len(edit._sample_windows())
    put(edit, key, True)
    fresh.app.processEvents()
    assert edit._targets[key].enabled() and edit._targets[key].unlocked() and len(edit._sample_windows()) > before
    edit.finish()
    edit = start(w, fresh.app)
    assert edit._targets[key].enabled() and key in edit._listed
    put(edit, key, False)
    edit.finish()
    edit = start(w, fresh.app)
    assert not edit._targets[key].enabled() and key not in edit._listed and key not in edit.checked
    edit.finish()


def test_cooldown_switch_remembers_which_items_were_on(fresh):
    from mabinogi_addon.tracker.debuff_cooldown import COLLAPSE
    w = fresh.w
    setup_state.save_enabled("debuff", True)   # 디버프를 끄면 붕괴의 파동도 멈춤(12-29)
    board = w.debuff_tab.cooldown.board
    w.debuff_tab.cooldown.set_used(True)      # 처음 = 붕괴의 파동
    before = list(board.ids)
    assert COLLAPSE in before
    edit = start(w, fresh.app)
    put(edit, "cooldown", False)
    assert not board.ids
    put(edit, "cooldown", True)
    assert list(board.ids) == before
    edit.finish()


def test_new_install_starts_with_buff_debuff_boss_on(window):
    """새 설치에서 '다음'만 눌러도 뭔가 나오게(사용자 확정 12-28). 나머지는 꺼짐."""
    use = config._read_local_config()["autofindV2"]["use"]
    assert {k for k, on in use.items() if on} == {"buff", "debuff", "boss"} and len(use) == len(autofind_regions.USE_KEYS)


def test_off_row_stays_until_finish_and_fold_moves_new_ones_up(fresh):
    edit = start(fresh.w, fresh.app)
    assert not edit.expanded and "debuff" not in edit.panel.rows
    put(edit, "buff", False)
    assert "buff" in edit.panel.rows                       # 끈 줄은 이번 편집 동안 남음
    edit.toggle_fold()
    put(edit, "debuff")
    assert "debuff" not in edit._listed                    # 펼친 동안은 그 자리
    edit.toggle_fold()
    assert "debuff" in edit._listed and "debuff" in edit.panel.rows and "buff" in edit.panel.rows
    edit.finish()


def test_nothing_on_opens_unfolded_and_header_says_so(fresh):
    w = fresh.w
    for key in ("buff", "boss"):
        setup_state.save_enabled(key, False)
    w.debuff_tab.cooldown.set_used(False)
    assert w._combat_status.text() == "● 전투 보조: 켠 기능 없음"
    edit = start(w, fresh.app)
    assert edit.expanded and not edit.panel.used_title.isVisible() and "아직 켠 기능이 없어요" in edit.panel.hint.text()
    edit.finish()
    w._hide_home()
    w._combat_status.click()
    assert w.home_visible() and not w._paused              # 켤 수 있는 홈으로
    setup_state.save_enabled("buff", True)
    assert w._combat_status.text() == "● 전투 보조: 켜짐"


def test_sound_only_is_the_flipped_window_value(fresh):
    """'창 없이 소리로만 알림' = 저장된 '창 보이기'의 반대. 켜져 있으면 편집에 창이 없고 이유가 적힌다."""
    w = fresh.w
    assert not w.buff_tab.sound_only.isChecked() and config.load_overlay_windows()[0] is True
    w.buff_tab.sound_only.setChecked(True)
    assert config.load_overlay_windows()[0] is False
    edit = start(w, fresh.app)
    row = edit.panel.rows["buff"]
    assert row.switch.isChecked() and row.when.text() == "소리로만 알려요" and not w.buff_overlay.isVisible()
    put(edit, "buff", False)
    put(edit, "buff", True)                                # 편집에서 켜면 창도 켬
    assert w.buff_overlay.isVisible() and not w.buff_tab.sound_only.isChecked()
    edit.finish()


def test_memo_use_keeps_region_and_picking_turns_on(fresh):
    w = fresh.w
    edit = start(w, fresh.app)
    expand(edit)
    assert "memo" not in edit.panel.rows                   # 자리를 정한 적이 없으면 줄도 없음
    edit.finish()
    w.memo_tab._on_region_selected(100, 120, 300, 200)
    assert w.memo_tab.use_switch.isChecked() and w._home_state()["rows"]["memo"][-1] is True
    w.memo_tab.use_switch.click()
    assert w._home_state()["rows"]["memo"] == ("꺼짐", "muted", False)
    assert config.load_capture_region("memoTracker") and not setup_state.enabled("memo")
    w._home_switch("memo", True)
    assert w.memo_tab.use_switch.isChecked() and setup_state.enabled("memo")


def test_memo_of_existing_users_stays_on(window):
    """0.79.0 전부터 쓰던 메모(사용 값 저장 없음) = 자리가 있으면 켜진 채."""
    config.save_capture_region(10, 10, 200, 100, "memoTracker")
    assert setup_state.memo_used(config._read_local_config()) and setup_state.enabled("memo")


@pytest.mark.parametrize("dorcha", (False, True))
@pytest.mark.parametrize("tuarim", (False, True))
def test_dorcha_and_tuarim_place_words_follow_their_switches(fresh, dorcha, tuarim):
    """꺼진 쪽은 '화면에 보이면 찾아요'라고 하지 않는다(QA 12-28). 둘 다 끄면 체력바처럼 '켜면 위치를 찾아요'."""
    w = fresh.w
    for key, on in (("dorcha", not dorcha), ("tuarim", not tuarim), ("dorcha", dorcha), ("tuarim", tuarim)):
        w._home_switch(key, on)
    section = w.resource_tab.region_section
    line, waiting = section.auto_badge.text(), section.unset_label.text()
    assert line.startswith("자동으로 찾기") and ("도르카" in line, "투아림" in line) == (dorcha, tuarim)
    assert ("켜면 위치를 찾아요" in waiting) is not (dorcha or tuarim)
    for tab, on in ((w.dorcha_tab, dorcha), (w.tuarim_tab, tuarim)):
        assert (tab.region_label.text() == "켜면 위치를 찾아요") is not on
    assert (w._autofind_wanted("dorcha"), w._autofind_wanted("tuarim")) == (dorcha, tuarim)   # 찾기 대상은 예전 그대로
    assert autofind_regions.wanted("dorcha") and autofind_regions.wanted("tuarim")


def test_home_edit_button_starts_edit(fresh):
    w = fresh.w
    w._show_home()
    assert w.home_page.edit_btn.isVisible() and w.home_page.edit_btn.text().strip() == "화면 편집"
    w.home_page.edit_btn.click()
    assert w.screen_edit.running
    w.screen_edit.finish()


def test_switches_hide_when_autofind_is_off(rig):
    autofind_regions.activate(False)
    use_switch.refresh_use()
    assert rig.w.skillbar_tab.use_switch.isHidden() and not use_switch.switchable("skillbar")
