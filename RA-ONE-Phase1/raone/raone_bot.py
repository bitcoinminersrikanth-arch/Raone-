"""RA-ONE all-in-one Discord bot: Gemini text chat + typed voice commands.
Voice commands (owner only): !ping  !join  !leave  !say <text>"""
import asyncio
import os
import re
import shutil
import socket
import tempfile
import time

import discord
from discord.ext import commands

from .config import (
    DISCORD_BOT_TOKEN, DISCORD_GENERAL_CHAT_MODE,
    DISCORD_CHANNEL_IDS, DISCORD_CHANNEL_COOLDOWN,
)
from .brain import get_brain

BUILD = "raone-all v1 (chat + voice)"
VOICE = os.getenv("RAONE_VOICE", "en-IN-PrabhatNeural").strip()
VOICE_COMMANDS = ("!ping", "!join", "!leave", "!say")
_lock = None


def safe(value):
    return str(value).encode("ascii", "backslashreplace").decode("ascii")


def self_check():
    print(f"[RA-ONE] build: {BUILD}", flush=True)
    print(f"[RA-ONE] discord.py {discord.__version__}", flush=True)
    print("[RA-ONE] ffmpeg:", shutil.which("ffmpeg") or
          "NOT FOUND -> run: winget install Gyan.FFmpeg (then reopen the window)", flush=True)
    for module in ("nacl", "davey", "edge_tts"):
        try:
            __import__(module)
            print(f"[RA-ONE] {module}: OK", flush=True)
        except ImportError:
            print(f"[RA-ONE] {module}: MISSING", flush=True)


