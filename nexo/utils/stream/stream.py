import asyncio
import logging
import os
from random import randint
from typing import Union

from pyrogram.types import InlineKeyboardMarkup

import config
from nexo import Carbon, YouTube, app
from nexo.core.call import JARVIS
from nexo.misc import db
from nexo.utils.database import add_active_video_chat, is_active_chat
from nexo.utils.exceptions import AssistantErr
from nexo.utils.inline import aq_markup, close_markup, stream_markup
from nexo.utils.pastebin import VIVAANBIN
from nexo.utils.stream.autodelete import (
    remember_player_message,
    remember_queue_message,
)
from nexo.utils.stream.cards import schedule_stream_card
from nexo.utils.stream.queue import put_queue, put_queue_index
from nexo.utils.errors import capture_internal_err

QUEUE_LIMIT = int(getattr(config, "QUEUE_LIMIT", os.getenv("QUEUE_LIMIT", "10")))
PLAYLIST_FETCH_LIMIT = int(
    getattr(
        config,
        "PLAYLIST_FETCH_LIMIT",
        os.getenv("PLAYLIST_FETCH_LIMIT", str(QUEUE_LIMIT)),
    )
)


def _set_player_message(chat_id, message) -> None:
    """Attach player controls only when the current queue item still exists."""
    queue = db.get(chat_id)
    if not queue or not isinstance(queue[0], dict):
        return
    queue[0]["mystic"] = message
    queue[0]["markup"] = "tg"


async def _join_youtube_with_fallback(
    chat_id,
    original_chat_id,
    vidid,
    title,
    mystic,
    file_path,
    direct,
    is_video,
    thumbnail,
):
    try:
        await JARVIS.join_call(
            chat_id,
            original_chat_id,
            file_path,
            video=is_video,
            image=thumbnail,
        )
        return file_path, direct
    except Exception:
        if direct:
            raise

    fallback_path, fallback_direct = await YouTube.download(
        vidid,
        mystic,
        video=is_video,
        videoid=vidid,
        title=title,
        stream=False,
    )
    if not fallback_path:
        raise AssistantErr("Unable to prepare YouTube stream.")
    await JARVIS.join_call(
        chat_id,
        original_chat_id,
        fallback_path,
        video=is_video,
        image=thumbnail,
    )
    return fallback_path, fallback_direct


logger = logging.getLogger(__name__)


async def _download_youtube_with_retry(
    vidid, mystic, is_video, title, attempts=2
):
    """Retry transient YouTube source failures before reporting playback failure."""
    last_error = None
    for attempt in range(1, max(1, attempts) + 1):
        try:
            file_path, direct = await YouTube.download(
                vidid,
                mystic,
                video=is_video,
                videoid=vidid,
                stream=True,
                title=title,
            )
            if file_path:
                return file_path, direct
            logger.warning(
                "YouTube download returned no media path | video_id=%s | attempt=%s/%s",
                vidid,
                attempt,
                attempts,
            )
        except Exception as exc:
            last_error = exc
            logger.warning(
                "YouTube download attempt failed | video_id=%s | attempt=%s/%s | error_type=%s",
                vidid,
                attempt,
                attempts,
                type(exc).__name__,
            )
        if attempt < attempts:
            await asyncio.sleep(1.5 * attempt)

    if last_error:
        logger.error(
            "YouTube download retries exhausted | video_id=%s | last_error_type=%s",
            vidid,
            type(last_error).__name__,
        )
    return None, True


