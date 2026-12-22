# 오버레이 공용 관리 부품 명세 (3단계)

사용자 결정 12-22: 「3단계 구조 정리로 진행」. 근거는 같은 날 전체 점검(아래 1절).
화면 모양·글자·기능은 바꾸지 않는다 — 안쪽 구조만 한곳으로 모은다(예외는 3절 '고칠 것'에 적은 것뿐).

## 1. 왜 하는가 (12-22 점검 결과)

12-21 통일은 **창 껍데기**까지만 합쳤다: 창 틀·끌기(`overlay_base.MovableOverlay`), 잠금 풀림 모양(`overlay_unlocked`),
위치 잠금 버튼(`settings_layout.lock_button`). 그 위의 일은 여전히 기능마다 따로 짠다.

| 일 | 지금 | 결과 |
|---|---|---|
| 언제 보일지 | 판단 함수가 기능마다(약 15개), 화면 편집 견본 조건 `screen_edit.sample(...)`이 20군데에 한 줄씩 | 12-19·12-20 화면 편집 QA 반려가 창마다 따로 나옴 |
| 자리 저장 | `moved.connect` 18군데, 설정 키·형식 제각각 | 새 창마다 다시 짬 |
| 기본 자리 | 게임 모니터 기준은 쿨다운 추적뿐, 나머지는 기본 모니터 | 게임이 보조 모니터면 '기본 자리로'가 다른 모니터로 보냄(재현함) |
| 잠금 풀기 | 화면 편집이 각 탭 잠금 버튼을 실제로 누르고 버튼 모양만 0.7초마다 덧칠(`ButtonFreeze`) | 눈가림 |
| 화면 편집 목록 | `screen_edit_targets.py`에 손으로 20줄, 각 탭 내부 변수를 직접 건드림 | 새 창을 안 넣어도 실패하는 테스트 없음 |
| 견본 띄우기 | 경고 창 계열(`PatternWarningOverlay`)은 잠금을 푸는 순간 창이 스스로 뜸 | 쓰지 않는 견본이 뜸(12-21 쿨다운 반려) |

쿨다운 목록이 여러 번 고쳐진 이유: 보스 체력바처럼(창은 그리기만, 보일지는 한 곳) 만들지 않고 '3초 떴다 사라지는 경고 창'을
상속해 0.25초마다 1초 타이머를 다시 거는 방식 + 숨기는 코드가 컨트롤러 5곳·창 4곳(보스 체력바는 1곳).

## 2. 만들 것 — `ui/overlay_host.py`

기능(탭·컨트롤러)은 **무엇을 그릴지**만 맡고, 나머지는 공용 부품이 맡는다.
아래 이름·시그니처는 가안이다(바꿔도 됨). **책임 경계는 지킨다.**

### 2-1. 등록

기능은 창마다 한 번 등록한다.

```python
host.register(Slot(
    key="boss_bar", label="보스 체력 바", group=COMBAT,   # 화면 편집 목록 한 줄(같은 edit_key끼리 한 줄로 묶음)
    overlay=lambda: BossBarOverlay(...),                  # 처음 필요할 때 만듦
    active=lambda: cfg["enabled"],                        # 기능을 켰나
    used=lambda: True,                                    # 이 창을 쓰는 설정인가(쿨다운: 목록 창 보이기 켬 → 목록만, 끔 → 경고만)
    content=lambda: value.shown().value is not None,      # 지금 실제로 보여 줄 것이 있나
    lock=LockStore(load, save) 또는 LockFollows(fn),       # 잠금 저장 — 자기 값, 또는 다른 잠금을 따름(쿨다운 → 디버프 탭 잠금)
    pos=PosStore(load, save),                             # 자리 저장 — 1·2단계는 **기존 설정 키·형식 그대로**(어댑터)
    default_pos=lambda area, ov: QPoint(...),             # 기본 자리(게임 모니터 영역을 받음), 없으면 None
    allowed=lambda: True,                                 # 제작자 전용이면 is_creator
    boss_gate=False,                                      # 보스바가 보일 때만(공용 DebuffOverlayGate)
))
```

### 2-2. 보이기 판단은 한 곳

Qt 없는 순수 함수 하나(진리표 테스트)로 정한다. 기준은 `docs/ui-rules.md` 9절 '언제 보이나' + 화면 편집 2부.

