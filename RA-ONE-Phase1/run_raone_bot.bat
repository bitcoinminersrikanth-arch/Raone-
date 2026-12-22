@echo off
cd /d "%~dp0"
call .venv\Scripts\activate
pip install -q -U "discord.py[voice]" edge-tts
python -m raone.raone_bot
pause
