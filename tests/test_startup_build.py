"""Spec extension preserves packaging settings and fails on upstream contract changes."""

import ast
import os
from pathlib import Path
import runpy

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def builder():
    return runpy.run_path(str(ROOT / "packaging/build_windows.py"))


def test_spec_extension_preserves_all_other_nodes_and_keeps_positional_image_first(
    builder, tmp_path
):
    source = """
from PyInstaller.utils.hooks import collect_all
assets = [('C:/app/assets', 'assets')]
a = Analysis(['C:/app/entry.py'], datas=assets, hiddenimports=['pyi_splash', 'win32gui'])
splash = Splash('C:/app/startup.png', binaries=a.binaries, datas=a.datas)
exe = EXE(a.scripts, splash, splash.binaries, a.binaries, a.datas,
          name='mabinogi-addon', console=False, uac_admin=False,
          version='C:/app/version.txt', icon=['C:/app/logo.ico'])
"""
    path = tmp_path / "test.spec"
    path.write_text(source, encoding="utf-8")
    before = ast.parse(source)
    builder["extend_spec"](path, ROOT)
    after = ast.parse(path.read_text(encoding="utf-8"))
    # Five preamble statements import/alias our spec-local class.
    # 0.66.0 크기 줄이기: Analysis 바로 뒤에 거르기 문장(DROP_BUNDLE) — 그것만 빼면 나머지는 그대로
    at = next(i for i, n in enumerate(after.body) if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "a")
    injected = [ast.unparse(n) for n in after.body[at + 1:] if ast.unparse(n).startswith(("a.binaries =", "a.datas ="))]
    assert len(injected) == 2
    after.body = [n for n in after.body if n not in after.body[at + 1:at + 1 + 6]]   # 12-05: 한글 폴더 NFC 맞춤 import 1줄 더
    original = after.body[-len(before.body) :]
    expected = before.body[-2].value
    expected.keywords.append(
        ast.keyword(arg="minify_script", value=ast.Constant(False))
    )
    # 0.55.8(사용자 11-24): 시작 화면 다시 맨 위 고정
    expected.keywords.append(
        ast.keyword(arg="always_on_top", value=ast.Constant(True))
    )
    assert [ast.dump(node) for node in original] == [
        ast.dump(node) for node in before.body
    ]
    assert "Splash = splash_type(Splash, messages=MESSAGES)" in path.read_text(
        encoding="utf-8"
    )
    assert "probe=True" not in path.read_text(encoding="utf-8")
    compile(path.read_text(encoding="utf-8"), str(path), "exec")


@pytest.mark.parametrize(
    "source", ["a = Analysis([])", 's = Splash("a"); other = Splash("b")']
)
def test_changed_spec_contract_fails_without_writing_partial_file(
    builder, tmp_path, source
):
    path = tmp_path / "changed.spec"
    path.write_text(source, encoding="utf-8")
    with pytest.raises(RuntimeError, match="contract changed"):
        builder["extend_spec"](path, ROOT)
    assert path.read_text(encoding="utf-8") == source


def test_build_uses_temporary_spec_with_absolute_assets_and_preserves_existing_flags(
    builder, tmp_path, monkeypatch
):
    root = tmp_path / "app with spaces"
    root.mkdir()
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        assert kwargs == dict(cwd=root, check=True)
        if command[2] == "PyInstaller.utils.cliutils.makespec":
            output = (
                Path(command[command.index("--specpath") + 1]) / "mabinogi-addon.spec"
            )
            output.write_text(
                'a = Analysis([])\nsplash = Splash("image.png", datas=a.datas)',
                encoding="utf-8",
            )
        else:
            spec = Path(command[-1])
            assert spec.exists() and "splash_type" in spec.read_text(encoding="utf-8")
            compile(spec.read_text(encoding="utf-8"), str(spec), "exec")

    monkeypatch.setattr(builder["subprocess"], "run", run)
    builder["build"](root)
    generated = commands[0]
    assert (
        "--onefile" in generated
        and "--windowed" in generated
        and "--uac-admin" in generated  # 항상 관리자 실행(UIPI 단축키 수신, 0.11.3 사용자 결정)
    )
    assert generated[generated.index("--splash") + 1] == str(
        root / "src/mabinogi_addon/assets/startup_background.png"
    )
    assert generated[generated.index("--version-file") + 1] == str(
        root / "packaging/version_info.txt"
    )
    assert generated[generated.index("--icon") + 1] == str(root / "packaging/logo.ico")
    data = [
        generated[index + 1]
        for index, value in enumerate(generated)
        if value == "--add-data"
    ]
    assert data == [
        str(root / "src/mabinogi_addon/assets") + os.pathsep + "assets",
        str(root / "src/mabinogi_addon/detect/templates")
        + os.pathsep
        + "mabinogi_addon/detect/templates",
    ]
    assert "dxcam" in generated and "comtypes" in generated and "certifi" in generated
    assert "pyi_splash" in generated and "win32gui" in generated
    assert generated[-1] == str(root / "packaging/entry.py")
    assert not Path(commands[1][-1]).exists()


