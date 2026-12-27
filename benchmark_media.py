"""Compare RMS and Silero on local media against a supplied reference SRT."""

import argparse
import subprocess
import tempfile
from pathlib import Path
from time import perf_counter

import numpy as np

from benchmark_engine import FAILURE_P95_SECONDS
from engine import CREATE_NO_WINDOW, Subtitle, extract_levels, find_ffmpeg, fit_alignment, probe_video


def vad_levels(video, track, ffmpeg, session):
    sample_rate = 8000
    chunk_samples = 256
    frame_samples = 800
    channel_filter = "pan=mono|c0=FC" if track.channels >= 6 else "anull"
    command = [
        ffmpeg, "-nostdin", "-v", "error", "-i", str(video), "-map", f"0:{track.index}",
        "-vn", "-af", channel_filter, "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "pipe:1",
    ]
    state = np.zeros((2, 1, 128), dtype=np.float32)
    model_input = np.zeros((1, 32 + chunk_samples), dtype=np.float32)
    sr = np.array(sample_rate, dtype=np.int64)
    probabilities = []
    samples_read = 0
    with subprocess.Popen(command, stdout=subprocess.PIPE, creationflags=CREATE_NO_WINDOW) as process:
        try:
            while raw := process.stdout.read(chunk_samples * 2):
                pcm = np.frombuffer(raw, dtype="<i2")
                samples_read += pcm.size
                model_input[:, 32:] = 0
                model_input[0, 32:32 + pcm.size] = pcm / np.float32(32768)
                probability, state = session.run(None, {"input": model_input, "state": state, "sr": sr})
                probabilities.append(float(probability.item()))
                model_input[:, :32] = model_input[:, -32:]
            if process.wait() != 0 or not probabilities:
                raise RuntimeError("FFmpeg did not produce readable audio")
        finally:
            if process.poll() is None:
                process.kill()

    # Integrate the piecewise-constant probabilities over the RMS frame grid.
    chunk_edges = np.minimum(np.arange(len(probabilities) + 1) * chunk_samples, samples_read)
    frame_edges = np.minimum(np.arange(0, samples_read + frame_samples, frame_samples), samples_read)
    integral = np.r_[0, np.cumsum(np.diff(chunk_edges) * probabilities)]
    average = np.diff(np.interp(frame_edges, chunk_edges, integral)) / np.diff(frame_edges)
    # Map linearly to the input range expected by the unmodified RMS matcher.
    return -68 + 45 * average


def evaluate(feature_extractor, damaged, reference, output, probe_seconds):
    started = perf_counter()
    sub = Subtitle.load(damaged)
    result = fit_alignment(feature_extractor(), sub)
    sub.write(output, result.rate, result.offset)
    elapsed = perf_counter() - started + probe_seconds
    restored = Subtitle.load(output)
    error = np.abs(np.column_stack((restored.starts - reference.starts, restored.ends - reference.ends)))
    p95 = float(np.quantile(error, 0.95))
    return (
        f"{error.mean() * 1000:.1f} | {np.sqrt(np.mean(error ** 2)) * 1000:.1f} | "
        f"{p95 * 1000:.1f} | {int(p95 > FAILURE_P95_SECONDS)}/1 | {elapsed:.2f}"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("--track", type=int, help="FFprobe stream index (defaults to default or first audio stream)")
    parser.add_argument("--model", type=Path, help="local Silero silero_vad.onnx file, optional")
    args = parser.parse_args()
    if args.model is not None and not args.model.is_file():
        parser.error("--model must be an existing ONNX file")

    ffmpeg, ffprobe = find_ffmpeg()
    started = perf_counter()
    duration, tracks = probe_video(args.video, ffprobe)
    probe_seconds = perf_counter() - started
    track = next((t for t in tracks if t.index == args.track), None)
    if args.track is None:
        track = next((t for t in tracks if t.default), tracks[0])
    if track is None:
        parser.error("--track must identify an audio stream")

    reference = Subtitle.load(args.reference)
    if reference.ends.max() > duration + 1:
        parser.error("reference subtitles extend past the end of the video")

    print(f"{duration:.1f} s, audio #{track.index} ({track.language}, {track.channels} channels), "
          f"{len(reference.starts)} cues", flush=True)
    print("| Method | MAE (ms) | RMSE (ms) | P95 (ms) | Failure | Time (s) |", flush=True)
    print("| --- | ---: | ---: | ---: | ---: | ---: |", flush=True)
    with tempfile.TemporaryDirectory() as folder:
        damaged = Path(folder) / "shifted.srt"
        corrected = Path(folder) / "corrected.srt"
        rate, offset = 1.00035, -11.25
        reference.write(damaged, 1 / rate, -offset / rate)
        rms = evaluate(lambda: extract_levels(args.video, track, duration, ffmpeg),
                       damaged, reference, corrected, probe_seconds)
        print(f"| RMS | {rms} |", flush=True)
        if args.model is not None:
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.intra_op_num_threads = 1
            options.inter_op_num_threads = 1
            session = ort.InferenceSession(str(args.model), options, providers=["CPUExecutionProvider"])
            vad = evaluate(lambda: vad_levels(args.video, track, ffmpeg, session),
                           damaged, reference, corrected, probe_seconds)
            print(f"| Silero VAD | {vad} |", flush=True)


if __name__ == "__main__":
    main()
