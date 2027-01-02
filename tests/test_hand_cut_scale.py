"""직접 등록한 아이콘 — 등록한 인터페이스 크기와 지금 크기가 달라도 찾는다(QA 01-01, detect/slot_grid.likely_cell·IconSheet.look).

게임이 아이콘을 늘려 그리는 것처럼 100% 화면을 키워 125%·150% 화면을 만든다(실제 125% 화면은 버프 목록 1장)."""
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import pytest
from test_hand_cut_icons import CUTS, area, bundled, reader
from test_slot_grid import TRUTH, load, names_of

from mabinogi_addon import catalog, image_io
from mabinogi_addon.detect import bar_scale
from mabinogi_addon.detect.list_scale import resize_templates
from mabinogi_addon.detect.slot_grid import BuffColumn, Cut, DebuffRow, IconSheet, _HandCut
from mabinogi_addon.tracker import BuffEngine
from mabinogi_addon.tracker.debuff_engine import GRID_MARGIN, DebuffEngine

SIZES = (1.0, 1.25, 1.5)
LARGE = "2026-12-28_버프목록_4K_인터페이스125.png"


def grown(image, scale):
    return image if scale == 1 else cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)


part = lru_cache(maxsize=None)(lambda kind, name: area(kind, name).copy())  # 화면을 다시 읽는 것이 이 시험 시간의 절반이었다(잘라 낸 조각만 남는다)


@lru_cache(maxsize=6)
def taken_at(kind, scale, count=3):
    """{아이콘: {자르기: 그림}} — 그 크기로 그려진 화면에서 잘라 등록한 것."""
    out, n = {}, round(16 * scale)
    for name in [n for n in TRUTH[kind] if "125" not in n][::9]:
        image = part(kind, name)
        for hit in reader(kind, bundled(kind)).read(image, 0.0):
            if hit.ids[0] not in out and hit.whole > 0.97 and min(hit.x, hit.y) >= 2:
                big, y, x = grown(image, scale), round(hit.y * scale), round(hit.x * scale)
                out[hit.ids[0]] = {how: big[y - t:y + n + b, x - le:x + n + r].copy() for how, (le, t, r, b) in CUTS.items()}
                break
        if len(out) == count:
            break
    return out


def reading(kind, mine, scale, taken):
    """그 크기의 화면을 읽는 것 — 엔진과 같게(버프는 그 크기로, 디버프는 화면을 100%로 줄여)."""
    size = round(16 * scale) if kind == "buff" else 16
    sheet = IconSheet({**resize_templates(bundled(kind), size), **mine}, size, per_color=kind == "debuff", hand_cut=frozenset(mine), taken=taken)
    if kind == "debuff":
        sheet.screen(scale)
        return DebuffRow(sheet), lambda image: bar_scale.resize(grown(image, scale), scale, cv2.INTER_CUBIC)
    return BuffColumn(sheet, "premium_battle"), lambda image: grown(image, scale)


@pytest.mark.parametrize("now", SIZES)
@pytest.mark.parametrize("then", SIZES)
@pytest.mark.parametrize("kind", ["debuff", "buff"])
def test_icon_cut_at_one_interface_size_is_found_at_another(kind, then, now):
    """적어 둔 크기가 있을 때와 없을 때(예전에 등록한 것) 모두. 없는 아이콘은 잡지 않는다."""
    icons = taken_at(kind, then)
    scenes = [n for n in TRUTH[kind] if "125" not in n and set(TRUTH[kind][n]["applied" if kind == "debuff" else "rows"]) & set(icons)][3::20][:2]
    scenes += [n for n in TRUTH[kind] if "125" not in n and not set(TRUTH[kind][n]["applied" if kind == "debuff" else "rows"]) & set(icons)][:1]
    total, missed, ghosts = 0, {}, {}
    for name in scenes:
        real = set(TRUTH[kind][name]["applied" if kind == "debuff" else "rows"]) & set(icons)
        total += len(real)
        for how in CUTS if real else ("딱 맞음", "20×20", "12×12"):
            mine = {bid: cuts[how] for bid, cuts in icons.items()}
            for taken in (dict.fromkeys(mine, then), {}) if real else ({},):
                read, screen = reading(kind, mine, now, taken)
                image = screen(part(kind, name))
                for tick in range(3 if kind == "debuff" or taken else 10):  # 안 적힌 것은 그 안에 셋을 모두 다른 크기로도 본다
                    got = set(names_of(read.read(image, tick * 0.5))) & set(mine)
                    ghosts[how] = ghosts.get(how, 0) + len(got - real)
                missed[how] = missed.get(how, 0) + len(real - got)
    assert total >= 2 and not any(ghosts.values()), ghosts
    assert sum(missed.values()) <= 1, (total, missed)


