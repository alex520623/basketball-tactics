import argparse
import copy
import json
import shutil
from pathlib import Path
from nbacv.track import run_tracking, stitch_tracklets
from nbacv.util import load_json, save_json, video_meta
from nbacv.pipeline import run_pipeline

def summarize(tracks):
    return {
        "track_count": len(tracks),
        "total_positions": sum(
            len(t["frames"]) for t in tracks
        ),
        "track_lengths": {
            str(t["track_id"]): len(t["frames"])
            for t in tracks
        }
    }

def main(args):
    source = Path(args.source)
    output = Path(args.output)
    video = Path(args.video)
    if output.exists():
        raise FileExistsError(
            f"Experiment already exists: {output}"
        )
    required = [
        "detections.json",
        "calib.json",
        "ball.json"
    ]
    for filename in required:
        if not (source / filename).is_file():
            raise FileNotFoundError(source / filename)
    output.mkdir(parents=True)
    for filename in required:
        shutil.copy2(
            source / filename,
            output / filename
        )
    detections = load_json(
        output / "detections.json"
    )
    meta = video_meta(video)
    fps = meta["fps"]
    print("=== Tracking Ablation ===")
    print("Detection frames:", len(detections))
    print("FPS:", fps)
    # Run ByteTrack with original parameters.
    raw_tracks = run_tracking(
        detections, fps
    )
    if not raw_tracks:
        raise RuntimeError("No ByteTrack tracks")
    # Calculate a comparison without altering raw tracks.
    stitched = stitch_tracklets(
        copy.deepcopy(raw_tracks)
    )
    save_json(
        raw_tracks,
        output / "tracks_raw_bytetrack.json"
    )
    save_json(
        stitched,
        output / "tracks_stitched_reference.json"
    )
    report = {
        "experiment": "A3_no_stitch",
        "detector": "yolo11x.pt",
        "raw_bytetrack": summarize(raw_tracks),
        "stitched_reference": summarize(stitched),
        "offline_stitching_enabled": False,
        "role_classification_enabled": True
    }
    save_json(
        report,
        output / "ablation_report.json"
    )
    print("Raw ByteTrack tracks:", len(raw_tracks))
    print("Stitched tracks:", len(stitched))
    # Seed the cache using unstitched ByteTrack results.
    save_json(
        raw_tracks,
        output / "tracks.json"
    )
    print("\n=== Running Remaining Pipeline ===")
    result = run_pipeline(
        str(video),
        out_dir=output,
        detector="yolo11x.pt",
        imgsz=1280,
        skip_jersey=True,
        minimap=True
    )
    print("\n=== ABLATION COMPLETE ===")
    print("Output:", result)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--video", required=True)
    main(parser.parse_args())
