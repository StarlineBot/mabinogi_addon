"""알바 도우미(docs/part-time-job-helper-spec.md 12-18) — 코스·NPC 시간표·교환표·보상 시세 계산(화면 없음).

코드 → 동작:
- JOBS: 코스에 나오는 NPC의 마을·알바·보고 시작·받기 끝(한국 위키 반영 시간표, 에린 시각 '시').
- COURSE_GROUPS: 알바 탭 왼쪽 묶음 셋·코스 10개(이름은 사용자 12-18 확정). 코스는 (NPC, 덧붙임) 차례.
- REWARDS: 알바 포인트 교환표(사용자 12-17 그림을 옮김, 108개) — 가게·표 이름·경매장 이름 후보·개수·포인트.
- price_reward: 경매장 매물 목록 → 그 개수를 싼 매물부터 사는 값 ÷ 포인트 = pt당 골드(장난 매물은 거름).
  네트워크는 여기서 하지 않는다(화면이 백그라운드에서 market.auction으로 가져와 넘김).
"""
from __future__ import annotations

from dataclasses import dataclass

DEADLINE = "23:00"   # 모든 알바 보고 마감(에린)
THIN_STOCK = 100     # 매물 총개수가 이보다 적으면 '팔면 값이 내려가요'
SPOOF_RATIO = 5      # 가장 싼 3건 개당 값의 가운데 값보다 이 배수 넘게 싼 매물은 장난 매물로 뺌


@dataclass(frozen=True)
class Job:
    npc: str
    town: str
    job: str       # 알바(장소) 이름 — 화면 표기
    report: int    # 보고 시작(에린 시)
    take_end: int  # 받기 끝(에린 시)
    note: str = ""  # 보고 칸 덧붙임(게임 위 표시)

    @property
    def kind(self) -> str:
        """같은 종류는 에린 하루 한 번(의류점 = 옷가게)."""
        return KIND_ALIAS.get(self.job, self.job)


KIND_ALIAS = {"옷가게": "의류점"}

_JOB_ROWS = (
    ("마누스", "던바튼", "힐러의 집", 9, 15), ("에반", "던바튼", "관청", 9, 16), ("발터", "던바튼", "잡화점", 9, 19),
    ("스튜어트", "던바튼", "도서관", 11, 19, "책 2권↑ 13"), ("시몬", "던바튼", "의류점", 12, 16),
    ("글리니스", "던바튼", "식료품점", 14, 21), ("아이라", "던바튼", "서점", 15, 20), ("크리스텔", "던바튼", "성당", 16, 21),
    ("네리스", "던바튼", "무기점", 17, 22),
    ("아그네스", "이멘 마하", "힐러의 집", 9, 15), ("갈빈", "이멘 마하", "잡화점", 9, 19), ("델", "이멘 마하", "꽃집", 10, 16),
    ("네일", "이멘 마하", "음악상점", 12, 15), ("엘레노아", "이멘 마하", "옷가게", 12, 19), ("레리", "이멘 마하", "인형 가게", 16, 20),
    ("피르아스", "티르코네일", "여관", 9, 19), ("데이안", "티르코네일", "근교 양치기", 9, 19), ("퍼거스", "티르코네일", "대장간", 13, 19),
    ("한스", "타라", "거리의 화가", 9, 16), ("코렌틴", "타라", "법황청", 14, 20), ("리리스", "타라", "마창대회장", 15, 21),
    ("아이바", "탈틴", "연금술사의 집", 14, 21), ("콜헨", "탈틴", "성당", 16, 21),
    ("아스콘", "카브 항구", "등대", 19, 23),
    ("몬트", "벨바스트", "은행", 10, 14), ("베리", "벨바스트", "주점", 14, 22),
    ("숀", "반호르", "채굴장", 15, 23),
)
JOBS: dict[str, Job] = {row[0]: Job(*row) for row in _JOB_ROWS}


@dataclass(frozen=True)
class Step:
    job: Job
    take_note: bool = False  # 받기 마감이 빠듯한 곳 → '(받기 N까지)'

    @property
    def job_text(self) -> str:
        return f"{self.job.job} (받기 {self.job.take_end}까지)" if self.take_note else self.job.job

    @property
    def report_text(self) -> str:
        return f"{self.job.report:02d}" + (f" ({self.job.note})" if self.job.note else "")


