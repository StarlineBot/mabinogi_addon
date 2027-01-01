"""공유 라이브 카메라의 GPU/출력 폴백·검증 (dxcam 없이 가짜 모듈로)."""

import sys

import numpy as np
import pytest

from mabinogi_addon.capture import Region, shared_live


class _FakeCam:
    def __init__(self, behavior: str) -> None:
        # behavior: "ok"(프레임 반환) / "dead"(항상 None) / "raise"(grab에서 예외)
        self.behavior = behavior
        self.released = False

    def grab(self):
        if self.behavior == "ok":
            return object()
        if self.behavior == "raise":
            raise RuntimeError("DuplicateOutput 실패")
        return None

    def release(self):
        self.released = True


class _FakeDxcam:
    """table: {(device_idx, output_idx): behavior}. 없으면 create가 None."""

    def __init__(self, table: dict) -> None:
        self.table = table
        self.created: list[tuple] = []
        self.cams: dict[tuple, _FakeCam] = {}

    def create(self, device_idx=None, output_idx=None, output_color="RGB"):
        key = (device_idx, output_idx)
        self.created.append(key)
        behavior = self.table.get(key)
        if behavior is None:
            return None
        cam = _FakeCam(behavior)
        self.cams[key] = cam
        return cam

    def output_info(self):
        return "Device[0] Output[0]: Res:(1920,1080)"


@pytest.fixture(autouse=True)
def _fast_probe(monkeypatch):
    # 죽은 카메라 검증 대기시간을 없애 테스트를 빠르게.
    monkeypatch.setattr(shared_live, "_PROBE_TRIES", 2)
    monkeypatch.setattr(shared_live, "_PROBE_GAP", 0.0)


def _install(monkeypatch, table) -> _FakeDxcam:
    fake = _FakeDxcam(table)
    monkeypatch.setitem(sys.modules, "dxcam", fake)
    return fake


def test_picks_default_when_it_works(monkeypatch):
    fake = _install(monkeypatch, {(None, None): "ok"})
    cam = shared_live._create_working_camera()
    assert cam is not None and cam.behavior == "ok"
    assert fake.created == [(None, None)]  # 기본이 되면 폴백 안 함


def test_falls_back_to_working_gpu_output(monkeypatch):
    """하이브리드 GPU: 기본·(0,0)은 캡처 안 되고 (0,1)이 되면 그걸 고른다."""
    fake = _install(
        monkeypatch,
        {(None, None): "dead", (0, 0): "dead", (0, 1): "ok"},
    )
    cam = shared_live._create_working_camera()
    assert cam is not None and cam.behavior == "ok"
    # 기본 → (0,0) → (0,1) 순으로 시도
    assert fake.created[:3] == [(None, None), (0, 0), (0, 1)]
    # 캡처 안 되던 카메라는 해제됨
    assert fake.cams[(None, None)].released and fake.cams[(0, 0)].released


def test_dead_camera_that_raises_is_skipped(monkeypatch):
    fake = _install(monkeypatch, {(None, None): "raise", (0, 0): "ok"})
    cam = shared_live._create_working_camera()
    assert cam is not None and cam.behavior == "ok"
    assert fake.cams[(None, None)].released


def test_returns_none_when_nothing_works(monkeypatch):
    fake = _install(monkeypatch, {(None, None): "dead"})  # 나머지 조합은 None
    cam = shared_live._create_working_camera()
    assert cam is None
    # 기본 + device/output 조합 전부 시도했음
    assert (None, None) in fake.created and (1, 3) in fake.created


class _FakeShot:
    def __init__(self, w: int, h: int) -> None:
        self.width = w
        self.height = h
        self.bgra = bytes(w * h * 4)  # 전부 0(검정) — 모양만 맞으면 됨


class _FakeMSS:
    def __init__(self, grab_fail: bool = False) -> None:
        self.grab_fail = grab_fail
        self.closed = False
        self.monitors = [
            {"left": 0, "top": 0, "width": 1920, "height": 1080},  # [0] 가상 데스크톱
            {"left": 0, "top": 0, "width": 1920, "height": 1080},  # [1] 주 모니터
        ]

    def grab(self, mon):
        if self.grab_fail:
            raise RuntimeError("캡처 불가")
        return _FakeShot(mon["width"], mon["height"])

    def close(self):
        self.closed = True


class _FakeMSSModule:
    """sys.modules['mss'] 대체. make_fail=True면 mss() 자체가 실패(헤드리스 흉내)."""

    def __init__(self, make_fail: bool = False, grab_fail: bool = False) -> None:
        self._make_fail = make_fail
        self._grab_fail = grab_fail
        self.instances: list[_FakeMSS] = []

    def mss(self):
        if self._make_fail:
            raise RuntimeError("디스플레이 없음(헤드리스)")
        inst = _FakeMSS(self._grab_fail)
        self.instances.append(inst)
        return inst


