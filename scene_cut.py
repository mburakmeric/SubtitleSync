"""Experimental single-deletion alignment, used by the synthetic benchmark."""

from dataclasses import dataclass

import numpy as np
from scipy import signal

from engine import STEP, Cancelled, fit_alignment, mask_for, normalize


@dataclass(frozen=True)
class SceneCut:
    rate: float
    offset: float
    jump: float
    cut_start: float

    def transform_cues(self, bounds):
        # Classify surviving cues with a boundary inside the deleted interval,
        # so small splice errors do not switch a nearby cue to the wrong side.
        midpoint = self.cut_start - self.jump / (2 * self.rate)
        after = bounds.mean(axis=1) >= midpoint
        return bounds * self.rate + self.offset + self.jump * after[:, None]


def local_matches(x, sub, max_offset, *, window=60, min_cues=6,
                  min_contrast=4, min_margin=.5, center=0, cancel=None):
    """Find distinct RMS matches for independent subtitle windows."""
    radius = round(max_offset / STEP)
    center_frame = round(center / STEP)
    min_lag, max_lag = center_frame - radius, center_frame + radius
    last_time = min(sub.ends.max(), (len(x) - min_lag) * STEP)
    for start in range(0, round(last_time), window):
        if cancel and cancel.is_set():
            raise Cancelled()
        inside = (sub.starts >= start) & (sub.ends < start + window)
        if inside.sum() < min_cues:
            continue
        lo = start * round(1 / STEP)
        hi = lo + round(window / STEP)
        first = max(min_lag, -lo)
        last = min(max_lag, len(x) - hi)
        if first > last:
            continue
        template = mask_for(sub, 1.0, hi - lo, -start)
        template -= template.mean()
        norm = np.linalg.norm(template)
        if not norm:
            continue
        search = x[lo + first:hi + last]
        scores = signal.correlate(search, template, mode="valid", method="fft")
        peak = int(np.argmax(scores))
        rivals = np.abs(np.arange(scores.size) - peak) * STEP > 1
        if rivals.any() and scores[peak] - scores[rivals].max() < min_margin * norm**2:
            continue
        if scores[peak] >= min_contrast * norm**2:
            yield np.median(sub.starts[inside]), (first + peak) * STEP


def refine_cut(x, sub, rate, offset, jump, left, right):
    """Score possible splice positions using cue activity on either side."""
    starts = sub.starts * rate + offset
    ends = sub.ends * rate + offset
    prefix = np.r_[0.0, np.cumsum(x)]
    candidates = np.arange(left, right + STEP, STEP)

    def activity(shift):
        lo = np.clip(np.rint((starts + shift + .08) / STEP).astype(int), 0, len(x))
        hi = np.clip(np.rint((ends + shift - .08) / STEP).astype(int), lo, len(x))
        return (prefix[hi] - prefix[lo]) / np.maximum(hi - lo, 1) - 4

    by_end = np.argsort(ends)
    by_start = np.argsort(starts)
    before = np.r_[0.0, np.cumsum(activity(0)[by_end])]
    after = np.r_[0.0, np.cumsum(activity(jump)[by_start])]
    end_indices = np.searchsorted(ends[by_end], candidates, side="right")
    start_indices = np.searchsorted(starts[by_start], candidates - jump)
    scores = before[end_indices] + after[-1] - after[start_indices]
    best = np.flatnonzero(np.isclose(scores, scores.max(), rtol=0, atol=1e-8))
    splice = candidates[best[len(best) // 2]]
    return (splice - offset) / rate


def fit_scene_cut(levels, sub, max_offset=180):
    baseline = fit_alignment(levels, sub, max_offset)
    x = normalize(levels)
    # A large deletion can bias the global rate. Anchor this experiment at unit
    # rate and estimate any small shared drift from the local matches.
    matches = np.array(list(local_matches(x, sub, max_offset)))
    if len(matches) < 6:
        return baseline

    times, offsets = matches.T
    centered = times - times.mean()
    linear = np.column_stack((np.ones(len(times)), centered))
    best = None
    for split in range(3, len(times) - 2):
        after = np.arange(len(times)) >= split
        before_offset = np.median(offsets[~after])
        after_offset = np.median(offsets[after])
        # A window that straddles the splice may align to unrelated speech.
        inliers = np.abs(offsets - np.where(after, after_offset, before_offset)) <= 1
        count = np.count_nonzero(inliers)
        if count < .8 * len(times) or min(inliers[:split].sum(), inliers[split:].sum()) < 3:
            continue
        continuous = linear[inliers]
        design = np.column_stack((continuous, after[inliers]))
        local_offsets = offsets[inliers]
        intercept, slope, jump = np.linalg.lstsq(design, local_offsets, rcond=None)[0]
        residuals = design @ [intercept, slope, jump] - local_offsets
        error = np.mean(residuals**2)
        single = np.linalg.lstsq(continuous, local_offsets, rcond=None)[0]
        single_error = np.mean((continuous @ single - local_offsets)**2)
        if jump > -2 or np.max(np.abs(residuals)) > .6 or error >= single_error / 4:
            continue
        rank = (-count, error)
        if best is None or rank < best[0]:
            best = rank, intercept, slope, jump, times[inliers & ~after][-1], times[inliers & after][0]

    if best is None:
        return baseline
    _, intercept, slope, jump, last_before, first_after = best
    rate = 1.0 + slope
    offset = intercept - slope * times.mean()
    left = last_before * rate + offset
    right = first_after * rate + offset + jump
    if left >= right:
        return baseline
    cut_start = refine_cut(x, sub, rate, offset, jump, left, right)
    return SceneCut(rate, offset, jump, cut_start)
