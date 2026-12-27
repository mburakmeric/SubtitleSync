"""Compare Quick Sync against Full Sync on synthetic or local media."""

import argparse
from pathlib import Path
from time import perf_counter

import numpy as np

from benchmark_engine import SCENARIOS, SEEDS, make_case, make_cut_case
from edition_check import detect_edition_mismatch
from engine import STEP, Subtitle, extract_levels, find_ffmpeg, fit_alignment, probe_video
from sampled_alignment import dense_ranges, fit_dense_samples, sample_dense_media
from subtitle_formats import load_subtitle


def sampled_result(levels, subtitle):
    duration = len(levels) * STEP
    return fit_dense_samples(lambda _, start, length: levels[start:start + length], subtitle, duration)


def timing_error(result, observed, reference):
    return np.quantile(abs(observed * result.rate + result.offset - reference), .95)


def benchmark_synthetic():
    print("| Scenario | Sampled accepted | Sampled P95 worst (ms) | Full P95 worst (ms) |")
    print("| --- | ---: | ---: | ---: |")
    for scenario in SCENARIOS:
        sampled_errors, full_errors = [], []
        for seed in SEEDS:
            levels, subtitle, observed, reference = make_case(scenario, seed)
            result = sampled_result(levels, subtitle)
            if result:
                sampled_errors.append(timing_error(result, observed, reference))
            full_errors.append(timing_error(fit_alignment(levels, subtitle), observed, reference))
        sampled = f"{max(sampled_errors) * 1000:.1f}" if sampled_errors else "—"
        print(f"| {scenario.name} | {len(sampled_errors)}/{len(SEEDS)} | {sampled} | {max(full_errors) * 1000:.1f} |")

    single_cut_accepted = 0
    gap_cut_accepted = 0
    single_cut_full_warnings = 0
    gap_cut_full_warnings = 0
    for seed in SEEDS:
        case = make_cut_case(seed)
        single_cut_accepted += sampled_result(case.levels, case.sub) is not None
        full = fit_alignment(case.levels, case.sub)
        single_cut_full_warnings += detect_edition_mismatch(case.levels, full) is not None

        # Insert 12 s and remove 12 s within an unsampled gap.
        # The global offset is unchanged, but dialogue within the gap shifts.
        levels, subtitle, _, _ = make_case(SCENARIOS[0], seed)
        duration = len(levels) * STEP
        ranges = sorted(dense_ranges(subtitle, duration))
        gaps = [(first + length, second) for (first, length), (second, _) in zip(ranges, ranges[1:])]
        lo, hi = max(gaps, key=lambda gap: gap[1] - gap[0])
        delay = round(12 / STEP)
        levels[lo + delay:hi] = levels[lo:hi - delay].copy()
        levels[lo:lo + delay] = -55
        gap_cut_accepted += sampled_result(levels, subtitle) is not None
        full = fit_alignment(levels, subtitle)
        gap_cut_full_warnings += detect_edition_mismatch(levels, full) is not None
    print(f"Single cuts accepted without fallback: {single_cut_accepted}/{len(SEEDS)}. "
          f"Full-analysis warnings: {single_cut_full_warnings}/{len(SEEDS)}.")
    print(f"Compensating edits in an unsampled gap accepted without fallback: {gap_cut_accepted}/{len(SEEDS)}. "
          f"Full-analysis warnings: {gap_cut_full_warnings}/{len(SEEDS)}.")


def benchmark_media(video, reference_path, clip_seconds):
    ffmpeg, ffprobe = find_ffmpeg()
    video_duration, tracks = probe_video(video, ffprobe)
    duration = min(video_duration, clip_seconds) if clip_seconds is not None else video_duration
    track = next((track for track in tracks if track.default), tracks[0])
    reference = load_subtitle(reference_path)
    keep = reference.ends <= duration - 1
    truth = np.column_stack((reference.starts[keep], reference.ends[keep]))
    if len(truth) < 3:
        raise ValueError("The reference needs at least three cues within the clip.")
    observed = (truth + 11.25) / 1.00035
    damaged = Subtitle(reference.path, "", reference.encoding, observed[:, 0], observed[:, 1])

    started = perf_counter()
    sampled = sample_dense_media(video, track, duration, ffmpeg, damaged, lambda *_: None)
    sample_seconds = perf_counter() - started
    started = perf_counter()
    segment = (0, duration) if duration < video_duration else None
    levels = extract_levels(video, track, duration, ffmpeg, segment=segment)
    full = fit_alignment(levels, damaged)
    mismatch = detect_edition_mismatch(levels, full)
    full_seconds = perf_counter() - started
    print(f"{duration:.0f} s, audio track {track.index}, {len(truth)} reference cues")
    print(f"Full analysis: {full_seconds:.2f} s, P95 {1000 * timing_error(full, observed, truth):.1f} ms, cut warning: {bool(mismatch)}")
    if sampled:
        print(f"Sampled analysis: {sample_seconds:.2f} s, P95 {1000 * timing_error(sampled, observed, truth):.1f} ms")
        print(f"Runtime change: {(sample_seconds / full_seconds - 1) * 100:+.1f}%")
    else:
        print(f"Sampled analysis: fallback after {sample_seconds:.2f} s, {sample_seconds + full_seconds:.2f} s total")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path, nargs="?")
    parser.add_argument("reference", type=Path, nargs="?")
    parser.add_argument("--clip-seconds", type=float, help="limit comparison to the start of the video")
    args = parser.parse_args()
    if (args.video is None) != (args.reference is None):
        parser.error("provide both a video and reference subtitles, or neither for synthetic cases")
    if args.clip_seconds is not None and (args.video is None or args.clip_seconds <= 0):
        parser.error("--clip-seconds needs a video and a positive duration")
    if args.video is None:
        benchmark_synthetic()
    else:
        benchmark_media(args.video, args.reference, args.clip_seconds)


if __name__ == "__main__":
    main()
