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

    def dead(self):
        """0.00%로 몇 번 읽힌 뒤 사라짐."""
        self.show(0, 1.2, boss=self.meter.boss, frac="00")
        self.gone(6)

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
    f.dead()
    (kill,) = f.kills
    assert kill.boss == MIIR and kill.seconds == pytest.approx(540, abs=0.01)   # 0.00%가 처음 읽힌 때까지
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
    f.dead()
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
    dead = f.now
    f.dead()
    assert f.kills[0].seconds == pytest.approx(dead - start, abs=0.01)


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
    f.dead()
    assert len(f.kills) == 1


@pytest.mark.parametrize("last", [50, 4, 2, 1])
def test_gone_without_zero_is_not_a_kill(last):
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
    f.dead()
    assert not f.kills


def test_unread_bar_keeps_state():
    """이름·값을 못 읽은 바는 0%인지 모름 — 세지도 지우지도 않는다."""
    f = Fight()
    start = f.now
    f.show(99, 60)
    f.show(2, 60)
    dead = f.now
    f.show(0, frac="00")
    f._step(True, None, None, None)
    f.now += 0.3
    assert not f.kills
    f.show(0, frac="00")
    assert f.kills[0].seconds == pytest.approx(dead - start, abs=0.01)


@pytest.mark.parametrize("frac", ["73", "01", None])
def test_under_one_percent_is_not_dead(frac):
    """정수 0이어도 0.73%면 살아 있음 — 소수를 못 읽은 0도 세지 않는다."""
    f = Fight()
    f.show(99, 60)
    f.show(0, 30, frac=frac)
    f.gone(6)
    assert not f.kills


def test_zero_must_be_read_twice_in_a_row():
    f = Fight()
    f.show(99, 60)
    f.show(30, 3)
    f.show(0, frac="00")
    f.show(30, 30, frac="10")
    f.show(0, frac="00")
    assert not f.kills
    f.show(0, frac="00")
    assert len(f.kills) == 1


def test_party_is_the_most_seen_count():
    f = Fight()
    f.show(100, 30)
    assert not f.meter.party_due(f.now)
    f.show(99)
    assert f.meter.party_due(f.now)
    for count in (3, 5, None, 5, 0, 9):
        f.meter.add_party(count, f.now)
        assert not f.meter.party_due(f.now)
        f.show(50, boss_dps.PARTY_SEC)
        assert f.meter.party_due(f.now)
    f.dead()
    assert f.kills[0].party == 5
    f.show(99, 60)
    f.dead()
    assert f.kills[1].party is None


# ---- 일시정지 ----
def test_pause_keeps_time():
    f = Fight()
    start = f.now
    f.show(99, 60)
    f.show(50, 30)
    f.now += 120      # 판독 없음
    f.show(20, 30)
    f.show(1, 3)
    dead = f.now
    f.dead()
    assert f.kills[0].seconds == pytest.approx(dead - start, abs=0.01)


def test_kill_missed_while_paused_is_not_recorded():
    f = Fight()
    f.show(99, 60)
    f.show(2, 30)
    f.now += 30
    f.dead()
    assert not f.kills and f.meter.started is None


def test_kill_seen_before_pause_keeps_its_time():
    f = Fight()
    start = f.now
    f.show(99, 60)
    f.show(2, 30)
    dead = f.now
    f.show(0, frac="00")
    f.now += 30
    f.show(0, frac="00")
    assert f.kills[0].seconds == pytest.approx(dead - start, abs=0.01)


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


def test_live_dims_then_hides():
    for whole in (50, 2):
        f = Fight()
        f.show(99, 60)
        f.show(whole, 30)
        value = f.meter.live(f.now)
        f.gone(0.9)
        dim = f.meter.live(f.now)
        assert dim.stale and dim.seconds == value.seconds
        f.gone(1.8)
        assert f.meter.live(f.now) is None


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
        t.dps_section._now = t.kill_log._now = lambda: t.clock
        tabs.append(t)
        return t
    yield build
    for t in tabs:
        t.shutdown()


