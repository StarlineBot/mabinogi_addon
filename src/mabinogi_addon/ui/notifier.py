"""종료 알림 사운드 재생 (기획서 3.3).

만료임박(EXPIRING) 알림이 발생한 버프의 사운드 파일을 재생한다.
TTS는 나중에 붙인다 — 지금은 미리 녹음한 mp3를 buff_id별로 매핑해 재생.

QtMultimedia(QMediaPlayer)로 재생한다. mp3라 QSoundEffect(WAV 전용)는 못 쓴다.
QtMultimedia가 없거나 백엔드가 없으면(헤드리스 등) 조용히 no-op.
재생은 메인 스레드에서(BuffController.on_alert 콜백) 호출된다.
"""

from __future__ import annotations

import logging
import random
import time
import weakref

from pathlib import Path

from PySide6.QtCore import QObject, QUrl

from .. import paths

SOUND_DIR = paths.resource_dir() / "sounds"
# 파티 키워드 알림 효과음(있으면 재생, 없으면 호출 측에서 시스템 비프로 폴백).
PARTY_ALERT_FILE = SOUND_DIR / "파티 알림.mp3"
CREATOR_DIALOGUE_SOUND_FILE = SOUND_DIR / "제작자 잡담.mp3"


def _sync_default_device(audio) -> None:
    """출력 장치를 현재 시스템 기본으로 맞춘다(헤드셋/스피커 전환 따라가기).

    QAudioOutput은 '생성 시점'의 기본 장치에 고정된다. 재생기들이 서로 다른 때 만들어져
    중간에 장치가 바뀌면(헤드셋 꽂기 등) 어떤 소리는 옛 장치로 나간다. 재생 직전에 현재
    기본 출력으로 다시 설정해, 모든 알림이 지금 쓰는 장치로 일관되게 나오게 한다.
    """
    if audio is None:
        return
    try:
        from PySide6.QtMultimedia import QMediaDevices

        audio.setDevice(QMediaDevices.defaultAudioOutput())
    except Exception:  # noqa: BLE001, S110 — 장치 동기화 실패해도 재생은 계속
        pass


def list_voice_packs(include_empty: bool = False) -> list[str]:
    """사용 가능한 목소리 팩(하위 폴더) 이름들. 기본(녹음본)은 flat이라 제외.
    녹음 파일(.mp3)이 하나도 없는 팩(자리만 만든 Starline '장난스러운 남성', 11-24)은 빼서 설정 목록에 안 보이게 —
    캐릭터 탭(제작자)은 roster로 고르므로 상관없음. include_empty=True면 빈 팩도."""
    if not SOUND_DIR.exists():
        return []
    from ..character import roster
    # 목록에 있는 캐릭터 팩만(준비 중 빼고 — 시엘 11-30). 노출 전 캐릭터 팩(비요른 '무뚝뚝한 남성', 12-07)은 폴더가 있어도 안 보임
    packs = {c.pack for c in roster.playable()}
    return sorted(p.name for p in SOUND_DIR.iterdir()
                  if p.is_dir() and p.name in packs and (include_empty or any(p.glob("*.mp3"))))


# 캐릭터 카드를 누를 때 나오는 인사 녹음(캐릭터 명세 '카드 인사 녹음', 사용자 11-24). 알림 소리가 아니다 —
# 버프·알림 목록에 섞지 않고, 팩 안에 있을 때만 쓴다(기본 녹음으로 폴백하지 않음).
# 인사 여러 개(사용자 11-25): 인사.mp3 + 인사2~5.mp3 중 있는 것 무작위, 같은 파일 연속 금지.
GREETING_FILE = "인사.mp3"
GREETING_FILES = (GREETING_FILE,) + tuple(f"인사{i}.mp3" for i in range(2, 6))
SAMPLE_FILE = "투아림 부스트 발동 직전.mp3"
_last_greeting: dict[str, str] = {}


