"""Recover directly observed foot positions without exporting predicted points."""

from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import dist


OBSERVED_WINDOW_MS = 300
UNASSIGNED_WINDOW_MS = 150
MAX_RESIDUAL_FT = 2
MIN_DETECTION_CONFIDENCE = 0.5
MIN_BOX_IOU = 0.5
DETECTION_ROUNDING_PX = .02


@dataclass(frozen=True)
class Observation:
    frame: int
    track_id: int
    team_id: str
    xy: tuple[float, float]
    segment: int
    detection_index: int
    method: str


def box_iou(a, b):
    width = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    intersection = width * height
    if not intersection:
        return 0
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return intersection / (area_a + area_b - intersection)


def same_detection(a, b):
    # The tracker writes the detector's box rounded to two decimal places.
    return all(abs(x - y) <= DETECTION_ROUNDING_PX for x, y in zip(a[:4], b[:4]))


def project_detection(matrix, box):
    x, y = (box[0] + box[2]) / 2, box[3]
    denominator = matrix[2][0] * x + matrix[2][1] * y + matrix[2][2]
    if abs(denominator) < 1e-12:
        return None
    return tuple((row[0] * x + row[1] * y + row[2]) / denominator for row in matrix[:2])


def recovery_candidates(track, raw_boxes, accepted, team, detections, timestamps, calibration, occupied, to_feet):
    """Find source detections for gaps in this already established track."""
    tid = track["track_id"]
    raw_positions = {f: (x, y) for f, x, y in track["court_trajectory_cm"]}
    accepted_by_frame = {f: (xy, segment) for f, xy, segment in accepted}
    anchors = sorted(accepted_by_frame)
    for frame, _, _, status, segment in track["court_trajectory_smoothed_cm"]:
        if frame in accepted_by_frame or not 0 <= frame < len(timestamps):
            continue
        record = calibration.get(str(frame), {})
        matrix = record.get("H")
        if not matrix:
            continue
        people = detections[frame]["persons"]
        own_box = raw_boxes.get(frame)
        raw = raw_positions.get(frame)
        direct_xy = to_feet(*raw) if raw else None
        if own_box is not None:
            matches = [i for i, box in enumerate(people) if same_detection(own_box, box)]
            if direct_xy is None or len(matches) != 1 or any(other != tid and same_detection(own_box, box)
                                                             for other, box in occupied[frame]):
                continue
            if status == 0:
                # Smoothing can move an accepted edge point outside the court.
                yield Observation(frame, tid, team, direct_xy, segment, matches[0], "accepted_raw_edge")
                continue
        if status != 1 or record.get("source", "fit") != "fit":
            continue
        next_anchor = bisect_left(anchors, frame)
        if not 0 < next_anchor < len(anchors):
            continue
        before, after = anchors[next_anchor - 1], anchors[next_anchor]
        start, start_segment = accepted_by_frame[before]
        end, end_segment = accepted_by_frame[after]
        elapsed = timestamps[after] - timestamps[before]
        if start_segment != segment or end_segment != segment or elapsed > OBSERVED_WINDOW_MS:
            continue
        fraction = (timestamps[frame] - timestamps[before]) / elapsed
        reference = tuple(a + fraction * (b - a) for a, b in zip(start, end))
        if own_box is not None:
            if dist(direct_xy, reference) <= MAX_RESIDUAL_FT:
                yield Observation(frame, tid, team, direct_xy, segment, matches[0], "matched_raw_detection")
            continue
        # The tracker missed this frame. Look for a unique unassigned detection
        # compatible with both adjacent image boxes and the court observations.
        if elapsed > UNASSIGNED_WINDOW_MS or after - before > 3 or before not in raw_boxes or after not in raw_boxes:
            continue
        candidates = []
        for i, box in enumerate(people):
            if (box[4] < MIN_DETECTION_CONFIDENCE or box_iou(box, raw_boxes[before]) < MIN_BOX_IOU
                    or box_iou(box, raw_boxes[after]) < MIN_BOX_IOU
                    or any(box_iou(box, used) >= MIN_BOX_IOU for _, used in occupied[frame])):
                continue
            projected = project_detection(matrix, box)
            xy = to_feet(*projected) if projected is not None else None
            if xy is not None and dist(xy, reference) <= MAX_RESIDUAL_FT:
                candidates.append(Observation(frame, tid, team, xy, segment, i, "unique_unassigned_detection"))
        if len(candidates) == 1:
            yield candidates[0]


def recover_observations(tracks, accepted, teams, raw_tracks, detections, timestamps, calibration, to_feet):
    current = defaultdict(Counter)
    occupied = defaultdict(list)
    raw_by_track = {}
    for track in raw_tracks:
        tid = track["track_id"]
        raw_by_track[tid] = dict(zip(track["frames"], track["boxes"], strict=True))
        for frame, box in raw_by_track[tid].items():
            occupied[frame].append((tid, box))
    for tid, rows in accepted.items():
        for frame, _, _ in rows:
            current[frame][teams[tid]] += 1
    by_frame = defaultdict(list)
    # Keep legacy anonymous IDs stable. Repair gaps only in already exported tracks.
    for track in tracks:
        tid = track["track_id"]
        if accepted.get(tid) and tid in raw_by_track:
            for candidate in recovery_candidates(track, raw_by_track[tid], accepted[tid], teams[tid],
                                                 detections, timestamps, calibration, occupied, to_feet):
                by_frame[candidate.frame].append(candidate)
    restored = defaultdict(list)
    for frame, candidates in by_frame.items():
        detection_claims = Counter(c.detection_index for c in candidates)
        unique = [c for c in candidates if detection_claims[c.detection_index] == 1]
        proposed = current[frame] + Counter(c.team_id for c in unique)
        if sum(proposed.values()) <= 10 and max(proposed.values(), default=0) <= 5:
            for candidate in unique:
                restored[candidate.track_id].append(candidate)
    return restored
