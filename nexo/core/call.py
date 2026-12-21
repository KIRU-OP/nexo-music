import asyncio
import os
import time
from datetime import datetime, timedelta
from typing import Union

from ntgcalls import TelegramServerError
from pyrogram import Client

from nexo.telegram_connection import apply_telegram_port
from pyrogram.enums import ChatType
from pyrogram.errors import ChatAdminRequired, ChatWriteForbidden, Forbidden
import pyrogram.errors as pyrogram_errors

# Compatibility for PyTgCalls versions using legacy Pyrogram error-class names.
# Kurigram uses the newer GroupCall* capitalization.
if not hasattr(pyrogram_errors, "GroupcallForbidden"):
    pyrogram_errors.GroupcallForbidden = getattr(
        pyrogram_errors, "GroupCallForbidden", pyrogram_errors.Forbidden
    )
if not hasattr(pyrogram_errors, "GroupcallInvalid"):
    pyrogram_errors.GroupcallInvalid = getattr(
        pyrogram_errors, "GroupCallInvalid", pyrogram_errors.BadRequest
    )
from pyrogram.handlers import RawUpdateHandler
from pyrogram.raw.functions.channels import GetFullChannel
from pyrogram.raw.functions.messages import GetFullChat
from pyrogram.raw.types import PeerUser, UpdateGroupCallParticipants
from pyrogram.types import InlineKeyboardMarkup
from pytgcalls import PyTgCalls
from pytgcalls.exceptions import NoActiveGroupCall, NotInCallError
from pytgcalls.types import (
    AudioQuality,
    ChatUpdate,
    Device,
    Direction,
    MediaStream,
    StreamEnded,
    StreamFrames,
    Update,
    VideoQuality,
)

import config
from strings import get_string
from nexo import LOGGER, YouTube, app
from nexo.misc import db
from nexo.utils.database import (
    add_active_chat,
    add_active_video_chat,
    get_autoplay,
    get_lang,
    get_loop,
    get_voiceplay,
    get_vcnotify,
    group_assistant,
    is_autoend,
    is_music_playing,
    music_off,
    music_on,
    remove_active_chat,
    remove_active_video_chat,
    set_autoplay,
    get_automood,
    set_loop,
    set_vcnotify,
)
from nexo.utils.exceptions import AssistantErr
from nexo.utils.formatters import check_duration, seconds_to_min, speed_converter
from nexo.utils.inline.play import stream_markup, sync_autoplay_ui
from nexo.security import build_subprocess_env
from nexo.utils.stream.autoclear import auto_clean
from nexo.utils.stream.autodelete import (
    delete_queue_message,
    remember_player_message,
)
from nexo.utils.stream.cards import schedule_stream_card
from nexo.utils.stream.precache import schedule_youtube_precache_for_chat
from nexo.utils.errors import capture_internal_err, send_large_error
from nexo.utils.autoplay_context_db import (
    clear_context as clear_autoplay_context,
    get_context as get_autoplay_context,
    set_context_kind as set_autoplay_context_kind,
    note_played as note_autoplay_seed,
    detect_mood as detect_autoplay_mood,
    extract_artist as extract_autoplay_artist,
    set_context_mood as set_autoplay_context_mood,
    get_automood_artists,
    add_automood_artist,
)
from nexo.utils.played_db import add_played, is_played
from nexo.utils.voiceplay_policy import should_prompt_after_track

autoend = {}
counter = {}
playback_watchdogs = {}
playback_watchdog_tokens = {}
playback_recovery_attempts = {}
vc_join_monitors = {}
vc_join_snapshots = {}
vc_join_targets = {}
vc_join_call_map = {}
vc_join_event_cache = {}
vc_join_notice_cache = {}
voice_prompt_suppression_until = {}

PLAYBACK_WATCHDOG_GRACE_SECONDS = 20
PLAYBACK_WATCHDOG_RECHECK_SECONDS = 30
PLAYBACK_EARLY_END_GRACE_SECONDS = 25
PLAYBACK_EARLY_END_MAX_RECOVERIES = 1
empty_vc_since = {}
empty_vc_watchdogs = {}


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


EMPTY_VC_GRACE_SECONDS = max(60, _safe_int(os.getenv("EMPTY_VC_GRACE_SECONDS"), 300))
EMPTY_VC_CHECK_INTERVAL = max(15, _safe_int(os.getenv("EMPTY_VC_CHECK_INTERVAL"), 30))


def _cancel_playback_watchdog(chat_id: int) -> None:
    playback_watchdog_tokens[chat_id] = playback_watchdog_tokens.get(chat_id, 0) + 1
    task = playback_watchdogs.pop(chat_id, None)
    if not task or task.done():
        return
    try:
        current = asyncio.current_task()
    except RuntimeError:
        current = None
    if task is not current:
        task.cancel()


def _cancel_empty_vc_watchdog(chat_id: int) -> None:
    empty_vc_since.pop(chat_id, None)
    task = empty_vc_watchdogs.pop(chat_id, None)
    if not task or task.done():
        return
    try:
        current = asyncio.current_task()
    except RuntimeError:
        current = None
    if task is not current:
        task.cancel()


class _SilentMystic:
    async def edit_text(self, *args, **kwargs):
        return None

    async def delete(self, *args, **kwargs):
        return None


def validate_stream_path(path: str) -> str:
    if path is None or (isinstance(path, str) and not path.strip()):
        raise AssistantErr("Unable to prepare stream source. Please try again.")
    return path


def dynamic_media_stream(path: str, video: bool = False, ffmpeg_params: str = None) -> MediaStream:
    path = validate_stream_path(path)
    stream = MediaStream(
        audio_path=path,
        media_path=path,
        audio_parameters=AudioQuality.MEDIUM if video else AudioQuality.HIGH,
        video_parameters=VideoQuality.HD_720p if video else VideoQuality.SD_360p,
        video_flags=(MediaStream.Flags.AUTO_DETECT if video else MediaStream.Flags.IGNORE),
        ffmpeg_parameters=ffmpeg_params,
    )
    stream._vivaan_source_path = path
    stream._vivaan_video = bool(video)
    stream._vivaan_ffmpeg_params = ffmpeg_params
    return stream


def is_groupcall_invalid(err: Exception) -> bool:
    return type(err).__name__ == "GroupcallInvalid" or "GROUPCALL_INVALID" in str(err)


def is_too_many_open_files(err: Exception) -> bool:
    return getattr(err, "errno", None) == 24 or "too many open files" in str(err).lower()


async def _record_played(chat_id: int, track: dict) -> None:
    """Jo gaana start hua use history mein daalo (repeat roakne ke liye)."""
    try:
        vid = str(track.get("vidid") or "")
        if not vid or vid in {"telegram", "soundcloud"}:
            return
        if str(track.get("file") or "").startswith("live_"):
            return
        # User ka lagaya gaana = naya seed (artist / lang / mood save). Autoplay wala gaana seed nahi badalta.
        try:
            await note_autoplay_seed(
                chat_id, vid, track.get("title"),
                autoplayed=str(track.get("by") or "") == "Autoplay",
                record=True,
            )
        except Exception as err:
            LOGGER(__name__).warning("autoplay seed save failed | chat_id=%s | %s", chat_id, err)
        ctx = await get_autoplay_context(chat_id)
        await add_played(
            chat_id,
            vid,
            track.get("title"),
            track.get("seconds") or track.get("dur"),
            (ctx or {}).get("ignore") or (ctx or {}).get("core") or (ctx or {}).get("artist", ""),
        )
        LOGGER(__name__).info(
            "Played recorded | chat_id=%s | vid=%s | title=%s", chat_id, vid, track.get("title")
        )
    except Exception as err:
        LOGGER(__name__).warning("record_played failed | chat_id=%s | %s", chat_id, err)


async def _clear_(chat_id: int) -> None:
    _cancel_playback_watchdog(chat_id)
    try:
        # Session khatam: sirf artist/mood context saaf karo.
        # Played-song history MongoDB mein persistent rehni chahiye, warna
        # next VC session mein wahi gaana AutoPlay dobara chun sakta hai.
        await clear_autoplay_context(chat_id)
    except Exception as err:
        LOGGER(__name__).warning("autoplay state clear failed | %s", err)
    _cancel_empty_vc_watchdog(chat_id)
    playback_recovery_attempts.pop(chat_id, None)
    popped = db.pop(chat_id, None)
    if isinstance(popped, list):
        for item in popped:
            await auto_clean(item)
    elif popped:
        await auto_clean(popped)
    db[chat_id] = []
    for call_id, info in list(vc_join_call_map.items()):
        if info.get("chat_id") == chat_id:
            vc_join_call_map.pop(call_id, None)
    task = vc_join_monitors.pop(chat_id, None)
    if task and not task.done():
        task.cancel()
    vc_join_snapshots.pop(chat_id, None)
    vc_join_targets.pop(chat_id, None)
    await remove_active_video_chat(chat_id)
    await remove_active_chat(chat_id)
    await set_loop(chat_id, 0)
    voice_prompt_suppression_until.pop(chat_id, None)
    controller = globals().get("JARVIS")
    if controller is not None:
        controller._active_stream_specs.pop(chat_id, None)
        controller._stream_generations.pop(chat_id, None)
    try:
        from VIVAANXMUSIC.utils.voiceplay import voiceplay_manager

        await voiceplay_manager.stop_session(chat_id)
    except Exception:
        pass

