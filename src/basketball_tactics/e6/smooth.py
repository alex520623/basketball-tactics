"""Time-aware robust smoothing, possession attachment and synthetic shot replay.
Retain untouched E5 as separate input. No tactical claims or observed 3D ball.
"""
from __future__ import annotations
from copy import deepcopy
from math import hypot,dist,isfinite
from statistics import median
from collections import Counter
from .shot import holder_runs,plan_shot

def xy(p):return [p['x'],p['y']]
def ids(p):
    a={('raw',r.get('raw_player_id')) for r in p.get('anchor_refs',[]) if r.get('raw_player_id') is not None}
    b={('carrier',r.get('carrier_track_id')) for r in p.get('carrier_anchor_refs',[]) if r.get('carrier_track_id') is not None}
    return a|b
def compatible(a,b):
    aa,bb=ids(a),ids(b)
    if aa and bb:return bool(aa&bb)
    # Without identity lineage respect explicit breaks.
    return not b.get('break_before',False)
def runs_for_player(frames,sid):
    out=[]
    for i,f in enumerate(frames):
        p=next(q for q in f['players'] if q['player_id']==sid)
        if not out:out.append([])
        if out[-1]:
            j,q=out[-1][-1]
            if f.get('shot_id')!=frames[j].get('shot_id') or f['t_ms']-frames[j]['t_ms']>120 or not compatible(q,p):out.append([])
        out[-1].append((i,p))
    return out

