@echo off
title Download YouTube - servidor local
cd /d "%~dp0"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
echo Instalando dependencias (solo la primera vez)...
%PY% -m pip install --quiet --upgrade yt-dlp imageio-ffmpeg mutagen
echo Arrancando servidor local en http://127.0.0.1:8765 ...
%PY% descargar_web.py
pause
