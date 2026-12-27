# Subtitle Sync v1.1.0

A local Windows desktop application that automatically synchronizes a single
out-of-sync subtitle file against a video's audio.

## Features
- One video and one external subtitle input, with support for SRT, ASS, SSA, WebVTT, and VobSub
- Audio track selection, including the center channel of common 5.1 mixes
- Automatic offset and linear drift estimation, including common FPS conversions
- Possible cut mismatch warning when a single correction cannot explain a sustained timing jump
- Timestamp preview and export in the input format
- Optional Turkish subtitle search and download through OpenSubtitles.com
- Local synchronization. Online search sends the video fingerprint and search terms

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

On Windows, double-click `SubtitleSync.exe`. The launcher uses the optional
`SUBTITLE_SYNC_ENV` environment variable (a Conda environment directory),
a default codex-dev Miniconda environment, or Python on PATH. Keep the EXE in
the project folder alongside the Python modules. The Python dependencies are
still required. The launcher source is Launcher.cs.

## Usage

Select a video and a subtitle file, choose the original audio track, then
choose **Quick Sync** or **Full Sync**. Review the estimated offset and drift
before saving.

- **Quick Sync** starts with five minutes of dense subtitle timings and two
  one-minute checks near the start and end for videos at least 15 minutes long.
  It uses full audio when the samples cannot confirm the timing.
- **Full Sync** reads the entire audio track and checks for timing jumps
  throughout the video.

The app saves beside the video using its filename and the original subtitle
extension. If the source already occupies the output path, rename or move it
and select it again.

### Download Turkish subtitles

1. Create an API consumer and copy its key from the [OpenSubtitles.com consumers page](https://www.opensubtitles.com/en/consumers).
2. Save the key in `open subtitles.txt` beside `SubtitleSync.exe` or the video.
   Put the key on a line by itself or use `API key: your-key`. You can also set
   `OPENSUBTITLES_API_KEY` before starting the app.
3. Select a video and click **Find Turkish subtitles** to start the search.
4. Edit the suggested title and click **Search** again if needed. A movie query can end in a
   year and a series query can include an episode such as `S02E03`.
5. Select a result and click **Download and select**. Exact video matches appear
   first, followed by name matches ranked by release similarity. The SRT is saved
   as `<video>.tr.srt` and selected for synchronization. If that name is taken,
   the app saves to `<video>.tr.2.srt` or the next available name.

OpenSubtitles applies a daily download quota. To use your account's allowance,
set `OPENSUBTITLES_USERNAME` and `OPENSUBTITLES_PASSWORD` before starting the app.

For VobSub, keep the matching `.idx` and `.sub` files together. Select either
file. The app uses the default subtitle track for analysis and applies the
same adjustment to all tracks, then saves both files beside the video.
VobSub support covers MPEG-2 DVD subpictures with standard display commands.

ASS and SSA cues with timed effects are omitted if they cross a video boundary.
The preview flags these cues and asks for confirmation before export.

**Possible cut mismatch** appears when the app finds evidence that the video and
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

1.1.0 includes Quick Sync, Full Sync, Turkish subtitle search, and support for
ASS, SSA, WebVTT, and VobSub.

