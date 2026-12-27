"""Detect sustained jumps that a single subtitle correction cannot explain."""

from dataclasses import dataclass
from itertools import product

import numpy as np

from engine import Cancelled, RATES, Subtitle, normalize
from scene_cut import local_matches


@dataclass(frozen=True)
class EditionMismatch:
    jump: float
    before: float
    after: float


def detect_edition_mismatch(levels, alignment, max_offset=180, cancel=None):
    subtitle = alignment.subtitle
    if np.ptp(subtitle.starts) < 150:
        return None
    x = normalize(levels)
    # The global fit can drift toward the splice. Check the original FPS
    # alongside its fitted rate when they differ.
    nominal_rate = RATES[np.argmin(abs(RATES - alignment.rate))]
    rates = np.unique([1.0, nominal_rate, alignment.rate])
    # Strong global matches on both sides can refute a step inferred from
    # shorter, noisier windows.
    global_anchors = [
        time * alignment.rate + alignment.offset
        for time, offset, contrast in alignment.blocks
        if contrast >= 5 and abs(offset - alignment.offset - time * (alignment.rate - nominal_rate)) < .6
    ]
    best = None
    searches = [(0, max_offset)]
    if max_offset > 60:
        searches.append((alignment.offset, 60))
    for rate, window, (center, radius) in product(rates, (30, 45, 60), searches):
        scaled = Subtitle(
            subtitle.path, subtitle.text, subtitle.encoding,
            subtitle.starts * rate, subtitle.ends * rate,
        )
        matches = np.array(list(local_matches(
            x, scaled, radius, window=window, min_cues=4, center=center,
            min_contrast=1.8, min_margin=.35, cancel=cancel,
        )))
        if len(matches) < 4:
            continue
        times, offsets = matches.T
        for split in range(2, len(times) - 1):
            if cancel and cancel.is_set():
                raise Cancelled()
            before = np.arange(len(times)) < split
            early = np.median(offsets[before])
            late = np.median(offsets[~before])
            if abs(late - early) < 4:
                continue
            inliers = abs(offsets - np.where(before, early, late)) <= 1
            count = np.count_nonzero(inliers)
            if count < .65 * len(times) or min(inliers[before].sum(), inliers[~before].sum()) < 2:
                continue
            t, d = times[inliers], offsets[inliers]
            side = before[inliers]
            if t[~side][0] - t[side][-1] > 180:
                continue
            # Require the step to beat a continuous fit on the same evidence.
            trend = np.polyval(np.polyfit(t - t.mean(), d, 1), t - t.mean())
            step_error = np.mean(abs(d - np.where(side, early, late)))
            if np.mean(abs(d - trend)) < max(1, 3 * step_error):
                continue
            baseline_offsets = (t / rate) * (alignment.rate - rate) + alignment.offset
            if (count < 6 and
                min(np.median(abs(d[side] - baseline_offsets[side])),
                    np.median(abs(d[~side] - baseline_offsets[~side]))) > 2):
                continue
            last_before = t[side][-1] + early
            first_after = t[~side][0] + late
            if last_before >= first_after:
                continue
            if len(global_anchors) >= 3 and min(global_anchors) < last_before and max(global_anchors) > first_after:
                continue
            rank = (count, -step_error)
            if best is None or rank > best[0]:
                best = (rank, EditionMismatch(
                    float(late - early), float(last_before), float(first_after),
                ))
    return best[1] if best else None
