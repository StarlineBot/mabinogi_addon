"""베르타 ♥300 새끼 용 빠르게 날기(기획 12-08 N4 — 새캐릭터_SD.md, scripts/build_berta_video DASH_CLIP, character/egg.py)."""
from __future__ import annotations

import os
import random
from itertools import pairwise

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mabinogi_addon import paths
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import egg as eg

HDIR = paths.resource_dir() / "characters" / "베르타" / "stages" / "300"
H = br.BERTA_HATCHED
STEP = 0.02


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _brain(x: float = 1000.0) -> br.Brain:
    b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(3), profile=H)
    b.pos, b.state = (x, 900.0), "stand"
    egg = b.egg
    egg.kind, egg.holds, egg.can_dash = "baby", False, True
    egg.x = x + 70
    egg._next_dash = 1.0   # 바로 날게
    egg._next_wander = 10 ** 6
    return b


def _fly(b: br.Brain, t: float = 0.0, until: float = 20.0, on_tick=None) -> tuple[float, list]:
    """새끼 용만 틱 — (시각, 단계, x, 보임, 장, 왼쪽 봄) 기록. 날기가 끝나 N3로 돌아오면 멈춤."""
    seen, started = [], False
    while t < until:
        t += STEP
        if on_tick is not None:
            on_tick(t, b)
        b.egg.tick(t, b)
        e = b.egg
        seen.append((t, e.dash, e.x, e.visible, e.frame(t), e.facing_left))
        started = started or e.dash is not None
        if started and e.dash is None:
            break
    return t, seen


def test_dash_frames_are_horizontal_and_head_matches_n3():
    import cv2
    import numpy as np

    from mabinogi_addon.image_io import imread
    from scripts import build_berta_video as bv
    on_disk = {p.stem for p in HDIR.glob("babydash_*.webp")}
    assert on_disk == set(eg.DASH) and len(eg.DASH) == 48
    for i in (0, 24, 48, 94):
        dash = imread(HDIR / f"babydash_{i}.webp", cv2.IMREAD_UNCHANGED)
        baby = imread(HDIR / f"baby_{i}.webp", cv2.IMREAD_UNCHANGED)
        assert dash.shape[1] > dash.shape[0]                                     # 몸을 가로로 뻗음
        assert abs(dash.shape[0] / baby.shape[0] - 1) < 0.25                     # 그림 키 ≈ N3(작게 그려진 영상을 키움)
    f3 = [bv.key(f) for f in bv.read_video(bv.BABY_CLIP[0])]                  # 머리 크기: 두 영상 눈 넓이 비 = 저장 키 비
    f4 = [bv.key(f) for f in bv.read_video(bv.DASH_CLIP[0])]
    eye = np.nanmedian([bv.eye_area(f3[i]) for i in bv.EVEN]) / np.nanmedian([bv.eye_area(f4[i]) for i in bv.EVEN])
    tall3 = np.median([bv.bbox(f3[i])[3] - bv.bbox(f3[i])[1] for i in bv.EVEN])
    b3 = bv.union([f3[i] for i in bv.EVEN])
    b4 = bv.union([f4[i] for i in bv.EVEN])
    s3 = imread(HDIR / "baby_0.webp", cv2.IMREAD_UNCHANGED).shape[0] / (b3[3] - b3[1])
    s4 = imread(HDIR / "babydash_0.webp", cv2.IMREAD_UNCHANGED).shape[0] / (b4[3] - b4[1])
    assert s3 == pytest.approx(bv.EGG_H * bv.K / tall3, rel=0.02)
    assert s4 / s3 == pytest.approx(eye ** 0.5, rel=0.02)


def test_dash_flies_away_from_centre_wraps_from_berta_side_and_returns_home():
    b = _brain(1000.0)                   # 모니터(0~3000) 가운데 왼쪽 → 오른쪽으로
    home = b.egg.x
    _t, seen = _fly(b)
    phases = [s[1] for s in seen]
    assert "out" in phases and "away" in phases and "in" in phases and phases[-1] is None
    out = [s for s in seen if s[1] == "out"]
    assert all(s[4] in eg.DASH and s[3] and not s[5] for s in out)            # N4 장, 오른쪽 봄(뒤집지 않음)
    assert all(b2[2] > a[2] for a, b2 in pairwise(out))                    # 한 방향
    away = [s for s in seen if s[1] == "away"]
    assert all(not s[3] for s in away) and min(s[2] for s in away) >= 3000 + eg.DASH_MARGIN - 1
    gone = away[-1][0] - away[0][0]
    assert eg.DASH_AWAY[0] - 0.05 <= gone <= eg.DASH_AWAY[1] + 0.05            # 잠깐(1~2초) 안 보임
    back = [s for s in seen if s[1] == "in"]
    assert back[0][2] < 0 and all(s[4] in eg.DASH and not s[5] for s in back)  # 베르타 쪽(왼쪽) 끝 밖에서 같은 방향으로
    assert seen[-1][2] == pytest.approx(home) and seen[-1][4] in eg.BABY       # 원래 자리에서 N3로
    v_out = (out[-1][2] - out[0][2]) / (out[-1][0] - out[0][0])
    v_in = (back[-1][2] - back[0][2]) / (back[-1][0] - back[0][0])
    assert v_in > v_out > 0                                                    # 돌아오는 길이 더 빠름
    assert eg.DASH_GAP[0] <= b.egg._next_dash - seen[-1][0] <= eg.DASH_GAP[1]  # 다음은 3~6분 뒤


