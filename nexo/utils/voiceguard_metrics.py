"""Low-cost Linux kernel network counters used by VoiceGuard.

Only aggregate counters are read. No packet payloads or remote addresses are
collected.
"""
from pathlib import Path


def _read_protocol_table(path):
    lines = Path(path).read_text(encoding="ascii", errors="ignore").splitlines()
    result = {}
    for index in range(len(lines) - 1):
        header = lines[index].split()
        values = lines[index + 1].split()
        if not header or not values or header[0].rstrip(":") != values[0].rstrip(":"):
            continue
        protocol = header[0].rstrip(":")
        names = header[1:]
        raw_values = values[1:]
        if len(names) != len(raw_values):
            continue
        parsed = {}
        for name, value in zip(names, raw_values):
            try:
                parsed[name] = int(value)
            except ValueError:
                continue
        result[protocol] = parsed
    return result


def read_kernel_counters(proc_net="/proc/net"):
    """Return monotonically increasing aggregate UDP/TCP/kernel-drop counters."""
    root = Path(proc_net)
    snmp = _read_protocol_table(root / "snmp")
    netstat = _read_protocol_table(root / "netstat")
    udp = snmp.get("Udp", {})
    tcp_ext = netstat.get("TcpExt", {})

    softnet_dropped = 0
    softnet_path = root / "softnet_stat"
    try:
        for line in softnet_path.read_text(encoding="ascii").splitlines():
            fields = line.split()
            if len(fields) > 1:
                softnet_dropped += int(fields[1], 16)
    except (OSError, ValueError):
        pass

    return {
        "udp_in_errors": udp.get("InErrors", 0),
        "udp_rcvbuf_errors": udp.get("RcvbufErrors", 0),
        "tcp_listen_overflows": tcp_ext.get("ListenOverflows", 0),
        "tcp_listen_drops": tcp_ext.get("ListenDrops", 0),
        "softnet_dropped": softnet_dropped,
    }


def counter_deltas(current, previous):
    """Calculate safe deltas, treating counter resets as a fresh baseline."""
    if previous is None:
        return {key: 0 for key in current}
    return {
        key: max(0, int(value) - int(previous.get(key, value)))
        for key, value in current.items()
    }


class PlaybackMonitorState:
    """Track chats that currently have active music playback."""

    def __init__(self):
        self._active_chats = set()

    def start(self, chat_id):
        self._active_chats.add(int(chat_id))

    def stop(self, chat_id):
        self._active_chats.discard(int(chat_id))

    @property
    def active(self):
        return bool(self._active_chats)

    @property
    def count(self):
        return len(self._active_chats)


def is_packet_flood(rx_packets_per_second, threshold, kernel_delta):
    """Require both a high RX packet rate and kernel pressure indicators."""
    return (
        float(rx_packets_per_second) >= int(threshold)
        and any(int(value) > 0 for value in kernel_delta.values())
    )
