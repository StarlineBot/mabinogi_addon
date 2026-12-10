"""제작자 시험 칸 '모션 보기'(기획 12-09 — character/motion_catalog, Brain.preview, card_menu.TestPanel)."""
from __future__ import annotations

import os
import random

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mabinogi_addon import config
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import egg as eg
from mabinogi_addon.character import motion_catalog as mc
from mabinogi_addon.character import roster

STEP = 0.05


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", path)
    real_read, real_write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: real_write(data, path))
    return path


def _tab():
    from mabinogi_addon.ui import character_tab as ct
    tab = ct.CharacterTab()
    tab.set_creator(True)
    return tab


def _brain(folder: str, profile=None) -> br.Brain:
    b = br.Brain(br.Floor(0, 2000, 900), rng=random.Random(2), profile=profile or br.profile_for(folder))
    b.pos, b.state, b._goal = (1000.0, 900.0), "stand", "roam"
    return b


def _run(b: br.Brain, start: float, until: float) -> list[str]:
    states, t = [], start
    while t < until:
        t += STEP
        b.tick(t, False)
        if b.egg is not None:
            b.egg.tick(t, b)
        states.append(b.state)
    return states


PLAYABLE = [c for c in roster.ROSTER if c.has_pet and not c.coming_soon]


@pytest.mark.parametrize("character", PLAYABLE, ids=lambda c: roster.folder(c))
def test_every_listed_entry_plays_and_returns_to_standing(app, cfg, character):
    """각 캐릭터 기본 옷 목록의 모든 줄: 고르면 바로 시작(True), 끝나면 서 있기 쪽으로 돌아옴. 장 이름은 모두 그 캐릭터 그림."""
    from mabinogi_addon.ui import pet_window as pw
    tab = _tab()
    entries = tab.motion_keys(character)
    groups = [g for g, _k, _t in entries]
    assert groups == sorted(groups, key=mc.GROUPS.index) and entries     # 묶음 순서 그대로
    folder = roster.folder(character)
    profile = br.profile_for(folder)
    frames = pw.load_frames(folder, profile)
    for _group, key, text in entries:
        assert text
        if key.startswith("motion_"):
            continue   # 호감도 모션은 컨트롤러 preview_motion(아래 테스트)
        b = _brain(folder, profile)
        b.tick(0.0, False)
        assert b.preview(key, 0.0), key
        if b.state == "motion":
            assert all(n in frames for n, _d in b._motion_seq), key
        states = _run(b, 0.0, 40.0)
        assert "stand" in states, (key, states[-1])   # 끝나면 서 있기로(그 뒤는 평소대로 돌아다님)


def test_loops_play_three_times_and_chain_in_order():
    b = _brain("다래")
    profile = b.profile
    assert b.preview("pet", 0.0) and b.state == "motion" and b.preview_key == "pet"
    names = [n for n, _d in b._motion_seq]
    n_in, n_loop, n_out = (len(profile.anims[s][0]) for s in ("pet_in", "pet_loop", "pet_out"))
    assert profile.anims["pet_loop"][2] and sum(profile.anims["pet_loop"][1]) <= br.PREVIEW_LONG
    assert len(names) == n_in + br.PREVIEW_LOOPS * n_loop + n_out
    assert names[:n_in] == list(profile.anims["pet_in"][0]) and names[-n_out:] == list(profile.anims["pet_out"][0])


def test_walk_goes_a_few_steps_toward_the_wider_side_then_stands():
    b = _brain("다래")
    b.pos = (1500.0, 900.0)
    b.tick(0.0, False)
    assert b.preview("walk", 0.0) and b.state == "walk" and b.facing_left
    t = 0.0
    while b.state == "walk" and t < 10.0:
        t += STEP
        b.tick(t, False)
    assert b.state == "stand" and abs(b.pos[0] - (1500.0 - br.PREVIEW_WALK)) < 1.0 and t < 5.0


def test_fall_drops_from_air_and_lands_without_line():
    b = _brain("다래")
    b.tick(0.0, False)
    assert b.preview("fall", 0.0) and b.state == "fall" and b.pos[1] == 900.0 - br.PREVIEW_DROP
    said, t = [], 0.0
    while t < 5.0:
        t += STEP
        said += b.tick(t, False)
    assert b.pos[1] == 900.0 and ("say", "dropped") not in said and b.state in br.STANDING


