"""E4: recover ball carrier in raw/person ROI boxes, even outside 10-slot roster.
All output is a hypothesis. No identity from nearest court position.
"""
from __future__ import annotations
from collections import Counter,defaultdict
from copy import deepcopy
from bisect import bisect_left
from math import dist
from .anchor import project,inverse,finite
MAX_TRACK_GAP_MS=180
MAX_BRIDGE_MS=1550

def bbox_height(b):return b[3]-b[1]
def foot(b):return [(b[0]+b[2])/2,b[3]]
def iou(a,b):
    inter=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return inter/max(1,(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-inter)
def xyft(h,p):
    v=project(h,*p)
    if v is None:return None
    x,y=v[0]*94/2865,v[1]*50/1524
    return [x,y] if 0<=x<=94 and 0<=y<=50 else None

def body_score(ball,b,loose=False):
    if ball is None or not finite(ball.get('detector_confidence')) or ball['detector_confidence']<.30:return None
    x,y=ball['x_px'],ball['y_px'];h=bbox_height(b);w=b[2]-b[0]
    v=(y-b[1])/h;dx=abs(x-(b[0]+b[2])/2)/h
    if not (-.04<=v<=1.12 and dx<=min(.46 if loose else .36,w/h/2+(.28 if loose else .16))):return None
    # Prefer ball alongside the body; don't choose solely by confidence or court XY.
    return dx+.20*abs(v-.56)+.06*(1-b[4])

def get_boxes(detections,roi,matched,h,w,height):
    out=[]
    for source,ds in (('raw',detections),('roi',roi)):
        for b in ds:
            if len(b)<5 or not all(map(finite,b[:5])):continue
            b=list(b[:5]); x1,y1,x2,y2,c=b;ht=y2-y1;bw=x2-x1
            if not (0<=x1<x2<=w+2 and 0<=y1<y2<=height+2 and .027*height<=ht<=.70*height and .12<=bw/ht<=1.3 and c>=(.20 if source=='roi' else .25)):continue
            xy=xyft(h,foot(b))
            if xy is None:continue
            ms=sorted(((iou(b,m['bbox']),m) for m in matched),key=lambda x:x[0],reverse=True)
            m=ms[0][1] if ms and ms[0][0]>=.66 and (len(ms)==1 or ms[0][0]-ms[1][0]>=.10) else None
            # Preserve actual raw detector foot even for anonymous players.
            out.append({'bbox':b,'foot_px':foot(b),'xy_ft':xy,'slot':m['slot'] if m else None,
                        'source':source,'track_id':None})
    out.sort(key=lambda p:(p['slot'] is None,-p['bbox'][4],p['source']!='raw'))
    distinct=[]
    for p in out:
        if not any(iou(p['bbox'],q['bbox'])>=.60 for q in distinct):distinct.append(p)
    return distinct

def track_boxes(rows,times,shots,accepted):
    active={};seq=0
    for i,boxes in enumerate(rows):
        if not accepted[i] or (i and shots[i]!=shots[i-1]):active={}
        active={k:v for k,v in active.items() if times[i]-times[v[0]]<=MAX_TRACK_GAP_MS}
        edges=[]
        for j,p in enumerate(boxes):
            for tid,(a,q) in active.items():
                h=(bbox_height(p['bbox'])+bbox_height(q['bbox']))/2
                d=dist(p['foot_px'],q['foot_px'])/h
                ratio=bbox_height(p['bbox'])/bbox_height(q['bbox'])
                dt=times[i]-times[a]
                if p['slot'] and q['slot'] and p['slot']!=q['slot']:continue
                if d>min(.65,.23+.0025*dt) or not .64<=ratio<=1.56:continue
                if iou(p['bbox'],q['bbox'])<.04 and d>.30:continue
                score=d+.12*abs(ratio-1)-.12*iou(p['bbox'],q['bbox'])-(.08 if p['slot'] and p['slot']==q['slot'] else 0)
                edges.append((score,j,tid))
        used=set();taken=set()
        for score,j,tid in sorted(edges):
            if j in used or tid in taken:continue
            # Avoid identity guesses in close, overlapping matches.
            if any(abs(score-s)<.025 and (jj==j or tt==tid) and (jj,tt)!=(j,tid) for s,jj,tt in edges):continue
            boxes[j]['track_id']=tid;used.add(j);taken.add(tid)
        for p in boxes:
            if p['track_id'] is None:seq+=1;p['track_id']=seq
            active[p['track_id']]=(i,p)
    return seq

def same(a,b):return a['track_id']==b['track_id'] or (a['slot'] is not None and a['slot']==b['slot'])
def match_for(boxes,p):
    match=[x for x in boxes if same(x,p)]
    return match[0] if len(match)==1 else None

def contiguous(a,b,times,shots,accepted):
    return shots[a]==shots[b] and all(accepted[min(a,b):max(a,b)+1]) and all(times[j+1]-times[j]<=120 for j in range(min(a,b),max(a,b)))

def frame_slot(f,s):
    return next((p for p in f['players'] if p['player_id']==s and p.get('position_source') not in ('hypothetical_unanchored','unanchored')),None)

def estimate_between(i,a,b,p,q,frames,calib,ball,boxes,times):
    # Prefer an actual box at this time, even if its player ID was not assigned.
    m=match_for(boxes,p)
    if m is None:m=match_for(boxes,q)
    if m is not None:
        return m if ball is None or body_score(ball,m['bbox'],loose=True) is not None else None
    # Use reconstructed roster only if both endpoints support the same slot.
    alpha=(times[i]-times[a])/(times[b]-times[a]) if a!=b else 0
    interp=lambda u,v:[x+(y-x)*alpha for x,y in zip(u,v)]
    box=interp(p['bbox'],q['bbox'])
    pos=interp(p['xy_ft'],q['xy_ft']);slot=p['slot'] if p['slot']==q['slot'] else None
    f=frame_slot(frames[i],slot) if slot else None
    if f is not None and dist(pos,[f['x'],f['y']])<=7:
        pos=[f['x'],f['y']]
    # Reproject the predicted court foot into this frame for an independent ball gate.
    h=calib.get(str(i),{}).get('H')
    k=inverse(h);fp=project(k,pos[0]*2865/94,pos[1]*1524/50) if k else None
    if fp is None:return None
    ht=bbox_height(box);wd=box[2]-box[0]
    box=[fp[0]-wd/2,fp[1]-ht,fp[0]+wd/2,fp[1],min(p['bbox'][4],q['bbox'][4])]
    if ball is not None and body_score(ball,box,loose=True) is None:return None
    return {'bbox':box,'foot_px':fp,'xy_ft':pos,'slot':slot,'source':'reconstructed_foot','track_id':p['track_id']}

def recover(e3,audit,detections,calib,quality,roi,w,h):
    frames=e3['frames'];n=len(frames);times=[f['t_ms'] for f in frames];shots=[f['shot_id'] for f in frames]
    if not (n==len(audit)==len(detections)==len(quality['per_frame'])):raise ValueError('timeline mismatch')
    accepted=[];rows=[];balls=[]
    for i,(f,a,d,q) in enumerate(zip(frames,audit,detections,quality['per_frame'])):
        if not (i==f['frame_index']==a['frame_index']==int(d['frame'])==q['frame_index'] and times[i]==a['t_ms']==q['t_ms']):raise ValueError('index/time mismatch')
        ok=q['accepted'] and q['homography_present_valid'];accepted.append(ok);balls.append(a['pixel_ball'])
        rows.append(get_boxes(d['persons'],roi.get(str(i),[]),a['matched_players'],calib.get(str(i),{}).get('H'),w,h) if ok else [])
    tracks=track_boxes(rows,times,shots,accepted)
    # A coherent image track can inherit a roster slot only from repeated exact
    # box associations; never infer the slot from closest court coordinates.
    identity=defaultdict(Counter)
    for boxes in rows:
        for p in boxes:
            if p['slot']:identity[p['track_id']][p['slot']]+=1
    for boxes in rows:
        for p in boxes:
            ids_for_track=identity[p['track_id']]
            if p['slot'] is None and len(ids_for_track)==1:
                slot,count=next(iter(ids_for_track.items()))
                if count>=3:
                    p['slot']=slot
                    p['slot_binding']='repeated_exact_box_association'
    candidates=[]
    for i,boxes in enumerate(rows):
        candidates.append([(s,p) for p in boxes if (s:=body_score(balls[i],p['bbox'])) is not None])
    # Aggregate repeated same-person ball proximity: track continuity OR same known slot.
    selections={};tentative=[]
    for i,cs in enumerate(candidates):
        ranked=[]
        for score,p in cs:
            l=bisect_left(times,times[i]-260);r=bisect_left(times,times[i]+261)
            support=[j for j in range(l,r) if contiguous(i,j,times,shots,accepted) and any(same(p,q) for _,q in candidates[j])]
            if len(support)<3 or times[support[-1]]-times[support[0]]<65:continue
            score=score-.015*min(12,len(support))-(.015 if p['slot'] else 0)
            ranked.append((score,p,len(support)))
        ranked.sort(key=lambda x:x[0])
        tentative.append([{'score':s,'track_id':p['track_id'],'slot':p['slot'],'support':k,'source':p['source']} for s,p,k in ranked[:4]])
        if ranked and (len(ranked)==1 or ranked[1][0]-ranked[0][0]>=.045):selections[i]=ranked[0][1]
    ids=sorted(selections);selection=dict(selections);modes={i:('carrier_known_box' if p['slot'] else 'carrier_unassigned_box') for i,p in selections.items()}
    # Bridge two compatible carrier anchors. Abort entire bridge on any contrary ball evidence,
    # screen break, shot cut, or implausibly fast displacement.
    for a,b in zip(ids,ids[1:]):
        p,q=selections[a],selections[b]
        if b<=a+1 or not same(p,q) or not contiguous(a,b,times,shots,accepted) or times[b]-times[a]>MAX_BRIDGE_MS:continue
        if dist(p['xy_ft'],q['xy_ft'])>4+26*(times[b]-times[a])/1000:continue
        fill={}
        for i in range(a+1,b):
            m=estimate_between(i,a,b,p,q,frames,calib,balls[i],rows[i],times)
            if m is None:break
            fill[i]=m
        if len(fill)!=b-a-1:continue
        chain=[p]+list(fill.values())+[q]
        if any(dist(u['xy_ft'],v['xy_ft'])>2+35*(times[a+j+1]-times[a+j])/1000 for j,(u,v) in enumerate(zip(chain,chain[1:]))):continue
        for i,m in fill.items():selection[i]=m;modes[i]='carrier_box_gap' if m['source']!='reconstructed_foot' else 'carrier_trajectory_gap'
    # Bidirectional extension from a selected anchor; stop at rival/contradiction.
    # Limit extrapolation and require a current compatible raw box or an identified roster slot.
    for a in ids:
        p=selections[a]
        for direction,limit in ((-1,850),(1,380)):
            for i in range(a+direction,n if direction==1 else -1,direction):
                if i in selection or abs(times[i]-times[a])>limit or not contiguous(i,a,times,shots,accepted):break
                # Do not extend through unresolved competing candidate evidence.
                if tentative[i] and not any(x['track_id']==p['track_id'] or (p['slot'] and x['slot']==p['slot']) for x in tentative[i]):break
                m=match_for(rows[i],p)
                if m is None:
                    f=frame_slot(frames[i],p['slot']) if p['slot'] else None
                    if f is None or abs(times[i]-times[a])>450:break
                    q=dict(p,xy_ft=[f['x'],f['y']])
                    m=estimate_between(i,a,a,q,q,frames,calib,balls[i],rows[i],times)
                if m is None or (balls[i] is not None and body_score(balls[i],m['bbox'],loose=True) is None):break
                if dist(p['xy_ft'],m['xy_ft'])>4+26*abs(times[i]-times[a])/1000:break
                selection[i]=m;modes[i]='carrier_box_extension' if m['source']!='reconstructed_foot' else 'carrier_trajectory_extension'
    out=deepcopy(e3);diag=[]
    for i,f in enumerate(out['frames']):
        p=selection.get(i); old=e3['frames'][i]['ball']
        if p is not None:
            xy=p['xy_ft']
            # For confidently associated roster points keep the ball beside that slot,
            # but do not snap an anonymous recovered player to the wrong slot.
            fp=frame_slot(f,p['slot']) if p['slot'] else None
            if fp is not None and dist(xy,[fp['x'],fp['y']])<=3:xy=[fp['x'],fp['y']]
            f['ball']={'x':xy[0],'y':xy[1],'z':None,'position_source':modes[i],
                       'holder_slot_hypothesis':p['slot'],'carrier_track_hypothesis':p['track_id'],
                       'accuracy_validated':False,'break_before':True}
            f['ball_status']='estimated_carrier_ground_proxy'
            if i and i-1 in selection and contiguous(i,i-1,times,shots,accepted) and same(selection[i-1],p):
                prev=out['frames'][i-1]['ball']
                f['ball']['break_before']=dist(xy,[prev['x'],prev['y']])>2+40*(times[i]-times[i-1])/1000
        else:
            # Keep E3 fallback expressly marked; never relabel as a rescued holder.
            f['ball']['position_source']='e3_'+old['position_source']
            if i and i-1 in selection:f['ball']['break_before']=True
        diag.append({'frame_index':i,'t_ms':times[i],'selected_carrier':p,'mode':f['ball']['position_source'],
                     'pixel_ball':balls[i],'raw_eligible_boxes':len(rows[i]),'candidate_scores':tentative[i]})
        if f['players']!=frames[i]['players']:raise ValueError('player data modified')
    out['kind']='video-ball-carrier-recovery-e4-1.0';out['scope']='experimental_display_hypothesis_not_validated'
    out['policy'].update(use_for_tactical_evidence=False,accuracy_validated=False,ball_policy='raw_and_roi_box_recovery_with_temporal_bridge')
    out['e3_summary']=deepcopy(out['summary'])
    out['summary']['ball_position_source_counts']=dict(Counter(d['mode'] for d in diag))
    out['summary']['recovered_carrier_frames']=len(selection)
    out['summary']['anonymous_carrier_frames']=sum(p['slot'] is None for p in selection.values())
    out['summary']['raw_or_roi_carrier_anchor_frames']=len(selections)
    out['summary']['eligible_tracks']=tracks
    out['summary']['final_holder_hypothesis_frames']=sum(f['ball'].get('holder_slot_hypothesis') is not None or i in selection for i,f in enumerate(out['frames']))
    return out,diag
