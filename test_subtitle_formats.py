import tempfile
import unittest
from pathlib import Path

import numpy as np

from subtitle_formats import load_subtitle
from vobsub import SPU_TICK


def bitmap_packet():
    commands = bytes.fromhex("030100 040ff0 05000001000001 0600040005 01 ff")
    stop = 10 + len(commands)
    spu = ((stop + 6).to_bytes(2, "big") + bytes.fromhex("0006 9090 0000")
           + stop.to_bytes(2, "big") + commands
           + bytes.fromhex("005a") + stop.to_bytes(2, "big") + bytes.fromhex("02ff"))
    pes = bytes.fromhex("808005210001000120") + spu
    pack = bytes.fromhex("000001ba4400040004010189c3f8 000001bd") + len(pes).to_bytes(2, "big") + pes
    padding = 2048 - len(pack) - 6
    return pack + bytes.fromhex("000001be") + padding.to_bytes(2, "big") + b"\xff" * padding


class SubtitleFormatTests(unittest.TestCase):
    def test_ass_and_ssa_preserve_styles_and_retime_effects(self):
        for extension, layer in ((".ass", "Layer"), (".ssa", "Marked")):
            with self.subTest(extension=extension), tempfile.TemporaryDirectory() as folder:
                source = Path(folder) / ("source" + extension)
                style = "[Script Info]\nTitle: Test\n\n[V4+ Styles]\nStyle: Default\n\n"
                events = f"[Events]\nFormat: {layer}, Start, End, Style, Text\n"
                text = style + events + "".join(
                    f"Dialogue: 0,0:00:0{i}.00,0:00:0{i}.90,Default,"
                    r"{\k20\move(0,0,10,10,200,400)\t(0,800,\fs30)}Hello, world" + "\n"
                    for i in range(1, 4)
                )
                source.write_text(text, encoding="utf-8")
                output = source.with_stem("film")
                load_subtitle(source).write(output, 1.5, 0.5, duration=10)
                result = load_subtitle(output)
                self.assertTrue(result.text.replace("\r\n", "\n").startswith(style + events))
                self.assertIn(r"{\k30\move(0,0,10,10,300,600)\t(0,1200,\fs30)}Hello, world", result.text)
                np.testing.assert_allclose(result.starts, [2, 3.5, 5])
                with self.assertRaisesRegex(ValueError, "source"):
                    result.write(output, 1, 0)

    def test_webvtt_preserves_settings_notes_and_absolute_inline_times(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source.vtt"
            header = "WEBVTT\n\nSTYLE\n::cue { color: lime; }\n\nNOTE Keep this\n\n"
            source.write_text(header + "\n\n".join(
                f"cue-{i}\n00:0{i}.000 --> 00:0{i}.900 line:10%\nhello<00:0{i}.400>world"
                for i in range(1, 4)
            ), encoding="utf-8")
            output = source.with_stem("film")
            load_subtitle(source).write(output, 2, -2.5, duration=8)
            result = load_subtitle(output)
            text = result.text.replace("\r\n", "\n")
            self.assertTrue(text.startswith(header))
            self.assertIn("cue-1\n00:00:00.000 --> 00:00:01.300 line:10%\nhello<00:00:00.300>world", text)
            np.testing.assert_allclose(result.starts, [0, 1.5, 3.5])

    def test_vobsub_pair_retimes_bitmap_duration_and_preserves_palette(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source.idx"
            palette = "palette: " + ", ".join(["ffffff"] * 16)
            source.write_text(
                f"# VobSub index file, v7\nsize: 720x480\n{palette}\nlangidx: 0\nid: en, index: 0\n"
                + "\n".join(f"timestamp: 00:00:{i + 1:02}:000, filepos: {i * 2048:09x}" for i in range(3)),
                encoding="utf-8",
            )
            source.with_suffix(".sub").write_bytes(bitmap_packet() * 3)
            subtitle = load_subtitle(source.with_suffix(".sub"))
            output = source.with_stem("film")
            subtitle.write(output, 1.2, 1, duration=5.5)
            result = load_subtitle(output)
            np.testing.assert_allclose(result.starts, [2.2, 3.4, 4.6])
            self.assertLessEqual(result.ends[-1], 5.5)
            np.testing.assert_allclose(result.ends[:2] - result.starts[:2], 90 * SPU_TICK * 1.2, atol=SPU_TICK)
            self.assertIn(palette, result.text)
            self.assertIn("id: en, index: 0", result.text)
            self.assertEqual(source.with_suffix(".sub").read_bytes(), bitmap_packet() * 3)