1. 종료 중이거나 `allowed`가 아니면 숨김.
2. `used`가 아니면 어떤 경로로도 숨김(견본 포함).
3. 화면 편집 중: 편집에서 푼 창은 보임(일시정지·게임 앞 여부·기능 끔·내용 없음과 무관). 그 밖의 창은 숨김.
4. 일시정지면 숨김.
5. 잠금 풀림(탭에서): `active`이고 게임이 앞이거나 우리 앱이 앞이면 견본 보임. 끄는 중(`overlay.dragging`)이면 유지.
6. 잠김: `content`가 있고, 게임이 앞이고, `boss_gate`면 게이트가 열려 있을 때 보임.
7. 그 밖은 숨김.

기능별 예외가 꼭 필요하면 **슬롯 옵션으로만** 둔다(판단 함수 밖에서 `show()`/`hide()` 하지 않는다).
예: 보스 체력바는 우리 앱이 앞이고 그 구역이 보이는 동안에도 표시(지금 동작) — `own_front=lambda: section.isVisible()`.

### 2-3. 그 밖에 부품이 맡는 것

- **show/hide**: 등록한 창의 `show()`·`hide()`는 부품만 부른다. 부품의 주기 타이머 하나(0.25초)가 앞/뒤·일시정지 변화를 반영하고,
  내용이 바뀌면 기능이 `host.refresh(key)`를 부른다.
- **잠금**: `overlay.set_locked`는 부품만 부른다. 창은 잠금이 풀려도 **스스로 뜨지 않는다**.
- **화면 편집**: 편집용 풀기는 부품의 별도 상태다(탭 잠금 값·버튼을 건드리지 않음). 끝내기에서 체크한 창은 지금처럼 잠금으로 저장.
  편집 목록은 등록부에서 만든다(`host.edit_targets()`).
- **자리**: 복원, 끌어 놓으면 저장, 기본 자리(게임 모니터 영역 `host.game_area()` 하나 — 지금 `main_window._game_screen_area`), '기본 자리로'.
- **일시정지·종료**: `host.set_paused`·`host.shutdown` 한 번.

### 2-4. 기능에 남는 것

- 창에 내용 넣기(`set_state`·`set_rows`·경고 글자), `content` 답하기, 바뀌면 `host.refresh(key)`.
- 판독·세기·소리 같은 기능 로직.
- 창 클래스는 그리기만(견본 내용 포함). 캡처 제외(`overlay_capture.watch`)는 지금처럼 창에서.

## 3. 단계

### 1단계 — 부품 + 보스 체력바·쿨다운 목록·쿨다운 경고

- `ui/overlay_host.py`와 순수 판단 함수.
- 보스 체력바(`boss_bar_section`)를 부품으로. `_show`·`_display_active`·자리 복원/저장·`_on_lock`의 창 처리가 부품으로 감.
- 쿨다운 목록(`cooldown_list_overlay`)을 **보스 체력바 방식**으로: `PatternWarningOverlay` 상속을 끊고 `MovableOverlay` 직접,
  `set_rows`로 내용만 받고 타이머로 스스로 숨지 않음. 그린 모양은 지금과 같게.
- 쿨다운 경고(`PatternWarningOverlay` 인스턴스)는 '부품이 보이기를 맡는 방식'을 생성자 인자로 추가해 등록
  (3초 뒤 글자가 비면 `content`가 거짓 → 부품이 숨김). 보스 패턴 경고·헤일로는 2단계까지 옛 방식.
- `debuff_cooldown`: `_apply_window_lock`·`_hide_live`·`_place`·`_save_position`·`_positioned`·`set_edit_unlocked`·`_area_fn`의 창 처리가 부품으로.
  잠금은 지금처럼 디버프 탭 '위치 잠금'을 따르고(사용자 12-18), '쓰는 창만'(12-21)은 `used`로.
  보스바 게이트는 `boss_gate=True`. 보스바 사라짐 비우기는 `tracker/boss_gone.BossGone`을 그대로 씀(안에서 다시 짠 상태 변수 없앰).
- `screen_edit_targets.py`에서 `boss_bar`·`cooldown` 줄을 지우고 등록부에서 가져옴(목록 순서·'기본 자리로' 순서 유지).

고칠 것(1단계에 같이):
1. **게임이 보조 모니터일 때 '체크한 창 기본 자리로'** — 보스 체력 바·보스 패턴 경고·헤일로 2개가 기본 모니터로 감.
   기본 자리 계산을 모두 게임 모니터 영역으로(보스 패턴 경고·헤일로는 창 처리 이전은 2단계지만 기본 자리 기준만 먼저).
   한 모니터에서의 자리(1920×1080: 바 129~186·경고 197…)는 그대로.