@dataclass(frozen=True)
class Course:
    name: str
    detail: str
    steps: tuple[Step, ...]


def _course(name: str, detail: str, npcs: str) -> Course:
    """npcs: 공백으로 나눈 NPC 이름, 끝에 '!'를 붙이면 받기 마감 덧붙임."""
    steps = []
    for token in npcs.split():
        steps.append(Step(JOBS[token.rstrip("!")], token.endswith("!")))
    return Course(name, detail, tuple(steps))


_DUNBARTON_9 = "마누스 에반 발터 스튜어트 시몬 글리니스 아이라 크리스텔 네리스"
COURSE_GROUPS: tuple[tuple[str, tuple[Course, ...]], ...] = (
    ("가볍게 — 마을 하나", (
        _course("5회 · 던바튼 아침", "07→12시 · 7분 30초", "마누스 에반 발터 스튜어트 시몬"),
        _course("5회 · 이멘 마하 아침", "07→12시 · 7분 30초", "아그네스 갈빈 델 네일! 엘레노아"),
        _course("5회 · 던바튼 오후", "12시 넘어 · 8분쯤", "글리니스 아이라 크리스텔 네리스 발터!"),
        _course("9회 · 던바튼 한 바퀴", "07→17시 · 15분", _DUNBARTON_9),
    )),
    ("부지런히 — 티르코네일·던바튼", (
        _course("10회 · 빠르게", "07→16시 · 13분 30초",
                "피르아스 데이안 마누스 에반 발터 스튜어트 시몬 글리니스 아이라 크리스텔"),
        _course("10회 · 여유 있게", "07→17시 · 15분", "피르아스 " + _DUNBARTON_9),
    )),
    ("알바왕 — 여러 마을", (
        _course("15회 · 티르코네일 출발", "여섯 마을",
                "피르아스 데이안 발터 에반 스튜어트 델 네일! 코렌틴 시몬 글리니스 아이라 네리스 아이바 콜헨 아스콘"),
        _course("15회 · 타라 출발", "여섯 마을",
                "한스 데이안 피르아스 마누스 발터 시몬 스튜어트 글리니스 아이라 델 레리 코렌틴 아이바 콜헨 아스콘"),
        _course("23회 · 여덟 마을", "여덟 마을",
                "한스 발터 마누스 에반 몬트! 스튜어트 시몬 피르아스 퍼거스 데이안 네일! 델! 레리 아이바 "
                "글리니스 아이라 크리스텔 네리스 숀 코렌틴 리리스 베리 아스콘"),
    )),
)
COURSES: dict[str, Course] = {c.name: c for _, group in COURSE_GROUPS for c in group}
DEFAULT_COURSE = "9회 · 던바튼 한 바퀴"


def overlay_markdown(course: Course) -> str:
    """게임 위 표시(메모 오버레이) 내용 — 마을은 바뀌는 줄에만."""
    rows = [f"### 알바도우미 · {course.name}", "", "| # | 마을 | NPC | 알바 | 보고 |", "|---|---|---|---|---|"]
    town = None
    for i, step in enumerate(course.steps, 1):
        shown = step.job.town if step.job.town != town else ""
        town = step.job.town
        rows.append(f"| {i} | {shown} | {step.job.npc} | {step.job_text} | {step.report_text} |")
    return "\n".join(rows + ["", f"한 번에 하나 · 마감 {DEADLINE}"])


# ---- 교환표 ----
@dataclass(frozen=True)
class Reward:
    shop: str
    label: str
    names: tuple[str, ...]  # 경매장 이름 후보(앞부터), 비면 거래 안 됨
    count: int
    points: int


