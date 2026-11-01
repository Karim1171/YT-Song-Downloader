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
