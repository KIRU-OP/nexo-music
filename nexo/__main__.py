import asyncio
import importlib
import os
import subprocess


def auto_git_pull():
    """Fetch and fast-forward the checked-out branch before loading bot modules."""
    enabled = os.getenv("NEXO_AUTO_GIT_PULL", "1").strip().lower()
    if enabled in {"0", "false", "no", "off"}:
        print("[AUTO-UPDATE] Disabled by NEXO_AUTO_GIT_PULL.")
        return

    try:
        branch_result = subprocess.run(
            ["git", "branch", "--show-current"],
            check=True, capture_output=True, text=True, timeout=15,
        )
        branch = branch_result.stdout.strip()
        if not branch:
            print("[AUTO-UPDATE] Detached HEAD; skipping automatic update.")
            return

        subprocess.run(
            ["git", "fetch", "--prune", "origin", branch],
            check=True, capture_output=True, text=True, timeout=120,
        )
        subprocess.run(
            ["git", "merge", "--ff-only", "FETCH_HEAD"],
            check=True, capture_output=True, text=True, timeout=120,
        )
        print(f"[AUTO-UPDATE] Repository is up to date (origin/{branch}).")
    except FileNotFoundError:
        print("[AUTO-UPDATE] Git is not installed; skipping automatic update.")
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        print(f"[AUTO-UPDATE] Could not update repository: {detail}")
    except subprocess.TimeoutExpired:
        print("[AUTO-UPDATE] Git update timed out; continuing with local code.")


auto_git_pull()

from pyrogram import idle
from pyrogram.types import BotCommand
from pytgcalls.exceptions import NoActiveGroupCall

import config
from nexo import LOGGER, app, userbot
from nexo.core.call import JARVIS
from nexo.misc import sudo
from nexo.plugins import ALL_MODULES
from nexo.utils.database import get_banned_users, get_gbanned
from nexo.utils.lyrics import close_lyrics_http_client
from config import BANNED_USERS

BOT_COMMANDS = [
    BotCommand("start", "Start the bot"),
    BotCommand("help", "Open help menu"),
    BotCommand("play", "Play audio in voice chat"),
    BotCommand("vplay", "Play video in voice chat"),
    BotCommand("song", "Download a song"),
    BotCommand("spotify", "Download a Spotify track as audio"),
    BotCommand("apple", "Download an Apple Music track as audio"),
    BotCommand("lyrics", "Search and fetch song lyrics"),
    BotCommand("queue", "Show current queue"),
    BotCommand("player", "Open player controls"),
    BotCommand("autoplay", "Toggle similar-song autoplay"),
    BotCommand("autodelete", "Auto-delete player and queue notices"),
    BotCommand("vcnotify", "Toggle VC join notifications"),
    BotCommand("voiceplay", "Control spoken song requests"),
    BotCommand("gpt", "Ask the AI assistant"),
    BotCommand("claude", "Ask Claude-style AI"),
    BotCommand("geminivision", "Analyze a replied image"),
    BotCommand("editimg", "Edit a replied image with AI"),
    BotCommand("getdraw", "Generate an AI image"),
    BotCommand("genvid", "Generate a short AI video"),
    BotCommand("upscale", "Enhance a replied image"),
    BotCommand("rmbg", "Remove image background"),
    BotCommand("weather", "Get weather info"),
    BotCommand("insta", "Download Instagram media"),
    BotCommand("youtube", "Download a YouTube link"),
    BotCommand("facebook", "Download Facebook media"),
    BotCommand("x", "Download X/Twitter media"),
    BotCommand("snap", "Download Snapchat media"),
    BotCommand("tiktok", "Download TikTok media"),
    BotCommand("movie", "Search movie info"),
    BotCommand("news", "Get latest topic news"),
    BotCommand("encrypt", "PM-only encrypt replied content"),
    BotCommand("decrypt", "PM-only one-time decrypt"),
    BotCommand("settings", "Open group settings"),
    BotCommand("ping", "Check bot status"),
    BotCommand("voiceguard", "Show playback-scoped network security status"),
    BotCommand("vcstats", "Show voice chat network health"),
    BotCommand("vclogs", "Show recent VoiceGuard alerts (owner only)"),
]


def load_plugins():
    """Load plugins independently so one broken plugin cannot block the rest."""
    loaded = []
    failed = []

    for module_path in ALL_MODULES:
        module_name = "nexo.plugins" + module_path
        try:
            importlib.import_module(module_name)
            loaded.append(module_name)
        except Exception:
            failed.append(module_name)
            LOGGER("nexo.plugins").exception(
                "Plugin failed to load: %s", module_name
            )

    LOGGER("nexo.plugins").info(
        "Plugin loading finished: %d loaded, %d failed, %d discovered.",
        len(loaded), len(failed), len(ALL_MODULES),
    )
    if failed:
        LOGGER("nexo.plugins").error(
            "Failed plugins: %s", ", ".join(failed)
        )
    if not loaded:
        LOGGER("nexo.plugins").critical(
            "No plugins loaded successfully. Check the errors above."
        )

    return loaded, failed


async def init():
    if (
        not config.STRING1
        and not config.STRING2
        and not config.STRING3
        and not config.STRING4
        and not config.STRING5
    ):
        LOGGER(__name__).error(
            "Assistant session not filled, please fill a Pyrogram session."
        )
        exit()

    await sudo()

    try:
        users = await get_gbanned()
        for user_id in users:
            BANNED_USERS.add(user_id)
        users = await get_banned_users()
        for user_id in users:
            BANNED_USERS.add(user_id)
    except Exception:
        LOGGER("nexo").exception("Could not load the banned-users lists.")

    await app.start()
    await app.set_bot_commands(BOT_COMMANDS)
    await userbot.start()
    await JARVIS.start()

    try:
        await JARVIS.stream_call(
            "http://docs.evostream.com/sample_content/assets/sintel1m720p.mp4"
        )
    except NoActiveGroupCall:
        LOGGER("nexo").error(
            "Please turn on the voice chat of your log group/channel.\n\nBot stopped."
        )
        exit()
    except Exception:
        LOGGER("nexo").exception("Assistant startup stream check failed.")

    await JARVIS.decorators()
    load_plugins()

    LOGGER("nexo").info("NEXO Music bot started.")
    await idle()

    try:
        weather_plugin = importlib.import_module("nexo.plugins.Kishu.weather")
        await weather_plugin.close_weather_http_client()
    except Exception:
        LOGGER("nexo").exception("Could not close the weather HTTP client.")

    try:
        song_plugin = importlib.import_module("nexo.plugins.tools.song")
        await song_plugin.close_song_http_client()
    except Exception:
        LOGGER("nexo").exception("Could not close the song HTTP client.")

    await close_lyrics_http_client()
    await app.stop()
    await userbot.stop()
    LOGGER("nexo").info("Stopping music bot...")


if __name__ == "__main__":
    asyncio.get_event_loop().run_until_complete(init())
