"""I4B1: local evidence for independent court landmark and cut review.

Uses the exact I3 video and existing I4A results; no detector inference,
new coordinates, or replacement exports. OpenCV is only needed for render.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path

COURT_LENGTH_CM = 2865
COURT_WIDTH_CM = 1524
RAW_FILES = ("analysis.json", "detections.json", "calib.json", "ball.json")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write(path, document):
    with Path(path).open("x", encoding="utf-8") as f:
        json.dump(document, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")


def valid_court(x, y):
    return (type(x) in (int, float) and type(y) in (int, float)
            and math.isfinite(x) and math.isfinite(y)
            and 0 <= x <= COURT_LENGTH_CM and 0 <= y <= COURT_WIDTH_CM)


def audit_raw(analysis, calibration, n):
    """Compare observed raw and smoothed court positions on the same tracks/frames."""
    per_frame = [Counter() for _ in range(n)]
    total = Counter()
    raw_points = [[] for _ in range(n)]
    for t in analysis["tracks"]:
        if t.get("role") not in ("team_0", "team_1"):
            continue
        raw = {}
        for frame, x, y in t["court_trajectory_cm"]:
            require(type(frame) is int and 0 <= frame < n and frame not in raw, "invalid raw track frame")
            raw[frame] = (x, y)
            if all(type(v) in (int,float) and math.isfinite(v) for v in (x,y)):
                raw_points[frame].append((t["track_id"],t["role"],x,y))
        seen = set()
        for frame, x, y, status, _segment in t["court_trajectory_smoothed_cm"]:
            require(type(frame) is int and 0 <= frame < n and frame not in seen, "invalid smoothed frame")
            seen.add(frame)
            if status != 0 or isinstance(status,bool) or not calibration.get(str(frame),{}).get("H"):
                continue
            smooth = "in" if valid_court(x,y) else "out"
            per_frame[frame]["smoothed_"+smooth] += 1
            total["smoothed_"+smooth] += 1
            old = raw.get(frame)
            raw_status = ("missing" if old is None else "in" if valid_court(*old) else "out")
            total[f"raw_{raw_status}_smoothed_{smooth}"] += 1
            per_frame[frame][f"raw_{raw_status}_smoothed_{smooth}"] += 1
    return dict(total), [dict(r) for r in per_frame], raw_points


def select_evidence(n, per_frame, quality_rows, scene):
    require(n >= 2 and len(per_frame) == len(quality_rows) == n, "evidence frame mismatch")
    selected = {}
    def add(i, reason):
        if reason not in selected.setdefault(i, []):
            selected[i].append(reason)
    for k in range(min(n,8)):
        add(round(k*(n-1)/(min(n,8)-1)), "uniform_time_sample")
    worst = sorted(range(n), key=lambda i: (-per_frame[i].get("smoothed_out",0),i))
    severe = []
    for i in worst:
        if per_frame[i].get("smoothed_out",0) == 0: break
        if all(abs(i-j)>=15 for j in severe):
            severe.append(i)
            add(i,"high_out_of_bounds_count")
        if len(severe)==4: break
    rejected = []
    for i in sorted(range(n),key=lambda i:(-quality_rows[i]["original_player_count"],i)):
        if not quality_rows[i]["accepted"] and all(abs(i-j)>=15 for j in rejected):
            rejected.append(i)
            add(i,"quality_screen_rejected")
        if len(rejected)==3: break
    ht, gt = scene["histogram_threshold"],scene["gray_difference_threshold"]
    require(ht > 0 and gt > 0, "invalid scene thresholds")
    scores = scene["frame_pair_scores"]
    require(len(scores)==n-1 and all(r["frame_index"]==i for i,r in enumerate(scores,1)), "invalid scene score indices")
    ranked = sorted(scores,key=lambda r:(-min(r["histogram_distance"]/ht,
                                             r["mean_abs_gray_difference"]/gt),r["frame_index"]))
    pairs = []
    for row in ranked:
        i = row["frame_index"]
        if all(abs(i-r["frame_index"])>=5 for r in pairs):
            pairs.append({**row, "joint_threshold_ratio":round(min(row["histogram_distance"]/ht,
                                                                     row["mean_abs_gray_difference"]/gt),6)})
        if len(pairs)==6: break
    return [{"frame_index":i,"selection_reasons": selected[i]} for i in sorted(selected)], pairs


def verify_source(i3, i4a):
    o = read(i3/"run_manifest.json")
    inner = read(i3/"pipeline/run_manifest.json")
    a = i4a/"candidate"
    r = read(a/"run_manifest.json")
    require(o["phase"]=="I3" and o["status"]=="passed" and inner["status"]=="passed"
            and r["phase"]=="I4A" and r["status"]=="passed", "passed I3 and I4A runs are required")
    require(o["video_sha256"]==inner["video_sha256"]==r["video_sha256"], "video provenance mismatch")
    require(sha(i3/"pipeline/tracking.json")==o["tracking_sha256"]==r["baseline_tracking_sha256"],
            "baseline tracking provenance mismatch")
    clip = (i3/o["clip_path"]).resolve()
    require(clip.is_relative_to(i3) and sha(clip)==o["clip_sha256"]==r["baseline_clip_sha256"],
            "baseline clip provenance mismatch")
    for name,key in [("quality_report.json","report_sha256"),("candidate_tracking.json","candidate_tracking_sha256"),
                     ("ball_image_observations.json","ball_image_sha256")]:
        require(sha(a/name)==r[key],f"I4A source hash mismatch: {name}")
    candidate_clip=(a/r["clip_path"]).resolve()
    require(candidate_clip.is_relative_to(a) and sha(candidate_clip)==r["clip_sha256"],"I4A clip mismatch")
    scan=i4a/"scene/scene_scan.json"
    require(sha(scan)==r["scene_scan_sha256"],"I4A scene scan hash mismatch")
    raw=(i3/"pipeline"/inner["tracker_raw_relative_dir"]).resolve()
    require(raw.is_relative_to((i3/"pipeline/tracker_raw").resolve()),"invalid raw directory")
    for name in RAW_FILES:
        require(sha(raw/name)==inner["raw_file_sha256"][name],f"raw file hash mismatch: {name}")
    video=Path(inner["video"])
    require(video.is_file() and sha(video)==o["video_sha256"],"original video missing or hash mismatch")
    tracking=read(i3/"pipeline/tracking.json")
    q=read(a/"quality_report.json")
    s=read(scan)
    n=inner["timing"]["decoded_frames"]
    require(n==len(tracking["frames"])==len(q["per_frame"])==s["frame_count"] and
            all(f["frame_index"]==i and f["t_ms"]==q["per_frame"][i]["t_ms"]
                for i,f in enumerate(tracking["frames"])), "source frame alignment mismatch")
    return o,inner,r,video,raw,tracking,q,s


def court_segments():
    """Template line locations in the project 94x50 ft court, mapped to its cm grid."""
    segs=[((0,0),(94,0)),((94,0),(94,50)),((94,50),(0,50)),((0,50),(0,0)),
          ((47,0),(47,50))]
    for x0,x1 in ((0,19),(94,75)):
        segs.extend([((x0,17),(x1,17)),((x0,33),(x1,33)),((x1,17),(x1,33))])
    # Split lines into small segments to avoid bridging a projective pole.
    for (x0,y0),(x1,y1) in segs:
        for k in range(40):
            p=k/40; q=(k+1)/40
            yield ((x0+(x1-x0)*p)*COURT_LENGTH_CM/94,(y0+(y1-y0)*p)*COURT_WIDTH_CM/50), ((x0+(x1-x0)*q)*COURT_LENGTH_CM/94,(y0+(y1-y0)*q)*COURT_WIDTH_CM/50)


def make_overlay(frame, cal, points, cv2, np):
    out=frame.copy()
    h,w=frame.shape[:2]
    H=cal.get("H")
    if H is None:
        return out, False
    try:
        inv=np.linalg.inv(np.asarray(H,dtype=np.float64))
    except (np.linalg.LinAlgError,ValueError,TypeError):
        return out,False
    if inv.shape!=(3,3) or not np.isfinite(inv).all():
        return out,False
    def project(point):
        v=inv @ np.array([*point,1.0],dtype=np.float64)
        if not np.isfinite(v).all() or abs(v[2])<1e-10:
            return None
        x,y=v[:2]/v[2]
        if not np.isfinite([x,y]).all() or max(abs(x),abs(y))>1e6:
            return None
        return (int(round(x)),int(round(y))),float(v[2])
    for p,q in court_segments():
        a,b=project(p),project(q)
        if a is None or b is None or a[1]*b[1]<=0:continue
        ok,c,d=cv2.clipLine((0,0,w,h),a[0],b[0])
        if ok:cv2.line(out,c,d,(0,255,255),2,cv2.LINE_AA)
    for tid,role,x,y in points:
        v=project((x,y))
        if v is None:continue
        px,py=v[0]
        if not (0<=px<w and 0<=py<h):continue
        color=(255,170,30) if role=="team_0" else (100,95,255)
        cv2.circle(out,(px,py),6,color,2,cv2.LINE_AA)
        cv2.putText(out,str(tid),(min(px+7,w-32),max(14,py-7)),cv2.FONT_HERSHEY_SIMPLEX,.45,color,1,cv2.LINE_AA)
    return out,True


def banner(img, text, cv2, np):
    # Banner is a separate top margin; image itself retains original dimensions.
    head=np.full((38,img.shape[1],3),20,np.uint8)
    cv2.putText(head,text,(8,25),cv2.FONT_HERSHEY_SIMPLEX,.56,(245,245,245),1,cv2.LINE_AA)
    return np.vstack([head,img])


def save_jpg(path, img, cv2):
    ok, buf=cv2.imencode(".jpg",img,[cv2.IMWRITE_JPEG_QUALITY,93])
    require(ok,"JPEG encoding failed")
    with path.open("xb") as f:f.write(buf.tobytes())


def run(i3,i4a,out):
    import cv2
    import numpy as np
    i3,i4a,out=map(lambda p:Path(p).resolve(),(i3,i4a,out))
    require(not out.exists() and not out.is_relative_to(i3) and not out.is_relative_to(i4a),
            "new evidence directory outside I3/I4A is required")
    o,inner,r,video,raw,tracking,q,s=verify_source(i3,i4a)
    n=len(tracking["frames"])
    cal=read(raw/"calib.json")
    counts,per_frame,points=audit_raw(read(raw/"analysis.json"),cal,n)
    require(counts.get("smoothed_in",0)==r["baseline"]["player_observations"],
            "raw audit does not align with I3 observations")
    samples,pairs=select_evidence(n,per_frame,q["per_frame"],s)
    wanted={v["frame_index"] for v in samples}
    wanted.update(i for x in pairs for i in (x["frame_index"]-1,x["frame_index"]))
    out.mkdir(parents=True,exist_ok=False)
    (out/"frames").mkdir()
    (out/"cut_pairs").mkdir()
    cap=cv2.VideoCapture(str(video))
    require(cap.isOpened(),"OpenCV could not open I3 MP4")
    decoded={}
    i=0
    try:
        while True:
            ok,f=cap.read()
            if not ok:break
            require(i<n and [f.shape[1],f.shape[0]]==[o["media"]["width"],o["media"]["height"]],
                    "decoded index or dimensions differ from I3")
            if i in wanted:decoded[i]=f.copy()
            i+=1
    finally:cap.release()
    require(i==n and set(decoded)==wanted and sha(video)==o["video_sha256"],"source decoding/hash mismatch")
    files={}
    def save(name,img):
        save_jpg(out/name,img,cv2)
        files[name]=sha(out/name)
    for item in samples:
        i=item["frame_index"]
        f=decoded[i]
        overlay,ok=make_overlay(f,cal.get(str(i),{}),points[i],cv2,np)
        a=f"frames/frame_{i:05d}_original.jpg"
        b=f"frames/frame_{i:05d}_compare.jpg"
        save(a,f)
        save(b,np.hstack([banner(f.copy(),f"Frame {i}: original",cv2,np),
                          banner(overlay,"Existing H inverse: template + raw tracks" if ok else "No usable H",cv2,np)]))
        item.update({"t_ms":tracking["frames"][i]["t_ms"],"original_image":a,"comparison_image":b,
                     "overlay_rendered":ok,"raw_vs_smoothed_counts":per_frame[i],
                     "quality_screen":q["per_frame"][i]})
    for item in pairs:
        i=item["frame_index"]
        name=f"cut_pairs/pair_{i:05d}.jpg"
        save(name,np.hstack([banner(decoded[i-1],f"Before: frame {i-1}",cv2,np),
                             banner(decoded[i],f"After: frame {i}",cv2,np)]))
        item["review_image"]=name
    output={"phase":"I4B1","status":"passed","classification":"visual_review_evidence_not_ground_truth",
            "video_sha256":o["video_sha256"],"source_i3_tracking_sha256":o["tracking_sha256"],
            "source_i4a_report_sha256":r["report_sha256"],"source_i4a_clip_sha256":r["clip_sha256"],
            "source_scene_sha256":r["scene_scan_sha256"],"frame_count":n,
            "dimensions":[o["media"]["width"],o["media"]["height"]],
            "raw_vs_smoothed_counts":counts,"samples":samples,"near_cut_pairs":pairs,"files_sha256":files,
            "manual_review":"pending",
            "notes":["Yellow lines: template court lines back-projected via existing H, not annotated truth.",
                     "Colored circles: reconstructed raw track locations via existing H inverse; raw tracker IDs, not independent foot annotations.",
                     "Original JPEGs have original encoded pixel dimensions; JPEG is not the original video byte stream.",
                     "Near-cut pairs are ranked by proximity to the two previous provisional thresholds, not verified cuts.",
                     "No source positions changed and no new replay export was made."]}
    write(out/"review_manifest.json",output)
    print(json.dumps({"phase":"I4B1","status":"passed","frames":n,"review_samples":len(samples),
                      "near_cut_pairs":len(pairs),"raw_vs_smoothed_counts":counts},indent=2))
    return output


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--i3-run",required=True,type=Path)
    p.add_argument("--i4a-run",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    a=p.parse_args()
    try:run(a.i3_run,a.i4a_run,a.out)
    except (ValueError,OSError,TypeError,KeyError,IndexError) as exc:
        p.exit(1,f"I4B1 review failed: {exc}\n")


if __name__=="__main__":
    main()
