// Create a KWin virtual output and hold it until this process is killed.
//
// KWin keeps a virtual output alive exactly as long as the screencast stream that created
// it, so this process is the output's lifetime. Nothing consumes the stream's own PipeWire
// node; the capture tool records the output like any other monitor.
//
// KWin only exposes zkde_screencast_unstable_v1 to executables named by a .desktop file
// with X-KDE-Wayland-Interfaces, which install.sh writes; no portal dialog is involved.

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wayland-client.h>

#include "zkde-screencast-unstable-v1-client-protocol.h"

static struct zkde_screencast_unstable_v1 *screencast;
static int closed;

static void on_global(void *data, struct wl_registry *registry, uint32_t name,
                      const char *interface, uint32_t version)
{
    (void)data;
    if (strcmp(interface, zkde_screencast_unstable_v1_interface.name) == 0 && version >= 2)
        screencast = wl_registry_bind(registry, name, &zkde_screencast_unstable_v1_interface,
                                      version < 6 ? version : 6);
}

static void on_global_remove(void *data, struct wl_registry *registry, uint32_t name)
{
    (void)data, (void)registry, (void)name;
}

static const struct wl_registry_listener registry_listener = {on_global, on_global_remove};

static void on_closed(void *data, struct zkde_screencast_stream_unstable_v1 *stream)
{
    (void)data, (void)stream;
    fprintf(stderr, "rpd-virtual-output: stream closed by KWin\n");
    closed = 1;
}

static void on_created(void *data, struct zkde_screencast_stream_unstable_v1 *stream,
                       uint32_t node)
{
    (void)data, (void)stream, (void)node;
}

// KWin creates the output first and only then looks it up to stream it. If its saved
// layout for the current set of outputs has the virtual output disabled, the lookup fails
// and this fires, but the output itself still exists, disabled, for as long as this
// client holds the stream. Exiting would remove it; staying lets the caller enable it,
// which also makes KWin save that layout with the output enabled.
static void on_failed(void *data, struct zkde_screencast_stream_unstable_v1 *stream,
                      const char *error)
{
    (void)data, (void)stream;
    fprintf(stderr, "rpd-virtual-output: KWin could not stream the output (%s); "
                    "holding it so it can be enabled\n", error);
}

static void on_serial(void *data, struct zkde_screencast_stream_unstable_v1 *stream,
                      uint32_t hi, uint32_t lo)
{
    (void)data, (void)stream, (void)hi, (void)lo;
}

static const struct zkde_screencast_stream_unstable_v1_listener stream_listener = {
    on_closed, on_created, on_failed, on_serial,
};

int main(int argc, char **argv)
{
    if (argc != 4) {
        fprintf(stderr, "usage: %s NAME WIDTH HEIGHT\n", argv[0]);
        return 2;
    }
    const char *name = argv[1];
    int width = atoi(argv[2]), height = atoi(argv[3]);
    if (width <= 0 || height <= 0) {
        fprintf(stderr, "rpd-virtual-output: bad size %sx%s\n", argv[2], argv[3]);
        return 2;
    }

    struct wl_display *display = wl_display_connect(NULL);
    if (!display) {
        fprintf(stderr, "rpd-virtual-output: cannot connect to the Wayland display\n");
        return 1;
    }
    struct wl_registry *registry = wl_display_get_registry(display);
    wl_registry_add_listener(registry, &registry_listener, NULL);
    wl_display_roundtrip(display);
    if (!screencast) {
        fprintf(stderr, "rpd-virtual-output: zkde_screencast_unstable_v1 not offered; "
                        "is the .desktop permission file installed for this binary?\n");
        return 1;
    }

    struct zkde_screencast_stream_unstable_v1 *stream = zkde_screencast_unstable_v1_stream_virtual_output(
        screencast, name, width, height, wl_fixed_from_int(1),
        ZKDE_SCREENCAST_UNSTABLE_V1_POINTER_EMBEDDED);
    zkde_screencast_stream_unstable_v1_add_listener(stream, &stream_listener, NULL);

    while (!closed && wl_display_dispatch(display) >= 0)
        ;
    return 1;
}