_REWARD_ROWS = (
    ("힐러의 집", "생명력 300", ["생명력 300 포션"], 10, 70), ("힐러의 집", "마나 300", ["마나 300 포션"], 10, 70),
    ("힐러의 집", "스태 300", ["스태미나 300 포션"], 10, 70), ("힐러의 집", "생명력 500", ["생명력 500 포션"], 2, 60),
    ("힐러의 집", "마나 500", ["마나 500 포션"], 2, 60), ("힐러의 집", "스태 500", ["스태미나 500 포션"], 2, 60),
    ("힐러의 집", "온회포 500", ["완전 회복 포션 500", "회복 포션 500", "온전한 회복 포션 500"], 2, 80),
    ("힐러의 집", "온회포 1500", ["완전 회복 포션 1500", "회복 포션 1500", "온전한 회복 포션 1500"], 2, 100),
    ("모험가(관청)", "종이학", ["종이학"], 100, 100), ("모험가(관청)", "다이아 5cm", ["다이아몬드"], 1, 80),
    ("잡화점", "거미줄", ["거미줄"], 10, 30), ("잡화점", "양털", ["양털"], 10, 30), ("잡화점", "별미 미끼통", ["별미 미끼통"], 300, 120),
    ("잡화점", "대어 낚시용 미끼통", ["대어 낚시용 미끼통"], 300, 190), ("잡화점", "중형 미끼통", ["중형 미끼통"], 500, 180),
    ("여관", "얇은 가죽 구두", ["얇은 가죽 구두"], 1, 100), ("여관", "캠프킷", ["캠프 키트", "캠프킷"], 1, 180),
    ("여관", "고급향초", ["고급 향초", "고급향초"], 1, 80), ("여관", "최고급향초", ["최고급 향초", "최고급향초"], 1, 110),
    ("대장간", "철판", ["철판"], 4, 80), ("대장간", "동판", ["동판"], 4, 100), ("대장간", "은판", ["은판"], 4, 120),
    ("대장간", "금판", ["금판"], 4, 140), ("대장간", "미스릴판", ["미스릴판"], 4, 180), ("대장간", "철봉", ["철봉"], 1, 90),
    ("대장간", "동봉", ["동봉"], 1, 110), ("대장간", "금봉", ["금봉"], 1, 150), ("대장간", "미스릴봉", ["미스릴봉"], 1, 180),
    ("일반(양치기)", "대못", ["대못"], 10, 60), ("일반(양치기)", "거미줄", ["거미줄"], 10, 40), ("일반(양치기)", "양털", ["양털"], 10, 40),
    ("일반(양치기)", "수제붕대", ["수제 붕대", "수제붕대"], 10, 60), ("일반(양치기)", "고수붕", ["고급 수제 붕대", "고수붕"], 10, 150),
    ("일반(양치기)", "최수붕", ["최고급 수제 붕대"], 3, 180), ("일반(양치기)", "고급양털", ["고급 양털"], 10, 40),
    ("일반(양치기)", "포근한 털가죽", ["포근한 털가죽"], 1, 90),
    ("의류점", "매듭끈", ["매듭끈"], 5, 150), ("의류점", "굵은 실뭉치", ["굵은 실뭉치"], 5, 60), ("의류점", "가는 실뭉치", ["가는 실뭉치"], 5, 60),
    ("의류점", "고급 실크", ["고급 실크"], 2, 100), ("의류점", "최고급 실크", ["최고급 실크"], 2, 160), ("의류점", "고급 옷감", ["고급 옷감"], 2, 100),
    ("의류점", "차가운 실", ["차가운 실"], 1, 360), ("의류점", "튼튼한 고리", ["튼튼한 고리"], 1, 400),
    ("마법학교", "힐링 원드", ["힐링 원드"], 1, 120), ("마법학교", "트리니티 스태프", ["트리니티 스태프"], 1, 120),
    ("마법학교", "마법가루", ["마법가루", "마법 가루"], 1, 20), ("마법학교", "츕챈", ["츄챈", "츕챈"], 1, 40),
    ("마법학교", "복원의 가루", ["복원의 가루"], 1, 150),
    ("식료품점", "밀가루", ["밀가루"], 1, 40), ("식료품점", "보리가루", ["보리가루"], 1, 40),
    ("식료품점", "무지개송어", ["무지개 송어", "무지개송어"], 1, 40), ("식료품점", "색 조미료", ["색 조미료"], 1, 300),
    ("채굴장", "광산 통행증", ["수상한 광산 통행증"], 1, 180), ("채굴장", "악광조", ["악마의 광석 조각"], 5, 250),
    ("채굴장", "철괴", ["철괴"], 10, 150), ("채굴장", "동괴", ["동괴"], 10, 160), ("채굴장", "은괴", ["은괴"], 10, 180),
    ("채굴장", "금괴", ["금괴"], 10, 210), ("채굴장", "미괴", ["미스릴괴"], 10, 250), ("채굴장", "철광조", ["철광석 조각"], 10, 30),
    ("채굴장", "동광조", ["동광석 조각"], 10, 40), ("채굴장", "은광조", ["은광석 조각"], 10, 60),
    ("채굴장", "금광조", ["금광석 조각"], 10, 80), ("채굴장", "미광조", ["미스릴광석 조각"], 10, 150),
    ("꽃가게", "농장씨앗", ["농장 씨앗", "농장씨앗"], 2, 100), ("꽃가게", "네잎클로버", ["네잎 클로버"], 1, 70),
    ("꽃가게", "싱싱한 풀", ["싱싱한 풀"], 10, 40),
    ("인형공방", "쥬얼드 핸들", ["쥬얼드 핸들"], 1, 90), ("인형공방", "500포", ["500포"], 1, 40), ("인형공방", "질긴 실", ["질긴 실"], 2, 60),
    ("인형공방", "질긴 끈", ["질긴 끈"], 2, 120), ("인형공방", "완벽수리도구", ["완벽한 수리 도구", "완벽 수리 도구"], 1, 180),
    ("인형공방", "고급수리도구", ["고급 수리 도구"], 10, 100),
    ("서점", "마법의 잉크", ["마법의 잉크"], 1, 120), ("서점", "마법의 깃털펜", ["마법의 깃털펜"], 2, 100),
    ("서점", "마법의 양피지", ["마법의 양피지"], 2, 100), ("서점", "생기 있는 깃털", ["생기 있는 깃털"], 10, 120),
    ("서점", "부드러운 양피지", ["부드러운 양피지"], 10, 30),
    ("성당", "축포", ["축복의 포션"], 2, 55),
    ("무기점", "에르그 경험치 15000", [], 1, 300),
    ("음악상점", "악보 1000", ["알바 악보 1000", "악보 1000"], 1, 120), ("음악상점", "악보 2000", ["알바 악보 2000", "악보 2000"], 1, 180),
    ("마창", "벌꿀드링크", ["벌꿀 드링크", "벌꿀드링크"], 1, 120), ("마창", "벌집", ["벌집"], 1, 60),
    ("마창", "로열젤리", ["로열 젤리", "로열젤리"], 1, 20), ("마창", "붉은색 정리 상자", ["붉은색 정리 상자"], 1, 200),
    ("등대", "나무판", ["나무판"], 1, 120), ("등대", "나무장작", ["나무장작"], 10, 40), ("등대", "중장작", ["중급 나무장작", "중장작"], 10, 90),
    ("연금술사의 집", "아라트의 열매", ["아라트의 열매"], 1, 40), ("연금술사의 집", "에코스톤 각성제", ["에코스톤 각성제"], 1, 300),
    ("연금술사의 집", "펫 에센셜 오일", ["펫 에센셜 오일"], 1, 40), ("연금술사의 집", "타오르는 불꽃 결정", ["타오르는 불꽃 결정"], 1, 70),
    ("은행", "팔리아스의 조각", ["팔리아스의 조각"], 1, 80),
    ("거리의 화가", "염료", ["염료"], 1, 120), ("거리의 화가", "밀랍", ["밀랍"], 4, 60),
    ("법황청", "성화", ["성화"], 1, 55),
    ("주점", "색조미료", ["색 조미료"], 1, 300), ("주점", "합주 인챈", ["합주 인챈트 스크롤"], 1, 100),
    ("주점", "실로폰 음판 상자", ["실로폰 음판 상자"], 1, 360), ("주점", "벨바 악기 상자", ["벨바스트 악기 상자"], 1, 100),
    ("벨바 은행", "낭농 작은나무", ["낭만 농장 작은 나무"], 1, 180), ("벨바 은행", "낭농펜스 4종", ["낭만 농장 펜스"], 1, 60),
)
REWARDS: tuple[Reward, ...] = tuple(Reward(s, label, tuple(names), c, p) for s, label, names, c, p in _REWARD_ROWS)

