"""베르타 100·200·300·비요른 150·200·300 퀘스트(사용자 12-07 — docs/characters/베르타_대사.md·비요른_대사.md).

옷을 주는 퀘스트는 그 옷 SD(frames.json)·card.png 전엔 안 뜸(quests.ready 그대로) → 베르타 99·비요른 149에서 멈춤.
가짜 SD(_video_outfit True)로는 퀘스트가 뜨고 받기·끝내기 대사 순서·옷 공개가 다른 캐릭터와 같게 동작."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from mabinogi_addon import config, paths
from mabinogi_addon.character import affinity as aff
from mabinogi_addon.character import lines as ln
from mabinogi_addon.character import outfits, quests
from tests.test_quests_more import KEY, _controller, app, cfg, video150  # noqa: F401 — 픽스처

SPEC = {("베르타", 100): ("베르타의 편한 하루", (("app_day", 3),), "knit"),
        ("베르타", 200): ("알에게 온기 나눠 주기", (("egg_pet", 5),), None),
        ("베르타", 300): ("용족의 연회 준비", (("any_touch", 5),), "gold_gown"),
        ("비요른", 150): ("비요른의 경계 근무", (("voice_alert", 5),), "shirt"),
        ("비요른", 200): ("손을 떼지 마라", (("pet", 5), ("click", 5)), None),
        ("비요른", 300): ("북부 대공의 예우", (("late_night", 5),), "formal")}
OFFER_LINES = {("베르타", 300): 4}   # 30자 안으로 나눈 줄(12-08)


def _lines(folder):
    return ln.read(paths.resource_dir() / "characters" / folder / "lines.json")


@pytest.mark.parametrize(("folder", "stage"), list(SPEC))
def test_quest_data_and_lines(folder, stage):
    title, goals, outfit = SPEC[(folder, stage)]
    quest = quests.QUESTS[folder][stage]
    assert (quest.title, quest.goals, quest.outfit) == (title, goals, outfit)
    assert quest.picture is None and quest.memory == ""   # 완료 그림 아직 없음
    assert all(kind in quests.GOAL_KINDS for kind, _ in goals) and stage in aff.stages_for(folder)
    data = _lines(folder)
    for situation in ("quest_offer", "quest_progress", "quest_thanks"):
        group = [line for line in data.lines[situation] if line.stage == stage]
        assert len(group) == 1, situation
        assert all(0 < len(t) <= ln.MAX_CHARS for t in (group[0].text, *group[0].more)), situation
    offer = [line for line in data.lines["quest_offer"] if line.stage == stage][0]
    assert len(offer.more) == OFFER_LINES.get((folder, stage), 3) - 1   # 받기 첫 줄들(대사집)
    thanks = [line for line in data.lines["quest_thanks"] if line.stage == stage][0]
    if outfit:
        assert outfits.find(folder, outfit).level == stage
        assert 1 <= quest.reveal_after <= len(thanks.more)         # 옷 뒤에도 남은 줄
        assert (paths.resource_dir() / "characters" / outfits.asset(folder, outfit, "card.png")).exists()
        assert not quests.ready(folder, quest) and quests.of(folder, stage) is None   # SD 전
    else:
        assert quests.ready(folder, quest)
    assert any(line.stage == stage for line in data.lines["stage_up"])


def test_bjorn_stage_up_lines_and_greetings():
    data = _lines("비요른")
    assert {line.stage: line.text for line in data.lines["stage_up"]} == {
        50: "할 말이 있으면 해라. 듣고 있다.", 100: "잠깐 눈을 붙인다. 보고는 나중에 듣지.",   # 기획 12-30
        150: "이제 네 얼굴이 익숙하군.", 200: "…네 손길이 싫지 않다. 그뿐이다.", 300: "곁에 있어라. 대공의 명이다."}
    assert data.alerts["인사.mp3"] == ("반갑다. 이 동네는 생각보다 따뜻하군.",) and data.alerts["인사2.mp3"] == ("날 불렀나.",)
    assert not any(line.stage in (50, 100) for key, items in data.lines.items() if key != "stage_up" for line in items)


def _grow(a, days=40):
    for day in range(days):
        a._roll(f"2026-11-{day % 28 + 1:02d}" if day < 28 else f"2026-12-{day - 27:02d}")
        a._add(10)


def test_berta_49_then_50_quest_then_stops_at_99_without_mark():
    a = aff.Affinity.load({}, key="베르타")
    _grow(a)
    assert a.value == 49 and quests.state(a, "베르타") == "offer"   # 50 퀘스트(공통 2일 연속)
    assert a.take()
    a.quest = {"days": 2, "day": "", "today": []}      # 서로 다른 날 2일 채움(8-4절)
    assert a.claim() and a.stage == 50
    _grow(a)
    assert a.value == 99 and a.at_ceiling() and a.next_stage() == 100
    assert quests.state(a, "베르타") is None and quests.of("베르타", 100) is None   # 니트 SD 전 — ! 없음


def test_with_fake_sd_quests_open_and_climb(video150):
    a = aff.Affinity.load({"rules": 2, "value": 99, "cleared": 1}, key="베르타")
    assert quests.state(a, "베르타") == "offer" and a.take()
    a.progress = {"app_day": 3}
    assert quests.state(a, "베르타") == "done" and a.claim(quests.QUESTS["베르타"][100].goals) and a.stage == 100
    _grow(a)
    assert a.value == 199 and quests.state(a, "베르타") == "offer"   # 200 퀘스트(옷 없음)
    b = aff.Affinity.load({}, key="비요른")
    _grow(b, 20)
    assert b.value == 149 and b.stage == 100 and quests.state(b, "비요른") == "offer"   # 50·100은 닿으면 열리고(12-30) 150은 퀘스트


@pytest.mark.parametrize(("folder", "value", "cleared", "goal", "first", "thanks", "after", "outfit"), [
    ("베르타", 99, 1, {"app_day": 3}, "후아… 매번 격식을 차려 입으려니 조금 답답하네요.",
     "후후, 이제야 숨이 좀 트이네요.", "어때요? 이 차림도 제법 어울리죠?", "knit"),
    ("비요른", 149, 0, {"voice_alert": 5}, "…여긴 북부만큼 춥지는 않군.",
     "다섯 번 다 들었군. 잘했다.", "…이 동네는 좀 덥군. 이 차림이 낫겠어.", "shirt"),
])
def test_controller_offer_then_claim_reveals_outfit_after_first_line(app, cfg, monkeypatch, video150,  # noqa: F811
                                                                     folder, value, cleared, goal, first, thanks, after, outfit):
    ctrl, fake = _controller(monkeypatch, folder, value, cleared)
    try:
        assert fake.marks[-1] == "offer"
        ctrl._on_events([("quest_click",)])                          # ! 받기 → 첫 줄(▼) + 진행 글
        assert ctrl.affinity.taken and fake.said[-1] == first and fake.more[-1]
        ctrl.affinity.progress = dict(goal)
        ctrl._save_affinity()
        assert quests.state(ctrl.affinity, folder) == "done"
        for _ in range(10):                                          # 받기 남은 줄 → 노란 ? → 끝 첫 줄, 옷은 아직
            ctrl._on_events([("quest_click",)])
            if fake.said[-1] == thanks:
                break
        assert config.load_outfit(KEY[folder]) == ""
        ctrl._on_events([("quest_click",)])                          # 다음 → 옷 + 다음 줄
        assert config.load_outfit(KEY[folder]) == outfit and fake.said[-1] == after
    finally:
        ctrl.window = None
        ctrl.shutdown()


# ---- 퀘스트별 하루 제한(8-5절)·75 구간 퀘스트 없이 열림(8-7절) ----------------------------------------------
@pytest.mark.parametrize(("key", "folder", "stage", "daily", "days"),
                         [("비요른", "비요른", 150, 2, 3), ("화난 여성", "레나", 50, 3, 2)])
def test_voice_alert_daily_limit_per_quest(key, folder, stage, daily, days):
    quest = quests.QUESTS[folder][stage]
    assert quest.daily_limit("voice_alert") == daily and quests.DAILY_GOALS.get("voice_alert") is None
    a = aff.Affinity.load({"rules": 2, "value": stage - 1, "clearedStage": aff.stages_for(key)[aff.stages_for(key).index(stage) - 1]}, key=key)
    a.take()
    used = []
    for day in ("2026-12-08", "2026-12-09", "2026-12-10"):
        n = sum(a.count("voice_alert", quest.goals, day, daily=quest.daily_limit("voice_alert")) for _ in range(5))
        used.append(n)
        if a.quest_complete(quest.goals):
            break
    assert used[0] == daily and len(used) == days and a.quest_complete(quest.goals)   # 같은 날 넘치면 안 셈 → 다음 날 이어서
    b = aff.Affinity.load({"rules": 2, "value": stage - 1, "clearedStage": aff.stages_for(key)[aff.stages_for(key).index(stage) - 1]}, key=key)
    b.take()
    for _ in range(daily):
        b.count("voice_alert", quest.goals, "2026-12-08", daily=daily)
    name = "비요른" if folder == "비요른" else "레나"
    assert quests.goal_lines(b, quest, name, "2026-12-08") == [
        f"{name} 목소리로 버프 알림 받기(하루 {daily}번까지) {daily}/5 ({5 - daily}번 남음) · 오늘 몫 끝"]


def test_berta_200_counts_egg_pet_not_head_pet():
    quest = quests.QUESTS["베르타"][200]
    assert quest.goals == (("egg_pet", 5),) and quest.daily_limit("egg_pet") == 2
    a = aff.Affinity.load({"rules": 2, "value": 199, "cleared": 2}, key="베르타")
    a.take()
    assert not a.count("pet", quest.goals, "2026-12-08", daily=quest.daily_limit("pet"))   # 머리 쓰다듬기는 안 셈
    got = [a.count("egg_pet", quest.goals, d, daily=2) for d in ("2026-12-08",) * 3 + ("2026-12-09",) * 3]
    assert got == [True, True, False, True, True, False] and not a.quest_complete(quest.goals)   # 하루 2번 → 4/5
    assert a.count("egg_pet", quest.goals, "2026-12-11", daily=2) and a.quest_complete(quest.goals)   # 3일째 끝
    assert quests.goal_lines(aff.Affinity.load({"rules": 2, "value": 199, "cleared": 2, "taken": True}, key="베르타"),
                             quest, "베르타", "2026-12-08") == ["알 쓰다듬기(하루 2번까지) 0/5 (5번 남음)"]


def test_stage_75_opens_without_quest_and_stops_at_149():
    a = aff.Affinity.load({"rules": 2, "value": 74, "cleared": 2}, key="조용한 여성")   # 0.67.0에서 74에 멈춘 저장값
    assert a.stage == 50 and not a.at_ceiling() and quests.state(a, "다래") is None    # 75엔 ! 없음
    a._roll("2026-12-08")
    assert a._add(1) == 1 and a.value == 75 and a.stage == 75 and a.cleared == 3       # 다음에 오를 때 바로 열림
    for _ in range(20):
        a.day = ""
        a._roll(f"2026-12-{_ + 9:02d}")
        a._add(10)
    # 12-14: 100은 닿으면 열림, 125는 124에서 멈춤(다래는 이벤트 !) → 이벤트를 보면 125 → 150 퀘스트 앞 149에서 멈춤
    assert a.value == 124 and a.stage == 100 and a.at_ceiling() and a.next_stage() == 125 and quests.state(a, "다래") == "event"
    assert a.finish_event() and a.value == 125 and a.stage == 125
    for _ in range(10):
        a.day = ""
        a._roll(f"2026-12-{_ + 1:02d}")
        a._add(10)
    assert a.value == 149 and a.at_ceiling() and a.next_stage() == 150                 # 150 퀘스트 앞에서 멈춤
    assert quests.state(a, "다래") is None or quests.of("다래", 150) is not None        # 옷 SD 없으면 ! 없음(ready)
    b = aff.Affinity.load({"rules": 2, "value": 140, "cleared": 2}, key="화난 여성")
    assert b.cleared == 5 and b.stage == 125                                           # 이미 넘은 값은 읽을 때 열림(12-14 전 저장 → 125까지)


def _days(a, n, start=1):
    for day in range(start, start + n):
        a._roll(f"2026-11-{day:02d}")
        a._add(10)


def test_starline_first_quest_then_50_75_open_and_stops_at_149():
    a = aff.Affinity.load({"rules": 2, "value": 0}, key="장난스러운 남성")
    assert quests.of("Starline", 25) is quests.FIRST
    _days(a, 5)
    assert a.value == 24 and a.at_ceiling() and quests.state(a, "Starline") == "offer"   # 25 첫 퀘스트는 그대로
    assert a.take()
    a.quest = {"days": 2, "day": "", "today": []}
    assert a.claim() and a.stage == 25
    stages = []
    for day in range(6, 26):
        _days(a, 1, day)
        stages.append(a.stage)
    # 12-15: 50·75·100 자유 → 124에서 '!'(125 이벤트) → 125 → 150은 퀘스트 없어 149에서 막힘(그대로)
    assert {50, 75, 100} <= set(stages) and a.value == 124 and a.stage == 100 and quests.state(a, "Starline") == "event"
    assert a.finish_event() and a.stage == 125
    for day in range(26, 40):
        _days(a, 1, day)
    assert a.value == 149 and a.stage == 125 and a.ceiling() == 149
    assert quests.state(a, "Starline") is None and quests.of("Starline", 150) is None
    old = aff.Affinity.load({"rules": 2, "value": 49, "cleared": 1}, key="장난스러운 남성")   # 0.67.0에서 49에 멈춘 저장값
    old._roll("2026-12-08")
    assert old._add(1) == 1 and old.stage == 50                                         # 다음 오름부터 이어서
    assert aff.Affinity.load({"rules": 2, "value": 99, "cleared": 1}, key="베르타").ceiling() == 99   # 베르타·비요른 막힘 그대로
    assert aff.Affinity.load({"rules": 2, "value": 149}, key="비요른").ceiling() == 149


def test_berta_300_any_touch_once_a_day_and_bjorn_200_each_goal_once_a_day():
    berta = quests.QUESTS["베르타"][300]
    a = aff.Affinity.load({"rules": 2, "value": 299, "cleared": 3}, key="베르타")
    a.take()
    for day in ("2026-12-01", "2026-12-02", "2026-12-04", "2026-12-07"):   # 하루 건너뛰어도 이어짐
        assert a.count("any_touch", berta.goals, day, daily=berta.daily_limit("any_touch"))
        assert not a.count("any_touch", berta.goals, day, daily=berta.daily_limit("any_touch"))   # 같은 날 두 번째(알 누르기 등)
    assert not a.quest_complete(berta.goals)
    assert quests.goal_lines(a, berta, "베르타", "2026-12-07") == [
        "쓰다듬기 또는 찔러 보기 또는 알 만지기(하루 1번) 4/5 (1번 남음) · 오늘 몫 끝"]
    assert a.count("any_touch", berta.goals, "2026-12-09", daily=1) and a.quest_complete(berta.goals)
    bjorn = quests.QUESTS["비요른"][200]
    b = aff.Affinity.load({"rules": 2, "value": 199, "cleared": 1}, key="비요른")
    b.take()
    for i in range(5):
        day = f"2026-12-{i + 1:02d}"
        got = [b.count(k, bjorn.goals, day, daily=bjorn.daily_limit(k)) for k in ("pet", "pet", "click", "click")]
        assert got == [True, False, True, False]                                       # 칸마다 하루 1(공통 pet 2번보다 먼저)
        assert b.quest_complete(bjorn.goals) == (i == 4)
    c = aff.Affinity.load({"rules": 2, "value": 199, "cleared": 1, "taken": True}, key="비요른")
    c.count("pet", bjorn.goals, "2026-12-01", daily=1)
    assert quests.goal_lines(c, bjorn, "비요른", "2026-12-01") == [
        "쓰다듬기(하루 1번) 1/5 (4번 남음) · 오늘 몫 끝", "찔러 보기(캐릭터 누르기) (하루 1번) 0/5 (5번 남음)"]
