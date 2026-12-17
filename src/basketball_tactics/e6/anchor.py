"""E3: image-space possession hypothesis, separate from ground-plane flight proxy."""
from collections import Counter
from copy import deepcopy
from bisect import bisect_left
import math

def finite(x):
    return type(x) in (int,float) and math.isfinite(x)

def project(h,x,y):
    try:
        v=[sum(a*b for a,b in zip(row,(x,y,1))) for row in h]
        if len(v)!=3 or not all(map(finite,v)) or abs(v[2])<1e-10:return None
        return [v[0]/v[2],v[1]/v[2]]
    except (TypeError,ValueError,ArithmeticError):return None

def inverse(h):
    try:
        a,b,c=h
        cross=lambda u,v:[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]]
        # In projective geometry the scale (determinant) cancels.
        cols=[cross(b,c),cross(c,a),cross(a,b)]
        det=sum(x*y for x,y in zip(a,cols[0]))
        if not finite(det) or abs(det)<1e-12:return None
        return list(map(list,zip(*cols)))
    except (TypeError,ValueError,ArithmeticError):return None

def raw_foot_lookup(analysis,mapping):
    idmap={r['source_track_id']:r['player_id'] for r in mapping}
    result={}
    for tr in analysis['tracks']:
        pid=idmap.get(tr['track_id'])
        if pid is None:continue
        for row in tr['court_trajectory_cm']:
            i,x,y=row
            if finite(x) and finite(y):
                key=(i,pid)
                if key in result:raise ValueError('duplicate raw foot')
                result[key]=(x,y)
    return result

def matched_boxes(players, detections, h, raw_feet, i, width,height):
    """Match inverse-projected UNSMOOTHED ground foot to detection bottom center.
    Require mutual best and margin; never match a filled player or by ball proximity.
    """
    hi=inverse(h)
    if hi is None:return []
    boxes=[]
    for d in detections:
        if len(d)<5 or not all(map(finite,d[:5])):continue
        x1,y1,x2,y2,c=d[:5]; ht=y2-y1; w=x2-x1
        if c<.35 or ht<.025*height or w<3 or not (0<=x1<x2<=width+2 and 0<=y1<y2<=height+2):continue
        boxes.append([x1,y1,x2,y2,c])
    opts=[]
    for p in players:
        if p.get('position_source')!='observed':continue
        refs=p.get('anchor_refs',[])
        if len(refs)!=1 or refs[0].get('frame_index')!=i:continue
        r=refs[0]; cm=raw_feet.get((i,r.get('raw_player_id')))
        if cm is None:continue
        foot=project(hi,*cm)
        if foot is None:continue
        for j,(x1,y1,x2,y2,c) in enumerate(boxes):
            dist=math.dist(foot,[(x1+x2)/2,y2])/(y2-y1)
            if dist<=.21:opts.append((dist,p['player_id'],j,p,r,foot))
    out=[]
    for it in sorted(opts,key=lambda x:x[:3]):
        score,sid,j,p,r,foot=it
        # Ambiguous double matches are deliberately excluded.
        alternates=[v[0] for v in opts if v is not it and (v[1]==sid or v[2]==j)]
        if alternates and min(alternates)<score+.055:continue
        out.append({'slot':sid,'raw_player_id':r['raw_player_id'],'tracklet_id':r['tracklet_id'],
                    'foot_px':foot,'bbox':boxes[j], 'xy_ft':[p['x'],p['y']],
                    'foot_match_error_h':score})
    return out

def possible_holder(ball, players):
    if ball is None or not finite(ball.get('detector_confidence')) or ball['detector_confidence']<.35:return None
    x,y=ball['x_px'],ball['y_px']; choices=[]
    for p in players:
        x1,y1,x2,y2,c=p['bbox']; h=y2-y1; w=x2-x1
        v=(y-y1)/h
        dx=abs(x-(x1+x2)/2)/h
        # Ball near torso, hand or dribble region. Above the head is not evidence of holding.
        if not (-.02<=v<=1.06 and dx<=min(.37,w/h/2+.19)):continue
        score=dx+.28*abs(v-.57)+.35*p['foot_match_error_h']
        choices.append((score,p))
    choices.sort(key=lambda a:(a[0],a[1]['slot']))
    if not choices or choices[0][0]>.36:return None
    if len(choices)>1 and choices[1][0]-choices[0][0]<.09:return None
    return dict(choices[0][1],association_score=choices[0][0])

def key(p):
    return (p['slot'],p['raw_player_id'],p['tracklet_id'])

