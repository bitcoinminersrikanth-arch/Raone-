@echo off
cd /d "%~dp0"
call .venv\Scripts\activate
pip install -q -U google-genai discord.py pillow python-dotenv
python -m raone.chart_bot
pause
