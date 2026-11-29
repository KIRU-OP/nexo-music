from nexo.platforms.worker_media_provider import _select_media_links


def test_worker_prefers_stream_url_for_voice_chat():
    payload = {
        "streamingUrl": "https://cdn.example/audio-stream",
        "directLink": "https://cdn.example/audio-download",
    }

    selected = _select_media_links(payload, "mp3", prefer_stream=True)

    assert selected["play_url"] == payload["streamingUrl"]
    assert selected["cache_url"] == payload["directLink"]


def test_worker_prefers_download_url_for_cached_download():
    payload = {
        "streamingUrl": "https://cdn.example/audio-stream",
        "directLink": "https://cdn.example/audio-download",
    }

    selected = _select_media_links(payload, "mp3", prefer_stream=False)

    assert selected["play_url"] == payload["directLink"]
    assert selected["cache_url"] == payload["directLink"]


def test_worker_accepts_nested_download_response():
    payload = {
        "downloads": {
            "mp3": {"url": "https://cdn.example/nested-audio"}
        }
    }

    selected = _select_media_links(payload, "mp3", prefer_stream=False)

    assert selected["play_url"] == "https://cdn.example/nested-audio"
    assert selected["cache_url"] == "https://cdn.example/nested-audio"
