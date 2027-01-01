"""칸을 먼저 찾고 그림을 비교하는 방식(detect/slot_grid, docs/detect-grid-spec.md)의 정확도를 실제 화면으로 지킨다.

정답은 tests/data/slot_truth.json — 보스 화면 89장(걸린 디버프 379개)·상태창 화면 140장(버프 줄 1,033개)의 영역과 실제로 보이는 아이콘.
예전 찾기의 높은 점수(0.765↑)로 뽑고, 두 방식이 다른 칸은 그림을 눈으로 확인했다."""
import json
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import pytest

from mabinogi_addon import catalog, image_io
from mabinogi_addon.detect import bar_scale
from mabinogi_addon.detect.slot_grid import BUFF, ICON, PITCH, BuffColumn, DebuffRow, IconSheet
from mabinogi_addon.tracker import BuffEngine
from mabinogi_addon.tracker.debuff_engine import GRID_MARGIN, DebuffEngine, PresenceSignal

DATA = Path(__file__).parent / "data"
TRUTH = json.loads((DATA / "slot_truth.json").read_text(encoding="utf-8"))
PARTS = 4  # 배포 검사는 테스트 하나에 60초까지
FILES = {p.name: p for p in DATA.rglob("*.png")}


@lru_cache(maxsize=2)
def templates(kind):
    return catalog.build_templates(catalog.available_debuff_catalog() if kind == "debuff" else catalog.available_catalog())


@lru_cache(maxsize=2)
def sheet(kind):
    return IconSheet(templates(kind), per_color=kind == "debuff")


def load(name):
    return image_io.imread(FILES[name], cv2.IMREAD_COLOR)


def worse(region, whole, kind):
    """한 번 뭉갠 화면 / 밝은 이펙트를 30·50% 섞은 화면 / 인터페이스 105~150%로 키웠다 줄인 화면."""
    if kind == "blur":
        return cv2.GaussianBlur(region, (3, 3), 0.8)
    if isinstance(kind, float):
        return bar_scale.resize(cv2.resize(region, None, fx=kind, fy=kind, interpolation=cv2.INTER_LINEAR), kind, cv2.INTER_CUBIC)
    rng, (h, w) = np.random.default_rng(1), region.shape[:2]
    y, x = int(rng.integers(0, max(1, whole.shape[0] - h))), int(rng.integers(0, max(1, whole.shape[1] - w)))
    light = cv2.convertScaleAbs(whole[y:y + h, x:x + w], alpha=1.6, beta=40)
    return cv2.addWeighted(region, 1 - kind / 100, light, kind / 100, 0)


# 묶음 하나(약 22장·95개)에서 허용하는 놓침. 헛것은 어느 경우든 1개까지 — 명세 4절(1,316개에 놓침 11·헛것 5)보다 빡빡한 실측값
DEBUFF_LIMITS = {"blur": 4, 30: 4, 50: 8, 1.05: 3, 1.1: 2, 1.25: 2, 1.5: 2}


@pytest.mark.parametrize("part", range(PARTS))
def test_real_debuff_rows(part):
    """원본 화면은 하나도 틀리지 않는다. 디버프가 없는 보스 화면 헛것 0. 뭉갬·이펙트·확대에서 몇 개까지."""
    bad = {kind: [0, 0] for kind in DEBUFF_LIMITS}
    for name, item in list(TRUTH["debuff"].items())[part::PARTS]:
        whole = load(name)
        x, y, w, h = item["region"]
        top = max(0, y - GRID_MARGIN)
        region, applied = whole[top:y + h + GRID_MARGIN, x:x + w], set(item["applied"])
        assert {bid for hit in DebuffRow(sheet("debuff")).read(region, 0.0) for bid in hit.ids} == applied, name
        for kind, count in bad.items():
            got = {bid for hit in DebuffRow(sheet("debuff")).read(worse(region, whole, kind), 0.0) for bid in hit.ids}
            count[0] += len(applied - got)
            count[1] += len(got - applied)
    for kind, (missed, ghosts) in bad.items():
        assert missed <= DEBUFF_LIMITS[kind] and ghosts <= 1, (kind, missed, ghosts)


@pytest.mark.parametrize("part", range(PARTS))
def test_real_buff_columns(part):
    """버프마다 가장 잘 맞는 줄이 정답과 같은 자리. 기준 버프를 몰라도 놓치지 않는다."""
    for name, item in list(TRUTH["buff"].items())[part::PARTS]:
        x, y, w, h = item["region"]
        region, rows = load(name)[y:y + h, x:x + w], item["rows"]
        engine = BuffEngine(templates("buff"), list(templates("buff")), anchor_id="premium_battle")
        assert {d.buff_id: d.y for d in engine._find_icons(region, 0.0)} == rows, name
        free = {bid for hit in BuffColumn(sheet("buff")).read(region[:, :50], 0.0) for bid in hit.ids}
        assert set(rows) <= free, name


def test_large_interface_list_shows_only_lit_buffs():
    """인터페이스 125%(4K) 화면: 켜진 세 개만 — 꺼진 즐겨찾기 여섯 줄은 나오지 않는다."""
    region = load("2026-12-28_버프목록_4K_인터페이스125.png")
    engine = BuffEngine(templates("buff"), list(templates("buff")), anchor_id="premium_battle", favorites=True, appear_frames=1)
    for i in range(30):
        result = engine.tick(region, i * 0.05)
    assert {e.buff_id for e in result.entries} == {"premium_battle", "sharp", "magic_attack"} and engine.icon_size == 20