@pytest.mark.parametrize("how", CUTS)
def test_debuff_engine_reads_icon_registered_on_large_interface(how):
    """QA 재현: 125%에서 20×20으로 등록한 디버프가 125% 화면에서 57개 중 12개만 걸림으로 나왔다."""
    icons = {bid: cuts[how] for bid, cuts in taken_at("debuff", 1.25).items()}
    templates = {**bundled("debuff"), **icons}
    name = next(n for n in TRUTH["debuff"] if "125" not in n and set(icons) <= set(TRUTH["debuff"][n]["applied"]))
    engine = DebuffEngine(templates, list(templates), margin=GRID_MARGIN)
    engine.scale_fn = lambda: 1.25
    engine.set_display_mode("all")
    image = grown(area("debuff", name), 1.25)
    for i in range(8):
        engine.tick(image, i * 0.5)
    assert {bid for bid in icons if engine._matched[bid]} == set(icons)


@pytest.mark.parametrize("how", CUTS)
def test_buff_engine_follows_interface_size_both_ways(how):
    """실제 125% 화면에서 자른 것이 125%에서도, 100%로 되돌린 화면에서도 보인다. 크기 판단도 그대로다."""
    large = load(LARGE)
    sharp = cv2.resize(bundled("buff")["sharp"], (20, 20), interpolation=cv2.INTER_LINEAR)
    x, y = cv2.minMaxLoc(cv2.matchTemplate(large[:, :70], sharp, cv2.TM_CCOEFF_NORMED))[3]
    left, top, right, bottom = CUTS[how]
    templates = {**bundled("buff"), "sharp": large[y - top:y + 20 + bottom, x - left:x + 20 + right].copy()}
    name = next(n for n in TRUTH["buff"] if "2560" in n and "sharp" in TRUTH["buff"][n]["rows"])
    rx, ry, w, h = TRUTH["buff"][name]["region"]
    for taken in ({"sharp": 1.25}, {}):
        engine = BuffEngine(templates, list(templates), anchor_id="premium_battle", favorites=True, appear_frames=1, taken=taken)
        for i in range(30):
            result = engine.tick(large, i * 0.05)
        assert {e.buff_id for e in result.entries} == {"premium_battle", "sharp", "magic_attack"} and engine.known_scale == 1.25
        small = load(name)[ry:ry + h, rx:rx + w]
        for i in range(60):
            result = engine.tick(small, 2 + i * 0.05)
        assert "sharp" in {e.buff_id for e in result.entries} and engine.known_scale == 1.0


def test_wrong_size_note_does_not_hide_the_icon():
    """등록 직전에 인터페이스를 바꿔 크기가 잘못 적혀도 다른 크기를 돌아가며 보고 찾는다."""
    mine = {bid: cuts["20×20"] for bid, cuts in taken_at("debuff", 1.0).items()}
    name = next(n for n in TRUTH["debuff"] if "125" not in n and set(mine) <= set(TRUTH["debuff"][n]["applied"]))
    read, screen = reading("debuff", mine, 1.0, dict.fromkeys(mine, 1.5))
    for tick in range(10):
        got = names_of(read.read(screen(area("debuff", name)), tick * 0.5))
    assert set(mine) <= set(got)


def test_size_is_noted_in_our_copy_only(tmp_path):
    source, picture = tmp_path / "cut.png", np.arange(20 * 20 * 3, dtype=np.uint8).reshape(20, 20, 3)
    image_io.imwrite(source, picture)
    before = source.read_bytes()
    folder = tmp_path / "icon"
    catalog.set_match_icon("a", source, icon_dir=folder, scale=1.25)
    catalog.set_match_icon("b", source, icon_dir=folder)
    assert source.read_bytes() == before and (folder / "b.png").read_bytes() == before
    assert np.array_equal(catalog.load_template(folder / "a.png"), picture)
    defs = [catalog.BuffDef(i, i, folder / f"{i}.png", None) for i in ("a", "b", "missing")]
    assert catalog.taken_scales(defs) == {"a": 1.25}
    catalog.set_match_icon("a", source, icon_dir=folder)  # 파일로 다시 고르면 예전 기록이 남지 않는다
    assert catalog.taken_scales(defs) == {}


def test_bundled_icons_have_no_size_note():
    assert not catalog.taken_scales(catalog.load_catalog(icon_dirs=(catalog.DEFAULT_ICON_DIR,)))
    assert not catalog.taken_scales(catalog.load_debuff_catalog(icon_dirs=(catalog.DEFAULT_DEBUFF_ICON_DIR,)))


