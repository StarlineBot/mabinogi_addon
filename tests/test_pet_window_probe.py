"""펫 창 진단 기록(QA 11-28 — 사용자 제보 '게임에서 알트탭하면 캐릭터도 사라짐', 간헐·재현 안 됨): 게임 앞/뒤가 바뀔 때
그 순간·0.5·2·5초 뒤 펫 창 상태를 app.log '[펫 창]' 한 줄로, 문의 묶음에 그 줄들을 붙임."""
from __future__ import annotations

import logging
import os
import random

from mabinogi_addon import inquiry_session as inq
from mabinogi_addon import paths
from mabinogi_addon.character import brain as br
from mabinogi_addon.system import pet_window_probe as probe


class FakeApi:
    """가짜 win32 — 펫 창 1001, 가운데 점에 보이는 창은 게임(2002, 다른 pid)."""
    def __init__(self, hit=2002, visible=True, iconic=False, ex=0x00080088):
        self.hit, self.visible, self.iconic, self.ex = hit, visible, iconic, ex
        self.fg = (3003, "폴더")
        self.order = [2002, 1001]   # EnumWindows 위 → 아래

    def GetForegroundWindow(self): return self.fg[0]  # noqa: E704,N802
    def GetWindowText(self, hwnd): return self.fg[1]  # noqa: E704,N802
    def exe_of_pid(self, pid): return {4242: "chrome.exe", 77: "explorer.exe"}.get(pid, "x.exe")  # noqa: E704
    def EnumWindows(self): return list(self.order)  # noqa: E704,N802
    def GetWindowRect(self, hwnd): return (0, 0, 2000, 1200)  # noqa: E704,N802

    def IsWindowVisible(self, hwnd): return self.visible  # noqa: E704,N802
    def IsIconic(self, hwnd): return self.iconic  # noqa: E704,N802
    def GetWindowLong(self, hwnd, index): return self.ex  # noqa: E704,N802
    def WindowFromPoint(self, point): return self.hit  # noqa: E704,N802
    def GetAncestor(self, hwnd, flag): return hwnd  # noqa: E704,N802
    def GetClassName(self, hwnd): return "Qt-pet" if hwnd == 1001 else "Mabinogi"  # noqa: E704,N802

    def GetWindowThreadProcessId(self, hwnd):  # noqa: N802
        return (1, os.getpid() if hwnd == 1001 else 77 if hwnd == 3003 else 4242)


def test_probe_reads_window_bits_and_what_is_at_center():
    got = probe.probe(1001, (100, 200), FakeApi())
    assert got["visible"] and not got["iconic"] and got["topmost"] and got["layered"] and got["toolwindow"]
    assert got["at_center"] == {"ours": False, "pid": 4242, "own_pid": False, "class": "Mabinogi"}
    ours = probe.probe(1001, (100, 200), FakeApi(hit=1001, ex=0))
    assert ours["at_center"]["ours"] and ours["at_center"]["own_pid"] and not ours["topmost"]

    class Broken(FakeApi):
        def GetWindowLong(self, hwnd, index):  # noqa: N802
            raise OSError("x")
    assert probe.probe(1001, (0, 0), Broken())["error"] == "OSError"   # 진단 실패가 앱을 멈추지 않음


def test_line_is_one_tagged_line_in_fixed_order():
    text = probe.line({"fg_now": "Client.exe", "why": "게임 앞", "after": 0.5, "shown": True, "extra": 1})
    assert text.startswith("[펫 창] why=게임 앞 after=0.5 shown=True fg_now=Client.exe") and text.endswith("extra=1")
    assert "\n" not in text


def _window(api, front, clock):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from mabinogi_addon.ui import pet_window as pw
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(1), profile=br.ARIA)
    b.pos = (300.0, 700.0)
    b._next_walk = 1e9
    w = pw.PetWindow(b, pw.load_frames("아리아", br.ARIA), "#888888", game_front=lambda: front["on"],
                     clock=lambda: clock[0], probe_api=api)
    w.start()   # 앱처럼 띄우고 타이머 켬(시험은 step을 직접 부름)
    if api.hit == 1001:
        api.hit = int(w.winId())   # 가운데에 우리 창이 보임(보이는 창이라 이미 만들어진 id)
    return w