@capture_internal_err
async def stream(
    _,
    mystic,
    user_id,
    result,
    chat_id,
    user_name,
    original_chat_id,
    video: Union[bool, str] = None,
    streamtype: Union[bool, str] = None,
    spotify: Union[bool, str] = None,
    forceplay: Union[bool, str] = None,
) -> None:
    if not result:
        return

    forceplay = bool(forceplay)
    is_video = bool(video)

    if forceplay:
        await JARVIS.force_stop_stream(chat_id)

    if streamtype == "playlist":
        msg = f"{_['play_19']}\n\n"
        count = 0
        position = 0
        queue_was_full = len(db.get(chat_id) or []) >= QUEUE_LIMIT

        for search in result:
            if count >= PLAYLIST_FETCH_LIMIT:
                break
            if len(db.get(chat_id) or []) >= QUEUE_LIMIT:
                break
            try:
                title, duration_min, duration_sec, thumbnail, vidid = await YouTube.details(
                    search, videoid=search
                )
            except Exception:
                continue

            if str(duration_min) == "None":
                continue
            if duration_sec and duration_sec > config.DURATION_LIMIT:
                continue

            if await is_active_chat(chat_id):
                await put_queue(
                    chat_id,
                    original_chat_id,
                    f"vid_{vidid}",
                    title,
                    duration_min,
                    user_name,
                    vidid,
                    user_id,
                    "video" if is_video else "audio",
                )
                position = len(db.get(chat_id)) - 1
                count += 1
                msg += f"{count}. {title[:70]}\n"
                msg += f"{_['play_20']} {position}\n\n"
            else:
                if not forceplay:
                    db[chat_id] = []
                try:
                    file_path, direct = await YouTube.download(
                        vidid,
                        mystic,
                        video=is_video,
                        videoid=vidid,
                        stream=True,
                        title=title,
                    )
                except Exception:
                    raise AssistantErr(_["play_14"])
                if not file_path:
                    raise AssistantErr(_["play_14"])

                file_path, direct = await _join_youtube_with_fallback(
                    chat_id,
                    original_chat_id,
                    vidid,
                    title,
                    mystic,
                    file_path,
                    direct,
                    is_video,
                    thumbnail,
                )
                await put_queue(
                    chat_id,
                    original_chat_id,
                    file_path if direct else f"vid_{vidid}",
                    title,
                    duration_min,
                    user_name,
                    vidid,
                    user_id,
                    "video" if is_video else "audio",
                    forceplay=forceplay,
                )
                button = stream_markup(_, chat_id)
                schedule_stream_card(
                    chat_id=chat_id,
                    original_chat_id=original_chat_id,
                    videoid=vidid,
                    user_id=user_id,
                    caption=_["stream_1"].format(
                        f"https://t.me/{app.username}?start=info_{vidid}",
                        title[:23],
                        duration_min,
                        user_name,
                    ),
                    button=button,
                    markup="stream",
                )

        if count == 0:
            if queue_was_full:
                raise AssistantErr(
                    f"Queue limit reached. Only {QUEUE_LIMIT} tracks are allowed per chat."
                )
            return
        link = await VIVAANBIN(msg)
        lines = msg.count("\n")
        car = os.linesep.join(msg.split(os.linesep)[:17]) if lines >= 17 else msg
        try:
            carbon = await Carbon.generate(car, randint(100, 10000000))
            playlist_photo = carbon
        except Exception:
            playlist_photo = config.PLAYLIST_IMG_URL
        upl = close_markup(_)
        final_position = len(db.get(chat_id) or []) - 1
        if final_position < 0:
            final_position = 0
        return await app.send_photo(
            original_chat_id,
            photo=playlist_photo,
            caption=_["play_21"].format(final_position, link),
            reply_markup=upl,
        )

    elif streamtype == "youtube":
        link = result["link"]
        vidid = result["vidid"]
        title = (result["title"]).title()
        duration_min = result["duration_min"]
        thumbnail = result["thumb"]

        if await is_active_chat(chat_id):
            await put_queue(
                chat_id,
                original_chat_id,
                f"vid_{vidid}",
                title,
                duration_min,
                user_name,
                vidid,
                user_id,
                "video" if is_video else "audio",
            )
            position = len(db.get(chat_id)) - 1
            button = aq_markup(_, chat_id)
            queue_notice = await app.send_message(
                chat_id=original_chat_id,
                text=_["queue_4"].format(position, title[:27], duration_min, user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
            remember_queue_message(chat_id, queue_notice, position)
        else:
            file_path, direct = await _download_youtube_with_retry(
                vidid, mystic, is_video, title
            )
            if not file_path:
                raise AssistantErr(_["play_14"])

            if not forceplay:
                db[chat_id] = []
            file_path, direct = await _join_youtube_with_fallback(
                chat_id,
                original_chat_id,
                vidid,
                title,
                mystic,
                file_path,
                direct,
                is_video,
                thumbnail,
            )
            await put_queue(
                chat_id,
                original_chat_id,
                file_path if direct else f"vid_{vidid}",
                title,
                duration_min,
                user_name,
                vidid,
                user_id,
                "video" if is_video else "audio",
                forceplay=forceplay,
            )
            button = stream_markup(_, chat_id)
            schedule_stream_card(
                chat_id=chat_id,
                original_chat_id=original_chat_id,
                videoid=vidid,
                user_id=user_id,
                caption=_["stream_1"].format(
                    f"https://t.me/{app.username}?start=info_{vidid}",
                    title[:23],
                    duration_min,
                    user_name,
                ),
                button=button,
                markup="stream",
            )

    elif streamtype == "soundcloud":
        file_path = result["filepath"]
        title = result["title"]
        duration_min = result["duration_min"]
        if not file_path:
            raise AssistantErr(_["play_14"])

        if await is_active_chat(chat_id):
            await put_queue(
                chat_id,
                original_chat_id,
                file_path,
                title,
                duration_min,
                user_name,
                streamtype,
                user_id,
                "audio",
            )
            position = len(db.get(chat_id)) - 1
            button = aq_markup(_, chat_id)
            queue_notice = await app.send_message(
                chat_id=original_chat_id,
                text=_["queue_4"].format(position, title[:27], duration_min, user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
            remember_queue_message(chat_id, queue_notice, position)
        else:
            if not forceplay:
                db[chat_id] = []
            await JARVIS.join_call(chat_id, original_chat_id, file_path, video=False)
            await put_queue(
                chat_id,
                original_chat_id,
                file_path,
                title,
                duration_min,
                user_name,
                streamtype,
                user_id,
                "audio",
                forceplay=forceplay,
            )
            button = stream_markup(_, chat_id)
            run = await app.send_photo(
                original_chat_id,
                photo=config.SOUNCLOUD_IMG_URL,
                caption=_["stream_1"].format(
                    config.SUPPORT_CHAT, title[:23], duration_min, user_name
                ),
                reply_markup=InlineKeyboardMarkup(button),
            )
            _set_player_message(chat_id, run)
            remember_player_message(chat_id, run)

    elif streamtype == "telegram":
        file_path = result["path"]
        link = result["link"]
        title = (result["title"]).title()
        duration_min = result["dur"]
        if not file_path:
            raise AssistantErr(_["play_14"])

        if await is_active_chat(chat_id):
            await put_queue(
                chat_id,
                original_chat_id,
                file_path,
                title,
                duration_min,
                user_name,
                streamtype,
                user_id,
                "video" if is_video else "audio",
            )
            position = len(db.get(chat_id)) - 1
            button = aq_markup(_, chat_id)
            queue_notice = await app.send_message(
                chat_id=original_chat_id,
                text=_["queue_4"].format(position, title[:27], duration_min, user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
            remember_queue_message(chat_id, queue_notice, position)
        else:
            if not forceplay:
                db[chat_id] = []
            await JARVIS.join_call(chat_id, original_chat_id, file_path, video=is_video)
            await put_queue(
                chat_id,
                original_chat_id,
                file_path,
                title,
                duration_min,
                user_name,
                streamtype,
                user_id,
                "video" if is_video else "audio",
                forceplay=forceplay,
            )
            if is_video:
                await add_active_video_chat(chat_id)
            button = stream_markup(_, chat_id)
            run = await app.send_photo(
                original_chat_id,
                photo=config.TELEGRAM_VIDEO_URL if is_video else config.TELEGRAM_AUDIO_URL,
                caption=_["stream_1"].format(link, title[:23], duration_min, user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
            _set_player_message(chat_id, run)
            remember_player_message(chat_id, run)

    elif streamtype == "live":
        link = result["link"]
        vidid = result["vidid"]
        title = (result["title"]).title()
        thumbnail = result["thumb"]
        duration_min = "Live Track"

        if await is_active_chat(chat_id):
            await put_queue(
                chat_id,
                original_chat_id,
                f"live_{vidid}",
                title,
                duration_min,
                user_name,
                vidid,
                user_id,
                "video" if is_video else "audio",
            )
            position = len(db.get(chat_id)) - 1
            button = aq_markup(_, chat_id)
            queue_notice = await app.send_message(
                chat_id=original_chat_id,
                text=_["queue_4"].format(position, title[:27], duration_min, user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
            remember_queue_message(chat_id, queue_notice, position)
        else:
            if not forceplay:
                db[chat_id] = []
            n, file_path = await YouTube.video(link)
            if n == 0:
                raise AssistantErr(_["str_3"])
            if not file_path:
                raise AssistantErr(_["play_14"])

            await JARVIS.join_call(
                chat_id,
                original_chat_id,
                file_path,
                video=is_video,
                image=thumbnail or None,
            )
            await put_queue(
                chat_id,
                original_chat_id,
                f"live_{vidid}",
                title,
                duration_min,
                user_name,
                vidid,
                user_id,
                "video" if is_video else "audio",
                forceplay=forceplay,
            )
            button = stream_markup(_, chat_id)
            schedule_stream_card(
                chat_id=chat_id,
                original_chat_id=original_chat_id,
                videoid=vidid,
                user_id=user_id,
                caption=_["stream_1"].format(
                    f"https://t.me/{app.username}?start=info_{vidid}",
                    title[:23],
                    duration_min,
                    user_name,
                ),
                button=button,
                markup="tg",
            )

    elif streamtype == "index":
        link = result
        title = "ɪɴᴅᴇx ᴏʀ ᴍ3ᴜ8 ʟɪɴᴋ"
        duration_min = "00:00"

        if await is_active_chat(chat_id):
            await put_queue_index(
                chat_id,
                original_chat_id,
                "index_url",
                title,
                duration_min,
                user_name,
                link,
                "video" if is_video else "audio",
            )
            position = len(db.get(chat_id)) - 1
            button = aq_markup(_, chat_id)
            await mystic.edit_text(
                text=_["queue_4"].format(position, title[:27], duration_min, user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
            remember_queue_message(chat_id, mystic, position)
        else:
            if not forceplay:
                db[chat_id] = []
            await JARVIS.join_call(
                chat_id,
                original_chat_id,
                link,
                video=is_video,
            )
            await put_queue_index(
                chat_id,
                original_chat_id,
                "index_url",
                title,
                duration_min,
                user_name,
                link,
                "video" if is_video else "audio",
                forceplay=forceplay,
            )
            button = stream_markup(_, chat_id)
            run = await app.send_photo(
                original_chat_id,
                photo=config.STREAM_IMG_URL,
                caption=_["stream_2"].format(user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
            _set_player_message(chat_id, run)
            remember_player_message(chat_id, run)
            await mystic.delete()
