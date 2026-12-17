# I10R7UX — audience-facing tactical board and R7 QA repair

R7 offline delivery measured 102/102 selected image anchors, 35/35 rejected
court projections retained as image anchors, 38 additional RTS in-between
frames and 40 missing frames (180 total). Engineering result did NOT pass:
the test helper named http shadowed the http.client module; downstream JS
fixture files were absent. Rename helper send_http and run full QA again.
No detector or coordinate code changed.

Public tactical panel is a basketball board interpretation: concise and
direct, no technical metrics, coverage, quality, validation, API vocabulary
or disclaimers. Existing engineering evidence stays in download and collapsed
analysis details. The title "戰術推演" identifies the content type.

The local board uses R7's sampled 10+1 positions, ball-supported regions,
nearest supported slot, lateral spacing, 2-3-shaped layout only when geometry
matches and within-shot movement. No match to a named formation is forced.
It describes court zones and spatial relationships using coach vocabulary.
Where ball data do not support a role the text describes teams A/B rather
than invent possession or the shot result. The player IDs remain anonymous
slot labels. If no reconstruction, fallback to available original spacing;
if no usable positions, show simple action/status.

Gemini's hypothesis prompt version now requests basketball-only commentary
in a confident, concise style and retains limitations only in internal
structured JSON. Explicit consent remains required. The returned review is
validated as before; public UI removes entire technical/disclaimer sentences
rather than altering them; schema limitations are not rendered. If no
usable tactical text is returned, keep the public local board. Successful
manual Gemini review updates the right review panel as well as the full
report. Citation buttons show timestamps, retaining evidence IDs internally.
Copy-prompt output also requests consumer-facing basketball commentary.
No auto-call, no retry, no new quota required by QA. Player/ball trajectory,
R5 and R7 image smoother remain unchanged. Technical output and genuine
provider metadata remain in downloaded review JSON.

Local testing: rerun R7 Python and both JS suites; mock transport verifies
consent and successful generation, DOM fixture verifies right panel changes
from local to mock commentary with no engineering/disclaimer text. The mock
review is not actual LLM output. User manually checks the visual page with
existing clip, without clicking generate. No new media or GPU required.
