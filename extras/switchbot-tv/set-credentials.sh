#!/bin/bash
# Saves the SwitchBot API token and secret in ~/.config/switchbot/credenziali (readable only by you).
# What you paste is not shown and does not end up in the shell history.
set -e
mkdir -p ~/.config/switchbot && chmod 700 ~/.config/switchbot
read -rsp "Paste the TOKEN and press Enter: " TOKEN; echo
read -rsp "Paste the SECRET and press Enter: " SECRET; echo
umask 077
printf 'token=%s\nsecret=%s\n' "$TOKEN" "$SECRET" > ~/.config/switchbot/credenziali
echo "Saved. Listing the devices of the account..."
python3 "$(dirname "$0")/tv.py" elenco
