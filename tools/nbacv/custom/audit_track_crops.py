import argparse
import json
import csv
from pathlib import Path
import cv2
import numpy as np

def load_json(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )

def main(args):
    root = Path(args.input_dir)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    tracks = load_json(root / "tracks.json")
    analysis = load_json(root / "analysis.json")
    summaries = {
        int(t["track_id"]): t
        for t in analysis["tracks"]
    }
    cap = cv2.VideoCapture(args.video)
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frames.append(frame)
    cap.release()
    if not frames:
        raise RuntimeError("No video frames decoded")
    rows = []
    sheets = []
    for track in sorted(
        tracks, key=lambda t: t["track_id"]
    ):
        tid = int(track["track_id"])
        summary = summaries.get(tid, {})
        role = summary.get("role", "unknown")
        indices = track["frames"]
        boxes = track["boxes"]
        if not indices:
            continue
        sample_indices = np.unique(
            np.linspace(
                0,
                len(indices) - 1,
                min(args.samples, len(indices)),
                dtype=int
            )
        )
        tile_w = 120
        tile_h = 180
        label_w = 160
        sheet = np.full(
            (
                tile_h,
                label_w + tile_w * args.samples,
                3
            ),
            245,
            dtype=np.uint8
        )
        labels = [
            f"Track: {tid}",
            f"Role: {role}",
            f"Frames: {len(indices)}",
            f"Start: {indices[0]}",
            f"End: {indices[-1]}"
        ]
        for i, label in enumerate(labels):
            cv2.putText(
                sheet, label,
                (8, 24 + i * 25),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45, (0, 0, 0), 1,
                cv2.LINE_AA
            )
        for column, k in enumerate(sample_indices):
            frame_index = int(indices[k])
            if not 0 <= frame_index < len(frames):
                continue
            image = frames[frame_index]
            h, w = image.shape[:2]
            x1, y1, x2, y2 = boxes[k]
            x1 = max(0, int(x1))
            y1 = max(0, int(y1))
            x2 = min(w, int(np.ceil(x2)))
            y2 = min(h, int(np.ceil(y2)))
            crop = image[y1:y2, x1:x2]
            if crop.size == 0:
                continue
            scale = min(
                (tile_w - 8) / crop.shape[1],
                (tile_h - 30) / crop.shape[0]
            )
            crop = cv2.resize(
                crop,
                (
                    max(1, int(crop.shape[1] * scale)),
                    max(1, int(crop.shape[0] * scale))
                )
            )
            offset = label_w + column * tile_w
            ox = offset + (
                tile_w - crop.shape[1]
            ) // 2
            sheet[
                0:crop.shape[0],
                ox:ox + crop.shape[1]
            ] = crop
            cv2.putText(
                sheet,
                f"Frame {frame_index}",
                (offset + 5, tile_h - 10),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45, (0, 0, 0), 1,
                cv2.LINE_AA
            )
        sheets.append(sheet)
        rows.append({
            "track_id": tid,
            "predicted_role": role,
            "role_confidence": summary.get(
                "role_confidence"
            ),
            "n_frames": len(indices),
            "first_frame": indices[0],
            "last_frame": indices[-1],
            "manual_role": "",
            "identity_switch": "",
            "notes": ""
        })
    # Eight tracklets per contact sheet
    for start in range(0, len(sheets), 8):
        page = np.vstack(sheets[start:start + 8])
        path = output / (
            f"contact_sheet_{start // 8 + 1:02d}.jpg"
        )
        if not cv2.imwrite(str(path), page):
            raise IOError(f"Cannot write {path}")
    if rows:
        with (output / "track_audit.csv").open(
            "w",
            encoding="utf-8-sig",
            newline=""
        ) as file:
            writer = csv.DictWriter(
                file,
                fieldnames=list(rows[0].keys())
            )
            writer.writeheader()
            writer.writerows(rows)
    print("=== TRACK AUDIT COMPLETE ===")
    print("Decoded frames:", len(frames))
    print("Tracklets:", len(rows))
    print("Output:", output)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", required=True)
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--samples", type=int, default=10)
    main(parser.parse_args())