def test_teleport_and_dragon_and_baby_dash_start_the_real_flow():
    s = _brain("Starline")
    s.tick(0.0, False)
    assert s.preview("teleport", 0.0) and s.state in br.TELEPORTING
    d = _brain("다래")
    assert not d.preview("teleport", 0.0) and not d.preview("fly", 0.0)   # 그 캐릭터에 없는 동작
    berta = _brain("베르타")
    berta.tick(0.0, False)
    assert berta.preview("fly", 0.0) and berta.state == "fly" and berta.pos[1] < 900.0
    baby = _brain("베르타", br.BERTA_HATCHED)
    baby.egg.kind, baby.egg.holds, baby.egg.can_dash = "baby", False, True
    baby.tick(0.0, False)
    baby.egg.tick(0.0, baby)
    assert baby.preview("babydash", 0.1)
    t = 0.1
    while t < 1.0 and baby.egg.dash is None:
        t += STEP
        baby.tick(t, False)
        baby.egg.tick(t, baby)
    assert baby.egg.dash == "out"


def test_drag_frames_hide_the_follower_egg_while_berta_holds_it():
    """끌기 장만 돌릴 때도 그림에 알이 있으면 따라다니는 알을 숨김(같은 알 두 개 안 보이게)."""
    b = _brain("베르타")
    b.tick(0.0, False)
    b.egg.tick(0.0, b)
    assert b.preview("drag", 0.0) and b.state == "motion"
    b.egg.tick(0.1, b)
    assert not b.egg.visible
    assert eg.HIDDEN and "drag" in eg.HIDDEN


def test_busy_states_refuse():
    b = _brain("다래")
    b._dragging = True
    assert not b.preview("stretch", 0.0)
    b._dragging = False
    b.state = "fall"
    assert not b.preview("stretch", 0.0)


def test_panel_signal_again_button_and_companion_gate(app, cfg):
    """사용자가 고를 때만 신호(activated), '다시'는 마지막 고른 것, 화면에 안 띄우면 꺼짐."""
    tab = _tab()
    dare = next(c for c in tab.cards if roster.folder(c.character) == "다래")
    sent = []
    tab.motion_requested.connect(sent.append)
    tab.companion_check = lambda key: True
    tab.menu_pressed(dare, "test")
    panel = tab.test_panel
    box = panel.motion_box
    keys = [box.itemData(i) for i in range(box.count())]
    assert box.isEnabled() and not panel.again_button.isEnabled()
    assert box.model().item(0).isEnabled() is False   # 안내 칸·묶음 제목은 고를 수 없음
    box.setCurrentIndex(keys.index("stretch"))         # 훑기만 — 신호 없음
    assert sent == []
    box.activated.emit(keys.index("stretch"))
    panel.again_button.click()
    assert sent == ["stretch", "stretch"]
    tab.companion_check = lambda key: False
    tab.menu_pressed(dare, "test")
    tab.menu_pressed(dare, "test") if not panel.isVisible() else None
    assert not panel.motion_box.isEnabled()


def test_outfit_change_refills_the_list(app, cfg):
    """다래 프릴 잠옷(영상판 한 벌)으로 갈아입으면 그 옷 그림 기준 목록으로 다시(시험 칸이 열려 있으면 바로)."""
    from mabinogi_addon.character import outfits
    tab = _tab()
    tab.resize(760, 680)
    tab.show()
    dare = next(c for c in tab.cards if roster.folder(c.character) == "다래")
    tab.companion_check = lambda key: True
    tab.menu_pressed(dare, "test")
    before = tab.test_panel.motion_box.count()
    frill = next(o for o in outfits.of("다래") if o.key == "frill_pajama")
    calls = []
    real = tab._open_test
    tab._open_test = lambda card, animate=True: (calls.append(card), real(card, animate))
    tab.wear(dare, frill.key)
    assert calls == [dare] and tab.test_panel.motion_box.count() > 1 and before > 1
