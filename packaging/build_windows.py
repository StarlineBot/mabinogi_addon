"""사전 검증과 태그 릴리즈가 공유하는 Windows exe 빌드 명령."""

import argparse
import ast
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile


OPTIONS = shlex.split("""
--noconfirm --clean --onefile --windowed --name mabinogi-addon --uac-admin
--splash src/mabinogi_addon/assets/startup_background.png --icon packaging/logo.ico
--version-file packaging/version_info.txt --paths src
--add-data "src/mabinogi_addon/assets;assets"
--add-data "src/mabinogi_addon/detect/templates;mabinogi_addon/detect/templates"
--collect-all dxcam --collect-all comtypes --collect-data certifi
--exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets
--exclude-module PySide6.QtWebEngineQuick --exclude-module PySide6.QtQuick
--exclude-module PySide6.QtQuick3D --exclude-module PySide6.QtQml
--exclude-module PySide6.Qt3DCore --exclude-module PySide6.Qt3DRender
--exclude-module PySide6.QtCharts --exclude-module PySide6.QtDataVisualization
--exclude-module PySide6.QtPdf --exclude-module PySide6.QtPdfWidgets
--exclude-module PySide6.QtWebChannel --exclude-module PySide6.QtWebSockets
--exclude-module PySide6.QtDesigner --exclude-module PySide6.QtQuickWidgets
--exclude-module PySide6.QtQuickControls2
--hidden-import win32gui --hidden-import win32ui --hidden-import win32process
--hidden-import win32con --hidden-import pyi_splash packaging/entry.py
""")


def build_command():
    """Canonical CLI settings, converted to an extended spec by build()."""
    return [sys.executable, "-m", "PyInstaller", *OPTIONS]


def extend_spec(spec: Path, root: Path) -> None:
    """Extend the generated spec locally, preserving all standard build options."""
    source = spec.read_text(encoding="utf-8")
    tree = ast.parse(source)
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "Splash"
    ]
    if len(calls) != 1:
        raise RuntimeError("PyInstaller generated splash spec contract changed")
    preamble = (
        f"import sys\nsys.path[:0] = [{str(root)!r}, {str(root / 'src')!r}]\n"
        "from scripts.startup_splash import splash_type\n"
        "from mabinogi_addon.startup_content import MESSAGES\n"
        "Splash = splash_type(Splash, messages=MESSAGES)\n"
    )
    call = calls[0]
    call.keywords = [
        keyword for keyword in call.keywords if keyword.arg not in {"minify_script", "always_on_top"}
    ]
    call.keywords.append(ast.keyword(arg="minify_script", value=ast.Constant(False)))
    # 0.55.8(사용자 11-24): 실행 안 된 줄 알고 여러 번 켜는 일 — 압축 푸는 시작 화면을 다시 맨 위(0.40.0에 껐던 것)
    call.keywords.append(ast.keyword(arg="always_on_top", value=ast.Constant(True)))
    spec.write_text(preamble + ast.unparse(tree) + "\n", encoding="utf-8")


def build(root: Path, *, blackbox_options=()) -> None:
    # Use PyInstaller's own CLI-to-spec conversion for data/hooks/UAC/version flags.
    # The only extension is our spec-local Splash subclass; no global monkeypatch.
    with tempfile.TemporaryDirectory(prefix="mabinogi-spec-") as temporary:
        options = [
            option
            for option in [*build_command()[3:-1], *blackbox_options, build_command()[-1]]
            if option not in {"--noconfirm", "--clean"}
        ]
        # Analysis resolves data sources relative to the spec directory. The spec
        # is temporary, so make every source path absolute before generating it.
        for index, option in enumerate(options[:-1]):
            if option in {"--splash", "--icon", "--version-file", "--paths"}:
                options[index + 1] = str(root / options[index + 1])
            elif option == "--add-data":
                source, destination = options[index + 1].split(";", 1)
                options[index + 1] = str(root / source) + os.pathsep + destination
        options[-1] = str(root / options[-1])
        subprocess.run(
            [
                sys.executable,
                "-m",
                "PyInstaller.utils.cliutils.makespec",
                "--specpath",
                temporary,
                *options,
            ],
            cwd=root,
            check=True,
        )
        spec = Path(temporary) / "mabinogi-addon.spec"
        extend_spec(spec, root)
        subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(spec)],
            cwd=root,
            check=True,
        )