def alert_files(folder: Path) -> set[str]:
    """그 팩 폴더의 알림 소리 파일 이름들(인사 녹음 — '인사'로 시작하는 mp3 — 제외)."""
    return {p.name for p in folder.glob("*.mp3") if not p.name.startswith("인사")}


def greeting_path(pack: str, rng=None) -> Path:
    """카드 미리듣기 소리 — 그 팩의 인사 녹음(있는 것 중 무작위, 바로 앞과 다른 것), 없으면 **그 팩의** 투아림 알림,
    그것도 없으면 기본(flat) 투아림. (QA 11-25: 예전엔 지금 고른 팩 기준이라 ??? 카드가 고른 캐릭터 목소리로 나왔음)"""
    if pack:
        have = [SOUND_DIR / pack / name for name in GREETING_FILES if (SOUND_DIR / pack / name).exists()]
        if have:
            last = _last_greeting.get(pack)
            choices = [p for p in have if p.name != last] or have
            pick = (rng or random).choice(choices)
            _last_greeting[pack] = pick.name
            return pick
        own = SOUND_DIR / pack / SAMPLE_FILE
        if own.exists():
            return own
    return SOUND_DIR / SAMPLE_FILE


def second_sound_path(filename: str) -> Path:
    """추가(2차) 알림 소리 — '<이름>2.mp3'가 팩/기본에 있으면 그것, 없으면 1차 파일(second_sound_map과 같은 규칙).
    투아림 추가 알림(사용자 11-24 — 녹음 들어오면 자리에 넣기만 하면 됨)."""
    second = sound_path(filename[:-4] + "2.mp3")
    return second if second.exists() else sound_path(filename)


def sound_path(filename: str) -> Path:
    """알림에 쓸 목소리 팩(config.load_alert_voice_pack)에 그 파일이 있으면 그 경로, 없으면 기본(flat) 경로.

    팩은 '같은 파일명, 다른 음성·말투' 묶음이라 폴더만 바뀐다. 팩에 없는 알림은
    기본 녹음본으로 폴백한다.
    """
    from .. import config

    pack = config.load_alert_voice_pack()   # '캐릭터 목소리로 알림'을 끄면 ""(고른 캐릭터는 그대로, 12-20)
    if pack:
        candidate = SOUND_DIR / pack / filename
        if candidate.exists():
            return candidate
    return SOUND_DIR / filename

# buff_id → 사운드 파일명(개발 자산). 배포 때 패키지 자산으로 옮긴다.
DEFAULT_SOUNDS: dict[str, str] = {
    "vivace": "비바체 연장.mp3",
    "sharp": "상태지원 알림.mp3",
    "han_adrenaline": "햄 버닝 연장.mp3",
    "march": "행진곡 연장.mp3",
    "overture_of_the_battlefield": "전장의 서곡 연장.mp3",
}


def default_sound_map() -> dict[str, Path]:
    """존재하는 사운드 파일만 buff_id → 경로로(활성 목소리 팩 우선)."""
    out: dict[str, Path] = {}
    for bid, name in DEFAULT_SOUNDS.items():
        path = sound_path(name)
        if path.exists():
            out[bid] = path
    return out


def second_sound_map() -> dict[str, Path]:
    """2차(막차) 알림용 buff_id → 경로.

    각 버프의 'OOO 연장2.mp3'(1차 파일명 뒤에 '2')가 활성 팩/기본에 있으면 그걸,
    없으면 1차 파일로 폴백한다(2차 녹음 전엔 1차 소리가 그대로 나오게). 둘 다 없으면 제외.
    """
    out: dict[str, Path] = {}
    for bid, name in DEFAULT_SOUNDS.items():
        p2 = sound_path(name[:-4] + "2.mp3")  # ".mp3"(4글자) → "2.mp3"
        if p2.exists():
            out[bid] = p2
            continue
        p1 = sound_path(name)
        if p1.exists():
            out[bid] = p1
    return out


