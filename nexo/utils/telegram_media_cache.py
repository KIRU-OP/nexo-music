"""Persistent Telegram-side media cache for YouTube audio.

Only Kurigram's existing bot client is used for Telegram uploads and downloads.
The cache channel defaults to LOGGER_ID; set TG_CACHE_CHANNEL_ID to use a
dedicated private channel instead.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path

from nexo.logging import LOGGER

logger = LOGGER(__name__)
MIN_MEDIA_BYTES = 128 * 1024


def _cache_chat_id() -> int:
    raw = (os.getenv("TG_CACHE_CHANNEL_ID") or os.getenv("LOGGER_ID") or "").strip()
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def _cache_collection():
    from nexo.core.mongo import mongodb

    return mongodb.youtube_telegram_cache


def _valid_file(path: str | None) -> bool:
    try:
        return bool(path and os.path.isfile(path) and os.path.getsize(path) >= MIN_MEDIA_BYTES)
    except OSError:
        return False


async def get_telegram_cached_media(video_id: str, media_type: str = "audio") -> str | None:
    """Fetch a cached Telegram message to the local downloads directory."""
    if not video_id or media_type != "audio":
        return None

    collection = _cache_collection()
    query = {"video_id": str(video_id), "media_type": media_type}
    record = await collection.find_one(query)
    if not record:
        return None

    chat_id = int(record.get("cache_chat_id") or _cache_chat_id() or 0)
    message_id = record.get("message_id")
    if not chat_id or not message_id:
        return None

    from nexo import app

    target = Path("downloads") / f"{video_id}.mp3"
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        message = await app.get_messages(chat_id, int(message_id))
        if not message or not getattr(message, "audio", None):
            await collection.delete_one(query)
            return None

        downloaded = await app.download_media(message, file_name=str(target))
        path = str(downloaded or target)
        if not _valid_file(path):
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass
            return None

        logger.info(
            "Telegram media cache hit | media=%s | video_id=%s | message_id=%s",
            media_type,
            video_id,
            message_id,
        )
        return path
    except Exception as exc:
        # A stale or inaccessible Telegram reference must not block a fresh upload.
        try:
            await collection.delete_one(query)
        except Exception:
            pass
        logger.warning(
            "Telegram media cache read failed | video_id=%s | reason=%s",
            video_id,
            type(exc).__name__,
        )
        return None


async def search_telegram_cached_media(query: str, limit: int = 10) -> list[dict]:
    """Search previously cached Telegram audio by title when YouTube is unavailable."""
    term = str(query or "").strip()
    if not term or len(term) < 2:
        return []

    collection = _cache_collection()
    cursor = collection.find(
        {
            "media_type": "audio",
            "title": {"$regex": re.escape(term), "$options": "i"},
            "message_id": {"$exists": True},
        }
    ).sort("updated_at", -1).limit(max(1, min(int(limit), 25)))

    results = []
    async for record in cursor:
        video_id = str(record.get("video_id") or "").strip()
        title = str(record.get("title") or "").strip()
        if not video_id or not title:
            continue
        duration_seconds = int(record.get("duration_seconds") or 0)
        if duration_seconds <= 0:
            # Older cache records may predate duration metadata; read it from Telegram.
            try:
                from nexo import app
                chat_id = int(record.get("cache_chat_id") or _cache_chat_id() or 0)
                message_id = int(record.get("message_id") or 0)
                if chat_id and message_id:
                    cached_message = await app.get_messages(chat_id, message_id)
                    duration_seconds = int(
                        getattr(getattr(cached_message, "audio", None), "duration", 0) or 0
                    )
            except Exception:
                duration_seconds = 0
        duration = (
            f"{duration_seconds // 60}:{duration_seconds % 60:02d}"
            if duration_seconds > 0 else "None"
        )
        results.append({
            "id": video_id,
            "title": title,
            "duration": duration,
            "link": f"https://www.youtube.com/watch?v={video_id}",
            "thumbnails": [{"url": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"}],
            "channel": {"name": ""},
            "cached": True,
        })
    return results


async def store_telegram_cached_media(
    video_id: str,
    title: str,
    file_path: str,
    media_type: str = "audio",
) -> bool:
    """Upload an authorized audio file once and persist its Telegram message ref."""
    if not video_id or media_type != "audio" or not _valid_file(file_path):
        return False

    chat_id = _cache_chat_id()
    if not chat_id:
        logger.warning("Telegram media cache disabled: set TG_CACHE_CHANNEL_ID or LOGGER_ID.")
        return False

    collection = _cache_collection()
    query = {"video_id": str(video_id), "media_type": media_type}
    existing = await collection.find_one(query)
    if existing and existing.get("message_id") and existing.get("cache_chat_id"):
        return True

    from nexo import app

    try:
        message = await app.send_audio(
            chat_id=chat_id,
            audio=file_path,
            title=(title or video_id)[:64],
            caption=f"NEXO audio cache • YouTube ID: {video_id}",
        )
        media = getattr(message, "audio", None)
        if not media or not getattr(media, "file_id", None):
            logger.warning("Telegram cache upload returned no audio file reference | video_id=%s", video_id)
            return False

        await collection.update_one(
            query,
            {
                "$set": {
                    "video_id": str(video_id),
                    "media_type": media_type,
                    "title": title or video_id,
                    "cache_chat_id": chat_id,
                    "message_id": int(message.id),
                    "file_id": media.file_id,
                    "file_unique_id": getattr(media, "file_unique_id", None),
                    "file_size": getattr(media, "file_size", None),
                    "duration_seconds": int(getattr(media, "duration", 0) or 0),
                    "updated_at": datetime.now(timezone.utc),
                }
            },
            upsert=True,
        )
        logger.info(
            "Telegram media cache saved | media=%s | video_id=%s | message_id=%s",
            media_type,
            video_id,
            message.id,
        )
        return True
    except Exception as exc:
        logger.warning(
            "Telegram media cache upload failed | video_id=%s | reason=%s",
            video_id,
            type(exc).__name__,
        )
        return False
