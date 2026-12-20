from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import yt_dlp

AUDIO_FORMATS = ["mp3", "m4a", "opus", "flac", "wav"]
AUDIO_QUALITIES = ["0", "320", "256", "192", "128"]  # kbps, 0 = best

VIDEO_FORMATS = ["mp4", "mkv", "webm"]
VIDEO_RESOLUTIONS = [
    "Best",
    "2160p (4K)",
    "1440p (2K)",
    "1080p",
    "720p",
    "480p",
    "360p",
]

SPOTIFY_FETCH_TIMEOUT = 15  # seconds per Spotify lookup or YouTube search
SPOTIFY_PLAYLIST_CAP = 100  # Spotify public embed pages return at most 100 tracks
SPOTIFY_URL_RE = re.compile(
    r"^https?://open\.spotify\.com/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?"
    r"(?:embed/)?(playlist|album|track)/([A-Za-z0-9]+)",
    re.IGNORECASE,
)
SPOTIFY_URI_RE = re.compile(
    r"^spotify:(playlist|album|track):([A-Za-z0-9]+)$",
    re.IGNORECASE,
)
NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.+?)</script>',
    re.DOTALL,
)
WINDOWS_BAD_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
FEAT_SEGMENT_RE = re.compile(r"\s*[\(\[]\s*(?:feat|ft)\.?\s+[^\)\]]+[\)\]]", re.IGNORECASE)
UNWANTED_AUDIO_TERMS = (
    "live",
    "cover",
    "karaoke",
    "instrumental",
    "slowed",
    "reverb",
    "sped up",
    "nightcore",
    "8d",
    "remix",
    "mashup",
    "acoustic",
    "demo",
    "piano",
    "tutorial",
    "reaction",
    "review",
    "teaser",
    "trailer",
    "loop",
    "1 hour",
    "10 hours",
    "parody",
    "bass boosted",
    "pitched",
)

CONFIG_DIR = Path(os.environ.get("APPDATA", Path.home())) / "VidNSong-Downloader"
CONFIG_FILE = CONFIG_DIR / "config.json"
LEGACY_CONFIG_FILE = Path(os.environ.get("APPDATA", Path.home())) / "YT-Song-Downloader" / "config.json"
DEFAULT_FOLDER = Path("C:/Music")


def get_default_folder() -> str:
    """Return the saved folder from config.json, or C:/Music on first run."""
    for path in (CONFIG_FILE, LEGACY_CONFIG_FILE):
        if path.is_file():
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    saved = data.get("output_folder")
                    if saved:
                        return str(saved)
            except Exception:
                pass
    return str(DEFAULT_FOLDER)


def save_default_folder(folder_path: str):
    """Save the chosen output folder into config.json."""
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump({"output_folder": folder_path}, f, indent=2)
    except Exception:
        pass


def normalize_text(value: str) -> str:
    """Clean non-breaking spaces and surrounding whitespace from Spotify strings."""
    return " ".join(value.replace("\xa0", " ").split())


def tokenize(text: str) -> set[str]:
    """Split text into lowercase word tokens across Latin and non-Latin scripts."""
    return set(re.findall(r"\w+", text.lower()))


def contains_term(text: str, term: str) -> bool:
    """Check whether a keyword/phrase appears as a whole word in text."""
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text) is not None


def sanitize_filename(name: str) -> str:
    """Make a track filename safe on Windows filesystems."""
    cleaned = WINDOWS_BAD_CHARS_RE.sub("_", normalize_text(name)).rstrip(" .")
    if not cleaned or cleaned.upper() in WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned or 'track'}"
    return cleaned[:180]


def resolve_spotify_short_url(url: str) -> str:
    """Resolve spotify.link / spoti.fi share URLs before parsing."""
    parsed = urllib.parse.urlparse(url)
    if parsed.netloc.lower() in ("spotify.link", "spoti.fi"):
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=SPOTIFY_FETCH_TIMEOUT) as resp:
            return resp.geturl()
    return url


