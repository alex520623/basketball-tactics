"""Recognize terminal image-ball arc, then synthesize a separate court-shot hypothesis.
No 3D camera inversion and no score prediction.
"""
from __future__ import annotations
from math import hypot,isfinite
from statistics import median
from collections import Counter
from bisect import bisect_left

def solve(A,b):
    M=[list(r)+[v] for r,v in zip(A,b)];n=len(b)
    for k in range(n):
        j=max(range(k,n),key=lambda i:abs(M[i][k]))
        if abs(M[j][k])<1e-12:return None
        M[k],M[j]=M[j],M[k];v=M[k][k];M[k]=[q/v for q in M[k]]
        for i in range(n):
            if i==k:continue
            v=M[i][k];M[i]=[a-v*c for a,c in zip(M[i],M[k])]
    return [M[i][-1] for i in range(n)]
def polyfit(ts,ys,degree):
    n=degree+1
    powers=[sum(t**i for t in ts) for i in range(2*n-1)]
    A=[[powers[i+j] for j in range(n)] for i in range(n)]
    b=[sum(y*t**i for y,t in zip(ys,ts)) for i in range(n)]
    return solve(A,b)
def val(c,t):return sum(a*t**i for i,a in enumerate(c))

def fit_arc(points):
    if len(points)<8:return None
    t0=points[0][1];data=[(i,(t-t0)/1000,x,y) for i,t,x,y in points]
    keep=data
    for _ in range(3):
        if len(keep)<8:return None
        ts=[r[1] for r in keep]
        cx=polyfit(ts,[r[2] for r in keep],1);cy=polyfit(ts,[r[3] for r in keep],2)
        if cx is None or cy is None:return None
        residual=[hypot((x-val(cx,t))*1.25,y-val(cy,t)) for _,t,x,y in data]
        med=median(residual);gate=max(.017,min(.045,3.3*med+.006))
        keep=[r for r,err in zip(data,residual) if err<=gate]
    if len(keep)<8 or len(keep)/len(data)<.73:return None
    ts=[r[1] for r in keep];cx=polyfit(ts,[r[2] for r in keep],1);cy=polyfit(ts,[r[3] for r in keep],2)
    if cx is None or cy is None or cy[2]<.045 or cy[2]>3:return None
    a,b=ts[0],ts[-1];span=b-a
    apex=-cy[1]/(2*cy[2])
    if not .65<=span<=2.50 or not a+.20<=apex<=b-.18:return None
    rise=val(cy,a)-val(cy,apex);fall=val(cy,b)-val(cy,apex)
    if rise<.09 or fall<.065 or abs(cx[1])*span<.055:return None
    if any(v-u>.30 for u,v in zip(ts,ts[1:])):return None
    err=median(hypot((x-val(cx,t))*1.25,y-val(cy,t)) for _,t,x,y in keep)
    if err>.017:return None
    # Avoid implausibly fast, tiny, or noisy trajectories.
    if abs(cx[1])>1.2:return None
    return {'origin_ms':t0,'start_frame':keep[0][0],'end_frame':keep[-1][0],
            'start_ms':round(t0+a*1000),'end_ms':round(t0+b*1000),
            'apex_ms':round(t0+apex*1000),'inliers':len(keep),'samples':len(data),
            'span_s':span,'rise_fraction':rise,'fall_fraction':fall,'median_normalized_error':err,
            'x_coeff':cx,'y_coeff':cy,'inlier_frames':[r[0] for r in keep]}

def terminal_arc(frames,audit,w,h):
    # Analyze the final continuous camera shot only; no assumption that every edit is a shot.
    shot=frames[-1].get('shot_id');end=frames[-1]['t_ms']
    first=len(frames)-1
    while first>0 and frames[first-1].get('shot_id')==shot:first-=1
    lower=max(end-4200,frames[first]['t_ms'])
    pts=[]
    for i,(f,a) in enumerate(zip(frames,audit)):
        if f.get('shot_id')!=shot or f['t_ms']<lower:continue
        p=a.get('pixel_ball')
        if not p or p.get('detector_confidence') is None or p['detector_confidence']<.25:continue
        x,y=p['x_px']/w,p['y_px']/h
        if 0<=x<=1 and 0<=y<=1:pts.append((i,f['t_ms'],x,y))
    if len(pts)<8:return None
    # Restrict search to sampled boundaries ~50ms, retaining exact first and last.
    edges=[0]
    for j in range(1,len(pts)):
        if pts[j][1]-pts[edges[-1]][1]>=45:edges.append(j)
    if edges[-1]!=len(pts)-1:edges.append(len(pts)-1)
    best=None
    for ia in edges:
        for ib in edges:
            if ib<=ia:continue
            span=pts[ib][1]-pts[ia][1]
            if span<650 or span>2500 or end-pts[ib][1]>1500:continue
            a=fit_arc(pts[ia:ib+1])
            if not a or end-a['end_ms']>1500:continue
            # Strong preference for long clean, late evidence. Error penalty
            # prevents stretching a curve into a dribble or unrelated rebound.
            score=a['span_s']+.005*a['inliers']-12*a['median_normalized_error']-.25*(end-a['end_ms'])/1000
            if best is None or score>best[0]:best=(score,a)
    return best[1] if best else None