def test_existing_main_build_entry_calls_bundle_preparation_before_pyinstaller(builder, tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    root = tmp_path / 'repo'
    root.mkdir()
    events = []
    def prepare(actual_root, output):
        assert actual_root == root
        events.append('prepare-native-and-codec')
        return ['--add-data', str(output) + ';blackbox']
    def build(actual_root, *, blackbox_options):
        assert actual_root == root and blackbox_options[-1].endswith(';blackbox')
        events.append('pyinstaller')
        (root/'dist').mkdir()
        (root/'dist/mabinogi-addon.exe').write_bytes(b'mocked exe')
    namespace = builder['main'].__globals__
    monkeypatch.setitem(namespace, '__file__', str(root/'packaging/build_windows.py'))
    monkeypatch.setitem(namespace, 'build', build)
    monkeypatch.setitem(sys.modules, 'blackbox_bundle', SimpleNamespace(prepare=prepare))
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(sys, 'argv', ['build_windows.py', '--version', '0.11.0'])
    def run(cmd, **kwargs):
        if 'scripts.build_cookings' in cmd:
            assert kwargs['env']['PYTHONIOENCODING'] == 'utf-8'  # Windows cp1252 콘솔에서 한글 요약 print 실패 방지
        events.append('cookings' if 'scripts.build_cookings' in cmd else 'version')
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(builder['subprocess'], 'run', run)
    # 만든 exe 안 Qt 플러그인 검사(0.64.1 켜지지 않는 exe — tests/test_bundle_plugins.py)는 진짜 exe만 읽을 수 있어 여기선 가짜로
    monkeypatch.setitem(namespace, 'verify_bundle', lambda exe: events.append('verify-bundle'))
    monkeypatch.setitem(namespace, 'bundled_names', lambda exe: list(namespace['REQUIRED_BUNDLE']))
    monkeypatch.setitem(namespace, 'size_line', lambda exe: 'Bundle MB: mocked')
    builder['main']()
    # 요리 데이터는 PyInstaller 전에 봇 공개 main에서 다시 만든다(docs/cooking-spec.md 2절), exe 검사는 빌드 뒤
    assert events == ['version', 'cookings', 'prepare-native-and-codec', 'pyinstaller', 'verify-bundle']


def test_build_keeps_committed_cookings_when_refresh_fails(builder, monkeypatch, capsys):
    from types import SimpleNamespace
    monkeypatch.setattr(builder['subprocess'], 'run', lambda *a, **k: SimpleNamespace(returncode=1))
    assert builder['refresh_cookings'](ROOT) is False
    assert '저장소의 cookings.json을 그대로' in capsys.readouterr().err


def test_spec_drops_only_unused_bundle_files(builder, tmp_path):
    """0.66.0 크기 줄이기('B'): 생성 spec이 a.binaries·a.datas에서 DROP_BUNDLE만 거르고 필수 파일은 남긴다."""
    path = tmp_path / "drop.spec"
    path.write_text("a = Analysis([])\nsplash = Splash('x.png', datas=a.datas)\n", encoding="utf-8")
    builder["extend_spec"](path, ROOT)
    code = path.read_text(encoding="utf-8").split("Splash = splash_type(Splash, messages=MESSAGES)\n", 1)[1]
    code = code.split("splash = Splash(", 1)[0]
    keep = [(n.replace("/", "\\"), "src", "BINARY") for n in builder["REQUIRED_BUNDLE"]] + [
        ("PySide6\\Qt6Core.dll", "s", "BINARY"), ("PySide6\\Qt6Gui.dll", "s", "BINARY"),
        ("PySide6\\avcodec-61.dll", "s", "BINARY"), ("tcl86t.dll", "s", "BINARY"), ("mfc140u.dll", "s", "BINARY"),
        ("assets\\characters\\시엘\\stand_0.webp", "s", "DATA")]
    drop = [("cv2\\opencv_videoio_ffmpeg500_64.dll", "s", "BINARY"), ("PySide6\\opengl32sw.dll", "s", "BINARY"),
            ("PySide6\\Qt6Quick.dll", "s", "BINARY"), ("PySide6\\plugins\\imageformats\\qpdf.dll", "s", "BINARY"),
            ("PySide6\\plugins\\platforminputcontexts\\qtvirtualkeyboardplugin.dll", "s", "BINARY")]
    from types import SimpleNamespace
    a = SimpleNamespace(binaries=keep + drop, datas=list(keep))
    exec(code.replace("a = Analysis([])", ""), {"a": a})
    assert a.binaries == keep and a.datas == keep
    assert not any(builder["dropped"](n) for n in builder["REQUIRED_BUNDLE"])
    assert all(builder["dropped"](n) for n, _, _ in drop) and not any(builder["dropped"](n) for n, _, _ in keep)


def test_verify_bundle_fails_when_dropped_file_remains_and_reports_group_sizes(builder, monkeypatch, tmp_path):
    namespace = builder["verify_bundle"].__globals__
    monkeypatch.setitem(namespace, "bundled_names", lambda exe: [*namespace["REQUIRED_BUNDLE"], "PySide6\\opengl32sw.dll"])
    with pytest.raises(RuntimeError, match="opengl32sw"):
        builder["verify_bundle"](tmp_path / "x.exe")
    toc = {"assets\\characters\\a.webp": (0, 2_000_000), "assets\\logo.png": (0, 1_000_000),
           "PySide6\\Qt6Core.dll": (0, 3_000_000), "cv2\\cv2.pyd": (0, 4_000_000), "numpy.libs\\x.dll": (0, 5),
           "blackbox\\ffmpeg.exe": (0, 6), "PYZ.pyz": (0, 7), "python312.dll": (0, 8)}
    sizes = builder["group_sizes"](toc)
    assert sizes == {"characters": 2_000_000, "assets": 1_000_000, "PySide6": 3_000_000, "cv2": 4_000_000,
                     "numpy": 5, "blackbox": 6, "PYZ": 7, "other": 8}


def test_dev_only_character_assets_are_dropped_from_release_bundle(builder, tmp_path):
    """QA 12-05: 공개 전(숨김) 캐릭터 그림 폴더는 배포 exe에서 뺌 — roster DEV_ONLY와 같은 폴더, 단계 세트 하위 폴더·맥 NFD 이름도.
    베르타 공개(12-05) 뒤 두 목록은 비어 있고 베르타 그림은 exe에 들어감 — 장치는 가짜 숨김 폴더로 봄."""
    import unicodedata

    from mabinogi_addon.character import roster
    assert set(builder["DEV_ONLY_ASSETS"]) == {f"assets/characters/{roster.folder(c)}/*" for c in roster.DEV_ONLY}
    assert all(c.dev_only for c in roster.DEV_ONLY)
    dropped = builder["dropped"]
    for name in ("assets\\characters\\베르타\\stand_0.webp", "assets/characters/베르타/stages/300/baby_0.webp",
                 "assets\\characters\\시엘\\stand_0.webp", "assets\\logo.png"):
        assert not dropped(name), name
    module = dropped.__globals__   # runpy 결과는 복사본 — 함수가 보는 모듈 전역을 바꿈
    original = module["DROP_BUNDLE"]
    module["DROP_BUNDLE"] = original + ("assets/characters/숨김캐릭터/*",)
    try:
        for name in ("assets\\characters\\숨김캐릭터\\stand_0.webp", "assets/characters/숨김캐릭터/stages/300/egg_94.webp",
                     unicodedata.normalize("NFD", "assets\\characters\\숨김캐릭터\\frames.json")):
            assert dropped(name), name
        assert not dropped("assets\\characters\\베르타\\stand_0.webp")
        path = tmp_path / "dev.spec"
        path.write_text("a = Analysis([])\nsplash = Splash('x.png', datas=a.datas)\n", encoding="utf-8")
        builder["extend_spec"](path, ROOT)
    finally:
        module["DROP_BUNDLE"] = original
    code = path.read_text(encoding="utf-8").split("Splash = splash_type(Splash, messages=MESSAGES)\n", 1)[1]
    code = code.split("splash = Splash(", 1)[0]
    keep = [("assets\\characters\\시엘\\stand_0.webp", "s", "DATA"), ("assets\\characters\\베르타\\stand_0.webp", "s", "DATA")]
    drop = [("assets\\characters\\숨김캐릭터\\stand_0.webp", "s", "DATA"),
            (unicodedata.normalize("NFD", "assets\\characters\\숨김캐릭터\\stages\\100\\drag_46.webp"), "s", "DATA")]
    from types import SimpleNamespace
    a = SimpleNamespace(binaries=[], datas=keep + drop)
    exec(code.replace("a = Analysis([])", ""), {"a": a})
    assert a.datas == keep
