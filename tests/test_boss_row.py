"""보스전 중 보스바 줄이 바뀌어도 디버프·보스바를 계속 읽는다 + 빠진 디버프가 '걸림'으로 남지 않는다(QA 2027-01-01 — 0.78.0 테스터 4K 제보).

실제 게임 화면 네 장을 차례로 보여 주며 보스 탭(줄 정하기)·디버프 캡처(같은 만큼 옮김)·엔진·오버레이 게이트를 앱과 같은 연결로 돌린다."""
import os
from functools import lru_cache
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest

from mabinogi_addon import catalog, config, image_io
from mabinogi_addon.capture import Region
from mabinogi_addon.debuff_gate import DebuffOverlayGate
from mabinogi_addon.detect import bar_scale, boss_read, boss_row, slot_grid
from mabinogi_addon.tracker.debuff_engine import GRID_MARGIN, DebuffEngine
from mabinogi_addon.ui.autofind_v2_controller import debuff_from_boss

DATA = Path(__file__).parent / "data"
ONE, TWO_A, TWO_B, THREE = ("스크린샷 2026-10-09 201512.png", "스크린샷 2026-11-06 233838.png",
                            "스크린샷 2026-11-06 233618.png", "스크린샷 2026-11-06 233616.png")
APPLIED = {ONE: 13, TWO_A: 12, TWO_B: 11, THREE: 11}  # 그 화면에 실제로 걸린 디버프 수
SINGLE, UPPER = (1018, 1248, 521, 37), (1018, 1215, 521, 37)  # 한 줄일 때 찾은 자리, 두 줄일 때 찾은 자리(윗줄)
ICONS = sorted(b.id for b in catalog.available_debuff_catalog())


@lru_cache(maxsize=6)
def shot(name):
    image = image_io.imread(DATA / name, cv2.IMREAD_COLOR)
    image.flags.writeable = False
    return image


@lru_cache(maxsize=1)
def templates():
    return catalog.build_templates(catalog.available_debuff_catalog())


@pytest.fixture(autouse=True)
def _scale():
    bar_scale.set_current(1.0)
    yield
    bar_scale.set_current(1.0)


class _Watcher:
    def is_game_active(self):
        return True

    def is_self_active(self):
        return False


class Fight:
    """앱 연결 그대로: 보스 탭 0.3초, 디버프 0.15초(앱 0.05초), 오버레이 게이트 0.6초(앱 0.7초)."""

    def __init__(self, monkeypatch, boss, debuff=None, scale=1.0):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from mabinogi_addon.capture import shared_live
        from mabinogi_addon.ui import boss_tab as bt
        self.t, self.scale, self.image = 100.0, scale, None
        monkeypatch.setattr(bt.BossTab, "INLINE_JOBS", True)
        monkeypatch.setattr(bt, "monotonic", lambda: self.t)
        self.tab = tab = bt.BossTab(_Watcher())
        tab._timer.stop()
        bar_scale.set_current(scale)
        x, y, w, h = (round(v * scale) for v in boss)
        tab._region = {"x": x, "y": y, "w": w, "h": h}
        monkeypatch.setattr(tab, "_grab_region", lambda: dict(tab._region))
        monkeypatch.setattr(tab, "_grab_rect", lambda gx, gy, gw, gh: self.image[gy:gy + gh, gx:gx + gw].copy())
        monkeypatch.setattr(tab, "_show_preview", lambda *a: None)
        tab.set_presence_consumer(lambda: True)
        box = tuple(round(v * scale) for v in debuff or debuff_from_boss(boss))

        class Camera:
            full_frame = staticmethod(lambda: self.image)
            release = staticmethod(lambda: None)
        monkeypatch.setattr(shared_live._SharedLiveCamera, "acquire", classmethod(lambda cls: Camera))
        self.source = shared_live.RegionView(Region(*box), lambda: boss_row.debuff_shift(box, *tab.row_state(), scale),
                                             lambda: round(GRID_MARGIN * scale))
        self.engine = DebuffEngine(templates(), ICONS, gate_mode="auto", margin=GRID_MARGIN)
        self.engine.set_warn_gone_ids(set(ICONS))
        self.engine.presence_fn, self.engine.scale_fn = tab.presence_signal, bar_scale.current
        self.gate, self.visible, self.alerts = DebuffOverlayGate(), True, []

    def show(self, name, seconds=6.0, image=None):
        image = shot(name) if image is None else image
        s = self.scale
        self.image = image if s == 1 else cv2.resize(image, None, fx=s, fy=s, interpolation=cv2.INTER_LINEAR)
        seen = []
        for i in range(round(seconds / 0.15)):
            self.t += 0.15
            if i % 2 == 0:
                self.tab._tick()
            self.alerts += self.engine.tick(self.source.grab(), self.t).alerts
            if i % 4 == 0:
                self.visible = self.gate.update(self.t, enabled=True, registered=True, present=self.tab.is_boss_present())
                seen.append(self.visible)
        return sum(not self.engine._shown[bid] for bid in ICONS), all(seen[1:])