@pytest.mark.parametrize("how", ["딱 맞음", "20×20", "12×12", "1px 밀림"])
def test_favorites_follow_the_same_rule(how):
    """125%에서 등록한 그림으로도 즐겨찾기 켜짐/꺼짐이 기본 아이콘과 같다."""
    mine = {bid: cuts[how] for bid, cuts in taken_at("buff", 1.25).items()}
    for name in [n for n in TRUTH["buff"] if "125" not in n][5::24]:
        x, y, w, h = TRUTH["buff"][name]["region"]
        region, seen = load(name)[y:y + h, x:x + w], []
        for templates in (bundled("buff"), {**bundled("buff"), **mine}):
            engine = BuffEngine(templates, list(templates), anchor_id="premium_battle", favorites=True, appear_frames=1)
            for i in range(20):
                result = engine.tick(region, i * 0.1)
            seen.append({e.buff_id for e in result.entries})
        assert seen[0] == seen[1], name


@pytest.mark.parametrize("kind", ["buff", "debuff"])
def test_registering_from_screen_notes_current_size(tmp_path, monkeypatch, kind):
    """화면에서 집은 그림에만 적는다. 등록 화면은 그대로다."""
    from PySide6.QtWidgets import QApplication

    from mabinogi_addon.ui import buff_tab, debuff_tab
    app = QApplication.instance() or QApplication([])  # noqa: F841
    saved = []
    monkeypatch.setattr(catalog, "set_match_icon", lambda *args, **kw: saved.append(kw.get("scale")))
    tab = buff_tab.BuffTab() if kind == "buff" else debuff_tab.DebuffTab()
    try:
        picture = tmp_path / "cut.png"
        image_io.imwrite(picture, np.zeros((20, 20, 3), np.uint8))
        target = next(bid for bid in tab._catalog if bid != "premium_battle")
        tab._on_match_captured(target, picture, True)
        tab.interface_scale = lambda: 1.25
        tab._on_match_captured(target, picture, True)
        assert saved == [None, 1.25]
    finally:
        tab.close()


@pytest.mark.parametrize("scale, name", [
    (1.25, "2026-11-03_나눔고딕_1080_행진곡59초빨강_밝은배경.png"),
    (1.25, "image02.png"),
    (1.25, "image03.png"),
    (1.25, "2026-11-03_나눔고딕_1080_시간없는목록.png"),
    (1.25, "2026-11-03_나눔고딕_1080_전장의서곡55초빨강.png"),
    (1.5, "image.png"),
    (1.5, "스크린샷 2026-10-12 000512.png"),
    (1.5, "스크린샷 2026-10-09 201512.png"),
    (1.5, "스크린샷 2026-10-12 200625.png"),
    (1.5, "스크린샷 2026-12-21 172651.png"),
    (1.5, "스크린샷 2026-10-16 234015.png"),
    (1.5, "스크린샷 2026-11-06 013739.png"),
])
def test_registered_but_absent_buff_never_turns_on_when_enlarged(scale, name):
    """QA 01-02: 등록만 하고 걸리지 않은 버프(개발용 아이콘 16개)가 큰 인터페이스에서 켜졌다. 걸린 것은 그대로 읽는다."""
    folder = Path(__file__).parents[1] / "devdata" / "buff" / "icon"
    mine = {p.stem.removesuffix("_enable"): catalog.load_template(p) for p in sorted(folder.glob("*.png"))}
    mine = {bid: icon for bid, icon in mine.items() if bid not in bundled("buff")}
    assert len(mine) >= 10
    templates = {**bundled("buff"), **mine}
    x, y, w, h = TRUTH["buff"][name]["region"]
    original = load(name)[y:y + h, x:x + w]
    real = set(TRUTH["buff"][name]["rows"])

    def watch(now, known):
        engine = BuffEngine(templates, list(templates), anchor_id="premium_battle", favorites=True)
        if known:
            engine._use_icon_size(round(16 * now))
        region = grown(original, now)
        for i in range(30):
            seen = {e.buff_id for e in engine.tick(region, i * 0.05).entries}
            assert not (seen & set(mine)) - real, (now, known, i)
        return seen & set(mine)

    usual = watch(1.0, True)
    assert usual <= watch(scale, True)  # 100%에서 읽은 것은 커져도 읽는다
    assert usual <= watch(scale, False)  # 앱을 켠 직후 — 크기를 스스로 찾는 동안에도 켜지지 않는다


