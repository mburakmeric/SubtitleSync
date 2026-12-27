import unittest

from benchmark_engine import SCENARIOS, make_case, make_cut_case
from benchmark_sampled import sampled_result, timing_error
from engine import STEP
from sampled_alignment import dense_ranges, fit_dense_samples


class SampledAlignmentTests(unittest.TestCase):
    def test_recovers_offset_and_fps_changes_from_samples(self):
        for scenario in SCENARIOS[:3]:
            with self.subTest(scenario=scenario.name):
                levels, subtitle, observed, reference = make_case(scenario, 2026)
                result = sampled_result(levels, subtitle)
                self.assertIsNotNone(result)
                self.assertLess(timing_error(result, observed, reference), .15)

    def test_rejects_inconsistent_offsets_across_a_cut(self):
        case = make_cut_case(2026)
        self.assertIsNone(sampled_result(case.levels, case.sub))

    def test_dense_windows_recover_drift_across_the_video(self):
        levels, subtitle, observed, reference = make_case(SCENARIOS[4], 2026)
        duration = len(levels) * STEP
        read_ranges = []

        def read(index, start, length):
            read_ranges.append((start, length))
            return levels[start:start + length + 1]

        result = fit_dense_samples(read, subtitle, duration)
        self.assertIsNotNone(result)
        self.assertLess(timing_error(result, observed, reference), .15)
        self.assertEqual([length * STEP for _, length in read_ranges], [300, 60, 60])
        ordered = sorted(read_ranges)
        for (start, length), (next_start, _) in zip(ordered, ordered[1:]):
            self.assertLessEqual(start + length, next_start)

    def test_short_video_does_not_schedule_audio_windows(self):
        _, subtitle, _, _ = make_case(SCENARIOS[0], 2026)
        self.assertFalse(dense_ranges(subtitle, 120))
