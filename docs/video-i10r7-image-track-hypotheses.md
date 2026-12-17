# I10R7A/B + reconstructed tactical reasoning

## Scope
Full-video segments only; no Shorts development/testing. The accepted R5
result contained 102 pixel observations, 56 accepted planar proxies, 35
out-of-court rejections (all in the late clip), and 11 temporal rejections.
These are not accuracy measurements. Image-plane tracking can retain a
plausible moving ball even when its court-plane projection is unreasonable.

## R7A/B offline image analysis
Reproduce the original I3/I5B/R5 hashes and retain all audited image-space
measurements, including out-of-court rejections. Use same-shot short temporal
blocks, a provisional normalized speed gate and maximum-count compatible
chain, then variable-dt constant-velocity Kalman filtering + RTS smoothing.
Do not join shot cuts or interpolate gaps above 350 ms; do not extrapolate
at the edges. Keep raw pixel position/score and R5 rejection reason separately
from smoothed position, chain and source. Preserve out-of-view estimates as
missing, not clamped. The 0.30 confidence, 3 image diagonals/s speed, 350 ms,
measurement and acceleration scales are provisional engineering parameters,
not validated. Camera-motion compensation, high-res/SAHI detector, physics,
height and court projection correction are deferred. Smooth at pixel level
only; no change to accepted R6 court display and no new detections claimed.

## Tactical hypothesis change
The current R6 10+1 reconstruction is permitted as *hypothesis context*.
Every E-* observation action is unchanged. Append H-COVERAGE, up to 18
evenly indexed H-* sampled 10+1 positions, source labels, shot/time and
conservative between-sample continuity flags. Keep slot IDs separate from
raw IDs and preserve z=null. No need to upload video or every frame to Gemini.
The original 10+1 JSON remains available from the court.

Backend binds the reconstructed document to the verified import. If R5 is
unavailable, valid R4 may supply players with clearly hypothetical ball; if
neither can be verified, retain original observation-only packet. New gate
hypothesis_only allows a reasoned tactical candidate, not a confirmed tactic.
System prompt permits hypotheses such as screen, cut and transition with
conditions, alternate explanations and citations. Never assert identity,
possession, score, action event or actual trajectory from a fill alone.
Source hashes are stripped before external transmission. Real Gemini call
requires existing explicit consent; no automatic call, and no automatic retry.
Locally generated text describes spacing, nearest cross-team observed/supported
slots and ball-nearby context when meaningful; it labels hypotheses and always
retains data limitations. A model response is still schema/citation-validated,
not semantics-validated. R7 image-space estimates are not fed as court points.

QA: offline existing reference segment, compare R5 SHA, test pixel chain
and gap/cut behavior and actual evidence route, fake transport consent,
cache and citation behavior. JS tests consume actual exported evidence and
verify local level-2 text without Gemini. Inspect both JSON results and the
updated page manually. No new video download, inference or model call.
