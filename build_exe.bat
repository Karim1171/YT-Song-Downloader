@echo off
pip install -U "yt-dlp[default]" pyinstaller
pyinstaller --onefile --windowed --name VidNSong-Downloader --icon app_icon.ico --add-data "app_icon.ico;." --collect-all yt_dlp --collect-all yt_dlp_ejs yt_song_downloader.py
pause
