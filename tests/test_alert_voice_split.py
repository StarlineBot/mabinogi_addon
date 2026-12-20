"""동행 캐릭터는 그대로, 알림만 기본 목소리(docs/alert-voice-split-spec.md, 사용자 12-20).

동행 탭 '캐릭터 목소리로 알림'(기본 켬): 끄면 고른 캐릭터·펫·호감도(알림 +1·말풍선)는 그대로, 알림 소리만 기본 녹음.
목소리 퀘스트(voice_alert)와 featureUsage character_voice는 캐릭터 목소리로 울렸을 때만.
"""
from __future__ import annotations

from mabinogi_addon import config
from mabinogi_addon.character import quests, roster
from tests.test_quests_more import KEY, _controller, app, cfg  # noqa: F401 — 픽스처 재사용

LENA = roster.by_key(KEY["레나"])
FILE = "비바체 연장.mp3"


def test_switch_off_keeps_character_and_plays_flat(cfg):
    from mabinogi_addon.ui.notifier import SOUND_DIR, sound_path
    config.save_voice_pack(LENA.pack)
    assert config.load_alert_character_voice() is True                 # 없으면 켬
    assert sound_path(FILE) == SOUND_DIR / LENA.pack / FILE
    config.save_character(alertCharacterVoice=False)
    assert sound_path(FILE) == SOUND_DIR / FILE                          # 알림만 기본 녹음
    assert config.load_voice_pack() == LENA.pack and roster.by_pack(config.load_voice_pack()) is LENA   # 캐릭터·펫 그대로
    assert config.load_alert_voice_pack() == ""
    config.save_character(alertCharacterVoice=True)
    assert sound_path(FILE) == SOUND_DIR / LENA.pack / FILE              # 다시 켜면 팩


def test_switch_off_alert_still_raises_affinity_but_not_voice_quest(app, cfg, monkeypatch):  # noqa: F811
    from mabinogi_addon.ui.notifier import SOUND_DIR
    ctrl, fake = _controller(monkeypatch, "레나", 49, 1, taken=True)
    try:
        alerts = []
        real = ctrl.affinity.alerted
        monkeypatch.setattr(ctrl.affinity, "alerted", lambda *a: alerts.append(1) or real(*a))
        config.save_character(alertCharacterVoice=False)
        ctrl._on_sound("vivace", SOUND_DIR / FILE)                       # 스위치 끔 → 기본 녹음으로 울림
        assert alerts == [1] and ctrl.affinity.progress == {}            # 호감도 +1, 목소리 퀘스트는 안 셈
        assert not ctrl.voice_used_today()
        config.save_character(alertCharacterVoice=True)
        ctrl._on_sound("vivace", SOUND_DIR / FILE)                       # 켬인데 기본 녹음(팩에 없는 알림 대신) → 예전처럼 없음
        assert alerts == [1]
        ctrl._on_sound("vivace", SOUND_DIR / LENA.pack / FILE)           # 캐릭터 목소리 → 둘 다
        assert alerts == [1, 1] and ctrl.affinity.progress == {"voice_alert": 1} and ctrl.voice_used_today()
    finally:
        ctrl.window = None
        ctrl.shutdown()


def test_voice_quest_line_says_turn_voice_on(app, cfg, monkeypatch):  # noqa: F811
    ctrl, fake = _controller(monkeypatch, "레나", 49, 1, taken=True)
    try:
        assert quests.VOICE_OFF_NOTE not in ctrl.talk.note_text()
        config.save_character(alertCharacterVoice=False)
        assert ctrl.talk.note_text().endswith(f" · {quests.VOICE_OFF_NOTE}")
    finally:
        ctrl.window = None
        ctrl.shutdown()


def test_tab_switch_saves_previews_and_disables_without_character(app, cfg, monkeypatch):  # noqa: F811
    from mabinogi_addon.ui import character_tab as ct
    played = []
    monkeypatch.setattr(ct.CharacterTab, "_play_sample", lambda self, pack: played.append(pack))
    tab = ct.CharacterTab()
    assert not tab.alert_voice_switch.isEnabled() and tab.alert_voice_switch.isChecked()   # 캐릭터 없음 → 흐리게
    tab.choose(roster.by_key(KEY["레나"]))
    assert tab.alert_voice_switch.isEnabled()
    changed, pack_changed = [], []
    tab.alert_voice_changed.connect(lambda: changed.append(1))
    tab.voice_pack_changed.connect(lambda: pack_changed.append(1))
    tab.alert_voice_switch.setChecked(False)
    assert config.load_alert_character_voice() is False and played[-1] == "" and changed == [1]
    assert config.load_voice_pack() == LENA.pack and [c for c in tab.cards if c.selected()][0].character is LENA
    tab.alert_voice_switch.setChecked(True)
    assert config.load_alert_character_voice() is True and played[-1] == LENA.pack and changed == [1, 1]
    assert pack_changed == []                                            # 캐릭터 바뀜 신호(펫 다시 만들기)는 없음


def test_diagnostics_line_shows_alert_voice_state(cfg):
    from mabinogi_addon import diagnostics
    config.save_voice_pack(LENA.pack)
    assert f"알림 목소리: {LENA.pack}\n" in diagnostics.header_text() + "\n"
    config.save_character(alertCharacterVoice=False)
    assert f"알림 목소리: {LENA.pack}(알림은 기본 녹음)" in diagnostics.header_text()
