# VidNSong Downloader

A simple Windows desktop app that downloads audio and video from YouTube, Spotify (public tracks, albums, and playlists), TikTok, Twitter/X, Instagram, and other websites with titles, artist or channel names, and thumbnails saved into the file.

## Download

Get the latest version here:
https://github.com/Karim1171/YT-Song-Downloader/releases/latest

## Features

- Paste links from YouTube, Spotify (public tracks, albums, and playlists), TikTok, Twitter/X, Instagram, Facebook, Reddit, SoundCloud, and 1,000+ supported sites.
- Switch between **Audio** (MP3, M4A, Opus, FLAC, WAV) and **Video** (MP4, MKV, WEBM) with a toggle button.
- Choose video resolution (`Best`, 4K, 1440p, 1080p, 720p, 480p, 360p) or audio quality (`Best`, 320, 256, 192, 128 kbps — automatically set to `Lossless` for FLAC and WAV).
- Automatically writes clean titles and artist/channel names into file tags, and embeds thumbnails as album artwork.
- Automatically skips songs or videos that already exist in the selected output folder with the same format.
- Shows a live status strip, progress bar, color-coded activity log, `Cancel` button (`Esc`), `Paste` and `Open` buttons, `Copy log`, and `Copy skipped` when any playlist track fails.
- Matches your Windows Light or Dark mode automatically and remembers your last download folder.

## Screenshot

Screenshot coming soon

## Requirements

- Windows 10 or 11.
- **FFmpeg** (required): converts audio, merges high-definition video/audio streams, and embeds tags and thumbnails. Needed for both options below.
- **Node.js or Deno** (optional, recommended): lets the bundled `yt-dlp-ejs` solver handle YouTube's JavaScript challenges locally and reduces `HTTP Error 403: Forbidden` errors. The app automatically detects Deno, Node.js, Bun, or QuickJS at startup and displays it in the top-right corner (`Node installed`, `Deno installed`, etc.).
- **Python 3.10 or newer** (only if you run from source): `tkinter` is included with the standard Windows Python installer.

To check if FFmpeg and a JS runtime are already installed, open PowerShell or Command Prompt and run:
```powershell
ffmpeg -version
node --version
deno --version
```
If a command prints a version number, it is installed. You only need **one** JS runtime (either Node.js or Deno). If Windows says a command is not recognized, install it using the steps below.

## Installation

### Option A (Easiest)

Download `VidNSong-Downloader.exe` from the latest GitHub Release and double-click it. No Python needed.

Install FFmpeg first. Open PowerShell or Command Prompt and run:
```powershell
winget install ffmpeg
```

Optional (recommended to avoid YouTube `403` errors) — install either Node.js or Deno:
```powershell
winget install OpenJS.NodeJS.LTS
```
or:
```powershell
winget install DenoLand.Deno
```
Restart the app after installing.

### Option B (From Source)

For people who want the Python code:

1. Install FFmpeg (and optionally Node.js or Deno). Open PowerShell or Command Prompt and run:
```powershell
winget install ffmpeg
winget install OpenJS.NodeJS.LTS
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

The file appears at `dist\VidNSong-Downloader.exe`. FFmpeg must still be installed on the machine that runs the .exe (and Node.js or Deno is recommended).

## How to Use

1. Paste a media link into the **URL** field (or click **Paste**; press `Ctrl+L` to jump back to the URL box).
2. Choose **Audio** or **Video** with the **Type** toggle.
3. Choose your **Format** and **Quality** / **Resolution** (`FLAC` and `WAV` automatically lock to `Lossless`).
4. Choose a folder under **Save to** with **Browse...**, or type a path into the box (click **Open** to open it in File Explorer).
5. Click **Download** or press **Enter**. Click **Cancel** (or press **Esc**) to stop a running download.

Songs and videos go to `C:\Music` the first time. Choose another folder with **Browse...**, and the app will remember it for next time. Re-running a playlist in the same folder skips tracks that are already saved there.

## Troubleshooting

- **"FFmpeg missing"**: Open PowerShell or Command Prompt, run `winget install ffmpeg`, and restart the app.
- **`HTTP Error 403: Forbidden`**: Make sure you are on the latest release and check the top-right status strip. If it says `JS runtime missing`, install Node.js (`winget install OpenJS.NodeJS.LTS`) or Deno (`winget install DenoLand.Deno`) and restart the app. VPNs or flagged networks can also trigger `403` errors—try disconnecting the VPN or retrying later.
- **"Sign in to confirm you're not a bot" / browser sign-in prompt**: YouTube occasionally flags an IP address or rapid burst of downloads as automated traffic (common on VPNs, hotspots, or shared Wi-Fi). Wait a bit, disconnect any VPN/proxy, or switch networks and try again.
- **Downloads fail in general**: If running from source, update `yt-dlp` and try again:
```powershell
pip install -U "yt-dlp[default]"
```
Site changes often break older versions of `yt-dlp`. If you use the `.exe`, a newer release may be needed.
- **Windows SmartScreen warning on the `.exe`**: The app is not code-signed. Click "More info", then "Run anyway".
- **Reset the default folder**: Delete `%APPDATA%\VidNSong-Downloader\config.json`. The app will go back to `C:\Music`.

## Notes on Metadata

For direct YouTube links, titles may include text like "(Official Video)", and the artist field may only be the channel name.

## Spotify Link Lookup

Spotify encrypts its audio streams, so the app does not download audio from Spotify directly. When you paste a public Spotify track, album, or playlist link, the app reads the song title, artist, and track length from Spotify's public embed page, searches YouTube for the closest matching upload, downloads the audio (or video) and cover art from YouTube, and writes the clean Spotify title and artist tags into the file.

- Playlists must be set to **Public**. Private playlists, Liked Songs, and personalized mixes are not supported.
- Songs that already exist in the selected output folder with the same format are skipped automatically (both for Spotify and YouTube playlists).
- Spotify's public embed page returns at most 100 tracks per playlist. The app warns you in the log if a playlist hits that limit.
- If a song's YouTube lookup takes more than 15 seconds, stalls while connecting, or has no close match, the app skips that song, logs an error, and continues with the rest of the playlist. Use **Copy skipped** afterward to grab the list of failed tracks.

## Legal Note

Only download content you have the right to download, and follow the platform's Terms of Service and the copyright laws where you live.

## Credits

- Built on yt-dlp: https://github.com/yt-dlp/yt-dlp
- Audio and video processing with FFmpeg: https://ffmpeg.org
- App design inspired by Seal, the Android app: https://github.com/JunkFood02/Seal

## License

MIT, see LICENSE.