def _play(tab, whole, seconds, *, boss=MIIR, seen=True, frac=None):
    reading = {"value": whole, "frac": frac, "boss": boss, "seen": seen} if seen else \
        {"value": None, "frac": None, "boss": None, "seen": False}
    for _ in range(round(seconds / 0.3)):
        tab.kill_log.feed(reading)
        tab.dps_section._show()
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
    _play(tab, 0, 0.6, boss=boss, frac="00")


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
    assert sec.isHidden() and _shown(tab) is None and sec.meter.started is not None   # 모으기는 계속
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
    assert (tab.dps_section.meter.boss, tab.kill_log.value.shown().value) == ("pellom", hp)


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


# ---- 모든 사용자 처치 모으기(명세 7절) ----
def _reports(tab):
    kills = []
    tab.kill_log.on_kill.append(kills.append)
    return kills


@pytest.mark.parametrize("creator,enabled", [(False, False), (True, False), (True, True)])
def test_kill_is_reported_even_with_dps_off(make, creator, enabled):
    tab = make(creator=creator, enabled=enabled)
    kills = _reports(tab)
    _kill(tab, 540)
    (kill,) = kills
    assert (kill.boss, round(kill.seconds)) == (MIIR, 540)
    assert (paths.user_data_dir() / "boss_dps.json").exists() is (creator and enabled)


def test_collecting_does_not_turn_on_reading(make):
    """보스바를 쓰는 기능이 모두 꺼져 있으면 기록 때문에 읽지 않는다."""
    tab = make(creator=False, enabled=False)
    assert not tab._bar_overlay_on() and not tab.bar_used()
    tab.bar_section.enable.setChecked(True)
    assert tab.bar_used()


def test_bar_switches_wake_the_boss_region(make, monkeypatch):
    from mabinogi_addon import autofind_regions as afr
    tab = make(enabled=False)
    events = []
    monkeypatch.setattr(afr, "_active", True)
    afr.subscribe(lambda key, user: events.append(key))
    tab.dps_section.enable.setChecked(True)
    tab.bar_section.enable.setChecked(True)
    assert events == ["boss", "boss"]


def test_pattern_alert_only_user_is_measured_from_the_screen(make, monkeypatch):
    """오버레이·DPS가 꺼져 있어도 보스 탭이 읽은 값이 그대로 간다. 전투 중이면 같은 작업에서 파티 인원도 센다."""
    from test_boss_bar_overlay import PELLOM, _img, grab_from
    from mabinogi_addon.ui import boss_kill_log
    tab = make(creator=False, enabled=False)
    name, (x, y, w, h), hp = PELLOM[0]
    monkeypatch.setattr(tab, "_grab_rect", grab_from(lambda: _img(name)))
    monkeypatch.setattr(tab, "_play", lambda *a: None)
    monkeypatch.setattr(tab, "_grab_region", lambda: dict(tab._region))
    monkeypatch.setattr(boss_kill_log, "count_party", lambda frame: 4)
    tab._region = {"x": x, "y": y, "w": w, "h": h}
    for _ in range(3):
        tab._tick()
        tab.clock += 0.3
    assert (tab.kill_log.meter.boss, tab.kill_log.value.shown().value) == ("pellom", hp)
    assert tab.kill_log.meter.started is not None and not tab.kill_log.meter._party   # 게임 창을 모르면 세지 않음
    tab._watcher.game_window_rect = lambda: (0, 0, 1920, 1080)
    tab._tick()
    assert dict(tab.kill_log.meter._party) == {4: 1}
    tab._tick()
    assert dict(tab.kill_log.meter._party) == {4: 1}


def test_party_area_is_the_left_top_of_the_game(make):
    tab = make()
    log = tab.kill_log
    assert log.party_area((100, 50, 2020, 1130)) is None
    log.meter.started = tab.clock
    assert log.party_area((100, 50, 2020, 1130)) == (100, 50, 640, 540)
    assert log.party_area(None) is None and log.party_area((0, 0, 160, 28)) is None


def test_compares_only_with_the_same_party_size(tmp_path):
    records = Records(tmp_path / "r.json")
    records.add(MIIR, 500, 1, 5)
    records.add(MIIR, 300, 2, 8)
    assert (records.last_same(MIIR, 5), records.last_same(MIIR, 8), records.last_same(MIIR, None)) == (500, 300, None)


