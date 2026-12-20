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
