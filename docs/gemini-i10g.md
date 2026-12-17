# I10G: Gemini API migration (local integrated website)

Evidentiary scope does not change. The existing video and S2 endpoints now use the
Google Gemini Developer API (generateContent, structured JSON). Existing videos,
tracking JSON, evidence hashes, I9B repair hypotheses, offline prompts and saved
reports remain intact. Named tactical recognition remains blocked for inadequate
video evidence. Schema/reference checks are not semantic accuracy checks.

## Configuration and consent

Use https://aistudio.google.com/api-keys to obtain a key for an eligible Google
Cloud project. Keep the key in the repository-root .env (ignored by git).
Add GEMINI_API_KEY and GEMINI_MODEL; default model gemini-4-hydrogen is listed
with free-tier access and structured output support at authoring time (2026-12-17).
Availability and actual limits vary by project. Choose an available structured
output model in AI Studio if necessary. No new Python SDK is needed.

The process environment overrides .env. Only GEMINI_API_KEY and GEMINI_MODEL
are read as provider settings. Old OPENAI_* settings are ignored. No automatic
fallback, key pool, retry, or billing configuration is implemented. The config is
loaded on each request: legitimate manual credential changes apply to subsequent
requests; reload the browser to refresh status. Completed results may be cached
for a given model/evidence/prompt version in the server process. Reopening a
cached clip is not a credential test. Restart the server if you need to test a
legitimately changed key on the same clip.

Gemini Developer API quotas apply per project, not key. Do not create or rotate
credentials/accounts to circumvent service limits. On 429 the frontend shows a
quota/limit message; wait for the permitted reset or use an approved tier.
Do not enable billing if you intend to stay on the free tier; this app does not
guarantee free use and does not query billing settings.

Before any live request, verify rights and Google terms. Unpaid services can
use inputs and outputs to improve products and may involve human review.
Do not submit personal, sensitive, or confidential data. The API request
excludes the video, original clip ID, source hashes and original absolute
source window. For S2, player names are removed, player identifiers and
citation IDs are aliased, and source timestamps/moment indices removed. S2
aliases are mapped to original evidence references only on the server. This
minimization is not a guarantee of irreversible anonymization or permission.
The local evidence JSON is unchanged; the copy-prompt and offline downloads
are local-only until a user shares them elsewhere.

## API contract

- GET /api/llm/status and existing evidence GET only read local files.
- POST /api/llm/analyze now requires exactly {"clip_id": "...", "consent": true}.
- POST /api/video-analysis/review still requires clip_id, input_evidence_sha256,
  and consent=true. No browser prompt, key or URL is accepted.
- Provider reports "gemini"; the existing response structure is preserved.
- I10G-R1: default Hydrogen uses LOW thinking and a 16384-token generation ceiling; custom models retain 6000 with model-default thinking. One call, no redirect, no automatic retry.
- Incomplete, blocked, non-text, unverifiable or invalid structured responses
  are rejected. 429 is quota_exhausted; upstream error bodies are not exposed. R1 displays allowlisted finish/block reasons and safe numerical usage counts on failure, never raw output or thought content.
- Only after successful validation can the video observation review be saved
  via "下載 Gemini 解讀 JSON". The output does not contain the credential.
  It still contains the local clip ID and evidence digest; share only if permitted.
- No live Google requests in automated tests.

References:
https://ai.google.dev/gemini-api/docs/rate-limits
https://ai.google.dev/gemini-api/docs/pricing
https://ai.google.dev/gemini-api/docs/api-key
https://ai.google.dev/gemini-api/docs/terms
https://developers.google.com/terms
https://ai.google.dev/api/generate-content
https://aistudio.google.com/docs/models/gemini-4-hydrogen
