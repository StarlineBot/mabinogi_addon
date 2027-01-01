"""Locate original paired page controls and verify the complete mirror grid."""

import cv2
import numpy as np

from .autofind_anchors import assets, candidates, native_band_candidates


def _grid_score(frame, box):
    crop = compose(frame, box)
    edges = cv2.Canny(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), 50, 120)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8)) > 0
    scores = []
    for bx in (0, 620):
        for ry in (0, 49):
            for gx in (0, 188, 376):
                for cell in range(4):
                    tile = edges[ry:ry + 40, bx + gx + cell * 44:bx + gx + cell * 44 + 40]
                    scores.append(float(np.mean(np.concatenate((tile[1, :], tile[-2, :], tile[:, 1], tile[:, -2])))))
    return scores


# 화살표(앵커) 왼쪽 끝 → 원본 격자 왼쪽 끝 거리(기준 배율). 화살표는 두 블록 오른쪽(창 모드 등) 또는
# 두 블록 사이(0.30.4 4K 화면: 첫 블록 바로 뒤, 둘째 블록은 620에서 그대로)에 놓인다.
_GRID_OFFSETS = (1182, 1182 - 620)


def _uhd_assets():
    """4K 화살표 앵커 변형(scripts/build_skillbar_uhd_anchor.py). 없으면 빈 dict."""
    from pathlib import Path

    import cv2

    from .. import image_io
    root = Path(__file__).parent / "templates/autofind"
    anchor = image_io.imread(root / "skillbar_anchor_uhd.png", cv2.IMREAD_COLOR)
    mask = image_io.imread(root / "skillbar_mask_uhd.png", cv2.IMREAD_GRAYSCALE)
    return {"anchor": anchor, "mask": mask} if anchor is not None and mask is not None else {}


# 단축바(원본 격자)는 해상도와 무관하게 1168×89(배율 1.0)이고 화면 위쪽에 있다 — 위쪽 띠를 원본 그대로 먼저 본다.
BAND_HEIGHT = 400
# 격자 왼쪽이 화면 밖으로 몇 px 나가는 것(4K에서 화살표가 두 블록 사이일 때 -7 등)은 0으로 맞춘다.
CLIP_TOLERANCE = 12


def _uhd_variant(templates):
    if any(key.endswith("_uhd") for key in templates):
        return {key.removesuffix("_uhd"): image for key, image in templates.items() if key.endswith("_uhd")}
    return _uhd_assets()


def _merge(matches, found):
    return matches + [item for item in found if not any(
        abs(item["anchor"][0] - other["anchor"][0]) < item["anchor"][2] / 2
        and abs(item["anchor"][1] - other["anchor"][1]) < item["anchor"][3] / 2 for other in matches)]


NUDGE = 6  # 격자 위치 미세 조정 범위(px, 배율 1.0)


# 12묶음(블록 2 × 줄 2 × 묶음 3)의 원본 기준 위치 (x, y) — _grid_score와 같은 순서
_GROUPS = [(bx + gx, ry) for bx in (0, 620) for ry in (0, 49) for gx in (0, 188, 376)]


def _grid_ok(scores, strict: bool = False, frame=None, box=None) -> bool:
    """칸 테두리가 격자로 보이는지. 12묶음 중 최대 2묶음은 툴팁·전투 효과에 가려도 된다
    (2026-10-09 유튜브 알림·보스전 효과가 둘째 블록 일부를 가린 장). 나머지는 모두 0.6 이상, 전체 평균 0.85 이상.
    가린 묶음은 내용(무늬)이 있어야 한다 — 단색으로 비어 있으면 칸이 없는 격자로 보고 거부한다."""
    means = np.mean(np.reshape(scores, (12, 4)), axis=1)
    mean = float(np.mean(scores))
    if means.min() >= 0.60 and mean >= 0.80:
        return True  # 예전 기준(가림 없음)
    if strict or frame is None or box is None:
        return False
    if not (np.sort(means)[2] >= 0.60 and mean >= 0.85):
        return False
    x, y, w, h = box
    sx, sy = w / 1168, h / 89
    for index in np.flatnonzero(means < 0.60):
        gx, gy = _GROUPS[index]
        part = frame[y + round(gy * sy):y + round((gy + 40) * sy), x + round(gx * sx):x + round((gx + 172) * sx)]
        if part.size == 0 or float(np.std(cv2.cvtColor(part, cv2.COLOR_BGR2GRAY))) < 8.0:
            return False
    return True


