"""QA 검사 시간 장치(사용자 지시 11-17): 전체 테스트 차단 훅, 배포 검사 로컬 병렬·같은 코드 재실행 방지."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import run_release_checks as checks

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / '.claude/hooks/test_guard.py'
_spec = importlib.util.spec_from_file_location('test_guard', HOOK)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


@pytest.mark.parametrize('command', [
    'uv run pytest',
    'uv run pytest -q -n 4',
    'cd /x && QT_QPA_PLATFORM=offscreen uv run pytest -q -n 4 --durations=60 -p no:cacheprovider > log 2>&1',
    'uv run --frozen python -m pytest -n 4 -q -m "not windows_integration"',
    'uv run python -m scripts.run_regressions --diagnostics d -- -n 2 -vv',
    'echo start; pytest -x',
    'uv run --frozen python -m pytest -q -n 4 -p no:cacheprovider --ignore=tests/test_startup_splash.py',
    'uv run pytest -q --ignore tests/test_startup_splash.py',
    'uv run pytest -q --deselect tests/test_a.py::test_one --ignore-glob=tests/windows/*',
    "python3 - <<'EOF'\nprint(1)\nEOF\nuv run pytest -q -n 4",
])
def test_full_runs_are_blocked(command):
    assert guard.full_run(command)


@pytest.mark.parametrize('command', [
    'uv run pytest tests/test_music_buff.py -q',
    'uv run pytest -n 4 tests/test_a.py tests/test_b.py',
    'uv run pytest tests/test_a.py::test_one',
    'uv run pytest -k music',
    'uv run pytest --co -q',
    'uv run pytest tests',
    'uv run pytest -q --ignore=tests/test_x.py tests/test_y.py',
    "python3 - <<'EOF'\nx = ['echo start; pytest -x', 'uv run pytest -q']\nEOF\nuv run pytest -q tests/test_a.py",
    "FULL_REGRESSION_REASON='공통 설정 이전' uv run pytest -n 4",
    'uv run python -m scripts.run_release_checks --version 0.52.0',
    'uv run pytest -n 4 $(python -c "import json;print(1)")',
    'git log --oneline -3',
    'grep -rn pytest pyproject.toml',
])
def test_targeted_or_explained_runs_pass(command):
    assert not guard.full_run(command)


def _hook(payload):
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True)


def test_hook_exit_code_blocks_with_reason_and_ignores_other_tools():
    blocked = _hook({'tool_name': 'Bash', 'tool_input': {'command': 'uv run pytest -q'}})
    assert blocked.returncode == 2 and 'FULL_REGRESSION_REASON' in blocked.stderr
    assert _hook({'tool_name': 'Bash', 'tool_input': {'command': 'uv run pytest tests/test_x.py'}}).returncode == 0
    assert _hook({'tool_name': 'Read', 'tool_input': {'file_path': 'x'}}).returncode == 0
    broken = subprocess.run([sys.executable, str(HOOK)], input='not json', capture_output=True, text=True)
    assert broken.returncode == 0


def test_project_settings_register_the_hook():
    settings = json.loads((ROOT / '.claude/settings.json').read_text(encoding='utf-8'))
    commands = [h['command'] for e in settings['hooks']['PreToolUse'] if e['matcher'] == 'Bash' for h in e['hooks']]
    assert any('test_guard.py' in c for c in commands)


def _plan(root):
    (root / 'tests').mkdir()
    (root / 'tests/test_feature.py').write_text('def test_ok():\n    pass\n', encoding='utf-8')
    (root / 'packaging').mkdir()
    (root / 'packaging/release_checks.json').write_text(
        json.dumps({'version': '0.10.1', 'tests': ['tests/test_feature.py']}), encoding='utf-8')


def _git(root):
    for args in (['init', '-q'], ['add', '-A'],
                 ['-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'x']):
        subprocess.run(['git', *args], cwd=root, check=True)


def test_workers_follow_cores_and_ci_stops_at_four(monkeypatch):
    for cores, local, ci in ((None, '2', '2'), (1, '2', '2'), (2, '2', '2'), (4, '4', '4'), (8, '8', '4')):
        monkeypatch.setattr(checks.os, 'cpu_count', lambda cores=cores: cores)
        monkeypatch.delenv('GITHUB_ACTIONS', raising=False)
        assert checks._workers() == local
        monkeypatch.setenv('GITHUB_ACTIONS', 'true')
        assert checks._workers() == ci


def test_same_code_passes_once_then_skips_until_changed(tmp_path, monkeypatch):
    _plan(tmp_path)
    (tmp_path / '.gitignore').write_text('.qa-stamps/\n', encoding='utf-8')
    _git(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('GITHUB_ACTIONS', raising=False)
    calls = []
    monkeypatch.setattr(checks.run_regressions, 'main', lambda args: calls.append(args) or 0)
    assert checks.main(['--version', '0.10.1']) == 0
    assert checks.main(['--version', '0.10.1']) == 0
    assert len(calls) == 1                                   # 같은 코드 — 다시 안 돎
    assert checks.main(['--version', '0.10.1', '--again']) == 0
    assert len(calls) == 2                                   # 명시하면 다시
    (tmp_path / 'tests/test_feature.py').write_text('def test_ok():\n    assert 1\n', encoding='utf-8')
    assert checks.main(['--version', '0.10.1']) == 0
    assert len(calls) == 3                                   # 코드 바뀜 — 다시 돎


def test_failure_leaves_no_stamp_and_ci_never_skips(tmp_path, monkeypatch):
    _plan(tmp_path)
    _git(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('GITHUB_ACTIONS', raising=False)
    calls = []
    monkeypatch.setattr(checks.run_regressions, 'main', lambda args: calls.append(args) or 1)
    assert checks.main(['--version', '0.10.1']) == 1
    assert not (tmp_path / '.qa-stamps').exists()
    monkeypatch.setattr(checks.run_regressions, 'main', lambda args: calls.append(args) or 0)
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    assert checks.main(['--version', '0.10.1']) == 0
    assert checks.main(['--version', '0.10.1']) == 0
    assert len(calls) == 3 and not (tmp_path / '.qa-stamps').exists()


def test_font_setting_and_untracked_contents_change_the_stamp(tmp_path, monkeypatch):
    _plan(tmp_path)
    (tmp_path / '.gitignore').write_text('.qa-stamps/\n', encoding='utf-8')
    _git(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('GITHUB_ACTIONS', raising=False)
    monkeypatch.delenv('FONTCONFIG_FILE', raising=False)
    calls = []
    monkeypatch.setattr(checks.run_regressions, 'main', lambda args: calls.append(args) or 0)
    assert checks.main(['--version', '0.10.1']) == 0          # 기본 글꼴 통과
    conf = tmp_path.parent / 'fonts-ci.conf'
    conf.write_text('<fontconfig/>', encoding='utf-8')
    monkeypatch.setenv('FONTCONFIG_FILE', str(conf))
    assert checks.main(['--version', '0.10.1']) == 0
    assert len(calls) == 2                                   # CI 글꼴은 다른 검사 — 건너뛰지 않음
    new = tmp_path / 'tests/data.txt'
    new.write_text('a', encoding='utf-8')
    assert checks.main(['--version', '0.10.1']) == 0
    new.write_text('b', encoding='utf-8')                    # 커밋 안 한 파일 내용만 바뀜
    assert checks.main(['--version', '0.10.1']) == 0
    assert len(calls) == 4


ANSWER_HOOK = ROOT / '.claude/hooks/answer_guard.py'
_aspec = importlib.util.spec_from_file_location('answer_guard', ANSWER_HOOK)
answer = importlib.util.module_from_spec(_aspec)
_aspec.loader.exec_module(answer)


def _transcript(tmp_path, reply):
    rows = [
        {'type': 'user', 'message': {'role': 'user', 'content': '권한 되나?'}},
        {'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'name': 'Bash'}]}},
        {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'content': 'ok'}]}},
        {'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': reply}]}},
    ]
    path = tmp_path / 't.jsonl'
    path.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows), encoding='utf-8')
    return path


def _stop(path, active=False):
    payload = {'transcript_path': str(path), 'stop_hook_active': active}
    return subprocess.run([sys.executable, str(ANSWER_HOOK)], input=json.dumps(payload), capture_output=True, text=True)


@pytest.mark.parametrize('reply', ['권한은 확인 못 했습니다.', '될지는 해 봐야 압니다.', '그건 모르겠습니다.',
                                   '실행 권한이 있는지는 확인하지 못했습니다.', '아직 확인 전입니다.'])
def test_unverified_answers_are_sent_back(tmp_path, reply):
    result = _stop(_transcript(tmp_path, reply))
    assert result.returncode == 2 and '된다' in result.stderr


@pytest.mark.parametrize('reply', ['됩니다. 후보 #248 성공.', "안 된다: 런북 파일이 이 저장소에 없음", '`확인 못 함` 문구는 코드 예시',
                                   '답에 "확인 못 했다", "모르겠다" 같은 표현이 있으면 막습니다.',
                                   '해석입니다.\n> 정확히는 모르겠지만 유튜브만 봤어요.\n결론: 애드온 쪽 문제.'])
def test_concluded_answers_pass(tmp_path, reply):
    assert _stop(_transcript(tmp_path, reply)).returncode == 0


@pytest.mark.parametrize('reply', ['원인을 찾았습니다. 웃음 대기 동작 때문입니다.', '원인은 그림입니다.',
                                   '**원인**\n- 서 있기 그림 입 모양'])
def test_cause_without_repro_line_is_sent_back_even_when_active(tmp_path, reply):
    """사용자 지시 11-27: 재현 없이 원인 단정 금지 — '재현:' 줄 없으면 stop_hook_active여도 막음."""
    for active in (False, True):
        result = _stop(_transcript(tmp_path, reply), active=active)
        assert result.returncode == 2 and '재현:' in result.stderr


@pytest.mark.parametrize('reply', ['재현: brain 오프스크린 600틱, talk 상태인데 _bubble None (12.35초)\n원인: hold_talk.',
                                   '- **재현:** 안 됨 — 다음에 voice on_duration 경로를 봄\n원인은 아직 단정하지 않습니다.',
                                   '게시 끝났습니다. 태그 v0.59.0.', '규칙: "원인"을 쓰면 재현 줄이 필요합니다.'])
def test_cause_with_repro_line_or_no_cause_passes(tmp_path, reply):
    assert _stop(_transcript(tmp_path, reply)).returncode == 0


@pytest.mark.parametrize('reply', ['혹시 다른 동작을 보신 것 아닐까요.', '사용자가 잘못 보셨을 수 있습니다.',
                                   '착각일 가능성이 있습니다.', '그때 캐릭터를 클릭하셨나요?',
                                   '게임 알림 소리가 켜져 있었나요?'])
def test_blaming_user_is_sent_back_even_when_active(tmp_path, reply):
    """사용자 지시 11-28: 사용자가 잘못 봤다·조작 되묻기 금지 — stop_hook_active여도 막음."""
    for active in (False, True):
        result = _stop(_transcript(tmp_path, reply), active=active)
        assert result.returncode == 2 and '사실' in result.stderr


@pytest.mark.parametrize('reply', ['사용자 말씀 "사용자가 잘못봤는데?" 그대로 제가 몰아간 것이 잘못입니다.',
                                   '웃음 대기에서 말하기 영상이 나옵니다. 몸은 서 있기와 같습니다.',
                                   '클릭하면 말풍선이 뜹니다.',
                                   '사용자분이 잘못 보셨다고 몰아간 것이 제 잘못입니다.'])
def test_no_blame_passes(tmp_path, reply):
    assert _stop(_transcript(tmp_path, reply)).returncode == 0


def test_answer_guard_blocks_only_once_and_never_breaks(tmp_path):
    assert _stop(_transcript(tmp_path, '확인 못 했습니다'), active=True).returncode == 0
    broken = subprocess.run([sys.executable, str(ANSWER_HOOK)], input='{}', capture_output=True, text=True)
    assert broken.returncode == 0
    settings = json.loads((ROOT / '.claude/settings.json').read_text(encoding='utf-8'))
    assert any('answer_guard.py' in h['command'] for e in settings['hooks']['Stop'] for h in e['hooks'])


def test_local_run_uses_repo_ci_fonts_unless_set(tmp_path, monkeypatch):
    """로컬은 FONTCONFIG_FILE이 비어 있으면 packaging/fonts-ci.conf 자동 적용, 지정돼 있거나 CI면 그대로(11-23 기획)."""
    _plan(tmp_path)
    (tmp_path / '.gitignore').write_text('.qa-stamps/\n', encoding='utf-8')
    (tmp_path / 'packaging').mkdir(exist_ok=True)
    conf = tmp_path / 'packaging' / 'fonts-ci.conf'
    conf.write_text('<fontconfig/>', encoding='utf-8')
    _git(tmp_path)
    monkeypatch.chdir(tmp_path)
    seen = []
    monkeypatch.setattr(checks.run_regressions, 'main', lambda args: seen.append(os.environ.get('FONTCONFIG_FILE')) or 0)
    monkeypatch.setattr(checks, '_has_noto_cjk', lambda: True)
    monkeypatch.delenv('GITHUB_ACTIONS', raising=False)
    monkeypatch.delenv('FONTCONFIG_FILE', raising=False)
    assert checks.main(['--version', '0.10.1', '--again']) == 0
    assert seen[-1] == str(conf)
    own = tmp_path.parent / 'mine.conf'
    own.write_text('<fontconfig/>', encoding='utf-8')
    monkeypatch.setenv('FONTCONFIG_FILE', str(own))
    assert checks.main(['--version', '0.10.1', '--again']) == 0
    assert seen[-1] == str(own)                               # 직접 지정은 그대로
    monkeypatch.delenv('FONTCONFIG_FILE', raising=False)
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    assert checks.main(['--version', '0.10.1']) == 0
    assert seen[-1] is None                                   # CI 동작 그대로


def test_repo_ci_fonts_rejects_fonts_missing_on_ci():
    text = (ROOT / 'packaging' / 'fonts-ci.conf').read_text(encoding='utf-8')
    assert '/etc/fonts/fonts.conf' in text
    for folder in ('inter', 'wqy', 'unifont', 'nanum', 'ipafont'):   # CI에 없는 글꼴 → 한글은 Noto Sans CJK(CI와 같음)
        assert folder in text


def test_matrix_threads_are_limited_before_numpy_loads():
    """나눠 돌릴 때 프로세스마다 계산 스레드를 코어 수만큼 띄우면 후보 검사가 제한 시간(1080초)을 넘긴다(01-01)."""
    import os

    import conftest
    assert not conftest.NUMPY_WAS_LOADED
    assert os.environ["OPENBLAS_NUM_THREADS"] == "1"


def test_leak_check_sees_threads_made_before_and_after_freezing():
    """시험 파일을 부른 뒤의 객체를 얼려도(시간 줄이기) 끝나지 않은 스레드는 그대로 잡는다."""
    import gc

    import conftest
    from PySide6.QtCore import QThread
    assert gc.get_freeze_count() > 10_000

    class Waiting(QThread):
        def run(self):
            self.exec()
    early, late = Waiting(), Waiting()
    conftest._EARLY_QTHREADS.append(early)
    try:
        for thread in (early, late):
            thread.start()
            while not thread.isRunning():
                thread.wait(1)
        assert conftest._running_qthreads().count("Waiting") >= 2
    finally:
        conftest._EARLY_QTHREADS.remove(early)
        for thread in (early, late):
            thread.quit()
            thread.wait()
    assert "Waiting" not in conftest._running_qthreads()
