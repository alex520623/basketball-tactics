"""Carrier-conditioned roster recovery. Slots are anonymous, not jersey identities."""
from __future__ import annotations
from collections import Counter,defaultdict
from copy import deepcopy
from math import dist,sqrt,isfinite
from statistics import median
from bisect import bisect_left
from .recover import iou

DIRECT=('raw','roi')
def raw_ids(p):return {a.get('raw_player_id') for a in p.get('anchor_refs',[]) if a.get('raw_player_id')}
def roster(f):return {p['player_id']:p for p in f['players']}
def observed(p):return p.get('position_source')=='observed'
def xy(p):return [p['x'],p['y']]
def shot_runs(frames):
    groups=[]
    for i,f in enumerate(frames):
        if not groups or f['shot_id']!=frames[groups[-1][-1]]['shot_id']:groups.append([])
        groups[-1].append(i)
    return groups

def aliases(frames,indices):
    """Only reclaim duplicate slots with exclusive same raw ID throughout the shot;
    observed points must never conflict in the same frame."""
    groups=defaultdict(list)
    for sid in roster(frames[indices[0]]):
        ps=[roster(frames[i])[sid] for i in indices]
        ids=set().union(*(raw_ids(p) for p in ps))
        if len(ids)!=1 or any(raw_ids(p)!=ids for p in ps):continue
        groups[(ps[0]['team_id'],next(iter(ids)))].append(sid)
    out=[]
    for (team,raw),slots in sorted(groups.items()):
        if len(slots)<2:continue
        if any(sum(observed(roster(frames[i])[s]) for s in slots)>1 for i in indices):continue
        counts={s:sum(observed(roster(frames[i])[s]) for i in indices) for s in slots}
        if sum(counts.values())<3:continue
        canonical=min(slots,key=lambda s:(-counts[s],s))
        out.append({'team_id':team,'raw_player_id':raw,'canonical':canonical,
                    'reclaimable':[s for s in sorted(slots) if s!=canonical],'observed_counts':counts})
    return out

def avg(vs):
    if not vs:return None
    z=[sum(col)/len(vs) for col in zip(*vs)];tot=sum(z)
    return [x/tot for x in z] if tot else None
def hd(a,b):return sqrt(sum((sqrt(x)-sqrt(y))**2 for x,y in zip(a,b))/2)
def robust_profile(vs):
    if len(vs)<3:return None
    p=avg(vs)
    ranked=sorted(vs,key=lambda x:hd(p,x))
    return avg(ranked[:max(3,int(len(ranked)*.72))])
def profiles(features,frames,indices):
    # Equal weight per distinct raw ID so an alias or long trajectory cannot dominate.
    by=defaultdict(list)
    for i in indices:
        for sid,h in features[i]['refs'].items():
            p=roster(frames[i]).get(sid)
            if not p or not observed(p):continue
            ids=raw_ids(p)
            if len(ids)!=1:continue
            by[(p['team_id'],next(iter(ids)))].append(h)
    per=defaultdict(list)
    for (team,r),vs in by.items():
        p=robust_profile(vs)
        if p is not None:per[team].append(p)
    if len(per)!=2 or any(len(ps)<2 for ps in per.values()):return {},{'status':'insufficient_team_references'}
    centers={team:avg(ps) for team,ps in per.items()}
    sep=hd(*centers.values())
    return (centers if sep>=.18 else {}),{'status':'usable' if sep>=.18 else 'teams_not_separable','separation':sep,'distinct_raw_profiles':{k:len(v) for k,v in per.items()},'profiles':centers}

def classify(h,centers):
    if h is None or len(centers)!=2:return None
    d=sorted((hd(h,p),team) for team,p in centers.items())
    if d[1][0]-d[0][0]<.075 or d[0][0]>.67:return None
    return d[0][1]

def exact_matches(carrier,boxes):
    m=sorted([(iou(carrier['bbox'],b['bbox']),b['slot']) for b in boxes],reverse=True)
    if not m or m[0][0]<.66 or (len(m)>1 and m[0][0]-m[1][0]<.10):return None
    return m[0][1]

