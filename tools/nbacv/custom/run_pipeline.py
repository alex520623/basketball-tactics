"""Run the pinned upstream baseline in the isolated nbacv interpreter."""

import argparse
from pathlib import Path

from nbacv.pipeline import run_pipeline


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("video", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("detector", choices=("yolo11m.pt", "yolo11x.pt"))
    args = parser.parse_args()
    run_pipeline(str(args.video), out_dir=args.output, detector=args.detector, imgsz=1280,
                 skip_jersey=True, minimap=True)
