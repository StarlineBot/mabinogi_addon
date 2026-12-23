"""미니게임 저장 — 사용자 폴더 minigame.json 하나(풀던 판·기록·연습 끝냄).

설정 파일(config)에 넣지 않는 이유: 칸을 누를 때마다 바뀌어, 설정 동기화가 그때마다 새 설정으로 보고 서버에 올리게 된다.
{games: {num: {known, opened, best: {"0": 초}, save: {level, board, state, time}}}, auto: true, last: "num"}
"""
from __future__ import annotations

import json
import logging
import os

from .. import paths
from .games import GAMES

_log = logging.getLogger(__name__)
FILE = "minigame.json"


class Store:
    def __init__(self, path=None) -> None:
        self._path = path or paths.user_data_dir() / FILE
        self.auto = True
        self._games = {key: {} for key in GAMES}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict):
            self.auto = data.get("auto") is not False
            games = data.get("games") if isinstance(data.get("games"), dict) else {}
            for key in GAMES:
                if isinstance(games.get(key), dict):
                    self._games[key] = games[key]

    def write(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_name(self._path.name + ".tmp")
            tmp.write_text(json.dumps({"auto": self.auto, "games": self._games}, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            _log.warning("미니게임 저장 실패", exc_info=True)

    # ---- 규칙·연습을 봤는지 / 보통이 열렸는지 / 기록 ----
    def known(self, key: str) -> bool:
        return self._games[key].get("known") is True

    def set_known(self, key: str) -> None:
        self._games[key]["known"] = True
        self.write()

    def opened(self, key: str) -> bool:
        return self._games[key].get("opened") is True

    def best(self, key: str, level: int) -> float | None:
        best = self._games[key].get("best")
        value = best.get(str(level)) if isinstance(best, dict) else None
        return value if isinstance(value, (int, float)) and value > 0 else None

    def finish(self, key: str, level: int, seconds: float, keep_save: bool = False) -> tuple[bool, bool]:
        """다 풀었음 → (가장 빠른 기록인지, 이번에 보통이 열렸는지). 풀던 판은 지운다(keep_save = 동행 부탁 판이라 탭에서 풀던 판은 그대로)."""
        old = self.best(key, level)
        record = old is None or seconds < old
        game = self._games[key]
        if record:
            best = game.get("best") if isinstance(game.get("best"), dict) else {}
            game["best"] = {**best, str(level): max(1.0, round(seconds, 1))}
        opened = level == 1 and not self.opened(key)
        if level == 1:
            game["opened"] = True
        if not keep_save:
            game.pop("save", None)
        self.write()
        return record, opened

    # ---- 풀던 판(게임마다 하나) ----
    def saved(self, key: str) -> dict | None:
        """{level, board, state, time}. 모양이 깨졌으면 없는 것으로."""
        save = self._games[key].get("save")
        try:
            rules = GAMES[key].rules
            level, board, state, seconds = save["level"], save["board"], save["state"], float(save["time"])
            fresh = rules.init(board)
            if level not in (0, 1, 2) or state.keys() != fresh.keys():
                return None
            if any(len(state[k]) != len(fresh[k]) or not all(type(v) is int for v in state[k]) for k in fresh):
                return None
            rules.hint(board, fresh)
            return {"level": level, "board": board, "state": state, "time": max(0.0, seconds)}
        except Exception:  # noqa: BLE001 — 손으로 고쳤거나 옛 형식
            return None

    def save(self, key: str, level: int, board: dict, state: dict, seconds: float) -> None:
        self._games[key]["save"] = {"level": level, "board": board, "state": state, "time": round(seconds, 1)}
        self.write()

    def set_auto(self, on: bool) -> None:
        self.auto = bool(on)
        self.write()