def find_tracks(frames,audit,review,features,indices,centers,overrides):
    out=[];by=defaultdict(list)
    for i in indices:
        p=audit[i]['selected_carrier']
        if p is not None and p['source'] in DIRECT:
            by[p['track_id']].append(i)
    for tid,ii in sorted(by.items()):
        if len(ii)<3:continue
        # Existing current-frame box match only. Do not trust inherited E4 slot label.
        exact=Counter()
        for i in ii:
            p=audit[i]['selected_carrier'];s=exact_matches(p,review[i]['boxes'])
            if s is not None and observed(roster(frames[i])[s]):exact[s]+=1
        labels=Counter(classify(features[i]['carrier'],centers) for i in ii)
        labels.pop(None,None)
        color=None
        if labels:
            team,n=labels.most_common(1)[0]
            if n>=4 and n>=.70*sum(labels.values()) and n>=.35*len(ii):color=team
        known=None
        if exact:
            s,n=exact.most_common(1)[0]
            if n>=3 and n>=.85*sum(exact.values()) and n>=.18*len(ii):known=s
        knownteam=roster(frames[ii[0]])[known]['team_id'] if known else None
        override=overrides.get(str(tid)) or overrides.get(f"{frames[ii[0]]['shot_id']}:{tid}")
        team=override or color or knownteam
        conflict=(knownteam is not None and color is not None and knownteam!=color)
        if conflict and override is None:team=None
        if known and team!=knownteam:known=None
        # Track anchors are actual detected feet; no E4 reconstructed_foot used as new observation.
        # Use only color-compatible direct anchors if the team is known.
        valid=[]
        for i in ii:
            p=audit[i]['selected_carrier'];label=classify(features[i]['carrier'],centers)
            if team and label and label!=team:continue
            if not (len(p['xy_ft'])==2 and all(isfinite(v) for v in p['xy_ft']) and 0<=p['xy_ft'][0]<=94 and 0<=p['xy_ft'][1]<=50):continue
            valid.append(i)
        out.append({'track_id':tid,'shot_id':frames[ii[0]]['shot_id'],'direct_frames':ii,'valid_frames':valid,'direct_slot_votes':dict(exact),'color_votes':dict(labels),'team_id':team,'team_source':'override' if override else 'torso_color' if color and team else 'exact_current_box' if known and team else 'unknown','known_slot':known,'conflict':conflict})
    return out

def continuous_segments(anchors,times):
    groups=[]
    for i,p in sorted(anchors.items()):
        if not groups:groups.append([i]);continue
        prev=groups[-1][-1];dt=(times[i]-times[prev])/1000
        q=anchors[prev];h1=q['bbox'][3]-q['bbox'][1];h2=p['bbox'][3]-p['bbox'][1]
        # Identify continuity in image coordinates, not unstable calibrated ground XY.
        # A temporary homography error must not discard an otherwise coherent detection.
        if dt>1.0 or min(h1,h2)<=0 or not .55<=h2/h1<=1.8 or dist(q['foot_px'],p['foot_px'])/((h1+h2)/2)>.34+1.2*dt:
            groups.append([i])
        else:groups[-1].append(i)
    return groups

def choose_anchors(track,audit,extra,features,centers,times):
    # E4 carrier direct evidence can seed the same raw track outside possession,
    # but only the continuous component containing the most carrier anchors is reclaimed.
    direct={i:audit[i]['selected_carrier'] for i in track['valid_frames']}
    anchors=dict(direct)
    for i,p in extra.items():
        if i in anchors or p['track_id']!=track['track_id']:continue
        if not (times[min(direct)]-2000<=times[i]<=times[max(direct)]+2000):continue
        if classify(features[i]['extra'].get(str(track['track_id'])),centers)!=track['team_id']:continue
        anchors[i]=p
    segs=continuous_segments(anchors,times)
    best=max(segs,key=lambda s:(len(set(s)&set(direct)),len(s),-s[0])) if segs else []
    return {i:anchors[i] for i in best},len(set(best)&set(direct))

