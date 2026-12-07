"""호감도 A안·구간 퀘스트 ! ? (기획 12-03 — docs/pet-game-awareness-spec.md 8절·8-1절)."""
from __future__ import annotations

import datetime
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from mabinogi_addon import config, paths
from mabinogi_addon.character import affinity as aff
from mabinogi_addon.character import brain as br
from mabinogi_addon.character import lines as ln
from mabinogi_addon.character import outfits, quests

GOALS50 = quests.QUESTS["다래"][50].goals


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "LOCAL_CONFIG_PATH", path)
    real_read, real_write = config._read_local_config, config._write_local_config
    monkeypatch.setattr(config, "_read_local_config", lambda *a, **k: real_read(path))
    monkeypatch.setattr(config, "_write_local_config", lambda data, *a, **k: real_write(data, path))
    return path


def _at(value, cleared, **extra):
    return aff.Affinity.load({"rules": 2, "value": value, "cleared": cleared, **extra})


# ---- A안 ---------------------------------------------------------------------------------------
def test_a_plan_max_150_stage_table_stops_and_floor():
    assert aff.MAX_VALUE == 150 and aff.STAGES == (0, 25, 50, 75, 150) and set(aff.STAGES) <= set(ln.STAGES)
    assert all(set(st) <= set(ln.STAGES) for st in aff.STAGES_BY_KEY.values())   # 베르타 100·300 구간 대사도 버리지 않음
    for cleared, stop in enumerate((24, 49, 74, 149, 150)):
        a = _at(0, cleared)
        a.value = aff.STAGES[cleared]
        assert a.ceiling() == stop and a.floor() == aff.STAGES[cleared]
    a = _at(140, 3)
    assert a.stage == 75 and a.next_stage() == 150 and not a.at_ceiling()
    a.value = 149
    assert a.at_ceiling()
    assert aff.Affinity.load({"value": 120}).value == 120   # 예전 최대 100을 넘는 값도 그대로 읽음
    assert aff.Affinity.load({"value": 999}).value == 150
    b = aff.Affinity()
    b.set_value(100)
    assert b.cleared == 3 and b.stage == 75   # 100은 이제 75 구간(150 퀘스트 전)
    b.set_value(150)
    assert b.cleared == 4 and b.stage == 150 and b.next_stage() is None


def test_hundred_level_outfits_and_lines_moved_to_150():
    for folder, items in outfits.OUTFITS.items():   # 비요른은 최대 300이라 100·300(12-07)
        assert [o.level for o in items] == ([0, 100, 300] if folder == "비요른" else [0, 50, 150])
    for folder in ("Starline", "다래", "레나", "아리아", "이안", "시엘"):
        data = ln.read(paths.resource_dir() / "characters" / folder / "lines.json")
        stages = {line.stage for items in data.lines.values() for line in items}
        assert 100 not in stages
        for situation in ln.QUEST_SITUATIONS:   # 25 퀘스트 대사는 모두에게
            assert any(line.stage == 25 for line in data.lines[situation]), (folder, situation)


# ---- 받기 흐름 ----------------------------------------------------------------------------------
def test_quest_flow_offer_take_progress_done_claim_without_auto_clear():
    a = _at(24, 0)
    assert quests.state(a, "레나") == "offer"               # 구간 끝 + 안 받음 → 노란 !
    assert not a.claim()                                   # 받기 전엔 끝낼 수 없음
    assert a.take() and quests.state(a, "레나") == "progress" and not a.take()
    for kind in aff.QUEST_KINDS:
        a.quest[kind] = {"last": "", "run": 2, "done": True}
    a._settle()
    assert a.cleared == 0 and a.stage == 0 and quests.state(a, "레나") == "done"   # 다 채워도 저절로 안 끝남
    assert a.claim() and a.cleared == 1 and a.value == 25 and a.stage == 25 and not a.taken
    a.value = 49
    assert quests.state(a, "레나") == "offer" and quests.state(a, "다래") == "offer"   # 50 퀘스트(8-1·8-3절)
    assert quests.state(a, "Starline") is None and quests.state(a, "시엘") == "offer"   # Starline 50 없음, 시엘은 흰 후드 코트(12-03)
    assert quests.of("Starline", 50) is None and quests.of("레나", 25) is quests.FIRST


def test_no_marker_below_ceiling_and_text_lines():
    a = _at(20, 0)
    assert quests.state(a, "다래") is None
    assert quests.card_text(a, "다래", "다래").startswith("퀘스트: 2일 연속")
    b = _at(30, 1)
    assert quests.card_text(b, "다래", "다래") == "♥ 49에서 다음 이야기" and quests.card_text(b, "Starline", "Starline") == "다음 이야기는 준비 중이에요"
    b.value = 49
    b.take()
    assert quests.progress_text(b, "다래", "다래") == "다래와 조금 더 친해지기 0/3"


