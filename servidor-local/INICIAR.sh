#!/usr/bin/env bash
cd "$(dirname "$0")"
python3 -m pip install --quiet --upgrade yt-dlp imageio-ffmpeg mutagen
python3 descargar_web.py
