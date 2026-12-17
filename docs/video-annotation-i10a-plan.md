# I10A planned: independent frame annotation and accuracy baseline

Separate from I10G, which changes only the LLM provider. I10A must establish
ground truth before modifying the detector or court mapping. Current observation
retention and repair point counts are not accuracy measurements.

1. Freeze the two accepted I5B seeds and 00:08–00:14 segment. Preserve raw/video
   and screened outputs; record source hashes, FPS, dimensions and timestamps.
2. Sample 12 frames per clip (36 total initially), stratified by wide views,
   dense/occluded views and near cuts, without selecting on detection success.
   Add adjacent short frame clusters for ID continuity and gap assessment.
3. Export original images without detection overlays. Annotate visible
   basketball players (box, ground-contact footpoint, team/unknown, occlusion,
   visibility, within-shot anonymous ID); separate referee/background and
   ambiguous regions. Mark ball pixel-center or invisible/uncertain, never
   invent a court XYZ. Annotate identifiable court landmarks independently,
   keeping some visible landmarks held out from calibration.
4. Store a separate annotation JSON and annotation provenance (frame_index,
   t_ms, image size, pixel coordinates, annotations and landmark visibility).
   Use independent annotators where possible, reconcile disagreements before
   inspecting predictions. Preserve unknown/occluded/not evaluable labels.
5. Evaluate detection precision/recall and F1 with stated matching thresholds
   (e.g. bbox IoU >=0.5 where applicable); footpoint pixel error against matched
   visible players; team confusion/accuracy; within-shot ID switches on
   annotated sequences; court landmark holdout reprojection error in pixels
   and, when independent world labels exist, court location MAE in ft.
   Use per-clip results and coverage, not only pooled means. Report ball pixel
   detection separately and compare predicted gap values only against visible
   manually labeled points withheld for evaluation. No error estimates on
   fully occluded or otherwise unknowable ground truth.
6. Freeze the annotation benchmark before I10B player/ball detector and court
   calibration improvements. Add data from independent videos for held-out
   evaluation; do not select thresholds using held-out results.

This is a proposed protocol, not an implemented annotation tool or completed
ground-truth dataset; sampling criteria and tolerances must be agreed on before
collecting labels.