def make_bot():
    intents = discord.Intents.default()
    intents.message_content = True
    bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)
    last_channel_reply = {}
    owner = {"id": None}

    async def is_owner(user_id):
        if owner["id"] is None:
            info = await bot.application_info()
            owner["id"] = info.owner.id
        return user_id == owner["id"]

    # ---------------------------------------------------------------- events
    @bot.event
    async def on_ready():
        print(f"[RA-ONE] online as {bot.user} ({bot.user.id})", flush=True)
        print("[RA-ONE] Voice commands ready: !ping  !join  !leave  !say <text>", flush=True)
        try:
            synced = await bot.tree.sync()
            print(f"[RA-ONE] Synced {len(synced)} slash command(s).", flush=True)
        except Exception as exc:
            print(f"[RA-ONE] Slash command sync failed: {safe(exc)}", flush=True)

    @bot.event
    async def on_command_error(ctx, error):
        if isinstance(error, commands.CommandNotFound):
            return
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.reply("Type something after it, e.g. !say Hello", mention_author=False)
            return
        print(f"[RA-ONE] command error: {safe(repr(error))}", flush=True)

    @bot.event
    async def on_message(message: discord.Message):
        if message.author.bot:
            return

        # 1) Typed voice commands: "!join" or "@RA-ONE !join"
        text = message.content
        if bot.user:
            text = text.replace(f"<@{bot.user.id}>", "").replace(f"<@!{bot.user.id}>", "")
        if message.guild is not None and message.guild.me is not None:
            for role in message.guild.me.roles:
                text = text.replace(f"<@&{role.id}>", "")
        text = re.sub(r"^\s*@?ra-?one\b[\s,:]*", "", text.strip(), flags=re.IGNORECASE)
        if text.startswith(VOICE_COMMANDS):
            print(f"[RA-ONE] voice command: {safe(text[:50])} "
                  f"from {safe(message.author.display_name)}", flush=True)
            message.content = text
            await bot.process_commands(message)
            return

        # 2) Normal chat with Gemini
        is_dm = isinstance(message.channel, discord.DMChannel)
        mentioned = bot.user in message.mentions if bot.user else False
        if not mentioned and message.guild is not None and message.guild.me is not None:
            my_roles = set(message.guild.me.roles)
            mentioned = any(role in my_roles for role in message.role_mentions)
        is_reply_to_bot = (
            message.reference is not None
            and message.reference.resolved is not None
            and getattr(message.reference.resolved, "author", None) == bot.user
        )
        should_reply = is_dm or mentioned or is_reply_to_bot

        # Active mode: only in channels listed in DISCORD_CHANNEL_IDS, with a cooldown.
        if (not should_reply and DISCORD_GENERAL_CHAT_MODE == "active"
                and message.guild is not None
                and message.channel.id in DISCORD_CHANNEL_IDS):
            now = time.monotonic()
            previous = last_channel_reply.get(message.channel.id, 0)
            content = message.content.strip()
            looks_like_question = "?" in content or content.lower().startswith(
                ("ra-one", "raone", "hey", "anyone", "what do", "how do"))
            if looks_like_question and now - previous >= DISCORD_CHANNEL_COOLDOWN:
                should_reply = True
                last_channel_reply[message.channel.id] = now

        if should_reply and message.content.strip():
            print(f"[RA-ONE] chat from {safe(message.author.display_name)}: "
                  f"{safe(message.content[:60])}", flush=True)
            started = time.monotonic()
            async with message.channel.typing():
                try:
                    channel_key = (f"discord:{message.guild.id if message.guild else 'dm'}:"
                                   f"{message.channel.id}")
                    speaker = f"Discord member {message.author.display_name}"
                    answer = await asyncio.to_thread(
                        get_brain().reply, channel_key, message.content, speaker)
                    await message.reply(answer[:1900], mention_author=False)
                    print(f"[RA-ONE] replied in {time.monotonic() - started:.1f}s", flush=True)
                except Exception as exc:
                    print(f"[RA-ONE] reply error: {safe(repr(exc))}", flush=True)
                    try:
                        await message.reply("My response systems are unavailable at the moment.",
                                            mention_author=False)
                    except Exception:
                        pass

    # ---------------------------------------------------------- voice helpers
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
            print(f"[RA-ONE] join failed: {safe(repr(exc))}", flush=True)
            return None, f"Join failed: {type(exc).__name__}: {safe(str(exc))[:150]}"
        return vc, None

    # ---------------------------------------------------------- voice commands
    @bot.command(name="ping")
    async def ping(ctx):
        await ctx.reply(f"Online ({BUILD}).", mention_author=False)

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
            await ctx.reply("ffmpeg not found. Run: winget install Gyan.FFmpeg, then "
                            "reopen the window and restart me.", mention_author=False)
            return
        path = os.path.join(tempfile.gettempdir(), f"raone_voice_{int(time.time() * 1000)}.mp3")
        try:
            await edge_tts.Communicate(text, VOICE).save(path)
        except Exception as exc:
            print(f"[RA-ONE] TTS failed: {safe(repr(exc))}", flush=True)
            await ctx.reply(f"Speech generation failed: {type(exc).__name__}", mention_author=False)
            return
        shutil.copy(path, os.path.join(os.getcwd(), "last_say.mp3"))
        print(f"[RA-ONE] speech file: {os.path.getsize(path)} bytes", flush=True)
        if vc.is_playing():
            vc.stop()

        def cleanup(error):
            if error:
                print(f"[RA-ONE] playback error: {safe(repr(error))}", flush=True)
            try:
                os.remove(path)
            except OSError:
                pass

        try:
            vc.play(discord.FFmpegPCMAudio(path), after=cleanup)
        except Exception as exc:
            print(f"[RA-ONE] play failed: {safe(repr(exc))}", flush=True)
            await ctx.reply(f"Playback failed: {type(exc).__name__}: {safe(str(exc))[:150]}",
                            mention_author=False)

    # ---------------------------------------------------------- slash commands
    @bot.tree.command(name="ask", description="Ask RA-ONE a question")
    async def ask(interaction: discord.Interaction, question: str):
        await interaction.response.defer(thinking=True)
        try:
            key = f"discord:slash:{interaction.guild_id or 'dm'}:{interaction.channel_id}"
            speaker = " ".join(interaction.user.display_name.split())[:60]
            answer = await asyncio.to_thread(get_brain().reply, key, question, speaker)
            await interaction.followup.send(answer[:1900])
        except Exception as exc:
            print(f"[RA-ONE] /ask error: {safe(repr(exc))}", flush=True)
            await interaction.followup.send("My Gemini connection is unavailable.")

    @bot.tree.command(name="status", description="Check whether RA-ONE is online")
    async def status(interaction: discord.Interaction):
        await interaction.response.send_message(f"RA-ONE online ({BUILD}).", ephemeral=True)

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
