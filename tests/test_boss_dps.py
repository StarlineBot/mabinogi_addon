"""보스 DPS(docs/boss-dps-spec.md) — 재는 규칙·기록(순수)과 보스 탭 구역·오버레이(제작자 전용)."""
from __future__ import annotations

import json

import pytest
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config, feature_access, paths
from mabinogi_addon.tracker import boss_dps
from mabinogi_addon.tracker.boss_catalog import load_bosses
from mabinogi_addon.tracker.boss_dps import BossDps, Records, dps_text, removed_hp, total_hp

BOSSES = load_bosses()
MIIR, PETAK, POINCHE = "lenen_miir", "gomok_petak", "eotgallin_poinche"


def _hp(boss):
    return BOSSES[boss].hp if boss in BOSSES else ()


class Fight:
    """판독을 0.3초마다 넣는 전투 하나."""

    def __init__(self):
        self.meter, self.now, self.kills = BossDps(_hp), 1000.0, []

    def _step(self, present, boss, whole, frac, stale=False):
        kill = self.meter.step(present, boss, whole, frac, self.now, stale)
        if kill:
            self.kills.append(kill)

    def show(self, whole, seconds=0.3, *, boss=MIIR, frac=None, stale=False):
        for _ in range(round(seconds / 0.3)):
            self._step(True, boss, whole, frac, stale)
            self.now += 0.3

    def gone(self, seconds):
        for _ in range(round(seconds / 0.3)):
            self._step(False, None, None, None)
            self.now += 0.3


# ---- 체력 값 ----
def test_six_bosses_cover_100_to_0():
    assert {b.id for b in BOSSES.values() if b.hp} == {
        PETAK, "brontanas", MIIR, "lenen_miir_hoehan", "pellom", POINCHE}
    for boss in BOSSES.values():
        edge = 100
        for top, bottom, hp in boss.hp:
            assert top == edge and bottom < top and hp > 0
            edge = bottom
        assert edge == 0
    assert [b.id for b in BOSSES.values() if b.hp_note] == [POINCHE]


def test_removed_hp_and_text():
    assert dps_text(total_hp(_hp(MIIR)) / 540) == "366만/초"
    assert removed_hp(_hp(PETAK), 75) == 175_000_000 and removed_hp(_hp(PETAK), 25) == 575_000_000
    assert removed_hp(_hp(PETAK), 100) == 0 and total_hp(_hp(PETAK)) == 800_000_000


@pytest.mark.parametrize("bad", [None, [], "x", [[100, 50, 1]], [[100, 50, 1], [40, 0, 1]], [[100, 0, 0]], [[90, 0, 5]], [[100, 0]]])
def test_broken_hp_table_means_no_measure(bad):
    from mabinogi_addon.tracker.boss_catalog import _hp as read
    assert read(bad) == ()


def test_time_words():
    assert [boss_dps.time_text(s) for s in (540, 41, 59.6)] == ["9분 0초", "41초", "1분 0초"]
    assert boss_dps.clock_text(252.9) == "4:12"
    words = [boss_dps.compare_text(540, b) for b in (None, 581, 500, 540.2)]
    assert words == ["", "지난번보다 41초 빠름", "지난번보다 40초 느림", "지난번과 같음"]


# ---- 시작·끝 ----
@pytest.mark.parametrize("frac", ["99", None])
def test_time_at_full_hp_is_not_counted(frac):
    f = Fight()
    f.show(100, 60)
    start = f.now
    f.show(99, frac=frac)
    assert f.meter.started == start
    f.show(50, 299.7)
    f.show(1, 240)
    f.gone(6)
    (kill,) = f.kills
    assert kill.boss == MIIR and kill.seconds == pytest.approx(540, abs=0.01)   # 사라진 때까지 — 5초를 더하지 않음
    assert dps_text(kill.dps) == "366만/초"
    f.gone(60)
    assert len(f.kills) == 1


@pytest.mark.parametrize("first,counted", [(100, True), (99, True), (98, False), (40, False)])
def test_first_reading_decides(first, counted):
    f = Fight()
    f.show(first, 3)
    f.show(30, 30)
    assert (f.meter.live(f.now) is not None) is counted
    f.show(2, 3)
    f.gone(6)
    assert bool(f.kills) is counted


def test_back_to_full_restarts():
    f = Fight()
    f.show(99, 60)
    f.show(40, 60)
    f.show(100, 30)
    assert f.meter.started is None and f.meter.live(f.now) is None
    start = f.now
    f.show(99, 30)
    f.show(3, 30)
    f.gone(6)
    assert f.kills[0].seconds == pytest.approx(f.now - 6 - start, abs=0.5)


