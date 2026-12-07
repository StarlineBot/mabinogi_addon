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

SPEC = {("베르타", 100): ("베르타의 편한 하루", ("app_day", 3), "knit"),
        ("베르타", 200): ("알에게 온기 나눠 주기", ("pet", 4), None),
        ("베르타", 300): ("함께 맞이하는 날", ("erinn_night", 5), "gold_gown"),
        ("비요른", 150): ("비요른의 경계 근무", ("voice_alert", 5), "shirt"),
        ("비요른", 200): ("손을 떼지 마라", ("pet", 3), None),
        ("비요른", 300): ("북부 대공의 예우", ("late_night", 5), "formal")}


def _lines(folder):
    return ln.read(paths.resource_dir() / "characters" / folder / "lines.json")


@pytest.mark.parametrize(("folder", "stage"), list(SPEC))
def test_quest_data_and_lines(folder, stage):
    title, goal, outfit = SPEC[(folder, stage)]
    quest = quests.QUESTS[folder][stage]
    assert (quest.title, quest.goals, quest.outfit) == (title, (goal,), outfit)
    assert quest.picture is None and quest.memory == ""   # 완료 그림 아직 없음
    assert goal[0] in quests.GOAL_KINDS and stage in aff.stages_for(folder)
    data = _lines(folder)
    for situation in ("quest_offer", "quest_progress", "quest_thanks"):
        group = [line for line in data.lines[situation] if line.stage == stage]
        assert len(group) == 1, situation
        assert all(0 < len(t) <= ln.MAX_CHARS for t in (group[0].text, *group[0].more)), situation
    offer = [line for line in data.lines["quest_offer"] if line.stage == stage][0]
    assert len(offer.more) == 2                                    # 받기 첫 줄들 세 줄(대사집)
    thanks = [line for line in data.lines["quest_thanks"] if line.stage == stage][0]
    if outfit:
        assert outfits.find(folder, outfit).level == stage
        assert quest.reveal_after == 1 <= len(thanks.more)         # 첫 줄 뒤 옷, 남은 줄 있음
        assert (paths.resource_dir() / "characters" / outfits.asset(folder, outfit, "card.png")).exists()
        assert not quests.ready(folder, quest) and quests.of(folder, stage) is None   # SD 전
    else:
        assert quests.ready(folder, quest)
    assert any(line.stage == stage for line in data.lines["stage_up"])


def test_bjorn_stage_up_lines_and_greetings():
    data = _lines("비요른")
    assert {line.stage: line.text for line in data.lines["stage_up"]} == {
        150: "이제 네 얼굴이 익숙하군.", 200: "…네 손길이 싫지 않다. 그뿐이다.", 300: "곁에 있어라. 대공의 명이다."}
    assert data.alerts["인사.mp3"] == ("반갑다. 이 동네는 생각보다 따뜻하군.",) and data.alerts["인사2.mp3"] == ("날 불렀나.",)
    assert not any(line.stage in (50, 100) for items in data.lines.values() for line in items)


def _grow(a, days=40):
    for day in range(days):
        a._roll(f"2026-11-{day % 28 + 1:02d}" if day < 28 else f"2026-12-{day - 27:02d}")
        a._add(10)


def test_berta_49_then_50_quest_then_stops_at_99_without_mark():
    a = aff.Affinity.load({}, key="베르타")
    _grow(a)
    assert a.value == 49 and quests.state(a, "베르타") == "offer"   # 50 퀘스트(공통 2일 연속)
    assert a.take()
    for kind in aff.QUEST_KINDS:
        a.quest[kind] = {"last": "", "run": 2, "done": True}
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
    assert b.value == 149 and b.stage == 0 and quests.state(b, "비요른") == "offer"   # 50·100 없이 바로 150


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
