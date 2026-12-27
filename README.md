# Subtitle Sync v1.0.0

A local Windows desktop application that automatically synchronizes a single
out-of-sync SubRip (.srt) subtitle file against a video's audio.

## Features
- Single video + single SRT input; no reference subtitle required
- Audio track selection, including the center channel of common 5.1 mixes
- Automatic offset and linear drift estimation, including common FPS conversions
- Possible cut mismatch warning when a single correction cannot explain a sustained timing jump
- Timestamp preview and separate UTF-8 SRT output
- Entirely local processing; no video or subtitle is uploaded

## Installation

Requirements: Python 3.12, FFmpeg and FFprobe, NumPy, SciPy and PySide6.
Install the Python dependencies:

```sh
python -m pip install -r requirements.txt
```

Place FFmpeg and FFprobe on PATH, or set FFMPEG_PATH to the full path of
ffmpeg.exe. The default Jellyfin Windows installation is also detected.

Run the application with:

```sh
python app.py
```

On Windows, double-click SubtitleSync.exe (the launcher) instead of running a batch file. The launcher uses the optional
SUBTITLE_SYNC_ENV environment variable (a Conda environment directory),
a default codex-dev Miniconda environment, or Python on PATH. Keep the EXE in
the project folder alongside the Python modules. The Python dependencies are
still required. The launcher source is Launcher.cs.

## Usage

Select the video and a single SRT file, choose the original audio track,
then click **Otomatik senkronla** (automatically synchronize). Review the
estimated offset and drift, then save the new SRT. The app saves beside the
video using its filename with the `.srt` extension. If the source subtitle is
already at that path, rename or move the source and select it again. The GUI
is in Turkish.

**Olası kurgu farkı** appears when the app finds evidence that the video and
subtitle may come from different cuts. Review the indicated time range and
check that the subtitle matches your video edition before saving.

## Method

Band-limited RMS audio features at 100 ms resolution; FFT-based coarse
correlation (±180 seconds, common frame-rate ratios); local alignment
and robust linear regression. A linear transformation is applied to
subtitle timestamps. The match score is a heuristic, not an accuracy
percentage.

## Tests

```sh
python -m unittest -v
```

The initial engine has been validated on synthetic offset/drift/FPS cases
and one full-length real-world film. It does not yet handle arbitrary
scene insertions/deletions, or guarantee a reliable match when dialogue
activity is sparse. Always preview uncertain matches.

## Version

1.0.0 — initial release.

