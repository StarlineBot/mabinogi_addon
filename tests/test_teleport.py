"""순간이동 '뿅'(기획 12-08 P2 — docs/characters/assets/공용/요청/P2_뿅/요청.md, 사용자 12-08 '알파로'):
Starline·레나가 돌아다니다 가끔 뿅 사라져 같은 바닥 무작위 자리에 뿅 나타남. 공중에 나타나면 Starline은 서 있는 그림 그대로
둥실 내려오고 레나는 떨어지기·착지(dropped 대사 없음), 나타날 때 teleport_air 한 줄."""
from __future__ import annotations

import json
import os
import random
from pathlib import Path

import cv2
import numpy as np
import pytest

from mabinogi_addon import image_io
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import lines as ln

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "src/mabinogi_addon/assets/effects/teleport"
CHARS = ROOT / "src/mabinogi_addon/assets/characters"
FLOOR_Y = 700.0


def _brain(profile, seed=1):
    b = br.Brain(br.Floor(0, 1600, FLOOR_Y), rng=random.Random(seed), profile=profile)
    b.pos = (800.0, FLOOR_Y)
    b.tick(0.0, False)
    b._target = None
    b._go("stand", 0.0)   # 첫 틱에 걷기 시작함 — 서 있는 데서 시작
    return b


def _run(b, t, until, step=0.05):
    events = []
    while t < until - 1e-9:
        t = round(t + step, 6)
        events += b.tick(t, False)
    return t, events


def _start(b, t, lift=0.0, x=300.0):
    """지금 순간이동 시작(도착 자리는 시험이 정함)."""
    b._start_teleport(t)
    b._tp_dest = (x, FLOOR_Y - lift)
    assert b.state == "tp_out"


def test_effect_frames_built_for_both_colours_with_alpha_and_clean_edges():
    meta = json.loads((FX / "meta.json").read_text(encoding="utf-8"))
    assert tuple(meta["frames"]) == br.TP_FRAMES and meta["swap"] == 24 and meta["fps"] == 12
    assert br.TP_FRAMES[0] == 8 and br.TP_FRAMES[-1] == 56 and abs(br.TP_SWAP_T - 8 / 12) < 1e-9
    for colour in ("gold", "red"):
        assert {p.stem for p in (FX / colour).glob("*.webp")} == {f"tp_{i}" for i in br.TP_FRAMES}
        brightest = image_io.imread(FX / colour / "tp_24.webp", cv2.IMREAD_UNCHANGED)
        assert brightest.shape[:2] == tuple(meta["size"][::-1]) and brightest.shape[2] == 4
        a = brightest[..., 3]
        cx, cy = (round(v) for v in meta["centre"])
        assert a[cy, cx] > 230                                   # 구름 속은 거의 불투명(알파 얹기 — 밝은 바탕에서도 보임)
        assert a[:, :2].max() < 40 and a[:, -2:].max() < 40 and a[-2:, :].max() < 40   # 끝은 흐려 창에서 잘리지 않음
        b, g, r = (float(np.median(brightest[..., c][a > 200])) for c in range(3))
        assert (r > g > b) if colour == "gold" else (r > b and r > g)   # 금빛·붉은빛으로 물듦


def test_flow_star_mark_is_gone():
    """원본 오른쪽 아래 Flow 별(x 576~623·y 1136~1183)은 효과에 안 남음 — 마지막 장(별가루 거의 다 사라짐)에 그 자리 빛 없음."""
    from scripts import build_teleport_effect as bt
    frames = bt.read_video()
    x0, y0, x1, y1 = bt.STAR
    assert frames[56][y0:y1, x0:x1].max() > 80                  # 원본엔 별이 있음
    assert bt.brightness(frames[56])[y0:y1, x0:x1].max() == 0   # 지운 뒤 없음


def test_only_starline_and_lena_teleport_and_sheet_outfits_do_not():
    assert br.STARLINE.teleport == ("gold", "fall") and br.LENA.teleport == ("red", "fall")
    others = [p for k, p in br.PROFILES.items() if k not in ("Starline", "레나")]
    assert all(p.teleport is None for p in others) and br.LENA_SHEET.teleport is None
    for state in br.TELEPORTING:
        assert br.STARLINE.anims[state] == br.STARLINE.anims["stand"]
        assert br.LENA.anims[state] == br.LENA.anims["stand"]