def parse_spotify_url(url: str):
    """Return (kind, spotify_id) if url is a Spotify track/album/playlist, else None."""
    m = SPOTIFY_URI_RE.match(url) or SPOTIFY_URL_RE.match(url)
    if not m:
        return None
    return m.group(1).lower(), m.group(2)


def is_spotify_input(url: str) -> bool:
    """Detect Spotify links including short share links."""
    if parse_spotify_url(url):
        return True
    host = urllib.parse.urlparse(url).netloc.lower()
    return host in ("spotify.link", "spoti.fi", "open.spotify.com")


def fetch_spotify_tracks(kind: str, spotify_id: str):
    """Fetch public track metadata from Spotify's embed __NEXT_DATA__ payload."""
    embed_url = f"https://open.spotify.com/embed/{kind}/{spotify_id}"
    req = urllib.request.Request(embed_url, headers={"User-Agent": "Mozilla/5.0"})
    last_http_err = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=SPOTIFY_FETCH_TIMEOUT) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise ValueError(
                    "Spotify link not found or private. Make sure the playlist is public."
                ) from e
            if e.code in (502, 503, 504) and attempt == 0:
                last_http_err = e
                time.sleep(1.0)
                continue
            raise ValueError(f"Spotify returned HTTP {e.code}.") from e
        except Exception as e:
            raise ValueError(f"Could not reach Spotify: {e}") from e
    else:
        raise ValueError(f"Spotify returned HTTP {last_http_err.code}.") from last_http_err

    m = NEXT_DATA_RE.search(html)
    if not m:
        raise ValueError(
            "Could not read Spotify page data. The link may be private or Spotify changed its layout."
        )

    try:
        data = json.loads(m.group(1))
        entity = data["props"]["pageProps"]["state"]["data"]["entity"]
    except (KeyError, TypeError, json.JSONDecodeError) as e:
        raise ValueError(
            "Unexpected Spotify data format. Make sure the link is a public track, album, or playlist."
        ) from e

    if kind == "track":
        title = normalize_text(entity.get("title") or entity.get("name") or "")
        artists = [
            normalize_text(a.get("name", ""))
            for a in (entity.get("artists") or [])
            if a.get("name")
        ]
        artist = ", ".join(artists) or normalize_text(entity.get("subtitle") or "")
        primary_artist = artists[0] if artists else artist.split(",")[0].strip()
        duration_ms = entity.get("duration")
        if not title:
            raise ValueError("Spotify track metadata was empty.")
        return (
            title,
            [
                {
                    "title": title,
                    "artist": artist,
                    "primary_artist": primary_artist,
                    "duration_s": duration_ms / 1000.0 if duration_ms else None,
                    "album": None,
                }
            ],
            False,
        )

    collection_name = normalize_text(entity.get("name") or entity.get("title") or kind.title())
    album_name = collection_name if kind == "album" else None
    tracks = []
    for item in entity.get("trackList") or []:
        entity_type = item.get("entityType")
        if entity_type and entity_type != "track":
            continue
        title = normalize_text(item.get("title") or "")
        if not title:
            continue
        artist = normalize_text(item.get("subtitle") or "")
        primary_artist = artist.split(",")[0].strip() if artist else ""
        duration_ms = item.get("duration")
        tracks.append(
            {
                "title": title,
                "artist": artist,
                "primary_artist": primary_artist,
                "duration_s": duration_ms / 1000.0 if duration_ms else None,
                "album": album_name,
            }
        )

    if not tracks:
        raise ValueError(
            "No tracks found in that Spotify link. Make sure the playlist is public and contains songs."
        )
    truncated = kind == "playlist" and len(tracks) >= SPOTIFY_PLAYLIST_CAP
    return collection_name, tracks, truncated