def fill_slot(frames,indices,slot,track,anchors,changes):
    times=[f['t_ms'] for f in frames];ids=sorted(anchors);modified=0
    assert ids
    for i in indices:
        p=roster(frames[i])[slot];before=deepcopy(p)
        j=bisect_left(ids,i)
        if j<len(ids) and ids[j]==i:
            x=anchors[i]['xy_ft'];src='carrier_person_detection';refs=[i]
        elif j==0:
            x=anchors[ids[0]]['xy_ft'];src='carrier_backward_fill';refs=[ids[0]]
        elif j==len(ids):
            x=anchors[ids[-1]]['xy_ft'];src='carrier_forward_fill';refs=[ids[-1]]
        else:
            l,r=ids[j-1],ids[j];alpha=(times[i]-times[l])/(times[r]-times[l]);x=[a+(b-a)*alpha for a,b in zip(anchors[l]['xy_ft'],anchors[r]['xy_ft'])];src='carrier_linear_interpolation';refs=[l,r]
        p.update(x=float(x[0]),y=float(x[1]),position_source=src,anchor_refs=[],long_gap_hypothesis=src!='carrier_person_detection',
                 break_before=(i==indices[0] or (i>indices[0] and dist(x,xy(roster(frames[i-1])[slot]))>2+35*(times[i]-times[i-1])/1000)),source_break_before=None,blocked_reason=None,
                 carrier_anchor_refs=[{'frame_index':j,'carrier_track_id':track['track_id'],'source':anchors[j]['source']} for j in refs],
                 recovery_identity_kind='anonymous_roster_slot_from_carrier_track',
                 accuracy_validated=False)
        changes.append({'frame_index':i,'player_id':slot,'reason':src,'before':before,'after':deepcopy(p)})
        modified+=1
    return modified