2. 옛 속성 `_drag` 참조 — `boss_bar_section.py`(부품으로 가며 없어짐)·`cooldown_section.py:500`은 `overlay.dragging`으로.
3. `debuff_cooldown._preview_until` — 한 번도 앞날 값이 들어가지 않는 죽은 코드(헤일로에서 옮겨 온 잔재). 지움.

바뀌는 동작(의도): 쿨다운 견본도 9절 규칙을 따름 — 탭에서 잠금을 푼 채 게임도 우리 앱도 아닌 다른 프로그램이 앞이면 숨음(보스 체력바와 같음).

### 2단계 — 나머지 창을 계열별로

버프·디버프 목록, 보스 패턴 경고·다음 패턴 목록·헤일로, 도르카, 생명·마나·스태미나 바, 단축바 조각·스킬 쿨다운, 메모, 알람·알바 메모,
요리 게이지, 사용자 오버레이, FPS. 계열마다 한 커밋 묶음·QA.
시작 전에 정할 것(사용자): 꺼진 기능의 탭 잠금 풀기 — 지금 보스 패턴 경고·헤일로는 견본이 뜨고 나머지는 안 뜸. 2-2의 5번(안 뜸)으로 맞출지.

### 3단계 — 손 목록·덧칠 없애기와 강제

- `screen_edit_targets.py`의 손 목록, `ButtonFreeze`, '항상 위 창 전부 훑기'(`_sample_windows`)를 없애고 등록부로.
- `PatternWarningOverlay`의 옛 방식(스스로 뜸) 삭제.
- 테스트로 강제: `MovableOverlay` 하위 창은 모두 등록되어야 하고, `ui/`에서 그 창의 `show()`·`hide()`·`set_locked()`·`screen_edit.sample(`을
  부품 밖에서 부르면 실패.
- `CLAUDE.md`·`docs/ui-rules.md` 9절의 공용 부품 안내를 이 부품 기준으로.
- 자리·잠금 설정 키를 한 형식으로 옮길지는 이때 따로 정함(옮기면 예전 값 이전 필요).

## 4. 테스트 (1단계)

- 순수 판단 함수 진리표: 잠김/풀림 × 게임 앞/우리 앱 앞/둘 다 아님 × 일시정지 × 화면 편집(체크/안 함) × `active`·`used`·`content`·게이트.
- 부품: 등록 → 자리 복원, 끌어 놓기 → 저장(기존 키·형식 그대로), 잠금 저장, 편집 풀기는 탭 잠금 값·버튼을 안 건드림, 끝내기에서 잠금 저장.
- 다중 모니터: 가짜 게임 모니터(왼쪽 -1920)에서 '기본 자리로' 뒤 보스 체력 바·보스 패턴 경고·헤일로 2개·쿨다운 목록·경고가 모두 그 모니터 안.
- 모양 그대로: 보스 체력바·쿨다운 목록·쿨다운 경고의 잠김·풀림 렌더가 바꾸기 전과 픽셀 같음(같은 입력).
- 기존 `tests/test_boss_bar_overlay.py`·`test_debuff_cooldown.py`·`test_buff_cooldown.py`·`test_screen_edit.py`·`test_overlay_unlocked.py`·`test_overlay_base.py`:
  내부 변수 이름이 바뀐 곳만 새 경로로 고치고 **기대 동작(단언)은 그대로**. 단언을 바꿔야 하면 이유를 status에 적는다.
- 경계 강제(1단계 범위): `boss_bar_section.py`·`debuff_cooldown.py`·`cooldown_list_overlay.py`에 `screen_edit` 참조와
  등록한 창의 `show()`·`hide()`·`set_locked()` 직접 호출이 없다(AST).

## 5. 완료 기준 (1단계)

- 4절 테스트 통과, 배포 검사 통과.
- 보스 체력바·쿨다운 추적의 사용자 동작이 3절 '바뀌는 동작'·'고칠 것' 말고는 같다.
- `screen_edit_targets.py`에 `boss_bar`·`cooldown` 손 줄이 없다.
- 노트: 다음 버전 섹션 '조용히 다듬은 것들'에 보조 모니터 기본 자리 수정 한 줄(구조 정리는 노트에 안 씀).
- status.md에 변경·검증·남은 것(2단계에서 옮길 창 목록) 기록, 독립 QA에 넘김. 급한 수정이 아니므로 후보는 만들지 않는다.
