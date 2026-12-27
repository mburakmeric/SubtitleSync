from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
from scipy import signal, ndimage, optimize

STEP = 0.1
STAMP = re.compile(r"(?m)^(\d{2,}:\d{2}:\d{2}[,.]\d{3})(\s*-->\s*)(\d{2,}:\d{2}:\d{2}[,.]\d{3})")
RATES = np.unique([1., 24/25, 25/24, 1000/1001, 1001/1000, (24/1.001)/25, 25/(24/1.001)])
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

class Cancelled(Exception):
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
        matches = list(STAMP.finditer(text))
        if len(matches) < 3:
            raise ValueError(f"Could not find valid SRT timestamps in {path.name}.")
        starts = np.array([seconds(m[1]) for m in matches])
        ends = np.array([seconds(m[3]) for m in matches])
        if np.any(ends <= starts):
            raise ValueError(f"Invalid subtitle time range in {path.name}.")
        return cls(path, text, enc, starts, ends)

    def write(self, target: Path, rate: float, offset: float):
        if target.resolve() == self.path.resolve():
            raise ValueError("The source subtitle cannot be overwritten.")
        def convert(m):
            a = seconds(m[1])*rate+offset
            b = seconds(m[3])*rate+offset
            return timestamp(a) + m[2] + timestamp(max(b, max(0,a)+.001))
        target.write_text(STAMP.sub(convert, self.text), encoding="utf-8", newline="")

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

def extract_levels(path, track, duration, ffmpeg, progress=lambda *_: None, cancel=None):
    # Center channel isolates dialogue in conventional 5.1 mixes.
    filters = ("pan=mono|c0=FC," if track.channels >= 6 else "") + "highpass=f=220,lowpass=f=3500,aresample=8000"
    cmd = [ffmpeg,"-nostdin","-v","error","-i",str(path),"-map",f"0:{track.index}","-vn",
           "-af",filters,"-ac","1","-ar","8000","-f","s16le","pipe:1"]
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
        m = max(1, min(int(np.ceil(sub.ends[-1]*rate/STEP))+1, n+lag_limit))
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