def _lines(caplog, why=None):
    out = [r.getMessage() for r in caplog.records if "[펫 창]" in r.getMessage()]
    return [m for m in out if why is None or f"why={why} " in m]


def test_front_change_logs_now_and_after_half_two_five_seconds(caplog):
    """게임 앞/뒤가 바뀌면 그 순간·0.5·2·5초 뒤 한 줄씩(QA 11-28)."""
    api, clock, front = FakeApi(hit=1001), [100.0], {"on": False}
    w = _window(api, front, clock)
    try:
        caplog.set_level(logging.INFO, logger="mabinogi_addon.ui.pet_window")
        w.step()
        assert not _lines(caplog)   # 처음엔 바뀐 게 없음
        front["on"] = True
        for _ in range(140):   # 7초
            clock[0] += 0.05
            w.step()
        lines = _lines(caplog, "게임 앞")
        assert [line.split("after=")[1].split()[0] for line in lines] == ["0.0", "0.5", "2.0", "5.0"]
        for key in ("shown=", "logical=", "physical=", "screen=", "offscreen=", "win32=", "state=", "pos=", "goal=",
                    "blocked=", "fg_before=", "fg_now=explorer.exe|폴더|3003"):
            assert key in lines[0], key
        line = w.probe_line("게임 밖", 0.0, FakeApi())
        assert "'at_center': {'ours': False" in line and "'topmost': True" in line   # 가짜 win32 결과가 그대로 한 줄에
    finally:
        w.close()


def test_foreground_change_between_any_windows_logs_four_lines(caplog):
    """사용자 11-29 '게임 안 킨 상태 알트탭 하다가 폴더에서 웹브라우저로 가니까 캐릭터 없어짐' — 게임과 상관없이 포그라운드
    창(hwnd·제목)이 바뀔 때마다 그 순간·0.5·2·5초 뒤 한 줄씩, 직전/지금 포그라운드(exe|제목|hwnd)."""
    api, clock, front = FakeApi(hit=1001), [100.0], {"on": False}
    w = _window(api, front, clock)
    try:
        caplog.set_level(logging.INFO, logger="mabinogi_addon.ui.pet_window")
        w.step()
        api.fg = (2002, "새 탭 - Chrome")
        for _ in range(140):
            clock[0] += 0.05
            w.step()
        lines = _lines(caplog, "포그라운드")
        assert [line.split("after=")[1].split()[0] for line in lines] == ["0.0", "0.5", "2.0", "5.0"]
        assert "fg_before=explorer.exe|폴더|3003" in lines[0] and "fg_now=chrome.exe|새 탭 - Chrome|2002" in lines[0]
        assert not _lines(caplog, "게임 앞") and not _lines(caplog, "가려짐")   # 게임 무관, 가운데는 우리 창
    finally:
        w.close()


def test_covered_pet_logs_windows_above_once_per_ten_seconds(caplog):
    """펫 창이 보이는데 가운데 점에 남의 창이 보이면 바로 '가려짐' 한 줄(위 창 목록·TOPMOST·겹침), 이어지면 10초에 한 번,
    다시 보였다가 또 가리면 바로."""
    api, clock, front = FakeApi(hit=2002), [100.0], {"on": False}
    w = _window(api, front, clock)
    w.show()
    try:
        caplog.set_level(logging.INFO, logger="mabinogi_addon.ui.pet_window")
        for _ in range(500):   # 25초
            clock[0] += 0.05
            w.step()
        covered = _lines(caplog, "가려짐")
        assert len(covered) == 3
        assert "above=[{'hwnd': 2002, 'exe': 'chrome.exe', 'class': 'Mabinogi', 'topmost': True" in covered[0]
        assert "'over': True" in covered[0] and "offscreen=False" in covered[0]
        api.hit = int(w.winId())   # 가운데에 우리 창이 보임(보이는 창이라 이미 만들어진 id)
        for _ in range(40):
            clock[0] += 0.05
            w.step()
        api.hit = 2002
        for _ in range(30):
            clock[0] += 0.05
            w.step()
        assert len(_lines(caplog, "가려짐")) == 4   # 다시 가리자마자
    finally:
        w.close()


