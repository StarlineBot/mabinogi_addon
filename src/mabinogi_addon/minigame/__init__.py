"""미니게임(docs/minigame-spec.md, 제작자 전용 12-22) — 판 만들기·규칙·힌트(Qt 없음).

화면은 `ui/minigame_play.py`(게임 위 창)·`ui/minigame_boards.py`(판 그리기)·`ui/minigame_tab.py`(탭).
세 게임은 같은 모양의 함수를 갖는다: init(판) → 상태, done(판, 상태), hint(판, 상태) → Hint, make(난이도, rng) → 판.
판과 상태는 그대로 JSON이 되는 dict다(이어서 풀기 저장).
"""
