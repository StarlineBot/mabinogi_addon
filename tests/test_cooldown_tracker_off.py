"""트래커를 끄면 딸린 쿨다운도 멈춤(사용자 12-29 — docs/screen-edit-mode-spec.md 3부): 버프 → 수호의 축복, 디버프 → 붕괴의 파동."""
import pytest

from mabinogi_addon import config, setup_state
from mabinogi_addon.tracker.debuff_cooldown import COLLAPSE, GUARDIAN
from test_buff_cooldown import creator_window, select_buff
from test_debuff_cooldown import FakeEngine, select
from test_navigation import window  # noqa: F401

NAMES = {"buff": "수호의 축복", "debuff": "붕괴의 파동"}
IDS = {"buff": GUARDIAN, "debuff": COLLAPSE}
OTHER = {"buff": "debuff", "debuff": "buff"}
FULL = {"buff": 120, "debuff": 180}


class Rig:
    """앱처럼 트래커를 끄면 그 엔진이 없어지고, 켜면 기억이 없는 새 엔진이 생긴다."""

    def __init__(self, window, monkeypatch):
        self.w, self.app, self.c, debuff, buff, self.now = creator_window(window, monkeypatch)
        self.engines = {"buff": buff, "debuff": debuff}
        self.sounds = []
        monkeypatch.setattr(self.c, "_play", lambda **k: self.sounds.append(self.now[0]))
        self.c._engine_fn = lambda: self.engine("debuff")
        self.c._buff_engine_fn = lambda: self.engine("buff")
        self.use(buff=True, debuff=True)

    def engine(self, kind):
        return self.engines[kind] if setup_state.enabled(kind) else None

    def use(self, **values):
        for kind, on in values.items():
            if on != setup_state.enabled(kind):
                fake = self.engines[kind] = FakeEngine()
                fake.known = {IDS[kind]}
                setup_state.save_enabled(kind, on)
        self.app.processEvents()

    def cast(self, *kinds):
        for kind in kinds:
            self.engines[kind].values[IDS[kind]] = self.now[0]

    def play(self, seconds):
        for _ in range(int(seconds * 4)):
            self.now[0] += .25
            self.c._tick()

    def rows(self):
        return {r[1]: r[2] for r in self.c._list._rows} if self.c._list.isVisible() else {}


@pytest.mark.autofind_default
@pytest.mark.parametrize("other_on", (True, False), ids=("다른 쪽 켬", "다른 쪽 끔"))
@pytest.mark.parametrize("off", ("buff", "debuff"))
def test_only_its_own_cooldown_stops_at_once(window, monkeypatch, off, other_on):
    rig = Rig(window, monkeypatch)
    other = OTHER[off]
    rig.use(**{other: other_on})
    rig.cast("buff", "debuff")
    rig.play(20)
    assert rig.rows().get(NAMES[off]) == f"{FULL[off] - 20}초 전" and (NAMES[other] in rig.rows()) == other_on
    rig.use(**{off: False})
    left = {NAMES[other]: f"{FULL[other] - 20}초 전"} if other_on else {}
    assert rig.rows() == left   # 다음 틱을 기다리지 않음
    assert rig.c.wants_boss_presence() == other_on
    rig.play(20)
    assert rig.rows() == ({NAMES[other]: f"{FULL[other] - 40}초 전"} if other_on else {})
    rig.play(FULL[other] - 40)
    assert rig.rows() == ({NAMES[other]: "가능"} if other_on else {}) and len(rig.sounds) == int(other_on)


@pytest.mark.autofind_default
@pytest.mark.parametrize("off", ("buff", "debuff"))
def test_turning_on_again_never_rings_late_and_counts_new_casts(window, monkeypatch, off):
    rig = Rig(window, monkeypatch)
    rig.cast(off)
    rig.play(20)
    rig.use(**{off: False})
    rig.play(FULL[off])
    rig.use(**{off: True})
    rig.play(5)
    assert rig.rows() == {} and rig.sounds == []
    rig.cast(off)
    rig.play(20)
    assert rig.rows() == {NAMES[off]: f"{FULL[off] - 20}초 전"}
    rig.play(FULL[off] - 20)
    assert rig.rows() == {NAMES[off]: "가능"} and len(rig.sounds) == 1


@pytest.mark.autofind_default
def test_waiting_warning_and_held_sound_are_dropped(window, monkeypatch):
    """가운데 경고가 떠 있던 것·보스바가 숨은 동안 가능해져 기다리던 소리도 버림."""
    rig = Rig(window, monkeypatch)
    c = rig.c
    c._boxes["debuff"].list_check.setChecked(False)
    rig.cast("buff")
    rig.play(110)
    assert c._warning.has_message()
    rig.use(buff=False)
    assert not c._warning.has_message() and c.board.warning(rig.now[0])[0] is None

    rig.use(buff=True)
    rig.cast("buff", "debuff")
    present = [True]
    c._boss_present_fn = lambda: present[0]
    rig.play(100)
    present[0] = False
    rig.play(25)   # 45초 안 — 아직 안 비움
    assert GUARDIAN in c._held_sound
    rig.use(buff=False)
    present[0] = True
    rig.play(3)
    assert rig.sounds == [] and not c._held_sound


