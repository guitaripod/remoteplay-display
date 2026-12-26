#!/usr/bin/env bash
# Install the synthetic EDID so every boot applies it to the dummy plug before the compositor starts.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ "$(id -u)" -ne 0 ] || [ $# -lt 1 ]; then
    echo "usage: sudo $0 CONNECTOR|auto [MAX_CLOCK_MHZ] [--mode WxH@HZ ...]" >&2
    exit 2
fi

CONNECTOR="$1"
MAX_CLOCK="${2:-600}"
shift $(($# > 1 ? 2 : 1))

## The per-connector units this replaces applied the EDID to a port rather than to the plug.
remove_connector_units() {
    local link
    for link in /etc/systemd/system/graphical.target.wants/remoteplay-dummy-edid@*.service; do
        [ -L "$link" ] && rm -- "$link"
    done
    rm -f -- /etc/systemd/system/remoteplay-dummy-edid@.service
}

## A kernel parameter naming a port puts the EDID on whichever display is on that port at boot.
warn_about_kernel_parameter() {
    if grep -q 'edid_firmware=[^ ]*remoteplay-dummy' /proc/cmdline; then
        echo "WARNING: remove drm.edid_firmware=... from the kernel command line. It names a" >&2
        echo "port, so it can put this EDID on a real monitor when the ports are renumbered." >&2
    fi
}

modprobe i2c-dev 2>/dev/null || true
"$REPO/dummy-edid" record --connector "$CONNECTOR"
"$REPO/dummy-edid" write --max-clock "$MAX_CLOCK" "$@" --out /lib/firmware/edid/remoteplay-dummy.edid
install -Dm755 "$REPO/dummy-edid" /usr/local/bin/dummy-edid
install -Dm644 "$REPO/remoteplay-dummy-edid.service" \
    /etc/systemd/system/remoteplay-dummy-edid.service

remove_connector_units
systemctl daemon-reload
systemctl enable remoteplay-dummy-edid.service
warn_about_kernel_parameter
echo "the EDID is applied from the next boot; 'sudo dummy-edid install' applies it now"
