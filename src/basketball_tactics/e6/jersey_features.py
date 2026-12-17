"""Offline HSV torso descriptors from exact local video; no model calls."""
import argparse,json,hashlib
from pathlib import Path
import cv2
import numpy as np

def sig(frame,b):
    h,w=frame.shape[:2];x1,y1,x2,y2=b[:4]
    # Inner torso: avoid legs, hair, most background and surrounding players.
    a=max(0,int(x1+.28*(x2-x1)));c=min(w,int(x2-.28*(x2-x1)))
    d=max(0,int(y1+.18*(y2-y1)));e=min(h,int(y1+.53*(y2-y1)))
    if c-a<4 or e-d<4:return None
    patch=frame[d:e,a:c]
    hsv=cv2.cvtColor(patch,cv2.COLOR_BGR2HSV).reshape(-1,3)
    H,S,V=hsv.T.astype(float)
    dark=V<65
    sat=(S>=75)&(V>=65)
    pale=(~dark)&(~sat)&(V>=170)&(S<65)
    mid=~(dark|sat|pale)
    # Circularly smoothed hue histogram plus dark / pale / neutral categories.
    hist=np.bincount((H[sat]//15).astype(int),minlength=12).astype(float)
    hist=.68*hist+.16*np.roll(hist,1)+.16*np.roll(hist,-1)
    v=np.r_[hist,dark.sum(),pale.sum(),mid.sum()]
    if not v.sum():return None
    return (v/v.sum()).tolist()

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--video',type=Path,required=True);p.add_argument('--plan',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();plan=json.loads(a.plan.read_text(encoding='utf-8'))
    cap=cv2.VideoCapture(str(a.video))
    if not cap.isOpened():raise RuntimeError('failed to open verified segment')
    features=[];i=0
    while True:
        ok,frame=cap.read()
        if not ok:break
        if i>=len(plan['frames']) or [frame.shape[1],frame.shape[0]]!=plan['dimensions']:raise ValueError('decoded geometry mismatch')
        p=plan['frames'][i]
        refs={s:v for s,b in p['refs'].items() if (v:=sig(frame,b)) is not None}
        extra={s:v for s,b in p['extra'].items() if (v:=sig(frame,b)) is not None}
        features.append({'refs':refs,'extra':extra,'carrier':sig(frame,p['carrier']) if p['carrier'] else None})
        i+=1
    cap.release()
    if i!=len(plan['frames']):raise ValueError('decoded frame count mismatch')
    a.out.write_text(json.dumps({'video_sha256':plan['video_sha256'],'features':features},allow_nan=False),encoding='utf-8')
if __name__=='__main__':main()
