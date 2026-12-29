"""캐릭터 스티커(docs/minigame-spec.md 16-1절) — 칸 세기·완료 화면 줄·동행 탭 칸·PNG 저장."""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QFileDialog
from test_card_menu import DARE, _tab, app, cfg  # noqa: F401  (픽스처)
from test_minigame_window import play, solve, start, wait  # noqa: F401  (픽스처)

from mabinogi_addon import cloud_sync, config
from mabinogi_addon.character import roster, stickers
from mabinogi_addon.minigame.common import EASY, NORMAL, SHORT

WHO = roster.by_key(DARE)
CIEL = roster.CIEL


def saved(cfg, key=DARE):  # noqa: F811
    return json.loads(cfg.read_text(encoding="utf-8"))["character"].get("stickers", {}).get(key)


def pick(cfg, pack=DARE, **character):  # noqa: F811
    cfg.write_text(json.dumps({"voice": {"pack": pack, "v": config.VOICE_VERSION}, "character": character}), encoding="utf-8")


# ---- 세기 ----------------------------------------------------------------------------------------
def test_counts_by_level_caps_at_five_and_ignores_after_received(cfg):  # noqa: F811
    pick(cfg, affinity={DARE: {"value": 7}})
    assert stickers.solved(WHO, SHORT) is None and saved(cfg) is None
    assert stickers.solved(WHO, EASY) == stickers.Progress(1)
    assert stickers.solved(WHO, NORMAL) == stickers.Progress(3)
    assert stickers.solved(WHO, EASY).count == 4
    done = stickers.solved(WHO, NORMAL)                    # 4 + 2 → 5에서 멈추고 받음
    assert done == stickers.Progress(5, True) and saved(cfg) == {"count": 5, "got": True}
    before = cfg.read_bytes()
    assert stickers.solved(WHO, NORMAL) is None and cfg.read_bytes() == before
    assert config.load_affinity(DARE) == {"value": 7}      # 다른 칸은 그대로
    assert stickers.progress(CIEL.key) == stickers.Progress()
    assert stickers.receive(CIEL) == stickers.Progress(5, True)   # 칸과 상관없이 바로 받기


@pytest.mark.parametrize("raw", [None, 3, {"count": True}, {"count": "4"}, {"count": -2, "got": "yes"}])
def test_broken_saved_values_are_empty(cfg, raw):  # noqa: F811
    pick(cfg, stickers={DARE: raw})
    assert stickers.progress(DARE) == stickers.Progress()


def test_character_without_images_has_none(cfg, monkeypatch):  # noqa: F811
    pick(cfg)
    monkeypatch.delitem(stickers.NAMES, "모나")             # 그림이 아직 없는 새 동행
    assert stickers.solved(roster.MONA, NORMAL) is None and not stickers.receive(roster.MONA).got


# ---- 완료 화면 -----------------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["num", "fen", "sea"])
def test_clear_screen_line_with_companion_hidden(play, cfg, key):  # noqa: F811
    pick(cfg, pet=False)                                   # 동행을 꺼 두어도 고른 캐릭터
    start(play, key, EASY)
    solve(play)
    assert play.view == "clear" and play.panel.sticker.isVisible() and play.panel.sticker.text() == "다래 스티커 1/5"
    play.new_board()
    wait(play)
    assert not play.panel.sticker.isVisible()
    solve(play)
    assert play.panel.sticker.text() == "다래 스티커 2/5"
    play.open(key, SHORT)
    wait(play)
    solve(play)
    assert play.view == "clear" and not play.panel.sticker.isVisible() and saved(cfg)["count"] == 2


def test_clear_screen_full_then_no_line(play, cfg):  # noqa: F811
    pick(cfg, stickers={DARE: {"count": 4, "got": False}})
    start(play, "num", NORMAL)
    solve(play)
    assert play.panel.sticker.text() == "다래 스티커를 모두 받았어요. 동행 탭에서 저장할 수 있어요."
    play.new_board()
    wait(play)
    solve(play)
    assert play.view == "clear" and not play.panel.sticker.isVisible()


