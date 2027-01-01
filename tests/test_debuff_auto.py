from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from mabinogi_addon import config
from mabinogi_addon.tracker.debuff_engine import DebuffEngine, PresenceSignal


@pytest.fixture
def inputs():
    rng = np.random.default_rng(47)
    icon = rng.integers(0, 256, (16, 16, 3), dtype=np.uint8)
    floor = rng.integers(0, 256, (80, 160, 3), dtype=np.uint8)
    boss = floor.copy()
    boss[60:76] = (40, 80, 210)
    boss[8:24, 8:24] = icon
    icons_only = floor.copy()
    icons_only[8:24, 8:24] = icon
    assert DebuffEngine._bar_present(boss)
    assert DebuffEngine._is_background(floor)
    return icon, floor, boss, icons_only


def settle(engine, frame, start=0, signal=None, foreground=True):
    """signal: 보스 탭의 보스바 신호 — True 보임 / False 안 보임 / None 모름(영역 없음·판정 쉼)."""
    engine.presence_fn = lambda: PresenceSignal(signal, bool(signal), start)
    for index in range(12):
        result = engine.tick(frame, start + index * .15, foreground=foreground)
    return {entry.buff_id for entry in result.entries}


def engine(inputs):
    return DebuffEngine({"a": inputs[0]}, ["a"], gate_mode="auto")


def test_no_hp_region_or_boss_evidence_preserves_icon_only_monitoring(inputs):
    e = engine(inputs)
    assert settle(e, inputs[3]) == set()
    assert e.gate_diagnostics["reason"] == "icon_monitoring"
    assert not e.bar_seen
    assert settle(e, inputs[1], 2) == {"a"}
    assert e.gate_diagnostics["reason"] != "boss_absent"
    assert settle(e, inputs[3], 4) == set()


def test_bar_never_seen_is_not_boss_absence(inputs):
    """보스바를 본 적이 없으면 '안 보임'이 부재 근거가 아니다 — 아이콘 감시 계속."""
    e = engine(inputs)
    assert settle(e, inputs[3], signal=False) == set()
    assert e.gate_diagnostics["hp"] == "unknown"
    assert e.gate_diagnostics["reason"] == "icon_monitoring"
    assert not e.bar_seen


def test_conflicts_unknown_signal_and_boss_reentry(inputs):
    e = engine(inputs)
    assert settle(e, inputs[3], signal=True) == set()
    assert settle(e, inputs[2], 2, True) == set()
    assert e.bar_seen and e.gate_diagnostics["hp"] == "present"
    assert settle(e, inputs[2], 4, False) == set()
    assert e.gate_diagnostics["reason"] == "conflicting_evidence"
    assert settle(e, inputs[1], 6, True) == {"a"}
    assert e.gate_diagnostics["reason"] == "conflicting_evidence"
    assert settle(e, inputs[3], 8, None) == set()
    assert e.gate_diagnostics["hp"] == "unknown"
    # 불명 상태에서도 아이콘의 실제 감지/해제는 계속 진행한다.
    assert settle(e, inputs[1], 12, None) == {"a"}
    assert e.gate_diagnostics["reason"] != "boss_absent"
    assert settle(e, inputs[1], 14, False) == {"a"}
    assert e.gate_diagnostics["reason"] == "boss_absent"
    assert settle(e, inputs[2], 16, True) == set()
    assert e.gate_diagnostics["reason"] == "boss_present"


def test_single_scan_per_icon_and_no_state_accumulation(inputs, monkeypatch):
    e = DebuffEngine({"a": inputs[0]}, ["a"], gate_mode="auto", grid=False)  # 0.78까지의 찾기(숨은 설정)
    detect = e._detect
    calls = []
    def record(*args):
        calls.append(args[1])
        return detect(*args)
    monkeypatch.setattr(e, "_detect", record)
    for index in range(60):
        e.tick(inputs[2] if index % 2 else inputs[1], now=index * .15)
    assert calls == ["a"] * 60
    for state in (e._matched, e._shown, e._detect_since, e._absent_since):
        assert set(state) == {"a"}


@pytest.mark.parametrize("legacy", [{}, {"debuffGateMode": "off"}, {"debuffGateMode": "band"},
                                    {"debuffGateMode": "percent"}, {"debuffBarGating": True}])
def test_automatic_default_preserves_legacy_choice_and_other_settings(tmp_path, legacy):
    path = tmp_path / "한글 경로" / "config.json"
    raw = {"general": deepcopy(legacy), "bossPattern": {"box": {"x": 1}}, "debuffTracker": [{"id": "a"}]}
    config._write_local_config(raw, path)
    assert config.load_debuff_runtime_mode(path) == "auto"
    assert config._read_local_config(path) == raw
    config.save_debuff_runtime_mode("auto", path)
    assert config._read_local_config(path)["general"] == {**legacy, "debuffAutoGate": True}
    config.save_debuff_runtime_mode("percent", path)
    assert config.load_debuff_runtime_mode(path) == "percent"
    assert config._read_local_config(path)["bossPattern"] == raw["bossPattern"]
    config.save_debuff_runtime_mode("auto", path)
    assert config.load_debuff_gate_mode(path) == "percent"
    assert config.load_debuff_runtime_mode(path) == "auto"


def test_actual_game_images_work_with_auto_without_pattern_feature():
    from mabinogi_addon import image_io

    root = Path(__file__).resolve().parents[1]
    ids = ("프라가라흐(마법)", "프라가라흐(물리)")
    templates = {bid: image_io.imread(root / "src/mabinogi_addon/assets/debuff/icon" / f"{bid}.png")
                 for bid in ids}
    for name in ("213313", "213734"):
        shot = image_io.imread(root / "tests/data" / f"스크린샷 2026-10-15 {name}.png")
        e = DebuffEngine(templates, list(ids), gate_mode="auto")
        assert settle(e, shot[1195:1283, 1016:1537], signal=True) == set()
        assert e.bar_seen
        assert e.gate_diagnostics["reason"] == "boss_present"


def test_auto_ui_is_default_logged_out_and_diagnostics_do_not_save(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from mabinogi_addon.ui.debuff_tab import DebuffTab

    app = QApplication.instance() or QApplication([])
    writes = []
    raw = {"general": {"debuffGateMode": "percent"}}
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: deepcopy(raw))
    monkeypatch.setattr(config, "_write_local_config", lambda *a, **k: writes.append(a))
    monkeypatch.setattr(config, "load_discord_user", lambda: None)
    tab = DebuffTab()
    try:
        tab.show()
        app.processEvents()
        assert tab.effective_gate_mode() == "auto"
        assert tab._method_row.isHidden()
        assert tab.bar_adjust_btn.isVisible()
        assert not tab._bar_region_row.isVisible()
        tab.bar_adjust_btn.click()
        assert tab._bar_region_row.isVisible()
        assert not tab._bar_gating_notice.isVisible()
        tab.diagnostic_button.click()
        assert tab._method_row.isVisible()
        tab.set_gate_status({"reason": "conflicting_evidence"})
        assert tab.effective_gate_mode() == "auto"
        assert not writes
    finally:
        tab.close()


def test_auto_mode_asks_the_boss_tab_for_presence(inputs):
    assert engine(inputs).wants_presence
    assert not DebuffEngine({"a": inputs[0]}, ["a"]).wants_presence  # 1차(게이팅 없음)