# ---- 전체 알림 음량(0.38.0, 설정 › 일반 › 알림 음량) ---------------------------------------------
# 최종 음량 = 소리별 기본값(보스·헤일로 0.8, 파티·게임창 0.6 …) × 전체 음량. 상대 균형은 그대로, 0%면 무음.
_master_volume: int | None = None  # 0~100(처음 쓸 때 설정에서 읽음)
_live = weakref.WeakSet()  # 살아 있는 SoundNotifier(전체 음량을 바꾸면 바로 반영)


def effective_volume(base: float, master_percent) -> float:
    """소리별 기본값(0~1) × 전체 음량(0~100%) → 0~1."""
    from .. import config

    base = max(0.0, min(1.0, float(base)))
    return base * config.clamp_alert_volume(master_percent) / 100


def master_volume() -> int:
    global _master_volume
    if _master_volume is None:
        from .. import config

        _master_volume = config.load_alert_volume()
    return _master_volume


def set_master_volume(percent) -> int:
    """설정에서 바꿈: 저장하고 실행 중 재생기 모두에 바로 적용. 정리된 값(0~100)을 돌려준다."""
    global _master_volume
    from .. import config

    _master_volume = config.clamp_alert_volume(percent)
    config.save_alert_volume(_master_volume)
    for notifier in list(_live):
        notifier.apply_master_volume()
    for player in (_update_player, *_gone_players.values(), _blackbox_player):
        _set_player_volume(player)
    return _master_volume


def _set_player_volume(player) -> None:
    """모듈 일회성 재생기(업데이트·사라짐 경고·블랙박스, 기본값 1.0)에 전체 음량 반영."""
    if player is None:
        return
    try:
        player._audio.setVolume(effective_volume(1.0, master_volume()))
    except Exception:  # noqa: BLE001
        pass


# 새 버전 감지 알림 효과음(assets/sounds/에 이 이름으로 두면 재생, 없으면 조용히 생략).
UPDATE_SOUND_FILE = "업데이트 알림.mp3"
_update_player = None  # 일회성 재생기(모듈에 보관해 재생 전 GC 방지)


def play_update_sound() -> bool:
    """새 버전 감지 시 알림 효과음 재생. 파일 없거나 오디오 백엔드 없으면 False."""
    global _update_player
    path = sound_path(UPDATE_SOUND_FILE)
    if not path.exists():
        return False
    try:
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

        if _update_player is None:
            audio = QAudioOutput()
            player = QMediaPlayer()
            player.setAudioOutput(audio)
            player._audio = audio  # 오디오 출력도 함께 보관(재생 중 끊김 방지)
            _update_player = player
        _sync_default_device(_update_player._audio)
        _set_player_volume(_update_player)  # 전체 알림 음량  # 지금 쓰는 출력 장치로 맞춤
        _update_player.setSource(QUrl.fromLocalFile(str(path)))
        _update_player.play()
        return True
    except Exception:  # noqa: BLE001 — 오디오 없으면 무음(알림은 배너·토스트로도 뜸)
        return False


# 사라짐 경고 효과음(assets/sounds/에 이 이름으로 두면 재생, 없으면 조용히 생략).
WARN_GONE_SOUND_FILE = "버프 사라짐.mp3"
# 디버프가 보스에서 떨어짐 — 버프 사라짐과 구분되는 소리(사용자 11-08, tests/data/universfield-new-notification-035-485894.mp3)
DEBUFF_GONE_SOUND_FILE = "디버프 사라짐.mp3"
_gone_players: dict[str, object] = {}  # 소리별 일회성 재생기(모듈에 보관해 재생 전 GC 방지, 버프·디버프가 서로 끊지 않게 따로)


def stop_warn_gone_sound():
    for player in _gone_players.values():
        try:
            player.stop()
        except Exception:
            pass