def test_raises_when_dxcam_and_mss_both_fail(monkeypatch):
    _install(monkeypatch, {})  # dxcam 어떤 조합도 안 됨
    monkeypatch.setitem(sys.modules, "mss", _FakeMSSModule(make_fail=True))
    with pytest.raises(RuntimeError):
        shared_live._SharedLiveCamera()


def test_falls_back_to_mss_when_dxcam_unavailable(monkeypatch):
    """하이브리드 GPU 노트북: dxcam은 전부 실패해도 mss(GDI)로 캡처가 된다."""
    _install(monkeypatch, {})  # dxcam 전부 실패
    fake_mss = _FakeMSSModule()
    monkeypatch.setitem(sys.modules, "mss", fake_mss)

    cam = shared_live._SharedLiveCamera()
    assert cam._camera is None  # dxcam 없음
    assert cam._mss is not None  # mss 폴백 사용 중

    frame = cam.full_frame()
    assert frame is not None
    assert frame.shape == (1080, 1920, 3)  # BGRA→BGR, 주 모니터 크기
    assert frame.flags["C_CONTIGUOUS"]  # 탐지 코드가 바로 쓸 수 있게 연속

    inst = fake_mss.instances[0]
    cam.release()  # _refs 0 → -1 ≤ 0 → 해제
    assert inst.closed  # mss도 닫힘


# ---- 쓰는 중에 카메라가 멈춤(QA 2027-01-01): 보스바(mss)는 바뀌는데 새 화면이 없으면 다시 만든다 ----------------------
class _Live:
    """가짜 시계·화면. 화면 값이 바뀌면 살아 있는 카메라만 새 프레임을 준다."""

    def __init__(self, monkeypatch, creatable=True):
        self.t, self.value, self.creatable, self.cams, self.attempts = 100.0, 1, creatable, [], []
        world = self

        class Cam:
            def __init__(self):
                self.stuck, self.given, self.released, self.error = False, None, False, None

            def grab(self):
                if self.error is not None and self.error():
                    raise OSError("복제 끊김")
                if self.stuck or self.given == world.value:
                    return None
                self.given = world.value
                return np.full((100, 200, 3), world.value, np.uint8)

            def release(self):
                self.released = True

        def create():
            world.attempts.append(world.t)
            if not world.creatable:
                return None
            world.cams.append(Cam())
            return world.cams[-1]
        monkeypatch.setitem(sys.modules, "dxcam", _FakeDxcam({}))
        monkeypatch.setattr(shared_live, "_create_working_camera", create)
        self.pending = []  # 다시 만들기는 다른 스레드 — 여기선 그 틱의 읽기가 끝난 뒤에 돌린다
        monkeypatch.setattr(shared_live, "_run_async", self.pending.append)
        monkeypatch.setattr(shared_live.time, "monotonic", lambda: world.t)
        monkeypatch.setattr(shared_live._SharedLiveCamera, "_instance", None)
        self.views = [shared_live.RegionView(Region(*box)) for box in ((0, 0, 50, 50), (60, 10, 40, 20), (120, 0, 30, 90))]

    def run(self, seconds, *, moving=True, boss=True, build=True):
        """0.15초마다 세 영역(버프·디버프·파티)을 읽고, 0.3초마다 보스 탭이 바뀐 화면을 알린다."""
        for i in range(round(seconds / 0.15)):
            self.t += 0.15
            if moving:
                self.value = self.value % 250 + 1
            if moving and boss and i % 2 == 0:
                shared_live.note_screen_moved()
            out = [v.grab() for v in self.views]
            while build and self.pending:
                self.pending.pop()()
        return [None if o is None else int(o[0, 0, 0]) for o in out]


@pytest.fixture
def live(monkeypatch):
    made = []

    def make(**kwargs):
        made.append(_Live(monkeypatch, **kwargs))
        return made[-1]
    yield make
    for world in made:
        for view in world.views:
            view.close()


def _stall_lines(caplog):
    return [r.getMessage() for r in caplog.records if "화면 캡처 멈춤" in r.getMessage()]


def test_stuck_camera_is_rebuilt_while_boss_screen_moves(live, caplog):
    caplog.set_level("INFO", logger="mabinogi_addon.capture")
    w = live()
    assert w.run(10) == [w.value] * 3 and len(w.cams) == 1  # 평소: 다시 만들지 않음
    w.cams[0].stuck = True
    frozen = w.value
    assert w.run(2.4) == [frozen] * 3 and len(w.cams) == 1
    assert w.run(1.5) == [w.value] * 3  # 3초 넘김 → 새 카메라, 쓰던 세 영역이 그대로 이어짐
    assert len(w.cams) == 2 and w.cams[0].released
    lines = _stall_lines(caplog)
    assert len(lines) == 1 and "다시 만들기 성공" in lines[0] and "멈춤 3." in lines[0]
    w.run(60)
    assert len(w.cams) == 2 and len(_stall_lines(caplog)) == 1