def _nudge(frame, box):
    """box 주변 ±NUDGE px에서 격자 점수가 가장 높은 위치."""
    x0, y0, w, h = box
    best = (-1.0, box, None)
    for dy in range(-NUDGE, NUDGE + 1):
        for dx in range(-NUDGE, NUDGE + 1):
            x, y = x0 + dx, y0 + dy
            if x < 0 or y < 0 or x + w > frame.shape[1] or y + h > frame.shape[0]:
                continue
            scores = _grid_score(frame, (x, y, w, h))
            mean = float(np.mean(scores))
            if mean > best[0]:
                best = (mean, (x, y, w, h), scores)
    if best[2] is None:
        return box, _grid_score(frame, box)
    return best[1], best[2]


# 48칸 왼쪽 위(원본 기준) — _grid_score와 같은 순서
_CELLS = [(bx + gx + cell * 44, ry) for bx in (0, 620) for ry in (0, 49) for gx in (0, 188, 376) for cell in range(4)]


def _darkest_gaps(gray, x0: int, y0: int) -> tuple[int, int, float] | None:
    """회색 조각 안에서 (x0, y0) ±NUDGE 가운데 48칸 바깥 1px 틈의 밝기 합이 가장 낮은 단축바 왼쪽 위(기본 배율)와,
    그 밝기가 둘레 자리들 가운데값의 몇 배인지(작을수록 틈이 뚜렷함). 들어갈 자리가 없으면 None."""
    rows, cols = gray.shape[0] - 89, gray.shape[1] - 1168
    ys = [y for y in range(y0 - NUDGE, y0 + NUDGE + 1) if 0 <= y <= rows]
    xs = [x for x in range(x0 - NUDGE, x0 + NUDGE + 1) if 0 <= x <= cols]
    if not ys or not xs:
        return None
    # 화면 끝에 붙은 단축바(x 0 등)는 바깥 틈 줄이 화면 밖 — 가장자리를 1줄 복제해 둔다(상자는 화면 안만)
    gray = np.pad(gray.astype(np.float64), 1, mode="edge")
    # 가로 40px 평균(hline[y, x] = gray[y, x:x+40]), 세로 40px 평균(vline[y, x] = gray[y:y+40, x])
    cx = np.pad(np.cumsum(gray, axis=1), ((0, 0), (1, 0)))
    hline = (cx[:, 40:] - cx[:, :-40]) / 40
    cy = np.pad(np.cumsum(gray, axis=0), ((1, 0), (0, 0)))
    vline = (cy[40:, :] - cy[:-40, :]) / 40
    nh, nw, total = len(ys), len(xs), 0.0
    for gx, gy in _CELLS:
        py, px = ys[0] + 1 + gy, xs[0] + 1 + gx
        total = total + (hline[py - 1:py - 1 + nh, px:px + nw] + hline[py + 40:py + 40 + nh, px:px + nw]
                         + vline[py:py + nh, px - 1:px - 1 + nw]
                         + np.minimum(vline[py:py + nh, px + 40:px + 40 + nw], vline[py:py + nh, px + 39:px + 39 + nw]))
    row, col = np.unravel_index(int(np.argmin(np.round(total, 6))), total.shape)
    return xs[col], ys[row], float(total[row, col] / max(1.0, np.median(total)))


SETTLE_FRAMES = 5       # 다시 맞추기: 겹쳐 볼 장 수(전투 이펙트는 장마다 달라 가운데값에서 사라진다)
SETTLE_PAD = NUDGE + 2  # 다시 맞추기에 필요한 둘레
SETTLE_SEEN = 0.80      # 겹친 그림의 칸 테두리 점수가 이만큼이어야 단축바가 있는 것으로 본다(보임 최저 0.84, 없는 줄 최고 0.79)
SETTLE_DARK = 0.88      # 칸 사이 틈이 둘레보다 이만큼은 어두워야 한다(보임 최고 0.83 — 선이 빽빽한 화면을 단축바로 보지 않게)


