"""Retiming for external VobSub indexes and their MPEG-2 subtitle packets."""

from dataclasses import dataclass
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

import numpy as np

from engine import Subtitle, seconds, timestamp
from subtitle_formats import protect_sources, read_text

SPU_TICK = 1024 / 90000
IDX_TIME = r"\d{2,}:[0-5]\d:[0-5]\d:\d{3}"


def uint16(data, pos):
    return int.from_bytes(data[pos:pos + 2], "big")


def idx_seconds(text):
    clock, milliseconds = text.rsplit(":", 1)
    return seconds(clock + "." + milliseconds)


def spu_payload(data, pos, stream):
    """Read one SPU, retaining the original byte locations across PES packets."""
    payload = bytearray()
    positions = []
    size = 4
    while len(payload) < size:
        if pos + 6 > len(data) or data[pos:pos + 3] != b"\0\0\1":
            raise ValueError("Invalid VobSub packet position.")
        code = data[pos + 3]
        if code == 0xBA:
            if pos + 14 > len(data) or data[pos + 4] & 0xC0 != 0x40:
                raise ValueError("Expected a VobSub MPEG-2 pack.")
            pos += 14 + (data[pos + 13] & 7)
            continue
        end = pos + 6 + uint16(data, pos + 4)
        if end > len(data):
            raise ValueError("Truncated VobSub packet.")
        if code == 0xBD:
            if pos + 9 >= end or data[pos + 6] & 0xC0 != 0x80:
                raise ValueError("Invalid VobSub PES header.")
            first = pos + 9 + data[pos + 8]
            if first >= end or data[first] != 0x20 + stream:
                raise ValueError("VobSub packet does not match its index track.")
            payload.extend(data[first + 1:end])
            positions.extend(range(first + 1, end))
            if len(payload) >= 4:
                size = uint16(payload, 0)
                if size < 4:
                    raise ValueError("Invalid VobSub subpicture size.")
        elif code not in (0xBB, 0xBE, 0xBF):
            raise ValueError("Unsupported VobSub packet type.")
        pos = end
    return payload[:size], positions[:size]


def display_commands(payload, positions):
    pos = uint16(payload, 2)
    start, end, forced = None, None, None
    dates = []
    while 4 <= pos <= len(payload) - 4:
        date, following = uint16(payload, pos), uint16(payload, pos + 2)
        dates.append((positions[pos], positions[pos + 1], date))
        command = pos + 4
        while command < len(payload):
            opcode = payload[command]
            command += 1
            if opcode == 0xFF:
                break
            if opcode == 0 and forced is None:
                forced = date
            if opcode == 1 and start is None:
                start = date
            if opcode == 2:
                end = date
            if opcode > 6:
                raise ValueError("Unsupported VobSub display command.")
            command += (0, 0, 0, 2, 2, 6, 4)[opcode]
        if following == pos:
            if start is None:
                start = forced
            if start is not None and end is not None and end > start:
                return start, end, dates
            break
        if following < command:
            break
        pos = following
    raise ValueError("Could not read VobSub display times.")


@dataclass
class BitmapCue:
    line: int
    match: re.Match
    base: float
    start: float
    end: float
    dates: list


