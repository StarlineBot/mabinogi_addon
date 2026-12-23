"""오버레이 공용 부품 3단계(docs/overlay-host-spec.md 7절) — 새 오버레이가 부품을 쓰면 나머지가 저절로 맞고, 안 쓰면 실패한다."""
from __future__ import annotations

import ast
import logging
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QWidget

from mabinogi_addon.ui import overlay_base, overlay_capture, screen_edit_targets
from mabinogi_addon.ui.overlay_base import MovableOverlay
from mabinogi_addon.ui.overlay_host import COMBAT, CONVENIENCE, LockStore, PosStore, Slot, host
from overlay_rig import GAME, OTHER, Rig
from test_navigation import window  # noqa: F401

SRC = Path(__file__).resolve().parents[1] / "src/mabinogi_addon"
UI = SRC / "ui"
HELP = "docs/ui-rules.md 0절에서 기준 화면을 고르고 9절 '새 오버레이 만드는 법'대로 overlay_host에 등록하세요"

# 게임 위 항상-위 창이지만 '끌어 옮기는 오버레이'가 아닌 것 — 이유와 함께
TOPMOST_EXCEPTIONS = {
    "_ClickThroughOverlay": "게임 화면의 그 자리에 붙는 표시(inplace_marks — 파티창 테두리·사용 가능 알약), 옮기지 않음",
    "GameNotice": "게임 위 짧은 소식(몇 초), 정해진 자리",
    "Toast": "앱 알림(몇 초), 화면 구석",
    "PlayWindow": "게임을 덮고 하는 놀이 창(미니게임)",
    "QuestPicture": "퀘스트 완료 그림 3초",
    "PetWindow": "화면을 돌아다니는 캐릭터",
    "FollowerWindow": "캐릭터를 따라다니는 그림",
    "_FxWindow": "마우스 커서 꾸미기",
    "InquiryChip": "문의 자료 모으는 중 표시",
    "RegionSelector": "영역 고르기(고르는 동안만)",
    "TopEdgeSelector": "윗변 고르기(고르는 동안만)",
    "RegionHighlight": "고른 영역 잠깐 보이기",
    "_GridGuide": "끄는 동안 격자 안내선",
    "EditBackdrop": "화면 편집 막",
    "EditPanel": "화면 편집 패널",
    "TourOverlay": "처음 안내",
    "Splash": "시작 화면",
}


def _classes(sources):
    return {c.name: [ast.unparse(b).split(".")[-1] for b in c.bases]
            for text in sources.values() for c in ast.walk(ast.parse(text)) if isinstance(c, ast.ClassDef)}


def _movable(classes):
    found = {"MovableOverlay"}
    while more := {n for n, bases in classes.items() if n not in found and found & set(bases)}:
        found |= more
    return found


def _sources(root=UI):
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(root.rglob("*.py"))}


# ---- 새 오버레이 하나: 등록만 하면 --------------------------------------------------------------------
class NewThing(MovableOverlay):
    def __init__(self):
        super().__init__()
        self.resize(80, 30)


def _register(key="new_thing", group=COMBAT, overlay=NewThing):
    state = {"locked": True, "pos": None, "content": True}
    slot = host().register(Slot(
        key, "새 창", group, overlay=overlay,
        lock=LockStore(lambda: state["locked"], lambda v: state.update(locked=v)),
        pos=PosStore(lambda: state["pos"], lambda p: state.update(pos=QPoint(p))),
        default_pos=lambda ov: host().game_area().topLeft() + QPoint(40, 40), content=lambda: state["content"]))
    return slot, state


