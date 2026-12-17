# Phase I10R1–I10R2: offline anonymous roster and endpoint reconstruction

## Goal
Provide 5 fixed roster slots per estimated team, retain admissible original
observations, and reconstruct the timeline with the user's endpoint-hold and
linear-between-endpoints rules. This is an **offline display hypothesis sidecar**,
not a new replay publication, actual player re-identification, or tactical
evidence. I10T1 stays unchanged. No new download, calibration, detector,
appearance extraction, GPU inference, remote request, or Gemini quota use.

## R1: association
Work independently per estimated team and shot (candidate cut or timestamp
discontinuity). The existing screened JSON contains anonymous tracker IDs
and projected coordinates, not appearance embeddings or verified identities.
Split tracklets at absence, explicit source break and estimated team change.
Prioritize longer tracklets with deterministic ties. A slot cannot contain
overlapping tracklets. Inserting into a slot requires plausibility against
both temporal neighbors. Same raw tracker ID is a preference, not proof;
cross-ID linking is available only at capacity with a clear feasible match.
If alternatives are ambiguous, open an unused slot, or leave the observation
unassigned and audit it. Never silently change a team to make 5+5.

Provisional engineering gates: endpoint mean speed <=35 ft/s; cross-ID gap
<=1500 ms and distance <=12 ft; normalized link-cost margin >=0.15. These
are heuristic choices, not measured athlete limits, appearance matching,
confidence scores or globally optimal matching. A long same-ID gap within
one shot can still be admitted. Different slots with the same raw ID can
occur if the original tracker has a discontinuity that cannot be linked.
Five slot labels per team are stable within a shot only; a cut resets them.

## R2: time completion
Use real t_ms values, not nominal FPS.
- Observed position: retain exact projected x/y, raw ID, tracklet ID, frame and
  source break; the slot assignment is still a hypothesis.
- No preceding anchor: hold first observed coordinate (backward_fill).
- No subsequent anchor: hold last observed coordinate (forward_fill).
- Both endpoints: use time-weighted linear interpolation, including longer
  gaps. Flag endpoint spans beyond 400 ms as long-gap hypotheses, since I9A
  only assessed short gaps against tracker pseudo-targets.
- Rejected calibration within a gap or implausible mean endpoint speed:
  nearest endpoint hold, separate blocked_gap_hold provenance and a break
  at endpoint switch; never label this as observed or continuous motion.
- No anchors in a shot/slot: x/y null, unanchored. Cut resets mean no borrowing
  coordinates or identity from another shot. Retain original source break
  separately from sidecar break flags.
- Ball stays null/unavailable in R1/R2. The verified I5B source contract
  has no court-ball observations. Do not infer possession or passes.

This meets the ten-slot schema, not yet numerical 10+1 on every frame.
R3 will add separately labelled display-only hypothetical coordinates for
unanchored slots and the ball; R4 will provide an opt-in web display.
Neither should be used to unlock actual tactical claims.

## Output and metrics
The output has kind=video-roster-reconstruction-1.0.0, a distinct
scope=display_reconstruction_hypothesis_only, verified source digests,
fixed roster, per-shot assignment and provenance counts, a tracklet audit
(accepted and rejected), summary and all original frame timestamps. The
source hashes and original input files are not replaced; output must be
outside the original I5B root and may not overwrite an existing file.

numeric_player_slot_fraction = how many of 10N slots have any non-null
coordinate, NOT detection accuracy. observation_retention_fraction =
assigned original observations / original accepted observations, not the
accuracy of slot mappings. fully_positioned_player_frames counts frames
with 10 non-null player slots regardless of ball. All ball counts remain
zero. Compare the per-source counts to determine how much is filled,
how much remains unanchored and how many observations were excluded.
No synthetic coordinates are considered detection observations; no new
independent ground truth is introduced.

Inspect per-shot anchored_slots, unanchored_slots, exclusions, same
raw ID splits and cross-ID links. If coverage is too low or an obvious
ID conflict appears, revise association rather than forcing identity.
Rendering/LLM routes still use original data throughout.

## Run and acceptance
From repository root in the project Python environment:

    python -m pytest -q tests/test_video_roster_reconstruction.py
    python -m basketball_tactics.video_roster_reconstruction --i5b-root <accepted I5B root> --out <new sidecar outside I5B root>

The supplied PowerShell runner uses the two accepted Shorts and the existing
00:08–00:14 landscape clip. Synthetic QA covers actual timestamps,
leading/trailing fill, same-/cross-ID hypotheses, ambiguity, over-capacity,
cut/reset, rejected calibration, raw-ID collision, empty input, provenance,
long gaps, stable ordering and malformed input rejection. It preserves
I10T1 website/LLM behavior without starting a server or contacting Gemini.
Formal QA and actual reconstruction are run on the user's local machine.

Passing means all targeted tests and all three verified exports succeed.
It does not mean actual tracking or mapping accuracy, full numerical
10+1 coverage, or a complete tactical reconstruction.
