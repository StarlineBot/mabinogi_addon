"""디버프 트래커 엔진 (기획서 3.2).

보스 디버프 줄 영역에서 등록 디버프 아이콘을 2D 검색해, **아직 안 걸린(미감지)**
디버프만 등록 순서로 돌려준다. 버프와 반대 로직이다:
- 걸림(감지) → 즉시 숨김(오버레이에서 뺀다).
- 안 걸림(미감지) → 다시 표시는 reappear_sec 연속 미감지일 때만(깜빡임 방지).

지속시간·알림·앵커 없음. 보스가 없으면 전부 미감지 = 전부 표시(의미상 맞음).
결과는 BuffEngine과 같은 TickResult 형태라 BuffController가 그대로 쓸 수 있다.
"""

from __future__ import annotations

import cv2
import numpy as np
import logging
from typing import Callable, NamedTuple

from ..detect import match_icon
from ..detect import bar_scale
from ..detect.boss_hp_reader import read_percent_cached
from ..detect.debuff_time import display_text, read_times
from .engine import OverlayEntry, TickResult

# 디버프 탐지 방식(게이팅). 사용자가 1차/2차/3차로 따로 골라 비교·테스트할 수 있다.
GATE_OFF = "off"  # 1차: 게이팅 없음 — 항상 탐지(기존). 바닥 오탐 가능하나 바 인식 비의존.
GATE_BAND = "band"  # 2차: 디버프 영역 안의 '평평한 띠'로 보스 유무 판정(베타).
GATE_PERCENT = "percent"  # 3차: 정렬된 '보스 바 영역'에서 read_percent로 판정(베타).
GATE_AUTO = "auto"
_GATE_MODES = (GATE_OFF, GATE_BAND, GATE_PERCENT, GATE_AUTO)
_log = logging.getLogger(__name__)

# 보스 디버프 줄 아이콘의 실제 화면 높이(px). 2560x1440 기준 실측 ≈16.
_ONSCREEN_ICON_PX = 16
# 캡처는 재샘플링하지 않는다. 영역 경계에 따라 아이콘 픽셀이 바뀌는 것을 막는다.
_MATCH_ICON_PX = _ONSCREEN_ICON_PX
_CANDIDATES = 4
# 이력 임계(hysteresis): 실데이터에서 걸린 것 ≥0.70 / 안 걸린 것 ≤0.61.
# 감지 시작은 높게(0.68), 해제는 낮게(0.58) 잡아 경계 점수의 프레임별 요동을 없앤다.
# (주의) 모모만 잡겠다고 이 값을 0.76으로 올렸더니, 라이브에서 0.76 아래로 떨어지는
# '실제' 디버프들이 '없음'으로 누락됐다 → 0.68로 복구. 모모 오탐은 임계 일괄 상향이
# 아니라 '모모만 높은 임계'로 따로 잡는 게 맞다(real 0.93 / 오탐 0.67, 간격이 큼).
DEBUFF_DETECT_THRESHOLD = 0.68
DEBUFF_RELEASE_THRESHOLD = 0.58
DEBUFF_THRESHOLD = DEBUFF_DETECT_THRESHOLD  # 진단 스크립트 표시용

# 아이콘별 임계 override. 모모(네잎클로버)처럼 정보량이 적은 아이콘은 풀·바닥·스킬
# 이펙트와 상관계수가 0.67까지 올라가 일괄 임계(0.68)에 거의 붙는다 → 안 걸렸는데
# '걸림'으로 오판돼 오버레이에서 사라진다. 실제로 걸렸을 땐 0.93로 간격이 크므로,
# '그 아이콘만' 높은 임계로 가른다. (일괄 상향은 0.76 아래로 떨어지는 '실제' 다른
# 디버프들을 누락시켜 안 됨 — 위 주석 참고.) 다른 아이콘이 재발하면 여기에 추가한다.
# 2027-01-01(QA 보스 화면 82장): 아래 셋은 안 걸린 화면 점수가 0.58~0.68(그대로 두는 구간)이나 그 위라 빠져도 계속 '걸림'이었다.
#   마기그래프 걸림 1.00 / 안 걸림 최고 0.631 · 쿤 1.00 / 0.763(하늘색 반짝이·옅은 보라 아이콘) · 와이어웹 0.92~1.00 / 0.679.
#   해제는 안 걸림 최고보다 위, 감지는 4K 큰 글꼴 화면의 실제 점수(다른 아이콘 0.80~0.94)에 걸리지 않게 그 바로 위.
_PER_ICON_DETECT = {"모모": 0.80, "방해 카드": 0.80, "마기그래프": 0.74, "쿤": 0.80, "와이어웹": 0.76}
_PER_ICON_RELEASE = {"모모": 0.70, "방해 카드": 0.70, "마기그래프": 0.67, "쿤": 0.78, "와이어웹": 0.71}

# 색이 다른 같은 무늬가 동일 슬롯을 중복 점유하지 않도록 후보 위치에서 구분한다.
_IDENTITY_PEERS = {"프라가라흐(마법)": "프라가라흐(물리)",
                   "프라가라흐(물리)": "프라가라흐(마법)",
                   # 테두리·보라 배경·파란 화살표가 같고 검/지팡이만 다르다. 실제 물리 칸에 마법 0.72(감지 0.68 이상),
                   # 마법 칸에 물리 0.66(해제 0.58 위)이라 한쪽만 걸려도 둘 다 걸린 것처럼 보였다(2026-10-25 사용자).
                   "물리 방어력 보호 감소": "마법 방어력 보호 감소",
                   "마법 방어력 보호 감소": "물리 방어력 보호 감소"}

