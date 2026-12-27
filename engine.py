from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import numpy as np
from scipy import signal, ndimage, optimize

STEP = 0.1
STAMP = re.compile(r"(?m)^(\d{2,}:\d{2}:\d{2}[,.]\d{3})(\s*-->\s*)(\d{2,}:\d{2}:\d{2}[,.]\d{3})")
SRT_SEPARATOR = re.compile(r"(\r?\n[ \t]*\r?\n(?:[ \t]*\r?\n)*)")
SRT_HEADER = re.compile(
    r"(?:[ \t]*\r?\n)*(?:[ \t]*(\d+)[ \t]*\r?\n)?[ \t]*"
    r"(\d{2,}:[0-5]\d:[0-5]\d[,.]\d{3})([ \t]*-->[ \t]*)"
    r"(\d{2,}:[0-5]\d:[0-5]\d[,.]\d{3})"
    r"(?:[ \t]+[XY][12]:-?\d+)*[ \t]*(?=\r?\n|\Z)"
)
RATES = np.unique([1., 24/25, 25/24, 1000/1001, 1001/1000, (24/1.001)/25, 25/(24/1.001)])
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

class Cancelled(Exception):
    pass

class NoUsableAudio(ValueError):
    pass

def seconds(t: str) -> float:
    h, m, s = t.replace(",", ".").split(":")
    return int(h)*3600 + int(m)*60 + float(s)

