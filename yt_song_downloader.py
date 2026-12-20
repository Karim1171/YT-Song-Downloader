from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import ctypes
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import yt_dlp

AUDIO_FORMATS = ["mp3", "m4a", "opus", "flac", "wav"]
LOSSLESS_FORMATS = {"flac", "wav"}
AUDIO_QUALITY_LABELS = ["Best", "320 kbps", "256 kbps", "192 kbps", "128 kbps"]
AUDIO_QUALITY_MAP = {
    "Best": "0",
    "320 kbps": "320",
    "256 kbps": "256",
    "192 kbps": "192",
    "128 kbps": "128",
    "Lossless": "0",
}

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
TITLE_STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "and", "or", "is", "by", "from",
}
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
                        return str(Path(saved))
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
    all_title_tokens = tokenize(core_title)
    core_title_tokens = (all_title_tokens - TITLE_STOPWORDS) or all_title_tokens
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


def find_youtube_matches(
    track: dict,
    mode: str,
    timeout_s: float = SPOTIFY_FETCH_TIMEOUT,
    max_candidates: int = 3,
):
    """Search YouTube for track with a hard timeout and return qualifying matches best-first."""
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

    scored.sort(key=lambda r: r["score"], reverse=True)
    best = scored[0]
    if best["overlap"] < 0.5 or best["score"] < 25:
        raise LookupError(f"No close match found (best: '{best['title']}')")
    # Alternate fallback uploads must match tightly so retries don't grab a different song.
    qualifying = [best] + [
        r
        for r in scored[1:]
        if r["overlap"] >= 0.75
        and r["score"] >= 45
        and (r["diff"] is None or r["diff"] <= (10 if mode == "Audio" else 25))
    ]
    return qualifying[:max_candidates]


def find_best_youtube_match(track: dict, mode: str, timeout_s: float = SPOTIFY_FETCH_TIMEOUT):
    """Convenience wrapper returning the single highest-scoring YouTube match."""
    return find_youtube_matches(track, mode, timeout_s=timeout_s, max_candidates=1)[0]


def cleanup_failed_download(out: Path, before_files: set[Path], stem: str):
    """Remove leftover thumbnail/partial files created by a failed download attempt."""
    for p in set(out.iterdir()) - before_files:
        if p.is_file() and p.name.startswith(stem):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass


def clean_error_text(err) -> str:
    """Collapse yt-dlp carriage returns and extra whitespace for single-line UI logs."""
    return " ".join(str(err).replace("\r", " ").split())


JS_RUNTIME_CANDIDATES = ("deno", "node", "bun", "quickjs")
JS_RUNTIME_LABELS = {
    "deno": "Deno",
    "node": "Node",
    "bun": "Bun",
    "quickjs": "QuickJS",
}


def detect_js_runtimes() -> dict:
    """Enable installed JS runtimes when yt_dlp_ejs is available to solve YouTube challenges."""
    try:
        import yt_dlp_ejs  # noqa: F401
    except ImportError:
        return {}
    runtimes = {}
    for name in JS_RUNTIME_CANDIDATES:
        path = shutil.which(name)
        if path:
            runtimes[name] = {"path": path}
    return runtimes


def is_403_error(err) -> bool:
    """Check whether a yt-dlp error looks like an HTTP 403 Forbidden response."""
    text = str(err).lower()
    return "403" in text and "forbidden" in text


def file_already_exists(path: Path) -> bool:
    """Return True when path is a non-empty file already saved on disk."""
    return path.is_file() and path.stat().st_size > 0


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


def is_windows_dark_mode() -> bool:
    """Read Windows AppsUseLightTheme setting; default to light if unavailable."""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return value == 0
    except Exception:
        return False


def get_palette(dark: bool) -> dict:
    """Restrained matte desktop palette aligned with Windows light or dark mode."""
    if dark:
        return {
            "bg": "#1c1c1e",
            "surface": "#141416",
            "control": "#27272a",
            "control_hover": "#323236",
            "border": "#38383d",
            "fg": "#ececef",
            "fg_muted": "#a0a0a8",
            "fg_dim": "#82828c",
            "accent": "#b83232",
            "accent_hover": "#c93a3a",
            "accent_pressed": "#9a2727",
            "accent_fg": "#f7f7f8",
            "accent_disabled_bg": "#4a2c2c",
            "accent_disabled_fg": "#a99a9a",
            "ok": "#6fbf73",
            "warn": "#d9a441",
            "error": "#e06c65",
            "log_fg": "#d4d4d8",
            "select_bg": "#3b4252",
            "select_fg": "#f4f4f5",
        }
    return {
        "bg": "#f3f3f4",
        "surface": "#ffffff",
        "control": "#e6e6e8",
        "control_hover": "#d8d8dc",
        "border": "#c8c8ce",
        "fg": "#1a1a1d",
        "fg_muted": "#55555e",
        "fg_dim": "#666670",
        "accent": "#a62626",
        "accent_hover": "#ba2f2f",
        "accent_pressed": "#8a1e1e",
        "accent_fg": "#ffffff",
        "accent_disabled_bg": "#d2a8a8",
        "accent_disabled_fg": "#f6f0f0",
        "ok": "#1f6f31",
        "warn": "#8a5a00",
        "error": "#b42318",
        "log_fg": "#242428",
        "select_bg": "#d4dff0",
        "select_fg": "#111114",
    }


def enable_dpi_awareness():
    """Keep fonts and hairline borders crisp on high-DPI Windows displays."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def apply_windows_titlebar_theme(root: tk.Tk, dark: bool):
    """Match the native Windows 10/11 titlebar to the app's dark or light palette."""
    if sys.platform != "win32":
        return
    try:
        was_withdrawn = root.state() == "withdrawn"
        if not was_withdrawn:
            root.withdraw()
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        val = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):
            res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)
            )
            if res == 0:
                break
        # Windows 10 doesn't repaint an existing titlebar until the frame updates.
        swp_flags = 0x0002 | 0x0001 | 0x0004 | 0x0020  # NOMOVE|NOSIZE|NOZORDER|FRAMECHANGED
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, swp_flags)
        if not was_withdrawn:
            root.deiconify()
            root.update_idletasks()
            ctypes.windll.user32.SendMessageW(hwnd, 0x0086, 0, 0)  # WM_NCACTIVATE false
            ctypes.windll.user32.SendMessageW(hwnd, 0x0086, 1, 0)  # WM_NCACTIVATE true
    except Exception:
        pass