def test_owner_is_companion_at_the_moment_of_solving(play, cfg):  # noqa: F811
    pick(cfg)
    start(play, "num", EASY)
    config.save_voice_pack(CIEL.pack)
    solve(play)
    assert play.panel.sticker.text() == "시엘 스티커 1/5" and saved(cfg) is None and saved(cfg, CIEL.key)["count"] == 1


def test_request_and_light_games_do_not_count(play, cfg):  # noqa: F811
    pick(cfg)
    play.store.set_known("num")
    play.open_request("num", QRect(0, 0, 800, 600))
    wait(play)
    solve(play)
    assert play.view == "clear" and not play.panel.sticker.isVisible() and saved(cfg) is None
    play.close()
    from mabinogi_addon.ui import minigame_light
    assert "stickers" not in Path(minigame_light.__file__).read_text(encoding="utf-8")


def test_clear_screen_survives_config_failure(play, cfg, monkeypatch):  # noqa: F811
    pick(cfg)
    start(play, "num", EASY)

    def fail(*_a, **_k):
        raise OSError
    monkeypatch.setattr(config, "save_character", fail)
    solve(play)
    assert play.view == "clear" and not play.panel.sticker.isVisible()


# ---- 그림 ----------------------------------------------------------------------------------------
def test_every_companion_has_twelve_images_that_save_as_discord_png(app, tmp_path):  # noqa: F811
    people = [c for c in roster.ROSTER if c.has_pet and not c.coming_soon]
    assert len(people) == 9 and {roster.folder(c) for c in people} == set(stickers.NAMES)
    files = {p.relative_to(stickers.paths.resource_dir() / "stickers").as_posix()
             for p in (stickers.paths.resource_dir() / "stickers").rglob("*") if p.is_file()}
    assert len(files) == 108
    for who in people:
        made = [p for text in (True, False) for p in stickers.save_all(who, text, tmp_path)]
        assert len(made) == len(set(made)) == 12
        for path in made:
            data = path.read_bytes()
            assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) <= stickers.MAX_BYTES, path.name
            image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
            assert image.shape == (320, 320, 4) and image[0, 0, 3] == 0 and image[..., 3].max() == 255, path.name


def test_same_name_is_not_overwritten(app, tmp_path):  # noqa: F811
    target = tmp_path / stickers.file_name(WHO, "고마움", True)
    assert target.name == "다래_고마움_글자.png" and stickers.file_name(WHO, "고마움", False) == "다래_고마움.png"
    target.write_bytes(b"mine")
    names = [stickers.save_png(WHO, "고마움", True, target).name for _ in range(2)]
    assert names == ["다래_고마움_글자 (2).png", "다래_고마움_글자 (3).png"] and target.read_bytes() == b"mine"
    assert stickers.save_png(WHO, "고마움", True, tmp_path / "이름 v1.5").name == "이름 v1.5.png"


# ---- 동행 탭 -------------------------------------------------------------------------------------
def _open(cfg, name="다래", creator=True, **stick):  # noqa: F811
    tab, cards = _tab(cfg, creator=creator)
    config.save_character(stickers=(DARE, stick))
    card = cards[name]
    tab._hover_card(card)
    tab._hover_timer.timeout.emit()
    return tab, card


def test_everyone_sees_the_button_and_menu_fits_the_frame(app, cfg):  # noqa: F811
    tab, card = _open(cfg, creator=False)
    assert [b.text() for b in card.menu] == ["부탁", "추억", "옷장", "스티커"]
    card.menu_button("sticker").click()
    assert tab.open_panel() == "sticker"
    tab.close()
    tab, card = _open(cfg)
    rows = {}
    for b in card.menu:
        rows.setdefault(b.y(), []).append(b)
    low, high = rows[max(rows)], rows[min(rows)]
    assert [b.text() for b in low] == ["부탁", "추억", "옷장", "스티커"] and [b.text() for b in high] == ["시험"]
    assert low[-1].geometry().right() - low[0].x() <= 190
    assert not any(a.geometry().intersects(b.geometry()) for a in card.menu for b in card.menu if a is not b)
    card.menu_button("sticker").click()
    assert tab.open_panel() == "sticker"
    tab.set_creator(False)                                 # 로그아웃해도 스티커 칸은 그대로
    assert tab.open_panel() == "sticker" and card.menu_button("test") is None
    tab.close()


