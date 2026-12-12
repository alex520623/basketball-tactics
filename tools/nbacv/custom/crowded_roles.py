"""Remove a non-player track only when one cluster holds more than five people at once.

A team has at most five players on court. When a cluster exceeds that, the
upstream referee score (p_ref) of the tracks present in those frames is
compared. A track is excluded only when it is present in most crowded frames
and its p_ref clearly exceeds every other track there. Otherwise nothing is
removed and the crowded frames stay visible in the QA report.
"""

from collections import Counter, defaultdict


TEAM_LIMIT = 5
P_REF_MARGIN = 0.2
MIN_PRESENCE = 0.8


def crowded_frames(accepted, teams, team):
    counts = Counter(frame for tid, rows in accepted.items() if teams[tid] == team for frame, _, _ in rows)
    return sorted(frame for frame, count in counts.items() if count > TEAM_LIMIT)


def crowded_outliers(accepted, teams, p_ref):
    """Return [(track_id, evidence)] to exclude; `accepted` maps tid -> [(frame, xy, segment)]."""
    accepted = {tid: rows for tid, rows in accepted.items() if rows}
    excluded = []
    for team in sorted(set(teams.values())):
        while True:
            frames = crowded_frames(accepted, teams, team)
            if not frames:
                break
            wanted = set(frames)
            present = defaultdict(int)
            for tid, rows in accepted.items():
                if teams[tid] == team:
                    present[tid] = sum(frame in wanted for frame, _, _ in rows)
            present = {tid: n for tid, n in present.items() if n}
            if any(p_ref.get(tid) is None for tid in present):
                break
            ranked = sorted(present, key=lambda tid: (-p_ref[tid], tid))
            top, runner_up = ranked[0], ranked[1]
            if p_ref[top] - p_ref[runner_up] < P_REF_MARGIN or present[top] < MIN_PRESENCE * len(frames):
                break
            excluded.append((top, {"team_id": team, "p_ref": p_ref[top], "next_highest_p_ref": p_ref[runner_up],
                                   "crowded_frames": len(frames), "present_in_crowded_frames": present[top],
                                   "excluded_positions": len(accepted[top])}))
            del accepted[top]
    return excluded
