"""베르타 따라다니는 알(기획 12-05 — docs/characters/새캐릭터_SD.md '알', 영상작업.md R5·R6) — Qt 없이 시각·좌표만.

코드 → 런타임 동작 → 시스템 영향
- 알은 베르타 그림과 따로 그리는 작은 그림(같은 펫 창 안, 베르타 뒤). Brain.tick이 끝날 때마다 Egg.tick이 자리·그림을 정하고,
  창(ui/pet_window)은 egg.frame()·egg.x를 바닥 위에 그린다. 판단은 몇 번의 더하기뿐이라 CPU 영향 없음.
- 베르타가 걸으면 뒤에서 통통 뛰며 따라감(R5 뜀 장 반복, 빨리 갈수록 빨리 재생). 서 있으면 멈춘 장, 가끔 혼자 반경 안을
  뛰어다니고(좌우 뒤집기) 가끔 팽이처럼 돎(R6).
- 베르타 그림에 알이 들어 있는 동안(끌기·용 날갯짓·바닥 연기)은 숨김 → 연기가 가장 짙을 때 서기로 바뀌면 발치 오른쪽에 바로 다시 나타남.
- 끌기 시작(drag_egg): 알이 발치 오른쪽 자리로 빠르게 뛰어감 → 닿으면 Brain이 끌기 그림으로(그때부터 숨김).
- 앉아서 알 쓰다듬기(eggpet_go — 기획 12-06 R18): 같은 자리로 통통 와서 멈추면 Brain이 앉기 영상으로(영상 속 알 — 숨김),
  일어나기(eggrise)가 끝나 서면 그 자리에 다시 보임.
- 알 단계(기획 12-05 보탬, character/egg_stages): ♥50부터 서 있을 때 6~12초마다 0.6초 톡톡(최대 7도, 그림 없음 — tilt).
  숨김은 알 포함 세트(holds True)일 때만.
- ♥300 부화(기획 12-05 정정): 새끼 용(kind baby)은 걷지 않고 상반신 높이 근처를 떠다님(_tick_baby·height), 그림은 N3 날갯짓
  한 영상 반복, 크기는 알 키 × BABY_SCALE. 알 없는 판 세트라 끌기·용 동안 숨기지 않고 그 자리에 떠서 기다림.
  (새끼 용 그림이 아직 없는 300 세트면 알 그대로 — 그때는 바닥 제자리에서 기다림.)
- 새끼 용 빠르게 날기(기획 12-08 N4 — 새캐릭터_SD.md): 베르타가 서 있을 때 DASH_GAP(3~6분)마다 모니터 가운데 기준 반대쪽으로 N4 장
  (babydash_*, 오른쪽 보는 그림 — 왼쪽은 창이 좌우 뒤집기)으로 날아가 화면 끝 밖으로 → DASH_AWAY 동안 안 보임 → 베르타 쪽 화면 끝에서
  같은 방향으로 더 빠르게 들어와 원래 자리(그때 베르타 곁)에서 N3로. 창 밖은 FollowerWindow가 그림(작은 창 하나 옮기기 — CPU 영향 없음).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

FRAME = 1 / 12                       # 영상 24fps → 12fps
# 뜀(사용자 12-06 후보 '이동할 때 뒤로 기울었다가 갑자기 앞으로 튐' — QA 재현: 예전 16~68 세 번 뜀은 2·3번째가 뒤로 기운 채 끝나
# 68 → 16 차 48): 곧은 1번째 뜀만 14~32 반복(32 → 14 차 6.3, 서 있기 94 → 14 차 3.8, 32 → 94 차 7.5 — 새 그림 없이 이어짐).
HOP = tuple(f"egg_{i}" for i in range(14, 34, 2))       # R5 1번째 뜀(14~32) 반복
SETTLE = tuple(f"egg_{i}" for i in range(70, 96, 2))    # R5 멈춤(69~95) — 12-06부터 재생 안 함(뜀 끝 32 → 쉬는 장 94로 바로)
REST = "egg_94"                                          # 멈춘 장(= 0번 쉬는 장)
SPIN = tuple(f"eggspin_{i}" for i in range(0, 96, 2))   # R6 팽이(81~ 멈춤, 끝 ≈ 처음)
ANIMS = {   # load_frames가 알 장도 읽게(Profile.anims에 더함) — 재생은 Egg.frame
    "egg_hop": (HOP, (FRAME,) * len(HOP), True),
    "egg_settle": (SETTLE, (FRAME,) * len(SETTLE), False),
    "egg_stop": ((REST,), (1.0,), True),
    "egg_spin": (SPIN, (FRAME,) * len(SPIN), False),
}
HOP_SPEED = 40.0           # 논리 px/초 — 뜀 장을 1배로 틀 때 빠르기(세 번 뛰는 2.25초에 약 90px)
RUSH_SPEED = 420.0         # 끌기 시작 때 발치로 뛰어가는 빠르기
MAX_RATE = 3.0             # 뜀 재생 배속 상한
FOLLOW_GAP = 75.0          # 걸을 때 베르타 발 뒤 이만큼
WANDER_RADIUS = 105.0      # 혼자 돌아다니는 반경(베르타 발 기준, 논리 px)
WANDER_MIN = 60.0          # 몸 뒤로 숨지 않게 이만큼은 떨어짐
WANDER_GAP = (8.0, 16.0)   # 혼자 돌아다니기 간격(초)
SPIN_GAP = (25.0, 45.0)    # 팽이 돌기 간격(초)
SPOT = 77.0                # 발치 오른쪽 자리(논리 px — 창이 frames.json eggSpot × 화면 배율로 덮어씀)
REACH = 125.0              # 베르타 발에서 이보다 멀리 가지 않음(창 안 — 창이 덮어씀)
HIDDEN = ("drag", "fly", "fly_loop", "poof", "eggpet", "eggrise")   # 베르타 그림에 알이 들어 있는 동작(holds — 알 포함 세트일 때만 숨김)
CARRIED = ("drag_egg", "drag_in", "drag", "fly", "fly_loop", "poof")   # 베르타가 바닥을 떠난 동작 — 부화 뒤엔 그동안 제자리에서 기다림
# ♥300 부화 뒤 새끼 용(기획 12-05 정정 — 새캐릭터_SD.md 알 단계, 영상작업.md N3): 바닥을 걷지 않고 베르타 상반신 높이 근처
# 반경 안을 천천히 떠다니며 둥실거림. 그림은 N3 제자리 날갯짓 한 영상(stages/300/baby_*.webp)을 모든 상황에 반복.
BABY = tuple(f"baby_{i}" for i in range(0, 96, 2))
BABY_SCALE = 1.0           # 그릴 키 = 따라다니는 알 키 × 이 값(빌드가 N3 그림 키를 알 키와 같은 저장 크기로 — 몸통 ≈ 알, 날개는 더 넓게)
BABY_ALT = 0.5             # 떠 있는 높이 = 베르타 서 있는 키 × 이 값(상반신 근처, 바닥에서 그림 아래까지)
BABY_RADIUS = 95.0         # 떠다니는 반경(베르타 발 x 기준, 논리 px)
BABY_MIN = 50.0            # 몸 앞을 가리지 않게 이만큼은 떨어짐
BABY_DRIFT_GAP = (3.0, 6.0)   # 다음 자리로 천천히 옮겨 가는 간격(초)
BABY_SPEED = 28.0          # 떠다니는 빠르기(논리 px/초) — 걸을 때 따라붙기는 걷는 빠르기에 맞춤
BABY_BOB = 6.0             # 위아래 둥실 폭(논리 px)
BABY_BOB_PERIOD = 1.8      # 둥실 한 번(초)
DASH = tuple(f"babydash_{i}" for i in range(0, 96, 2))   # N4 빠른 날갯짓(오른쪽 봄) 반복
DASH_GAP = (180.0, 360.0)  # 빠르게 날기 간격(초 — 3~6분에 한 번, 사용자 12-08)
DASH_OUT = 975.0           # 나가는 빠르기(논리 px/초 — 사용자 12-11 '더 빠르게' 1.5배, 650 → 975)
DASH_IN = 1425.0           # 돌아오는 빠르기(더 빠르게)
DASH_AWAY = (1.0, 2.0)     # 화면 밖에 있는 시간(초)
DASH_MARGIN = 160.0        # 화면 끝 밖 이만큼(그림이 다 나가게 — 그림 폭보다 넉넉히)
DASH_RATE = 2.25           # 날 때 날갯짓 재생 배속(빠르기와 같은 1.5배 — 12-11)
WOBBLE_GAP = (6.0, 12.0)   # ♥50부터 서 있는 알이 톡톡 흔들리는 간격(초)
WOBBLE_TIME = 0.6          # 한 번 흔들림 길이(톡·톡 두 번)
WOBBLE_DEG = 7.0           # 가장 크게 기울 때(도, 바닥 가운데 기준)
WALKING = ("walk",)
# 대기 동작에 맞춘 자리(기획 12-11): R20 알에게 속삭이기 — 눈길이 화면 왼쪽 아래 발치(영상 28~64장)라 알이 발치 왼쪽으로 와서 베르타 쪽을 봄.
# R23 새끼 용 손 내밀기 — 베르타가 오른쪽 위를 올려다보며 손 흔듦(손 끝 ≈ 키 × 0.78, 눈길은 머리 꼭대기쯤) → 새끼 용이 그 자리로 올라가 머묾.
WHISPER = "whisper"
PERCH = "babywave"
PERCH_DX = 0.35            # 새끼 용 가운데 x = 베르타 발 x + 서 있는 키 × 이 값(오른쪽)
PERCH_ALT = 0.9            # 바닥에서 새끼 용 그림 아래까지 = 서 있는 키 × 이 값(평소 BABY_ALT 0.5)
PERCH_RISE = 0.8           # 올라가기·내려오기 걸리는 초(영상 손 흔들기 24장 = 1초 전에 닿게)
# 알 누르기·쓰다듬기(사용자 12-08, 8-6절 — 새 영상 없이 기울기로): 누르면 톡톡, 알 위를 좌우로 문지르면 살랑, 끝까지 하면 톡톡.
EGG_RUB_MIN = 10.0         # 한 번 돌아설 때 지난 방향으로 움직인 폭(논리 px — 알은 머리보다 작음)
EGG_RUB_REVERSALS = 3      # 이만큼 돌아서면 쓰다듬기 시작
EGG_RUB_WINDOW = 2.0
EGG_RUB_STOP = 0.9         # 이만큼 안 문지르면 손 뗀 것(끝까지 안 함)
EGG_PET_TIME = 2.5         # 문지르기를 이만큼 이어 하면 끝까지(egg_pet 칸 하나)
SWAY_DEG = 4.0             # 문지르는 동안 좌우 살랑(도)
SWAY_PERIOD = 1.6


@dataclass
class Egg:
    x: float
    rng: object = None
    state: str = "stop"            # stop / hop / land(도착 — 지금 뜀을 착지 장까지 마저) / spin
    facing_left: bool = False
    visible: bool = True
    spot: float = SPOT
    reach: float = REACH
    _target: float | None = None
    _speed: float = HOP_SPEED
    _phase: float = 0.0            # 뜀 장 재생 위치(초 — 배속이 바뀌어도 이어지게)
    _land_at: float = 0.0          # land: 이 재생 위치에 닿으면 쉬는 장(이 뜀의 마지막 장 끝)
    _t0: float = 0.0
    _last: float | None = None
    _next_wander: float = 0.0
    _next_spin: float = 0.0
    holds: bool = True             # 끌기·용 그림에 알이 들어 있는 세트(egg_stages holdsEgg) — False면 숨기지 않고 기다림
    kind: str = "egg"              # egg / baby(♥300 부화 — 새끼 용이 떠다님, 그림 stages/300/baby_*)
    alt: float = 150.0             # 새끼 용 떠 있는 높이(논리 px — 창이 베르타 서 있는 키 × BABY_ALT로 덮어씀)
    wobble: bool = False           # ♥50부터 서 있을 때 가끔 톡톡(알일 때만)
    _next_wobble: float = 0.0
    _wobble_t0: float | None = None
    _rub_x: float | None = None
    _rub_dir: int = 0
    _rub_from: float = 0.0
    _rub_turns: list = field(default_factory=list)
    _pet_t0: float | None = None   # 알 쓰다듬기 시작(문지르는 중)
    _last_rub: float = 0.0
    can_dash: bool = False         # N4 빠른 날기 장(babydash_*)이 세트에 있음(창이 정함)
    dash: str | None = None        # 빠르게 날기 단계: out(나감) / away(화면 밖) / in(들어옴)
    _dash_dir: int = 1
    _dash_home: float = 0.0        # 돌아올 자리 = 베르타 발 x + 이 값(떠날 때 곁 자리)
    _dash_back: float = 0.0        # away: 이때 들어오기 시작
    _next_dash: float = 0.0
    _lift: float = 0.0             # 새끼 용이 PERCH 자리로 올라간 정도(0 평소 높이 ~ 1 올라간 높이)
    hop: tuple = HOP               # 뜀 고리 장(알 단계 세트마다 — frames.json eggHop, 창이 덮어씀)
    history: list = field(default_factory=list)   # 테스트·진단용(쓰지 않으면 비어 있음)

    def height(self, now: float) -> float:
        """바닥에서 그림 아래까지(논리 px) — 알은 0, 새끼 용은 떠 있는 높이 + 둥실."""
        if self.kind != "baby":
            return 0.0
        k = self._lift * self._lift * (3 - 2 * self._lift)   # 부드럽게 출발·도착
        base = self.alt + k * (self.stand_h() * PERCH_ALT - self.alt)
        return base + BABY_BOB * math.sin(2 * math.pi * now / BABY_BOB_PERIOD)

    def stand_h(self) -> float:
        """베르타 서 있는 키(논리 px) — 창이 alt = 키 × BABY_ALT로 넣음."""
        return self.alt / BABY_ALT

    def whisper_spot(self, bx: float) -> float:
        """R20 속삭이기 동안 알 자리 — 발치 왼쪽(평소 발치 오른쪽 자리와 좌우 대칭)."""
        return bx - self.spot

    def tilt(self, now: float) -> float:
        """지금 기울기(도) — 톡톡 흔들리는 동안·쓰다듬는 동안만 0이 아님(그림 없이 창이 바닥 가운데를 축으로 돌려 그림)."""
        t = now - self._wobble_t0 if self._wobble_t0 is not None else -1.0
        if 0.0 <= t < WOBBLE_TIME:
            return WOBBLE_DEG * math.sin(4 * math.pi * t / WOBBLE_TIME) * (1 - t / WOBBLE_TIME)
        if self.petting(now):
            return SWAY_DEG * math.sin(2 * math.pi * (now - self._pet_t0) / SWAY_PERIOD)
        return 0.0

    # ---- 누르기·쓰다듬기(8-6절) -------------------------------------------------------------------
    def touchable(self) -> bool:
        """누르기·쓰다듬기를 받는 알 — 보이고 부화 전(새끼 용·숨김 동안은 아님)."""
        return self.visible and self.kind == "egg"

    def poke(self, now: float) -> bool:
        """알을 누름 → 톡톡 한 번(끌기 없음). 받았으면 True."""
        if not self.touchable():
            return False
        self._wobble_t0 = now
        return True

    def petting(self, now: float) -> bool:
        """지금 문지르는 중(손 뗀 지 EGG_RUB_STOP 안)."""
        return self._pet_t0 is not None and now - self._last_rub <= EGG_RUB_STOP

    def rub_reset(self) -> None:
        """손이 알을 벗어남 — 왕복 셈을 처음부터(쓰다듬기는 EGG_RUB_STOP 뒤 저절로 끝)."""
        self._rub_x, self._rub_dir, self._rub_turns = None, 0, []

    def rub(self, now: float, x: float) -> list[tuple]:
        """누르지 않은 채 알 위를 움직임(x = 화면 가로). 좌우로 EGG_RUB_REVERSALS번 돌아서면 쓰다듬기 시작,
        EGG_PET_TIME 이어 하면 끝까지 → 톡톡 + [("egg_pet_done",)]. 호감도·첫 퀘스트와 따로(베르타 200 egg_pet 칸만)."""
        if not self.touchable():
            self.rub_reset()
            self._pet_t0 = None
            return []
        if self._pet_t0 is not None and not self.petting(now):
            self._pet_t0 = None   # 손 뗐다가 다시 — 처음부터
        if self._pet_t0 is not None:
            self._last_rub = now
            if now - self._pet_t0 >= EGG_PET_TIME:
                self._pet_t0 = None
                self._wobble_t0 = now
                self.rub_reset()
                return [("egg_pet_done",)]
            return []
        if self._rub_x is None:
            self._rub_x, self._rub_dir, self._rub_from = x, 0, x
            return []
        d = x - self._rub_x
        if d == 0:
            return []
        direction = 1 if d > 0 else -1
        if self._rub_dir and direction != self._rub_dir:
            if abs(self._rub_x - self._rub_from) >= EGG_RUB_MIN:
                self._rub_turns = [t for t in self._rub_turns if now - t <= EGG_RUB_WINDOW] + [now]
            self._rub_from = self._rub_x
        elif not self._rub_dir:
            self._rub_from = self._rub_x
        self._rub_dir, self._rub_x = direction, x
        if len(self._rub_turns) >= EGG_RUB_REVERSALS:
            self._rub_turns = []
            self._pet_t0 = self._last_rub = now
        return []

    def frame(self, now: float) -> str:
        if self.kind == "baby":
            seq = DASH if self.dash in ("out", "in") else BABY
            return seq[int(self._phase / FRAME) % len(seq)]
        if self.state in ("hop", "land"):
            return self.hop[int(self._phase / FRAME) % len(self.hop)]
        seq = SETTLE if self.state == "settle" else SPIN if self.state == "spin" else None
        if seq is None:
            return REST
        i = int((now - self._t0) / FRAME)
        return seq[min(i, len(seq) - 1)]

    def _go(self, state: str, now: float) -> None:
        if state != self.state:
            resume = state == "hop" and self.state == "land"   # 착지 마저 하던 중 다시 출발 — 뜀 장을 이어서(처음으로 튀지 않게)
            self.state, self._t0 = state, now
            if state == "hop" and not resume:
                self._phase = 0.0

    def _uniform(self, a: float, b: float) -> float:
        return self.rng.uniform(a, b) if self.rng is not None else (a + b) / 2

    def tick(self, now: float, brain) -> None:
        dt = 0.0 if self._last is None else max(0.0, min(0.5, now - self._last))
        self._last = now
        if self._next_wander == 0.0:
            self._next_wander = now + self._uniform(*WANDER_GAP)
            self._next_spin = now + self._uniform(*SPIN_GAP)
        state, (bx, _by) = brain.state, brain.pos
        if self.kind == "baby":
            self._tick_baby(now, dt, brain)
            return
        if self._next_wobble == 0.0:
            self._next_wobble = now + self._uniform(*WOBBLE_GAP)
        if state == "motion" and getattr(brain, "preview_key", None) in HIDDEN:
            state = brain.preview_key   # 제작자 '모션 보기'로 끌기 장만 돌리는 중 — 그 그림에도 알이 있음
        hidden = self.holds and state in HIDDEN   # 바닥 연기가 가장 짙을 때 서기로 바뀌면 발치 옆에 다시 보임
        if hidden:
            self.visible, self._target = False, None
            return
        if not self.visible:   # 바닥 연기 속 서기(또는 끌기·용이 끊김) — 발치 오른쪽에 바로
            self.visible, self.x, self.facing_left, self._target = True, bx + self.spot, False, None
            self._go("stop", now)
            self._next_wander = now + self._uniform(*WANDER_GAP)
            return
        if not self.holds and state in CARRIED:   # 부화 뒤 끌기·용: 바닥 제자리에서 기다림(뛰던 중이면 멈춤)
            self._target = None
        elif state == "drag_egg":
            self._target, self._speed = bx + self.spot, RUSH_SPEED
        elif state == "eggpet_go":   # 앉아서 알 쓰다듬기 — 발치 오른쪽(영상 알 자리)으로 통통 뛰어 와서 영상 알처럼 오른쪽 보고 멈춤
            if abs(self.x - (bx + self.spot)) >= 0.5:
                self._target = bx + self.spot
                self._speed = min(RUSH_SPEED, max(HOP_SPEED * 2, abs(self._target - self.x) * 1.5))
            elif self._target is None and self.state == "stop":   # 착지 장까지 마저 뛴 뒤
                self.facing_left = False
        elif state == WHISPER:   # 알에게 속삭이기 — 발치 왼쪽(눈길 자리)으로 통통 와서 베르타 쪽(오른쪽)을 보고 멈춤
            spot = self.whisper_spot(bx)
            if abs(self.x - spot) >= 0.5:
                self._target = spot
                self._speed = min(RUSH_SPEED, max(HOP_SPEED * 2, abs(spot - self.x) * 1.5))
            elif self._target is None and self.state == "stop":
                self.facing_left = False
        elif state in WALKING:
            back = FOLLOW_GAP if brain.facing_left else -FOLLOW_GAP
            want = bx + back
            if abs(want - self.x) > 4.0:
                self._target = want
                self._speed = min(RUSH_SPEED, max(HOP_SPEED, abs(want - self.x) * 2.5, brain.walk_speed_now()))
        elif abs(self.x - bx) > self.reach:   # 베르타가 멀어짐(놓기·순간 이동) — 반경 안으로
            self._target = bx + math.copysign(WANDER_RADIUS, self.x - bx)
            self._speed = max(HOP_SPEED, abs(self._target - self.x) * 1.5)
        elif state in brain.STANDING_STATES and state not in WALKING and self._target is None and self.state == "stop":
            if now >= self._next_wander:
                side = -1.0 if self.rng is not None and self.rng.random() < 0.5 else 1.0
                self._target, self._speed = bx + side * self._uniform(WANDER_MIN, WANDER_RADIUS), HOP_SPEED
                self._next_wander = now + self._uniform(*WANDER_GAP)
            elif now >= self._next_spin:
                self._go("spin", now)
                self._next_spin = now + self._uniform(*SPIN_GAP)
            elif self.wobble and self.kind == "egg" and now >= self._next_wobble:
                self._wobble_t0 = now
                self._next_wobble = now + WOBBLE_TIME + self._uniform(*WOBBLE_GAP)
        if self._target is not None:
            lo, hi = bx - self.reach, bx + self.reach
            floor = getattr(brain, "floor", None)
            if floor is not None:
                lo, hi = max(lo, floor.left), min(hi, floor.right)
            self._target = min(hi, max(lo, self._target))
            dx = self._target - self.x
            if abs(dx) <= self._speed * dt or abs(dx) < 0.5:
                self.x, self._target = self._target, None
                self._land(now)
            else:
                self.facing_left = dx < 0
                self.x += math.copysign(self._speed * dt, dx)
                self._go("hop", now)
                self._phase += dt * min(MAX_RATE, self._speed / HOP_SPEED)
        elif self.state == "land":   # 공중에서 끊지 않고 이 뜀의 착지 장(HOP 끝)까지 1배로 → 쉬는 장
            self._phase += dt
            if self._phase >= self._land_at:
                self._go("stop", now)
        elif self.state in ("settle", "spin"):
            seq = SETTLE if self.state == "settle" else SPIN
            if now - self._t0 >= len(seq) * FRAME:
                self._go("stop", now)
        elif self.state == "hop":
            self._land(now)

    def _land(self, now: float) -> None:
        """뛰다 멈춤 — 공중 장이면 이 뜀 끝(HOP 마지막 장)까지 마저 틀고 쉬는 장으로,
        바닥 장(HOP 첫 장)이면 제자리 뜀 없이 바로 쉬는 장."""
        if self.state != "hop" or int(self._phase / FRAME) % len(self.hop) == 0:
            self._go("stop", now)
            return
        cycle = len(self.hop) * FRAME
        done = self._phase / cycle
        self._land_at = (math.floor(done) + 1) * cycle - 1e-6
        self.state, self._t0 = "land", now

    def _tick_baby(self, now: float, dt: float, brain) -> None:
        """새끼 용: 끌기·용 동안엔 그 자리에 떠서 기다림(숨기지 않음, 바닥으로 내리지 않음), 걸으면 날아서 뒤에 따라붙고,
        서 있으면 BABY_DRIFT_GAP마다 반경 안 새 자리로 천천히. 날갯짓 재생은 빨리 옮길수록 조금 빠르게(MAX_RATE까지)."""
        state, bx = brain.state, brain.pos[0]
        if self._next_dash == 0.0:
            self._next_dash = now + self._uniform(*DASH_GAP)
        if self.dash is not None or self._dash_due(now, brain):
            self._tick_dash(now, dt, brain)
            return
        self.visible = True
        perch = state == PERCH
        step = dt / PERCH_RISE
        self._lift = min(1.0, self._lift + step) if perch else max(0.0, self._lift - step)
        if perch:   # 손 흔드는 자리(오른쪽 위)로 — 올라가는 동안 같이 옮기고, 닿으면 베르타 쪽(왼쪽)을 봄
            spot = bx + self.stand_h() * PERCH_DX
            if abs(self.x - spot) >= 0.5:
                self._target = spot
                self._speed = max(BABY_SPEED, abs(spot - self.x) / PERCH_RISE)
            elif self._target is None:
                self.facing_left = True
            self._next_wander = now + self._uniform(*BABY_DRIFT_GAP)
        elif state in CARRIED:
            self._target = None
        elif state in WALKING:
            want = bx + (FOLLOW_GAP if brain.facing_left else -FOLLOW_GAP)
            if abs(want - self.x) > 4.0:
                self._target = want
                self._speed = min(RUSH_SPEED, max(BABY_SPEED, abs(want - self.x) * 2.5, brain.walk_speed_now()))
        elif abs(self.x - bx) > self.reach:
            self._target = bx + math.copysign(BABY_RADIUS, self.x - bx)
            self._speed = max(BABY_SPEED, abs(self._target - self.x) * 1.5)
        elif self._target is None and now >= self._next_wander:
            side = -1.0 if self.rng is not None and self.rng.random() < 0.5 else 1.0
            self._target, self._speed = bx + side * self._uniform(BABY_MIN, BABY_RADIUS), BABY_SPEED
            self._next_wander = now + self._uniform(*BABY_DRIFT_GAP)
        rate = 1.0
        if self._target is not None:
            lo, hi = bx - self.reach, bx + self.reach
            floor = getattr(brain, "floor", None)
            if floor is not None:
                lo, hi = max(lo, floor.left), min(hi, floor.right)
            self._target = min(hi, max(lo, self._target))
            dx = self._target - self.x
            if abs(dx) <= self._speed * dt or abs(dx) < 0.5:
                self.x, self._target = self._target, None
            else:
                self.facing_left = dx < 0
                self.x += math.copysign(self._speed * dt, dx)
                rate = min(MAX_RATE, max(1.0, self._speed / (BABY_SPEED * 3)))
        self._phase += dt * rate

    def _dash_due(self, now: float, brain) -> bool:
        """빠르게 날기 시작 — 서 있기·대기 중(끌기·변신·앉기·걷기 아님), 떠다니며 옮기는 중 아님, 간격이 됨."""
        floor = getattr(brain, "floor", None)
        if not self.can_dash or floor is None or now < self._next_dash or self._target is not None or self._lift > 0:
            return False
        if brain.state == PERCH:
            return False
        if brain.state not in brain.STANDING_STATES or brain.state in WALKING:
            return False
        bx = brain.pos[0]
        self._dash_dir = 1 if bx < (floor.left + floor.right) / 2 else -1   # 모니터 가운데 기준 반대쪽으로
        self._dash_home = self.x - bx
        self.dash, self.facing_left = "out", self._dash_dir < 0
        return True

    def _tick_dash(self, now: float, dt: float, brain) -> None:
        """out: 한 방향으로 화면 끝 밖까지 → away: 안 보임 → in: 베르타 쪽 끝에서 같은 방향으로 들어와 곁 자리에서 멈춤."""
        floor, bx, d = brain.floor, brain.pos[0], self._dash_dir
        if self.dash == "away":
            if now < self._dash_back:
                return
            self.dash, self.visible = "in", True
            self.x = floor.left - DASH_MARGIN if d > 0 else floor.right + DASH_MARGIN
        self.visible, self.facing_left = True, d < 0
        self._phase += dt * DASH_RATE
        if self.dash == "out":
            self.x += d * DASH_OUT * dt
            if (self.x - floor.right if d > 0 else floor.left - self.x) >= DASH_MARGIN:
                self.dash, self.visible = "away", False
                self._dash_back = now + self._uniform(*DASH_AWAY)
            return
        home = bx + self._dash_home   # 날아가는 동안 베르타가 움직였으면 그때 곁
        if (home - self.x) * d <= DASH_IN * dt:   # 닿음(곁 자리가 들어온 끝보다 뒤인 드문 경우도 곁 자리로)
            self.x = home
            self.dash, self._target = None, None
            self._next_dash = now + self._uniform(*DASH_GAP)
            self._next_wander = now + self._uniform(*BABY_DRIFT_GAP)
            self._phase = 0.0
            return
        self.x += d * DASH_IN * dt

    def settled_at(self, x: float) -> bool:
        """그 자리에 뛰기를 마치고(착지 장까지) 멈춰 영상 알과 같은 쪽을 봄 — 앉아서 알 쓰다듬기 시작."""
        return self._target is None and self.state == "stop" and abs(self.x - x) < 0.5 and not self.facing_left

    def arrived(self, brain) -> bool:
        """끌기 시작 때 발치 오른쪽 자리에 닿았는지."""
        return self._target is None and abs(self.x - (brain.pos[0] + self.spot)) < 3.0


def hop_frames(spec) -> tuple:
    """frames.json eggHop [첫 장, 끝 장](짝수 원본 장 번호) → 뜀 고리 장 이름, 잘못되면 기본 HOP."""
    ok = (isinstance(spec, (list, tuple)) and len(spec) == 2 and all(isinstance(v, int) and not isinstance(v, bool) for v in spec)
          and 0 <= spec[0] < spec[1] <= 94 and spec[0] % 2 == 0 and spec[1] % 2 == 0)
    return tuple(f"egg_{i}" for i in range(spec[0], spec[1] + 1, 2)) if ok else HOP
