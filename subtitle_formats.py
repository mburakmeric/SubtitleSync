"""Read external subtitles and preserve their native format on export."""

from dataclasses import dataclass
from pathlib import Path
import re

import numpy as np

from engine import SRT_SEPARATOR, Subtitle, seconds, timestamp

EXTENSIONS = (".srt", ".ass", ".ssa", ".vtt", ".idx", ".sub")
VTT_TIME = r"(?:\d{2,}:)?[0-5]\d:[0-5]\d\.\d{3}"
VTT_HEADER = re.compile(
    rf"(?:[^\r\n]*\r?\n)?(?P<start>{VTT_TIME})[ \t]+-->[ \t]+"
    rf"(?P<end>{VTT_TIME})(?=[ \t]|\r?$)", re.M,
)
ASS_TIME = re.compile(r"\d+:[0-5]\d:[0-5]\d\.\d{2}")
VTT_INLINE = re.compile(rf"<({VTT_TIME})>")
ASS_OVERRIDE = re.compile(r"\{[^{}]*\}")
ASS_EFFECT = re.compile(
    r"\\(?:(?P<karaoke>k[oft]?|K)(?P<ticks>\d+)|"
    r"(?P<name>move|fade|fad|t)\((?P<args>[^()]*))"
)

def has_timed_effects(payload):
    return any(ASS_EFFECT.search(block[0]) for block in ASS_OVERRIDE.finditer(payload))


def read_text(path):
    raw = path.read_bytes()
    encodings = ("utf-16",) if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else (
        "utf-8-sig", "cp1254", "cp1252",
    )
    for encoding in encodings:
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Could not decode {path.name}.")


def vtt_seconds(text):
    return seconds("00:" + text if text.count(":") == 1 else text)


def vtt_timestamp(value):
    return timestamp(value).replace(",", ".")


def ass_timestamp(value):
    hours, rest = vtt_timestamp(value).split(":", 1)
    return f"{int(hours)}:{rest[:-1]}"


def adjust_ass_effects(text, rate):
    if rate == 1:
        return text
    old_tick = new_tick = 0

    def replace(match):
        nonlocal old_tick, new_tick
        if tag := match["karaoke"]:
            ticks = int(match["ticks"])
            old_tick = ticks if tag == "kt" else old_tick + ticks
            next_tick = round(old_tick * rate)
            adjusted = next_tick if tag == "kt" else next_tick - new_tick
            new_tick = next_tick
            return f"\\{tag}{adjusted}"
        name = match["name"]
        values = match["args"].split(",")
        fields = {
            "move": (4, 5) if len(values) == 6 else (),
            "fade": (3, 4, 5, 6) if len(values) == 7 else (),
            "fad": (0, 1) if len(values) == 2 else (),
            "t": (0, 1) if len(values) >= 3 else (),
        }[name]
        if all(re.fullmatch(r"[+-]?\d+", values[i].strip()) for i in fields):
            for i in fields:
                values[i] = str(round(int(values[i]) * rate))
        return f"\\{name}(" + ",".join(values)

    return ASS_OVERRIDE.sub(lambda block: ASS_EFFECT.sub(replace, block[0]), text)


@dataclass
class TextCue:
    start: float
    end: float
    prefix: str
    separator: str
    suffix: str
    payload: str

    def render(self, start, end, rate, offset, ass):
        payload = self.payload
        if ass:
            payload = adjust_ass_effects(payload, rate)
            format_time = ass_timestamp
        else:
            previous = start

            def rewrite(match):
                nonlocal previous
                value = round(vtt_seconds(match[1]) * rate + offset, 3)
                if previous < value < end:
                    previous = value
                    return "<" + vtt_timestamp(value) + ">"
                return ""

            payload = VTT_INLINE.sub(rewrite, payload)
            format_time = vtt_timestamp
        return self.prefix + format_time(start) + self.separator + format_time(end) + self.suffix + payload