class DownloadCancelled(Exception):
    """Raised internally when the user cancels an active download."""


class AutoScrollbar(ttk.Scrollbar):
    """Scrollbar that stays hidden until the paired widget actually overflows."""

    def set(self, first, last):
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.pack_forget()
        else:
            if not self.winfo_ismapped():
                self.pack(side="right", fill="y", padx=(0, 1), pady=1, before=self._partner)
        super().set(first, last)


class App:
    def __init__(self, root):
        self.root = root
        self.dark = is_windows_dark_mode()
        self.c = get_palette(self.dark)
        self.msgs = queue.Queue()
        self.has_log_content = False
        self.busy = False
        self.cancelling = False
        self.cancel_event = threading.Event()
        self.skipped_items: list[tuple[str, str]] = []
        self._full_status = "Ready"
        self._copy_token = 0
        self._last_audio_quality = "Best"
        self.ffmpeg_ok = shutil.which("ffmpeg") is not None
        self.js_runtimes = detect_js_runtimes()

        root.title("VidNSong Downloader")
        root.geometry("740x540")
        root.minsize(620, 460)
        root.configure(bg=self.c["bg"])
        apply_windows_titlebar_theme(root, self.dark)
        self._configure_styles()

        c = self.c
        self.font_ui = ("Segoe UI", 9)
        self.font_label = ("Segoe UI", 9)
        self.font_title = ("Segoe UI", 13, "bold")
        self.font_btn = ("Segoe UI", 9, "bold")
        self.font_mono = ("Consolas", 9)
        self._status_font = tkfont.Font(family="Segoe UI", size=9)

        root_pad = tk.Frame(root, bg=c["bg"], padx=20, pady=16)
        root_pad.pack(fill="both", expand=True)

        # Header
        header = tk.Frame(root_pad, bg=c["bg"])
        header.pack(fill="x", pady=(0, 12))
        tk.Label(
            header,
            text="VidNSong Downloader",
            font=self.font_title,
            bg=c["bg"],
            fg=c["fg"],
        ).pack(side="left")

        status_strip = tk.Frame(header, bg=c["bg"])
        status_strip.pack(side="right", pady=(4, 0))

        js_name = next((n for n in JS_RUNTIME_CANDIDATES if n in self.js_runtimes), None)
        if js_name:
            js_label = f"{JS_RUNTIME_LABELS[js_name]} installed"
            tk.Label(
                status_strip,
                text=js_label,
                font=("Segoe UI", 8),
                bg=c["bg"],
                fg=c["fg_muted"],
            ).pack(side="left")
        else:
            self._make_link_button(
                status_strip, "JS runtime missing", self.show_js_help, fg=c["warn"]
            ).pack(side="left")

        tk.Label(
            status_strip,
            text="  ·  ",
            font=("Segoe UI", 8),
            bg=c["bg"],
            fg=c["fg_dim"],
        ).pack(side="left")

        if self.ffmpeg_ok:
            tk.Label(
                status_strip,
                text="FFmpeg ready",
                font=("Segoe UI", 8),
                bg=c["bg"],
                fg=c["fg_muted"],
            ).pack(side="left")
        else:
            self._make_link_button(
                status_strip, "FFmpeg missing", self.show_ffmpeg_help, fg=c["warn"]
            ).pack(side="left")

        tk.Frame(root_pad, height=1, bg=c["border"]).pack(fill="x", pady=(0, 14))

        # URL input
        url_hdr = tk.Frame(root_pad, bg=c["bg"])
        url_hdr.pack(fill="x", pady=(0, 4))
        tk.Label(
            url_hdr, text="URL", font=self.font_label, bg=c["bg"], fg=c["fg"]
        ).pack(side="left")
        tk.Label(
            url_hdr,
            text="YouTube, Spotify, TikTok, X, Instagram, and more",
            font=("Segoe UI", 8),
            bg=c["bg"],
            fg=c["fg_muted"],
        ).pack(side="right")

        url_row = tk.Frame(root_pad, bg=c["bg"])
        url_row.pack(fill="x", pady=(0, 14))
        self.url_wrap, self.url = self._make_entry(url_row)
        self.url_wrap.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.url.bind("<Return>", lambda _e: self.start())
        self.url.bind("<KeyPress>", lambda _e: self._clear_field_error(self.url_wrap, self.url))
        self.paste_btn = self._make_secondary_button(
            url_row, "Paste", self.paste_url, width=7
        )
        self.paste_btn.pack(side="left", fill="y")

        # Options row
        opts_row = tk.Frame(root_pad, bg=c["bg"])
        opts_row.pack(fill="x", pady=(0, 14))

        type_grp = tk.Frame(opts_row, bg=c["bg"])
        type_grp.pack(side="left", padx=(0, 20))
        tk.Label(
            type_grp, text="Type", font=self.font_label, bg=c["bg"], fg=c["fg_muted"]
        ).pack(anchor="w", pady=(0, 4))

        self.mode = tk.StringVar(value="Audio")
        self.seg_frame = tk.Frame(
            type_grp,
            bg=c["border"],
            highlightthickness=1,
            highlightbackground=c["border"],
            bd=0,
        )
        self.seg_frame.pack(anchor="w")
        self.btn_mode_audio = tk.Button(
            self.seg_frame,
            text="Audio",
            font=self.font_ui,
            bd=0,
            relief="flat",
            highlightthickness=1,
            highlightbackground=c["surface"],
            highlightcolor=c["accent"],
            padx=14,
            pady=4,
            cursor="hand2",
            command=lambda: self.set_mode("Audio"),
        )
        self.btn_mode_audio.pack(side="left")
        tk.Frame(self.seg_frame, width=1, bg=c["border"]).pack(side="left", fill="y")
        self.btn_mode_video = tk.Button(
            self.seg_frame,
            text="Video",
            font=self.font_ui,
            bd=0,
            relief="flat",
            highlightthickness=1,
            highlightbackground=c["surface"],
            highlightcolor=c["accent"],
            padx=14,
            pady=4,
            cursor="hand2",
            command=lambda: self.set_mode("Video"),
        )
        self.btn_mode_video.pack(side="left")

        fmt_grp = tk.Frame(opts_row, bg=c["bg"])
        fmt_grp.pack(side="left", padx=(0, 20))
        tk.Label(
            fmt_grp, text="Format", font=self.font_label, bg=c["bg"], fg=c["fg_muted"]
        ).pack(anchor="w", pady=(0, 4))
        self.fmt = ttk.Combobox(
            fmt_grp, values=AUDIO_FORMATS, state="readonly", width=9, font=self.font_ui
        )
        self.fmt.set("mp3")
        self.fmt.pack(anchor="w")
        self.fmt.bind("<<ComboboxSelected>>", self._on_format_change)

        q_grp = tk.Frame(opts_row, bg=c["bg"])
        q_grp.pack(side="left")
        self.lbl_quality = tk.Label(
            q_grp,
            text="Quality",
            font=self.font_label,
            bg=c["bg"],
            fg=c["fg_muted"],
        )
        self.lbl_quality.pack(anchor="w", pady=(0, 4))
        self.quality = ttk.Combobox(
            q_grp, values=AUDIO_QUALITY_LABELS, state="readonly", width=14, font=self.font_ui
        )
        self.quality.set("Best")
        self.quality.pack(anchor="w")

        self._refresh_mode_buttons()

        # Save folder row
        tk.Label(
            root_pad, text="Save to", font=self.font_label, bg=c["bg"], fg=c["fg"]
        ).pack(anchor="w", pady=(0, 4))
        dir_row = tk.Frame(root_pad, bg=c["bg"])
        dir_row.pack(fill="x", pady=(0, 16))
        self.outdir = tk.StringVar(value=get_default_folder())
        self.dir_wrap, self.dir_entry = self._make_entry(dir_row, textvariable=self.outdir)
        self.dir_wrap.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.dir_entry.bind("<KeyPress>", lambda _e: self._clear_field_error(self.dir_wrap, self.dir_entry))
        self.browse_btn = self._make_secondary_button(
            dir_row, "Browse...", self.pick_dir, width=9
        )
        self.browse_btn.pack(side="left", fill="y", padx=(0, 6))
        self.open_btn = self._make_secondary_button(
            dir_row, "Open", self.open_outdir, width=6
        )
        self.open_btn.pack(side="left", fill="y")

        # Primary action + progress row
        act_row = tk.Frame(root_pad, bg=c["bg"])
        act_row.pack(fill="x", pady=(0, 16))

        self.btn = tk.Button(
            act_row,
            text="Download",
            width=12,
            font=self.font_btn,
            bg=c["accent"],
            fg=c["accent_fg"],
            activebackground=c["accent_pressed"],
            activeforeground=c["accent_fg"],
            disabledforeground=c["fg_dim"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=c["accent"],
            highlightcolor=c["fg"],
            pady=7,
            cursor="hand2",
            command=self._on_primary_click,
        )
        self.btn.pack(side="left", padx=(0, 14))
        self.btn.bind("<Enter>", lambda _e: self._hover_primary(True))
        self.btn.bind("<Leave>", lambda _e: self._hover_primary(False))

        prog_col = tk.Frame(act_row, bg=c["bg"])
        prog_col.pack(side="left", fill="x", expand=True)

        status_row = tk.Frame(prog_col, bg=c["bg"])
        status_row.pack(fill="x", pady=(0, 5))
        self.pct_label = tk.Label(
            status_row,
            text="",
            font=self.font_ui,
            bg=c["bg"],
            fg=c["fg_muted"],
            anchor="e",
        )
        self.pct_label.pack(side="right", padx=(8, 0))
        self.status = tk.Label(
            status_row,
            text="Ready",
            font=self.font_ui,
            bg=c["bg"],
            fg=c["fg_muted"],
            anchor="w",
        )
        self.status.pack(side="left", fill="x", expand=True)
        self.status.bind("<Configure>", lambda _e: self._render_status())

        self._progress_value = 0.0
        self.progress_canvas = tk.Canvas(
            prog_col,
            height=6,
            bg=c["control"],
            highlightthickness=0,
            bd=0,
        )
        self.progress_canvas.pack(fill="x")
        self._progress_rect = self.progress_canvas.create_rectangle(
            0, 0, 0, 6, fill=c["accent"], outline="", width=0
        )
        self.progress_canvas.bind("<Configure>", lambda _e: self._draw_progress())

        # Activity log
        log_hdr = tk.Frame(root_pad, bg=c["bg"])
        log_hdr.pack(fill="x", pady=(0, 5))
        tk.Label(
            log_hdr, text="Activity", font=self.font_label, bg=c["bg"], fg=c["fg_muted"]
        ).pack(side="left")
        self.clear_btn = self._make_link_button(log_hdr, "Clear", self.clear_log)
        self.clear_btn.pack(side="right")
        self.copy_btn = self._make_link_button(log_hdr, "Copy log", self.copy_log)
        self.copy_btn.pack(side="right", padx=(0, 12))
        self.copy_skipped_btn = self._make_link_button(
            log_hdr, "Copy skipped", self.copy_skipped, fg=c["warn"]
        )

        log_frame = tk.Frame(
            root_pad,
            bg=c["surface"],
            highlightthickness=1,
            highlightbackground=c["border"],
            highlightcolor=c["border"],
        )
        log_frame.pack(fill="both", expand=True)

        self.log = tk.Text(
            log_frame,
            height=10,
            state="disabled",
            wrap="word",
            font=self.font_mono,
            bg=c["surface"],
            fg=c["log_fg"],
            insertbackground=c["fg"],
            selectbackground=c["select_bg"],
            selectforeground=c["select_fg"],
            relief="flat",
            bd=0,
            padx=10,
            pady=8,
        )
        self.scrollbar = AutoScrollbar(
            log_frame,
            orient="vertical",
            command=self.log.yview,
            style="Flat.Vertical.TScrollbar",
        )
        self.scrollbar._partner = self.log
        self.log.configure(yscrollcommand=self.scrollbar.set)
        self.log.pack(side="left", fill="both", expand=True)

        self.log.tag_configure("ok", foreground=c["ok"])
        self.log.tag_configure("warn", foreground=c["warn"])
        self.log.tag_configure("error", foreground=c["error"])
        self.log.tag_configure("empty", foreground=c["fg_dim"])
        self._show_empty_log()

        root.bind("<Control-l>", self._focus_url)
        root.bind("<Control-L>", self._focus_url)
        root.bind("<Escape>", lambda _e: self.cancel() if self.busy else None)

        self.url.focus_set()
        root.after(100, self.poll)

    def _configure_styles(self):
        c = self.c
        style = ttk.Style(self.root)
        style.theme_use("clam")

        style.configure(
            "TCombobox",
            fieldbackground=c["surface"],
            background=c["control"],
            foreground=c["fg"],
            arrowcolor=c["fg_muted"],
            bordercolor=c["border"],
            lightcolor=c["control"],
            darkcolor=c["control"],
            padding=(8, 5),
            arrowsize=12,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", c["surface"]), ("disabled", c["bg"])],
            background=[("active", c["control_hover"]), ("pressed", c["control_hover"])],
            foreground=[("readonly", c["fg"]), ("disabled", c["fg_dim"])],
            bordercolor=[("focus", c["accent"])],
            lightcolor=[("focus", c["control"]), ("active", c["control_hover"])],
            darkcolor=[("focus", c["control"]), ("active", c["control_hover"])],
            selectbackground=[("readonly", c["surface"])],
            selectforeground=[("readonly", c["fg"])],
        )

        self.root.option_add("*TCombobox*Listbox.background", c["surface"])
        self.root.option_add("*TCombobox*Listbox.foreground", c["fg"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", c["select_bg"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", c["select_fg"])
        self.root.option_add("*TCombobox*Listbox.font", ("Segoe UI", 9))
        self.root.option_add("*TCombobox*Listbox.borderWidth", 0)

        style.layout(
            "Flat.Vertical.TScrollbar",
            [
                (
                    "Vertical.Scrollbar.trough",
                    {
                        "sticky": "ns",
                        "children": [
                            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})
                        ],
                    },
                )
            ],
        )
        style.configure(
            "Flat.Vertical.TScrollbar",
            troughcolor=c["surface"],
            background=c["control"],
            bordercolor=c["surface"],
            lightcolor=c["control"],
            darkcolor=c["control"],
            troughrelief="flat",
            relief="flat",
            gripcount=0,
            width=8,
            borderwidth=0,
        )
        style.map(
            "Flat.Vertical.TScrollbar",
            background=[("active", c["control_hover"]), ("pressed", c["border"])],
        )

    def _make_entry(self, parent, textvariable=None):
        c = self.c
        wrap = tk.Frame(
            parent,
            bg=c["surface"],
            highlightthickness=1,
            highlightbackground=c["border"],
            highlightcolor=c["accent"],
        )
        entry = tk.Entry(
            wrap,
            textvariable=textvariable,
            font=self.font_ui,
            bg=c["surface"],
            fg=c["fg"],
            disabledbackground=c["bg"],
            disabledforeground=c["fg_muted"],
            insertbackground=c["fg"],
            selectbackground=c["select_bg"],
            selectforeground=c["select_fg"],
            relief="flat",
            bd=0,
        )
        entry.pack(fill="x", expand=True, padx=9, pady=6)
        entry.bind(
            "<FocusIn>",
            lambda _e: wrap.configure(highlightbackground=c["accent"]),
        )
        entry.bind(
            "<FocusOut>",
            lambda _e: wrap.configure(highlightbackground=c["border"]),
        )
        self._attach_context_menu(entry)
        return wrap, entry

    def _attach_context_menu(self, widget):
        c = self.c
        menu = tk.Menu(
            widget,
            tearoff=0,
            bg=c["control"],
            fg=c["fg"],
            activebackground=c["accent"],
            activeforeground=c["accent_fg"],
            bd=1,
            relief="flat",
        )
        menu.add_command(label="Cut", command=lambda: widget.event_generate("<<Cut>>"))
        menu.add_command(label="Copy", command=lambda: widget.event_generate("<<Copy>>"))
        menu.add_command(label="Paste", command=lambda: widget.event_generate("<<Paste>>"))
        menu.add_separator()
        menu.add_command(label="Select all", command=lambda: widget.select_range(0, "end"))
        widget.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))

    def _make_secondary_button(self, parent, text, command, width=None):
        c = self.c
        btn = tk.Button(
            parent,
            text=text,
            width=width,
            font=self.font_ui,
            bg=c["control"],
            fg=c["fg"],
            activebackground=c["border"],
            activeforeground=c["fg"],
            disabledforeground=c["fg_dim"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=c["border"],
            highlightcolor=c["accent"],
            pady=5,
            cursor="hand2",
            command=command,
        )
        btn.bind(
            "<Enter>",
            lambda _e: btn.configure(bg=c["control_hover"])
            if str(btn["state"]) != "disabled"
            else None,
        )
        btn.bind(
            "<Leave>",
            lambda _e: btn.configure(bg=c["control"])
            if str(btn["state"]) != "disabled"
            else None,
        )
        return btn

    def _make_link_button(self, parent, text, command, fg=None):
        c = self.c
        base_fg = fg or c["fg_muted"]
        btn = tk.Button(
            parent,
            text=text,
            font=("Segoe UI", 8),
            bg=c["bg"],
            fg=base_fg,
            activebackground=c["bg"],
            activeforeground=c["fg"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=c["bg"],
            highlightcolor=c["accent"],
            padx=3,
            pady=1,
            cursor="hand2",
            command=command,
        )
        btn.bind("<Enter>", lambda _e: btn.configure(fg=c["fg"]))
        btn.bind("<Leave>", lambda _e: btn.configure(fg=base_fg))
        return btn

    def _hover_primary(self, entering: bool):
        if str(self.btn["state"]) == "disabled":
            return
        if self.busy:
            self.btn.configure(bg=self.c["control_hover"] if entering else self.c["control"])
        else:
            self.btn.configure(bg=self.c["accent_hover"] if entering else self.c["accent"])

    def _refresh_mode_buttons(self):
        c = self.c
        active = self.mode.get()
        for name, btn in (("Audio", self.btn_mode_audio), ("Video", self.btn_mode_video)):
            if name == active:
                btn.configure(
                    bg=c["control_hover"],
                    fg=c["fg"],
                    disabledforeground=c["fg_dim"],
                    activebackground=c["control_hover"],
                    activeforeground=c["fg"],
                    highlightbackground=c["control_hover"],
                    font=("Segoe UI", 9, "bold"),
                )
            else:
                btn.configure(
                    bg=c["surface"],
                    fg=c["fg_muted"],
                    disabledforeground=c["fg_dim"],
                    activebackground=c["control"],
                    activeforeground=c["fg"],
                    highlightbackground=c["surface"],
                    font=self.font_ui,
                )

    def _focus_url(self, _event=None):
        if not self.busy:
            self.url.focus_set()
            self.url.select_range(0, "end")
        return "break"

    def _clear_field_error(self, wrap, entry=None):
        is_focused = entry is not None and self.root.focus_get() is entry
        wrap.configure(highlightbackground=self.c["accent"] if is_focused else self.c["border"])

    def _set_field_error(self, wrap, entry, message: str):
        wrap.configure(highlightbackground=self.c["error"])
        entry.focus_set()
        self.set_status(message)

    def show_ffmpeg_help(self):
        messagebox.showinfo(
            "Install FFmpeg",
            "FFmpeg is required to convert audio, merge video streams, and embed tags.\n\n"
            "Open PowerShell or Command Prompt and run:\n"
            "    winget install ffmpeg\n\n"
            "Then restart VidNSong Downloader.",
        )

    def show_js_help(self):
        messagebox.showinfo(
            "Install a JS Runtime",
            "Node.js or Deno helps yt-dlp solve YouTube's JavaScript checks locally "
            "and avoid HTTP Error 403 errors.\n\n"
            "Open PowerShell or Command Prompt and install either one:\n"
            "    winget install OpenJS.NodeJS.LTS\n"
            "    winget install DenoLand.Deno\n\n"
            "Then restart VidNSong Downloader.",
        )

    def set_mode(self, mode: str):
        if self.busy:
            return
        self.mode.set(mode)
        self._refresh_mode_buttons()
        self.on_mode_change()

    def _on_format_change(self, _event=None):
        if self.mode.get() == "Audio":
            self._refresh_quality_state()

    def _refresh_quality_state(self):
        if self.mode.get() == "Video":
            self.lbl_quality.configure(text="Resolution")
            self.quality.configure(values=VIDEO_RESOLUTIONS, state="readonly")
            if self.quality.get() not in VIDEO_RESOLUTIONS:
                self.quality.set("Best")
            return

        self.lbl_quality.configure(text="Quality")
        if self.fmt.get() in LOSSLESS_FORMATS:
            current = self.quality.get()
            if current in AUDIO_QUALITY_LABELS:
                self._last_audio_quality = current
            self.quality.configure(values=["Lossless"], state="disabled")
            self.quality.set("Lossless")
        else:
            self.quality.configure(values=AUDIO_QUALITY_LABELS, state="readonly")
            if self.quality.get() not in AUDIO_QUALITY_LABELS:
                self.quality.set(self._last_audio_quality)

    def on_mode_change(self, event=None):
        self._refresh_mode_buttons()
        if self.mode.get() == "Video":
            self.fmt.configure(values=VIDEO_FORMATS)
            self.fmt.set("mp4")
            self.quality.configure(values=VIDEO_RESOLUTIONS, state="readonly")
            self.quality.set("Best")
        else:
            self.fmt.configure(values=AUDIO_FORMATS)
            self.fmt.set("mp3")
            self.quality.set(self._last_audio_quality)
        self._refresh_quality_state()

    def _set_busy(self, busy: bool):
        self.busy = busy
        self.cancelling = False
        c = self.c
        ctrl_state = "disabled" if busy else "normal"
        combo_state = "disabled" if busy else "readonly"
        for w in (
            self.url,
            self.paste_btn,
            self.btn_mode_audio,
            self.btn_mode_video,
            self.dir_entry,
            self.browse_btn,
        ):
            w.configure(state=ctrl_state)
        entry_bg = c["bg"] if busy else c["surface"]
        self.url_wrap.configure(bg=entry_bg)
        self.dir_wrap.configure(bg=entry_bg)
        if busy:
            self.url_wrap.configure(highlightbackground=c["border"])
            self.dir_wrap.configure(highlightbackground=c["border"])
        self.fmt.configure(state=combo_state)
        if busy:
            self.quality.configure(state="disabled")
            self.btn.configure(
                state="normal",
                text="Cancel",
                bg=c["control"],
                fg=c["fg"],
                highlightbackground=c["border"],
                activebackground=c["border"],
                activeforeground=c["fg"],
            )
            self.btn.focus_set()
        else:
            self._refresh_quality_state()
            self.btn.configure(
                state="normal",
                text="Download",
                bg=c["accent"],
                fg=c["accent_fg"],
                highlightbackground=c["accent"],
                activebackground=c["accent_pressed"],
                activeforeground=c["accent_fg"],
            )

    def _on_primary_click(self):
        if self.busy:
            self.cancel()
        else:
            self.start()

    def cancel(self):
        if not self.busy or self.cancelling:
            return
        self.cancelling = True
        self.cancel_event.set()
        self.btn.configure(
            state="disabled",
            text="Stopping...",
            bg=self.c["control"],
            fg=self.c["fg_dim"],
            highlightbackground=self.c["border"],
        )
        self.set_status("Stopping after current step...")

    def _truncate_status(self, text: str, max_px: int) -> str:
        if max_px <= 40 or self._status_font.measure(text) <= max_px:
            return text
        ellipsis = "..."
        lo, hi = 0, len(text)
        best = ellipsis
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = text[:mid].rstrip() + ellipsis
            if self._status_font.measure(cand) <= max_px:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        return best

    def _render_status(self):
        avail = self.status.winfo_width()
        if avail <= 20:
            self.status.configure(text=self._full_status)
        else:
            self.status.configure(text=self._truncate_status(self._full_status, avail - 4))

    def set_status(self, text: str):
        self._full_status = text
        self._render_status()

    def set_pct_text(self, text: str):
        self.pct_label.configure(text=text)

    def _flash_status_note(self, message: str):
        if self.busy:
            return
        prev = self._full_status
        self._copy_token += 1
        token = self._copy_token
        self.set_status(message)
        self.root.after(
            2200,
            lambda: self.set_status(prev)
            if (token == self._copy_token and not self.busy)
            else None,
        )

    def _refresh_skipped_button(self):
        if self.skipped_items:
            if not self.copy_skipped_btn.winfo_ismapped():
                self.copy_skipped_btn.pack(side="right", padx=(0, 12))
        else:
            self.copy_skipped_btn.pack_forget()

    def paste_url(self):
        try:
            text = self.root.clipboard_get().strip()
        except tk.TclError:
            return
        if text:
            self.url.delete(0, "end")
            self.url.insert(0, text)
            self._clear_field_error(self.url_wrap, self.url)
            self.url.focus_set()

    def open_outdir(self):
        folder = Path(self.outdir.get().strip())
        if folder.is_dir():
            try:
                os.startfile(str(folder))
            except Exception:
                pass
        else:
            self._flash_status_note("Folder does not exist yet.")

    def _draw_progress(self):
        w = max(0, self.progress_canvas.winfo_width())
        h = max(1, self.progress_canvas.winfo_height())
        fill_w = w * max(0.0, min(100.0, self._progress_value)) / 100.0
        self.progress_canvas.coords(self._progress_rect, 0, 0, fill_w, h)

    def set_progress(self, value: float):
        self._progress_value = float(value)
        self._draw_progress()

    def _show_empty_log(self):
        self.has_log_content = False
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        if self.ffmpeg_ok:
            self.log.insert(
                "end",
                "No activity yet. Paste a link above and press Enter or click Download.",
                "empty",
            )
        else:
            self.log.insert(
                "end",
                "FFmpeg was not found. Open PowerShell or Command Prompt, run "
                "'winget install ffmpeg', and restart the app.",
                "warn",
            )
        self.log.configure(state="disabled")

    def clear_log(self):
        self.skipped_items = []
        self._refresh_skipped_button()
        self._show_empty_log()

    def copy_log(self):
        content = self.log.get("1.0", "end").strip()
        if content and self.has_log_content:
            self.root.clipboard_clear()
            self.root.clipboard_append(content)
            self._flash_status_note("Log copied to clipboard.")

    def copy_skipped(self):
        if not self.skipped_items:
            return
        lines = [f"{label} — {reason}" for label, reason in self.skipped_items]
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(lines))
        self._flash_status_note(f"Copied {len(lines)} skipped track(s).")

    def pick_dir(self):
        d = filedialog.askdirectory(initialdir=self.outdir.get())
        if d:
            norm = str(Path(d))
            self.outdir.set(norm)
            self._clear_field_error(self.dir_wrap, self.dir_entry)
            save_default_folder(norm)

    def log_line(self, text, tag=None):
        self.log.configure(state="normal")
        if not self.has_log_content:
            self.log.delete("1.0", "end")
            self.has_log_content = True
        if tag is None and "] Saved: " in text:
            tag = "ok"
        if tag:
            self.log.insert("end", text + "\n", tag)
        else:
            self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def start(self):
        if self.busy:
            return
        url = self.url.get().strip()
        if not url:
            self._set_field_error(self.url_wrap, self.url, "Paste a media link first.")
            return
        folder = self.outdir.get().strip()
        if not folder:
            self._set_field_error(self.dir_wrap, self.dir_entry, "Choose a folder to save to.")
            return
        self._clear_field_error(self.url_wrap, self.url)
        self._clear_field_error(self.dir_wrap, self.dir_entry)
        save_default_folder(folder)

        mode = self.mode.get()
        fmt = self.fmt.get()
        raw_quality = self.quality.get()
        quality = AUDIO_QUALITY_MAP.get(raw_quality, "0") if mode == "Audio" else raw_quality

        self.skipped_items = []
        self._refresh_skipped_button()
        self.cancel_event.clear()
        self._set_busy(True)
        self.set_status("Starting...")
        self.set_pct_text("")
        self.set_progress(0)
        threading.Thread(
            target=self.worker, args=(url, folder, mode, fmt, quality), daemon=True
        ).start()

    def build_ydl_opts(
        self,
        out: Path,
        mode: str,
        fmt: str,
        quality: str,
        filename=None,
        hook=None,
        fallback_403: bool = False,
        match_filter=None,
    ):
        out_name = f"{filename}.%(ext)s" if filename else "%(title)s.%(ext)s"
        base_opts = {
            "outtmpl": str(out / out_name),
            "writethumbnail": True,
            "progress_hooks": [hook or self.hook],
            "socket_timeout": SPOTIFY_FETCH_TIMEOUT,
            "retries": 3,
            "fragment_retries": 3,
            "quiet": True,
            "no_warnings": True,
        }
        if self.js_runtimes:
            base_opts["js_runtimes"] = self.js_runtimes
        if match_filter is not None:
            base_opts["match_filter"] = match_filter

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
            if fallback_403:
                if h:
                    format_selector = (
                        f"bestvideo[height<={h}][protocol^=m3u8]+bestaudio[protocol^=m3u8]/"
                        f"best[height<={h}][protocol^=m3u8]/best[height<={h}]/best"
                    )
                else:
                    format_selector = (
                        "bestvideo[protocol^=m3u8]+bestaudio[protocol^=m3u8]/"
                        "best[protocol^=m3u8]/best"
                    )
            elif h:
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
            base_opts["format"] = (
                "bestaudio[ext=m4a]/bestaudio[protocol^=m3u8]/bestaudio/best"
                if fallback_403
                else "bestaudio/best"
            )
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
        if self.cancel_event.is_set():
            raise DownloadCancelled()
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                pct = d.get("downloaded_bytes", 0) / total * 100
                self.msgs.put(("progress", pct))
                self.msgs.put(("pct", f"{pct:.0f}%"))
            self.msgs.put(("status", "Downloading"))
        elif d["status"] == "finished":
            title = d.get("info_dict", {}).get("title", "media")
            self.msgs.put(("log", f"Downloaded: {title}"))
            self.msgs.put(("status", "Converting and tagging..."))
            self.msgs.put(("pct", ""))

    def make_spotify_hook(self, index: int, total_tracks: int, label: str):
        def _hook(d):
            if self.cancel_event.is_set():
                raise DownloadCancelled()
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                pct = (d.get("downloaded_bytes", 0) / total * 100) if total else 0
                overall = ((index - 1) + pct / 100.0) / total_tracks * 100
                self.msgs.put(("progress", overall))
                self.msgs.put(("status", f"[{index}/{total_tracks}] {label}"))
                self.msgs.put(("pct", f"{pct:.0f}%"))
            elif d["status"] == "finished":
                self.msgs.put(("status", f"[{index}/{total_tracks}] Tagging {label}"))
                self.msgs.put(("pct", ""))

        return _hook

    def worker_spotify(self, url: str, out: Path, mode: str, fmt: str, quality: str):
        self.msgs.put(("status", "Reading Spotify link..."))
        resolved = resolve_spotify_short_url(url)
        if self.cancel_event.is_set():
            raise DownloadCancelled()
        parsed = parse_spotify_url(resolved)
        if not parsed:
            raise ValueError(
                "Unsupported Spotify link. Use a public track, album, or playlist URL."
            )

        kind, spotify_id = parsed
        name, tracks, truncated = fetch_spotify_tracks(kind, spotify_id)
        if self.cancel_event.is_set():
            raise DownloadCancelled()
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
        existed = 0
        skipped = []
        cancelled = False
        for idx, track in enumerate(tracks, start=1):
            if self.cancel_event.is_set():
                cancelled = True
                break
            label = f"{track['artist']} - {track['title']}" if track["artist"] else track["title"]
            raw_stem = sanitize_filename(label)
            expected_path = out / f"{raw_stem}.{fmt}"
            if file_already_exists(expected_path):
                existed += 1
                self.msgs.put(("log", f"[{idx}/{total_tracks}] Already exists, skipped: {label}"))
                self.msgs.put(("progress", idx / total_tracks * 100))
                continue

            self.msgs.put(("status", f"[{idx}/{total_tracks}] Searching: {label}"))
            self.msgs.put(("pct", ""))

            try:
                matches = find_youtube_matches(track, mode, timeout_s=SPOTIFY_FETCH_TIMEOUT)
            except (TimeoutError, LookupError) as e:
                reason = clean_error_text(e)
                skipped.append((label, reason))
                self.msgs.put(("log_error", f"ERROR [{idx}/{total_tracks}] Skipped {label}: {reason}"))
                self.msgs.put(("progress", idx / total_tracks * 100))
                continue
            except Exception as e:
                reason = f"Search error: {clean_error_text(e)}"
                skipped.append((label, reason))
                self.msgs.put(("log_error", f"ERROR [{idx}/{total_tracks}] Skipped {label}: {reason}"))
                self.msgs.put(("progress", idx / total_tracks * 100))
                continue

            if self.cancel_event.is_set():
                cancelled = True
                break

            safe_name = raw_stem.replace("%", "%%")
            track_hook = self.make_spotify_hook(idx, total_tracks, label)
            last_error = None
            saved = False
            for attempt, match in enumerate(matches, start=1):
                if self.cancel_event.is_set():
                    cancelled = True
                    break
                diff_info = f"{match['diff']:.0f}s diff" if match["diff"] is not None else "length n/a"
                prefix = "Match" if attempt == 1 else f"Retry {attempt}/{len(matches)}"
                self.msgs.put(
                    ("log", f"[{idx}/{total_tracks}] {prefix}: {match['title']} ({diff_info})")
                )

                for fallback_403 in (False, True):
                    if self.cancel_event.is_set():
                        cancelled = True
                        break
                    opts = self.build_ydl_opts(
                        out,
                        mode,
                        fmt,
                        quality,
                        filename=safe_name,
                        hook=track_hook,
                        fallback_403=fallback_403,
                    )
                    before_files = set(out.iterdir())
                    try:
                        with yt_dlp.YoutubeDL(opts) as ydl:
                            ydl.add_post_processor(
                                OverrideMetadataPP(track["title"], track["artist"], track["album"]),
                                when="pre_process",
                            )
                            ydl.download([match["url"]])
                        saved = True
                        succeeded += 1
                        self.msgs.put(("log", f"[{idx}/{total_tracks}] Saved: {label}"))
                        break
                    except DownloadCancelled:
                        cleanup_failed_download(out, before_files, raw_stem)
                        cancelled = True
                        break
                    except Exception as e:
                        cleanup_failed_download(out, before_files, raw_stem)
                        last_error = clean_error_text(e)
                        if is_403_error(e) and not fallback_403:
                            self.msgs.put(
                                (
                                    "log_warn",
                                    f"[{idx}/{total_tracks}] Got 403; retrying with alternate stream format...",
                                )
                            )
                            continue
                        break

                if saved or cancelled:
                    break
                if attempt < len(matches):
                    self.msgs.put(
                        ("log_warn", f"[{idx}/{total_tracks}] Attempt {attempt} failed ({last_error}); trying another upload...")
                    )

            if cancelled:
                break

            if not saved:
                if is_403_error(last_error) and not self.js_runtimes:
                    last_error += " (tip: install Deno or Node.js if 403s persist)"
                reason = f"Download failed: {last_error}"
                skipped.append((label, reason))
                self.msgs.put(("log_error", f"ERROR [{idx}/{total_tracks}] Skipped {label}: {reason}"))

            self.msgs.put(("progress", idx / total_tracks * 100))
            if idx < total_tracks and self.cancel_event.wait(0.25):
                cancelled = True
                break

        self.msgs.put(("skipped", skipped))
        parts = [f"{succeeded}/{total_tracks} downloaded"]
        if existed:
            parts.append(f"{existed} already existed")
        if skipped:
            parts.append(f"{len(skipped)} skipped")
        if cancelled:
            self.msgs.put(("cancelled", f"Cancelled: {', '.join(parts)}."))
            return

        if skipped:
            self.msgs.put(("log_warn", "Skipped tracks:"))
            for label, reason in skipped:
                self.msgs.put(("log_error", f"  - {label} ({reason})"))
        self.msgs.put(("done", f"Finished: {', '.join(parts)}."))

    def worker(self, url, folder, mode, fmt, quality):
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        before_files = set(out.iterdir())
        try:
            if is_spotify_input(url):
                self.worker_spotify(url, out, mode, fmt, quality)
                return

            already_existed = set()
            downloaded_ids = set()
            ydl_ref = [None]

            def direct_hook(d):
                if d.get("status") == "finished":
                    vid_id = (d.get("info_dict") or {}).get("id")
                    if vid_id:
                        downloaded_ids.add(vid_id)
                self.hook(d)

            def skip_existing_filter(info, *, incomplete=False):
                if incomplete:
                    return None
                ydl = ydl_ref[0]
                if ydl is None:
                    return None
                try:
                    expected = Path(ydl.prepare_filename(info)).with_suffix(f".{fmt}")
                except Exception:
                    return None
                if file_already_exists(expected):
                    title = info.get("title") or expected.stem
                    vid_key = info.get("id") or expected.name
                    if vid_key not in downloaded_ids and vid_key not in already_existed:
                        already_existed.add(vid_key)
                        self.msgs.put(("log", f"Already exists, skipped: {title}"))
                    return f"Already exists: {expected.name}"
                return None

            last_error = None
            for fallback_403 in (False, True):
                opts = self.build_ydl_opts(
                    out,
                    mode,
                    fmt,
                    quality,
                    hook=direct_hook,
                    fallback_403=fallback_403,
                    match_filter=skip_existing_filter,
                )
                try:
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        ydl_ref[0] = ydl
                        ydl.download([url])
                    last_error = None
                    break
                except DownloadCancelled:
                    raise
                except Exception as e:
                    last_error = e
                    if is_403_error(e) and not fallback_403:
                        self.msgs.put(
                            ("log_warn", "Got 403; retrying with alternate stream format...")
                        )
                        continue
                    raise

            if last_error is not None:
                raise last_error

            n_dl = len(downloaded_ids)
            n_ex = len(already_existed)
            if n_ex and n_dl == 0:
                summary = f"Already downloaded ({n_ex} skipped)." if n_ex > 1 else "Already downloaded, skipped."
            elif n_ex:
                summary = f"Finished: {n_dl} downloaded, {n_ex} already existed."
            else:
                summary = "Finished."
            self.msgs.put(("done", summary))
        except DownloadCancelled:
            for p in set(out.iterdir()) - before_files:
                if p.is_file() and p.suffix.lower() in {".part", ".ytdl", ".temp", ".webp", ".jpg", ".jpeg", ".png"}:
                    try:
                        p.unlink(missing_ok=True)
                    except OSError:
                        pass
            self.msgs.put(("cancelled", "Cancelled."))
        except Exception as e:
            msg = clean_error_text(e)
            if is_403_error(e) and not self.js_runtimes:
                msg += " (tip: install Deno or Node.js if 403s persist)"
            self.msgs.put(("error", f"Error: {msg}"))

    def poll(self):
        try:
            while True:
                kind, value = self.msgs.get_nowait()
                if kind == "progress":
                    self.set_progress(value)
                elif kind == "status":
                    self.set_status(value)
                elif kind == "pct":
                    self.set_pct_text(value)
                elif kind == "skipped":
                    self.skipped_items = value
                    self._refresh_skipped_button()
                elif kind == "log":
                    self.log_line(value)
                elif kind == "log_error":
                    self.log_line(value, tag="error")
                elif kind == "log_warn":
                    self.log_line(value, tag="warn")
                elif kind in ("done", "error", "cancelled"):
                    self.set_status(value)
                    self.set_pct_text("")
                    tag = "error" if kind == "error" else ("warn" if kind == "cancelled" else None)
                    self.log_line(value, tag=tag)
                    if kind == "done":
                        self.set_progress(100)
                    elif kind == "error":
                        self.set_progress(0)
                    self._set_busy(False)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)


def resource_path(name):
    """Find a bundled file both when running the script and inside the .exe."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


if __name__ == "__main__":
    enable_dpi_awareness()
    root = tk.Tk()
    icon_path = resource_path("app_icon.ico")
    if icon_path.exists():
        try:
            root.iconbitmap(str(icon_path))
        except Exception:
            pass
    App(root)
    root.mainloop()
