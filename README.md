# VidNSong Downloader

A simple Windows desktop app that downloads videos and audio from YouTube, TikTok, Twitter/X, Instagram, and other websites with titles, channel names, and thumbnails saved into the file.

## Download

Get the latest version here:
https://github.com/Karim1171/YT-Song-Downloader/releases/latest

## Features

- Paste links from YouTube, Spotify (public tracks, albums, and playlists), TikTok, Twitter/X, Instagram, Facebook, Reddit, SoundCloud, and 1,000+ supported sites.
- Download as **Audio** (MP3, M4A, Opus, FLAC, WAV) or **Video** (MP4, MKV, WEBM).
- Choose video resolution (Best, 4K, 1440p, 1080p, 720p, etc.) or audio bitrate (up to best quality 0).
- Automatically writes titles and channel names into file tags.
- Embeds video thumbnails as album artwork.
- Remembers your chosen download folder for future downloads.
- Visual progress bar and live status log.

## Screenshot

Screenshot coming soon

## Requirements

- Windows 10 or 11.
- FFmpeg, required for conversion, video merging, and tagging (needed for both options below).
- Python 3.10 or newer, only if you run from source. tkinter is included with the standard Windows installer.

To check if FFmpeg is already installed, open PowerShell or Command Prompt and run:
```powershell
ffmpeg -version
```
If you see version details, FFmpeg is installed. If Windows shows an error that the command is not recognized, install FFmpeg using the steps below.

## Installation

### Option A (Easiest)

Download `VidNSong-Downloader.exe` from the latest GitHub Release and double-click it. No Python needed.

Install FFmpeg first. Open PowerShell or Command Prompt and run:
```powershell
winget install ffmpeg
```
Restart the app after installing FFmpeg.

### Option B (From Source)

For people who want the Python code:

1. Install FFmpeg. Open PowerShell or Command Prompt and run:
```powershell
winget install ffmpeg
```
Restart the terminal after installing.

2. Download or clone this repository.

3. In the project folder, install the required Python packages:
```powershell
pip install -r requirements.txt
```

4. Run the app:
```powershell
python yt_song_downloader.py
```

## Building the .exe Yourself

Run `build_exe.bat`, or run this command manually from the project folder:
```powershell
pyinstaller --onefile --windowed --name VidNSong-Downloader --icon app_icon.ico --add-data "app_icon.ico;." --collect-all yt_dlp --collect-all yt_dlp_ejs yt_song_downloader.py
```

The file appears at `dist\VidNSong-Downloader.exe`. FFmpeg must still be installed on the machine that runs the .exe.

## How to Use

1. Paste a media link into the URL field (YouTube, Spotify, TikTok, Twitter/X, Instagram, etc.).
2. Choose **Audio** or **Video** under the Type dropdown.
3. Choose your preferred format and quality / resolution.
4. Choose an output folder with the Browse button, or type a path into the box.
5. Click Download.

Songs and videos go to C:\Music the first time. Choose another folder with Browse, and the app will remember it for next time.

## Troubleshooting

- "FFmpeg not found": Install FFmpeg (run `winget install ffmpeg` in PowerShell or Command Prompt) and restart the app.
- Downloads fail: Run the following command and try again:
```powershell
pip install -U "yt-dlp[default]"
```
Site changes often break older versions of yt-dlp. If you use the .exe, a newer release may be needed.
- Windows SmartScreen warning on the .exe: The app is not code-signed. Click "More info", then "Run anyway".
- Want to reset the default folder: Delete `%APPDATA%\VidNSong-Downloader\config.json`. The app will go back to C:\Music.

## Notes on Metadata

Titles may include text like "(Official Video)", and the artist field may only be the channel name for direct YouTube links.

## Spotify Link Lookup

Spotify encrypts its audio streams, so the app does not download audio from Spotify directly. When you paste a public Spotify track, album, or playlist link, the app reads the song title, artist, and track length from Spotify's public embed page, searches YouTube for the closest matching upload, downloads the audio (or video) and cover art from YouTube, and writes the clean Spotify title and artist tags into the file.

- Playlists must be set to **Public**. Private playlists, Liked Songs, and personalized mixes are not supported.
- Songs that already exist in the selected output folder with the same format are skipped automatically (both for Spotify and YouTube playlists).
- Spotify's public embed page returns at most 100 tracks per playlist. The app warns you in the log if a playlist hits that limit.
- If a song's YouTube lookup takes more than 15 seconds, stalls while connecting, or has no close match, the app skips that song, prints an error in the log, and continues with the rest of the playlist.

## Legal Note

Only download content you have the right to download, and follow the platform's Terms of Service and the copyright laws where you live.

## Credits

- Built on yt-dlp: https://github.com/yt-dlp/yt-dlp
- Audio and video processing with FFmpeg: https://ffmpeg.org
- App design inspired by Seal, the Android app: https://github.com/JunkFood02/Seal

## License

MIT, see LICENSE.
