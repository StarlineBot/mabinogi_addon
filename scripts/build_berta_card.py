"""베르타 카드 그림(12-05): docs/characters/assets/베르타/베르타_최종_상반신.png(Gemini 회색 배경·반짝이)에서
반짝이를 지우고(inpaint) 가장자리에서 이어진 회색 배경만 투명으로 따낸 뒤 카드 비율(0.8)로 잘라 438×547.
사용자 12-05 '다른 애들처럼 얼굴이 더 잘 보이게' → 원본 x 470~1310, y 180부터.

    uv run --frozen python -m scripts.build_berta_card
"""
import cv2
import numpy as np

from mabinogi_addon.image_io import imread, write_sprite
src=imread('docs/characters/assets/베르타/베르타_최종_상반신.png', cv2.IMREAD_UNCHANGED)[...,:3].copy()
# 1) Gemini 반짝이 지우기: 상자 안에서 주변(블러)보다 밝은 칸
x0,y0,x1,y1=1400,2020,1600,2200
box=src[y0:y1,x0:x1]
blur=cv2.medianBlur(box,31)
diff=box.astype(int).sum(2)-blur.astype(int).sum(2)
m=(diff>18).astype(np.uint8)*255
m=cv2.dilate(m,np.ones((5,5),np.uint8))
src[y0:y1,x0:x1]=cv2.inpaint(box,m,7,cv2.INPAINT_TELEA)
# 2) 배경(평평한 회색) 빼기 — 가장자리에서 이어진 것만
bg=np.array([200,199,201])
d=np.abs(src.astype(int)-bg).max(2)
near=(d<14).astype(np.uint8)
h,w=near.shape
ff=near.copy(); mask=np.zeros((h+2,w+2),np.uint8)
seeds=[(x,0) for x in range(0,w,20)]+[(0,y) for y in range(0,h,20)]+[(w-1,y) for y in range(0,h,20)]+[(x,h-1) for x in range(0,w,20)]
bgmask=np.zeros_like(near)
for sx,sy in seeds:
    if near[sy,sx] and not bgmask[sy,sx]:
        tmp=np.zeros((h+2,w+2),np.uint8)
        cv2.floodFill(near.copy(),tmp,(sx,sy),1,0,0,4|(1<<8)|cv2.FLOODFILL_MASK_ONLY)
        bgmask|=tmp[1:-1,1:-1]
alpha=np.where(bgmask>0,0,255).astype(np.float32)
# 가장자리 부드럽게: 배경과 차이 14~45를 반투명
edge=cv2.dilate(bgmask,np.ones((5,5),np.uint8))>0
soft=np.clip((d-10)/35.0,0,1)*255
alpha=np.where(edge&(bgmask==0),np.minimum(alpha,soft),alpha)
alpha=cv2.GaussianBlur(alpha,(3,3),0)
# 회색 빼기(반투명 칸)
a=alpha[...,None]/255.0
rgb=src.astype(np.float32)
safe=np.maximum(a,0.05)
rgb=np.clip((rgb-bg*(1-a))/safe,0,255)
out=np.dstack([rgb,alpha]).astype(np.uint8)
# 3) 카드 비율로 위쪽 자르기(가로/세로 0.8)
X0, X1, Y0 = 470, 1310, 180
H=int((X1-X0)/0.8)
out=out[Y0:Y0+H,X0:X1]
out=cv2.resize(out,(438,547),interpolation=cv2.INTER_AREA)
out[out[...,3]==0,:3]=0
write_sprite('src/mabinogi_addon/assets/characters/베르타/card.png', out)
print(out.shape)
