"""캐릭터 컨트롤러 — 고른 캐릭터의 호감도·대사·펫 창을 묶는다(docs/character-pet-spec.md 2·3절).

- 앱을 켜면: 연속 켠 날 세기, 그날 처음이면 호감도 +2, 펫이 떠 있으면 인사(오랜만·밤·아침·보통).
- 알림 소리(notifier.on_play)가 고른 캐릭터 목소리 팩이면: 알림 누적 + 호감도 +1(하루 3번), 펫은 알아챔 + 같은 뜻 말풍선.
- 펫 사건: 말풍선(상황별 무작위·같은 줄 연속 금지), 클릭 반복 −1 + 짜증, 쓰다듬기 끝까지 +1(다 채운 뒤 또 → −1),
  구석에서 함께 1분마다 누적(오늘 30분마다 +1, 하루 2번), 끌어서 정한 구석 저장. 규칙은 character/affinity.py.
- 펫 창은 '화면에 캐릭터 띄우기'가 켜져 있고 고른 캐릭터에 SD 그림이 있을 때만(알파는 다래만) 뜬다.
- 알파는 제작자 전용(사용자 결정 11-24): set_enabled(False)면 펫·호감도·인사 모두 하지 않는다(알림 소리도 무시).
"""
from __future__ import annotations

import dataclasses
import datetime
import logging
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from .. import config, paths
from ..character import motions, quests, roster
from ..character.affinity import Affinity, Rules
from ..character.brain import STANDING, Brain, Floor, profile_for
from ..character.lines import BUFF_SLOT, MAX_CHARS, Line, Lines, Picker, read
from ..tracker.boss_gone import BossKill

_log = logging.getLogger(__name__)
LONG_AWAY_DAYS = 3
# 게임 상황 대사(기획 12-02 — docs/pet-game-awareness-spec.md 5절)
ERINN_GAP = 2 * 3600          # 에린 낮밤 대사: 같은 상황은 현실 2시간에 한 번까지(에린 하루 = 현실 36분이라 자주 옴)
ERINN_CHECK_MS = 1000         # 에린 시각 확인 주기
BOSS_CHECK_MS = 500           # 보스 처치(기쁨 모션) 확인 주기
COOKING_GAP = 10 * 60         # 요리 대사: 요리창이 연달아 열려도 현실 10분에 한 번까지(기획 12-03 7절)
LOW_SITUATIONS = ("low_hp", "low_mp", "low_sta")   # 체력바 경고 알림 id = 말풍선 상황
DOZE_PET_GAP = 60.0           # 졸 때 쓰다듬기(다래 50 퀘스트 칸)는 1분에 한 번만 셈


BUFF_FALLBACK = "버프"   # 말풍선에 쓸 이름이 없을 때(한글 이름 없는 기본 버프 — 영어 코드명은 말풍선에 안 씀, QA 12-02)


def fill_buff(line, names):
    """buff_gone 줄의 {buff} 채우기. names는 말풍선용 이름(쓸 이름이 없으면 None — main_window가 사용자 이름·한글 이름만 줌).
    쓸 이름 앞 두 개를 '·'로(없으면 '버프'), 30자를 넘으면 첫 이름만 → 그래도 넘으면 '버프'."""
    if line is None or not names:
        return None
    usable = [n for n in names if n]
    for name in (("·".join(usable[:2]),) if len(usable) > 1 else ()) + tuple(usable[:1]) + (BUFF_FALLBACK,):
        text = line.text.replace(BUFF_SLOT, name)
        if len(text) <= MAX_CHARS or name == BUFF_FALLBACK:
            return dataclasses.replace(line, text=text)
    return None


def today(now: datetime.datetime | None = None) -> str:
    return (now or datetime.datetime.now()).strftime("%Y-%m-%d")


def greeting(last_seen: str, now: datetime.datetime) -> str | None:
    """앱을 켰을 때 인사 상황(그날 처음일 때만). 같은 날 다시 켜면 None."""
    if last_seen == today(now):
        return None
    try:
        away = (now.date() - datetime.date.fromisoformat(last_seen)).days if last_seen else 0
    except ValueError:
        away = 0
    if away > LONG_AWAY_DAYS:
        return "hello_long"
    if 0 <= now.hour < 5:
        return "night"
    if 6 <= now.hour < 10:
        return "morning"
    return "hello"


