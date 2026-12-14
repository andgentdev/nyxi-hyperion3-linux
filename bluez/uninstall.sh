#!/bin/bash
# Back to the distribution's bluetoothd.
set -e
sudo rm -f /etc/systemd/system/bluetooth.service.d/nyxi.conf
sudo systemctl daemon-reload
sudo systemctl restart bluetooth
systemctl show bluetooth -p ExecStart | cut -c1-90
