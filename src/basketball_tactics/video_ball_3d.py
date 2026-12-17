"""Frozen C7R1 replay adapter. No inference or tactical confirmation."""
import copy, hashlib, json, math
from pathlib import Path


def overlay(base, paths, binding):
    if base['clip_id'] != binding['clip_id'] or any(base['source_hashes'].get(k)!=v for k,v in binding['source_hashes'].items()):
        raise ValueError('source binding mismatch')
    rows=paths['C1']
    if len(rows)!=len(base['frames']) or not rows:
        raise ValueError('frame count mismatch')
    out=copy.deepcopy(base)
    for i,(f,r) in enumerate(zip(out['frames'],rows)):
        if any(f[k]!=r[k] for k in ('frame_index','t_ms','shot_id','players')):
            raise ValueError('frame or roster mismatch')
        ids=[p['player_id'] for p in f['players']]
        if len(ids)!=10 or len(set(ids))!=10 or sorted(p['team_id'] for p in f['players'])!=['A']*5+['B']*5:
            raise ValueError('invalid roster')
        b=r['ball']; xyz=b['xyz_ft']
        if len(xyz)!=3 or any(not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<=v<=lim for v,lim in zip(xyz,(94,50,20))):
            raise ValueError('invalid ball')
        risk=b.get('risk_score'); weak=b.get('low_confidence')
        if risk is not None and (not isinstance(risk,(int,float)) or not math.isfinite(risk)):
            raise ValueError('invalid risk')
        f['ball']={'x':xyz[0],'y':xyz[1],'z':xyz[2], 'position_source':b['source'], 'anchor_refs':[], 'break_before':i==0 or f['shot_id']!=rows[i-1]['shot_id'] or not 0<f['t_ms']-rows[i-1]['t_ms']<=350, 'low_confidence':weak is not False or risk is None or b['source']!='joint_fit', 'risk_score':risk,'accuracy_validated':False,'tactical_event_confirmed':False,'mode_hypothesis':b.get('mode_hypothesis')}
        f['ball_status']='estimated_3d'
    out.pop('ball_diagnostics',None); out.pop('ball_image_audit',None); out['summary'].update(ball_observed_frames=0,numeric_ball_frames=len(rows),placeholder_ball_frames=0,fully_positioned_10plus1_frames=len(rows),accuracy_validated=False); out['summary'].pop('ball_position_source_counts',None); out['summary'].pop('ball_plane_proxy_anchor_frames',None); out['summary'].pop('ball_proxy_or_interpolated_frames',None); out['summary'].pop('ball_held_frames',None)
    out['kind']='video-ball-3d-replay-1.0.0'; out['scope']='display_only_not_tactical_evidence'; out['replay_3d']={'available':True,'camera':'C1','accuracy_validated':False,'paths_sha256':binding['paths_sha256']}
    return out


def build_3d_or_fallback(base, directory=None):
    directory=Path(directory) if directory else Path(__file__).with_name('c7r1_replay')
    try:
        binding=json.loads((directory/'binding.json').read_bytes()); raw=(directory/'c7r1_paths.json').read_bytes()
        if hashlib.sha256(raw).hexdigest()!=binding['paths_sha256']: raise ValueError('sidecar hash mismatch')
        return overlay(base,json.loads(raw),binding)
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as e:
        out=copy.deepcopy(base); out['replay_3d']={'available':False,'fallback':'complete_2d','reason':str(e),'accuracy_validated':False}; return out
