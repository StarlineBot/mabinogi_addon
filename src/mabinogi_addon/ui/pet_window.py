"""화면을 돌아다니는 SD 펫 창(docs/character-pet-spec.md 2절) — 그리기·마우스만, 동작 판단은 character/brain.py.

코드 → 런타임 동작 → 시스템 영향
- 투명·테두리 없는·맨 위·작업 표시줄에 안 뜨는(Tool) 창 하나. 포커스를 가져가지 않는다(게임 입력을 뺏지 않게).
- 화면 판독 캡처에서 항상 뺀다(overlay_capture.OVERLAYS 'PetWindow') — 빠지면 버프·디버프 판독 화면에 펫이 찍혀 판독이 틀어진다.
- 0.05초마다 brain.tick → 창 위치를 발 밑 가운데에 맞추고 다시 그림. 투명한 칸은 Windows가 클릭을 통과시켜
  캐릭터 그림 위 클릭만 받는다(per-pixel 알파 창).
- 키보드는 읽지 않는다(명세 5절). 창·커서를 건드리지 않는다.
"""
from __future__ import annotations

import logging
import math
import time
from collections import OrderedDict
from collections.abc import Mapping

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QWidget

from .. import paths
from ..character import brain as brain_mod
from ..character import egg as egg_mod
from ..character import floor_space

_log = logging.getLogger(__name__)
PROBE_AFTER = (0.0, 0.5, 2.0, 5.0)   # 포그라운드·게임 앞/뒤가 바뀐 뒤 펫 창 상태를 남길 때(초) — QA 11-28·29 알트탭 사라짐 조사
COVER_CHECK = 1.0      # 펫 가운데가 다른 창에 가렸는지 보는 주기(초)
COVER_REPEAT = 10.0    # 가려진 채 이어지면 이만큼마다 한 번만 기록

FRAME_DIR_H = 285            # 저장 프레임의 서 있는 키(scripts/build_dare_frames.py STAND_H)
WIN_W = 300                  # 창 폭(가장 넓은 프레임 + 말풍선 여유)
BUBBLE_H = 74                # 머리 위 말풍선 자리
MAX_SCALE = 1.2              # 캐릭터 그리기 배율(Profile.scale — Starline 1.15) — 기본 창 높이를 이만큼 키워 둠
SCALE_CAP = 1.5              # 그리기 배율 상한(베르타 1.28 — 서 있기 상자 585, 창은 frames.json extent로 키움)
WIN_H = round(brain_mod.FIGURE_H * MAX_SCALE) + BUBBLE_H + 40
FOOT = 6                     # 창 아래에서 발 밑까지
TELEPORT_DIR = paths.resource_dir() / "effects" / "teleport"   # 순간이동 효과(scripts/build_teleport_effect)
EFFECTS_DIR = paths.resource_dir() / "effects"   # 모션 뒤 효과 묶음(Starline 한 손 마법 — scripts/build_magic_effect)
BUBBLE_SECONDS = 4.5
MORE_SECONDS = 30.0          # 여러 줄 대사(▼ — 누르면 다음 줄)는 이만큼 떠 있음(퀘스트 8절, 지나도 다음에 누르면 이어서)
NOTE_PX = 11                 # 퀘스트 진행 글(말풍선 아래 작은 회색 글)
NOTE_COLOR = "#8a8f98"
BUTTON_H = 26                 # 말풍선 안 버튼 높이
MARK_GAP = 4                 # 퀘스트 표시(! ?) 꼬리 끝 ~ 머리끝
MARK_PAD = 8                     # 머리 위 표시 누르는 자리 여유(px)
DX_STEP = 14.0             # 창 안에서 그림 자리가 한 번에 바뀌는 최대(논리 px — 화면 끝에 기대는 캐릭터)
TICK_MS = 50
FRONT_CHECK = 0.25           # 게임 앞/뒤 판정 주기(초)
BLOCK_CHECK = 1.0            # 보이는 게임 화면(진짜 창모드) 다시 구하는 주기(초) — 게임이 포그라운드가 아닐 때만


LAZY_OVER = 150      # 이보다 장이 많은 캐릭터(Starline 영상판 350장, 11-27)는 늘 쓰는 장만 미리 읽고 나머지는 그때그때
LAZY_KEEP = 40       # 화면 크기로 줄인 장을 늘 쓰는 동작 말고 이만큼만 들고 있음(한 동작 30장 + 여유)
LAZY_ORIGINALS = 6   # 원본(저장 크기) 장은 줄이는 동안만 — 원본 크기 그림(Starline 서기 키 약 520, 11-27)은 장당 약 0.7MB
WARM_WINGS = 6       # 변신 미리 읽기: 연기 전부 + 용 날갯짓 첫 장 몇 장(QA 12-06 — 연기 첫 그리기 65~87ms/장이 놓는 순간 렉)
PINNED = ("stand", "walk", "talk", "talk_end", "egg_hop", "egg_settle", "egg_stop")   # 화면용 장을 늘 들고 있는 동작(알은 늘 보임)


class LazyFrames(Mapping):
    """{이름: QImage} — 이름·경로는 다 알고, 그림은 처음 쓸 때 읽음(원본은 최근 몇 장만). 펫 창은 화면 크기로 줄인 장을
    캐시하고(늘 쓰는 동작 pinned는 안 버림) 크기·기준점은 meta로 — 원본을 오래 들고 있지 않음. 한 장 읽기 ≈ 2ms.
    frame_h = 저장 그림의 서 있는 키(frames.json standH, 없으면 FRAME_DIR_H) — 앱은 이 키에서 한 번만 줄여 그림."""

    def __init__(self, paths_by_name: dict, anchors: dict, pinned: set, keep: int = LAZY_ORIGINALS,
                 frame_h: float = 0.0, draw_scale: dict | None = None, extra: dict | None = None,
                 draw_scale_x: dict | None = None) -> None:
        self._paths = dict(paths_by_name)
        self._anchors = anchors
        self.pinned = set(pinned) & set(self._paths)
        self.frame_h = frame_h or FRAME_DIR_H
        self.draw_scale = dict(draw_scale or {})   # 동작(이름 앞부분) → 그리기 배율(frames.json drawScale)
        self.draw_scale_x = dict(draw_scale_x or {})   # 동작 → 가로만 그리기 배율(frames.json drawScaleX, 레나 12-15)
        self.extra = dict(extra or {})             # frames.json 베르타 값(release·grab·eggSpot·extent — _extra)
        self._keep = keep
        self._recent: OrderedDict[str, QImage] = OrderedDict()
        self._meta: dict[str, tuple[int, int, str]] = {}

    def _read(self, name: str) -> QImage | None:
        path = self._paths[name]
        if path.suffix == ".webp":   # OpenCV로(빌드에 Qt webp 플러그인이 없어도 읽힘) — BGRA = QImage ARGB32(리틀 엔디언)
            import cv2

            from .. import image_io
            data = image_io.imread(path, cv2.IMREAD_UNCHANGED)
            if data is None or data.ndim != 3 or data.shape[2] != 4:
                return None
            h, w = data.shape[:2]
            image = QImage(data.data, w, h, w * 4, QImage.Format.Format_ARGB32).copy()
        else:
            image = QImage(str(path))
        if image.isNull():
            return None
        if name in self._anchors:
            image.setText("anchor", "{},{}".format(*self._anchors[name]))
        self._meta[name] = (image.width(), image.height(), image.text("anchor"))
        return image

    def meta(self, name: str) -> tuple[int, int, str] | None:
        """(폭, 키, 기준점 글) — 한 번 읽으면 원본을 버려도 남음."""
        if name not in self._meta and self.get(name) is None:
            return None
        return self._meta[name]

    def __getitem__(self, name: str) -> QImage:
        if name in self._recent:
            self._recent.move_to_end(name)
            return self._recent[name]
        if name not in self._paths:
            raise KeyError(name)
        image = self._read(name)
        if image is None:
            raise KeyError(name)
        self._recent[name] = image
        while len(self._recent) > self._keep:
            self._recent.popitem(last=False)
        return image

    def __contains__(self, name) -> bool:
        return name in self._paths

    def __iter__(self):
        return iter(self._paths)

    def __len__(self) -> int:
        return len(self._paths)

    def loaded(self) -> set[str]:
        return set(self._recent)


def frame_file(folder, name: str):
    """그 장 파일 — PNG, 없으면 WebP(Starline 영상판, 11-27). 둘 다 없으면 None."""
    for ext in (".png", ".webp"):
        path = folder / f"{name}{ext}"
        if path.is_file():
            return path
    return None


def _outfit_dir(folder: str, outfit: str):
    path = paths.resource_dir() / "characters" / folder / "outfits" / outfit if outfit else None
    return path if path is not None and path.is_dir() else None


def video_outfit(folder: str, outfit: str) -> bool:
    """착장 폴더가 영상판 한 벌인지(frames.json에 standH — 기본 옷 영상과 같은 장 이름·놓는 자리, 다래 프릴 잠옷 기획 11-30)."""
    path = _outfit_dir(folder, outfit)
    return path is not None and _frame_h(path) > 0


def dressed(folder: str, outfit: str) -> bool:
    """예전 시트 착장 그림을 입는지(그 옷 폴더가 있고 영상판 한 벌이 아님) — 영상판 캐릭터(다래)는 그때 예전 시트 프로필·모션
    (brain.profile_for). 영상판 착장(video_outfit)은 기본 옷과 같은 영상 프로필·모션에 그 옷 폴더 그림."""
    return _outfit_dir(folder, outfit) is not None and not video_outfit(folder, outfit)


def staged(folder: str, outfit: str) -> bool:
    """베르타 알 단계 세트를 쓰는지 — 세트가 있는 캐릭터이고 몸이 기본 그림으로 나올 때(옷을 안 입었거나 카드만 있는 옷,
    12-09 QA: ♥300 니트·금빛 드레스를 고르면 새끼 용이 알로 돌아가던 것 — 옷 폴더에 card.png뿐). 옷 SD 장이 있으면 그 옷 그림."""
    from ..character import egg_stages
    if folder not in egg_stages.SETS:
        return False
    path = _outfit_dir(folder, outfit)
    return path is None or not any(f.stem != "card" for f in [*path.glob("*.webp"), *path.glob("*.png")])


