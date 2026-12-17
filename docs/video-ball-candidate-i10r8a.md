# I10R8A — offline court-ball candidate recovery

## Previous accepted result

I10R7UX engineering acceptance passed (Python, JS and pip check, mock only).
R5 supports 112/180 frames (56 projection / 56 interpolation); 68 frames
hold endpoints. R7 RTS image smoothing selects 102 raw image anchors, adding
38 in-between image points; 40 frames are missing. 35 raw image anchors were
out-of-court under R5 direct projection. These counts are not accuracy scores.

## Candidate algorithm

No new detector run, training, model download, source acquisition, Gemini,
or Shorts. Use the same verified full-video segment result and genuine
legacy person boxes. Reproduce R5/R7 from their verified source hashes.
Existing R5 projection/interpolation coordinates, all 10 reconstructed player
slots and all original observations remain unchanged. An isolated candidate
JSON retains the R5 ball for comparison per frame.

On R5 unsupported frames with an accepted frame calibration and a valid R7
RTS pixel center:
1. Try the filtered image point directly in the original homography. Retain
   only in-court values that satisfy a coherent consecutive run and adjacent
   R5 compatibility.
2. When the projection lies outside court, check the ball relative to a
   nearby detected person box and match the box's projected bottom center
   to a unique *currently observed* roster slot. Reject ambiguous boxes,
   unmatched or ambiguous slots, and unobserved/held player slots. Use the
   player's mapped floor position only as a proximity candidate. This is not
   a measurement of the basketball's floor position or a possession label.
3. Require consecutive same-source, same-chain runs; for body candidates
   require the same nearby slot, min 3 frames and 2 actual image anchors.
   For RTS-plane candidates require min 2 frames and 1 image anchor. Enforce
   provisional 120 ft/s, 450 ms compatibility checks to nearby R5 anchors
   and reject conflicting candidate runs; never bridge cuts.
4. Unresolved frames hold the nearest supported/candidate coordinate within
   the same shot, or use the center if none exist. They remain explicitly
   classified as holds, not new supported frames. No fabricated free flight.

The thresholds (person box confidence .45, min height 15 px, normalized box
ranking margin .15, slot distance 4 ft, slot margin 1.25 ft) are conservative
engineering starting values, not tuned. High/airborne ball position, camera
motion, homography errors, role ambiguity and detector misses can still make
the result poor. No 3D position or ball truth, no guarantee of new accepted
candidates. No new detections. The next phase may require a focused detector
or manual ground-truth measurement. Candidate counts alone cannot choose
a better model.

## Local verification

Run the delivered script from the existing repository after applying the
patch. It runs synthetic and previous R5 fixtures, one verified real-segment
regression, and exports numeric comparison JSON, summary, and standalone HTML.
All QA is offline. Engineering acceptance requires exact R5 SHA (known clip),
180-frame timeline, unchanged R5 supported coordinates and player arrays,
numeric 10+1 counts and successful tests. New candidate counts may be zero.

Open the generated `segment_ball_comparison.html` locally; choose the
printed **裁切 segment.mp4** (not the full video); scrubbing draws the white raw
ball ring, gold RTS ring and green matched box. Compare the original and
candidate court panels; jump to newly accepted frames. Evaluate especially
the final ~1.9 s. The HTML has no network calls and is not the production UI.
For exact correctness, eventually label actual video frames independently;
a coverage improvement is not a localization accuracy improvement.

Upload the generated ZIP and optionally a screenshot of the comparison.
Do not integrate R8A into production or H-* tactical evidence before review.
The existing R7UX right panel remains basketball-only; no technical audit
is added to the audience-facing interface. Gemini remains opt-in.