def _play_gone(filename: str) -> bool:
    path = sound_path(filename)
    if not path.exists():
        return False
    try:
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

        player = _gone_players.get(filename)
        if player is None:
            audio = QAudioOutput()
            player = QMediaPlayer()
            player.setAudioOutput(audio)
            player._audio = audio  # 오디오 출력도 함께 보관(재생 중 끊김 방지)
            _gone_players[filename] = player
        _sync_default_device(player._audio)  # 지금 쓰는 출력 장치로 맞춤
        _set_player_volume(player)  # 전체 알림 음량
        player.setSource(QUrl.fromLocalFile(str(path)))
        player.play()
        return True
    except Exception:  # noqa: BLE001 — 오디오 없으면 무음(시각 경고는 그대로 뜸)
        return False


# 알람(alarm-spec 2절): 사용자가 넣는 파일 — 없으면 기본 알림음(파티 알림과 같은 소리)
ALARM_SOUND_FILE = "알람.mp3"  # 시각 알람·미리 알림
TIMER_SOUND_FILE = "타이머.mp3"  # 몇 분 뒤 타이머
ALARM_FALLBACK_SOUND_FILE = "파티 알림.mp3"


def alarm_sound_file(kind: str) -> str:
    """kind: 'time'|'pre'|'timer' → 재생할 파일 이름(넣은 파일이 없으면 기본 알림음)."""
    name = TIMER_SOUND_FILE if kind == "timer" else ALARM_SOUND_FILE
    return name if sound_path(name).exists() else ALARM_FALLBACK_SOUND_FILE


def play_alarm_sound(kind: str) -> bool:
    """알람 소리 — 전투 보조 일시정지와 무관하게 늘 울린다. 음량은 앱 알림 음량."""
    return _play_gone(alarm_sound_file(kind))


def play_warn_gone_sound() -> bool:
    """사라짐 경고 버프가 사라졌을 때 효과음 재생. 파일/오디오 없으면 False."""
    return _play_gone(WARN_GONE_SOUND_FILE)


def play_debuff_gone_sound() -> bool:
    """사라짐 경고 디버프가 보스에서 떨어졌을 때 효과음 — 버프 사라짐과 다른 소리. 파일/오디오 없으면 False."""
    return _play_gone(DEBUFF_GONE_SOUND_FILE)


# 알림 소리가 날 때 알려 받을 곳(캐릭터 펫: 알아챔 + 말풍선 + 호감도, docs/character-pet-spec.md 2절).
# 받는 쪽은 (buff_id, 파일 경로)를 받는다. 미리듣기(buff_id "preview")는 알림이 아니다.
_play_listeners: list = []


def on_play(listener) -> None:
    if listener not in _play_listeners:
        _play_listeners.append(listener)


def off_play(listener) -> None:
    if listener in _play_listeners:
        _play_listeners.remove(listener)


# 알림 소리 전역 줄(QA 12-02 — 사용자 '대사가 겹칠 때 우르르 나오면서…' → '줄 세우기'): 기능마다 따로 있는 SoundNotifier가
# 같은 순간 울리면 목소리가 겹치고 말풍선이 휙휙 바뀌던 것 → 바로 재생하지 않고 줄에 넣어 하나 끝나면 다음 것. 말풍선·호감도(_announce)는
# 그 소리가 실제로 재생을 시작할 때. 줄에서 QUEUE_MAX_WAIT초 넘게 기다린 것은 버림(늦은 알림은 의미 없음), 같은 파일은 하나만.
# 미리듣기("preview")·업데이트·블랙박스 효과음·사라짐 소리는 줄 밖(따로 재생) 그대로.
QUEUE_MAX_WAIT = 5.0
QUEUE_STUCK = 15.0     # 재생 중 표시가 끝나지 않을 때(장치 오류 등) 다음으로 넘어가는 한도
_queue: list = []      # [(notifier, buff_id, path, 넣은 시각)]
_busy = None           # 지금 줄에서 재생 중인 notifier
_busy_since = 0.0
_now = time.monotonic


def _queued_paths() -> set[str]:
    return {str(item[2]) for item in _queue}


