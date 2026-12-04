"""업데이트가 잘못돼도 되돌아가게(0.64.3, 사용자 12-02 '이번에 왜 실행이 실패했는지, 실패하면 패치도 못 받는데 순서가 이상').

0.64.1: 시작하자마자 이전 정상 exe(<exe>.old)를 지운 뒤 QApplication에서 qFatal('no Qt platform plugin')로 죽어 되돌릴 exe도,
업데이트 확인(앱 안)도 없었음. 고침: ① QApplication 전에 자기 점검 — 깨졌고 방금 업데이트면 .old로 되돌려 다시 띄움, 아니면
다시 받기 안내 ② .old 정리는 메인 창이 뜬 뒤 ③ 되돌린 버전은 다시 받지 않음 ④ CI가 만든 exe를 --self-check로 실제 실행.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
from pathlib import Path

import pytest
import yaml

from mabinogi_addon import paths
from mabinogi_addon.system import updater

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def frozen_exe(tmp_path, monkeypatch):
    exe = tmp_path / "mabinogi-addon.exe"
    exe.write_bytes(b"new-broken")
    monkeypatch.setattr(paths, "is_frozen", lambda: True)
    monkeypatch.setattr(sys, "executable", str(exe))
    meipass = tmp_path / "_MEI"
    meipass.mkdir()
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    return exe


def _fill(meipass: Path) -> None:
    for name in updater.REQUIRED_RUNTIME:
        (meipass / name).parent.mkdir(parents=True, exist_ok=True)
        (meipass / name).write_bytes(b"dll")


def test_required_runtime_matches_build_check():
    spec = importlib.util.spec_from_file_location("build_windows", ROOT / "packaging" / "build_windows.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert tuple(updater.REQUIRED_RUNTIME) == tuple(module.REQUIRED_BUNDLE)


def test_missing_runtime(tmp_path):
    assert updater.missing_runtime(tmp_path) == list(updater.REQUIRED_RUNTIME)
    _fill(tmp_path)
    assert updater.missing_runtime(tmp_path) == []


def test_start_order_checks_before_qapplication_and_cleans_after_window():
    """자기 점검은 QApplication 전, .old 정리는 메인 창이 뜬 뒤(QTimer) — 시작하자마자 지우지 않음. self-check는 그보다 앞."""
    source = (ROOT / "src" / "mabinogi_addon" / "__init__.py").read_text(encoding="utf-8")
    body = source.split("def _main(startup)", 1)[1].split("\ndef ", 1)[0]
    qapp = body.index("app = QApplication(sys.argv)")
    assert body.index("self_check.ARG in sys.argv[1:]") < body.index("updater.runtime_ok(") < qapp
    assert "updater.cleanup_old()" not in body                       # 바로 부르지 않음
    assert body.index("window.show()") < body.index("QTimer.singleShot(int(updater.CLEANUP_DELAY * 1000), updater.cleanup_old)")
    assert updater.CLEANUP_DELAY >= 5


def test_broken_update_rolls_back_to_old_exe(frozen_exe, monkeypatch):
    old = Path(str(frozen_exe) + ".old")
    old.write_bytes(b"old-good")
    launched = []
    monkeypatch.setattr(updater, "_relaunch", lambda exe, args=(): launched.append((Path(exe), args)))
    assert updater.runtime_ok("0.64.9") is False                    # 플러그인 없음 + 방금 업데이트
    assert frozen_exe.read_bytes() == b"old-good" and not old.exists()
    assert Path(str(frozen_exe) + ".bad").read_bytes() == b"new-broken"
    assert Path(str(frozen_exe) + ".skip").read_text(encoding="utf-8") == "0.64.9"
    assert launched == [(frozen_exe, (updater.RESTART_ARG,))]       # 이번 실행은 업데이트 확인 건너뜀
    assert updater.skipped_version() == "0.64.9"


def test_broken_install_without_old_shows_message(frozen_exe, monkeypatch):
    shown = []
    monkeypatch.setattr(updater, "show_broken_install", lambda: shown.append(True))
    monkeypatch.setattr(updater, "_relaunch", lambda *a, **k: pytest.fail("되돌릴 exe가 없는데 다시 실행"))
    assert updater.runtime_ok("0.64.9") is False and shown == [True]
    assert frozen_exe.read_bytes() == b"new-broken"


def test_healthy_runtime_passes_and_keeps_old(frozen_exe, monkeypatch):
    _fill(Path(sys._MEIPASS))
    old = Path(str(frozen_exe) + ".old")
    old.write_bytes(b"old-good")
    assert updater.runtime_ok("0.64.3") is True and old.exists()      # 정리는 창이 뜬 뒤
    Path(str(frozen_exe) + ".bad").write_bytes(b"x")
    updater.cleanup_old()
    assert not old.exists() and not Path(str(frozen_exe) + ".bad").exists()


def test_source_run_is_always_ok(monkeypatch):
    monkeypatch.setattr(paths, "is_frozen", lambda: False)
    assert updater.runtime_ok("0.0.0") is True


def test_skipped_version_is_not_downloaded_again(frozen_exe, monkeypatch):
    Path(str(frozen_exe) + ".skip").write_text("0.64.9", encoding="utf-8")
    monkeypatch.setattr(updater, "__version__", "0.64.3")

    def answer(version):
        class Reply(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        return lambda *a, **k: Reply(json.dumps({"version": version}).encode())

    monkeypatch.setattr(updater.urllib.request, "urlopen", answer("0.64.9"))
    assert updater.check_latest() is None
    monkeypatch.setattr(updater.urllib.request, "urlopen", answer("0.64.10"))
    assert updater.check_latest()["version"] == "0.64.10"           # 그다음 버전은 받음


def test_self_check_passes_from_source_and_writes_report(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from mabinogi_addon import self_check

    out = tmp_path / "self-check.txt"
    assert self_check.run([self_check.ARG, self_check.OUT_ARG, str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "self-check ok" in text and "character frame: " in text


def test_self_check_fails_on_missing_asset(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from mabinogi_addon import self_check

    monkeypatch.setattr(self_check, "SAMPLE_FRAME", ("characters", "없는", "x.webp"))
    out = tmp_path / "self-check.txt"
    assert self_check.run([self_check.OUT_ARG, str(out)]) == 1
    assert "self-check FAILED" in out.read_text(encoding="utf-8")


def test_ci_runs_exe_self_check_before_sealing():
    flow = yaml.safe_load((ROOT / ".github" / "workflows" / "windows.yml").read_text(encoding="utf-8"))
    steps = flow["jobs"]["validate"]["steps"]
    names = [step.get("name") for step in steps]
    check = steps[names.index("Run exe self-check")]
    assert names.index("Verify exe build") < names.index("Run exe self-check") < names.index("Seal verified candidate")
    assert "--self-check" in check["run"] and "WaitForExit(30000)" in check["run"] and "ExitCode -ne 0" in check["run"]


def test_self_check_frozen_runs_sound_cv2_and_blackbox_checks(tmp_path, monkeypatch):
    """0.66.0 크기 줄이기 안전장치: 배포본 점검이 cv2 matchTemplate·mp3 불러오기·블랙박스 ffmpeg -version까지 — 하나라도 실패면 1."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from mabinogi_addon import paths, self_check
    from mabinogi_addon.system import updater as up

    monkeypatch.setattr(paths, "is_frozen", lambda: True)
    monkeypatch.setattr(paths, "resource_dir", lambda: ROOT / "src" / "mabinogi_addon" / "assets")
    monkeypatch.setattr(up, "missing_runtime", lambda base: [])
    calls = []
    monkeypatch.setattr(self_check, "_check_blackbox", lambda base: calls.append("blackbox") or "blackbox ffmpeg: ok")
    # 테스트는 소리 장치를 가짜로 막아 둠(test_support.boundaries) — 진짜 QMediaPlayer 불러오기는 아래 별도 프로세스 테스트
    monkeypatch.setattr(self_check, "_check_sound", lambda path: calls.append(path.name) or "sound mp3: LoadedMedia")
    out = tmp_path / "self-check.txt"
    assert self_check.run([self_check.OUT_ARG, str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "cv2 matchTemplate: ok" in text and "sound mp3: LoadedMedia" in text and calls == ["타이머.mp3", "blackbox"]
    assert (ROOT / "src" / "mabinogi_addon" / "assets").joinpath(*self_check.SAMPLE_SOUND).is_file()

    def broken(path):
        raise RuntimeError("mp3 불러오기 실패: InvalidMedia")
    monkeypatch.setattr(self_check, "_check_sound", broken)
    assert self_check.run([self_check.OUT_ARG, str(out)]) == 1
    assert "mp3 불러오기 실패" in out.read_text(encoding="utf-8")


def test_self_check_sound_loads_real_mp3_and_rejects_missing():
    """진짜 QMediaPlayer(테스트 가짜 없이, 별도 프로세스)로 알림 mp3를 불러옴 — 없는 파일은 실패."""
    import subprocess
    code = (
        "import sys\nfrom pathlib import Path\nfrom PySide6.QtWidgets import QApplication\napp = QApplication([])\n"
        "from mabinogi_addon import paths, self_check as s\n"
        "print(s._check_sound(paths.resource_dir().joinpath(*s.SAMPLE_SOUND)))\n"
        "try:\n    s._check_sound(Path('없는.mp3'))\nexcept RuntimeError as e:\n    print('rejected', e)\n"
    )
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, env=env,
                         encoding="utf-8").stdout
    assert "sound mp3: LoadedMedia" in out and "rejected mp3 불러오기 실패" in out


def test_self_check_blackbox_needs_ffmpeg_that_answers_version(tmp_path, monkeypatch):
    from mabinogi_addon import self_check

    with pytest.raises(RuntimeError, match="ffmpeg 없음"):
        self_check._check_blackbox(tmp_path)
    (tmp_path / "blackbox").mkdir()
    (tmp_path / "blackbox" / "ffmpeg.exe").write_bytes(b"x")
    import subprocess
    from types import SimpleNamespace
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="ffmpeg version 7.1 Copyright\n"))
    assert self_check._check_blackbox(tmp_path).startswith("blackbox ffmpeg: ffmpeg version 7.1")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="garbage\n"))
    with pytest.raises(RuntimeError, match="응답 이상"):
        self_check._check_blackbox(tmp_path)