class VobSub(Subtitle):
    @classmethod
    def load(cls, path):
        index = path if path.suffix.lower() == ".idx" else path.with_suffix(".idx")
        bitmap = path if path.suffix.lower() == ".sub" else path.with_suffix(".sub")
        if not index.is_file() or not bitmap.is_file():
            raise ValueError("Select a VobSub .idx or .sub file with its matching companion in the same folder.")
        text, encoding = read_text(index)
        if not text.startswith("# VobSub index file"):
            raise ValueError(f"Invalid VobSub index in {index.name}.")
        data = bitmap.read_bytes()
        tracks = {}
        track = 0
        default_track = 0
        delay = 0
        lines = text.splitlines(keepends=True)
        delays = set()
        for i, line in enumerate(lines):
            if match := re.match(r"id:\s*[^,]+,\s*index:\s*(\d+)", line):
                track = int(match[1])
            elif match := re.match(r"langidx:\s*(\d+)", line):
                default_track = int(match[1])
            elif match := re.match(rf"delay:\s*([+-]?)({IDX_TIME})", line):
                delay = idx_seconds(match[2])
                delay *= -1 if match[1] == "-" else 1
                delays.add(i)
            elif line.startswith("timestamp:"):
                match = re.match(rf"timestamp:\s*({IDX_TIME}),\s*filepos:\s*([\da-fA-F]+)", line)
                if not match:
                    raise ValueError(f"Invalid VobSub timestamp at line {i + 1}.")
                base = idx_seconds(match[1]) + delay
                try:
                    payload, positions = spu_payload(data, int(match[2], 16), track)
                    start, end, dates = display_commands(payload, positions)
                except ValueError as exc:
                    raise ValueError(f"VobSub cue at index line {i + 1}: {exc}") from exc
                tracks.setdefault(track, []).append(
                    BitmapCue(i, match, base, base + start * SPU_TICK, base + end * SPU_TICK, dates)
                )
        if not tracks:
            raise ValueError("The VobSub index contains no subtitle tracks.")
        cues = tracks.get(default_track, next(iter(tracks.values())))
        if len(cues) < 3:
            raise ValueError("At least three cues are needed in the default VobSub track.")
        result = cls(index, text, encoding, np.array([cue.start for cue in cues]), np.array([cue.end for cue in cues]))
        result.bitmap, result.data, result.tracks, result.lines, result.delays = bitmap, data, tracks, lines, delays
        return result

    def source_paths(self):
        return self.path, self.bitmap

    def output_paths(self, target):
        return target, target.with_suffix(".sub")

    def adjusted_times(self, rate, offset, duration=None):
        starts, ends, affected = super().adjusted_times(rate, offset, duration)
        short = (ends - starts) < SPU_TICK
        return starts, np.where(short, starts, ends), affected | short

    def write(self, target, rate, offset, *, duration=None):
        protect_sources(self, target)
        lines = self.lines.copy()
        data = bytearray(self.data)
        for i in self.delays:
            lines[i] = ""
        kept = 0
        updated_dates = {}
        for cues in self.tracks.values():
            track = VobSub(self.path, "", self.encoding, np.array([c.start for c in cues]), np.array([c.end for c in cues]))
            starts, ends, _ = track.adjusted_times(rate, offset, duration)
            for cue, start, end in zip(cues, starts, ends):
                if end <= start:
                    lines[cue.line] = ""
                    continue
                kept += 1
                line = lines[cue.line]
                lines[cue.line] = line[:cue.match.start(1)] + timestamp(start).replace(",", ":") + line[cue.match.end(1):]
                max_tick = min(65535, int((end - start) / SPU_TICK))
                for high, low, date in cue.dates:
                    time = (cue.base + date * SPU_TICK) * rate + offset
                    tick = min(max_tick, max(0, round((time - start) / SPU_TICK)))
                    if updated_dates.setdefault(high, tick) != tick:
                        raise ValueError("A shared VobSub image needs conflicting timing adjustments.")
                    data[high], data[low] = divmod(tick, 256)
        if not kept:
            raise ValueError("No adjusted subtitle cues overlap the video.")

        # Prepare both outputs before replacing either destination.
        index, bitmap = self.output_paths(target)
        with TemporaryDirectory(dir=target.parent) as folder:
            staged_index, staged_bitmap, backup = (Path(folder) / name for name in ("new.idx", "new.sub", "old.sub"))
            staged_index.write_text("".join(lines), encoding="utf-8", newline="")
            staged_bitmap.write_bytes(data)
            if bitmap.exists():
                shutil.copy2(bitmap, backup)
            staged_bitmap.replace(bitmap)
            try:
                staged_index.replace(index)
            except OSError:
                if backup.exists():
                    backup.replace(bitmap)
                else:
                    bitmap.unlink()
                raise