def test_dare_50_counts_only_after_taking_daily_late_night_and_claim():
    a = _at(49, 1)
    assert not a.count("erinn_night", GOALS50)              # 받기 전엔 안 셈
    assert a.take()
    for _ in range(5):
        a.count("erinn_night", GOALS50)
    assert a.progress["erinn_night"] == 3                    # 목표에서 멈춤
    assert a.count("late_night", GOALS50, "2026-12-03", daily=True)
    assert not a.count("late_night", GOALS50, "2026-12-03", daily=True)   # 하루 한 번
    assert a.count("late_night", GOALS50, "2026-12-04", daily=True)
    assert quests.state(a, "다래") == "progress" and a.quest_count(GOALS50) == (2, 3)
    assert not a.count("unknown", GOALS50)
    for _ in range(3):
        a.count("doze_pet", GOALS50)
    assert quests.state(a, "다래") == "done"
    saved = aff.Affinity.load(a.to_dict())                   # 저장 → 다시 읽어도 그대로
    assert saved.taken and saved.progress == a.progress and quests.state(saved, "다래") == "done"
    assert saved.claim(GOALS50) and saved.cleared == 2 and saved.value == 50 and saved.progress == {}


# ---- 대사 데이터 ------------------------------------------------------------------------------------
def test_multi_line_group_parses_and_long_group_is_dropped():
    data = ln.parse(('{"schemaVersion": 2, "character": "x", "lines": {"quest_offer": ['
                     '{"lines": ["하나", "둘", "셋"], "stage": 50}, {"lines": ["좋아", "' + "가" * 31 + '"], "stage": 50}]}}')
                    .encode())
    (line,) = data.lines["quest_offer"]
    assert (line.text, line.more, line.stage) == ("하나", ("둘", "셋"), 50)
    dare = ln.read(paths.resource_dir() / "characters" / "다래" / "lines.json")
    picker = ln.Picker(dare)
    offer = picker.quest("quest_offer", 50)
    assert offer.text == "…저기, 잠깐 시간 괜찮아?" and len(offer.more) == 4
    thanks = picker.quest("quest_thanks", 50)
    assert thanks.text == "약속… 지켜 줬네. …잠깐만." and thanks.more[-1] == "옷은 편해졌어도… 알림은 안 놓칠게. 걱정 마."
    assert picker.quest("quest_offer", 75) is None


# ---- brain -------------------------------------------------------------------------------------
def test_brain_quest_click_replaces_click_reaction_and_doze_rub_counts_without_waking():
    b = br.Brain(br.Floor(0, 1000, 700))
    b.state = "stand"
    b.press(0, 500, 600)
    assert ("click",) in b.release(0.1)
    b.state = "stand"
    b.quest_click = True
    for i in range(8):   # 잇따라 눌러도 클릭 셈(짜증)·클릭 대사 없이 퀘스트만
        b.press(i, 500, 600)
        assert b.release(i + 0.1) == [("quest_click",)]
        b.state = "stand"
    dozer = br.Brain(br.Floor(0, 1000, 700), profile=br.profile_for("다래", False))
    dozer.state = dozer.profile.doze_state
    assert dozer.zzz()
    events = []
    x, t = 500.0, 0.0
    for step in range(12):
        x += 40 if step % 2 == 0 else -40
        t += 0.1
        events += dozer.hover(t, x, True)
    assert events.count(("doze_pet",)) >= 1 and dozer.zzz()   # 깨지 않음


# ---- 컨트롤러 ------------------------------------------------------------------------------------
class _Window:
    def __init__(self):
        self.said, self.more, self.notes, self.marks = [], [], [], []
        self.brain = br.Brain(br.Floor(0, 1000, 700))

    def say(self, line, mood="normal", more=False, note=""):
        self.said.append(line.text if not isinstance(line, str) else line)
        self.more.append(more)
        self.notes.append(note)

    def set_mark(self, kind):
        self.marks.append(kind)

    def isVisible(self):  # noqa: N802
        return True

    def talking(self, now=None):
        return False

    def stop(self):
        pass

    def deleteLater(self):  # noqa: N802
        pass

    def log_state(self, why):
        pass