def reconstruct(base,pixels,quality,calib,detections,feet):
    n=len(base['frames']); frames=base['frames']; times=[f['t_ms'] for f in frames]
    if len(detections)!=n or len(quality['per_frame'])!=n:raise ValueError('timeline mismatch')
    obs={z['frame_index']:z for z in pixels['observations']}
    if len(obs)!=len(pixels['observations']) or any(i<0 or i>=n or z['t_ms']!=times[i] for i,z in obs.items()):raise ValueError('pixel timeline mismatch')
    raw=[]; matches=[]; accepted=[]
    for i,f in enumerate(frames):
        row=quality['per_frame'][i]
        if int(detections[i]['frame'])!=i or row['frame_index']!=i or row['t_ms']!=times[i]:raise ValueError('frame mismatch')
        ok=row['accepted'] and row['homography_present_valid']
        accepted.append(ok)
        boxes=matched_boxes(f['players'],detections[i]['persons'],calib.get(str(i),{}).get('H'),feet,i,pixels['width'],pixels['height']) if ok else []
        matches.append(boxes);raw.append(possible_holder(obs.get(i),boxes))
    # Support same raw track, same slot and tracklet for >=100 ms, >=3 observed samples.
    # Any rival holder or observed but unmatched ball breaks a chain.
    strong={};group=[];groups=[]
    for i,p in enumerate(raw):
        if p is None:
            if i in obs and group:groups.append(group);group=[]
            continue
        if group:
            j=group[-1]
            if key(raw[j])!=key(p) or times[i]-times[j]>120 or frames[i]['shot_id']!=frames[j]['shot_id'] or not all(accepted[j:i+1]):
                groups.append(group);group=[]
        group.append(i)
    if group:groups.append(group)
    for group in groups:
        if len(group)>=3 and times[group[-1]]-times[group[0]]>=100:
            for i in group:strong[i]=raw[i]
    # Fill short undetected gaps ONLY between same confirmed track anchors, with an observed player.
    bridged={}
    ids=sorted(strong)
    for a,b in zip(ids,ids[1:]):
        if b-a<2 or times[b]-times[a]>180 or key(strong[a])!=key(strong[b]) or frames[a]['shot_id']!=frames[b]['shot_id'] or not all(accepted[a:b+1]):continue
        if any(i in obs for i in range(a+1,b)):continue
        for i in range(a+1,b):
            p=next((v for v in matches[i] if key(v)==key(strong[a])),None)
            if p is not None:bridged[i]=p
    result=deepcopy(base); audit=[]; previous=None
    for f in result['frames']:
        i=f['frame_index']; p=strong.get(i) or bridged.get(i)
        original=base['frames'][i]['ball']; src=original['position_source']
        if p:
            xy=p['xy_ft']; mode='holder_anchor' if i in strong else 'holder_short_gap'
        else:
            xy=[original['x'],original['y']];mode='plane_proxy_unknown' if src in ('ball_plane_projection','ball_linear_interpolation') else 'unresolved_display_hold'
            # If near a confirmed holder in time, reject wildly displaced planar fallbacks.
            k=bisect_left(ids,i)
            near=[j for j in ids[max(0,k-1):k+1] if frames[j]['shot_id']==f['shot_id'] and abs(times[i]-times[j])<=300 and all(accepted[min(i,j):max(i,j)+1])]
            if near:
                j=min(near,key=lambda j:abs(times[i]-times[j])); anchor=strong[j]['xy_ft']
                if mode=='unresolved_display_hold' or math.dist(xy,anchor)>3+45*abs(times[i]-times[j])/1000:
                    xy=anchor;mode='unresolved_display_hold'
        if not all(map(finite,xy)) or not (0<=xy[0]<=94 and 0<=xy[1]<=50):raise ValueError('invalid output position')
        broken=previous is None or f['shot_id']!=previous[0] or mode!=previous[2] or not accepted[i] or (i>0 and not accepted[i-1]) or mode=='unresolved_display_hold'
        if previous is not None and math.dist(xy,previous[1])>2+65*(times[i]-times[i-1])/1000:broken=True
        if p and previous and previous[3]!=key(p):broken=True
        if not p and original.get('break_before',False):broken=True
        f['ball']={'x':xy[0],'y':xy[1],'z':None,'break_before':broken,'position_source':mode,
                   'holder_slot_hypothesis':p['slot'] if p else None,'accuracy_validated':False}
        f['ball_status']='estimated_holder_ground_proxy' if p else 'unresolved_ball_position'
        previous=(f['shot_id'],xy,mode,key(p) if p else None)
        audit.append({'frame_index':i,'t_ms':times[i],'pixel_ball':obs.get(i),'matched_players':matches[i],
                      'tentative_holder':raw[i],'selected_holder':p,'mode':mode})
    result['kind']='video-ball-holder-hybrid-e3-1.0'
    result['scope']='experimental_display_hypothesis_not_validated'
    result['policy'].update(use_for_tactical_evidence=False,accuracy_validated=False,ball_policy='image_holder_anchor_or_unresolved_plane_proxy')
    counts=Counter(x['mode'] for x in audit)
    result['r5_summary']=deepcopy(result['summary'])
    for k in list(result['summary']):
        if 'ball' in k:
            del result['summary'][k]
    result['summary'].update(numeric_ball_frames=n,ball_observed_frames=0,fully_positioned_10plus1_frames=n,
                             ball_position_source_counts=dict(counts),accuracy_validated=False)
    # Baseline details may be useful but must not masquerade as E3 statistics.
    result['r5_ball_diagnostics']=result.pop('ball_diagnostics',{})
    result.pop('ball_image_audit',None)
    if any(f['players']!=g['players'] or len(f['players'])!=10 for f,g in zip(result['frames'],frames)):raise ValueError('player sidecar changed')
    return result,audit
