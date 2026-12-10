# mabinogi_addon

마비노기 화면을 실시간 분석해 버프·디버프를 오버레이로 표시하는 Windows 상주 앱.
상세 정책은 `AGENTS.md`, 현재 상태는 `docs/status.md`, 명세는 `docs/기획서.md`, UI 규칙은 `docs/ui-rules.md`를 따른다.

## 개발 환경 및 명령어

- **환경:** macOS(개발·테스트) / Windows(게임 실행·검증), Python 3.12, `uv` 관리
- **의존성 설치:** `uv sync`
- **앱 실행:** `uv run mabinogi-addon`
- **단위 테스트 (변경 파일 지정 필수):** `uv run pytest <경로>` (대상 없는 전체 실행은 `test_guard.py` 훅이 차단함)
- **배포 검사 (CI 글꼴 적용):** `uv run --frozen python -m scripts.run_release_checks --version X.Y.Z`
- **Git 설정:** 로컬 작성자(`StarlineBot`)만 사용하며 회사 메일 사용 금지.

## 절대 규칙 (위반 금지)

- **읽기 전용 원칙:** 화면 캡처·분석만 수행한다. 키 입력·클릭 자동화 및 게임 메모리 읽기는 절대 구현하지 않는다.
- **OS 의존성 격리:** Windows 전용 코드(`dxcam`, `pywin32` 등)는 `capture/`의 Live 구현체와 `system/`에만 둔다. 나머지 모듈은 macOS에서 테스트 가능해야 한다.
- **이미지 처리 제약:** `opencv-python-headless`만 사용(Qt 충돌 방지), `cv2.setNumThreads(1)` 유지, Python 픽셀 루프 금지(탐지 1회 5ms 이하, CPU 평균 1~2% 이하 목표), 경로는 `pathlib.Path` 사용.
- **테스트 동기화:** 탐지 로직 변경 시 `tests/data` 회귀 테스트를 갱신하고, 가로 1200px 이상 스크린샷 추가 시 `tests/test_skillbar_testers.py`의 `CASES`에 좌표를 함께 등록한다.
- **외부 도구 제한:** 이 프로젝트에서는 `mcp__Thanos__*` 도구를 일절 호출하지 않는다. 작업 기록은 `docs/status.md`에만 남긴다.

## 응답 및 작업 원칙

- **한국어 최종 응답:** 사용자에게 전달하는 최종 답변은 반드시 한국어로 작성한다(`korean_guard.py` 훅 적용).
- **직접 확인 후 단정:** 가능한 검증(API 조회, 로컬 재현 등)은 직접 수행한 뒤 '된다 / 안 된다(이유)'로만 답한다. 추측이나 유보 표현은 금지한다(`answer_guard.py` 훅 적용).
- **설명 방식:** 사용자는 Spring 백엔드 10년+ 경력자이므로, Python 데스크톱·Windows API·이미지 처리 패턴 도입 시 `코드 → 런타임 동작 → 시스템 영향` 순으로 짧게 요약한다.
- **UI 변경 검증:** 새 화면이나 레이아웃 변경 시 코드만 올리지 말고, `QT_QPA_PLATFORM=offscreen` 환경에서 위젯을 `grab()`으로 캡처한 PNG 이미지를 먼저 사용자에게 보여주고 피드백을 받는다.

## 역할별 워크플로우 (해당 작업 시에만 참조)

- **기획 → 개발 전달 및 QA 반려:** `mcp__claude-code-remote__send_message`로 대상 세션(`DEV`, 저장소 `mabinogi_addon`)에 직접 전송하고 결과만 사용자에게 보고한다. 상세 형식은 `AGENTS.md`를 따른다.
- **배포 절차:** 급한 수정만 QA 통과 후 `windows.yml`(`verify-only`)을 실행하고, 일반 변경은 기록만 남긴다. 배포 실행 시 완료 및 해시 검증까지 끝까지 추적한다. 상세 절차는 `AGENTS.md`를 따른다.
- **릴리즈 노트:** 사용자 체감 변경 시 `src/mabinogi_addon/assets/release_notes.md` 최상단(`## vX.Y.Z`)에 추가한다. 구체적인 동작 묘사, 미해금 착장, 숨겨진 효과 조건, 호감도 수치는 절대 적지 않는다.
