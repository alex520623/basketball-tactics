"""Optional offline ball-centered second person detection pass, using an existing YOLO file."""
import argparse,json,os,hashlib
from pathlib import Path
from math import isfinite
# Avoid online settings sync; never pass a model name that might trigger download.
os.environ['YOLO_OFFLINE']='true'
os.environ['YOLO_AUTOINSTALL']='false'
os.environ['HF_HUB_OFFLINE']='1'

def main():
    p=argparse.ArgumentParser()
    for k in ('video','weights','plan','out'):p.add_argument('--'+k,type=Path,required=True)
    a=p.parse_args()
    if not a.weights.is_file() or a.weights.suffix.lower()!='.pt':raise ValueError('Existing local .pt weight required')
    plan=json.loads(a.plan.read_text(encoding='utf-8'))
    from ultralytics import YOLO
    import cv2
    model=YOLO(str(a.weights.resolve()))
    if str(model.names[0]).lower()!='person':raise ValueError('Local weight class 0 is not person')
    cap=cv2.VideoCapture(str(a.video))
    if not cap.isOpened():raise RuntimeError('Cannot decode local segment')
    rows={}; n=0
    tasks={int(k):v for k,v in plan['targets'].items()}
    while True:
        ok,frame=cap.read()
        if not ok:break
        h,w=frame.shape[:2]
        if [w,h]!=[plan['width'],plan['height']]:raise ValueError('Decoded dimension mismatch')
        if n in tasks:
            x,y=tasks[n]
            # Wide enough for a dribbler standing behind or beside the ball.
            x1=max(0,int(x-.17*w));x2=min(w,int(x+.17*w))
            y1=max(0,int(y-.28*h));y2=min(h,int(y+.34*h))
            crop=frame[y1:y2,x1:x2]
            pred=model.predict(crop,imgsz=640,conf=.18,classes=[0],verbose=False,save=False)[0]
            boxes=[]
            for b,c in zip(pred.boxes.xyxy.cpu().tolist(),pred.boxes.conf.cpu().tolist()):
                # Truncated bottom cannot provide a ground foot; reject internal crop edges.
                if b[3]>=crop.shape[0]-3 and y2<h:continue
                row=[b[0]+x1,b[1]+y1,b[2]+x1,b[3]+y1,c]
                if all(isfinite(v) for v in row):boxes.append(row)
            rows[str(n)]=boxes
        n+=1
    cap.release()
    if n!=plan['frames'] or set(rows)!=set(map(str,tasks)):raise ValueError('ROI frame timeline mismatch')
    a.out.write_text(json.dumps({'video_sha256':plan['video_sha256'],'frames':n,'boxes':rows},allow_nan=False),encoding='utf-8')
if __name__=='__main__':main()
