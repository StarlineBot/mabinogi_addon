"""배포본 실행 점검(`mabinogi-addon.exe --self-check [--self-check-out 파일]`) — CI가 만든 exe를 실제로 띄워 본다(0.64.3).

0.64.1: Qt 플러그인이 빠진 exe가 CI를 통과해 게시됨(CI는 exe를 실행하지 않았음) → QApplication에서 qFatal로 죽어 앱도
업데이트도 안 됨. 이 점검은 단일 인스턴스·업데이트·메인 창 없이 QApplication(Windows는 qwindows) → 캐릭터 그림 한 장(webp —
qwebp 플러그인)·릴리즈 노트(이 버전 섹션)를 읽고, cv2 matchTemplate 한 번, 배포본이면 알림 mp3 불러오기(QMediaPlayer)·
블랙박스 ffmpeg -version까지(0.66.0 크기 줄이기 안전장치) 돌고 0으로 끝난다. 하나라도 안 되면 1(창이 없는 exe라 결과는 --self-check-out 파일에).
"""
from __future__ import annotations

import sys
from pathlib import Path

ARG = "--self-check"
OUT_ARG = "--self-check-out"
SAMPLE_FRAME = ("characters", "시엘", "stand_0.webp")
SAMPLE_SOUND = ("sounds", "타이머.mp3")
SOUND_WAIT_MS = 10000


def _check_cv2() -> str:
    """화면 판독 핵심(cv2.matchTemplate) 한 번 — 0.66.0 exe 크기 줄이기 뒤 cv2가 그대로 도는지."""
    import cv2
    import numpy as np

    image = np.zeros((20, 20), np.uint8)
    image[5:10, 5:10] = 255
    result = cv2.matchTemplate(image, image[3:12, 3:12].copy(), cv2.TM_SQDIFF)
    best = cv2.minMaxLoc(result)[2]
    if result.shape != (12, 12) or best != (3, 3):
        raise RuntimeError(f"cv2 matchTemplate 결과 이상: {result.shape} {best}")
    return f"cv2 matchTemplate: ok ({cv2.__version__})"


def _check_sound(path: Path) -> str:
    """알림 mp3 하나를 QMediaPlayer로 불러 봄(소리는 안 냄) — Qt 소리 플러그인·ffmpeg DLL이 그대로인지."""
    from PySide6.QtCore import QEventLoop, QTimer, QUrl
    from PySide6.QtMultimedia import QMediaPlayer

    player = QMediaPlayer()
    loop = QEventLoop()
    done = (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia,
            QMediaPlayer.MediaStatus.EndOfMedia, QMediaPlayer.MediaStatus.InvalidMedia)
    player.mediaStatusChanged.connect(lambda status: loop.quit() if status in done else None)
    player.errorOccurred.connect(lambda *_: loop.quit())
    QTimer.singleShot(SOUND_WAIT_MS, loop.quit)
    player.setSource(QUrl.fromLocalFile(str(path)))
    if player.mediaStatus() not in done and player.error() == QMediaPlayer.Error.NoError:
        loop.exec()
    status, error = player.mediaStatus(), player.error()
    player.setSource(QUrl())
    if error != QMediaPlayer.Error.NoError or status not in done[:3]:
        raise RuntimeError(f"mp3 불러오기 실패: {status.name} {error.name} {player.errorString()!r}")
    return f"sound mp3: {status.name}"


def _check_blackbox(base: Path) -> str:
    """블랙박스 ffmpeg 실행 파일이 있고 '-version'이 도는지(녹화는 안 함)."""
    import subprocess

    ffmpeg = base / "blackbox" / "ffmpeg.exe"
    if not ffmpeg.is_file():
        raise RuntimeError(f"블랙박스 ffmpeg 없음: {ffmpeg}")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    out = subprocess.run([str(ffmpeg), "-hide_banner", "-version"], capture_output=True, text=True, timeout=15,
                         creationflags=flags, check=True).stdout
    first = (out.splitlines() or [""])[0]
    if not first.startswith("ffmpeg version"):
        raise RuntimeError(f"블랙박스 ffmpeg 응답 이상: {first!r}")
    return f"blackbox ffmpeg: {first[:40]}"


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
        lines.append(_check_cv2())
        if paths.is_frozen():   # 배포본에서만(개발 환경엔 블랙박스 묶음이 없고 소리 백엔드가 다를 수 있음)
            lines.append(_check_sound(paths.resource_dir().joinpath(*SAMPLE_SOUND)))
            lines.append(_check_blackbox(Path(getattr(sys, "_MEIPASS", ""))))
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
