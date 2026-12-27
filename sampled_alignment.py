"""Alignment based on audio sampled across the video."""

from dataclasses import dataclass

import numpy as np
from scipy import signal

from engine import Cancelled, RATES, STEP, Result, extract_levels, mask_for, normalize

DENSE_SECONDS = 300
VERIFY_SECONDS = 60
MIN_DENSE_DURATION = 15 * 60
MAX_DRIFT = .006


def dense_ranges(subtitle, duration):
    """Return an anchor and two disjoint windows from the outer parts of the video."""
    if not np.isfinite(duration) or duration < MIN_DENSE_DURATION:
        return ()
    frames = int(duration / STEP)
    anchor_length = round(DENSE_SECONDS / STEP)
    verify_length = round(VERIFY_SECONDS / STEP)
    prefix = np.r_[0., np.cumsum(mask_for(subtitle, 1., frames))]

    def densest(length, lo, hi, excluded=None):
        starts = np.arange(lo, hi - length + 1, round(1 / STEP))
        if excluded:
            first, count = excluded
            starts = starts[(starts + length <= first) | (starts >= first + count)]
        active = prefix[starts + length] - prefix[starts]
        valid = (active >= .10 * length) & (active <= .70 * length)
        if not valid.any():
            return None
        return int(starts[valid][np.argmax(active[valid])]), length

    anchor = densest(anchor_length, 0, frames)
    if anchor is None:
        return ()
    early = densest(verify_length, 0, round(.38 * frames), anchor)
    late = densest(verify_length, round(.62 * frames), frames, anchor)
    if early is None or late is None:
        return ()
    return anchor, early, late


@dataclass(frozen=True)
class WindowMatch:
    time: float
    offset: float
    score: float
    margin: float


def window_match(levels, start, mask, padding, min_offset, max_offset):
    """Find the strongest offset and compare it to alternative peaks."""
    lo = round(min_offset / STEP)
    hi = round(max_offset / STEP)
    length = len(levels)
    search = mask[start + padding - hi:start + padding - lo + length]
    if hi < lo or search.size != length + hi - lo or not length:
        return None
    x = levels - levels.mean()
    prefix = np.r_[0., np.cumsum(search)]
    active = prefix[length:] - prefix[:-length]
    scale = np.sqrt(active * (1 - active / length)) * np.linalg.norm(x)
    valid = (active >= .08 * length) & (active <= .75 * length) & (scale > 0)
    if not valid.any():
        return None
    corr = signal.correlate(search, x, mode="valid", method="fft")
    scores = np.divide(corr, scale, out=np.full_like(corr, -1), where=valid)
    peak = int(np.argmax(scores))
    rivals = np.abs(np.arange(scores.size) - peak) > round(2 / STEP)
    score = float(scores[peak])
    rival = float(scores[rivals].max()) if rivals.any() else -1.
    return WindowMatch((start + length / 2) * STEP, (hi - peak) * STEP, score, score - rival)


def fit_dense_samples(read, subtitle, duration, cancel=None):
    """Estimate a global fit from a dense anchor and two distant checks."""
    ranges = dense_ranges(subtitle, duration)
    if not ranges:
        return None

    def read_window(index):
        if cancel and cancel.is_set():
            raise Cancelled()
        start, length = ranges[index]
        levels = read(index, start, length)
        # FFmpeg can emit a partial extra 100 ms bucket after a seek.
        if abs(len(levels) - length) > 1:
            return None
        return normalize(levels[:length])

    dense = read_window(0)
    if dense is None:
        return None
    padding = round(180 / STEP)
    frames = round(duration / STEP) + 2 * padding
    anchors = []
    for rate in RATES:
        mask = mask_for(subtitle, rate, frames, padding * STEP)
        match = window_match(dense, ranges[0][0], mask, padding, -180, 180)
        if match is not None:
            anchors.append((match, rate, mask))
    if not anchors:
        return None
    anchor, base_rate, mask = max(anchors, key=lambda item: item[0].score)
    if anchor.score < .17 or anchor.margin < .035:
        return None
    for other, rate, _ in anchors:
        if abs(rate - base_rate) > .01 and anchor.score - other.score < .025:
            return None

    matches = [anchor]
    for index in (1, 2):
        levels = read_window(index)
        if levels is None:
            return None
        start, length = ranges[index]
        center = (start + length / 2) * STEP
        radius = 4 + MAX_DRIFT * abs(center - anchor.time)
        match = window_match(levels, start, mask, padding, max(-180, anchor.offset - radius),
                             min(180, anchor.offset + radius))
        if match is None or match.score < .17 or match.margin < .035:
            return None
        matches.append(match)

    times = np.array([(match.time - match.offset) / base_rate for match in matches])
    offsets = np.array([match.offset for match in matches])
    drift, offset = np.polyfit(times, offsets, 1)
    residual = float(np.max(np.abs(offsets - (times * drift + offset))))
    if abs(drift) > MAX_DRIFT or residual > .35:
        return None
    rate = float(base_rate + drift)
    # A long anchor could include a cut or smear under drift. Recheck its two
    # halves against the fitted timing using the audio already in memory.
    mask = mask_for(subtitle, rate, frames, padding * STEP)
    midpoint = len(dense) // 2
    for first, levels in ((0, dense[:midpoint]), (midpoint, dense[midpoint:])):
        match = window_match(levels, ranges[0][0] + first, mask, padding,
                             max(-180, offset - 4), min(180, offset + 4))
        if match is None or match.score < .15 or abs(match.offset - offset) > .5:
            return None
    blocks = sorted((float(t), match.offset, match.score) for t, match in zip(times, matches))
    score = float(np.mean([match.score for match in matches]))
    return Result(subtitle, rate, float(offset), score, blocks, residual)


def sample_dense_media(video, track, duration, ffmpeg, subtitle, progress, cancel=None):
    stages = ((0., .18, "Analyzing the densest subtitle section…"),
              (.18, .22, "Checking an early dialogue section…"),
              (.22, .26, "Checking a late dialogue section…"))

    def read(index, start, length):
        begin, end, message = stages[index]
        progress(begin, message)

        def report(value, _):
            progress(begin + (end - begin) * value / .8, message)

        return extract_levels(video, track, duration, ffmpeg, report, cancel,
                              segment=(start * STEP, length * STEP))

    try:
        return fit_dense_samples(read, subtitle, duration, cancel)
    except RuntimeError:
        return None