def settle(frames, x0: int, y0: int) -> tuple[int, int] | None:
    """같은 둘레를 몇 장 찍은 것 → 단축바 왼쪽 위(조각 기준). 단축바가 안 보이면 None.
    한 장으로 찾을 때는 이펙트에 덮인 묶음 하나 때문에 맞는 자리를 버리고 1~2px 어긋난 자리를 쓰는 일이 있었다
    (사용자 01-01 '아래와 오른쪽이 한 픽셀씩 밀려서 빈 공간'). 여러 장의 가운데값으로는 묶음마다의 조건 없이 고른다."""
    gray = np.sort(np.stack([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames]), axis=0)[len(frames) // 2]
    found = _darkest_gaps(gray, x0, y0)
    if found is None or found[2] > SETTLE_DARK:
        return None
    at = found[:2]
    if float(np.mean(_grid_score(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR), (*at, 1168, 89)))) < SETTLE_SEEN:
        return None
    return at


def _refine(frame, box, scores):
    """받아들인 자리를 ±NUDGE 안에서 '칸 바깥 1px 틈이 가장 어두운 자리'로 맞춘다(사용자 11-29 '단축바가 왼쪽으로 밀림').
    화살표 기준 자리가 몇 px 어긋나도 격자 점수(팽창한 가장자리)는 엄격 기준을 넘어 그대로 쓰였다 — 이 사용자 4K 화면에서
    (5,15) 평균 0.86, 진짜 (2,12) 0.89. 칸 테두리 바로 바깥은 어두운 1px 틈(위·아래·왼쪽, 오른쪽은 4K에서 칸 폭 39라 +39·+40 중 어두운 쪽)이라
    그 밝기 합이 가장 낮은 곳이 실제 칸 자리다(tests/data 단축바 133장 모두 일치). 기본 배율(1168×89)만.
    들어온 자리는 이미 격자 기준을 넘었으므로 옮긴 자리를 그 기준으로 되돌리지 않는다 — 화면이 어둡거나 이펙트에 덮이면 맞는 자리가
    기준에 못 미쳐 어긋난 자리를 쓰던 것(사용자 01-01 '한 픽셀씩 밀려서 빈 공간')."""
    x0, y0, w, h = (int(v) for v in box)
    if (w, h) != (1168, 89):
        return tuple(box), scores
    pad = NUDGE + 1
    ax, ay = max(0, x0 - pad), max(0, y0 - pad)
    bx, by = min(frame.shape[1], x0 + w + pad), min(frame.shape[0], y0 + h + pad)
    found = _darkest_gaps(cv2.cvtColor(frame[ay:by, ax:bx], cv2.COLOR_BGR2GRAY), x0 - ax, y0 - ay)
    at = (x0, y0) if found is None else (found[0] + ax, found[1] + ay)
    if at == (x0, y0):
        return tuple(box), scores
    moved = (at[0], at[1], w, h)
    return moved, _grid_score(frame, moved)


def _verify(frame, matches):
    """후보 화살표마다 격자 위치(두 블록 오른쪽/사이)를 확인. 반환: [(평균 점수, box)]."""
    valid = []
    for item in matches:
        x, y, _w, _h = item["anchor"]
        scale = item["scale"]
        for offset in _GRID_OFFSETS:
            box = [x - round(offset * scale), y - round(12 * scale), round(1168 * scale), round(89 * scale)]
            tol = round(CLIP_TOLERANCE * scale)
            if -tol <= box[0] < 0:
                box[0] = 0
            if -tol <= box[1] < 0:
                box[1] = 0
            if (box[0] < 0 or box[1] < 0 or box[0] + box[2] > frame.shape[1]
                    or box[1] + box[3] > frame.shape[0]):
                item.setdefault("rejection", "source_grid_clipped")
                continue
            box = tuple(box)
            scores = _grid_score(frame, box)
            if not _grid_ok(scores, strict=True):
                # 1) 화면마다 격자가 화살표 기준에서 몇 px 어긋나는 경우(4K 123333·dorcha +4,+2) — 주변에서 엄격 기준으로.
                # 2) 그래도 아니면 원래 자리에서만 가림 허용(툴팁·효과). 옮긴 자리는 가림 허용으로 받지 않는다
                #    (어긋난 자리·빈 칸을 '가려졌다'로 받아들이지 않게).
                nudged, nudged_scores = _nudge(frame, box)
                if _grid_ok(nudged_scores, strict=True):
                    box, scores = nudged, nudged_scores
            if not _grid_ok(scores, frame=frame, box=box):
                item.update(result=list(box), cell_border_scores=scores, rejection="unsupported_grid")
                continue
            box, scores = _refine(frame, box, scores)
            item.update(result=list(box), cell_border_scores=scores, rejection=None)
            valid.append((float(np.mean(scores)), box))
            break
    unique = []
    for score, box in sorted(valid, key=lambda v: -v[0]):
        if not any(abs(box[0] - b[0]) < 20 and abs(box[1] - b[1]) < 20 for _, b in unique):
            unique.append((score, box))
    return unique


