#!/bin/bash
# Optional: makes new LE connections use a 7.5-11.25 ms interval instead of the ~50 ms default
# (the halves go from ~20 to ~67 reports per second). Edits /etc/bluetooth/main.conf [LE];
# a backup is kept in ~/.config/nyxi/backup/main.conf.
set -e
mkdir -p ~/.config/nyxi/backup
[ -f ~/.config/nyxi/backup/main.conf ] || cp /etc/bluetooth/main.conf ~/.config/nyxi/backup/main.conf
sudo python3 - <<'PY'
import re
p = "/etc/bluetooth/main.conf"
s = open(p).read()
values = {"MinConnectionInterval": "6", "MaxConnectionInterval": "9",
          "ConnectionLatency": "0", "ConnectionSupervisionTimeout": "300"}
if not re.search(r"^\[LE\]", s, re.M):
    s += "\n[LE]\n"
for k, v in values.items():
    s = re.sub(r"^%s\s*=.*\n" % k, "", s, flags=re.M)
    s = re.sub(r"^\[LE\]\s*\n", lambda m: m.group(0) + "%s = %s\n" % (k, v), s, count=1, flags=re.M)
open(p, "w").write(s)
PY
sudo systemctl restart bluetooth
grep -A4 "^\[LE\]" /etc/bluetooth/main.conf