class Call:
    def __init__(self):
        self.userbot1 = Client(
            "VivaanXAssis1", config.API_ID, config.API_HASH, session_string=config.STRING1
        ) if config.STRING1 else None
        self.one = PyTgCalls(self.userbot1) if self.userbot1 else None

        self.userbot2 = Client(
            "VivaanXAssis2", config.API_ID, config.API_HASH, session_string=config.STRING2
        ) if config.STRING2 else None
        self.two = PyTgCalls(self.userbot2) if self.userbot2 else None

        self.userbot3 = Client(
            "VivaanXAssis3", config.API_ID, config.API_HASH, session_string=config.STRING3
        ) if config.STRING3 else None
        self.three = PyTgCalls(self.userbot3) if self.userbot3 else None

        self.userbot4 = Client(
            "VivaanXAssis4", config.API_ID, config.API_HASH, session_string=config.STRING4
        ) if config.STRING4 else None
        self.four = PyTgCalls(self.userbot4) if self.userbot4 else None

        self.userbot5 = Client(
            "VivaanXAssis5", config.API_ID, config.API_HASH, session_string=config.STRING5
        ) if config.STRING5 else None
        self.five = PyTgCalls(self.userbot5) if self.userbot5 else None

        for client in (self.userbot1, self.userbot2, self.userbot3, self.userbot4, self.userbot5):
            if client is not None:
                apply_telegram_port(client)

        self.active_calls: set[int] = set()
        self._stream_locks: dict[int, asyncio.Lock] = {}
        self._active_stream_specs: dict[int, dict] = {}
        self._stream_generations: dict[int, int] = {}
        self._queue_generations: dict[int, int] = {}
        self._skip_tasks: dict[int, asyncio.Task] = {}


    def request_skip(self, chat_id: int) -> bool:
        """Schedule one shared Skip transition without blocking command/callback UI."""
        chat_id = int(chat_id)
        if not db.get(chat_id):
            return False
        current = self._skip_tasks.get(chat_id)
        if current and not current.done():
            return False

        async def _advance():
            original_loop = await get_loop(chat_id)
            try:
                # Skip always advances, even when Loop is enabled.
                if original_loop:
                    await set_loop(chat_id, 0)
                assistant = await group_assistant(self, chat_id)
                await self.play(assistant, chat_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                LOGGER(__name__).exception("Background Skip failed | chat_id=%s", chat_id)
            finally:
                if original_loop:
                    try:
                        await set_loop(chat_id, original_loop)
                    except Exception:
                        LOGGER(__name__).warning(
                            "Could not restore loop after Skip | chat_id=%s", chat_id
                        )

        task = asyncio.create_task(_advance())
        self._skip_tasks[chat_id] = task

        def _clear(done_task):
            if self._skip_tasks.get(chat_id) is done_task:
                self._skip_tasks.pop(chat_id, None)

        task.add_done_callback(_clear)
        return True


    def _get_stream_lock(self, chat_id: int) -> asyncio.Lock:
        lock = self._stream_locks.get(chat_id)
        if lock is None:
            lock = asyncio.Lock()
            self._stream_locks[chat_id] = lock
        return lock

    @staticmethod
    def _ignored_vc_user_ids() -> set[int]:
        ignored = set()
        try:
            from VIVAANXMUSIC.core.userbot import assistantids

            ignored.update(int(user_id) for user_id in assistantids if user_id)
        except Exception:
            pass
        bot_id = getattr(app, "id", None)
        if bot_id:
            ignored.add(int(bot_id))
        return ignored

    async def _real_vc_listener_ids(self, assistant: PyTgCalls, chat_id: int) -> set[int]:
        participants = await assistant.get_participants(chat_id)
        ignored = self._ignored_vc_user_ids()
        listeners = set()
        for participant in participants or []:
            user_id = getattr(participant, "user_id", None)
            if not user_id:
                continue
            user_id = int(user_id)
            if user_id in ignored:
                continue
            listeners.add(user_id)
        return listeners

    async def _empty_vc_elapsed(self, assistant: PyTgCalls, chat_id: int) -> tuple[bool, float]:
        listeners = await self._real_vc_listener_ids(assistant, chat_id)
        if listeners:
            empty_vc_since.pop(chat_id, None)
            return False, 0.0

        now = time.monotonic()
        started = empty_vc_since.setdefault(chat_id, now)
        return True, now - started

    async def _allow_autoplay_for_vc_state(self, chat_id: int) -> bool:
        try:
            assistant = await group_assistant(self, chat_id)
            is_empty, elapsed = await self._empty_vc_elapsed(assistant, chat_id)
        except Exception as err:
            LOGGER(__name__).warning(
                "Autoplay listener check skipped | chat_id=%s | reason=%s",
                chat_id,
                err,
            )
            return True
        return not is_empty or elapsed < EMPTY_VC_GRACE_SECONDS

    def _schedule_empty_vc_watchdog(self, chat_id: int) -> None:
        task = empty_vc_watchdogs.get(chat_id)
        if task and not task.done():
            return
        empty_vc_watchdogs[chat_id] = asyncio.create_task(
            self._empty_vc_watchdog_loop(chat_id)
        )

    async def _send_empty_vc_stop_notice(self, notify_chat_id: int) -> None:
        try:
            await app.send_message(
                int(notify_chat_id),
                "Playback stopped because no listeners were in the voice chat for 5 minutes.",
            )
        except Exception:
            pass

    async def _empty_vc_watchdog_loop(self, chat_id: int) -> None:
        try:
            while True:
                if chat_id not in self.active_calls or not db.get(chat_id):
                    empty_vc_since.pop(chat_id, None)
                    return

                try:
                    assistant = await group_assistant(self, chat_id)
                    is_empty, elapsed = await self._empty_vc_elapsed(assistant, chat_id)
                except Exception as err:
                    LOGGER(__name__).warning(
                        "Empty VC watchdog check failed | chat_id=%s | reason=%s",
                        chat_id,
                        err,
                    )
                    await asyncio.sleep(EMPTY_VC_CHECK_INTERVAL)
                    continue

                if not is_empty or elapsed < EMPTY_VC_GRACE_SECONDS:
                    await asyncio.sleep(EMPTY_VC_CHECK_INTERVAL)
                    continue

                queue = db.get(chat_id) or []
                notify_chat_id = chat_id
                if queue and isinstance(queue[0], dict):
                    notify_chat_id = queue[0].get("chat_id") or chat_id

                LOGGER(__name__).info(
                    "Stopping playback because VC has no listeners | chat_id=%s | empty_seconds=%s",
                    chat_id,
                    int(elapsed),
                )
                await self.stop_stream(chat_id)
                await self._send_empty_vc_stop_notice(notify_chat_id)
                return
        except asyncio.CancelledError:
            raise
        finally:
            try:
                current_task = asyncio.current_task()
            except RuntimeError:
                current_task = None
            if empty_vc_watchdogs.get(chat_id) is current_task:
                empty_vc_watchdogs.pop(chat_id, None)

    @staticmethod
    def _track_signature(track: dict) -> tuple:
        return (
            str(track.get("file") or ""),
            str(track.get("vidid") or ""),
            str(track.get("streamtype") or ""),
            str(track.get("speed_path") or ""),
            str(track.get("speed") or ""),
            str(track.get("seconds") or ""),
        )

    def _watchable_track(self, chat_id: int):
        queue = db.get(chat_id)
        if not queue or not isinstance(queue[0], dict):
            return None

        track = queue[0]
        seconds = _safe_int(track.get("seconds"), 0)
        if seconds <= 0:
            return None

        queued = str(track.get("file") or "")
        if queued.startswith("live_"):
            return None

        return track, seconds, _safe_int(track.get("played"), 0)

    def _schedule_playback_watchdog(
        self,
        client,
        chat_id: int,
        *,
        initial_delay: int = 0,
    ) -> None:
        _cancel_playback_watchdog(chat_id)
        token = playback_watchdog_tokens.get(chat_id, 0) + 1
        playback_watchdog_tokens[chat_id] = token

        async def watchdog() -> None:
            try:
                if initial_delay > 0:
                    await asyncio.sleep(initial_delay)

                current = self._watchable_track(chat_id)
                if not current:
                    return
                initial_track, _, _ = current
                signature = self._track_signature(initial_track)

                while playback_watchdog_tokens.get(chat_id) == token:
                    current = self._watchable_track(chat_id)
                    if not current:
                        return

                    track, seconds, played = current
                    if self._track_signature(track) != signature:
                        return
                    if chat_id not in self.active_calls:
                        return

                    if not await is_music_playing(chat_id):
                        await asyncio.sleep(PLAYBACK_WATCHDOG_RECHECK_SECONDS)
                        continue

                    remaining = max(seconds - played, 0)
                    await asyncio.sleep(
                        max(
                            PLAYBACK_WATCHDOG_RECHECK_SECONDS,
                            remaining + PLAYBACK_WATCHDOG_GRACE_SECONDS,
                        )
                    )

                    current = self._watchable_track(chat_id)
                    if not current:
                        return
                    track, seconds, played = current
                    if self._track_signature(track) != signature:
                        return
                    if chat_id not in self.active_calls:
                        return
                    if not await is_music_playing(chat_id):
                        continue
                    if played < seconds:
                        continue

                    LOGGER(__name__).warning(
                        "Playback watchdog advancing stuck stream | chat_id=%s | title=%s | played=%s | seconds=%s",
                        chat_id,
                        track.get("title") or "Unknown Title",
                        played,
                        seconds,
                    )
                    await self.play(client, chat_id)
                    return
            except asyncio.CancelledError:
                raise
            except Exception as err:
                LOGGER(__name__).warning(
                    "Playback watchdog failed | chat_id=%s | reason=%s",
                    chat_id,
                    err,
                )
            finally:
                try:
                    current_task = asyncio.current_task()
                except RuntimeError:
                    current_task = None
                if playback_watchdogs.get(chat_id) is current_task:
                    playback_watchdogs.pop(chat_id, None)

        playback_watchdogs[chat_id] = asyncio.create_task(watchdog())

    def _register_early_end_recovery(self, chat_id: int, signature: tuple) -> bool:
        previous_signature, attempts = playback_recovery_attempts.get(
            chat_id,
            (None, 0),
        )
        if previous_signature != signature:
            attempts = 0
        if attempts >= PLAYBACK_EARLY_END_MAX_RECOVERIES:
            return False
        playback_recovery_attempts[chat_id] = (signature, attempts + 1)
        return True

    async def _recover_early_stream_end(self, client, chat_id: int) -> bool:
        current = self._watchable_track(chat_id)
        if not current:
            return False

        track, seconds, played = current
        remaining = seconds - played
        if remaining <= PLAYBACK_EARLY_END_GRACE_SECONDS:
            return False

        signature = self._track_signature(track)
        if not self._register_early_end_recovery(chat_id, signature):
            return False

        queued = str(track.get("file") or "")
        streamtype = track.get("streamtype") or "audio"
        video = str(streamtype) == "video"
        title = str(track.get("title") or "Unknown Title")
        videoid = str(track.get("vidid") or "").strip()
        source_path = queued

        if queued.startswith("vid_"):
            if not videoid or videoid in {"telegram", "soundcloud"}:
                return False
            source_path, _, _ = await self._download_youtube_queue_source(
                videoid,
                title,
                _SilentMystic(),
                streamtype,
                modes=("local", "stream"),
            )
        elif queued.startswith("index_") or queued == "index_url":
            source_path = videoid
        elif queued.startswith("live_"):
            return False

        if not source_path:
            return False

        seek_to = max(played, 0)
        duration = track.get("dur") or seconds_to_min(seconds)
        stream = dynamic_media_stream(
            path=source_path,
            video=video,
            ffmpeg_params=f"-ss {seconds_to_min(seek_to)} -to {duration}",
        )
        await self._play_stream(client, chat_id, stream)
        if db.get(chat_id) and isinstance(db[chat_id][0], dict):
            db[chat_id][0]["played"] = seek_to
        self._schedule_playback_watchdog(client, chat_id)
        LOGGER(__name__).warning(
            "Recovered early stream end | chat_id=%s | title=%s | played=%s | seconds=%s",
            chat_id,
            title,
            seek_to,
            seconds,
        )
        return True

    async def _resolve_vc_call_id(self, chat_id: int) -> int | None:
        try:
            chat = await app.get_chat(chat_id)
        except Exception:
            return None

        try:
            if chat.type in {ChatType.SUPERGROUP, ChatType.CHANNEL, ChatType.FORUM}:
                full = await app.invoke(
                    GetFullChannel(channel=await app.resolve_peer(chat_id))
                )
            else:
                full = await app.invoke(GetFullChat(chat_id=abs(int(chat_id))))
        except Exception:
            return None

        call = getattr(getattr(full, "full_chat", None), "call", None)
        if not call:
            return None
        return int(call.id)

    @staticmethod
    def _extract_user_id_from_peer(peer) -> int | None:
        if isinstance(peer, PeerUser):
            return int(peer.user_id)
        return None

    @staticmethod
    def _remember_join_event(call_id: int, user_id: int, date: int, source: int) -> bool:
        now = time.monotonic()
        for key, stamp in list(vc_join_event_cache.items()):
            if now - stamp > 30:
                vc_join_event_cache.pop(key, None)

        event_key = (call_id, user_id, date, source, "join")
        if event_key in vc_join_event_cache:
            return False

        vc_join_event_cache[event_key] = now
        return True

    @staticmethod
    def _remember_join_notice(
        notify_chat_id: int,
        user_id: int,
        date: int,
        source: int,
    ) -> bool:
        now = time.monotonic()
        for key, stamp in list(vc_join_notice_cache.items()):
            if now - stamp > 60:
                vc_join_notice_cache.pop(key, None)

        notice_key = (notify_chat_id, user_id, date, source)
        if notice_key in vc_join_notice_cache:
            return False

        vc_join_notice_cache[notice_key] = now
        return True

    async def _fetch_vc_participant_ids(self, chat_id: int) -> set[int]:
        assistant = await group_assistant(self, chat_id)
        participants = await assistant.get_participants(chat_id)
        user_ids = set()
        for participant in participants:
            user_id = getattr(participant, "user_id", None)
            if not user_id:
                continue
            user_ids.add(int(user_id))
        return user_ids

    async def _send_vc_join_notice(
        self,
        notify_chat_id: int,
        user_id: int,
        date: int = 0,
        source: int = 0,
    ) -> None:
        if not self._remember_join_notice(notify_chat_id, user_id, date, source):
            return

        try:
            user = await app.get_users(user_id)
            name = user.first_name or "Unknown User"
            username = f" (@{user.username})" if user.username else ""
        except Exception:
            name = "Unknown User"
            username = ""

        try:
            # Send plain text: this Pyrogram parser does not accept "html".
            await app.send_message(
                notify_chat_id,
                f"🎧 Voice Chat Update\n\n"
                f"👤 {name}{username}\n"
                f"✅ Has joined the voice chat.\n"
                f"🆔 User ID: {int(user_id)}",
            )
        except (ChatWriteForbidden, Forbidden):
            LOGGER(__name__).warning(
                "Disabling VC join notifications for chat %s because the bot cannot send messages there.",
                notify_chat_id,
            )
            try:
                await set_vcnotify(notify_chat_id, False)
            except Exception:
                pass

    async def _handle_group_call_participants_update(
        self,
        update: UpdateGroupCallParticipants,
    ) -> None:
        call_id = int(update.call.id)
        mapping = vc_join_call_map.get(call_id)
        if not mapping:
            return

        notify_chat_id = mapping["notify_chat_id"]
        if not await get_vcnotify(notify_chat_id):
            return

        member_snapshot = vc_join_snapshots.setdefault(mapping["chat_id"], set())

        for participant in update.participants:
            user_id = self._extract_user_id_from_peer(getattr(participant, "peer", None))
            if not user_id:
                continue

            if getattr(participant, "left", False):
                member_snapshot.discard(user_id)
                continue

            if not getattr(participant, "just_joined", False):
                continue

            if user_id in member_snapshot:
                continue

            if not self._remember_join_event(
                call_id,
                user_id,
                int(getattr(participant, "date", 0) or 0),
                int(getattr(participant, "source", 0) or 0),
            ):
                continue

            member_snapshot.add(user_id)
            await self._send_vc_join_notice(
                notify_chat_id,
                user_id,
                int(getattr(participant, "date", 0) or 0),
                int(getattr(participant, "source", 0) or 0),
            )

    async def _vc_join_monitor_loop(
        self,
        chat_id: int,
        notify_chat_id: int,
    ) -> None:
        try:
            while True:
                if not await get_vcnotify(notify_chat_id):
                    vc_join_snapshots.pop(chat_id, None)
                    await asyncio.sleep(1)
                    continue

                try:
                    current_ids = await self._fetch_vc_participant_ids(chat_id)
                except Exception:
                    await asyncio.sleep(1)
                    continue

                previous_ids = vc_join_snapshots.get(chat_id)
                if previous_ids is None:
                    vc_join_snapshots[chat_id] = current_ids
                    await asyncio.sleep(1)
                    continue

                joined_ids = current_ids - previous_ids
                for user_id in joined_ids:
                    try:
                        await self._send_vc_join_notice(
                            notify_chat_id,
                            user_id,
                        )
                    except Exception:
                        continue

                vc_join_snapshots[chat_id] = current_ids
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            raise
        finally:
            task = vc_join_monitors.get(chat_id)
            if task is asyncio.current_task():
                vc_join_monitors.pop(chat_id, None)

    async def maybe_start_vc_join_notifier(
        self,
        chat_id: int,
        notify_chat_id: int,
    ) -> bool:
        if not await get_vcnotify(notify_chat_id):
            return False

        call_id = await self._resolve_vc_call_id(chat_id)
        vc_join_targets[chat_id] = notify_chat_id
        if call_id:
            vc_join_call_map[call_id] = {
                "chat_id": chat_id,
                "notify_chat_id": notify_chat_id,
            }

        if chat_id not in vc_join_snapshots:
            try:
                vc_join_snapshots[chat_id] = await self._fetch_vc_participant_ids(chat_id)
            except Exception:
                vc_join_snapshots[chat_id] = set()

        existing = vc_join_monitors.get(chat_id)
        if not existing or existing.done():
            vc_join_monitors[chat_id] = asyncio.create_task(
                self._vc_join_monitor_loop(chat_id, notify_chat_id)
            )
        return True

    async def stop_vc_join_notifier(self, chat_id: int) -> None:
        task = vc_join_monitors.pop(chat_id, None)
        if task and not task.done():
            task.cancel()
        vc_join_snapshots.pop(chat_id, None)
        vc_join_targets.pop(chat_id, None)
        for call_id, info in list(vc_join_call_map.items()):
            if info.get("chat_id") == chat_id:
                vc_join_call_map.pop(call_id, None)

    async def _play_stream(
        self,
        assistant: PyTgCalls,
        chat_id: int,
        stream: MediaStream,
        *,
        queue_generation: int | None = None,
    ) -> None:
        async with self._get_stream_lock(chat_id):
            for attempt in range(2):
                try:
                    if (
                        queue_generation is not None
                        and queue_generation != self._queue_generations.get(chat_id, 0)
                    ):
                        raise asyncio.CancelledError(
                            "Queue was stopped or replaced before stream startup"
                        )
                    await assistant.play(chat_id, stream)
                    if (
                        queue_generation is not None
                        and queue_generation != self._queue_generations.get(chat_id, 0)
                    ):
                        await assistant.leave_call(chat_id)
                        raise asyncio.CancelledError(
                            "Queue was stopped or replaced during stream startup"
                        )
                    if chat_id != config.LOGGER_ID:
                        try:
                            from nexo.plugins.tools.voiceguard import start_monitor
                            start_monitor(chat_id)
                        except Exception:
                            LOGGER(__name__).exception("Could not activate VoiceGuard for active playback.")
                    source_path = getattr(stream, "_vivaan_source_path", None)
                    if source_path:
                        self._active_stream_specs[chat_id] = {
                            "path": source_path,
                            "video": bool(getattr(stream, "_vivaan_video", False)),
                            "ffmpeg_params": getattr(stream, "_vivaan_ffmpeg_params", None),
                        }
                        self._stream_generations[chat_id] = (
                            self._stream_generations.get(chat_id, 0) + 1
                        )
                    return
                except OSError as err:
                    if err.errno != 24 or attempt == 1:
                        raise
                    LOGGER(__name__).warning(
                        "Retrying stream play for chat %s after hitting open-file limit.",
                        chat_id,
                    )
                    await asyncio.sleep(1)
                except Exception as err:
                    if not (
                        is_groupcall_invalid(err) or is_too_many_open_files(err)
                    ) or attempt == 1:
                        raise
                    if is_groupcall_invalid(err):
                        LOGGER(__name__).warning(
                            "Retrying stream play for chat %s after Telegram returned GROUPCALL_INVALID.",
                            chat_id,
                        )
                    else:
                        LOGGER(__name__).warning(
                            "Retrying stream play for chat %s after hitting open-file limit.",
                            chat_id,
                        )
                    await asyncio.sleep(1)

    @staticmethod
    def _resume_ffmpeg_params(existing: str, offset_seconds: int) -> str:
        existing = str(existing or "").strip()
        if offset_seconds <= 0:
            return existing or None

        import re

        match = re.search(r"(?:^|\s)-ss\s+([0-9:.]+)", existing)
        if match:
            value = match.group(1)
            try:
                if ":" in value:
                    parts = [float(part) for part in value.split(":")]
                    base = 0.0
                    for part in parts:
                        base = base * 60 + part
                else:
                    base = float(value)
                replacement = f"-ss {base + offset_seconds:.3f}"
                return existing[: match.start()] + " " + replacement + existing[match.end() :]
            except (TypeError, ValueError):
                pass
        return f"{existing} -ss {offset_seconds}".strip()

    async def play_voice_prompt(
        self,
        chat_id: int,
        prompt_path: str,
        duration: float,
        *,
        restore: bool = True,
    ) -> bool:
        """Play a TTS prompt in VC and optionally resume the current track."""
        if chat_id not in self.active_calls:
            return False
        assistant = await group_assistant(self, chat_id)
        spec = dict(self._active_stream_specs.get(chat_id) or {})
        if restore and not spec.get("path"):
            return False

        generation = self._stream_generations.get(chat_id, 0)
        elapsed_seconds = 0
        if restore:
            try:
                elapsed_seconds = max(0, int(await assistant.time(chat_id)))
            except Exception:
                pass

        duration = min(max(float(duration), 0.8), 20.0)
        voice_prompt_suppression_until[chat_id] = time.monotonic() + duration + 3
        prompt_stream = dynamic_media_stream(prompt_path, video=False)

        async with self._get_stream_lock(chat_id):
            await assistant.play(chat_id, prompt_stream)
        await asyncio.sleep(duration + 0.15)

        if not restore:
            self._active_stream_specs.pop(chat_id, None)
            self._stream_generations.pop(chat_id, None)
            return True
        if chat_id not in self.active_calls:
            return True
        if self._stream_generations.get(chat_id, 0) != generation:
            return True

        resume_params = self._resume_ffmpeg_params(
            spec.get("ffmpeg_params"),
            elapsed_seconds,
        )
        resumed = dynamic_media_stream(
            spec["path"],
            video=bool(spec.get("video")),
            ffmpeg_params=resume_params,
        )
        try:
            async with self._get_stream_lock(chat_id):
                await assistant.play(chat_id, resumed)
        except Exception:
            LOGGER(__name__).warning(
                "Voice prompt seek-resume failed; restarting current track | chat_id=%s",
                chat_id,
            )
            fallback = dynamic_media_stream(
                spec["path"],
                video=bool(spec.get("video")),
                ffmpeg_params=spec.get("ffmpeg_params"),
            )
            async with self._get_stream_lock(chat_id):
                await assistant.play(chat_id, fallback)
        self._active_stream_specs[chat_id] = spec
        voice_prompt_suppression_until[chat_id] = time.monotonic() + 0.75
        return True

    @staticmethod
    def _schedule_voiceplay_round(chat_id: int, original_chat_id: int) -> None:
        try:
            from VIVAANXMUSIC.utils.voiceplay import voiceplay_manager

            voiceplay_manager.schedule_song_finished(chat_id, original_chat_id)
        except Exception as err:
            LOGGER(__name__).warning(
                "Unable to schedule Voice Play | chat_id=%s | reason=%s",
                chat_id,
                err,
            )

    @staticmethod
    def suppress_stream_end(chat_id: int, seconds: float = 1.5) -> None:
        voice_prompt_suppression_until[chat_id] = max(
            voice_prompt_suppression_until.get(chat_id, 0),
            time.monotonic() + max(0.1, seconds),
        )

    @capture_internal_err
    async def pause_stream(self, chat_id: int) -> None:
        assistant = await group_assistant(self, chat_id)
        try:
            await assistant.pause(chat_id)
        except NotInCallError:
            # A stale pause callback must still release playback-scoped monitoring.
            LOGGER(__name__).debug(
                "Pause ignored: assistant is not in call | chat_id=%s",
                chat_id,
            )
            try:
                from nexo.plugins.tools.voiceguard import stop_monitor
                stop_monitor(chat_id)
            except Exception:
                LOGGER(__name__).exception("Could not idle VoiceGuard after stale pause.")
            return
        _cancel_playback_watchdog(chat_id)
        try:
            from nexo.plugins.tools.voiceguard import stop_monitor
            stop_monitor(chat_id)
        except Exception:
            LOGGER(__name__).exception("Could not idle VoiceGuard after playback pause.")

    @capture_internal_err
    async def resume_stream(self, chat_id: int) -> None:
        assistant = await group_assistant(self, chat_id)
        await assistant.resume(chat_id)
        if chat_id != config.LOGGER_ID:
            try:
                from nexo.plugins.tools.voiceguard import start_monitor
                start_monitor(chat_id)
            except Exception:
                LOGGER(__name__).exception("Could not resume VoiceGuard monitoring.")
        self._schedule_playback_watchdog(assistant, chat_id)

    @capture_internal_err
    async def mute_stream(self, chat_id: int) -> None:
        assistant = await group_assistant(self, chat_id)
        await assistant.mute(chat_id)

    @capture_internal_err
    async def unmute_stream(self, chat_id: int) -> None:
        assistant = await group_assistant(self, chat_id)
        await assistant.unmute(chat_id)

    @capture_internal_err
    async def stop_stream(self, chat_id: int) -> None:
        self._queue_generations[chat_id] = self._queue_generations.get(chat_id, 0) + 1
        assistant = await group_assistant(self, chat_id)
        await self.stop_vc_join_notifier(chat_id)
        await _clear_(chat_id)
        try:
            from nexo.plugins.tools.voiceguard import stop_monitor
            stop_monitor(chat_id)
        except Exception:
            LOGGER(__name__).exception("Could not stop VoiceGuard monitoring.")
        if chat_id not in self.active_calls:
            return
        try:
            await assistant.leave_call(chat_id)
        except Exception:
            pass
        finally:
            self.active_calls.discard(chat_id)
            try:
                from nexo.plugins.tools.voiceguard import stop_monitor
                stop_monitor(chat_id)
            except Exception:
                LOGGER(__name__).exception("Could not stop VoiceGuard monitoring.")


    @capture_internal_err
    async def idle_stream(self, chat_id: int) -> None:
        """Stop the current media stream but keep the assistant in the voice chat."""
        _cancel_playback_watchdog(chat_id)
        assistant = await group_assistant(self, chat_id)
        try:
            # PyTgCalls 2.3.3 exposes pause(), not stop(). Pause media
            # playback while keeping the assistant connected to the group call.
            await assistant.pause(chat_id)
        except (NotInCallError, NoActiveGroupCall):
            pass
        except Exception:
            LOGGER(__name__).exception(
                "Could not stop media stream while keeping assistant in VC | chat_id=%s",
                chat_id,
            )
            raise
        await remove_active_video_chat(chat_id)
        await remove_active_chat(chat_id)
        await music_off(chat_id)
        self._active_stream_specs.pop(chat_id, None)
        self._stream_generations.pop(chat_id, None)
        try:
            from nexo.plugins.tools.voiceguard import stop_monitor
            stop_monitor(chat_id)
        except Exception:
            LOGGER(__name__).exception("Could not idle VoiceGuard after playback stop.")

    @capture_internal_err
    async def force_stop_stream(self, chat_id: int) -> None:
        self._queue_generations[chat_id] = self._queue_generations.get(chat_id, 0) + 1
        assistant = await group_assistant(self, chat_id)
        await self.stop_vc_join_notifier(chat_id)
        try:
            check = db.get(chat_id)
            if check:
                popped = check.pop(0)
                if popped:
                    await auto_clean(popped)
        except (IndexError, KeyError):
            pass
        await remove_active_video_chat(chat_id)
        await remove_active_chat(chat_id)
        await _clear_(chat_id)
        try:
            from nexo.plugins.tools.voiceguard import stop_monitor
            stop_monitor(chat_id)
        except Exception:
            LOGGER(__name__).exception("Could not stop VoiceGuard monitoring.")
        if chat_id not in self.active_calls:
            return
        try:
            await assistant.leave_call(chat_id)
        except Exception:
            pass
        finally:
            self.active_calls.discard(chat_id)
            try:
                from nexo.plugins.tools.voiceguard import stop_monitor
                stop_monitor(chat_id)
            except Exception:
                LOGGER(__name__).exception("Could not stop VoiceGuard monitoring.")


    @capture_internal_err
    async def skip_stream(self, chat_id: int, link: str, video: Union[bool, str] = None, image: Union[bool, str] = None) -> None:
        assistant = await group_assistant(self, chat_id)
        stream = dynamic_media_stream(path=link, video=bool(video))
        await self._play_stream(assistant, chat_id, stream)
        self._schedule_playback_watchdog(assistant, chat_id)

    @capture_internal_err
    async def vc_users(self, chat_id: int) -> list:
        assistant = await group_assistant(self, chat_id)
        participants = await assistant.get_participants(chat_id)
        return [p.user_id for p in participants if not p.is_muted]

    @capture_internal_err
    async def seek_stream(self, chat_id: int, file_path: str, to_seek: str, duration: str, mode: str) -> None:
        assistant = await group_assistant(self, chat_id)
        ffmpeg_params = f"-ss {to_seek} -to {duration}"
        is_video = mode == "video"
        stream = dynamic_media_stream(path=file_path, video=is_video, ffmpeg_params=ffmpeg_params)
        await self._play_stream(assistant, chat_id, stream)
        self._schedule_playback_watchdog(assistant, chat_id, initial_delay=1)

    @capture_internal_err
    async def speedup_stream(self, chat_id: int, file_path: str, speed: float, playing: list) -> None:
        if not isinstance(playing, list) or not playing or not isinstance(playing[0], dict):
            raise AssistantErr("Invalid stream info for speedup.")

        assistant = await group_assistant(self, chat_id)
        base = os.path.basename(file_path)
        chatdir = os.path.join("playback", str(speed))
        os.makedirs(chatdir, exist_ok=True)
        out = os.path.join(chatdir, base)

        if not os.path.exists(out):
            vs = str(2.0 / float(speed))
            args = [
                "ffmpeg",
                "-i",
                file_path,
                "-filter:v",
                f"setpts={vs}*PTS",
                "-filter:a",
                f"atempo={speed}",
                out,
            ]
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
                env=build_subprocess_env(),
            )
            communicate_task = asyncio.create_task(proc.communicate())
            try:
                await asyncio.wait_for(
                    asyncio.shield(communicate_task),
                    timeout=300,
                )
                if proc.returncode:
                    raise AssistantErr(
                        f"FFmpeg speed conversion failed (exit code {proc.returncode})."
                    )
            except asyncio.TimeoutError as exc:
                if proc.returncode is None:
                    try:
                        proc.terminate()
                    except ProcessLookupError:
                        pass
                try:
                    await asyncio.wait_for(
                        asyncio.shield(communicate_task),
                        timeout=3,
                    )
                except asyncio.TimeoutError:
                    if proc.returncode is None:
                        try:
                            proc.kill()
                        except ProcessLookupError:
                            pass
                    await asyncio.wait_for(
                        asyncio.shield(communicate_task),
                        timeout=3,
                    )
                if os.path.exists(out):
                    os.remove(out)
                raise AssistantErr(
                    "FFmpeg speed conversion timed out after 300 seconds."
                ) from exc
            except BaseException:
                if proc.returncode is None:
                    try:
                        proc.terminate()
                    except ProcessLookupError:
                        pass
                try:
                    await asyncio.wait_for(
                        asyncio.shield(communicate_task),
                        timeout=3,
                    )
                except asyncio.TimeoutError:
                    if proc.returncode is None:
                        try:
                            proc.kill()
                        except ProcessLookupError:
                            pass
                    await asyncio.wait_for(
                        asyncio.shield(communicate_task),
                        timeout=3,
                    )
                if os.path.exists(out):
                    os.remove(out)
                raise

        dur = int(await asyncio.get_event_loop().run_in_executor(None, check_duration, out))
        played, con_seconds = speed_converter(playing[0]["played"], speed)
        duration_min = seconds_to_min(dur)
        is_video = playing[0]["streamtype"] == "video"
        ffmpeg_params = f"-ss {played} -to {duration_min}"
        stream = dynamic_media_stream(path=out, video=is_video, ffmpeg_params=ffmpeg_params)

        if chat_id in db and db[chat_id] and db[chat_id][0].get("file") == file_path:
            await self._play_stream(assistant, chat_id, stream)
        else:
            raise AssistantErr("Stream mismatch during speedup.")

        db[chat_id][0].update({
            "played": con_seconds,
            "dur": duration_min,
            "seconds": dur,
            "speed_path": out,
            "speed": speed,
            "old_dur": db[chat_id][0].get("dur"),
            "old_second": db[chat_id][0].get("seconds"),
        })
        self._schedule_playback_watchdog(assistant, chat_id)


    @capture_internal_err
    async def stream_call(self, link: str) -> None:
        assistant = await group_assistant(self, config.LOGGER_ID)
        try:
            await self._play_stream(assistant, config.LOGGER_ID, MediaStream(link))
            await asyncio.sleep(8)
        finally:
            try:
                await assistant.leave_call(config.LOGGER_ID)
            except:
                pass

    @capture_internal_err
    async def join_call(
        self,
        chat_id: int,
        original_chat_id: int,
        link: str,
        video: Union[bool, str] = None,
        image: Union[bool, str] = None,
    ) -> None:
        assistant = await group_assistant(self, chat_id)
        lang = await get_lang(chat_id)
        _ = get_string(lang)
        stream = dynamic_media_stream(path=link, video=bool(video))

        try:
            await self._play_stream(assistant, chat_id, stream)
        except (NoActiveGroupCall, ChatAdminRequired):
            raise AssistantErr(_["call_8"])
        except TelegramServerError:
            raise AssistantErr(_["call_10"])
        except Exception as e:
            if is_groupcall_invalid(e):
                raise AssistantErr(_["call_8"])
            if is_too_many_open_files(e):
                raise AssistantErr(
                    "Server open-file limit reached. Please try again in a few seconds."
                )
            raise AssistantErr(
                f"ᴜɴᴀʙʟᴇ ᴛᴏ ᴊᴏɪɴ ᴛʜᴇ ɢʀᴏᴜᴘ ᴄᴀʟʟ.\nRᴇᴀsᴏɴ: {e}"
            )
        self.active_calls.add(chat_id)
        await add_active_chat(chat_id)
        await music_on(chat_id)
        if video:
            await add_active_video_chat(chat_id)
        await self.maybe_start_vc_join_notifier(chat_id, original_chat_id)
        self._schedule_empty_vc_watchdog(chat_id)
        self._schedule_playback_watchdog(assistant, chat_id, initial_delay=2)

        if await is_autoend():
            counter[chat_id] = {}
            users = len(await assistant.get_participants(chat_id))
            if users == 1:
                autoend[chat_id] = datetime.now() + timedelta(minutes=1)

    async def _enqueue_autoplay_track(self, chat_id: int, finished_track: dict) -> bool:
        # Auto Mood changes autoplay selection only when both controls are ON.
        # Turning Auto Play OFF must not change the saved Auto Mood toggle.
        if not finished_track or not await get_autoplay(chat_id):
            return False
        if not await self._allow_autoplay_for_vc_state(chat_id):
            LOGGER(__name__).info(
                "Autoplay blocked because VC has no listeners | chat_id=%s",
                chat_id,
            )
            await self._send_empty_vc_stop_notice(
                finished_track.get("chat_id", chat_id)
            )
            return False

        queued_file = str(finished_track.get("file") or "")
        if queued_file.startswith("live_") or queued_file == "index_url":
            return False

        videoid = str(finished_track.get("vidid") or "")
        if not videoid or videoid in {"telegram", "soundcloud"}:
            return False

        seed_seconds = int(finished_track.get("seconds") or 0)
        max_duration = None
        if seed_seconds > 0:
            max_duration = min(max(seed_seconds * 3, 240), 900)

        ctx = None
        try:
            ctx = await get_autoplay_context(chat_id)
        except Exception as err:
            LOGGER(__name__).warning("autoplay context read failed | %s", err)

        # Auto Mood always preserves the seed song's language and mood/style.
        # With Auto Play also ON, retain the original artist context as an extra lock.
        try:
            if await get_automood(chat_id):
                ctx = dict(ctx or {})
                mood = (
                    ctx.get("mood")
                    if ctx.get("mood_only") and ctx.get("mood")
                    else detect_autoplay_mood(finished_track.get("title") or "")
                )
                if mood == "normal":
                    # "normal" is not an emotion category; do not enforce a
                    # strict mood keyword filter for otherwise valid songs.
                    mood = None

                # Auto Mood keeps language + mood/category, never pins playback
                # to the seed singer. A singer may appear only once per session.
                await set_autoplay_context_mood(chat_id, mood, mood_only=True)
                ctx.update(
                    {
                        "kind": "song",
                        "artist": "",
                        "core": "",
                        "ignore": "",
                        "search": "",
                        "query": "",
                        "mood": mood,
                        "mood_only": True,
                    }
                )
                LOGGER(__name__).info(
                    "Auto Mood active | chat_id=%s | mood=%s | artist_lock=%s | seed=%s",
                    chat_id,
                    mood or "unclassified",
                    artist or "off",
                    finished_track.get("title"),
                )
        except Exception as err:
            LOGGER(__name__).warning(
                "Auto Mood context setup failed | chat_id=%s | %s",
                chat_id,
                err,
            )

        core = (ctx or {}).get("ignore") or (ctx or {}).get("core") or (ctx or {}).get("artist", "")

        finished_title = str(finished_track.get("title") or "")
        # Autoplay history (A -> B -> A bhi rokne ke liye): (title, seconds)
        history = self.__dict__.setdefault("_autoplay_title_history", {}).setdefault(
            chat_id, []
        )
        history.append((finished_title, seed_seconds))
        recent = list(history)
        for item in db.get(chat_id) or []:
            if isinstance(item, dict) and item.get("title"):
                recent.append((str(item["title"]), int(item.get("seconds") or 0)))

        mood_artist_history = set()
        if await get_automood(chat_id):
            try:
                mood_artist_history = set(await get_automood_artists(chat_id))
            except Exception as err:
                LOGGER(__name__).warning(
                    "Auto Mood artist history read failed | chat_id=%s | %s",
                    chat_id, err,
                )
            finished_artist = extract_autoplay_artist(finished_title)
            if finished_artist:
                finished_artist = finished_artist.strip().lower()
                mood_artist_history.add(finished_artist)
                await add_automood_artist(chat_id, finished_artist)

        async def _played(vid, title, dur, channel=None):
            # Auto Mood: ek artist ko is playback session mein dobara allow mat karo.
            if await get_automood(chat_id):
                candidate_artist = extract_autoplay_artist(
                    f"{title or ''} {channel or ''}"
                )
                if not candidate_artist:
                    LOGGER(__name__).info(
                        "Auto Mood skip (artist could not be verified): %s", title
                    )
                    return True
                if candidate_artist.strip().lower() in mood_artist_history:
                    LOGGER(__name__).info(
                        "Auto Mood skip (artist already played): %s | %s",
                        candidate_artist, title,
                    )
                    return True
            # Autoplay only: pehle baja / queue wala gaana dobara na aaye
            for old_title, old_dur in recent:
                if old_title and YouTube.same_title(
                    old_title, title or "", old_dur, dur or 0
                ):
                    LOGGER(__name__).info(
                        "Autoplay skip (same title): %r == %r", old_title, title
                    )
                    return True
            return await is_played(chat_id, vid, title, dur, core)

        try:
            recommendation = None
            ctx_kind = (ctx or {}).get("kind")
            if ctx and ctx_kind in ("pending", "artist", "topic"):
                # User ne artist / mood search kiya tha: usi ke andar chalo
                recommendation, new_kind = await YouTube.autoplay_context(
                    ctx, videoid, max_duration, _played
                )
                if new_kind != ctx_kind:
                    await set_autoplay_context_kind(chat_id, new_kind)
                    ctx_kind = new_kind
                if not recommendation and ctx_kind in ("artist", "topic"):
                    LOGGER(__name__).info(
                        "Autoplay: context songs khatam | chat_id=%s | core=%r",
                        chat_id,
                        core,
                    )
                    return False
            if not recommendation:
                # Single song / context nahi: normal related autoplay (repeat-free)
                recommendation = await YouTube.autoplay(
                    videoid,
                    finished_track.get("title", ""),
                    max_duration=max_duration,
                    is_played=_played,
                    ctx=ctx,        # seed ka artist / lang / mood -> artist-lock chalega
                )
        except Exception as err:
            LOGGER(__name__).warning(
                "Autoplay lookup failed for chat %s on %s: %s",
                chat_id,
                videoid,
                err,
            )
            return False

        if not recommendation:
            return False

        LOGGER(__name__).info(
            "Autoplay pick | finished=%r (%ss) | pick=%r (%ss)",
            finished_title,
            seed_seconds,
            recommendation.get("title"),
            recommendation.get("duration_sec"),
        )
        if finished_title and YouTube.same_title(
            finished_title,
            recommendation.get("title", ""),
            seed_seconds,
            recommendation.get("duration_sec") or 0,
        ):
            LOGGER(__name__).info(
                "Autoplay dropped (same title as finished track): %s",
                recommendation.get("title"),
            )
            return False

        if await get_automood(chat_id):
            picked_artist = extract_autoplay_artist(
                f"{recommendation.get('title') or ''} {recommendation.get('_channel') or ''}"
            )
            if picked_artist:
                picked_artist = picked_artist.strip().lower()
                mood_artist_history.add(picked_artist)
                await add_automood_artist(chat_id, picked_artist)
        history.append(
            (recommendation["title"], int(recommendation.get("duration_sec") or 0))
        )
        del history[:-30]
        db.setdefault(chat_id, []).append(
            {
                "title": recommendation["title"].title(),
                "dur": recommendation["duration_min"],
                "streamtype": finished_track.get("streamtype", "audio"),
                "by": "Autoplay",
                "user_id": 0,
                "chat_id": finished_track.get("chat_id", chat_id),
                "file": f"vid_{recommendation['vidid']}",
                "vidid": recommendation["vidid"],
                "seconds": recommendation["duration_sec"],
                "played": 0,
            }
        )
        return True

    async def _stop_if_queue_empty(
        self,
        client,
        chat_id: int,
        finished_track=None,
        allow_autoplay: bool = True,
    ) -> bool:
        if db.get(chat_id):
            return False

        voiceplay = await get_voiceplay(chat_id)
        if should_prompt_after_track(
            enabled=voiceplay["enabled"],
            call_active=chat_id in self.active_calls,
            queue_empty=not db.get(chat_id),
            track_finished=bool(finished_track),
        ):
            # Heal legacy or externally edited records where both modes are on.
            # Voice Play already won this queue-end decision, so persist that
            # choice before opening its listening window.
            if await get_autoplay(chat_id):
                await set_autoplay(chat_id, False)
            # The last song has naturally ended. Keep the assistant in the
            # VC, mark playback idle so a spoken request starts immediately,
            # and only now open the listening window.
            await remove_active_video_chat(chat_id)
            await remove_active_chat(chat_id)
            await music_off(chat_id)
            self._active_stream_specs.pop(chat_id, None)
            self._stream_generations.pop(chat_id, None)
            original_chat_id = (
                finished_track.get("chat_id", chat_id)
                if isinstance(finished_track, dict)
                else chat_id
            )
            self._schedule_voiceplay_round(chat_id, original_chat_id)
            return True

        if (
            allow_autoplay
            and finished_track
            and await get_autoplay(chat_id)
            and await self._enqueue_autoplay_track(chat_id, finished_track)
        ):
            return False

        # No verified mood match is not a reason to remove the assistant from
        # the voice chat. Keep Auto Mood enabled and leave playback idle so a
        # later manual request can start without requiring the assistant to rejoin.
        if (
            allow_autoplay
            and finished_track
            and await get_autoplay(chat_id)
            and await get_automood(chat_id)
        ):
            _cancel_playback_watchdog(chat_id)
            await remove_active_video_chat(chat_id)
            await remove_active_chat(chat_id)
            await music_off(chat_id)
            self._active_stream_specs.pop(chat_id, None)
            self._stream_generations.pop(chat_id, None)
            original_chat_id = (
                finished_track.get("chat_id", chat_id)
                if isinstance(finished_track, dict)
                else chat_id
            )
            try:
                await app.send_message(
                    original_chat_id,
                    "🎵 Auto Mood: Is mood ka matching song nahi mila. "
                    "Assistant VC mein connected rahega; koi random song nahi bajaya gaya.",
                )
            except Exception as err:
                LOGGER(__name__).debug(
                    "Unable to send Auto Mood no-match notice | chat_id=%s | %s",
                    chat_id,
                    err,
                )
            LOGGER(__name__).info(
                "Auto Mood found no verified match; keeping assistant in VC | chat_id=%s",
                chat_id,
            )
            return True

        # A manual Skip that consumes the final queued track must not
        # disconnect the assistant. Leave playback idle and wait for the next
        # manual request while keeping the VC session alive.
        if chat_id in self._skip_tasks:
            await self.idle_stream(chat_id)
            LOGGER(__name__).info(
                "Skip reached empty queue; keeping assistant in VC | chat_id=%s",
                chat_id,
            )
            return True

        await _clear_(chat_id)
        if chat_id in self.active_calls:
            try:
                await client.leave_call(chat_id)
            except NoActiveGroupCall:
                pass
            except Exception:
                pass
            finally:
                self.active_calls.discard(chat_id)
        return True

    async def _discard_unplayable_queue_head(
        self,
        client,
        chat_id: int,
        reason: str,
    ) -> bool:
        queue = db.get(chat_id)
        dropped = None
        if queue:
            try:
                dropped = queue.pop(0)
            except IndexError:
                dropped = None
        if dropped:
            await auto_clean(dropped)

        LOGGER(__name__).warning(
            "Skipping unplayable queued track for chat %s [%s]: %s",
            chat_id,
            (dropped or {}).get("vidid") or (dropped or {}).get("title") or "unknown",
            reason,
        )
        if dropped:
            try:
                await app.send_message(
                    config.LOGGER_ID,
                    (
                        "ᴍᴜsɪᴄ ʙᴏᴛ ғᴀɪʟᴜʀᴇ ʟᴏɢ\n\n"
                        "ᴀʀᴇᴀ : ǫᴜᴇᴜᴇ ᴘʟᴀʏʙᴀᴄᴋ\n"
                        f"ʀᴇᴀsᴏɴ : {reason}\n"
                        f"ǫᴜᴇʀʏ : {(dropped or {}).get('title') or 'Unknown Title'}\n"
                        f"ᴠɪᴅᴇᴏ ɪᴅ : {(dropped or {}).get('vidid') or 'N/A'}\n"
                        f"ᴄʜᴀᴛ ɪᴅ : {chat_id}"
                    ),
                    disable_web_page_preview=True,
                )
            except Exception:
                pass
        return await self._stop_if_queue_empty(
            client,
            chat_id,
            dropped,
            allow_autoplay=False,
        )

    async def _download_youtube_queue_source(
        self,
        videoid: str,
        title: str,
        mystic,
        streamtype,
        modes=("stream", "local"),
    ):
        is_video = str(streamtype) == "video"
        for mode in modes:
            use_stream_url = mode == "stream"
            try:
                file_path, direct = await YouTube.download(
                    videoid,
                    mystic,
                    videoid=True,
                    video=is_video,
                    stream=use_stream_url,
                    title=title,
                )
            except Exception as err:
                LOGGER(__name__).warning(
                    "YouTube queue source fetch failed for %s using %s mode: %s",
                    videoid,
                    mode,
                    err,
                )
                continue

            if file_path:
                return file_path, direct, mode

        return None, False, "missing"


    @capture_internal_err
    async def play(self, client, chat_id: int) -> None:
        generation = self._queue_generations.get(chat_id, 0) + 1
        self._queue_generations[chat_id] = generation
        _cancel_playback_watchdog(chat_id)
        check = db.get(chat_id)
        if not check:
            # A concurrent skip/end callback may already have advanced the queue.
            # Never disconnect the assistant just because the queue changed.
            LOGGER(__name__).info(
                "Skip/play ignored: queue already empty | chat_id=%s", chat_id
            )
            return

        popped = None
        try:
            loop = await get_loop(chat_id)
            if loop == 0:
                popped = check.pop(0)
            else:
                await set_loop(chat_id, loop - 1)
        except Exception as err:
            # Queue races and database errors must not turn a normal Skip into
            # a VC leave. Keep the assistant connected and preserve the queue.
            LOGGER(__name__).warning(
                "Skip transition failed without leaving VC | chat_id=%s | %s",
                chat_id,
                err,
            )
            return

        if popped:
            try:
                await auto_clean(popped)
            except Exception as err:
                LOGGER(__name__).warning(
                    "Skipped track cleanup failed | chat_id=%s | %s", chat_id, err
                )

        if await self._stop_if_queue_empty(client, chat_id, popped):
            return
        while True:
            check = db.get(chat_id)
            if not check:
                await self._stop_if_queue_empty(
                    client,
                    chat_id,
                    allow_autoplay=False,
                )
                return

            current = check[0]
            if not isinstance(current, dict):
                if await self._discard_unplayable_queue_head(
                    client,
                    chat_id,
                    "malformed queue item",
                ):
                    return
                continue

            queued = current.get("file")
            language = await get_lang(chat_id)
            _ = get_string(language)
            title = str(current.get("title") or "Unknown Title").title()
            user = current.get("by") or "Unknown"
            requester_id = current.get("user_id")
            original_chat_id = current.get("chat_id", chat_id)
            streamtype = current.get("streamtype") or "audio"
            videoid = current.get("vidid")
            db[chat_id][0]["played"] = 0
            await delete_queue_message(chat_id, current)
            await _record_played(chat_id, current)
            exis = current.get("old_dur")
            if exis:
                db[chat_id][0]["dur"] = exis
                db[chat_id][0]["seconds"] = current.get("old_second", 0)
                db[chat_id][0]["speed_path"] = None
                db[chat_id][0]["speed"] = 1.0

            video = True if str(streamtype) == "video" else False
            if not queued or not isinstance(queued, str):
                if await self._discard_unplayable_queue_head(
                    client,
                    chat_id,
                    "missing queued stream path",
                ):
                    return
                continue

            if "live_" in queued:
                try:
                    n, link = await YouTube.video(videoid, True)
                except Exception:
                    n, link = 0, None
                if n == 0 or not link:
                    if await self._discard_unplayable_queue_head(
                        client,
                        chat_id,
                        "live stream URL was unavailable",
                    ):
                        return
                    continue

                stream = dynamic_media_stream(path=link, video=video)
                try:
                    await self._play_stream(
                        client, chat_id, stream, queue_generation=generation
                    )
                except Exception:
                    return await app.send_message(original_chat_id, text=_["call_6"])
                self._schedule_playback_watchdog(client, chat_id)

                await sync_autoplay_ui(chat_id)
                button = stream_markup(_, chat_id)
                schedule_stream_card(
                    chat_id=chat_id,
                    original_chat_id=original_chat_id,
                    videoid=videoid,
                    user_id=requester_id,
                    caption=_["stream_1"].format(
                        f"https://t.me/{app.username}?start=info_{videoid}",
                        title[:23],
                        current.get("dur"),
                        user,
                    ),
                    button=button,
                    markup="tg",
                )
                return

            elif "vid_" in queued:
                try:
                    mystic = await app.send_message(original_chat_id, _["call_7"])
                except pyrogram_errors.ChannelPrivate:
                    LOGGER(__name__).warning(
                        "Cannot send download status: bot is not a member of chat %s. "
                        "Continuing playback without status message.",
                        original_chat_id,
                    )
                    mystic = _SilentMystic()
                file_path, direct, source_mode = await self._download_youtube_queue_source(
                    videoid,
                    title,
                    mystic,
                    streamtype,
                )

                if not file_path:
                    try:
                        await mystic.edit_text(_["call_6"], disable_web_page_preview=True)
                    except Exception:
                        pass
                    if await self._discard_unplayable_queue_head(
                        client,
                        chat_id,
                        "YouTube download returned no playable stream path",
                    ):
                        return
                    continue

                stream = dynamic_media_stream(path=file_path, video=video)
                try:
                    await self._play_stream(
                        client, chat_id, stream, queue_generation=generation
                    )
                except:
                    fallback_modes = ("local",) if not direct else ("stream",)
                    fallback_path, fallback_direct, fallback_mode = await self._download_youtube_queue_source(
                        videoid,
                        title,
                        mystic,
                        streamtype,
                        modes=fallback_modes,
                    )
                    if not fallback_path:
                        try:
                            await mystic.edit_text(_["call_6"], disable_web_page_preview=True)
                        except Exception:
                            pass
                        if await self._discard_unplayable_queue_head(
                            client,
                            chat_id,
                            "fallback YouTube download returned no playable stream path",
                        ):
                            return
                        continue
                    file_path, direct, source_mode = (
                        fallback_path,
                        fallback_direct,
                        fallback_mode,
                    )
                    stream = dynamic_media_stream(path=file_path, video=video)
                    try:
                        await self._play_stream(
                        client, chat_id, stream, queue_generation=generation
                    )
                    except:
                        return await app.send_message(original_chat_id, text=_["call_6"])
                self._schedule_playback_watchdog(client, chat_id)

                await sync_autoplay_ui(chat_id)
                button = stream_markup(_, chat_id)
                await mystic.delete()
                schedule_youtube_precache_for_chat(chat_id)
                schedule_stream_card(
                    chat_id=chat_id,
                    original_chat_id=original_chat_id,
                    videoid=videoid,
                    user_id=requester_id,
                    caption=_["stream_1"].format(
                        f"https://t.me/{app.username}?start=info_{videoid}",
                        title[:23],
                        current.get("dur"),
                        user,
                    ),
                    button=button,
                    markup="stream",
                )
                return

            elif "index_" in queued:
                if not videoid:
                    if await self._discard_unplayable_queue_head(
                        client,
                        chat_id,
                        "index stream URL was missing",
                    ):
                        return
                    continue
                stream = dynamic_media_stream(path=videoid, video=video)
                try:
                    await self._play_stream(
                        client, chat_id, stream, queue_generation=generation
                    )
                except:
                    return await app.send_message(original_chat_id, text=_["call_6"])
                self._schedule_playback_watchdog(client, chat_id)

                await sync_autoplay_ui(chat_id)
                button = stream_markup(_, chat_id)
                run = await app.send_photo(
                    chat_id=original_chat_id,
                    photo=config.STREAM_IMG_URL,
                    caption=_["stream_2"].format(user),
                    reply_markup=InlineKeyboardMarkup(button),
                )
                db[chat_id][0]["mystic"] = run
                remember_player_message(chat_id, run)
                db[chat_id][0]["markup"] = "tg"
                return

            else:
                stream = dynamic_media_stream(path=queued, video=video)
                try:
                    await self._play_stream(
                        client, chat_id, stream, queue_generation=generation
                    )
                except:
                    return await app.send_message(original_chat_id, text=_["call_6"])
                self._schedule_playback_watchdog(client, chat_id)

                if videoid == "telegram":
                    await sync_autoplay_ui(chat_id)
                    button = stream_markup(_, chat_id)
                    run = await app.send_photo(
                        chat_id=original_chat_id,
                        photo=(
                            config.TELEGRAM_AUDIO_URL
                            if str(streamtype) == "audio"
                            else config.TELEGRAM_VIDEO_URL
                        ),
                        caption=_["stream_1"].format(
                            config.SUPPORT_CHAT, title[:23], current.get("dur"), user
                        ),
                        reply_markup=InlineKeyboardMarkup(button),
                    )
                    db[chat_id][0]["mystic"] = run
                    remember_player_message(chat_id, run)
                    db[chat_id][0]["markup"] = "tg"

                elif videoid == "soundcloud":
                    await sync_autoplay_ui(chat_id)
                    button = stream_markup(_, chat_id)
                    run = await app.send_photo(
                        chat_id=original_chat_id,
                        photo=config.SOUNCLOUD_IMG_URL,
                        caption=_["stream_1"].format(
                            config.SUPPORT_CHAT, title[:23], current.get("dur"), user
                        ),
                        reply_markup=InlineKeyboardMarkup(button),
                    )
                    db[chat_id][0]["mystic"] = run
                    remember_player_message(chat_id, run)
                    db[chat_id][0]["markup"] = "tg"

                else:
                    await sync_autoplay_ui(chat_id)
                    button = stream_markup(_, chat_id)
                    schedule_stream_card(
                        chat_id=chat_id,
                        original_chat_id=original_chat_id,
                        videoid=videoid,
                        user_id=requester_id,
                        caption=_["stream_1"].format(
                            f"https://t.me/{app.username}?start=info_{videoid}",
                            title[:23],
                            current.get("dur"),
                            user,
                        ),
                        button=button,
                        markup="stream",
                    )
                return


    async def start(self) -> None:
        LOGGER(__name__).info("Starting PyTgCalls Clients...")
        if config.STRING1:
            await self.one.start()
        if config.STRING2:
            await self.two.start()
        if config.STRING3:
            await self.three.start()
        if config.STRING4:
            await self.four.start()
        if config.STRING5:
            await self.five.start()

    @capture_internal_err
    async def ping(self) -> str:
        pings = []
        if config.STRING1:
            pings.append(self.one.ping)
        if config.STRING2:
            pings.append(self.two.ping)
        if config.STRING3:
            pings.append(self.three.ping)
        if config.STRING4:
            pings.append(self.four.ping)
        if config.STRING5:
            pings.append(self.five.ping)
        return str(round(sum(pings) / len(pings), 3)) if pings else "0.0"

    @capture_internal_err
    async def decorators(self) -> None:
        assistants = list(filter(None, [self.one, self.two, self.three, self.four, self.five]))
        raw_clients = list(
            filter(
                None,
                [app, self.userbot1, self.userbot2, self.userbot3, self.userbot4, self.userbot5],
            )
        )

        CRITICAL = (
            ChatUpdate.Status.KICKED
            | ChatUpdate.Status.LEFT_GROUP
            | ChatUpdate.Status.CLOSED_VOICE_CHAT
            | ChatUpdate.Status.DISCARDED_CALL
            | ChatUpdate.Status.BUSY_CALL
        )

        async def unified_update_handler(client, update: Update) -> None:
            try:
                if isinstance(update, ChatUpdate):
                    status = update.status
                    if (status & ChatUpdate.Status.LEFT_CALL) or (status & CRITICAL):
                        await self.stop_stream(update.chat_id)
                        return

                elif isinstance(update, StreamEnded):
                    if (
                        update.stream_type == StreamEnded.Type.AUDIO
                        and update.device == Device.MICROPHONE
                    ):
                        if time.monotonic() < voice_prompt_suppression_until.get(
                            update.chat_id, 0
                        ):
                            return
                        assistant = await group_assistant(self, update.chat_id)
                        if await self._recover_early_stream_end(assistant, update.chat_id):
                            return
                        await self.play(assistant, update.chat_id)

                elif isinstance(update, StreamFrames):
                    if not (
                        update.direction == Direction.INCOMING
                        and update.device == Device.MICROPHONE
                    ):
                        return
                    from VIVAANXMUSIC.utils.voiceplay import voiceplay_manager

                    await voiceplay_manager.handle_stream_frames(update)

            except AssistantErr as err:
                LOGGER(__name__).warning(
                    "Stream update skipped for chat %s: %s",
                    getattr(update, "chat_id", "unknown"),
                    err,
                )
            except Exception:
                import sys, traceback
                exc_type, exc_obj, exc_tb = sys.exc_info()
                full_trace = "".join(traceback.format_exception(exc_type, exc_obj, exc_tb))
                caption = (
                    f"🚨 <b>Stream Update Error</b>\n"
                    f"📍 <b>Update Type:</b> <code>{type(update).__name__}</code>\n"
                    f"📍 <b>Error Type:</b> <code>{exc_type.__name__}</code>"
                )
                filename = f"update_error_{getattr(update, 'chat_id', 'unknown')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                await send_large_error(full_trace, caption, filename)

        async def raw_group_call_handler(client, update, users, chats) -> None:
            try:
                if isinstance(update, UpdateGroupCallParticipants):
                    await self._handle_group_call_participants_update(update)
            except (ChatWriteForbidden, Forbidden) as err:
                LOGGER(__name__).warning(
                    "VC notify update ignored because the bot cannot write to the target chat: %s",
                    err,
                )
            except Exception:
                import sys, traceback
                exc_type, exc_obj, exc_tb = sys.exc_info()
                full_trace = "".join(traceback.format_exception(exc_type, exc_obj, exc_tb))
                caption = (
                    f"VC Notify Error\n"
                    f"Update Type: {type(update).__name__}\n"
                    f"Error Type: {exc_type.__name__}"
                )
                filename = f"vc_notify_error_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                await send_large_error(full_trace, caption, filename)

        for assistant in assistants:
            assistant.on_update()(unified_update_handler)
        for raw_client in raw_clients:
            raw_client.add_handler(RawUpdateHandler(raw_group_call_handler), group=99)


JARVIS = Call()