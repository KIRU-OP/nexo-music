#!/usr/bin/env bash
# Read-only Ubuntu firewall and listener audit for NEXO VoiceGuard.
set -u

echo "== UFW status (read-only) =="
if command -v ufw >/dev/null 2>&1; then
  sudo ufw status verbose || true
else
  echo "ufw command not installed"
fi

echo
echo "== Listening TCP/UDP sockets =="
if command -v ss >/dev/null 2>&1; then
  sudo ss -lntup || true
else
  echo "ss command not installed"
fi

echo
echo "== iptables policies and Docker user chain =="
if command -v iptables >/dev/null 2>&1; then
  sudo iptables -S INPUT 2>/dev/null || true
  sudo iptables -S DOCKER-USER 2>/dev/null || true
else
  echo "iptables command not installed"
fi

echo
echo "== nftables ruleset (read-only, if available) =="
if command -v nft >/dev/null 2>&1; then
  sudo nft list ruleset 2>/dev/null || true
else
  echo "nft command not installed"
fi

echo
echo "Audit complete: no firewall settings were changed."
