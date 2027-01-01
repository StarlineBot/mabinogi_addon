"""사용자가 직접 잘라 등록한 아이콘 — 게임의 16×16 칸과 몇 px 어긋나 있어도 찾는다(QA 반려 01-01, detect/slot_grid._HandCut).

등록은 한 화면에서 잘라 만들고 확인은 다른 화면들에서 한다. 앱이 그림을 그대로 복사해 쓰므로 자르기 9가지를 모두 본다."""
from functools import lru_cache

import cv2
import numpy as np
import pytest
from test_slot_grid import TRUTH, effects, faded, load, names_of, smoke_sheet, strip, worse

from mabinogi_addon import catalog
from mabinogi_addon.detect.slot_grid import BuffColumn, DebuffRow, IconSheet
from mabinogi_addon.tracker import BuffEngine
from mabinogi_addon.tracker.debuff_engine import GRID_MARGIN

CUTS = {"딱 맞음": (0, 0, 0, 0), "왼쪽 위 1px 더": (1, 1, 0, 0), "18×18": (1, 1, 1, 1), "20×20": (2, 2, 2, 2), "14×14": (-1, -1, -1, -1),
        "12×12": (-2, -2, -2, -2), "오른쪽 아래 2px 더": (0, 0, 2, 2), "15×16": (-1, 0, 0, 0), "1px 밀림": (1, 1, -1, -1)}  # 왼쪽·위·오른쪽·아래


@lru_cache(maxsize=2)
def bundled(kind):
    """기본 아이콘만 — 개발용 폴더(devdata)의 것을 섞지 않는다."""
    if kind == "debuff":
        return catalog.build_templates(catalog.load_debuff_catalog(icon_dirs=(catalog.DEFAULT_DEBUFF_ICON_DIR,)))
    return catalog.build_templates(catalog.load_catalog(icon_dirs=(catalog.DEFAULT_ICON_DIR,)))


def reader(kind, templates):
    sheet = IconSheet(templates, per_color=kind == "debuff", hand_cut=catalog.hand_cut(templates))
    return DebuffRow(sheet) if kind == "debuff" else BuffColumn(sheet, "premium_battle")


def area(kind, name):
    x, y, w, h = TRUTH[kind][name]["region"]
    if kind == "debuff":
        return load(name)[max(0, y - GRID_MARGIN):y + h + GRID_MARGIN, x:x + w]
    return load(name)[y:y + h, x:x + 50]


def cut(image, hit, how):
    left, top, right, bottom = CUTS[how]
    return image[hit.y - top:hit.y + 16 + bottom, hit.x - left:hit.x + 16 + right].copy()


@lru_cache(maxsize=2)
def sources(kind, count=4):
    """{아이콘: {자르기: 그림}} — 또렷하게 보이는 첫 화면에서 잘라 등록한 것. 몇 화면 건너 하나씩 고른다."""
    out, sheet = {}, IconSheet(bundled(kind), per_color=kind == "debuff")
    for name in [n for n in TRUTH[kind] if "125" not in n][::9]:
        image = area(kind, name)
        for hit in (DebuffRow(sheet) if kind == "debuff" else BuffColumn(sheet, "premium_battle")).read(image, 0.0):
            if len(out) < count and hit.ids[0] not in out and hit.whole > 0.97 and min(hit.x, hit.y) >= 2:
                out[hit.ids[0]] = {how: cut(image, hit, how) for how in CUTS}
                break
        if len(out) == count:
            break
    return out


def registered(kind, how):
    return {bid: cuts[how] for bid, cuts in sources(kind).items()}


def test_bundled_icons_are_never_treated_as_hand_cut():
    """기본 아이콘의 결과·속도는 그대로 — 사용자 그림만 옮겨 가며 견준다."""
    for kind in ("buff", "debuff"):
        assert not catalog.hand_cut(bundled(kind))
        mine = {**bundled(kind), next(iter(bundled(kind))): np.full((16, 16, 3), 90, np.uint8)}
        assert len(catalog.hand_cut(mine)) == 1


