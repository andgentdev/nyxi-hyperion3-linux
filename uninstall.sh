#!/bin/bash
# Removes the driver for the current user. Settings in ~/.config/nyxi are kept.
systemctl --user disable --now nyxi-driver.service 2>/dev/null
rm -f ~/.config/systemd/user/nyxi-driver.service ~/.local/bin/nyxi-modo ~/.local/bin/nyxi-dolphin
rm -rf ~/.local/share/nyxi-hyperion3
systemctl --user daemon-reload
echo "Removed. For the Bluetooth daemon: bluez/uninstall.sh"