def test_new_overlay_needs_only_registration(window, monkeypatch):
    w, app = window
    front = {"game": True}
    monkeypatch.setattr(w._watcher, "is_game_active", lambda: front["game"])
    monkeypatch.setattr(w._watcher, "is_self_active", lambda: False)
    slot, state = _register()                      # 창 클래스를 그대로 넘김(처음 필요할 때 만듦)
    assert slot.widget is None
    host().refresh()
    ov = slot.widget
    assert isinstance(ov, NewThing) and ov.isVisible() and ov.locked
    assert ov.pos() == host().game_area().topLeft() + QPoint(40, 40)   # 기본 자리 = 게임 모니터
    assert overlay_capture.is_overlay(ov)          # 판독 캡처에서도 저절로 빠짐
    front["game"] = False
    host().refresh()
    assert not ov.isVisible()                      # 게임이 뒤
    front["game"] = True
    w._paused = True
    host().refresh()
    assert not ov.isVisible()                      # 일시정지
    w._paused = False
    state["content"] = False
    host().refresh()
    assert not ov.isVisible()                      # 보여 줄 것이 없음

    keys = [t.key for t in screen_edit_targets.build(w)]
    assert keys.index("new_thing") == max(keys.index(k) for k in keys if k in screen_edit_targets.ORDER[:11]) + 1  # 전투 보조 끝
    w.start_screen_edit()
    ed = w.screen_edit
    app.processEvents()
    try:
        ed.panel.boxes["new_thing"].setChecked(True)
        ed.toggle("new_thing", True)
        assert ov.isVisible() and not ov.locked and state["locked"]    # 편집 풀기는 탭 잠금 값과 따로
        assert ov in ed._sample_windows()
        ov.move(300, 200)
        ov.moved.emit()                            # 끌어 놓음
    finally:
        ed.finish()
    assert state["pos"] == QPoint(300, 200) and state["locked"] and ov.locked and not ov.isVisible()
    host().release("new_thing")
    again, _ = _register()
    again.pos = PosStore(lambda: state["pos"], lambda p: None)
    assert host().overlay("new_thing").pos() == QPoint(300, 200)       # 다시 켜도 그 자리


def test_edit_list_order_and_unlisted_keys(window):
    w, _app = window
    before = [t.key for t in screen_edit_targets.build(w)]
    assert before == [k for k in screen_edit_targets.ORDER if k in before] and len(before) >= 10   # 지금 줄의 차례 그대로
    _register("z_conv", CONVENIENCE)
    _register("z_combat", COMBAT)
    _register("a_combat", COMBAT)
    after = screen_edit_targets.build(w)
    assert [t.key for t in after if t.key in before] == before
    combat = [t.key for t in after if t.group == COMBAT]
    assert combat[-2:] == ["z_combat", "a_combat"] and after[-1].key == "z_conv"
    assert [t.group for t in after] == [COMBAT] * len(combat) + [CONVENIENCE] * (len(after) - len(combat))


# ---- 부품 밖에서 띄우기 --------------------------------------------------------------------------------
def _run_as_product(code, **names):
    """앱 파일(ui/new_window.py)에 있는 것처럼 실행."""
    exec(compile(code, str(UI / "new_window.py"), "exec"), names)  # noqa: S102


@pytest.mark.parametrize("code,action", [("anything.show()", "show"), ("anything.setVisible(True)", "show"),
                                         ("anything.hide()", "hide")])
def test_direct_show_and_hide_are_caught_whatever_the_name(window, overlay_violations, code, action):
    ov = NewThing()
    if action == "hide":
        ov.show()                                  # 테스트가 직접 띄운 것은 세지 않음
    assert overlay_violations == []
    _run_as_product(code, anything=ov)
    assert overlay_violations == [f"new_window.py:1 NewThing.{action}()"]
    overlay_violations.clear()
    ov.close()


def test_embedded_preview_is_not_a_window(window, overlay_violations):
    w, _app = window
    child = MovableOverlay(parent=w)
    _run_as_product("x.show(); x.hide()", x=child)
    assert overlay_violations == []


def test_user_app_only_logs_once_and_window_still_shows(window, monkeypatch, caplog):
    monkeypatch.setattr(overlay_base, "on_violation", overlay_base._log_violation)
    monkeypatch.setattr(overlay_base, "_reported", set())
    ov = NewThing()
    with caplog.at_level(logging.WARNING, logger=overlay_base.__name__):
        _run_as_product("x.show()\nx.hide()\nx.show()", x=ov)
    assert ov.isVisible()
    assert [r.getMessage() for r in caplog.records if r.name == overlay_base.__name__] == [
        f"오버레이 NewThing를 공용 부품(overlay_host) 밖에서 띄움: {UI / 'new_window.py'}:1"]

    def boom(*_a):
        raise RuntimeError("검사 오류")
    monkeypatch.setattr(overlay_base, "on_violation", boom)
    _run_as_product("x.hide()\nx.show()", x=ov)    # 검사가 실패해도 창은 그대로
    assert ov.isVisible()
    ov.close()


def test_only_host_and_autofind_capture_may_open_windows():
    users = {name for name, text in _sources().items() if "by_host" in text}
    assert users == {"overlay_base.py", "overlay_host.py", "screen_grab.py"}


