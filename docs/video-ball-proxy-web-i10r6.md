# I10R6 — integrated full-video segment 10+1 replay

The accepted I10R5 00:08–00:14 segment has 180 frames; 56 selected image-to-
court-plane proxy anchors, 56 interpolated frames, 12 backward holds, 56
forward holds. R4 player arrays retained verbatim. No true 3D ball or
geometric accuracy validation. The last 1.87 seconds hold the final anchor.

## Web integration and new imports

- The existing /api/video-full-roster/<clip_id> route is unchanged in meaning
  and returns the R4 numeric roster/center icon.
- /api/video-ball-proxy/<clip_id> is an additional same-origin, loopback-only
  route. It invokes the already tested R5 verified builder under the roster
  lock and checks all receipt hashes. It never writes to the input or sends
  coordinates to an LLM. A valid zero-anchor result still exposes the
  explicitly hypothetical center icon; a missing prerequisite or rejected
  response falls back to R4, with an explicit status. If both fail the raw
  replay is usable and retry remains available.
- Import UI already selects the new clip after a successful full-video
  import. Each selected full-video clip now automatically requests the
  reconstruction, including newly imported MP4/authorized YouTube ranges.
  SR/Shorts are not a target; no auto request made for other source types.
  Calculation is on selection, not performed during download/GPU inference;
  no persistent derived cache or new import gate. Re-select to recalculate.
- Client validates the exact R4 player layer against the original clip and
  verifies R5 source shape, selected audit anchors, per-shot chain structure,
  interpolation, nearest endpoint holds, discontinuities and counts.
  No identity across cuts, no real ball observation, z remains null.
- Solid orange ball = planar proxy, translucent/dashed = interpolation,
  hollow = endpoint hold or no observations. Trail only joins supported
  adjacent samples in the same shot and chain, over the recent trail window.
  Original player IDs/hit testing, all local tactical reports and evidence
  remain on the observation view. Switch back for raw court hit testing.
- Download button exports complete 10+1 display-only JSON (R5 or explicitly
  labelled R4 fallback). Not a replacement for the original tracking JSON.
- No new Gemini requests, model downloads, or GPU work for this QA.

## Acceptance

Use the existing accepted full-video segment, plus synthetic tests; no
fresh download. Python tests verify the existing 8 I10R5 checks plus a real
loopback route test, R4 regressions and the old read-only route. API bytes
must match the accepted R5 SHA256 for this segment. The new JS tests consume
the actual response and raw viewer bytes, reject altered data and simulate
automatic load, fallback, toggle, download and stale request cancellation.
The local runner bundles logs, source, receipts and API samples. Test PASS
means engineering integration passes, not localization accuracy. Afterwards
restart the existing isolated web workspace, manually inspect projection at
0.4–4.1 s, end hold, raw toggle, local text, downloaded JSON. Do not generate
a Gemini review. No Shorts manual test.
