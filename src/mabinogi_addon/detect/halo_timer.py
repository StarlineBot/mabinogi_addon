"""Conservative timer glyph matching; raw observations never use the clock prediction."""

from functools import lru_cache

import cv2
import numpy as np

from .. import paths


def ink(frame, white=235, gray=15):
    low = frame.min(axis=2)
    spread = frame.max(axis=2).astype(np.int16)-low
    return ((low > white) & (spread < gray)).astype(np.uint8)


def normalize(mask):
    _,labels,stats,_=cv2.connectedComponentsWithStats(mask)
    height,width=mask.shape
    eligible=[(i,s) for i,s in enumerate(stats[1:],1)
              if 0<s[1] and s[1]+s[3]<height and .65*height<=s[3]<=height
              and .15*height<=s[2]<=.9*height]
    if len(eligible)!=1:
        return None
    i,(x,y,w,h,_)=eligible[0]
    glyph=(labels[y:y+h,x:x+w]==i).astype(np.uint8)
    scale=min(20/w,26/h)
    w,h=max(1,round(w*scale)),max(1,round(h*scale))
    result=np.zeros((29,22),np.uint8)
    left,top=(22-w)//2,(29-h)//2
    result[top:top+h,left:left+w]=cv2.resize(glyph,(w,h),interpolation=cv2.INTER_NEAREST)
    return result


MAX_DOTS = 1024  # 흰 점 상한(이보다 많으면 글자가 아닌 흰 화면) — 쌍 비교 배열 1024² 이하
MAX_COLON_PAIRS = 32  # 콜론 쌍 후보 상한(예전 '흰 점 64개' 대신)
COLON = 16  # 인터페이스 100%에서 콜론 두 점 사이(px, 해상도와 무관)
# 인터페이스를 키운 화면(12-28): 글자를 늘려 그려 가장자리가 흐리고 콜론 간격이 정수로 반올림돼 칸이 1px쯤 어긋난다.
# 100%로 못 읽고 콜론이 100%보다 클 때만, 흰색 기준·간격을 조금씩 바꿔 얻은 글자들의 닮은 정도를 평균 내 읽는다.
LARGE_COLON = (17, 33)  # 약 107%~200%
LARGE_INK = ((235, 15), (215, 25), (200, 30), (185, 40))
LARGE_NUDGE = (0.0, -0.5, 0.5)
LARGE_ACCEPT, LARGE_MARGIN = .6, .08  # 74장 × 배율 9 × 보간 4: 맞은 글자의 최저 0.59·여유 0.11, 틀린 것 0


def _cell_at(mask, cx, y, scale):
    """콜론 가운데 x·윗점 y에서 네 글자 (글자들, 자리). 하나라도 글자가 아니면 None."""
    # 글자 위아래로 1px 여유: 4K(214648 '14:46')는 글자 윗변이 창 윗변(점 위 3칸)과 딱 겹쳐 normalize가 버렸다
    top = round(y-3*scale)-1
    height = round(29*scale)+2
    glyphs = []
    for left,right in ((-46,-28),(-26,-4),(6,28),(28,50)):
        a,b = round(cx+left*scale),round(cx+right*scale)
        if a < 0 or b > mask.shape[1] or top < 0 or top+height > mask.shape[0]:
            return None
        glyph=normalize(mask[top:top+height,a:b])
        if glyph is None:
            return None
        glyphs.append(glyph)
    return glyphs,(round(cx-46*scale),top,round(96*scale),height)


