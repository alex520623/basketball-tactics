"""Production bridge for accepted E4/E5/E6 algorithms, no LLM or downloads."""
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
from .anchor import reconstruct, raw_foot_lookup
from .recover import recover, get_boxes, track_boxes, iou
from .reverse import reconcile, DIRECT, observed, roster
from .smooth import smooth_clip

HERE=Path(__file__).parent
KIND="video-ball-shot-stabilized-e6-1.0"
SCOPE="experimental_smoothed_and_synthetic_hypotheses_not_validated"
PLAYER_SOURCES={"observed","linear_interpolation","backward_fill","forward_fill","blocked_gap_hold","hypothetical_unanchored",
                "carrier_person_detection","carrier_backward_fill","carrier_forward_fill","carrier_linear_interpolation"}
BALL_SOURCES={"ball_plane_projection","ball_linear_interpolation","ball_backward_hold","ball_forward_hold","ball_blocked_gap_hold","hypothetical_ball",
              "carrier_known_box","carrier_unassigned_box","carrier_box_gap","carrier_trajectory_gap","carrier_box_extension","carrier_trajectory_extension",
              "smoothed_holder_ground_proxy","smoothed_unresolved_proxy","synthetic_shot_flight","post_shot_target_marker","e5_carrier_proxy","e5_unresolved_proxy"}

def req(ok,message):
    if not ok: raise ValueError(message)

def read(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def save(p,x): p.write_text(json.dumps(x,ensure_ascii=False,allow_nan=False),encoding="utf-8")
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1048576),b""): h.update(b)
    return h.hexdigest()

def local_process(args,timeout):
    # No cloud inference, no model downloads, no API credentials in children.
    env={k:v for k,v in os.environ.items() if not any(x in k.upper() for x in ("API_KEY","TOKEN","ANTHROPIC","OPENAI","GEMINI"))}
    env.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",YOLO_OFFLINE="true")
    return subprocess.run(args,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=timeout).returncode

def ball_source_ok(source):
    return isinstance(source,str) and (source in BALL_SOURCES or source.startswith("e3_"))

def build(root,legacy):
    from basketball_tactics.video_ball_projection import build_verified_proxy
    from basketball_tactics.video_quality import _read_valid_i3
    from basketball_tactics.video_tracking_export import tracking_from_raw
    from basketball_tactics.web_import import verify_result, verified_bytes
    receipt,_=verify_result(root)
    expected=receipt["video_sha256"]
    i3=Path(receipt["i3_run"]).resolve(strict=True)
    video=i3/"segment.mp4";req(sha(video)==expected,"source video mismatch")
    outer,inner,raw,baseline=_read_valid_i3(i3)
    req(outer["video_sha256"]==expected,"raw binding mismatch")
    base=build_verified_proxy(root)
    quality=json.loads(verified_bytes(root,receipt["outputs"]["quality_report"],"screened/quality_report.json"))
    pixels=json.loads(verified_bytes(root,receipt["outputs"]["ball_image_observations"],"screened/ball_image_observations.json"))
    times=[f["t_ms"] for f in baseline["frames"]]
    regen,qa=tracking_from_raw(raw,times,clip_id=baseline["clip_id"],source_video=baseline["source_video"],team0_id=inner["team0_id"])
    regen["video_start_ms"]=baseline["video_start_ms"];req(regen==baseline,"raw roster mapping mismatch")
    calib=read(raw/"calib.json");dets=read(raw/"detections.json")
    e3,audit3=reconstruct(base,pixels,quality,calib,dets,raw_foot_lookup(read(raw/"analysis.json"),qa["player_id_mapping"]))
    w,h=pixels["width"],pixels["height"]
    legacy=Path(legacy);python=legacy/".venv"/"Scripts"/"python.exe"
    weights=next((p for p in [legacy/"yolo11m.pt",legacy/"weights"/"yolo11m.pt",legacy/"models"/"yolo11m.pt",Path.cwd()/"yolo11m.pt"] if p.is_file()),None)
    with tempfile.TemporaryDirectory(prefix="courtside-e6-") as tmp:
        work=Path(tmp);roi={};roi_status="unavailable"
        targets={str(r["frame_index"]):[r["pixel_ball"]["x_px"],r["pixel_ball"]["y_px"]] for r in audit3 if r["pixel_ball"] and r["selected_holder"] is None}
        if not targets:roi_status="not_needed"
        elif weights and python.is_file():
            try:
                plan={"width":w,"height":h,"frames":len(audit3),"video_sha256":expected,"targets":targets}
                save(work/"roi.json",plan)
                req(local_process([str(python),str(HERE/"roi_recover.py"),"--video",str(video),"--weights",str(weights.resolve()),"--plan",str(work/"roi.json"),"--out",str(work/"boxes.json")],900)==0,"ROI failed")
                d=read(work/"boxes.json");req(d["video_sha256"]==expected and d["frames"]==len(audit3) and set(d["boxes"])==set(targets),"ROI mismatch")
                roi=d["boxes"];roi_status="completed"
            except Exception:roi_status="raw_only_fallback"
        e4,audit=recover(e3,audit3,dets,calib,quality,roi,w,h)
        review=[{"boxes":a["matched_players"],"t":a["t_ms"]} for a in audit3]
        frames=e4["frames"];rows=[];accepted=[];shots=[]
        for i,(f,a,d,q,r) in enumerate(zip(frames,audit,dets,quality["per_frame"],review)):
            req(i==f["frame_index"]==a["frame_index"]==int(d["frame"])==q["frame_index"] and f["t_ms"]==a["t_ms"]==q["t_ms"]==r["t"],"timeline mismatch")
            ok=q["accepted"] and q["homography_present_valid"];accepted.append(ok);shots.append(f["shot_id"])
            rows.append(get_boxes(d["persons"],roi.get(str(i),[]),r["boxes"],calib.get(str(i),{}).get("H"),w,h) if ok else [])
        req(len(rows)==len(audit),"frame mismatch")
        track_boxes(rows,times,shots,accepted)
        selected=set()
        for i,a in enumerate(audit):
            p=a["selected_carrier"]
            if p is not None and p["source"] in DIRECT:
                selected.add((shots[i],p["track_id"]))
                req(any(x["track_id"]==p["track_id"] and x["source"]==p["source"] and iou(x["bbox"],p["bbox"])>.995 for x in rows[i]),"track reproduction mismatch")
        extra=defaultdict(dict);extras=defaultdict(dict)
        for i,rs in enumerate(rows):
            for p in rs:
                k=(shots[i],p["track_id"])
                if k in selected:extra[k][i]=p;extras[i][str(p["track_id"])]=p["bbox"]
        plan={"video_sha256":expected,"dimensions":[w,h],"frames":[]}
        for i,(f,r,v) in enumerate(zip(frames,audit,review)):
            ps=roster(f);p=r["selected_carrier"]
            plan["frames"].append({"refs":{q["slot"]:q["bbox"] for q in v["boxes"] if q["slot"] in ps and observed(ps[q["slot"]])},
                "carrier":p["bbox"] if p and p["source"] in DIRECT else None,"extra":extras[i]})
        features=[{"refs":{},"extra":{},"carrier":None} for _ in frames];color_status="unavailable"
        if python.is_file():
            try:
                save(work/"colors_plan.json",plan)
                req(local_process([str(python),str(HERE/"jersey_features.py"),"--video",str(video),"--plan",str(work/"colors_plan.json"),"--out",str(work/"colors.json")],600)==0,"color extraction failed")
                d=read(work/"colors.json");req(d["video_sha256"]==expected and len(d["features"])==len(frames),"color mismatch")
                features=d["features"];color_status="completed"
            except Exception:color_status="unavailable"
        e5,decisions,_=reconcile(e4,audit,review,features,extra,{})
    bindings={}
    for d in decisions:
        for t in d["track_decisions"]:
            if t.get("action") in ("existing_slot_confirmed","reclaimed_duplicate_slot","filled_unanchored_slot") and t.get("slot"):
                k=(d["shot_id"],t["track_id"]);req(k not in bindings or bindings[k]==t["slot"],"binding conflict");bindings[k]=t["slot"]
    e6=smooth_clip(e5,audit,bindings,w,h,220,True)
    return documents(e5,e6,roi_status,color_status)

