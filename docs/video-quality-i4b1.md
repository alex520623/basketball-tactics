# I4B1 — independent visual evidence collection

I4A passed but filtered rather than corrected any coordinates. The I3 portrait clip has 457 rejected observed court positions. The raw/smoothed comparison shows that 438 were already out of bounds before smoothing (not independently verified errors); this makes source court mapping and off-court person detections important to inspect.

Run the delivery wrapper on the local machine from the repo root. It uses the exact I3 source video, checks I3/I4A and raw file hashes, decodes the expected number of frames, and samples:
- eight uniformly spread frames (including first/last);
- up to four time-separated frames with the largest count of observed out-of-court smoothed positions;
- up to three time-separated quality-rejected frames;
- up to six time-separated near-threshold adjacent-frame pairs, including near misses.

Original individual JPEGs use encoded pixel dimensions. Side-by-side overlays show selected court template lines (boundary, center and free-throw lane rectangle) inverse-projected using the current H, and reconstructed unsmoothed track points, not independent manually labeled ground truth. These are not actual full-court markings fitted from images. The template expects the existing project court dimensions and orientation; unknown orientation, mismatched court geometry, camera movement, cropping and off-court people must be reviewed. No court coordinate is re-estimated. No ball coordinate is fabricated. No new replay export is made. No detector rerun or network request.

The near-cut pair ranking is the smaller of the ratios to the previous two thresholds. It is a review queue, not a classifier result. A zero-candidate I4A scan does not prove no edits.

Upload the generated review directory with the logs and source files, not the full MP4. After visual review, I4B2 can establish independently annotated fiducials on appropriate frames, split fit/held-out correspondences, and compare reprojection error and coverage. If too few non-collinear reliable landmarks are visible, do not fit a new homography on those frames. Real identity evaluation requires manual association or source image-space tracked points; current raw detector boxes have no exported track association.
