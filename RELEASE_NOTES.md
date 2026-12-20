# Release Notes - v1.3.2

## Overview

v1.3.2 adds a live JS runtime indicator in the app header alongside FFmpeg and refreshes the README documentation.

## What's New in v1.3.2

- **Header JS Runtime Status**: Displays whichever runtime is detected at startup (`Deno installed`, `Node installed`, `Bun installed`, or `QuickJS installed`) next to `FFmpeg ready`, or a clickable amber `JS runtime missing` link with `winget` install instructions for Node.js and Deno.
- **Shortened Missing-Dependency Labels**: Tightened `FFmpeg missing` so both warnings fit cleanly side by side even at the minimum `620×460` window size.
- **Updated README**: Documented Spotify support, the optional Node.js/Deno requirement, `HTTP Error 403` troubleshooting, YouTube's bot sign-in prompt, the `Audio`/`Video` toggle, `Best`/`Lossless` quality handling, `Cancel`/`Esc`/`Ctrl+L`, and automatic skip-existing for playlists.

---

# Release Notes - v1.3.1

## Overview

v1.3.1 improves YouTube `HTTP 403` reliability by bundling `yt-dlp[default]` (`yt-dlp-ejs`) with automatic JS runtime detection and stream fallback, and adds automatic skipping for songs already saved in the same folder.

## What's New in v1.3.1

- **Bundled `yt-dlp-ejs` & JS Runtime Support**: Switched to `yt-dlp[default]` (`yt-dlp-ejs`, `brotli`, `pycryptodomex`, updated `certifi`) and bundled `yt_dlp_ejs` inside the `.exe`. When Deno, Node.js, Bun, or QuickJS is installed on a PC, the app enables it automatically so YouTube signature challenges solve locally.
- **Targeted `403` Fallback Retry**: If a stream returns `HTTP Error 403: Forbidden`, the app retries once with an alternate stream format (`m4a` / HLS `m3u8` for audio, HLS `m3u8` for video) before moving to another upload or reporting an error. If no JS runtime is installed when a `403` occurs, the error includes a tip to install Deno or Node.js.
- **Skip Already-Downloaded Files**: Re-running a Spotify or YouTube playlist (or single link) in the same output folder automatically skips non-empty files that already exist with the same format. Empty (`0`-byte) files are re-downloaded, and switching to a different output folder downloads normally.

---

# Release Notes - v1.3.0

## Overview

v1.3.0 gives **VidNSong Downloader** a native matte Windows desktop UI, hardens active/error download states, and updates `yt-dlp` with safer retry and cleanup logic.

## What's New in v1.3.0

- **Native Windows UI Redesign**: Matches Windows Light/Dark mode (including the native titlebar on Windows 10 right on normal-window launch), adds DPI scaling, `Segoe UI` controls with a `Consolas` activity log, a segmented `Audio | Video` switch, `Paste` / `Open` / `Copy log` / `Clear` actions, right-click menus, an auto-hiding scrollbar, and a flat `6px` progress bar.
- **Better Download Controls & Edge Cases**: Turns `Download` into a fixed-width `Cancel` button while running (also bound to `Esc`), locks inputs mid-download, replaces bare `0` quality with readonly `Best` / bitrate options (and `Lossless` for `flac`/`wav`), truncates long titles cleanly with a right-aligned percentage, switches blank-field and missing-FFmpeg feedback to non-blocking inline cues, adds `Ctrl+L` and conditional `Copy skipped`, and raises muted-text contrast to AA.
- **Spotify Reliability & `yt-dlp` Update**: Bundled `yt-dlp 2026.12.12` (resolving `VISIONOS` `HTTP 403` errors), added leftover `.webp`/`.part` cleanup on failed attempts, added strict alternate-upload retries (with stopword filtering so retries don't grab the wrong track), cleaned carriage returns out of error messages, and bumped retries to 3.

---

# Release Notes - v1.2.0

## Overview

v1.2.0 renames the app to **VidNSong Downloader** and adds public Spotify track, album, and playlist lookup powered by YouTube matching.

## What's New in v1.2.0

- **Renamed to VidNSong Downloader**: Updated the app window title, executable (`VidNSong-Downloader.exe`), build script, and config folder (`%APPDATA%\VidNSong-Downloader\config.json`, while still reading your previous folder from `%APPDATA%\YT-Song-Downloader\config.json`).
- **Spotify Link Lookup**: Paste a public Spotify track, album, playlist, `spotify:` URI, or share link (`spotify.link` / `spoti.fi`). The app reads track names, artists, and durations from Spotify's public embed page, picks the closest YouTube match, downloads audio (or video) with YouTube's cover art, and writes clean Spotify title/artist tags into the file.
- **Timeout & Skip Handling**: Each YouTube lookup times out after 15 seconds (with `socket_timeout=15` and retries on downloads). Timed-out, unmatched, or failed songs are logged as red `ERROR` lines and summarized at the end without stopping the rest of the playlist.
- **Known Limits**: Playlists must be public; Spotify's public embed page returns at most 100 tracks per playlist (the app warns you when a playlist hits that limit).

---

# Release Notes - v1.1.0

## Overview

v1.1.0 adds full video downloading support alongside audio, and expands support to TikTok, Twitter/X, Instagram, and hundreds of other platforms.

## What's New in v1.1.0

- **Video Downloading**: Download videos in MP4, MKV, or WEBM format.
- **Resolution Control**: Select resolution up to 4K (Best, 2160p, 1440p, 1080p, 720p, 480p, 360p).
- **Multi-Platform Support**: Paste links from YouTube, TikTok, Twitter/X, Instagram, Facebook, Reddit, SoundCloud, and 1,000+ other supported sites.
- **Automatic Audio/Video Merging**: High-definition video streams and audio streams are automatically merged into a single clean file using FFmpeg.
- **Metadata & Thumbnails**: Embedded title, author, and cover art work across both audio and video downloads.

---

# Release Notes - v1.0.0

## Overview

This is the initial release of YT-Song-Downloader, a simple desktop app for Windows that downloads audio from YouTube videos and playlists.

## What It Does

- Downloads audio in MP3, M4A, Opus, FLAC, or WAV format.
- Lets you select audio quality from 128 kbps up to best quality (0).
- Automatically writes the song title and channel name into the file metadata tags.
- Embeds the video thumbnail directly into the file as album artwork.
- Remembers your output folder. Songs go to C:\Music the first time the app runs. After that, the app remembers the last folder you chose in `%APPDATA%\YT-Song-Downloader\config.json`.

## Download & Setup

- Standalone Executable: Download `YT-Song-Downloader.exe` from the release assets below and run it directly without installing Python.
- FFmpeg Requirement: FFmpeg is required on your computer to convert audio formats and embed album art. Open PowerShell or Command Prompt and install it with:
```powershell
winget install ffmpeg
```
Restart the app after installing FFmpeg.

## Known Limits

- Titles may include video text like "(Official Video)" or "(Audio)".
- The artist field is set to the YouTube channel name, which might differ from the actual artist.