# ---- 작은 인터페이스(게임 인터페이스 크기를 줄인 화면, 테스터 11-26 image (34)) ----------------------------------
# 아이콘·간격은 배율 s(≈0.77)로 줄지만 ◀n▶ 화살표는 원래 픽셀 그대로이고 두 줄 사이만 좁아진다(기본 49 → 37).
# 둘째 단축바는 다른 UI(보라 원)에 밀려 기본 자리(620·s)가 아닐 수 있다 → 상자 폭에 실제 거리를 담는다:
# 상자 = (x, y, (gap + 548)·s, 89·s), 배율 s = 높이/89, 둘째 단축바 시작 = gap·s(기본 gap 620 → 폭 1168·s).
BLOCK_W = 548          # 한 단축바(4칸 × 3묶음) 폭(배율 1.0)
STD_GAP = 620          # 기본 배치의 둘째 단축바 시작
SMALL_CUTS = range(4, 21)   # 화살표 두 줄 사이를 줄인 양(px) — 작은 인터페이스 후보


def layout(box) -> tuple[float, float]:
    """단축바 상자 → (배율 s, 둘째 단축바 시작 gap — 배율 1.0 단위). 기본 배치는 (w/1168, 620)."""
    x, y, w, h = box
    s = h / 89.0
    gap = w / s - BLOCK_W if s > 0 else STD_GAP
    tol = 2 + 1168 * 0.6 / max(h, 1)  # 높이 반올림(±0.5px)이 폭 환산에 주는 오차(배율 0.75 → ±12)
    return s, (STD_GAP if abs(gap - STD_GAP) <= tol else gap)


def split_layout(box) -> bool:
    """둘째 단축바가 기본 자리(620·s)보다 오른쪽에 떨어진 상자(작은 인터페이스)인가."""
    if box is None or len(box) != 4 or box[3] <= 0:
        return False
    return layout(box)[1] > STD_GAP


def source_box_of(anchor) -> tuple[int, int, int, int] | None:
    """저장된 단축바 자리 {x, y[, w, h]} → 원본 상자(논리 좌표). w·h는 작은 인터페이스일 때만 저장된다."""
    if not isinstance(anchor, dict) or not all(isinstance(anchor.get(k), (int, float)) for k in ("x", "y")):
        return None
    w, h = anchor.get("w"), anchor.get("h")
    if isinstance(w, (int, float)) and isinstance(h, (int, float)) and h > 0 and (
            split_layout((0, 0, w, h)) or layout((0, 0, w, h))[1] == STD_GAP):
        return int(anchor["x"]), int(anchor["y"]), int(w), int(h)
    return int(anchor["x"]), int(anchor["y"]), 1168, 89


def anchor_of(box, drawn: float = 1.0) -> dict:
    """원본 상자 → 저장할 단축바 자리. 기본 배치는 예전처럼 {x, y}만(크기는 1168×89 고정).
    drawn = 화면에 그려진 배율(물리 높이/89) — 인터페이스를 키우거나 줄인 화면은 폭·높이까지 둔다(12-28, 없으면 왼쪽 위만 잘려 보임)."""
    x, y, w, h = (int(v) for v in box)
    resized = abs(drawn - 1.0) > 0.03 and layout(box)[1] == STD_GAP
    return {"x": x, "y": y, "w": w, "h": h} if resized or split_layout(box) else {"x": x, "y": y}