def test_dash_goes_left_when_berta_is_right_of_centre():
    b = _brain(2200.0)
    home = b.egg.x
    _t, seen = _fly(b)
    out = [s for s in seen if s[1] == "out"]
    assert out and all(s[5] for s in out) and out[-1][2] < out[0][2]           # 왼쪽 봄(창이 좌우 뒤집기)
    back = [s for s in seen if s[1] == "in"]
    assert back[0][2] > 3000 and all(s[5] for s in back)                       # 오른쪽 끝에서 왼쪽으로 들어옴
    assert seen[-1][2] == pytest.approx(home)


def test_return_spot_follows_berta_who_moved_meanwhile():
    b = _brain(1000.0)
    offset = b.egg.x - b.pos[0]

    def move(_t, brain):
        if brain.egg.dash == "away":
            brain.pos = (1400.0, 900.0)
    _t, seen = _fly(b, on_tick=move)
    assert seen[-1][2] == pytest.approx(1400.0 + offset)


@pytest.mark.parametrize("state", ["walk", "drag", "fly_loop", "poof", *H.sitting, "eggpet"])
def test_no_dash_while_walking_dragged_transforming_or_sitting(state):
    b = _brain(1000.0)
    b.state = state
    t = 0.0
    for _ in range(200):
        t += STEP
        b.egg.tick(t, b)
        assert b.egg.dash is None
    b.state = "stand"
    b.egg._target = None
    b.egg.tick(t + STEP, b)
    assert b.egg.dash == "out"                                                # 서면 시작


def test_no_dash_without_frames_or_before_hatch():
    b = _brain()
    b.egg.can_dash = False
    _t, seen = _fly(b, until=5.0)
    assert all(s[1] is None for s in seen)
    b2 = _brain()
    b2.egg.kind = "egg"
    t = 0.0
    for _ in range(100):
        t += STEP
        b2.egg.tick(t, b2)
    assert b2.egg.dash is None


def test_window_enables_dash_and_draws_it_outside_in_follower(app):
    from mabinogi_addon.ui import pet_window as pw
    b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(1), profile=H)
    b.pos = (1000.0, 900.0)
    w = pw.PetWindow(b, pw.load_frames("베르타", H, stage=300), "#6B7A2E")
    try:
        egg = b.egg
        assert egg.kind == "baby" and egg.can_dash and set(eg.DASH) <= set(w.frames)
        egg.dash, egg._dash_dir, egg.x = "out", 1, b.pos[0] + 1200   # 펫 창 밖 — 작은 창이 N4 장을 그림
        now = w._clock()
        assert egg.frame(now) in eg.DASH and not w.egg_inside(now)
        w._sync_follower(now)
        assert w._follower.isVisible()
        rect = w.egg_rect(now)
        assert rect.width() > rect.height() and abs(rect.height() - w._rect("baby_0").height()) / rect.height() < 0.25
        egg.visible = False                                           # 화면 밖(away) — 작은 창 숨김
        w._sync_follower(now)
        assert not w._follower.isVisible()
    finally:
        w.close()


@pytest.mark.parametrize("x", [1400.0, 500.0])
def test_follower_never_draws_beyond_this_monitor(app, x):
    """QA 12-08 반려: 바닥(펫이 있는 모니터) 가로 범위 밖에 작은 창이 놓여 옆 모니터에 그려졌다 툭 사라짐 → 범위 안으로 잘라 그림,
    화면 끝에 걸친 틱은 끝 열까지 그림이 있음(잘리며 나가고 들어옴)."""
    import numpy as np
    from PySide6.QtGui import QImage

    from mabinogi_addon.ui import pet_window as pw
    b = br.Brain(br.Floor(0, 1920, 1040), rng=random.Random(1), profile=H)
    b.pos, b.state = (x, 1040.0), "stand"
    w = pw.PetWindow(b, pw.load_frames("베르타", H, stage=300), "#6B7A2E")
    try:
        w._place()
        egg = b.egg
        assert egg.can_dash
        egg.x, egg._next_dash, egg._next_wander = x + 70, 1.0, 10 ** 6
        t, started, shown, edges = 0.0, False, 0, set()
        while t < 20.0:
            t += 1 / 60
            egg.tick(t, b)
            w._sync_follower(t)
            started = started or egg.dash is not None
            f = w._follower
            if f is not None and f.isVisible():
                g = f.geometry()
                assert g.left() >= 0 and g.right() + 1 <= 1920, (egg.dash, g)
                shown += 1
                at = "R" if g.right() + 1 == 1920 else "L" if g.left() == 0 else None
                if at and egg.dash in ("out", "in"):
                    image = f.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
                    arr = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
                    col = arr[:, (image.width() - 1) * 4 + 3] if at == "R" else arr[:, 3]
                    if col.max() > 0:
                        edges.add(at)
            if started and egg.dash is None:
                break
        assert shown and edges == {"L", "R"}          # 나가는 쪽·들어오는 쪽 화면 끝에서 잘린 그림
    finally:
        w.close()