@pytest.mark.parametrize("boss", (True, False))
@pytest.mark.parametrize("mixed", (False, True), ids=("예외만", "예외와 빈손이 번갈아"))
def test_camera_that_keeps_raising_is_rebuilt(live, caplog, boss, mixed):
    """QA 01-01 보완: 예외는 정상일 때 없는 일이라 화면이 바뀌었는지와 상관없이 3초 뒤 같은 길로 복구. 로그는 한 번."""
    caplog.set_level("INFO", logger="mabinogi_addon.capture")
    w = live()
    w.run(3)
    frozen, turn = w.value, []
    w.cams[0].stuck = True
    w.cams[0].error = lambda: turn.append(1) or not mixed or len(turn) % 2 == 1
    assert w.run(2.4, boss=boss) == [frozen] * 3 and len(w.cams) == 1  # 그동안은 직전 화면
    assert w.run(1.5, boss=boss) == [w.value] * 3
    assert len(w.cams) == 2 and w.cams[0].released and len(_stall_lines(caplog)) == 1
    assert len([r for r in caplog.records if "dxcam grab 예외" in r.getMessage()]) == 1
    w.run(60, boss=boss)
    assert len(w.cams) == 2


def test_one_exception_is_not_a_stall(live):
    w = live()
    w.run(3)
    once = [True]
    w.cams[0].error = lambda: once.pop() if once else False
    w.run(0.3)
    w.run(60, moving=False)
    assert len(w.cams) == 1 and w.run(1) == [w.value] * 3


def test_still_screen_is_not_a_stall(live):
    w = live()
    w.run(3)
    shared_live.note_screen_moved()  # 마지막으로 바뀐 화면을 보스 탭이 늦게 알아챔
    w.run(120, moving=False)
    w.cams[0].stuck = True
    w.run(120, boss=False)  # 보스 탭이 안 찍는 동안(게임이 뒤·영역 없음)엔 견줄 근거가 없다
    assert len(w.cams) == 1


def test_returning_to_game_starts_counting_again(live):
    w = live()
    w.run(3)
    w.cams[0].stuck = True
    w.run(2.4)
    w.t += 600  # 게임이 뒤에 있어 아무도 안 찍음
    w.run(2.4)
    assert len(w.cams) == 1


def test_failed_rebuild_keeps_reading_and_retries_every_10s(live, monkeypatch, caplog):
    caplog.set_level("INFO", logger="mabinogi_addon.capture")
    monkeypatch.setitem(sys.modules, "mss", _FakeMSSModule(make_fail=True))
    w = live()
    w.run(3)
    w.cams[0].stuck, w.creatable = True, False
    frozen = w.value
    assert w.run(34) == [frozen] * 3  # 다시 못 만들어도 오류 없이 직전 화면
    tries = w.attempts[1:]
    assert len(tries) == 4 and min(b - a for a, b in zip(tries, tries[1:])) >= 10
    assert len(_stall_lines(caplog)) == 1  # 실패는 처음 한 줄만
    w.creatable = True
    assert w.run(10.5) == [w.value] * 3
    assert len(_stall_lines(caplog)) == 2 and w.run(30) == [w.value] * 3 and len(w.cams) == 2


def test_failed_rebuild_falls_back_to_mss_then_returns(live, monkeypatch):
    fake = _FakeMSSModule()
    monkeypatch.setitem(sys.modules, "mss", fake)
    w = live()
    w.run(3)
    w.cams[0].stuck, w.creatable = True, False
    assert w.run(4) == [0, 0, 0]  # mss 화면(가짜는 검정)
    w.creatable = True
    assert w.run(10.5) == [w.value] * 3 and fake.instances[0].closed


def test_tracking_closed_while_rebuilding_releases_the_new_camera(live):
    w = live()
    w.cams[0].stuck = True
    w.run(24, build=False)
    assert len(w.pending) == 1  # 만드는 중엔 겹쳐 만들지 않음
    for view in w.views:
        view.close()
    w.views = []
    w.pending[0]()
    assert w.cams[1].released and shared_live._SharedLiveCamera._instance is None


def test_margin_keeps_the_region_in_the_middle_even_at_the_screen_edge():
    """디버프 캡처의 위아래 여유: 화면 밖은 검정으로 채워 등록 자리가 늘 가운데(엔진이 margin만큼 안쪽을 본다)."""
    frame = np.arange(100 * 50 * 3, dtype=np.uint32).astype(np.uint8).reshape(100, 50, 3)
    view = shared_live.RegionView.__new__(shared_live.RegionView)
    for top in (40, 5, 75):
        view._region, view._shift, view._margin = Region(10, top, 20, 20), None, lambda: 15
        view._camera = type("Cam", (), {"full_frame": staticmethod(lambda: frame)})
        out = view.grab()
        assert out.shape == (50, 20, 3) and (out[15:35] == frame[top:top + 20, 10:30]).all()