# 코스 알바(장소) → 교환표 가게(기획 12-18). 은행은 코스에 벨바스트 몬트만 → 벨바 은행.
SHOP_OF_JOB = {
    "힐러의 집": "힐러의 집", "관청": "모험가(관청)", "잡화점": "잡화점", "여관": "여관", "근교 양치기": "일반(양치기)",
    "의류점": "의류점", "옷가게": "의류점", "도서관": "마법학교", "식료품점": "식료품점", "채굴장": "채굴장",
    "꽃집": "꽃가게", "인형 가게": "인형공방", "서점": "서점", "성당": "성당", "무기점": "무기점", "음악상점": "음악상점",
    "마창대회장": "마창", "등대": "등대", "연금술사의 집": "연금술사의 집", "대장간": "대장간", "거리의 화가": "거리의 화가",
    "법황청": "법황청", "주점": "주점", "은행": "벨바 은행",
}


def shop_rewards(shop: str) -> list[Reward]:
    return [r for r in REWARDS if r.shop == shop]


def course_shops(course: Course) -> list[str]:
    """고른 코스의 가게(같은 이름은 한 번, 코스 차례)."""
    shops: list[str] = []
    for step in course.steps:
        shop = SHOP_OF_JOB[step.job.job]
        if shop not in shops:
            shops.append(shop)
    return shops


