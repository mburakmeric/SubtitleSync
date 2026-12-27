# SubtitleSync Roadmap

## Current status

The app shows a **Possible cut mismatch** warning when a large timing jump cannot be explained by a single adjustment. The check detected 3 of 6 simulated cuts in local film clips and raised no warnings on the 3 uncut controls.

The prototype that applies separate adjustments on either side of a cut is available in the benchmark.

| Piecewise alignment experiment | Result |
| --- | --- |
| 10 synthetic scene deletions | All 10 detected. Mean error after the cut fell from 22.08 s to 17.6 ms. |
| 90 continuous synthetic samples | No false detections. Timing errors matched the baseline. |
| Three 8-minute film clips | The prototype missed all 6 simulated deletions of 24 or 36 s. No false detections on the 3 uncut controls. |

The local test used Enough Said, St. Vincent, and Graduation. Cuts were applied to 100 ms RMS features extracted from the audio. The local SRT files supplied the reference timestamps.

## Next steps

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
- [ ] Add manual offset and drift controls and a results chart. Evaluate GitHub Actions and release automation, and select a license.

Run the synthetic baseline with `python benchmark_engine.py`, the scene-cut comparison with `python benchmark_engine.py --scene-cut`, and the tests with `python -m unittest -v`.