@pytest.fixture
def fight(monkeypatch):
    made = []

    def make(*args, **kwargs):
        made.append(Fight(monkeypatch, *args, **kwargs))
        return made[-1]
    yield make
    for f in made:
        f.tab.shutdown()


@pytest.mark.parametrize("boss,order", [(SINGLE, (ONE, TWO_A, TWO_B, THREE, ONE)), (UPPER, (TWO_A, ONE, THREE, TWO_B, ONE))])
def test_debuffs_follow_the_boss_bar_between_rows(fight, boss, order):
    """수정 전: 한 줄 자리로 시작하면 두 줄에서 0개, 세 줄에서 0개 + 오버레이 숨김 / 두 줄 자리로 시작하면 한 줄에서 오버레이 숨김."""
    f = fight(boss)
    for i, name in enumerate(order):
        f.alerts.clear()
        before = dict(f.engine._onsets)
        kept = {bid for bid in ICONS if not f.engine._shown[bid]}
        assert f.show(name) == (APPLIED[name], True), name
        gone = {bid for bid in kept if f.engine._shown[bid]}
        assert set(f.alerts) <= gone  # 줄이 바뀌었다고 빠졌다고 알리지 않는다(다른 화면이라 실제로 없는 것만)
        if i:
            assert all(f.engine._onsets.get(b) == before.get(b) for b in kept - gone)  # 이어서 걸린 것은 새로 걸림이 아님


def test_same_debuffs_moving_up_and_down_make_no_alert_and_no_new_onset(fight):
    """같은 전투: 아래에 바가 생겼다 사라지기를 되풀이 — 같은 디버프 줄이 통째로 오르내릴 뿐이면 경고 0, 새로 걸림 0."""
    upper = shot(TWO_A)
    single = upper.copy()  # 보스바와 디버프 줄만 33px 아래로(아래 바 없음)
    single[1214:1289, 1008:1549] = upper[1300:1375, 1008:1549]
    single[1163 + 33:1252 + 33, 1008:1549] = upper[1163:1252, 1008:1549]
    f = fight(SINGLE)
    f.show(None, 6.0, image=single)
    onsets = dict(f.engine._onsets)
    for image in (upper, single) * 4:
        assert f.show(None, 4.0, image=image) == (12, True)
    assert f.alerts == [] and f.engine._onsets == onsets


def test_unreadable_upper_bar_does_not_fall_to_the_lower_bar(fight):
    """윗줄 글자가 가려져도(테두리는 보임) 아랫줄 '고대의 의지'를 보스로 보지 않는다."""
    f = fight(SINGLE)
    f.show(TWO_A)
    covered = shot(TWO_A).copy()
    covered[1220:1246, 1024:1200] = covered[1220:1246, 1400:1410].mean(axis=(0, 1))
    covered[1220:1246, 1420:1535] = (30, 30, 30)
    f.alerts.clear()
    f.show(None, 1.5, image=covered)
    assert f.tab.row_state()[1] == pytest.approx(-34, abs=2)
    assert sum(1 for b in ICONS if not f.engine._shown[b]) == 12 and f.alerts == []


# 그 화면의 보스바(윗줄) 윗변
TOPS = {TWO_A: 1214, TWO_B: 1214, THREE: 1181}
COVERS = {"윗테두리 왼쪽 10%": (-3, 4, 0, 0.1), "윗테두리 왼쪽 25%": (-3, 4, 0, 0.25), "윗테두리 왼쪽 50%": (-3, 4, 0, 0.5),
          "윗테두리 오른쪽 50%": (-3, 4, 0.5, 1), "아랫테두리": (33, 41, 0, 0.5), "윗바 전체": (-3, 41, 0, 1)}


@pytest.mark.parametrize("scale", (1.0, 1.25))
@pytest.mark.parametrize("name", TOPS)
def test_covered_border_does_not_drop_to_the_lower_bar(fight, name, scale):
    """QA 01-01 반려: 이펙트·대미지 숫자가 윗바 테두리나 윗바 전체를 3.6초 가려도 아랫줄로 내려가지 않는다(디버프 그대로, 알림 0)."""
    f = fight(UPPER, scale=scale)
    shown, _ = f.show(name, 5.0)
    row = f.tab.row_state()[1]
    for cover, (y0, y1, x0, x1) in COVERS.items():
        image = shot(name).copy()
        top = TOPS[name]
        image[top + y0:top + y1, 1018 + round(521 * x0):1018 + 52 + round(521 * x1)] = (120, 230, 250)
        f.alerts.clear()
        assert f.show(None, 3.6, image=image)[0] == shown, cover
        assert abs(f.tab.row_state()[1] - row) <= 2 and f.alerts == [], cover
        f.show(name, 1.5)


