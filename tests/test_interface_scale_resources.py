"""투아림·도르카 — 100%가 아닌 게임 인터페이스 크기(12-28 테스터 제보). 찾기와 읽기."""
import cv2
import numpy as np
import pytest

from mabinogi_addon import image_io
from mabinogi_addon.detect import autofind_anchors, dorcha_anchor, resource_pair, tuarim_anchor, tuarim_large
from mabinogi_addon.detect.dorcha_reader import read_dorcha
from mabinogi_addon.detect.tuarim_reader import read_observation, read_percent

# (화면, 도르카 자리·값, 투아림 자리·값) — 100%에서 읽은 값
CASES = [
    ('2026-10-11_111640.png', (1333, 36, 28, 23), 0, (1359, 64, 42, 16), 100),
    ('2026-10-30_windowed_wireweb_1.png', (1358, 88, 28, 23), 10, (1384, 116, 42, 16), 31),
    ('2026-10-30_windowed_wireweb_2.png', (1358, 88, 28, 23), 7, (1384, 116, 42, 16), 66),
    ('image55.png', (1342, 53, 28, 23), 15, (1368, 81, 42, 16), 9),
    ('mabinogi_2026_07_24_230523.png', (579, 128, 28, 23), 8, (605, 156, 42, 16), 7),
    ('mabinogi_2026_10_30_213927.png', (1342, 57, 28, 23), 14, (1368, 85, 42, 16), 0),
    ('mabinogi_2026_10_30_213942.png', (1342, 57, 28, 23), 13, (1368, 85, 42, 16), 3),
    ('mabinogi_2026_10_30_214016.png', (1342, 57, 28, 23), 11, (1368, 85, 42, 16), 8),
]
SCALES = (1.1, 1.25, 1.5)
INTERPOLATIONS = (cv2.INTER_LINEAR, cv2.INTER_CUBIC)


def _shot(name):
    return image_io.imread(f"tests/data/{name}", cv2.IMREAD_COLOR)


def _around(frame, box, scale, interpolation, margin=30):
    x, y, w, h = box
    piece = cv2.resize(frame[y - margin:y + h + margin, x - margin:x + w + margin], None, fx=scale, fy=scale,
                       interpolation=interpolation)
    left = top = round(margin * scale)
    return piece[top:top + round(h * scale), left:left + round(w * scale)]


@pytest.mark.parametrize("scale", (1.0, *SCALES, 1.2, 2.0))
@pytest.mark.parametrize("case", CASES, ids=lambda c: f"d{c[2]}-t{c[4]}")
def test_values(case, scale):
    name, dorcha, count, tuarim, percent = case
    frame = _shot(name)
    for interpolation in INTERPOLATIONS:
        assert read_dorcha(_around(frame, dorcha, scale, interpolation)) == count
        crop = _around(frame, tuarim, scale, interpolation)
        seen = read_observation(crop)
        # 120%는 획이 뭉개져 가끔 보류한다(73장 중 5%) — 틀린 값은 어느 크기에서도 없어야 한다
        assert seen == percent or (scale == 1.2 and seen is None)
        assert read_percent(crop) == (seen if seen is not None and seen < 100 else None)


@pytest.mark.parametrize("scale", (1.0, *SCALES))
@pytest.mark.parametrize("case", CASES[:2], ids=("a", "b"))
def test_places(case, scale):
    name, dorcha, count, tuarim, percent = case
    x0, y0 = max(0, dorcha[0] - 150), max(0, dorcha[1] - 60)
    piece = _shot(name)[y0:y0 + 230, x0:x0 + 380]
    frame = cv2.resize(piece, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    trace = {}
    assert resource_pair.locate_resources(frame, resource_pair.assets(), trace) is not None, trace.get("rejection")
    for key, box in (("dorcha", dorcha), ("tuarim", tuarim)):
        x, y, w, h = trace["regions"][key]
        want = [(box[0] - x0) * scale, (box[1] - y0) * scale, box[2] * scale, box[3] * scale]
        assert all(abs(a - b) <= 3.1 for a, b in zip((x, y, w, h), want)), (key, (x, y, w, h), want)
        read = read_dorcha if key == "dorcha" else read_observation
        assert read(frame[y:y + h, x:x + w]) == (count if key == "dorcha" else percent)


def test_known_interface_size_limits_the_extra_search():
    """단축바로 100%임을 알면 다른 크기를 더 찾지 않는다(화면에 없는 동안 1분마다 찾는 비용)."""
    assert autofind_anchors.other_scales({}) == autofind_anchors.OTHER_SCALES
    assert autofind_anchors.other_scales({"interface_scale": 1.0}) == ()
    assert autofind_anchors.other_scales({"interface_scale": 98 / 89}) == (1.1,)
    empty = np.full((300, 400, 3), 60, np.uint8)
    for locate in (tuarim_anchor.locate_tuarim, dorcha_anchor.locate_dorcha):
        trace = {"interface_scale": 1.0}
        assert locate(empty, diagnostics=trace) is None and "other_scales" not in trace
        trace = {}
        assert locate(empty, diagnostics=trace) is None and "other_scales" in trace


def test_unreadable_boxes_stay_empty():
    rng = np.random.default_rng(3)
    for scale in (1.1, 1.25, 1.5):
        for shape in ((23, 28), (16, 42)):
            size = (round(shape[0] * scale), round(shape[1] * scale), 3)
            for image in (np.zeros(size, np.uint8), np.full(size, 255, np.uint8), rng.integers(0, 255, size, np.uint8)):
                assert read_dorcha(image) is None and read_observation(image) is None


def test_size_of_the_tuarim_box():
    assert tuarim_large.scale_of(42, 16) is None  # 100%는 예전 판독 그대로
    assert tuarim_large.scale_of(52, 20) == pytest.approx(1.25, abs=0.03)
