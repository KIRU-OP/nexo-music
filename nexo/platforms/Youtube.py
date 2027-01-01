import asyncio
import random
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Union
import string
import requests
import yt_dlp
from pyrogram.enums import MessageEntityType
from pyrogram.types import Message
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
try:  # SkyBotsDeveloper fork ships the async API as `future`
    from youtubesearchpython.__future__ import VideosSearch
    try:
        from youtubesearchpython.__future__ import Recommendations
    except ImportError:
        Recommendations = None
except ImportError:  # original youtube-search-python ships it as `__future__`
    from youtubesearchpython.__future__ import VideosSearch
    try:
        from youtubesearchpython.__future__ import Recommendations
    except ImportError:
        Recommendations = None
import base64
from nexo import LOGGER
from nexo.utils.database import is_on_off
from nexo.utils.formatters import time_to_seconds
from nexo.utils.url_guard import is_safe_media_url
from nexo.security import build_subprocess_env
from nexo.utils.stream.source_status import set_youtube_source_status
from nexo.utils.autoplay_context_db import (
    learn_artist,
    looks_like_artist,
    matches_core,
    matches_topic,
    detect_mood,
    STRICT_LANGS as _STRICT_LANGS,
    ARTIST_LANG as _ARTIST_LANG,
    add_recent as _add_recent,
    recent_artists as _recent_artists,
    _resolve_artist,
)
try:   # remix filter + artist resolve + spelling-proof same-song (autoplay_context_db)
    from nexo.utils.autoplay_context_db import (
        is_remix,
        title_keys as _title_keys,
        _keys_match,
        _resolve_artist,
    )
except ImportError:  # pragma: no cover
    _title_keys = None
    _keys_match = None
    _resolve_artist = None

    def is_remix(*_a, **_k):
        return False
try:   # artist-lock (autoplay_context_db v3+): ek artist ka gaana lagao to usi ke gaane
    from nexo.utils.autoplay_context_db import build_artist_queries, _artist_hit
except ImportError:  # pragma: no cover
    def build_artist_queries(*_a, **_k):
        return []

    def _artist_hit(*_a, **_k):
        return False
try:   # language lock + mood (autoplay_context_db v2.3+). Purana module ho to bina lock ke chalta hai.
    from nexo.utils.autoplay_context_db import (
        STRICT_LANGS as _STRICT_LANG,
        classify_song,
        detect_language,
        dominant_mood,
        language_match,
        learn_channel_language,
        llm_enabled,
        mood_hit,
        mood_ok,
        normalize_lang,
        verify_language,
        warm_channel_langs,
    )
    _LANG_LOCK = True
except ImportError:  # pragma: no cover
    _LANG_LOCK = False
    _STRICT_LANG = False

    def detect_language(*_a, **_k):
        return None

    def dominant_mood(*_a, **_k):
        return None

    def language_match(*_a, **_k):
        return 1

    def mood_hit(*_a, **_k):
        return False

    def mood_ok(*_a, **_k):
        return True

    def normalize_lang(x):
        return x

    async def classify_song(*_a, **_k):
        return None

    async def verify_language(*_a, **_k):
        return None

    async def learn_channel_language(*_a, **_k):
        return None

    async def warm_channel_langs():
        return None

    def llm_enabled():
        return False
from nexo.utils.played_db import _same_song
from config import DURATION_LIMIT, ZEFRON_API_KEY, autoclean

logger = LOGGER(__name__)

DEFAULT_WORKER_FALLBACK_API_URL = "https://sky-ytapi.ailuna11880.workers.dev"
LEGACY_WORKER_FALLBACK_API_URL = "https://youtubenewapi.skybotsdeveloper.workers.dev"


def _worker_api_url_from_env():
    value = os.getenv("WORKER_FALLBACK_API_URL", DEFAULT_WORKER_FALLBACK_API_URL).strip()
    # Existing deployment variables may still point to the old worker.
    if value.rstrip("/") == LEGACY_WORKER_FALLBACK_API_URL:
        return DEFAULT_WORKER_FALLBACK_API_URL
    return value


WORKER_FALLBACK_API_URL = _worker_api_url_from_env()
WORKER_FALLBACK_API_KEY = os.getenv("WORKER_FALLBACK_API_KEY", "itsmesid").strip()
ZEFRON_API_URL = os.getenv("ZEFRON_API_URL", "https://zefronapi.me").strip().rstrip("/")
ZEFRON_META_URL = os.getenv("ZEFRON_META_URL", ZEFRON_API_URL).strip().rstrip("/")
ZEFRON_API_KEY = (ZEFRON_API_KEY or os.getenv("ZEFRON_API_KEY") or "ZEFRONFREE036653020801I").strip()


def _safe_provider_error(error) -> str:
    """Redact credentials that may appear in provider request URLs."""
    message = str(error)
    for secret in (ZEFRON_API_KEY, WORKER_FALLBACK_API_KEY):
        if secret:
            message = message.replace(secret, "[REDACTED]")
    return re.sub(r"(?i)(api_key|key)=([^&\s]+)", r"\1=[REDACTED]", message)
MIN_CACHED_MEDIA_BYTES = 128 * 1024
DOWNLOAD_CACHE_EXTENSIONS = (".m4a", ".mp3", ".mp4", ".webm")


def int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def bool_env(name: str, default: bool = True) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "off", "no"}


# ---------------------------------------------------------------------------
# Resilient video lookup: retry VideosSearch, then fall back to yt-dlp
# ---------------------------------------------------------------------------
VIDEO_SEARCH_ATTEMPTS = max(1, int_env("YOUTUBE_SEARCH_ATTEMPTS", 4))
VIDEO_SEARCH_RETRY_DELAY = max(0, int_env("YOUTUBE_SEARCH_RETRY_DELAY_MS", 800)) / 1000


def _format_duration(seconds) -> str:
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return "None"
    if seconds <= 0:
        return "None"
    h, rem = divmod(seconds, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def _short_views(count) -> str:
    try:
        n = float(count)
    except (TypeError, ValueError):
        return ""
    for div, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= div:
            return f"{n / div:.1f}".rstrip("0").rstrip(".") + f"{suffix} views"
    return f"{int(n)} views"


def _ytdlp_entry_to_result(entry: dict):
    vid = entry.get("id")
    if not vid:
        return None
    thumb = entry.get("thumbnail")
    if not thumb:
        thumbs = entry.get("thumbnails") or []
        thumb = thumbs[-1].get("url") if thumbs else None
    thumb = thumb or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
    return {
        "id": vid,
        "title": entry.get("title") or "Unknown",
        "duration": _format_duration(entry.get("duration")),
        "link": entry.get("webpage_url") or f"https://www.youtube.com/watch?v={vid}",
        "thumbnails": [{"url": thumb}],
        # VideosSearch jaisi keys, taaki baaki code ("Unknown Channel/Views") na dikhaye
        "channel": {"name": entry.get("channel") or entry.get("uploader") or ""},
        "viewCount": {"short": _short_views(entry.get("view_count"))},
    }


def _ytdlp_lookup_sync(query: str, limit: int) -> list:
    """Search YouTube and normalize results; never download media in lookup."""
    query = str(query or "").strip()
    if not query:
        return []

    is_url = query.startswith(("http://", "https://"))
    target = query if is_url else f"ytsearch{max(1, int(limit))}:{query}"
    base_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 3,
        "extractor_retries": 3,
        "file_access_retries": 2,
        "ignoreerrors": True,
        "playlistend": max(1, int(limit)),
        "extract_flat": "in_playlist" if not is_url else False,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        },
    }

    # YouTube can temporarily reject one player client. Try independent client
    # configurations instead of treating one extractor response as final.
    client_sets = (["android", "web"], ["web"], ["android"])
    last_error = None
    for clients in client_sets:
        opts = dict(base_opts)
        opts["extractor_args"] = {"youtube": {"player_client": clients}}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target, download=False)
            entries = info.get("entries") if info and "entries" in info else [info]
            results = []
            for entry in entries or []:
                if not isinstance(entry, dict):
                    continue
                item = _ytdlp_entry_to_result(entry)
                if item:
                    results.append(item)
            if results:
                return results[:limit]
        except Exception as exc:
            last_error = exc
            logger.warning(
                "yt-dlp metadata lookup failed | query=%r | player_client=%s | reason=%s",
                query[:120], ",".join(clients), exc,
            )

    if last_error:
        raise last_error
    return []