def score_youtube_candidate(track: dict, entry: dict, mode: str):
    """Score one ytsearch result against Spotify metadata; return (score, overlap, diff)."""
    url = entry.get("url") or entry.get("webpage_url")
    if not url and entry.get("id"):
        url = f"https://www.youtube.com/watch?v={entry['id']}"
    if not url:
        return None

    cand_title = normalize_text(entry.get("title") or "")
    cand_title_lower = cand_title.lower()
    cand_channel = normalize_text(entry.get("channel") or entry.get("uploader") or "")
    cand_channel_lower = cand_channel.lower()
    cand_dur = entry.get("duration")
    target_dur = track.get("duration_s")

    # Skip livestreams or entries without duration metadata when comparing length.
    if cand_dur is None:
        return None

    score = 0.0
    diff = None
    if target_dur is not None:
        diff = abs(cand_dur - target_dur)
        if diff <= 2:
            score += 50
        elif diff <= 5:
            score += 40
        elif diff <= 10:
            score += 25
        elif diff <= 15:
            score += 10
        elif diff <= 25:
            score -= 15 if mode == "Audio" else 0
        elif mode == "Video" and diff <= 45:
            score -= 5
        else:
            score -= 60

    spotify_title_lower = track["title"].lower()
    core_title = FEAT_SEGMENT_RE.sub("", track["title"]).strip() or track["title"]
    core_title_tokens = tokenize(core_title)
    cand_title_tokens = tokenize(cand_title)
    cand_all_tokens = cand_title_tokens | tokenize(cand_channel)

    if core_title_tokens:
        overlap = len(core_title_tokens & cand_title_tokens) / len(core_title_tokens)
    else:
        overlap = 0.0

    score += overlap * 35
    if overlap == 0:
        score -= 40

    primary_artist_tokens = tokenize(track.get("primary_artist") or "")
    if primary_artist_tokens:
        artist_overlap = len(primary_artist_tokens & cand_all_tokens) / len(primary_artist_tokens)
        score += artist_overlap * 25
        if cand_channel_lower.endswith("- topic") and artist_overlap >= 0.5:
            score += 15 if mode == "Audio" else 0

    for term in UNWANTED_AUDIO_TERMS:
        if contains_term(cand_title_lower, term) and not contains_term(spotify_title_lower, term):
            score -= 35

    is_music_video = any(
        contains_term(cand_title_lower, p)
        for p in ("official video", "official music video", "music video")
    )
    if mode == "Audio":
        if is_music_video:
            score -= 8
        if contains_term(cand_title_lower, "official audio"):
            score += 10
        elif contains_term(cand_title_lower, "lyrics") or contains_term(
            cand_title_lower, "lyric video"
        ):
            score += 3
    else:
        if is_music_video:
            score += 15

    return {
        "url": url,
        "title": cand_title,
        "channel": cand_channel,
        "duration": cand_dur,
        "score": score,
        "overlap": overlap,
        "diff": diff,
    }


def _search_youtube_candidates(query: str):
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "socket_timeout": SPOTIFY_FETCH_TIMEOUT,
        "retries": 1,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch5:{query}", download=False)
    return list((info or {}).get("entries") or [])


def find_best_youtube_match(track: dict, mode: str, timeout_s: float = SPOTIFY_FETCH_TIMEOUT):
    """Search YouTube for track with a hard wall-clock timeout and return the best match."""
    query = " ".join(p for p in (track.get("primary_artist"), track.get("title")) if p).strip()
    ex = ThreadPoolExecutor(max_workers=1)
    future = ex.submit(_search_youtube_candidates, query)
    try:
        entries = future.result(timeout=timeout_s)
    except FuturesTimeoutError as e:
        # Don't block in shutdown(wait=True) if the underlying network call is stuck.
        ex.shutdown(wait=False, cancel_futures=True)
        raise TimeoutError(f"Lookup timed out after {timeout_s:g}s") from e
    else:
        ex.shutdown(wait=False)

    scored = [
        res
        for entry in entries
        if (res := score_youtube_candidate(track, entry, mode)) is not None
    ]
    if not scored:
        raise LookupError("No usable YouTube results found")

    best = max(scored, key=lambda r: r["score"])
    if best["overlap"] < 0.5 or best["score"] < 25:
        raise LookupError(f"No close match found (best: '{best['title']}')")
    return best