@pytest.mark.autofind_default
def test_pause_keeps_the_count(window, monkeypatch):
    rig = Rig(window, monkeypatch)
    rig.cast("buff", "debuff")
    rig.play(20)
    rig.w._paused = True
    rig.c.set_paused(True)
    rig.play(20)
    assert rig.rows() == {}
    rig.w._paused = False
    rig.c.set_paused(False)
    rig.play(1)
    assert rig.rows() == {"붕괴의 파동": "139초 전", "수호의 축복": "79초 전"}


@pytest.mark.autofind_default
@pytest.mark.parametrize("kind,note", (("buff", "버프 트래커를 켜면 알려요"), ("debuff", "디버프 트래커를 켜면 알려요")))
def test_box_dims_with_a_note_and_keeps_values(window, monkeypatch, kind, note):
    rig = Rig(window, monkeypatch)
    w, c = rig.w, rig.c
    select_buff(w, GUARDIAN), select(w, COLLAPSE)
    box, other = c._boxes[kind], c._boxes[OTHER[kind]]
    box.cooldown_spin.setValue(99)
    assert box.item_box.isEnabled() and not box.off_note.isVisibleTo(box.item_box)
    rig.use(**{kind: False})
    assert not box.item_box.isEnabled() and box.off_note.isVisibleTo(box.item_box) and box.off_note.text() == note
    assert box.on_check.isChecked() and box.cooldown_spin.value() == 99
    assert other.item_box.isEnabled() and not other.off_note.isVisibleTo(other.item_box)
    select_buff(w, "march"), select_buff(w, GUARDIAN), select(w, COLLAPSE)   # 다시 골라도 흐린 채
    assert not box.item_box.isEnabled()
    rig.use(**{kind: True})
    assert box.item_box.isEnabled() and not box.off_note.isVisibleTo(box.item_box) and box.cooldown_spin.value() == 99
    tab = w.buff_tab if kind == "buff" else w.debuff_tab
    tab.display_check.setChecked(False)   # '추적'을 끈 것은 안내 줄 없이 흐림 그대로
    assert not box.item_box.isEnabled() and not box.off_note.isVisibleTo(box.item_box)


@pytest.mark.autofind_default
def test_screen_edit_switch_follows_the_trackers(window, monkeypatch):
    rig = Rig(window, monkeypatch)
    from mabinogi_addon.ui.overlay_host import host
    slot = host().slot("cooldown_list")
    assert slot.edit_enabled()
    rig.use(buff=False, debuff=False)
    assert not slot.edit_enabled() and not slot.active()
    assert slot.edit_blocked() == "버프나 디버프를 켜면 보여요"   # 눌러도 안 켜지는 까닭
    rig.use(debuff=True)
    assert slot.edit_enabled() and slot.edit_blocked() == ""
    slot.set_used(False)   # 디버프만 켜진 채 껐다 켜기 → 버프 쪽 값도 같이 돌아옴
    assert not slot.edit_enabled()
    slot.set_used(True)
    rig.use(buff=True)
    assert rig.c.board.ids == [COLLAPSE, GUARDIAN]


def edit_state(rig, ed):
    """편집을 몇 주기 돌린 뒤 (스위치, 안내가 보이면 그 글, 견본 창) — 견본·스위치가 실제 값과 같은지도 본다."""
    from mabinogi_addon.ui.overlay_host import host
    for _ in range(4):
        rig.c._tick(), host().refresh(), ed._hold(), rig.app.processEvents()
    row = ed.panel.rows["cooldown"]
    on, sample = row.switch.isChecked(), rig.c._list.isVisible()
    assert on == bool(rig.c.board.ids) == sample == ("cooldown" in ed.checked)
    for r in ed.panel.rows.values():   # 글이 잘리지 않음
        assert not r.when.isVisibleTo(ed.panel) or r.when.width() >= r.when.sizeHint().width()
    return on, row.when.text() if row.when.isVisibleTo(ed.panel) else ""


BOSS, BLOCKED = "보스가 나오면 보여요", "버프나 디버프를 켜면 보여요"


