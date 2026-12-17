# I10R3–I10R4 — full-video segment numeric 10+1 display

## Scope and evidence

Only authorized YouTube full-video segments and local MP4 segments are in
scope for new reconstruction. Use the accepted 00:08–00:14 segment for QA.
The older Shorts catalog/import code is not removed, but is not a test target
or supported by the new full-roster mode. Existing I10T1 observation text,
Gemini opt-in behavior and raw replay remain unchanged. No new media download,
GPU inference or real LLM call is needed.

I10R1–R2 local delivery passed 17 tests. The landscape 180-frame segment
retained 707/780 (90.64%) original accepted observations, giving 1800/1800
numeric player slots; only 707/1800 (39.28%) are assigned observed positions.
The remaining 1093 positions are estimates (133 linear, 664 backward,
296 forward). Ball has zero observed court-coordinate frames.

## R3 — complete display sidecar

Recompute R1/R2 from a verified existing I5B receipt with its input hashes.
Generate a separately scoped JSON (kind video-full-roster-display-1.0.0).
Never replace an existing numeric player coordinate or alter its provenance.
For a shot/slot with no observations, assign a single static neutral grid
position by deterministic maximin spacing against medians of observed slots
and other placeholders; not a basketball formation, location inference,
defensive role, or movement hypothesis. Never bridge cut boundaries.
Mark each point hypothetical_unanchored and leave anchor refs empty.

The current screened source has no court ball. Use a static center icon
(47,25 ft), z=null, hypothetical_ball, empty anchor refs and break_before=true
at every frame. This is not a ball observation, tracking result, possession,
or pass trajectory. Keeping the ball fixed avoids fabricating motion.
The summary separately counts observed, interpolation, endpoint extension,
blocked hold, unanchored placeholders, placeholder ball and numeric coverage.
"100% 10+1" measures only numeric completeness, not tracking accuracy.

## R4 — integrated local page

An explicit "完整陣容 10+1" button is shown only for full-video segments.
It requests the published, clip-bound verified result from a loopback-only,
same-origin endpoint; no request for an arbitrary filesystem path and no
real external API. The original loaded clip is never mutated. The browser
validates source SHA, timeline, order, 10 unique slots, exact anchored
coordinates, linear endpoints and placeholder provenance before enabling
the mode. A new selection aborts stale requests. An invalid or oversized
result leaves original playback available. The existing 10 MiB JSON
response guard can require a shorter selected interval.

The court switches rather than stacking original detections on reconstructed
slots. Observed coordinates are solid, interpolated/held coordinates are
semi-transparent/dashed, never-observed slots hollow, and the ball explicitly
labelled "球未觀測". Trail lines only cover a recent window (at most 3 seconds),
break at discontinuities and exclude placeholder and blocked-hold paths.
In this mode court hit-testing on original IDs is disabled; the right-side
player list and local tactical review continue to describe original evidence.
Switch back to raw view to select observed players. The downloadable
display JSON is distinct from the LLM evidence file; no new tactical claim
or automatic Gemini call is enabled.

## QA

Test the new Python completion fixtures and locally seeded full-segment
loopback route; verify the route refuses inappropriate requests and
tampered data and does not alter observation bytes. Test the JS validator
with synthetic fixtures. Re-run I10R1/R2 unit tests, export the real segment
and compare base_reconstruction_sha256 with the previous delivered base.
The runner collects the source, summary, JSON, logs, input receipt and seal
in one ZIP. No Shorts tests or media imports are required.
Then manually open the isolated full-video workspace, switch to 10+1,
scrub/play, show raw again, and capture screenshot. Do not click Gemini
generation. Position accuracy and true player identity remain unvalidated.
