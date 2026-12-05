import pytest

from mabinogi_addon.config import (
    AlertConfig,
    BuffSettings,
    load_buff_settings,
    load_memo,
    load_overlay_scales,
    load_overlay_state,
    save_buff_settings,
    save_memo,
    save_overlay_scales,
    save_overlay_state,
)


def test_overlay_scales_round_trip(tmp_path):
    path = tmp_path / "config.local.json"
    assert load_overlay_scales(path) == (150, 100)  # 기본값
    save_overlay_scales(200, 120, path)
    assert load_overlay_scales(path) == (200, 120)


def test_game_exe_round_trip(tmp_path):
    from mabinogi_addon.config import load_game_exe, save_game_exe

    path = tmp_path / "config.local.json"
    assert load_game_exe(path) is None
    save_game_exe("Client.exe", path)
    assert load_game_exe(path) == "client.exe"  # 소문자 정규화


def test_memo_round_trip(tmp_path):
    path = tmp_path / "config.local.json"
    assert load_memo(path) == {}
    save_memo("메모\n내용", True, 20, path=path)
    assert load_memo(path) == {
        "text": "메모\n내용",
        "locked": True,
        "fontSize": 20,
        "enabled": True,
    }
    save_memo("메모\n내용", True, 20, enabled=False, path=path)
    assert load_memo(path).get("enabled") is False


def test_voice_pack_round_trip(tmp_path):
    from mabinogi_addon.config import load_voice_pack, save_voice_pack

    path = tmp_path / "config.local.json"
    assert load_voice_pack(path) == ""  # 기본(녹음)
    save_voice_pack("부드러운 여성", path)
    assert load_voice_pack(path) == "부드러운 여성"
    save_voice_pack("", path)  # 기본으로 되돌리기
    assert load_voice_pack(path) == ""


def test_toast_corner_round_trip(tmp_path):
    from mabinogi_addon.config import load_toast_corner, save_toast_corner

    path = tmp_path / "config.local.json"
    assert load_toast_corner(path) == "br"  # 기본 우하단
    save_toast_corner("tl", path)
    assert load_toast_corner(path) == "tl"
    save_toast_corner("엉뚱", path)  # 잘못된 값은 기본으로
    assert load_toast_corner(path) == "br"


def test_overlay_state_round_trip(tmp_path):
    path = tmp_path / "config.local.json"
    assert load_overlay_state("buffTracker", path) is None
    save_overlay_state(321, 654, True, "buffTracker", path)
    assert load_overlay_state("buffTracker", path) == {
        "x": 321,
        "y": 654,
        "locked": True,
    }


def test_round_trip(tmp_path):
    path = tmp_path / "config.local.json"
    items = [
        BuffSettings(id="vivace", show_duration=True),
        BuffSettings(
            id="magic_speed",
            show_duration=False,
            hidden=True,
            alert=AlertConfig(enabled=False, before_sec=10, sound=False),
        ),
    ]
    save_buff_settings(items, path)
    loaded = load_buff_settings(path)

    assert [s.id for s in loaded] == ["vivace", "magic_speed"]  # 순서 보존
    assert loaded[1].hidden is True
    assert loaded[1].show_duration is False
    assert loaded[1].alert.before_sec == 10
    assert loaded[1].alert.enabled is False


def test_defaults_for_missing_fields(tmp_path):
    path = tmp_path / "config.local.json"
    path.write_text('{"buffTracker": {"buffs": [{"id": "x"}]}}', encoding="utf-8")
    loaded = load_buff_settings(path)
    assert loaded[0].id == "x"
    # 기본값: 오버레이 표시만 ON, 지속시간·종료알림은 OFF
    assert loaded[0].hidden is False
    assert loaded[0].show_duration is False
    assert loaded[0].alert.enabled is False
    assert loaded[0].alert.before_sec == 30


def test_missing_file_is_empty(tmp_path):
    assert load_buff_settings(tmp_path / "nope.json") == []


def test_save_preserves_other_sections(tmp_path):
    path = tmp_path / "config.local.json"
    path.write_text('{"party": {"keywords": ["글렌"]}}', encoding="utf-8")
    save_buff_settings([BuffSettings(id="vivace")], path)
    import json

    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["party"]["keywords"] == ["글렌"]  # 다른 섹션 보존
    assert data["buffTracker"]["buffs"][0]["id"] == "vivace"


def test_soft_female_pack_is_one_folder_with_user_recordings():
    """0.55.2(사용자 요청 11-22): '부드러운 여성' 11개를 새 녹음으로 교체 — '부드러운 여성2'는 별도 팩으로 남지 않음, 이름 12개 그대로."""
    from mabinogi_addon import paths
    from mabinogi_addon.ui.notifier import alert_files as notifier_alert_files
    from mabinogi_addon.ui.notifier import list_voice_packs
    packs = list_voice_packs()
    assert "부드러운 여성" in packs and "부드러운 여성1" not in packs and "부드러운 여성2" not in packs  # 0.55.7 교체 폴더도 안 남음
    folder = paths.resource_dir() / "sounds" / "부드러운 여성"
    assert sorted(notifier_alert_files(folder)) == sorted([
        "비바체 연장.mp3", "비바체 연장2.mp3", "상태지원 알림.mp3", "상태지원 알림2.mp3", "전장의 서곡 연장.mp3",
        "전장의 서곡 연장2.mp3", "투아림 부스트 발동 직전.mp3", "투아림 부스트 발동 직전2.mp3",
        "햄 버닝 연장.mp3", "햄 버닝 연장2.mp3", "행진곡 연장.mp3", "행진곡 연장2.mp3"])  # 11-24 투아림 2차 녹음 추가, 12-05 팩별 파티 알림 지움(파티 알림은 늘 기본 소리)
    assert (folder / "비바체 연장.mp3").stat().st_size > 30_000   # 새 녹음(약 170~190kbps, 2초 넘음 — 예전 32kbps는 1만 바이트대)


@pytest.mark.parametrize("pack", ["화난 여성", "조용한 여성"])  # 0.55.2·0.55.3 사용자 녹음 팩
def test_user_recorded_pack_added_and_falls_back_for_missing(monkeypatch, pack):
    """사용자 요청 11-22: 폴더만으로 목록에 나옴, 파일은 '부드러운 여성' 이름의 부분집합,
    없는 '파티 알림'은 기본 녹음본으로 폴백."""
    from mabinogi_addon import config, paths
    from mabinogi_addon.ui import notifier
    assert pack in notifier.list_voice_packs()
    root = paths.resource_dir() / "sounds"
    angry = notifier.alert_files(root / pack)  # 인사.mp3(카드 인사 녹음)는 알림 파일로 세지 않음
    soft = notifier.alert_files(root / "부드러운 여성")
    # 11-24 투아림 2차 녹음(투아림 부스트 발동 직전2.mp3)이 들어와 12개
    assert len(angry) == 12 and angry <= soft and "파티 알림.mp3" not in angry
    assert "투아림 부스트 발동 직전2.mp3" in angry
    monkeypatch.setattr(config, "load_voice_pack", lambda *a, **k: pack)
    assert notifier.sound_path("비바체 연장.mp3") == notifier.SOUND_DIR / pack / "비바체 연장.mp3"
    assert notifier.sound_path("파티 알림.mp3") == notifier.SOUND_DIR / "파티 알림.mp3"