class OverrideMetadataPP(yt_dlp.postprocessor.PostProcessor):
    """Apply clean Spotify title, artist, and album tags before FFmpegMetadata runs."""

    def __init__(self, title: str, artist: str, album: str | None = None):
        super().__init__()
        self._title = title
        self._artist = artist
        self._album = album

    def run(self, info):
        if self._title:
            info["title"] = self._title
            info["track"] = self._title
        if self._artist:
            info["artist"] = self._artist
            info["artists"] = [self._artist]
            info["uploader"] = self._artist
        if self._album:
            info["album"] = self._album
        return [], info


class App:
    def __init__(self, root):
        self.root = root
        root.title("VidNSong Downloader")
        root.geometry("700x540")
        self.msgs = queue.Queue()

        # Warn if FFmpeg is missing on startup
        if not shutil.which("ffmpeg"):
            messagebox.showwarning(
                "FFmpeg Not Found",
                "FFmpeg was not found on your system.\n\n"
                "FFmpeg is required for converting, merging, and tagging media. "
                "Please install FFmpeg (for example, run 'winget install ffmpeg') "
                "and restart the app.",
            )

        frm = ttk.Frame(root, padding=12)
        frm.pack(fill="both", expand=True)

        ttk.Label(
            frm,
            text="Media URL (YouTube, Spotify, TikTok, Twitter/X, Instagram, etc.):",
        ).pack(anchor="w")
        self.url = ttk.Entry(frm)
        self.url.pack(fill="x", pady=(0, 8))

        row = ttk.Frame(frm)
        row.pack(fill="x", pady=(0, 8))

        # Mode: Audio vs Video
        ttk.Label(row, text="Type:").pack(side="left")
        self.mode = ttk.Combobox(row, values=["Audio", "Video"], state="readonly", width=8)
        self.mode.set("Audio")
        self.mode.pack(side="left", padx=(4, 16))
        self.mode.bind("<<ComboboxSelected>>", self.on_mode_change)

        ttk.Label(row, text="Format:").pack(side="left")
        self.fmt = ttk.Combobox(row, values=AUDIO_FORMATS, state="readonly", width=8)
        self.fmt.set("mp3")
        self.fmt.pack(side="left", padx=(4, 16))

        self.lbl_quality = ttk.Label(row, text="Quality (kbps, 0 = best):")
        self.lbl_quality.pack(side="left")
        self.quality = ttk.Combobox(row, values=AUDIO_QUALITIES, width=12)
        self.quality.set("0")
        self.quality.pack(side="left", padx=4)

        row2 = ttk.Frame(frm)
        row2.pack(fill="x", pady=(0, 8))
        self.outdir = tk.StringVar(value=get_default_folder())
        ttk.Entry(row2, textvariable=self.outdir).pack(side="left", fill="x", expand=True)
        ttk.Button(row2, text="Browse", command=self.pick_dir).pack(side="left", padx=4)

        self.btn = ttk.Button(frm, text="Download", command=self.start)
        self.btn.pack(pady=4)
        self.status = ttk.Label(frm, text="Idle")
        self.status.pack(anchor="w")
        self.progress = ttk.Progressbar(frm, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=4)

        self.log = tk.Text(frm, height=12, state="disabled")
        self.log.tag_configure("error", foreground="#c62828")
        self.log.tag_configure("warn", foreground="#b26a00")
        self.log.pack(fill="both", expand=True)

        root.after(100, self.poll)

    def on_mode_change(self, event=None):
        if self.mode.get() == "Video":
            self.fmt.configure(values=VIDEO_FORMATS)
            self.fmt.set("mp4")
            self.lbl_quality.configure(text="Resolution:")
            self.quality.configure(values=VIDEO_RESOLUTIONS)
            self.quality.set("Best")
        else:
            self.fmt.configure(values=AUDIO_FORMATS)
            self.fmt.set("mp3")
            self.lbl_quality.configure(text="Quality (kbps, 0 = best):")
            self.quality.configure(values=AUDIO_QUALITIES)
            self.quality.set("0")

    def pick_dir(self):
        d = filedialog.askdirectory(initialdir=self.outdir.get())
        if d:
            self.outdir.set(d)
            save_default_folder(d)

    def log_line(self, text, tag=None):
        self.log.configure(state="normal")
        if tag:
            self.log.insert("end", text + "\n", tag)
        else:
            self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def start(self):
        url = self.url.get().strip()
        if not url:
            messagebox.showwarning("Missing URL", "Paste a media link first.")
            return
        folder = self.outdir.get().strip()
        if not folder:
            messagebox.showwarning("Missing folder", "Choose a folder to save to.")
            return
        save_default_folder(folder)
        mode = self.mode.get()
        fmt = self.fmt.get()
        quality = self.quality.get()
        self.btn.configure(state="disabled")
        self.progress["value"] = 0
        threading.Thread(
            target=self.worker, args=(url, folder, mode, fmt, quality), daemon=True
        ).start()

    def build_ydl_opts(self, out: Path, mode: str, fmt: str, quality: str, filename=None, hook=None):
        out_name = f"{filename}.%(ext)s" if filename else "%(title)s.%(ext)s"
        base_opts = {
            "outtmpl": str(out / out_name),
            "writethumbnail": True,
            "progress_hooks": [hook or self.hook],
            "socket_timeout": SPOTIFY_FETCH_TIMEOUT,
            "retries": 2,
            "fragment_retries": 2,
            "quiet": True,
            "no_warnings": True,
        }

        if mode == "Video":
            res_map = {
                "Best": None,
                "2160p (4K)": 2160,
                "1440p (2K)": 1440,
                "1080p": 1080,
                "720p": 720,
                "480p": 480,
                "360p": 360,
            }
            h = res_map.get(quality)
            if h:
                format_selector = f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"
            else:
                format_selector = "bestvideo+bestaudio/best"

            base_opts["format"] = format_selector
            base_opts["merge_output_format"] = fmt
            base_opts["postprocessors"] = [
                {"key": "FFmpegMetadata", "add_metadata": True},
                {"key": "EmbedThumbnail"},
            ]
        else:
            base_opts["format"] = "bestaudio/best"
            base_opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": fmt,
                    "preferredquality": quality,
                },
                {"key": "FFmpegMetadata", "add_metadata": True},
                {"key": "EmbedThumbnail"},
            ]
        return base_opts

    def hook(self, d):
        # Runs in the worker thread, so it only queues messages for the UI.
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                self.msgs.put(("progress", d.get("downloaded_bytes", 0) / total * 100))
            self.msgs.put(("status", f"Downloading {d.get('_percent_str', '').strip()}"))
        elif d["status"] == "finished":
            title = d.get("info_dict", {}).get("title", "media")
            self.msgs.put(("log", f"Downloaded: {title}"))
            self.msgs.put(("status", "Processing, merging, and tagging..."))

    def make_spotify_hook(self, index: int, total_tracks: int, label: str):
        def _hook(d):
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                pct = (d.get("downloaded_bytes", 0) / total * 100) if total else 0
                overall = ((index - 1) + pct / 100.0) / total_tracks * 100
                self.msgs.put(("progress", overall))
                pct_text = d.get("_percent_str", "").strip()
                self.msgs.put(
                    ("status", f"[{index}/{total_tracks}] Downloading {pct_text}: {label}")
                )
            elif d["status"] == "finished":
                self.msgs.put(
                    ("status", f"[{index}/{total_tracks}] Processing and tagging: {label}")
                )

        return _hook

    def worker_spotify(self, url: str, out: Path, mode: str, fmt: str, quality: str):
        self.msgs.put(("status", "Reading Spotify link..."))
        resolved = resolve_spotify_short_url(url)
        parsed = parse_spotify_url(resolved)
        if not parsed:
            raise ValueError(
                "Unsupported Spotify link. Use a public track, album, or playlist URL."
            )

        kind, spotify_id = parsed
        name, tracks, truncated = fetch_spotify_tracks(kind, spotify_id)
        total_tracks = len(tracks)
        self.msgs.put(("log", f"Spotify {kind}: {name} ({total_tracks} tracks)"))
        if truncated:
            self.msgs.put(
                (
                    "log_warn",
                    f"Warning: Spotify's public embed only returns up to {SPOTIFY_PLAYLIST_CAP} tracks.",
                )
            )

        succeeded = 0
        skipped = []
        for idx, track in enumerate(tracks, start=1):
            label = f"{track['artist']} - {track['title']}" if track["artist"] else track["title"]
            self.msgs.put(("status", f"[{idx}/{total_tracks}] Searching YouTube: {label}"))

            try:
                match = find_best_youtube_match(track, mode, timeout_s=SPOTIFY_FETCH_TIMEOUT)
            except (TimeoutError, LookupError) as e:
                reason = str(e)
                skipped.append((label, reason))
                self.msgs.put(("log_error", f"ERROR [{idx}/{total_tracks}] Skipped {label}: {reason}"))
                self.msgs.put(("progress", idx / total_tracks * 100))
                continue
            except Exception as e:
                reason = f"Search error: {e}"
                skipped.append((label, reason))
                self.msgs.put(("log_error", f"ERROR [{idx}/{total_tracks}] Skipped {label}: {reason}"))
                self.msgs.put(("progress", idx / total_tracks * 100))
                continue

            diff_info = f"{match['diff']:.0f}s diff" if match["diff"] is not None else "length n/a"
            self.msgs.put(
                ("log", f"[{idx}/{total_tracks}] Match: {match['title']} ({diff_info})")
            )

            safe_name = sanitize_filename(label).replace("%", "%%")
            track_hook = self.make_spotify_hook(idx, total_tracks, label)
            opts = self.build_ydl_opts(out, mode, fmt, quality, filename=safe_name, hook=track_hook)
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ydl.add_post_processor(
                        OverrideMetadataPP(track["title"], track["artist"], track["album"]),
                        when="pre_process",
                    )
                    ydl.download([match["url"]])
                succeeded += 1
                self.msgs.put(("log", f"[{idx}/{total_tracks}] Saved: {label}"))
            except Exception as e:
                reason = f"Download failed: {e}"
                skipped.append((label, reason))
                self.msgs.put(("log_error", f"ERROR [{idx}/{total_tracks}] Skipped {label}: {reason}"))

            self.msgs.put(("progress", idx / total_tracks * 100))
            if idx < total_tracks:
                time.sleep(0.25)

        summary = f"Finished: {succeeded}/{total_tracks} downloaded"
        if skipped:
            summary += f", {len(skipped)} skipped."
            self.msgs.put(("log_warn", "Skipped tracks:"))
            for label, reason in skipped:
                self.msgs.put(("log_error", f"  - {label} ({reason})"))
        else:
            summary += "."
        self.msgs.put(("done", summary))

    def worker(self, url, folder, mode, fmt, quality):
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        try:
            if is_spotify_input(url):
                self.worker_spotify(url, out, mode, fmt, quality)
                return

            opts = self.build_ydl_opts(out, mode, fmt, quality)
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
            self.msgs.put(("done", "Finished."))
        except Exception as e:
            self.msgs.put(("error", f"Error: {e}"))

    def poll(self):
        try:
            while True:
                kind, value = self.msgs.get_nowait()
                if kind == "progress":
                    self.progress["value"] = value
                elif kind == "status":
                    self.status.configure(text=value)
                elif kind == "log":
                    self.log_line(value)
                elif kind == "log_error":
                    self.log_line(value, tag="error")
                elif kind == "log_warn":
                    self.log_line(value, tag="warn")
                elif kind in ("done", "error"):
                    self.status.configure(text=value)
                    self.log_line(value, tag="error" if kind == "error" else None)
                    self.progress["value"] = 100 if kind == "done" else 0
                    self.btn.configure(state="normal")
        except queue.Empty:
            pass
        self.root.after(100, self.poll)


def resource_path(name):
    """Find a bundled file both when running the script and inside the .exe."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


if __name__ == "__main__":
    root = tk.Tk()
    icon_path = resource_path("app_icon.ico")
    if icon_path.exists():
        try:
            root.iconbitmap(str(icon_path))
        except Exception:
            pass
    App(root)
    root.mainloop()