def test_entry_animation_counting_up_to_100_is_measured():
    f = Fight()
    f.show(40)
    f.show(100, 3)
    f.show(99, 3)
    assert f.meter.started is not None


def test_retry_that_first_reads_99_is_a_new_fight():
    f = Fight()
    f.show(99, 60)
    f.show(40, 60)
    f.gone(20)
    start = f.now
    f.show(99)
    assert f.meter.started == start


def test_other_boss_restarts():
    f = Fight()
    f.show(99, 60)
    f.show(50, 60)
    start = f.now
    f.show(99, 3, boss=PETAK)
    assert f.meter.boss == PETAK and f.meter.started == start


def test_hidden_twenty_seconds_keeps_going():
    f = Fight()
    start = f.now
    f.show(99, 60)
    f.show(50, 60)
    f.gone(20)
    assert f.meter.live(f.now) is None     # 1.8초 넘게 안 보이면 창만 숨김
    f.show(50, 3)
    assert f.meter.started == start and f.meter.live(f.now).seconds > 140
    f.show(2, 3)
    f.gone(6)
    assert len(f.kills) == 1


@pytest.mark.parametrize("last", [50, 4])
def test_gone_45_seconds_is_not_a_kill(last):
    f = Fight()
    f.show(99, 60)
    f.show(last, 30)
    f.gone(50)
    assert not f.kills and f.meter.boss is None


@pytest.mark.parametrize("boss", [None, "no_such_boss"])
def test_unknown_boss_measures_nothing(boss):
    f = Fight()
    f.show(100, 3, boss=boss)
    f.show(50, 30, boss=boss)
    assert f.meter.live(f.now) is None
    f.show(1, 3, boss=boss)
    f.gone(6)
    assert not f.kills


def test_unread_bar_keeps_state():
    """이름·값을 못 읽은 바는 살았는지 모름 — 죽은 보스 뒤에 잠깐 떠도 사라진 때가 밀리지 않는다."""
    f = Fight()
    start = f.now
    f.show(99, 60)
    f.show(2, 60)
    gone = f.now
    f.gone(2.1)
    f._step(True, None, None, None)
    f.now += 0.3
    f.gone(4)
    assert f.kills[0].seconds == pytest.approx(gone - start, abs=0.01)


# ---- 일시정지 ----
def test_pause_keeps_time():
    f = Fight()
    start = f.now
    f.show(99, 60)
    f.show(50, 30)
    f.now += 120      # 판독 없음
    f.show(20, 30)
    f.show(1, 3)
    gone = f.now
    f.gone(6)
    assert f.kills[0].seconds == pytest.approx(gone - start, abs=0.01)


def test_kill_missed_while_paused_is_not_recorded():
    f = Fight()
    f.show(99, 60)
    f.show(2, 30)
    f.now += 30
    f.gone(60)
    assert not f.kills and f.meter.boss is None


def test_kill_seen_before_pause_keeps_its_time():
    f = Fight()
    start = f.now
    f.show(99, 60)
    f.show(2, 30)
    gone = f.now
    f.gone(1.2)
    f.now += 30
    f.gone(0.3)
    assert f.kills[0].seconds == pytest.approx(gone - start, abs=0.01)


def test_higher_hp_after_pause_is_another_fight():
    f = Fight()
    f.show(99, 60)
    f.show(30, 30)
    f.now += 300
    f.show(70, 3)
    assert f.meter.started is None and f.meter.live(f.now) is None


# ---- 전투 중 값 ----
def test_live_starts_after_five_percent_and_updates_each_second():
    f = Fight()
    f.show(99, 30)
    f.show(95, 0.3, frac="01")
    assert f.meter.live(f.now) is None
    f.show(95, 0.3, frac="00")
    first = f.meter.live(f.now)
    assert first is not None and not first.stale
    f.show(94, 0.6)
    assert f.meter.live(f.now) == first
    f.show(94, 0.6)
    assert f.meter.live(f.now) != first


def test_live_dims_then_hides_but_waits_for_result_near_death():
    for whole, after in ((50, False), (2, True)):
        f = Fight()
        f.show(99, 60)
        f.show(whole, 30)
        value = f.meter.live(f.now)
        f.gone(0.9)
        dim = f.meter.live(f.now)
        assert dim.stale and dim.seconds == value.seconds
        f.gone(1.8)
        assert (f.meter.live(f.now) is not None) is after
        assert f.meter.live(f.now + 20) is None   # 판독이 아예 멈춰도 남지 않는다


def test_live_keeps_fraction_when_it_blinks():
    f = Fight()
    f.show(99, 30)
    f.show(80, 1.2, frac="90")
    f.show(80, 0.3)
    assert f.meter._percent == 80.9


