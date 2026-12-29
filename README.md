# remoteplay-display

[![test](https://github.com/guitaripod/remoteplay-display/actions/workflows/test.yml/badge.svg)](https://github.com/guitaripod/remoteplay-display/actions/workflows/test.yml)

Stream games from a KDE Plasma desktop at the client's resolution and refresh rate, not your monitor's.

When a Steam Remote Play or Sunshine session starts, every monitor goes dark and a dummy plug becomes the only display, in the mode that best fits the device you are playing on. When the session ends, your desktop comes back exactly as it was: modes, positions, scales, rotation and priorities.

```
             desktop                          streaming to a Steam Deck
  DP-1  3840x2160 @ 144   on                  DP-1                    off
  DP-3  3840x2160 @ 144   on      ------>     DP-3                    off
  DP-4  3840x2160 @ 165   on      <------     DP-4                    off
  DP-2  dummy plug        off                 DP-2  1920x1200 @ 90    on
```

I wrote it because a game streamed to a Steam Deck otherwise renders at the monitor's 4K and is scaled down to 1280x800, which wastes most of the GPU and encoder work. A 144 Hz monitor also cannot feed a 90 fps stream evenly, so motion judders at any bitrate. And switching a monitor off mid-game makes KWin rearrange the desktop under the game.

## Install

You need KDE Plasma 6 on Wayland, PipeWire, Python 3.11 or newer, and an HDMI or DisplayPort dummy plug or a [virtual output](#virtual-output).

```sh
git clone https://github.com/guitaripod/remoteplay-display
cd remoteplay-display
./install.sh
```

This links the commands into `~/.local/bin`, starts a user service and runs `remoteplay-display doctor`, which lists your displays:

```
connectors:
  DP-1       connected     edid='LG TV SSCR2'
  DP-2       connected     edid='LINDY32118_V0'
```

Then tell it which one is the plug, unless you use a virtual output. There are two ways:

- **Give the plug better modes (recommended).** Follow [Dummy EDID](#dummy-edid). The plug is then found automatically, whichever port it is on.
- **Use the plug as it is.** Set `dummy = edid:LINDY32118_V0` in `~/.config/remoteplay-display/config.ini` and restart the service with `systemctl --user restart remoteplay-display`.

Steam Remote Play needs nothing more. Sunshine needs one line, below. `./install.sh --uninstall` removes everything except your settings.

## Sunshine and Moonlight

Add this to `~/.config/sunshine/sunshine.conf`, with your own home directory, and restart Sunshine:

```
global_prep_cmd = [{"do":"/home/you/.local/bin/remoteplay-display on --owner sunshine --best-effort","undo":"/home/you/.local/bin/remoteplay-display off --owner sunshine"}]
```

Sunshine passes the client's resolution, frame rate and HDR setting along, so each Moonlight device gets its own mode. Leave `output_name` unset: the dummy is the only display by the time capture starts.

If you disconnect without quitting the game, the desktop comes back, and resuming from Moonlight switches to the dummy again. If the dummy will not light, `--best-effort` lets the session stream your normal desktop instead of failing.

Two helpers for Sunshine's app list and Steam's launch options:

- `steam-app-launch 2322010` starts a Steam game and waits until it exits, so quitting the game ends the session. It also helps with games that only listen to the first controller they see, such as God of War Ragnarök, because Sunshine's controller exists before the game starts.
- `rpd-stream-x11 %command%` runs a native Wayland game under XWayland during a Sunshine session only. Without it Steam cannot see that the game has focus, so the controller opens the Steam overlay but cannot move in it. On an SDR stream it also starts Proton games without Wayland and HDR, which draw nothing there. Use the full path in launch options.

Keep an app's own undo commands short-lived. Sunshine runs them one after another, so a bare `steam steam://close/bigpicture` that starts Steam blocks everything after it. This works:

```
sh -c "pgrep -x steam >/dev/null && setsid -f steam steam://close/bigpicture; exit 0"
```

## Commands

| command | what it does |
| --- | --- |
| `remoteplay-display status` | session, owner and display layout |
| `remoteplay-display on` | switch to the dummy; `--client 1280x800@90` picks the mode for that device |
| `remoteplay-display off` | bring the desktop back |
| `remoteplay-display toggle` | whichever of the two applies |
| `remoteplay-display rescue` | light every monitor, ignoring anything saved |
| `remoteplay-display doctor` | check the setup and name what is wrong |

If you are ever left with dark monitors, run `rescue` over SSH. The shell needs `WAYLAND_DISPLAY` set, usually to `wayland-0` or `wayland-1`.

## Settings

`~/.config/remoteplay-display/config.ini`. Restart the service after a change.

| key | default | meaning |
| --- | --- | --- |
| `dummy` | `auto` | `auto` finds the plug by the EDID below; `edid:NAME` by its own EDID name; or a connector such as `DP-2` |
| `ignore` | *(empty)* | outputs that are never switched, saved or rescued, such as a KVM: connectors or `edid:NAME`, separated by commas |
| `virtual` | `false` | stream from a [virtual output](#virtual-output) instead of a plug; `dummy` is not used then |
| `mode` | `auto` | `auto`, or one mode to always use, such as `1920x1080@120` |
| `min_mode` | `1920x1080` | prefer modes at least this large; frame rate and aspect ratio still come first |
| `fallback_mode` | `1920x1080@120` | used when the client's screen is unknown |
| `hdr` | `auto` | `auto` follows Moonlight's HDR switch, or `true` / `false` |
| `auto` | `true` | react to Steam Remote Play sessions |
| `inhibit_idle` | `true` | keep the computer awake during a session |
| `pause_night_light` | `true` | pause Plasma's Night Light during a session; needs `python-dbus` |
| `scratch_desktop` | `true` | stream on an empty virtual desktop, so your own windows stay out of the picture |
| `scratch_desktop_name` | `Streaming` | what that desktop is called |
| `steam_log` | `~/.steam/steam/logs/streaming_log.txt` | where Steam writes the client's screen size |
| `capture_hint_max_age` | `120` | seconds before that size is considered old |
| `settle_timeout` | `10.0` | seconds to wait for KWin to apply a layout |
| `rescue_max_refresh` | `0` | the fastest rate `rescue` may pick, such as `120`, for a graphics card that cannot light every monitor at full speed; `0` is no limit |

Connector names follow the order displays come up in, so a reboot or a new cable can give the plug's name to a real monitor. That is why the first two forms of `dummy` are better than the third.

## Virtual output

KWin can create a display that needs no plug. With `virtual = true` each session gets one made for the client's size and refresh rate, such as 3840x2160@165 for a television, and it is removed when the desktop is back.

It needs Plasma 6.6 or newer; I only tested it on 6.8. `install.sh` builds the small helper that holds the display. That needs a C compiler, `wayland-scanner` and the Wayland client headers (`wayland-devel` on Fedora). It also writes a `.desktop` file, because KWin only lets programs named in one create displays. Run it again if you installed those packages later.

In `sunshine.conf`, set:

```
capture = kwin
```

The portal asks again for every new display, and this one is made anew for a session.

Sunshine refuses a client when the computer has no screen at all. While no monitor is connected, the service therefore keeps a virtual output ready. It appears within a minute and goes a few seconds after a monitor is back.

- **No HDR yet.** As of Plasma 6.8, virtual outputs are SDR only. HDR screen capture is planned for Plasma 6.9.
- **Rates can be slightly off.** KWin calculates the timings itself. The tool asks for the rate that lands closest, so 165 Hz at 4K comes out within a few mHz.

## Dummy EDID

A dummy plug offers whatever modes its EDID lists, and those imitate a generic monitor. Nothing receives the picture, so the EDID can be replaced with one that lists what your devices need:

```sh
sudo ./install-edid.sh DP-2        # the plug's connector, from `doctor`
```

The plug is remembered by its own EDID. At every boot, before the desktop starts, a system service finds the port it is on and applies the new one there, so it does not land on a real monitor. Reboot once to start using it.

If you set `drm.edid_firmware=` on the kernel command line for this, remove it. It names a port, not a plug.

### How much the plug can carry

An HDMI plug takes modes up to 600 MHz of pixel clock. A DisplayPort plug negotiates a link, and every mode above that link's speed is dropped without a message, which can leave only 640x480. My two DisplayPort plugs carry 160 MHz and 340 MHz, and neither matched its packaging.

Pass the limit as the second argument and the mode list is chosen to fit:

| limit | modes |
| --- | --- |
| above 340, or not given | 2400x1500@144, 2560x1600@120, 3840x2160@60, 2560x1440@120, 1920x1200@144, 1920x1200@89, 1920x1080@120 |
| 161 to 340 | 1920x1200@90, 2316x1512@60, 1920x1200@120, 1280x800@90, 1280x800@120 |
| 160 | 1920x1200@60, 1920x1080@60, 2560x1600@30, 2560x1440@30, 1680x1050@75, 1280x800@120, 1280x720@120 |

If the limit is lower than a listed mode needs, the script says so and changes nothing. You can also choose up to seven modes yourself:

```sh
sudo ./install-edid.sh DP-2 340 --mode 1920x1080@120 --mode 1280x800@90
```

To measure the limit, install a ladder of one resolution at rising rates and see how far it gets. This rearranges your displays while it runs:

```sh
./dummy-edid show --ladder 1920x1080:60-165
./dummy-edid write --ladder 1920x1080:60-165 --out ladder.edid
sudo ./dummy-edid install --connector DP-2 --source ladder.edid
sudo ./dummy-edid clear --connector DP-2
```

`install` prints the modes that survived. If five of the seven 1920x1080 lines are left, the clock `show` gives for the fifth one is your limit.

### Exact refresh rates

Sunshine samples the display on its own timer, so a mode that runs at 89.91 Hz drops a frame every 11 seconds in a 90 fps stream. Standard timing formulas produce such rates all the time. Every mode here has blanking chosen so the rate is a whole number once it is encoded.

## How it works

**Noticing a session.** Steam loads a PipeWire sink called `steam-streaming-playback` for exactly as long as it streams. The service waits for that, and reads the client's screen size from Steam's log. At idle it does one check a minute, or one every few seconds while a virtual output waits for a monitor. Sunshine calls the tool itself.

**Choosing a mode.** In order: can it feed the client's frame rate, how close is the aspect ratio, does the refresh rate divide evenly by the frame rate, is it at least `min_mode`, does it cover the client's resolution, how close is the pixel count, and last the highest refresh rate. Frame rate comes before resolution because you notice 60 against 90 fps at once, and scaling 1200p down to 800p hardly at all.

**Switching.** The whole layout changes in one step, and then the tool checks that the dummy really is the only display and runs the size and rate it was asked for. If not, it tries the next best mode, three at most, and then gives the desktop back.

**Restoring.** The saved layout is kept until the desktop is confirmed back. If the monitors are switched off or KWin does not answer, the service tries again when a monitor returns and every 30 seconds. Monitors are matched by EDID, so a moved cable does not mix them up. After a crash or power cut, the next login restores the desktop.

**During a session.** If a monitor loses and regains its link and KWin turns it on, it goes dark again. A monitor you turn on yourself is left alone.

**Several users of the dummy.** Each session has an owner: `auto` for Steam, `sunshine`, or `manual`. `off --owner NAME` only ends that owner's session. A plain `off` ends any.

## gamescope

A Steam launch option is fixed, but the display is not. `rpd-gamescope` replaces `gamescope` and fills in the size, refresh rate and HDR flag of the display that is live when the game starts:

```
MANGOHUD_CONFIG=full /home/you/.local/bin/rpd-gamescope --mangoapp -- %command%
```

`RPD_NO_HDR=1` keeps one game in SDR. `./retarget-launch-options` shows which of your existing launch options would change, and `--apply` changes them while Steam is closed.

## Known limits

- **Steam cannot capture the desktop on KDE Wayland, only games.** Connecting to browse your library gives a black screen. Use Sunshine for that.
- **Leave `-pipewire` out of Steam's launch options.** On Plasma it [puts old frames into the stream](https://github.com/ValveSoftware/steam-for-linux/issues/13348).
- **Some emulators cannot be captured by Steam** and fail with `k_ECaptureFailedReasonPipewireRequired`. Use Sunshine.
- **A game with a saved resolution keeps it.** If the stream shows a zoomed-in corner, set the game's own resolution to the dummy's while you are streaming.
- **Virtual pointers can look like gamepads.** If a menu scrolls but nothing can be selected, install `99-rpd-not-joysticks.rules`; the commands are in the file.

## Tests

```sh
python3 -m pytest tests
```

Most tests run against a simulated desktop. `tests/test_kwin.py` starts a real KWin with three virtual displays that you never see, and runs whole sessions on it.

## License

[GPL-3.0](LICENSE)
