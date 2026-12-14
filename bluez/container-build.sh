#!/bin/bash
# Runs INSIDE the build container (see build.sh).
set -e
export DEBIAN_FRONTEND=noninteractive
if [ -f /etc/apt/sources.list.d/ubuntu.sources ]; then
  sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/ubuntu.sources
elif [ -f /etc/apt/sources.list.d/debian.sources ]; then
  sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/debian.sources
else
  sed -i 's/^# *deb-src/deb-src/' /etc/apt/sources.list
fi
apt-get update -qq
apt-get install -y -qq dpkg-dev python3 >/dev/null
cd /build
rm -rf bluez-*/
apt-get source -qq "bluez=$VERSION"
apt-get build-dep -y -qq bluez >/dev/null
cd bluez-*/
python3 - <<'PY'
p = "src/device.c"
s = open(p).read()
old = """	if (status == MGMT_STATUS_AUTH_FAILED)
		device_request_disconnect(device, NULL);
"""
new = """	if (status == MGMT_STATUS_AUTH_FAILED && (bonding || state->paired))
		device_request_disconnect(device, NULL);
"""
assert s.count(old) == 1, "patch point not found: this bluez version needs a look by hand"
open(p, "w").write(s.replace(old, new))
PY
DEB_BUILD_OPTIONS="nocheck parallel=$(nproc)" dpkg-buildpackage -b -uc -us -nc > /build/build.log 2>&1 || { tail -40 /build/build.log; exit 1; }
cd /build
rm -rf extracted && mkdir extracted && dpkg-deb -x bluez_*_*.deb extracted
cp extracted/usr/libexec/bluetooth/bluetoothd /build/bluetoothd-nyxi
chown -R "$OWNER" /build
echo BUILT
