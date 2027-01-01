"""버프 탐지 파이프라인 결합 (기획서 4.1).

캡처한 버프 패널 영역 하나를 받아 매 틱:
  detect_buffs(아이콘 열) → 각 버프 행 시간 판독 → BuffStateMachine.observe
앵커가 보이면 '정상 프레임', 아니면 '판정 불가'(상태 동결). 결과로 오버레이에 그릴
항목 목록과 이번 틱에 울린 알림을 돌려준다. UI·캡처 방식과 무관(테스트 가능).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import logging

import cv2
import numpy as np

from ..catalog import hand_cut
from ..detect import detect_buffs, read_time, score_sets, set_names
from ..detect.binarize import binarize
from ..detect.buff_detector import Detection
from ..detect.favorites import FavoritesReader
from ..detect.icon_matcher import DEFAULT_THRESHOLD
from ..detect.list_scale import ICON, ScaleFinder, resize_templates, text_scales
from ..detect.slot_grid import LEARN, BuffColumn, IconSheet
from ..detect.time_render import RenderReader
from .buff_state import BuffStateMachine, Event, State

_log = logging.getLogger(__name__)

# 새로 나타남(쿨다운 알림 — 수호의 축복, 12-19): 디버프 엔진과 같은 공용 규칙(tracker/onset.py — 켜질 때 이미 떠 있던 건 새로 나타남 아님).
from . import onset as _onset  # noqa: E402
from .onset import ONSET_GAP_SEC, ONSET_TICK_MAX_SEC  # noqa: E402,F401
ONSET_CONFIRM_TICKS = 2  # 연속 이만큼 보여야 나타남 확정(디버프의 검출 디바운스 대신 — 한 프레임 오검출 무시)


def _fmt(value) -> str:
    return "없음" if value is None else f"{value:.1f}"


def _timelike_cluster(part: np.ndarray, scale: float = 1.0) -> bool:
    rows = np.flatnonzero(part.any(axis=1))
    if rows.size == 0 or not 7 * scale <= rows[-1] - rows[0] + 1 <= 14 * scale:
        return False
    cols = np.concatenate(([False], part.any(axis=0), [False])).astype(np.int8)
    edges = np.flatnonzero(np.diff(cols))
    widths = edges[1::2] - edges[::2]
    if widths.size < 3 or widths.max() > 12 * scale:
        return False
    return part[rows[0]:rows[-1] + 1].mean() <= 0.5


def looks_like_time_text(binary: np.ndarray, edge: int = 45, gap: int = 10, scale: float = 1.0) -> bool:
    """이진 시간 칸에 시간 글자 줄처럼 생긴 덩어리가 오른쪽 끝(edge px 안)에 있나(글꼴과 무관한 모양 판정)."""
    import cv2

    n, labels, stats, _ = cv2.connectedComponentsWithStats((binary > 0).astype(np.uint8), connectivity=8)
    keep = np.zeros(n, bool)
    keep[1:] = (stats[1:, cv2.CC_STAT_HEIGHT] <= 13 * scale) & (stats[1:, cv2.CC_STAT_WIDTH] <= 14 * scale)  # 글자보다 큰 밝은 덩어리 제외
    mask = keep[labels]
    ink = np.flatnonzero(mask.any(axis=0))
    if ink.size < 6:
        return False
    clusters, start, prev = [], ink[0], ink[0]
    for c in ink[1:]:
        if c - prev > gap * scale:
            clusters.append((start, prev))
            start = c
        prev = c
    clusters.append((start, prev))
    return any(end >= binary.shape[1] - edge * scale and _timelike_cluster(mask[:, a:end + 1], scale) for a, end in clusters)


@dataclass
class OverlayEntry:
    buff_id: str
    remaining: float | None  # 내부 시계 남은 초(판독값 없으면 None)
    alerting: bool  # 만료임박(과거: 점멸 / 현재 미사용)
    gone: bool = False  # 사라짐 경고(디버프: 보스에서 떨어짐) → 빨간 테두리+X
    time_text: str | None = None  # 이미 정한 시간 글자(디버프 '한눈에 보기'의 걸린 것: 게임 표시 '4M' → '4m', 초 → '43s')
    time_warn: bool = False  # time_text를 빨갛게(1분 미만)
    dim: bool = False  # 흐린 회색(흑백 + 반투명) — 디버프 '한눈에 보기'의 안 걸린 것


@dataclass
class TickResult:
    entries: list[OverlayEntry]  # 표시 순서대로, 활성/임박 버프만
    alerts: list[str]  # 이번 틱에 만료임박(1차) 알림이 발생한 buff_id
    frame_valid: bool  # 정상 프레임 여부(앵커 보임)
    alerts2: list[str] = field(default_factory=list)  # 2차(막차) 알림이 발생한 buff_id
    seen: bool | None = None  # 이번 틱에 기준 버프나 버프 아이콘이 하나라도 보였나(자동 찾기 v2 판독 상태용, 디버프는 None)
    anchor: bool | None = None  # 기준 버프가 보였나(기준 버프 없는 설정·디버프는 None) — 자동 찾기 v2 새 자리 확정용


class BuffEngine:
    def __init__(
        self,
        templates: dict[str, np.ndarray],
        order: list[str],
        *,
        anchor_id: str | None = None,
        show_duration: dict[str, bool] | None = None,
        alert_before: dict[str, int] | None = None,
        alert_before2: dict[str, int | None] | None = None,
        icon_column: tuple[int, int] = (0, 50),
        time_x0: int = 150,
        row_pad_top: int = 4,
        row_height: int = 24,
        appear_frames: int = 3,
        threshold: float = DEFAULT_THRESHOLD,
        favorites: bool = False,
        favorites_separator: int | None = None,
        grid: bool = True,
        reference_templates: dict[str, np.ndarray] | None = None,
        taken: dict[str, float] | None = None,
    ) -> None:
        """grid: 칸마다 등록 아이콘 전체와 비교하는 방식(docs/detect-grid-spec.md). False = 0.78까지의 방식(숨은 설정, 한 버전만 남김).
        reference_templates: 추적하지 않는 아이콘 — 칸의 1등을 가릴 때만 쓴다.
        taken: 직접 등록한 아이콘을 자를 때의 인터페이스 크기(catalog.taken_scales)."""
        self._templates = templates
        self._order = list(order)
        self._anchor = anchor_id
        self._show_duration = show_duration or {}
        self._icon_column = icon_column
        self._time_x0 = time_x0
        self._row_pad_top = row_pad_top
        self._row_height = row_height
        self._threshold = threshold
        # 게임 인터페이스 크기(12-28): 기본 100%(아이콘 16px). 이 크기로 아이콘이 안 보일 때만 다른 크기를 재고(ScaleFinder),
        # 바뀌면 _use_icon_size가 아이콘·줄·시간 자리와 시간 판독기를 그 크기로 맞춘다. 100%면 예전과 같은 길.
        self._base = (templates, tuple(icon_column), time_x0, row_pad_top, row_height, favorites_separator)
        self._grid, self._others, self._taken = grid, reference_templates or {}, taken or {}
        self._hand_cut = hand_cut({**self._others, **templates}) if grid else frozenset()
        self._scale_finder = ScaleFinder(templates, tuple(icon_column), self._hand_cut, self._taken)
        self.icon_size = ICON
        self._templates = self._scale_finder.templates(ICON)
        self._slots = self._slot_reader()
        self._render_times: RenderReader | None = None
        # 즐겨찾기 칸 읽기(기획서 3.1.1): 구분선 위 = 즐겨찾기(켜짐/꺼짐), 아래 = 기존 목록. 0.33.0부터 앱은 항상 켠다(전체 공개) —
        # 구분선이 없으면 전체를 목록으로 읽어 예전과 같다. favorites_separator: 지난 실행에서 저장한 구분선 y.
        self.favorites = FavoritesReader(templates, icon_column, favorites_separator,
                                         sheet=self._slots and self._slots.sheet,
                                         column=self._slots) if favorites else None
        # 선 확인 전 거짓 종료 알림 방지(0.33.0): 마지막 시간 판독이 실패한 버프는 알림을 보류(소비 안 함).
        self._read_ok: dict[str, bool] = {}

        self._was_foreground: bool | None = None
        self._anchor_away = 0  # 기준 버프가 연속으로 안 보인 틱
        self._anchor_seen = False  # 앵커를 한 번이라도 봤는지(게이팅 안전장치)
        # 시간 템플릿 세트 자동선택: 모니터·스케일링마다 글자 렌더링이 달라 세트가 여럿.
        # 워밍업 동안 세트별 신뢰도를 누적해, 리더가 충분히 앞서면 그 세트로 고정한다.
        self._time_set: str | None = None  # 고정된 세트(None=아직 워밍업)
        self._set_conf: dict[str, float] = {}
        self._locked_misses = 0  # 고정 세트로 연속 못 읽은 횟수(화면 크기가 중간에 바뀌면 다시 고르기)
        # 0.40.0: 시간 칸에 글자가 있는데 어느 세트로도 못 읽은 줄이 성공 없이 이어지면(예: 지원하지 않는 게임 글꼴) 안내
        self._unread_streak = 0
        self.time_unreadable = False
        if len(set_names()) <= 1:  # 세트가 하나뿐이면 바로 고정(기본)
            only = set_names()
            self._time_set = only[0] if only else None
        before = alert_before or {}
        before2 = alert_before2 or {}
        self._machines = {
            bid: BuffStateMachine(
                alert_before=before.get(bid, 30),
                alert_before2=before2.get(bid),
                appear_frames=appear_frames,
            )
            for bid in templates
        }
        # 시간 판독 throttle: 아이콘 존재는 매 틱 빠르게 보되, 시간(초단위)은 자주 안
        # 읽어도 내부 시계가 카운트다운·알림을 유지한다. 등장 직후 1회 + 이후 _TIME_READ_GAP
        # 마다 + '임박 근처'엔 매 틱(연장을 놓쳐 거짓 알림 나는 걸 막음).
        self._present_prev: set[str] = set()
        self._last_read_at: dict[str, float] = {}
        self._last_y: dict[str, int] = {}  # 마지막으로 아이콘을 본 행(미검출 시 시간-확정용)
        # 사라짐 경고 진단(0.47.1): 경고 켠 버프만 ABSENT 사유 로그·직전 상태 기억, 마지막 틱 정보(참조만 — 복사 없음)
        self.log_gone_ids: set[str] = set()
        self.gone_info: dict[str, dict] = {}
        self.last_diag: dict | None = None
        self._prev_region: np.ndarray | None = None
        # 쿨다운 알림용(디버프 엔진 onset과 같은 뜻): 마지막 나타남 뒤 '판정 가능한 화면에서' 못 본 시간, 새로 나타난 순간
        self._missing_visible: dict[str, float] = {}
        self._onsets: dict[str, float] = {}
        self._onset_streak: dict[str, tuple[int, float]] = {}  # 연속 검출 수, 첫 검출 시각
        self._onset_prev_tick: float | None = None

    @property
    def scale(self) -> float:
        """읽고 있는 게임 인터페이스 크기(1.0 = 100%)."""
        return self.icon_size / ICON

    @property
    def known_scale(self) -> float | None:
        """기본 아이콘으로 확인한 인터페이스 크기. 아직 확인한 적 없으면 None."""
        return self._scale_finder.known and self._scale_finder.known / ICON

    @property
    def size_unreadable(self) -> bool:
        """지원하는 크기를 모두 재 봐도 등록 아이콘이 하나도 없었나(상태 줄 안내용)."""
        return self._scale_finder.failed_sweeps >= 2

    def _slot_reader(self) -> BuffColumn | None:
        if not self._grid:
            return None
        raw = {**self._others, **self._base[0]}  # 직접 등록한 그림은 자른 그대로 준다
        sized = {**resize_templates(self._others, self.icon_size), **self._templates, **{k: raw[k] for k in self._hand_cut}}
        return BuffColumn(IconSheet({k: sized[k] for k in self._templates}, self.icon_size, {k: sized[k] for k in self._others},
                                    hand_cut=self._hand_cut, taken=self._taken), self._anchor)

    def _find_icons(self, region: np.ndarray, now: float) -> list[Detection]:
        """아이콘 열의 칸들 → 버프마다 가장 잘 맞는 줄 하나(같은 그림을 쓰는 다른 버프가 여러 줄 있을 수 있다)."""
        if self._slots is None:
            held = {bid: self._last_y[bid] for bid in self._present_prev if bid in self._last_y}
            return detect_buffs(region, self._templates, self._icon_column, self._threshold, held=held, inner=self.icon_size != ICON)
        x0, x1 = self._icon_column
        best: dict[str, Detection] = {}
        hits, adopted = self._slots.read(region[:, x0:x1], now, region[:, x0:]), self._slots.sheet.adopted
        changed = {bid for bid in adopted if bid in self._templates and self._templates[bid] is not adopted[bid]}
        if changed:  # 직접 등록한 그림을 칸에 맞춘 것 — 같은 그림을 보는 다른 판정(즐겨찾기·아이콘 그대로 있나)도 함께 바꾼다
            self._templates = {bid: adopted.get(bid, t) for bid, t in self._templates.items()}
            if self.favorites is not None:
                self.favorites.adopt(self._templates, changed)
        for hit in hits:
            for bid in hit.ids:
                if bid not in best or hit.whole > best[bid].score + 0.005:  # 거의 같으면 윗줄
                    best[bid] = Detection(bid, hit.whole, hit.y)
        return sorted(best.values(), key=lambda d: d.y)

    def _use_icon_size(self, size: int) -> None:
        """게임 인터페이스 크기가 다름 — 아이콘·줄 간격·시간 자리·글자 크기를 모두 그 크기로(버프 상태·시계는 그대로)."""
        _templates, _column, time_x0, pad, height, separator = self._base
        k = size / ICON
        _log.info("버프 목록 크기 %d%% → %d%% (아이콘 %dpx)", round(self.scale * 100), round(k * 100), size)
        self.icon_size = size
        self._templates = self._scale_finder.templates(size)
        self._icon_column = self._scale_finder.column(size)
        self._slots = self._slot_reader()
        self._time_x0, self._row_pad_top, self._row_height = round(time_x0 * k), round(pad * k), round(height * k)
        self._render_times = None if size == ICON else RenderReader(text_scales(size))
        if self.favorites is not None:
            self.favorites = FavoritesReader(self._templates, self._icon_column, separator, size, sheet=self._slots and self._slots.sheet,
                                             column=self._slots)
        self._present_prev, self._last_y, self._last_read_at = set(), {}, {}  # 예전 크기의 줄 자리
        self._unread_streak, self.time_unreadable = 0, False

    def tracks(self, bid: str) -> bool:
        return bid in self._templates

    def onset(self, bid: str) -> float | None:
        """가장 최근에 '새로 나타난' 순간(첫 검출 시각). 한 번도 없으면 None."""
        return self._onsets.get(bid)

    def _note_onset(self, bid: str, detected: bool, frame_valid: bool, dt: float, now: float,
                    anchor_sure: bool = True) -> None:
        """버프 쪽 차이: 보스 체력바 신호 대신 기준 버프(앵커) 판정 — 판정 불가 프레임(상태창 가림)은 빈틈으로 세지 않는다.
        anchor_sure: 앵커가 실제로 보임(또는 앵커 없음). 앵커를 아직 못 본 프레임은 frame_valid여도(예전 호환) '없음을 봄'으로
        치지 않는다 — 켜질 때 상태창이 가려져 있던 동안을 없음으로 보면 이미 떠 있던 것을 새로 나타남으로 셈(12-21)."""
        if detected:
            count, first = self._onset_streak.get(bid, (0, now))
            count += 1
            self._onset_streak[bid] = (count, first)
            if count >= ONSET_CONFIRM_TICKS and _onset.present(self._missing_visible, bid):
                self._onsets[bid] = first
            return
        self._onset_streak.pop(bid, None)
        if frame_valid and (anchor_sure or bid in self._missing_visible):
            _onset.absent(self._missing_visible, bid, dt)

    # 초. 임박 근처가 아니면 이 간격으로만 시간 판독(OCR 비용 절약). 단 이 값이 크면
    # 임박 전에 '재버프(연장)'한 경우 반영이 이만큼 늦어 보인다(옛 클럭이 계속 내려가다
    # 뒤늦게 점프). 1.0초면 재버프가 ~1~2초 안에 반영되고 비용도 미미하다.
    _TIME_READ_GAP = 1.0
    _NEAR_MARGIN = 8.0  # 알림 기준 + 이 값 이내면 매 틱 판독(연장 즉시 반영)
    _TIME_CONFIRM_TOL = 3.0  # 미검출 시 읽은 시간이 내부 시계와 이 오차 이내면 '살아있음'

    @property
    def anchor_seen(self) -> bool:
        """기준(앵커) 버프를 한 번이라도 검출했는지(진단 상태 표시용)."""
        return self._anchor_seen

    def set_order(self, order: list[str]) -> None:
        """표시 순서 갱신(실행 중 버프 목록 재정렬·숨김 반영). 상태는 유지."""
        self._order = list(order)

    def set_show_duration(self, show_duration: dict[str, bool]) -> None:
        self._show_duration = dict(show_duration)

    def set_alert_before(self, alert_before: dict[str, int]) -> None:
        for bid, machine in self._machines.items():
            machine.alert_before = alert_before.get(bid, 30)

    def set_alert_before2(self, alert_before2: dict[str, int | None]) -> None:
        for bid, machine in self._machines.items():
            machine.alert_before2 = alert_before2.get(bid)

    def tick(
        self, region: np.ndarray, now: float, foreground: bool = True
    ) -> TickResult:
        # foreground: 게임이 포그라운드일 때만 '소리 알림(만료 임박)'을 낸다. 탐지·시간
        # 읽기는 포커스와 무관하게 계속해 시간을 동기화하되, 알림만 포커스+화면 확정 시로
        # 제한한다(비포커스 중의 거짓/추정 알림 방지). 복귀하면 아직 임박인 버프는 그때 운다.
        detections = self._find_icons(region, now)
        size = self._scale_finder.update(region, self.icon_size, detections)
        if size != self.icon_size:
            self._use_icon_size(size)
            detections = self._find_icons(region, now)
        if self._hand_cut and self._scale_finder.searching(size):  # 150% 화면을 100%로 읽는 처음 몇 번은 엉뚱한 자리도 웬만큼 맞는다(QA 01-02)
            detections = [d for d in detections if d.buff_id not in self._hand_cut or d.score >= LEARN.whole]
        if self.favorites is not None:
            if foreground and self._was_foreground is False:
                self.favorites.recheck()   # 알트탭에서 돌아옴
            self._was_foreground = foreground
            detections = self._split_favorites(region, detections)
        present = {d.buff_id: d for d in detections}
        # 앵커 게이팅: 앵커가 한 번도 안 보였으면(영역에 앵커가 없는 설정 등)
        # 게이팅하지 않는다 — 즉 기존처럼 항상 정상 프레임으로 본다.
        # 앵커를 한 번이라도 본 뒤부터는, 앵커가 사라진 프레임은 '판정 불가'로
        # 간주해 상태를 동결(내부 시계로 버팀)하고, 다시 보이면 실제 시간으로 동기화.
        anchor_present = self._anchor is not None and self._anchor in present
        if anchor_present:
            if self.favorites is not None and self._anchor_away >= self._ANCHOR_AWAY_TICKS:
                self.favorites.recheck()   # 상태목록창이 다시 보임(다음 틱에 맞춤)
            self._anchor_seen, self._anchor_away = True, 0
        else:
            self._anchor_away += 1
        frame_valid = (
            self._anchor is None or anchor_present or not self._anchor_seen
        )

        alerts: list[str] = []
        alerts2: list[str] = []
        prev_tick, self._onset_prev_tick = self._onset_prev_tick, now
        onset_dt = 0.0 if prev_tick is None else min(max(now - prev_tick, 0.0), ONSET_TICK_MAX_SEC)
        for bid, machine in self._machines.items():
            det = present.get(bid)
            detected = det is not None
            reading: float | None = None
            if detected:
                self._last_y[bid] = det.y  # 미검출 시 시간-확정에 쓸 마지막 행
                if self._show_duration.get(bid, True):
                    just_appeared = bid not in self._present_prev
                    rem = machine.remaining(now)
                    near = (
                        rem is not None and rem <= machine.alert_before + self._NEAR_MARGIN
                    )
                    last = self._last_read_at.get(bid, float("-inf"))
                    if just_appeared or near or (now - last) >= self._TIME_READ_GAP:
                        reading = self._read_row_time(region, det.y)
                        self._last_read_at[bid] = now
                        self._read_ok[bid] = reading is not None
            elif (
                frame_valid
                and self._show_duration.get(bid, True)
                and machine.state in (State.ACTIVE, State.EXPIRING)
            ):
                # 아이콘이 잠깐 안 잡힘(가림·점멸 등): 그 행의 시간을 읽어 내부 시계와
                # 일치하면 '아직 살아있음'으로 인정(= 종료임박인데 깜빡인 것). 진짜 종료면
                # 아래 줄이 올라와 그 자리 시간이 시계와 안 맞아 인정되지 않고, 곧 해제된다.
                rem = machine.remaining(now)
                y = self._last_y.get(bid)
                if rem is not None and rem > 0 and y is not None:
                    t = self._read_row_time(region, y)
                    if t is not None and abs(t - rem) <= self._TIME_CONFIRM_TOL:
                        detected = True
                        reading = float(t)
                        self._last_read_at[bid] = now
                        self._read_ok[bid] = True
                    elif (t is not None and t > rem + self._TIME_CONFIRM_TOL
                          and not self._row_taken(present, bid, y)
                          and self._icon_still_at(region, bid, y)):
                        # 0.40.0: 같은 줄에 그 버프 아이콘이 그대로 있는데 시간이 위로 크게 뜀 = 연장(종료 직전에 다시 건 것).
                        # 예전엔 '시계와 맞을 때만 살아 있음'이라 종료로 처리돼 오버레이에서 사라졌다. 연장 확정은 상태 기계가
                        # 다음 프레임에서 이어지는지 보고 한다(한 프레임 오독은 무시).
                        detected = True
                        reading = float(t)
                        self._last_read_at[bid] = now
                        self._read_ok[bid] = True
            if not detected:
                self._read_ok.pop(bid, None)
            self._note_onset(bid, detected, frame_valid, onset_dt, now, self._anchor is None or anchor_present)
            # 구분선을 아직 모를 때(즐겨찾기 칸이 영역에 있으면 꺼진 즐겨찾기도 목록 아이콘으로 잡힌다) 시간을 못 읽는 줄은
            # 알림을 보류한다 — 꺼진 즐겨찾기는 시간이 없어 내부 시계만 줄어 거짓 종료 알림을 냈다(2026-10-31 테스터 제보).
            # 진짜 목록 버프는 임박 구간에서 매 틱 시간을 읽으므로 그대로 울린다. 보류는 '포그라운드 아님'과 같게 소비하지 않는다.
            hold = (detected and self.favorites is not None and self.favorites.boundary is None
                    and not self._read_ok.get(bid, False))
            before = ((machine.state, machine._last_read, machine._last_read_at, machine.remaining(now))
                      if bid in self.log_gone_ids and machine.state is not State.ABSENT else None)
            event = machine.observe(
                detected=detected,
                reading=reading,
                now=now,
                frame_valid=frame_valid,
                foreground=foreground and not hold,
            )
            if before is not None and event in (Event.EXPIRED, Event.RELEASED):
                self._note_gone(bid, event, frame_valid, before, now)
            if event is Event.ALERT:
                alerts.append(bid)
            # 2차 알림: 더 가까운 기준 교차 시 1회 더(놓침·오독 대비). 포그라운드일 때만.
            # 1차와 분리해 alerts2로 — 앱이 '막차' 전용 소리(연장2.mp3)를 재생한다.
            if foreground and not hold and frame_valid and machine.check_second_alert(now):
                alerts2.append(bid)

        self._present_prev = set(present)  # 다음 틱의 '방금 등장' 판정용
        # 진단용 마지막 틱(사라짐 확정 순간에만 컨트롤러가 읽음 — 참조만 담아 틱 비용 없음)
        self.last_diag = {"now": now, "frame_valid": frame_valid, "anchor": anchor_present, "detections": detections,
                          "boundary": self.favorites.boundary if self.favorites is not None else None,
                          "region": region, "prev_region": self._prev_region}
        self._prev_region = region

        entries = []
        for bid in self._order:
            machine = self._machines.get(bid)
            if machine is not None and machine.state is not State.ABSENT:
                entries.append(
                    OverlayEntry(bid, machine.remaining(now), machine.alerting)
                )
        return TickResult(
            entries=entries, alerts=alerts, frame_valid=frame_valid, alerts2=alerts2,
            seen=bool(present), anchor=None if self._anchor is None else anchor_present,
        )

    _GONE_REASONS = {"invalid": "판정 불가 중 만료(내부 시계 0)", Event.EXPIRED: "내부 시계 0(미검출)",
                     Event.RELEASED: "미검출 시간 초과"}

    def _note_gone(self, bid: str, event, frame_valid: bool, before, now: float) -> None:
        """경고 켠 버프가 ABSENT로 바뀐 순간 사유 1줄(전환 때만)."""
        state, last_read, last_read_at, remaining = before
        reason = self._GONE_REASONS["invalid" if not frame_valid else event]
        self.gone_info[bid] = {"reason": reason, "at": now, "state": state.name, "last_read": last_read,
                               "last_read_at": last_read_at, "remaining": remaining, "last_y": self._last_y.get(bid)}
        _log.info("[사라짐 사유] %s: %s (이전 상태=%s 남은=%s 마지막 판독=%s, %s초 전 · 마지막 y=%s)", bid, reason,
                  state.name, _fmt(remaining), _fmt(last_read),
                  _fmt(now - last_read_at if last_read_at is not None else None), self._last_y.get(bid))

    def machine_snapshot(self, bid: str, now: float) -> dict | None:
        machine = self._machines.get(bid)
        if machine is None:
            return None
        return {"state": machine.state.name, "remaining": machine.remaining(now), "last_read": machine._last_read,
                "last_read_at": machine._last_read_at}

    def last_y(self, bid: str) -> int | None:
        return self._last_y.get(bid)

    def icon_score_at(self, region: np.ndarray, bid: str, y: int) -> float | None:
        """진단: 그 줄(y±3) 아이콘 열에서 그 버프 아이콘 점수."""
        from ..detect.icon_matcher import match_icon

        template = self._templates.get(bid)
        if template is None or region is None:
            return None
        t = template if template.ndim == 2 else cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        g = region if region.ndim == 2 else cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
        x0, x1 = self._icon_column
        win = g[max(0, y - 3):y + t.shape[0] + 3, x0:x1]
        if win.shape[0] < t.shape[0] or win.shape[1] < t.shape[1]:
            return None
        return float(match_icon(win, t).score)

    _ANCHOR_AWAY_TICKS = 10  # 기준 버프가 이만큼 안 보이다 돌아오면 즐겨찾기 줄을 다시 맞춤(한두 틱 깜빡임은 무시)
    _ICON_STILL = 0.7  # 그 줄에 아이콘이 그대로 있다고 볼 점수(즐겨찾기 줄 맞춤 기준과 같음)

    def _row_taken(self, present: dict, bid: str, y: int) -> bool:
        """이번 프레임에 다른 버프가 그 줄(±아이콘 크기/2)에 잡혔나 — 버프가 끝나 아랫줄이 올라온 것(0.40.0 QA: 비슷한 아이콘
        dark_erg↔flame_of_resurrection 0.737, penet↔melee_attack 0.91~1.0이 '같은 아이콘 그대로'로 보여 끝난 버프가 올라온 줄의
        시간을 받아 유령으로 남았다)."""
        template = self._templates.get(bid)
        half = (template.shape[0] if template is not None else self.icon_size) // 2
        return any(other != bid and abs(det.y - y) < half for other, det in present.items())

    def _icon_still_at(self, region: np.ndarray, bid: str, y: int) -> bool:
        """마지막으로 본 줄(y)에 그 버프 아이콘이 아직 있나(아이콘 열 안에서, 위아래 3px 여유)."""
        from ..detect.icon_matcher import match_icon

        template = self._templates.get(bid)
        if template is None:
            return False
        t = template if template.ndim == 2 else cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        g = region if region.ndim == 2 else cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
        x0, x1 = self._icon_column
        win = g[max(0, y - 3):y + t.shape[0] + 3, x0:x1]
        if win.shape[0] < t.shape[0] or win.shape[1] < t.shape[1]:
            return False
        return match_icon(win, t).score >= self._ICON_STILL

    def _split_favorites(self, region: np.ndarray, detections: list[Detection]) -> list[Detection]:
        """구분선 위 아이콘은 목록 검출에서 빼고, 기억한 즐겨찾기 줄 중 켜진 것만 그 줄 위치로 넣는다.
        기준 버프가 즐겨찾기에 있어도 켜져 있으면 정상 프레임으로 본다(기준 버프 미검출 경고 없음)."""
        reader = self.favorites
        reader.update(region, [d.y for d in detections])
        boundary = reader.boundary
        if boundary is None:
            return detections  # 구분선 없음: 전체를 목록으로(즐겨찾기를 안 쓰는 사람·예전 영역 호환)
        # 같은 버프가 즐겨찾기 칸과 목록에 함께 있을 수 없다(즐겨찾기하면 목록에서 빠짐). 구분선 아래 목록에서 잡힌 버프의
        # 즐겨찾기 줄 대응은 비슷한 꺼진 아이콘을 잘못 맞춘 것이라 버린다 — 0.33.0 tests/data 80장 점검: 꺼진 '정화의 고동'이
        # 마나 피어스와 0.714로 맞아(줄 기준 0.7) 목록의 진짜 마나 피어스(1.0)가 빠지던 장 40여 개.
        below = {d.buff_id for d in detections if d.y > boundary}
        for bid in below:
            reader.forget(bid)
        listed = [d for d in detections if d.y > boundary]
        for bid, row in reader.rows.items():
            if reader.on.get(bid):
                listed.append(Detection(bid, 1.0, row.y))
        listed.sort(key=lambda d: d.y)
        return listed

    # 세트 고정 기준: 누적 신뢰도(≈ 좋은 판독 몇 회분)가 이만큼 앞서면 고정.
    _SET_LOCK_CONF = 3.0
    # 고정 세트로 연속 이만큼 못 읽으면 모든 세트로 한 번 확인(다른 세트가 읽으면 고정을 풀고 다시 고른다).
    _RESELECT_AFTER = 8

    # 시간 칸에 글자가 있는데 못 읽은 줄이 성공 없이 이만큼 이어지면 '시간 글자를 읽지 못함'(버프 탭 안내·app.log).
    UNREADABLE_AFTER = 20
    def _read_row_time(self, region: np.ndarray, icon_y: int) -> float | None:
        value = self._read_row_time_raw(region, icon_y)
        if value is not None:
            self._unread_streak = 0
            if self.time_unreadable:
                self.time_unreadable = False
                _log.info("버프 시간 글자를 다시 읽고 있어요")
        elif self._has_time_ink(region, icon_y):
            self._unread_streak += 1
            if self._unread_streak >= self.UNREADABLE_AFTER and not self.time_unreadable:
                self.time_unreadable = True
                _log.warning("버프 시간 글자를 읽지 못하고 있어요(시간이 있는 줄 %d번 연속 판독 실패) — "
                             "게임 글꼴 설정이 지원 글꼴(마비노기옛체·나눔고딕)인지 확인 필요", self._unread_streak)
        return value

    def _has_time_ink(self, region: np.ndarray, icon_y: int) -> bool:
        """그 줄 시간 칸 오른쪽 끝에 '시간 글자처럼 생긴' 잉크가 있나 — 시간 없는 버프 줄과 구분.

        0.40.0 QA: 밝은 픽셀만 보면 반투명 상태창 뒤 밝은 바닥(시간 칸 오른쪽 끝)도 글자로 셌다 → 시간 없는 줄만 남으면 6초 만에
        잘못된 '시간 글자를 읽지 못함' 안내. 이제 이어진 잉크 조각 중 글자 크기(높이 13·폭 14 이하)만 남기고,
        오른쪽 끝 근처 덩어리가 글자 줄 모양(세로 7~14px, 빈 열로 나뉜 조각 3개 이상·조각 폭 12 이하, 채움 50% 이하)일 때만 인정.
        """
        top = max(0, icon_y - self._row_pad_top)
        strip = region[top : icon_y + self._row_height, self._time_x0 :]
        if strip.size == 0:
            return False
        return looks_like_time_text(binarize(strip), scale=self.scale)

    def _read_row_time_raw(self, region: np.ndarray, icon_y: int) -> float | None:
        top = max(0, icon_y - self._row_pad_top)
        strip = region[top : icon_y + self._row_height, self._time_x0 :]
        if strip.size == 0:
            return None
        if self._render_times is not None:  # 100%가 아닌 인터페이스 크기
            return self._render_times.read(strip)
        if self._time_set is not None:  # 이미 고정됨 → 그 세트만(빠름)
            value = read_time(strip, set_name=self._time_set)
            if value is not None or len(set_names()) <= 1:
                self._locked_misses = 0
                return value
            # Alt+Tab 등으로 글자 크기가 바뀌면 고정 세트로는 계속 못 읽는다(0.30.1 4K 조사).
            # 시간 없는 버프 줄도 못 읽으므로, 여러 번 연속일 때만 모든 세트로 확인하고 다른 세트가 읽으면 다시 고른다.
            self._locked_misses += 1
            if self._locked_misses < self._RESELECT_AFTER:
                return None
            self._locked_misses = 0
            if not any(val is not None for val, _conf in score_sets(strip).values()):
                return None
            self._time_set, self._set_conf = None, {}  # 고정 해제 → 아래 워밍업으로 다시 고름
        # 워밍업: 모든 세트로 읽어 신뢰도 누적, 이번 프레임은 최고 신뢰도 값 사용.
        best_val: float | None = None
        best_conf = -1.0
        for name, (val, conf) in score_sets(strip).items():
            if val is None:
                continue
            self._set_conf[name] = self._set_conf.get(name, 0.0) + conf
            if conf > best_conf:
                best_conf, best_val = conf, val
        if self._set_conf:
            lead = max(self._set_conf, key=self._set_conf.get)
            if self._set_conf[lead] >= self._SET_LOCK_CONF:
                self._time_set = lead  # 리더가 충분히 쌓임 → 고정
        return best_val
