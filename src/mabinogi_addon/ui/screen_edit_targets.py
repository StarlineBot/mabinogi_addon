"""화면 편집 목록(docs/screen-edit-mode-spec.md 2부) — 오버레이마다 '탭의 위치 잠금 버튼과 같은 경로'로 풀고 잠근다.

잠금 버튼은 모두 checked == 잠김. 풀기/잠그기는 그 버튼을 눌러(click) 탭 처리기를 그대로 탄다(저장 경로도 같음).
탭 잠금 하나가 여러 창을 함께 묶는 쿨다운 추적만 창별 set_edit_unlocked를 쓴다.
기본 자리로는 1부(가운데 알림 정리) 기본 자리가 있는 창만 — 보스 체력 바 → 패턴 경고 → 헤일로 → 파티원 빠짐 → 쿨다운 추적.
"""

from __future__ import annotations

from .screen_edit import COMBAT, CONVENIENCE, Target


def _safe(fn, default=False):
    def run():
        try:
            return fn()
        except Exception:  # noqa: BLE001 — 한 기능 상태 읽기 실패가 편집 목록 전체를 막지 않게
            return default
    return run


def _button(btn, after=None):
    """checked == 잠김인 탭 잠금 버튼 → (풀렸나, 풀기/잠그기)."""
    def set_unlocked(on):
        if btn.isChecked() == on and btn.isEnabled():
            btn.click()
        if after is not None:
            after(on)
    return _safe(lambda: not btn.isChecked()), set_unlocked, (btn,)


