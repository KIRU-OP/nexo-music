"""Playback-scoped defensive network and voice-chat health monitor.

VoiceGuard samples aggregate host counters only while at least one NEXO music
stream is active. It never captures packet payloads, collects remote IPs, or
changes firewall rules.
"""
import asyncio
import logging
import os
import shutil
import time
from collections import deque
from datetime import datetime, timezone

import psutil
from pyrogram import filters
from pyrogram.types import Message

import config
from nexo import app
from nexo.utils.voiceguard_metrics import (
    PlaybackMonitorState, counter_deltas, is_packet_flood, read_kernel_counters,
)

LOGGER = logging.getLogger(__name__)

INTERVAL_SECONDS = max(5, int(os.getenv("VOICEGUARD_INTERVAL", "10")))
RX_ALERT_MBPS = max(1.0, float(os.getenv("VOICEGUARD_RX_ALERT_MBPS", "25")))
TX_ALERT_MBPS = max(1.0, float(os.getenv("VOICEGUARD_TX_ALERT_MBPS", "25")))
RX_ALERT_PPS = max(100, int(os.getenv("VOICEGUARD_RX_ALERT_PPS", "15000")))
TX_ALERT_PPS = max(100, int(os.getenv("VOICEGUARD_TX_ALERT_PPS", "15000")))
CPU_ALERT_PERCENT = min(100.0, max(1.0, float(os.getenv("VOICEGUARD_CPU_ALERT", "95"))))
RAM_ALERT_PERCENT = min(100.0, max(1.0, float(os.getenv("VOICEGUARD_RAM_ALERT", "95"))))
ALERT_COOLDOWN = max(60, int(os.getenv("VOICEGUARD_ALERT_COOLDOWN", "300")))
FIREWALL_REFRESH_SECONDS = max(30, int(os.getenv("VOICEGUARD_FIREWALL_REFRESH", "120")))

_events = deque(maxlen=30)
_last_alert = {}
_started_at = time.monotonic()
_previous_net = None
_previous_kernel = None
_monitor_task = None
_playback_state = PlaybackMonitorState()
_firewall_status = "not checked"
_firewall_checked_at = 0.0


def _rate(delta, elapsed):
    return max(0.0, float(delta)) / max(elapsed, 0.001)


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


