"""Raone AI: upload a chart screenshot, tag the bot, get an annotated SMC/ICT analysis back."""
import asyncio
import io
import socket
import sys
import time

import discord

from .config import DISCORD_BOT_TOKEN
from . import chart_analyzer

COOLDOWN = 60            # seconds per person
MAX_UPLOAD = 8_000_000   # bytes
BIAS_ICON = {"BULLISH": "🟢", "BEARISH": "🔴", "NEUTRAL": "⚪"}
_lock = None


def safe(value):
    return str(value).encode("ascii", "backslashreplace").decode("ascii")


def make_client():
    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents)
    last_use = {}
    last_hint = {}
    gate = asyncio.Semaphore(2)

    @client.event
    async def on_ready():
        print(f"[chart] Raone AI online as {client.user} ({client.user.id})", flush=True)
        print(f"[chart] models: {chart_analyzer.MODEL} -> {chart_analyzer.FALLBACK_MODEL}", flush=True)

    def is_addressed(message):
        if isinstance(message.channel, discord.DMChannel):
            return True
        if client.user in message.mentions:
            return True
        guild = message.guild
        if guild is not None and guild.me is not None:
            mine = set(guild.me.roles)
            return any(role in mine for role in message.role_mentions)
        return False

    @client.event
    async def on_message(message: discord.Message):
        if message.author.bot or not is_addressed(message):
            return

        image = next((a for a in message.attachments
                      if (a.content_type or "").startswith("image/")), None)
        now = time.monotonic()
        uid = message.author.id

        if image is None:
            if now - last_hint.get(uid, 0) >= 20:
                last_hint[uid] = now
                await message.reply("Upload a chart screenshot and tag me in the same message.",
                                    mention_author=False)
            return

        wait = COOLDOWN - (now - last_use.get(uid, 0))
        if wait > 0:
            await message.reply(f"Cooldown: try again in {int(wait) + 1}s.", mention_author=False)
            return
        if image.size and image.size > MAX_UPLOAD:
            await message.reply("That image is too big. Keep it under 8 MB.", mention_author=False)
            return

        last_use[uid] = now
        print(f"[chart] request from {safe(message.author.display_name)} "
              f"({image.size} bytes)", flush=True)
        started = time.monotonic()
        async with message.channel.typing():
            try:
                raw = await image.read()
                async with gate:
                    data, ext, analysis = await asyncio.to_thread(chart_analyzer.run_pipeline, raw)
                icon = BIAS_ICON.get(analysis.bias, "⚪")
                text = (f"{icon} **{analysis.bias}**\n{analysis.summary}\n"
                        "-# Educational analysis, not financial advice.")
                await message.reply(
                    content=text[:1900],
                    file=discord.File(io.BytesIO(data), filename=f"raone_chart.{ext}"),
                    mention_author=False)
                print(f"[chart] done in {time.monotonic() - started:.1f}s "
                      f"({len(analysis.zones)} zones)", flush=True)
            except Exception as exc:
                print(f"[chart] error: {safe(repr(exc))[:400]}", flush=True)
                last_use.pop(uid, None)  # a failed try does not use up the cooldown
                text = str(exc)
                if "429" in text or "RESOURCE_EXHAUSTED" in text:
                    reply = "Daily analysis limit reached. Try again later."
                else:
                    reply = "Couldn't analyse that chart. Try a clearer screenshot in a minute."
                await message.reply(reply, mention_author=False)

    return client


def main():
    global _lock
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if not DISCORD_BOT_TOKEN:
        raise SystemExit("Add DISCORD_BOT_TOKEN to .env first.")
    _lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _lock.bind(("127.0.0.1", 47651))
    except OSError:
        raise SystemExit("Another bot window is already running. Close it first.")
    make_client().run(DISCORD_BOT_TOKEN)


if __name__ == "__main__":
    main()
