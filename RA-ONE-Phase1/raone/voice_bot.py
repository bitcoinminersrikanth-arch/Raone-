"""RA-ONE voice-only test bot. Commands: !ping  !join  !leave  !say <text>
No Gemini, no chat. Only the owner (the Discord account that created the app) can use it."""
import asyncio
import os
import re
import shutil
import socket
import tempfile
import time

import discord
from discord.ext import commands

from .config import DISCORD_BOT_TOKEN

BUILD = "voice-only v1"
VOICE = os.getenv("RAONE_VOICE", "en-IN-PrabhatNeural").strip()
_lock = None


def safe(value):
    return str(value).encode("ascii", "backslashreplace").decode("ascii")


def self_check():
    print(f"[VOICE] build: {BUILD}", flush=True)
    print(f"[VOICE] discord.py {discord.__version__}", flush=True)
    print("[VOICE] ffmpeg:", shutil.which("ffmpeg") or
          "NOT FOUND -> run: winget install Gyan.FFmpeg (then reopen the window)", flush=True)
    for module in ("nacl", "davey", "edge_tts"):
        try:
            __import__(module)
            print(f"[VOICE] {module}: OK", flush=True)
        except ImportError:
            print(f"[VOICE] {module}: MISSING", flush=True)


def make_bot():
    intents = discord.Intents.default()
    intents.message_content = True
    bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)
    owner = {"id": None}

    async def is_owner(user_id):
        if owner["id"] is None:
            info = await bot.application_info()
            owner["id"] = info.owner.id
        return user_id == owner["id"]

    @bot.event
    async def on_ready():
        print(f"[VOICE] online as {bot.user} ({bot.user.id})", flush=True)
        print("[VOICE] Commands ready: !ping  !join  !leave  !say <text>", flush=True)

    @bot.event
    async def on_message(message: discord.Message):
        if message.author.bot:
            return
        text = message.content
        if bot.user:
            text = text.replace(f"<@{bot.user.id}>", "").replace(f"<@!{bot.user.id}>", "")
        if message.guild is not None and message.guild.me is not None:
            for role in message.guild.me.roles:
                text = text.replace(f"<@&{role.id}>", "")
        text = re.sub(r"^\s*@?ra-?one\b[\s,:]*", "", text.strip(), flags=re.IGNORECASE)
        if text.startswith("!"):
            print(f"[VOICE] got: {safe(text[:50])} from {safe(message.author.display_name)}",
                  flush=True)
            message.content = text
            await bot.process_commands(message)

    @bot.event
    async def on_command_error(ctx, error):
        if isinstance(error, commands.CommandNotFound):
            return
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.reply("Type something after it, e.g. !say Hello", mention_author=False)
            return
        print(f"[VOICE] command error: {safe(repr(error))}", flush=True)

    async def owner_only(ctx):
        if await is_owner(ctx.author.id):
            return True
        await ctx.reply("Only my owner can control my voice.", mention_author=False)
        return False

    async def join_channel(ctx):
        member = ctx.author
        if ctx.guild is None:
            return None, "Voice only works inside a server."
        if member.voice is None or member.voice.channel is None:
            return None, "Join a voice channel first, then try again."
        channel = member.voice.channel
        perms = channel.permissions_for(ctx.guild.me)
        missing = [name for name, ok in (
            ("View Channel", perms.view_channel),
            ("Connect", perms.connect),
            ("Speak", perms.speak)) if not ok]
        if missing:
            return None, ("I'm missing these permissions in that voice channel: "
                          + ", ".join(missing) + ".")
        vc = ctx.guild.voice_client
        try:
            if vc and vc.is_connected():
                if vc.channel.id != channel.id:
                    await vc.move_to(channel)
            else:
                vc = await channel.connect(timeout=25)
        except Exception as exc:
            print(f"[VOICE] join failed: {safe(repr(exc))}", flush=True)
            return None, f"Join failed: {type(exc).__name__}: {safe(str(exc))[:150]}"
        return vc, None

    @bot.command(name="ping")
    async def ping(ctx):
        await ctx.reply(f"Voice bot online ({BUILD}).", mention_author=False)

    @bot.command(name="join")
    async def join(ctx):
        if not await owner_only(ctx):
            return
        vc, err = await join_channel(ctx)
        await ctx.reply(err or "Joined your voice channel.", mention_author=False)

    @bot.command(name="leave")
    async def leave(ctx):
        if not await owner_only(ctx):
            return
        vc = ctx.guild.voice_client if ctx.guild else None
        if vc is None:
            await ctx.reply("I'm not in a voice channel.", mention_author=False)
            return
        await vc.disconnect()
        await ctx.reply("Left the voice channel.", mention_author=False)

    @bot.command(name="say")
    async def say(ctx, *, text: str):
        if not await owner_only(ctx):
            return
        text = " ".join(text.split())[:300]
        vc, err = await join_channel(ctx)
        if err:
            await ctx.reply(err, mention_author=False)
            return
        try:
            import edge_tts
        except ImportError:
            await ctx.reply("Voice engine missing. Run: pip install edge-tts", mention_author=False)
            return
        if not shutil.which("ffmpeg"):
            await ctx.reply("ffmpeg not found. Run: winget install Gyan.FFmpeg, "
                            "then reopen the window and restart me.", mention_author=False)
            return
        path = os.path.join(tempfile.gettempdir(), f"raone_voice_{int(time.time() * 1000)}.mp3")
        try:
            await edge_tts.Communicate(text, VOICE).save(path)
        except Exception as exc:
            print(f"[VOICE] TTS failed: {safe(repr(exc))}", flush=True)
            await ctx.reply(f"Speech generation failed: {type(exc).__name__}", mention_author=False)
            return
        if vc.is_playing():
            vc.stop()

        def cleanup(error):
            if error:
                print(f"[VOICE] playback error: {safe(repr(error))}", flush=True)
            try:
                os.remove(path)
            except OSError:
                pass

        try:
            vc.play(discord.FFmpegPCMAudio(path), after=cleanup)
        except Exception as exc:
            print(f"[VOICE] play failed: {safe(repr(exc))}", flush=True)
            await ctx.reply(f"Playback failed: {type(exc).__name__}: {safe(str(exc))[:150]}",
                            mention_author=False)

    return bot


def main():
    global _lock
    import sys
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
        raise SystemExit("Another RA-ONE window is already running. Close it first.")
    self_check()
    make_bot().run(DISCORD_BOT_TOKEN)


if __name__ == "__main__":
    main()