@pytest.mark.parametrize("outfit", ["", "knit", "gold_gown"])
def test_card_only_outfit_keeps_hatched_baby(app, outfit):
    """QA 12-09: ♥300에서 1차·2차 옷(카드만 — SD 없음)을 고르면 새끼 용이 알로 돌아가던 것 — 몸은 기본 그림이니 알 단계 세트 그대로."""
    from mabinogi_addon.ui import pet_window as pw
    assert pw.staged("베르타", outfit)
    frames = pw.load_frames("베르타", H, outfit=outfit, stage=300)
    assert frames.extra.get("stageSet") == "300" and "baby_0" in frames
    b = br.Brain(br.Floor(0, 3000, 900), rng=random.Random(1), profile=H)
    b.pos = (1000.0, 900.0)
    w = pw.PetWindow(b, frames, "#6B7A2E")
    try:
        assert b.egg.kind == "baby" and b.egg.can_dash
    finally:
        w.close()
    below = pw.load_frames("베르타", br.BERTA, outfit=outfit, stage=299)   # 부화 전 구간은 옷을 입어도 알
    assert below.extra.get("stageSet") != "300" and "baby_0" not in below


def test_stage_sets_off_only_for_outfits_with_their_own_sd(monkeypatch, tmp_path):
    """옷 폴더에 SD 장이 있을 때만 세트를 끔 — 지금 베르타 옷은 둘 다 카드뿐, 세트 없는 캐릭터는 늘 끔."""
    from mabinogi_addon.ui import pet_window as pw
    assert not pw.staged("다래", "") and not pw.staged("다래", "frill_pajama")
    assert pw.staged("베르타", "knit") and pw.staged("베르타", "nope")   # 카드뿐·없는 옷 = 기본 그림
    (tmp_path / "card.png").write_bytes(b"")
    monkeypatch.setattr(pw, "_outfit_dir", lambda folder, outfit: tmp_path)
    assert pw.staged("베르타", "sd")
    (tmp_path / "stand_0.webp").write_bytes(b"")
    assert not pw.staged("베르타", "sd")


@pytest.mark.parametrize(("outfit", "shown", "rebuilt"), [("knit", "300", False), ("knit", "", True), ("", "300", False)])
def test_stage_change_compares_with_same_rule(monkeypatch, outfit, shown, rebuilt):
    """character_controller._egg_stage_changed도 load_frames와 같은 조건 — 카드만 있는 옷이면 세트 이름 그대로 비교(창 다시 만들기 맞게)."""
    from types import SimpleNamespace

    from mabinogi_addon import config
    from mabinogi_addon.character import roster
    from mabinogi_addon.ui import character_controller as cc
    monkeypatch.setattr(config, "load_outfit", lambda key, *a, **k: outfit)
    calls = []
    window = SimpleNamespace(brain=SimpleNamespace(egg=object()), frames=SimpleNamespace(extra={"stageSet": shown}))
    me = SimpleNamespace(window=window, character=roster.BERTA, _window_for="x", _current_stage=lambda: 300,
                         sync_window=lambda: calls.append("sync"), _apply_egg_stage=lambda w: calls.append("apply"))
    cc.CharacterController._egg_stage_changed(me)
    assert calls == (["sync"] if rebuilt else ["apply"])


def test_dash_is_one_and_a_half_times_faster():
    """사용자 12-11 '날아가는 모션이 느림' → 1.5배: 나감 975·들어옴 1425 논리 px/초, 날갯짓 재생 2.25배(같은 비율).
    간격(3~6분)·화면 밖 시간·여유 폭은 그대로."""
    assert (eg.DASH_OUT, eg.DASH_IN, eg.DASH_RATE) == (975.0, 1425.0, 2.25)
    assert eg.DASH_GAP == (180.0, 360.0) and eg.DASH_AWAY == (1.0, 2.0) and eg.DASH_MARGIN == 160.0