def compose(frame, box):
    """상자 안 단축바를 기본 배치 원본(1168×89)으로 — 둘째 단축바가 떨어져 있으면 두 블록을 잘라 붙인다."""
    x, y, w, h = (int(round(v)) for v in box)
    s, gap = layout(box)
    if gap == STD_GAP:
        return cv2.resize(frame[y:y + h, x:x + w], (1168, 89), interpolation=cv2.INTER_AREA)
    out = np.zeros((89, 1168, 3), np.uint8)
    for src_x, dst_x in ((0, 0), (gap, STD_GAP)):
        x0 = x + int(round(src_x * s))
        part = frame[y:y + h, x0:x0 + int(round(BLOCK_W * s))]
        if part.size:
            out[:, dst_x:dst_x + BLOCK_W] = cv2.resize(part, (BLOCK_W, 89), interpolation=cv2.INTER_AREA)
    return out


def _cell_map(edges_cum_rows, edges_cum_cols, n):
    """모든 (y, x)에서 n×n 칸 테두리 점수(_grid_score와 같은 규칙: 위·아래·왼·오른 안쪽 1줄 평균)."""
    rows, cols = edges_cum_rows, edges_cum_cols
    h, w = rows.shape[0], rows.shape[1] - 1
    if h < n or w < n:
        return None
    hh, ww = h - n + 1, w - n + 1

    def hline(dy):  # y+dy 줄, x..x+n
        r = rows[dy:dy + hh]
        return r[:, n:n + ww] - r[:, 0:ww]

    def vline(dx):  # x+dx 열, y..y+n
        c = cols[:, dx:dx + ww]
        return c[n:n + hh] - c[0:hh]
    return (hline(1) + hline(n - 2) + vline(1) + vline(n - 2)) / (4.0 * n)


_SMALL_CELLS = [(ry, gx + c * 44) for ry in (0, 49) for gx in (0, 188, 376) for c in range(4)]


def _block_maps(edges, s):
    """배율 s 한 단축바(24칸) — 모든 (y, x) 시작점의 칸 평균 점수 지도와 묶음(6) 최소 점수 지도."""
    e = edges.astype(np.float32)
    rows = np.pad(np.cumsum(e, axis=1), ((0, 0), (1, 0)))
    cols = np.pad(np.cumsum(e, axis=0), ((1, 0), (0, 0)))
    cells = _cell_map(rows, cols, max(3, int(round(40 * s))))
    if cells is None:
        return None, None
    offs = [(int(round(ry * s)), int(round(cx * s))) for ry, cx in _SMALL_CELLS]
    hh = cells.shape[0] - max(o[0] for o in offs)
    ww = cells.shape[1] - max(o[1] for o in offs)
    if hh <= 0 or ww <= 0:
        return None, None
    groups = []
    for g in range(6):
        acc = np.zeros((hh, ww), np.float32)
        for dy, dx in offs[g * 4:g * 4 + 4]:
            acc += cells[dy:dy + hh, dx:dx + ww]
        groups.append(acc / 4)
    groups = np.stack(groups)
    return groups.mean(axis=0), groups.min(axis=0)