# 보스 HP바 앵커(오탐 게이팅). 영역에 보스 체력바까지 포함해 잡으면, 바가 보일 때만
# 디버프를 탐지해 마을·풀밭 오탐을 없앤다. 바 색은 HP/보스마다 달라(보라·파랑·초록·
# 노랑·빨강) 색으로는 못 가르지만, **바 채움은 가로로 길게 '매끈'(인접 픽셀 거의 동일)**
# 하다 — 풀밭 텍스처·채팅 글자는 매끈한 긴 가로런이 없다. 그 최장 매끈런 비율로 판정.
# 실샘플: 보스 바 0.48~0.53 / 마을·풀밭 ≤0.33 → 0.42로 가른다.
_BAR_SMOOTH_GAP = 6  # 인접 픽셀 밝기차가 이 미만이면 '매끈'
_BAR_SAT_MIN = 60  # 이 미만 채도는 '무채색'(돌바닥 등) — 바 채움에서 제외
# 이 미만 밝기는 '어두운 색'(어두운 풀밭 등) — 바 채움에서 제외. 어두운 녹색 풀밭이
# 채도 높고 균일(매끈)해 바로 오인되던 것 방지(실샘플: 풀밭 V중앙 24~42 / 보스 바 135+).
_BAR_VAL_MIN = 90
_BAR_RUN_RATIO = 0.42  # 한 행의 최장 매끈런 / 영역 폭 이 이상이면 '바다운 행'
_BAR_MIN_ROWS = 6  # 그런 '바다운 행'이 이만큼(세로로 두꺼운 띠) 있어야 바로 인정
# (실샘플: 보스 바 22~45행 / 마을·풀밭 0행 → 우연한 매끈 한 줄엔 안 걸림)
_BAR_GRACE_SEC = 1.0  # 바가 잠깐 안 보여도 이 시간까진 유지(보스로 걸어갈 때 깜빡임 방지)

# 사라짐 경고: 걸렸던 디버프가 '보스 바 보이는 동안' 이만큼(초) 연속 미검출되면
# '떨어짐'으로 확정 → 경고(빨간 테두리+X) 노출 + 소리. 노출은 확정 후 이만큼(초).
# 바가 사라지면(보스 이탈) 확정 대기·경고를 모두 취소해 오탐을 없앤다.
# '바가 보이는가'는 보스 탭의 존재 신호(이름 글자 + % 판독)로 본다(QA 반려 12-23 — 띠 모양만 보면 단색 바닥도 체력바로 봐서,
# 패턴으로 다른 곳에 가면 '빠졌다'고 울림). 보스 영역이 없는 사람만 예전처럼 띠 모양으로.
_GONE_CONFIRM_SEC = 3.0
_GONE_SHOW_SEC = 5.0
# 존재 신호는 바가 사라져도 ~2초 늦게 꺼진다 → 확정하려면 마지막으로 바를 확인한 화면이 확정 시점보다 이만큼 안쪽이어야 한다.
# 판독이 늦는 PC에서 옛 결과를 믿고 먼저 울리지 않게(보통은 0.3초마다 확인하므로 알림이 늦어지지 않음).
_GONE_FRESH_SEC = 1.0
_GONE_NO_BAR_SEC = 1.0  # 보스 영역이 없을 때: 띠가 이만큼 넘게 안 보이면 확정 대기를 비운다(돌아오자마자 울리지 않게)

# 검출 디바운스: '걸림(숨김)'으로 확정하기 전, 검출이 이만큼(초) 연속돼야 한다. 지나가는
# 스킬 이펙트·섬광이 **한 프레임만** 임계(0.68)를 넘겨 '걸림'으로 래치되던 오탐을 막는다
# (방해 카드·모모 등 저정보 아이콘이 이펙트에 순간 매칭되던 문제). 실제 디버프는 계속
# 잡히므로 ~이 시간 뒤 정상 표시된다(해제는 즉시 — 떨어짐/사라짐 경고 지연 없음).
_DETECT_CONFIRM_SEC = 0.3

# 3차(percent) 판독 주기(초). read_percent는 비싸(수십 ms) 매 틱 돌리면 성능 목표를
# 크게 넘긴다. 보스 유무는 천천히 바뀌므로 이 간격마다만 재판독하고 그 사이엔 캐시 사용.
_PERCENT_READ_INTERVAL = 0.6

# 표시 방식(docs/debuff-applied-overlay-spec.md 5절). missing = 안 걸린 것(기본), all = 한눈에 보기(0.50.0 모든 사용자 베타):
# 추적 디버프를 목록 순서 고정 자리에 — 걸린 것 = 원래 색 + 남은 시간, 안 걸린 것 = 흐린 회색.
# 예전 '걸린 것 + 시간'(applied)은 0.50.0에서 한눈에 보기에 합쳤다(그 값은 all로 읽는다).
MODE_MISSING, MODE_ALL = "missing", "all"
DISPLAY_MODES = (MODE_MISSING, MODE_ALL)
# 'M' 없는 숫자만 보이는 시간은 초일 수도, 분일 수도 있다(게임 글꼴에 따라 분도 M 없이 숫자만 보임 — 10-30·10-31 4K 6장(매끈한 큰 글꼴)은 '4'·'9', 같은 4K·같은 자리 11-09(픽셀 글꼴)는 '4M' — 해상도가 아니라 글꼴 차이, QA e98aac6).
# 그래서 초로 보이려면 숫자가 실제로 줄어드는 것을 봐야 한다(초는 1초마다 줄고, M 없는 분은 1분 동안 그대로) — 틀린 숫자 금지.
_COUNT_DROP_MAX = 5  # 한 번에 이만큼까지 줄어든 것만 초 카운트다운으로 본다(판독 간격·놓친 틱)
_COUNT_STALE_SEC = 2.5  # 이 시간 넘게 그대로면 카운트다운이 아님(M 없는 분 등) — 숫자 숨김
_TIME_FORGET_SEC = 2.0  # 시간을 이만큼 못 읽으면 기록을 버린다
# 새로 걸림(쿨다운 알림, docs/collapse-cooldown-spec.md): 이만큼(초) 넘게 안 보이다가 다시 걸려야 '새 시작'.
# 한두 프레임 놓침·갱신은 같은 걸림으로 본다(보스 없음 판정 중엔 기록을 건드리지 않음 — 잠깐 가려져도 새 시작 아님).
# 빈틈은 '디버프 줄이 보이는' 틱의 시간만 센다(QA 반려 12-17 — 보스 패턴으로 체력바·디버프 줄이 통째로 안 보인 동안은
# 빈틈이 아님). 틱 사이가 길면(멈춤·캡처 끊김) ONSET_TICK_MAX_SEC만 센다. 규칙은 버프 엔진과 공용(tracker/onset.py,
# QA 반려 12-21 — 엔진이 켜질 때 이미 걸려 있던 건 새로 걸림 아님).
from . import onset as _onset  # noqa: E402
from .onset import ONSET_GAP_SEC, ONSET_TICK_MAX_SEC  # noqa: E402,F401
# 보스 존재 신호는 바가 사라져도 ~2초(보스 탭 유예 6×300ms + 판독 지연) 늦게 꺼진다 → 안 보이게 바뀌는 순간
# 그만큼만 '사라지는 중'으로 보고 빈틈에서 뺀다(QA 반려 ⑦·⑧ — 전부 지우면 보이는 화면의 진짜 빈틈까지 사라짐).
ONSET_HIDE_GRACE_SEC = 3.0

