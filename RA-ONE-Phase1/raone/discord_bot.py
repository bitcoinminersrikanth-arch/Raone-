
import asyncio
import io
import os
import re
import tempfile
import time
import discord
from discord.ext import commands

from .config import (
    DISCORD_BOT_TOKEN, DISCORD_GENERAL_CHAT_MODE,
    DISCORD_CHANNEL_IDS, DISCORD_CHANNEL_COOLDOWN
)
from .brain import get_brain


def _safe(value):
    """Make any text (emoji, fancy fonts) safe to print on any Windows console."""
    return str(value).encode("ascii", "backslashreplace").decode("ascii")



def make_bot():
    intents = discord.Intents.default()
    intents.message_content = True  # Enable Message Content Intent in Developer Portal.
    intents.guilds = True
    intents.messages = True
    bot = commands.Bot(command_prefix="!", intents=intents)
    last_channel_reply = {}
    last_image_use = {}
    IMAGE_COOLDOWN = 60  # seconds per person for chart screenshots
    chart_gate = asyncio.Semaphore(2)

    async def handle_chart(message, attachment, question):
        try:
            from . import chart_analyzer
        except ImportError as exc:
            print(f"[RA-ONE] chart_analyzer unavailable: {_safe(repr(exc))}", flush=True)
            await message.reply("Chart analysis isn't installed yet.", mention_author=False)
            return
        now = time.monotonic()
        wait = IMAGE_COOLDOWN - (now - last_image_use.get(message.author.id, float("-inf")))
        if wait > 0:
            await message.reply(f"Cooldown: try again in {int(wait) + 1}s.", mention_author=False)
            return
        if attachment.size and attachment.size > 8_000_000:
            await message.reply("That image is too big. Keep it under 8 MB.", mention_author=False)
            return
        last_image_use[message.author.id] = now
        print(f"[RA-ONE] Chart from {_safe(message.author.display_name)} "
              f"({attachment.size} bytes)", flush=True)
        started = time.monotonic()
        async with message.channel.typing():
            try:
                raw = await attachment.read()
                async with chart_gate:
                    text, accepted = await asyncio.to_thread(chart_analyzer.analyze_chart, raw)
                await message.reply(text[:1900], mention_author=False)
                print(f"[RA-ONE] Chart {'analysed' if accepted else 'rejected'} in "
                      f"{time.monotonic() - started:.1f}s", flush=True)
            except Exception as exc:
                print(f"[RA-ONE] Chart error: {_safe(repr(exc))[:400]}", flush=True)
                last_image_use.pop(message.author.id, None)  # failed try keeps no cooldown
                text = str(exc)
                if "429" in text or "RESOURCE_EXHAUSTED" in text:
                    reply = "Daily analysis limit reached. Try again later."
                else:
                    reply = "Couldn't analyse that chart. Try a clearer screenshot in a minute."
                await message.reply(reply, mention_author=False)

    @bot.event
    async def on_ready():
        print(f"RA-ONE online as {bot.user} ({bot.user.id})")
        print("[RA-ONE] Typed voice commands ready: !join  !leave  !say <text>", flush=True)
        try:
            synced = await bot.tree.sync()
            print(f"Synced {len(synced)} slash command(s).")
        except Exception as exc:
            print(f"Slash command sync failed: {exc}")

    @bot.event
    async def on_message(message: discord.Message):
        if message.author.bot:
            return

        # Typed voice commands: accept "!join" and also "@RA-ONE !join" / "@raone !join".
        cleaned = message.content
        if bot.user:
            for token in (f"<@{bot.user.id}>", f"<@!{bot.user.id}>"):
                cleaned = cleaned.replace(token, "")
        if message.guild is not None and message.guild.me is not None:
            for role in message.guild.me.roles:
                cleaned = cleaned.replace(f"<@&{role.id}>", "")
        cleaned = re.sub(r"^\s*@?ra-?one\b[\s,:]*", "", cleaned.strip(), flags=re.IGNORECASE)
        if cleaned.startswith(("!join", "!leave", "!say")):
            print(f"[RA-ONE] Saw typed command from {_safe(message.author.display_name)}: "
                  f"{_safe(cleaned[:40])}", flush=True)
            message.content = cleaned
            await bot.process_commands(message)
            return

        is_dm = isinstance(message.channel, discord.DMChannel)
        mentioned = bot.user in message.mentions if bot.user else False
        # Also answer when the bot's own role is tagged (it looks the same in chat).
        if not mentioned and message.guild is not None and message.guild.me is not None:
            my_roles = set(message.guild.me.roles)
            mentioned = any(role in my_roles for role in message.role_mentions)
        is_reply_to_bot = (
            message.reference is not None
            and message.reference.resolved is not None
            and getattr(message.reference.resolved, "author", None) == bot.user
        )
        channel_allowed = (
            not DISCORD_CHANNEL_IDS or message.channel.id in DISCORD_CHANNEL_IDS
        )
        active_mode = (
            DISCORD_GENERAL_CHAT_MODE == "active"
            and message.guild is not None
            and channel_allowed
        )
        should_reply = is_dm or mentioned or is_reply_to_bot
        addressed = should_reply  # charts need a real tag, reply or DM

        # Active mode joins the conversation selectively, with a per-channel cooldown.
        if active_mode and not should_reply:
            now = time.monotonic()
            previous = last_channel_reply.get(message.channel.id, float("-inf"))
            text = message.content.strip()
            looks_like_question = "?" in text or text.lower().startswith(
                ("ra-one", "raone", "hey", "anyone", "what do", "how do")
            )
            if looks_like_question and now - previous >= DISCORD_CHANNEL_COOLDOWN:
                should_reply = True
                last_channel_reply[message.channel.id] = now

        # Chart screenshots: only when RA-ONE is addressed (tag, reply or DM).
        if addressed:
            image_att = next(
                (a for a in message.attachments
                 if (a.content_type or "").startswith("image/")), None)
            if image_att is not None:
                await handle_chart(message, image_att, cleaned)
                return

        if should_reply and message.content.strip():
            print(f"[RA-ONE] Message from {_safe(message.author.display_name)}: "
                  f"{_safe(message.content[:60])}", flush=True)
            _t0 = time.monotonic()
            async with message.channel.typing():
                try:
                    channel_key = (
                        f"discord:{message.guild.id if message.guild else 'dm'}:"
                        f"{message.channel.id}"
                    )
                    speaker = f"Discord member {message.author.display_name}"
                    answer = await asyncio.to_thread(
                        get_brain().reply, channel_key, message.content, speaker
                    )
                    await message.reply(answer[:1900], mention_author=False)
                    print(f"[RA-ONE] Replied in {time.monotonic() - _t0:.1f}s total",
                          flush=True)
                except Exception as exc:
                    print(f"RA-ONE reply error: {_safe(exc)}")
                    await message.reply(
                        "My response systems are unavailable at the moment.",
                        mention_author=False
                    )

        await bot.process_commands(message)

    @bot.tree.command(name="ask", description="Ask RA-ONE a question")
    async def ask(interaction: discord.Interaction, question: str):
        await interaction.response.defer(thinking=True)
        try:
            key = f"discord:slash:{interaction.guild_id or 'dm'}:{interaction.channel_id}"
            answer = await asyncio.to_thread(
                get_brain().reply, key, question, interaction.user.display_name
            )
            await interaction.followup.send(answer[:1900])
        except Exception as exc:
            print(f"Slash command error: {_safe(exc)}")
            await interaction.followup.send(
                "My Gemini connection is unavailable. Check the Windows console."
            )

    @bot.tree.command(name="status", description="Check whether RA-ONE is online")
    async def status(interaction: discord.Interaction):
        await interaction.response.send_message(
            "RA-ONE online. All systems awaiting instructions.",
            ephemeral=True
        )

    # ------------------------------------------------------------------
    # Voice: owner-only /join, /leave, /say
    # ------------------------------------------------------------------
    tts_voice = os.getenv("RAONE_VOICE", "en-IN-PrabhatNeural").strip()
    voice_owner = {"id": None}

    async def _owner_only(interaction: discord.Interaction) -> bool:
        if voice_owner["id"] is None:
            info = await bot.application_info()
            voice_owner["id"] = info.owner.id
        if interaction.user.id != voice_owner["id"]:
            await interaction.response.send_message(
                "Only my owner can control my voice.", ephemeral=True
            )
            return False
        return True

    async def _connect_to_user(interaction: discord.Interaction):
        """Join (or move to) the voice channel the owner is in."""
        if interaction.guild is None:
            return None, "Voice only works inside a server."
        member = interaction.user
        if (not isinstance(member, discord.Member) or member.voice is None
                or member.voice.channel is None):
            return None, "Join a voice channel first, then try again."
        channel = member.voice.channel
        vc = interaction.guild.voice_client
        try:
            if vc and vc.is_connected():
                if vc.channel.id != channel.id:
                    await vc.move_to(channel)
            else:
                vc = await channel.connect(timeout=20)
        except discord.Forbidden:
            return None, ("I don't have permission to join that channel. "
                          "It needs Connect and Speak.")
        except Exception as exc:
            print(f"Voice connect error: {_safe(exc)}", flush=True)
            return None, "I couldn't join the voice channel. Check the black window."
        return vc, None

    @bot.tree.command(name="join", description="Bring RA-ONE into your voice channel")
    async def join(interaction: discord.Interaction):
        if not await _owner_only(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        vc, err = await _connect_to_user(interaction)
        await interaction.followup.send(err or "Joined your voice channel.", ephemeral=True)

    @bot.tree.command(name="leave", description="Send RA-ONE out of the voice channel")
    async def leave(interaction: discord.Interaction):
        if not await _owner_only(interaction):
            return
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc is None:
            await interaction.response.send_message("I'm not in a voice channel.", ephemeral=True)
            return
        await vc.disconnect()
        await interaction.response.send_message("Left the voice channel.", ephemeral=True)

    @bot.tree.command(name="say", description="Make RA-ONE speak in your voice channel")
    async def say(interaction: discord.Interaction, text: str):
        if not await _owner_only(interaction):
            return
        text = " ".join(text.split())[:300]
        if not text:
            await interaction.response.send_message("Type something to say.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            import edge_tts
        except ImportError:
            await interaction.followup.send(
                "The voice engine isn't installed. Run: pip install edge-tts", ephemeral=True
            )
            return
        vc, err = await _connect_to_user(interaction)
        if err:
            await interaction.followup.send(err, ephemeral=True)
            return
        path = os.path.join(tempfile.gettempdir(), f"raone_tts_{interaction.id}.mp3")
        try:
            await edge_tts.Communicate(text, tts_voice).save(path)
        except Exception as exc:
            print(f"TTS error: {_safe(exc)}", flush=True)
            await interaction.followup.send("My voice engine failed. Try again.", ephemeral=True)
            return
        if vc.is_playing():
            vc.stop()

        def cleanup(error):
            if error:
                print(f"Voice playback error: {_safe(error)}", flush=True)
            try:
                os.remove(path)
            except OSError:
                pass

        try:
            vc.play(discord.FFmpegPCMAudio(path), after=cleanup)
        except Exception as exc:
            print(f"Voice play error: {_safe(exc)}", flush=True)
            await interaction.followup.send(
                "I couldn't play audio. Is ffmpeg installed?", ephemeral=True
            )
            return
        await interaction.followup.send("Speaking.", ephemeral=True)

    # ------------------------------------------------------------------
    # Diagnostics: show every slash command that reaches the bot, and the
    # real reason when one fails.
    # ------------------------------------------------------------------
    @bot.event
    async def on_interaction(interaction: discord.Interaction):
        if interaction.type == discord.InteractionType.application_command:
            name = (interaction.data or {}).get("name", "?")
            print(f"[RA-ONE] Slash command /{_safe(name)} received from "
                  f"{_safe(interaction.user.display_name)}", flush=True)

    @bot.tree.error
    async def on_app_command_error(interaction: discord.Interaction, error):
        name = interaction.command.name if interaction.command else "?"
        print(f"[RA-ONE] Command /{_safe(name)} FAILED: {_safe(repr(error))}", flush=True)
        message = "That command failed. The reason is printed in the black window."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Typed versions of the voice commands: !join  !leave  !say <text>
    # These work even when Discord does not show the slash commands.
    # ------------------------------------------------------------------
    async def _is_owner(user_id: int) -> bool:
        if voice_owner["id"] is None:
            info = await bot.application_info()
            voice_owner["id"] = info.owner.id
        return user_id == voice_owner["id"]

    async def _join_member_channel(guild, member):
        if guild is None:
            return None, "Voice only works inside a server."
        if (not isinstance(member, discord.Member) or member.voice is None
                or member.voice.channel is None):
            return None, "Join a voice channel first, then try again."
        channel = member.voice.channel
        vc = guild.voice_client
        try:
            if vc and vc.is_connected():
                if vc.channel.id != channel.id:
                    await vc.move_to(channel)
            else:
                vc = await channel.connect(timeout=20)
        except discord.Forbidden:
            return None, ("I don't have permission to join that channel. "
                          "It needs Connect and Speak.")
        except Exception as exc:
            print(f"[RA-ONE] Voice connect error: {_safe(repr(exc))}", flush=True)
            return None, "I couldn't join the voice channel. The reason is in the black window."
        return vc, None

    async def _speak_text(vc, text):
        """Speak text in the voice channel. Returns an error message or None."""
        try:
            import edge_tts
        except ImportError:
            return "The voice engine isn't installed. Run: pip install edge-tts"
        path = os.path.join(tempfile.gettempdir(), f"raone_tts_{int(time.time() * 1000)}.mp3")
        try:
            await edge_tts.Communicate(text, tts_voice).save(path)
        except Exception as exc:
            print(f"[RA-ONE] TTS error: {_safe(repr(exc))}", flush=True)
            return "My voice engine failed. Try again."
        if vc.is_playing():
            vc.stop()

        def cleanup(error):
            if error:
                print(f"[RA-ONE] Voice playback error: {_safe(repr(error))}", flush=True)
            try:
                os.remove(path)
            except OSError:
                pass

        try:
            vc.play(discord.FFmpegPCMAudio(path), after=cleanup)
        except Exception as exc:
            print(f"[RA-ONE] Voice play error: {_safe(repr(exc))}", flush=True)
            return "I couldn't play audio. Is ffmpeg installed?"
        return None

    @bot.command(name="join")
    async def join_cmd(ctx: commands.Context):
        print(f"[RA-ONE] !join from {_safe(ctx.author.display_name)}", flush=True)
        if not await _is_owner(ctx.author.id):
            await ctx.reply("Only my owner can control my voice.", mention_author=False)
            return
        vc, err = await _join_member_channel(ctx.guild, ctx.author)
        await ctx.reply(err or "Joined your voice channel.", mention_author=False)

    @bot.command(name="leave")
    async def leave_cmd(ctx: commands.Context):
        print(f"[RA-ONE] !leave from {_safe(ctx.author.display_name)}", flush=True)
        if not await _is_owner(ctx.author.id):
            await ctx.reply("Only my owner can control my voice.", mention_author=False)
            return
        vc = ctx.guild.voice_client if ctx.guild else None
        if vc is None:
            await ctx.reply("I'm not in a voice channel.", mention_author=False)
            return
        await vc.disconnect()
        await ctx.reply("Left the voice channel.", mention_author=False)

    @bot.command(name="say")
    async def say_cmd(ctx: commands.Context, *, text: str):
        print(f"[RA-ONE] !say from {_safe(ctx.author.display_name)}", flush=True)
        if not await _is_owner(ctx.author.id):
            await ctx.reply("Only my owner can control my voice.", mention_author=False)
            return
        text = " ".join(text.split())[:300]
        vc, err = await _join_member_channel(ctx.guild, ctx.author)
        if err:
            await ctx.reply(err, mention_author=False)
            return
        err = await _speak_text(vc, text)
        if err:
            await ctx.reply(err, mention_author=False)

    @bot.event
    async def on_command_error(ctx: commands.Context, error):
        if isinstance(error, commands.CommandNotFound):
            return
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.reply("Type something after the command, e.g. !say Hello",
                            mention_author=False)
            return
        print(f"[RA-ONE] Command error: {_safe(repr(error))}", flush=True)

    return bot


_instance_lock = None


def _ensure_single_instance():
    """Stop a second copy of the bot from starting (it would reply twice)."""
    import socket
    global _instance_lock
    _instance_lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _instance_lock.bind(("127.0.0.1", 47651))
    except OSError:
        raise SystemExit(
            "RA-ONE Discord is already running (another window or the app's "
            "INITIALIZE DISCORD button). Close the other one first."
        )


def _make_output_safe():
    """Stop fancy usernames/emoji from crashing print() on Windows."""
    import sys
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main():
    _make_output_safe()
    if not DISCORD_BOT_TOKEN:
        raise SystemExit("Add DISCORD_BOT_TOKEN to .env before starting the Discord bot.")
    _ensure_single_instance()
    bot = make_bot()
    bot.run(DISCORD_BOT_TOKEN)


if __name__ == "__main__":
    main()