def cells(frame, white=235, gray=15, nudges=(0.0,), colon=None):
    """전투 시간으로 보이는 네 글자 묶음과 자리. colon = 받아들일 콜론 간격 (최소, 최대) — 없으면 모두."""
    if (not isinstance(frame,np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3
            or frame.shape[2] != 3 or not frame.size or frame.size > 3*1024*1024):
        return []
    mask = ink(frame, white, gray)
    _,_,stats,_ = cv2.connectedComponentsWithStats(mask)
    dots = [tuple(map(int,s)) for s in stats[1:] if 2 <= s[2] <= 14 and 2 <= s[3] <= 14
            and .6 <= s[2]/s[3] <= 1.5 and s[4] >= .55*s[2]*s[3]]
    # 0.31.2: 흰 점 개수가 아니라 '콜론 쌍' 개수로 포기한다 — 회한 날개 효과처럼 흰 점이 많아도(image04 74개)
    # 위아래로 같은 크기·간격인 쌍은 몇 개뿐이다. 쌍 찾기는 배열 비교로(점이 많아도 Python 이중 반복 없음).
    if not dots or len(dots) > MAX_DOTS:
        return []
    d = np.array([dot[:4] for dot in dots], np.int32)
    x0, y0, w0, h0 = (d[:, i:i + 1] for i in range(4))
    distance_all = d[None, :, 1] - y0
    pairs = np.argwhere((np.abs(x0 - d[None, :, 0]) <= 1) & (np.abs(w0 - d[None, :, 2]) <= 1)
                        & (np.abs(h0 - d[None, :, 3]) <= 1)
                        & (distance_all >= 2.5 * h0) & (distance_all <= 4 * h0))
    if len(pairs) > MAX_COLON_PAIRS:
        return []
    candidates = []
    for i, j in pairs:
        x,y,w,h = map(int, d[i])
        distance = int(d[j, 1]) - y
        if colon is not None and not colon[0] <= distance <= colon[1]:
            continue
        for nudge in nudges:
            found = _cell_at(mask, x+w/2, y, (distance+nudge)/COLON)
            if found is not None:
                candidates.append(found)
        if len(candidates)>32:
            return []
    return candidates


@lru_cache(maxsize=1)
def references():
    path = paths.detect_templates_dir()/'halo_timer/refs.npz'
    with np.load(path,allow_pickle=False) as archive:
        return archive['images'].copy(),archive['labels'].copy(),archive['slots'].copy()


def read_seconds(frame, *, templates=None, max_seconds=900):
    """Return a raw 0..900 second observation, or None on ambiguity/missing glyphs."""
    found = []
    try:
        images,labels,slots = references() if templates is None else templates
        for glyphs,box in cells(frame):
            digits = []
            for slot,glyph in enumerate(glyphs):
                refs = images
                names = labels
                if not len(refs):
                    break
                intersection = (refs & glyph).sum(axis=(1,2))
                union = (refs | glyph).sum(axis=(1,2))
                scores = intersection/np.maximum(union,1)
                ranked = sorted(((float(scores[names==digit].max()),int(digit)) for digit in np.unique(names)),reverse=True)
                best,digit = ranked[0]
                if best < .55 or len(ranked)>1 and best-ranked[1][0] < .08:
                    break
                digits.append(digit)
            if len(digits)==4:
                minutes,seconds = digits[0]*10+digits[1],digits[2]*10+digits[3]
                total=minutes*60+seconds
                if seconds<60 and total<=max_seconds:
                    found.append((total,box))
    except (OSError,ValueError,KeyError,cv2.error):
        return None
    if found:
        return found[0][0] if len(found)==1 else None
    try:
        large = _read_large(frame, images, labels, max_seconds)
    except cv2.error:
        return None
    return large[0][0] if len(large)==1 and large[0][0] is not None else None


def _soft(glyphs):
    """글자들 → 살짝 흐리게 한 단위 벡터(내적 = 닮은 정도). 늘려 그린 글자는 획 굵기가 조금씩 달라 딱 겹치기(IoU)로는 갈리지 않는다."""
    flat = np.stack([cv2.GaussianBlur(g.astype(np.float32),(5,5),1.2).ravel() for g in glyphs])
    flat -= flat.mean(axis=1,keepdims=True)
    return flat/np.maximum(np.linalg.norm(flat,axis=1,keepdims=True),1e-6)


def _read_large(frame, images, labels, max_seconds):
    """인터페이스를 키운 화면의 전투 시간들 — [(초|None, 자리)], 자리마다 하나."""
    spots = []  # [자리, 글자 묶음들]
    for white,gray in LARGE_INK:
        for glyphs,box in cells(frame, white, gray, LARGE_NUDGE, LARGE_COLON):
            spot = next((s for s in spots if abs(s[0][0]-box[0])<=box[3]//4 and abs(s[0][1]-box[1])<=box[3]//4), None)
            if spot is None:
                spots.append([box,[glyphs]])
            else:
                spot[1].append(glyphs)
                if box[2] > spot[0][2]:
                    spot[0] = box
    if not spots or not len(images):
        return []
    refs, names = _soft(images), np.unique(labels)
    out = []
    for box,groups in spots:
        digits = []
        for slot in range(4):
            scores = (_soft([g[slot] for g in groups]) @ refs.T).mean(axis=0)
            ranked = sorted(((float(scores[labels==digit].max()),int(digit)) for digit in names),reverse=True)
            if ranked[0][0] < LARGE_ACCEPT or len(ranked)>1 and ranked[0][0]-ranked[1][0] < LARGE_MARGIN:
                break
            digits.append(ranked[0][1])
        value = None
        if len(digits)==4:
            minutes,seconds = digits[0]*10+digits[1],digits[2]*10+digits[3]
            if seconds<60 and minutes*60+seconds<=max_seconds:
                value = minutes*60+seconds
        out.append((value,box))
    return out


def large_boxes(roi):
    """자동 찾기 자리 후보(키운 화면) — 읽히는지는 부르는 쪽이 확인."""
    images,labels,_ = references()
    return [(None,box) for value,box in _read_large(roi, images, labels, 3600) if value is not None]


def locate_timer(frame, templates, trace):
    """One-shot search of the registered game's upper central quarter."""
    if (not isinstance(frame,np.ndarray) or frame.ndim!=3 or frame.shape[2]!=3
            or frame.dtype!=np.uint8 or not frame.size):
        trace['rejection']='invalid_frame'
        return None
    height,width=frame.shape[:2]
    left,right=width//4,3*width//4
    bottom=min(max(1,height//4),1024*1024//max(1,right-left))
    roi=frame[:bottom,left:right]
    trace.update(search_region=[left,0,right-left,bottom],accept_score=.55,margin=.08,
                 transforms=['upper-central game crop','bright-neutral mask','colon geometry','glyph IoU'],candidates=[])
    found=[]
    for _,(x,y,w,h) in cells(roi) or large_boxes(roi):
        pad=max(3,round(h/10))
        x0,y0=max(0,x-pad),max(0,y-pad)
        x1,y1=min(roi.shape[1],x+w+pad),min(bottom,y+h+pad)
        value=read_seconds(roi[y0:y1,x0:x1],templates=templates,max_seconds=3600)
        box=(left+x0,y0,x1-x0,y1-y0)
        trace['candidates'].append(dict(box=list(box),raw_seconds=value,
                                        rejection=None if value is not None else 'unreadable_or_ambiguous'))
        if value is not None:
            found.append(box)
    if len(found)!=1:
        trace['rejection']='multiple_candidates' if len(found)>1 else 'no_readable_timer'
        return None
    return found[0]
