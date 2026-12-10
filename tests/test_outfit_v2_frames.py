"""프레임표 v2 착장 펫 SD 묶음 배율(기획 11-26, docs/characters/새옷_전체프레임_한번에.md, scripts/build_outfit_frames).

시트로 만들던 착장(레나 연구실·다래 프릴·오프숄더·이안 길드·레나 빨간 원피스·아리아 가벼운 여름 드레스)은 모두 영상판이 됨(11-30~12-10) —
옷마다 장 검사는 각 캐릭터 영상 테스트(test_dare_video·test_lena_video·test_ian_video·test_aria_video)로. 여기엔 시트 빌드의 묶음 배율 계산만 남김.
"""
import numpy as np
import pytest


def test_one_scale_per_animation_group():
    """QA 11-26: 같은 동작 묶음 칸은 머리 배율이 하나(중앙값) — 걷기·모션·말하기 세트·앉기 각각."""
    from scripts.build_outfit_frames import group_of, group_scales
    assert [group_of(n) for n in ("walk_3", "motion_water_2", "talk_a_m1_0", "talk_base_0", "talk_happy_1", "sit_doze_0",
                                  "stand_1", "sleep_8")] == ["walk", "motion_water", "talk_a", "talk", "talk", "sit", "stand", "sleep"]
    img = np.zeros((2, 2, 4), np.uint8)
    pending = [("walk_0", img, 1.0, 0.98), ("walk_1", img, 1.1, 1.04), ("walk_2", img, 0.9, 1.00), ("pet_0", img, 1.0, 0.9)]
    got = {n: k for n, _i, k in group_scales(pending, True)}
    assert got == pytest.approx({"walk_0": 1.0, "walk_1": 1.1, "walk_2": 0.9, "pet_0": 0.9})   # 키 배율 × 묶음 머리 1.00
    motion = [("motion_water_0", img, 1.0, 0.98), ("motion_water_1", img, 1.0, 1.04)]
    assert [k for _n, _i, k in group_scales(motion, True)] == pytest.approx([0.98, 1.04])   # 모션은 칸마다(사용자 11-26)
    hat = {n: k for n, _i, k in group_scales(pending, "median")}
    assert hat["walk_0"] == pytest.approx(1.0 / 0.99)                                         # 전 칸 중앙값 0.99로 나눔