def _small_ui(frame, templates, trace):
    """작은 인터페이스: 줄 사이를 줄인 화살표를 위쪽 띠 원본에서 찾고, 그 옆 단축바 격자(배율 s)와 떨어진 둘째 단축바를 찾는다."""
    anchor, mask = templates.get("anchor"), templates.get("mask")
    if anchor is None or mask is None or frame is None or getattr(frame, "ndim", 0) != 3:
        return None
    band = frame[:min(frame.shape[0], BAND_HEIGHT)]
    if band.shape[0] < anchor.shape[0] or band.shape[1] < anchor.shape[1]:
        return None
    # 위 화살표(◀n▶ 한 줄)만 먼저 찾고, 봉우리마다 줄 사이를 줄인 전체 화살표로 확인한다(전체 띠를 17번 비교하면 2초 넘게 걸림).
    top = np.nan_to_num(cv2.matchTemplate(band, anchor[:20], cv2.TM_CCORR_NORMED, mask=mask[:20]),
                        nan=0, posinf=0, neginf=0)
    hits = []
    for _ in range(6):
        _, score, _, (px, py) = cv2.minMaxLoc(top)
        if score < 0.97:
            break
        top[max(0, py - 10):py + 11, max(0, px - 20):px + 21] = 0
        crop = band[max(0, py - 2):py + anchor.shape[0] + 2, max(0, px - 2):px + anchor.shape[1] + 2]
        for cut in SMALL_CUTS:
            a = np.vstack([anchor[:20], anchor[20 + cut:]])
            m = np.vstack([mask[:20], mask[20 + cut:]])
            if crop.shape[0] < a.shape[0] or crop.shape[1] < a.shape[1]:
                continue
            r = np.nan_to_num(cv2.matchTemplate(crop, a, cv2.TM_CCORR_NORMED, mask=m), nan=0, posinf=0, neginf=0)
            _, sc, _, (cx, cy) = cv2.minMaxLoc(r)
            if sc >= 0.985:
                hits.append((float(sc), cut, max(0, px - 2) + cx, max(0, py - 2) + cy))
    trace["small_ui_anchors"] = [list(h) for h in hits]
    for _score, cut, ax, ay in sorted(hits, reverse=True)[:3]:
        top_y = max(0, ay - 40)
        strip = frame[top_y:min(frame.shape[0], ay + 120)]
        edges = cv2.dilate(cv2.Canny(cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY), 50, 120), np.ones((3, 3), np.uint8)) > 0
        s0 = (49 - cut) / 49.0
        best = None
        for s in np.arange(s0 - 0.03, s0 + 0.031, 0.005):
            mean, low = _block_maps(edges, s)
            if mean is None:
                continue
            # 첫 단축바: 화살표 왼쪽에 붙어 있다(블록 끝 ≈ 화살표 왼쪽)
            x_lo, x_hi = int(round(ax - BLOCK_W * s)) - 14, int(round(ax - BLOCK_W * s)) + 15
            y_lo, y_hi = ay - top_y - 14, ay - top_y + 3
            x_lo, y_lo = max(0, x_lo), max(0, y_lo)
            win = mean[y_lo:y_hi, x_lo:x_hi]
            if win.size == 0:
                continue
            iy, ix = np.unravel_index(int(np.argmax(win)), win.shape)
            if best is None or win[iy, ix] > best[0]:
                best = (float(win[iy, ix]), x_lo + ix, y_lo + iy, float(s), mean, low)
        if best is None:
            continue
        score1, x1, y1, s, mean, low = best
        if not (low[y1, x1] >= 0.60 and score1 >= 0.80):
            continue
        # 둘째 단축바: 같은 줄 오른쪽 어딘가
        start = int(x1 + BLOCK_W * s + 20 * s)
        row_mean, row_low = mean[y1, start:], low[y1, start:]
        if row_mean.size == 0:
            trace["small_ui_rejection"] = "second_block_not_found"
            continue
        i2 = int(np.argmax(row_mean))
        if not (row_low[i2] >= 0.60 and row_mean[i2] >= 0.80):
            trace["small_ui_rejection"] = "second_block_not_found"
            continue
        gap = (start + i2 - x1) / s
        box = (int(x1), int(y1 + top_y), int(round((gap + BLOCK_W) * s)), int(round(89 * s)))
        trace.update(small_ui={"scale": round(s, 3), "gap": round(float(gap), 1), "first": round(score1, 3),
                               "second": round(float(row_mean[i2]), 3)})
        return box
    return None


OTHER_SIZES = (1.1, 1.2, 1.15, 1.3, 1.05, 1.4, 1.35, 1.45, 1.75)  # 전체 탐색 배율(0.75·1·1.25·1.5·2)에 없는 인터페이스 크기


