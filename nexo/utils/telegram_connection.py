"""Shared Telegram transport port configuration for all NEXO clients."""
import os


def get_telegram_port(test_mode: bool = False) -> int:
    """Return the configured Telegram TCP port (80 or 443).

    NEXO_TELEGRAM_PORT is the shared setting. Legacy per-client variables
    remain supported so existing VPS launch commands keep working.
    """
    raw_port = (
        os.getenv("NEXO_TELEGRAM_PORT")
        or os.getenv("BOT_LOGIN_PORT")
        or os.getenv("NEXO_ASSISTANT_PORT")
        or "80"
    )
    try:
        port = int(raw_port)
    except (TypeError, ValueError):
        raise ValueError("NEXO Telegram port must be 80 or 443") from None

    if port not in (80, 443):
        raise ValueError("NEXO Telegram port must be 80 or 443")
    return port


def apply_telegram_port(client):
    """Make a Pyrogram/Kurigram client create sessions on the shared port."""
    original_get_session = client.get_session

    async def get_session_with_configured_port(*args, **kwargs):
        kwargs["port"] = get_telegram_port(test_mode=client.test_mode)
        return await original_get_session(*args, **kwargs)

    client.get_session = get_session_with_configured_port
    return client