def row_of(names, y=40, x=30, shape=(120, 400)):
    image = np.random.default_rng(3).integers(20, 60, (*shape, 3), np.uint8)
    for i, bid in enumerate(names):
        image[y:y + ICON, x + i * PITCH:x + i * PITCH + ICON] = templates("debuff")[bid]
    return image


NATIVE = [bid for bid, t in templates("debuff").items() if t.shape[:2] == (ICON, ICON)]


def test_row_is_searched_only_when_lost_and_at_most_twice_a_second(monkeypatch):
    reader, searched = DebuffRow(sheet("debuff")), []
    find = reader._find
    monkeypatch.setattr(reader, "_find", lambda image: searched.append(1) or find(image))
    empty, full = row_of([]), row_of(NATIVE[:4])
    for i in range(20):  # 1초 동안 빈 화면
        reader.read(empty, i * 0.05)
    assert len(searched) == 2 and not reader.sure  # 찾기를 쉬는 중의 빈 답은 '없음'이 아니다
    assert len(reader.read(full, 1.0)) == 4 and reader.sure
    for i in range(40):
        reader.read(full, 1.05 + i * 0.05)
    assert len(searched) == 3  # 기억한 줄만 읽는다
    reader.read(empty, 9.0, search=False)  # 보스바 없음
    assert len(searched) == 3


def test_registered_place_wins_over_a_longer_row_below():
    """등록 자리 안의 줄이 먼저 — 아래 다른 바의 디버프 줄이 더 길어도 고르지 않는다. 안에 없으면 위아래 여유에서 찾는다."""
    image = row_of(NATIVE[:3], y=90, shape=(240, 400))
    below = row_of(NATIVE[3:9], y=190, shape=(240, 400))
    both = image.copy()
    both[180:] = below[180:]
    for picture, expected in ((both, 3), (below, 6)):
        assert len(DebuffRow(sheet("debuff")).read(picture, 0.0, margin=72)) == expected


def test_row_follows_small_shifts():
    """보스바를 따라 찍는 자리는 줄을 옮길 때마다 1~3px 다르다 — 새로 찾지 않고 따라간다."""
    reader = DebuffRow(sheet("debuff"))
    reader.read(row_of(NATIVE[:5]), 0.0)
    for i, y in enumerate((42, 39, 41, 38)):
        assert len(reader.read(row_of(NATIVE[:5], y=y), 0.05 * (i + 1))) == 5


def test_applied_in_150ms_and_gone_in_400ms():
    """걸림 확정 0.15초(예전 0.3초), 빠짐 0.4초(그대로)."""
    engine = DebuffEngine(templates("debuff"), NATIVE[:2])
    engine.presence_fn = lambda: PresenceSignal(True, True, 0.0)
    on, off = row_of(NATIVE[:2]), row_of(NATIVE[1:2], x=30 + PITCH)
    shown = []
    for i in range(6):
        engine.tick(on, i * 0.05)
        shown.append(engine._shown[NATIVE[0]])
    assert shown == [True, True, True, False, False, False]
    times = [i * 0.05 for i in range(6, 20)]
    back = [now for now in times if engine.tick(off, now) and engine._shown[NATIVE[0]]]
    assert back[0] == pytest.approx(times[0] + 0.4, abs=0.051)


def test_resting_search_is_not_seen_absence():
    """줄 찾기를 쉬는 동안 이미 걸려 있던 디버프를 '방금 걸림'으로 세지 않는다(쿨다운 시작 시각)."""
    engine = DebuffEngine(templates("debuff"), [])
    signal = [PresenceSignal(None, False, None)]
    engine.presence_fn = lambda: signal[0]
    signal[0] = PresenceSignal(False, False, None)
    for i in range(10):
        engine.tick(row_of([]), i * 0.05)
    signal[0] = PresenceSignal(True, True, 0.5)
    for i in range(10, 60):
        engine.tick(row_of(NATIVE[:2]), i * 0.05)
    assert engine._matched[NATIVE[0]] and engine.onset(NATIVE[0]) is None


def test_screen_tint_keeps_debuffs_but_buff_cards_differ_by_color():
    """파란빛이 통째로 덮여도 디버프는 그대로 읽는다. 버프 목록은 색까지 비교한다 — 파란 '달' 카드는 '별'이 아니다."""
    row = row_of(NATIVE[:6])
    tinted = cv2.addWeighted(row, 0.5, np.full_like(row, (255, 120, 40)), 0.5, 0)
    assert len(DebuffRow(sheet("debuff")).read(tinted, 0.0)) == 6
    star = templates("buff")["star"]
    blue = star[:, :, ::-1].copy()
    _, _, _, ok = sheet("buff").judge(np.stack([star, blue]), BUFF)
    assert ok.tolist() == [True, False]


def test_old_search_is_still_selectable():
    engine = DebuffEngine(templates("debuff"), NATIVE[:2], grid=False)
    for i in range(6):
        engine.tick(row_of(NATIVE[:2]), i * 0.15)
    assert engine._slots is None and not any(engine._shown[bid] for bid in NATIVE[:2])
    buffs = BuffEngine(templates("buff"), list(templates("buff")), grid=False)
    assert buffs._slots is None
