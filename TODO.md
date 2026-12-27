# SubtitleSync Roadmap

## Additional subtitle formats

- [x] Read and export ASS and SSA while preserving styles and event fields. Scale timed effects and flag animated cues that cross a video boundary.
- [x] Read and export WebVTT while preserving cue settings, styles, regions, and inline timestamps.
- [x] Read and export VobSub as an IDX/SUB pair, preserving bitmap data and track metadata. Verify a round trip with MKVToolNix.
- [x] Connect the formats to file selection, preview, and export beside the video. Verify regressions against SRT.

## P0 — Prevent incorrect exports

- [x] Detect silent or flat audio. Show **No usable audio**, suggest another track, and disable saving.
- [x] Clear the result and disable Save when the audio track changes. Require a new analysis for the selected track.
- [x] Report malformed SRT timestamps by cue number before analysis.
- [x] Flag cues outside the video duration in the preview. Ask before trimming or omitting affected cues on export.

## P1 — Review and adjust sync

- [ ] Play short video previews with subtitle text at the start, middle, end, and around suspected cuts. Toggle original and adjusted timing.
- [ ] Explain weak matches and highlight unreliable sections. Show when sparse dialogue leaves too little evidence to check for cuts.
- [ ] Let users nudge timing in milliseconds or align two dialogue lines to correct drift. Preview changes and offer **Reset to auto-sync**.
- [ ] When the source already occupies `<video>.srt`, offer to back it up with consent. Save beside the video using an atomic replacement and support restoring the original.

## Performance

- [ ] Cache RMS audio features by video file and audio track so subsequent subtitle analyses can skip FFmpeg extraction. Invalidate the cache when the source file or extraction settings change.
- [x] Read the densest five-minute subtitle section and two one-minute checks from other parts of the video. Fall back to full audio when the three samples cannot confirm the timing.

On one 93-minute, 23.4 GiB film, FFmpeg extraction and RMS took 221.88 s, alignment took 0.09 s, cut detection took 0.51 s, and FFprobe took 0.04 s.

Run `python benchmark_sampled.py` to compare Quick Sync and Full Sync. Quick Sync accepted
79 of 90 synthetic continuous cases and fell back on all 10 single-cut cases.
It accepted all 10 cases with compensating edits entirely between samples.
On the first 15 minutes of Enough Said, it took 3.11 s with 71.1 ms P95
against the reference SRT. Full analysis took 6.29 s with 34.1 ms P95.
On the full 93-minute file, full analysis took 456.79 s with 47.1 ms P95.
The corrected sample pass took 3.13 s with 54.8 ms P95 on a separate read
with a warm disk cache. On the first 15 minutes of Graduation, window
selection skipped sampling and went straight to full analysis.

## Current status

The app shows a **Possible cut mismatch** warning when a large timing jump cannot be explained by a single adjustment. The check detected 3 of 6 simulated cuts in local film clips and raised no warnings on the 3 uncut controls.

The prototype that applies separate adjustments on either side of a cut is available in the benchmark.

| Piecewise alignment experiment | Result |
| --- | --- |
| 10 synthetic scene deletions | All 10 detected. Mean error after the cut fell from 22.08 s to 17.6 ms. |
| 90 continuous synthetic samples | No false detections. Timing errors matched the baseline. |
| Three 8-minute film clips | The prototype missed all 6 simulated deletions of 24 or 36 s. No false detections on the 3 uncut controls. |

The local test used Enough Said, St. Vincent, and Graduation. Cuts were applied to 100 ms RMS features extracted from the audio. The local SRT files supplied the reference timestamps.

## Cut detection follow-up

- [ ] Investigate missed cut warnings on local clips. Evaluate the window size and how many reliable matches are needed on each side.
- [ ] Compare the updated method on the same 6 local cuts and 90 continuous synthetic samples. Measure MAE and P95 on both sides of the cut, false detections, and runtime.
- [ ] If local results improve, flag cues affected by the cut in the preview. Verify that export preserves cue order and duration and leaves affected cues available for review.

## Completed

- [x] Released v1.0.0 with automatic RMS synchronization, FPS and drift correction, preview, cancellation, and UTF-8 SRT export. The Windows launcher uses an existing Python environment.
- [x] Established the v1.0.0 RMS baseline with 9 synthetic scenarios, 10 seeds, and repeatable accuracy and runtime measurements.
- [x] Compared Silero VAD on local clips. RMS remains the default after the comparison showed inconsistent gains.
- [x] Added the synthetic single-cut benchmark, the piecewise RMS prototype, and regression tests. Completed the first local trial.

## Backlog

- [ ] Verify audio channel selection and mixing. Improve normalization and match confidence with noise, music, and sparse dialogue.
- [ ] Expand testing across languages and genres with manually verified subtitle timings.
- [ ] Evaluate scene insertions and multiple cuts. Try constrained DTW if needed.
- [ ] Build a standalone Windows package, test it on a clean system, and add a version label and icon.
- [ ] Plot timing offsets across the video to help locate drift and abrupt changes.
- [ ] Evaluate GitHub Actions and release automation, and select a license.

Run the synthetic baseline with `python benchmark_engine.py`, the scene-cut comparison with `python benchmark_engine.py --scene-cut`, and the tests with `python -m unittest -v`.