async def _get_firewall_status(force=False):
    """Inspect UFW without enabling it or modifying any firewall rule."""
    global _firewall_status, _firewall_checked_at
    now = time.monotonic()
    if not force and now - _firewall_checked_at < FIREWALL_REFRESH_SECONDS:
        return _firewall_status

    _firewall_checked_at = now
    binary = shutil.which("ufw")
    if not binary:
        _firewall_status = "unavailable (ufw command not visible)"
        return _firewall_status

    try:
        process = await asyncio.create_subprocess_exec(
            binary, "status",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        output, _ = await asyncio.wait_for(process.communicate(), timeout=3)
        text = output.decode("utf-8", "replace").strip()
        first_line = text.splitlines()[0].lower() if text else ""
        if "status: active" in first_line:
            _firewall_status = "active"
        elif "status: inactive" in first_line:
            _firewall_status = "inactive"
        else:
            _firewall_status = "unknown (status command returned no clear state)"
    except asyncio.TimeoutError:
        _firewall_status = "check timed out"
    except Exception as exc:
        _firewall_status = f"check failed ({type(exc).__name__})"
    return _firewall_status


async def _monitor_loop():
    global _previous_net, _previous_kernel, _monitor_task
    _previous_net = psutil.net_io_counters()
    _previous_kernel = read_kernel_counters()
    previous_time = time.monotonic()
    firewall = await _get_firewall_status(force=True)
    LOGGER.info(
        "VoiceGuard playback monitor started (interval=%ss, firewall=%s).",
        INTERVAL_SECONDS, firewall,
    )

    while _playback_state.active:
        await asyncio.sleep(INTERVAL_SECONDS)
        if not _playback_state.active:
            break
        now = time.monotonic()
        elapsed = max(0.001, now - previous_time)
        previous_time = now

        try:
            current_net = psutil.net_io_counters()
            current_kernel = read_kernel_counters()
            cpu = psutil.cpu_percent(interval=None)
            ram = psutil.virtual_memory().percent
            if current_net is None or _previous_net is None:
                raise RuntimeError("Network counters are unavailable")

            rx_mbps = _mbps(current_net.bytes_recv - _previous_net.bytes_recv, elapsed)
            tx_mbps = _mbps(current_net.bytes_sent - _previous_net.bytes_sent, elapsed)
            rx_pps = _rate(current_net.packets_recv - _previous_net.packets_recv, elapsed)
            tx_pps = _rate(current_net.packets_sent - _previous_net.packets_sent, elapsed)
            kernel_delta = counter_deltas(current_kernel, _previous_kernel)
            _previous_net = current_net
            _previous_kernel = current_kernel

            conditions = []
            if rx_mbps >= RX_ALERT_MBPS:
                conditions.append(f"High inbound traffic: {rx_mbps:.1f} Mbps")
            if tx_mbps >= TX_ALERT_MBPS:
                conditions.append(f"High outbound traffic: {tx_mbps:.1f} Mbps")
            if rx_pps >= RX_ALERT_PPS:
                conditions.append(f"High inbound packet rate: {rx_pps:.0f} packets/s")
            if tx_pps >= TX_ALERT_PPS:
                conditions.append(f"High outbound packet rate: {tx_pps:.0f} packets/s")

            udp_errors = kernel_delta.get("udp_in_errors", 0)
            udp_buffer_errors = kernel_delta.get("udp_rcvbuf_errors", 0)
            tcp_overflows = kernel_delta.get("tcp_listen_overflows", 0)
            tcp_drops = kernel_delta.get("tcp_listen_drops", 0)
            softnet_drops = kernel_delta.get("softnet_dropped", 0)
            kernel_pressure = any((
                udp_errors, udp_buffer_errors, tcp_overflows, tcp_drops, softnet_drops
            ))

            if is_packet_flood(rx_pps, RX_ALERT_PPS, kernel_delta):
                conditions.append("Possible inbound packet-flood pressure: high packet rate plus kernel drops/errors")
            if udp_errors or udp_buffer_errors:
                conditions.append(
                    f"UDP receive errors: {udp_errors} | UDP receive-buffer errors: {udp_buffer_errors}"
                )
            if tcp_overflows or tcp_drops:
                conditions.append(
                    f"TCP listen overflows: {tcp_overflows} | TCP listen drops: {tcp_drops}"
                )
            if softnet_drops:
                conditions.append(f"Kernel softnet packet drops: {softnet_drops}")
            if cpu >= CPU_ALERT_PERCENT:
                conditions.append(f"High CPU usage: {cpu:.1f}%")
            if ram >= RAM_ALERT_PERCENT:
                conditions.append(f"High RAM usage: {ram:.1f}%")

            if now - _firewall_checked_at >= FIREWALL_REFRESH_SECONDS:
                firewall = await _get_firewall_status()
                if firewall == "inactive":
                    conditions.append("Host UFW firewall is inactive (monitor-only; no rules changed)")

            if conditions:
                signature = "|".join(sorted({item.split(":")[0] for item in conditions}))
                last_sent = _last_alert.get(signature, 0)
                if now - last_sent >= ALERT_COOLDOWN:
                    _last_alert[signature] = now
                    detail = (
                        "\n".join(f"• {item}" for item in conditions)
                        + f"\n\nRX: {rx_mbps:.1f} Mbps / {rx_pps:.0f} packets/s"
                        + f"\nTX: {tx_mbps:.1f} Mbps / {tx_pps:.0f} packets/s"
                        + f"\nCPU: {cpu:.1f}% | RAM: {ram:.1f}%"
                        + f"\nUFW: {firewall}"
                        + "\n\nThese are defensive anomaly indicators, not proof of a DDoS attack."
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
    """Enable monitoring only while a NEXO stream is playing."""
    global _monitor_task
    _playback_state.start(chat_id)
    if _monitor_task is None or _monitor_task.done():
        _monitor_task = asyncio.create_task(
            _monitor_loop(), name="nexo-voiceguard-monitor"
        )


def stop_monitor(chat_id):
    """Release a chat from monitoring when playback pauses or stops."""
    _playback_state.stop(chat_id)


def _status_text():
    uptime = int(time.monotonic() - _started_at)
    net = psutil.net_io_counters()
    cpu = psutil.cpu_percent(interval=None)
    ram = psutil.virtual_memory().percent
    active = _playback_state.active and _monitor_task is not None and not _monitor_task.done()
    received = net.bytes_recv if net else 0
    sent = net.bytes_sent if net else 0
    return (
        "🛡 <b>NEXO VoiceGuard</b>\n"
        f"<b>Status:</b> {'🟢 ACTIVE (music playing)' if active else '⚪ IDLE (no music playing)'}\n"
        f"<b>Monitored chats:</b> {_playback_state.count}\n"
        f"<b>Monitor uptime:</b> {uptime}s\n"
        f"<b>CPU:</b> {cpu:.1f}% | <b>RAM:</b> {ram:.1f}%\n"
        f"<b>Network received:</b> {received / (1024 ** 2):.1f} MiB\n"
        f"<b>Network sent:</b> {sent / (1024 ** 2):.1f} MiB\n"
        f"<b>UFW firewall:</b> { _firewall_status }\n"
        f"<b>Sampling:</b> every {INTERVAL_SECONDS}s while music plays\n"
        "<b>Detection:</b> traffic rate, UDP errors, TCP listen drops, kernel drops, CPU/RAM\n"
        "<b>Firewall:</b> read-only status check; no automatic rule changes\n"
        "<i>No packet capture, participant-IP collection, or traffic blocking.</i>"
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