def load_frames(folder: str, profile: brain_mod.Profile | None = None, outfit: str = "", stage: int = 0) -> Mapping[str, QImage]:
    """그 캐릭터 동작에 쓰는 프레임만 읽는다(assets/characters/<폴더>/<이름>.png).
    stage(호감도 구간): 베르타 알 단계 세트(character/egg_stages) — 그 구간 세트 폴더에 있는 장은 원본 대신(같은 이름·놓는 자리).
    outfit(착장 key)이면 outfits/<key>/<이름>.png를 먼저 — 없는 프레임은 기본 옷 그대로(착장 SD는 아직 없음, 기획 11-25).
    영상판 캐릭터(다래, 기획 11-28)가 착장을 입으면 그 옷 폴더 그림만(예전 시트 한 벌 — 기본 옷 영상 장과 섞지 않음)."""
    base = paths.resource_dir() / "characters" / folder
    wearing = dressed(folder, outfit)
    dressed_dir = base / "outfits" / outfit if wearing else None   # SD 없는 옷 = 기본 그대로
    if wearing and folder in brain_mod.SHEET_PROFILES:
        base, dressed_dir = dressed_dir, None   # 크기(frames.json)·놓는 자리(anchors.json)도 옷 폴더 것(없음 = 예전 기준)
    elif video_outfit(folder, outfit):
        base = base / "outfits" / outfit   # 영상판 착장: 장 이름·크기·놓는 자리 모두 옷 폴더(기본 옷 장과 섞지 않음)
    profile = profile or brain_mod.profile_for(folder, wearing)
    out = {}
    names = {name for frames, _times, _loop in profile.anims.values() for name in frames}
    from ..character import motions
    motion_names = motions.frame_names(folder, wearing)   # 호감도 모션 — 입은 옷 폴더에 있는 것만(기본 옷 모션으로 대신하지 않음)
    anchors = _anchors(base)
    from ..character import egg_stages
    use_sets = staged(folder, outfit)
    chosen = egg_stages.set_dir(folder, stage, paths.resource_dir() / "characters") if use_sets else None
    anchors.update(egg_stages.anchors_over(chosen))
    sets = egg_stages.chain(chosen)   # 고른 세트 → 아래 단계 세트(없는 장은 아래에서, 그래도 없으면 원본)
    for where in sets:   # 세트에만 있는 장(♥300 새끼 용 N3 날갯짓 baby_* — 프로필 동작 표에는 없음)
        names |= {p.stem for p in where.glob("*.webp")}
    if len(names | motion_names) > LAZY_OVER:
        found = {}
        for name in sorted(names | motion_names):
            path = frame_file(dressed_dir, name) if dressed_dir is not None else None
            path = next((f for f in (frame_file(where, name) for where in sets) if f is not None), None) or path or frame_file(base, name)
            if path is None or (name in motion_names and dressed_dir is not None and path.parent != dressed_dir):
                continue
            found[name] = path
        pinned = {n for state in PINNED if state in profile.anims for n in profile.anims[state][0]}
        extra = _extra(base)
        if use_sets:   # 이 세트 그림에 알이 들어 있는지(끌기·용 동안 따라다니는 알 숨김) + 어느 세트인지(구간이 바뀌면 다시 만들지)
            for where in reversed(sets):   # 세트가 정한 잡는 자리·놓을 때 이음·창 크기·알 뜀 고리(높은 세트가 이김)
                extra.update(_extra(where))
            extra.update(holdsEgg=egg_stages.holds_egg(base, chosen), stageSet=chosen.name if chosen is not None else "")
        return LazyFrames(found, anchors, pinned, frame_h=_frame_h(base), draw_scale=_draw_scale(base), extra=extra,
                          draw_scale_x=_draw_scale(base, "drawScaleX"))
    for name in sorted(names | motion_names):
        path = dressed_dir / f"{name}.png" if dressed_dir is not None and (dressed_dir / f"{name}.png").is_file() else base / f"{name}.png"
        if name in motion_names and dressed_dir is not None and path.parent != dressed_dir:
            continue
        image = QImage(str(path))
        if not image.isNull():
            if name in anchors:  # 프레임별 그리기 오프셋(저장 px) — 예: 이안 떨어지기 두 장의 머리 위치 맞춤
                image.setText("anchor", "{},{}".format(*anchors[name]))
            out[name] = image
    return out


def _frame_h(base) -> float:
    """assets/characters/<폴더>/frames.json {"standH": 저장 그림 서 있는 키} — 없거나 잘못되면 0(= FRAME_DIR_H)."""
    import json

    try:
        value = json.loads((base / "frames.json").read_text(encoding="utf-8")).get("standH")
    except (OSError, ValueError, AttributeError):
        return 0.0
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and 100 <= value <= 2000 else 0.0


def _draw_scale(base, key: str = "drawScale") -> dict[str, float]:
    """frames.json {"drawScale": {동작 또는 장 이름: 배율}} — 원본 영상 자체가 서기보다 크게 찍힌 동작을 그릴 때만 맞춤(그림 파일은 그대로,
    Starline 착지 0.95 — 사용자 11-28 '내려놓은 뒤 서기로 바뀔 때 작아짐'). key="drawScaleX"는 가로만(레나 원본은 서기보다 가로로만
    넓게 찍힌 동작이 있음 — QA 12-15 '위아래로 길어짐'). 잘못된 값은 버림."""
    import json

    try:
        raw = json.loads((base / "frames.json").read_text(encoding="utf-8")).get(key, {})
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {k: float(v) for k, v in raw.items()
            if isinstance(k, str) and isinstance(v, (int, float)) and not isinstance(v, bool) and 0.5 <= v <= 2.0}


