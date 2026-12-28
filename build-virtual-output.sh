#!/usr/bin/env bash
# Build the helper that holds a virtual output, at the path given.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROTOCOL="$REPO/protocol/zkde-screencast-unstable-v1.xml"
BUILD="$(mktemp -d)"
trap 'rm -r "$BUILD"' EXIT

wayland-scanner client-header "$PROTOCOL" "$BUILD/zkde-screencast-unstable-v1-client-protocol.h"
wayland-scanner private-code "$PROTOCOL" "$BUILD/protocol.c"
read -ra flags < <(pkg-config --cflags --libs wayland-client)
cc -O2 -Wall -Wextra -I"$BUILD" -o "$BUILD/helper" \
    "$REPO/rpd-virtual-output.c" "$BUILD/protocol.c" "${flags[@]}"
install -Dm755 "$BUILD/helper" "$1"
