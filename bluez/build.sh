#!/bin/bash
# Rebuilds the distribution's own bluez package with the one-line patch, inside a container,
# and leaves the patched daemon in ./out/bluetoothd-nyxi. Nothing is installed on the host.
# Needs: docker (or podman via DOCKER=podman), a Debian/Ubuntu host with bluez installed.
set -e
cd "$(dirname "$0")"
DOCKER=${DOCKER:-docker}
. /etc/os-release
VERSION=$(dpkg-query -W -f='${Version}' bluez)
IMAGE=${IMAGE:-$ID:$VERSION_ID}
echo "bluez $VERSION, build image $IMAGE"
mkdir -p out
$DOCKER run --rm -e VERSION="$VERSION" -e OWNER="$(id -u):$(id -g)" \
  -v "$PWD/out:/build" -v "$PWD/container-build.sh:/container-build.sh:ro" "$IMAGE" bash /container-build.sh
ls -l out/bluetoothd-nyxi
