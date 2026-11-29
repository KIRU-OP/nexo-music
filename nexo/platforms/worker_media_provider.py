"""Central Worker media provider.

YouTube.py and playback commands call this provider instead of owning API
configuration or HTTP request details. Telegram media storage/playback remains
handled by the existing Kirugram client.
"""
from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import requests
from requests.adapters import HTTPAdapter

WORKER_FALLBACK_API_URL = os.getenv(
    "WORKER_FALLBACK_API_URL",
    "https://youtubenewapi.skybotsdeveloper.workers.dev",
).strip()
WORKER_FALLBACK_API_KEY = os.getenv("WORKER_FALLBACK_API_KEY", "itsmesid").strip()
WORKER_FALLBACK_API_ATTEMPTS = min(
    3, max(1, int(os.getenv("WORKER_FALLBACK_API_ATTEMPTS", "3")))
)
WORKER_FALLBACK_API_RETRY_DELAY_MS = min(
    5000, max(0, int(os.getenv("WORKER_FALLBACK_API_RETRY_DELAY_MS", "1000")))
)


def worker_api_configured() -> bool:
    return bool(WORKER_FALLBACK_API_URL and WORKER_FALLBACK_API_KEY)


def _first_media_url(value: Any, media_format: str | None = None) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):
        preferred = (
            media_format, "url", "link", "downloadUrl", "download_url",
            "directLink", "streamLink", "audio_url", "video_url",
        )
        for key in preferred:
            if key:
                found = _first_media_url(value.get(key), media_format)
                if found:
                    return found
        for item in value.values():
            found = _first_media_url(item, media_format)
            if found:
                return found
    elif isinstance(value, (list, tuple)):
        for item in value:
            found = _first_media_url(item, media_format)
            if found:
                return found
    return None


def _select_media_links(data: dict, media_format: str, prefer_stream: bool) -> dict:
    stream_keys = (
        "streamingUrl", "streaming_url", "playbackUrl", "playback_url",
        "streamLink", "streamUrl", "stream_url", "audioUrl", "audio_url",
    )
    download_keys = (
        "directLink", "directUrl", "downloadLink", "downloadUrl",
        "download_url", "downloads",
    )
    play_keys = stream_keys + download_keys if prefer_stream else download_keys + stream_keys

    def pick(keys):
        for key in keys:
            url = _first_media_url(data.get(key), media_format)
            if url:
                return key, url
        return None, None

    play_key, play_url = pick(play_keys)
    cache_key, cache_url = pick(download_keys + stream_keys)
    return {
        "play_key": play_key,
        "play_url": play_url,
        "cache_key": cache_key or play_key,
        "cache_url": cache_url or play_url,
    }


def _fetch_worker_media_links(video_id: str, media_format: str, prefer_stream: bool) -> dict | None:
    if not worker_api_configured():
        return None

    session = requests.Session()
    session.mount("http://", HTTPAdapter(max_retries=0))
    session.mount("https://", HTTPAdapter(max_retries=0))
    try:
        endpoint = f"{WORKER_FALLBACK_API_URL.rstrip('/')}/api"
        params = {
            "key": WORKER_FALLBACK_API_KEY,
            "url": f"https://youtube.com/watch?v={video_id}",
            "format": media_format,
        }
        for attempt in range(WORKER_FALLBACK_API_ATTEMPTS):
            response = session.get(endpoint, params=params, timeout=(8, 25))
            if response.status_code not in {429, 500, 502, 503, 504}:
                break
            response.close()
            if attempt + 1 < WORKER_FALLBACK_API_ATTEMPTS:
                time.sleep(WORKER_FALLBACK_API_RETRY_DELAY_MS * (attempt + 1) / 1000)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not payload.get("success"):
            return None
        links = _select_media_links(payload, media_format, prefer_stream)
        return links if links.get("play_url") else None
    except Exception:
        return None
    finally:
        session.close()


async def get_worker_media_links(
    video_id: str, media_format: str, prefer_stream: bool = False
) -> dict | None:
    """Resolve a Worker audio/video URL without blocking the event loop."""
    return await asyncio.to_thread(
        _fetch_worker_media_links, str(video_id), str(media_format), bool(prefer_stream)
    )