def _extra(base) -> dict:
    """frames.json 베르타 값(scripts/build_berta_video, 저장 px — 창이 화면 배율을 곱함): release [dx, dy](놓을 때 R12 끝 → R13 첫 장
    이음), grab [x, y](끌기 잡는 자리 = 알 위, 펫 발 기준), eggSpot(끌기 시작 때 알 자리), extent [가로 절반, 위](가장 큰 그림 — 창 크기).
    잘못된 값은 버림."""
    import json

    try:
        raw = json.loads((base / "frames.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}

    def num(v) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 5000

    out: dict = {}
    for key in ("release", "grab", "extent"):
        v = raw.get(key)
        if isinstance(v, list) and len(v) == 2 and all(num(x) for x in v):
            out[key] = (float(v[0]), float(v[1]))
    if num(raw.get("below")) and raw["below"] >= 0:   # 발 밑으로 늘릴 창 높이(저장 px — 베르타 연기)
        out["below"] = float(raw["below"])
    if num(raw.get("eggSpot")):
        out["eggSpot"] = float(raw["eggSpot"])
    if num(raw.get("leanRight")) and raw["leanRight"] > 0:   # 화면 끝에 기대는 그림의 발 → 끝(모나)
        out["leanRight"] = float(raw["leanRight"])
    tops = raw.get("headTop")
    if isinstance(tops, dict):   # 정수리 줄(장 위에서) — 양갈래가 머리 위로 솟는 장은 맨 윗 줄이 머리끝이 아님(모나)
        out["headTop"] = {str(n): float(v) for n, v in tops.items() if num(v) and v >= 0}
    feet = raw.get("wingFeet")
    if isinstance(feet, dict):   # 날갯짓 장 → 발이 놓는 자리보다 아래인 만큼(저장 px, 그리기 배율 전 — 착지 펑 높이)
        out["wingFeet"] = {str(n): float(v) for n, v in feet.items() if num(v) and 0 <= v < 1000}
    if isinstance(raw.get("eggHop"), list):   # 알 단계 세트 뜀 고리 장 [첫, 끝](egg.hop_frames)
        out["eggHop"] = list(raw["eggHop"])
    loop = raw.get("eggPetLoop")   # 앉아서 알 쓰다듬기 반복 구간 [시작, 끝](짝수 원본 장 번호) 또는 [시작, 끝, 1, 한 바퀴 초](홀수 장까지 — brain.egg_pet_indices)
    ints = isinstance(loop, list) and all(isinstance(v, int) and not isinstance(v, bool) for v in loop[:3])
    if ints and len(loop) == 2 and all(v % 2 == 0 for v in loop) and 0 < loop[0] < loop[1] <= 94:
        out["eggPetLoop"] = (loop[0], loop[1])
    elif (ints and len(loop) == 4 and loop[2] == 1 and 0 < loop[0] < loop[1] <= 94 and num(loop[3]) and not isinstance(loop[3], bool)
          and 0.5 <= loop[3] <= 4.0):
        out["eggPetLoop"] = (loop[0], loop[1], 1, float(loop[3]))
    return out


def _anchors(base) -> dict[str, tuple[float, float]]:
    """assets/characters/<폴더>/anchors.json {프레임: [dx, dy]} — 없거나 잘못되면 {}(발 밑 가운데 그대로). 한도 2000 저장 px(베르타 연기는 발 밑 ≈450)."""
    import json

    try:
        raw = json.loads((base / "anchors.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    if isinstance(raw, dict):
        for name, value in raw.items():
            if (isinstance(value, list) and len(value) == 2
                    and all(isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 2000 for v in value)):
                out[name] = (float(value[0]), float(value[1]))
    return out


def paint_follower(p: QPainter, rect: QRectF, small: QImage, flip: bool, tilt: float) -> None:
    """따라다니는 그림 한 장 — 가는 쪽으로 좌우 뒤집고, tilt(도)만큼 바닥 가운데를 축으로 기울임."""
    p.save()
    cx, bottom = rect.center().x(), rect.bottom()
    t = QTransform()
    t.translate(cx, bottom)
    if tilt:
        t.rotate(tilt)
    if flip:
        t.scale(-1, 1)
    t.translate(-cx, -bottom)
    p.setTransform(t, True)
    p.drawImage(rect, small)
    p.restore()


class FollowerWindow(QWidget):
    """펫 창 밖 바닥에 남은 따라다니는 그림(♥300 부화 뒤 끌기·용 동안 새끼 용이 제자리에서 기다림) — 클릭은 통과.
    펫 창과 같은 '항상 위·포커스 안 뺏음·캡처 제외' 창. 그림이 펫 창 안으로 돌아오면 숨김."""

    PAD = 12   # 기울일 때 모서리가 잘리지 않게

    def __init__(self, owner: QWidget) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput)
        from . import overlay_capture
        overlay_capture.watch(self)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        owner.destroyed.connect(self.deleteLater)
        self._image: QImage | None = None
        self._flip, self._tilt = False, 0.0
        self._box = QRectF()

    def show_at(self, x: float, y: float, w: float, h: float, image: QImage | None, flip: bool, tilt: float,
                lo: float | None = None, hi: float | None = None) -> None:
        """그림을 화면 (x, y, w, h)에 — lo~hi(펫이 있는 모니터 가로 범위)를 넘는 부분은 잘라 그림(QA 12-08 — 새끼 용 빠르게 날기가
        옆 모니터에 그려졌다 툭 사라지던 것). 다 넘으면 숨김."""
        pad = self.PAD
        left, right = round(x) - pad, round(x) + math.ceil(w) + pad
        x0 = left if lo is None else max(left, math.floor(lo))
        x1 = right if hi is None else min(right, math.ceil(hi))
        if x1 <= x0:
            self.hide()
            return
        self.setGeometry(x0, round(y) - pad, x1 - x0, math.ceil(h) + 2 * pad)
        self._image, self._flip, self._tilt = image, flip, tilt
        self._box = QRectF(left - x0 + pad, pad, math.ceil(w), math.ceil(h))   # 창 안 그림 자리(잘린 쪽은 창 밖)
        if not self.isVisible():
            self.show()
        self.update()

    def paintEvent(self, _event) -> None:
        if self._image is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        paint_follower(p, self._box, self._image, self._flip, self._tilt)
        p.end()


class PetWindow(QWidget):
    """펫 창. events 신호로 말풍선·호감도 처리할 사건을 넘긴다(컨트롤러가 받음)."""
    events = Signal(list)

    def __init__(self, brain: brain_mod.Brain, frames: Mapping[str, QImage], tint: str,
                 game_front=lambda: False, clock=time.monotonic, parent: QWidget | None = None,
                 outline: str | None = None, blocked=lambda: (), foreground=None, probe_api=None,
                 raise_front=None, boss=lambda: None, game_blocked=lambda: ()) -> None:
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        from . import overlay_capture
        overlay_capture.watch(self)  # 판독 캡처에서 빼기(다른 오버레이와 같음)
        overlay_capture.keep_pet_front(self)  # 미러링·오버레이보다 앞(커서 창보다는 뒤, 사용자 11-24)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.brain = brain
        self.frames = frames
        self._foot = FOOT + math.ceil(getattr(self.frames, "extra", {}).get("below", 0.0) * self._k())   # 창 아래 끝 → 발 밑
        self._ww, self._wh = self._window_size()   # 기본 300×342 — 베르타는 용(1.5배)까지 들어가게 키움
        self.setFixedSize(self._ww, self._wh)
        self._base_size = (self._ww, self._wh, self._foot)   # 평소 창(BIG_STATES 동안만 _big — _fit_big)
        self._big: tuple[int, int, int] | None = None
        self._is_big = False
        self._dx = 0.0                # 창 가운데 → 발(화면 끝에 기대는 캐릭터만, _step_dx)
        self._setup_extra()
        self.tint = QColor(tint)
        # 말풍선 바깥선(Starline 금 — 진한 메인색 테두리만으로는 어두운 화면에 묻힘). 흰색·없음이면 그리지 않음
        self.outline = QColor(outline) if outline and outline.lower() != "#ffffff" else None
        self._game_front = game_front
        self._clock = clock
        self._front = False
        self._front_checked = -1e9
        self._blocked_fn = blocked      # 보이는 게임 화면이 바닥과 겹치는 x 구간(진짜 창모드, QA 11-26)
        # 보스 체력바(기획 12-02): True 보임·False 없음·None 모름 — 게임 중 보스가 없으면 돌아다님. 그때 바닥은 게임 창을 빼지 않고
        # 화면 아래 전체, 단축바 자리를 알면 그 x 구간만 막음(game_blocked)
        self._boss_fn = boss
        self._game_blocked_fn = game_blocked
        self._boss_seen: bool | None = None   # 게임이 앞일 때 마지막으로 본 보스 상태
        self._roam_blocked: tuple | None = None
        self._blocked: tuple = ()
        self._blocked_checked = -1e9
        from ..system import pet_window_probe
        self._probe_api = probe_api     # 진단용 win32(테스트는 가짜) — 없으면 진짜(맥/리눅스는 없음)
        self._foreground = foreground or (lambda: pet_window_probe.foreground(self._probe_api))   # (hwnd, 제목, pid)
        self._fg_key: tuple | None = None
        # 맨 위 층으로 다시 올리기(QA 11-30 문의 90be82 — TOPMOST 비트는 켜졌는데 보통 창 아래로 밀려 '안 보임').
        # Windows만 SetWindowPos(HWND_TOPMOST, 포커스 안 뺏음 — system/zorder), 그 밖·테스트는 넘겨받은 함수.
        self._raise_front = raise_front or self._bring_to_front
        self._raised = 0              # 마지막 기록 뒤 다시 올린 횟수(기록은 10초에 한 번으로 묶음)
        self._raised_logged = -1e9
        self._fg_checked = -1e9
        self._cover_checked = -1e9
        self._cover_logged = -1e9
        self._covered = False
        self._hidden_logged = -1e9
        self._hidden = False
        self._probe_front: bool | None = None
        self._probes: list[tuple[float, float, str]] = []   # (남길 시각, 바뀐 뒤 몇 초, 무엇이 바뀜)
        self._fg_before = ""
        self._fg_now = ""
        self._bubble: tuple[str, float, float] | None = None   # (글, 나오기 시작, 사라질 때)
        self._waiting: list[tuple] = []   # 동작이 끝나길 기다리는 말풍선(say 인자, 온 순서 — 사용자 12-10)
        self._more = False            # 말풍선 끝 ▼(여러 줄 대사가 남음 — 누르면 다음 줄)
        self._note = ""               # 말풍선 아래 작은 회색 진행 글(퀘스트)
        self._buttons: tuple = ()     # 말풍선 안 버튼((키, 글자, 강조), …) — 고르는 부탁(미니게임 15-2절)
        self._quest = False           # 지금 말풍선이 퀘스트·이벤트·미니게임 부탁 말(누르면 다음 줄·닫힘, 다른 말이 덮지 않음, 사용자 12-29)
        self._button_rects: list[tuple[str, QRectF]] = []
        self._button_over: str | None = None
        from .quest_marks import QuestMarks
        self.marks = QuestMarks()     # 머리 위 퀘스트 표시 ! ?(말풍선이 없을 때만)
        self._mark_rect = QRectF()
        self._bubble_rect = QRectF()  # 마지막으로 그린 말풍선(퀘스트 대화 중 누르면 다음 줄)
        self._sprite = QRectF()
        self._egg_hold = False        # 알을 누른 채(끌기 없음 — 놓을 때까지 움직임·놓기 무시, 8-6절)
        self._shown = None            # 마지막으로 그린 것(프레임·위치·말풍선) — 같으면 다시 안 그림(CPU)
        self._cur_name: str | None = None
        self._scaled: OrderedDict[str, QImage] = OrderedDict()   # 화면 크기로 줄인 장(그때그때 읽는 캐릭터는 최근 것만)
        self._warm: set[str] = set()   # 변신에 쓸 장(끌기 중 미리 줄여 둠 — 변신이 끝날 때까지 안 버림)
        self._warm_jobs: dict = {}      # 이름 → 백그라운드 줄이기(Future)
        self._warm_pool = None
        self._tops: dict[str, float] = dict(getattr(self.frames, "extra", {}).get("headTop", {}))   # 장 이름 → 맨 윗 알파 줄(저장 px) — 놓는 순간 머리끝 맞춤
        self._follower: FollowerWindow | None = None   # 따라다니는 그림이 펫 창 밖일 때(부화 뒤 끌기 — 바닥에서 기다림)
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.step)
        self._place()

    def _big_size(self) -> tuple[int, int, int]:
        """BIG_STATES(Starline 차원 균열 — 기획 12-11 S4) 동안 창 (가로, 세로, 발 밑) — 그 동작 장이 다 들어가게.
        평소 크기에서 재고(발 자리 기준 가로 절반·위·아래), 평소보다 작으면 평소 그대로."""
        base_w, base_h, base_foot = self._base_size
        half, up, down = base_w / 2, base_h - base_foot, base_foot
        cx, foot_y = self._ww / 2, self._wh - self._foot
        for state in brain_mod.BIG_STATES:
            for name in self.brain.profile.anims.get(state, ((),))[0]:
                rect = self._rect(name)
                if rect.isEmpty():
                    continue
                half = max(half, cx - rect.left(), rect.right() - cx)
                up, down = max(up, foot_y - rect.top()), max(down, rect.bottom() - foot_y)
        for rect in self._effect_rects():   # 뒤 효과(한 손 마법)가 모두 들어가게 — 캐릭터 왼쪽·위로 나감
            half = max(half, cx - rect.left(), rect.right() - cx)
            up, down = max(up, foot_y - rect.top()), max(down, rect.bottom() - foot_y)
        foot = max(base_foot, math.ceil(down) + 2)
        return max(base_w, math.ceil(2 * half) + 10), max(base_h, math.ceil(up) + 10 + foot), foot

    def _fit_big(self) -> None:
        """BIG_STATES·뒤 효과 모션(한 손 마법) 동안만 창을 키우고 끝나면 평소 크기로 — 발 자리(brain.pos)는 그대로(_place가 새 크기로 옮김).
        창은 입력을 받지 않고(그림 위만 누름) 누름 판정도 서기 그림으로(_on_figure)라 클릭 자리는 그대로."""
        want = self.brain.state in brain_mod.BIG_STATES or (self.brain.state == "motion" and bool(self.brain.motion_fx))
        if want == self._is_big:
            return
        if want:
            self._big = self._big_size()   # 열린 모션이 늘 수 있어(효과 모션) 키울 때마다 잼 — 장 수십 개라 가벼움
        w, h, foot = self._big if want else self._base_size
        self._is_big = want
        self._ww, self._wh, self._foot = w, h, foot
        self.setFixedSize(w, h)
        self._sprite = QRectF()
        self._shown = None   # 새 크기로 다시 그림

    def _window_size(self) -> tuple[int, int]:
        extent = getattr(self.frames, "extra", {}).get("extent")
        w, h = WIN_W, WIN_H + self._foot - FOOT   # 발 밑으로 늘린 만큼(frames.json below) 창도 키움 — 머리 위 자리는 그대로
        if extent:
            k = self._k()
            w, h = max(w, math.ceil(2 * extent[0] * k) + 20), max(h, math.ceil(extent[1] * k) + self._foot + 10)
        tp = self._tp_box()
        if tp is not None:   # 순간이동 효과가 창 안에 다 들어오게(창은 입력을 받지 않아 넓혀도 클릭은 그대로)
            half, up = tp
            w, h = max(w, math.ceil(2 * half) + 10), max(h, math.ceil(up) + self._foot + 10)
        return w, h

    # ---- 모션 뒤 효과(Starline 한 손 마법 — 기획 12-15 S59) -------------------------------------------
    def _effect_rects(self) -> list[QRectF]:
        """열린 효과 모션의 모든 장에서 효과가 차지할 자리(meta box — 캐릭터 틀 왼쪽 위 기준 저장 px)."""
        from ..character import motions as motions_mod
        out = []
        for motion in self.brain.motions.values():
            box = motions_mod.effect_meta(getattr(motion, "effect", "")).get("box") if getattr(motion, "effect", "") else None
            if not box:
                continue
            for name in motion.names():
                if name not in self.frames:
                    continue
                rect, f = self._rect(name), self._k() * self._scale_of(name)
                out.append(QRectF(rect.left() + box[0] * f, rect.top() + box[1] * f,
                                  (box[2] - box[0]) * f, (box[3] - box[1]) * f))
        return out

    def _effect_step(self, now: float) -> tuple[str, str, int, int, int] | None:
        """(묶음, 효과, 효과 장, x, y) — 지금 뒤에 그릴 것, 없으면 None(효과 없는 장·모션)."""
        fx = self.brain.effect_frame(now)
        if fx is None:
            return None
        from ..character import motions as motions_mod
        group = getattr(self.brain.motions.get(self.brain.motion_key), "effect", "")
        steps = motions_mod.effect_meta(group).get("effects", {}).get(fx[0], [])
        step = steps[fx[1]] if 0 <= fx[1] < len(steps) else None
        if not group or not step:
            return None
        index, x, y = step
        return group, fx[0], int(index), int(x), int(y)

    def _effect_image(self, group: str, name: str, index: int, f: float) -> QImage | None:
        """효과 장을 화면 크기로 한 번만 줄여 둠(효과 셋 × 약 20장 — 처음 틀 때 그 효과만)."""
        cache = self.__dict__.setdefault("_fx_cache", {})
        key = (group, name, index, round(f, 4))
        if key in cache:
            return cache[key]
        image = None
        path = EFFECTS_DIR / group / name / f"fx_{index:02d}.webp"
        if path.is_file():
            import cv2

            from .. import image_io
            data = image_io.imread(path, cv2.IMREAD_UNCHANGED)
            if data is not None and data.ndim == 3 and data.shape[2] == 4:
                h, w = data.shape[:2]
                raw = QImage(data.data, w, h, w * 4, QImage.Format.Format_ARGB32).copy()
                dpr = max(1.0, self.devicePixelRatioF())
                image = raw.scaled(max(1, round(w * f * dpr)), max(1, round(h * f * dpr)), Qt.AspectRatioMode.IgnoreAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                image.setDevicePixelRatio(dpr)
        cache[key] = image
        return image

    def _paint_effect(self, p: QPainter, now: float, name: str) -> None:
        """효과를 캐릭터 **뒤**에(먼저 그림) — 캐릭터 그림과 같은 배율, 그 장 캐릭터 틀 왼쪽 위 + (x, y)."""
        step = self._effect_step(now)
        if step is None or name not in self.frames:
            return
        group, effect, index, x, y = step
        rect, f = self._rect(name), self._k() * self._scale_of(name)
        image = self._effect_image(group, effect, index, f)
        if image is None:
            return
        dpr = image.devicePixelRatio()
        p.drawImage(QRectF(rect.left() + x * f, rect.top() + y * f, image.width() / dpr, image.height() / dpr), image)

    # ---- 순간이동 '뿅'(기획 12-08 P2, 사용자 12-08 알파로) ---------------------------------------------
    def _tp_meta(self) -> dict | None:
        """효과 meta.json(빌드 scripts/build_teleport_effect) — 순간이동하는 캐릭터만, 한 번 읽음."""
        if self.brain.profile.teleport is None:
            return None
        if getattr(self, "_tp_meta_cache", None) is None:
            import json
            try:
                self._tp_meta_cache = json.loads((TELEPORT_DIR / "meta.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._tp_meta_cache = {}
        return self._tp_meta_cache or None

    def _tp_scale(self) -> float:
        """효과 저장 px → 화면 논리 px(구름 지름 = 서기 키 × TP_CLOUD_H)."""
        meta = self._tp_meta() or {"cloud": 1}
        stand_h = brain_mod.FIGURE_H * min(SCALE_CAP, self.brain.profile.scale)
        return brain_mod.TP_CLOUD_H * stand_h / meta["cloud"]

    def _tp_box(self) -> tuple[float, float] | None:
        """효과가 차지하는 (가로 절반, 발 위로 높이) 논리 px — 창 크기용. 공중 등장(QA 12-08 반려 — 창은 떨어지는·내려오는 발을
        따라가고 효과는 나타난 자리에 남아 위 끝이 잘림)이면 효과가 발보다 가장 높은 공중 높이(TP_AIR 최대 — brain과 같은 식)만큼 위."""
        meta = self._tp_meta()
        if meta is None:
            return None
        k = self._tp_scale()
        (cx, cy), (w, _h) = meta["centre"], meta["size"]
        stand_h = brain_mod.FIGURE_H * min(SCALE_CAP, self.brain.profile.scale)
        lift = brain_mod.TP_AIR[1] * brain_mod.FIGURE_H * self.brain.profile.scale
        return max(cx, w - cx) * k, brain_mod.TP_CLOUD_Y * stand_h + cy * k + lift

    def _tp_image(self, name: str) -> QImage | None:
        """효과 장을 화면 크기로 한 번만 줄여 둠(25장 — 다 해도 작음)."""
        cache = self.__dict__.setdefault("_tp_cache", {})
        if name in cache:
            return cache[name]
        image = None
        colour = self.brain.profile.teleport[0] if self.brain.profile.teleport else None
        path = TELEPORT_DIR / str(colour) / f"{name}.webp"
        if colour and path.is_file():
            import cv2

            from .. import image_io
            data = image_io.imread(path, cv2.IMREAD_UNCHANGED)
            if data is not None and data.ndim == 3 and data.shape[2] == 4:
                h, w = data.shape[:2]
                raw = QImage(data.data, w, h, w * 4, QImage.Format.Format_ARGB32).copy()
                dpr = max(1.0, self.devicePixelRatioF())
                k = self._tp_scale() * dpr
                image = raw.scaled(round(w * k), round(h * k), Qt.AspectRatioMode.IgnoreAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                image.setDevicePixelRatio(dpr)
        cache[name] = image
        return image

    def _tp_key(self, now: float):
        fx = self.brain.teleport_fx(now)
        return (fx[0], round(fx[1]), round(fx[2]), self.brain.teleport_hidden(now)) if fx else None

    def _paint_teleport(self, p: QPainter, now: float) -> None:
        """순간이동 효과 — 캐릭터 위에 알파로 얹음(구름 가운데 = 효과가 시작된 발 자리 위 서기 키 × TP_CLOUD_Y)."""
        fx = self.brain.teleport_fx(now)
        meta = self._tp_meta()
        if fx is None or meta is None:
            return
        image = self._tp_image(fx[0])
        if image is None:
            return
        _name, dx, dy = fx
        k = self._tp_scale()
        cx, cy = meta["centre"]
        stand_h = brain_mod.FIGURE_H * min(SCALE_CAP, self.brain.profile.scale)
        foot_x, foot_y = self._ww / 2 + dx, self._wh - self._foot + dy
        w, h = image.width() / image.devicePixelRatio(), image.height() / image.devicePixelRatio()
        p.drawImage(QRectF(foot_x - cx * k, foot_y - brain_mod.TP_CLOUD_Y * stand_h - cy * k, w, h), image)

    def _setup_extra(self) -> None:
        """베르타: 끌기 잡는 자리(알 위)·알 발치 자리·알이 갈 수 있는 거리(창 안)를 화면 px로 넘김."""
        extra, k = getattr(self.frames, "extra", {}), self._k()
        if "grab" in extra:
            self.brain.grab_target = (extra["grab"][0] * k, extra["grab"][1] * k)
        if "leanRight" in extra:
            self.brain.lean_half = extra["leanRight"] * k
        if "wingFeet" in extra:
            self.brain.wing_feet = {n: v * k * self._scale_of(n) for n, v in extra["wingFeet"].items()}
        if "eggPetLoop" in extra:   # 알 단계 세트마다 쓰다듬는 반복 구간(기획 12-06 R18)
            self.brain.egg_pet_loop = extra["eggPetLoop"]
        egg = self.brain.egg
        if egg is not None:
            if "eggSpot" in extra:
                egg.spot = extra["eggSpot"] * k
                if self.brain.state == "stand" and egg.state == "stop":
                    egg.x = self.brain.pos[0] + egg.spot
            egg.reach = self._ww / 2 - 30
            egg.hop = egg_mod.hop_frames(extra["eggHop"]) if "eggHop" in extra else egg_mod.HOP
            egg.holds = bool(extra.get("holdsEgg", True))   # 알 단계 세트(character/egg_stages) — 알 포함 세트일 때만 숨김
            from ..character import egg_stages
            stage_set = str(extra.get("stageSet", ""))
            hatched = stage_set.isdigit() and int(stage_set) >= egg_stages.HATCH_AT
            # 새끼 용 그림(N3 날갯짓 baby_*)이 세트에 있을 때만 떠다님 — 아직 없으면 알 그대로
            egg.kind = "baby" if hatched and egg_mod.BABY[0] in self.frames else "egg"
            egg.can_dash = egg.kind == "baby" and egg_mod.DASH[0] in self.frames   # N4 빠르게 날기(기획 12-08)
            stand = self._rect("stand_0") if "stand_0" in self.frames else QRectF()
            egg.alt = egg_mod.BABY_ALT * (stand.height() or brain_mod.FIGURE_H)

    # ---- 바깥에서 ---------------------------------------------------------------------------
    def start(self) -> None:
        self.show()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self._end_warm()
        self.hide()
        if self._follower is not None:
            self._follower.hide()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._end_warm()
        if self._warm_pool is not None:
            self._warm_pool.shutdown(wait=False, cancel_futures=True)
            self._warm_pool = None
        super().closeEvent(event)

    def say(self, line, mood: str = "normal", more: bool = False, note: str = "", on_show=None, buttons=(),
            quest: bool = False) -> bool:
        """말풍선 — 글자가 한 자씩 나오고(TYPE_SECONDS), 서 있으면 그동안 말하기 그림(분위기별).
        line은 글(str) 또는 character.lines.Line. more = 끝에 ▼(다음 줄이 남음), note = 아래 작은 회색 진행 글.
        서서 하는 대기 동작·호감도 모션 중이면 동작이 끝나 서기로 돌아올 때까지 미룸(사용자 12-10 — 여러 개면 온 순서대로,
        반복 긴 모션은 이번 바퀴에서 마무리). on_show = 말풍선이 실제로 뜰 때 부를 것(대사 목소리). 바로 떴으면 True.
        buttons = 글 아래 버튼 — 누르면 ("bubble_button", 키) 사건. quest = 퀘스트·이벤트·미니게임 부탁 말."""
        if not line or (self.asking() and not buttons) or (self.quest_up() and not quest):
            return False   # 고르는 부탁·퀘스트 말이 떠 있으면 혼잣말·클릭·쓰다듬기 대사로 덮지 않음(사용자 12-29)
        now = self._clock()
        if self.brain.talk_waits():
            self._waiting.append((line, mood, more, note, on_show, tuple(buttons), quest))
            self.brain.hurry(now)
            return False
        text, mood = (line, mood) if isinstance(line, str) else (line.text, line.mood)
        self._more, self._note, self._buttons, self._button_rects = bool(more), note or "", tuple(buttons), []
        self._quest = quest
        self._bubble = (text, now, now + len(text) * brain_mod.TYPE_SECONDS + (MORE_SECONDS if more or buttons else BUBBLE_SECONDS))
        self.brain.bubble_until(self._bubble[2])   # 말풍선이 사라지는 시각(타이핑 + 떠 있는 시간)
        self.brain.talk(now, len(text), mood)
        self.update()
        if on_show is not None:
            on_show()
        return True

    def waiting(self) -> int:
        """동작이 끝나길 기다리는 말풍선 수."""
        return len(self._waiting)

    def _say_waiting(self) -> None:
        """기다리던 말풍선 — 동작이 끝나 서기로 돌아왔고 떠 있는 말풍선이 없으면 다음 것(온 순서)."""
        if self._waiting and not self._bubble and not self.brain.talk_waits():
            self.say(*self._waiting.pop(0))

    def asking(self) -> bool:
        """버튼 말풍선이 떠 있거나 동작이 끝나길 기다리는 중."""
        return bool(self._bubble and self._buttons) or any(w[5] for w in self._waiting)

    def quest_up(self) -> bool:
        """퀘스트·이벤트·미니게임 부탁 말풍선이 떠 있거나 동작이 끝나길 기다리는 중."""
        return bool(self._bubble and self._quest) or any(w[6] for w in self._waiting)

    def _press_quest(self) -> None:
        """퀘스트 말풍선 누름 — 남은 줄이 있으면 다음 줄, 마지막 줄이면 닫음, 버튼 말풍선은 고를 때까지 그대로(사용자 12-29).
        그림·모션을 끝까지 보여 주는 중이면 아무 일 없음(사용자 12-15)."""
        if self.brain.quest_hold or self._buttons:
            return
        if self._more:
            self.brain.settle(self._clock())
            self.events.emit([("quest_click",)])
            return
        self._bubble = None
        self._note = ""
        self.brain.bubble_until(self._clock())
        self.update()
        self.events.emit([("bubble_closed",)])

    def _mark_hit(self) -> QRectF:
        """표시를 누르는 자리 — 그림보다 조금 넓게(캐릭터 몸과 겹치면 몸이 먼저)."""
        return self._mark_rect.adjusted(-MARK_PAD, -MARK_PAD, MARK_PAD, MARK_PAD) if not self._mark_rect.isEmpty() else QRectF()

    def drop_buttons(self) -> None:
        """버튼 말풍선만 거둠(골랐거나 부탁이 없어짐) — 다른 말은 그대로."""
        self._waiting = [w for w in self._waiting if not w[5]]
        if self._bubble and self._buttons:
            self._bubble, self._buttons, self._button_rects = None, (), []
            self.brain.bubble_until(self._clock())
            self.update()

    def hush(self) -> None:
        """말풍선 지움 — 잡혀서 하던 말이 끊김(사용자 11-28). 대사 목소리는 컨트롤러가 drag_start 사건으로 멈춤.
        기다리던 말풍선도 버림(끌면 동작이 끊김 — 지난 말을 나중에 꺼내지 않음). 아직 못 본 퀘스트 말은 남겨 착지한 뒤에."""
        self._waiting = [w for w in self._waiting if w[6]]
        if self._bubble:
            self._bubble = None
            self._more, self._note, self._buttons = False, "", ()
            self.brain.bubble_until(self._clock())
            self.update()

    def set_mark(self, kind: str | None) -> None:
        """머리 위 퀘스트 표시 — 'offer'(노란 !)·'progress'(회색 ?)·'done'(노란 ?)·None(없음)."""
        if kind != self.marks.kind:
            self.marks.set_kind(kind)
            self._mark_rect = QRectF()
            self.update()

    def mark(self) -> str | None:
        return self.marks.kind

    def more(self) -> bool:
        return self._more

    def note(self) -> str:
        return self._note

    def hold_talk(self, seconds: float) -> None:
        """말풍선이 뜬 때부터 seconds초 동안 말하기 그림 유지(대사 목소리 길이)."""
        if self._bubble:
            text, start, end = self._bubble
            self.brain.hold_talk(start + seconds)
            self._bubble = (text, start, max(end, start + seconds + 1.5))
            self.brain.bubble_until(self._bubble[2])

    def bubble(self) -> str | None:
        return self._bubble[0] if self._bubble else None

    def talking(self, now: float | None = None) -> bool:
        """말풍선이 아직 떠 있음(말하는 중)."""
        if not self._bubble:
            return False
        return (self._clock() if now is None else now) < self._bubble[2]

    def bubble_shown(self, now: float | None = None) -> str:
        """지금 보이는 만큼의 글(한 글자씩 나옴)."""
        if not self._bubble:
            return ""
        text, start, _end = self._bubble
        now = self._clock() if now is None else now
        return text[:max(1, min(len(text), int((now - start) / brain_mod.TYPE_SECONDS) + 1))]

    # ---- 시간 --------------------------------------------------------------------------------
    def step(self) -> None:
        now = self._clock()
        if now - self._front_checked >= FRONT_CHECK:
            self._front_checked = now
            try:
                self._front = bool(self._game_front())
            except Exception:  # noqa: BLE001 — 판정 실패는 '게임 밖'으로
                self._front = False
        try:
            boss = self._boss_fn() if self._front else None
        except Exception:  # noqa: BLE001 — 모르면 예전처럼 구석
            boss = None
        if self._front:
            # 게임이 앞일 때 본 보스 상태를 기억(QA 12-02 후보 실측: 게임을 띄운 채 다른 모니터를 조작하면 게임이 앞이 아니어도 창이
            # 바닥을 덮어 '빈 바닥 없음' → 구석으로 감). 보스 탭은 게임이 앞이 아니면 판정하지 않아 그 값은 못 씀
            self._boss_seen = None if boss is None else bool(boss)
        self.brain.boss = None if boss is None else bool(boss)
        if self._front and self.brain.boss is not False:
            self._blocked = ()   # 게임 중 구석(보스 보임·모름) — 창 영역 계산 안 함(CPU)
        elif now - self._blocked_checked >= BLOCK_CHECK:
            self._blocked_checked = now
            source = self._game_blocked_fn if self._front else self._blocked_fn   # 게임 중 돌아다님 = 단축바 자리만
            try:
                self._blocked = tuple(source() or ())
            except Exception:  # noqa: BLE001 — 판정 실패는 '막힌 곳 없음'(지금 동작 그대로)
                self._blocked = ()
            self._roam_blocked = None
        front, blocked = self._front, self._blocked
        if (not self._front and self._boss_seen is False and self._blocked
                and not floor_space.free_spans(self.brain.floor, self._blocked)):
            # 게임 창이 보이며 바닥을 다 덮음 + 마지막으로 본 보스 없음 → 게임 중 돌아다니기와 같게(바닥 = 단축바 자리만).
            # 게임 창이 최소화·안 보이면 _blocked가 비어 예전 바탕화면 동작, 기억한 값이 보스 있음·모름이면 예전처럼 구석
            if self._roam_blocked is None:
                try:
                    self._roam_blocked = tuple(self._game_blocked_fn() or ())
                except Exception:  # noqa: BLE001
                    self._roam_blocked = ()
            front, blocked = True, self._roam_blocked
            self.brain.boss = False
        events = self.brain.tick(now, front, blocked)
        self._warm_step(now)
        self._probe_step(now)
        if self._bubble and now >= self._bubble[2]:
            self._bubble = None
            self._more, self._note, self._buttons = False, "", ()
        self._say_waiting()
        self._fit_big()
        self._place()
        # 서 있기·앉아 있기처럼 그림이 그대로면 다시 그리지 않는다(Zzz가 떠오르는 동안만 매번).
        # 그림은 늘 바로 바뀜 — 덮기 전환(앞 그림 위에 새 그림 0.13초)은 없앰(사용자 11-24 '잔상' — QA 전수 조사: 포즈가 다른
        # 두 그림이 겹쳐 보임, ghost_survey)
        name = self.brain.frame(now)
        self._cur_name = name
        egg = self.brain.egg
        shown = (name, self.brain.facing_left, self.brain.flipped(), round(self._dx, 1), self.bubble_shown(now), self.brain.shake(now),
                 round(self.brain.float_offset(now)), None if self._bubble else self.marks.index(now),
                 (egg.frame(now), round(egg.x), egg.facing_left, round(self.brain.pos[1]), round(egg.tilt(now)),
                  round(egg.height(now)))
                 if egg is not None and egg.visible else None,
                 self._tp_key(now), self.brain.motion_fx if self.brain.state == "motion" else "")
        if shown != self._shown or self.brain.zzz():
            self._shown = shown
            self.update()
            self._sync_follower(now)
        if events:
            self.events.emit(events)

    def _probe_step(self, now: float) -> None:
        """펫 창 진단 기록(QA 11-28·11-29 — 알트탭 때 캐릭터가 간헐적으로 사라진다는 제보, 게임과 상관없이도 — 재현 안 됨).
        ① 포그라운드 창(hwnd·제목)이 바뀌거나 게임 앞/뒤가 바뀌면 그 순간·0.5·2·5초 뒤 한 줄씩.
        ② 펫 창이 보이는데 펫 가운데에 다른 창이 보이면(가려짐) 바로 한 줄 — 위에 있는 창 목록 포함, 이어지면 10초에 한 번."""
        if now - self._fg_checked >= FRONT_CHECK:
            self._fg_checked = now
            try:
                hwnd, title, pid = self._foreground()
            except Exception:  # noqa: BLE001
                hwnd, title, pid = 0, "", 0
            key = (hwnd, title)
            if key != self._fg_key:
                first = self._fg_key is None
                self._fg_key = key
                from ..system import pet_window_probe
                now_text = f"{pet_window_probe.exe_of(pid, self._probe_api) or '?'}|{title[:40]}|{hwnd}" if hwnd else "-"
                self._fg_before, self._fg_now = self._fg_now, now_text
                if not first:
                    self._probes = [(now + d, d, "포그라운드") for d in PROBE_AFTER]
                    if self._timer.isActive() and self.isVisible():   # 포그라운드가 바뀔 때마다 미리 한 번(밀려나기 전에)
                        self._raise_front()
        if self._front != self._probe_front:
            first = self._probe_front is None
            self._probe_front = self._front
            if not first:
                why = "게임 앞" if self._front else "게임 밖"
                self._probes = [(now + d, d, why) for d in PROBE_AFTER]
        while self._probes and now >= self._probes[0][0]:
            _due, after, why = self._probes.pop(0)
            self._log_probe(why, after)
        if now - self._cover_checked >= COVER_CHECK and self._timer.isActive():   # 켜져 도는 펫만(start 뒤)
            self._cover_checked = now
            try:
                from ..system import pet_window_probe
                info = pet_window_probe.probe(int(self.internalWinId() or 0), self._center_point(), self._probe_api)
            except Exception:  # noqa: BLE001
                info = {}
            screen = self._probe_screen()
            offscreen = not (screen is not None and screen.geometry().intersects(self.geometry()))
            # ③ 펫이 켜져 돌고 있는데(타이머가 돎) Qt·Win32에서 안 보이거나 화면 밖(QA 11-29 '도저히 안 나와서 다른 캐릭 선택')
            hidden = (not self.isVisible() or offscreen or info.get("visible") is False or info.get("iconic") is True)
            if hidden and (not self._hidden or now - self._hidden_logged >= COVER_REPEAT):
                self._hidden_logged = now
                self._log_probe("안 보임", 0.0, above=True)
            self._hidden = hidden
            hit = info.get("at_center")
            covered = not hidden and isinstance(hit, dict) and not hit.get("ours", True)
            if covered and (not self._covered or now - self._cover_logged >= COVER_REPEAT):
                self._cover_logged = now
                self._log_probe("가려짐", 0.0, above=True)
            self._covered = covered
            if covered:
                self._raise_if_demoted(now, hit)

    def _raise_if_demoted(self, now: float, before: dict) -> None:
        """펫이 가려졌고 위에 '항상 위'가 아닌 보통 창이 있으면(= 맨 위 층에서 밀려남) 다시 맨 위로. 작업 표시줄·다른 앱의
        항상 위 창만 위에 있으면 그대로(정상). 기록은 'why=다시 맨 위로' — 이어지면 10초에 한 번, 그사이 횟수를 묶어서."""
        from ..system import pet_window_probe
        dpr = self.devicePixelRatioF() or 1.0
        g = self.geometry()
        rect = (round(g.x() * dpr), round(g.y() * dpr), round((g.x() + g.width()) * dpr), round((g.y() + g.height()) * dpr))
        try:
            above = pet_window_probe.windows_above(int(self.internalWinId() or 0), rect, self._probe_api)
        except Exception:  # noqa: BLE001
            return
        normal = [w for w in above if isinstance(w, dict) and "topmost" in w and not w["topmost"]]
        if not normal:
            return
        self._raise_front()
        self._raised += 1
        if now - self._raised_logged >= COVER_REPEAT:
            self._raised_logged = now
            try:
                after = pet_window_probe.probe(int(self.internalWinId() or 0), self._center_point(), self._probe_api)
            except Exception:  # noqa: BLE001
                after = {}
            first = normal[0]
            _log.info("[펫 창] why=다시 맨 위로 count=%d before=%s after=%s pushed_by=%s|%s",
                      self._raised, before, after.get("at_center"), first.get("exe"), first.get("class"))
            self._raised = 0

    def _bring_to_front(self) -> None:
        import sys
        if sys.platform == "win32":
            from ..system import zorder
            zorder.bring_to_front(self)

    def _probe_screen(self):
        """창 가운데가 있는 모니터 — QWidget.screen()은 한 번도 안 뜬 창에서 네이티브 창을 건드려 그 뒤 새 창을 만들 때 오프스크린 Qt가
        죽음(테스트에서 재현) → 화면 목록에서 위치로 찾음(없으면 주 화면)."""
        from PySide6.QtGui import QGuiApplication
        return QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()

    def log_state(self, why: str) -> None:
        """지금 상태 한 줄(컨트롤러가 창을 닫기 직전 — '다시 만듦'·'끔', QA 11-29)."""
        self._log_probe(why, 0.0, above=True)

    def _log_probe(self, why: str, after: float, above: bool = False) -> None:
        try:
            _log.info(self.probe_line(why, after, self._probe_api, above))
        except Exception as exc:  # noqa: BLE001 — 진단이 펫을 멈추지 않게
            _log.info("[펫 창] why=%s after=%s 기록 실패 %s", why, after, type(exc).__name__)

    def _center_point(self) -> tuple[int, int]:
        """펫 그림 가운데(몸통 — 투명한 곳이 아닌 점, 물리 px 화면 좌표)."""
        dpr = self.devicePixelRatioF() or 1.0
        g = self.geometry()
        sprite = self._sprite if not self._sprite.isEmpty() else QRectF(0, g.height() - self._foot - 120, g.width(), 120)
        return (round((g.x() + sprite.center().x()) * dpr), round((g.y() + sprite.top() + sprite.height() * 0.6) * dpr))

    def probe_line(self, why: str, after: float, api=None, above: bool = False) -> str:
        from ..system import pet_window_probe
        dpr = self.devicePixelRatioF() or 1.0
        g = self.geometry()
        screen = self._probe_screen()
        b = self.brain
        physical = (round(g.x() * dpr), round(g.y() * dpr), round(g.width() * dpr), round(g.height() * dpr))
        info = {
            "why": why, "after": after, "shown": self.isVisible(),
            "logical": (g.x(), g.y(), g.width(), g.height()), "physical": physical,
            "screen": f"{screen.name() if screen else '?'}@{dpr:g}",
            "offscreen": not (screen is not None and screen.geometry().intersects(g)),
            "win32": pet_window_probe.probe(int(self.internalWinId() or 0), self._center_point(), api),
            "state": b.state, "pos": (round(b.pos[0]), round(b.pos[1])), "goal": b._goal,
            "blocked": tuple(self._blocked), "fg_before": self._fg_before or "-", "fg_now": self._fg_now or "-",
        }
        if above:
            rect = (physical[0], physical[1], physical[0] + physical[2], physical[1] + physical[3])
            info["above"] = pet_window_probe.windows_above(int(self.internalWinId() or 0), rect, api)
        return pet_window_probe.line(info)

    def _place(self) -> None:
        x, y = self.brain.pos
        self._step_dx()
        target = (round(x - self._dx - self._ww / 2), round(y - (self._wh - self._foot)))
        if (self.x(), self.y()) != target:
            self.move(*target)

    def _step_dx(self) -> None:
        """화면 끝에 기대는 캐릭터(모나)는 발이 끝에서 약 70px — 창은 화면 안에 두고 그림만 창 안에서 끝 쪽으로 옮겨 말풍선이 안 잘리게.
        끄는 동안은 0으로(다른 모니터로 갈 수 있음), 한 번에 조금씩만 바뀜."""
        if not self.brain.profile.edge_lean:
            return
        x, half = self.brain.pos[0], self._ww / 2
        # 떨어지고 비틀거리는 동안도 0 — 옆으로 크게 기울어, 창을 끝에 붙여 두면 옆 모니터로 넘어갈 양갈래가 잘림(두 발로 서면 다시)
        loose = self.brain.dragging() or self.brain.tumbling(self._clock())
        want = 0.0 if loose else x - self.brain.floor.clamp_x(x, half)
        want = want if abs(want) <= half else 0.0
        self._dx += max(-DX_STEP, min(DX_STEP, want - self._dx))

    def _image(self, name: str) -> QImage | None:
        """그 프레임을 화면 크기(키 190, 화면 배율 반영)로 한 번만 줄여 둔다 — 그릴 때마다 줄이지 않게.
        줄인 장이 있으면 원본을 꺼내지 않음(그때그때 읽는 캐릭터는 원본을 최근 몇 장만 들고 있어 꺼내면 다시 디코드 — QA 12-06 렉)."""
        cached = self._scaled.get(name)
        if cached is not None:
            self._scaled.move_to_end(name)
            return cached
        image = self.frames.get(name)
        if image is None:
            return None
        cached = self._scale_image(image, name, max(1.0, self.devicePixelRatioF()))
        self._scaled[name] = cached
        self._trim()
        return cached

    def _scale_image(self, image: QImage, name: str, dpr: float) -> QImage:
        k = self._k() * dpr * self._scale_of(name)
        out = image.scaled(round(image.width() * k * self._scale_x_of(name)), round(image.height() * k),
                           Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        out.setDevicePixelRatio(dpr)
        return out

    def _trim(self) -> None:
        pinned = getattr(self.frames, "pinned", None)
        if pinned is not None:   # LazyFrames — 늘 쓰는 장·변신 미리 읽은 장 말고는 최근 LAZY_KEEP장만
            extra = [n for n in self._scaled if n not in pinned and n not in self._warm]
            for old in extra[:max(0, len(extra) - LAZY_KEEP)]:
                del self._scaled[old]

    # ---- 변신 미리 읽기(베르타) ----------------------------------------------------------------------
    def _warm_names(self) -> list[str]:
        anims = self.brain.profile.anims
        if "fly_loop" not in anims or not isinstance(self.frames, LazyFrames):
            return []
        wings = list(dict.fromkeys(anims["fly_loop"][0]))[:WARM_WINGS]
        return [n for n in (*brain_mod.SMOKE, *wings) if n in self.frames]

    def _warm_step(self, now: float) -> None:
        """끄는 동안 변신 장(연기 전부 + 날갯짓 첫 장)을 백그라운드 스레드에서 읽고 줄여 둠 → 놓는 순간 디코드 없음(QA 12-06).
        변신이 끝나면(연기 없음·날기 아님) 붙잡은 것을 풀어 보통 캐시처럼 버림."""
        b = self.brain
        if b.state in ("drag", "drag_egg") and b.dragging() and not self._warm:
            self._warm = set(self._warm_names())
            if self._warm:
                from concurrent.futures import ThreadPoolExecutor
                self._warm_pool = self._warm_pool or ThreadPoolExecutor(max_workers=1, thread_name_prefix="pet-warm")
                dpr = max(1.0, self.devicePixelRatioF())
                for name in [n for n in self._warm_names() if n not in self._scaled]:
                    self._warm_jobs[name] = self._warm_pool.submit(self._warm_one, name, dpr)
        for name, job in list(self._warm_jobs.items()):
            if job.done():
                del self._warm_jobs[name]
                image = None if job.cancelled() or job.exception() else job.result()
                if image is not None and name in self._warm and name not in self._scaled:
                    self._scaled[name] = image
        if self._warm and b.state not in ("drag", "drag_egg", "fly", "fly_loop", "poof") and b.smoke(now) is None:
            self._end_warm()

    def _warm_one(self, name: str, dpr: float) -> QImage | None:
        image = self.frames._read(name)   # 원본은 캐시에 안 남김(줄인 장만)
        return None if image is None else self._scale_image(image, name, dpr)

    def _end_warm(self) -> None:
        for job in self._warm_jobs.values():
            job.cancel()
        self._warm_jobs.clear()
        self._warm.clear()
        self._trim()

    # ---- 그리기 ------------------------------------------------------------------------------
    def _k(self) -> float:
        """저장 프레임 → 화면 배율(키 190 기준 × 캐릭터 배율)."""
        return brain_mod.FIGURE_H / getattr(self.frames, "frame_h", FRAME_DIR_H) * min(SCALE_CAP, self.brain.profile.scale)

    def _rect(self, name: str) -> QRectF:
        """그 장을 그릴 자리 — 그때그때 읽는 캐릭터는 원본 없이 크기·기준점(meta)으로."""
        meta = getattr(self.frames, "meta", None)
        if meta is None:
            rect = self._frame_rect(self.frames[name])
        else:
            w, h, anchor = meta(name)
            rect = self._frame_rect(None, (w, h, anchor), self._scale_of(name), self._scale_x_of(name))
        if self.brain.state != "walk" and self.brain.flipped():   # 왼쪽 끝에 기댄 그림은 자리도 발 기준으로 거울(그림이 한쪽으로 치우침)
            rect.moveLeft(self._ww + 2 * self._dx - rect.right())
        return rect

    def _head_y(self, name: str) -> float | None:
        """그 장을 지금 자리에 그릴 때 머리끝(맨 윗 알파 줄)의 창 안 y — 없으면 None. 장마다 한 번만 잼."""
        top = self._tops.get(name)
        if top is None:
            image = self.frames.get(name)
            if image is None or image.isNull():
                return None
            import numpy as np
            image = image.convertToFormat(QImage.Format.Format_ARGB32)
            alpha = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, 3:image.width() * 4:4]
            rows = np.flatnonzero((alpha > 16).any(1))
            top = self._tops[name] = float(rows[0]) if rows.size else 0.0
        return self._rect(name).top() + top * self._k() * self._scale_of(name)

    def _keep_head_on_release(self) -> None:
        """끌다 놓아 떨어질 때: 떨어지는 장(공중 자세라 높이 그려짐)의 머리끝이 지금 끌기 장 머리끝 자리에 오게 펫 자리를 내림 —
        끌기 장을 서기 높이로 맞춘 뒤(사용자 11-30 '잡으면 위로 튀어올라') 놓는 순간 위로 튀지 않게. 바닥 아래로는 안 감."""
        if not self.brain.will_fall():
            return
        fall = self.brain.profile.anims.get("fall", ((),))[0]
        now_y = self._head_y(self.brain.frame(self._clock()))
        fall_y = self._head_y(fall[0]) if fall else None
        if now_y is None or fall_y is None:
            return
        x, y = self.brain.pos
        self.brain.pos = (x, min(self.brain.floor.y, y + now_y - fall_y))

    def _release_shift(self) -> None:
        """베르타: 놓는 순간 R12 끝 장(1배) → R13 첫 장(1.5배, R12 끝을 1/1.5로 줄인 그림)이 같은 자리·크기로 보이게 펫 자리를 옮김
        (frames.json release — 저장 px × 화면 배율). 바닥 아래로는 안 감."""
        shift = getattr(self.frames, "extra", {}).get("release")
        if not shift or not self.brain.will_fly(self._clock()):
            return
        k = self._k()
        x, y = self.brain.pos
        self.brain.pos = (x + shift[0] * k, min(self.brain.floor.y, y + shift[1] * k))

    def _scale_of(self, name: str) -> float:
        table = getattr(self.frames, "draw_scale", None)   # 장 이름이 있으면 그 장만(레나 마법서 두 부분, 12-10), 없으면 동작
        return table.get(name, table.get(name.rsplit("_", 1)[0], 1.0)) if table else 1.0

    def _scale_x_of(self, name: str) -> float:
        """가로만 그리기 배율(frames.json drawScaleX — 장 이름 먼저, 없으면 동작)."""
        table = getattr(self.frames, "draw_scale_x", None)
        return table.get(name, table.get(name.rsplit("_", 1)[0], 1.0)) if table else 1.0

    def _frame_rect(self, image: QImage | None, meta: tuple | None = None, scale: float = 1.0,
                    scale_x: float = 1.0) -> QRectF:
        k = self._k() * scale   # 그리기 배율 — 크기·기준점(발 자리)을 같이 늘리고 줄여 발은 그대로
        kx = k * scale_x        # 가로만 배율(drawScaleX) — 가로 폭·가로 기준점만(발 가운데 자리 그대로)
        w, h, anchor = meta if meta is not None else (image.width(), image.height(), image.text("anchor"))
        w, h = w * kx, h * k
        dx = dy = 0.0
        if anchor:
            ax, ay = (float(v) for v in anchor.split(","))
            dx, dy = ax * kx, ay * k
        return QRectF(self._ww / 2 + self._dx - w / 2 + dx, self._wh - self._foot - h + dy, w, h)

    def layers(self, now: float) -> list[tuple[str, float]]:
        """그릴 그림과 불투명도 — 늘 한 장(덮기 전환 없음, 사용자 11-24 잔상)."""
        return [(self.brain.frame(now), 1.0)]

    def paintEvent(self, _event) -> None:  # noqa: N802
        now = self._clock()
        name = self.brain.frame(now)
        image = self._image(name)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        egg_front = self._egg_in_front()
        if not egg_front:
            self._paint_egg(p, now)
        if image is not None and self.brain.teleport_hidden(now):   # 순간이동으로 사라진 동안 — 효과만
            self._sprite = QRectF()
            self._paint_teleport(p, now)
        elif image is not None:
            self._paint_effect(p, now, name)   # 뒤 효과(한 손 마법)는 캐릭터보다 먼저
            lift = self.brain.float_offset(now)   # 레나 앉아 떠 있기(마법) — 그림·클릭 판정 같이 위로
            self._sprite = self._rect(name).translated(0, lift)
            for layer, opacity in self.layers(now):
                small, rect = self._image(layer), self._rect(layer)
                if "_m2_" in layer:
                    rect.translate(0, -1)  # 입 크게일 때 1px 끄덕임
                rect.translate(self.brain.shake(now), lift)  # 쓰다듬기 참는 중 좌우 1px 떨림(레나)·앉아 떠 있기
                p.setOpacity(opacity)
                if self.brain.flipped():  # 걷기 그림과 반대쪽으로 가거나 왼쪽 화면 끝에 기대면 뒤집기
                    p.save()
                    p.setTransform(QTransform(-1, 0, 0, 1, self._ww, 0))
                    p.drawImage(QRectF(self._ww - rect.right(), rect.top(), rect.width(), rect.height()), small)
                    p.restore()
                else:
                    p.drawImage(rect, small)
            p.setOpacity(1.0)
            if egg_front:
                self._paint_egg(p, now)
            self._paint_smoke(p, now)
            self._paint_teleport(p, now)
            rect = self._sprite
            if self.brain.zzz():
                self._paint_zzz(p, rect, now)
        self._bubble_rect, self._button_rects = QRectF(), []
        if self._bubble:
            self._mark_rect = QRectF()
            self._paint_bubble(p, self._bubble[0], self.bubble_shown(now))
        elif self.marks.kind is not None and image is not None and not self.brain.teleport_hidden(now):
            self._mark_rect = self.marks.paint(p, self._mark_tail(name), now)
            # 투명한 자리는 Windows가 뒤 창으로 클릭을 넘김 — 누르는 자리만 안 보일 만큼 칠함
            p.fillRect(self._mark_hit(), QColor(0, 0, 0, 1))
        p.end()

    def _paint_smoke(self, p: QPainter, now: float) -> None:
        """베르타 변신 펑 연기(brain.smoke) — 캐릭터 위에 얹음(연기 장 놓는 자리 = 몸 가운데, frames anchors)."""
        name = self.brain.smoke(now)
        image = self._image(name) if name else None
        if image is not None:
            p.drawImage(self._rect(name).translated(0, -self.brain.smoke_offset()), image)

    def egg_rect(self, now: float | None = None) -> QRectF:
        """알을 그릴 자리(창 안) — 바닥 위 egg.x, 보이지 않으면 빈 사각형. 새끼 용은 빌드가 알 키와 같은 저장 크기로 만든 장 ×
        BABY_SCALE, 바닥에서 egg.height(떠 있는 높이 + 둥실)만큼 위."""
        egg = self.brain.egg
        if egg is None or not egg.visible:
            return QRectF()
        now = self._clock() if now is None else now
        name = egg.frame(now)
        if name not in self.frames:
            return QRectF()
        rect = self._rect(name)
        if egg.kind == "baby" and egg_mod.BABY_SCALE != 1.0:   # 저장 크기 = 알 키(빌드) × 배율 상수
            s = egg_mod.BABY_SCALE
            cx, bottom = rect.center().x(), rect.bottom()
            rect = QRectF(cx - rect.width() * s / 2, bottom - rect.height() * s, rect.width() * s, rect.height() * s)
        return rect.translated(egg.x - self.brain.pos[0], self.brain.floor.y - self.brain.pos[1] - egg.height(now))

    def egg_inside(self, now: float | None = None) -> bool:
        """따라다니는 그림이 펫 창 안에 다 들어오는지 — 아니면(부화 뒤 끌어 올림) 작은 창(FollowerWindow)이 바닥에 그림."""
        rect = self.egg_rect(now)
        return rect.isEmpty() or QRectF(0, 0, self._ww, self._wh).contains(rect)

    def _sync_follower(self, now: float) -> None:
        egg = self.brain.egg
        outside = egg is not None and egg.visible and not self.egg_inside(now)
        if not outside:
            if self._follower is not None and self._follower.isVisible():
                self._follower.hide()
            return
        if self._follower is None:
            self._follower = FollowerWindow(self)
        rect = self.egg_rect(now)
        floor = self.brain.floor   # 펫이 있는 모니터 가로 범위 밖(옆 모니터)엔 안 그림 — 화면 끝에서 잘리며 나가고 들어옴
        self._follower.show_at(self.x() + rect.left(), self.y() + rect.top(), rect.width(), rect.height(),
                               self._image(egg.frame(now)), egg.facing_left, egg.tilt(now), floor.left, floor.right)

    def _egg_in_front(self) -> bool:
        """구석에 앉기·앉아 있기·일어나기 동안은 알을 캐릭터 앞에 — 앉은 그림의 꼬리가 몸 오른쪽으로 뻗어
        왼쪽 구석에선 알(몸 오른쪽)을 덮음(QA 12-06). 평소엔 뒤에."""
        return self.brain.egg is not None and self.brain.state in (*self.brain.profile.sitting, "rise")

    def _paint_egg(self, p: QPainter, now: float) -> None:
        """따라다니는 알(베르타) — 베르타 뒤에, 가는 쪽으로 좌우 뒤집어. ♥50부터 가끔 바닥 가운데를 축으로 톡톡 기울임.
        창 밖에 걸리면(부화 뒤 끌기 — 바닥에서 기다림) 여기서 안 그리고 FollowerWindow가."""
        egg = self.brain.egg
        if egg is None or not egg.visible or not self.egg_inside(now):
            return
        small = self._image(egg.frame(now))
        if small is None:
            return
        paint_follower(p, self.egg_rect(now), small, egg.facing_left, egg.tilt(now))

    def _mark_tail(self, name: str) -> QPointF:
        """퀘스트 표시 꼬리 끝 자리 — 머리끝 바로 위, 가운데(그림 꼬리가 왼쪽 아래라 펫이 어느 쪽을 봐도 그대로)."""
        head = self._head_y(name)
        top = self._sprite.top() if head is None else head + self.brain.float_offset(self._clock())
        return QPointF(self._sprite.center().x(), max(30.0, top - MARK_GAP))

    def _paint_zzz(self, p: QPainter, rect: QRectF, now: float) -> None:
        """졸 때 Z 세 개 — 머리 옆(폭 85%·머리 높이)에서 차례로 떠오르며 커지고 흐려짐, 한 바퀴 약 2초(다래.md)."""
        x0, y0 = rect.left() + rect.width() * 0.85, rect.top() + rect.height() * 0.3
        for i in range(3):
            t = ((now / 2.0) + i / 3) % 1.0
            size = 16 + 16 * t
            font = QFont(self.font())
            font.setPixelSize(round(size))
            font.setWeight(QFont.Weight.Black)
            path = QPainterPath()
            path.addText(QPointF(0, 0), font, "Z")
            path.translate(x0 + math.sin(t * math.tau) * 4 + t * 10, y0 - t * 46)
            p.setOpacity(max(0.0, 1.0 - t))
            p.setPen(QPen(QColor("#ffffff"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.tint)
            p.drawPath(path)
        p.setOpacity(1.0)

    def _paint_bubble(self, p: QPainter, text: str, shown: str) -> None:
        """흰 바탕·캐릭터 색 테두리·꼬리, 머리 위. 크기는 다 나온 글 기준(한 글자씩 나와도 말풍선이 흔들리지 않게)."""
        font = QFont(self.font())
        font.setPixelSize(13)
        metrics = QFontMetricsF(font)
        box = metrics.boundingRect(QRectF(0, 0, WIN_W - 40, 200),
                                   int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft), text)
        note_font = QFont(self.font())
        note_font.setPixelSize(NOTE_PX)
        # 진행 목록은 여러 줄(줄바꿈) — 줄마다 그리고 넓으면 접는다
        note_box = QFontMetricsF(note_font).boundingRect(QRectF(0, 0, WIN_W - 40, 400),
                                                         int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft),
                                                         self._note) if self._note else QRectF()
        note_h = note_box.height() + 3 if self._note else 0.0
        note_w = note_box.width()
        more_w = 12.0 if self._more else 0.0
        button_font = QFont(self.font())
        button_font.setPixelSize(12)
        widths = [QFontMetricsF(button_font).horizontalAdvance(label) + 20 for _key, label, _main in self._buttons]
        row_w = sum(widths) + 6 * (len(widths) - 1) if widths else 0.0
        note_h += BUTTON_H + 7 if widths else 0.0   # 버튼 줄도 글 아래 자리
        w, h = max(box.width() + more_w, note_w, row_w) + 22, box.height() + 14 + note_h
        head = self._sprite.top() if not self._sprite.isNull() else BUBBLE_H
        cx = self._ww / 2 + self._dx   # 캐릭터 가운데(화면 끝에 기대면 창 가운데가 아님)
        rect = QRectF(cx - w / 2, max(2.0, head - h - 6), w, h)
        if self._dx:
            rect.translate(max(2.0 - rect.left(), 0.0) + min(self._ww - 2 - rect.right(), 0.0), 0)
        if widths:   # 화면 끝(구석)에 있어도 버튼이 화면 밖으로 나가지 않게 말풍선만 안쪽으로
            area = self.screen().availableGeometry()
            shift = max(0.0, area.left() + 4 - (self.x() + rect.left())) + min(0.0, area.right() - 4 - (self.x() + rect.right()))
            rect.translate(max(2.0 - rect.left(), min(self._ww - 2 - rect.right(), shift)), 0)
        self._bubble_rect = QRectF(rect)   # 누름 판정(퀘스트 대화 중 말풍선 누르면 다음 줄)
        path = QPainterPath()
        path.addRoundedRect(rect, 10, 10)
        tail = QPainterPath()
        cx = max(rect.left() + 18, min(rect.right() - 18, cx))   # 꼬리는 늘 캐릭터 쪽
        tail.moveTo(cx - 7, rect.bottom() - 1)
        tail.lineTo(cx, rect.bottom() + 7)
        tail.lineTo(cx + 7, rect.bottom() - 1)
        path = path.united(tail)
        if self.outline is not None:
            p.setPen(QPen(self.outline, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        p.setPen(QPen(self.tint, 2))
        p.setBrush(QColor(255, 255, 255, 245))
        p.drawPath(path)
        p.setFont(font)
        p.setPen(QColor("#2b2d33"))
        # 왼쪽 위 기준으로 — 한 글자씩 나와도 이미 나온 글자가 움직이지 않게
        inner = rect.adjusted(11, 7, -11, -7 - note_h)
        p.drawText(inner, int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), shown)
        if self._more and len(shown) >= len(text):   # 다 나온 뒤 끝에 작은 ▼(누르면 다음 줄)
            tri = QPainterPath()
            cx, cy = inner.right() - 3, inner.bottom() - 5
            tri.moveTo(cx - 4, cy - 3)
            tri.lineTo(cx + 4, cy - 3)
            tri.lineTo(cx, cy + 2)
            tri.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.tint)
            p.drawPath(tri)
        if self._note:
            p.setFont(note_font)
            p.setPen(QColor(NOTE_COLOR))
            p.drawText(QRectF(inner.left(), inner.bottom() + 3, inner.width() + 1, note_h),
                       int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), self._note)

        if widths:
            x, y = rect.center().x() - row_w / 2, rect.bottom() - 7 - BUTTON_H
            p.setFont(button_font)
            for (key, label, main), width in zip(self._buttons, widths):
                spot = QRectF(x, y, width, BUTTON_H)
                self._button_rects.append((key, spot))
                self._paint_button(p, spot, label, main, key == self._button_over)
                x += width + 6

    def _paint_button(self, p: QPainter, rect: QRectF, label: str, main: bool, over: bool) -> None:
        """강조 = 캐릭터 색 바탕, 보통 = 흰 바탕·회색 선. 마우스를 올리면 조금 진하게."""
        fill = QColor(self.tint) if main else QColor("#ffffff")
        if over:
            fill = fill.darker(112 if main else 106)
        light = 0.299 * fill.red() + 0.587 * fill.green() + 0.114 * fill.blue() > 150
        p.setPen(Qt.PenStyle.NoPen if main else QPen(QColor("#c3c8d0"), 1))
        p.setBrush(fill)
        p.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), 6, 6)
        p.setPen(QColor("#2b2d33" if light else "#ffffff"))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

    def _button_at(self, pos) -> str | None:
        return next((key for key, rect in self._button_rects if rect.contains(pos)), None) if self._bubble else None

    # ---- 마우스(캐릭터 위만) ------------------------------------------------------------------
    def _on_figure(self, pos) -> bool:
        if self.brain.state in brain_mod.BIG_STATES:   # 큰 동작(차원 균열) 동안도 누르는 자리는 평소 몸(서기 첫 장) — 균열은 안 눌림
            return self._on_stand(pos)
        if not self._sprite.contains(pos):
            return False
        name = self.brain.frame(self._clock())
        image = self._image(name) if hasattr(self.frames, "meta") else self.frames.get(name)   # 그때그때 읽기: 화면용 장으로
        if image is None:
            return False
        kx, ky = image.width() / self._sprite.width(), image.height() / self._sprite.height()   # 가로만 배율이면 둘이 다름
        x = (pos.x() - self._sprite.left()) * kx
        if self.brain.flipped():
            x = image.width() - 1 - x
        y = (pos.y() - self._sprite.top()) * ky
        if not (0 <= x < image.width() and 0 <= y < image.height()):
            return False
        return image.pixelColor(int(x), int(y)).alpha() > 40

    def _on_stand(self, pos) -> bool:
        """서기 첫 장을 지금 발 자리에 그렸을 때 그 그림 위인지(BIG_STATES 동안 누름 판정)."""
        first = self.brain.profile.anims["stand"][0][0]
        image = self._image(first) if hasattr(self.frames, "meta") else self.frames.get(first)
        rect = self._rect(first)
        if image is None or rect.isEmpty() or not rect.contains(pos):
            return False
        k = image.width() / rect.width()
        x, y = (pos.x() - rect.left()) * k, (pos.y() - rect.top()) * k
        return 0 <= x < image.width() and 0 <= y < image.height() and image.pixelColor(int(x), int(y)).alpha() > 40

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and (key := self._button_at(event.position())) is not None:
            self.events.emit([("bubble_button", key)])
            return
        if event.button() == Qt.MouseButton.LeftButton:
            pos, body = event.position(), self._on_figure(event.position())
            if self._mark_rect.contains(pos) or (self._mark_hit().contains(pos) and not body):
                if not self.quest_up():   # 표시를 눌러 연 말이 동작이 끝나길 기다리는 중이면 또 열지 않음
                    self.brain.settle(self._clock())
                    self.events.emit([("quest_click",)])   # 퀘스트는 머리 위 ! ?와 말풍선을 눌러서만(사용자 12-29)
                return
            if self._bubble and self._quest and self._bubble_rect.contains(pos):
                self._press_quest()
                return
            if self.brain.quest_hold and body:
                return   # 퀘스트 그림·모션을 끝까지 보여 주는 중(사용자 12-15)
        if event.button() == Qt.MouseButton.LeftButton and not self._on_figure(event.position()) \
                and self._on_egg(event.position()):
            self._egg_hold = self.brain.egg.poke(self._clock())   # 알 누르기 → 톡톡(끌기·찔러 보기·점수 없음, 8-6절)
            self.update()
            if self._egg_hold:
                self.events.emit([("egg_click",)])   # 베르타 300 '아무거나 만지기'만 셈
            return
        if event.button() != Qt.MouseButton.LeftButton or not self._on_figure(event.position()):
            event.ignore()
            return
        g = event.globalPosition()
        self.brain.press(self._clock(), g.x(), g.y())

    def _on_egg(self, pos) -> bool:
        """마우스가 누르기·쓰다듬기를 받는 알 위(부화 전·보일 때만)."""
        egg = self.brain.egg
        return egg is not None and egg.touchable() and self.egg_rect().contains(pos)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        now = self._clock()
        g = event.globalPosition()
        if self._egg_hold:
            return   # 알은 끌리지 않음
        if event.buttons() & Qt.MouseButton.LeftButton:
            events = self.brain.move(now, g.x(), g.y())
            if ("drag_start",) in events:
                self.hush()
            self._place()
            self.update()
        else:
            pos = event.position()
            over = self._button_at(pos)
            if over != self._button_over:
                self._button_over = over
                self.update()
            on_head = (self._on_figure(pos) or self._sprite.contains(pos)) and \
                pos.y() < self._sprite.top() + self._sprite.height() * 0.4
            events = self.brain.hover(now, g.x(), on_head)
            egg = self.brain.egg
            if egg is not None:
                if not on_head and self._on_egg(pos):
                    events = events + egg.rub(now, g.x())   # 알 쓰다듬기(베르타 200 egg_pet 칸)
                    self.update()
                else:
                    egg.rub_reset()
        if events:
            self.events.emit(events)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._egg_hold:
            self._egg_hold = False
            return
        self._keep_head_on_release()
        self._release_shift()
        events = self.brain.release(self._clock())
        self._place()
        self.update()
        if events:
            self.events.emit(events)
