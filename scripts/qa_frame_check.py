"""QA 그림 검증 도구(사용자 지시 11-27 — '검증 도구로 이미지 튀는 부분이 없는지 확실히 검증').

앱에 들어간 펫 그림(assets/characters/<폴더>[/outfits/<옷>])을 사람이 축소 화면으로 훑는 대신 숫자로 검사한다.

  uv run --frozen python -m scripts.qa_frame_check Starline [--outfit KEY] [--source DIR] [--base REV] [--sheet out.png]

검사
1. 튐(동작 안·동작 사이 — 앉은 반복은 모든 장 → 일어나기 첫 장도): 앱이 그리는 자리(그림 아래 가운데 + anchors.json)에서 발 위치(알파 바닥 줄·바닥 띠 가운데)가
   이어지는 두 장 사이에 크게 바뀌는지. 동작 안 이어지는 장, 반복 동작의 끝→처음, 서기→동작 첫 장·동작 끝 장→다음 상태(next_map).
   끌기·떨어지기·착지·걷기는 원래 발이 움직이므로 가로 튐만 느슨하게 본다.
2. 머리 크기 튐: 이어지는 두 장의 머리(알파 상자 위 35%) 실루엣 맞춤 배율(scripts.silhouette.best_scale)이 ±5% 넘는지.
3. 원본과 다른 곳(--source): 같은 이름의 원본 그림을 앱 크기로 줄여 겹친 뒤 12×12 칸마다 평균 색 차 —
   한 칸이라도 크게 다르면 '원본과 다른 부분(합성·보정·얼룩)'. 원본 짝은 빌드 스크립트의 FOLDERS로 찾는다(Starline).
4. 이전 판과 다른 곳(--base REV): git REV의 같은 파일과 칸 비교 — 의도하지 않은 그림 변경 찾기.

결과: 문제마다 한 줄(어느 동작·어느 장·숫자), 없으면 '통과'. 문제가 있으면 종료 코드 1.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CHARS = ROOT / "src" / "mabinogi_addon" / "assets" / "characters"
BLOCK = 12
BLOCK_LIMIT = 8.0       # 칸 평균 색 차(0~255) — 원본 그대로 WebP는 최대 6.0, 입 합성 얼룩 판(6bd27072)은 30장 중 28장이 넘음(최대 37)
FOOT_Y_LIMIT = 4        # 저장 px — 발 바닥 줄이 이어지는 장 사이에 이보다 많이 바뀌면 튐
FOOT_X_LIMIT = 6        # 저장 px — 발 가운데
HEAD_LIMIT = 0.05       # 머리 배율 ±5%
# 머리 위 띠(위 35%)가 모자인 착장 — 서기 이음 머리 배율도 ±5%(모자 챙 기울기가 장마다 달라 머리 실루엣이 1.03배로 잡힘, 얼굴은 같음 — 기획 12-10)
HAT_OUTFITS = {("아리아", "summer_dress")}
SOLE_ROWS = 12           # 발바닥 띠(맨 아래 줄 수, 저장 px) — 발만 들어가는 높이(soles_steady)
STAND_LIMIT = 0.03      # 서기로 들어가고 나오는 장의 키 차 ±3%(사용자 11-28 '착지 다음 서기로 바뀔 때 작아짐' — 머리 0.96·키 1.066을 놓침)
MOVING = {"walk", "drag", "fall", "land", "land2", "fly", "fly_loop", "poof"}   # 발이 원래 움직이는 동작(가로 튐만 느슨히, 세로는 안 봄)
# 베르타 따라다니는 알(egg_*): 펫과 따로 바닥에 그리는 그림 — 뜀은 원래 위아래로 움직임
# 베르타 변신(12-06): 펑 연기(smoke — 상태 아님, 캐릭터 위에 얹는 그림)가 가장 짙을 때 바뀌는 이음은 연기에 덮여 안 보임 → 검사 밖
SMOKE_SWAPS = {("fly", "fly_loop"), ("poof", "stand")}
# 베르타 앉아서 알 쓰다듬기(12-06 R18·R18-2): 그림에 알이 들어 있음 — 알 없는 그림(서기)과 이을 때는 앱처럼 서기 + 따라다니는
# 알(쉬는 장, frames.json eggSpot 자리, 펫 뒤)을 합쳐 비교(알이 영상 알 자리에 와서 멈춘 뒤 앉고, 일어나면 그 자리에 다시 보임)
EGG_HELD = ("eggpet", "eggrise")
VIDEO_FRAMES = 96       # 영상판 한 영상 장 수 — 0 → 95 반복 동작은 끝 장 다음이 0장(이웃 장)


def read(path: Path) -> np.ndarray | None:
    data = np.fromfile(str(path), np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED) if data.size else None
    if image is None or image.ndim != 3 or image.shape[2] != 4:
        return None
    return image


def read_rev(rev: str, path: Path) -> np.ndarray | None:
    rel = path.resolve().relative_to(ROOT).as_posix()
    out = subprocess.run(["git", "show", f"{rev}:{rel}"], cwd=ROOT, capture_output=True)
    if out.returncode or not out.stdout:
        return None
    image = cv2.imdecode(np.frombuffer(out.stdout, np.uint8), cv2.IMREAD_UNCHANGED)
    return image if image is not None and image.ndim == 3 and image.shape[2] == 4 else None


def frame_path(folder: Path, name: str) -> Path | None:
    for ext in (".png", ".webp"):
        if (folder / f"{name}{ext}").is_file():
            return folder / f"{name}{ext}"
    return None


@dataclass
class Shape:
    foot_y: float     # 그림 아래에서 알파 바닥 줄까지(저장 px) — 앱은 그림 아래를 발 자리로 그림
    foot_x: float     # 바닥 띠(아래 10%) 알파 가운데 − 그림 가운데
    head: np.ndarray  # 알파 상자 위 35%(BGRA)
    height: float = 0.0   # 알파 상자 키(저장 px)


def shape(image: np.ndarray, anchor: tuple[float, float]) -> Shape:
    alpha = image[..., 3] > 128
    rows = np.where(alpha.any(1))[0]
    h, w = alpha.shape
    if rows.size == 0:
        return Shape(0.0, 0.0, image[:1, :1])
    top, bottom = rows[0], rows[-1]
    band = alpha[max(top, bottom - max(2, (bottom - top) // 10)):bottom + 1]
    xs = np.where(band.any(0))[0]
    cols = np.where(alpha.any(0))[0]
    tight = image[top:bottom + 1, cols[0]:cols[-1] + 1]
    return Shape(foot_y=(h - 1 - bottom) - anchor[1],
                 foot_x=(xs.mean() if xs.size else w / 2) - w / 2 + anchor[0],
                 head=tight[:max(1, round(tight.shape[0] * 0.35))], height=float(bottom - top))


def block_diff(a: np.ndarray, b: np.ndarray) -> tuple[float, tuple[int, int]]:
    """같은 크기 두 그림 — 둘 중 하나라도 불투명한 곳의 12×12 칸 평균 색 차 최대값과 그 칸 위치."""
    if a.shape != b.shape:
        b = cv2.resize(b, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_AREA)
    mask = ((a[..., 3] > 128) | (b[..., 3] > 128)).astype(np.float32)
    diff = np.abs(a[..., :3].astype(np.float32) - b[..., :3].astype(np.float32)).mean(2) * mask
    diff += np.abs(a[..., 3].astype(np.float32) - b[..., 3].astype(np.float32)) * 0.5
    h, w = diff.shape
    hh, ww = h // BLOCK * BLOCK, w // BLOCK * BLOCK
    if hh == 0 or ww == 0:
        return 0.0, (0, 0)
    blocks = diff[:hh, :ww].reshape(hh // BLOCK, BLOCK, ww // BLOCK, BLOCK).mean((1, 3))
    weight = mask[:hh, :ww].reshape(hh // BLOCK, BLOCK, ww // BLOCK, BLOCK).mean((1, 3))
    blocks = np.where(weight > 0.3, blocks, 0)
    i = np.unravel_index(int(np.argmax(blocks)), blocks.shape)
    return float(blocks[i]), (int(i[1] * BLOCK), int(i[0] * BLOCK))


def _stand_h(directory: Path) -> float:
    try:
        value = json.loads((directory / "frames.json").read_text(encoding="utf-8")).get("standH", 0)
    except (OSError, ValueError, AttributeError):
        return 0.0
    return float(value) if isinstance(value, (int, float)) else 0.0


def recolored_sources(folder: str, outfit: str = "") -> dict[str, np.ndarray]:
    """빌드가 머리색을 서 있기에 맞춘 착장(다래 영상판 착장 — build_dare_video colors=True)·착지 연기 끝을 옅게 한 장은 그 맞춘 원본과 비교.
    머리색 맞춤은 일부러 바꾼 것(하얀 오프숄더 깨기 머리 ΔE 19 → 2, 기획 D27) — 원본과 다름 검사는 장 섞임·번짐을 봄."""
    if folder != "다래":
        return {}
    from scripts import build_dare_video as d
    src = {"": d.SRC, "frill_pajama": d.FRILL_SRC, "white_offshoulder": d.WS_SRC}.get(outfit)
    if src is None:
        return {}
    made = d.frames(src, colors=bool(outfit))
    # 착지 연기 좌우 끝 옅게(smoke_fade, 12-10)도 일부러 바꾼 것 — 같은 처리를 한 원본과 비교
    made.update({n: d.smoke_fade(im) for n, im in made.items() if n.startswith("land_")})
    return made if outfit else {n: im for n, im in made.items() if n.startswith("land_")}


def source_map(folder: str, outfit: str = "") -> dict[str, Path]:
    """앱 장 이름 → 기획 원본 파일(빌드 스크립트 표 그대로). Starline·다래·시엘 영상판, 영상판 착장(다래 frill_pajama·white_offshoulder·레나 lab·red_dress·아리아 tshirt·이안 vest_tie·guild_uniform·시엘 hood_coat)."""
    if folder == "다래":
        from scripts import build_dare_video as d
        src = {"frill_pajama": d.FRILL_SRC, "white_offshoulder": d.WS_SRC}.get(outfit, d.SRC)
        out = {f"stand_{i}": src / f"stand_{i:02d}.png" for i in range(30)}
        for prefix, (sub, indices, _ref) in d.FOLDERS.items():
            out.update({f"{prefix}_{i}": src / sub / f"{i:02d}.png" for i in indices})
        out.update({f"talk_{k}_0": src / d.TALK / f"{i:02d}.png" for k, i in d.TALK_PICK.items()})
        out["talk_base_0"] = src / d.TALK / f"{d.TALK_BODY:02d}.png"
        return {k: v for k, v in out.items() if v.is_file()}
    if folder == "시엘":
        from scripts import build_ciel_video as e
        src = {"hood_coat": e.HOOD_SRC, "knit_muffler": e.KNIT_SRC}.get(outfit, e.SRC)
        out = {f"stand_{i}": src / f"stand_{i:02d}.png" for i in range(40)}
        for prefix, (sub, indices, _ref) in e.FOLDERS.items():
            out.update({f"{prefix}_{i}": src / sub / f"{i:02d}.png" for i in indices})
        out.update({f"talk_{k}_0": src / e.TALK / f"{i:02d}.png" for k, i in e.TALK_PICK.items()})
        out["talk_base_0"] = src / e.TALK / f"{e._talk_table(src)[0]:02d}.png"
        return {k: v for k, v in out.items() if v.is_file()}
    if folder == "이안":
        from scripts import build_ian_video as e
        src = {"vest_tie": e.VEST_SRC, "guild_uniform": e.GUILD_SRC}.get(outfit, e.SRC)
        out = {f"stand_{i}": src / f"stand_{i:02d}.png" for i in range(30)}
        for prefix, (sub, indices, _ref) in e.FOLDERS.items():
            out.update({f"{prefix}_{i}": src / sub / f"{i:02d}.png" for i in indices})
        over = e.TALK_OVERRIDE.get(src, {})
        out.update({f"talk_{k}_0": src / e.TALK / f"{over.get(k, i):02d}.png" for k, i in e.TALK_PICK.items()})
        out["talk_base_0"] = src / e.TALK / f"{e._talk_table(src)[0]:02d}.png"
        lands = list(e.FOLDERS["land"][1])
        for i in lands[len(lands) - e.LAND_STAND.get(src, 0):]:   # 서기 첫 장으로 바꾼 끝 장 — 원본 비교 안 함
            out.pop(f"land_{i}", None)
        return {k: v for k, v in out.items() if v.is_file()}
    if folder == "아리아":
        from scripts import build_aria_video as a
        src = {"tshirt": a.TSHIRT_SRC, "summer_dress": a.SUMMER_SRC}.get(outfit, a.SRC)
        out = {f"stand_{i}": src / f"stand_{i:02d}.png" for i in range(30)}
        for prefix, (sub, indices, _ref) in a.FOLDERS.items():
            out.update({f"{prefix}_{i}": src / sub / f"{i:02d}.png" for i in indices})
        for prefix, (sub, *_rest) in a.TALKS.items():
            body, _m, picks = a.talk_spec(prefix, src)
            out[f"{prefix}base_0"] = src / sub / f"{body:02d}.png"
            out.update({f"{prefix}{k}_0": src / sub / f"{i:02d}.png" for k, i in picks.items()})
        return {k: v for k, v in out.items() if v.is_file()}
    if folder == "레나":
        from scripts import build_lena_video as e
        src = {"lab": e.LAB_SRC, "red_dress": e.RED_SRC}.get(outfit, e.SRC)
        out = {f"stand_{i}": src / f"stand_{i:02d}.png" for i in range(30)}
        for prefix, (sub, indices, _ref) in e.FOLDERS.items():
            out.update({f"{prefix}_{i}": src / sub / f"{i:02d}.png" for i in indices})
        for part, (sub, _ref) in enumerate(e.GRIMOIRE):
            out.update({f"motion_grimoire_{part * 30 + i}": src / sub / f"{i:02d}.png" for i in range(30)})
        out.update({f"talk_{k}_0": src / e.TALK / f"{i:02d}.png" for k, i in e._talk_table(src)[1].items()})
        out["talk_base_0"] = src / e.TALK / f"{e._body(src):02d}.png"
        return {k: v for k, v in out.items() if v.is_file()}
    if folder != "Starline":
        return {}
    from scripts import build_starline_video as b
    src = Path(getattr(b, "SRC"))
    out: dict[str, Path] = {}
    for i in range(30):
        out[f"stand_{i}"] = src / f"stand_{i:02d}.png"
    for prefix, (sub, indices) in b.FOLDERS.items():
        for i in indices:
            out[f"{prefix}_{i}"] = src / sub / f"{i:02d}.png"
    walk = Path(getattr(b, "WALK_SRC"))
    for i in range(14):
        out[f"walk_{i}"] = walk / f"vwalk14_{i}.png"
    return {k: v for k, v in out.items() if v.is_file()}


def composite_boxes(folder: str, outfit: str = "") -> dict[str, tuple[int, int, int, int]]:
    """입 합성 장 이름 → 입 상자(저장 px) — 빌드 스크립트 표 그대로(Starline·다래 영상판)."""
    try:
        if folder == "Starline":
            from scripts import build_starline_video as b
        elif folder == "다래":
            from scripts import build_dare_video as b
        elif folder == "레나":
            from scripts import build_lena_video as b
        elif folder == "이안":
            from scripts import build_ian_video as b
        elif folder == "시엘":
            from scripts import build_ciel_video as b
        elif folder == "아리아":
            from scripts import build_aria_video as b
            boxes = b.talk_boxes({"tshirt": b.TSHIRT_SRC, "summer_dress": b.SUMMER_SRC}.get(outfit, b.SRC))
            return {f"{prefix}{key}_0": tuple(boxes[prefix][0]) for prefix, spec in b.TALKS.items() for key in spec[3]}
        else:
            return {}
    except ImportError:
        return {}
    box = tuple(int(round(v)) for v in b.MOUTH_BOX)
    return {f"talk_{key}_0": box for key in b.TALK_MOUTH}


def check(folder: str, outfit: str = "", source: Path | None = None, base: str | None = None,
          sheet: Path | None = None, stage: int = 0) -> list[str]:
    from mabinogi_addon.character import brain as br
    from mabinogi_addon.character import motions
    from scripts.silhouette import best_scale

    base_dir = CHARS / folder
    look = [base_dir / "outfits" / outfit, base_dir] if outfit else [base_dir]
    video_outfit = bool(outfit) and _stand_h(base_dir / "outfits" / outfit) > 0   # 영상판 착장(다래 프릴 잠옷 11-30) — 기본 옷 프로필·모션
    sheet_outfit = bool(outfit) and folder in br.SHEET_PROFILES and not video_outfit   # 예전 시트 착장 = 옷 폴더 한 벌(예전 시트 프로필·크기)
    if sheet_outfit or video_outfit:
        base_dir = base_dir / "outfits" / outfit
        look = [base_dir]
    profile = br.profile_for(folder, sheet_outfit)
    try:
        anchors = json.loads((base_dir / "anchors.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        anchors = {}
    holds_egg = True   # 앉아 쉬기 장(eggpet·eggrise)에 알이 들어 있나 — ♥300 세트(holdsEgg false)는 알 없이 앉기(R18-0)
    if stage and not outfit:   # 호감도 단계 세트(베르타 ♥300 알 없는 판 — 앱 load_frames·controller와 같은 고르기)
        from mabinogi_addon.character import egg_stages
        chosen = egg_stages.set_dir(folder, stage, CHARS)
        if chosen is not None:
            try:
                holds_egg = json.loads((chosen / "frames.json").read_text(encoding="utf-8")).get("holdsEgg", True) is not False
            except (OSError, ValueError, AttributeError):
                holds_egg = True
            look = [*egg_stages.chain(chosen), *look]
            profile = br.stage_profile(folder, egg_stages.variant(chosen), profile)
            anchors.update({k: list(v) for k, v in egg_stages.anchors_over(chosen).items()})
    seqs: dict[str, list[str]] = {state: list(frames) for state, (frames, _t, _l) in profile.anims.items() if state != "smoke"}
    if stage and not outfit and "egg_hop" in seqs:   # 알 단계 세트 뜀 고리(frames.json eggHop — 높은 세트가 이김)
        from mabinogi_addon.character import egg as egg_mod
        for where in reversed(egg_stages.chain(egg_stages.set_dir(folder, stage, CHARS))):
            try:
                hop = json.loads((where / "frames.json").read_text(encoding="utf-8")).get("eggHop")
            except (OSError, ValueError, AttributeError):
                hop = None
            if hop is not None:
                seqs["egg_hop"] = list(egg_mod.hop_frames(hop))
    if "eggpet" in seqs:   # 앉아서 알 쓰다듬기 반복 구간(frames.json eggPetLoop — 높은 세트가 이김, 앱 Brain._anim과 같음)
        from mabinogi_addon.character import egg_stages as _es
        where_list = [*reversed(_es.chain(_es.set_dir(folder, stage, CHARS)))] if stage and not outfit else []
        loop = None
        for where in [base_dir, *where_list]:
            try:
                got_loop = json.loads((where / "frames.json").read_text(encoding="utf-8")).get("eggPetLoop")
            except (OSError, ValueError, AttributeError):
                got_loop = None
            if isinstance(got_loop, list) and len(got_loop) in (2, 4):
                loop = got_loop
        if loop is not None:
            seqs["eggpet"] = [f"eggpet_{i}" for i in br.egg_pet_indices(*loop)]
    if outfit and "joy" in seqs and not any(frame_path(d, seqs["joy"][0]) for d in look):
        del seqs["joy"]   # 기쁨이 아직 없는 착장(기획 12-23) — 앱도 서 있기로 둠(companion_joy.joy_state)
    for m in motions.of(folder, sheet_outfit):
        first = m.names()[0]
        if outfit and not any((d / f"{first}.{ext}").is_file() for d in look for ext in ("webp", "png")):
            continue   # 그 옷엔 없는 모션(레나 빨간 원피스·이안 정복의 ♥100·125·150, 12-14) — 앱도 뺌(motions.unlocked)
        seqs[f"motion:{m.key}"] = list(m.names())
    loops = {state for state, (_f, _t, loop) in profile.anims.items() if loop}

    cache: dict[str, tuple[np.ndarray, Path] | None] = {}

    def get(name: str):
        if name not in cache:
            path = next((p for p in (frame_path(d, name) for d in look) if p is not None), None)
            image = read(path) if path is not None else None
            cache[name] = (image, path) if image is not None else None
        return cache[name]

    try:   # 저장 키가 큰 캐릭터(Starline 원본 크기 524)는 px 기준을 같은 비율로(기준 = 서기 키 285)
        stand_h = float(json.loads((base_dir / "frames.json").read_text(encoding="utf-8")).get("standH", 285))
    except (OSError, ValueError):
        stand_h = 285.0
    px = stand_h / 285.0
    try:
        meta = json.loads((base_dir / "frames.json").read_text(encoding="utf-8"))
        draw_scale = meta.get("drawScale", {}) or {}
        draw_scale_x = meta.get("drawScaleX", {}) or {}   # 가로만 배율(레나 12-15)
        step = int(meta.get("frameStep", 1) or 1)   # 베르타: 영상 두 장에 한 장(이름 = 원본 장 번호 — 이웃 장 번호 차 2)
    except (OSError, ValueError, AttributeError, TypeError):
        draw_scale, draw_scale_x, step = {}, {}, 1
    shapes: dict[str, Shape] = {}
    info: list[tuple[str, str, str]] = []   # 원본 영상 이웃 장 — 앱이 만든 튐이 아니라 검사 대상 밖(원본 비교로 따로 봄)
    problems: list[str] = []
    flagged: list[tuple[str, str]] = []
    for state, names in seqs.items():
        for name in names:
            got = get(name)
            if got is None:
                problems.append(f"{state}: {name} 그림 없음")
                continue
            sh = shape(got[0], tuple(anchors.get(name, (0, 0))))
            k = draw_scale.get(name, draw_scale.get(name.rsplit("_", 1)[0], 1.0))   # 앱이 그릴 때 곱하는 배율(frames.json drawScale — 장 이름 먼저)
            kx = k * draw_scale_x.get(name, draw_scale_x.get(name.rsplit("_", 1)[0], 1.0))   # drawScaleX — 가로만
            if k != 1.0 or kx != 1.0:
                head = cv2.resize(sh.head, None, fx=kx, fy=k, interpolation=cv2.INTER_AREA)
                sh = Shape(foot_y=sh.foot_y * k, foot_x=sh.foot_x * kx, head=head, height=sh.height * k)
            shapes[name] = sh

    try:
        egg_spot = float(json.loads((base_dir / "frames.json").read_text(encoding="utf-8")).get("eggSpot", 0) or 0)
    except (OSError, ValueError, AttributeError, TypeError):
        egg_spot = 0.0

    def held(name: str) -> bool:
        return holds_egg and name.rsplit("_", 1)[0] in EGG_HELD

    def with_egg(name: str) -> str | None:
        """알 없는 장 + 따라다니는 알(egg_94 — 쉬는 장, 발치 오른쪽 eggSpot, 펫 뒤)을 앱처럼 합친 모양(shapes에 넣고 그 이름)."""
        key = f"__egg__{name}"
        if key in shapes:
            return key
        body, egg = get(name), get("egg_94")
        if body is None or egg is None or not egg_spot:
            return None
        W, H, CX, CY = 2400, 1600, 1200, 1300
        canvas = np.zeros((H, W, 4), np.float32)
        for image, nm, dx in ((egg[0], "egg_94", egg_spot), (body[0], name, 0.0)):   # 알 먼저(펫 뒤)
            h, w = image.shape[:2]
            ax, ay = anchors.get(nm, (0, 0))
            x0, y0 = round(CX + dx - w / 2 + ax), round(CY - h + ay)
            src = image.astype(np.float32)
            a = src[..., 3:4] / 255
            region = canvas[y0:y0 + h, x0:x0 + w]
            region[..., :3] = src[..., :3] * a + region[..., :3] * (1 - a)
            region[..., 3:4] = 255 * a + region[..., 3:4] * (1 - a)
        shapes[key] = shape(canvas.clip(0, 255).astype(np.uint8), (0.0, H - CY))
        return key

    def neighbours(a: str, b: str) -> bool:
        """원본 영상에서 바로 이웃한 두 장(같은 앞부분, 번호 차 1) — 그 사이 움직임은 그림 자체(영상)의 것."""
        pa, _, ia = a.rpartition("_")
        pb, _, ib = b.rpartition("_")
        if not (pa == pb and ia.isdigit() and ib.isdigit()):
            return False
        return abs(int(ia) - int(ib)) == step or (step > 1 and (int(ia) + step) % VIDEO_FRAMES == int(ib) == 0)

    def upper_steady(a: str, b: str) -> bool:
        """두 장을 앱 자리에 놓았을 때 윗몸이 그대로인지 — 머리 꼭대기 높이 차 ≤ FOOT_Y_LIMIT, 윗몸 가로(알파 위상 상관) ≤ FOOT_X_LIMIT.
        빨간 원피스 레나(12-10): 구석에 걸터앉아 굽 구두를 흔드는 반복 → 내려오기 첫 장에서 발 띠만 5~9 저장 px 차이, 머리·몸은 1px 안."""
        from scripts.build_dare_video import body_dx
        ga, gb = get(a), get(b)
        if ga is None or gb is None or ga[0].shape[0] > 800 or gb[0].shape[0] > 800:
            return False
        (ia, _pa), (ib, _pb) = ga, gb
        (axa, aya), (axb, ayb) = anchors.get(a, (0, 0)), anchors.get(b, (0, 0))

        def top(image: np.ndarray, ay: float) -> float:
            rows = np.where((image[..., 3] > 128).any(1))[0]
            return float(image.shape[0] - rows[0]) - ay
        dx = body_dx(ia, (round(axa - axb), round(aya - ayb)), ib)
        return abs(top(ia, aya) - top(ib, ayb)) <= FOOT_Y_LIMIT * px and abs(dx) <= FOOT_X_LIMIT * px

    hat = (folder, outfit) in HAT_OUTFITS

    def soles_steady(a: str, b: str) -> bool:
        """앱 자리에 놓은 두 장의 발바닥(맨 아래 SOLE_ROWS 줄 — 발만 들어감) 가운데·높이 차가 발 한도 안인지.
        아리아 여름 드레스(12-10): 바닥 10% 띠에 흔들리는 머리끝이 들어가 띠 가운데가 7~8px 옮겨 잡힘 — 발 픽셀은 기본 옷과 같음."""
        ga, gb = get(a), get(b)
        if ga is None or gb is None:
            return False

        def sole(image: np.ndarray, anchor) -> tuple[float, float]:
            alpha = image[..., 3] > 128
            rows = np.where(alpha.any(1))[0]
            xs = np.where(alpha[max(0, rows[-1] - SOLE_ROWS + 1):rows[-1] + 1].any(0))[0]
            return float(xs.mean() - image.shape[1] / 2 + anchor[0]), float(image.shape[0] - 1 - rows[-1] - anchor[1])
        (xa, ya), (xb, yb) = sole(ga[0], anchors.get(a, (0, 0))), sole(gb[0], anchors.get(b, (0, 0)))
        return abs(xa - xb) <= FOOT_X_LIMIT * px and abs(ya - yb) <= FOOT_Y_LIMIT * px

    sit_starts = {seqs[s][0] for s in getattr(profile, "sitting", ()) if seqs.get(s)}

    def compare(label: str, a: str, b: str, moving: bool, stand_edge: bool = False) -> None:
        if held(a) != held(b):   # 알이 든 장 ↔ 알 없는 장: 알 없는 쪽에 따라다니는 알을 합쳐서
            a, b = (a, with_egg(b)) if held(a) else (with_egg(a), b)
            if a is None or b is None:
                return
        if a not in shapes or b not in shapes or a == b:
            return
        if neighbours(a, b):
            info.append((label, a, b))
            return
        sa, sb = shapes[a], shapes[b]
        dy, dx = abs(sa.foot_y - sb.foot_y), abs(sa.foot_x - sb.foot_x)
        if "(아무 장)→" in label and (dy > FOOT_Y_LIMIT * px or dx > FOOT_X_LIMIT * px) and upper_steady(a, b):
            # 앉아 다리 흔드는 반복 → 일어나기: 발 띠가 흔들리는 구두·치마 끝을 잼 — 윗몸(머리 꼭대기·몸 가로)이 그대로면 튐 아님
            info.append((f"{label}(윗몸 그대로)", a, b))
            return
        if not moving and dy > FOOT_Y_LIMIT * px and b in sit_starts and upper_steady(a, b):
            # 앉기 → 앉은 반복 첫 장: 다리 흔드는 반복의 구두 끝이 발 띠를 잼(빨간 원피스 레나 12-10, crouch_29 구두 끝 5px 아래)
            # — 윗몸(머리 꼭대기·몸 가로)이 그대로면 높이 튐 아님(머리 크기·가로는 그대로 검사)
            info.append((f"{label}(앉은 반복 첫 장·윗몸 그대로)", a, b))
            dy = 0.0
        if (not moving and dx > FOOT_X_LIMIT * px and dy <= FOOT_Y_LIMIT * px and soles_steady(a, b)
                and upper_steady(a, b)):
            # 발 띠(아래 10%)에 머리끝·치마가 들어가 가로만 옮겨 잡힘 — 발바닥·윗몸이 그대로면 튐 아님(가로만, 높이는 그대로 검사)
            info.append((f"{label}(발바닥·윗몸 그대로)", a, b))
            dx = 0.0
        if not moving and dy > FOOT_Y_LIMIT * px:
            problems.append(f"{label}: {a}→{b} 발 높이 {dy / px:.0f}px 튐(서기 키 285 기준)")
            flagged.append((a, b))
        if dx > (FOOT_X_LIMIT * 3 if moving else FOOT_X_LIMIT) * px:
            problems.append(f"{label}: {a}→{b} 발 가로 {dx / px:.0f}px 튐(서기 키 285 기준)")
            flagged.append((a, b))
        k = best_scale(sa.head, sb.head, 0.85, 1.15, 31)
        if stand_edge and sb.height and abs(sa.height / sb.height - 1) > STAND_LIMIT:
            problems.append(f"{label}: {a}→{b} 키 {sa.height / sb.height:.3f}배(서기 이음은 ±{STAND_LIMIT:.0%})")
            flagged.append((a, b))
        if abs(k - 1) > (STAND_LIMIT if stand_edge and not hat else HEAD_LIMIT):
            problems.append(f"{label}: {a}→{b} 머리 크기 {k:.2f}배")
            flagged.append((a, b))

    stand_first = seqs.get("stand", [None])[0]
    for state, names in seqs.items():
        moving = state in MOVING or state.startswith("egg_")
        for a, b in zip(names, names[1:]):
            compare(state, a, b, moving)
        if state in loops and len(names) > 1:
            compare(f"{state}(반복)", names[-1], names[0], moving)
        if (state.startswith("motion:") or state in profile.idle_states or state in profile.warm_idle   # ♥200 대기(비요른 B14~B16)
                or state in ("pet_in", "crouch", "crouch2", "sneeze", "eggpet")):
            compare(f"서기→{state}", stand_first, names[0], False, stand_edge=True)
        nxt = "stand" if state.startswith("motion:") else profile.next_map.get(state)
        if state == "sidesit_notice" or (state in ("sit_notice", "sit_notice2") and getattr(profile, "notice_holds", False)):
            continue   # 앉아서 클릭 동안 그때 장 그대로·끝나면 반복 멈춘 자리부터(brain notice_holds) — 정해진 장 이음이 없음
        settle = getattr(profile, "sit_settle", None)
        if settle and nxt == profile.sit_state and seqs.get(nxt):
            # 앉은 반복 들어갈 때 brain이 sit_settle만큼 아래에서 시작해 서서히 제자리로(Starline) — 그 순간 그리는 자리로 비교
            first = seqs[nxt][0]
            if first in shapes:
                sh = shapes[first]
                drop = settle[0] * px * 285.0 / 190.0   # 키 190 기준 px → 저장 px
                shapes["__settle__"] = Shape(foot_y=sh.foot_y - drop, foot_x=sh.foot_x, head=sh.head, height=sh.height)
                compare(f"{state}→{nxt}(내려 둔 자리)", names[-1], "__settle__", False)
            continue
        if nxt in seqs and nxt not in MOVING and not ("smoke" in profile.anims and (state, nxt) in SMOKE_SWAPS):
            compare(f"{state}→{nxt}", names[-1], seqs[nxt][0], False, stand_edge=(nxt == "stand"))

    # 앉아 있다 일어나기는 반복 중 아무 장에서나 시작함(brain: 게임에서 나가면 그때 장 → rise) — 반복의 모든 장 → rise 첫 장(QA 11-28)
    rise = seqs.get("rise")
    if rise:
        for state in profile.sitting:
            if state in loops and state in seqs and profile.next_map.get(state) != "sleep_up" and not state.startswith("sleep"):
                for name in dict.fromkeys(seqs[state]):
                    compare(f"{state}(아무 장)→rise", name, rise[0], False)
    # 바닥에 앉아 쉬는 대기(아리아 옆으로 앉기, 12-01): 쉬는 시간이 끝나거나 게임이 오면 반복 아무 장 → 일어나기 첫 장
    if seqs.get("sidesit_rise") and seqs.get("sidesit_loop"):
        for name in dict.fromkeys(seqs["sidesit_loop"]):
            compare("sidesit_loop(아무 장)→sidesit_rise", name, seqs["sidesit_rise"][0], False)
    # 엎드려 자는 중 클릭(brain click — 사용자 12-10 '잘 때에서 깨기로 바뀔 때 위치가 바뀜'): 반복 아무 장 → 엎드려 깨기 첫 장
    if seqs.get("sleep_up") and seqs.get("sleep_loop") and getattr(profile, "doze_state", None):
        for name in dict.fromkeys(seqs["sleep_loop"]):
            compare("sleep_loop(아무 장)→클릭 sleep_up", name, seqs["sleep_up"][0], False)
    # 두 번째 앉는 자세(아리아 옆으로 앉기, 11-29): 그 반복의 모든 장 → 그 자세 일어나기 첫 장
    if seqs.get("rise2") and seqs.get("sit_loop2"):
        for name in dict.fromkeys(seqs["sit_loop2"]):
            compare("sit_loop2(아무 장)→rise2", name, seqs["rise2"][0], False)

    if source is not None or (folder in ("Starline", "다래", "레나", "아리아", "이안", "시엘") and (not outfit or video_outfit)):
        pairs = source_map(folder, outfit if video_outfit else "")
        recolored = recolored_sources(folder, outfit if video_outfit else "")
        for name, src in sorted(pairs.items()):
            got = get(name)
            original = recolored.get(name) if name in recolored else read(src)
            if got is None or original is None:
                continue
            value, (x, y) = block_diff(got[0], original)
            if value > BLOCK_LIMIT:
                problems.append(f"원본과 다름: {name} ↔ {src.relative_to(ROOT).as_posix()} 칸({x},{y}) 차 {value:.1f}")
                flagged.append((name, name))
        # 입 합성 장(talk_m1·m2 — 몸 장에 다른 장 입만 붙임, QA 11-28): 입 상자 밖은 몸 장과 같아야 함(번짐·얼룩 없음)
        comp = composite_boxes(folder, outfit if video_outfit else "")
        for name, (bx, by, bw, bh) in comp.items():
            body = get(name.rsplit("_", 2)[0] + "_base_0")   # 같은 벌의 몸(아리아 talk_a_·talk_b_)
            got = get(name)
            if got is None or body is None or got[0].shape != body[0].shape:
                continue
            outside = got[0].copy()
            outside[by:by + bh, bx:bx + bw] = body[0][by:by + bh, bx:bx + bw]
            value, (x, y) = block_diff(outside, body[0])
            if value > BLOCK_LIMIT:
                problems.append(f"입 합성 번짐: {name} 입 상자 밖 칸({x},{y}) 차 {value:.1f}")
                flagged.append((name, "talk_base_0"))
    if base:
        for name in sorted(shapes):
            got = get(name)
            old = read_rev(base, got[1]) if got else None
            if got is None or old is None:
                continue
            value, (x, y) = block_diff(got[0], old)
            if value > BLOCK_LIMIT:
                problems.append(f"{base}와 다름: {name} 칸({x},{y}) 차 {value:.1f}")
                flagged.append((name, name))

    if sheet is not None and flagged:
        tiles = []
        for a, b in flagged[:24]:
            row = []
            for n in (a, b):
                g = get(n)
                img = g[0] if g else np.zeros((10, 10, 4), np.uint8)
                al = img[..., 3:4] / 255.0
                flat = (img[..., :3] * al + 255 * (1 - al)).astype(np.uint8)
                canvas = np.full((320, 240, 3), 255, np.uint8)
                fh, fw = flat.shape[:2]
                s = min(1.0, 300 / fh, 230 / fw)
                flat = cv2.resize(flat, (max(1, int(fw * s)), max(1, int(fh * s))))
                fh, fw = flat.shape[:2]
                canvas[315 - fh:315, (240 - fw) // 2:(240 - fw) // 2 + fw] = flat
                cv2.putText(canvas, n, (2, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 200), 1)
                row.append(canvas)
            tiles.append(np.hstack(row))
        cv2.imencode(".png", np.vstack(tiles))[1].tofile(str(sheet))
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="펫 그림 튐·원본 차이 검사")
    parser.add_argument("folder")
    parser.add_argument("--outfit", default="")
    parser.add_argument("--source", type=Path, default=None)
    parser.add_argument("--base", default=None)
    parser.add_argument("--sheet", type=Path, default=None)
    parser.add_argument("--stage", type=int, default=0, help="호감도 구간(베르타 300 = 부화 뒤 알 없는 판 세트)")
    args = parser.parse_args()
    problems = check(args.folder, args.outfit, args.source, args.base, args.sheet, args.stage)
    label = args.folder + (f"/{args.outfit}" if args.outfit else "") + (f" ♥{args.stage}" if args.stage else "")
    if not problems:
        print(f"{label}: 통과")
        return 0
    print(f"{label}: 문제 {len(problems)}건")
    for line in problems:
        print(" -", line)
    return 1


if __name__ == "__main__":
    sys.exit(main())
