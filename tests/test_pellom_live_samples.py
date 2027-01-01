"""Keep the independent live repro unchanged and test auxiliary-bar rejection."""

from hashlib import sha256
from zipfile import ZipFile

import cv2
import numpy as np
import pytest

from mabinogi_addon import image_io
from mabinogi_addon import autofind_diagnostics as diag
from mabinogi_addon.autofind_replay import replay
from mabinogi_addon.detect import boss_name_matcher, boss_read
from test_autofind_diagnostics import storage, _capture
from scripts.qa_pellom_live_samples import (
    SAMPLES, EXPECTED_HP, ROOT, crop, upper_box,
    test_visible_pellom_is_identified,
    test_upper_boss_hp_is_read,
    test_low_hp_autofind_never_selects_erg_bar,
    test_actual_boss_tick_starts_pellom_tracking,
)


def image(stamp="001801"):
    result = image_io.imread(ROOT / f"tests/data/스크린샷 2026-10-18 {stamp}.png")
    assert result is not None
    return result


def test_both_name_images_are_kept():
    """첫 이름 그림(작음)과 실제 화면 그림 둘 다 — 001216은 실제 화면 그림으로 읽힌다."""
    original, live = boss_name_matcher.name_images()["pellom"][:2]
    assert original.shape == (15, 28) and live.shape == (17, 32) and np.count_nonzero(live) == 186
    assert boss_read.name_at(crop(image("001216"), upper_box("001216"))) == (True, "pellom")


def test_low_hp_actual_tick_uses_existing_registered_region(monkeypatch):
    test_actual_boss_tick_starts_pellom_tracking(monkeypatch, "001801")


def test_auxiliary_bar_is_not_a_boss():
    """'어둠의 에르그'는 숫자가 보여도 보스바가 아니다."""
    auxiliary = image()[1280:1317, 1016:1537]
    assert boss_read.find(auxiliary) == []
    assert boss_read.name_at(auxiliary) == (False, None)


def test_auxiliary_strip_without_boss_above_is_rejected():
    frame = image()
    frame[1246:1280, 1016:1537] = 0
    assert boss_read.locate(frame) is None


def test_low_hp_autofind_snapshot_replays_without_live_templates(storage, monkeypatch, tmp_path):
    frame = image()
    diag.perform_autofind("boss", _capture(frame), storage=storage)
    storage.io.wait()
    record = storage.recent()[0]
    assert record.metadata["success"]
    assert abs(record.metadata["result"][1] - 1246) < 3
    assert "auxiliary_name_erg" in record.metadata["asset_names"]
    assert "percent_normal" in record.metadata["asset_names"]
    path = storage.export(record, tmp_path / "펠롬 저HP.zip")
    monkeypatch.setattr(boss_read, "assets", dict)
    replayed = replay(path)
    assert replayed["replayed"] and replayed["matches_recorded"]
    with ZipFile(path) as archive:
        saved = cv2.imdecode(np.frombuffer(archive.read("input.png"), np.uint8), cv2.IMREAD_COLOR)
    np.testing.assert_array_equal(saved, frame)


def test_missing_auxiliary_asset_is_setup_failure(storage, monkeypatch):
    monkeypatch.setattr(boss_name_matcher, "auxiliary_images", dict)
    diag.perform_autofind("boss", _capture(np.zeros((80, 120, 3), np.uint8)), storage=storage)
    storage.io.wait()
    record = storage.recent()[0]
    assert record.metadata["failure_stage"] == "detector_setup"
    assert record.metadata["missing_required_assets"] == ["auxiliary_name_erg"]


def test_published_v83_notes_are_preserved():
    notes = (ROOT / "src/mabinogi_addon/assets/release_notes.md").read_text(encoding="utf-8")
    published = notes[notes.index("## v0.4.83\n"):]
    # Canonical LF text from published tag ec4a903, independent of checkout CRLF.
    assert sha256(published.encode("utf-8")).hexdigest() == "a16e6ac72e5726c5940d1c2cd6f024ca37ee8b86fa2b8da3425476ace1770e93"