def _controller(monkeypatch, value=49, cleared=1, **extra):
    from mabinogi_addon.ui import character_controller as cc

    config.save_voice_pack("조용한 여성")
    config.save_character(affinity=("조용한 여성", {"rules": 2, "value": value, "cleared": cleared, **extra}))
    ctrl = cc.CharacterController()
    ctrl.set_enabled(True)
    ctrl.window = fake = _Window()
    ctrl._window_for = ctrl.character
    monkeypatch.setattr(ctrl, "sync_window", lambda: None)   # 옷을 갈아입어도 창을 다시 만들지 않음(가짜 창)
    ctrl._refresh_quest()
    return ctrl, fake


def test_controller_dare_50_offer_pages_with_more_and_counts(app, cfg, monkeypatch):
    ctrl, fake = _controller(monkeypatch)
    try:
        assert fake.marks[-1] == "offer" and fake.brain.quest_click
        ctrl._on_events([("quest_click",)])
        assert ctrl.affinity.taken and fake.said == ["…저기, 잠깐 시간 괜찮아?"]
        assert fake.more == [True] and fake.notes == ["다래와 조금 더 친해지기 0/3"]
        assert fake.marks[-1] is None                       # 여러 줄 대사 중엔 표시 숨김
        for _ in range(4):
            ctrl._on_events([("quest_click",)])
        assert fake.said[-1] == "조금만 더 같이 있어 주면… 그때 갈아입을게." and fake.more[-1] is False
        assert fake.marks[-1] == "progress" and fake.brain.quest_click
        ctrl._on_events([("doze_pet",), ("doze_pet",)])     # 1분에 한 번만
        assert ctrl.affinity.progress == {"doze_pet": 1}
        late = datetime.datetime(2026, 12, 3, 22, 30).timestamp()
        ctrl._wall = lambda: late
        ctrl.check_erinn()
        ctrl.check_erinn()
        assert ctrl.affinity.progress["late_night"] == 1
        ctrl._on_events([("quest_click",)])                 # 회색 ? → 진행 대사 + 진행 글
        assert fake.said[-1] == "아직 조금 남았어… 천천히 해도 돼." and fake.notes[-1] == "다래와 조금 더 친해지기 0/3"
    finally:
        ctrl.window = None
        ctrl.shutdown()


def test_controller_dare_50_claim_outfit_picture_then_rest(app, cfg, monkeypatch):
    from mabinogi_addon.ui import quest_picture as qp

    ctrl, fake = _controller(monkeypatch, taken=True,
                             questProgress={"erinn_night": 3, "late_night": 2, "doze_pet": 3})
    clock = [0.0]
    real = qp.QuestPicture
    monkeypatch.setattr(qp, "QuestPicture", lambda pixmap: real(pixmap, clock=lambda: clock[0]))
    try:
        assert fake.marks[-1] == "done"
        ctrl._on_events([("quest_click",)])                 # 노란 ? → 첫 줄(▼), 구간 50
        assert ctrl.affinity.stage == 50 and fake.said[-1] == "약속… 지켜 줬네. …잠깐만." and fake.more[-1]
        assert config.load_outfit("조용한 여성") == ""
        ctrl._on_events([("quest_click",)])                 # → 옷 + 가운데 그림
        assert config.load_outfit("조용한 여성") == "frill_pajama" and ctrl._picture is not None
        picture = ctrl._picture
        assert picture.isVisible() and abs(picture.picture_rect().width() - picture.width() * 0.6) < 1
        n = len(fake.said)
        ctrl._on_events([("quest_click",)])                 # 그림이 떠 있는 동안 누름은 무시
        assert len(fake.said) == n
        clock[0] = 3.0 + 0.36                               # 3초 + 사라짐 → 닫힘 → 다음 줄
        picture.step()
        assert ctrl._picture is None and fake.said[-1] == "후… 이쪽이 훨씬 편해."
        for _ in range(4):
            ctrl._on_events([("quest_click",)])
        assert fake.said[-1] == "옷은 편해졌어도… 알림은 안 놓칠게. 걱정 마." and fake.more[-1] is False
        assert "…이 열쇠" not in " ".join(fake.said)       # 50 구간 오름 말은 그림 퀘스트가 대신함
        assert not ctrl._queue and fake.marks[-1] is None and not fake.brain.quest_click
    finally:
        ctrl.window = None
        ctrl.shutdown()


