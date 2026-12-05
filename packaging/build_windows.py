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
import unicodedata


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


# 0.66.0(사용자 12-04, exe 크기 줄이기 — 'B' 후보): 앱이 쓰지 않는 것만 뺀다. 근거 — 코드 검색(cv2는 imdecode·matchTemplate만,
# VideoCapture/VideoWriter 없음 · QOpenGL·Qt Quick/QML·PDF 없음, PySide6.QtQuick/QtQml/QtPdf는 위에서 이미 제외)과
# 0.65.0 exe 안 DLL·pyd 184개의 가져오기 표(PE import·delay import)에서 아래 이름을 가져오는 남은 파일 0개.
# opengl32sw: Qt의 소프트웨어 OpenGL 대체(OpenGL 화면에만 씀) — 이 앱 창은 모두 래스터(QPainter)라 원격 데스크톱·구형 GPU에서도 영향 없음.
# 라이선스 소스(blackbox/corresponding-source.zip)·블랙박스 ffmpeg·Qt 소리(ffmpeg 플러그인·avcodec)·tcl/tk(시작 화면)·mfc(win32ui 캡처)는 그대로.
# 공개 전(숨김) 캐릭터 그림 폴더(QA 12-05): character/roster DEV_ONLY와 같은 폴더(테스트가 맞춰 봄) — 예 "assets/characters/<폴더>/*".
# 폴더가 없으면 roster가 환경 변수를 켜도 목록에 넣지 않음. 공개할 때 roster DEV_ONLY와 함께 여기서 뺌(베르타 12-05 공개 → 지금 없음).
DEV_ONLY_ASSETS: tuple[str, ...] = ()
DROP_BUNDLE = (
    "cv2/opencv_videoio_ffmpeg*.dll",                       # OpenCV 영상 입출력(안 씀) ≈13MB
    "PySide6/opengl32sw.dll",                               # 소프트웨어 OpenGL ≈7.7MB
    "PySide6/Qt6Pdf.dll", "PySide6/plugins/imageformats/qpdf.dll",
    "PySide6/plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll", "PySide6/Qt6VirtualKeyboard.dll",
    "PySide6/Qt6Quick.dll", "PySide6/Qt6Qml.dll", "PySide6/Qt6QmlModels.dll", "PySide6/Qt6QmlMeta.dll",
    "PySide6/Qt6QmlWorkerScript.dll",                       # 위 가상 키보드 플러그인만 끌어오던 Qt Quick/QML
    "PySide6/plugins/platforms/qdirect2d.dll", "PySide6/plugins/platforms/qminimal.dll",
    "PySide6/plugins/generic/qtuiotouchplugin.dll",
    "PySide6/plugins/imageformats/qtiff.dll", "PySide6/plugins/imageformats/qicns.dll",
    "PySide6/plugins/imageformats/qtga.dll", "PySide6/plugins/imageformats/qwbmp.dll",
    *DEV_ONLY_ASSETS,
)


def dropped(name) -> bool:
    """exe 안 항목 이름(구분자 / 또는 \\, 대소문자 무관)이 DROP_BUNDLE에 걸리는지."""
    import fnmatch
    import unicodedata
    name = unicodedata.normalize("NFC", str(name).replace("\\", "/").lower())   # 한글 폴더(맥 NFD 이름도)
    return any(fnmatch.fnmatchcase(name, unicodedata.normalize("NFC", pattern.lower())) for pattern in DROP_BUNDLE)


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
    analysis = [
        index
        for index, node in enumerate(tree.body)
        if isinstance(node, ast.Assign)
        and [getattr(t, "id", None) for t in node.targets] == ["a"]
        and isinstance(node.value, ast.Call)
        and getattr(node.value.func, "id", None) == "Analysis"
    ]
    if len(analysis) != 1:
        raise RuntimeError("PyInstaller generated Analysis spec contract changed")
    drop = ast.parse(
        "import fnmatch as _fnmatch\n"
        "import unicodedata as _unicodedata\n"
        f"_DROP = {[unicodedata.normalize('NFC', p.lower()) for p in DROP_BUNDLE]!r}\n"
        "def _keep(entry):\n"
        "    name = _unicodedata.normalize('NFC', str(entry[0]).replace('\\\\', '/').lower())\n"
        "    return not any(_fnmatch.fnmatchcase(name, p) for p in _DROP)\n"
        "a.binaries = [e for e in a.binaries if _keep(e)]\n"
        "a.datas = [e for e in a.datas if _keep(e)]\n"
    ).body
    tree.body[analysis[0] + 1:analysis[0] + 1] = drop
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
    # 0.66.0(크기 줄이기와 함께): 앱이 실제로 쓰는 핵심 — 알림 mp3(Qt ffmpeg 소리), 화면 판독(cv2), 블랙박스·라이선스 소스
    "PySide6/plugins/multimedia/ffmpegmediaplugin.dll",
    "PySide6/Qt6Multimedia.dll",
    "cv2/cv2.pyd",
    "blackbox/ffmpeg.exe",
    "blackbox/mabinogi_blackbox.dll",
    "blackbox/corresponding-source.zip",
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
    names = bundled_names(exe)
    missing = missing_bundle(names)
    if missing:
        raise RuntimeError(f"exe에 필수 파일이 빠졌어요(켜지지 않는 exe): {missing}")
    left = [n for n in names if dropped(n)]
    if left:
        raise RuntimeError(f"빼기로 한 파일이 exe에 남았어요(spec 거르기가 안 먹음): {left}")


GROUPS = (("characters", "assets/characters/"), ("assets", "assets/"), ("PySide6", "pyside6/"), ("cv2", "cv2/"),
          ("numpy", "numpy"), ("blackbox", "blackbox/"), ("PYZ", "pyz.pyz"))


def group_sizes(toc) -> dict[str, int]:
    """exe 안 항목 {이름: (위치, 압축 크기, ...)} → 묶음별 압축 크기 합(나머지는 other)."""
    sizes = {name: 0 for name, _ in GROUPS} | {"other": 0}
    for name, entry in toc.items():
        key = str(name).replace("\\", "/").lower()
        group = next((g for g, prefix in GROUPS if key.startswith(prefix)), "other")
        sizes[group] += int(entry[1])
    return sizes


def size_line(exe: Path) -> str:
    from PyInstaller.archive.readers import CArchiveReader
    sizes = group_sizes(CArchiveReader(str(exe)).toc)
    return "Bundle MB: " + ", ".join(f"{name} {size / 1e6:.1f}" for name, size in sizes.items())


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
    print(size_line(exe))


if __name__ == "__main__":
    main()