class _Server:
    def __init__(self):
        self.calls, self.fail = [], None

    def opener(self, req, timeout):
        import io
        import urllib.error
        if self.fail is not None:
            if self.fail == 0:
                raise urllib.error.URLError("down")
            raise urllib.error.HTTPError(req.full_url, self.fail, "x", {}, io.BytesIO(b""))
        self.calls.append(req)

        class Resp(io.BytesIO):
            status, headers = 204, {}
        return Resp(b"")


@pytest.fixture
def account_to():
    QApplication.instance() or QApplication([])
    from test_cloud_sync import Inline

    from mabinogi_addon import account
    from mabinogi_addon.ui.account_controller import AccountController
    server = _Server()

    def build():
        return server, AccountController(client_factory=lambda t: account.Client(t, opener=server.opener),
                                         executor=Inline(), resolution_fn=lambda: "", app_version="0.80.0")
    return build


def test_logged_in_upload_uses_the_account(account_to, monkeypatch):
    server, c = account_to()
    monkeypatch.setattr(c, "_token", lambda: "tok")
    c.report_kill(boss_dps.Kill(MIIR, 540, 1.0, 3), 10)
    (req,) = server.calls
    assert req.get_header("Authorization") == "Bearer tok" and req.get_header("X-install-id") is None


def test_guest_upload_has_only_install_id_and_party_size(account_to):
    server, c = account_to()
    c.report_kill(boss_dps.Kill(MIIR, 540.04, 1.0, 3), 1_975_000_000)
    (req,) = server.calls
    body = json.loads(req.data)
    assert req.get_method() == "POST" and req.full_url.endswith("/boss-kills") and req.get_header("Authorization") is None
    assert len(req.get_header("X-install-id")) == 32
    assert len(body.pop("id")) == 32
    assert body == {"boss": MIIR, "party": 3, "seconds": 540.0, "hp": 1_975_000_000, "app": "0.80.0"}
    assert c.kills.items == []


@pytest.mark.parametrize("code", [0, 401, 404, 429, 500])
def test_unsent_kill_waits_for_next_time(account_to, code):
    server, c = account_to()
    server.fail = code
    c.report_kill(boss_dps.Kill(MIIR, 540, 1.0), 10)
    first = c.kills.items[0]["id"]
    assert c.last_error == ""
    server.fail = None
    _server, again = account_to()      # 앱을 다시 켬
    again._send_kills()
    assert [json.loads(r.data)["id"] for r in server.calls] == [first] and again.kills.items == []


def test_refused_kill_is_dropped_and_batches_are_small(account_to):
    from mabinogi_addon import boss_kill_queue
    server, c = account_to()
    server.fail = 422
    c.report_kill(boss_dps.Kill(MIIR, 540, 1.0), 10)
    assert c.kills.items == []
    for _ in range(boss_kill_queue.MAX_WAITING + 5):
        c.kills.add(boss_kill_queue.record(MIIR, None, 1, 1, ""))
    assert len(c.kills.items) == boss_kill_queue.MAX_WAITING
    server.fail = None
    c._send_kills()
    assert len(server.calls) == boss_kill_queue.BATCH


@pytest.mark.parametrize("text", ["", "{", "{}", '[1, {"id": 3}]'])
def test_broken_queue_file_is_empty(tmp_path, text):
    from mabinogi_addon.boss_kill_queue import KillQueue
    path = tmp_path / "q.json"
    path.write_text(text, encoding="utf-8")
    assert KillQueue(path).items == []


def test_main_window_reports_with_the_boss_hp(make):
    from types import SimpleNamespace

    from mabinogi_addon.ui.main_window import MainWindow
    sent = []
    window = SimpleNamespace(boss_tab=make(creator=False, enabled=False),
                             _account=SimpleNamespace(report_kill=lambda kill, hp: sent.append((kill.boss, hp))))
    MainWindow._on_boss_kill(window, boss_dps.Kill(PETAK, 300, 1.0, 5))
    assert sent == [(PETAK, 800_000_000)]