def documents(e5,e6,roi_status="fixture",color_status="fixture"):
    """Compact output: display E6; analysis same E5 coordinates before launch."""
    shot=e6["terminal_shot"];release=shot["release_frame"] if shot.get("synthetic") else len(e5["frames"])
    def compact(frames,variant):
        out={k:deepcopy(e6[k]) for k in ("kind","scope","clip_id","source_hashes","coordinate_system","video_start_ms","policy","summary")}
        out.update(variant=variant,terminal_shot={k:v for k,v in shot.items() if k!="arc"},possession_hypotheses=e6["possession_hypotheses"],integration={"roi":roi_status,"jersey_features":color_status})
        out["frames"]=[]
        for i,(f,g) in enumerate(zip(frames,e6["frames"])):
            b=f["ball"]
            players=[{k:p[k] for k in ("player_id","team_id","x","y","break_before","position_source")} for p in f["players"]]
            # The conservative coordinates are unchanged, but phase/holder comes from E6.
            ball={k:b[k] for k in ("x","y","z","break_before","position_source")}
            ball.update(ball_phase=g["ball"].get("ball_phase"),holder_slot_hypothesis=g["ball"].get("holder_slot_hypothesis"))
            # E4/E5 sources vary; keep exact raw provenance with controlled UI source.
            if variant=="analysis" and i<release:
                ball["original_position_source"]=ball["position_source"]
                ball["position_source"]="e5_carrier_proxy" if ball["holder_slot_hypothesis"] else "e5_unresolved_proxy"
            out["frames"].append({"frame_index":i,"t_ms":f["t_ms"],"shot_id":f["shot_id"],"players":players,"ball":ball})
        out["summary"]["position_source_counts"]=dict(Counter(p["position_source"] for f in out["frames"] for p in f["players"]))
        out["summary"]["ball_position_source_counts"]=dict(Counter(f["ball"]["position_source"] for f in out["frames"]))
        out["summary"]["observed_player_slot_fraction"]=out["summary"]["position_source_counts"].get("observed",0)/(len(out["frames"])*10)
        return out
    conservative=deepcopy(e5["frames"])
    for i in range(release,len(conservative)):conservative[i]["ball"]=deepcopy(e6["frames"][i]["ball"])
    return compact(e6["frames"],"display"),compact(conservative,"analysis")