def _bad_calls(sources):
    """등록한 창의 set_locked·show·hide·setVisible을 부품 밖에서 부르는 줄(창 클래스 자신의 구현은 예외)."""
    movable = _movable(_classes(sources))
    bad = []
    for name, text in sources.items():
        if name in ("overlay_host.py", "overlay_base.py"):
            continue
        tree = ast.parse(text)
        own = {id(n) for c in ast.walk(tree) if isinstance(c, ast.ClassDef) and c.name in movable
               for n in ast.walk(c)}
        windows = set()    # 이 파일에서 오버레이가 담긴 이름
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and any("property" in ast.unparse(d) for d in node.decorator_list) \
                    and any(isinstance(r, ast.Return) and r.value is not None and _is_window(r.value, movable)
                            for r in ast.walk(node)):
                windows.add(node.name)
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and _is_window(node.value, movable):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    windows.add(_name(target))
        windows.discard("")
        for node in ast.walk(tree):
            if id(node) in own or not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            func, target = node.func.attr, node.func.value
            args = len(node.args) + len(node.keywords)
            if func == "set_locked" and args == 1 or func in ("show", "hide", "setVisible") and (
                    _name(target) in windows or _is_window(target, movable)):
                bad.append(f"{name}:{node.lineno} {ast.unparse(node)}")
    return bad


def _name(node):
    if isinstance(node, ast.Subscript):    # self._overlays[key]
        node = node.value
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")


def _is_window(node, movable):
    if isinstance(node, ast.Attribute):
        return node.attr == "widget" and "slot" in ast.unparse(node.value)
    if not isinstance(node, ast.Call):
        return False
    return _name(node.func) in movable or ast.unparse(node.func).endswith("host().overlay")


def test_no_ui_code_shows_hides_or_locks_registered_windows():
    assert _bad_calls(_sources()) == [], HELP


@pytest.mark.parametrize("line", [
    "bar = NewBar()\nbar.show()", "self.bars['a'] = NewBar()\nself.bars['b'].hide()", "bar = NewBar()\nbar.hide()", "thing.set_locked(False)",
    "from .overlay_host import host\nhost().overlay('buff').hide()",
    "class Tab:\n    @property\n    def pane(self):\n        return host().overlay('x')\n    def go(self):\n        self.pane.setVisible(True)",
])
def test_that_check_fails_on_a_bad_new_file(line):
    bad = _bad_calls({**_sources(), "new_tab.py": "class NewBar(MovableOverlay):\n    pass\n" + line})
    assert len(bad) == 1 and bad[0].startswith("new_tab.py:")


def test_screen_edit_is_read_only_by_host():
    allowed = {"overlay_host.py", "screen_edit.py", "screen_edit_targets.py", "grid.py", "main_window.py"}   # 편집기 자신·격자 맞춤·여는 곳
    users = {name for name, text in _sources().items() for n in ast.walk(ast.parse(text))
             if isinstance(n, (ast.Import, ast.ImportFrom))
             and any("screen_edit" in x for x in [*(a.name for a in n.names), getattr(n, "module", "") or ""])}
    users |= {name for name, text in _sources().items() for n in ast.walk(ast.parse(text))
              if isinstance(n, ast.Attribute) and n.attr == "screen_edit"}   # 메인 창의 편집기를 기능이 직접 쓰는 것도
    assert users <= allowed, users - allowed


# ---- 모든 창 종류가 등록돼 있나 -------------------------------------------------------------------------
def _unregistered(classes, slots):
    used = set()
    for slot in slots:
        widget = host().overlay(slot.key)
        for w in (widget, *widget.findChildren(MovableOverlay)):
            used |= {c.__name__ for c in type(w).__mro__}
    return sorted(_movable(classes) - used)


def test_every_overlay_class_is_registered_and_app_never_breaks_the_rule(window, monkeypatch, overlay_violations):
    """모든 기능을 켠 앱: 창 종류가 빠짐없이 등록돼 있고, 앞 창·잠금·일시정지·화면 편집·자동 찾기 캡처를 지나도 위반 0건."""
    w, app = window
    rig = Rig(w, app, monkeypatch)
    for locked in (False, True):
        rig.lock_all(locked)
        for front in (GAME, OTHER):
            rig.front = front
            rig.settle(400)
    rig.front = GAME
    w._set_paused(True, quiet=True)
    rig.settle(300)
    w._set_paused(False, quiet=True)
    w.start_screen_edit()
    w.screen_edit.panel.show_off.setChecked(True)
    w.screen_edit.show_all()
    app.processEvents()
    shown = host().visible_windows()
    assert len(shown) >= 15
    from mabinogi_addon.ui import screen_grab
    monkeypatch.setattr(screen_grab, "_grab_game_window", lambda: (None, 0, 0))
    monkeypatch.setattr(screen_grab, "_save_debug_frame", lambda *_a: None)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    screen_grab.capture_for_autofind(require_game=True)
    assert all(ov.isVisible() for ov in shown)      # 잠깐 숨겼다 그대로
    w.screen_edit.finish()
    rig.settle(300)
    assert overlay_violations == []
    classes = _classes(_sources())
    assert _unregistered(classes, host().slots()) == [], HELP
    assert _unregistered({**classes, "NewBar": ["MovableOverlay"]}, host().slots()) == ["NewBar"]   # 등록 안 한 새 창은 걸림