def _start_next() -> None:
    """재생 중인 것이 없으면 줄 맨 앞(5초 안에 넣은 것)을 재생한다."""
    global _busy, _busy_since
    now = _now()
    if _busy is not None:   # 끝남 신호(멈춤·끝·오류)를 기다림 — 오지 않으면 QUEUE_STUCK초 뒤 넘어감
        if now - _busy_since < QUEUE_STUCK:
            return
        _busy = None
    while _queue:
        notifier, buff_id, path, at = _queue.pop(0)
        if now - at > QUEUE_MAX_WAIT:
            logging.getLogger(__name__).info("알림 줄: %s %.1f초 기다려 버림", buff_id, now - at)
            continue
        if notifier._start(buff_id, path):
            _busy, _busy_since = notifier, now
            return


def _finished(notifier) -> None:
    """재생이 끝남(멈춤·끝·오류) — 다음 알림."""
    global _busy
    if _busy is notifier:
        _busy = None
    _start_next()


def alert_playing() -> bool:
    """알림 소리(버프·투아림 등 SoundNotifier)가 지금 나오는 중이거나 줄에 있는지 — 캐릭터 대사 목소리는 알림이 우선이라 이때 건너뜀."""
    if _queue:
        return True
    for notifier in list(_live):
        player = getattr(notifier, "_player", None)
        try:
            from PySide6.QtMultimedia import QMediaPlayer

            if player is not None and player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                return True
        except Exception:  # noqa: BLE001 — 판정 실패는 '아님'
            continue
    return False


def _announce(buff_id: str, path: Path) -> None:
    if buff_id == "preview":
        return
    for listener in list(_play_listeners):
        try:
            listener(buff_id, path)
        except Exception:  # noqa: BLE001 — 받는 쪽 오류가 알림 소리를 막지 않게
            logging.getLogger(__name__).debug("알림 받는 쪽 오류", exc_info=True)


