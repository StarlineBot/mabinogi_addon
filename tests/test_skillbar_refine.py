"""단축바 자리 미세 조정 회귀(사용자 11-29 문의 d2e7f264 '단축바 아래 하단이 비어져 있음 왼쪽으로 치우친것처럼').

문의의 자동 찾기 자리 skillbar (5,15), 같은 사용자 화면의 실제 단축바 (2,12). 화살표에서 구한 자리가 몇 px 어긋나도
팽창한 가장자리 격자 점수는 엄격 기준을 넘어(213927: (5,15) 평균 0.86) 그대로 쓰였다 → 칸 바깥 어두운 1px 틈으로 맞춘다.
"""

from pathlib import Path

import cv2
import numpy as np
import pytest

from mabinogi_addon import autofind_v2 as v2
from mabinogi_addon import image_io
from mabinogi_addon.detect import skillbar_anchor as sa
from mabinogi_addon.detect.skillbar_anchor import compose, locate_skillbar
from mabinogi_addon.ui.skillbar_mirror import group_defs, slice_group_np

DATA = Path(__file__).parent / "data"
USER = ("mabinogi_2026_10_30_213927.png", "2026-11-03_나눔고딕_2560_234053.png")
TRUE = (2, 12, 1168, 89)


def _img(name):
    return image_io.imread(DATA / name, cv2.IMREAD_COLOR)


def test_shifted_spot_still_passes_old_strict_grid_check():
    """원인 재현: 3px 어긋난 (5,15)도 예전 엄격 기준을 넘는다(그래서 화살표 자리 그대로 쓰였다)."""
    assert sa._grid_ok(sa._grid_score(_img(USER[0]), (5, 15, 1168, 89)), strict=True)


@pytest.mark.parametrize("name", USER)
@pytest.mark.parametrize("start", [(5, 15), (-1, 9), (8, 18), (2, 12), (4, 10)])
def test_arrow_spot_off_by_few_px_is_moved_to_real_grid(name, start):
    frame = _img(name)
    item = {"anchor": (start[0] + 1182, start[1] + 12, 30, 20), "scale": 1.0}   # 화살표 → 격자 왼쪽 위가 start
    valid = sa._verify(frame, [item])
    assert [box for _, box in valid] == [TRUE]


@pytest.mark.parametrize("name", USER)
def test_saved_spot_5_15_is_corrected_on_next_start_and_mirror_matches(name):
    """저장 자리 (5,15)로 처음 찾기 → 쓰는 자리 (2,12), 미러 칸 그림이 (2,12) 기준과 같다."""
    frame = _img(name)
    out = v2.run_initial(frame, {"skillbar": locate_skillbar}, last={"skillbar": (5, 15, 1168, 89)}, sleep=lambda s: None)
    assert out.status["skillbar"] == v2.FOUND
    assert out.boxes["skillbar"] == TRUE
    group = next(iter(group_defs()))
    used = slice_group_np(compose(frame, out.boxes["skillbar"]), group, [True] * 4)
    want = slice_group_np(compose(frame, TRUE), group, [True] * 4)
    assert all(np.array_equal(a, b) for a, b in zip(used, want))


def test_bar_at_screen_left_edge_can_be_chosen():
    """화면 왼쪽 끝(x 0)에 붙은 단축바 — 바깥 틈 줄이 화면 밖이어도 x 0을 고를 수 있다."""
    frame = _img("스크린샷 2026-10-16 211343.png")
    box, _ = sa._refine(frame, (3, 10, 1168, 89), sa._grid_score(frame, (3, 10, 1168, 89)))
    assert box == (0, 10, 1168, 89)


def test_refine_is_cheap():
    import time
    frame = _img(USER[0])
    scores = sa._grid_score(frame, (5, 15, 1168, 89))
    t0 = time.perf_counter()
    sa._refine(frame, (5, 15, 1168, 89), scores)
    assert time.perf_counter() - t0 < 0.2
