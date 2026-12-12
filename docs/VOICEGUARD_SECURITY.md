# NEXO VoiceGuard security operations

VoiceGuard runs only while one or more NEXO music streams are playing. It samples
aggregate interface counters and Linux kernel UDP/TCP/drop counters; it does not
capture packets, inspect payloads, collect participant IP addresses, or block
traffic. A traffic spike is an anomaly signal, not proof of a DDoS attack.

## Detection signals

- RX/TX Mbps and packets per second.
- UDP input and receive-buffer errors.
- TCP listen overflows and drops.
- Linux softnet packet drops.
- CPU and memory pressure.
- UFW active/inactive status (read-only).

Thresholds can be tuned with `VOICEGUARD_RX_ALERT_MBPS`,
`VOICEGUARD_TX_ALERT_MBPS`, `VOICEGUARD_RX_ALERT_PPS`,
`VOICEGUARD_TX_ALERT_PPS`, `VOICEGUARD_CPU_ALERT`,
`VOICEGUARD_RAM_ALERT`, and `VOICEGUARD_ALERT_COOLDOWN`.

## Firewall safety

VoiceGuard never runs `ufw allow`, `ufw deny`, `ufw enable`, iptables, or nft
commands. It only reads `ufw status`. This is intentional: applying firewall
rules from a music bot can lock out SSH or interrupt other services.

For the audited Ubuntu host, the observed public listeners were SSH TCP/22,
an application TCP/443 listener, and WireGuard UDP/51820. Before enabling UFW,
verify that these are still the only public services you need and that provider
console/recovery access is available. Add rules for every required public
service before setting the default inbound policy.

Example baseline for that specific listener inventory (review before running):

```bash
sudo ufw allow 22/tcp
sudo ufw allow 443/tcp
sudo ufw allow 51820/udp
sudo ufw default allow outgoing
sudo ufw default deny incoming
sudo ufw status numbered
```

Only after confirming the rules and having recovery-console access, enable UFW:

```bash
sudo ufw enable
sudo ufw status verbose
```

The bot's Telegram/voice-chat media sessions are outbound connections; do not
apply blanket UDP rate limits or block outbound UDP. If other public services
are added later, explicitly allow their ports before enabling the firewall.
Docker-published ports may bypass ordinary UFW INPUT handling; inspect Docker's
DOCKER-USER chain and provider firewall separately. UFW on the VPS cannot stop
traffic that has already saturated the provider's upstream link; ask the VPS
provider about upstream DDoS mitigation.

## Automated checks\n\nRun the aggregate-counter and playback-state unit tests with:\n\n```bash\npython -m unittest discover -s tests -p 'test_voiceguard_metrics.py'\n```\n\nThese tests validate procfs parsing, counter resets, multiple-chat playback lifecycle, and the conservative flood-signal condition. They do not simulate a real network attack or replace a live playback test on the VPS.\n\n## Read-only host audit

Run this from the VPS:

```bash
bash scripts/voiceguard-firewall-audit.sh
```

The script only displays listener, UFW, and firewall-chain status. It makes no
changes.
