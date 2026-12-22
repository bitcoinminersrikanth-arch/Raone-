
# RA-ONE Phase 1 — Windows starter build

This is the first runnable foundation:
- PySide6 desktop command interface
- Google Gemini API connection using Google AI Studio
- Local SQLite conversation history
- Official Discord bot integration
- Discord `/ask` and `/status` commands
- Optional general-chat participation in configured channels

Voice chat, speech recognition, Windows automation, chart control and the animated
cinematic visualizer are later modules. They are not falsely represented as working
in this first build.

## 1. Requirements
- Windows 10/11
- Python 3.11 or 3.12 (64-bit recommended)
- Your Google AI Studio Gemini API key
- Optional Discord application/bot token

## 2. Install
1. Extract this folder somewhere writable, e.g. `C:\\RA-ONE`.
2. Copy `.env.example` to a new file named `.env`.
3. Put your Gemini key in `GEMINI_API_KEY`.
4. Keep `.env` private. Never upload it or share its contents.
5. Double-click `run_raone.bat`.

The launcher creates a virtual environment, installs packages and opens RA-ONE.

## 3. Choose a Gemini model
The default model is set in `.env` as `GEMINI_MODEL`. If Google AI Studio says
the model is unavailable for your key/project, choose a currently available
Flash model shown in AI Studio and change this value. Model access and free-tier
quotas depend on Google's current offering and account/region.

## 4. Discord setup (optional)
1. Visit https://discord.com/developers/applications
2. Create an application named `RA-ONE`.
3. Open **Bot** and create/reset its bot token.
4. Copy the token into `DISCORD_BOT_TOKEN` in `.env`.
5. Under **Bot → Privileged Gateway Intents**, enable **Message Content Intent**.
6. Under **OAuth2 → URL Generator**, select `bot` and `applications.commands`.
7. Grant only the permissions needed: View Channels, Send Messages, Read Message History.
8. Open the generated invite URL and add the bot to your server.
9. Set `DISCORD_GENERAL_CHAT_MODE=addressed` for mentions/DMs/replies, or `active`
   for selective participation in configured general chat channels.
10. For active mode, set `DISCORD_CHANNEL_IDS` to comma-separated IDs of channels
    where it may participate. Enable Developer Mode in Discord, then right-click
    a channel and choose Copy Channel ID.
11. Start RA-ONE and click **INITIALIZE DISCORD**, or run `run_discord_bot.bat`.

Do not give the bot Administrator permission. Do not share the bot token.

### General chat behaviour
- `addressed`: replies to DMs, @mentions and replies to its messages.
- `active`: in the channel IDs you allow, it can selectively answer messages that
  look like questions, with a cooldown. This is deliberately not every-message
  auto-reply; that would spam the server.
- Discord requires Message Content Intent for reading ordinary server messages.
  The bot only sees channels it has permission to access.

## 5. Troubleshooting
- `Gemini API key missing`: check `.env` is beside `requirements.txt`, not named `.env.txt`.
- `model not found` / `not available`: change `GEMINI_MODEL` to a model currently
  available in your Google AI Studio account.
- Discord `PrivilegedIntentsRequired`: enable Message Content Intent in Developer Portal,
  save, and restart the bot.
- Bot is online but silent: check its channel permissions, `DISCORD_GENERAL_CHAT_MODE`,
  and channel IDs.

## Security and scope
- This build does not automate your personal Discord account. It uses an official bot.
- It does not control Windows, trade, send money, or delete files.
- Local chat history is stored in `data/raone_memory.sqlite3`.
- Conversation context is currently separated by Windows owner chat and Discord channel.
  Do not treat a shared server channel as a private conversation.
- API calls use your Google key and are subject to the free-tier limits and terms
  displayed by Google AI Studio.
