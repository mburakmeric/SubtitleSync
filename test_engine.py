import tempfile
import unittest
from pathlib import Path
import numpy as np
from benchmark_engine import SCENARIOS, make_case, make_cut_case
from edition_check import detect_edition_mismatch
from engine import NoUsableAudio, Subtitle, fit_alignment, mask_for, timestamp, STAMP
from scene_cut import SceneCut, fit_scene_cut

class EngineTests(unittest.TestCase):
    def test_flat_audio_cannot_produce_an_alignment(self):
        levels, sub, _, _ = make_case(SCENARIOS[0], 2026)
        for level in (-100, -45):
            with self.subTest(level=level), self.assertRaises(NoUsableAudio):
                fit_alignment(np.full_like(levels, level), sub)

    def test_malformed_cue_is_reported_even_with_enough_valid_cues(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.srt"
            source.write_text(
                "1\n00:00:01,000 --> 00:00:02,000\nOne\n\n"
                "2\n00:00:03,000 --> 00:00:04,000\nTwo\n\n"
                "3\n00:00:05,000 --> 00:00:06,000\nThree\n\n"
                "9\n00:00:07,000 --> broken\nInvalid",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "at cue 9"):
                Subtitle.load(source)

    def test_export_trims_partial_cues_and_omits_cues_outside_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.srt"
            output = Path(tmp) / "output.srt"
            ranges = [(0, 1), (1, 3), (4, 5), (6, 8), (9, 10)]
            source.write_text("\n\n".join(
                f"{i}\n{timestamp(start)} --> {timestamp(end)}\nCue {i}"
                for i, (start, end) in enumerate(ranges, 1)
            ), encoding="utf-8")
            sub = Subtitle.load(source)
            sub.write(output, 1, -2, duration=5)
            saved = Subtitle.load(output)
            np.testing.assert_array_equal(saved.starts, [0, 2, 4])
            np.testing.assert_array_equal(saved.ends, [1, 3, 5])
            self.assertNotIn("Cue 1", saved.text)
            self.assertNotIn("Cue 5", saved.text)

    def test_edition_warning_for_both_directions(self):
        case = make_cut_case(2026)
        levels, sub, _, _ = make_case(SCENARIOS[0], 2026)
        inserted = np.insert(levels, 6500, np.full(240, -55.))
        for audio, subtitles, jump in (
            (case.levels, case.sub, -case.removed_duration),
            (inserted, sub, 24.0),
        ):
            with self.subTest(jump=jump):
                warning = detect_edition_mismatch(audio, fit_alignment(audio, subtitles))
                self.assertIsNotNone(warning)
                self.assertAlmostEqual(warning.jump, jump, delta=1)
                self.assertLess(warning.before, warning.after)

    def test_edition_warning_ignores_continuous_fps_and_drift(self):
        for scenario in (SCENARIOS[1], SCENARIOS[4]):
            with self.subTest(scenario=scenario.name):
                levels, sub, _, _ = make_case(scenario, 2026)
                self.assertIsNone(detect_edition_mismatch(levels, fit_alignment(levels, sub)))

    def test_edition_warning_ignores_misleading_music_windows(self):
        levels, sub, _, _ = make_case(SCENARIOS[7], 2027)
        self.assertIsNone(detect_edition_mismatch(levels, fit_alignment(levels, sub)))

    def test_single_scene_deletion_with_ambiguous_local_matches(self):
        case = make_cut_case(2026)
        result = fit_scene_cut(case.levels, case.sub)
        self.assertIsInstance(result, SceneCut)
        self.assertAlmostEqual(-result.jump, case.removed_duration, delta=.15)
        surviving = case.before | case.after
        self.assertTrue(np.any(~surviving))
        predicted = result.transform_cues(case.observed[surviving])
        self.assertLess(np.max(np.abs(predicted - case.truth[surviving])), .15)
        np.testing.assert_allclose(
            np.diff(predicted, axis=1),
            np.diff(case.observed[surviving], axis=1) * result.rate,
        )

    def test_scene_cut_falls_back_on_continuous_fps_conversion(self):
        levels, sub, _, _ = make_case(SCENARIOS[1], 2026)
        baseline = fit_alignment(levels, sub)
        result = fit_scene_cut(levels, sub)
        self.assertNotIsInstance(result, SceneCut)
        self.assertEqual((result.rate, result.offset), (baseline.rate, baseline.offset))

    def test_drift_and_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            rng=np.random.default_rng(2026)
            starts=np.cumsum(rng.uniform(2,9,260))+15
            ends=starts+rng.uniform(.7,2.2,260)
            text="\n\n".join(f"{i+1}\n{timestamp(a)} --> {timestamp(b)}\nTürkçe test" for i,(a,b) in enumerate(zip(starts,ends)))
            p=Path(tmp)/"source.srt"; p.write_text(text,encoding="utf-8")
            sub=Subtitle.load(p)
            for rate,offset in [(1.00035,10.6),(25/24,-6.0)]:
                n=int((ends[-1]*rate+abs(offset)+45)*10)
                y=mask_for(sub,rate,n,offset)
                levels=-53+25*y+rng.normal(0,3,n)
                result=fit_alignment(levels,sub)
                self.assertAlmostEqual(result.offset,offset,delta=.4)
                self.assertAlmostEqual(result.rate,rate,delta=.0005)
                out=Path(tmp)/"out.srt"; sub.write(out,result.rate,result.offset)
                self.assertEqual(STAMP.sub("TIME",sub.text),STAMP.sub("TIME",Subtitle.load(out).text))

if __name__=="__main__": unittest.main()
