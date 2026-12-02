"""배포본 실행 점검(`mabinogi-addon.exe --self-check [--self-check-out 파일]`) — CI가 만든 exe를 실제로 띄워 본다(0.64.3).

0.64.1: Qt 플러그인이 빠진 exe가 CI를 통과해 게시됨(CI는 exe를 실행하지 않았음) → QApplication에서 qFatal로 죽어 앱도
업데이트도 안 됨. 이 점검은 단일 인스턴스·업데이트·메인 창 없이 QApplication(Windows는 qwindows) → 캐릭터 그림 한 장(webp —
qwebp 플러그인)·릴리즈 노트(이 버전 섹션)를 읽고 0으로 끝난다. 하나라도 안 되면 1(창이 없는 exe라 결과는 --self-check-out 파일에).
"""
from __future__ import annotations

import sys
from pathlib import Path

ARG = "--self-check"
OUT_ARG = "--self-check-out"
SAMPLE_FRAME = ("characters", "시엘", "stand_0.webp")


def _out_path(argv: list[str]) -> Path | None:
    if OUT_ARG in argv:
        i = argv.index(OUT_ARG)
        if i + 1 < len(argv):
            return Path(argv[i + 1])
    return None


def run(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    lines: list[str] = []
    ok = True
    try:
        from mabinogi_addon import paths
        from mabinogi_addon.version import __version__

        if paths.is_frozen():
            from mabinogi_addon.system.updater import missing_runtime
            missing = missing_runtime(Path(getattr(sys, "_MEIPASS", "")))
            lines.append(f"runtime files missing: {missing}")
            ok = ok and not missing
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([sys.argv[0]])
        lines.append(f"qt platform: {app.platformName()}")
        image = QImage(str(paths.resource_dir().joinpath(*SAMPLE_FRAME)))
        lines.append(f"character frame: {image.width()}x{image.height()}")
        ok = ok and not image.isNull()
        from mabinogi_addon.ui.release_notes import all_notes
        notes = all_notes()
        has_section = __version__ == "0.0.0" or f"## v{__version__}" in notes
        lines.append(f"release notes: {len(notes)} chars, v{__version__} section {has_section}")
        ok = ok and bool(notes) and has_section
    except Exception as exc:  # noqa: BLE001 — 점검 실패로 기록하고 1
        lines.append(f"error: {exc!r}")
        ok = False
    lines.append("self-check " + ("ok" if ok else "FAILED"))
    out = _out_path(argv)
    if out is not None:
        try:
            out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            pass
    if sys.stdout is not None:
        print("\n".join(lines))
    return 0 if ok else 1