# ---- 기록 ----
def test_records_keep_twenty_and_the_fastest(tmp_path):
    path = tmp_path / "sub" / "boss_dps.json"
    records = Records(path)
    assert records.last(MIIR) is None and records.best(MIIR) is None
    records.add(MIIR, 300, 1)
    for i in range(25):
        records.add(MIIR, 500 + i, 2 + i)
    again = Records(path)
    assert again.last(MIIR) == 524 and again.best(MIIR) == 300 and again.bosses() == [MIIR]
    recent = json.loads(path.read_text(encoding="utf-8"))[MIIR]["recent"]
    assert [r["sec"] for r in recent] == [505 + i for i in range(20)]


@pytest.mark.parametrize("text", ["", "{", "[]", '{"lenen_miir": 3}', '{"lenen_miir": {"recent": "x", "best": {"sec": "a"}}}',
                                  '{"lenen_miir": {"recent": [{"sec": -1}, {"sec": true}, 5]}}'])
def test_broken_record_file_is_empty(tmp_path, text):
    path = tmp_path / "boss_dps.json"
    path.write_text(text, encoding="utf-8")
    records = Records(path)
    assert records.bosses() == []
    records.add(MIIR, 100, 1)
    assert Records(path).best(MIIR) == 100


# ---- 보스 탭 ----
class _Watcher:
    front = True

    def is_game_active(self):
        return self.front

    def is_self_active(self):
        return False


@pytest.fixture
def make(monkeypatch):
    QApplication.instance() or QApplication([])
    from mabinogi_addon.ui import boss_tab as bt
    from mabinogi_addon.ui.overlay_host import host
    tabs = []

    def build(creator=True, enabled=True):
        monkeypatch.setattr(feature_access, "is_creator", lambda: creator)
        monkeypatch.setattr(bt.BossTab, "INLINE_JOBS", True)
        if enabled is not None:
            config.save_boss_dps({"enabled": enabled})
        t = bt.BossTab(_Watcher())
        for timer in (t._timer, t.bar_section._timer, t.dps_section._timer):
            timer.stop()
        host().configure(front=lambda: (t._watcher.front, False), paused=lambda: t._paused)
        t.clock = 1000.0
        t.dps_section._now = lambda: t.clock
        tabs.append(t)
        return t
    yield build
    for t in tabs:
        t.shutdown()


def _play(tab, whole, seconds, *, boss=MIIR, seen=True):
    reading = {"value": whole, "frac": None, "boss": boss, "seen": seen} if seen else \
        {"value": None, "frac": None, "boss": None, "seen": False}
    for _ in range(round(seconds / 0.3)):
        tab.dps_section.feed(reading)
        tab.clock += 0.3


def _shown(tab):
    tab.dps_section._show()
    ov = tab.dps_section._overlay
    return ov.state()[0] if ov is not None and ov.isVisible() else None


def _kill(tab, seconds, boss=MIIR):
    _play(tab, 100, 3, boss=boss)
    _play(tab, 99, seconds - 3, boss=boss)
    _play(tab, 60, 0.9, boss=boss)
    _play(tab, 30, 0.9, boss=boss)
    _play(tab, 2, 1.2, boss=boss)
    _play(tab, None, 5.4, seen=False)


def test_off_by_default(make):
    tab = make(enabled=None)
    sec = tab.dps_section
    assert not sec.enable.isChecked() and not sec.wanted() and not tab._bar_overlay_on()
    assert not sec.isHidden() and sec.title() == "보스 DPS"
    assert not sec.empty_label.isHidden() and sec.table.isHidden()
    _kill(tab, 60)
    assert sec.records.bosses() == [] and _shown(tab) is None


def test_not_creator_gets_nothing(make):
    from mabinogi_addon.ui.overlay_host import host
    tab = make(creator=False, enabled=True)
    sec = tab.dps_section
    assert sec.isHidden() and not sec.wanted() and not tab._bar_overlay_on()
    _kill(tab, 60)
    assert _shown(tab) is None and not (paths.user_data_dir() / "boss_dps.json").exists()
    target = next(t for t in host().edit_targets() if t.key == "boss_dps")
    assert not target.allowed()


def test_login_change_shows_and_hides(make, monkeypatch):
    tab = make()
    sec = tab.dps_section
    _play(tab, 99, 3)
    _play(tab, 90, 3)
    assert _shown(tab)
    monkeypatch.setattr(feature_access, "is_creator", lambda: False)
    sec._tick()
    assert sec.isHidden() and _shown(tab) is None and sec.meter.started is None
    monkeypatch.setattr(feature_access, "is_creator", lambda: True)
    sec._tick()
    assert not sec.isHidden()