class TextSubtitle(Subtitle):
    def __init__(self, path, text, encoding, parts, ass):
        self.parts = parts
        self.ass = ass
        self.precision = 100 if ass else 1000
        cues = [part for part in parts if isinstance(part, TextCue)]
        self.timed_effects = np.array([ass and has_timed_effects(cue.payload) for cue in cues], dtype=bool)
        if len(cues) < 3:
            raise ValueError(f"At least three subtitle cues are needed in {path.name}.")
        for number, cue in enumerate(cues, 1):
            if cue.end <= cue.start:
                raise ValueError(f"End time must follow start time at cue {number} in {path.name}.")
        super().__init__(path, text, encoding, np.array([c.start for c in cues]), np.array([c.end for c in cues]))

    def adjusted_times(self, rate, offset, duration=None):
        starts, ends, affected = super().adjusted_times(rate, offset, duration)
        # Cropping a partial animated cue would change the effect's initial state.
        return starts, np.where(affected & self.timed_effects, starts, ends), affected

    def write(self, target, rate, offset, *, duration=None):
        protect_sources(self, target)
        starts, ends, _ = self.adjusted_times(rate, offset, duration)
        if not np.any(ends > starts):
            raise ValueError("No adjusted subtitle cues overlap the video.")
        output = []
        timings = iter(zip(starts, ends))
        for part in self.parts:
            if isinstance(part, str):
                output.append(part)
            else:
                start, end = next(timings)
                if end > start:
                    output.append(part.render(start, end, rate, offset, self.ass))
        target.write_text("".join(output), encoding="utf-8", newline="")


def read_vtt(path, text, encoding):
    parts = SRT_SEPARATOR.split(text)
    if not re.match(r"WEBVTT(?:[ \t]|\r?\n|$)", parts[0]):
        raise ValueError(f"Missing WEBVTT header in {path.name}.")
    for i in range(2, len(parts), 2):
        block = parts[i]
        if not block.strip() or re.match(r"(?:NOTE(?=[ \t\r\n]|$)|(?:STYLE|REGION)(?=\r?\n|$))", block):
            continue
        match = VTT_HEADER.match(block)
        if not match:
            raise ValueError(f"Invalid WebVTT cue in {path.name} at block {i // 2}.")
        line_end = block.find("\n", match.end("end"))
        if line_end < 0:
            line_end = len(block)
        parts[i] = TextCue(
            vtt_seconds(match["start"]), vtt_seconds(match["end"]),
            block[:match.start("start")], block[match.end("start"):match.start("end")],
            block[match.end("end"):line_end], block[line_end:],
        )
    return TextSubtitle(path, text, encoding, parts, ass=False)


def read_ass(path, text, encoding):
    in_events = False
    columns = None
    parts = []
    for line_number, line in enumerate(text.splitlines(keepends=True), 1):
        content = line.strip()
        if content.startswith("["):
            in_events = content.lower() == "[events]"
            columns = None
        if in_events and content.lower().startswith("format:"):
            columns = [col.strip().lower() for col in content.split(":", 1)[1].split(",")]
        if not in_events or not content.lower().startswith("dialogue:"):
            parts.append(line)
            continue
        try:
            start_col, end_col = columns.index("start"), columns.index("end")
            text_col = columns.index("text")
            if text_col != len(columns) - 1:
                raise ValueError("Text must be the final event field.")
            prefix, fields = line.split(":", 1)
            fields = fields.split(",", len(columns) - 1)
            begin, end = fields[start_col].strip(), fields[end_col].strip()
            if not ASS_TIME.fullmatch(begin) or not ASS_TIME.fullmatch(end):
                raise ValueError("Invalid timestamp.")
            # Store placeholders only for the two timestamp fields.
            sections = [prefix + ":"]
            for col, field in enumerate(fields[:text_col]):
                if col in (start_col, end_col):
                    sections[-1] += field[:len(field) - len(field.lstrip())]
                    sections.append(field[len(field.rstrip()):] + ",")
                else:
                    sections[-1] += field + ","
            if start_col > end_col:
                raise ValueError("Start must precede End in the event format.")
            parts.append(TextCue(seconds(begin), seconds(end), *sections, fields[text_col]))
        except (AttributeError, IndexError, ValueError) as exc:
            raise ValueError(f"Invalid ASS or SSA dialogue at line {line_number} in {path.name}.") from exc
    return TextSubtitle(path, text, encoding, parts, ass=True)


def protect_sources(subtitle, target):
    for output in subtitle.output_paths(target):
        for source in subtitle.source_paths():
            if output.resolve() == source.resolve() or (output.exists() and source.exists() and output.samefile(source)):
                raise ValueError("A source subtitle file cannot be overwritten.")


def load_subtitle(path):
    path = Path(path)
    extension = path.suffix.lower()
    if extension == ".srt":
        return Subtitle.load(path)
    if extension in (".idx", ".sub"):
        from vobsub import VobSub
        return VobSub.load(path)
    if extension not in EXTENSIONS:
        raise ValueError(f"Unsupported subtitle format: {path.suffix}")
    text, encoding = read_text(path)
    return read_vtt(path, text, encoding) if extension == ".vtt" else read_ass(path, text, encoding)