def _ytmusic_lookup_sync(query: str, limit: int) -> list:
    """Independent YouTube Music metadata fallback for search outages."""
    from ytmusicapi import YTMusic

    api = YTMusic()
    results = []
    seen = set()

    # A direct watch URL is not a search query. Resolve its video ID with
    # YouTube Music's song endpoint before trying text search fallbacks.
    video_match = re.search(
        r"(?:youtube\.com/(?:watch\?.*?v=|shorts/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})",
        str(query or ""),
    )
    if video_match:
        video_id = video_match.group(1)
        try:
            song = api.get_song(video_id) or {}
            details = song.get("videoDetails") or {}
            title = details.get("title")
            resolved_id = details.get("videoId") or video_id
            if title and resolved_id:
                thumbs = ((details.get("thumbnail") or {}).get("thumbnails") or [])
                thumb = thumbs[-1].get("url") if thumbs else None
                duration = details.get("lengthSeconds")
                try:
                    duration = int(duration) if duration is not None else 0
                except (TypeError, ValueError):
                    duration = 0
                return [{
                    "id": resolved_id,
                    "title": title,
                    "duration": _format_duration(duration),
                    "link": f"https://www.youtube.com/watch?v={resolved_id}",
                    "thumbnails": [{"url": thumb or f"https://i.ytimg.com/vi/{resolved_id}/hqdefault.jpg"}],
                    "channel": {"name": details.get("author") or "YouTube"},
                    "viewCount": {"short": _short_views(details.get("viewCount"))},
                }]
        except Exception as exc:
            logger.warning(
                "YouTube Music direct video metadata lookup failed | video_id=%s | reason=%s",
                video_id, exc,
            )

    for filter_name in ("songs", "videos"):
        try:
            matches = api.search(query, filter=filter_name, limit=max(1, int(limit))) or []
        except Exception as exc:
            logger.warning(
                "YouTube Music metadata lookup failed | filter=%s | query=%r | reason=%s",
                filter_name, str(query)[:120], exc,
            )
            continue
        for entry in matches:
            video_id = entry.get("videoId")
            title = entry.get("title")
            if not video_id or not title or video_id in seen:
                continue
            artists = entry.get("artists") or []
            channel = ", ".join(
                artist.get("name", "") for artist in artists if artist.get("name")
            ) or entry.get("author", "")
            thumbnails = entry.get("thumbnails") or []
            thumb = thumbnails[-1].get("url") if thumbnails else None
            duration = entry.get("duration_seconds")
            if not duration:
                duration_text = str(entry.get("duration") or "")
                try:
                    duration = sum(
                        int(part) * (60 ** index)
                        for index, part in enumerate(reversed(duration_text.split(":")))
                    )
                except (TypeError, ValueError):
                    duration = 0
            seen.add(video_id)
            results.append({
                "id": video_id,
                "title": title,
                "duration": _format_duration(duration),
                "link": f"https://www.youtube.com/watch?v={video_id}",
                "thumbnails": [{"url": thumb or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"}],
                "channel": {"name": channel or "YouTube"},
                "viewCount": {"short": ""},
            })
            if len(results) >= limit:
                return results
    return results


# Set when youtubesearchpython is incompatible with installed httpx (>=0.28).
# Once set, VideosSearch is skipped and yt-dlp is used directly.

# Public YouTube Music artist catalogue cache (artist -> normalized video results).
_YTMUSIC_ARTIST_CACHE = {}
_YTMUSIC_CACHE_TTL = 1800

def _ytmusic_artist_catalog_sync(artist_name: str, max_album_pages: int = 30) -> list:
    """Search YouTube Music directly for an artist, then expand their discography."""
    try:
        from ytmusicapi import YTMusic
        api = YTMusic()
        wanted = re.sub(r"\s+", " ", artist_name or "").strip().casefold()
        if not wanted:
            return []

        output, seen = [], set()

        def exact_credit_names(entry):
            names = []
            for item in entry.get("artists") or []:
                if isinstance(item, dict) and item.get("name"):
                    names.append(str(item["name"]))
                elif isinstance(item, str) and item.strip():
                    names.append(item.strip())
            author = entry.get("author")
            if isinstance(author, str) and author.strip():
                names.append(author.strip())
            return names

        def add_track(track, album_title=""):
            video_id = track.get("videoId") or track.get("video_id")
            title = track.get("title")
            credited = exact_credit_names(track)
            exact = any(
                wanted == re.sub(r"\s+", " ", name).strip().casefold()
                for name in credited
            )
            if not video_id or not title or video_id in seen or not exact:
                return
            duration = track.get("duration_seconds")
            if not duration:
                raw = str(track.get("duration") or "")
                try:
                    duration = sum(
                        int(part) * (60 ** idx)
                        for idx, part in enumerate(reversed(raw.split(":")))
                    )
                except (TypeError, ValueError):
                    duration = 0
            thumbs = track.get("thumbnails") or []
            thumb = (
                thumbs[-1].get("url")
                if thumbs and isinstance(thumbs[-1], dict)
                else f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
            )
            seen.add(video_id)
            output.append({
                "id": video_id,
                "title": title,
                "duration": _format_duration(duration),
                "link": f"https://www.youtube.com/watch?v={video_id}",
                "thumbnails": [{"url": thumb}],
                "channel": {"name": ", ".join(credited)},
                "artists": credited,
                "album": album_title or (\n                    (track.get("album") or {}).get("name", "")\n                    if isinstance(track.get("album"), dict) else str(track.get("album") or "")\n                ),
            })

        # Search the artist's actual YouTube Music songs/videos first. The
        # artist page's albums section is often empty for regional artists.
        search_queries = (
            artist_name,
            f"{artist_name} songs",
            f"{artist_name} Bhojpuri songs",
            f"{artist_name} official songs",
            f"{artist_name} all songs",
        )
        for query in search_queries:
            for filter_name in ("songs", "videos"):
                try:
                    matches = api.search(query, filter=filter_name, limit=100) or []
                except Exception as exc:
                    logger.warning(
                        "YouTube Music artist search failed | artist=%s | filter=%s | query=%r | %s",
                        artist_name, filter_name, query, exc,
                    )
                    continue
                for track in matches:
                    if isinstance(track, dict):
                        add_track(track)

        # Expand the exact artist profile when available; do not require the
        # album list to exist before using the direct search results above.
        matches = api.search(artist_name, filter="artists", limit=20) or []
        artist = next(
            (item for item in matches
             if item.get("browseId") and
             re.sub(r"\s+", " ", str(item.get("artist") or item.get("name") or "")).strip().casefold() == wanted),
            None,
        )
        album_count = 0
        if artist:
            details = api.get_artist(artist["browseId"]) or {}
            album_section = details.get("albums") or {}
            albums = list(album_section.get("results") or [])
            params = album_section.get("params")
            seen_pages = set()
            for _ in range(max(0, int(max_album_pages) - 1)):
                if not params or params in seen_pages:
                    break
                seen_pages.add(params)
                try:
                    page = api.get_artist_albums(artist["browseId"], params) or {}
                except Exception as exc:
                    logger.warning(
                        "YouTube Music artist album page failed | artist=%s | %s",
                        artist_name, exc,
                    )
                    break
                albums.extend(page.get("results") or [])
                next_params = page.get("params")
                if not next_params or next_params == params:
                    break
                params = next_params

            album_ids = set()
            for album in albums:
                browse_id = album.get("browseId")
                if not browse_id or browse_id in album_ids:
                    continue
                album_ids.add(browse_id)
                try:
                    album_data = api.get_album(browse_id) or {}
                except Exception as exc:
                    logger.warning(
                        "YouTube Music album fetch failed | artist=%s | album=%s | %s",
                        artist_name, album.get("title"), exc,
                    )
                    continue
                for track in album_data.get("tracks") or []:
                    if isinstance(track, dict):
                        add_track(track, album.get("title") or album_data.get("title") or "")
            album_count = len(album_ids)

        logger.info(
            "YouTube Music artist search/catalogue loaded | artist=%s | albums=%s | verified_tracks=%s",
            artist_name, album_count, len(output),
        )
        return output
    except Exception as exc:
        logger.warning(
            "YouTube Music artist catalogue failed | artist=%s | %s",
            artist_name, exc,
        )
        return []

async def _get_ytmusic_artist_catalog(artist_name: str) -> list:
    now = time.time()
    cached = _YTMUSIC_ARTIST_CACHE.get((artist_name or "").casefold())
    if cached and now - cached[0] < _YTMUSIC_CACHE_TTL:
        return list(cached[1])
    loop = asyncio.get_running_loop()
    results = await loop.run_in_executor(None, _ytmusic_artist_catalog_sync, artist_name)
    if results:
        _YTMUSIC_ARTIST_CACHE[(artist_name or "").casefold()] = (now, results)
        if len(_YTMUSIC_ARTIST_CACHE) > 100:
            oldest = min(_YTMUSIC_ARTIST_CACHE, key=lambda key: _YTMUSIC_ARTIST_CACHE[key][0])
            _YTMUSIC_ARTIST_CACHE.pop(oldest, None)
    return results


_VIDEOSSEARCH_BROKEN = False


def _is_proxies_incompat(exc: Exception) -> bool:
    if not isinstance(exc, TypeError):
        return False
    message = str(exc)
    # Both errors are deterministic client/library incompatibilities; retrying
    # VideosSearch cannot repair them, so go straight to independent metadata
    # fallbacks instead of repeating the same failed request four times.
    return (
        "proxies" in message
        or 'can only concatenate str (not "NoneType") to str' in message
    )


def _zefron_video_id(query: str):
    """Extract a YouTube video ID from a URL or a bare ID."""
    value = str(query or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", value):
        return value
    match = re.search(
        r"(?:youtube\.com/(?:watch\?[^#]*?v=|shorts/|embed/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})",
        value,
    )
    return match.group(1) if match else None


def _youtube_oembed_lookup_sync(query: str, limit: int = 1) -> list:
    """Resolve public video metadata from YouTube's exact-ID oEmbed endpoint."""
    video_id = _zefron_video_id(query)
    if not video_id:
        return []
    canonical_url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        response = requests.get(
            "https://www.youtube.com/oembed",
            params={"url": canonical_url, "format": "json"},
            headers={"User-Agent": "Mozilla/5.0 (compatible; NEXO Music)"},
            timeout=(5, 12),
        )
        response.raise_for_status()
        payload = response.json()
        title = str(payload.get("title") or "").strip()
        if not title:
            return []
        return [{
            "id": video_id,
            "title": title,
            "duration": "None",
            "link": canonical_url,
            "thumbnails": [{
                "url": payload.get("thumbnail_url")
                or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
            }],
            "channel": {"name": payload.get("author_name") or "YouTube"},
            "viewCount": {"short": ""},
        }]
    except Exception as exc:
        logger.warning(
            "YouTube oEmbed exact metadata lookup failed | video_id=%s | reason=%s",
            video_id, exc,
        )
        return []


def _zefron_duration(value):
    if isinstance(value, (int, float)):
        return max(0, int(value))
    raw = str(value or "").strip()
    if raw.isdigit():
        return int(raw)
    parts = raw.split(":")
    if 1 < len(parts) <= 3 and all(part.isdigit() for part in parts):
        total = 0
        for part in parts:
            total = total * 60 + int(part)
        return total
    return 0


def _zefron_lookup_sync(query: str, limit: int = 1) -> list:
    """Use the supplied yt.py Zefron metadata routes; return VideosSearch-style rows."""
    if not ZEFRON_META_URL:
        return []
    video_id = _zefron_video_id(query)
    paths = (
        [(f"/api/songs/{video_id}", {})]
        if video_id
        else [
            ("/api/search", {"q": query, "filter": "songs"}),
            ("/api/yt_search", {"q": query}),
        ]
    )
    session = requests.Session()
    try:
        for path, params in paths:
            try:
                response = session.get(
                    f"{ZEFRON_META_URL}{path}",
                    params=params,
                    headers={"User-Agent": "Mozilla/5.0 (NEXO Music)"},
                    timeout=(5, 18),
                )
                if response.status_code != 200:
                    continue
                payload = response.json()
            except (requests.RequestException, ValueError) as exc:
                logger.warning("Zefron metadata request failed | route=%s | reason=%s", path, exc)
                continue

            found = []
            seen = set()

            def collect(node):
                if isinstance(node, dict):
                    vid = node.get("videoId") or node.get("id") or node.get("video_id")
                    title = node.get("title") or node.get("name")
                    if isinstance(title, dict):
                        title = title.get("text") or title.get("name")
                    if isinstance(vid, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) and isinstance(title, str) and title.strip() and vid not in seen:
                        artists = node.get("artists") or node.get("artist") or node.get("author") or node.get("channel") or ""
                        if isinstance(artists, list):
                            artists = ", ".join(
                                item.get("name", "") if isinstance(item, dict) else str(item)
                                for item in artists
                            )
                        elif isinstance(artists, dict):
                            artists = artists.get("name", "")
                        thumbs = node.get("thumbnails") or node.get("thumbnail") or ""
                        if isinstance(thumbs, list):
                            thumbs = (thumbs[-1].get("url", "") if thumbs and isinstance(thumbs[-1], dict) else "")
                        elif isinstance(thumbs, dict):
                            thumbs = thumbs.get("url", "")
                        duration = _zefron_duration(
                            node.get("duration_seconds") or node.get("lengthSeconds") or node.get("duration")
                        )
                        seen.add(vid)
                        found.append({
                            "id": vid,
                            "title": title.strip(),
                            "duration": _format_duration(duration),
                            "link": f"https://www.youtube.com/watch?v={vid}",
                            "thumbnails": [{"url": thumbs or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"}],
                            "channel": {"name": str(artists).strip() or "YouTube"},
                            "viewCount": {"short": _short_views(node.get("viewCount") or node.get("view_count"))},
                            "is_live": bool(
                                node.get("is_live")
                                or node.get("isLive")
                                or node.get("isLiveContent")
                                or str(node.get("live_status") or "").lower() in {"is_live", "live"}
                            ),
                        })
                    for value in node.values():
                        if isinstance(value, (dict, list)):
                            collect(value)
                elif isinstance(node, list):
                    for value in node:
                        collect(value)

            collect(payload)
            if video_id:
                # A direct watch URL must never be mapped to a different result.
                # Some metadata providers return recommendations/search rows
                # instead of the requested song; reject those mismatches.
                exact = [item for item in found if item["id"] == video_id]
                if exact:
                    return exact[:1]
                continue
            if found:
                return found[:max(1, int(limit))]
    finally:
        session.close()
    return []


async def search_videos_with_retry(query: str, limit: int = 1) -> list:
    """Return a non-empty list of VideosSearch-style results or raise ValueError."""
    global _VIDEOSSEARCH_BROKEN
    last_exc = None
    loop = asyncio.get_running_loop()

    # A supplied YouTube URL is an exact media request, never a search query.
    # Resolve only its own video ID; accepting the first search/recommendation
    # result can play a completely unrelated track (for example, an English song).
    direct_video_id = _zefron_video_id(query)
    if direct_video_id:
        try:
            zefron_results = await loop.run_in_executor(None, _zefron_lookup_sync, query, limit)
            exact = [item for item in zefron_results if item.get("id") == direct_video_id]
            if exact:
                logger.info(
                    "Zefron direct metadata lookup succeeded | video_id=%s",
                    direct_video_id,
                )
                return exact[:1]
        except Exception as exc:
            logger.warning(
                "Zefron direct metadata lookup failed | video_id=%s | reason=%s",
                direct_video_id, exc,
            )

        # Independent extractors must also return the exact requested ID.
        for provider_name, provider in (
            ("YouTube oEmbed", _youtube_oembed_lookup_sync),
            ("yt-dlp", _ytdlp_lookup_sync),
            ("YouTube Music", _ytmusic_lookup_sync),
        ):
            try:
                rows = await loop.run_in_executor(None, provider, query, 1)
                exact = [item for item in rows if item.get("id") == direct_video_id]
                if exact:
                    logger.info(
                        "Direct YouTube metadata resolved | provider=%s | video_id=%s",
                        provider_name, direct_video_id,
                    )
                    return exact[:1]
            except Exception as exc:
                logger.warning(
                    "Direct YouTube metadata lookup failed | provider=%s | video_id=%s | reason=%s",
                    provider_name, direct_video_id, exc,
                )

        raise ValueError(
            f"Could not resolve metadata for the exact YouTube video ID {direct_video_id}"
        )

    attempts = 0 if _VIDEOSSEARCH_BROKEN else VIDEO_SEARCH_ATTEMPTS
    for attempt in range(1, attempts + 1):
        try:
            data = await VideosSearch(query, limit=limit).next()
            results = (data or {}).get("result") or []
            if results:
                return results
            last_exc = ValueError("empty search result")
        except Exception as e:
            last_exc = e
            if _is_proxies_incompat(e):
                _VIDEOSSEARCH_BROKEN = True
                logger.warning(
                    "VideosSearch client incompatibility detected; skipping retries "
                    "and using independent YouTube metadata fallbacks | reason=%s", e
                )
                break  # deterministic error, retrying is pointless
        logger.warning(
            f"VideosSearch attempt {attempt}/{VIDEO_SEARCH_ATTEMPTS} failed "
            f"for {query!r}: {last_exc}"
        )
        if attempt < attempts:
            await asyncio.sleep(VIDEO_SEARCH_RETRY_DELAY * attempt)

    # Metadata fallback 1: Zefron API routes from the supplied yt.py.
    try:
        results = await loop.run_in_executor(None, _zefron_lookup_sync, query, limit)
        if results:
            logger.info("Zefron metadata fallback succeeded | query=%r", str(query)[:120])
            return results
        last_exc = ValueError("Zefron returned no usable video metadata")
    except Exception as exc:
        last_exc = exc
        logger.warning("Zefron metadata fallback failed | query=%r | reason=%s", str(query)[:120], exc)

    # Metadata fallback 2: yt-dlp with independent YouTube player clients.
    for attempt in range(1, 4):
        try:
            results = await loop.run_in_executor(None, _ytdlp_lookup_sync, query, limit)
            if results:
                logger.info("yt-dlp metadata fallback succeeded | query=%r", query[:120])
                return results
            last_exc = ValueError("yt-dlp returned no usable video metadata")
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "yt-dlp metadata lookup attempt %s/3 failed | query=%r | reason=%s",
                attempt, query[:120], exc,
            )
        if attempt < 3:
            await asyncio.sleep(VIDEO_SEARCH_RETRY_DELAY * attempt)

    # Metadata fallback 2: YouTube Music search is independent of VideosSearch.
    try:
        results = await loop.run_in_executor(None, _ytmusic_lookup_sync, query, limit)
        if results:
            logger.info("YouTube Music metadata fallback succeeded | query=%r", query[:120])
            return results
        last_exc = ValueError("YouTube Music returned no usable video metadata")
    except Exception as exc:
        last_exc = exc
        logger.warning(
            "YouTube Music metadata fallback failed | query=%r | reason=%s",
            query[:120], exc,
        )

    raise ValueError(f"Failed to fetch track details after all metadata providers: {last_exc}")


# Keep the VC start path lightweight: a single short HTTP range probe is
# enough to reject dead URLs. FFmpeg preflight is optional for operators who
# prefer extra validation over faster playback startup.
STREAM_HTTP_PROBE_TIMEOUT = max(2, int_env("YOUTUBE_STREAM_HTTP_PROBE_TIMEOUT", 3))
STREAM_PREFLIGHT_TIMEOUT = max(3, int_env("YOUTUBE_STREAM_PREFLIGHT_TIMEOUT", 8))
STREAM_PREFLIGHT_ENABLED = bool_env("YOUTUBE_STREAM_PREFLIGHT", False)
DOWNLOAD_CACHE_MAX_BYTES = max(0, int_env("DOWNLOAD_CACHE_MAX_MB", 2048)) * 1024 * 1024
DOWNLOAD_CACHE_MIN_FREE_BYTES = max(0, int_env("DOWNLOAD_CACHE_MIN_FREE_MB", 512)) * 1024 * 1024
WORKER_FALLBACK_API_ATTEMPTS = max(1, min(3, int_env("WORKER_FALLBACK_API_ATTEMPTS", 2)))
WORKER_FALLBACK_API_READ_TIMEOUT = max(6, int_env("WORKER_FALLBACK_API_READ_TIMEOUT", 10))
WORKER_FALLBACK_API_RETRY_DELAY_MS = min(
    5000,
    max(0, int_env("WORKER_FALLBACK_API_RETRY_DELAY_MS", 1000)),
)
WORKER_FALLBACK_API_TIMEOUT_COOLDOWN = max(
    15, int_env("WORKER_FALLBACK_API_TIMEOUT_COOLDOWN", 60)
)
_WORKER_FALLBACK_API_COOLDOWNS = {}

def build_yt_dlp_args(args: list[str]) -> list[str]:
    return list(args)


async def check_file_size(link):
    async def get_format_info(link):
        args = build_yt_dlp_args(["yt-dlp"])
        args.extend(["-J", link])
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=build_subprocess_env(),
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            print(f'Error:\n{stderr.decode()}')
            return None
        return json.loads(stdout.decode())

    def parse_size(formats):
        total_size = 0
        for format in formats:
            if 'filesize' in format:
                total_size += format['filesize']
        return total_size

    info = await get_format_info(link)
    if info is None:
        return None
    
    formats = info.get('formats', [])
    if not formats:
        print("No formats found.")
        return None
    
    total_size = parse_size(formats)
    return total_size

async def shell_cmd(cmd):
    if isinstance(cmd, (list, tuple)):
        args = [str(item) for item in cmd]
    else:
        args = shlex.split(str(cmd))
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=build_subprocess_env(),
    )
    out, errorz = await proc.communicate()
    stdout = out.decode("utf-8", errors="replace")
    stderr = errorz.decode("utf-8", errors="replace")
    if stdout and proc.returncode == 0:
        return stdout
    if stderr:
        if "unavailable videos are hidden" in stderr.lower():
            return stdout
        return stderr
    return stdout


async def validate_playable_stream_url(url: str, media_type: str = "audio") -> bool:
    if not url:
        return False

    loop = asyncio.get_running_loop()

    def http_probe():
        session = None
        try:
            session = requests.Session()
            response = session.get(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0",
                    "Range": "bytes=0-0",
                },
                stream=True,
                timeout=STREAM_HTTP_PROBE_TIMEOUT,
            )
            if response.status_code not in {200, 206}:
                return False
            for chunk in response.iter_content(chunk_size=1):
                return bool(chunk)
            return True
        except Exception:
            return False
        finally:
            if session:
                session.close()

    if not await loop.run_in_executor(None, http_probe):
        return False
    if not STREAM_PREFLIGHT_ENABLED:
        return True

    args = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-i",
        url,
        "-map",
        "0:a:0",
        "-t",
        "1",
        "-f",
        "null",
        "-",
    ]
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            env=build_subprocess_env(),
        )
        _, stderr = await asyncio.wait_for(
            proc.communicate(),
            timeout=STREAM_PREFLIGHT_TIMEOUT,
        )
        if proc.returncode == 0:
            return True
        reason = (stderr or b"").decode("utf-8", errors="replace").strip()
        if reason:
            reason = reason.splitlines()[-1][:220]
        logger.warning(
            "YouTube stream preflight failed | media=%s | reason=%s",
            media_type,
            reason or f"ffmpeg exited with {proc.returncode}",
        )
        return False
    except asyncio.TimeoutError:
        if proc and proc.returncode is None:
            proc.kill()
            try:
                await proc.communicate()
            except Exception:
                pass
        logger.warning(
            "YouTube stream preflight timed out | media=%s | timeout=%ss",
            media_type,
            STREAM_PREFLIGHT_TIMEOUT,
        )
        return False
    except FileNotFoundError:
        logger.warning("YouTube stream preflight skipped because ffmpeg is not installed.")
        return True
    except Exception as exc:
        logger.warning(
            "YouTube stream preflight failed | media=%s | reason=%s",
            media_type,
            exc,
        )
        return False