class PresenceSignal(NamedTuple):
    """보스 탭의 보스바 존재 신호. present: 보임/안 보임(~2초 유예)/None=모름(보스 영역 없음 등),
    confirmed: 가장 최근 판독에서 바로 확인됐나, at: 바를 마지막으로 확인한 화면을 찍은 시각(monotonic),
    row: 보스바가 등록 자리보다 몇 px 아래에 있나(detect/boss_row — 디버프 캡처도 같은 값만큼 옮겨 찍는다)."""

    present: bool | None = None
    confirmed: bool = False
    at: float | None = None
    row: int = 0


def _variant(template: np.ndarray, target_h: int) -> np.ndarray:
    h, w = template.shape[:2]
    tw = max(4, round(w * target_h / h))
    return cv2.resize(template, (tw, target_h), interpolation=cv2.INTER_AREA)


class DebuffEngine:
    def __init__(
        self,
        templates: dict[str, np.ndarray],
        order: list[str],
        *,
        detect_threshold: float = DEBUFF_DETECT_THRESHOLD,
        release_threshold: float = DEBUFF_RELEASE_THRESHOLD,
        reappear_sec: float = 0.4,
        bar_gating: bool | None = None,
        gate_mode: str = GATE_OFF,
        reference_templates: dict[str, np.ndarray] | None = None,
    ) -> None:
        self._templates = templates
        self._order = list(order)
        self._detect_thr = detect_threshold
        self._release_thr = release_threshold
        self._reappear = reappear_sec
        # 디버프 탐지 방식(1차/2차/3차). 기본 off(1차)=항상 탐지. bar_gating(구버전 불리언)은
        # 하위호환: True→band(2차), False→off(1차). gate_mode가 우선이지만 bar_gating이
        # 명시되면 그걸 따른다(기존 호출부 유지).
        if bar_gating is not None:
            gate_mode = GATE_BAND if bar_gating else GATE_OFF
        self._gate_mode = gate_mode if gate_mode in _GATE_MODES else GATE_OFF
        # 템플릿만 실제 화면 아이콘 크기로 미리 맞춘다.
        self._variants = {
            bid: [_variant(t, _MATCH_ICON_PX)] for bid, t in templates.items()
        }
        self._gray_variants = {
            bid: [cv2.cvtColor(t, cv2.COLOR_BGR2GRAY) for t in variants]
            for bid, variants in self._variants.items()
        }
        # 보조 이미지는 후보 패치 비교에만 사용하며 검색/표시/상태 사전에 넣지 않는다.
        self._identity_variants = dict(self._variants)
        for bid in templates:
            peer = _IDENTITY_PEERS.get(bid)
            if peer not in self._identity_variants and peer in (reference_templates or {}):
                self._identity_variants[peer] = [_variant(reference_templates[peer], _MATCH_ICON_PX)]
        # shown=True면 '안 걸림' → 오버레이 표시. 초기엔 전부 표시(보스 전 상태).
        self._shown = {bid: True for bid in templates}
        self._matched = {bid: False for bid in templates}  # 이력 임계용 직전 판정
        # 검출 디바운스: 검출이 처음 True가 된 시각(이만큼 연속돼야 '걸림' 확정).
        self._detect_since: dict[str, float | None] = {bid: None for bid in templates}
        self._pos: dict[str, tuple[int, int, int, int] | None] = {}
        self._absent_since: dict[str, float | None] = {bid: None for bid in templates}
        # 보스 HP바 앵커: 영역에서 바를 한 번이라도 본 뒤부터 게이팅(버프 앵커와 동일).
        # 한 번도 못 봤으면(= 바를 안 넣은 기존 영역) 게이팅 안 함 → 기존처럼 항상 탐지.
        self._bar_seen = False
        self._bar_gone_since: float | None = None  # 바 사라진 시각(유예 판정용)
        self._bar_last = False  # 직전 틱 바 인식 여부(탭 상태 표시용)
        # 방식과 무관하게 '디버프 영역에서 띠를 한 번이라도 봤는지'(사라짐 경고 가능 안내용).
        # 보스가 잠깐 없어도 True로 유지 — 영역이 맞는지 안내가 깜빡이지 않게.
        self._bar_ever_seen = False
        # 3차(percent) 판독 캐시: 마지막 판독 시각(None=아직)·결과(throttle용) + 당첨 오프셋.
        self._percent_last_t: float | None = None
        self._percent_present = False
        self._percent_offset: int | None = None  # 직전 당첨 정렬 오프셋(빠른 재판독 힌트)
        self._auto_roi_seen = self._auto_hp_seen = False
        self._gate_diagnostics: dict = {}
        # 사라짐 경고 상태(디버프가 보스에서 떨어짐)
        self._warn_gone_ids: set[str] = set()  # '사라짐 경고' 켠 디버프
        self._applied_prev = {bid: False for bid in templates}  # 직전 틱 '걸림' 여부
        self._fell_since: dict[str, float] = {}  # 떨어지기 시작한 시각(확정 대기)
        self._warn_until: dict[str, float] = {}  # 확정 → 경고 노출 종료 시각
        self._mode = MODE_MISSING
        # 시간 판독 기록(한눈에 보기의 걸린 것): id → [마지막 숫자(초 후보), 마지막으로 줄어든 시각, 카운트다운 확인, 마지막 판독 시각,
        #   초 카운트다운 중 한 번 읽힌 'NM'(확인 대기)]
        self._time_state: dict[str, list] = {}
        # 초 → 분으로 바뀌려는 수상한 판독(제작자 진단) — (id, 읽은 글자) 를 틱마다 모아 on_time_suspect(id, 글자, 영역, 아이콘 자리)로 넘긴다
        self.on_time_suspect = None
        self._suspects: list[tuple[str, str]] = []
        # 쿨다운 알림용: 마지막 걸림 뒤 '보이는 화면에서' 못 본 시간, 새로 걸린 순간(첫 검출 시각)
        self._missing_visible: dict[str, float] = {}
        self._onsets: dict[str, float] = {}
        self._onset_prev_tick: float | None = None
        self._onset_row_was_visible = True
        # 디버프 줄이 화면에 보이는지. False면 빈틈을 세지 않음, None = 모름(보스바 영역 없음 등) → 보이는 것으로 봄(예전 동작).
        # presence_fn(보스 탭의 존재 신호, main_window가 연결)이 있으면 틱마다 거기서 채운다 — 채우는 곳은 여기 하나.
        self.row_visible: bool | None = None
        self.presence_fn: Callable[[], PresenceSignal] | None = None
        # 게임 인터페이스 배율(detect/bar_scale, main_window가 연결) — 1이 아니면 찍은 조각을 100%로 줄여 그대로 판독한다
        self.scale_fn: Callable[[], float] | None = None
        self._row = 0  # 지난 틱의 보스바 줄 — 바뀌면 그 사이 못 본 시간을 세지 않는다
        self._warn_prev_tick: float | None = None
        self._warn_bar_gone: float | None = None  # 띠가 안 보이기 시작한 시각(보스 영역 없는 사람의 확정 대기 비우기)

    @property
    def display_mode(self) -> str:
        return self._mode

    def set_display_mode(self, mode: str) -> None:
        """표시 방식 전환 — 걸림 판정·상태는 그대로, 무엇을 보이느냐만 바뀐다. 옛 'applied'는 한눈에 보기(all)."""
        mode = MODE_ALL if mode == "applied" else mode
        self._mode = mode if mode in DISPLAY_MODES else MODE_MISSING
        self._time_state.clear()

    def _time_label(self, bid: str, game: str | None, now: float) -> tuple[str | None, bool]:
        """게임 시간 글자 → (표시 글자|None, 빨강). 'NM'은 바로 'Nm'. M 없는 숫자는 줄어드는 것을 본 뒤에만 'Ns'(빨강)."""
        st = self._time_state.get(bid)
        if game is None:
            if st is not None and now - st[3] > _TIME_FORGET_SEC:
                self._time_state.pop(bid, None)
            return None, False
        if game.endswith("M"):
            if st is not None and st[2] and st[4] != game:
                # 초 카운트다운 중에 'NM' 한 번 — 바로 바꾸지 않고 같은 글자가 한 번 더 읽힐 때만(실게임 '10s 9s 9m 8s', QA f5ba724)
                st[4], st[3] = game, now
                self._suspects.append((bid, game))
                return f"{st[0]}s", True
            self._time_state.pop(bid, None)
            shown = display_text(game)
            return shown[0], shown[1]
        value = int(game)
        if st is None:
            self._time_state[bid] = [value, now, False, now, None]
            return None, False
        last, changed_at, counting, _seen, _pending = st
        if value < last and last - value <= _COUNT_DROP_MAX:
            counting, changed_at = True, now
        elif value > last:
            counting, changed_at = False, now  # 다시 걸림(시간 늘어남) — 다시 확인
        elif now - changed_at > _COUNT_STALE_SEC:
            counting = False  # 오래 그대로 = 초가 아님
        self._time_state[bid] = [value, changed_at, counting, now, None]
        if not counting:
            return None, False
        shown = display_text(game)
        return shown[0], shown[1]

    def _all_entries(self, region: np.ndarray, now: float) -> list[OverlayEntry]:
        """한눈에 보기(명세 5절): 목록 순서 그대로 모든 추적 디버프 — 자리는 걸림·빠짐에도 그대로.
        떨어짐 경고 중이면 경고(빨간 테두리 + X), 걸린 것 = 원래 색 + 아이콘 아래 게임 시간, 안 걸린 것 = 흐린 회색.
        초 카운트다운 중 'NM' 의심 판독은 on_time_suspect로 넘긴다(제작자 진단 자동 저장 — 예전 '걸린 것 + 시간'과 같이)."""
        applied = {bid for bid in self._order if not self._shown.get(bid, True) or bid in self._fell_since}
        times = read_times(region, {bid: self._pos.get(bid) for bid in applied}) if applied else {}
        self._suspects.clear()
        entries = []
        for bid in self._order:
            if bid in self._warn_until:
                entries.append(OverlayEntry(bid, None, False, gone=True))
            elif bid in applied:
                text, warn = self._time_label(bid, times.get(bid), now)
                entries.append(OverlayEntry(bid, None, False, time_text=text, time_warn=warn))
            else:
                entries.append(OverlayEntry(bid, None, False, dim=True))
        for bid in [b for b in self._time_state if b not in times]:
            if now - self._time_state[bid][3] > _TIME_FORGET_SEC:
                del self._time_state[bid]
        if self._suspects and self.on_time_suspect is not None:
            for bid, game in self._suspects:
                try:
                    self.on_time_suspect(bid, game, region, self._pos.get(bid))
                except Exception:  # noqa: BLE001 — 진단 저장 실패가 추적을 막지 않게
                    pass
        return entries

    @property
    def bar_seen(self) -> bool:
        """영역에서 보스 체력바를 한 번이라도 인식했는지(사라짐 경고 가능 영역인지)."""
        return self._bar_seen

    @property
    def bar_present(self) -> bool:
        """직전 틱에 보스 체력바가 보였는지(현재 보스 존재 추정)."""
        return self._bar_last

    @property
    def bar_ever_seen(self) -> bool:
        """디버프 영역에서 띠를 한 번이라도 봤는지(사라짐 경고 가능 안내용, 방식 무관)."""
        return self._bar_ever_seen

    def set_warn_gone_ids(self, ids: set[str]) -> None:
        """'사라짐 경고' 켠 디버프 집합 갱신."""
        self._warn_gone_ids = set(ids)

    @property
    def wants_presence(self) -> bool:
        """보스 존재 신호가 필요한가 — 추적 중인 디버프 하나라도 '사라짐 경고'가 켜져 있음."""
        return any(bid in self._templates for bid in self._warn_gone_ids)

    def _warn_visible(self, bar: bool, foreground: bool, now: float) -> tuple[bool, PresenceSignal]:
        """(이번 틱에 사라짐을 따져도 되나, 존재 신호). 안 되는 동안의 확정 대기·경고 정리도 여기서."""
        signal = self.presence_fn() if self.presence_fn is not None else PresenceSignal()
        if self.presence_fn is not None:
            self.row_visible = signal.present
        prev, self._warn_prev_tick = self._warn_prev_tick, now
        if signal.row != self._row:
            # 보스바가 한두 줄 옮겨 갔다 — 따라가기 전까지 디버프 줄을 못 본 것이지 빠진 게 아니다: 사라짐 대기를 지금부터, 빈틈은 그만큼 뺀다
            self._row = signal.row
            self._fell_since = {bid: now for bid in self._fell_since}
            self._forgive_missing()
        if signal.present is None:  # 보스 영역 없음 → 띠 모양으로
            if bar:
                self._warn_bar_gone = None
            elif self._warn_bar_gone is None:
                self._warn_bar_gone = now
            elif now - self._warn_bar_gone > _GONE_NO_BAR_SEC:
                self._fell_since.clear()
            return bar and foreground, signal
        if not signal.present:
            self._fell_since.clear()
            self._warn_until.clear()
            self._applied_prev = {bid: False for bid in self._templates}
        elif not signal.confirmed and prev is not None:
            # 유예 중(방금 판독은 바가 아님): 시간을 세지 않는다 — 곧 꺼지면 취소, 판독이 잠깐 놓친 것이면 이어서 셈
            self._fell_since = {bid: since + (now - prev) for bid, since in self._fell_since.items()}
        return bar and foreground and signal.present, signal

    def set_bar_gating(self, on: bool) -> None:
        """하위호환: 2차(band) 게이팅 켜기/끄기(= set_gate_mode(band|off))."""
        self.set_gate_mode(GATE_BAND if on else GATE_OFF)

    def set_gate_mode(self, mode: str) -> None:
        """탐지 방식 전환(off=1차 / band=2차 / percent=3차). 전환 시 바 이력 초기화."""
        if mode not in _GATE_MODES or mode == self._gate_mode:
            return
        self._gate_mode = mode
        self._bar_seen = False
        self._bar_gone_since = None
        self._percent_last_t = None  # 다음 틱에 즉시 재판독
        self._percent_present = False
        self._percent_offset = None
        self._auto_roi_seen = self._auto_hp_seen = False
        self._gate_diagnostics = {}

    @property
    def gate_diagnostics(self) -> dict:
        return dict(self._gate_diagnostics)

    @property
    def bar_capture_interval(self) -> float:
        return _PERCENT_READ_INTERVAL if self._gate_mode == GATE_AUTO else 0

    def _auto_absent(self, region, bar, bar_region, now, icons_present):
        # 존재를 확인한 소스만 부재 근거로 사용하고, 충돌/불명은 아이콘 감시로 되돌린다.
        roi = "present" if bar else "unknown"
        if bar:
            self._auto_roi_seen = True
        elif self._auto_roi_seen and self._is_background(region):
            roi = "absent"
        hp = "unknown"
        hp_reason = "capture_missing"
        if bar_region is not None and bar_region.size:
            if self._is_background(bar_region):
                hp_reason = "background_unvalidated"
                if self._auto_hp_seen:
                    hp = "absent"
                    hp_reason = "background"
            elif bar:
                hp_reason = "roi_sufficient"
            else:
                hp_reason = "unreadable"
                try:
                    if self._percent_last_t is None or now - self._percent_last_t >= _PERCENT_READ_INTERVAL:
                        value, offset = read_percent_cached(bar_region, hint=self._percent_offset)
                        self._percent_present = value is not None and 0 <= value <= 100
                        self._percent_last_t = now
                        if offset is not None:
                            self._percent_offset = offset
                    if self._percent_present:
                        hp = "present"
                        hp_reason = "percent"
                        self._auto_hp_seen = True
                except Exception:
                    hp_reason = "read_error"
                    self._percent_present = False
                    self._percent_last_t = now
        present = icons_present or roi == "present" or hp == "present"
        evidence = ([roi] if self._auto_roi_seen else []) + ([hp] if self._auto_hp_seen else [])
        absent = not present and bool(evidence) and all(item == "absent" for item in evidence)
        if roi == "present" or hp == "present":
            self._bar_seen = True
        if not absent:
            self._bar_gone_since = None
        elif self._bar_gone_since is None:
            self._bar_gone_since = now
        reset = absent and now - self._bar_gone_since >= _BAR_GRACE_SEC
        reason = ("boss_absent" if reset else "absence_pending" if absent else
                  "conflicting_evidence" if present and "absent" in (roi, hp) else
                  "boss_present" if roi == "present" or hp == "present" else
                  "icon_monitoring")
        diagnostics = {"mode": GATE_AUTO, "roi": roi, "hp": hp,
                       "hp_reason": hp_reason, "icons_present": icons_present, "reason": reason}
        if diagnostics != self._gate_diagnostics:
            self._gate_diagnostics = diagnostics
            _log.debug("디버프 자동 판단: %s", diagnostics)
        return reset

    @property
    def gate_mode(self) -> str:
        return self._gate_mode

    def set_order(self, order: list[str]) -> None:
        self._order = list(order)

    def can_track(self, order: list[str]) -> bool:
        return all(bid in self._templates for bid in order)

    def tracks(self, bid: str) -> bool:
        return bid in self._templates

    def onset(self, bid: str) -> float | None:
        """가장 최근에 '새로 걸린' 순간(monotonic, 첫 검출 시각). 한 번도 없으면 None."""
        return self._onsets.get(bid)

    def _note_presence(self, bid: str, now: float) -> None:
        if _onset.present(self._missing_visible, bid):
            since = self._detect_since.get(bid)
            self._onsets[bid] = now if since is None else since

    def _forgive_missing(self) -> None:
        """방금 몇 초는 디버프 줄을 못 본 시간이었다 — 빈틈에서 뺀다."""
        for bid, missing in self._missing_visible.items():
            self._missing_visible[bid] = max(0.0, missing - ONSET_HIDE_GRACE_SEC)

    def _onset_dt(self, now: float) -> float:
        prev, self._onset_prev_tick = self._onset_prev_tick, now
        return 0.0 if prev is None else min(max(now - prev, 0.0), ONSET_TICK_MAX_SEC)

    @staticmethod
    def reference_ids(order: list[str]) -> set[str]:
        return {_IDENTITY_PEERS[bid] for bid in order if bid in _IDENTITY_PEERS} - set(order)

    @staticmethod
    def _scale(region: np.ndarray) -> np.ndarray:
        """기존 진단 호출부용: 원본 픽셀을 그대로 반환한다."""
        return region

    def best_scores(self, region: np.ndarray) -> dict[str, float]:
        """각 디버프의 원시 최고 컬러 점수. 식별 경쟁/이력 임계 적용 전 진단값."""
        small = self._scale(region)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY) if small.size else None
        out: dict[str, float] = {}
        for bid in self._variants:
            out[bid] = self._best(small, bid, gray)
        return out

    def _best(self, small: np.ndarray, bid: str, gray: np.ndarray | None = None) -> float:
        return self._candidate_best(small, bid, gray, identify=False)

    def _candidate_best(self, small: np.ndarray, bid: str, gray: np.ndarray | None,
                        *, identify: bool) -> float:
        best = -1.0
        if small.size == 0:
            return best
        best_pos = None
        if gray is None:
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        for variant, gray_variant in zip(self._variants.get(bid, ()), self._gray_variants.get(bid, ())):
            if (
                variant.shape[0] <= small.shape[0]
                and variant.shape[1] <= small.shape[1]
            ):
                # 위치 후보만 단일 채널로 찾고 최종 점수는 원본 컬러로 검증한다.
                # 컬러 검증 횟수는 영역 크기와 무관하게 제한한다.
                scores = cv2.matchTemplate(gray, gray_variant, cv2.TM_CCOEFF_NORMED)
                h, w = variant.shape[:2]
                for _ in range(_CANDIDATES):
                    _, peak, _, (x, y) = cv2.minMaxLoc(scores)
                    if peak < 0:
                        break
                    patch = small[y:y + h, x:x + w]
                    score = match_icon(patch, variant).score
                    peers = self._identity_variants.get(_IDENTITY_PEERS.get(bid), ()) if identify else ()
                    # 전체 화면의 최고점끼리 경쟁시키면 서로 다른 슬롯의 동시 적용을 놓친다.
                    ambiguous = any(peer.shape == patch.shape
                                    and match_icon(patch, peer).score >= score - 1e-6
                                    for peer in peers)
                    if not ambiguous and score > best:
                        best, best_pos = score, (x, y, w, h)
                    scores[max(0, y - h // 2):y + h // 2 + 1,
                           max(0, x - w // 2):x + w // 2 + 1] = -1
        self._pos[bid] = best_pos  # 가장 잘 맞은 자리(영역 좌표) — 한눈에 보기에서 아이콘 아래 시간 칸을 읽는다
        return best

    def detect_threshold_for(self, bid: str) -> float:
        """아이콘별 감지 임계(모모·방해 카드 등 저정보 아이콘은 더 높게)."""
        return _PER_ICON_DETECT.get(bid, self._detect_thr)

    def release_threshold_for(self, bid: str) -> float:
        return _PER_ICON_RELEASE.get(bid, self._release_thr)

    def _detect(self, small: np.ndarray, bid: str, gray: np.ndarray | None = None) -> bool:
        """이력 임계: 시작은 detect_thr 이상, 해제는 release_thr 미만. 그 사이는 유지.
        모모·방해 카드처럼 이펙트에 잘 붙는 저정보 아이콘은 아이콘별로 더 높은 임계를 쓴다."""
        peer = _IDENTITY_PEERS.get(bid)
        score = (self._candidate_best(small, bid, gray, identify=True)
                 if peer in self._identity_variants else self._best(small, bid, gray))
        detect_thr = _PER_ICON_DETECT.get(bid, self._detect_thr)
        release_thr = _PER_ICON_RELEASE.get(bid, self._release_thr)
        if score >= detect_thr:
            matched = True
        elif score < release_thr:
            matched = False
        else:
            matched = self._matched.get(bid, False)  # 경계 구간 → 직전 판정 유지
        self._matched[bid] = matched
        return matched

    def _confirm_detect(self, bid: str, raw: bool, now: float) -> bool:
        """검출 디바운스: raw(이력 임계 통과)가 _DETECT_CONFIRM_SEC 연속일 때만 True.

        한 프레임짜리 거짓 매칭(지나가는 이펙트)은 확정되지 않아 '걸림' 래치를 막는다.
        raw가 False가 되면 즉시 리셋 → 해제(떨어짐)는 지연 없이 바로 반영된다.
        """
        if raw:
            if self._detect_since.get(bid) is None:
                self._detect_since[bid] = now
            return now - self._detect_since[bid] >= _DETECT_CONFIRM_SEC
        self._detect_since[bid] = None
        return False

    @staticmethod
    def _band_rows(ok: np.ndarray, need: int) -> int:
        """각 행의 최장 True 가로 연속이 need 이상인 행 수. (numpy 벡터화 — 폭만큼만 루프,
        각 단계는 행 전체 벡터 연산. 픽셀 단위 Python 이중루프를 대체해 성능 목표를 지킨다.)"""
        if ok.size == 0:
            return 0
        cur = np.zeros(ok.shape[0], dtype=np.int32)
        longest = np.zeros(ok.shape[0], dtype=np.int32)
        for col in ok.T:  # 열(폭) 단위 — 각 연산은 행 전체에 벡터 적용
            cur = np.where(col, cur + 1, 0)
            longest = np.maximum(longest, cur)
        return int((longest >= need).sum())

    @staticmethod
    def _bar_present(region: np.ndarray) -> bool:
        """영역 안에 보스 HP바(길게 매끈하고 '색이 있는' 가로 띠)가 보이는가.

        바 채움은 **채도 높은 색(보라·파랑·초록·노랑·빨강…) + 가로로 매끈**하다. 각
        행에서 '매끈(인접차<gap)하며 채도도 높은' 픽셀의 최장 연속 길이를 재, 영역 폭의
        _BAR_RUN_RATIO 이상인 행이 _BAR_MIN_ROWS개 이상이면 바로 본다.
        - 매끈하지만 **채도 낮은 돌바닥**은 제외(매끈만으로는 바닥을 오인했던 버그 수정).
        - 채도 높지만 **매끈하지 않은 풀밭·채팅·아이콘**도 제외.
        """
        if region is None or region.shape[0] < 3 or region.shape[1] < 20:
            return False
        g = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY).astype(np.int16)
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        sat, val = hsv[:, :, 1], hsv[:, :, 2]
        smooth = np.abs(np.diff(g, axis=1)) < _BAR_SMOOTH_GAP  # (h, w-1)
        # 바 채움 = 유채색(sat) + 밝음(val). 어두운 녹색 풀밭(채도 높고 균일하나 어두움)을
        # 바로 오인하던 것을 밝기 조건으로 배제한다.
        colored = (sat[:, :-1] > _BAR_SAT_MIN) & (val[:, :-1] > _BAR_VAL_MIN)
        need = int(region.shape[1] * _BAR_RUN_RATIO)
        return DebuffEngine._band_rows(smooth & colored, need) >= _BAR_MIN_ROWS

    @staticmethod
    def _is_background(region: np.ndarray) -> bool:
        """영역이 '확실한 바닥/배경'(보스 바가 통째로 사라진 상태)인가.

        _bar_present(밝은 유채색 띠)가 False여도 **보스가 사라진 것은 아니다**: 빈사
        직전 보스 바는 '평평한 검은 띠'로 바뀌어 밝기/채도 조건에서 탈락한다. 그런데
        검은 바도 **가로로 매끈한 띠**다 — 실게임 바닥·마을 텍스처는 '밝기 무관' 매끈
        가로런이 한 줄도 없다(실측: 바닥/마을 0줄 vs 보스 바 30줄+). 그래서 **색·밝기를
        전혀 보지 않고** 매끈한 가로 띠(_BAR_MIN_ROWS줄 이상)가 있으면 바닥이 아니다.

        왜 이렇게 보수적으로 가는가: 빈사(검은 바)를 '보스 없음'으로 오판해 걸린 디버프를
        '미적용'으로 리셋하면, 끝내야 할 보스에게 디버프를 재갱신하러 다가가다 죽을 수
        있다. 그래서 **확실히 바닥일 때만** 리셋하고, 애매하면(검은 바·전환·이펙트) 직전
        상태를 유지하며 매칭을 계속한다(디버프 아이콘은 빈사여도 그대로 보인다).
        """
        if region is None or region.shape[0] < 3 or region.shape[1] < 20:
            return False
        g = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY).astype(np.int16)
        smooth = np.abs(np.diff(g, axis=1)) < _BAR_SMOOTH_GAP  # (h, w-1), 색·밝기 무관
        need = int(region.shape[1] * _BAR_RUN_RATIO)
        # 매끈한 가로 띠가 _BAR_MIN_ROWS줄 미만이면 바닥(보스 바 없음).
        return DebuffEngine._band_rows(smooth, need) < _BAR_MIN_ROWS

    def _gate_absent(
        self,
        region: np.ndarray,
        bar: bool,
        bar_region: np.ndarray | None,
        now: float,
        icons_present: bool = False,
    ) -> bool:
        """현재 방식(1/2/3차)에 따라 '보스 없음 확정'인지 판정.

        - 1차(off): 게이팅 안 함 → 항상 False(= 항상 탐지).
        - 2차(band): 디버프 영역의 '평평한 띠'로 판정. 밝은 바 있으면 보스, 확실한 바닥이면
          유예 후 없음, 애매(검은 바 등)면 유지(리셋 금지). (빈사 보호)
        - 3차(percent): 정렬된 바 영역에서 read_percent가 숫자를 읽으면 보스, 못 읽으면
          유예 후 없음. 바 영역이 없으면(미지정) 게이팅 안 함(= off처럼 안전).
        공통: 바를 한 번도 본 적 없으면(bar_seen=False) 리셋하지 않는다(하위호환/초기 상태).
        """
        mode = self._gate_mode
        if mode == GATE_AUTO:
            return self._auto_absent(region, bar, bar_region, now, icons_present)
        if mode == GATE_OFF:
            return False

        if mode == GATE_BAND:
            present = bar
            confident_absent = (not bar) and self._is_background(region)
        elif mode == GATE_PERCENT:
            if bar_region is None:
                return False  # 바 영역 미지정 → 게이팅 보류(안전)
            # 보완1: '확실한 바닥'이면 숫자 판독(수십 ms)을 건너뛴다. 보스가 없는 시간이
            # 대부분이라 이 한 줄이 평균 비용을 가장 크게 줄인다. 바닥이면 어차피 숫자가
            # 안 읽혀 None이므로 판정 결과는 동일(비용만 큼).
            if self._is_background(bar_region):
                present = False
                confident_absent = True  # 확실한 바닥 → 보스 없음(유예 후 리셋)
            else:
                # 바닥 아님(띠 있음=바 존재). 판독해 보스/빈사를 구분한다.
                # 성능: _PERCENT_READ_INTERVAL마다만 재판독 + 직전 당첨 오프셋 힌트로 가속.
                if (
                    self._percent_last_t is None
                    or now - self._percent_last_t >= _PERCENT_READ_INTERVAL
                ):
                    val, off = read_percent_cached(
                        bar_region, hint=self._percent_offset
                    )
                    self._percent_present = val is not None
                    if off is not None:
                        self._percent_offset = off  # 당첨 오프셋 기억(다음 판독 가속)
                    self._percent_last_t = now
                present = self._percent_present
                # 빈사 보호: 바닥이 아닌데 퍼센트를 못 읽으면(검은 바·이펙트·가림) '애매'로
                # 보고 유지(걸린 디버프를 재갱신하다 죽는 사고 방지 — 2차와 같은 철학).
                confident_absent = False
        else:
            return False

        if present:
            self._bar_seen = True
            self._bar_gone_since = None
            return False
        if not self._bar_seen:
            return False  # 바를 본 적 없음 → 아직 게이팅 안 함
        if not confident_absent:
            # 애매(검은 바·전환·이펙트) → 리셋 금지, 유예 재시작, 매칭 유지.
            self._bar_gone_since = None
            return False
        if self._bar_gone_since is None:
            self._bar_gone_since = now
        return now - self._bar_gone_since >= _BAR_GRACE_SEC

    def tick(
        self,
        region: np.ndarray,
        now: float,
        foreground: bool = True,
        bar_region: np.ndarray | None = None,
    ) -> TickResult:
        # foreground: 사라짐 경고(소리)는 게임이 포그라운드일 때만 낸다. 디버프 탐지·표시는
        # 계속하되, '떨어짐' 판정·알림은 포커스+화면 확정 시로 제한한다(안 볼 때의 거짓
        # 사라짐 방지). 비포커스 중엔 대기/노출 상태를 비워, 복귀 시 다시 깨끗이 판정한다.
        # bar_region: 3차(percent)용 '정렬된 보스 바 영역'(없으면 3차는 게이팅 안 함).
        scale = 1.0 if self.scale_fn is None else self.scale_fn()
        if scale != 1.0:
            region = bar_scale.resize(region, scale, cv2.INTER_CUBIC)
            bar_region = bar_scale.resize(bar_region, scale)
        if not foreground:
            self._fell_since.clear()
            self._warn_until.clear()
            self._applied_prev = {bid: False for bid in self._templates}
        # 사라짐 경고용 바 인식(디버프 영역 내 '평평한 띠')은 방식과 무관하게 계속 쓴다.
        bar = self._bar_present(region)
        self._bar_last = bar
        warn_ok, signal = self._warn_visible(bar, foreground, now)
        if bar:
            self._bar_ever_seen = True  # 사라짐 경고 안내용(방식 무관, 한 번 보면 유지)
        small = self._scale(region)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY) if small.size else None
        # 자동 판단의 충돌 확인도 같은 검색 결과를 재사용한다.
        raw_matches = ({bid: self._detect(small, bid, gray) for bid in self._templates}
                       if self._gate_mode == GATE_AUTO else None)
        boss_absent = self._gate_absent(region, bar, bar_region, now,
                                        any(raw_matches.values()) if raw_matches is not None else False)
        onset_dt = self._onset_dt(now)
        row_visible = not boss_absent and self.row_visible is not False
        if self._onset_row_was_visible and not row_visible:
            # 보이다가 안 보이게 바뀐 순간 한 번만: 신호 지연만큼은 UI가 사라지는 중이었던 것으로 보고 뺀다.
            self._forgive_missing()
        self._onset_row_was_visible = row_visible

        if boss_absent:
            # 보스 없음 확정 → 매칭 중단, 전부 미적용으로 리셋(래치 해제), 경고 대기 비움.
            self._applied_prev = {bid: False for bid in self._templates}
            self._fell_since.clear()
            self._warn_until.clear()
            for bid in self._templates:
                self._shown[bid] = True
                self._matched[bid] = False
                self._detect_since[bid] = None
                self._absent_since[bid] = None
            entries = [
                OverlayEntry(bid, None, False, gone=False)
                for bid in self._order
                if self._shown.get(bid, False)
            ] if self._mode == MODE_MISSING else [
                OverlayEntry(bid, None, False, dim=True) for bid in self._order  # 한눈에 보기: 보스 없음 = 모두 안 걸림(회색)
            ]
            self._time_state.clear()
            return TickResult(entries=entries, alerts=[], frame_valid=True)

        for bid in self._templates:
            # 이력 임계 통과(raw) → 디바운스로 확정(detected). 단발 스파이크는 확정 안 됨.
            raw = raw_matches[bid] if raw_matches is not None else self._detect(small, bid, gray)
            detected = self._confirm_detect(bid, raw, now)
            if detected:
                self._note_presence(bid, now)
            elif row_visible and not raw:  # 확정 대기(디바운스) 중인 매칭은 '없음'이 아님 — 켜질 때 떠 있던 것을 새로 걸림으로 세지 않게
                _onset.absent(self._missing_visible, bid, onset_dt)
            # 재매칭 대기는 연속 미감지가 아니다. 이미 숨긴 항목의 재표시 대기를 취소한다.
            if detected or (raw and not self._shown[bid]):
                self._shown[bid] = False  # 걸림 → 즉시 숨김
                self._absent_since[bid] = None
            elif not self._shown[bid]:
                # 미감지 + 현재 숨김 상태: reappear_sec 연속되면 다시 표시
                if self._absent_since[bid] is None:
                    self._absent_since[bid] = now
                elif now - self._absent_since[bid] >= self._reappear:
                    self._shown[bid] = True
                    self._absent_since[bid] = None
            # 이미 표시 중(shown)이면 그대로 유지

            # --- 사라짐 경고(바가 보이고 + 포그라운드일 때만) ---
            if warn_ok and bid in self._warn_gone_ids:
                if detected:  # 다시 걸림 → 확정 대기·경고 취소
                    self._fell_since.pop(bid, None)
                    self._warn_until.pop(bid, None)
                elif (
                    self._applied_prev.get(bid)  # 직전엔 걸려 있었는데 이번에 떨어짐
                    and bid not in self._fell_since
                    and bid not in self._warn_until
                ):
                    self._fell_since[bid] = now  # 확정 대기 시작
            # 다음 틱 비교용 '걸림' 기록. 바 안 보이거나 비포커스면 비교 의미 없어 False.
            self._applied_prev[bid] = detected if warn_ok else False

        # 확정: 바 보이고 포그라운드일 때 _GONE_CONFIRM_SEC 연속 미검출 → '떨어짐' 확정.
        alerts: list[str] = []
        if warn_ok:
            for bid, since in list(self._fell_since.items()):
                if self._detect_since.get(bid) is not None:
                    continue  # 지금 다시 보임(감지 확정 전) → 떨어진 게 아님
                if signal.present is not None and (
                        signal.at is None or signal.at < since + _GONE_CONFIRM_SEC - _GONE_FRESH_SEC):
                    continue  # 바를 확인한 화면이 오래됨 → 새 판독을 기다림
                if now - since >= _GONE_CONFIRM_SEC:
                    self._warn_until[bid] = now + _GONE_SHOW_SEC
                    del self._fell_since[bid]
                    alerts.append(bid)
        # 노출 시간 지난 경고 정리
        self._warn_until = {b: t for b, t in self._warn_until.items() if now < t}

        if self._mode == MODE_ALL:
            return TickResult(entries=self._all_entries(region, now), alerts=alerts, frame_valid=True)
        entries = []
        for bid in self._order:
            gone = bid in self._warn_until  # 사라짐 경고 노출 중
            if self._shown.get(bid, False) or gone:
                entries.append(OverlayEntry(bid, None, False, gone=gone))
        return TickResult(entries=entries, alerts=alerts, frame_valid=True)
