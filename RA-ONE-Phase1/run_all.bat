@echo off
cd /d "%~dp0"
call .venv\Scripts\activate
pip install -q -U google-genai "discord.py[voice]" edge-tts pillow python-dotenv
python -m raone.discord_bot
pause