def test_fight_result_and_records(make):
    tab = make()
    sec = tab.dps_section
    assert not tab.bar_section.wanted() and tab._bar_overlay_on()   # 보스바 오버레이가 꺼져 있어도 판독 유지
    _play(tab, 100, 3)
    _play(tab, 96, 250)
    assert _shown(tab) is None
    _play(tab, 90, 2)
    (line,) = _shown(tab)
    assert line.startswith("추정 ") and "만/초 · 4:1" in line
    tab._watcher.front = False
    assert _shown(tab) is None
    tab._watcher.front = True
    sec.reset()

    _kill(tab, 540)
    first = _shown(tab)
    assert first == ("레넨의 미이르 9분 0초", "추정 366만/초")
    _kill(tab, 499)
    assert _shown(tab) == ("레넨의 미이르 8분 19초", "추정 396만/초 · 지난번보다 41초 빠름")
    tab.clock += 9
    assert _shown(tab)
    tab.clock += 2
    assert _shown(tab) is None
    _kill(tab, 510)
    assert sec.empty_label.isHidden() and not sec.table.isHidden() and sec.table.rowCount() == 1
    assert [sec.table.item(0, c).text() for c in range(3)] == [
        "레넨의 미이르", "8분 30초 · 387만/초", "8분 19초 · 396만/초"]


def test_poinche_says_normal_hp(make):
    tab = make()
    _kill(tab, 600, POINCHE)
    assert _shown(tab) == ("엇갈린 운명의 포인셰 10분 0초", "추정 538만/초", "일반 체력 기준")
    assert tab.dps_section.table.item(0, 0).text() == "엇갈린 운명의 포인셰 (일반 체력 기준)"


def test_pause_and_new_game(make):
    tab = make()
    sec = tab.dps_section
    _play(tab, 99, 30)
    _play(tab, 90, 30)
    started = sec.meter.started
    tab.set_paused(True)
    assert not sec.wanted() and _shown(tab) is None
    tab.clock += 60
    tab.set_paused(False)
    _play(tab, 88, 3)
    assert sec.meter.started == started and _shown(tab)
    tab.reset_for_new_game()
    assert sec.meter.started is None and _shown(tab) is None


def test_reads_the_screen_with_boss_bar_off(make, monkeypatch):
    """실제 화면 → 보스 탭 판독 → 이 구역(보스바 오버레이는 꺼짐)."""
    from test_boss_bar_overlay import PELLOM, _img, grab_from
    tab = make()
    state = {}
    monkeypatch.setattr(tab, "_grab_rect", grab_from(lambda: state["img"]))
    monkeypatch.setattr(tab, "_play", lambda *a: None)
    monkeypatch.setattr(tab, "_grab_region", lambda: dict(tab._region))
    name, (x, y, w, h), hp = PELLOM[0]
    state["img"], tab._region = _img(name), {"x": x, "y": y, "w": w, "h": h}
    for _ in range(3):
        tab._tick()
        tab.clock += 0.3
    assert (tab.dps_section.meter.boss, tab.dps_section.value.shown().value) == ("pellom", hp)


def test_default_place_is_beside_the_boss_bar(make):
    """위쪽은 게임의 전투 제한 시간, 아래쪽은 패턴 경고 자리라 옆에 둔다."""
    from PySide6.QtCore import QRect

    from mabinogi_addon.ui.boss_bar_overlay import default_rect
    from mabinogi_addon.ui.overlay_host import host
    tab = make()
    ov = host().overlay("boss_dps")
    area = host().game_area(full=True)
    place = QRect(tab.dps_section._default_point(ov), ov.size())
    assert area.contains(place)
    assert place.top() == default_rect(area, 100).top()


def test_lock_scale_and_edit(make):
    from mabinogi_addon.ui.overlay_host import host
    tab = make()
    sec = tab.dps_section
    assert sec.opacity_spin.minimum() == 20
    sec._on_lock()
    assert not config.load_boss_dps()["locked"] and _shown(tab) == ()   # 풀면 예시
    assert not sec._overlay.locked
    wide = sec._overlay.width()
    sec.scale_spin.setValue(150)
    sec.opacity_spin.setValue(50)
    assert sec._overlay.width() == round(wide * 1.5) and sec._overlay.windowOpacity() == pytest.approx(0.5, abs=0.01)
    sec._overlay.move(300, 200)
    sec._overlay.moved.emit()
    saved = config.load_boss_dps()
    assert saved["pos"] == {"x": 300, "y": 200} and (saved["scale"], saved["opacity"]) == (150, 50)
    target = next(t for t in host().edit_targets() if t.key == "boss_dps")
    assert target.allowed() and target.reset is not None
    target.set_used(False)
    assert not sec.enable.isChecked() and _shown(tab) is None
