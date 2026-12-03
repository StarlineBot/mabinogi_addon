"""잡을 때 위로 튀지 않음(사용자 11-30 '다래, 아리아는 잡으면 점프하듯 위로 튀어올라 — 조절 가능하면 조절').

끌기 영상은 들어 올려지는 장면이라 인물이 위로 올라감 → 끌기 장 anchors 세로값으로 상쇄(scripts/drag_steady).
잡는 동안(drag_in 한 번 + drag 반복) 머리끝이 서 있기 대비 화면 ±6px, 장끼리 이음도 6px 안, 놓는 순간(떨어지는 장)도 6px 안.
"""
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from mabinogi_addon.character import brain as br
from scripts.drag_steady import head_lift

CHARS = Path(__file__).resolve().parents[1] / "src/mabinogi_addon/assets/characters"
CASES = [("다래", br.DARE, ""), ("다래", br.DARE, "frill_pajama"), ("아리아", br.ARIA, ""), ("아리아", br.ARIA, "tshirt"), ("이안", br.IAN, ""), ("시엘", br.CIEL, "")]


def _folder(char, outfit):
    return CHARS / char / "outfits" / outfit if outfit else CHARS / char


@pytest.mark.parametrize("char,profile,outfit", CASES)
def test_drag_frames_stay_at_stand_height(char, profile, outfit):
    folder = _folder(char, outfit)
    anchors = {k: tuple(v) for k, v in json.loads((folder / "anchors.json").read_text(encoding="utf-8")).items()}
    k = br.FIGURE_H * profile.scale / json.loads((folder / "frames.json").read_text(encoding="utf-8"))["standH"]   # 저장 px → 화면 px
    seq = list(profile.anims["drag_in"][0]) + list(profile.anims["drag"][0])
    lifts = [head_lift(folder, anchors, n) * k for n in seq]
    assert max(abs(v) for v in lifts) <= 6, (char, outfit, [round(v) for v in lifts])
    loop = list(profile.anims["drag"][0])
    joins = list(zip(seq, seq[1:])) + [(loop[-1], loop[0])]   # 이웃 장·반복 끝→처음
    worst = max(abs(head_lift(folder, anchors, a) - head_lift(folder, anchors, b)) * k for a, b in joins)
    assert worst <= 6, (char, outfit, worst)


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("front", [False, True], ids=["게임 밖", "게임 중"])
@pytest.mark.parametrize("char,profile,outfit", CASES)
def test_release_keeps_head_in_place(app, char, profile, outfit, front):
    """놓아 떨어질 때 떨어지는 장(공중 자세라 높이 그려짐)이 위로 튀지 않게 펫 자리를 내림 — 머리끝 차 6px 안."""
    from mabinogi_addon.ui import pet_window as pw

    clock = [10.0]
    b = br.Brain(br.Floor(0, 1600, 900), profile=profile)
    b.pos = (500.0, 900.0)
    w = pw.PetWindow(b, pw.load_frames(char, profile, outfit), "#888888", clock=lambda: clock[0])
    try:
        b.tick(clock[0], front)   # 게임 중에도 공중에서 놓으면 떨어짐(사용자 11-30)
        b.press(clock[0], 500, 820)
        for i in range(40):   # 위로 끌어 올리며 4초(들어 올림 한 번 + 반복)
            clock[0] += 0.1
            b.move(clock[0], 500, 820 - 3 * i)
            b.tick(clock[0], front)
        w._place()
        before = w._head_y(b.frame(clock[0])) + b.pos[1]
        w._keep_head_on_release()
        b.release(clock[0])
        assert b.state == "fall"
        after = w._head_y(b.frame(clock[0])) + b.pos[1]
        assert abs(after - before) <= 6, (char, outfit, before, after)
    finally:
        w.close()
