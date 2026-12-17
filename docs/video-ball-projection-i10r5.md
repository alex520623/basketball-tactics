# Phase I10R5 — offline ball court-plane proxy

## Scope

Only full-video selected segments, currently the verified 00:08–00:14
segment. I10R3/R4 remains the accepted web display, and its 180 frames /
10 player slots per frame stay unchanged. The import receipt reports 102
ball image-pixel observations, zero court-ball observations. This experiment
uses existing I3 outputs, no downloads, new inference, Gemini or Shorts.
Do not replace the R4 page until the new projection audit is reviewed.

## Provenance and projection

The existing I4B2 calibrate_i4b2.py oriented_prior function explicitly
converts the legacy H from image -> court centimeters to feet using
diag(94/2865, 50/1524, 1). Use the same unflipped legacy coordinate
orientation and the same convert_coordinates function as the player export.
The homography is for a plane, not a 3D airborne ball. Project the detected
image ball center onto that plane, label as ball_plane_projection; z=null.
This is a ground-plane proxy, not a validated actual ground position.
Do not estimate height, actual possession, speed, success or passes from it.

Reverify the I5B receipt, I3/I2 hashes, exact segment source and media timing.
Reproduce screened tracking and the calibration screening rows using the
original policy/cut candidates and the raw H, then reproduce the original
observed-only ball image sidecar from raw ball.json. Refuse mismatches.
No raw video or detector inference required. The original I3 raw files must
still exist at the recorded I3 run path.

## Provisional gates (not calibrated confidence or athlete limits)

- Detector confidence >= 0.30, finite and in range; no confidence -> reject.
- Approved I4A calibration screen and valid H; near-horizon or out-of-court
  projection rejected, not clipped to court boundaries.
- Use the existing R1–R4 shot boundaries; no linking across shot/camera cut.
- Group candidate anchors on valid calibration runs with maximum 450 ms
  between candidate timestamps. Within each block choose a longest
  time-ordered coherent chain, speed of plane proxy <=120 ft/s and endpoint
  spans <=450 ms; tie by summed detector confidence then stable order.
  At least two compatible anchors per chain. Other candidates rejected.
  This is a heuristic association/quality filter, not accuracy validation.
- Within a linked chain fill missing frames by time-weighted linear
  interpolation. Before/after anchors use fixed holds. Between incompatible
  or long-separated chains use nearest endpoint hold and break trajectory;
  no synthetic transit or inferred ball possession. When a shot has no
  accepted anchor, the fixed center unobserved ball remains.
- Every position has an explicit source and anchor refs; holds and center
  never have a continuous trail. All 10 original player slot records
  remain byte-for-byte equivalent as JSON values. Keep all 10+1 numeric.

## Output

New independent JSON kind video-ball-plane-proxy-1.0.0; original R4 SHA,
source hashes including raw calibration and ball, per-image observation audit
(including rejects and raw image coordinate, projection and chain), summary
and per-shot counts, complete 10+1 frames. Policy stays display-only,
use_for_tactical_evidence=false and accuracy_validated=false. All actual
court ball observation counts remain zero. Numeric completeness is not
actual position accuracy. A result with zero accepted projected anchors is
an allowed diagnostic, not a useful ball-tracking result.

## QA

Run all added synthetic unit cases and the verified real segment integration
test. Export the result into a new directory outside I5B; verify R4 input SHA
matches the earlier sealed 00:08–00:14 artifact. Check anchor count vs 102
pixel observations, rejection reasons, coherent chain counts, proxy/linear/
held/center fractions. Review the data before switching the web renderer.
No browser restart, API quota, GPU or downloads needed.