@pytest.mark.parametrize("name", TOPS)
def test_dark_screen_keeps_the_row(fight, name):
    f = fight(UPPER)
    f.show(name, 5.0)
    row = f.tab.row_state()[1]
    for percent in range(100, 35, -5):
        f.show(None, 0.9, image=(shot(name) * (percent / 100)).astype(np.uint8))
        assert abs(f.tab.row_state()[1] - row) <= 2, percent


@pytest.mark.parametrize("scale", (1.1, 1.25, 1.5))
def test_rows_follow_on_large_interface(fight, scale):
    f = fight(SINGLE, scale=scale)
    for name in (ONE, TWO_B, THREE, ONE):
        shown, visible = f.show(name)
        assert abs(shown - APPLIED[name]) <= 1, (name, shown)  # 늘린 화면의 점수 차이 한 개까지
        # 110%로 늘린 TWO_B는 제자리에서도 체력 숫자가 안 읽힌다(보간한 그림 67장 중 2장) — 줄과 무관
        assert visible or (scale, name) == (1.1, TWO_B)


@pytest.mark.parametrize("debuff", [(1010, 1190, 540, 40), (1018, 1197, 521, 88)])  # 직접 잡은 디버프 줄(한 줄 화면에서)
def test_hand_set_debuff_region_follows_too(fight, debuff):
    """보스바는 자동(두 줄일 때 윗줄), 디버프 줄은 한 줄일 때 직접 지정 — 저장 값은 그대로 두고 찍는 자리만 따라간다."""
    f = fight(UPPER, debuff)
    for name in (TWO_A, ONE, THREE):
        assert f.show(name)[0] == APPLIED[name], name


def test_region_elsewhere_or_boss_unknown_is_not_moved():
    assert boss_row.debuff_shift((100, 100, 300, 60), SINGLE, -33) == 0  # 보스바 위가 아닌 자리
    assert boss_row.debuff_shift((1018, 700, 521, 60), SINGLE, -33) == 0
    assert boss_row.debuff_shift(debuff_from_boss(SINGLE), None, 0) == 0
    assert boss_row.debuff_shift(debuff_from_boss(SINGLE), SINGLE, -33) == -33
    assert boss_row.find(np.zeros((200, 521, 3), np.uint8), 100) is None


# ---- 보스 화면 전체: 등록 자리 그대로, 보스 없는 화면에서 옮기지 않음 ------------------------------------------------
PARTS = 6  # 배포 검사는 테스트 하나에 60초까지 — 화면을 나눠 본다


@lru_cache(maxsize=1)
def boss_screens(pattern="*.png", part=0, parts=1):
    found = []
    for path in sorted(DATA.glob(pattern))[part::parts]:
        image = image_io.imread(path, cv2.IMREAD_COLOR)
        if image is None or image.shape[1] < 1200:
            continue
        found_bar = boss_read.locate(image)
        box = found_bar and found_bar[0].box
        x, y, w, h = debuff_from_boss(box) if box else (0, 0, 0, 0)
        strip = None if box is None else image[max(0, box[1] - 80):box[1] + box[3] + 80, box[0]:box[0] + box[2]].copy()
        found.append((path.name, box, image[y:y + h, x:x + w].copy(), strip))
    return found


# 묶음마다 (보스바를 찾은 화면, 못 본 화면, 쿤·마기그래프·와이어웹이 걸린 화면) — 합계 93 · 5 · 2/3/14 (새로 찾은 6장 포함 — 224200에 쿤·마기그래프)
EXPECTED = [(15, 1, 1, 1, 3), (16, 1, 0, 0, 2), (15, 2, 1, 1, 2), (14, 0, 0, 0, 2), (17, 0, 0, 1, 2), (16, 1, 0, 0, 3)]


@pytest.mark.parametrize("part", range(PARTS))
def test_every_boss_screen(part):
    """화면을 한 번만 읽어 세 가지를 같이 본다."""
    screens = boss_screens("*.png", part, PARTS)
    assert (*found_bars_stay_where_they_are(screens), *real_icons_still_read(screens)) == EXPECTED[part]
    removed_debuff_is_reported_missing(screens)