def test_ground_teleport_hides_at_brightest_frame_moves_then_shows():
    b = _brain(br.STARLINE)
    t = 1.0
    _start(b, t, lift=0.0, x=300.0)
    assert not b.teleport_hidden(t + 0.6) and b.teleport_hidden(t + 0.7)   # 24장(0.667초)에서 사라짐
    assert b.teleport_fx(t + 0.01)[0] == "tp_8" and b.teleport_fx(t + 0.7)[0] == "tp_24"
    t, events = _run(b, t, t + br.TP_LEN + 0.05)
    assert b.state == "tp_in" and b.pos == (300.0, FLOOR_Y) and b.teleport_hidden(t)
    t0 = b._t0
    t, more = _run(b, t, t0 + br.TP_SWAP_T + 0.05)
    assert not b.teleport_hidden(t) and b.state == "tp_in"         # 도착 24장에서 나타남
    t, more2 = _run(b, t, t0 + br.TP_LEN + 0.1)
    assert b.state == "stand" and not b.teleport_hidden(t)
    said = [e for e in events + more + more2 if e[0] == "say"]
    assert said == []                                                # 바닥에 나타나면 대사 없음


def test_starline_air_falls_with_fall_picture_and_says_once():
    """QA 12-15 반려(사용자 실측): Starline 공중 등장도 레나처럼 떨어지기 → 착지 → 서기(서 있는 그림으로 내려오지 않음)."""
    b = _brain(br.STARLINE)
    t = 1.0
    _start(b, t, lift=150.0)
    t, events = _run(b, t, t + br.TP_LEN + br.TP_SWAP_T + 0.05)
    assert b.state == "fall" and b._tp_fall and b.pos[1] < FLOOR_Y
    assert b.frame(t) == br.STARLINE.anims["fall"][0][0] and not b.frame(t).startswith("stand_")
    t, more = _run(b, t, t + 0.1)
    fx = b.teleport_fx(t)
    assert fx is not None and fx[2] < 0                              # 효과는 나타난 자리 그대로(떨어지는 발보다 위)
    seen, end = [b.state], t + 5.0
    while b.state != "stand" and t < end:
        t, ev = _run(b, t, t + 0.05)
        more += ev
        if seen[-1] != b.state:
            seen.append(b.state)
    assert seen == ["fall", "land", "stand"]                          # 떨어지기 → 착지 → 서기
    assert b.pos[1] == FLOOR_Y and not b._tp_fall
    said = [e for e in events + more if e[0] == "say"]
    assert said == [("say", "teleport_air")]                         # 착지 dropped 대사 없음


def test_lena_air_falls_and_lands_without_dropped_line():
    b = _brain(br.LENA)
    t = 1.0
    _start(b, t, lift=200.0)
    t, events = _run(b, t, t + br.TP_LEN + br.TP_SWAP_T + 0.05)
    assert b.state == "fall" and b._tp_fall
    t, more = _run(b, t, t + 2.0)
    said = [e for e in events + more if e[0] == "say"]
    assert said == [("say", "teleport_air")] and b.pos[1] == FLOOR_Y and not b._tp_fall
    # 그 뒤 손으로 떨어뜨리면 dropped 대사는 그대로
    b._go("fall", t)
    b.pos = (b.pos[0], FLOOR_Y - 100)
    t, again = _run(b, t, t + 1.0)
    assert ("say", "dropped") in again


def test_teleport_comes_when_due_only_while_roaming_and_quiet():
    b = _brain(br.STARLINE)
    assert br.TELEPORT_GAP == (180.0, 360.0) and 180.0 <= b._next_tp <= 360.0   # 3~6분에 한 번(사용자 12-08)
    b._next_walk = b._next_extra = b._next_idle = b._next_rare = 10_000.0
    b._next_tp = 5.0
    b._bubble_until = 6.0                                            # 말풍선이 떠 있으면 기다림
    _run(b, 0.0, 5.5)
    assert b.state == "stand"
    t, _ = _run(b, 5.5, 6.2)
    assert b.state == "tp_out" and b._next_tp >= t + br.TELEPORT_GAP[0] - 10.0
    g = _brain(br.STARLINE)                                          # 게임 중(구석 가기)엔 안 함
    g._next_walk = g._next_extra = g._next_idle = g._next_rare = 10_000.0
    g._next_tp = 3.0
    t = 0.0
    for _ in range(80):
        t += 0.05
        g.tick(t, True)
    assert g.state not in br.TELEPORTING
    assert not _brain(br.ARIA)._teleport_due(10_000.0)