class CharacterController(QObject):
    affinity_changed = Signal()
    request = None   # 미니게임 부탁(ui/minigame_request) — 떠 있으면 머리 위 표시·누름은 그쪽이 먼저

    def __init__(self, watcher=None, parent: QObject | None = None, clock=time.monotonic) -> None:
        super().__init__(parent)
        self._watcher = watcher
        self._clock = clock
        self.window = None
        self._window_for = None       # 펫 창이 어느 캐릭터 것인지
        self._last_pos = None         # 캐릭터를 바꿀 때 새 펫이 이어받을 자리
        self.enabled = False
        self._started = False
        self._paused = False          # 앱 일시정지(알림 멈춤) — 대사 목소리도 안 냄
        from .voice_lines import VoiceLinePlayer
        self.voice = VoiceLinePlayer(self)
        self.voice.on_duration = self._hold_talk
        self._lines: dict[str, Picker] = {}
        self._feeds: dict = {}
        self.character = roster.by_pack(config.load_voice_pack())
        self.affinity = self._load_affinity()
        self._stage = self._current_stage()
        self.voice_alert_day = ""     # 캐릭터 목소리 팩으로 알림이 울린 날(featureUsage character_voice, 11-25)
        self._boss_source = lambda: None   # 보스 체력바 보임(True)·없음(False)·모름(None) — 메인 창이 보스 탭에 연결(12-02)
        self._wall = time.time             # 에린 시각 계산용 현실 시각(테스트에서 바꿈)
        self._erinn_night: bool | None = None   # 직전 확인 때 에린 밤이었는지(처음엔 모름 — 켜자마자 말하지 않음)
        self._erinn_said: dict[str, float] = {}  # 상황 → 마지막으로 말한 때(clock)
        self._cooking_said: float | None = None   # 요리 대사를 마지막으로 한 때(clock)
        from .quest_talk import QuestTalk
        self.talk = QuestTalk(self)   # 구간 퀘스트 대화(8절) — 여러 줄·완료 순서
        self._doze_counted = -1e18
        self._erinn_timer = QTimer(self)
        self._erinn_timer.setInterval(ERINN_CHECK_MS)
        self._erinn_timer.timeout.connect(self.check_erinn)
        self._boss_life = lambda: (None, None)   # (보스바 보임, 확정 HP) — 메인 창이 연결(set_boss_life_source)
        self._boss_kill = BossKill()
        self._boss_timer = QTimer(self)
        self._boss_timer.setInterval(BOSS_CHECK_MS)
        self._boss_timer.timeout.connect(self.check_boss_kill)
        from .notifier import on_play
        on_play(self._on_sound)

    # ---- 시작·바뀜 ---------------------------------------------------------------------------
    def set_enabled(self, on: bool) -> None:
        """제작자 권한이 바뀜(로그인·로그아웃). 꺼지면 펫을 닫는다."""
        self.enabled = bool(on)
        if self._started or not self.enabled:
            self.sync_window()

    def reload_affinity(self) -> None:
        """제작자가 캐릭터 탭에서 호감도를 바꿈 → 저장 값으로 다시 읽는다(구간이 올랐으면 stage_up 한 번)."""
        self.affinity = self._load_affinity()
        self._check_stage()
        self._refresh_quest()

    def start(self, now: datetime.datetime | None = None) -> None:
        self._started = True
        self._erinn_timer.start()
        self._boss_timer.start()
        if not self.enabled:
            return
        now = now or datetime.datetime.now()
        last = config.load_pet_last_seen()
        hello = greeting(last, now)
        self._decay_all(last, today(now))   # 3일 넘게 안 켰으면 4일째부터 하루 −1(모든 캐릭터, 바닥 = 깬 구간)
        self.affinity = self._load_affinity()
        if self.affinity is not None:
            self.affinity.launched(self._clock(), today(now))  # 앱 켜기 — 행동 점수(25%)
            self._save_affinity()
        config.save_character(lastSeen=today(now))
        self.sync_window()
        if hello and self.window is not None:
            self._say(self._pick(hello))

    def voice_changed(self) -> None:
        self.character = roster.by_pack(config.load_voice_pack())
        self.affinity = self._load_affinity()
        self._stage = self._current_stage()  # 캐릭터를 바꾼 건 구간이 오른 게 아님
        self.talk.reset()                     # 하던 퀘스트 대사는 그 캐릭터 것
        self.sync_window()
        if self.affinity is not None and self.affinity.take_sulk():   # 떠났던 캐릭터로 돌아옴 → 서운함 한 줄
            config.save_character(affinity=(self.character.key, self.affinity.to_dict()))
            if self.enabled and self.window is not None:
                self._say(self._pick("came_back"))

    def _decay_all(self, last_seen: str, now_day: str) -> None:
        """앱을 오래 안 켬 → 저장된 모든 캐릭터 호감도 줄어들기(그날 처음 켤 때 한 번)."""
        from ..character.affinity import days_between
        missed = days_between(last_seen, now_day) - 1 if last_seen else 0
        if missed <= 0:
            return
        rules = Rules.from_dict(config.load_affinity_rules())
        for character in roster.playable():
            raw = config.load_affinity(character.key)
            if raw:
                affinity = Affinity.load(raw, rules, key=character.key)
                if affinity.decay(missed):
                    config.save_character(affinity=(character.key, affinity.to_dict()))

    def outfit_changed(self, key: str) -> None:
        """캐릭터 탭에서 옷을 갈아입음 → 지금 펫이 그 캐릭터면 창을 다시 만듦(착장 프레임이 있으면 그걸로)."""
        if self.window is not None and self.character is not None and self.character.key == key:
            self._window_for = None
            self.sync_window()

    def pet_visible(self) -> bool:
        """'화면에 캐릭터 띄우기' 켬 + 펫 창이 실제로 보임(featureUsage pet)."""
        return config.load_pet_on() and self.window is not None and self.window.isVisible()

    def voice_used_today(self) -> bool:
        """오늘 캐릭터 목소리로 알림이 울렸는지 + 지금도 캐릭터 목소리(featureUsage character_voice)."""
        return bool(config.load_alert_voice_pack()) and self.voice_alert_day == today()

    def sync_window(self) -> None:
        """펫 창을 켜야 하면 만들고, 아니면 닫는다."""
        want = (self.enabled and config.load_pet_on() and self.character is not None
                and self.character.has_pet)
        before = self.window
        if want and self.window is not None and self._window_for is not self.character:
            # 캐릭터 탭에서 다른 캐릭터를 고름 → 펫도 그 캐릭터로(창을 다시 만듦, 위치는 이어받음)
            self._last_pos = self.window.brain.pos
            self.window.log_state("다시 만듦")   # 안 보여서 캐릭터를 바꾼 순간일 수 있음(QA 11-29 진단)
            self.window.stop()
            self.window.deleteLater()
            self.window = None
        if want and self.window is None:
            self.window = self._make_window()
            if self.window is not None:
                self.window.start()
        elif not want and self.window is not None:
            self.window.log_state("끔")
            self.window.stop()
            self.window.deleteLater()
            self.window = None
        if self.window is not before:
            self._window_replaced()

    def _window_replaced(self) -> None:
        """창이 새로 만들어지거나 닫힘 — 퀘스트 대화가 옛 창의 모션을 기다리던 중이면 멈춰 있지 않게(QA 12-15 반려):
        새 창이 있으면 그 모션은 못 보여 줬으니 다음 말로, 창이 없으면 기다림만 풀고 남은 말은 다음 누름에."""
        if self.request is not None:
            self.request.window_replaced()
        if not self.talk.motion_wait:
            return
        if self.window is not None:
            self.talk.motion_done()
        else:
            self.talk.motion_wait = False
        self._refresh_quest()

    def shutdown(self) -> None:
        if self.enabled and self._started:
            self._save_affinity()  # 구석 분 누적(10분마다 저장) 나머지
        self._erinn_timer.stop()
        self._boss_timer.stop()
        from .notifier import off_play
        off_play(self._on_sound)
        self.voice.stop()
        for feed in self._feeds.values():
            feed.shutdown()
        if self.window is not None:
            self.window.stop()

    # ---- 부품 --------------------------------------------------------------------------------
    def _load_affinity(self) -> Affinity | None:
        if self.character is None:
            return None
        affinity = Affinity.load(config.load_affinity(self.character.key), Rules.from_dict(config.load_affinity_rules()),
                                 key=self.character.key)
        # 행동 점수 5분 쿨다운은 이 실행 안의 시각 — 다시 읽어도(캐릭터 바꿈·제작자 조절) 이어지게 캐릭터마다 기억
        cooldowns = self.__dict__.setdefault("_last_action", {})
        old = getattr(self, "affinity", None)
        if old is not None and getattr(self, "_affinity_key", None):
            cooldowns[self._affinity_key] = max(cooldowns.get(self._affinity_key, -1e18), old.last_action)
        affinity.last_action = cooldowns.get(self.character.key, -1e18)
        self._affinity_key = self.character.key
        return affinity

    def _save_affinity(self) -> None:
        if self.character is not None and self.affinity is not None:
            config.save_character(affinity=(self.character.key, self.affinity.to_dict()))
            self.affinity_changed.emit()
            self._check_stage()
            self._refresh_quest()

    def _warm(self) -> bool:
        """호감도 반응 문턱 구간(affinity.WARM_BY_KEY — 비요른 200 퀘스트를 깸)을 열었나."""
        from ..character.affinity import warm
        return self.affinity is not None and warm(self.character.key if self.character else None, self.affinity.stage)

    def _current_stage(self) -> int:
        return self.affinity.stage if self.affinity is not None else 0

    def _check_stage(self) -> None:
        """구간이 오른 순간 그 구간 stage_up 한 줄을 한 번(여러 구간을 건너뛰면 가장 높은 구간 것만).
        내려가면 말 없음. 펫이 꺼져 있으면 말하지 않고 밀린 것도 쌓지 않는다(지금 구간만 기억)."""
        stage, before = self._current_stage(), self._stage
        self._stage = stage
        if self.window is not None:
            self.window.brain.set_warm(self._warm())   # ♥200 문턱(비요른) — 구간이 아니라 반응만, 오름 연출 없음
            self.window.brain.stage = stage   # 구간 뒤 대기 동작(베르타 R20~R23) — 다음에 고를 때부터
        if self.window is not None and stage != before:
            self._egg_stage_changed()
            self._apply_motions(self.window)
        if stage > before and self.window is not None:
            picker = self.picker()
            if picker is not None:
                self._say(picker.stage_up(stage))
            new = [m.key for m in self._motions() if m.stage == stage]
            if new and new[0] in self.window.brain.motions:   # 구간 오름 — 새 모션을 한 번 바로(말풍선 뒤 서 있으면)
                self.window.brain.show_motion(new[0], self._clock())
            for item in motions.reveals(roster.folder(self.character)):   # 원래 동작이 섞이는 구간(모나) — 새 동작부터 한 번
                if item.stage == stage and not self._dressed():
                    self.window.brain.debut(item.state, self._clock())

    def preview_motion(self, key: str) -> bool:
        """제작자 '모션 보기' — 호감도 모션(motion_*)은 해금과 무관하게 지금 옷에 그림이 있으면 바로 한 번(구석·말하기 중이면 안 함),
        그 밖의 목록 키(대기·이동·반응·구석·특수 — character/motion_catalog)는 Brain.preview로 지금 자리에서 한 번."""
        if self.window is None or self.character is None:
            return False
        if key.startswith(motions.SHOW):   # 추억 칸 — 호감도로 섞이는 원래 동작(모나)
            return self.window.brain.show_stage(key.removeprefix(motions.SHOW), self._clock())
        if not key.startswith("motion_"):
            return self.window.brain.preview(key, self._clock())
        spec = next((m for m in self._motions() if m.key == key), None)
        if spec is None or not all(n in self.window.frames for n in spec.names()):
            return False
        brain = self.window.brain
        brain.motions = {**brain.motions, key: spec}
        return brain.play_motion(key, self._clock())

    def _apply_motions(self, window) -> None:
        """열린 호감도 모션(구간까지, 입은 옷에 그림이 있는 것) → 펫 대기 번갈아 후보."""
        if self.character is None:
            return
        folder = roster.folder(self.character)
        weights = motions.unlocked(folder, self._current_stage(), getattr(window, "frames", {}), self._dressed())
        window.brain.set_motions({m.key: m for m in self._motions() if m.key in weights}, weights)

    def _apply_egg_stage(self, window) -> None:
        """베르타 알 단계(기획 12-05 보탬): ♥50부터 서 있는 알이 가끔 톡톡(character/egg_stages)."""
        from ..character import egg_stages
        egg = getattr(window.brain, "egg", None)
        if egg is not None:
            egg.wobble = self._current_stage() >= egg_stages.WOBBLE_FROM

    def _egg_stage_changed(self) -> None:
        """구간이 바뀌어 쓸 알 단계 세트 폴더가 달라지면 펫 창을 다시 만듦(그 세트 그림으로, 자리는 이어받음)."""
        from ..character import egg_stages
        window = self.window
        if window is None or self.character is None or getattr(window.brain, "egg", None) is None:
            return
        from .pet_window import staged
        folder = roster.folder(self.character)
        chosen = (egg_stages.set_dir(folder, self._current_stage(), paths.resource_dir() / "characters")
                  if staged(folder, config.load_outfit(self.character.key)) else None)   # load_frames와 같은 조건
        if (chosen.name if chosen is not None else "") != getattr(window.frames, "extra", {}).get("stageSet", ""):
            self._window_for = None
            self.sync_window()
        else:
            self._apply_egg_stage(window)

    def _dressed(self) -> bool:
        """지금 착장 폴더 그림을 입었는지 — 영상판 캐릭터(다래)는 그때 예전 시트 모션(motions.of)."""
        from .pet_window import dressed
        return dressed(roster.folder(self.character), config.load_outfit(self.character.key))

    def _motions(self):
        return motions.of(roster.folder(self.character), self._dressed())

    def set_paused(self, paused: bool) -> None:
        """앱 일시정지(사냥 안 할 때) — 대사 목소리도 멈추고 안 냄."""
        self._paused = bool(paused)
        if paused:
            self.voice.stop()

    def request_say(self, line, buttons=(), joy: float = 0.0) -> None:
        """미니게임 부탁 말 — 버튼이 붙을 수 있고, 시험이라 호감도(말풍선 점수)는 안 셈. joy = 기쁨 그림을 이어 갈 시간(초)."""
        if self.window is None:
            return

        from .companion_joy import joy_state

        def show() -> None:
            self.voice.stop()
            state = joy_state(self.window.brain.profile, self.window.frames) if joy else "stand"
            if state == "joy":
                self.window.brain.play_joy(state, self._clock(), cut_talk=True)
            elif state != "stand":
                self.window.hold_talk(joy)

        self.window.say(line, buttons=buttons, on_show=show, quest=True)

    # MinigameRequest가 묻는 것(minigame-spec 15-3절)
    @staticmethod
    def today() -> str:
        return today()

    def game_front(self) -> bool:
        return self._watcher is not None and self._watcher.is_game_active()

    def game_minutes_today(self) -> int:
        a = self.affinity
        return a.game_minutes if a is not None and a.day == today() else 0

    def request_reward(self, key: str, amount: int) -> bool:
        """부탁을 끝까지 도와준 그 동행의 호감도를 올려 바로 저장. 구간이 오른 말·모션은 고마워가 끝난 뒤(request_stage) — 할 게 있으면 True."""
        mine = self.character is not None and self.character.key == key and self.affinity is not None
        affinity = self.affinity if mine else Affinity.load(config.load_affinity(key), Rules.from_dict(config.load_affinity_rules()), key=key)
        if not affinity.reward(amount):
            return False
        config.save_character(affinity=(key, affinity.to_dict()))
        self.affinity_changed.emit()
        return mine and self._current_stage() != self._stage

    def request_stage(self) -> None:
        self._check_stage()
        self._refresh_quest()

    def _say(self, line, more: bool = False, note: str = "", quest: bool = False) -> None:
        """말풍선 + (줄에 목소리가 있고 그 팩에 파일이 있으면) 대사 목소리 — 글자가 나오기 시작할 때 함께.
        more = 끝에 ▼(누르면 다음 줄), note = 아래 작은 회색 진행 글, quest = 퀘스트·이벤트 말."""
        if self.window is None or not line:
            return

        def speak() -> None:   # 말풍선이 실제로 뜰 때(동작 중이면 끝난 뒤 — 사용자 12-10) 목소리도 같이
            self.voice.stop()  # 앞 대사 소리는 멈추고 새 것
            voice = getattr(line, "voice", None)
            if not voice or self._paused or not config.load_voice_lines() or self.character is None:
                return
            from .voice_lines import voice_file

            path = voice_file(self.character.pack, voice)
            if path is not None:
                self.voice.play(path)

        if quest:
            self.window.say(line, more=more, note=note, on_show=speak, quest=True)
        else:
            self.window.say(line, on_show=speak)
        if self.affinity is not None and self.affinity.spoke(self._clock(), today()):   # 말풍선 대사 — 행동 점수(25%)
            self._save_affinity()

    def _hold_talk(self, seconds: float) -> None:
        if self.window is not None:
            self.window.hold_talk(seconds)

    def _pick(self, situation: str):
        """지금 구간 대사로 고르기(구간 이하 줄, 지금 구간 줄 2배)."""
        picker = self.picker()
        value = self.affinity.value if self.affinity is not None else 0
        return picker.pick(situation, self._current_stage(), value) if picker is not None else None

    def picker(self) -> Picker | None:
        if self.character is None or not self.character.has_pet:
            return None
        key = roster.folder(self.character)
        if key not in self._lines:
            self._lines[key] = Picker(self._read_lines(key))
            self._fetch_lines(key)
        return self._lines[key]

    def _fetch_lines(self, folder: str) -> None:
        """원격 대사 갱신을 한 번(펫이 쓰일 때만). 받으면 같은 고르기 상태로 데이터만 바꾼다."""
        if folder in self._feeds:
            return
        from .character_lines_feed import LinesFeed
        feed = LinesFeed(folder, self)
        feed.updated.connect(lambda lines, key=folder: setattr(self._lines[key], "data", lines))
        self._feeds[folder] = feed
        feed.start()

    def _read_lines(self, folder: str) -> Lines:
        from .character_lines_feed import cache_path
        cache = cache_path(folder)
        try:
            return read(cache)  # 원격 갱신본(배포 없이 늘린 대사)이 있으면 그걸
        except (OSError, ValueError, UnicodeError):
            return read(paths.resource_dir() / "characters" / folder / "lines.json")

    def _make_window(self):
        from .pet_window import PetWindow, dressed, load_frames

        folder = roster.folder(self.character)
        outfit = config.load_outfit(self.character.key)
        from ..character import brain as brain_mod
        from ..character import egg_stages
        stage = self._current_stage()
        profile = profile_for(folder, dressed(folder, outfit))
        if not outfit:   # 베르타 ♥300: 단계 세트가 끌기·놓기 동작 표를 바꿈(알 없는 판 — brain.BERTA_HATCHED)
            chosen = egg_stages.set_dir(folder, stage, paths.resource_dir() / "characters")
            profile = brain_mod.stage_profile(folder, egg_stages.variant(chosen), profile)
        profile = profile.with_timing(config.load_pet_idle()).warmed(self._warm())
        frames = load_frames(folder, profile, outfit, stage=stage)   # 베르타: 구간별 알 단계 세트
        if not frames:
            _log.warning("펫 그림을 찾지 못함 — 펫 창 안 띄움")
            return None
        area = QGuiApplication.primaryScreen().availableGeometry()
        floor = Floor(area.left(), area.right(), area.bottom())
        # 게임 중 앉는 자리는 늘 그때 위치에서 가까운 화면 끝(사용자 11-30 '근처 구석으로') — 예전에 끌어 놓아 저장된
        # config character.corner는 읽지 않음(남아 있어도 동작에 영향 없음)
        brain = Brain(floor, profile=profile)
        brain.stage = stage   # 구간 뒤 대기 동작(Profile.stage_idle — 베르타 R20~R23)
        if self._last_pos is not None:
            brain.pos = (floor.clamp_x(self._last_pos[0]), min(self._last_pos[1], floor.y))
        game = (lambda: self._watcher.is_game_active()) if self._watcher is not None else (lambda: False)
        window = PetWindow(brain, frames, self.character.color, game_front=game, clock=self._clock,
                           outline=self.character.outline, blocked=self._blocked_fn(floor, profile),
                           boss=lambda: self._boss_source(), game_blocked=self._skillbar_blocked_fn(floor, profile))
        window.events.connect(self._on_events)
        self._window_for = self.character
        self._apply_egg_stage(window)
        self._apply_motions(window)
        self._refresh_quest(window)
        return window

    def set_boss_source(self, fn) -> None:
        """보스 체력바 신호(기획 12-02 — docs/pet-game-awareness-spec.md 2절): fn() → True 보임·False 없음·None 모름(영역 없음·감지 꺼짐).
        게임 중 보스가 없으면 펫이 돌아다니고, 보이면 구석, 모르면 예전처럼 늘 구석."""
        self._boss_source = fn

    def set_boss_life_source(self, fn) -> None:
        """보스 처치 판단용(기획 12-23): fn() → (보임 True·없음 False·모름 None, 확정 HP%)."""
        self._boss_life = fn

    def check_boss_kill(self) -> None:
        """보스를 잡으면 동행이 기쁨 모션 한 번(말풍선·소리·호감도 없음) — 판정은 공용 tracker/boss_gone, 때는 Brain.celebrate."""
        if self.window is None or not self.enabled:
            self._boss_kill = BossKill()   # 동행을 꺼 둔 동안의 전투는 세지 않음
            return
        present, hp = self._boss_life()
        now, brain = self._clock(), self.window.brain
        if self.request is not None:
            self.request.tick(present, now)
        killed = self._boss_kill.step(present, hp, now)
        if present:
            brain.celebrate(None, now)   # 기다리는 사이 보스가 다시 나타남
        elif killed:
            from .companion_joy import joy_state
            state = joy_state(brain.profile, self.window.frames)
            if state != "stand":
                brain.celebrate(state, now)

    def wants_boss_presence(self) -> bool:
        """펫이 떠 있는 동안 보스 탭이 존재 판정을 돌려야 함(게임 중 돌아다닐지 정하려고)."""
        return self.window is not None and self.enabled

    def _skillbar_blocked_fn(self, floor, profile):
        """게임 중 돌아다닐 때 막힌 구간 — 저장된 단축바 자리(skillbar_anchor)가 바닥 띠와 겹치면 그 x 구간만. 모르면 ()
        (알파: 그 밖의 아래 UI는 막지 않음 — docs/status.md)."""
        def blocked():
            from ..detect.skillbar_anchor import source_box_of
            box = source_box_of(config.load_skillbar().get("anchor"))
            if box is None:
                return ()
            from ..character import brain as brain_mod
            from ..character import floor_space
            x, y, w, h = box
            return floor_space.blocked_spans([(x, y, x + w, y + h)], floor, brain_mod.FIGURE_H * profile.scale)
        return blocked

    def _blocked_fn(self, floor, profile):
        """진짜 창모드(QA 11-26): 게임 창 중 보이는 부분이 바닥 띠와 겹치는 x 구간(논리 px). 모르면 ()."""
        def blocked():
            if self._watcher is None:
                return ()
            rects = self._watcher.visible_game_rects()
            if not rects:
                return ()
            from ..character import brain as brain_mod
            from ..character import floor_space
            from .dpi import screen_scale
            return floor_space.blocked_spans(floor_space.to_logical(rects, screen_scale()), floor,
                                             brain_mod.FIGURE_H * profile.scale)
        return blocked

    # ---- 사건 --------------------------------------------------------------------------------
    def _on_events(self, events: list) -> None:
        now = self._clock()
        picker = self.picker()
        for event in events:
            kind = event[0]
            if kind == "say" and picker is not None and self.window is not None:
                line = self._pick(event[1])
                if line is None and event[1] == "idle_extra_click":   # 대기 동작 클릭 대사가 없는 캐릭터(다래·레나 — 12-08 대기
                    line = self._pick("click_stand")                  # 늘리기로 idle_extra가 생김)는 서서 클릭 대사
                self._say(line)
            elif kind == "click" and self.affinity is not None:
                before = self.affinity.to_dict()
                self.affinity.poked(now, today())   # 25 퀘스트 '찔러 보기' + 행동 점수(25%)
                if self.affinity.to_dict() != before:
                    self._save_affinity()
                self._count_touch("click")
                if self.affinity.click(now):
                    self._save_affinity()
                    if picker is not None and self.window is not None:
                        self._say(self._pick("annoyed_click"))
            elif kind == "pet_done" and self.affinity is not None:
                result = self.affinity.petted(now, today())
                self._save_affinity()
                if result != "annoyed":
                    self._count_touch("pet")   # 아리아 50·150·비요른 200 — 쓰다듬기 끝까지(하루 제한은 퀘스트 값 먼저)
                if result == "annoyed" and picker is not None and self.window is not None:
                    self._say(self._pick("annoyed_pet"))
            elif kind == "corner_minute" and self.affinity is not None:
                # 1분마다 누적 — 저장은 오를 때·10분마다만(설정 동기화가 매분 올리지 않게), 끌 때 한 번 더
                got = self.affinity.corner_minute(today())
                if got or self.affinity.game_minutes % 10 == 0:
                    self._save_affinity()
                self._corner_quest_minute()
            elif kind == "say_text" and self.window is not None:   # 호감도 모션 말풍선(기획 12-14 — 녹음 없음)
                self._say(Line(event[1]))
            elif kind == "bubble_closed":   # 퀘스트 말풍선을 눌러 닫음
                self.voice.stop()
            elif kind == "drag_start":   # 잡힘 — 하던 말 목소리 멈춤(말풍선은 창이 지움, 사용자 11-28)
                self.voice.stop()
            elif kind == "bubble_button":
                if self.request is not None:
                    self.request.answer(event[1])
            elif kind == "quest_click":
                self.quest_click(poke=len(event) < 2 or event[1] != "bubble")
            elif kind == "quest_motion_done":   # 퀘스트 대화가 기다리던 모션이 끝남 → 다음 말(사용자 12-15)
                self.talk.motion_done()
            elif kind == "egg_pet_done":
                self._count_touch("egg_pet")   # 베르타 200 — 알 쓰다듬기 끝까지(하루 2번, 8-6절 — 호감도·첫 퀘스트엔 안 셈)
            elif kind == "egg_click":
                self._count("any_touch")   # 베르타 300 — 알 누르기도 '아무거나 만지기'(하루 1번)
            elif kind == "doze_pet" and now - self._doze_counted >= DOZE_PET_GAP:
                if self._count("doze_pet"):
                    self._doze_counted = now

    # ---- 게임 상황 대사(기획 12-02 — docs/pet-game-awareness-spec.md 5절) ----------------------------
    def _can_chat(self, now: float) -> bool:
        """에린 낮밤 대사를 해도 되는 때 — 펫이 보이고 서 있거나 돌아다님(보스 구석·끌리는 중·말하는 중·앉음이면 아님)."""
        window = self.window
        if not self.enabled or window is None or not window.isVisible():
            return False
        brain = window.brain
        return (brain.state in STANDING and not brain.dragging() and brain._goal != "corner"
                and not window.talking(now))

    def check_erinn(self) -> None:
        """에린 19:00(밤)·07:00(아침)이 되는 순간 한마디 — 같은 상황은 현실 2시간에 한 번, 못 할 때면 건너뜀(미루지 않음)."""
        if not self.enabled or self.window is None:
            self._erinn_night = None
            return
        from ..erinn_time import erinn_hm, is_night

        self._count("app_day")   # 이안 50·150 — 앱을 켠 날(하루 한 칸, 8-3절)
        if datetime.datetime.fromtimestamp(self._wall()).hour >= quests.LATE_HOUR:
            self._count("late_night")   # 현실 밤 10시 넘어 함께(다래 50 퀘스트 칸 — 하루 한 번, 받은 뒤만)
        night = is_night(erinn_hm(self._wall())[0])
        before, self._erinn_night = self._erinn_night, night
        if before is None or before == night:
            return
        if night and self.window.isVisible() and self._watcher is not None and self._watcher.is_game_active():
            self._count("erinn_night")   # 게임 중 에린의 밤 — 대사를 건너뛰어도 셈
        situation = "erinn_night" if night else "erinn_dawn"
        now = self._clock()
        last = self._erinn_said.get(situation)
        if (last is not None and now - last < ERINN_GAP) or not self._can_chat(now):
            return
        line = self._pick(situation)
        if line is not None:
            self._erinn_said[situation] = now
            self._say(line)

    # ---- 구간 퀘스트(기획 12-03 — docs/pet-game-awareness-spec.md 8절·8-1절) — 흐름은 quest_talk.QuestTalk ----------
    def _folder(self) -> str:
        return roster.folder(self.character) if self.character is not None else ""

    # QuestTalk 말하는 쪽(host)
    def talk_affinity(self):
        return self.affinity

    def talk_picker(self):
        return self.picker()

    def talk_folder(self) -> str:
        return self._folder()

    def talk_name(self) -> str:
        return self.character.name if self.character is not None else ""

    def talk_save(self) -> None:
        self._save_affinity()

    def talk_say(self, line, more: bool, note: str) -> None:
        self._say(line, more=more, note=note, quest=True)

    def talk_wear(self, key: str) -> None:
        """완료 순서 가운데 — 옷 해금 + 바로 입기(펫 창은 그 옷으로 다시)."""
        if self.character is None:
            return
        config.save_character(outfit=(self.character.key, key))
        self.outfit_changed(self.character.key)
        self.affinity_changed.emit()   # 동행 탭 카드 옷도

    def talk_claimed(self, _stage: int) -> None:
        """끝내기로 구간이 오름 — 구간 오름 말은 퀘스트 흐름이 순서대로 하니 저장 때 따로 말하지 않게 먼저 맞춤."""
        self._stage = self._current_stage()
        if self.window is not None:
            self._egg_stage_changed()
            self._apply_motions(self.window)

    def talk_motion(self, stage: int) -> str | None:
        """구간 오름 새 모션 한 번(말풍선 뒤 서 있으면). 틀었거나 말 끝에 틀도록 미뤘으면 'wait' — 끝날 때까지 퀘스트 대화가 기다림."""
        if self.window is None:
            return None
        new = [m.key for m in self._motions() if m.stage == stage]
        if new and new[0] in self.window.brain.motions:
            brain = self.window.brain
            brain.show_motion(new[0], self._clock())
            return self._wait_motion(new[0])
        return None

    def _wait_motion(self, key: str) -> str | None:
        """그 모션을 하는 중이거나 미뤄 뒀으면 끝나기를 기다림(brain이 ('quest_motion_done',)을 냄)."""
        brain = self.window.brain
        if (brain.state == "motion" and brain.motion_key == key) or brain._queued_motion == key:
            brain.quest_motion = key
            return "wait"
        return None

    def talk_event_motion(self, stage: int) -> str | None:
        """♥125 이벤트 가운데 — 그 구간 모션 한 번(아직 안 열렸어도, 말풍선 없이). 입은 옷에 그림이 없거나 구석·끌기 중이면 말풍선만.
        틀었으면 'wait' — 이어지는 말풍선(③)은 모션이 끝난 뒤(사용자 12-15)."""
        if self.window is None:
            return None
        spec = next((m for m in self._motions() if m.stage == stage), None)
        frames = getattr(self.window, "frames", {})
        if spec is None or not all(n in frames for n in spec.names()):
            return None
        brain = self.window.brain
        brain.motions = {**brain.motions, spec.key: spec}
        if brain.play_motion(spec.key, self._clock(), quiet=True, cut_talk=True):
            return self._wait_motion(spec.key)
        return None

    def talk_refresh(self) -> None:
        self._refresh_quest()

    def quest_state(self) -> str | None:
        """지금 캐릭터 퀘스트 표시 — 'offer'·'progress'·'done'·None."""
        if self.character is None or not self.character.has_pet:
            return None
        return self.talk.state()

    def _refresh_quest(self, window=None) -> None:
        """펫 머리 위 ! ? 와 누름 = 퀘스트 켜고 끄기(여러 줄 대사가 남았거나 그림 창이 떠 있으면 표시는 숨김)."""
        window = window or self.window
        if window is None:
            return
        if self.request is not None and self.request.active():
            window.set_mark(self.request.mark())
            window.brain.quest_click, window.brain.quest_talking = True, False
            window.brain.quest_start = self.request.mark() is not None
            return
        state = self.quest_state()
        busy = self.talk.busy()
        window.set_mark(None if busy else state)
        window.brain.quest_click = busy or state is not None
        window.brain.quest_talking = busy
        window.brain.quest_start = state not in (None, "progress")   # 회색 ?는 며칠씩 떠 있어 평소 클릭 반응 그대로
        if not self.talk.motion_wait:
            window.brain.quest_motion = None

    def _quest(self):
        return self.talk.quest()

    @property
    def _queue(self) -> list:   # 테스트·진단용
        return self.talk.queue

    @property
    def _picture(self):
        return self.talk.picture

    def _corner_quest_minute(self) -> None:
        """시엘 50·150 — 게임 중 구석에서 함께 30분 = 1칸(받은 뒤 분을 모아 퀘스트 진행에 저장, 껐다 켜도 이어짐)."""
        quest = self._quest()
        if quest is None or "corner_30m" not in dict(quest.goals) or not self.affinity.taken:
            return
        minutes = int(self.affinity.progress.get("corner_minutes", 0)) + 1
        if minutes >= quests.CORNER_MINUTES:
            minutes = 0
            self.affinity.progress["corner_minutes"] = 0
            self._count("corner_30m")
            return
        self.affinity.progress["corner_minutes"] = minutes
        if minutes % 10 == 0:
            self._save_affinity()

    def _count_touch(self, kind: str) -> None:
        """만지기 하나(쓰다듬기·찔러 보기·알 쓰다듬기) — 그 칸 + 베르타 300 '아무거나 만지기'(하루 1번, 12-08)."""
        self._count(kind)
        self._count("any_touch")

    def _count(self, kind: str) -> bool:
        """받은 퀘스트 칸 하나 셈(그 퀘스트에 그 칸이 있을 때만) → 저장·표시."""
        quest = self._quest()
        if quest is None or not quest.goals:
            return False
        if not self.affinity.count(kind, quest.goals, today(datetime.datetime.fromtimestamp(self._wall())),
                                   daily=quest.daily_limit(kind)):   # 퀘스트 하루 제한 먼저(8-5절)
            return False
        self._save_affinity()
        return True

    def companion(self, key: str) -> bool:
        """그 캐릭터가 함께하는 캐릭터이고 펫이 보임(동행 탭 부탁·추억이 펫으로 갈지)."""
        return self.character is not None and self.character.key == key and self.pet_visible()

    def card_quest(self, key: str) -> bool:
        """동행 탭 카드의 ! ?·부탁 — 함께하는 캐릭터·펫이 보이면 펫을 누른 것과 같이. 했으면 True(아니면 탭이 카드 옆 말풍선)."""
        if not self.companion(key):
            return False
        self.quest_click()
        return True

    def card_memory(self, key: str, quest) -> bool:
        """동행 탭 추억 — 함께하는 캐릭터·펫이 보이면 그림 3초 + 펫이 그 뒤 대사(quest None = ♥125 이벤트 다시 보기). 했으면 True."""
        if not self.companion(key):
            return False
        if quest is None:
            return self.talk.replay_event()
        return self.talk.replay(quest)

    def quest_click(self, poke: bool = True) -> None:
        """! → 받기 + quest_offer(여러 줄) · 회색 ? → quest_progress · 노란 ? → 끝내기(고마워 → 구간 오름) · 남은 줄 → 다음 줄.
        poke=False — 말풍선을 눌러 넘김(캐릭터를 찌른 게 아니라 '찔러 보기'·행동 점수 없음, QA 12-04)."""
        if self.request is not None and self.request.active():
            self.request.click()   # 시험 — 찔러 보기·행동 점수 없음
            return
        if self.affinity is None or self.window is None or self.talk.waiting():
            return   # 그림·모션을 끝까지 보여 주는 중 — 누름은 아무 일 없음(사용자 12-15)
        now = self._clock()
        before = self.affinity.to_dict()
        if poke:
            self.affinity.poked(now, today())   # 누름은 그대로 25 퀘스트 '찔러 보기' + 행동 점수(짜증 셈은 없음)
        if self.affinity.to_dict() != before:
            self._save_affinity()
        if poke:
            self._count_touch("click")
        if not self.talk.click():
            self._refresh_quest()
            self._say(self._pick("click_stand"))

    def cooking(self) -> None:
        """요리창이 열림 → '요리하는구나?' 한마디. 현실 10분에 한 번, 펫이 보이고 끌리는 중·말하는 중이 아닐 때만(건너뛴 건
        미루지 않음). 앉아 있으면 그림은 그대로 말풍선만."""
        window = self.window
        if not self.enabled or window is None or not window.isVisible():
            return
        now = self._clock()
        if self._cooking_said is not None and now - self._cooking_said < COOKING_GAP:
            return
        if window.brain.dragging() or window.talking(now):
            return
        line = self._pick("cooking")
        if line is not None:
            self._cooking_said = now
            self._say(line)

    def buff_gone(self, names: list[str]) -> None:
        """사라짐 경고 버프가 빠져 사라짐 소리가 남 → '{buff} 빠졌어' 말풍선(앉아 있으면 그림은 그대로, 말풍선만)."""
        if not self.enabled or self.window is None or not self.window.isVisible():
            return
        line = fill_buff(self._pick("buff_gone"), names)
        if line is not None:
            self._say(line)

    def _on_sound(self, _buff_id: str, path) -> None:
        """알림 소리 → 대사 목소리는 멈춤(알림 우선), 그 캐릭터 목소리면 호감도 +1·알아챔·말풍선.
        '캐릭터 목소리로 알림'을 꺼서 기본 녹음으로 울린 것도 고른 캐릭터 알림으로 봄(12-20) — 단 voice_alert 퀘스트는 캐릭터 목소리만."""
        self.voice.stop()
        if config.load_alert_voice_pack():   # 캐릭터 목소리로 알림이 울림 — 사용 기록용(호감도와 무관)
            self.voice_alert_day = today()
        if not self.enabled or self.character is None:
            return
        low = _buff_id if _buff_id in LOW_SITUATIONS else None   # 체력바 경고 — 그 바 말풍선(목소리 팩과 무관, 12-02)
        try:
            pack = path.parent.name
        except AttributeError:
            pack = None
        voiced = pack is not None and pack == self.character.pack
        from .notifier import SOUND_DIR
        stand_in = pack == SOUND_DIR.name and not config.load_alert_character_voice()   # 스위치 끔 → 기본 녹음이 그 캐릭터 대신
        if not (voiced or stand_in) or self.affinity is None:
            # 기본 녹음 등 다른 목소리(팩에 없는 알림은 기본 녹음으로 대신 남) — 호감도·알아챔 없음
            if low and self.window is not None and self.window.isVisible():
                self._say(self._pick(low))
            return
        self.affinity.alerted(self._clock(), today())  # 그 캐릭터 목소리 알림 — 행동 점수(25%)
        if not low and voiced:
            self._count("voice_alert")   # 레나 50·150 — 그 캐릭터 목소리 버프 알림 받기(8-3절)
        self._save_affinity()
        if self.window is not None:
            self.window.brain.notify(self._clock())
            picker = self.picker()
            if picker is not None:
                line = picker.alert(path.name)   # 그 캐릭터 녹음이면 녹음과 같은 문장 우선
                if line is None and low:
                    self._say(self._pick(low))
                else:
                    self.window.say(line)