@pytest.mark.parametrize("part", range(2))
@pytest.mark.parametrize("kind", ["debuff", "buff"])
def test_hand_cut_icon_is_found_on_other_screens(kind, part):
    """처음 보는 화면 한 장만으로. 디버프는 밝은 이펙트를 30% 섞은 것도(자리를 맞춘 뒤)."""
    count = {how: [0, 0, 0, 0] for how in CUTS}  # 놓침·헛것·이펙트에서 놓침·헛것
    total = 0
    for name in [n for n in TRUTH[kind] if "125" not in n][part::6]:
        image, item, mine = area(kind, name), TRUTH[kind][name], set(sources(kind))
        real = set(item["applied" if kind == "debuff" else "rows"]) & mine
        light = worse(image, load(name), 30) if kind == "debuff" else None
        total += len(real)
        for how in CUTS:
            read = reader(kind, {**bundled(kind), **registered(kind, how)})
            for k, seen in enumerate((image, light)[:1 if light is None else 2]):
                got = set(names_of(read.read(seen, k * 0.05))) & mine
                count[how][2 * k] += len(real - got)
                count[how][2 * k + 1] += len(got - real)
    assert total >= 8, total
    for how, (missed, ghosts, covered, lucky) in count.items():
        assert missed <= 2 and not ghosts and covered <= 2 and lucky <= 1, (how, total, count[how])


@pytest.mark.parametrize("alone", [False, True])
def test_hand_cut_debuff_is_held_while_fading(alone):
    """제보자처럼 '연막'을 직접 등록 — 흐려지고 이펙트가 덮여도 칸에 딱 맞게 자른 그림만큼 붙잡는다."""
    on, others = strip("185735"), {} if alone else bundled("debuff")
    place = next(hit for hit in DebuffRow(smoke_sheet()).read(on, 0.0) if "연막" in hit.ids)
    held = {}
    for how in CUTS:
        templates = {**others, "연막": cut(on, place, how)}
        held[how] = 0
        for light in effects():
            read = reader("debuff", templates)
            read.read(on, 0.0)
            read.read(on, 0.05)
            dim = cv2.addWeighted(faded(on, 0.25), 0.7, light, 0.3, 0)
            held[how] += "연막" in names_of(read.read(dim, 0.1, hold={"연막"}))
    # 24장. 혼자면 칸의 진짜 자리를 알려 줄 기본 아이콘이 없어 작게 자른 그림은 조금 덜 버틴다
    assert held["딱 맞음"] >= 20 and min(held.values()) >= held["딱 맞음"] - (7 if alone else 2), held


@pytest.mark.parametrize("how", CUTS)
def test_hand_cut_buffs_in_favorites_and_large_interface(how):
    """즐겨찾기 켜짐/꺼짐이 기본 아이콘으로 읽을 때와 같다. 100%에서 자른 그림이 인터페이스 125% 화면에서도 통한다."""
    mine = registered("buff", how)
    scenes = [n for n in TRUTH["buff"] if "125" not in n][5::24]
    for name in scenes:
        x, y, w, h = TRUTH["buff"][name]["region"]
        region, seen = load(name)[y:y + h, x:x + w], []
        for templates in (bundled("buff"), {**bundled("buff"), **mine}):
            engine = BuffEngine(templates, list(templates), anchor_id="premium_battle", favorites=True, appear_frames=1)
            for i in range(6):
                result = engine.tick(region, i * 0.1)
            seen.append({e.buff_id for e in result.entries})
        assert seen[0] == seen[1], name
    if how == "20×20":
        return  # 100%에서 4px 크게 자른 그림은 125%에서 그대로 자른 것(20px)과 크기가 같아 늘리지 않는다(0.78까지와 같음)
    large = load("2026-12-28_버프목록_4K_인터페이스125.png")
    name = next(n for n in TRUTH["buff"] if "2560" in n and "sharp" in TRUTH["buff"][n]["rows"])
    sharp = next(hit for hit in reader("buff", bundled("buff")).read(area("buff", name), 0.0) if "sharp" in hit.ids)
    templates = {**bundled("buff"), "sharp": cut(area("buff", name), sharp, how)}
    engine = BuffEngine(templates, list(templates), anchor_id="premium_battle", favorites=True, appear_frames=1)
    for i in range(30):
        result = engine.tick(large, i * 0.05)
    assert {e.buff_id for e in result.entries} == {"premium_battle", "sharp", "magic_attack"} and engine.icon_size == 20