def timestamp(t: float) -> str:
    ms = max(0, round(t*1000))
    h, ms = divmod(ms,3600000); m, ms = divmod(ms,60000); s, ms = divmod(ms,1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

@dataclass
class Subtitle:
    precision: ClassVar[int] = 1000
    path: Path
    text: str
    encoding: str
    starts: np.ndarray
    ends: np.ndarray

    @classmethod
    def load(cls, path: str | Path):
        path = Path(path)
        raw = path.read_bytes()
        for enc in (["utf-16"] if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else ["utf-8-sig", "cp1254", "cp1252"]):
            try:
                text = raw.decode(enc); break
            except UnicodeDecodeError: pass
        else: raise ValueError(f"Could not decode {path.name}.")
        starts, ends = [], []
        for block in SRT_SEPARATOR.split(text)[::2]:
            if not block.strip():
                continue
            first_line = block.lstrip().splitlines()[0].strip()
            cue = first_line if first_line.isdecimal() else len(starts) + 1
            header = SRT_HEADER.match(block)
            if header is None:
                raise ValueError(f"Invalid SRT timestamp at cue {cue} in {path.name}.")
            start, end = seconds(header[2]), seconds(header[4])
            if end <= start:
                raise ValueError(f"End time must follow start time at cue {cue} in {path.name}.")
            starts.append(start)
            ends.append(end)
        if len(starts) < 3:
            raise ValueError(f"At least three subtitle cues are needed in {path.name}.")
        return cls(path, text, enc, np.array(starts), np.array(ends))

    def adjusted_times(self, rate: float, offset: float, duration: float | None = None):
        starts, ends = self.starts * rate + offset, self.ends * rate + offset
        limit = np.inf if duration is None else duration
        last_tick = np.floor(np.nextafter(limit * self.precision, np.inf)) / self.precision
        clipped_start = np.rint(np.clip(starts, 0, last_tick) * self.precision) / self.precision
        clipped_end = np.rint(np.clip(ends, 0, last_tick) * self.precision) / self.precision
        affected = (starts < 0) | (ends > limit) | (clipped_end <= clipped_start)
        return clipped_start, clipped_end, affected

    def source_paths(self):
        return (self.path,)

    def output_paths(self, target: Path):
        return (target,)

    def write(self, target: Path, rate: float, offset: float, *, duration: float | None = None):
        if target.resolve() == self.path.resolve():
            raise ValueError("The source subtitle cannot be overwritten.")
        starts, ends, _ = self.adjusted_times(rate, offset, duration)
        if not np.any(ends > starts):
            raise ValueError("No adjusted subtitle cues overlap the video.")
        parts = SRT_SEPARATOR.split(self.text)
        output = []
        cue = 0
        for i in range(0, len(parts), 2):
            block = parts[i]
            if not block.strip():
                output.append(block)
            else:
                start, end = starts[cue], ends[cue]
                cue += 1
                if end <= start:
                    continue
                header = SRT_HEADER.match(block)
                output.append(block[:header.start(2)] + timestamp(start) + header[3]
                              + timestamp(end) + block[header.end(4):])
            if i + 1 < len(parts):
                output.append(parts[i + 1])
        target.write_text("".join(output), encoding="utf-8", newline="")

@dataclass
class Track:
    index: int
    language: str
    title: str
    channels: int
    default: bool
    @property
    def label(self):
        return f"{self.index} · {self.language or 'und'} · {self.title or 'Audio'} · {self.channels} {'channel' if self.channels == 1 else 'channels'}"

@dataclass
class Result:
    subtitle: Subtitle
    rate: float
    offset: float
    score: float
    blocks: list[tuple[float, float, float]]
    residual: float

def find_ffmpeg() -> tuple[str, str]:
    locations = [os.environ.get("FFMPEG_PATH"), shutil.which("ffmpeg"), r"C:\Program Files\Jellyfin\Server\ffmpeg.exe"]
    for item in locations:
        if item and Path(item).is_file():
            probe = Path(item).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
            if probe.is_file(): return str(item), str(probe)
            probe_path = shutil.which("ffprobe")
            if probe_path: return str(item), probe_path
    raise FileNotFoundError("Could not find FFmpeg and FFprobe. Check PATH or FFMPEG_PATH.")

def probe_video(path, ffprobe):
    cmd = [ffprobe, "-v","error","-show_streams","-show_format","-of","json",str(path)]
    raw = subprocess.check_output(cmd, creationflags=CREATE_NO_WINDOW, stderr=subprocess.PIPE)
    data = json.loads(raw)
    duration = float(data["format"]["duration"])
    tracks = []
    for stream in data["streams"]:
        if stream.get("codec_type") != "audio": continue
        tags = stream.get("tags", {})
        tracks.append(Track(stream["index"],tags.get("language",""),tags.get("title",""),
                            stream.get("channels",1),bool(stream.get("disposition",{}).get("default",0))))
    if not tracks: raise ValueError("The video has no audio tracks.")
    return duration, tracks

def extract_levels(path, track, duration, ffmpeg, progress=lambda *_: None, cancel=None, *, segment=None):
    # Center channel isolates dialogue in conventional 5.1 mixes.
    filters = ("pan=mono|c0=FC," if track.channels >= 6 else "") + "highpass=f=220,lowpass=f=3500,aresample=8000"
    cmd = [ffmpeg, "-nostdin", "-v", "error"]
    if segment is not None:
        start, duration = segment
        cmd.extend(["-ss", f"{start:.3f}"])
    cmd.extend(["-i", str(path), "-map", f"0:{track.index}", "-vn"])
    if segment is not None:
        cmd.extend(["-t", f"{duration:.3f}"])
    cmd.extend(["-af", filters, "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"])
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
    levels = []
    try:
        while True:
            if cancel and cancel.is_set(): raise Cancelled()
            raw = proc.stdout.read(160000)
            if not raw: break
            pcm = np.frombuffer(raw[:len(raw)//2*2],dtype="<i2").astype(np.float32)/32768
            if len(pcm)%800: pcm = np.pad(pcm,(0,800-len(pcm)%800))
            rms = np.sqrt(np.mean(pcm.reshape(-1,800)**2,axis=1))
            levels.append(20*np.log10(np.maximum(rms,1e-5)))
            progress(min(.79, sum(len(x) for x in levels)*STEP/max(duration,1)*.8),"Analyzing audio…")
        if proc.wait() != 0: raise RuntimeError("FFmpeg could not read the audio track.")
        if not levels: raise RuntimeError("The audio track contains no samples.")
        return np.concatenate(levels)
    finally:
        if proc.poll() is None: proc.kill(); proc.wait()

def mask_for(sub: Subtitle, rate: float, n: int, offset: float=0):
    # Slightly trim display padding; union intervals to avoid double counting.
    a = np.clip(np.rint((sub.starts*rate+offset+.08)/STEP).astype(int),0,n)
    b = np.clip(np.rint((sub.ends*rate+offset-.08)/STEP).astype(int),0,n)
    b = np.maximum(a,b)
    diff = np.zeros(n+1,dtype=np.int32)
    np.add.at(diff,a,1); np.add.at(diff,b,-1)
    return (np.cumsum(diff[:-1])>0).astype(float)

def normalize(levels):
    x = np.clip(np.nan_to_num(levels,nan=-68,neginf=-68,posinf=-23),-68,-23).astype(float)
    # Remove slow scene-to-scene loudness variations; preserve speech/activity contrast.
    return x-ndimage.uniform_filter1d(x,size=401,mode="nearest")

def broad_search(x, sub, max_offset=180):
    n = len(x); best = None
    lag_limit = int(max_offset/STEP)
    for rate in RATES:
        # Allow subtitle timeline slightly beyond audio; compare with valid overlap.
        m = max(1, min(int(np.ceil(sub.ends.max()*rate/STEP))+1, n+lag_limit))
        y = mask_for(sub,rate,m)
        y -= y.mean()
        corr = signal.correlate(x,y,mode="full",method="fft")
        lags = signal.correlation_lags(n,m,mode="full")
        valid = (np.abs(lags)<=lag_limit)
        l = lags[valid]; c = corr[valid]
        if not len(c): continue
        idx = int(np.argmax(c)); score = c[idx]/(np.linalg.norm(y)*np.linalg.norm(x)+1e-9)
        guess=(float(score),float(rate),float(l[idx]*STEP))
        if best is None or guess[0]>best[0]: best=guess
    if best is None: raise ValueError("Could not calculate a match.")
    return best

def fit_alignment(levels, sub, max_offset=180, cancel=None):
    x=normalize(levels)
    if not x.size or np.ptp(x) <= 1e-6:
        raise NoUsableAudio("No usable audio was found. Select another audio track and try again.")
    initial_score,base_rate,base_off=broad_search(x,sub,max_offset)
    n=len(x); blocks=[]
    p=np.r_[0.,np.cumsum(x)]
    # Local search allows small drift not covered by common FPS ratios.
    for start in np.arange(0, min(sub.ends.max(),n*STEP/base_rate), 240):
        if cancel and cancel.is_set(): raise Cancelled()
        ix=(sub.starts>=start+5)&(sub.ends<start+235)
        if ix.sum()<8: continue
        aa=sub.starts[ix]*base_rate; bb=sub.ends[ix]*base_rate
        t=float(np.median(sub.starts[ix]))
        # Estimate score as speech activity during subtitles minus nearby background.
        offsets=np.arange(base_off-14,base_off+14.001,STEP)
        a=np.rint((aa[None,:]+offsets[:,None]+.08)/STEP).astype(int)
        b=np.rint((bb[None,:]+offsets[:,None]-.08)/STEP).astype(int)
        a=np.clip(a,0,n); b=np.clip(np.maximum(a,b),0,n)
        cnt=np.sum(b-a,axis=1)
        lo=np.clip(np.rint((aa.min()+offsets-4)/STEP).astype(int),0,n)
        hi=np.clip(np.rint((bb.max()+offsets+4)/STEP).astype(int),0,n)
        total=p[hi]-p[lo]; active=np.sum(p[b]-p[a],axis=1)
        scores=active/np.maximum(cnt,1)-(total-active)/np.maximum(hi-lo-cnt,1)
        scores[(cnt<30)|(hi-lo-cnt<30)]=-1e6
        i=int(np.argmax(scores)); peak=float(scores[i])
        if peak>1.0: blocks.append((t,float(offsets[i]),peak))
    if len(blocks)>=3:
        a=np.array(blocks); t=a[:,0]; d=a[:,1]; w=np.sqrt(np.maximum(a[:,2],.01))
        t0=np.median(t); scale=max(np.ptp(t),1)
        # Robust linear fit with soft-L1 loss; reject outlying local matches.
        def fun(v): return (v[0]+v[1]*(t-t0)/scale-d)*w
        fit=optimize.least_squares(fun,[base_off,0.],loss="soft_l1",f_scale=.5)
        slope=fit.x[1]/scale; off=fit.x[0]-slope*t0
        residuals=np.abs(off+slope*t-d)
        good=residuals<1.0
        if good.sum()>=3 and np.ptp(t[good])>240:
            model=np.polyfit(t[good],d[good],1,w=w[good])
            slope,off=map(float,model)
            residuals=np.abs(off+slope*t-d)
            residual=float(np.median(residuals[good]))
            rate=base_rate+slope
        else: rate=base_rate; off=base_off; residual=float(np.median(np.abs(d-base_off)))
    else: rate=base_rate; off=base_off; residual=float("nan")
    y=mask_for(sub,rate,n,off)
    y-=y.mean()
    score=float(np.dot(x,y)/(np.linalg.norm(x)*np.linalg.norm(y)+1e-9))
    return Result(sub,float(rate),float(off),score,blocks,residual)