# ---- 시세 ----
@dataclass(frozen=True)
class Price:
    reward: Reward
    name: str                 # 보여 줄 이름(찾은 경매장 이름, 없으면 첫 후보·표 이름)
    per_point: int | None     # pt당 골드(반올림), None = 시세 없음
    stock: int = 0            # 거른 뒤 매물 총개수
    failed: bool = False      # 조회 자체 실패(네트워크 등)

    @property
    def note(self) -> str:
        if self.per_point is not None and self.stock < THIN_STOCK:
            return f"매물 {self.stock}개 — 팔면 값이 내려가요"
        return ""

    @property
    def label(self) -> str:
        """코스 표 '추천 보상' 칸: 개수가 둘 이상이면 'x10'."""
        return self.name + (f" x{self.reward.count}" if self.reward.count > 1 else "")


def listings_of(items, name: str) -> list[tuple[int, int]]:
    """API 매물 → 이름이 정확히 같은 것만 (개당 값, 개수), 싼 순."""
    out = []
    for it in items or ():
        unit = it.get("auction_price_per_unit")
        if it.get("item_display_name") == name and type(unit) is int and unit > 0:
            count = it.get("item_count")
            out.append((unit, count if type(count) is int and count > 0 else 1))
    return sorted(out)


def drop_spoofs(listings: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """가장 싼 3건 개당 값의 가운데 값보다 SPOOF_RATIO배 넘게 싼 매물을 뺌(동봉 9골드 같은 장난 매물)."""
    if not listings:
        return []
    cheapest = sorted(unit for unit, _ in listings)[:3]
    middle = cheapest[len(cheapest) // 2]
    return [(unit, count) for unit, count in listings if unit * SPOOF_RATIO >= middle]


def buy_cost(listings: list[tuple[int, int]], need: int) -> int | None:
    """need개를 싼 매물부터 사는 값, 모자라면 None."""
    cost = 0
    for unit, count in sorted(listings):
        take = min(count, need)
        cost += unit * take
        need -= take
        if need <= 0:
            return cost
    return None


class NotListed(Exception):
    """경매장에 없는 이름(API 400)."""


def price_reward(reward: Reward, fetch) -> Price:
    """fetch(name) → 매물 dict 목록(없는 이름이면 NotListed). 후보 이름을 차례로, 매물이 있는 첫 이름으로 계산."""
    shown = reward.names[0] if reward.names else reward.label
    for name in reward.names:
        try:
            items = fetch(name)
        except NotListed:
            continue
        except Exception:  # noqa: BLE001 — 한 보상 실패가 다른 보상을 막지 않게
            return Price(reward, shown, None, failed=True)
        listings = drop_spoofs(listings_of(items, name))
        if not listings:
            continue
        cost = buy_cost(listings, reward.count)
        stock = sum(count for _, count in listings)
        return Price(reward, name, None if cost is None else round(cost / reward.points), stock)
    return Price(reward, shown, None)


def rank(prices: list[Price]) -> list[Price]:
    """pt당 골드 높은 순, 시세 없는 것은 원래 차례로 뒤에."""
    has = sorted((p for p in prices if p.per_point is not None), key=lambda p: -p.per_point)
    return has + [p for p in prices if p.per_point is None]
