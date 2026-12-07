"""비요른 영상판 빌드 준비(기획 12-07 — B1 서 있기·B3 걷기 통과, 앱 노출은 나머지 동작이 온 뒤).
빌드 결과는 앱 폴더에 넣지 않으므로(노출 전 — exe 변화 없음) 영상에서 임시 폴더로 빌드해 봄."""
from __future__ import annotations

import json

import numpy as np
import pytest

from mabinogi_addon.character import roster


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from scripts import build_bjorn_video as bj
    out = tmp_path_factory.mktemp("bjorn")
    meta = bj.build(out)
    return bj, out, meta


def _image(path):
    import cv2

    from mabinogi_addon.image_io import imread
    return imread(path, cv2.IMREAD_UNCHANGED)


def test_stand_and_walk_frames_and_anchors(built):
    _bj, out, meta = built
    anchors = json.loads((out / "anchors.json").read_text(encoding="utf-8"))
    for prefix in ("stand", "walk"):
        names = {p.stem for p in out.glob(f"{prefix}_*.webp")}
        assert names == {f"{prefix}_{i}" for i in range(0, 96, 2)}, prefix
        assert names <= set(anchors)
    assert {p.stem.rsplit("_", 1)[0] for p in out.glob("*.webp")} == {"stand", "walk"}
    assert meta["frameStep"] == 2 and meta == json.loads((out / "frames.json").read_text(encoding="utf-8"))


def test_loops_join_within_limit(built):
    """서 있기·걷기 반복 이음(94 → 0)이 이웃 짝수 장 차 중앙값의 JOIN_LIMIT배 안(베르타와 같은 기준 — 넘으면 빌드가 멈춤)."""
    bj, _out, meta = built
    for prefix in ("stand", "walk"):
        join, near = meta["loopJoin"][prefix]
        assert 0 < join <= bj.JOIN_LIMIT * near, prefix


def test_stand_height_is_about_580_and_feet_on_floor(built):
    """서 있기 키 약 580 저장 px(새캐릭터_SD.md 사용자 12-04), 놓는 자리대로 그리면 서 있기 발은 바닥 줄(±3px),
    걷기 발은 바닥에서 위로 뜨지 않고 아래로도 몇 px 안(영상 발 1094~1102)."""
    _bj, out, _meta = built
    anchors = json.loads((out / "anchors.json").read_text(encoding="utf-8"))

    def bottom_and_top(name):   # 발 기준(아래가 +): 그림 맨 아래 줄·맨 위 줄
        image = _image(out / f"{name}.webp")
        rows = np.flatnonzero((image[..., 3] > 128).sum(1) >= 3)
        h, ay = image.shape[0], anchors[name][1]
        return rows[-1] - h + ay, rows[0] - h + ay

    stand = [bottom_and_top(f"stand_{i}") for i in range(0, 96, 2)]
    assert all(abs(b) <= 3 for b, _t in stand), stand
    assert 570 <= -stand[0][1] <= 590
    walk = [bottom_and_top(f"walk_{i}")[0] for i in range(0, 96, 2)]
    assert min(walk) >= -4 and max(walk) <= 8, walk


def test_walk_speed_matches_stride(built):
    """디딘 발이 원본 장마다 약 16 영상 px 뒤로(두 걸음 약 31장) → 0.1초에 약 25 저장 px(Starline 19.2·베르타 10.2와 같은 잼)."""
    bj, _out, meta = built
    assert 22 <= meta["walk01"] <= 28
    assert meta["walk01"] == pytest.approx(round(16.5 * 2.4 * bj.K, 1), abs=2)


def test_not_exposed_yet():
    """노출 전: 캐릭터 목록·앱 그림 폴더에 없음(기획 12-07 — 나머지 동작이 온 뒤)."""
    from scripts import build_bjorn_video as bj
    assert all(c.name != "비요른" for c in (*roster.ROSTER, *roster.DEV_ONLY))
    assert not (bj.OUT / "frames.json").exists()
