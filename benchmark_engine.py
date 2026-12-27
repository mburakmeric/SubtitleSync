"""Repeatable accuracy and runtime benchmark at the RMS feature boundary."""

import argparse
import platform
import sys
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import numpy as np
import scipy

from engine import Subtitle, fit_alignment


FRAME_SECONDS = 0.1
SEEDS = range(2026, 2036)
FAILURE_P95_SECONDS = 0.5


@dataclass(frozen=True)
class Scenario:
    name: str
    offset: float
    rate: float = 1.0
    noisy: bool = False
    missing: bool = False
    music: bool = False
    sparse: bool = False


SCENARIOS = (
    Scenario("Constant offset", 12.35),
    Scenario("FPS 24 → 25", -8.4, 24 / 25),
    Scenario("FPS 25 → 24", 7.2, 25 / 24),
    Scenario("Small linear drift", -3.7, 1.00035),
    Scenario("Large linear drift", 5.3, 0.996),
    Scenario("Noise", -11.25, noisy=True),
    Scenario("Missing subtitles", 8.65, missing=True),
    Scenario("Dominant music", 9.35, music=True),
    Scenario("Sparse dialogue", -5.8, 1.00035, sparse=True),
)


def make_case(scenario, seed):
    rng = np.random.default_rng(seed)
    starts = 16 + np.cumsum(rng.uniform(2.8, 7.5, 280))
    ends = starts + rng.uniform(0.8, 2.6, starts.size)
    truth = np.column_stack((starts, ends))
    duration = np.ceil(ends[-1]) + 20
    levels = rng.normal(-55, 2.2, int(duration / FRAME_SECONDS))

    if scenario.sparse:
        # Preserve the full timeline while limiting speech to short clusters.
        clusters = rng.uniform(8, 32, int(np.ceil(duration / 120)))
        starts_of_clusters = clusters[(starts // 120).astype(int)]
        speech = (starts % 120 >= starts_of_clusters) & (starts % 120 < starts_of_clusters + 12)
        starts, ends, truth = starts[speech], ends[speech], truth[speech]

    # Dialogue timing varies around the reference cue boundaries.
    audio_starts = starts + rng.uniform(-0.10, 0.18, starts.size)
    audio_ends = ends + rng.uniform(-0.18, 0.10, ends.size)
    for start, end, gain in zip(audio_starts, audio_ends, rng.uniform(16, 30, starts.size)):
        lo = round(start / FRAME_SECONDS)
        hi = round(end / FRAME_SECONDS)
        levels[lo:hi] += gain

    if scenario.noisy:
        levels += 9 + rng.normal(0, 6, levels.size)
        for start in rng.integers(0, levels.size, 110):
            length = rng.integers(4, 32)
            levels[start:start + length] += rng.uniform(8, 25)

    if scenario.music:
        # Model music at the feature boundary with loud, rhythmic scene beds.
        music_rng = np.random.default_rng(seed + 10000)
        time = np.arange(levels.size) * FRAME_SECONDS
        music_db = np.full(levels.shape, -90.0)
        for start in np.arange(12, duration, 50):
            region = (time >= start) & (time < start + music_rng.uniform(25, 42))
            beat = np.sin(2 * np.pi * music_rng.uniform(1.4, 2.4) * time[region])
            music_db[region] = music_rng.uniform(-26, -21) + 4 * beat
        levels = 10 * np.log10(10 ** (levels / 10) + 10 ** (music_db / 10))

    keep = np.ones(starts.size, dtype=bool)
    if scenario.missing:
        keep = rng.random(starts.size) >= 0.35
        keep &= ~((starts >= 550) & (starts < 670))

    truth = truth[keep]
    observed = np.round((truth - scenario.offset) / scenario.rate, 3)
    sub = Subtitle(Path("synthetic.srt"), "", "utf-8", observed[:, 0], observed[:, 1])
    return levels, sub, observed, truth


@dataclass(frozen=True)
class CutCase:
    levels: np.ndarray
    sub: Subtitle
    observed: np.ndarray
    truth: np.ndarray
    before: np.ndarray
    after: np.ndarray
    splice: float
    removed_duration: float


def make_cut_case(seed):
    levels, sub, observed, truth = make_case(Scenario("Single scene deletion", 12.35), seed)
    # Snap both edges to RMS frames in gaps between cues near the middle.
    gap_midpoints = (truth[:-1, 1] + truth[1:, 0]) / 2
    first = round(gap_midpoints[131 + seed % 9] / FRAME_SECONDS)
    last = round(gap_midpoints[139 + seed % 12] / FRAME_SECONDS)
    splice = first * FRAME_SECONDS
    end = last * FRAME_SECONDS
    before = truth[:, 1] <= splice
    after = truth[:, 0] >= end
    truth[after] -= end - splice
    return CutCase(
        np.r_[levels[:first], levels[last:]], sub, observed, truth, before, after,
        splice, end - splice,
    )


def predict(result, times):
    transform = getattr(result, "transform_cues", None)
    if transform is not None:
        return transform(times)
    return times * result.rate + result.offset


def benchmark(scenario, repeats, align=fit_alignment):
    errors = []
    runtimes = []
    failures = 0
    missing_results = 0
    cuts = 0
    for seed in SEEDS:
        levels, sub, observed, truth = make_case(scenario, seed)
        for repeat in range(repeats):
            trial_levels = levels.copy()
            started = perf_counter()
            try:
                result = align(trial_levels, sub)
            except (ValueError, RuntimeError) as exc:
                if repeat == 0:
                    print(f"{scenario.name}, seed {seed}: {exc}", file=sys.stderr)
                result = None
            finally:
                runtimes.append(perf_counter() - started)

            if repeat == 0:
                if result is None or not np.isfinite([result.rate, result.offset]).all():
                    failures += 1
                    missing_results += 1
                    continue
                cuts += hasattr(result, "cut_start")
                error = np.abs(predict(result, observed) - truth)
                errors.append(error)
                failures += int(np.quantile(error, 0.95) > FAILURE_P95_SECONDS)

    if errors:
        pooled = np.concatenate(errors)
        start_mae, end_mae = pooled.mean(axis=0)
        accuracy = [
            start_mae, end_mae, pooled.mean(),
            np.sqrt(np.mean(pooled ** 2)), np.quantile(pooled, 0.95),
        ]
        accuracy_cells = " | ".join(f"{value * 1000:.1f}" for value in accuracy)
    else:
        accuracy_cells = "— | — | — | — | —"
    total = len(SEEDS)
    cut_cell = f" | {cuts}" if align is not fit_alignment else ""
    return (
        f"| {scenario.name} | {accuracy_cells} | {failures}/{total} "
        f"({100 * failures / total:.0f}%) | {missing_results} | "
        f"{np.median(runtimes) * 1000:.2f}{cut_cell} |"
    )


def benchmark_cuts(repeats, fit_scene_cut):
    print("| Method | Before MAE / P95 (ms) | After MAE / P95 (ms) | Failures | Cuts detected | Splice / duration MAE (ms) | Median runtime (ms) |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for name, align in (("RMS", fit_alignment), ("Piecewise RMS", fit_scene_cut)):
        before_errors, after_errors, splice_errors, duration_errors, runtimes = [], [], [], [], []
        failures = 0
        for seed in SEEDS:
            case = make_cut_case(seed)
            for repeat in range(repeats):
                started = perf_counter()
                result = align(case.levels, case.sub)
                runtimes.append(perf_counter() - started)
                if repeat:
                    continue
                error = np.abs(predict(result, case.observed) - case.truth)
                before_errors.append(error[case.before])
                after_errors.append(error[case.after])
                failures += np.quantile(error[case.before | case.after], .95) > FAILURE_P95_SECONDS
                if hasattr(result, "cut_start"):
                    splice_errors.append(abs(result.cut_start * result.rate + result.offset - case.splice))
                    duration_errors.append(abs(-result.jump - case.removed_duration))

        def error_cell(errors):
            pooled = np.concatenate(errors)
            return f"{pooled.mean() * 1000:.1f} / {np.quantile(pooled, .95) * 1000:.1f}"

        cut_error = "—"
        if splice_errors:
            cut_error = f"{np.mean(splice_errors) * 1000:.1f} / {np.mean(duration_errors) * 1000:.1f}"
        print(
            f"| {name} | {error_cell(before_errors)} | {error_cell(after_errors)} | "
            f"{failures}/{len(SEEDS)} | {len(splice_errors)}/{len(SEEDS)} | {cut_error} | "
            f"{np.median(runtimes) * 1000:.2f} |"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=3, help="timed runs per seed")
    parser.add_argument("--scene-cut", action="store_true", help="compare the experimental scene-cut alignment")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    levels, sub, _, _ = make_case(SCENARIOS[0], SEEDS[0])
    fit_alignment(levels, sub)
    print(f"Python {platform.python_version()}, NumPy {np.__version__}, SciPy {scipy.__version__}, {platform.platform()}")
    print(f"Seeds {SEEDS.start}–{SEEDS.stop - 1}, {args.repeats} runs per seed.\n")
    print("| Scenario | Start MAE (ms) | End MAE (ms) | MAE (ms) | RMSE (ms) | P95 (ms) | Failures | No result | Median runtime (ms) |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for scenario in SCENARIOS:
        print(benchmark(scenario, args.repeats))
    if args.scene_cut:
        from scene_cut import fit_scene_cut

        fit_scene_cut(levels, sub)
        print("\nPiecewise RMS on continuous cases\n")
        print("| Scenario | Start MAE (ms) | End MAE (ms) | MAE (ms) | RMSE (ms) | P95 (ms) | Failures | No result | Median runtime (ms) | Cuts detected |")
        print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for scenario in SCENARIOS:
            print(benchmark(scenario, args.repeats, fit_scene_cut))
        print("\nSingle scene deletion\n")
        benchmark_cuts(args.repeats, fit_scene_cut)


if __name__ == "__main__":
    main()