class SoundNotifier(QObject):
    """buff_id별 알림 사운드 재생기. 사운드 꺼진 버프는 호출 측에서 걸러준다."""

    def __init__(
        self,
        sounds: dict[str, Path],
        parent: QObject | None = None,
        volume: float = 1.0,
        queued: bool = True,
    ) -> None:
        super().__init__(parent)
        self._sounds = dict(sounds)
        self._queued = queued   # False면 알림 줄 밖(제작자 잡담 — 누르는 순간 바로, 알림과 따로, 0.48.0)
        self._player = None
        self._audio = None
        self._loaded: str | None = None  # 지금 재생기에 열려 있는 파일(같은 파일이면 다시 열지 않음)
        self._base_volume = max(0.0, min(1.0, volume))  # 소리별 기본값(전체 음량을 곱하기 전)
        _live.add(self)
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

            self._audio = QAudioOutput(self)
            self._audio.setVolume(effective_volume(volume, master_volume()))  # 기본값 × 전체 알림 음량
            self._player = QMediaPlayer(self)
            self._player.setAudioOutput(self._audio)
        except Exception:  # noqa: BLE001 — QtMultimedia/백엔드 없음 → 무음
            self._player = None
        try:   # 끝남 신호(알림 줄 다음 차례) — 없으면 QUEUE_STUCK초 뒤 넘어감
            self._player.playbackStateChanged.connect(self._state_changed)
            self._player.errorOccurred.connect(lambda *_a: _finished(self))
        except Exception:  # noqa: BLE001
            pass

    def _state_changed(self, state) -> None:
        from PySide6.QtMultimedia import QMediaPlayer
        if state == QMediaPlayer.PlaybackState.StoppedState:
            _finished(self)

    def _is_playing(self) -> bool:
        try:
            from PySide6.QtMultimedia import QMediaPlayer
            return self._player is not None and self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        except Exception:  # noqa: BLE001
            return False

    def apply_master_volume(self) -> None:
        if self._audio is not None:
            try:
                self._audio.setVolume(effective_volume(self._base_volume, master_volume()))
            except Exception:  # noqa: BLE001
                pass

    def set_sounds(self, sounds: dict[str, Path]) -> None:
        self._sounds = dict(sounds)

    def stop(self) -> None:
        """Stop owned playback before feature revocation or shutdown."""
        _queue[:] = [item for item in _queue if item[0] is not self]   # 줄에 남은 내 알림도 버림
        if self._player is not None:
            try:
                self._player.stop()
            except Exception:
                pass

    def _load(self, path: Path) -> None:
        """그 파일을 재생기에 연다 — 이미 열려 있으면 다시 열지 않는다(0.48.0: Windows Media Foundation이 매번 파일을
        다시 열어 소리가 늦던 것). 같은 소리를 다시 낼 땐 처음 위치로만 돌린다."""
        key = str(path)
        if key != self._loaded:
            self._player.setSource(QUrl.fromLocalFile(key))
            self._loaded = key
        else:
            self._player.setPosition(0)

    def prepare(self, buff_id: str) -> bool:
        """미리 열어 두기(첫 재생도 바로). 재생은 하지 않는다."""
        if self._player is None:
            return False
        path = self._sounds.get(buff_id)
        if path is None or not path.exists():
            return False
        if str(path) != self._loaded:
            self._load(path)
        return True

    def play(self, buff_id: str, now: bool = False) -> bool:
        """해당 버프 사운드를 알림 줄에 넣음(재생 중인 알림이 끝나면 차례로). now=True·"preview"(미리듣기 — 누른 사람이 바로
        들어야 함)·줄 밖 재생기는 바로. 넣었으면(재생했으면) True."""
        if self._player is None:
            return False
        path = self._sounds.get(buff_id)
        if path is None or not path.exists():
            return False
        if now or buff_id == "preview" or not self._queued:   # 미리듣기·잡담은 줄 밖
            return self._start(buff_id, path)
        if str(path) not in _queued_paths():   # 같은 파일이 이미 줄에 있으면 하나만
            _queue.append((self, buff_id, path, _now()))
        _start_next()
        return True

    def _start(self, buff_id: str, path: Path) -> bool:
        """실제 재생 + 말풍선·호감도 알림(소리가 나기 시작할 때)."""
        try:
            _sync_default_device(self._audio)  # 지금 쓰는 출력 장치로 맞춤
            self._load(path)
            self._player.play()
        except Exception:  # noqa: BLE001 — 재생 실패는 다음 알림으로
            logging.getLogger(__name__).info("알림 재생 실패: %s", path, exc_info=True)
            return False
        _announce(buff_id, path)
        return True

    def alert(self, buff_ids) -> None:
        """여러 버프가 동시에 울리면 첫 번째만 재생(겹치면 마지막만 들림)."""
        for bid in buff_ids:
            if self.play(bid):
                return


# 블랙박스 저장 반응 효과음(블랙박스 명세 11.1). 접수 즉시 1회, 실패는 구분되는 소리. 완료는 문구만.
# 파일은 검토 후 assets/sounds/에 이 이름으로 추가한다. 없으면 조용히 생략(문구 오버레이는 그대로).
BLACKBOX_SOUND_FILES = {"accepted": "블랙박스 저장 접수.mp3", "failed": "블랙박스 저장 실패.mp3"}
_blackbox_player = None


def play_blackbox_sound(kind: str) -> bool:
    global _blackbox_player
    name = BLACKBOX_SOUND_FILES.get(kind)
    path = sound_path(name) if name else None
    if path is None or not path.exists():
        return False
    try:
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

        if _blackbox_player is None:
            audio = QAudioOutput()
            player = QMediaPlayer()
            player.setAudioOutput(audio)
            player._audio = audio
            _blackbox_player = player
        _sync_default_device(_blackbox_player._audio)
        _set_player_volume(_blackbox_player)  # 전체 알림 음량
        _blackbox_player.setSource(QUrl.fromLocalFile(str(path)))
        _blackbox_player.play()
        return True
    except Exception:  # noqa: BLE001 — 오디오 없으면 무음(문구 오버레이는 뜸)
        return False
