@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -c "import anthropic, edge_tts, PIL, imageio_ffmpeg" 2>nul || pip install -r requirements.txt
python server.py