def found_bars_stay_where_they_are(screens):
    boxes = [(name, box, strip) for name, box, _, strip in screens if box]
    moved = {name: got for name, box, strip in boxes if (got := boss_row.find(strip, min(80, box[1]) + box[3] / 2)) not in (0, None)}
    unseen = [name for name, box, strip in boxes if boss_row.find(strip, min(80, box[1]) + box[3] / 2) is None]
    assert moved == {}
    return len(boxes), len(unseen)  # 못 본 화면(1080 image02~04)은 예전처럼 등록 자리 그대로


# ---- C. 빠진 디버프가 '걸림'으로 남지 않음 ------------------------------------------------------------------------
def _shown_after(engine, region, start, seconds):
    for i in range(round(seconds / 0.15)):
        engine.tick(region, start + i * 0.15)
    return start + seconds


def removed_debuff_is_reported_missing(screens):
    """디버프 줄의 다음 빈 칸에 아이콘을 붙였다(걸림) 뗀 뒤(빠짐) 다시 붙임 — 목록 전부. 0.78: 마기그래프 28/44, 쿤 10/41, 와이어웹 6/37 화면에서 계속 '걸림',
    흐린 195115에서 크레센도(바탕이 0.61)."""
    stuck, missed = [], []
    for name, box, region, _ in screens:
        if box is None or region.shape[0] < 60:
            continue
        row = slot_grid.DebuffRow(slot_grid.IconSheet(templates(), per_color=True))
        hits = row.read(region, 0.0)
        if not hits or max(h.x for h in hits) > region.shape[1] - 40:
            continue
        (y, _), x = row.place, max(h.x for h in hits) + slot_grid.PITCH
        there = {bid for h in hits for bid in h.ids}
        for bid in set(ICONS) - there:
            icon = templates()[bid]
            if icon.shape[:2] != (16, 16):
                continue
            engine = DebuffEngine({bid: templates()[bid]}, [bid], reference_templates=templates())
            on = region.copy()
            on[y:y + 16, x:x + 16] = icon
            t = _shown_after(engine, on, 0.0, 0.75)
            missed += [(name, bid)] if engine._shown[bid] else []
            t = _shown_after(engine, region, t, slot_grid.HOLD_SEC + 0.75)
            stuck += [] if engine._shown[bid] else [(name, bid)]
            _shown_after(engine, on, t, 0.9)
            missed += [(name, bid, "다시")] if engine._shown[bid] else []
    assert stuck == [] and missed == []


@pytest.mark.parametrize("name", ["스크린샷 2026-10-25 150822.png", "스크린샷 2026-10-09 193901.png", "스크린샷 2026-11-05 203318.png",
                                  "스크린샷 2026-10-15 213313.png", "스크린샷 2026-10-15 213734.png"])
def test_other_blue_icons_are_not_kun(name):
    """하늘색 반짝이·옅은 보라 아이콘을 '쿤'으로 보지 않는다(점수 0.680~0.763)."""
    region = boss_screens(name)[0][2]
    engine = DebuffEngine({"쿤": templates()["쿤"]}, ["쿤"])
    _shown_after(engine, region, 0.0, 1.5)
    assert engine._shown["쿤"]


def real_icons_still_read(screens):
    counts = {"쿤": 0, "마기그래프": 0, "와이어웹": 0}
    for _, box, region, _ in screens:
        if box is not None:
            engine = DebuffEngine({bid: templates()[bid] for bid in counts}, list(counts))
            _shown_after(engine, region, 0.0, 0.6)
            for bid in counts:
                counts[bid] += not engine._shown[bid]
    return tuple(counts.values())


def test_debuff_list_recovers_when_only_its_camera_is_stuck(fight, monkeypatch):
    """디버프 카메라만 멈추면 보스바(mss)는 살아 있어 창은 떠 있는데 내용이 안 바뀐다 → 다시 만들어 따라온다(QA 2027-01-01 D)."""
    from mabinogi_addon.capture import shared_live
    f = fight(SINGLE)
    moved = []
    monkeypatch.setattr(shared_live, "note_screen_moved", lambda: moved.append(f.t))
    f.show(ONE, 3.0)
    assert moved == []  # 같은 화면
    f.show(TWO_A, 0.6)
    f.show(ONE, 0.6)
    assert len(moved) == 2  # 보스 탭이 찍은 화면이 바뀔 때마다 한 번


def test_config_is_not_touched(fight, monkeypatch):
    monkeypatch.setattr(config, "save_boss_bar_region", lambda *a, **k: pytest.fail("저장된 영역을 바꿈"))
    fight(SINGLE).show(TWO_A, 1.5)