def test_near_black_background_scores_stay_a_correlation():
    """거의 검은 칸에서 계산 오차로 1점을 넘는 점수(1.3)가 나와 없는 버프가 잡혔다."""
    name = "스크린샷 2026-12-21 172651.png"
    x, y, w, h = TRUTH["buff"][name]["region"]
    column = grown(load(name)[y:y + h, x:x + w], 1.5)[:, 6:30]
    icon = catalog.load_template(Path(__file__).parents[1] / "devdata" / "buff" / "icon" / "flame_of_resurrection.png")
    windows = np.stack([column[y:y + 24] for y in range(700, 1100)])
    for cell in (16, 18):
        whole, inner = _HandCut([[Cut(icon, cell)]], 24, 4, False)._places(windows)
        assert max(whole.max(), inner.max()) < 1.001, cell


PHOENIX = "스크린샷 2027-01-02 083330.png"  # 사용자 01-02: 목록은 y 418~756, 그 아래 게임 배경의 회색 바위(y=1172)를 피닉스로 읽었다
ON_LIST = {"sharp", "vivace", "manashield", "premium_battle", "mana_pierce", "speed"}


def developer_icons():
    folder = Path(__file__).parents[1] / "devdata" / "buff" / "icon"
    icons = {p.stem.removesuffix("_enable"): catalog.load_template(p) for p in sorted(folder.glob("*.png"))}
    return {bid: icon for bid, icon in icons.items() if bid not in bundled("buff") and bid != "penet"}  # penet은 melee_attack과 같은 그림


def turned_on(region, scale=1.0, ticks=30):
    templates = {**bundled("buff"), **developer_icons()}
    engine = BuffEngine(templates, list(templates), anchor_id="premium_battle", favorites=True)
    picture = grown(region, scale)
    return set().union(*({e.buff_id for e in engine.tick(picture, i * 0.05).entries} for i in range(ticks)))


@pytest.mark.parametrize("scale", SIZES)
def test_scenery_below_the_list_is_not_a_registered_buff(scale):
    """앱이 자동으로 잡는 영역(목록보다 훨씬 길다) 그대로."""
    image = load(PHOENIX)
    got = turned_on(image[161:161 + 1279, 12:12 + 304], scale)
    assert {"sharp", "vivace", "premium_battle"} <= got <= ON_LIST
    assert not turned_on(image[800:161 + 1279, 12:12 + 304], scale)  # 목록이 아예 안 보이는 화면


@pytest.mark.parametrize("name", ["스크린샷 2026-10-16 211352.png", "11image.png"])
def test_other_scenery_below_the_list(name):
    """목록 아래에 다른 화면의 게임 배경을 갈아 끼운다 — 마지막 줄에서 27px 아래 것도 줄 간격(24px)과 안 맞아 거른다."""
    region, scene = load(PHOENIX)[161:1361, 2:304].copy(), load(name)
    for x in np.linspace(scene.shape[1] * 0.3, scene.shape[1] * 0.6, 4).astype(int):
        top = int(scene.shape[0] * 0.15)
        height = min(len(region) - 599, int(scene.shape[0] * 0.72) - top)
        region[599:599 + height] = scene[top:top + height, x:x + region.shape[1]]
        assert turned_on(region, ticks=15) <= ON_LIST, x


def test_buffs_are_still_read_when_region_reaches_below_the_list():
    for name in [n for n in TRUTH["buff"] if "125" not in n][::24]:
        image, (x, y, w, h) = load(name), TRUTH["buff"][name]["region"]
        usual = turned_on(image[y:y + h, x:x + w], ticks=12)
        assert turned_on(image[y:len(image) - 200 if len(image) - 200 > y + h else y + h, x:x + w], ticks=12) == usual, name


def test_lit_buff_does_not_blink_while_the_anchor_is_missing():
    """기준 버프가 없으면 0.5초마다 다른 열도 읽어 본다 — 그때 지금 열의 기억이 지워져 켜진 버프가 3초 꺼졌다(QA 01-02)."""
    name = "스크린샷 2026-10-09 201512.png"
    image, (x, _, w, _) = load(name), TRUTH["buff"][name]["region"]
    templates = {**bundled("buff"), **developer_icons()}
    engine = BuffEngine(templates, list(templates), anchor_id="premium_battle", favorites=True)
    region = image[161:, x:x + w].copy()
    seen = [{e.buff_id for e in engine.tick(region, i * 0.05).entries} for i in range(200)]
    assert "magic_up" in seen[-1]
    lit = set()
    for i, now in enumerate(seen):
        assert lit <= now, (i, lit - now)
        lit |= now
