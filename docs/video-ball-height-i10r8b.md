# I10R8B — height-aware projection feasibility (offline)

R8A engineering QA passed but recovered zero candidates. 35 raw ball image
observations at 4.167–5.967 s were outside the court under R5; R7 retained
their image centers. The priority is the 3D perspective problem, not increasing
detector recall.

The verified R5 image-to-court homography (cm) is inverted after exact legacy
court ft scaling. Under zero skew, no distortion, square pixels and a centered
principal point, search focal lengths 0.35–5 image widths using the orthogonality
and equal-scale constraints of the first two normalized homography columns.
Reject a boundary optimum, wide near-optimal span, nonmetric homographies,
insufficient visible ground, unrealistic camera center, cheirality failure
or excessive H-derived reprojection residual. Orthonormalize rotation via SVD.
The height axis is positive toward the camera side of the court; legacy X/Y
may be mirrored. No independent ground landmarks have been added: the
ground residual measures reproduction of H, not calibration accuracy. Per-frame
poses are hypotheses: abrupt camera parameter variation requires further review.

For an image center with unbounded ground intersection G (from original H)
and approximate camera center C, explore planes z = 0, 1, ..., 20 ft using
Q(z) = G + z/C_z * (C_xy - G). Check positive depth, bounds, and approximate
camera pixel self-consistency. Do not clamp off-court results, and do not
choose any height automatically. The 20 ft range is a diagnostic starting
range, not a physical limit on all basketball shots. An in-bounds candidate
does not establish ground truth. One image point defines a ray, not depth.

Export complete per-frame height options, camera diagnostics and preserved
R5/player positions to standalone JSON and a local HTML review. Select the
actual cut segment MP4 via file input, inspect original vs candidate floor
position and adjust height. Jump to R5 out-of-court frames or those with any
usable option. Even zero usable cameras/options is an informative engineering
result, not a test failure. No modification to production web, H-* evidence,
original observations or 10+1; no model execution, download, Shorts or Gemini.
No selected ball heights. R8C will require independent visual validation,
potentially hoop/court/ball size priors and temporal trajectory constraints;
if H is not physically consistent, re-estimate camera from landmarks instead.

Operator runs the synthetic and verified real-clip tests, export, and review;
upload ZIP even if QA fails. Author performs static syntax/patch checks only.