# ---- 항상 위 창 목록 ---------------------------------------------------------------------------------
def _topmost(sources):
    """WindowStaysOnTopHint(또는 그것이 든 상수)를 쓰는 클래스. 클래스 밖에서 쓰면 '파일:줄'."""
    hint = "WindowStaysOnTopHint"
    trees = {name: ast.parse(text) for name, text in sources.items()}
    constants = {t.id for tree in trees.values() for n in tree.body if isinstance(n, ast.Assign)
                 and hint in ast.unparse(n.value) for t in n.targets if isinstance(t, ast.Name)}
    found = set()
    for name, tree in trees.items():
        for top in tree.body:
            if isinstance(top, ast.Assign):
                continue
            for n in ast.walk(top):
                # 읽기만 하는 곳(windowFlags() & …)은 창을 만드는 것이 아님
                if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitAnd):
                    for child in ast.walk(n):
                        child._reading = True
            for n in ast.walk(top):
                if _name(n) == hint and not hasattr(n, "_reading") or isinstance(n, ast.Name) and n.id in constants:
                    found.add(top.name if isinstance(top, ast.ClassDef) else f"{name}:{n.lineno}")
    return found


def _unexplained(sources):
    return sorted(_topmost(sources) - _movable(_classes(sources)) - set(TOPMOST_EXCEPTIONS))


def test_every_topmost_window_is_overlay_or_explained():
    sources = _sources(SRC)
    assert _unexplained(sources) == [], HELP
    assert set(TOPMOST_EXCEPTIONS) <= _topmost(sources), "없어진 창은 예외 목록에서도 빼세요"
    assert all(reason.strip() for reason in TOPMOST_EXCEPTIONS.values())


@pytest.mark.parametrize("body", [
    "        super().__init__(None, Qt.WindowType.WindowStaysOnTopHint)",
    "        super().__init__(None, TOP_FLAGS)",
    "        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)",
])
def test_that_list_catches_a_new_plain_window(body):
    bad = {**_sources(SRC), "new_window.py": "class Sneaky(QWidget):\n    def __init__(self):\n" + body}
    assert _unexplained(bad) == ["Sneaky"]


# ---- 편집 막 위로 올리기 -------------------------------------------------------------------------------
def test_editor_raises_registered_samples_and_keeps_other_windows_above(window, monkeypatch):
    """견본은 부품이 알려 주는 창, 캐릭터·커서처럼 등록 대상이 아닌 항상-위 창도 지금처럼 막 위로 — 새로 뜬 것만."""
    w, app = window

    class Pet(QWidget):
        raised = 0

        def __init__(self):
            super().__init__(None, overlay_base.TOP_FLAGS)

        def raise_(self):
            self.raised += 1
            super().raise_()
    pet, plain = Pet(), QWidget()
    pet.setGeometry(QRect(10, 10, 20, 20))
    pet.show()
    plain.show()
    w.start_screen_edit()
    ed = w.screen_edit
    try:
        assert pet.raised >= 1                      # 시작할 때 막 위로
        assert pet not in ed._sample_windows() and pet in ed._above_backdrop() and plain not in ed._above_backdrop()
        assert ed.backdrop not in ed._above_backdrop() and ed.panel not in ed._above_backdrop()
        count = pet.raised
        ed._hold()
        ed._hold()
        assert pet.raised == count                  # 이미 올린 창은 그대로(깜빡임)
        pet.hide()
        ed._hold()
        pet.show()
        ed._hold()
        ed._hold()
        assert pet.raised == count + 1
    finally:
        ed.finish()
        pet.close()
        plain.close()


def test_old_ways_are_gone():
    code = "\n".join(_sources().values())
    for name in ("ButtonFreeze", "screen_edit.sample", "def sample(", "target.buttons"):
        assert name not in code, name
    from mabinogi_addon.ui.pattern_overlay import PatternWarningOverlay
    with pytest.raises(TypeError):
        PatternWarningOverlay()