def _half_band_candidates(band, half, templates, accept=0.97, peaks=5):
    """절반 크기로 먼저 훑고 봉우리 둘레만 원본으로 확인(배율마다 띠 전체를 원본으로 보면 모두 1.4초)."""
    anchor, mask = templates["anchor"], templates["mask"]
    h, w = anchor.shape[:2]
    if band.shape[0] < h or band.shape[1] < w:
        return []
    size = (round(w / 2), round(h / 2))
    scores = np.nan_to_num(cv2.matchTemplate(half, cv2.resize(anchor, size, interpolation=cv2.INTER_AREA), cv2.TM_CCORR_NORMED,
                                             mask=cv2.resize(mask, size, interpolation=cv2.INTER_NEAREST)),
                           nan=0, posinf=0, neginf=0)
    found = []
    for _ in range(peaks):
        _, score, _, (px, py) = cv2.minMaxLoc(scores)
        if score < 0.88:
            break
        left, top = max(0, px * 2 - 3), max(0, py * 2 - 3)
        crop = band[top:py * 2 + h + 4, left:px * 2 + w + 4]
        if crop.shape[0] >= h and crop.shape[1] >= w:
            fine = np.nan_to_num(cv2.matchTemplate(crop, anchor, cv2.TM_CCORR_NORMED, mask=mask), nan=0, posinf=0, neginf=0)
            _, score, _, (x, y) = cv2.minMaxLoc(fine)
            if score >= accept:
                found.append({"anchor": [left + x, top + y, w, h], "scale": 1.0, "score": float(score)})
        scores[max(0, py - size[1] // 2):py + size[1] // 2 + 1, max(0, px - size[0] // 2):px + size[0] // 2 + 1] = 0
    return found


def _other_sizes(frame, templates, uhd):
    """앞 단계가 모두 못 찾았을 때만: 위쪽 띠를 그 배율로 줄여 100%와 같은 방법으로 찾는다. 상자는 화면에 그려진 크기."""
    for scale in OTHER_SIZES:
        strip = frame[:min(frame.shape[0], round((BAND_HEIGHT + 100) * scale))]
        small = cv2.resize(strip, None, fx=1 / scale, fy=1 / scale, interpolation=cv2.INTER_CUBIC)
        half = cv2.resize(small[:BAND_HEIGHT], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        for kind in filter(None, (templates, uhd)):
            valid = _verify(small, _half_band_candidates(small, half, kind))
            if len(valid) == 1:
                x, y, w, h = (round(v * scale) for v in valid[0][1])
                return min(x, frame.shape[1] - w), min(y, frame.shape[0] - h), w, h
    return None


def locate_skillbar(frame, templates=None, diagnostics=None):
    trace = diagnostics if diagnostics is not None else {}
    templates = assets("skillbar") if templates is None else templates
    uhd = _uhd_variant(templates)
    # 1단계: 위쪽 띠·원본 해상도·배율 1.0(빠르고 축소 손실 없음)
    if frame is not None and getattr(frame, "ndim", 0) == 3:
        band = native_band_candidates(frame, templates, trace, BAND_HEIGHT)
        if uhd:
            uhd_trace = {}
            band = _merge(band, native_band_candidates(frame, uhd, uhd_trace, BAND_HEIGHT))
            trace["band_uhd_candidates"] = uhd_trace.get("band_candidates", [])
        trace.setdefault("candidates", []).extend(trace.get("band_candidates", []))
        if uhd:
            trace["uhd_candidates"] = list(trace.get("band_uhd_candidates", []))
        valid = _verify(frame, band)
        if len(valid) == 1:
            trace.update(stage="native_band", result=list(valid[0][1]))
            return valid[0][1]
        trace["band_valid"] = [list(b) for _, b in valid]
    # 1.5단계: 작은 인터페이스(화살표는 원래 크기, 아이콘만 작음 — 둘째 단축바가 떨어져 있을 수 있음)
    small = _small_ui(frame, templates, trace)
    if small is not None:
        trace.update(stage="small_ui", result=list(small))
        return small
    # 2단계: 기존 전체 탐색(축소 → 원본 정밀). 배율마다 봉우리 10개까지 확인한다.
    matches = candidates(frame, templates, trace, peaks=10)
    if trace.get("rejection") in ("invalid_frame", "invalid_mask"):
        return None
    # 4K에서는 화살표가 회색·검은 테두리 거의 없이 그려져 기본 앵커와 0.91~0.93 — 변형으로 한 번 더 찾는다
    if uhd:
        uhd_trace = {}
        found = candidates(frame, uhd, uhd_trace, peaks=10)
        trace["uhd_candidates"] = uhd_trace.get("candidates", [])
        matches = _merge(matches, found)
    valid = _verify(frame, matches)
    if not valid:
        large = _other_sizes(frame, templates, uhd)
        if large is not None:
            trace.update(stage="other_size", result=list(large), rejection=None)
            return large
    if len(valid) != 1:
        trace["rejection"] = "ambiguous_candidates" if len(valid) > 1 else "original_grid_not_found"
        return None
    trace.update(stage="full_search", result=list(valid[0][1]))
    return valid[0][1]
