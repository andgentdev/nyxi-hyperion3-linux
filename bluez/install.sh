#!/bin/bash
# Installs the patched daemon NEXT TO the distribution one and points bluetooth.service at it
# through a systemd drop-in. The original binary is untouched. Undo with ./uninstall.sh
set -e
cd "$(dirname "$0")"
test -x out/bluetoothd-nyxi || { echo "run ./build.sh first"; exit 1; }
sudo install -D -m 755 out/bluetoothd-nyxi /usr/local/libexec/bluetooth/bluetoothd-nyxi
sudo mkdir -p /etc/systemd/system/bluetooth.service.d
sudo tee /etc/systemd/system/bluetooth.service.d/nyxi.conf >/dev/null <<'CONF'
[Service]
ExecStart=
ExecStart=/usr/local/libexec/bluetooth/bluetoothd-nyxi
CONF
sudo systemctl daemon-reload
sudo systemctl restart bluetooth
sleep 2
systemctl is-active bluetooth
