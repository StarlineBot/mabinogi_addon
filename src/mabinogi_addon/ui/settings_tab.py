"""설정 탭 (기획서 5.3).

일반 설정 + 게임 창 인식. (오버레이 배율은 각 버프/디버프 탭으로 이동, 알림음은
버프별 등록 사운드로 재생 — TTS 미사용.) 아직 설정 파일과 연결 안 한 항목도 있다.
"""

from __future__ import annotations

import time

import logging
from datetime import datetime

_log = logging.getLogger("mabinogi_addon.discord")
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QThread, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .palette import color
from .. import config, discord_auth, feature_access, paths
from ..system.window_watcher import WindowWatcher
from .widgets import checkbox, hint_label, section_label

# 테마 스와치 색(동그라미). 시스템=반반 그라데이션(라이트/다크 자동).
_THEME_SWATCH = {
    "system": (
        "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #f4f4f5, "
        "stop:0.5 #f4f4f5, stop:0.5 #2b2d31, stop:1 #2b2d31)"
    ),
    "light": "#f4f4f5",
    "dark": "#2b2d31",
}

# 번들 경로 사용(exe=_MEIPASS/assets). __file__ 기준은 frozen에서 어긋나 이미지가 안 뜬다.
_ASSETS = paths.resource_dir()
PROFILE_IMAGE = _ASSETS / "profile.png"  # 제작자 프로필(없으면 로고로 폴백)
LOGO_IMAGE = _ASSETS / "logo.png"
AVATAR_STYLE = "QToolButton { background: transparent; border: none; padding: 0; }"


