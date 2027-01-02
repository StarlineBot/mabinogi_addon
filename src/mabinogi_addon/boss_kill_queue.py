"""보스 처치 기록 모으기(docs/boss-dps-spec.md 7절) — 보낼 기록을 파일에 두었다가 서버로 보낸다.

올린 애드온 사용자(로그인 = 계정, 비로그인 = 설치 번호) 기준으로 쌓이고, 파티는 인원수만 — 다른 파티원이 누구인지는 읽지도 보내지도 않는다.
서버가 꺼져 있거나 아직 받는 주소가 없으면 파일에 남아 다음 차례에 다시 간다.
"""
from __future__ import annotations

import json
import logging
import os
import uuid

from . import account

_log = logging.getLogger(__name__)
FILE = "boss_kills_pending.json"
MAX_WAITING = 200   # 넘으면 오래된 것부터 버림
BATCH = 8           # 한 번에 보내는 수(서버 제한: 설치당 1분 10회)
REFUSED = (400, 413, 422)   # 다시 보내도 받지 않을 기록


def record(boss: str, party: int | None, seconds: float, hp: float, app: str) -> dict:
    return {"id": uuid.uuid4().hex, "boss": boss, "party": party, "seconds": round(seconds, 1), "hp": int(hp), "app": app}


class KillQueue:
    """화면 스레드에서만 고친다. 보내기(send)는 작업 스레드에서 복사본으로."""

    def __init__(self, path) -> None:
        self._path = path
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = []
        self.items = [r for r in data if isinstance(r, dict) and isinstance(r.get("id"), str)] if isinstance(data, list) else []

    def add(self, item: dict) -> None:
        self.items = [*self.items, item][-MAX_WAITING:]
        self._save()

    def remove(self, ids) -> None:
        if ids:
            self.items = [r for r in self.items if r["id"] not in ids]
            self._save()

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_name(self._path.name + ".tmp")
            tmp.write_text(json.dumps(self.items), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            _log.warning("보낼 보스 처치 기록 저장 실패", exc_info=True)


def send(client, items, install_id: str) -> set[str]:
    """하나씩 보내고 끝난(받음·거절) id를 돌려준다. 닿지 못하면 거기서 멈춘다."""
    done: set[str] = set()
    for item in items:
        try:
            account.post_boss_kill(client, item, install_id=install_id)
        except account.ServerError as exc:
            if exc.status not in REFUSED:
                _log.info("[보스 처치 기록] 못 보냄(다음 차례에 다시): %s", exc)
                break
            _log.warning("[보스 처치 기록] 서버가 받지 않음: %s", exc)
        except Exception as exc:  # noqa: BLE001 — 받는 주소가 아직 없음(404) 등, 화면에 알리지 않음
            _log.info("[보스 처치 기록] 못 보냄(다음 차례에 다시): %r", exc)
            break
        done.add(item["id"])
    return done