def test_inquiry_attaches_pet_window_lines(tmp_path):
    log = paths.user_data_dir() / "logs" / "app.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("10:00 INFO a: [펫 창] why=게임 밖 after=0.0 shown=True\n10:00 INFO b: 다른 줄\n", encoding="utf-8")
    s = inq.Session(inq.CARD_BY_KEY["other"], root=tmp_path)
    inq.attach_pet_window(s)
    item = next(a for a in s.attachments if a.name == "pet_window_log.txt")
    assert item.path.read_text(encoding="utf-8") == "10:00 INFO a: [펫 창] why=게임 밖 after=0.0 shown=True\n"
    empty = inq.Session(inq.CARD_BY_KEY["other"], root=tmp_path / "b")
    log.write_text("없음\n", encoding="utf-8")
    inq.attach_pet_window(empty)
    assert not empty.attachments   # 기록이 없으면 안 붙임


def test_hidden_or_offscreen_pet_logs_once_per_ten_seconds(caplog):
    """사용자 11-29 '도저히 안 나와서 다른 캐릭 선택하니까 나오기 시작': 펫이 돌고 있는데 Qt에서 안 보이거나(isVisible False)
    Win32에서 안 보이거나(IsWindowVisible False·IsIconic True) 화면 밖이면 '안 보임' 한 줄, 이어지면 10초에 한 번."""
    api, clock, front = FakeApi(), [100.0], {"on": False}
    w = _window(api, front, clock)
    w.show()
    api.hit = int(w.winId())
    try:
        caplog.set_level(logging.INFO, logger="mabinogi_addon.ui.pet_window")
        for _ in range(40):
            clock[0] += 0.05
            w.step()
        assert not _lines(caplog, "안 보임")   # 잘 보이면 없음
        api.visible = False                    # Win32에서 숨겨짐
        for _ in range(500):                   # 25초
            clock[0] += 0.05
            w.step()
        hidden = _lines(caplog, "안 보임")
        assert len(hidden) == 3 and "'visible': False" in hidden[0] and "above=" in hidden[0]
        api.visible = True
        for _ in range(40):
            clock[0] += 0.05
            w.step()
        w.move(-5000, -5000)                   # 화면 밖
        w.brain.pos = (-5000 + 150, -5000)     # _place가 되돌리지 않게
        w._place = lambda: None
        for _ in range(30):
            clock[0] += 0.05
            w.step()
        last = _lines(caplog, "안 보임")[-1]
        assert len(_lines(caplog, "안 보임")) == 4 and "offscreen=True" in last
        w.hide()                                # Qt에서 숨겨짐
        for _ in range(250):
            clock[0] += 0.05
            w.step()
        assert any("shown=False" in m for m in _lines(caplog, "안 보임"))
    finally:
        w.close()


def test_controller_logs_old_window_before_recreating_or_turning_off(caplog):
    """캐릭터를 바꿔 옛 펫 창을 닫기 직전 '다시 만듦', 펫을 끌 때 '끔' — 그 순간 옛 창 상태 한 줄(QA 11-29)."""
    from types import SimpleNamespace as NS

    from mabinogi_addon import config
    from mabinogi_addon.ui import character_controller as cc

    api, clock, front = FakeApi(hit=1001), [100.0], {"on": False}
    old = _window(api, front, clock)
    ctrl = cc.CharacterController.__new__(cc.CharacterController)
    caplog.set_level(logging.INFO, logger="mabinogi_addon.ui.pet_window")
    ctrl.enabled, ctrl.window, ctrl._window_for = True, old, "옛 캐릭터"
    ctrl.character = NS(has_pet=True)
    ctrl.talk = NS(motion_wait=False)  # 퀘스트 대화 모션 기다림 없음(12-15 _window_replaced)
    ctrl._make_window = lambda: None
    orig = config.load_pet_on
    try:
        config.load_pet_on = lambda *a, **k: True
        ctrl.sync_window()
        assert len(_lines(caplog, "다시 만듦")) == 1 and "state=" in _lines(caplog, "다시 만듦")[0]
        again = _window(api, front, clock)
        ctrl.window, ctrl._window_for = again, ctrl.character
        config.load_pet_on = lambda *a, **k: False
        ctrl.sync_window()
        assert len(_lines(caplog, "끔")) == 1 and ctrl.window is None
    finally:
        config.load_pet_on = orig