def _circular(
    path: Path,
    size: int,
    border_width: int = 0,
    border_color: str | None = None,
) -> QPixmap | None:
    """이미지를 정사각 중앙 크롭 후 원형으로 잘라 size×size 픽스맵으로.

    border_width>0 이면 그 두께·색으로 원 테두리를 그린다(테두리는 안쪽으로 그려
    size 밖으로 새지 않게 함).
    """
    src = QPixmap(str(path))
    if src.isNull():
        return None
    # 테두리 두께만큼 이미지를 안으로 들여, 테두리가 이미지를 가리지 않게 한다.
    inner = max(1, size - 2 * border_width)
    src = src.scaled(
        inner, inner,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = (src.width() - inner) // 2
    y = (src.height() - inner) // 2
    src = src.copy(x, y, inner, inner)
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addEllipse(border_width, border_width, inner, inner)
    painter.setClipPath(clip)
    painter.drawPixmap(border_width, border_width, src)
    if border_width > 0 and border_color:
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPen

        painter.setClipping(False)
        pen = QPen(QColor(border_color))
        pen.setWidth(border_width)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        half = border_width / 2.0
        painter.drawEllipse(QRectF(half, half, size - border_width, size - border_width))
    painter.end()
    return out


def _checked(text: str, on: bool = True) -> QCheckBox:
    box = checkbox(text)
    box.setChecked(on)
    return box


# general 설정 키 ↔ 체크박스 라벨
_TRAY_MINIMIZE = "minimizeToTray"
_GRID_SNAP = "gridSnap"
_GRID_SIZES = list(config.GRID_SIZES)  # 격자 크기 선택지(px) — config가 단일 출처
_TRAY_START = "startInTray"
# 토스트 알림 위치 선택지(라벨, config 모서리 코드)
_TOAST_CORNER_CHOICES = [
    ("우측 하단", "br"),
    ("우측 상단", "tr"),
    ("좌측 하단", "bl"),
    ("좌측 상단", "tl"),
]


class _LoginThread(QThread):
    """디스코드 로그인(서버 경유, 브라우저 콜백 대기)을 백그라운드로. QThread라야 done 시그널이
    UI 스레드로 확실히 전달된다(일반 threading.Thread는 전달이 안 됐다)."""

    done = Signal(bool, str)  # (성공, 서명 확인된 토큰)

    def run(self) -> None:
        try:
            token = discord_auth.login()
        except Exception:  # noqa: BLE001 — 포트 사용 중·네트워크 오류 등
            token = None
        _log.info("워커: login() %s → UI로 전달", "성공" if token else "실패/None")
        self.done.emit(bool(token), token or "")


# 적용하면 앱이 바로 다시 켜진다는 안내(확인 창·서버 설정 물음 창 공용, 0.46.0).
RESTART_NOTICE = {
    "reset": "적용하려고 앱이 바로 다시 켜져요.",
    "import": "가져오면 앱이 바로 다시 켜져요.",
    "load": "불러오면 앱이 바로 다시 켜져요.",
}


class _ConfigExportThread(QThread):
    """Own enumeration, compression, atomic save and optional relay transport."""
    progress = Signal(str)
    done = Signal(bool, str)

    def __init__(self, destination, *, webhook=None, user=None, parent=None):
        super().__init__(parent)
        self.destination, self.webhook = destination, webhook
        self.user = dict(user) if user else None
        self.config_path = config.LOCAL_CONFIG_PATH

    def run(self):
        import tempfile
        from .. import settings_sync
        try:
            self.progress.emit('ZIP 준비 중…')
            if self.destination is not None:
                config.export_bundle(self.destination, path=self.config_path,
                                     cancelled=self.isInterruptionRequested)
                self.done.emit(True, '설정을 저장했어요.')
            else:
                limit = settings_sync.BACKUP_UPLOAD_BUDGET
                limits = config.BundleLimits(max_source_bytes=limit, max_zip_bytes=limit)
                with tempfile.TemporaryDirectory(prefix='mabi-settings-') as folder:
                    bundle = Path(folder) / 'settings.zip'
                    config.export_bundle(bundle, path=self.config_path, limits=limits,
                                         cancelled=self.isInterruptionRequested)
                    if self.isInterruptionRequested(): raise config.BundleCancelled('설정 내보내기를 취소했어요.')
                    self.progress.emit('릴레이 전송 중…')
                    settings_sync.send_config_backup_file(self.webhook, self.user['id'], bundle,
                        username=self.user.get('name'), cancelled=self.isInterruptionRequested,
                        upload_budget=limit)
                self.done.emit(True, '백업 릴레이가 파일을 접수했어요. 실제 DM 도착은 디스코드에서 확인해 주세요.')
        except config.BundleCancelled:
            self.done.emit(False, '설정 내보내기를 취소했어요.')
        except (OSError, ValueError) as exc:
            self.done.emit(False, f'설정 내보내기 실패: {exc}')
        except Exception as exc:
            _log.warning('설정 내보내기 실패 유형: %s', type(exc).__name__)
            self.done.emit(False, '설정 내보내기를 완료하지 못했어요.')


class SettingsTab(QWidget):
    # 로그인 상태가 바뀌면 메인이 받아 기능 노출(게이팅)을 갱신할 수 있게 알린다.
    login_changed = Signal()
    # 설정 가져오기/초기화 직후 메인에 알려, 종료 시 낡은 상태로 덮어쓰지 않게 한다.
    config_imported = Signal()
    # 적용 뒤 앱 다시 켜기 요청(제목, 적용 문구) — 메인이 정상 종료 경로로 정리한 뒤 자기 자신을 다시 실행(0.46.0).
    restart_requested = Signal(str, str)
    # 알림 목소리 팩 변경 → 메인이 실행 중 재생기들을 새 팩으로 갱신(바로 적용).
    voice_pack_changed = Signal()
    pause_hotkey_changed = Signal(tuple)  # 오버레이 정지 단축키(수식, 키) — 메인이 관찰 조합을 바로 바꿈
    # '앱 둘러보기 다시 열기' → 메인이 온보딩 투어를 다시 실행.
    replay_tour = Signal()
    reopen_setup = Signal()
    reopen_guide = Signal()
    game_registered = Signal()
    game_registration_finished = Signal(bool)
    theme_changed = Signal()  # 테마 변경 → 메인이 탭 등 테마색 재적용

    def __init__(self, watcher: WindowWatcher) -> None:
        super().__init__()
        self._watcher = watcher
        self._detect_deadline = 0.0
        self._detect_rejected = ""
        self._detect_timer: QTimer | None = None
        self._detect_clock = time.monotonic
        self._login_thread: _LoginThread | None = None
        self._export_thread: _ConfigExportThread | None = None
        self._export_closing = False
        self._export_result = None
        self._diag_future = None
        self._diag_done = None
        self._diag_closing = False
        self._diag_minimized = False
        self._diag_poll = QTimer(self)
        self._diag_poll.setInterval(100)
        self._diag_poll.timeout.connect(self._poll_diagnostic)
        self._diag_countdown = QTimer(self)
        self._diag_countdown.setSingleShot(True)
        self._diag_countdown.timeout.connect(self._do_diag_capture)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(12)
        v.addWidget(self._creator_header())
        # 제작자 잡담은 항상 켬(안내·도움말 명세 13.6): '제작자 잡담 사용' 체크는 숨기고, 예전에 끈 사용자(creatorDialogue=false)도
        # 켜진 것으로 다룬다. 잡담 연결(CreatorDialogue.set_enabled)이 이 체크를 보므로 위젯은 숨긴 채 켜 둔다. 소리 체크만 남기고 항상 조작 가능.
        self.dialogue_enabled = _checked("제작자 잡담 사용", True)
        self.dialogue_enabled.hide()
        self.dialogue_sound_enabled = _checked("잡담 소리 사용", config.load_general_flag("creatorDialogueSound", True))
        self.dialogue_sound_enabled.setToolTip("잡담이 표시될 때 알림음을 50% 볼륨으로 재생해요.")
        self.dialogue_sound_enabled.toggled.connect(lambda on: config.save_general_flag("creatorDialogueSound", on))
        dialogue_row = QHBoxLayout()
        dialogue_row.setSpacing(16)
        dialogue_row.addWidget(self.dialogue_sound_enabled)
        dialogue_row.addStretch()
        v.addLayout(dialogue_row)
        v.addWidget(self._inquiry_button())
        v.addWidget(self._discord_group())
        v.addWidget(self._backup_group())
        v.addWidget(self._general_group())
        v.addWidget(self._theme_group())
        v.addWidget(self._game_group())
        # 0.25.0(앱 문구 명세 10절): 평소 볼 필요 없는 오류 신고용 진단은 맨 아래 접힌 구역(보이는 조건은 그대로)
        self.diagnostics_body = QWidget()
        diagnostics = QVBoxLayout(self.diagnostics_body)
        diagnostics.setContentsMargins(0, 0, 0, 0)
        diagnostics.setSpacing(12)
        diagnostics.addWidget(self._diag_button())
        diagnostics.addWidget(self._autofind_diagnostic_group())
        from .settings_layout import disclosure
        self.diagnostics_toggle = disclosure("진단 · 오류 신고용 자료", self.diagnostics_body, v)
        # 자동 찾기 진단(제작자, 맨 아래 접힘 — first-use-v3 4.1): 항목별 상태·처음 찾기 시간·찾은 자리 보기
        self._autofind_v2_body = QWidget()
        self._autofind_v2_slot = QVBoxLayout(self._autofind_v2_body)
        self._autofind_v2_slot.setContentsMargins(0, 0, 0, 0)
        self.autofind_v2_toggle = disclosure("진단 · 자동 찾기", self._autofind_v2_body, v)
        self.autofind_v2_toggle.hide()  # 제작자에게만(attach_autofind_v2)
        self._refresh_diag()
        v.addStretch(1)

    def _autofind_diagnostic_group(self) -> QGroupBox:
        box = QGroupBox("자동 찾기 진단")
        layout = QVBoxLayout(box)
        row = QHBoxLayout()
        self._diag_runs = QComboBox()
        self._diag_runs.setMinimumWidth(0)
        self._diag_runs.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._diag_runs.currentIndexChanged.connect(self._selected_diagnostic)
        row.addWidget(self._diag_runs, 1)
        self._diag_refresh = QToolButton()
        self._diag_refresh.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_BrowserReload))
        self._diag_refresh.setToolTip("진단 목록 새로 고침")
        self._diag_refresh.clicked.connect(self._refresh_diagnostics)
        row.addWidget(self._diag_refresh)
        self._diag_zip = QPushButton("ZIP 저장")
        self._diag_zip.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self._diag_zip.setToolTip("원본 화면이 포함돼요. 공유 전 개인정보가 보이는지 확인하세요.")
        self._diag_zip.setEnabled(False)
        self._diag_zip.clicked.connect(self._export_diagnostic)
        row.addWidget(self._diag_zip)
        layout.addLayout(row)
        self._diag_status = QLabel("기록 없음")
        self._diag_status.setWordWrap(True)
        layout.addWidget(self._diag_status)
        return box

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._diag_closing and not self._diag_minimized and self._diag_future is None:
            self._refresh_diagnostics()

    def _diagnostic_job(self, fn, args, done) -> None:
        from ..autofind_diagnostics import store
        if self._diag_closing or self._diag_future is not None:
            raise RuntimeError("진단 작업이 이미 진행 중입니다")
        self._diag_future = store().io.submit(fn, *args)
        self._diag_done = done
        self._diag_btn.setEnabled(False)
        self._diag_refresh.setEnabled(False)
        self._diag_zip.setEnabled(False)
        self._diag_status.setText("처리 중...")
        self._diag_poll.start()

    def _poll_diagnostic(self) -> None:
        if self._diag_future is None or not self._diag_future.done():
            return
        self._diag_poll.stop()
        future, done = self._diag_future, self._diag_done
        self._diag_future = self._diag_done = None
        self._diag_btn.setEnabled(True)
        self._diag_refresh.setEnabled(True)
        self._diag_zip.setEnabled(self._diag_runs.currentData() is not None)
        self._selected_diagnostic()
        try:
            result, error = future.result(), None
        except Exception as exc:
            result, error = None, exc
        done(result, error)

    def _refresh_diagnostics(self) -> None:
        from ..autofind_diagnostics import store
        if self._diag_future is None:
            self._diagnostic_job(store().refresh, (), self._diagnostics_loaded)

    def _diagnostics_loaded(self, records, error) -> None:
        if error is not None:
            self._diag_status.setText(f"목록 읽기 실패: {error}")
            return
        current = self._diag_runs.currentData()
        self._diag_runs.blockSignals(True)
        self._diag_runs.clear()
        labels = {"buff": "버프", "debuff": "디버프", "boss": "보스", "stat_bars": "체력바",
                  "tuarim": "투아림", "skillbar": "단축바", "resources": "도르카·투아림 공통", 'halo_timer':'1분 헤일로'}
        selected = 0
        for i, record in enumerate(records):
            meta = record.metadata
            timestamp = datetime.fromisoformat(meta["started_at"]).astimezone()
            when = timestamp.strftime("%m-%d %H:%M:%S") + f".{timestamp.microsecond // 1000:03d}"
            state = "성공" if meta["success"] else "실패"
            if record.storage_error or meta.get("image_errors") or meta.get("input_error") or meta.get("asset_error"):
                state += " · 저장 오류"
            self._diag_runs.addItem(f"{when} · {labels.get(meta['feature'], meta['feature'])} · {state}", record)
            self._diag_runs.setItemData(i, f"{meta['started_at']}\n{record.id}", Qt.ItemDataRole.ToolTipRole)
            if current is not None and current.id == record.id:
                selected = i
        self._diag_runs.setCurrentIndex(selected)
        self._diag_runs.blockSignals(False)
        self._selected_diagnostic()

    def _selected_diagnostic(self) -> None:
        record = self._diag_runs.currentData()
        self._diag_zip.setEnabled(record is not None and self._diag_future is None)
        if record is None:
            self._diag_status.setText("기록 없음")
        elif record.storage_error:
            self._diag_status.setText(f"로컬 저장 실패: {record.storage_error}")
        elif record.metadata.get("image_errors") or record.metadata.get("input_error") or record.metadata.get("asset_error"):
            self._diag_status.setText("PNG 누락: " + str(record.metadata.get("input_error") or record.metadata.get("asset_error") or record.metadata["image_errors"]))
        elif record.metadata["failure_stage"]:
            stages = {"capture": "화면 캡처", "detector_setup": "검출 준비", "detect": "검출"}
            stage = record.metadata["failure_stage"]
            self._diag_status.setText(f"실패 단계: {stages.get(stage, stage)}")
        else:
            self._diag_status.setText("검출 성공")

    def _export_diagnostic(self) -> None:
        from ..autofind_diagnostics import store
        record = self._diag_runs.currentData()
        if record is None:
            return
        filename, _ = QFileDialog.getSaveFileName(self, "진단 ZIP 저장", f"autofind_{record.id}.zip", "ZIP (*.zip)")
        if filename:
            path = Path(filename)
            if path.suffix.lower() != ".zip":
                path = path.with_suffix(".zip")
            self._diagnostic_job(store().export, (record, path), self._diagnostic_exported)

    def _diagnostic_exported(self, path, error) -> None:
        if error is not None:
            self._diag_status.setText(f"ZIP 저장 실패: {error}")
            QMessageBox.warning(self, "진단 ZIP", f"저장하지 못했어요.\n{error}")
        else:
            self._diag_status.setText(f"ZIP 저장 완료: {path}")

    def shutdown(self) -> None:
        self._export_closing = True
        if self._export_thread is not None:
            self._export_thread.requestInterruption()
        self._diag_closing = True
        self._diag_countdown.stop()
        self._diag_poll.stop()
        if self._diag_future is not None:
            self._diag_future.cancel()
        self._diag_future = self._diag_done = None

    def _backup_group(self) -> QGroupBox:
        box = QGroupBox("설정 백업")
        v = QVBoxLayout(box)
        row = QHBoxLayout()
        export_btn = self._file_export_btn = QPushButton("설정 내보내기")
        export_btn.clicked.connect(self._on_export_config)
        import_btn = self._import_btn = QPushButton("설정 가져오기")
        import_btn.clicked.connect(self._on_import_config)
        row.addWidget(export_btn)
        row.addWidget(import_btn)
        v.addLayout(row)
        v.addWidget(
            hint_label(
                "설정과 등록한 버프·디버프 아이콘까지 하나의 zip으로 저장/불러와요"
                "(다른 PC로 이동·백업).\n가져오면 앱을 다시 시작해 전부 반영해요."
            )
        )

        # 디스코드로 내보내기: 봇이 백업 파일을 내 DM으로 보내준다(로그인 필요).
        self._dm_export_btn = QPushButton("디스코드로 내보내기 (DM)")
        self._dm_export_btn.clicked.connect(self._on_export_discord)
        v.addWidget(self._dm_export_btn)
        v.addWidget(
            hint_label(
                "로그인한 계정으로 섯다라인 봇이 백업 파일을 DM으로 보내요.\n"
                "다른 PC에서 그 파일을 받아 '설정 가져오기'로 적용하세요."
            )
        )

        v.addSpacing(12)
        reset_btn = self._reset_btn = QPushButton("설정 초기화")
        from .settings_layout import danger_style
        reset_btn.setStyleSheet(danger_style())
        reset_btn.clicked.connect(self._on_reset_config)
        v.addWidget(reset_btn)
        v.addWidget(
            hint_label("모든 설정을 지우고 처음 상태로 되돌려요(되돌릴 수 없음).")
        )
        self._refresh_dm_export()
        return box

    def _refresh_dm_export(self) -> None:
        """로그인 상태에 따라 'DM 내보내기' 버튼 활성/비활성."""
        if hasattr(self, "_dm_export_btn"):
            logged_in = feature_access.is_logged_in()
            self._dm_export_btn.setEnabled(logged_in and not self._export_busy() and not self._export_closing)
            self._dm_export_btn.setToolTip(
                "" if logged_in else "먼저 디스코드 로그인이 필요해요"
            )

    def _export_busy(self):
        return self._export_thread is not None

    def prepare_close(self):
        self._export_closing = True
        worker = self._export_thread
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            return False
        return True

    def _start_export(self, destination, *, webhook=None, user=None):
        if self._export_busy() or self._export_closing: return
        self._export_result = None
        worker = self._export_thread = _ConfigExportThread(destination, webhook=webhook,user=user,parent=QApplication.instance())
        for button in (self._file_export_btn,self._dm_export_btn,self._import_btn,self._reset_btn):
            button.setEnabled(False)
        self._export_progress('ZIP 준비 중…')
        worker.progress.connect(self._export_progress)
        worker.done.connect(self._export_done)
        worker.finished.connect(self._export_finished)
        worker.finished.connect(worker.deleteLater)
        self.destroyed.connect(worker.requestInterruption)
        worker.start()

    def _export_progress(self, text):
        worker = self._export_thread
        if worker is None or self._export_closing: return
        button = self._file_export_btn if worker.destination is not None else self._dm_export_btn
        button.setText(text)

    def _export_done(self, ok, message):
        self._export_result = (ok,message)

    def _export_finished(self):
        worker = self._export_thread
        if worker is None: return
        self._export_thread = None
        result, self._export_result = self._export_result, None
        if self._export_closing: return
        self._file_export_btn.setText('설정 내보내기')
        self._dm_export_btn.setText('디스코드로 내보내기 (DM)')
        for button in (self._file_export_btn,self._import_btn,self._reset_btn): button.setEnabled(True)
        self._refresh_dm_export()
        if worker.user is not None:
            current = feature_access.current_user()
            if current is None or current.get('id') != worker.user.get('id'): return
        if result is not None:
            ok, message = result
            title = '설정 내보내기' if worker.destination is not None else '디스코드로 내보내기'
            (QMessageBox.information if ok else QMessageBox.warning)(self,title,message)

    def _on_export_discord(self):
        if self._export_busy() or self._export_closing: return
        user = feature_access.current_user()
        if user is None:
            QMessageBox.information(self,'디스코드로 내보내기','먼저 디스코드 로그인을 해 주세요.')
            return
        webhook = config.get_config_webhook_url()
        if not webhook:
            QMessageBox.warning(self,'디스코드로 내보내기','설정 백업 채널이 구성되지 않았어요.')
            return
        self._start_export(None,webhook=webhook,user=user)

    def _on_export_config(self):
        if self._export_busy() or self._export_closing: return
        path, _ = QFileDialog.getSaveFileName(self,'설정 내보내기','섯다라인_애드온_설정.zip','설정 백업 (*.zip)')
        if path and not self._export_busy() and not self._export_closing:
            self._start_export(Path(path))

    def _on_import_config(self) -> None:
        if self._export_busy() or self._export_closing: return
        path, _ = QFileDialog.getOpenFileName(
            self, "설정 가져오기", "", "설정 백업 (*.zip *.json)"
        )
        if not path:
            return  # 파일 고르기 취소 = 아무것도 안 함
        if not self._confirm_restart("설정 가져오기",
                                     f"'{Path(path).name}'의 설정을 가져와요.\n{RESTART_NOTICE['import']}",
                                     "가져오고 다시 켜기"):
            return
        try:
            config.import_bundle(Path(path))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "설정 가져오기", f"불러오기 실패: {exc}")
            return
        self._applied_restart("설정 가져오기", "설정을 가져왔어요.")

    def _on_reset_config(self) -> None:
        if self._export_busy() or self._export_closing: return
        if not self._confirm_restart("설정 초기화",
                                     f"모든 설정을 지우고 처음 상태로 되돌려요.\n{RESTART_NOTICE['reset']}",
                                     "초기화하고 다시 켜기"):
            return  # 취소·X·Esc = 초기화 자체를 안 함
        try:
            config.reset_config()
        except OSError as exc:
            QMessageBox.warning(self, "설정 초기화", f"초기화 실패: {exc}")
            return
        self._applied_restart("설정 초기화", "설정을 초기화했어요.")

    def _confirm_restart(self, title: str, text: str, ok_label: str) -> bool:
        """'다시 켜져요'를 미리 알리는 확인 창. [ok_label] [취소] — 취소·X·Esc는 False."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(title)
        box.setText(text)
        ok = box.addButton(ok_label, QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is ok

    def _applied_restart(self, title: str, msg: str) -> None:
        """가져오기·초기화·서버 설정 불러오기 적용 직후: 종료 때 덮어쓰기·동기화 올리기를 막고(config_imported),
        메인에 다시 켜기를 요청한다. 메인은 트레이 '종료'와 같은 정리 뒤 자기 자신을 다시 실행한다
        (업데이트 재실행과 같은 길 — _MEI 상속을 끊어 onefile 자가 재실행 문제를 피함)."""
        self.config_imported.emit()
        self.restart_requested.emit(title, msg)

    # ---- 계정(서버 경유 로그인 + 설정 동기화, 계정 관리 명세 3.2·3.3) ----
    def _discord_group(self) -> QGroupBox:
        box = QGroupBox("계정")
        v = QVBoxLayout(box)
        row = QHBoxLayout()
        self._login_status = QLabel("")
        row.addWidget(self._login_status)
        row.addStretch(1)
        self._login_btn = QPushButton("")
        self._login_btn.clicked.connect(self._on_login_clicked)
        row.addWidget(self._login_btn)
        v.addLayout(row)
        self._sync_check = _checked("설정 동기화", True)
        self._sync_check.setToolTip("로그인한 PC끼리 설정을 맞춰요. 바뀌면 30초 뒤와 앱을 끌 때 올려요.\n"
                                    "오버레이 위치는 화면 해상도가 같을 때만 따라가요.")
        self._sync_check.toggled.connect(self._on_sync_toggled)
        v.addWidget(self._sync_check)
        self._sync_status = hint_label("")
        v.addWidget(self._sync_status)
        v.addWidget(hint_label("로그인하면 다른 PC에서도 같은 설정을 쓰고, 문의 답변을 디스코드로 받을 수 있어요."))
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(30_000)  # '마지막 동기화: n분 전'만 다시 씀(통신 없음)
        self._sync_timer.timeout.connect(self._refresh_sync_status)
        self._sync_timer.start()
        self._account = None
        self._refresh_login()
        return box

    def attach_account(self, controller) -> None:
        """앱이 계정 일(서버) 담당을 연결 — 로그인·로그아웃·동기화 상태."""
        self._account = controller
        controller.changed.connect(self._refresh_login)
        controller.logged_out.connect(self._on_server_logged_out)
        self._refresh_login()

    def _refresh_login(self) -> None:
        user = feature_access.current_user()
        worker = self._export_thread
        if worker is not None and worker.user is not None and (user is None or user.get('id') != worker.user.get('id')):
            worker.requestInterruption()
        if hasattr(self, "guide_btn"):
            self.guide_btn.setVisible(True)
        if user:
            self._login_status.setText(f"로그인됨: {user['name']}")
            self._login_status.setStyleSheet(f"color:{color('ok')};")
            self._login_btn.setText("로그아웃")
        else:
            self._login_status.setText("로그인하지 않음")
            self._login_status.setStyleSheet(f"color:{color('muted')};")
            self._login_btn.setText("디스코드로 로그인")
        from .. import cloud_sync
        self._sync_check.blockSignals(True)
        self._sync_check.setChecked(cloud_sync.enabled(config._read_local_config()))
        self._sync_check.blockSignals(False)
        self._sync_check.setVisible(user is not None)  # 비로그인: 동기화 줄 없이 안내 한 줄만
        self._sync_status.setVisible(user is not None)
        self._refresh_sync_status()
        self._refresh_dm_export()  # 로그인 상태에 맞춰 DM 내보내기 버튼 갱신
        self._refresh_diag()  # 진단 스냅샷(디버깅)도 로그인 시에만 노출

    def _refresh_sync_status(self) -> None:
        label = getattr(self, "_sync_status", None)
        if label is None:
            return
        label.setText(sync_status_text(feature_access.is_logged_in(), self._sync_check.isChecked(), self._account))

    def _on_sync_toggled(self, on: bool) -> None:
        if self._account is not None:
            self._account.set_sync_enabled(on)
        else:
            from .. import cloud_sync
            cloud_sync.save_record(enabled=bool(on))
        self._refresh_sync_status()

    def _on_server_logged_out(self) -> None:
        self._refresh_login()
        self.login_changed.emit()

    def _on_login_clicked(self) -> None:
        if feature_access.is_logged_in():
            if self._account is not None:
                self._account.logout()
            else:
                config.clear_discord_user()
            self._refresh_login()
            self.login_changed.emit()
            return
        self._login_btn.setEnabled(False)
        self._login_status.setText("브라우저에서 디스코드 승인을 진행하세요…")
        self._login_status.setStyleSheet(f"color:{color('muted')};")
        self._login_thread = _LoginThread(self)
        self._login_thread.done.connect(self._on_login_done)
        self._login_thread.start()

    def _on_login_done(self, ok: bool, token: str) -> None:
        _log.info("UI 로그인 결과 수신: ok=%s", ok)
        self._login_btn.setEnabled(True)
        if ok:
            try:
                if self._account is not None:
                    self._account.logged_in(token)  # 저장 + 동기화 시작
                else:
                    config.save_account_token(token)
            except Exception as exc:  # noqa: BLE001 — 저장 실패도 UI엔 알림
                _log.warning("토큰 저장 실패: %r", exc)
                self._login_status.setText("로그인됐지만 저장 실패 — 다시 시도하세요.")
                self._login_status.setStyleSheet(f"color:{color('warn')};")
                return
        else:
            self._login_status.setText(discord_auth.ERROR_TEXT.get(discord_auth.last_error[0], "로그인하지 못했어요 — 다시 시도해 주세요."))
            self._login_status.setStyleSheet(f"color:{color('warn')};")
            return
        self._refresh_login()
        self.login_changed.emit()

    # ---- 제작자 헤더 + 문의하기 ----
    def _creator_header(self) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(4, 4, 4, 0)
        row.setSpacing(10)

        avatar = QToolButton()
        self.creator_avatar = avatar
        avatar.setAutoRaise(True)
        avatar.setStyleSheet(AVATAR_STYLE)
        avatar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        avatar.setToolTip("잡담")
        avatar.setFixedSize(48, 48)
        avatar.setIconSize(QSize(48, 48))
        # 제작자 아이콘: 굵은 테두리(RGB 58,7,41 = #3A0729).
        pm = _circular(PROFILE_IMAGE, 48, 3, color('brand')) or _circular(
            LOGO_IMAGE, 48, 3, color('brand')
        )
        if pm is not None:
            avatar.setIcon(QIcon(pm))
        else:
            avatar.setText("👤")
            avatar.setStyleSheet(AVATAR_STYLE + "QToolButton { font-size:28px; }")
        row.addWidget(avatar)

        col = QVBoxLayout()
        col.setSpacing(2)
        # 버전은 상단 타이틀바에 이미 노출되므로 제작자 줄에서는 뺀다.
        name = QLabel(f"제작자: {config.CREATOR_NAME}")
        name.setStyleSheet("font-size:15px; font-weight:700;")
        desc = QLabel(
            "개인개발용 마비노기 애드온이에요.\n"
            "건의사항이나 필요한 기능은 아래 문의하기 버튼 혹은 "
            "하프서버 Starline 에게 문의해 주세요."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet(f"color:{color('muted')}; font-size:11px;")
        col.addWidget(name)
        col.addWidget(desc)
        from .widgets import NEXON_CREDIT, VOICE_CREDIT, credit_label
        col.addWidget(credit_label(f"{NEXON_CREDIT}\n{VOICE_CREDIT}"))
        row.addLayout(col, 1)
        return box

    def _inquiry_button(self) -> QPushButton:
        btn = QPushButton("문의하기")
        btn.setToolTip("문제 신고·기능 요청·기타 문의를 보내요. 문제 신고는 필요한 화면 자료를 자동으로 모아 함께 보내요")
        btn.clicked.connect(self._open_inquiry)
        return btn

    def _open_inquiry(self) -> None:
        """문의하기(문의 일원화 6.2 — 앱 크기 새 창). 메인 창이 회차 하나를 들고 있어 다시 누르면 앞으로 가져온다."""
        opener = getattr(self.window(), "open_inquiry", None)
        if opener is not None:
            opener()
            return
        from .inquiry_window import InquiryWindow
        self._inquiry_window = InquiryWindow()
        self._inquiry_window.show()

    def _diag_button(self) -> QPushButton:
        # 디버깅용 도구 → 디스코드 로그인 사용자에게만 노출(설명 없이 쓰기 어려움).
        btn = QPushButton("진단 스냅샷 저장 (시간·% 오류 신고용)")
        btn.setToolTip(
            "지금 설정된 버프·디버프·투아림 영역을 그대로 캡처해 PNG로 저장해요.\n"
            "시간/% 가 틀리게 읽힐 때, 저장된 파일을 제작자에게 보내면 원인을 찾아요."
        )
        btn.clicked.connect(self._on_diag_snapshot)
        self._diag_btn = btn
        self._refresh_diag()
        return btn

    def _refresh_diag(self) -> None:
        """진단 · 오류 신고용 자료는 제작자만(문의 일원화 6.3 — 일반·로그인 사용자는 문의하기로 자료를 보낸다)."""
        from .. import feature_access
        allowed = feature_access.is_creator()
        if hasattr(self, "_diag_btn"):
            self._diag_btn.setVisible(allowed)
        toggle = getattr(self, "diagnostics_toggle", None)
        if toggle is not None:
            toggle.setVisible(allowed)
            if not allowed and toggle.isChecked():
                toggle.setChecked(False)

    def _on_diag_snapshot(self) -> None:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QMessageBox

        if self._diag_minimized or self._diag_future is not None:
            return
        # 바로 캡처하면 앱 창이 게임 영역을 덮어 '어두운 화면'이 찍힌다.
        # 앱을 잠시 최소화하고 몇 초 뒤 캡처해, 그 사이 게임을 맨 앞으로 두게 한다.
        if QMessageBox.question(
            self, "진단 스냅샷",
            "게임에서 버프창(남은시간)이 보이게 띄워 주세요.\n\n"
            "'확인'을 누르면 이 앱이 잠시 최소화되고 5초 뒤 자동으로 캡처해요.\n"
            "그 사이 게임 화면을 맨 앞으로 두세요.",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Ok:
            return
        self._diag_was_maximized = self.window().isMaximized()
        self._diag_minimized = True
        self._diag_btn.setEnabled(False)
        self.window().showMinimized()
        self._diag_countdown.start(5000)

    def _do_diag_capture(self) -> None:
        from .diag_capture import diagnostic_regions, save_diagnostic
        try:
            regions = diagnostic_regions()
            self._diagnostic_job(save_diagnostic, (regions,), self._diag_captured)
        except Exception as exc:
            self._diag_captured(None, exc)

    def _restore_diagnostic_window(self) -> None:
        win = self.window()
        if getattr(self, "_diag_was_maximized", False):
            win.showMaximized()
        else:
            win.showNormal()
        win.raise_()
        win.activateWindow()
        self._diag_minimized = False
        self._diag_btn.setEnabled(True)

    def _diag_captured(self, result, error) -> None:
        try:
            try:
                message = result.message() if error is None else f"진단 수집에 실패했어요.\n{type(error).__name__}: {error}"
            except Exception as exc:
                error = exc
                message = f"진단 결과를 읽지 못했어요.\n{type(exc).__name__}: {exc}"
        finally:
            self._restore_diagnostic_window()
        if error is not None or not result.saved:
            QMessageBox.warning(self, "진단 스냅샷", message)
            return
        box = QMessageBox(self)
        box.setWindowTitle("진단 스냅샷")
        box.setText(message)
        open_btn = box.addButton("폴더 열기", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("닫기", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is open_btn:
            paths.open_folder(result.directory)

    def _on_grid_size_changed(self, px: int) -> None:
        idx = self._grid_size.findData(px)
        if idx >= 0 and idx != self._grid_size.currentIndex():
            self._grid_size.blockSignals(True)
            self._grid_size.setCurrentIndex(idx)
            self._grid_size.blockSignals(False)

    def _on_grid_snap(self, on: bool) -> None:
        config.save_general_flag(_GRID_SNAP, on)
        if not on:  # 11-05: 끄면 남아 있던 격자 안내선도 바로 숨긴다
            from . import grid
            grid.hide_guide()

    def _theme_group(self) -> QGroupBox:
        from .theme import THEME_LABELS, THEMES

        box = QGroupBox("테마")
        v = QVBoxLayout(box)
        row = QHBoxLayout()
        row.setSpacing(18)
        self._theme_btns: dict[str, QPushButton] = {}
        grp = QButtonGroup(self)
        grp.setExclusive(True)
        cur = config.load_theme()
        for name in THEMES:
            col = QVBoxLayout()
            col.setSpacing(4)
            btn = QPushButton()
            btn.setCheckable(True)
            btn.setChecked(name == cur)
            btn.setFixedSize(24, 24)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, n=name: self._on_theme_pick(n))
            grp.addButton(btn)
            self._theme_btns[name] = btn
            lbl = QLabel(THEME_LABELS[name])
            lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(lbl)
            cell = QWidget()
            cell.setLayout(col)
            row.addWidget(cell)
        row.addStretch(1)
        v.addLayout(row)
        v.addWidget(hint_label("‘시스템’을 선택하면 Windows 테마 설정을 따라가요. 기본 테마는 다크예요."))
        # 개인화 패널(테마 개인화 명세 3절): '개인화'를 골랐을 때만 열린다. 다른 테마로 바꿔도 값은 남긴다.
        from .theme_panel import CustomThemePanel
        self.custom_panel = CustomThemePanel(config.load_custom_theme())
        self.custom_panel.preview.connect(lambda values: self._apply_theme("custom", values, save=False))
        self.custom_panel.commit.connect(lambda values: self._apply_theme("custom", values, save=True))
        self.custom_panel.cancel_preview.connect(lambda: self._apply_theme("custom", config.load_custom_theme(), save=False))
        self.custom_panel.setVisible(cur == "custom")
        v.addWidget(self.custom_panel)
        self._sync_theme_swatches(cur)
        return box

    def _style_swatch(self, btn: QPushButton, name: str, selected: bool) -> None:
        if name == "custom":  # 무지개 원뿔 그라데이션(크기·선택 테두리는 다른 동그라미와 같다)
            from .theme_panel import rainbow_style
            btn.setText("✓" if selected else "")
            btn.setStyleSheet(rainbow_style(selected))
            return
        bg = _THEME_SWATCH[name]
        border = (
            f"2px solid {color('accent')}" if selected else "1px solid #6b6e76"
        )
        btn.setText("✓" if selected else "")
        btn.setStyleSheet(
            "QPushButton {"
            f" background: {bg}; border: {border}; border-radius: 12px;"
            f" color: {color('accent')}; font-size: 12px; font-weight: 900;"
            " }"
        )

    def _sync_theme_swatches(self, selected: str) -> None:
        for name, btn in self._theme_btns.items():
            btn.setChecked(name == selected)
            self._style_swatch(btn, name, name == selected)

    def _on_theme_pick(self, name: str) -> None:
        config.save_theme(name)
        self._apply_theme(name, config.load_custom_theme() if name == "custom" else None, save=False)
        self.custom_panel.setVisible(name == "custom")
        if name == "custom":
            self.custom_panel.set_values(config.load_custom_theme())

    def _apply_theme(self, name: str, values: dict | None, *, save: bool) -> None:
        """테마를 바꾸고 화면 전체를 바로 다시 칠한다(테마 개인화 명세 6절 — 재시작 없이).

        이름 색을 쓰는 스타일은 옛 값 → 새 값으로 바꿔 끼우고(palette.restyle), 틀·탭·홈은 theme_changed로 다시 만든다.
        save: 개인화 값을 저장(프리셋·내용 칸·되돌리기·직접 고르기 '적용'). 미리보기·취소는 저장하지 않는다.
        """
        from PySide6.QtWidgets import QApplication
        from . import palette
        from .home_page import HomePage
        from .theme import apply_theme

        if save and values is not None:
            config.save_custom_theme(values)
        before = palette.snapshot()
        apply_theme(name, values)
        after = palette.snapshot()

        def outside_home(widget):  # 홈은 자기 색 표로, 틀(중앙 위젯)은 메인 창이 통째로 다시 칠한다
            if widget.objectName() == "appCentral":
                return False
            while widget is not None:
                if isinstance(widget, HomePage):
                    return False
                widget = widget.parentWidget()
            return True
        palette.restyle(before, after, [w for w in QApplication.allWidgets() if outside_home(w)])
        self._sync_theme_swatches(config.load_theme())
        self.custom_panel.refresh()
        self.theme_changed.emit()  # 메인이 탭·틀·홈 등 테마색 재적용

    def _change_pause_hotkey(self) -> None:
        """오버레이 정지 단축키 변경 — 블랙박스 저장 단축키 변경 창을 같이 씀(같은 규칙, 블랙박스 조합과 겹치면 막음)."""
        from .. import pause_hotkey
        from .blackbox_hotkey_dialog import HotkeyDialog
        blackbox = pause_hotkey.blackbox_hotkey(config.load_blackbox_preferences())
        dialog = HotkeyDialog(config.load_pause_hotkey(), self, title="오버레이 정지 단축키 변경",
                              default=pause_hotkey.DEFAULT, taken=[(blackbox, pause_hotkey.TAKEN_BY_BLACKBOX)])
        accepted = dialog.exec()
        chosen = dialog.result_hotkey if accepted else None
        dialog.deleteLater()
        if chosen is None:
            return
        self._set_pause_hotkey(chosen)

    def _set_pause_hotkey(self, chosen) -> None:
        from ..blackbox_shortcut import hotkey_text
        config.save_pause_hotkey(chosen)
        self.pause_hotkey_label.setText(hotkey_text(*chosen))
        self.pause_hotkey_changed.emit(tuple(chosen))

    def attach_autofind_v2(self, section) -> None:
        """제작자에게만: 맨 아래 접힌 '진단 · 자동 찾기' 구역."""
        self._autofind_v2_slot.addWidget(section)
        self.autofind_v2_section = section
        self.autofind_v2_toggle.show()

    def _general_group(self) -> QGroupBox:
        from ..system import autostart

        box = QGroupBox("일반")
        v = QVBoxLayout(box)
        v.addWidget(section_label("실행·종료"))
        # 체크 상태는 저장된 '의도' 기준(없으면 현재 작업 상태를 이어받음).
        intent = config.load_autostart_intent()
        if intent is None:
            intent = autostart.is_enabled()
        self._autostart = _checked("Windows 시작 시 자동 실행", intent)
        self._autostart.setEnabled(autostart.available())
        if not autostart.available():
            self._autostart.setToolTip("Windows에서만 사용할 수 있어요")
        self._autostart.toggled.connect(self._on_autostart_toggled)
        v.addWidget(self._autostart)

        self._start_tray = _checked(
            "실행 시 트레이로 시작", config.load_general_flag(_TRAY_START, False)
        )
        self._start_tray.toggled.connect(
            lambda on: config.save_general_flag(_TRAY_START, on)
        )
        v.addWidget(self._start_tray)

        self._min_tray = _checked(
            "닫기(X) 버튼을 누르면 트레이로 최소화",
            config.load_general_flag(_TRAY_MINIMIZE, True),
        )
        self._min_tray.toggled.connect(
            lambda on: config.save_general_flag(_TRAY_MINIMIZE, on)
        )
        v.addWidget(self._min_tray)


        v.addSpacing(8)
        v.addWidget(section_label("오버레이 배치"))
        self._grid_snap = _checked(
            "오버레이 격자 맞춤 (이동 시 칸에 딱 맞춤)",
            config.load_general_flag(_GRID_SNAP, False),
        )
        self._grid_snap.toggled.connect(self._on_grid_snap)
        v.addWidget(self._grid_snap)

        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("격자 크기"))
        self._grid_size = QComboBox()
        for px in _GRID_SIZES:
            self._grid_size.addItem(f"{px} px", px)
        cur = config.load_grid_size()
        idx = _GRID_SIZES.index(cur) if cur in _GRID_SIZES else _GRID_SIZES.index(32)
        self._grid_size.setCurrentIndex(idx)
        from . import grid as _grid
        self._grid_size.currentIndexChanged.connect(
            lambda _i: _grid.set_size(self._grid_size.currentData())
        )
        _grid.size_notifier().changed.connect(self._on_grid_size_changed)  # 화면 편집 패널에서 바꿔도 같은 값
        size_row.addWidget(self._grid_size)
        size_row.addStretch(1)
        v.addLayout(size_row)
        v.addWidget(
            hint_label("격자가 작을수록 촘촘하게, 클수록 큰 간격으로 이동해요. 기본 크기는 32px이에요.")
        )
        # 오버레이 정지 단축키(사용자 결정 12-21) — 블랙박스 저장 단축키 줄과 같은 모양(이름 · 굵은 조합 · 변경)
        from ..blackbox_shortcut import hotkey_text
        hotkey_row = QHBoxLayout()
        hotkey_row.addWidget(QLabel("오버레이 정지 단축키"))
        self.pause_hotkey_label = QLabel(hotkey_text(*config.load_pause_hotkey()))
        bold = self.pause_hotkey_label.font()
        bold.setBold(True)
        self.pause_hotkey_label.setFont(bold)
        hotkey_row.addWidget(self.pause_hotkey_label)
        self.pause_hotkey_button = QPushButton("변경")
        self.pause_hotkey_button.clicked.connect(self._change_pause_hotkey)
        hotkey_row.addWidget(self.pause_hotkey_button)
        hotkey_row.addStretch(1)
        v.addLayout(hotkey_row)
        v.addWidget(hint_label("게임 화면에서 누르면 오버레이와 소리 알림을 잠깐 멈추고, 한 번 더 누르면 다시 켜요. "
                               "키 입력은 게임에도 그대로 전달돼요."))

        v.addSpacing(8)
        v.addWidget(section_label("알림"))
        toast_row = QHBoxLayout()
        toast_row.addWidget(QLabel("토스트 알림 위치"))
        self._toast_corner = QComboBox()
        for label, corner in _TOAST_CORNER_CHOICES:
            self._toast_corner.addItem(label, corner)
        cur_corner = config.load_toast_corner()
        corner_idx = next(
            (i for i, (_, c) in enumerate(_TOAST_CORNER_CHOICES) if c == cur_corner),
            0,
        )
        self._toast_corner.setCurrentIndex(corner_idx)
        self._toast_corner.currentIndexChanged.connect(self._on_toast_corner_changed)
        toast_row.addWidget(self._toast_corner)
        toast_test = QPushButton("테스트")
        toast_test.setToolTip("지금 설정한 위치로 샘플 토스트를 한 번 띄워요")
        toast_test.clicked.connect(self._on_toast_test)
        toast_row.addWidget(toast_test)
        toast_row.addStretch(1)
        v.addLayout(toast_row)
        v.addWidget(
            hint_label("파티 모집 등 토스트 알림이 뜰 화면 모서리. (기본 우측 하단)")
        )

        from .notifier import list_voice_packs

        # 알림 목소리 고르기 — 제작자는 캐릭터 탭에서 고른다(캐릭터 알파는 제작자 전용, 11-24). 제작자면 이 줄을 숨김(set_voice_visible)
        self._voice_box = QWidget()
        voice_v = QVBoxLayout(self._voice_box)
        voice_v.setContentsMargins(0, 0, 0, 0)
        voice_row = QHBoxLayout()
        voice_row.addWidget(QLabel("알림 목소리"))
        self._voice_pack = QComboBox()
        self._voice_pack.addItem("기본(녹음)", "")  # flat 녹음본
        for pack in list_voice_packs():
            self._voice_pack.addItem(pack, pack)
        cur_pack = config.load_voice_pack()
        vi = self._voice_pack.findData(cur_pack)
        self._voice_pack.setCurrentIndex(max(vi, 0))
        self._voice_pack.currentIndexChanged.connect(self._on_voice_pack_changed)
        voice_row.addWidget(self._voice_pack)
        voice_row.addStretch(1)
        voice_v.addLayout(voice_row)
        voice_v.addWidget(
            hint_label(
                "버프·투아림 알림에 사용할 목소리를 골라주세요. 선택하면 미리듣기가 재생되고 바로 적용돼요."
            )
        )
        v.addWidget(self._voice_box)

        # 0.38.0: 전체 알림 음량 — 앱의 모든 알림 소리를 한 번에(소리별 상대 크기는 그대로)
        from .notifier import master_volume

        volume_row = QHBoxLayout()
        volume_row.addWidget(QLabel("알림 음량"))
        self._alert_volume = QSlider(Qt.Orientation.Horizontal)
        self._alert_volume.setRange(0, 100)
        self._alert_volume.setSingleStep(5)
        self._alert_volume.setPageStep(10)
        self._alert_volume.setMinimumWidth(180)
        self._alert_volume.setValue(master_volume())
        volume_row.addWidget(self._alert_volume, 1)
        self._alert_volume_label = QLabel(f"{master_volume()}%")
        self._alert_volume_label.setMinimumWidth(44)
        volume_row.addWidget(self._alert_volume_label)
        volume_preview = QPushButton("미리듣기")
        volume_preview.setToolTip("지금 음량으로 샘플 알림을 한 번 들어요")
        volume_preview.clicked.connect(self._preview_voice)
        volume_row.addWidget(volume_preview)
        self._alert_volume.valueChanged.connect(self._on_alert_volume_changed)
        self._alert_volume.sliderReleased.connect(self._apply_alert_volume)
        v.addLayout(volume_row)
        v.addWidget(
            hint_label(
                "앱의 모든 알림 소리(버프·투아림·보스 패턴·헤일로·저체력·파티 모집·잡담 등)를 한 번에 줄여요. "
                "100%가 지금과 같은 크기예요."
            )
        )

        v.addSpacing(8)
        v.addWidget(section_label("안내 다시 보기"))
        tour_row = QHBoxLayout()
        setup_btn = QPushButton("첫 사용 안내 다시 열기")
        self.setup_btn = setup_btn
        setup_btn.clicked.connect(self.reopen_setup.emit)
        v.addWidget(setup_btn)
        self.guide_btn = setup_btn
        self.guide_btn.setToolTip("게임창 등록부터 단계별 기능 선택과 영역 등록 안내를 열어요.")
        self.guide_btn.setVisible(True)
        tour_btn = QPushButton("앱 둘러보기 다시 열기")
        self.tour_btn = tour_btn
        tour_btn.setToolTip("전투 보조·편의기능·잠금·일시정지의 하이라이트 안내를 다시 봐요")
        tour_btn.clicked.connect(self.replay_tour.emit)
        tour_row.addWidget(tour_btn)
        notes_btn = QPushButton("업데이트 노트 보기")
        notes_btn.setToolTip("지금까지 배포된 버전별 업데이트 노트를 다시 봐요")
        notes_btn.clicked.connect(self._show_release_notes)
        tour_row.addWidget(notes_btn)
        tour_row.addStretch(1)
        v.addLayout(tour_row)
        return box

    def _show_release_notes(self) -> None:
        from ..version import display_version
        from .release_notes import ReleaseNotesDialog, all_notes

        md = all_notes()
        if not md:
            md = "표시할 업데이트 노트가 없어요."
        dlg = ReleaseNotesDialog(md, display_version(), self)
        dlg.exec()

    def _on_toast_test(self) -> None:
        from .toast import show_toast

        show_toast("테스트 알림", "토스트가 이 위치에 이렇게 표시돼요 🎉", 3000)

    def set_voice_visible(self, visible: bool) -> None:
        """알림 목소리 줄 보이기(비제작자) / 숨기기(제작자 — 캐릭터 탭에서 고름). 숨길 땐 저장 값으로 맞춰 둔다."""
        self._voice_box.setVisible(visible)
        self.sync_voice_choice()

    def sync_voice_choice(self) -> None:
        """다른 곳(캐릭터 탭)에서 바꾼 목소리를 이 줄에도 맞춘다(신호 없이)."""
        index = max(self._voice_pack.findData(config.load_voice_pack()), 0)
        if index != self._voice_pack.currentIndex():
            self._voice_pack.blockSignals(True)
            self._voice_pack.setCurrentIndex(index)
            self._voice_pack.blockSignals(False)

    def _on_voice_pack_changed(self, _index: int) -> None:
        pack = self._voice_pack.currentData()
        config.save_voice_pack(pack)  # 먼저 저장 → sound_path가 선택 팩을 가리킴
        self._preview_voice()
        self.voice_pack_changed.emit()  # 실행 중 재생기도 새 팩으로 갱신(바로 적용)

    def _on_alert_volume_changed(self, value: int) -> None:
        """끄는 동안은 숫자만, 놓을 때(또는 키보드로 바꿀 때) 저장·적용. 5단위로 맞춘다."""
        snapped = int(round(value / 5) * 5)
        if snapped != value:
            self._alert_volume.setValue(snapped)
            return
        self._alert_volume_label.setText(f"{value}%")
        if not self._alert_volume.isSliderDown():
            self._apply_alert_volume()

    def _apply_alert_volume(self) -> None:
        from .notifier import master_volume, set_master_volume

        value = self._alert_volume.value()
        if value != master_volume():
            set_master_volume(value)  # 저장 + 실행 중 재생기 모두 바로 반영

    def _preview_voice(self) -> None:
        """선택한 팩의 샘플 음성을 재생(미리듣기). 팩에 없으면 기본 녹음본."""
        from .notifier import SoundNotifier, sound_path

        sample = sound_path("투아림 부스트 발동 직전.mp3")
        if not sample.exists():
            return
        if getattr(self, "_voice_preview", None) is None:
            self._voice_preview = SoundNotifier({})
        self._voice_preview.set_sounds({"preview": sample})
        self._voice_preview.play("preview")

    def _on_autostart_toggled(self, on: bool) -> None:
        from ..system import autostart

        if not autostart.set_enabled(on):
            # 실패: 체크 상태를 실제 결과로 되돌린다(시그널 재발 방지로 blockSignals).
            self._autostart.blockSignals(True)
            self._autostart.setChecked(autostart.is_enabled())
            self._autostart.blockSignals(False)
            QMessageBox.warning(
                self, "자동 실행",
                "자동 실행 설정을 변경하지 못했습니다.\n"
                "작업 스케줄러 등록에는 관리자 권한이 필요해요. 앱을 관리자 권한으로 다시 실행해 주세요."
            )
            return
        config.save_autostart_intent(on)  # 의도 저장 → 다음 시작부터 reconcile이 유지
        if on and not config.load_general_flag(_TRAY_START, False):
            QMessageBox.information(
                self,
                "자동 실행",
                "로그인 시 자동으로 실행돼요.\n"
                "창 없이 조용히 시작하려면 '실행 시 트레이로 시작'도 켜두세요.",
            )

    def _on_toast_corner_changed(self, _index: int) -> None:
        corner = self._toast_corner.currentData()
        config.save_toast_corner(corner)
        # 바뀐 위치를 바로 확인할 수 있게 샘플 토스트를 띄운다(다음 토스트부터 적용).
        from .toast import show_toast

        show_toast("알림 위치", "토스트가 여기에 표시돼요.", 2000)

    # ---- 게임 창 인식(포그라운드 판정 대상) ----
    def _game_group(self) -> QGroupBox:
        box = QGroupBox("게임창 등록")
        v = QVBoxLayout(box)
        self._game_hint = hint_label("")
        self._update_game_label()
        v.addWidget(self._game_hint)

        row = QHBoxLayout()
        self._detect_btn = QPushButton("게임창 등록 시작")
        self._detect_btn.clicked.connect(self._start_detect)
        row.addWidget(self._detect_btn)
        row.addStretch(1)
        v.addLayout(row)
        self._detect_status = QLabel("")  # 찾았어요·거절·시간 초과(평소엔 숨김)
        self._detect_status.setWordWrap(True)
        self._detect_status.hide()
        v.addWidget(self._detect_status)

        v.addWidget(hint_label(GAME_DETECT_HINT))
        return box

    def refresh_game_label(self) -> None:
        """외부(시작 팝업 등)에서 게임 창 등록을 바꾼 뒤 라벨 동기화."""
        self._update_game_label()

    def _update_game_label(self) -> None:
        exe = config.load_game_exe()
        bad = config.invalid_game_exe()
        if bad:  # 0.48.0: 저장된 값이 게임이 아님(앱 자신 등) — 읽을 때 무시 중, 다시 등록 안내
            self._game_hint.setText(f"등록된 값({bad})은 게임이 아니에요. '게임창 등록 시작'으로 다시 등록해 주세요.")
            self._game_hint.setStyleSheet(f"color:{color('warn')};")
        elif exe:
            self._game_hint.setText(f"등록된 게임: {exe}")
            self._game_hint.setStyleSheet(f"color:{color('ok')};")
        else:
            self._game_hint.setText(
                "미등록 — 창 제목에 '마비노기'가 들어가면 게임으로 판정(브라우저·탐색기·메신저 창은 빼고)"
            )
            self._game_hint.setStyleSheet(f"color:{color('muted')};")

    def _detect_say(self, text: str, tone: str) -> None:
        self._detect_status.setText(text)
        self._detect_status.setStyleSheet(f"color:{color(tone)};")
        self._detect_status.setVisible(bool(text))

    def _start_detect(self) -> None:
        """게임창 등록(0.46.0): 켜져 있는 마비노기 창이 딱 하나면 바로 등록, 아니면 마비노기 창을
        클릭할 때까지 최대 GAME_DETECT_SECONDS초 기다린다(앱 자신·브라우저·탐색기·메신저는 거절)."""
        if self._detect_timer is not None and self._detect_timer.isActive():
            return
        from ..system import window_watcher
        try:
            found = window_watcher.find_running_game(window_watcher.list_windows())
        except Exception:  # noqa: BLE001 — 목록을 못 읽으면 기다리기로
            found = None
        if found:
            self._register_game(found, f"찾았어요: {found}")
            return
        self._detect_rejected = ""
        self._detect_deadline = self._detect_clock() + GAME_DETECT_SECONDS
        self._detect_btn.setEnabled(False)
        self._detect_say("", "muted")
        self._detect_btn.setText(f"마비노기 창을 클릭하세요… ({GAME_DETECT_SECONDS}초)")
        self._detect_timer = QTimer(self)
        self._detect_timer.setInterval(GAME_DETECT_POLL_MS)
        self._detect_timer.timeout.connect(self._tick_detect)
        self._detect_timer.start()

    def _stop_detect(self) -> None:
        if self._detect_timer is not None:
            self._detect_timer.stop()
            self._detect_timer.deleteLater()
            self._detect_timer = None
        self._detect_btn.setEnabled(True)
        self._detect_btn.setText("게임창 등록 시작")

    def _tick_detect(self) -> None:
        from ..system.window_watcher import is_acceptable_game_exe
        left = self._detect_deadline - self._detect_clock()
        try:
            own = self._watcher.is_self_active()
            exe = "" if own else (self._watcher.foreground_info()[1] or "")
        except Exception:  # noqa: BLE001
            own, exe = False, ""
        if exe and is_acceptable_game_exe(exe):
            self._register_game(exe, "")
            return
        if exe and exe.lower() != self._detect_rejected:  # 앱이 아닌 창이 앞으로 왔는데 게임이 아님 → 거절, 계속 기다림
            self._detect_rejected = exe.lower()
            self._detect_say(GAME_DETECT_REJECTED, "warn")
        if left <= 0:
            self._stop_detect()
            self._detect_say(GAME_DETECT_TIMEOUT, "warn")
            self.game_registration_finished.emit(False)
            return
        self._detect_btn.setText(f"마비노기 창을 클릭하세요… ({max(1, int(left + 0.999))}초)")

    def _register_game(self, exe: str, note: str) -> None:
        self._stop_detect()
        ok = True
        try:
            config.save_game_exe(exe)
            self._watcher.set_game_exe(exe)
            self._update_game_label()
            self._detect_say(note, "ok")
            self.game_registered.emit()
        except Exception:  # noqa: BLE001
            ok = False
            self._detect_say("게임창 등록을 저장하지 못했어요. 쓰기 권한과 창 정보를 확인하세요.", "warn")
        self.game_registration_finished.emit(ok)


# 게임창 등록(0.46.0) — 3초 뒤 맨 앞 창을 검사 없이 저장하던 것을 바꿈(#221: 앱 자신이 등록됨)
GAME_DETECT_SECONDS = 15
GAME_DETECT_POLL_MS = 300
GAME_DETECT_HINT = ("‘게임창 등록 시작’을 누르면 켜져 있는 마비노기를 찾아 등록해요. "
                    "못 찾으면 15초 안에 마비노기 창을 클릭해 주세요. 실행 파일명으로 등록해요.")
GAME_DETECT_REJECTED = "마비노기 창이 아니에요. 버튼을 누르고 마비노기 창을 클릭해 주세요."
GAME_DETECT_TIMEOUT = "시간이 지났어요. 다시 눌러 주세요."


def sync_status_text(logged_in: bool, enabled: bool, controller, now: float | None = None) -> str:
    """설정 › 계정 회색 한 줄: '마지막 동기화: 3분 전' 등(통신 없음 — 기록만 읽음)."""
    import time
    if not logged_in:
        return "로그인하면 설정을 동기화할 수 있어요."
    if not enabled:
        return "설정 동기화 꺼짐 — 이 PC 설정만 써요."
    if controller is not None and controller.last_error:
        return f"동기화 못 함: {controller.last_error} — 잠시 뒤 다시 해요."
    at = controller.last_sync() if controller is not None else None
    if at is None:
        return "아직 동기화하지 않았어요."
    minutes = int(max(0.0, (time.time() if now is None else now) - at) // 60)
    if minutes < 1:
        return "마지막 동기화: 방금"
    if minutes < 60:
        return f"마지막 동기화: {minutes}분 전"
    if minutes < 24 * 60:
        return f"마지막 동기화: {minutes // 60}시간 전"
    return f"마지막 동기화: {minutes // (24 * 60)}일 전"