def refresh_cookings(root: Path) -> bool:
    """요리 계산기 데이터를 봇 공개 main에서 다시 만든다(docs/cooking-spec.md 2절 — 봇 데이터 수정이 다음 배포에 자동 반영).

    받기·형식 검사가 실패하면 경고만 하고 저장소에 들어 있는 cookings.json으로 빌드를 이어 간다(빌드를 막지 않음).
    """
    # Windows 러너 stdout은 cp1252 — 한글 요약 print가 깨져 실패로 보이지 않게 UTF-8로(QA 반려 11-19)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    result = subprocess.run([sys.executable, "-m", "scripts.build_cookings"], cwd=root, check=False, env=env)
    if result.returncode != 0:
        print("warning: 요리 데이터를 새로 만들지 못해 저장소의 cookings.json을 그대로 씁니다", file=sys.stderr)
        return False
    return True


# 0.64.1(사용자 제보 'no Qt platform plugin could be initialized'): CI의 uv가 venv 패키지를 캐시 아카이브로 링크해 둔 채 빌드돼
# PySide6 훅이 Qt 플러그인 24개를 하나도 못 모은 exe가 나감. 워크플로는 UV_LINK_MODE=copy로 막고, 여기선 만든 exe 안에 꼭 있어야 할
# 플러그인이 다 있는지 보고 하나라도 없으면 빌드 실패(후보 아티팩트를 만들지 않음).
REQUIRED_BUNDLE = (
    "PySide6/plugins/platforms/qwindows.dll",
    "PySide6/plugins/imageformats/qwebp.dll",
    "PySide6/plugins/styles/qmodernwindowsstyle.dll",
    "PySide6/plugins/tls/qschannelbackend.dll",
    "PySide6/plugins/multimedia/windowsmediaplugin.dll",
)


def missing_bundle(names) -> list[str]:
    """exe 안 항목 이름들(구분자 / 또는 \\, 대소문자 무관) 중 빠진 필수 항목."""
    have = {str(name).replace("\\", "/").lower() for name in names}
    return [need for need in REQUIRED_BUNDLE if need.lower() not in have]


def bundled_names(exe: Path) -> list[str]:
    """onefile exe 안(PyInstaller CArchive) 항목 이름."""
    from PyInstaller.archive.readers import CArchiveReader
    return list(CArchiveReader(str(exe)).toc)


def verify_bundle(exe: Path) -> None:
    missing = missing_bundle(bundled_names(exe))
    if missing:
        raise RuntimeError(f"exe에 Qt 플러그인이 빠졌어요(켜지지 않는 exe): {missing}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        parser.error("version must be X.Y.Z")
    if sys.platform != "win32":
        parser.error("exe verification requires Windows")
    root = Path(__file__).resolve().parents[1]
    subprocess.run(
        [sys.executable, "packaging/make_version_info.py", args.version],
        cwd=root,
        check=True,
    )
    refresh_cookings(root)
    from blackbox_bundle import prepare
    with tempfile.TemporaryDirectory(prefix="mabinogi-blackbox-") as temporary:
        extra = prepare(root, Path(temporary) / "blackbox")
        build(root, blackbox_options=extra)
    exe = root / "dist" / "mabinogi-addon.exe"
    if not exe.is_file() or exe.stat().st_size == 0:
        raise RuntimeError("PyInstaller did not produce a non-empty exe")
    verify_bundle(exe)
    plugins = sum(1 for n in bundled_names(exe) if n.replace("\\", "/").startswith("PySide6/plugins/"))
    print(f"Verified exe: {exe.name} ({exe.stat().st_size} bytes, Qt plugins {plugins})")


if __name__ == "__main__":
    main()
