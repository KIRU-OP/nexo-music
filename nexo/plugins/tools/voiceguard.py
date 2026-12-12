"""Always-on defensive network and voice-chat health monitor for NEXO Music.

This module observes host-level network counters and process health. It does not
capture packets, enumerate remote IPs, or interfere with traffic/playback.
"""
import asyncio
import logging
import os
import time
from collections import deque
from datetime import datetime, timezone

import psutil
from pyrogram import filters
from pyrogram.types import Message

import config
from nexo import app

LOGGER = logging.getLogger(__name__)

INTERVAL_SECONDS = max(5, int(os.getenv("VOICEGUARD_INTERVAL", "10")))
RX_ALERT_MBPS = max(1.0, float(os.getenv("VOICEGUARD_RX_ALERT_MBPS", "25")))
TX_ALERT_MBPS = max(1.0, float(os.getenv("VOICEGUARD_TX_ALERT_MBPS", "25")))
CPU_ALERT_PERCENT = min(100.0, max(1.0, float(os.getenv("VOICEGUARD_CPU_ALERT", "95"))))
RAM_ALERT_PERCENT = min(100.0, max(1.0, float(os.getenv("VOICEGUARD_RAM_ALERT", "95"))))
ALERT_COOLDOWN = max(60, int(os.getenv("VOICEGUARD_ALERT_COOLDOWN", "300")))

_events = deque(maxlen=30)
_last_alert = {}
_started_at = time.monotonic()
_previous_net = None
_monitor_task = None
_active_chats = set()


def _mbps(byte_delta, elapsed):
    return max(0.0, byte_delta) * 8 / max(elapsed, 0.001) / 1_000_000


def _record_event(message):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    entry = f"{stamp} | {message}"
    _events.appendleft(entry)
    LOGGER.warning("VoiceGuard: %s", message)


async def _notify_admins(message):
    if not config.LOGGER_ID:
        return
    try:
        await app.send_message(
            config.LOGGER_ID,
            "🛡 <b>NEXO VoiceGuard Alert</b>\n\n" + message,
        )
    except Exception as exc:
        LOGGER.warning("VoiceGuard alert delivery failed: %s", type(exc).__name__)


async def _monitor_loop():
    global _previous_net, _monitor_task
    _previous_net = psutil.net_io_counters()
    previous_time = time.monotonic()
    LOGGER.info(
        "VoiceGuard playback monitor started (interval=%ss, RX threshold=%.1f Mbps, TX threshold=%.1f Mbps).",
        INTERVAL_SECONDS, RX_ALERT_MBPS, TX_ALERT_MBPS,
    )

    while _active_chats:
        await asyncio.sleep(INTERVAL_SECONDS)
        if not _active_chats:
            break
        now = time.monotonic()
        elapsed = max(0.001, now - previous_time)
        previous_time = now

        try:
            current_net = psutil.net_io_counters()
            cpu = psutil.cpu_percent(interval=None)
            ram = psutil.virtual_memory().percent
            rx_mbps = _mbps(current_net.bytes_recv - _previous_net.bytes_recv, elapsed)
            tx_mbps = _mbps(current_net.bytes_sent - _previous_net.bytes_sent, elapsed)
            _previous_net = current_net

            conditions = []
            if rx_mbps >= RX_ALERT_MBPS:
                conditions.append(f"High inbound traffic: {rx_mbps:.1f} Mbps")
            if tx_mbps >= TX_ALERT_MBPS:
                conditions.append(f"High outbound traffic: {tx_mbps:.1f} Mbps")
            if cpu >= CPU_ALERT_PERCENT:
                conditions.append(f"High CPU usage: {cpu:.1f}%")
            if ram >= RAM_ALERT_PERCENT:
                conditions.append(f"High RAM usage: {ram:.1f}%")

            if conditions:
                signature = "|".join(item.split(":")[0] for item in conditions)
                last_sent = _last_alert.get(signature, 0)
                if now - last_sent >= ALERT_COOLDOWN:
                    _last_alert[signature] = now
                    detail = (
                        "\n".join(f"• {item}" for item in conditions)
                        + f"\n\nRX: {rx_mbps:.1f} Mbps | TX: {tx_mbps:.1f} Mbps"
                        + f"\nCPU: {cpu:.1f}% | RAM: {ram:.1f}%"
                        + "\n\nTraffic spike is an anomaly signal, not proof of a DDoS attack."
                    )
                    _record_event(" | ".join(conditions))
                    await _notify_admins(detail)
        except asyncio.CancelledError:
            raise
        except Exception:
            LOGGER.exception("VoiceGuard monitoring cycle failed; monitor will continue.")

    _monitor_task = None
    LOGGER.info("VoiceGuard idle: no active music streams.")


def start_monitor(chat_id):
    """Enable lightweight monitoring only while a NEXO stream is playing."""
    global _monitor_task
    _active_chats.add(int(chat_id))
    if _monitor_task is None or _monitor_task.done():
        _monitor_task = asyncio.create_task(
            _monitor_loop(), name="nexo-voiceguard-monitor"
        )


def stop_monitor(chat_id):
    """Release a chat from monitoring when playback pauses or stops."""
    _active_chats.discard(int(chat_id))


def _status_text():
    uptime = int(time.monotonic() - _started_at)
    net = psutil.net_io_counters()
    cpu = psutil.cpu_percent(interval=None)
    ram = psutil.virtual_memory().percent
    active = bool(_active_chats) and _monitor_task is not None and not _monitor_task.done()
    return (
        "🛡 <b>NEXO VoiceGuard</b>\n"
        f"<b>Status:</b> {'🟢 ACTIVE (music playing)' if active else '⚪ IDLE (no music playing)'}\n"
        f"<b>Monitored chats:</b> {len(_active_chats)}\n"
        f"<b>Monitor uptime:</b> {uptime}s\n"
        f"<b>CPU:</b> {cpu:.1f}% | <b>RAM:</b> {ram:.1f}%\n"
        f"<b>Network received:</b> {net.bytes_recv / (1024 ** 2):.1f} MiB\n"
        f"<b>Network sent:</b> {net.bytes_sent / (1024 ** 2):.1f} MiB\n"
        f"<b>Sampling:</b> every {INTERVAL_SECONDS}s\n"
        "<b>Protection:</b> anomaly alerts and health monitoring\n"
        "<i>No packet interception, IP harvesting, or disruptive traffic actions.</i>"
    )


@app.on_message(filters.command(["voiceguard", "vcstats"]) & ~config.BANNED_USERS)
async def voiceguard_status(client, message: Message):
    await message.reply_text(_status_text())


@app.on_message(filters.command(["vclogs"]) & filters.user(config.OWNER_ID))
async def voiceguard_logs(client, message: Message):
    if not _events:
        return await message.reply_text("🛡 VoiceGuard: no network/resource anomalies recorded.")
    body = "\n".join(f"• {item}" for item in list(_events)[:10])
    await message.reply_text("🛡 <b>Recent VoiceGuard events</b>\n\n" + body)