def test_picture_closes_on_click_and_fades(app):
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QPixmap

    from mabinogi_addon.ui.quest_picture import QuestPicture
    clock = [0.0]
    pixmap = QPixmap(str(paths.resource_dir() / quests.QUESTS["다래"][50].picture))
    assert abs(pixmap.width() / pixmap.height() - 16 / 9) < 0.01   # 크기는 파일에서 읽음(그림을 바꿔 껴도 그대로)
    picture = QuestPicture(pixmap, QRect(0, 0, 1600, 900), clock=lambda: clock[0])
    closed = []
    picture.closed.connect(lambda: closed.append(1))
    picture.start()
    clock[0] = 0.1
    assert 0 < picture.opacity() < 1
    clock[0] = 1.0
    assert picture.opacity() == 1.0
    picture.close_now()
    clock[0] = 1.2
    assert 0 < picture.opacity() < 1 and not picture.finished()
    clock[0] = 1.4
    picture.step()
    assert closed == [1] and not picture.isVisible()


def test_pet_window_bubble_more_note_and_mark(app):
    from mabinogi_addon.ui.pet_window import MORE_SECONDS, PetWindow, load_frames
    profile = br.profile_for("다래", False)
    frames = load_frames("다래", profile, "")
    clock = [10.0]
    w = PetWindow(br.Brain(br.Floor(0, 1000, 700), profile=profile), frames, "#7a5cff", clock=lambda: clock[0])
    w.set_mark("offer")
    assert w.mark() == "offer"
    w.say("하나", more=True, note="다래와 조금 더 친해지기 0/3")
    assert w.more() and w.note() == "다래와 조금 더 친해지기 0/3"
    clock[0] += MORE_SECONDS - 1
    assert w.talking()                                   # ▼ 대사는 오래 떠 있음
    w.grab()
    w.hush()
    assert not w.more() and w.note() == ""
    w.set_mark("nope")
    assert w.mark() is None


def test_card_shows_mark_and_routes_click(app, cfg, monkeypatch):
    import json

    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from mabinogi_addon.ui import character_tab as ct
    cfg.write_text(json.dumps({"voice": {"pack": "조용한 여성"}, "character": {"affinity": {
        "조용한 여성": {"rules": 2, "value": 49, "cleared": 1}}}}), encoding="utf-8")
    tab = ct.CharacterTab()
    cards = {c.character.name: c for c in tab.cards}
    assert cards["다래"].mark() == "offer" and cards["레나"].mark() is None
    asked = []
    tab.quest_handler = lambda key: asked.append(key) or True
    card = cards["다래"]
    rect = card.mark_rect()
    assert not rect.isEmpty() and rect.top() > card.bar_rect(card.card_rect()).bottom()
    event = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, rect.center(), QPointF(rect.center()),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    card.mouseReleaseEvent(event)
    assert asked == ["조용한 여성"]


# ---- 퀘스트 대화 중 누름(사용자 12-04 '말풍선을 눌러도 진행이 안 됨, 캐릭터를 누르면 클릭 모션이 나옴') ----------------------
def test_brain_quest_talking_press_only_advances_without_click_motion_but_drag_stays():
    b = br.Brain(br.Floor(0, 1000, 700))
    b.state, b.quest_click, b.quest_talking = "stand", True, True
    b.press(0, 500, 600)
    assert b.release(0.1) == [("quest_click",)] and b.state == "stand"   # 클릭 반응 그림(surprise) 없음
    b.quest_talking = False                                              # ! ? 만 떠 있을 땐 예전처럼 그림 반응
    b.press(1, 500, 600)
    assert b.release(1.1) == [("quest_click",)] and b.state == "surprise"
    b.state, b.quest_click, b.quest_talking = "stand", True, True
    b.press(2, 500, 600)
    b.move(2.1, 560, 540)                                                # 6px 넘게 움직이면 끌기 그대로
    assert b.dragging()
    assert ("quest_click",) not in b.release(2.2)


def test_controller_quest_talk_bubble_press_advances_without_poke(app, cfg, monkeypatch):
    ctrl, fake = _controller(monkeypatch)
    try:
        ctrl._on_events([("quest_click",)])                              # ! → 받기 + 첫 줄(▼)
        assert fake.more[-1] and fake.brain.quest_talking
        poked = []
        monkeypatch.setattr(ctrl.affinity, "poked", lambda *a: poked.append(a))
        n = len(fake.said)
        ctrl._on_events([("quest_click", "bubble")])                     # 말풍선 누름 → 다음 줄, 찔러 보기 없음
        assert len(fake.said) == n + 1 and poked == []
        fake.brain.state = "stand"
        fake.brain.press(0, 500, 600)
        events = fake.brain.release(0.1)                                 # 캐릭터 누름 → 다음 줄만(클릭 모션 없음)
        assert events == [("quest_click",)] and fake.brain.state == "stand"
        ctrl._on_events(events)
        assert len(fake.said) == n + 2 and len(poked) == 1                # 캐릭터 누름은 예전처럼 찔러 보기
        for _ in range(5):
            ctrl._on_events([("quest_click", "bubble")])
        assert not ctrl._queue and not fake.brain.quest_talking          # 대화 끝 → 평소 누름으로
    finally:
        ctrl.window = None
        ctrl.shutdown()