def build(mw) -> list[Target]:
    from .. import feature_access, setup_state

    targets: list[Target] = []

    def add(key, label, group, enabled, pair, *, allowed=None, reset=None, buttons=()):
        unlocked, set_unlocked, *rest = pair
        buttons = tuple(buttons) + (tuple(rest[0]) if rest else ())
        targets.append(Target(key, label, group, _safe(enabled), unlocked, set_unlocked,
                              allowed=_safe(allowed, False) if allowed else (lambda: True), reset=reset,
                              buttons=buttons))

    creator = feature_access.is_creator
    boss, halo = mw.boss_tab, mw.boss_tab.halo_capture
    bar = boss.bar_section
    cooldown = mw.debuff_tab.cooldown

    # ---- 전투 보조 ----
    add("buff", "버프 목록", COMBAT, lambda: setup_state.enabled("buff"), _button(mw.buff_tab.lock_btn))
    add("debuff", "디버프 목록", COMBAT, lambda: setup_state.enabled("debuff"), _button(mw.debuff_tab.lock_btn))

    def reset_bar():
        ov = bar._ensure_overlay()
        bar._default_position(ov)
        bar._save(pos={"x": ov.x(), "y": ov.y() + ov._scale_h()})
    add("boss_bar", "보스 체력 바", COMBAT, lambda: bar._cfg["enabled"], _button(bar.lock_btn), reset=reset_bar)

    def reset_warn():
        boss._place_warn_default()
        boss._on_warn_moved()
    add("boss_warn", "보스 패턴 경고", COMBAT, lambda: setup_state.enabled("boss"), _button(boss.warn_lock_btn),
        reset=reset_warn)
    add("boss_upcoming", "다음 패턴 목록", COMBAT,
        lambda: setup_state.enabled("boss") and boss.show_upcoming.isChecked(),
        _button(boss.upcoming_lock_btn, after=lambda _on: boss._update_upcoming(None)))

    def halo_unlocked():
        return not (halo._countdown.locked and halo._warning.locked)

    def halo_set(on):
        for btn, overlay in ((halo.countdown_lock, halo._countdown), (halo.warn_lock, halo._warning)):
            if overlay.locked == on:
                btn.click()

    def reset_halo():
        halo._countdown_positioned = halo._warning_positioned = False
        halo._place_warning()
        halo._save_countdown_position()
        halo._save_warning_position()
    add("halo", "헤일로", COMBAT, lambda: setup_state.enabled("halo_timer"),
        (_safe(halo_unlocked), halo_set, (halo.countdown_lock, halo.warn_lock)),
        reset=reset_halo)

    # 파티원 빠짐은 1-3(12-19)부터 게임 파티창 그 줄에 붙어 다님 — 목록에 없음(명세 1-3)
    def reset_cooldown():
        cooldown._positioned = {key: False for key in cooldown._positioned}
        cooldown._place()
        cooldown._save_position(cooldown._list, "listPos")
        cooldown._save_position(cooldown._warning, "warnPos")
    add("cooldown", "쿨다운 추적", COMBAT, lambda: bool(cooldown.board.ids),
        (_safe(cooldown.edit_unlocked), cooldown.set_edit_unlocked), allowed=creator, reset=reset_cooldown)

    dorcha = mw.dorcha_tab
    add("dorcha", "도르카", COMBAT, lambda: dorcha.enable.isChecked(),
        _button(dorcha.lock_chk, after=lambda _on: dorcha._sync_overlay()))
    stat = mw.stat_bars_tab
    add("stat_bars", "생명·마나·스태미나 바", COMBAT, stat.any_shown,
        _button(stat.lock_btn, after=lambda _on: stat._apply_visibility()))
    skillbar = mw.skillbar_tab
    add("skillbar", "단축바 조각", COMBAT, lambda: setup_state.enabled("skillbar"),
        _button(skillbar.lock_all_btn, after=lambda _on: skillbar._apply_visibility()))
    skill_cd = skillbar.cooldown
    add("skill_cooldown", "스킬 쿨다운", COMBAT, lambda: skill_cd._cfg["enabled"] and bool(skill_cd.slots),
        _button(skill_cd.lock_btn, after=lambda _on: skill_cd._show_row()))

    # ---- 편의 기능 ----
    add("memo", "메모", CONVENIENCE, lambda: setup_state.enabled("memo"),
        _button(mw.memo_tab.lock_btn, after=lambda _on: mw._tick_memo_visibility()))
    alarm = mw.alarm_tab
    add("alarm", "알람 목록", CONVENIENCE, lambda: alarm.enable.isChecked() and alarm.show_check.isChecked(),
        _button(alarm.lock_btn, after=lambda _on: alarm._update_overlay(alarm._now())))
    part = mw.part_time_tab
    add("part_time", "알바 메모", CONVENIENCE, lambda: part.show_btn.isChecked(), _button(part.lock_btn, after=lambda _on: part.tick()))
    cooking = mw.cooking_tab

    def cooking_set(on):
        if cooking.lock_btn is not None and cooking.lock_btn.isChecked() == on:
            cooking.lock_btn.click()  # 요리 화면이 열려 있으면 그 버튼 그대로
        elif cooking.lock_btn is None:
            cooking._set_locked(not on)  # 버튼 toggled 처리기와 같은 저장 경로
        if cooking.overlay is not None and on:
            cooking.overlay.show()
    add("cooking", "요리 게이지", CONVENIENCE, lambda: cooking._overlay_on,
        (_safe(lambda: cooking.overlay is not None and not cooking.overlay.locked), cooking_set,
         (cooking.lock_btn,) if cooking.lock_btn is not None else ()),
        allowed=lambda: cooking.overlay is not None)
    custom = mw.custom_overlay_tab
    _, custom_set, custom_buttons = _button(custom.lock_all_btn, after=lambda _on: custom._mgr._tick())
    add("custom", "사용자 오버레이", CONVENIENCE, lambda: custom.enable.isChecked() and bool(custom._mgr.overlays()),
        (_safe(lambda: any(not o.locked for o in custom._mgr.overlays())), custom_set, custom_buttons))
    fps = mw.optimization_tools
    add("fps", "FPS 표시", CONVENIENCE, lambda: fps.panel.frames_toggle.isChecked(),
        _button(fps.panel.lock, after=lambda on: _fps_sample(fps, on)))
    return targets


def _fps_sample(fps, on):
    from . import screen_edit
    if on and screen_edit.active():
        overlay = fps.overlay
        # 켠 항목 그대로 + 실제 값이 없으면 자릿수 꽉 찬 견본 값('FPS —'만 뜨던 것 — QA 반려 3)
        overlay.set_items(fps.edit_sample_items(fps._last_fps, fps.sampler.latest))
        overlay.show()
    elif not on:
        fps._hide_overlay()
