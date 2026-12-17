#!/usr/bin/env bash

# Update cloudflared, then restart the service only if the update succeeds.
set -Eeuo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    exec sudo -- "$0" "$@"
fi

echo "==> Memperbarui daftar paket..."
apt-get update

echo "==> Meng-upgrade cloudflared..."
apt-get install --only-upgrade -y cloudflared

echo "==> Update selesai. Me-restart cloudflared.service..."
systemctl restart cloudflared.service

if systemctl is-active --quiet cloudflared.service; then
    echo "Sukses: cloudflared.service aktif."
else
    echo "Gagal: cloudflared.service tidak aktif setelah restart." >&2
    exit 1
fi