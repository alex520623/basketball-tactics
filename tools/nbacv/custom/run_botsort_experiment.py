import argparse
import hashlib
import inspect
import json
import shutil
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
import cv2
import numpy as np
import ultralytics
import yaml
from ultralytics.engine.results import Boxes
from ultralytics.trackers.bot_sort import BOTSORT
from nbacv.util import load_json, save_json
from nbacv.pipeline import run_pipeline

def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()

def build_tracker():
    config_path = (
        Path(ultralytics.__file__).parent
        / "cfg"
        / "trackers"
        / "botsort.yaml"
    )
    config = yaml.safe_load(
        config_path.read_text(encoding="utf-8")
    )
    config.update({
        "tracker_type": "botsort",
        "track_high_thresh": 0.5,
        "track_low_thresh": 0.3,
        "new_track_thresh": 0.5,
        "track_buffer": 25,
        "match_thresh": 0.8,
        "fuse_score": True,
        "gmc_method": "sparseOptFlow",
        "with_reid": True,
        "model": "yolo11n-cls.pt",
        "proximity_thresh": 0.5,
        "appearance_thresh": 0.8,
        "device": "cuda:0"
    })
    args = SimpleNamespace(**config)
    parameters = inspect.signature(
        BOTSORT
    ).parameters
    if "frame_rate" in parameters:
        tracker = BOTSORT(
            args=args,
            frame_rate=25
        )
    else:
        tracker = BOTSORT(args=args)
    if getattr(tracker, "encoder", None) is None:
        raise RuntimeError("ReID encoder unavailable")
    return tracker, config

def track_video(video, detections, tracker):
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError("Cannot open video")
    tracks = defaultdict(
        lambda: {
            "frames": [],
            "boxes": [],
            "confs": []
        }
    )
    processed = 0
    try:
        for expected_frame, record in enumerate(detections):
            frame_index = int(record["frame"])
            if frame_index != expected_frame:
                raise ValueError("Non-contiguous detections")
            ok, image = cap.read()
            if not ok:
                raise RuntimeError(
                    f"Missing decoded frame {frame_index}"
                )
            persons = np.asarray(
                record["persons"],
                dtype=np.float32
            ).reshape(-1, 5)
            persons = persons[
                persons[:, 4] >= 0.3
            ]
            # Original detection format:
            # x1, y1, x2, y2, confidence
            classes = np.zeros(
                (len(persons), 1),
                dtype=np.float32
            )
            detection_array = np.concatenate(
                [persons, classes],
                axis=1
            )
            boxes = Boxes(
                detection_array,
                image.shape[:2]
            )
            results = tracker.update(
                boxes, image
            )
            results = np.asarray(results)
            if results.size:
                if (
                    results.ndim != 2
                    or results.shape[1] != 8
                ):
                    raise RuntimeError(
                        f"Unexpected tracker shape: "
                        f"{results.shape}"
                    )
                frame_ids = set()
                for row in results:
                    tid = int(row[4])
                    index = int(row[7])
                    if not 0 <= index < len(persons):
                        raise ValueError(
                            "Invalid detection index"
                        )
                    if tid in frame_ids:
                        raise ValueError(
                            f"Duplicate track ID: {tid}"
                        )
                    frame_ids.add(tid)
                    # Preserve the original detection box,
                    # not the tracker-predicted box.
                    detection = persons[index]
                    track = tracks[tid]
                    track["frames"].append(
                        frame_index
                    )
                    track["boxes"].append(
                        detection[:4].round(2).tolist()
                    )
                    track["confs"].append(
                        round(float(detection[4]), 3)
                    )
            processed += 1
            if processed % 25 == 0:
                print(
                    f"Processed: {processed}/"
                    f"{len(detections)}"
                )
        extra_frame, _ = cap.read()
        if extra_frame:
            raise RuntimeError(
                "Video has more frames than detections"
            )
    finally:
        cap.release()
    result = [
        {
            "track_id": tid,
            **track
        }
        for tid, track in sorted(tracks.items())
        if len(track["frames"]) >= 5
    ]
    if not result:
        raise RuntimeError("No valid tracks")
    return result, processed

def main(args):
    source = Path(args.source)
    output = Path(args.output)
    video = Path(args.video)
    if output.exists():
        raise FileExistsError(output)
    required = [
        "detections.json",
        "calib.json",
        "ball.json"
    ]
    for name in required:
        if not (source / name).is_file():
            raise FileNotFoundError(source / name)
    detections = load_json(
        source / "detections.json"
    )
    print("=== BoT-SORT + ReID ===")
    print("Ultralytics:", ultralytics.__version__)
    tracker, config = build_tracker()
    print("ReID enabled:", config["with_reid"])
    print("Model:", config["model"])
    print("Detection frames:", len(detections))
    tracks, processed = track_video(
        video, detections, tracker
    )
    output.mkdir(parents=True)
    for name in required:
        shutil.copy2(
            source / name,
            output / name
        )
    save_json(
        tracks,
        output / "tracks_raw_botsort.json"
    )
    # Seed the original nbacv pipeline.
    # This bypasses its ByteTrack and
    # offline motion-only stitching.
    save_json(
        tracks,
        output / "tracks.json"
    )
    report = {
        "experiment": "A4_botsort_reid",
        "ultralytics_version": ultralytics.__version__,
        "detector": "yolo11x.pt",
        "tracker": "BoT-SORT",
        "offline_stitching_enabled": False,
        "tracker_config": config,
        "processed_frames": processed,
        "raw_track_count": len(tracks),
        "raw_track_positions": sum(
            len(t["frames"]) for t in tracks
        ),
        "cache_sha256": {
            name: sha256(output / name)
            for name in required
        }
    }
    save_json(
        report,
        output / "experiment_report.json"
    )
    print("Raw tracks:", len(tracks))
    print("=== Running Remaining Pipeline ===")
    result = run_pipeline(
        str(video),
        out_dir=output,
        detector="yolo11x.pt",
        imgsz=1280,
        skip_jersey=True,
        minimap=True
    )
    print("=== EXPERIMENT COMPLETE ===")
    print("Output:", result)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--video", required=True)
    main(parser.parse_args())
