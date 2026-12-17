# I10T1: Guaranteed local text for imported video states

User priority: give the reader useful text even when the selected clip is
incomplete or Gemini is unavailable. I10A skipped and I10B1 retained prior
1280 default; no detector, tracker, calibration, import gate, schema or LLM
provider modifications. No new download, inference, or real LLM request
in I10T1 QA.

## State and provenance

* Select a video from the existing catalogue: show an immediate Level 0
  loading diagnostic in the actual 解讀 tab. When the format-checked replay
  is available, render basic counts/time coverage from that replay, explicitly
  marked as not yet evidence-verified (no evidence IDs and no tactical claims).
* A successful, clip-bound evidence GET upgrades the result to the existing
  Level 1 description, using its explicit evidence references, coverage,
  screening, team spans and continuous segments. Additionally compare packet
  observation totals and evidence timestamp ranges against the loaded replay.
  Evidence receipt checks do not establish coordinate or tactical accuracy.
* If evidence GET fails, has mismatched digest, has mismatched counts/ranges,
  or is unavailable, retain replay-derived text; do not display the rejected
  packet or enable Gemini. If the replay itself cannot be validated, show
  Level 0 diagnosis without counts from the rejected JSON.
* If the job cannot produce a published clip, display a Level 0 diagnostic
  in import history and job feedback: failed stage, limitations, and
  actionable source/time/tracking checks. Do not create an invented clip.
* An evidence packet with no observations, if provided, renders a nonempty
  Level 0 diagnostic. Current strict importer may reject such a clip
  before publishing; the import diagnosis covers that path.
* Gemini is opt-in and remains separate. Before an explicit request the
  local report exists. No key/consent => no POST. During a request display
  local fallback in the LLM result section. A 429, HTTP error, malformed or
  incomplete JSON/review, citation rejection, or network failure leaves the
  fallback visible, clears invalid model download and resets consent. No
  automatic retry. A validated success replaces only the optional cloud
  section, not the always-present local report. The current service already
  supports a cache for valid responses. Errors do not claim zero quota
  use for a real manually requested API call.
* Clip switching invalidates old requests with the existing token and
  abort logic. Named/SportVU review routes are preserved.

## Acceptance

- Nonempty text for valid partial data, no-ball data, empty data, missing
  config, loading, evidence mismatch, network failure, failed clip and import.
- Mocked POST failures and successful validated result; no real external API.
  Explicit consent and no automatic retry. Stale GET/POST cannot overwrite
  a new selected clip. No invalid Gemini JSON may be downloaded.
- Re-run existing regression, create three offline text reports from existing
  screened I5B receipts and replay JSONs; report also contains fallback text.
  Review browser on the same local web page (no new imports needed).
- Scope: loaded application and known selected clip/job. Cannot guarantee
  a webpage when its server/browser cannot start, or actual tactical facts
  when no observation has been acquired. Level 0 is a diagnosis, not
  fabricated basketball analysis. Named-tactic gate remains blocked for
  imported video. I10T2 will add relative spacing/interaction evidence;
  I10T3 will construct timestamped hypotheses once evidence supports them.
