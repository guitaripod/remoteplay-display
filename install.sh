#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="${XDG_BIN_HOME:-$HOME/.local/bin}"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/remoteplay-display"
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

for tool in kscreen-doctor pactl python3; do
    command -v "$tool" >/dev/null || { echo "missing required tool: $tool" >&2; exit 1; }
done

mkdir -p "$BIN" "$CONFIG" "$UNITS"
ln -sfn "$REPO/remoteplay-display" "$BIN/remoteplay-display"
ln -sfn "$REPO/steam-app-launch" "$BIN/steam-app-launch"
ln -sfn "$REPO/rpd-gamescope" "$BIN/rpd-gamescope"
ln -sfn "$REPO/rpd-stream-x11" "$BIN/rpd-stream-x11"
ln -sfn "$REPO/remoteplay-display.service" "$UNITS/remoteplay-display.service"

if command -v wayland-scanner >/dev/null && command -v cc >/dev/null \
        && pkg-config --exists wayland-client; then
    BUILD="$REPO/build"
    PROTO="$REPO/protocol/zkde-screencast-unstable-v1.xml"
    mkdir -p "$BUILD"
    wayland-scanner client-header "$PROTO" "$BUILD/zkde-screencast-unstable-v1-client-protocol.h"
    wayland-scanner private-code "$PROTO" "$BUILD/zkde-screencast-unstable-v1-protocol.c"
    cc -O2 -Wall -Wextra -I"$BUILD" -o "$BUILD/rpd-virtual-output" \
        "$REPO/rpd-virtual-output.c" "$BUILD/zkde-screencast-unstable-v1-protocol.c" \
        $(pkg-config --cflags --libs wayland-client)
    install -Dm755 "$BUILD/rpd-virtual-output" "$BIN/rpd-virtual-output"
    APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
    mkdir -p "$APPS"
    cat > "$APPS/rpd-virtual-output.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=remoteplay-display virtual output
Exec=$BIN/rpd-virtual-output
NoDisplay=true
X-KDE-Wayland-Interfaces=zkde_screencast_unstable_v1
EOF
else
    echo "note: wayland-scanner, cc or wayland-devel missing; no virtual output helper" >&2
fi

if [ -f "$CONFIG/config.ini" ]; then
    echo "keeping existing $CONFIG/config.ini"
else
    cp "$REPO/config.example.ini" "$CONFIG/config.ini"
    echo "seeded $CONFIG/config.ini"
fi

systemctl --user daemon-reload
systemctl --user enable --now remoteplay-display.service

case ":$PATH:" in
    *":$BIN:"*) ;;
    *) echo "note: $BIN is not on your PATH" >&2 ;;
esac

echo
exec "$BIN/remoteplay-display" doctor