def holder_runs(frames,bindings):
    runs=[]
    for i,f in enumerate(frames):
        b=f['ball'];tid=b.get('carrier_track_hypothesis')
        s=bindings.get((f.get('shot_id'),tid),b.get('holder_slot_hypothesis'))
        if not s or not str(b.get('position_source','')).startswith(('carrier_','e3_holder')):
            continue
        # Track ID binding is valid only for E5 confirmed or reclaimed slot; never nearest player.
        if b.get('carrier_roster_match')=='unresolved' and b.get('carrier_roster_distance_ft') is not None and b['carrier_roster_distance_ft']>12:continue
        if runs and runs[-1]['slot']==s and runs[-1]['shot']==f.get('shot_id') and f['t_ms']-frames[runs[-1]['indices'][-1]]['t_ms']<=150:
            runs[-1]['indices'].append(i)
        else:runs.append({'slot':s,'shot':f.get('shot_id'),'indices':[i]})
    for r in runs:
        a,b=r['indices'][0],r['indices'][-1];r.update(start=a,end=b,duration_ms=frames[b]['t_ms']-frames[a]['t_ms'])
    return runs

def plan_shot(frames,audit,w,h,bindings,assume=True):
    arc=terminal_arc(frames,audit,w,h);runs=holder_runs(frames,bindings)
    ts=[f['t_ms'] for f in frames];shot=frames[-1].get('shot_id')
    # A short apparent hand-off during an upward-moving ball could be a passerby.
    # Only stable same-player runs are eligible for shooter identity.
    stable=[r for r in runs if r['duration_ms']>=350 and r['shot']==shot]
    if arc:
        release=arc['start_frame']
        options=[r for r in stable if r['start']<=release and -200<=ts[release]-ts[r['end']]<=750]
        if not options:
            return {'status':'arc_detected_shooter_unresolved','arc':arc,'synthetic':False}
        run=max(options,key=lambda r:(min(r['duration_ms'],900)-abs(ts[release]-ts[r['end']]),r['end']))
        # Use real observed arc to choose onset. If a prior confirmed carrier
        # persists beyond this frame because ball crosses other players, do not delay.
        start=max(run['start'],release)
        finish=arc['end_frame']
        label='image_arc_detected'
    elif assume:
        # Highlight-ending prior, not a detected shot or a claim of scoring.
        options=[r for r in stable if 500<=ts[-1]-ts[r['end']]<=2200]
        if not options:return {'status':'terminal_shot_not_supported','synthetic':False}
        run=max(options,key=lambda r:r['end'])
        start=run['end']+1;finish=min(len(frames)-1,bisect_left(ts,ts[start]+1100));label='assumed_terminal_shot'
        # Do not overwrite a credible later possession or location sequence.
        if any(r['start']>run['end'] for r in stable):return {'status':'later_possession_blocks_prior','synthetic':False}
        late=[a['pixel_ball'] for a in audit[start:] if a.get('pixel_ball') and a['pixel_ball'].get('detector_confidence',0) is not None and a['pixel_ball']['detector_confidence']>=.35]
        if len(late)>=5:return {'status':'unclassified_late_ball_evidence_blocks_prior','synthetic':False}
    else:return {'status':'no_terminal_arc','synthetic':False}
    if finish<=start or ts[finish]-ts[start]<350:return {'status':'insufficient_flight_time','synthetic':False,'arc':arc}
    p=next((p for p in frames[start]['players'] if p['player_id']==run['slot']),None)
    if p is None:return {'status':'shooter_slot_missing','synthetic':False,'arc':arc}
    # The closest basket is a default only when shot starts clearly on one half.
    x,y=p['x'],p['y'];left=hypot(x-5.25,y-25);right=hypot(x-88.75,y-25)
    if abs(left-right)<8 or min(left,right)>48:return {'status':'target_basket_ambiguous','synthetic':False,'arc':arc}
    target=[5.25,25.] if left<right else [88.75,25.]
    return {'status':label,'synthetic':True,'shooter_slot':run['slot'],'release_frame':start,
            'launch_ms':ts[start],'arrival_frame':finish,'arrival_ms':ts[finish],'target_xy_ft':target,
            'shooter_support_start':run['start'],'shooter_support_end':run['end'],
            'shooter_support_duration_ms':run['duration_ms'],'arc':arc,
            'outcome':'unknown','target_policy':'closer regulation basket if clear; not calibrated rim contact',
            'after_arrival_policy':'hold target marker only; post-shot ball unlocated'}