def test_locked_panel_shows_count_and_how_without_save(app, cfg):  # noqa: F811
    tab, card = _open(cfg, count=3, got=False)
    card.menu_button("memory").click()
    card.menu_button("sticker").click()
    panel = tab.sticker_panel
    assert tab.open_panel() == "sticker" and not tab.memory.isVisible()   # 한 번에 하나
    assert panel.title.text() == "스티커 3/5" and panel.note.text() == "퍼즐 쉬움·보통을 풀면 채워져요"
    assert [c.name for c in panel.cells] == list(stickers.NAMES["다래"])
    assert not panel.buttons and not any(c.unlocked or c.button.isVisible() for c in panel.cells)
    card.menu_button("sticker").click()
    assert tab.open_panel() is None
    tab.close()


def test_received_panel_saves_one_and_all_and_remembers_folder(app, cfg, tmp_path, monkeypatch):  # noqa: F811
    tab, card = _open(cfg, count=5, got=True)
    card.menu_button("sticker").click()
    panel, out = tab.sticker_panel, tmp_path / "저장"
    out.mkdir()
    assert panel.with_text.active and not panel.without_text.active and all(c.button.isVisible() for c in panel.cells)
    starts = []

    def save_name(_parent, _title, start, *_a, **_k):
        tab._maybe_close_drawer(QPoint(-50, -50))          # 고르는 동안 마우스가 밖이어도 칸은 그대로
        assert tab.open_panel() == "sticker"
        starts.append(Path(start))
        return str(out / Path(start).name), ""
    monkeypatch.setattr(QFileDialog, "getSaveFileName", save_name)
    panel.cells[0].button.click()
    assert starts[0].name == "다래_인사_글자.png" and (out / starts[0].name).is_file()
    assert config.load_sticker_folder() == str(out) and "저장했어요" in (panel.note.toolTip() or panel.note.text())
    panel.cells[0].button.click()                          # 다음엔 그 폴더에서, 비어 있는 이름으로
    assert starts[1] == out / "다래_인사_글자 (2).png"
    folders = []
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda _p, _t, start, *a: folders.append(start) or str(out))
    panel.without_text.click()
    panel.all_button.click()
    assert folders == [str(out)]
    assert {f"다래_{n}.png" for n in stickers.NAMES["다래"]} <= {p.name for p in out.iterdir()}
    assert len(list(out.iterdir())) == 8 and panel.note.text() == "6장을 저장했어요"
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a: "")   # 취소
    panel.all_button.click()
    assert len(list(out.iterdir())) == 8 and not panel.saving
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a: str(tmp_path / "없는 폴더"))
    panel.all_button.click()
    assert panel.note.text().startswith("저장하지 못했어요") and config.load_sticker_folder() == str(out)
    tab._maybe_close_drawer(QPoint(-50, -50))
    assert tab.open_panel() is None
    tab.close()


# ---- 동기화 --------------------------------------------------------------------------------------
def test_progress_syncs_but_folder_stays_on_this_pc():
    mine = {"character": {"stickers": {DARE: {"count": 1, "got": False}}, "stickerFolder": "C:/내 폴더"}}
    other = {"character": {"stickers": {DARE: {"count": 5, "got": True}}, "stickerFolder": "D:/다른 폴더"}}
    assert "stickerFolder" not in cloud_sync.strip_for_sync(mine)["character"]
    merged = cloud_sync.merge_incoming(other, mine, same_resolution=True)["character"]
    assert merged == {"stickers": {DARE: {"count": 5, "got": True}}, "stickerFolder": "C:/내 폴더"}
    assert "character" not in cloud_sync.merge_incoming({}, {"character": {"pet": True}}, same_resolution=True)