def reconcile(e4,audit,review,features,extra_by_track,overrides=None):
    frames=e4['frames'];n=len(frames)
    if not n==len(audit)==len(review)==len(features):raise ValueError('timeline mismatch')
    out=deepcopy(e4);new=out['frames'];times=[f['t_ms'] for f in frames]
    changes=[];report=[];bindings={}
    for indices in shot_runs(frames):
        shot=frames[indices[0]]['shot_id'];alias=aliases(frames,indices)
        centers,profile_audit=profiles(features,frames,indices)
        tracks=find_tracks(frames,audit,review,features,indices,centers,overrides or {})
        taken=set()
        canonical={s:g['canonical'] for g in alias for s in g['reclaimable']}
        decisions=[]
        # Confirmed current-frame slot matches are preserved. Do not allow a known slot to be reclaimed.
        for tr in tracks:
            if tr['known_slot']:
                slot=canonical.get(tr['known_slot'],tr['known_slot'])
                bindings[(shot,tr['track_id'])]=slot;taken.add(slot)
                decisions.append(dict(tr,action='existing_slot_confirmed',slot=slot))
        for tr in sorted((t for t in tracks if not t['known_slot']),key=lambda x:(-len(x['valid_frames']),x['track_id'])):
            if not tr['team_id'] or len(tr['valid_frames'])<6:
                decisions.append(dict(tr,action='unresolved_team_or_support'));continue
            cand,ng=choose_anchors(tr,audit,extra_by_track.get((shot,tr['track_id']),{}),features,centers,times)
            # Need a meaningful continuous track, not one isolated false positive.
            if ng<6 or times[max(cand)]-times[min(cand)]<100:
                decisions.append(dict(tr,action='unresolved_continuity'));continue
            # Never reassign a slot if that track is already represented by a same-team
            # observed point in many of the anchors. This catches missed direct IoU matches.
            near=Counter()
            for i in tr['valid_frames']:
                p=audit[i]['selected_carrier']
                for s,q in roster(frames[i]).items():
                    if observed(q) and q['team_id']==tr['team_id'] and dist(xy(q),p['xy_ft'])<=2:
                        near[s]+=1
            if near and near.most_common(1)[0][1]>=max(4,.25*len(tr['valid_frames'])):
                decisions.append(dict(tr,action='unresolved_possible_existing_player',near_observed_votes=dict(near)));continue
            slots=[(g,s) for g in alias if g['team_id']==tr['team_id'] for s in g['reclaimable'] if s not in taken]
            if not slots:
                # A wholly unobserved placeholder is also safe, but not ordinary long-gap fill.
                slots=[(None,s) for s in roster(frames[indices[0]]) if s not in taken and all(roster(frames[i])[s]['team_id']==tr['team_id'] and roster(frames[i])[s]['position_source'] in ('hypothetical_unanchored','unanchored') for i in indices)]
            if not slots:
                decisions.append(dict(tr,action='unresolved_no_reclaimable_slot'));continue
            g,slot=slots[0]
            if g:
                keep=g['canonical']
                # Every observed original point from the duplicate is retained verbatim in
                # canonical slot (except anonymous slot ID), never lost or overwritten.
                for i in indices:
                    src=roster(frames[i])[slot];dst=roster(new[i])[keep]
                    if observed(src):
                        if observed(dst):raise ValueError('alias observation conflict')
                        before=deepcopy(dst);q=deepcopy(src);q['player_id']=keep
                        q['alias_transferred_from']=slot;q['recovery_identity_kind']='same_raw_track_alias_transfer'
                        # Do not connect an old slot break blindly.
                        q['break_before']=i==indices[0] or bool(src.get('source_break_before')) or dist(xy(q),xy(roster(new[i-1])[keep]))>2+35*(times[i]-times[i-1])/1000
                        new[i]['players'][next(j for j,p in enumerate(new[i]['players']) if p['player_id']==keep)]=q
                        changes.append({'frame_index':i,'player_id':keep,'reason':'alias_observation_transferred','before':before,'after':deepcopy(q)})
            fill_slot(new,indices,slot,tr,cand,changes)
            bindings[(shot,tr['track_id'])]=slot;taken.add(slot)
            decisions.append(dict(tr,action='reclaimed_duplicate_slot' if g else 'filled_unanchored_slot',slot=slot,alias_group=g,anchor_count=len(cand),direct_carrier_anchors=ng,anchor_start=min(cand),anchor_end=max(cand)))
        report.append({'shot_id':shot,'alias_groups':alias,'team_profile':profile_audit,'track_decisions':decisions})
    # Correct ball's holder metadata ONLY if recovered person slot is actually colocated.
    # Keep all E4 ball coordinates unchanged; a mismatch is unresolved rather than reassigned.
    for i,f in enumerate(new):
        p=audit[i]['selected_carrier']
        if p is None:continue
        slot=bindings.get((f['shot_id'],p['track_id']))
        r=roster(f).get(slot) if slot else None
        ball=f['ball']
        original=ball.get('holder_slot_hypothesis')
        ball['e4_holder_slot_hypothesis']=original
        ball['holder_slot_hypothesis']=slot if r and dist(xy(r),[ball['x'],ball['y']])<=4 else None
        ball['carrier_roster_match']='matched' if ball['holder_slot_hypothesis'] else 'unresolved'
        ball['carrier_roster_distance_ft']=dist(xy(r),[ball['x'],ball['y']]) if r else None
    out['kind']='video-ball-reverse-roster-recovery-e5-1.0';out['scope']='experimental_display_hypothesis_not_validated'
    out['policy'].update(use_for_tactical_evidence=False,accuracy_validated=False,player_policy='recover_carrier_into_duplicate_or_unanchored_slot_only')
    out['e4_summary']=deepcopy(out['summary'])
    out['e4_shots']=deepcopy(out.get('shots',[]))
    for sh in out.get('shots',[]):
        a=sh['start_frame_index'];b=sh['end_frame_index']
        sh['e5_display_position_source_counts']=dict(Counter(p['position_source'] for f in new[a:b+1] for p in f['players']))
        sh['e5_roster_recovery_policy']='anonymous_carrier_reassignment_subject_to_review'
    # Validate cardinality, bounds and every original observed ground point survives
    # in its original or same-team alias slot.
    for i,(a,b) in enumerate(zip(frames,new)):
        if set(roster(a))!=set(roster(b)) or sorted(Counter(q['team_id'] for q in b['players']).values())!=[5,5]:raise ValueError('roster cardinality')
        for p in a['players']:
            if observed(p) and not any(q['team_id']==p['team_id'] and observed(q) and xy(q)==xy(p) and q['anchor_refs']==p['anchor_refs'] for q in b['players']):raise ValueError('original observed position lost')
        for p in b['players']:
            if not (0<=p['x']<=94 and 0<=p['y']<=50):raise ValueError('court bounds')
        if [a['ball']['x'],a['ball']['y']]!=[b['ball']['x'],b['ball']['y']]:raise ValueError('ball coordinate modified')
    out['summary'].update(reverse_recovery_changes=len(changes),position_source_counts=dict(Counter(p['position_source'] for f in new for p in f['players'])),
                          carrier_roster_matched_frames=sum(f['ball'].get('carrier_roster_match')=='matched' for f in new),
                          carrier_roster_unresolved_frames=sum(f['ball'].get('carrier_roster_match')=='unresolved' for f in new),
                          accuracy_validated=False)
    return out,report,changes