@pytest.mark.autofind_default
def test_edit_row_follows_when_trackers_are_switched_in_edit(window, monkeypatch):
    """QA 반려(12-29): 편집에서 버프·디버프를 끄고 켜면 쿨다운 줄의 스위치·안내·견본도 그 자리에서 따라감."""
    from test_screen_edit import put, start
    rig = Rig(window, monkeypatch)
    ed = start(rig.w, rig.app)
    order, width = list(ed.panel.rows), ed.panel.width()
    assert edit_state(rig, ed) == (True, BOSS)
    put(ed, "debuff", False)
    assert edit_state(rig, ed) == (True, BOSS) and rig.c.board.ids == [GUARDIAN]
    put(ed, "buff", False)
    assert edit_state(rig, ed) == (False, BLOCKED)
    assert list(ed.panel.rows) == order and ed.panel.width() == width   # 줄·패널 폭은 그대로
    put(ed, "debuff", True)
    assert edit_state(rig, ed) == (True, BOSS) and rig.c.board.ids == [COLLAPSE]
    put(ed, "cooldown", False)   # 정말 끈 것은 보통 꺼진 줄(이름만)
    assert edit_state(rig, ed) == (False, "")
    ed.finish()


@pytest.mark.autofind_default
def test_edit_row_tells_why_it_cannot_be_switched_on(window, monkeypatch):
    from test_screen_edit import expand, put, start
    rig = Rig(window, monkeypatch)
    rig.use(buff=False, debuff=False)
    before = config._read_local_config().get("debuffCooldown")
    ed = start(rig.w, rig.app)
    expand(ed)
    assert edit_state(rig, ed) == (False, BLOCKED)
    put(ed, "cooldown", True)
    assert edit_state(rig, ed) == (False, BLOCKED)
    assert BLOCKED in ed.panel.notice.text() and "바꾸지 못했어요" not in ed.panel.notice.text()
    assert config._read_local_config().get("debuffCooldown") == before   # 켤 수 없으면 값도 그대로
    put(ed, "debuff", True)
    assert edit_state(rig, ed) == (True, BOSS)
    ed.finish()


@pytest.mark.autofind_default
def test_edit_switch_turns_on_the_side_whose_tracker_is_on(window, monkeypatch):
    """꺼진 디버프 쪽만 기억에 있어도, 켜진 버프 쪽 쿨다운이 켜져 스위치가 되돌아가지 않음."""
    from test_screen_edit import put, start
    rig = Rig(window, monkeypatch)
    select_buff(rig.w, GUARDIAN)
    rig.c.buff_box.on_check.setChecked(False)
    rig.use(debuff=False)
    ed = start(rig.w, rig.app)
    put(ed, "cooldown", True)
    assert edit_state(rig, ed) == (True, BOSS) and rig.c.board.ids == [GUARDIAN]
    ed.finish()


@pytest.mark.autofind_default
def test_unrelated_rows_are_left_alone(window, monkeypatch):
    from test_screen_edit import put, start
    rig = Rig(window, monkeypatch)
    ed = start(rig.w, rig.app)
    calls = []
    for key, target in ed._targets.items():
        monkeypatch.setattr(target, "set_unlocked", lambda on, key=key, real=target.set_unlocked: (calls.append((key, on)), real(on)))
    put(ed, "debuff", False)
    assert calls == [("debuff", False)]   # 쿨다운은 버프 쪽이 남아 그대로
    put(ed, "buff", False)
    assert calls[1:] == [("buff", False), ("cooldown", False)]
    ed.finish()


def test_emergency_mode_region_removed_is_off(window, monkeypatch):
    """자동 찾기 꺼짐(비상 값)은 스위치가 없고 저장 영역이 있으면 켜짐 — 영역을 지우면 그 쪽만 멈추고, 상자는 흐리지 않음(12-28 규칙)."""
    w, app, c, debuff, buff, now = creator_window(window, monkeypatch)
    monkeypatch.setattr(w, "_start_buff_tracking", lambda: w._reload_buff_region("buff"))
    monkeypatch.setattr(w, "_start_debuff_tracking", lambda: w._reload_buff_region("debuff"))
    for name in ("buffTracker", "debuffTracker"):
        config.save_capture_region(1, 2, 300, 400, name)
    w._start_buff_tracking(), w._start_debuff_tracking()
    c._engine_fn = lambda: debuff if w._buff_regions["debuff"] else None
    c._buff_engine_fn = lambda: buff if w._buff_regions["buff"] else None
    debuff.values[COLLAPSE] = buff.values[GUARDIAN] = now[0]
    now[0] += 20
    c._tick()
    assert c.board.ids == [COLLAPSE, GUARDIAN] and len(c._list._rows) == 2
    raw = config._read_local_config()
    raw["buffTracker"].pop("captureRegion")
    config._write_local_config(raw)
    w._start_buff_tracking()
    c._tick()
    assert c.board.ids == [COLLAPSE] and [r[1] for r in c._list._rows] == ["붕괴의 파동"]
    assert c.buff_box.item_box.isEnabled() and c.buff_box.off_note.isHidden()
