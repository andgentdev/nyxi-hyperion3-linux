#!/bin/bash
# Installs the driver for the current user (no root): files in ~/.local/share/nyxi-hyperion3,
# a systemd user service, and the helper scripts in ~/.local/bin.
# The patched bluetoothd is a separate step: see bluez/ and the README.
set -e
cd "$(dirname "$0")"
python3 -c "import dbus, gi" 2>/dev/null || { echo "missing python3-dbus / python3-gi (apt install python3-dbus python3-gi)"; exit 1; }
[ -w /dev/uinput ] || echo "WARNING: /dev/uinput is not writable by $USER (add the user to the 'input' group and log in again)"
D=~/.local/share/nyxi-hyperion3
mkdir -p "$D" ~/.local/bin ~/.config/systemd/user ~/.config/nyxi ~/.cache/nyxi
cp driver/*.py "$D/"
install -m 755 nyxi-modo ~/.local/bin/nyxi-modo
install -m 755 dolphin/nyxi-dolphin ~/.local/bin/nyxi-dolphin
install -m 755 extras/switchbot-tv/tv.py "$D/tv.py"     # optional TV remote, used only if you configure C-button actions
cp systemd/nyxi-driver.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now nyxi-driver.service
echo "Installed. Press any button on each half; state: nyxi-modo ; log: journalctl --user -u nyxi-driver -f"