_TITLE_NOISE_RE = re.compile(
    r"\b(official|video|audio|lyrics?|lyrical|full|hd|4k|hq|visualizer|song|songs|"
    r"music|new|latest|feat\.?|ft\.?|prod\.?|by|from|the|"
    r"r[ei]+m+[iey]+x\w*|rmx|re-?mix|dj\w*|lo-?fi|slowed|reverb|sped|speed|up|nightcore|"
    r"8d|cover|mashup|mash-?up|bass|boosted?|version|mix\w*|edit|jhank\w*|dholki|trap|edm|nonstop|tapori|jbl|"
    r"unplugged|acoustic|reprise|extended|original|full|status|shorts?)\b",
    re.IGNORECASE,
)


def _title_tokens(title: str) -> set:
    t = re.sub(r"\[[^\]]*\]|\([^\)]*\)", " ", title or "")
    t = _TITLE_NOISE_RE.sub(" ", t.lower())
    return set(re.findall(r"[a-z0-9\u0900-\u097f]+", t))


def _same_title(a: str, b: str, da: int = 0, db: int = 0) -> bool:
    """Compare song identity without treating every cover as the same upload."""
    if _title_keys is not None:
        try:
            ka, kb = _title_keys(a or ""), _title_keys(b or "")
            if ka and kb and _keys_match(ka, kb):
                try:
                    left, right = int(da or 0), int(db or 0)
                except (TypeError, ValueError):
                    left = right = 0
                if left and right:
                    return abs(left - right) <= max(12, int(min(left, right) * 0.05))
                return True
        except Exception:
            pass
    try:
        left, right = int(da or 0), int(db or 0)
    except (TypeError, ValueError):
        left = right = 0
    if left and right and abs(left - right) > max(12, int(min(left, right) * 0.05)):
        return False
    ta, tb = _title_tokens(a), _title_tokens(b)
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    shared = ta & tb
    try:
        if left and right and shared:
            if len(shared) / min(len(ta), len(tb)) >= 0.6:
                return True
    except (TypeError, ValueError):
        pass
    small, big = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if len(small) >= 2 and small <= big:
        return True
    return len(ta & tb) / len(ta | tb) >= 0.7

# ---------------------------------------------------------------------------
# NEW SONGS FIRST: autoplay mein naye (recent upload) gaane pehle, har baar alag
# ---------------------------------------------------------------------------
AUTOPLAY_NEW_DAYS = max(1, int_env("AUTOPLAY_NEW_DAYS", 180))     # itne din tak ka upload = "new"
AUTOPLAY_ARTIST_QUERIES = max(6, int_env("AUTOPLAY_ARTIST_QUERIES", 24))   # artist-lock: itni queries tak dhundho
AUTOPLAY_ARTIST_STRICT = bool_env("AUTOPLAY_ARTIST_STRICT", True)          # True = artist ke gaane khatam to STOP, dusra artist nahi
AUTOPLAY_POOL = max(3, int_env("AUTOPLAY_POOL", 12))              # itne candidates mein se sabse naya chuno
AUTOPLAY_POOL_HARD = max(AUTOPLAY_POOL, int_env("AUTOPLAY_POOL_HARD", 40))  # naya na mile to itna tak dhundho

_AGE_RE = re.compile(r"(\d+)\s*(second|minute|hour|day|week|month|year)s?", re.IGNORECASE)
_AGE_UNIT_DAYS = {"second": 0, "minute": 0, "hour": 0, "day": 1, "week": 7, "month": 30, "year": 365}


def _age_days(published) -> Union[int, None]:
    """"3 weeks ago" / "Streamed 2 months ago" -> din. Pata na chale to None."""
    m = _AGE_RE.search(str(published or ""))
    if not m:
        return None
    return int(m.group(1)) * _AGE_UNIT_DAYS[m.group(2).lower()]


def _age_bucket(age: Union[int, None]) -> int:
    """0 = bilkul naya, 1 = is saal ka, 2 = upload ka time pata nahi, 3 = purana."""
    if age is None:
        return 2
    if age <= AUTOPLAY_NEW_DAYS:
        return 0
    return 1 if age <= 365 else 3


def _pick_newest(items: list, avoid_channel: Union[str, None] = None):
    """Sabse naya gaana. Barabar hon to wo jo pichhle gaane ke channel se alag ho, phir relevance order.
    Return item (internal '_' keys hata ke) ya None."""
    if not items:
        return None
    best = min(
        enumerate(items),
        key=lambda p: (
            p[1].get("_tier", (0, 0)),            # pakki language / mood match wale pehle
            _age_bucket(p[1].get("_age")),
            1 if (avoid_channel and p[1].get("_ch") == avoid_channel) else 0,
            p[0],
        ),
    )[1]
    return {k: v for k, v in best.items() if not k.startswith("_")}