class StackApi(FakeApi):
    """EnumWindows 위 창마다 TOPMOST 비트를 따로(보통 창 = 0, 작업 표시줄 = TOPMOST)."""
    def __init__(self, above, **kw):
        super().__init__(**kw)
        self.above = above                      # hwnd → topmost(bool)
        self.order = [*above, 1001]

    def GetWindowLong(self, hwnd, index):  # noqa: N802
        if hwnd in self.above:
            return 0x00000008 if self.above[hwnd] else 0
        return self.ex

    def GetClassName(self, hwnd):  # noqa: N802
        return {4004: "CabinetWClass", 5005: "Shell_TrayWnd"}.get(hwnd, super().GetClassName(hwnd))


def _raise_window(api, clock, calls):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from mabinogi_addon.ui import pet_window as pw
    b = br.Brain(br.Floor(0, 1000, 700), rng=random.Random(1), profile=br.ARIA)
    b.pos = (300.0, 700.0)
    b._next_walk = 1e9
    w = pw.PetWindow(b, pw.load_frames("아리아", br.ARIA), "#888888", game_front=lambda: False,
                     clock=lambda: clock[0], probe_api=api, raise_front=lambda: calls.append(clock[0]))
    w.start()
    w.show()
    w.step()
    calls.clear()
    return w


def test_pushed_below_normal_window_is_raised_and_logged(caplog):
    """QA 11-30 문의 90be82: TOPMOST인데 탐색기(보통 창) 아래로 밀려 가운데에 남의 창 → 바로 다시 맨 위로(1초 감시),
    기록은 'why=다시 맨 위로' 10초에 한 번(그사이 횟수 묶음)."""
    caplog.set_level(logging.INFO, logger="mabinogi_addon.ui.pet_window")
    api, clock, calls = StackApi({4004: False}, hit=4004), [100.0], []
    w = _raise_window(api, clock, calls)
    try:
        for _ in range(30):   # 1.5초
            clock[0] += 0.05
            w.step()
        assert len(calls) >= 1
        lines = [r.getMessage() for r in caplog.records if "why=다시 맨 위로" in r.getMessage()]
        assert len(lines) == 1 and "pushed_by=" in lines[0] and lines[0].endswith("|CabinetWClass") and "count=1" in lines[0]
    finally:
        w.close()


def test_only_topmost_windows_above_is_left_alone():
    """위에 작업 표시줄(항상 위)만 있으면 정상 — 올리지 않음."""
    api, clock, calls = StackApi({5005: True}, hit=5005), [100.0], []
    w = _raise_window(api, clock, calls)
    try:
        for _ in range(60):
            clock[0] += 0.05
            w.step()
        assert calls == []
    finally:
        w.close()


def test_foreground_change_raises_once():
    """포그라운드 창이 바뀔 때마다 미리 한 번(가운데는 우리 창 — 가려짐 아님)."""
    api, clock, calls = StackApi({}, hit=1001), [100.0], []
    w = _raise_window(api, clock, calls)
    api.hit = int(w.winId())
    try:
        for _ in range(10):
            clock[0] += 0.05
            w.step()
        assert calls == []
        api.fg = (2002, "새 탭 - Chrome")
        for _ in range(10):
            clock[0] += 0.05
            w.step()
        assert len(calls) == 1
    finally:
        w.close()