def reg(ts,vs,ws):
    z=sum(ws)
    if z<1e-10:return vs[len(vs)//2],0.0
    t=sum(a*b for a,b in zip(ts,ws))/z
    v=sum(a*b for a,b in zip(vs,ws))/z
    denom=sum(w*(a-t)**2 for a,w in zip(ts,ws))
    slope=sum(w*(a-t)*(b-v) for a,b,w in zip(ts,vs,ws))/denom if denom>1e-10 else 0
    return v-slope*t,slope

def robust_at(times,points,weights,i,window):
    lo=i;hi=i
    while lo>0 and times[i]-times[lo-1]<=window:lo-=1
    while hi+1<len(times) and times[hi+1]-times[i]<=window:hi+=1
    if hi-lo<2:return points[i][:]
    ts=[(times[j]-times[i])/1000 for j in range(lo,hi+1)]
    ps=points[lo:hi+1]
    ws=[weights[j]*max(.08,(1-abs(times[j]-times[i])/(window+1))**2) for j in range(lo,hi+1)]
    # Robust local linear smoother preserves constant-velocity movement and
    # avoids interpreting all movement as noise.
    base=ws[:]
    for iteration in range(3):
        rx=reg(ts,[p[0] for p in ps],ws);ry=reg(ts,[p[1] for p in ps],ws)
        if not isinstance(rx,tuple) or not isinstance(ry,tuple):return points[i][:]
        err=[hypot(p[0]-rx[0]-rx[1]*t,p[1]-ry[0]-ry[1]*t) for t,p in zip(ts,ps)]
        m=median(err);gate=max(.65,1.8*m)
        ws=[w*min(1,gate/max(1e-8,e)) for w,e in zip(base,err)]
    return [max(0,min(94,rx[0])),max(0,min(50,ry[0]))]

def weight(p):
    s=p.get('position_source','')
    return 1.0 if s=='observed' else .9 if s=='carrier_person_detection' else .6 if 'interpolation' in s else .35

def smooth_players(frames,window):
    out=deepcopy(frames)
    for sid in [p['player_id'] for p in frames[0]['players']]:
        for run in runs_for_player(frames,sid):
            times=[frames[i]['t_ms'] for i,p in run]
            points=[xy(p) for i,p in run];weights=[weight(p) for i,p in run]
            for k,(i,p) in enumerate(run):
                q=next(q for q in out[i]['players'] if q['player_id']==sid); pos=robust_at(times,points,weights,k,window)
                q['x'],q['y']=pos;q['e5_xy_ft']=xy(p)
                q['smoothing_method']='robust_local_linear';q['smoothing_window_ms']=window
                q['smoothing_displacement_ft']=dist(pos,xy(p))
                # Do not introduce lines across identity changes. Keep genuine
                # continuity breaks; remove projection-only breaks inside a coherent run.
                q['break_before']=k==0 or (k>0 and dist(pos,xy(next(v for v in out[run[k-1][0]]['players'] if v['player_id']==sid)))>2+35*(times[k]-times[k-1])/1000)
    return out

def stable_possessions(frames,bindings,shot):
    matches={};events=[]
    release=shot['release_frame'] if shot.get('synthetic') else len(frames)
    for r in holder_runs(frames,bindings):
        if r['duration_ms']<250:continue
        a,b=r['start'],min(r['end'],release-1)
        if b<a:continue
        for i in range(a,b+1):
            # Only fill short gaps within the same known holder sequence; never infer nearest player.
            if i in r['indices'] or (any(j<i for j in r['indices']) and any(j>i for j in r['indices'])):
                matches[i]=r['slot']
        events.append({'slot':r['slot'],'start_frame':a,'end_frame':b,'start_ms':frames[a]['t_ms'],'end_ms':frames[b]['t_ms'],'kind':'stable_holder_hypothesis'})
    # A wrong brief carrier label immediately before recognized flight should not
    # replace the established shooter. Attach between last shooter support and launch.
    if shot.get('synthetic'):
        a=shot['shooter_support_end'];b=shot['release_frame']
        if 0<=b-a and frames[b]['t_ms']-frames[a]['t_ms']<=750:
            for i in range(a,b):matches[i]=shot['shooter_slot']
    return matches,events

def smooth_unknown_ball(frames,matches,release,window):
    out={};run=[]
    def finish(run):
        if not run:return
        ts=[frames[i]['t_ms'] for i in run];pts=[xy(frames[i]['ball']) for i in run]
        for j,i in enumerate(run):out[i]=robust_at(ts,pts,[1]*len(run),j,window)
    for i,f in enumerate(frames):
        b=f['ball']
        if i in matches or i>=release:
            finish(run);run=[];continue
        if run:
            prev=frames[run[-1]]
            if prev.get('shot_id')!=f.get('shot_id') or f['t_ms']-prev['t_ms']>120 or b.get('break_before',False) or b.get('position_source')!=prev['ball'].get('position_source'):
                finish(run);run=[]
        run.append(i)
    finish(run)
    return out

def smooth_clip(e5,audit,bindings,w,h,window=220,assume=True):
    frames=e5['frames']
    if window<60 or window>500:raise ValueError('smoothing window must be 60–500 ms')
    if len(audit)!=len(frames):raise ValueError('audit/frame mismatch')
    for i,(f,a) in enumerate(zip(frames,audit)):
        if i!=f['frame_index'] or i!=a['frame_index'] or f['t_ms']!=a['t_ms']:raise ValueError('timeline mismatch')
    shot=plan_shot(frames,audit,w,h,bindings,assume)
    new=smooth_players(frames,window)
    # Adaptive per-player gate: do not perturb already-stable trajectories.
    filter_choices={}
    for p in frames[0]['players']:
        sid=p['player_id']
        before=variation_stats(frames,frames,{sid});after=variation_stats(new,frames,{sid})
        a,b=before['p95_acceleration_ft_s2'],after['p95_acceleration_ft_s2']
        use=a is not None and b is not None and a>=5 and b<=.95*a
        filter_choices[sid]={'applied':bool(use),'before':before,'candidate_after':after}
        if not use:
            for i,(f,g) in enumerate(zip(frames,new)):
                j=next(j for j,q in enumerate(g['players']) if q['player_id']==sid)
                g['players'][j]=deepcopy(next(q for q in f['players'] if q['player_id']==sid))
    release=shot['release_frame'] if shot.get('synthetic') else len(frames)
    matches,events=stable_possessions(frames,bindings,shot)
    unknown=smooth_unknown_ball(frames,matches,release,window)
    if shot.get('synthetic'):
        s,e=shot['release_frame'],shot['arrival_frame'];start=next(p for p in new[s]['players'] if p['player_id']==shot['shooter_slot'])
        shot['start_xy_ft']=xy(start);shot['model_release_height_ft']=7.5;shot['model_rim_height_ft']=10
        shot['synthetic_height_note']='illustrative gravity arc, not recovered 3D; z remains null in exported schema'
        duration=(shot['arrival_ms']-shot['launch_ms'])/1000
    for i,f in enumerate(new):
        prev=frames[i]['ball'];b=deepcopy(prev)
        b['e5_xy_ft']=xy(prev)
        b['z']=None;b['accuracy_validated']=False
        if shot.get('synthetic') and i>=release:
            target=shot['target_xy_ft'];begin=shot['start_xy_ft']
            if i<=e:
                t=(f['t_ms']-shot['launch_ms'])/1000;u=max(0,min(1,t/duration));x=[a+(b-a)*u for a,b in zip(begin,target)]
                b.update(x=x[0],y=x[1],position_source='synthetic_shot_flight',holder_slot_hypothesis=None,ball_phase='shot_flight_hypothesis',
                         synthetic_z_ft=7.5+2.5*u+16.087*t*(duration-t),break_before=i==release)
            else:
                b.update(x=target[0],y=target[1],position_source='post_shot_target_marker',holder_slot_hypothesis=None,
                         ball_phase='post_shot_unresolved',synthetic_z_ft=None,break_before=True)
            b['carrier_track_hypothesis']=None
            b['carrier_roster_match']='not_applicable_after_release'
            b['carrier_roster_distance_ft']=None
            b['source_ball_observation_used_for_xy']=False
            f['ball_status']=b['ball_phase']
        elif i in matches:
            slot=matches[i];p=next(p for p in f['players'] if p['player_id']==slot)
            b.update(x=p['x'],y=p['y'],position_source='smoothed_holder_ground_proxy',holder_slot_hypothesis=slot,
                     ball_phase='held_hypothesis',carrier_roster_match='matched',carrier_roster_distance_ft=0.0,break_before=i==0 or matches.get(i-1)!=slot or p['break_before'])
            f['ball_status']='smoothed_holder_ground_proxy'
        else:
            x=unknown.get(i,xy(prev));b.update(x=x[0],y=x[1],position_source='smoothed_unresolved_proxy',
                       ball_phase='unresolved',holder_slot_hypothesis=None,carrier_roster_match='unresolved',
                       carrier_roster_distance_ft=None)
            f['ball_status']='unresolved_display_estimate'
        if i>0 and new[i-1]['ball'].get('ball_phase')!=b.get('ball_phase'):b['break_before']=True
        f['ball']=b
    out=deepcopy(e5);out['frames']=new;out['kind']='video-ball-shot-stabilized-e6-1.0';out['scope']='experimental_smoothed_and_synthetic_hypotheses_not_validated'
    out['e5_summary']=deepcopy(e5['summary'])
    out['policy'].update(use_for_tactical_evidence=False,accuracy_validated=False,
        smoothing_window_ms=window,ball_policy='stable_carrier_ground_proxy_and_terminal_shot_hypothesis',shot_outcome='unknown')
    out['terminal_shot']=shot;out['possession_hypotheses']=events;out['smoothing_choices']=filter_choices
    out['summary'].update(numeric_ball_frames=len(new),fully_positioned_10plus1_frames=len(new),
        ball_position_source_counts=dict(Counter(f['ball']['position_source'] for f in new)),
        player_smoothing_displacement_ft=displacement_stats(frames,new),smoothed_player_slots=[s for s,q in filter_choices.items() if q['applied']],accuracy_validated=False)
    for f in new:
        if sorted(Counter(p['team_id'] for p in f['players']).values())!=[5,5]:raise ValueError('roster cardinality failed')
        for p in [*f['players'],f['ball']]:
            if not all(isfinite(v) for v in xy(p)) or not (0<=p['x']<=94 and 0<=p['y']<=50):raise ValueError('court bounds failed')
    return out

def quantile(xs,p):
    if not xs:return None
    s=sorted(xs);return round(s[round((len(s)-1)*p)],4)
def displacement_stats(a,b):
    d=[dist(xy(p),xy(q)) for f,g in zip(a,b) for p,q in zip(f['players'],g['players'])]
    return {'median':quantile(d,.5),'p95':quantile(d,.95),'max':quantile(d,1),'n':len(d)}
def variation_stats(frames,base,ids0=None):
    # Evaluate exactly the same within-identity consecutive triples; acceleration
    # is a roughness measure, not location accuracy.
    acc=[];step=[]
    for sid in [p['player_id'] for p in frames[0]['players']]:
        for run in runs_for_player(base,sid):
            for j in range(1,len(run)-1):
                inds=[run[j-1][0],run[j][0],run[j+1][0]]
                if ids0 is not None and sid not in ids0:continue
                p=[next(q for q in frames[i]['players'] if q['player_id']==sid) for i in inds]
                dt1=(frames[inds[1]]['t_ms']-frames[inds[0]]['t_ms'])/1000;dt2=(frames[inds[2]]['t_ms']-frames[inds[1]]['t_ms'])/1000
                if min(dt1,dt2)<=0:continue
                v1=[(b-a)/dt1 for a,b in zip(xy(p[0]),xy(p[1]))];v2=[(b-a)/dt2 for a,b in zip(xy(p[1]),xy(p[2]))]
                acc.append(dist(v1,v2)/((dt1+dt2)/2));step.append(dist(xy(p[0]),xy(p[1])))
    return {'n':len(acc),'median_acceleration_ft_s2':quantile(acc,.5),'p95_acceleration_ft_s2':quantile(acc,.95),'p95_step_ft':quantile(step,.95)}
