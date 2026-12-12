import tempfile
import unittest
from pathlib import Path

from nexo.utils.voiceguard_metrics import (\n    PlaybackMonitorState, counter_deltas, is_packet_flood, read_kernel_counters,\n)


class VoiceGuardMetricsTests(unittest.TestCase):
    def test_reads_udp_tcp_and_softnet_counters(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "net"
            root.mkdir()
            (root / "snmp").write_text(
                "Udp: InDatagrams NoPorts InErrors OutDatagrams RcvbufErrors SndbufErrors\n"
                "Udp: 10 2 3 9 4 0\n"
            )
            (root / "netstat").write_text(
                "TcpExt: ListenOverflows ListenDrops\n"
                "TcpExt: 5 7\n"
            )
            (root / "softnet_stat").write_text(
                "00000010 00000002 00000000\n00000020 00000003 00000000\n"
            )
            values = read_kernel_counters(root)
            self.assertEqual(values["udp_in_errors"], 3)
            self.assertEqual(values["udp_rcvbuf_errors"], 4)
            self.assertEqual(values["tcp_listen_overflows"], 5)
            self.assertEqual(values["tcp_listen_drops"], 7)
            self.assertEqual(values["softnet_dropped"], 5)

    def test_counter_deltas_handle_first_sample_and_reset(self):
        current = {"udp_in_errors": 9, "softnet_dropped": 3}
        self.assertEqual(counter_deltas(current, None), {
            "udp_in_errors": 0, "softnet_dropped": 0
        })
        self.assertEqual(
            counter_deltas(current, {"udp_in_errors": 5, "softnet_dropped": 8}),
            {"udp_in_errors": 4, "softnet_dropped": 0},
        )


    def test_playback_monitor_state_tracks_multiple_chats(self):
        state = PlaybackMonitorState()
        self.assertFalse(state.active)
        state.start(-100)
        state.start(-200)
        self.assertTrue(state.active)
        self.assertEqual(state.count, 2)
        state.stop(-100)
        self.assertTrue(state.active)
        state.stop(-200)
        self.assertFalse(state.active)
        self.assertEqual(state.count, 0)

    def test_packet_flood_requires_rate_and_kernel_pressure(self):
        self.assertFalse(is_packet_flood(20000, 15000, {"udp_in_errors": 0}))
        self.assertFalse(is_packet_flood(5000, 15000, {"udp_in_errors": 2}))
        self.assertTrue(is_packet_flood(20000, 15000, {"udp_in_errors": 2}))


if __name__ == "__main__":
    unittest.main()
