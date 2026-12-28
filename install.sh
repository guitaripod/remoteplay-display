#!/usr/bin/env bash
# Link the commands and the user service into place, or take them out again with --uninstall.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="${XDG_BIN_HOME:-$HOME/.local/bin}"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/remoteplay-display"
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
COMMANDS=(remoteplay-display steam-app-launch rpd-gamescope rpd-stream-x11)

## Remove a link this script made, leaving anything that is not a link alone.
unlink_if_ours() {
    if [ -L "$1" ]; then unlink "$1"; fi
}

if [ "${1:-}" = --uninstall ]; then
    "$REPO/remoteplay-display" off || true
    systemctl --user disable --now remoteplay-display.service || true
    for command in "${COMMANDS[@]}"; do unlink_if_ours "$BIN/$command"; done
    unlink_if_ours "$UNITS/remoteplay-display.service"
    rm -f "$BIN/rpd-virtual-output" "$APPS/rpd-virtual-output.desktop"
    systemctl --user daemon-reload
    echo "removed; your settings are still in $CONFIG"
    exit 0
fi

for tool in kscreen-doctor pactl busctl python3; do
    command -v "$tool" >/dev/null || { echo "missing required tool: $tool" >&2; exit 1; }
done

mkdir -p "$BIN" "$CONFIG" "$UNITS"
for command in "${COMMANDS[@]}"; do ln -sfn "$REPO/$command" "$BIN/$command"; done
ln -sfn "$REPO/remoteplay-display.service" "$UNITS/remoteplay-display.service"

if "$REPO/build-virtual-output.sh" "$BIN/rpd-virtual-output"; then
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
    echo "note: no virtual output helper; it needs cc, wayland-scanner and wayland-client" >&2
fi

if [ -f "$CONFIG/config.ini" ]; then
    echo "keeping existing $CONFIG/config.ini"
else
    cp "$REPO/config.example.ini" "$CONFIG/config.ini"
    echo "seeded $CONFIG/config.ini"
fi

systemctl --user daemon-reload
systemctl --user enable remoteplay-display.service
systemctl --user restart remoteplay-display.service

case ":$PATH:" in
    *":$BIN:"*) ;;
    *) echo "note: $BIN is not on your PATH" >&2 ;;
esac

echo
exec "$BIN/remoteplay-display" doctor
