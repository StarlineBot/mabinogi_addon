"""칸을 먼저 찾고 그림을 비교하는 방식(detect/slot_grid, docs/detect-grid-spec.md)의 정확도를 실제 화면으로 지킨다.

정답은 tests/data/slot_truth.json — 보스 화면 93장(걸린 디버프 427개)·상태창 화면 144장(버프 줄 1,073개)의 영역과 실제로 보이는 아이콘.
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


# 묶음 하나(약 23장·107개)에서 허용하는 놓침. 헛것은 어느 경우든 1개까지 — 명세 4절(1,316개에 놓침 11·헛것 5)보다 빡빡한 실측값
DEBUFF_LIMITS = {"blur": 4, 30: 4, 50: 9, 1.05: 3, 1.1: 2, 1.25: 2, 1.5: 2}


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


# ---- 걸린 디버프 붙잡기(명세 1절 7) — 제보 '연막·모모: 넣으라고 떠 있었지만 들어가 있었던 듯'(4K 네 장) --------------------
SHOTS = {n: f"mabinogi_2027_01_01_{n}.png" for n in ("185710", "185712", "185712_2", "185735")}
SLOT = 5  # 185735에서 연막이 든 칸(기본 목록에 없어 직접 등록하는 아이콘)


def strip(name):
    return load(SHOTS[name])[1917:2005, 1658:2179]


@lru_cache(maxsize=1)
def smoke_sheet():
    icon = strip("185735")[17:33, 7 + 18 * SLOT:23 + 18 * SLOT].copy()
    return IconSheet({**templates("debuff"), "연막": icon}, per_color=True)


def faded(row, left):
    """끝나기 직전 깜빡임 — 연막 칸을 바탕과 섞음(185710 와이어웹이 약 25% 진하기)."""
    row, x = row.copy(), 7 + 18 * SLOT
    row[17:33, x:x + 16] = (row[17:33, x:x + 16] * left + row[17:33, 500:516].astype(np.float32) * (1 - left)).astype(np.uint8)
    return row


def effects():
    """같은 전투 화면의 밝은 이펙트 조각 24개."""
    rng = np.random.default_rng(100)
    for name in ("185710", "185712", "185735"):
        whole = load(SHOTS[name])
        ys, xs = np.where(cv2.cvtColor(whole[::10, ::10], cv2.COLOR_BGR2HSV)[:180, :, 2] > 215)
        for j in rng.integers(len(ys), size=8):
            y, x = int(np.clip(ys[j] * 10 - 40, 0, 2072)), int(np.clip(xs[j] * 10 - rng.integers(0, 500), 0, 3318))
            yield whole[y:y + 88, x:x + 521]


def weak_effect():
    """25%로 흐려진 연막에 겹치면 정상 기준으로는 못 읽는 이펙트."""
    dim = faded(strip("185735"), 0.25)
    return next(light for light in effects()
                if "연막" not in names_of(DebuffRow(smoke_sheet()).read(cv2.addWeighted(dim, 0.7, light, 0.3, 0), 0.0)))


def names_of(hits):
    return {bid for hit in hits for bid in hit.ids}


def test_reported_screens():
    for name in SHOTS:
        got = names_of(DebuffRow(smoke_sheet()).read(strip(name), 0.0))
        assert "모모" in got and "쿤" not in got and ("연막" in got) == (name == "185735"), name


def test_fading_debuff_is_held_and_finished_one_is_released():
    on = strip("185735")
    pulled = on.copy()  # 연막이 끝나 오른쪽이 한 칸씩 당겨짐
    pulled[14:, 7 + 18 * SLOT:-18] = on[14:, 7 + 18 * (SLOT + 1):]
    tail = on.copy()  # 연막이 줄 맨 끝
    tail[14:36, 7 + 18 * 6:7 + 18 * 19] = np.tile(on[14:36, 380:506], (1, 2, 1))[:, :18 * 13]
    ended = tail.copy()
    ended[14:36, 7 + 18 * SLOT:7 + 18 * 6] = tail[14:36, 7 + 18 * 7:7 + 18 * 8]
    weak = stuck = dropped = 0
    for light in effects():
        for first, now, expected in ((on, faded(on, 0.25), True), (on, pulled, False), (tail, ended, False)):
            seen = cv2.addWeighted(now, 0.7, light, 0.3, 0)
            reader = DebuffRow(smoke_sheet())
            reader.read(first, 0.0)
            weak += expected and "연막" not in names_of(reader.read(seen, 0.05))  # 붙잡지 않으면 놓치는 장면
            reader.read(first, 0.1)
            held = "연막" in names_of(reader.read(seen, 0.15, hold={"연막"}))
            dropped += expected and not held
            stuck += held and not expected
            assert "연막" not in names_of(reader.read(now, 0.2, hold={"연막"})) or expected  # 이펙트가 걷히면 바로 놓음
    assert weak >= 2 and dropped <= 1  # 24장 중 — 한 장은 전체 0.33, 빠짐 확정 0.4초가 받아 준다
    assert stuck <= 1  # 이펙트가 덮인 순간 한 장쯤은 늦게 놓을 수 있다(48장 중)


def test_hold_expires_on_lucky_background():
    """마지막으로 제대로 읽은 뒤 2초까지만 붙잡는다."""
    light = weak_effect()
    dim, reader = cv2.addWeighted(faded(strip("185735"), 0.25), 0.7, light, 0.3, 0), DebuffRow(smoke_sheet())
    reader.read(strip("185735"), 0.0)
    assert ["연막" in names_of(reader.read(dim, t, hold={"연막"})) for t in (0.05, 1.0, 1.95, 2.05)] == [True, True, True, False]


def test_engine_holds_only_confirmed_debuffs():
    """흐린 채 처음 보이면 새로 걸림이 아니고, 걸려 있던 것은 흐려져도 걸림으로 남는다."""
    icon = smoke_sheet().icons[smoke_sheet().ids.index("연막")]
    dim = cv2.addWeighted(faded(strip("185735"), 0.25), 0.7, weak_effect(), 0.3, 0)
    for start, expected in ((dim, True), (strip("185735"), False)):
        engine = DebuffEngine({"연막": icon.copy()}, ["연막"], reference_templates=templates("debuff"))
        for i in range(8):
            engine.tick(start, i * 0.05)
        for i in range(8, 30):
            engine.tick(dim, i * 0.05)
        assert engine._shown["연막"] is expected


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