def test_no_click_or_drag_while_teleporting():
    b = _brain(br.STARLINE)
    _start(b, 1.0, lift=0.0)
    b.press(1.1, 800, 600)
    assert b.move(1.2, 900, 500) == [] and not b._dragging
    assert b.release(1.3) == [] and b.state == "tp_out"


@pytest.fixture
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("folder,profile", [("Starline", br.STARLINE), ("레나", br.LENA)])
def test_window_fits_effect_and_draws_it_alone_while_hidden(app, folder, profile):
    from PySide6.QtGui import QImage

    from mabinogi_addon.ui import pet_window as pw
    frames = pw.load_frames(folder, profile)
    b = br.Brain(br.Floor(0, 1600, FLOOR_Y), rng=random.Random(1), profile=profile)
    b.pos = (800.0, FLOOR_Y)
    w = pw.PetWindow(b, frames, "#B48CE6")
    try:
        half, up = w._tp_box()
        assert w._ww >= 2 * half and w._wh >= up + w._foot        # 효과 전체가 창 안
        now = w._clock()
        b._start_teleport(now - 0.7)                               # 24장 — 캐릭터는 숨고 구름이 가장 큼
        image = w.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
        arr = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
        arr = arr[:, :image.width() * 4].reshape(image.height(), image.width(), 4)
        dpr = image.width() / w._ww
        stand_h = br.FIGURE_H * min(pw.SCALE_CAP, profile.scale)
        cy = round((w._wh - w._foot - br.TP_CLOUD_Y * stand_h) * dpr)
        pixel = arr[cy, image.width() // 2]
        assert pixel[3] > 200                                      # 구름 가운데가 그려짐
        r, g, bl = int(pixel[2]), int(pixel[1]), int(pixel[0])
        assert r >= g >= bl if profile.teleport[0] == "gold" else (r > g and r > bl)
        assert w._sprite.isEmpty()                                 # 사라진 동안은 누를 그림 없음
    finally:
        w.close()


@pytest.mark.parametrize("folder,profile", [("Starline", br.STARLINE), ("레나", br.LENA)])
def test_highest_air_arrival_effect_stays_inside_window_while_falling(app, folder, profile):
    """QA 12-08 반려: 공중 등장 뒤 창은 떨어지는·내려오는 발을 따라가고 효과는 나타난 자리에 남음 → 가장 높은 공중(TP_AIR 최대)
    에서도 효과가 남아 있는 모든 장에서 효과 그림이 창 안."""
    from mabinogi_addon.ui import pet_window as pw
    b = br.Brain(br.Floor(0, 1600, FLOOR_Y), rng=random.Random(1), profile=profile)
    b.pos = (800.0, FLOOR_Y)
    w = pw.PetWindow(b, pw.load_frames(folder, profile), "#B48CE6")
    try:
        meta, k = w._tp_meta(), w._tp_scale()
        cx, cy = meta["centre"]
        stand_h = br.FIGURE_H * min(pw.SCALE_CAP, profile.scale)
        lift = br.TP_AIR[1] * br.FIGURE_H * profile.scale
        b._go("stand", 0.0)
        _start(b, 0.0, lift=lift, x=900.0)
        t, seen, tops = 0.0, set(), []
        while t < 12.0:
            t = round(t + 1 / 60, 6)
            b.tick(t, False)
            fx = b.teleport_fx(t)
            if fx is None:
                if seen and b.state not in br.TELEPORTING:
                    break
                continue
            name, dx, dy = fx
            image = w._tp_image(name)
            ww, hh = image.width() / image.devicePixelRatio(), image.height() / image.devicePixelRatio()
            left = w._ww / 2 + dx - cx * k
            top = w._wh - w._foot + dy - br.TP_CLOUD_Y * stand_h - cy * k
            assert top >= -0.5 and left >= -0.5 and left + ww <= w._ww + 0.5 and top + hh <= w._wh + 0.5, (name, top, left)
            seen.add(name)
            tops.append(dy)
        assert seen and min(tops) < -lift * 0.3                     # 실제로 발이 효과보다 한참 내려간 장까지 봄(Starline은 천천히)
    finally:
        w.close()


def test_teleport_air_lines_are_in_both_line_sets():
    for folder in ("Starline", "레나"):
        data = ln.read(CHARS / folder / "lines.json")
        texts = [line.text for line in data.lines["teleport_air"]]
        assert len(texts) == 3 and all(0 < len(t) <= ln.MAX_CHARS for t in texts)