def test_pet_window_bubble_press_emits_quest_click_only_during_quest_talk(app):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from mabinogi_addon.ui import pet_window

    clock = [10.0]
    profile = br.PROFILES["다래"]
    b = br.Brain(br.Floor(0, 1000, 700), profile=profile)
    b.pos = (300.0, 700.0)
    w = pet_window.PetWindow(b, pet_window.load_frames("다래", profile), "#888888", clock=lambda: clock[0])
    got = []
    w.events.connect(got.extend)

    def press(pos):
        glob = QPointF(w.x() + pos.x(), w.y() + pos.y())
        w.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, pos, glob, Qt.MouseButton.LeftButton,
                                      Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    try:
        w.grab()
        w.say("…저기, 잠깐 시간 괜찮아?", more=True)
        clock[0] += 5.0
        w.grab()
        rect = w._bubble_rect
        assert not rect.isEmpty() and rect.bottom() <= w._sprite.top() + 1
        b.quest_click = True
        press(rect.center())                                             # 퀘스트 대화 아님 → 말풍선 누름은 아무 일 없음
        assert got == [] and b._press is None
        b.quest_talking = True
        press(rect.center())
        assert got == [("quest_click", "bubble")] and b._press is None and b.state != "surprise"
    finally:
        w.close()


def test_berta_opens_100_200_300_without_quest_after_50():
    """사용자 12-07: 베르타는 50 퀘스트만 — 깬 뒤 100(금 간 알)·200(빛 새는 알)·300(부화)은 호감도만으로 바로 열림, 멈춤 없음.
    새로 시작은 49에서 멈춤·50 퀘스트. 옛 판에서 99에 멈춘 저장값은 이어서 오름. 다른 캐릭터는 퀘스트 없는 구간 끝에서 그대로 멈춤."""
    from mabinogi_addon.character import affinity as af
    from mabinogi_addon.character import egg_stages as es
    from mabinogi_addon.character import quests as qs

    a = af.Affinity.load({}, key="베르타")
    a.value = 40
    a._add(30)
    assert a.value == 49 and a.at_ceiling() and qs.state(a, "베르타") == "offer"   # 50 퀘스트
    assert a.take() and a.quest_complete() is False
    for kind in af.QUEST_KINDS:
        a.quest[kind] = {"last": "", "run": 2, "done": True}
    assert a.claim() and a.value == 50 and a.stage == 50 and a.ceiling() == 300
    seen = []
    for day in range(40):
        a._roll(f"2026-12-{day:02d}")
        a._add(10)
        seen.append((a.value, a.stage))
        assert not a.at_ceiling() and qs.state(a, "베르타") is None
    assert a.value == 300 and a.stage == 300 and a.cleared == 4
    ups = [(v, s) for (_pv, ps), (v, s) in zip([(50, 50), *seen], seen, strict=False) if s != ps]
    assert ups == [(100, 100), (200, 200), (300, 300)]   # 닿는 순간 그 구간(stage_up)
    for stage in (100, 200, 300):   # 각 구간에서 알 세트
        got = es.set_dir("베르타", stage)
        assert got is not None and got.name == str(stage)
    assert es.set_dir("베르타", 150).name == "100" and es.set_dir("베르타", 199).name == "100"

    old = af.Affinity.load({"rules": 2, "value": 99, "cleared": 1}, key="베르타")   # 옛 판 99 멈춤
    assert old.ceiling() == 300 and not old.at_ceiling()
    old._add(5)
    assert old.value == 104 and old.cleared == 2 and old.stage == 100
    stale = af.Affinity.load({"rules": 2, "value": 160, "cleared": 3}, key="베르타")   # 옛 표(150 구간)로 깬 수
    assert stale.cleared == 2 and stale.stage == 100 and stale.floor() == 100

    for key in ("비요른", "조용한 여성"):   # 다른 캐릭터 규칙 그대로
        b = af.Affinity.load({"rules": 2, "value": 55, "cleared": 2}, key=key)
        for day in range(30):
            b._roll(f"2026-12-{day:02d}")
            b._add(10)
        assert b.at_ceiling() and b.value == b.ceiling() == b.next_stage() - 1
