## 세션 간 작업 전달 및 QA·배포 상세 절차

### 기획 세션 → 개발 세션 전달

- **전달 조건:** 기획에서 사용자가 결정할 항목이 남아 있지 않고 확정되면, 사용자에게 프롬프트를 넘기지 않고 기획 세션이 개발 세션에 `mcp__claude-code-remote__send_message`로 직접 전송한다[span_0](start_span)[span_0](end_span). 결정 사항이 하나라도 남았으면 전송하지 않고 사용자에게 해당 내용만 질문한다[span_1](start_span)[span_1](end_span).
- **대상 세션 찾기:** `list_sessions`·`get_session`으로 제목이 `DEV`인 활성 세션을 찾는다(`mabinogi_addon` 작업은 소스가 `mabinogi_addon`인 세션, `discord_bot` 작업은 소스가 `discord_bot`인 세션)[span_2](start_span)[span_2](end_span). 대상 세션이 없거나 보관된 상태면 `create_session`(해당 저장소, `prompt`에 작업 전문 포함)으로 새로 생성한다[span_3](start_span)[span_3](end_span).
- **전달 메시지 필수 구성:** 개발 세션이 추가 질문 없이 바로 착수할 수 있도록 ① 결정 근거(명세 절·`docs/status.md` 항목), ② 할 일, ③ 테스트 항목, ④ 완료 기준을 모두 포함한다[span_4](start_span)[span_4](end_span).
- **후속 보고 및 기록:** 전송 후 사용자에게는 "어느 세션에 무엇을 보냈는지"만 간결히 알리고, `docs/status.md` 해당 항목에 전송 사실(대상 세션·시각·요약)을 한 줄 기록한다[span_5](start_span)[span_5](end_span).

### QA 세션 검사 및 반려 절차

- **실측 존중 원칙:** 사용자가 보고한 실측값과 사용 조건은 사실로 전제한다[span_6](start_span)[span_6](end_span). 사용자 실수를 의심하는 되묻기(설정·소환·확인 여부 등)는 금지하며, 수치나 동작 차이가 발생하면 앱·공식·데이터에서 원인을 찾고 필요한 자료만 요청한다[span_7](start_span)[span_7](end_span).
- **검사 순서 (목표 5분 내외, 순차 누적 금지):**
    1. 변경된 파일의 단위 테스트만 먼저 실행한다(실패 시 즉시 중단)[span_8](start_span)[span_8](end_span).
    2. 배포 검사는 CI 글꼴을 적용해 한 번만 실행한다: `uv run --frozen python -m scripts.run_release_checks --version X.Y.Z` (로컬 실행 시 `packaging/fonts-ci.conf`가 자동 적용되며 `FONTCONFIG_FILE`을 직접 지정하면 그대로 사용; 로컬은 전체 코어 사용으로 약 1.5~2.5분 소요, `.qa-stamps/`에 동일 코드·버전 통과 기록이 있으면 재실행되지 않으며 강제 실행 시 `--again` 사용)[span_9](start_span)[span_9](end_span).
    3. 전체 회귀 테스트(약 14분)는 변경 영향 범위가 넓을 때만 실행한다[span_10](start_span)[span_10](end_span). 대상 없는 `pytest`는 `.claude/hooks/test_guard.py` 훅이 차단하므로, 실행 시 명령 앞에 `FULL_REGRESSION_REASON='사유'`를 명시하고 배포 검사와 백그라운드 동시 실행한다[span_11](start_span)[span_11](end_span).
    4. 2분 이상 소요되는 명령은 실행 전에 예상 소요 시간을 사용자에게 먼저 안내한다[span_12](start_span)[span_12](end_span).
- **QA 반려 처리:** 수정이 필요한 결함이 발견되면 사용자에게 블록을 넘기지 않고 `mcp__claude-code-remote__send_message`로 개발 세션(제목 `DEV`, 소스 `mabinogi_addon` — 요청을 보낸 세션이 있으면 해당 세션 우선)에 직접 반려한다[span_13](start_span)[span_13](end_span).
    - **반려 메시지 구성:** 반려 대상 커밋 SHA, 재현 근거(실행 명령 및 결과), 수정 사항, 필요한 테스트, 완료 기준[span_14](start_span)[span_14](end_span).
    - **예외 및 보고:** 사용자 의사결정이 필요한 사안은 전송하지 않고 사용자에게만 질문한다[span_15](start_span)[span_15](end_span). 전송 후 사용자에게는 "무엇을 반려해 어느 세션에 보냈는지"만 알리고 `docs/status.md`에 한 줄 기록한다[span_16](start_span)[span_16](end_span). 전송에 실패한 경우에만 실패 사실과 보낼 내용을 사용자에게 전달한다[span_17](start_span)[span_17](end_span).

### QA 통과 후 배포 및 감시 절차

- **후보 빌드 실행 조건:** QA 통과 후 버전·릴리즈 노트·검사 목록을 `main`에 반영한 뒤 GitHub MCP(`actions_run_trigger`)로 `windows.yml`의 `verify-only`를 실행한다[span_18](start_span)[span_18](end_span). 단, **긴급 수정(버그 수정 등)일 때만 즉시 실행**하며, 긴급하지 않은 일반 변경은 QA 통과 사실만 `docs/status.md`에 기록하고 후보를 생성하지 않는다(추후 사용자가 후보·배포를 지시하거나 긴급 수정이 발생할 때 일괄 처리)[span_19](start_span)[span_19](end_span).
- **실행 원칙:** 사용자에게 `gh` CLI 명령을 넘기지 않으며(권한 오류 발생 시에만 오류 원문과 함께 안내), `validate-and-publish` 워크플로는 사용하지 않는다[span_20](start_span)[span_20](end_span). 후보 실행 후 1~2분 내에 작업(jobs) 시작 여부를 확인하고 대기 상태가 지속되면 즉시 알린다[span_21](start_span)[span_21](end_span).
- **승인 후 게시 및 끝까지 감시:** 사용자가 후보 확인 후 배포를 지시하면 해당 실행 ID를 `candidate_run`으로 지정해 `publish-existing`을 실행한다[span_22](start_span)[span_22](end_span). 게시 시작 후에는 `Windows validation`과 후속 `Publish approved Windows candidate` 두 워크플로가 모두 종료될 때까지 감시한다[span_23](start_span)[span_23](end_span). 실패 시 사용자가 말하기 전에 로그로 원인을 파악해 조치(일시적 오류면 실패 잡 1회 재실행) 및 보고하며, 완료 시 태그·`version.json`·다운로드한 `.exe` 크기와 `sha256` 해시까지 검증해 보고한다[span_24](start_span)[span_24](end_span).
- **신규 자산/모듈 주의:** 새로운 자산이나 모듈이 추가된 버전은 CI가 `.exe`를 직접 실행하지 않으므로 Windows 실기 실행 확인 전에는 게시를 권하지 않는다[span_25](start_span)[span_25](end_span).
