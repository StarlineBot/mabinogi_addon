"""보스바 두 줄 구간(고목의 페타크 위·고대의 의지 아래) % 튐 — QA d52528a, 수집 gomok_petak_hp019_158.zip.

① 노란 바탕 '55.00 %'·보라 바탕 '100.00 %' 판독. ② 위 줄이 보스바면 위 줄 % 판독이 실패해도 아래 줄(다른 바) 값으로 내려가지 않음.
③ 두 줄 구간에선 바가 등록 영역보다 5px 아래여도 그대로 읽음('100'을 10으로 읽던 것).
"""
import zipfile

import cv2
import numpy as np
import pytest

from mabinogi_addon import image_io
from mabinogi_addon.detect import boss_read

ZIP = "tests/data/gomok_petak_hp019_158.zip"


@pytest.mark.parametrize("stamp,y,expected", [
    ("233618", 1214, 55),   # 위 줄 노란 바탕 55.00 %
    ("233616", 1182, 55),
    ("233838", 1252, 100),  # 아래 줄 보라 바탕 100.00 % (예전 10)
    ("233838", 1213, 14),   # 위 줄 빨간 14.99 %
    ("233618", 1253, 91),   # 아래 줄 91.85 %
])
def test_reader_on_two_row_screens(stamp, y, expected):
    frame = image_io.imread(f"tests/data/스크린샷 2026-11-06 {stamp}.png", cv2.IMREAD_COLOR)
    assert boss_read.find(frame[y:y + 37, 1018:1539])[0].whole == expected


def _frame(name):
    with zipfile.ZipFile(ZIP) as z:
        return cv2.imdecode(np.frombuffer(z.read(name), np.uint8), cv2.IMREAD_COLOR)


def _reading(img):
    """앱의 보스바 읽기 두 틱(처음 나타남은 두 번 확인). 88px 수집 = 등록 영역 위 45px·아래 6px."""
    reader, area = boss_read.BossReader(), (1000, 1200, img.shape[1], img.shape[0])
    for now in (0.0, 0.3):
        reader.look((1000, 1245, img.shape[1], 37))
        got = reader.read(img, area, 1.0, now)
    return got


@pytest.mark.parametrize("name", [
    "gomok_petak_hp090_show055_jump_087.png", "gomok_petak_hp006_show090_drop_091.png",
    "gomok_petak_hp006_show061_drop_097.png", "gomok_petak_hp047_show010_jump_106.png",
    "gomok_petak_hp090_show012_jump_109.png", "gomok_petak_hp027_show006_jump_113.png",
    "gomok_petak_hp064_show010_jump_118.png",
    "gomok_petak_hp010_show055_drop_036.png", "gomok_petak_hp010_show055_drop_061.png",
    "gomok_petak_hp010_show055_drop_065.png",
])
def test_collected_jump_drop_frames_show_upper_boss_value(name):
    """예전: 55 → 90 → 61 → 10 → 12 → 6 → 10(아래 줄 '고대의 의지' 값이 섞임). 이제 위 줄 보스(고목의 페타크) 55만."""
    bar = _reading(_frame(name)).bar
    assert (bar.whole, bar.boss) == (55, "gomok_petak")


def test_upper_low_hp_red_still_read():
    assert _reading(_frame("gomok_petak_hp010_show014_upper_162.png")).bar.whole == 14  # 빨간 14.40 %


def test_upper_unreadable_does_not_fall_back_to_lower_value():
    img = _frame("gomok_petak_hp090_show055_jump_087.png").copy()
    img[14:45, 430:513] = img[25, 415]  # 위 줄 % 글자를 지움(못 읽는 상태)
    got = _reading(img)
    assert got.bar is None and got.hidden


def test_lower_100_reads_100_when_aligned():
    """보라 바탕 '100.00 %': 예전 샘플로는 10."""
    assert boss_read.find(_frame("gomok_petak_hp010_show055_drop_036.png")[50:87])[0].whole == 100
