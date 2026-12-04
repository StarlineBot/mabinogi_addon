"""0.64.1 켜지지 않는 exe(사용자 제보 'no Qt platform plugin could be initialized') 재발 방지.

CI의 uv가 venv 패키지를 캐시 아카이브로 링크해 둔 채 빌드돼 PySide6 훅이 Qt 플러그인 24개를 하나도 못 모음(0.64.0 5000개 → 0.64.1
4962개, plugins 0). 워크플로는 uv sync 잡마다 UV_LINK_MODE=copy, 빌드는 만든 exe 안 필수 플러그인이 하나라도 없으면 실패.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _build_windows():
    spec = importlib.util.spec_from_file_location("build_windows", ROOT / "packaging" / "build_windows.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_required_plugins_listed():
    b = _build_windows()
    assert set(b.REQUIRED_BUNDLE) == {
        "PySide6/plugins/platforms/qwindows.dll", "PySide6/plugins/imageformats/qwebp.dll",
        "PySide6/plugins/styles/qmodernwindowsstyle.dll", "PySide6/plugins/tls/qschannelbackend.dll",
        "PySide6/plugins/multimedia/windowsmediaplugin.dll",
        # 0.66.0 크기 줄이기 안전장치 — 앱이 실제로 쓰는 핵심(소리·cv2·블랙박스·라이선스 소스)
        "PySide6/plugins/multimedia/ffmpegmediaplugin.dll", "PySide6/Qt6Multimedia.dll", "cv2/cv2.pyd",
        "blackbox/ffmpeg.exe", "blackbox/mabinogi_blackbox.dll", "blackbox/corresponding-source.zip"}


def test_missing_bundle_fails_when_any_plugin_is_missing():
    b = _build_windows()
    good = ["mabinogi_addon\\assets\\x.png", *[n.replace("/", "\\") for n in b.REQUIRED_BUNDLE], "PySide6\\Qt6Core.dll"]
    assert b.missing_bundle(good) == []
    assert b.missing_bundle([n.upper() for n in good]) == []          # 대소문자 무관
    assert b.missing_bundle(b.REQUIRED_BUNDLE) == []                    # / 구분자도
    no_plugins = [n for n in good if "plugins" not in n]                # 0.64.1 exe 모양(plugins 0개)
    assert b.missing_bundle(no_plugins) == [n for n in b.REQUIRED_BUNDLE if "plugins" in n]
    one_off = [n for n in good if "qwindows" not in n]
    assert b.missing_bundle(one_off) == ["PySide6/plugins/platforms/qwindows.dll"]


def test_verify_bundle_raises_before_artifact(monkeypatch, tmp_path):
    b = _build_windows()
    monkeypatch.setattr(b, "bundled_names", lambda exe: ["PySide6\\Qt6Core.dll"])
    try:
        b.verify_bundle(tmp_path / "x.exe")
    except RuntimeError as error:
        assert "qwindows.dll" in str(error)
    else:
        raise AssertionError("플러그인이 빠진 exe를 통과시킴")
    monkeypatch.setattr(b, "bundled_names", lambda exe: list(b.REQUIRED_BUNDLE))
    b.verify_bundle(tmp_path / "x.exe")
    main = (ROOT / "packaging" / "build_windows.py").read_text(encoding="utf-8").split("def main():", 1)[1]
    assert main.index("verify_bundle(exe)") < main.index("Verified exe")   # 확인 출력(=성공) 전에 검사


def test_every_uv_sync_job_copies_packages_into_venv():
    flow = yaml.safe_load((ROOT / ".github" / "workflows" / "windows.yml").read_text(encoding="utf-8"))
    syncing = [name for name, job in flow["jobs"].items()
               if any("uv sync" in str(step.get("run", "")) for step in job.get("steps", []))]
    assert {"regression", "validate"} <= set(syncing)
    for name in syncing:
        assert flow["jobs"][name]["env"].get("UV_LINK_MODE") == "copy", name
