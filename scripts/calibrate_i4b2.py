"""I4B2: fit an independent annotated court-line reference on a single frame.
Do not propagate or change player coordinates. Legacy OpenCV/NumPy environment.
"""
from __future__ import annotations
import argparse
from pathlib import Path
import math

from scripts.export_i4b_review import read, sha, require, write, banner, save_jpg, verify_source


def fit_lines(lines, width, height, np):
    # Normalized image->normalized court DLT, line samples constrain one coordinate each.
    rows=[]
    for line in lines:
        axis, value = line["axis"], line["value_ft"]
        require(axis in ("x","y"),"unknown line axis")
        value=value/(94 if axis=="x" else 50)
        for x,y in line["pixels"]:
            p=[x/width,y/height,1.0]
            row=([*p,0,0,0] if axis=="x" else [0,0,0,*p])+[-value*z for z in p]
            rows.append(row)
    a=np.asarray(rows,dtype=float)
    require(a.shape[0]>=8 and np.linalg.matrix_rank(a)>=8,"underdetermined calibration fit")
    _,s,vh=np.linalg.svd(a,full_matrices=True)
    require(len(s)>=8 and s[7]>1e-8,"degenerate calibration fit")
    h=np.diag([94.,50.,1.])@vh[-1].reshape(3,3)@np.diag([1/width,1/height,1.])
    norm=np.linalg.norm(h)
    require(np.isfinite(h).all() and norm>0 and np.linalg.matrix_rank(h)==3,"invalid candidate H")
    return h/norm


def line_vector(h, line, np):
    l=np.array([1,0,-line["value_ft"]] if line["axis"]=="x" else [0,1,-line["value_ft"]],dtype=float)
    v=h.T@l
    denom=math.hypot(float(v[0]),float(v[1]))
    require(denom>1e-12 and np.isfinite(v).all(),"non-finite projected line")
    return v/denom


def metrics(h, lines, np):
    rows=[]
    for line in lines:
        v=line_vector(h,line,np)
        errors=[float(abs(v@np.array([x,y,1.]))) for x,y in line["pixels"]]
        rows.append({"name":line["name"],"pixel_errors":errors,"mean_px":sum(errors)/len(errors)})
    errs=[v for row in rows for v in row["pixel_errors"]]
    return {"n":len(errs),"mean_px":sum(errs)/len(errs),"median_px":float(np.median(errs)),
            "max_px":max(errs),"lines":rows}


def oriented_prior(h_cm, fit, np):
    base=np.diag([94/2865,50/1524,1.])@np.asarray(h_cm,dtype=float)
    options=[]
    # Choose prior setup only by fit samples to avoid selecting on held-out lines.
    for flip_x in (False,True):
        for flip_y in (False,True):
            t=np.array([[-1 if flip_x else 1,0,94 if flip_x else 0],
                        [0,-1 if flip_y else 1,50 if flip_y else 0],[0,0,1]],dtype=float)
            h=t@base
            options.append((metrics(h,fit,np)["mean_px"],flip_x,flip_y,h))
    _,fx,fy,h=min(options,key=lambda o:o[0])
    return h,{"flip_x":fx,"flip_y":fy}


def draw_lines(img,h,fit,heldout,cv2,np):
    out=img.copy()
    height,width=out.shape[:2]
    for lines,color in ((fit,(0,255,255)),(heldout,(255,255,0))):
        for line in lines:
            a,b,c=line_vector(h,line,np)
            points=[]
            if abs(b)>1e-8:
                for x in (0,width-1):
                    y=-(a*x+c)/b
                    if 0<=y<height:points.append((int(x),int(round(y))))
            if abs(a)>1e-8:
                for y in (0,height-1):
                    x=-(b*y+c)/a
                    if 0<=x<width:points.append((int(round(x)),int(y)))
            if len(points)>=2:cv2.line(out,points[0],points[1],color,2,cv2.LINE_AA)
            for x,y in line["pixels"]:
                cv2.circle(out,(int(x),int(y)),5,color,-1,cv2.LINE_AA)
                cv2.circle(out,(int(x),int(y)),7,(15,15,15),1,cv2.LINE_AA)
    return out


