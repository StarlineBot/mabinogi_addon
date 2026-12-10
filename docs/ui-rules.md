## UI 변경 시 오프스크린 렌더 검증 절차

- **선 스펙 확정, 후 렌더 검증:** 레이아웃 변경 시 라벨 정렬, 칸 배치 등 스펙을 글로 먼저 확정한 뒤 구현한다[span_26](start_span)[span_26](end_span). 큰 UI를 한 번에 완성형으로 밀어붙이지 않고 작게 나누어 피드백을 받으며 수정한다[span_27](start_span)[span_27](end_span).
- **코드 단독 반영 금지:** 새 탭·오버레이·화면을 추가하거나 기존 레이아웃을 변경할 때는 코드만 커밋하지 말고, 반드시 오프스크린으로 렌더한 PNG 캡처를 먼저 사용자에게 제시해 피드백을 받는다[span_28](start_span)[span_28](end_span).
- **캡처 방법 (macOS/Linux/CI 공용):** `QT_QPA_PLATFORM=offscreen` 환경 변수로 Qt를 실행하고 위젯의 `grab()` 메서드로 이미지를 저장한다[span_29](start_span)[span_29](end_span). 게임 데이터나 네트워크가 필요한 영역은 순수 계산 함수나 `_show()`·`_render()` 메서드에 샘플 데이터를 직접 주입해 결과 영역까지 채운 상태로 캡처한다[span_30](start_span)[span_30](end_span).

```python
# 실행 예: QT_QPA_PLATFORM=offscreen uv run python shot.py
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

app = QApplication([])
w = SomeTab()
w.resize(760, 430)
# 샘플 데이터 주입 (네트워크/게임 없이 결과 영역까지 채우기)
w.grab().save("out.png")  # 생성된 PNG를 사용자에게 공유해 피드백 받기