class YouTubeAPI:
    @staticmethod
    def same_title(a: str, b: str, da: int = 0, db: int = 0) -> bool:
        """Sirf autoplay ke title check ke liye (call.py use karta hai)."""
        return _same_title(a, b, da, db)

    def __init__(self):
        self.base = "https://www.youtube.com/watch?v="
        self.regex = r"(?:youtube\.com|youtu\.be)"
        self.status = "https://www.youtube.com/oembed?url="
        self.listbase = "https://youtube.com/playlist?list="
        self.reg = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
        self.dl_stats = {
            "total_requests": 0,
            "okflix_downloads": 0,
            "cookie_downloads": 0,
            "existing_files": 0
        }
        self._background_cache_tasks = {}
        self._autoplay_channels = {}   # autoplay se chune gaane ka vidid -> channel (agla alag channel se)
        self._learned_seeds = set()    # jin seed gaano se channel-language seekh chuke

    def _has_disallowed_url_chars(self, link: str) -> bool:
        return any(char in link for char in [";", "&", "|", "$", "\n", "\r", "`"])

    def _clean_autoplay_query(self, title: str) -> str:
        if not title:
            return ""
        title = re.sub(r"\[[^\]]*\]|\([^\)]*\)", " ", title)
        title = re.sub(
            r"\b(official|video|audio|lyrics?|lyrical|fullscreen|4k|hd|hq|remix|status|song|songs|music|feat\.?|ft\.?|prod\.?|visualizer)\b",
            " ",
            title,
            flags=re.IGNORECASE,
        )
        title = re.sub(r"\s+", " ", title).strip()
        return title[:100]

    def _duration_to_seconds(self, duration: str) -> int:
        if not duration or str(duration) == "None":
            return 0
        try:
            return int(time_to_seconds(duration))
        except Exception:
            return 0

    def _format_autoplay_candidate(
        self,
        result: dict,
        current_videoid: str,
        max_duration: Union[int, None] = None,
    ) -> Union[dict, None]:
        videoid = result.get("id")
        duration_min = result.get("duration")
        if not videoid or videoid == current_videoid:
            return None
        duration_sec = self._duration_to_seconds(duration_min)
        if not duration_sec or duration_sec > DURATION_LIMIT:
            return None
        if max_duration and duration_sec > max_duration:
            return None
        title = result.get("title")
        thumbnails = result.get("thumbnails") or []
        thumbnail = (
            thumbnails[0].get("url")
            if thumbnails and isinstance(thumbnails[0], dict)
            else None
        )
        thumbnail = (thumbnail or f"https://i.ytimg.com/vi/{videoid}/hqdefault.jpg").split("?")[0]
        if not title:
            return None
        return {
            "title": title,
            "duration_min": duration_min,
            "duration_sec": duration_sec,
            "thumb": thumbnail,
            "vidid": videoid,
            "link": result.get("link") or f"{self.base}{videoid}",
        }


    async def exists(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if not is_safe_media_url(link):
            return False
        if re.search(self.regex, link):
            return True
        else:
            return False

    async def url(self, message_1: Message) -> Union[str, None]:
        messages = [message_1]
        if message_1.reply_to_message:
            messages.append(message_1.reply_to_message)
        text = ""
        offset = None
        length = None
        for message in messages:
            if offset:
                break
            if message.entities:
                for entity in message.entities:
                    if entity.type == MessageEntityType.URL:
                        text = message.text or message.caption
                        offset, length = entity.offset, entity.length
                        break
            elif message.caption_entities:
                for entity in message.caption_entities:
                    if entity.type == MessageEntityType.TEXT_LINK:
                        return entity.url
        if offset in (None,):
            return None
        return text[offset : offset + length]

    async def details(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        if "?si=" in link:
            link = link.split("?si=")[0]
        elif "&si=" in link:
            link = link.split("&si=")[0]


        results = await search_videos_with_retry(link, limit=1)
        if not results or not isinstance(results[0], dict):
            raise ValueError("YouTube metadata provider returned no usable track")
        result = results[0]
        title = result.get("title")
        duration_min = result.get("duration")
        vidid = result.get("id")
        thumbnails = result.get("thumbnails") or []
        thumbnail = (
            thumbnails[0].get("url")
            if thumbnails and isinstance(thumbnails[0], dict)
            else None
        )
        if not title or not vidid:
            raise ValueError("YouTube metadata is missing the track title or video ID")
        thumbnail = (thumbnail or f"https://i.ytimg.com/vi/{vidid}/hqdefault.jpg").split("?")[0]
        duration_sec = _zefron_duration(duration_min)
        return title, duration_min or "0:00", duration_sec, thumbnail, vidid

    async def title(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        if "?si=" in link:
            link = link.split("?si=")[0]
        elif "&si=" in link:
            link = link.split("&si=")[0]
            
        result = (await search_videos_with_retry(link, limit=1))[0]
        return result["title"]

    async def duration(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        if "?si=" in link:
            link = link.split("?si=")[0]
        elif "&si=" in link:
            link = link.split("&si=")[0]

        result = (await search_videos_with_retry(link, limit=1))[0]
        return result["duration"]

    async def thumbnail(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        if "?si=" in link:
            link = link.split("?si=")[0]
        elif "&si=" in link:
            link = link.split("&si=")[0]

        result = (await search_videos_with_retry(link, limit=1))[0]
        return result["thumbnails"][0]["url"].split("?")[0]

    async def video(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        if "?si=" in link:
            link = link.split("?si=")[0]
        elif "&si=" in link:
            link = link.split("&si=")[0]

        args = build_yt_dlp_args(["yt-dlp"])
        args.extend(
            [
                "-g",
                "-f",
                "best[height<=?720][width<=?1280]",
                f"{link}",
            ]
        )
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=build_subprocess_env(),
        )
        stdout, stderr = await proc.communicate()
        if stdout:
            return 1, stdout.decode().split("\n")[0]
        else:
            return 0, stderr.decode()

    async def playlist(self, link, limit, user_id, videoid: Union[bool, str] = None):
        if videoid:
            link = self.listbase + link
        if "&" in link:
            link = link.split("&")[0]
        if "?si=" in link:
            link = link.split("?si=")[0]
        elif "&si=" in link:
            link = link.split("&si=")[0]
        if self._has_disallowed_url_chars(link):
            return []
        args = build_yt_dlp_args(
            [
                "yt-dlp",
                "-i",
                "--get-id",
                "--flat-playlist",
                "--playlist-end",
                str(limit),
                "--skip-download",
                link,
            ]
        )
        playlist = await shell_cmd(args)
        try:
            result = playlist.split("\n")
            for key in result:
                if key == "":
                    result.remove(key)
        except:
            result = []
        return result

    async def track(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        if "?si=" in link:
            link = link.split("?si=")[0]
        elif "&si=" in link:
            link = link.split("&si=")[0]

        results = await search_videos_with_retry(link, limit=1)
        if not results or not isinstance(results[0], dict):
            raise ValueError("YouTube metadata provider returned no usable track")
        result = results[0]
        title = result.get("title")
        duration_min = result.get("duration") or "0:00"
        vidid = result.get("id")
        yturl = result.get("link") or (f"https://www.youtube.com/watch?v={vidid}" if vidid else None)
        thumbnails = result.get("thumbnails") or []
        thumbnail = (
            thumbnails[0].get("url")
            if thumbnails and isinstance(thumbnails[0], dict)
            else None
        )
        if not title or not vidid or not yturl:
            raise ValueError("YouTube metadata is missing the track title, video ID or URL")
        thumbnail = (thumbnail or f"https://i.ytimg.com/vi/{vidid}/hqdefault.jpg").split("?")[0]
        track_details = {
            "title": title,
            "link": yturl,
            "vidid": vidid,
            "duration_min": duration_min,
            "thumb": thumbnail,
            "is_live": bool(
                result.get("is_live")
                or result.get("isLive")
                or result.get("isLiveContent")
                or str(result.get("live_status") or "").lower() in {"is_live", "live"}
            ),
        }
        return track_details, vidid

    async def autoplay(
        self,
        videoid: str,
        title: str = "",
        max_duration: Union[int, None] = None,
        is_played=None,
        ctx: Union[dict, None] = None,
        lang: Union[str, None] = None,
        mood: Union[str, None] = None,
        channel: Union[str, None] = None,
        extra_text: Union[str, None] = None,
    ) -> Union[dict, None]:
        """Jo gaana abhi baja uske jaisa DOOSRA gaana chuno (same gaana nahi).

        is_played: async (videoid, title, duration_sec) -> bool
                   True ho to wo gaana pehle baj chuka hai, skip hoga.
        ctx      : autoplay_context_db.get_context(chat_id) -- isme seed ki "lang" aur "mood" hoti hain.
                   Dene par seed ki language (Bhojpuri/Hindi/...) aur mood ka gaana hi aata hai.
        lang/mood: ctx ke bina seedha de sakte ho. Kuch na do to title (+ channel) se khud pehchanta hai.
        """
        seed = {"v": str(videoid or ""), "t": title or "", "d": 0}

        def is_seed_song(cid, ctitle, cdur) -> bool:
            # Safety: DB fail ho tab bhi jo gaana abhi baja wo dobara na aaye
            if cid and cid == videoid:
                return True
            if not title:
                return False
            return _same_song(seed, {"v": str(cid or ""), "t": ctitle or "", "d": cdur})

        async def search_page(text: str, limit: int = 20) -> list:
            # Use the shared provider chain so Auto Play also gets Zefron,
            # yt-dlp and YouTube Music fallbacks when VideosSearch is unhealthy.
            try:
                return await search_videos_with_retry(text, limit=min(limit, 20))
            except Exception as err:
                logger.warning("Autoplay metadata search failed for %s: %s", text, err)
                return []

        async def search_ytmusic(text: str, limit: int = 20) -> list:
            """Auto Mood ke liye YouTube Music catalog se metadata-only candidates."""
            try:
                loop = asyncio.get_running_loop()
                return await loop.run_in_executor(
                    None, _ytmusic_lookup_sync, text, min(limit, 20)
                )
            except Exception as err:
                logger.warning("Auto Mood YouTube Music search failed | query=%r | %s", text, err)
                return []

        first_cache: dict = {}

        async def get_first() -> list:
            if "r" not in first_cache:
                q = self._clean_autoplay_query(title)
                first_cache["r"] = await search_page(q) if q else []
            return first_cache["r"]

        def seed_channel_from(first: list):
            for r in first:
                if r.get("id") == videoid and isinstance(r.get("channel"), dict):
                    return r["channel"].get("name")
            for r in first[:3]:
                if isinstance(r.get("channel"), dict) and r["channel"].get("name"):
                    return r["channel"]["name"]
            return None

        # --- seed ka profile: language + mood (isi ke hisaab se aage ke gaane) ---
        c = ctx or {}
        seed_lang = normalize_lang(lang) if lang else (c.get("lang") or None)
        seed_mood = mood or c.get("mood") or None
        mood_only = bool(c.get("mood_only"))
        seed_artist = "" if mood_only else (c.get("artist") or "").strip()
        if not mood_only and not seed_artist and _resolve_artist is not None:
            try:   # seed ke title / channel se artist (ctx save nahi hua ho tab bhi)
                seed_artist = _resolve_artist(title, channel or seed_channel_from(await get_first())) or ""
            except Exception as err:
                logger.warning("Autoplay artist resolve failed: %s", err)
        if _LANG_LOCK:
            await warm_channel_langs()
            ch0 = channel
            lang_given = bool(seed_lang)
            if not seed_lang:
                if not ch0:
                    ch0 = seed_channel_from(await get_first())
                seed_lang = detect_language(title, ch0, extra_text)
                if not seed_lang and llm_enabled():
                    # nishaan nahi mile -> Claude se pucho (Bhojpuri / Hindi / English ...)
                    info = await classify_song(title, ch0, extra_text)
                    seed_lang = normalize_lang((info or {}).get("language"))
                    if info and not seed_mood:
                        seed_mood = info.get("mood")
                if not seed_lang and seed_artist:
                    seed_lang = detect_language(title, f"{ch0 or ''} {seed_artist}", extra_text)
                # Auto Mood must never silently turn an unknown-language seed into Hindi.
                # Ordinary autoplay keeps the legacy Hindi default for compatibility.
                if not seed_lang and not c.get("automood_active"):
                    seed_lang = "hindi"
            # pakki non-Hindi seed -> uska channel yaad (agli baar us channel ke gaane pehchane jaayenge)
            if seed_lang and seed_lang != "hindi" and str(videoid) not in self._learned_seeds:
                if ch0 is None:
                    ch0 = channel or seed_channel_from(await get_first())
                self._learned_seeds.add(str(videoid))      # ek gaane se ek hi baar seekho
                if len(self._learned_seeds) > 2000:
                    self._learned_seeds.clear()
                try:
                    await learn_channel_language(ch0, seed_lang)
                except Exception:
                    pass
            if not seed_mood:
                seed_mood = dominant_mood(title) or dominant_mood(title, soft=True)
        logger.info("Autoplay seed profile | %r | lang=%s | mood=%s", title, seed_lang, seed_mood)

        def lq(text: str) -> str:
            """Query mein language ka naam (Bhojpuri songs -> Bhojpuri hi results)."""
            if seed_lang and seed_lang not in text.lower():
                return f"{seed_lang} {text}"
            return text

        async def candidate_stream():
            # Auto Mood uses YouTube Music. With an artist lock, only the
            # exact artist's verified discography is eligible; broad mood/language
            # searches must never introduce tracks by unrelated singers.
            if c.get("automood_active"):
                if seed_artist:
                    try:
                        catalogue = await _get_ytmusic_artist_catalog(seed_artist)
                    except Exception as err:
                        logger.warning(
                            "YouTube Music artist catalogue lookup failed | artist=%s | %s",
                            seed_artist, err,
                        )
                        catalogue = []
                    for item in catalogue:
                        yield item
                    if not catalogue:
                        logger.info(
                            "Auto Mood artist-lock: no verified YouTube Music tracks | artist=%s",
                            seed_artist,
                        )
                    return

                if not seed_lang:
                    logger.warning(
                        "Auto Mood paused: seed language could not be verified | video_id=%s | title=%s",
                        videoid, title,
                    )
                    return
                lang_query = seed_lang.strip()
                mood_query = (seed_mood or "").strip()
                ytmusic_queries = []
                if lang_query and mood_query:
                    ytmusic_queries.extend([
                        f"{lang_query} {mood_query} songs",
                        f"{mood_query} {lang_query} music",
                    ])
                elif lang_query:
                    ytmusic_queries.extend([
                        f"{lang_query} official songs",
                        f"{lang_query} popular songs",
                    ])
                elif mood_query:
                    ytmusic_queries.append(f"{mood_query} songs")
                for text in dict.fromkeys(q.strip() for q in ytmusic_queries if q.strip()):
                    for result in await search_ytmusic(text):
                        yield result
                return

            # 0) ARTIST-LOCK: pehle poori public YouTube Music discography,
            # phir artist-specific YouTube searches. Search metadata ki kami se
            # valid catalogue tracks miss nahi hone chahiye.
            if seed_artist:
                try:
                    catalogue = await _get_ytmusic_artist_catalog(seed_artist)
                except Exception as err:
                    logger.warning("YouTube Music artist catalogue lookup failed | artist=%s | %s", seed_artist, err)
                    catalogue = []
                for item in catalogue:
                    yield item

                art_qs = build_artist_queries(seed_artist, seed_lang or "")
                plain = [q for q in art_qs if not re.search(r"\b(?:19|20)\d\d\b", q)]
                yearly = [q for q in art_qs if q not in plain]
                random.shuffle(plain)
                random.shuffle(yearly)
                for text in (plain + yearly)[:AUTOPLAY_ARTIST_QUERIES]:
                    for r in await search_page(text):
                        yield r
                    if len(pool) >= 3:
                        return
                if pool:
                    return
                if AUTOPLAY_ARTIST_STRICT:
                    logger.info("Autoplay: %r ke fresh gaane khatam -- artist-lock strict, stop", seed_artist)
                    return
                artist_phase["on"] = False
                logger.info("Autoplay: %r ke fresh gaane nahi mile, normal fallback", seed_artist)

            if seed_artist and AUTOPLAY_ARTIST_STRICT:
                return                                      # artist-lock: related / similar songs nahi
            # 1) YouTube ke related gaane (agar library support kare)
            if videoid and Recommendations is not None:
                try:
                    recs = await Recommendations.get(videoid, timeout=5) or []
                except Exception as err:
                    logger.warning("Autoplay recommendations failed for %s: %s", videoid, err)
                    recs = []
                for r in recs:
                    yield r

            # 2) Related nahi mila: gaane ke naam se search karne par wahi gaana
            #    (alag upload) pehle aata hai. Isliye "similar" / channel ke
            #    gaane bhi dhoondo, taaki doosre gaane mile.
            query = self._clean_autoplay_query(title)
            if not query:
                return
            first = await get_first()
            channel_name = seed_channel_from(first)

            for r in first:
                yield r
            year = time.gmtime().tm_year
            extra = [
                lq(f"{query} similar songs"),
                lq(f"songs like {query}"),
            ]
            if seed_mood:
                extra.append(lq(f"{seed_mood} songs"))
                extra.append(lq(f"new {seed_mood} songs {year}"))
            extra += [
                lq(f"new songs like {query}"),
                lq(f"latest songs {year}"),
            ]
            if channel_name:
                extra.append(f"{channel_name} new songs")
            for text in extra:
                for r in await search_page(text):
                    yield r

        # Pool banao (naye wale milne tak), phir sabse NAYA aur pehle se ALAG gaana chuno
        seed_channel = self._autoplay_channels.get(str(videoid or ""))
        pool: list = []
        artist_phase = {"on": bool(seed_artist)}
        unknown_pool: list = []
        picked_titles: list = []
        details_budget = 5            # candidate ki details alag se lani pade to itni hi baar
        seen = set()
        stream = candidate_stream()
        try:
            async for candidate in stream:
                candidate_id = candidate.get("id")
                if not candidate_id or candidate_id in seen:
                    continue
                seen.add(candidate_id)

                channel = candidate.get("channel")
                ch_name = channel.get("name") if isinstance(channel, dict) else None
                age = _age_days(candidate.get("publishedTime"))
                if is_remix(candidate.get("title") or "", ch_name or ""):
                    continue                                # remix / DJ / lofi / slowed -- kabhi nahi
                credited_artists = candidate.get("artists") or []
                credited_text = " ".join(
                    str(item.get("name") or "") if isinstance(item, dict) else str(item or "")
                    for item in credited_artists
                )
                art_hit = bool(seed_artist) and (
                    _artist_hit(seed_artist, candidate.get("title") or "", ch_name or "")
                    or (bool(credited_text) and _artist_hit(seed_artist, candidate.get("title") or "", credited_text))
                )
                if artist_phase["on"] and not art_hit:
                    continue

                formatted = self._format_autoplay_candidate(candidate, videoid, max_duration)
                if not formatted:
                    if candidate_id == videoid or details_budget <= 0:
                        continue
                    details_budget -= 1
                    try:
                        (
                            resolved_title,
                            duration_min,
                            duration_sec,
                            thumbnail,
                            resolved_videoid,
                        ) = await self.details(candidate_id, videoid=True)
                    except Exception:
                        continue
                    if (
                        not resolved_videoid
                        or resolved_videoid == videoid
                        or not duration_sec
                        or duration_sec > DURATION_LIMIT
                        or (max_duration and duration_sec > max_duration)
                    ):
                        continue
                    formatted = {
                        "title": resolved_title,
                        "duration_min": duration_min,
                        "duration_sec": duration_sec,
                        "thumb": thumbnail,
                        "vidid": resolved_videoid,
                        "link": f"{self.base}{resolved_videoid}",
                    }

                if is_seed_song(formatted["vidid"], formatted["title"], formatted["duration_sec"]):
                    logger.info("Autoplay skip (same song): %s", formatted["title"])
                    continue
                if is_played and await is_played(
                    formatted["vidid"], formatted["title"], formatted["duration_sec"]
                ):
                    logger.info("Autoplay skip (already played): %s", formatted["title"])
                    continue
                # LANGUAGE LOCK: Bhojpuri seed par sirf Bhojpuri (Hindi/Marathi/English... kabhi nahi)
                lm = language_match(seed_lang, formatted["title"], ch_name) if seed_lang else 1
                if art_hit and lm < 0 and seed_lang != "bhojpuri":
                    lm = 0       # Bhojpuri language lock ko artist match bhi bypass nahi karega
                if lm < 0 or (
                    c.get("automood_active") and seed_lang and lm != 1
                ):
                    logger.info(
                        "Autoplay skip (language %s mismatch/unconfirmed): %s",
                        seed_lang,
                        formatted["title"],
                    )
                    continue
                # Auto Mood is a hard lock in both mood-only and combined
                # Auto Play + Auto Mood modes. Artist attribution must not
                # bypass the selected mood.
                if seed_mood and seed_mood != "normal":
                    # Search query already targets the selected mood. Do not
                    # require the mood word to appear in every song title:
                    # most Hindi/Bhojpuri songs are not tagged that way.
                    # Reject only a candidate explicitly classified as a
                    # different emotional mood; exact mood hits rank higher.
                    mood_matches = mood_ok(
                        seed_mood, formatted["title"], ch_name
                    )
                    if not mood_matches:
                        logger.info(
                            "Autoplay skip (mood %s mismatch/unverified): %s",
                            seed_mood,
                            formatted["title"],
                        )
                        continue
                # pool ke andar bhi ek gaana ek hi baar (alag upload / lyrics version nahi)
                if any(
                    _same_title(formatted["title"], t, formatted["duration_sec"], d)
                    for t, d in picked_titles
                ):
                    continue
                picked_titles.append((formatted["title"], formatted["duration_sec"]))

                formatted["_age"] = age
                formatted["_ch"] = ch_name
                formatted["_tier"] = (
                    0 if (seed_lang and lm == 1) else 1,
                    0 if (seed_mood and seed_mood != "normal" and mood_hit(seed_mood, formatted["title"], ch_name)) else 1,
                )
                # Language pakki nahi pehchani gayi (Hindi/English Roman title ho sakta hai):
                # non-Hindi seed par bina verify ke nahi -> alag rakho, Claude se verify hoga
                if seed_lang and lm == 0 and _STRICT_LANG and seed_lang != "hindi":
                    unknown_pool.append(formatted)
                    continue
                pool.append(formatted)

                has_new = any(_age_bucket(i.get("_age")) == 0 for i in pool)
                if (len(pool) >= AUTOPLAY_POOL and has_new) or len(pool) >= AUTOPLAY_POOL_HARD:
                    break
        finally:
            try:
                await stream.aclose()
            except Exception:
                pass

        # anjaan-language candidates: Claude verify kare ki sach mein seed ki language ke hain
        if unknown_pool and len(pool) < AUTOPLAY_POOL:
            okset = await verify_language(
                seed_lang,
                [{"title": u["title"], "channel": {"name": u.get("_ch")}} for u in unknown_pool[:15]],
            )
            for i in sorted(okset or []):
                u = unknown_pool[i]
                u["_tier"] = (0, u["_tier"][1])
                pool.append(u)
                try:
                    await learn_channel_language(u.get("_ch"), seed_lang)
                except Exception:
                    pass
            if not okset:
                logger.info(
                    "Autoplay: %d anjaan-language gaane reject (%s lock; verify nahi hua)",
                    len(unknown_pool), seed_lang,
                )

        best_ch = None
        if pool:
            # _ch alag rakho (pick ke baad channel yaad rakhna hai)
            chosen = _pick_newest(pool, seed_channel)
            best_ch = next((i.get("_ch") for i in pool if i["vidid"] == chosen["vidid"]), None)
            if best_ch:
                if len(self._autoplay_channels) > 500:
                    self._autoplay_channels.clear()
                self._autoplay_channels[chosen["vidid"]] = best_ch
            logger.info(
                "Autoplay pick (new-first, lang=%s, mood=%s): %s | pool=%d | age_days=%s",
                seed_lang, seed_mood, chosen["title"], len(pool),
                next((i.get("_age") for i in pool if i["vidid"] == chosen["vidid"]), None),
            )
            return chosen
        return None

    async def autoplay_context(
        self,
        ctx: dict,
        current_videoid: str,
        max_duration: Union[int, None] = None,
        is_played=None,
    ) -> tuple:
        """User ke search (artist / topic) ke andar hi next gaana chuno.

        ctx       : autoplay_context_db.get_context() ka dict
        is_played : async (videoid, title, duration_sec) -> bool
        Return    : (recommendation | None, kind)
                    kind 'song' = ye artist nahi, normal autoplay chalao.
        """
        kind = ctx.get("kind") or "song"
        core = ctx.get("core") or ""
        aliases = ctx.get("aliases") or []
        base_search = ctx.get("search") or ctx.get("query") or ""
        if kind == "song" or not base_search:
            return None, "song"

        async def fetch(text: str) -> list:
            # Keep context-based autoplay on the same resilient metadata chain.
            try:
                return await search_videos_with_retry(text, limit=20)
            except Exception as err:
                logger.warning("Autoplay context metadata search failed for %s: %s", text, err)
                return []

        first = await fetch(base_search)

        # Unknown naam: artist hai ya single gaane ka naam? (pehli baar verify)
        if kind == "pending":
            durs = [self._duration_to_seconds(r.get("duration")) for r in first]
            if looks_like_artist(core, first, durs):
                kind = "artist"
                try:
                    await learn_artist(core)  # agli baar seedha pehchan lega
                except Exception as err:
                    logger.warning("learn_artist failed for %s: %s", core, err)
            else:
                return None, "song"

        # Artist mode: YouTube Music ke artist albums se playlist tracks pehle lo.
        # Har autoplay cycle mein sirf ek eligible track return hota hai.
        if (
            kind == "artist"
            and core
            and not (
                ctx.get("lang") in _STRICT_LANGS
                and ctx.get("lang") != "bhojpuri"
            )
        ):
            try:
                catalog = await _get_ytmusic_artist_catalog(core)
                if catalog:
                    first = catalog + first
                    logger.info(
                        "YouTube Music artist catalogue loaded | artist=%s | tracks=%s",
                        core, len(catalog)
                    )
            except Exception as err:
                logger.warning("YouTube Music artist catalogue lookup failed | %s", err)

        # Language lock (topic mode: "bhojpuri songs") + mood ("sad songs" / artist ke saath likha mood)
        ctx_lang = ctx.get("lang") if _LANG_LOCK else None
        ctx_mood = ctx.get("mood") if _LANG_LOCK else None
        # Bhojpuri artist autoplay stays locked to the requested singer.
        # Keep the existing rotation behavior for other strict regional languages.
        language_rotation = bool(
            kind == "artist" and ctx_lang in _STRICT_LANGS and ctx_lang != "bhojpuri"
        )
        recent_singers = set()
        active_regional_artist = (core or "").lower().strip()
        rotate_to_another_artist = False
        if language_rotation:
            try:
                chat_id = int(ctx.get("chat_id"))
                # Save the manually requested seed so the first autoplay round
                # can give that singer one additional track before rotating.
                await _add_recent(chat_id, current_videoid, ctx.get("title") or "", active_regional_artist)
                recent_history = await _recent_artists(chat_id, 10)
                recent_singers = set(recent_history)
                if recent_history:
                    active_regional_artist = recent_history[-1]
                consecutive = 0
                for played_artist in reversed(recent_history):
                    if played_artist != active_regional_artist:
                        break
                    consecutive += 1
                # Two tracks per singer (seed + one autoplay track), then rotate.
                rotate_to_another_artist = consecutive >= 2
            except Exception:
                recent_history = []
                recent_singers = {active_regional_artist} if active_regional_artist else set()
                rotate_to_another_artist = True

        # NAYE gaane pehle: "new / latest" queries sabse pehle, har query mein sabse naya upload
        if language_rotation:
            if rotate_to_another_artist:
                regional_artists = [
                    a for a in (_ARTIST_LANG.get(ctx_lang) or [])
                    if a and a.lower() not in recent_singers
                ]
                random.shuffle(regional_artists)
                artist_queries = [
                    f"{artist} {ctx_lang} songs"
                    for artist in regional_artists
                ]
                blocked_singer = active_regional_artist
                preferred_singers = set(recent_singers)
            else:
                # Current singer gets one extra track before switching to another.
                artist_queries = [f"{active_regional_artist} {ctx_lang} songs"]
                blocked_singer = ""
                preferred_singers = set(recent_singers) - {active_regional_artist}
            queries = artist_queries + [
                f"{ctx_lang} trending songs",
                f"top {ctx_lang} singers songs",
                f"{ctx_lang} superhit songs",
                f"{ctx_lang} popular songs",
                f"{ctx_lang} old hit songs",
                f"{ctx_lang} evergreen songs",
                f"{ctx_lang} new songs",
                f"{ctx_lang} jukebox",
            ]
        elif kind == "artist":
            queries = [
                # YouTube Music album tracks are in 'first' and are evaluated before search fallbacks.
                base_search,
                f"{core} trending songs",
                f"{core} popular songs",
                f"{core} most viewed songs",
                f"{core} superhit old songs",
                f"{core} old hit songs",
                f"{core} evergreen songs",
                f"{core} all time hits",
                f"{core} new songs",
                f"{core} latest song",
                base_search,
                f"{core} superhit songs",
                f"{core} hit songs",
                f"{core} jukebox",
            ]
        else:
            queries = [f"{base_search} new", base_search, f"{base_search} best", f"{base_search} hits"]

        seen = set()
        for text in queries:
            results = first if text == base_search else await fetch(text)
            valid: list = []
            unk: list = []
            for r in results:
                vid = r.get("id")
                if not vid or vid in seen:
                    continue
                seen.add(vid)

                channel = r.get("channel")
                ch_name = channel.get("name") if isinstance(channel, dict) else None
                title = r.get("title")
                # Artist autoplay ko seed ke mood se match rakho: normal/love/party
                # track ke baad sad catalogue results tab tak nahi aane chahiye
                # jab tak user ne khud sad track se autoplay context start na kiya ho.
                if detect_mood(title or "") == "sad" and ctx_mood != "sad":
                    continue
                if is_remix(title or "", ch_name or ""):
                    continue  # remix / DJ / lofi nahi

                if kind == "artist" and not language_rotation:
                    if not matches_core(core, title, ch_name, aliases):
                        continue  # artist-only mode: doosre artist ka gaana, skip
                elif kind != "artist" and not matches_topic(ctx, title, ch_name):
                    continue  # topic se bahar (ya namesake artist), skip

                lm = language_match(ctx_lang, title, ch_name) if ctx_lang else 1
                if lm < 0:
                    continue  # doosri language ka gaana
                needs_verify = bool(ctx_lang and lm == 0 and _STRICT_LANG and ctx_lang != "hindi")
                if ctx_mood and not mood_ok(ctx_mood, title, ch_name):
                    continue  # doosre mood ka gaana

                formatted = self._format_autoplay_candidate(r, current_videoid, max_duration)
                if not formatted:
                    continue
                if is_played and await is_played(
                    formatted["vidid"], formatted["title"], formatted["duration_sec"]
                ):
                    logger.info("Autoplay skip (already played): %s", formatted["title"])
                    continue
                if any(
                    _same_title(formatted["title"], v["title"], formatted["duration_sec"], v["duration_sec"])
                    for v in valid
                ):
                    continue
                formatted["_age"] = _age_days(r.get("publishedTime"))
                formatted["_ch"] = ch_name
                if language_rotation:
                    singer = _resolve_artist(title or "", ch_name or "", text) or ""
                    singer = singer.lower().strip()
                    # Explicitly reject the seed singer in regional rotation.
                    # This also covers candidates where recent-history extraction
                    # missed the current artist.
                    if blocked_singer and singer and singer == blocked_singer:
                        continue
                    if blocked_singer and _artist_hit(blocked_singer, title or "", ch_name or ""):
                        continue
                    formatted["_artist"] = singer
                formatted["_tier"] = (
                    0 if (ctx_lang and lm == 1) else 1,
                    0 if (ctx_mood and mood_hit(ctx_mood, title, ch_name)) else 1,
                )
                if needs_verify:
                    unk.append(formatted)
                    continue
                valid.append(formatted)

            if unk and not valid:   # pakki language wala nahi mila -> anjaan wale Claude se verify
                okset = await verify_language(
                    ctx_lang, [{"title": u["title"], "channel": {"name": u.get("_ch")}} for u in unk[:15]]
                )
                for i in sorted(okset or []):
                    unk[i]["_tier"] = (0, unk[i]["_tier"][1])
                    valid.append(unk[i])

            if language_rotation and valid:
                # Prefer singers not heard in the recent rotation. If search results
                # contain no fresh singer, fall back to any valid language-matched song.
                diverse = [v for v in valid if v.get("_artist") and v["_artist"] not in preferred_singers]
                if diverse:
                    valid = diverse
            chosen = _pick_newest(valid, self._autoplay_channels.get(str(current_videoid or "")))
            if chosen:
                ch_pick = next((v.get("_ch") for v in valid if v["vidid"] == chosen["vidid"]), None)
                if ch_pick:
                    if len(self._autoplay_channels) > 500:
                        self._autoplay_channels.clear()
                    self._autoplay_channels[chosen["vidid"]] = ch_pick
                if language_rotation:
                    picked_artist = next(
                        (v.get("_artist") for v in valid if v["vidid"] == chosen["vidid"]),
                        "",
                    )
                    if picked_artist:
                        try:
                            await _add_recent(
                                int(ctx.get("chat_id")),
                                chosen["vidid"],
                                chosen.get("title") or "",
                                picked_artist,
                            )
                            recent_singers.add(picked_artist)
                        except Exception as err:
                            logger.warning(
                                "Regional artist rotation history save failed: %s", err
                            )
                logger.info("Autoplay pick (%s, new-first): %s", kind, chosen["title"])
                return chosen, kind
        return None, kind

    async def formats(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        if "?si=" in link:
            link = link.split("?si=")[0]
        elif "&si=" in link:
            link = link.split("&si=")[0]
        ytdl_opts = {"quiet": True}
        ydl = yt_dlp.YoutubeDL(ytdl_opts)
        with ydl:
            formats_available = []
            r = ydl.extract_info(link, download=False)
            for format in r["formats"]:
                try:
                    str(format["format"])
                except:
                    continue
                if not "dash" in str(format["format"]).lower():
                    try:
                        format["format"]
                        format["filesize"]
                        format["format_id"]
                        format["ext"]
                        format["format_note"]
                    except:
                        continue
                    formats_available.append(
                        {
                            "format": format["format"],
                            "filesize": format["filesize"],
                            "format_id": format["format_id"],
                            "ext": format["ext"],
                            "format_note": format["format_note"],
                            "yturl": link,
                        }
                    )
        return formats_available, link

    async def slider(self, link: str, query_type: int, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        if "?si=" in link:
            link = link.split("?si=")[0]
        elif "&si=" in link:
            link = link.split("&si=")[0]

        try:
            results = []
            search_results = await search_videos_with_retry(link, limit=10)

            # Filter videos longer than 1 hour
            for result in search_results:
                duration_str = result.get("duration", "0:00")
                try:
                    parts = duration_str.split(":")
                    duration_secs = 0
                    if len(parts) == 3:
                        duration_secs = int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
                    elif len(parts) == 2:
                        duration_secs = int(parts[0]) * 60 + int(parts[1])

                    if duration_secs <= 3600:
                        results.append(result)
                except (ValueError, IndexError):
                    continue

            if not results or query_type >= len(results):
                raise ValueError("No suitable videos found within duration limit")

            selected = results[query_type]
            return (
                selected["title"],
                selected["duration"],
                selected["thumbnails"][0]["url"].split("?")[0],
                selected["id"]
            )

        except Exception as e:
            LOGGER(__name__).error(f"Error in slider: {str(e)}")
            raise ValueError("Failed to fetch video details")

    async def download(
        self,
        link: str,
        mystic,
        video: Union[bool, str] = None,
        videoid: Union[bool, str] = None,
        songaudio: Union[bool, str] = None,
        songvideo: Union[bool, str] = None,
        format_id: Union[bool, str] = None,
        title: Union[bool, str] = None,
        stream: Union[bool, str] = True,
    ) -> str:
        if videoid:
            vid_id = link
            link = self.base + link
        log_title = re.sub(r"\s+", " ", str(title or "")).strip()
        log_title = log_title[:80] if log_title else "-"
        loop = asyncio.get_running_loop()

        def create_session():
            session = requests.Session()
            # Keep provider stalls bounded. Read timeouts must not be retried:
            # retrying a stalled media body only multiplies the playback delay.
            retries = Retry(
                total=1,
                connect=1,
                read=0,
                status=0,
                backoff_factor=0.2,
                raise_on_status=False,
            )
            adapter = HTTPAdapter(max_retries=retries, pool_connections=8, pool_maxsize=8)
            session.mount("http://", adapter)
            session.mount("https://", adapter)
            return session

        def cached_media_ready(filepath):
            try:
                return (
                    os.path.exists(filepath)
                    and os.path.getsize(filepath) >= MIN_CACHED_MEDIA_BYTES
                )
            except Exception:
                return False

        def partial_path(filepath):
            return f"{filepath}.downloading"

        def enforce_download_cache_budget(extra_bytes=0):
            if not DOWNLOAD_CACHE_MAX_BYTES and not DOWNLOAD_CACHE_MIN_FREE_BYTES:
                return True

            os.makedirs("downloads", exist_ok=True)
            protected = {
                os.path.abspath(str(path))
                for path in autoclean
                if isinstance(path, str) and path
            }
            try:
                from nexo.misc import db

                for queue in (db or {}).values():
                    for item in queue or []:
                        if not isinstance(item, dict):
                            continue
                        queued_file = str(item.get("file") or "")
                        if queued_file:
                            protected.add(os.path.abspath(queued_file))

                        videoid = str(item.get("vidid") or "").strip()
                        if not videoid or videoid in {"telegram", "soundcloud"}:
                            continue
                        if not queued_file.startswith("vid_"):
                            continue

                        streamtype = str(item.get("streamtype") or "audio")
                        ext = "mp4" if streamtype == "video" else "m4a"
                        protected.add(
                            os.path.abspath(os.path.join("downloads", f"{videoid}.{ext}"))
                        )
            except Exception:
                pass
            protected.update(
                os.path.abspath(path)
                for path, task in self._background_cache_tasks.items()
                if task and not task.done()
            )

            files = []
            total_size = 0
            try:
                entries = list(os.scandir("downloads"))
            except OSError:
                return True

            for entry in entries:
                try:
                    if not entry.is_file():
                        continue
                    name = entry.name.lower()
                    if name.endswith(".downloading") or not name.endswith(DOWNLOAD_CACHE_EXTENSIONS):
                        continue
                    stat = entry.stat()
                except OSError:
                    continue
                total_size += stat.st_size
                files.append((stat.st_mtime, stat.st_size, entry.path))

            try:
                free_bytes = shutil.disk_usage("downloads").free
            except OSError:
                free_bytes = DOWNLOAD_CACHE_MIN_FREE_BYTES

            needs_cleanup = (
                DOWNLOAD_CACHE_MAX_BYTES
                and total_size + int(extra_bytes or 0) > DOWNLOAD_CACHE_MAX_BYTES
            ) or (
                DOWNLOAD_CACHE_MIN_FREE_BYTES
                and free_bytes - int(extra_bytes or 0) < DOWNLOAD_CACHE_MIN_FREE_BYTES
            )
            if not needs_cleanup:
                return True

            removed = 0
            removed_bytes = 0
            for _, size, path in sorted(files):
                if os.path.abspath(path) in protected:
                    continue
                try:
                    os.remove(path)
                except OSError:
                    continue
                total_size -= size
                free_bytes += size
                removed += 1
                removed_bytes += size
                if (
                    (not DOWNLOAD_CACHE_MAX_BYTES or total_size <= DOWNLOAD_CACHE_MAX_BYTES)
                    and (
                        not DOWNLOAD_CACHE_MIN_FREE_BYTES
                        or free_bytes >= DOWNLOAD_CACHE_MIN_FREE_BYTES
                    )
                ):
                    break

            if removed:
                logger.info(
                    "YouTube cache budget cleanup removed %s file(s) (%s bytes).",
                    removed,
                    removed_bytes,
                )

            return (
                (not DOWNLOAD_CACHE_MAX_BYTES or total_size <= DOWNLOAD_CACHE_MAX_BYTES)
                and (
                    not DOWNLOAD_CACHE_MIN_FREE_BYTES
                    or free_bytes >= DOWNLOAD_CACHE_MIN_FREE_BYTES
                )
            )

        async def download_with_ytdlp(url, filepath, headers=None, max_retries=3):
            default_headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
                "Referer": "https://www.youtube.com/",
            }
            merged_headers = default_headers.copy()
            if headers:
                merged_headers.update(headers)
            temp_filepath = partial_path(filepath)

            # ZEFRON's /download URL is an API endpoint, not a media webpage.
            # yt-dlp's generic extractor waits on that webpage and can stall for
            # 20s before the requests downloader gets a chance to run.
            if ZEFRON_API_URL and url.startswith(f"{ZEFRON_API_URL}/"):
                logger.debug("Skipping yt-dlp for ZEFRON API media endpoint.")
                return None

            # yt-dlp handles direct media URLs, reuse the running loop to avoid blocking the event loop.
            def run_download():
                ydl_opts = {
                    "quiet": True,
                    "no_warnings": True,
                    "noprogress": True,
                    "outtmpl": temp_filepath,
                    "force_overwrites": True,
                    "nopart": True,
                    "retries": max_retries,
                    "http_headers": merged_headers,
                    "concurrent_fragment_downloads": 8,
                }
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([url])

            try:
                if os.path.exists(temp_filepath):
                    os.remove(temp_filepath)
                await loop.run_in_executor(None, run_download)
                if os.path.exists(temp_filepath):
                    os.replace(temp_filepath, filepath)
                    return filepath
            except Exception as e:
                logger.warning("yt-dlp download failed; trying request fallback: %s", _safe_provider_error(e))
            if os.path.exists(temp_filepath):
                os.remove(temp_filepath)
            return None

        async def download_with_requests_fallback(url, filepath, headers=None):
            session = None
            temp_filepath = partial_path(filepath)
            try:
                session = create_session()

                # Use headers for authentication (including x-api-key)
                response = session.get(
                    url,
                    headers=headers,
                    stream=True,
                    timeout=(5, 45),
                )
                response.raise_for_status()
                content_type = (response.headers.get("content-type") or "").lower()
                if any(marker in content_type for marker in ("application/json", "text/html", "text/plain")):
                    raise ValueError(f"Provider returned non-media content ({content_type or 'unknown'})")

                total_size = int(response.headers.get("content-length", 0))
                downloaded = 0
                chunk_size = 256 * 1024
                if os.path.exists(temp_filepath):
                    os.remove(temp_filepath)
                with open(temp_filepath, 'wb') as file:
                    for chunk in response.iter_content(chunk_size=chunk_size):
                        if chunk:
                            file.write(chunk)
                            downloaded += len(chunk)
                if downloaded < MIN_CACHED_MEDIA_BYTES:
                    raise ValueError(
                        f"Provider returned an undersized media body ({downloaded} bytes)"
                    )
                os.replace(temp_filepath, filepath)
                return filepath

            except Exception as e:
                logger.warning("Requests media download failed: %s", _safe_provider_error(e))
                if os.path.exists(temp_filepath):
                    os.remove(temp_filepath)
                return None
            finally:
                if session:
                    session.close()
        async def download_from_source(url, filepath, headers=None):
            # Normalize downloaded audio into MPEG-4 AAC (.m4a), 192 kbps.
            if filepath.lower().endswith(".m4a"):
                source_path = f"{filepath}.source"
                output_path = f"{filepath}.part.m4a"
                for stale_path in (source_path, output_path):
                    if os.path.exists(stale_path):
                        try:
                            os.remove(stale_path)
                        except OSError:
                            pass
                source = await download_with_ytdlp(url, source_path, headers)
                if not source:
                    source = await download_with_requests_fallback(url, source_path, headers)
                if not source:
                    return None

                def convert_to_m4a():
                    try:
                        subprocess.run(
                            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                             "-i", source_path, "-vn", "-c:a", "aac", "-b:a", "192k",
                             "-movflags", "+faststart", "-f", "ipod", output_path],
                            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            timeout=900, env=build_subprocess_env(),
                        )
                        if (not os.path.exists(output_path)
                                or os.path.getsize(output_path) < MIN_CACHED_MEDIA_BYTES):
                            raise RuntimeError("FFmpeg produced an empty or undersized M4A file")
                        os.replace(output_path, filepath)
                        return filepath
                    finally:
                        for stale_path in (source_path, output_path):
                            if os.path.exists(stale_path):
                                try:
                                    os.remove(stale_path)
                                except OSError:
                                    pass

                try:
                    result = await loop.run_in_executor(None, convert_to_m4a)
                    logger.info("Audio normalized to M4A AAC 192 kbps | file=%s",
                                os.path.basename(filepath))
                    return result
                except Exception as exc:
                    logger.warning("M4A audio conversion failed | file=%s | reason=%s",
                                   os.path.basename(filepath), exc)
                    return None

            result = await download_with_ytdlp(url, filepath, headers)
            if result:
                return result
            return await download_with_requests_fallback(url, filepath, headers)

        async def validate_stream_source(url):
            media_type = "video" if video else "audio"
            return await validate_playable_stream_url(url, media_type)

        def schedule_background_cache(url, filepath, headers=None):
            if not url or not filepath or cached_media_ready(filepath):
                return
            existing = self._background_cache_tasks.get(filepath)
            if existing and not existing.done():
                return
            if not enforce_download_cache_budget():
                logger.warning(
                    "Skipping background cache because download cache budget is exhausted | file=%s",
                    os.path.basename(filepath),
                )
                return

            async def cache_job():
                try:
                    await download_from_source(url, filepath, headers)
                    enforce_download_cache_budget()
                except Exception as exc:
                    logger.warning(f"Background cache failed for {os.path.basename(filepath)}: {exc}")
                finally:
                    self._background_cache_tasks.pop(filepath, None)

            self._background_cache_tasks[filepath] = asyncio.create_task(cache_job())

        async def wait_for_background_cache(filepath):
            task = self._background_cache_tasks.get(filepath)
            if not task:
                return None
            try:
                await task
            except Exception:
                pass
            if cached_media_ready(filepath):
                return filepath
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except Exception:
                    pass
            return None

        def first_media_url(value, media_format=None):
            if isinstance(value, str):
                value = value.strip()
                return value or None
            if isinstance(value, dict):
                preferred_keys = (
                    media_format,
                    "url",
                    "link",
                    "downloadUrl",
                    "download_url",
                    "directLink",
                    "streamLink",
                    "audio_url",
                    "video_url",
                )
                for key in preferred_keys:
                    if not key:
                        continue
                    url = first_media_url(value.get(key), media_format)
                    if url:
                        return url
                for item in value.values():
                    url = first_media_url(item, media_format)
                    if url:
                        return url
            if isinstance(value, (list, tuple)):
                for item in value:
                    url = first_media_url(item, media_format)
                    if url:
                        return url
            return None

        def select_media_links(data, media_format, prefer_stream=False):
            stream_keys = (
                "streamingUrl",
                "streaming_url",
                "playbackUrl",
                "playback_url",
                "streamLink",
                "streamUrl",
                "stream_url",
                "audioUrl",
                "audio_url",
            )
            download_keys = (
                "directLink",
                "directUrl",
                "downloadLink",
                "downloadUrl",
                "download_url",
                "downloads",
            )
            play_keys = (
                stream_keys + download_keys
                if prefer_stream
                else download_keys + stream_keys
            )
            cache_keys = download_keys + stream_keys

            def pick(keys):
                for key in keys:
                    url = first_media_url(data.get(key), media_format)
                    if url:
                        return key, url
                return None, None

            play_key, play_url = pick(play_keys)
            cache_key, cache_url = pick(cache_keys)
            return {
                "play_key": play_key,
                "play_url": play_url,
                "cache_key": cache_key or play_key,
                "cache_url": cache_url or play_url,
            }

        def mark_source(vid_id, media_type, source, ok=True):
            state = "OK" if ok else "FAILED"
            pretty_sources = {
                "LOCAL CACHE": "local cache",
                "WORKER PRIMARY": "worker primary",
                "WORKER FALLBACK": "worker fallback",
            }
            pretty_media = {"audio": "audio", "video": "video"}.get(media_type, media_type)
            pretty_state = "ok" if ok else "failed"
            pretty_source = pretty_sources.get(source, source)
            text = f"{pretty_source} {pretty_state} ({pretty_media})"
            if not ok:
                text = f"{pretty_source} {pretty_state} ({pretty_media}) | id: {vid_id}"
            set_youtube_source_status(vid_id, text)
            logger.info(
                "YouTube source %s | source=%s | media=%s | video_id=%s | title=%s",
                state.lower(),
                source.lower().replace(" ", "_"),
                media_type,
                vid_id,
                log_title,
            )

        def schedule_worker_background_cache(media, filepath, media_type, vid_id):
            cache_url = (media or {}).get("cache_url") or (media or {}).get("play_url")
            if not cache_url:
                return
            logger.info(
                "YouTube background cache scheduled | source=worker_primary | media=%s | video_id=%s | title=%s | play_link=%s | cache_link=%s | same_url=%s",
                media_type,
                vid_id,
                log_title,
                (media or {}).get("play_key") or "-",
                (media or {}).get("cache_key") or "-",
                cache_url == (media or {}).get("play_url"),
            )
            schedule_background_cache(cache_url, filepath)

        async def download_zefron_fallback(vid_id, media_type, filepath):
            """Use ZEFRON's direct download endpoint as a fallback source."""
            if not ZEFRON_API_KEY:
                return None, None

            try:
                endpoint = requests.Request(
                    "GET",
                    f"{ZEFRON_API_URL}/download",
                    params={
                        "url": vid_id,
                        "type": media_type,
                        "api_key": ZEFRON_API_KEY,
                    },
                ).prepare().url

                if stream:
                    def probe_zefron():
                        session = requests.Session()
                        try:
                            response = session.get(
                                endpoint,
                                headers={"Range": "bytes=0-0", "User-Agent": "Mozilla/5.0"},
                                stream=True,
                                timeout=(5, 12),
                            )
                            content_type = (response.headers.get("content-type") or "").lower()
                            valid_type = not any(
                                marker in content_type
                                for marker in ("application/json", "text/", "text/html")
                            )
                            return response.status_code in {200, 206} and valid_type
                        except Exception:
                            return False
                        finally:
                            session.close()

                    playable = await loop.run_in_executor(None, probe_zefron)
                    if playable:
                        mark_source(vid_id, media_type, "ZEFRON API")
                        schedule_background_cache(endpoint, filepath)
                        return endpoint, False

                    # In stream mode a failed probe means this provider is not
                    # currently playable. Do not start a second, long download
                    # request against the same unresponsive endpoint.
                    logger.info(
                        "ZEFRON stream probe unavailable; skipping provider | media=%s | video_id=%s",
                        media_type,
                        vid_id,
                    )
                    return None, None

                result = await download_from_source(endpoint, filepath)
                if result and cached_media_ready(result):
                    mark_source(vid_id, media_type, "ZEFRON API")
                    return result, True
                logger.warning(
                    "ZEFRON API returned no usable %s media | video_id=%s",
                    media_type,
                    vid_id,
                )
            except Exception as exc:
                logger.warning(
                    "ZEFRON API fallback failed | media=%s | video_id=%s | reason=%s",
                    media_type,
                    vid_id,
                    _safe_provider_error(exc),
                )
            return None, None

        def fetch_worker_fallback_links_sync(vid_id, media_format):
            if not WORKER_FALLBACK_API_URL or not WORKER_FALLBACK_API_KEY:
                logger.warning("Worker fallback API URL/key not set. Skipping worker fallback.")
                return None

            # Try the configured worker and current default only. Avoid retired
            # endpoints after a timeout so fallback does not stall playback.
            api_urls = []
            for base_url in (
                WORKER_FALLBACK_API_URL,
                DEFAULT_WORKER_FALLBACK_API_URL,
            ):
                normalized = (base_url or "").strip().rstrip("/")
                if normalized and normalized not in api_urls:
                    api_urls.append(normalized)

            payload = {
                "key": WORKER_FALLBACK_API_KEY,
                "url": f"https://youtube.com/watch?v={vid_id}",
                "format": media_format,
            }
            session = None
            try:
                # Do not use the shared retry adapter for a fallback request.
                session = requests.Session()
                for base_url in api_urls:
                    cooldown_until = _WORKER_FALLBACK_API_COOLDOWNS.get(base_url, 0)
                    if cooldown_until > time.monotonic():
                        logger.debug(
                            "Worker fallback endpoint cooling down | endpoint=%s | remaining=%.1fs",
                            base_url,
                            cooldown_until - time.monotonic(),
                        )
                        continue
                    api_url = f"{base_url}/api"
                    try:
                        response = None
                        for attempt in range(WORKER_FALLBACK_API_ATTEMPTS):
                            response = session.get(
                                api_url,
                                params=payload,
                                timeout=(3, WORKER_FALLBACK_API_READ_TIMEOUT),
                            )
                            if response.status_code not in {429, 500, 502, 503, 504}:
                                break
                            if attempt + 1 >= WORKER_FALLBACK_API_ATTEMPTS:
                                response.raise_for_status()
                            logger.warning(
                                "Worker fallback API transient response | endpoint=%s | format=%s | "
                                "video_id=%s | status=%s | retry=%s/%s",
                                base_url,
                                media_format,
                                vid_id,
                                response.status_code,
                                attempt + 1,
                                WORKER_FALLBACK_API_ATTEMPTS,
                            )
                            response.close()
                            time.sleep((WORKER_FALLBACK_API_RETRY_DELAY_MS * (attempt + 1)) / 1000)

                        response.raise_for_status()
                        data = response.json()
                        if not data.get("success"):
                            logger.warning(
                                "Worker fallback API endpoint failed | endpoint=%s | format=%s | "
                                "video_id=%s | reason=%s",
                                base_url,
                                media_format,
                                vid_id,
                                data.get("error", "Unknown error"),
                            )
                            continue

                        media = select_media_links(data, media_format, prefer_stream=bool(stream))
                        if not media.get("play_url"):
                            logger.warning(
                                "Worker fallback API returned no media URL | endpoint=%s | "
                                "format=%s | video_id=%s",
                                base_url,
                                media_format,
                                vid_id,
                            )
                            continue

                        logger.info(
                            "Worker fallback API selected | endpoint=%s | format=%s | video_id=%s | "
                            "title=%s | play_link=%s | cache_link=%s",
                            base_url,
                            media_format,
                            vid_id,
                            log_title,
                            media.get("play_key") or "-",
                            media.get("cache_key") or "-",
                        )
                        return media
                    except requests.exceptions.Timeout as exc:
                        # This worker is optional. Avoid waiting on the same
                        # unresponsive endpoint for every subsequent song;
                        # the independent metadata/media providers continue.
                        _WORKER_FALLBACK_API_COOLDOWNS[base_url] = (
                            time.monotonic() + WORKER_FALLBACK_API_TIMEOUT_COOLDOWN
                        )
                        logger.info(
                            "Worker fallback timed out; endpoint cooling down | endpoint=%s | "
                            "format=%s | video_id=%s | cooldown=%ss | reason=%s",
                            base_url,
                            media_format,
                            vid_id,
                            WORKER_FALLBACK_API_TIMEOUT_COOLDOWN,
                            exc,
                        )
                        continue
                    except Exception as exc:
                        logger.warning(
                            "Worker fallback API request failed | endpoint=%s | format=%s | "
                            "video_id=%s | title=%s | reason=%s",
                            base_url,
                            media_format,
                            vid_id,
                            log_title,
                            exc,
                        )
                        continue
                return None
            finally:
                if session:
                    session.close()

        async def get_worker_fallback_links(vid_id, media_format):
            return await loop.run_in_executor(
                None, fetch_worker_fallback_links_sync, vid_id, media_format
            )

        async def download_youtube_fallback(vid_id, media_type):
            """Last-resort download from the canonical YouTube URL via yt-dlp."""
            os.makedirs("downloads", exist_ok=True)
            extension = "mp4" if media_type == "video" else "m4a"
            final_path = os.path.join("downloads", f"{vid_id}.{extension}")
            output_template = os.path.join("downloads", f"{vid_id}.%(ext)s")

            def run_download():
                base_options = {
                    "quiet": True,
                    "no_warnings": True,
                    "noprogress": True,
                    "noplaylist": True,
                    "socket_timeout": 30,
                    "retries": 5,
                    "fragment_retries": 5,
                    "extractor_retries": 3,
                    "file_access_retries": 3,
                    "continuedl": True,
                    "overwrites": True,
                    "outtmpl": output_template,
                    "geo_bypass": True,
                    "http_headers": {
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/123.0.0.0 Safari/537.36",
                        "Referer": "https://www.youtube.com/",
                    },
                }

                if media_type == "video":
                    # Try a muxed/combined format first, then separate streams.
                    # The previous selector preferred MP4+M4A only and could fail
                    # even when YouTube exposed another playable format.
                    format_candidates = (
                        "best[height<=720]/best",
                        "bestvideo[height<=720]+bestaudio/best",
                        "best",
                    )
                else:
                    format_candidates = ("bestaudio/best",)

                last_error = None
                for format_selector in format_candidates:
                    options = dict(base_options)
                    options["format"] = format_selector
                    if media_type == "video":
                        options["merge_output_format"] = "mp4"
                    else:
                        options["postprocessors"] = [{
                            "key": "FFmpegExtractAudio",
                            "preferredcodec": "m4a",
                            "preferredquality": "192",
                        }]

                    try:
                        with yt_dlp.YoutubeDL(options) as ydl:
                            ydl.download([f"https://www.youtube.com/watch?v={vid_id}"])
                        return
                    except Exception as exc:
                        last_error = exc
                        logger.warning(
                            "YouTube yt-dlp format attempt failed | media=%s | video_id=%s | format=%s | reason=%s",
                            media_type,
                            vid_id,
                            format_selector,
                            exc,
                        )

                if last_error:
                    raise last_error

            try:
                await loop.run_in_executor(None, run_download)
                if cached_media_ready(final_path):
                    logger.info(
                        "YouTube yt-dlp fallback succeeded | media=%s | video_id=%s | title=%s",
                        media_type, vid_id, log_title,
                    )
                    return final_path
                # Some yt-dlp/ffmpeg versions keep the merged file under a different
                # extension. Accept a valid result rather than reporting a false failure.
                for entry in os.scandir("downloads"):
                    if not entry.is_file() or not entry.name.startswith(f"{vid_id}."):
                        continue
                    allowed_extensions = (
                        (".mp4", ".mkv", ".webm")
                        if media_type == "video"
                        else (".m4a",)
                    )
                    if not entry.name.lower().endswith(allowed_extensions):
                        continue
                    try:
                        if entry.stat().st_size < MIN_CACHED_MEDIA_BYTES:
                            continue
                        return entry.path
                    except OSError:
                        continue
            except Exception as exc:
                logger.warning(
                    "YouTube yt-dlp fallback failed | media=%s | video_id=%s | title=%s | reason=%s",
                    media_type, vid_id, log_title, exc,
                )
            return None

        async def audio_dl(vid_id):
            filepath = os.path.join("downloads", f"{vid_id}.m4a")
            if cached_media_ready(filepath):
                mark_source(vid_id, "audio", "LOCAL CACHE")
                return filepath, True
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except Exception:
                    pass
            if not stream:
                cached = await wait_for_background_cache(filepath)
                if cached:
                    return cached, True

            worker_audio = await get_worker_fallback_links(vid_id, "mp3")
            if worker_audio:
                worker_audio_url = worker_audio.get("play_url")
                worker_audio_cache_url = worker_audio.get("cache_url") or worker_audio_url
                if stream and await validate_stream_source(worker_audio_url):
                    mark_source(vid_id, "audio", "WORKER PRIMARY")
                    schedule_worker_background_cache(worker_audio, filepath, "audio", vid_id)
                    return worker_audio_url, False
                result = await download_from_source(worker_audio_cache_url, filepath)
                if result:
                    mark_source(vid_id, "audio", "WORKER PRIMARY")
                    return result, True
                logger.warning("Worker audio URL download failed; trying next fallback.")

            zefron_audio, zefron_direct = await download_zefron_fallback(
                vid_id, "audio", filepath
            )
            if zefron_audio:
                return zefron_audio, zefron_direct

            # Last resort: download from YouTube itself when configured APIs fail.
            fallback_file = await download_youtube_fallback(vid_id, "audio")
            if fallback_file:
                mark_source(vid_id, "audio", "YOUTUBE YT-DLP FALLBACK")
                return fallback_file, True

            mark_source(vid_id, "audio", "WORKER + ZEFRON + YT-DLP", ok=False)
            logger.error(
                "YouTube source failed | sources=worker_primary,zefron,ytdlp | media=audio | video_id=%s | title=%s",
                vid_id,
                log_title,
            )
            return None, True
        
        
        async def video_dl(vid_id):
            filepath = os.path.join("downloads", f"{vid_id}.mp4")
            if cached_media_ready(filepath):
                mark_source(vid_id, "video", "LOCAL CACHE")
                return filepath, True
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except Exception:
                    pass
            if not stream:
                cached = await wait_for_background_cache(filepath)
                if cached:
                    return cached, True

            worker_video = await get_worker_fallback_links(vid_id, "mp4")
            if worker_video:
                worker_video_url = worker_video.get("play_url")
                worker_video_cache_url = worker_video.get("cache_url") or worker_video_url
                if stream and await validate_stream_source(worker_video_url):
                    mark_source(vid_id, "video", "WORKER PRIMARY")
                    schedule_worker_background_cache(worker_video, filepath, "video", vid_id)
                    return worker_video_url, False
                result = await download_from_source(worker_video_cache_url, filepath)
                if result:
                    mark_source(vid_id, "video", "WORKER PRIMARY")
                    return result, True
                logger.warning("Worker video URL download failed; trying next fallback.")

            zefron_video, zefron_direct = await download_zefron_fallback(
                vid_id, "video", filepath
            )
            if zefron_video:
                return zefron_video, zefron_direct

            # Last resort: download from YouTube itself when configured APIs fail.
            fallback_file = await download_youtube_fallback(vid_id, "video")
            if fallback_file:
                mark_source(vid_id, "video", "YOUTUBE YT-DLP FALLBACK")
                return fallback_file, True

            mark_source(vid_id, "video", "WORKER + ZEFRON + YT-DLP", ok=False)
            logger.error(
                "YouTube source failed | sources=worker_primary,zefron,ytdlp | media=video | video_id=%s | title=%s",
                vid_id,
                log_title,
            )
            return None, True
        
        def song_video_dl():
            formats = f"{format_id}+140"
            fpath = f"downloads/{title}"
            ydl_optssx = {
                "format": formats,
                "outtmpl": fpath,
                "geo_bypass": True,
                "nocheckcertificate": True,
                "quiet": True,
                "no_warnings": True,
                "prefer_ffmpeg": True,
                "merge_output_format": "mp4",
            }
            x = yt_dlp.YoutubeDL(ydl_optssx)
            x.download([link])

        def song_audio_dl():
            fpath = f"downloads/{title}.%(ext)s"
            ydl_optssx = {
                "format": format_id,
                "outtmpl": fpath,
                "geo_bypass": True,
                "nocheckcertificate": True,
                "quiet": True,
                "no_warnings": True,
                "prefer_ffmpeg": True,
                "postprocessors": [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "m4a",
                        "preferredquality": "192",
                    }
                ],
            }
            x = yt_dlp.YoutubeDL(ydl_optssx)
            x.download([link])

        if songvideo:
            await loop.run_in_executor(None, song_video_dl)
            fpath = f"downloads/{title}.mp4"
            return fpath
        elif songaudio:
            await loop.run_in_executor(None, song_audio_dl)
            fpath = f"downloads/{title}.m4a"
            return fpath
        elif video:
            downloaded_file, direct = await video_dl(vid_id)
        else:
            downloaded_file, direct = await audio_dl(vid_id)
        
        return downloaded_file, direct