def run(i3,i4a,review,annotation,out):
    import cv2
    import numpy as np
    i3,i4a,review,annotation,out=map(lambda p:Path(p).resolve(),(i3,i4a,review,annotation,out))
    require(not out.exists() and not out.is_relative_to(i3) and not out.is_relative_to(i4a)
            and not out.is_relative_to(review),"new output required")
    o,inner,r,video,raw,tracking,q,s=verify_source(i3,i4a)
    m=read(review/"review_manifest.json")
    a=read(annotation)
    require(a["video_sha256"]==m["video_sha256"]==o["video_sha256"] and
            a["review_manifest_sha256"]==sha(review/"review_manifest.json") and
            m["source_i4a_report_sha256"]==r["report_sha256"],"review provenance mismatch")
    ref=a["calibration_reference"]
    ip=(review/ref["image"]).resolve()
    require(ip.is_relative_to(review) and sha(ip)==ref["sha256"]==m["files_sha256"][ref["image"]],
            "reference image hash mismatch")
    require(any(x["frame_index"]==ref["frame_index"] and x["original_image"]==ref["image"] for x in m["samples"]),
            "reference frame mapping mismatch")
    img=cv2.imdecode(np.frombuffer(ip.read_bytes(),np.uint8),cv2.IMREAD_COLOR)
    require(img is not None and [img.shape[1],img.shape[0]]==a["dimensions"]==m["dimensions"],
            "image size mismatch")
    height,width=img.shape[:2]
    fit,held=ref["fit_lines"],ref["heldout_lines"]
    require(len(fit)>=4 and len(held)>=1 and not {x["name"] for x in fit}&{x["name"] for x in held},
            "fit and held-out lines must be disjoint")
    for line in fit+held:
        require(len(line["pixels"])>=2 and all(0<=x<width and 0<=y<height for x,y in line["pixels"]),
                "invalid annotation pixels")
    old=read(raw/"calib.json")[str(ref["frame_index"])]["H"]
    require(old is not None,"legacy reference H missing")
    h=fit_lines(fit,width,height,np)
    old_h,orient=oriented_prior(old,fit,np)
    prior={"fit":metrics(old_h,fit,np),"heldout":metrics(old_h,held,np),"orientation_adjustment":orient}
    candidate={"fit":metrics(h,fit,np),"heldout":metrics(h,held,np),"H_image_to_ft":h.tolist()}
    # Explicitly provisional single-frame quality decision. Never use this rule to propagate H.
    improvement=(candidate["fit"]["mean_px"]<=8 and candidate["heldout"]["mean_px"]<=15 and
                 candidate["heldout"]["mean_px"]<prior["heldout"]["mean_px"])
    out.mkdir(parents=True,exist_ok=False)
    result={"phase":"I4B2","classification":"single_frame_approximate_line_reference_not_player_ground_truth",
            "status":"completed","video_sha256":o["video_sha256"],"annotation_sha256":sha(annotation),
            "frame_index":ref["frame_index"],"reference_image_sha256":ref["sha256"],
            "orientation":ref["orientation"],"prior":prior,"candidate":candidate,
            "candidate_passes_provisional_line_check":improvement,
            "thresholds":{"fit_mean_px_max":8,"heldout_mean_px_max":15},
            "applied_to_replay":False,
            "warning":"Only one frame, approximate manually selected line centers, no independent player-position truth. No propagation or adoption."}
    jpg=out/"calibration_comparison.jpg"
    joined=np.hstack([banner(draw_lines(img,old_h,fit,held,cv2,np),"Existing H (fit-oriented)",cv2,np),
                      banner(draw_lines(img,h,fit,held,cv2,np),"Single-frame candidate",cv2,np)])
    save_jpg(jpg,joined,cv2)
    result["comparison_sha256"]=sha(jpg)
    write(out/"calibration_report.json",result)
    print("Existing heldout mean px:",prior["heldout"]["mean_px"])
    print("Candidate heldout mean px:",candidate["heldout"]["mean_px"])
    print("Provisional pass:",improvement)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("i3-run","i4a-run","review","annotation","out"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    try:run(a.i3_run,a.i4a_run,a.review,a.annotation,a.out)
    except (KeyError,ValueError,TypeError,OSError) as exc:p.exit(1,f"Calibration reference failed: {exc}\n")


if __name__=="__main__":main()
