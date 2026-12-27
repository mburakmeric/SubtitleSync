"""Search OpenSubtitles.com and save a Turkish SRT beside a video."""

from dataclasses import dataclass
from io import BytesIO
from itertools import count
import json
import os
from pathlib import Path
import re
import struct
from tempfile import NamedTemporaryFile
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile

from subtitle_formats import load_subtitle


USER_AGENT = "SubtitleSync v1.1.0"
API_KEY_FILE = "open subtitles.txt"
API_HOST = "api.opensubtitles.com"
API_HOSTS = {API_HOST, "vip-api.opensubtitles.com"}
MAX_BYTES = 8 * 1024 * 1024
CHUNK_SIZE = 65536
EPISODE = re.compile(r"\b(?:s(\d{1,2})[ ._-]*e(\d{1,3})|(\d{1,2})x(\d{1,3}))\b", re.I)
RELEASE_TAG = re.compile(
    r"\b(?:\d{3,4}[pi]|[48]k|uhd|blu[ ._-]?ray|b[dr]rip|bdremux|remux|"
    r"web[ ._-]?(?:dl|rip)|hdtv|hdrip|dvdrip|[hx][ ._-]?26[45]|hevc|av1)\b",
    re.I,
)
YEAR = re.compile(r"(?:\s|\()(19\d{2}|20\d{2})\)?$")
KEY_LINE = re.compile(r"(?im)^\s*(?:opensubtitles[_ ]+)?api[_ -]*key\s*[:=]\s*([\w.-]+)\s*$")


class OpenSubtitlesError(RuntimeError):
    pass


@dataclass(frozen=True)
class Candidate:
    file_id: int
    title: str
    release: str
    exact: bool
    downloads: int


def read_api_key(directory: Path) -> str:
    # Windows can hide the final .txt when a file is renamed.
    for name in (API_KEY_FILE, API_KEY_FILE + ".txt"):
        try:
            raw = (directory / name).read_bytes()
            encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            text = raw.decode(encoding).strip()
        except (OSError, UnicodeError):
            continue
        if re.fullmatch(r"[\w.-]+", text):
            return text
        match = KEY_LINE.search(text)
        if match:
            return match[1]
    return ""


def moviehash(video: Path) -> str | None:
    with video.open("rb") as source:
        size = source.seek(0, os.SEEK_END)
        if size < 2 * CHUNK_SIZE:
            return None
        total = size
        for offset in (0, size - CHUNK_SIZE):
            source.seek(offset)
            chunk = source.read(CHUNK_SIZE)
            if len(chunk) != CHUNK_SIZE:
                raise OpenSubtitlesError("The video changed while it was being read.")
            total += sum(value for (value,) in struct.iter_unpack("<Q", chunk))
    return f"{total % (1 << 64):016x}"


def suggested_query(video: Path) -> str:
    name = re.sub(r"[._]+", " ", video.stem)
    episode = EPISODE.search(name)
    if episode:
        return name[:episode.end()].strip()
    release = RELEASE_TAG.search(name)
    return (name[:release.start()].strip(" -[]") if release else name.strip()) or video.stem


def search_parameters(query, fingerprint):
    query = query.strip().lower()
    params = {"languages": "tr", "foreign_parts_only": "exclude"}
    if fingerprint:
        params["moviehash"] = fingerprint
    episode = EPISODE.search(query)
    year = YEAR.search(query) if not episode else None
    if episode:
        season, number = episode.groups()[:2] if episode[1] else episode.groups()[2:]
        params.update(season_number=int(season), episode_number=int(number))
        query = query[:episode.start()].strip()
    elif year:
        params["year"] = int(year[1])
        query = query[:year.start()].rstrip(" (")
    if query:
        params["query"] = query
    return params


def release_terms(name):
    return set(re.findall(r"[^\W_]+", name.casefold()))


def candidates_from(rows, video):
    candidates = []
    video_terms = release_terms(video.stem)
    seen = set()
    for row in rows:
        attrs = row.get("attributes") or {}
        files = attrs.get("files") or []
        if attrs.get("language") != "tr" or attrs.get("foreign_parts_only") or len(files) != 1:
            continue
        file = files[0]
        file_id = file.get("file_id")
        if type(file_id) is not int or file_id <= 0 or file_id in seen:
            continue
        seen.add(file_id)
        feature = attrs.get("feature_details") or {}
        title = feature.get("movie_name") or feature.get("title") or "Unknown title"
        if feature.get("year"):
            title = f"{title} ({feature['year']})"
        candidates.append(Candidate(file_id, title, attrs.get("release") or file.get("file_name") or "",
                                    attrs.get("moviehash_match") is True, attrs.get("download_count") or 0))

    def rank(item):
        terms = release_terms(item.release)
        similarity = len(terms & video_terms) / len(terms | video_terms) if terms else 0
        return item.exact, similarity, item.downloads

    return sorted(candidates, key=rank, reverse=True)


class HTTPSRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        api_request = req.has_header("Api-key")
        if target.scheme != "https" or (api_request and target.netloc != urlsplit(req.full_url).netloc):
            raise OpenSubtitlesError("OpenSubtitles returned an unexpected redirect.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class OpenSubtitles:
    def __init__(self, api_key, username="", password=""):
        self.api_key = api_key
        self.username = username
        self.password = password
        self.token = None
        self.host = API_HOST
        self.opener = build_opener(HTTPSRedirects())

    def _read(self, request):
        try:
            with self.opener.open(request, timeout=12) as response:
                data = response.read(MAX_BYTES + 1)
        except HTTPError as ex:
            ex.close()
            messages = {
                401: "OpenSubtitles rejected the credentials or requires an account for this download.",
                403: "OpenSubtitles denied access. Check the API key and download quota.",
                406: "The OpenSubtitles download quota may have been reached.",
                429: "OpenSubtitles rate limit reached. Wait a moment and try again.",
            }
            raise OpenSubtitlesError(messages.get(ex.code, f"OpenSubtitles returned HTTP {ex.code}.")) from ex
        except (URLError, OSError) as ex:
            raise OpenSubtitlesError("Could not reach OpenSubtitles. Check your connection and try again.") from ex
        if len(data) > MAX_BYTES:
            raise OpenSubtitlesError("The OpenSubtitles response is too large.")
        return data

    def _api(self, endpoint, *, params=None, body=None):
        url = f"https://{self.host}/api/v1/{endpoint}"
        if params:
            url += "?" + urlencode(sorted(params.items()))
        headers = {"User-Agent": USER_AGENT, "Api-Key": self.api_key, "Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = Request(url, data=None if body is None else json.dumps(body).encode(), headers=headers)
        try:
            data = self._read(request)
        except OpenSubtitlesError as ex:
            if endpoint != "subtitles" or getattr(ex.__cause__, "code", None) != 429:
                raise
            sleep(2)
            data = self._read(request)
        try:
            result = json.loads(data)
        except ValueError as ex:
            raise OpenSubtitlesError("OpenSubtitles returned invalid JSON.") from ex
        if not isinstance(result, dict):
            raise OpenSubtitlesError("OpenSubtitles returned an unexpected response.")
        return result

    def search(self, video: Path, query: str):
        params = search_parameters(query, moviehash(video))
        result = self._api("subtitles", params=params)
        rows = result.get("data")
        if not isinstance(rows, list):
            raise OpenSubtitlesError("OpenSubtitles returned invalid search results.")
        return candidates_from(rows, video)

    def _login(self):
        if not (self.username or self.password) or self.token:
            return
        if not (self.username and self.password):
            raise OpenSubtitlesError("Set both OPENSUBTITLES_USERNAME and OPENSUBTITLES_PASSWORD.")
        result = self._api("login", body={"username": self.username, "password": self.password})
        host = result.get("base_url") or API_HOST
        token = result.get("token")
        if not isinstance(host, str) or host not in API_HOSTS or not isinstance(token, str) or not token:
            raise OpenSubtitlesError("OpenSubtitles returned an invalid login response.")
        self.host, self.token = host, token

    def download(self, video: Path, candidate: Candidate) -> Path:
        self._login()
        try:
            result = self._api("download", body={"file_id": candidate.file_id, "sub_format": "srt"})
        except OpenSubtitlesError as ex:
            if getattr(ex.__cause__, "code", None) == 401:
                self.host, self.token = API_HOST, None
            raise
        link = result.get("link")
        if not isinstance(link, str) or urlsplit(link).scheme != "https" or not urlsplit(link).hostname:
            raise OpenSubtitlesError("OpenSubtitles did not return a valid download link.")
        data = self._read(Request(link, headers={"User-Agent": USER_AGENT}))
        if data.startswith(b"PK\x03\x04"):
            data = unpack_srt(data)
        return save_srt(video, data)


def unpack_srt(data):
    try:
        with ZipFile(BytesIO(data)) as archive:
            files = [item for item in archive.infolist()
                     if not item.is_dir() and item.filename.lower().endswith(".srt")]
            if len(files) != 1 or files[0].file_size > MAX_BYTES:
                raise OpenSubtitlesError("The download must contain one usable SRT file.")
            with archive.open(files[0]) as subtitle:
                data = subtitle.read(MAX_BYTES + 1)
    except OpenSubtitlesError:
        raise
    except (BadZipFile, RuntimeError) as ex:
        raise OpenSubtitlesError("Could not read the downloaded subtitle archive.") from ex
    if len(data) > MAX_BYTES:
        raise OpenSubtitlesError("The downloaded subtitle is too large.")
    return data


def save_srt(video, data):
    with NamedTemporaryFile(dir=video.parent, prefix=".subtitle-", suffix=".srt", delete=False) as temp:
        path = Path(temp.name)
    try:
        path.write_bytes(data)
        try:
            load_subtitle(path)
        except ValueError as ex:
            raise OpenSubtitlesError("The downloaded SRT could not be read by Subtitle Sync.") from ex
        for number in count(1):
            suffix = ".tr.srt" if number == 1 else f".tr.{number}.srt"
            target = video.with_name(video.stem + suffix)
            try:
                if os.name == "nt":
                    path.rename(target)
                else:
                    target.hardlink_to(path)  # Publish without replacing an existing file.
                return target
            except FileExistsError:
                continue
    finally:
        path.unlink(missing_ok=True)
