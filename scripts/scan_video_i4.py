"""Local-only scene-change candidate scan, run with the existing nbacv Python.

This is a heuristic image difference measure, not a verified shot detector.
No network, no model inference, no rewriting of the input MP4.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def descriptor(frame):
    small = cv2.resize(frame, (96, 96), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256])
    hist = cv2.normalize(hist, None, alpha=1, norm_type=cv2.NORM_L1)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
    return hist, gray


def thumbnail(frame, index, width=260, height=340):
    h, w = frame.shape[:2]
    scale = min(width/w, (height-28)/h)
    resized = cv2.resize(frame, (max(1, int(w*scale)), max(1, int(h*scale))),
                         interpolation=cv2.INTER_AREA)
    canvas = np.full((height, width, 3), 25, np.uint8)
    y, x = (height-28-resized.shape[0])//2, (width-resized.shape[1])//2
    canvas[y:y+resized.shape[0], x:x+resized.shape[1]] = resized
    cv2.putText(canvas, f"frame {index}", (8, height-7), cv2.FONT_HERSHEY_SIMPLEX,
                .55, (255,255,255), 1, cv2.LINE_AA)
    return canvas


def scan(video, out, *, expected_sha256, expected_frames, hist_threshold=.45, pixel_threshold=.18):
    video, out = Path(video), Path(out)
    if not (0 < hist_threshold <= 1 and 0 < pixel_threshold <= 1 and expected_frames > 0):
        raise ValueError("invalid scan parameters")
    if sha256_file(video) != expected_sha256:
        raise ValueError("video differs from I3 source SHA-256")
    out.mkdir(parents=True, exist_ok=False)
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        cap.release()
        raise ValueError("OpenCV could not read the same MP4")
    candidates, scores, sheets = [], [], []
    previous = None
    previous_frame = None
    dimensions = None
    index = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if index >= expected_frames:
                raise ValueError("OpenCV decoded more frames than FFprobe; cannot align scan")
            height, width = frame.shape[:2]
            if dimensions is None:
                dimensions = [width, height]
            if dimensions != [width, height]:
                raise ValueError("decoded dimensions changed within source video")
            hist, gray = descriptor(frame)
            if previous is not None:
                distance = float(cv2.compareHist(previous[0], hist, cv2.HISTCMP_BHATTACHARYYA))
                difference = float(np.mean(np.abs(previous[1] - gray)))
                candidate = distance >= hist_threshold and difference >= pixel_threshold
                scores.append({"frame_index": index, "histogram_distance": round(distance, 6),
                               "mean_abs_gray_difference": round(difference, 6),
                               "candidate": bool(candidate)})
                if candidate:
                    candidates.append(index)
                    if len(sheets) < 20:
                        image = np.concatenate([thumbnail(previous_frame, index-1), thumbnail(frame, index)], axis=1)
                        ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 88])
                        if not ok:
                            raise ValueError("failed to create scene review image")
                        name = f"cut_candidate_{index:05d}.jpg"
                        (out / name).write_bytes(encoded.tobytes())
                        sheets.append(name)
            previous = hist, gray
            previous_frame = frame
            index += 1
    finally:
        cap.release()
    if index != expected_frames:
        raise ValueError(f"decoded frame mismatch: OpenCV {index}, expected {expected_frames}")
    if sha256_file(video) != expected_sha256:
        raise ValueError("source video changed during scan")
    receipt = {"method": "adjacent_hsv_histogram_and_gray_difference_v1",
               "classification": "unverified_scene_change_candidates",
               "frame_count": index, "decoded_dimensions": dimensions,
               "video_sha256": expected_sha256,
               "histogram_threshold": hist_threshold, "gray_difference_threshold": pixel_threshold,
               "candidate_frame_indices": candidates, "review_images": sheets,
               "frame_pair_scores": scores,
               "warning": "Heuristic only: fast pans, flashes, overlays and transitions may be false positives or missed."}
    with (out / "scene_scan.json").open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    print(f"Decoded {index} frames; {len(candidates)} unverified cut candidates")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--expected-frames", type=int, required=True)
    parser.add_argument("--hist-threshold", type=float, default=.45)
    parser.add_argument("--pixel-threshold", type=float, default=.18)
    args = parser.parse_args()
    try:
        scan(args.video, args.out, expected_sha256=args.expected_sha256, expected_frames=args.expected_frames,
             hist_threshold=args.hist_threshold, pixel_threshold=args.pixel_threshold)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Scene scan failed: {exc}\n")


if __name__ == "__main__":
    main()
