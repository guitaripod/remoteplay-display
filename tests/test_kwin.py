"""The real command line against a real, invisible KWin with three virtual outputs."""

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from conftest import REPO

TOOLS = ("kwin_wayland", "kscreen-doctor", "dbus-daemon", "busctl")
pytestmark = pytest.mark.skipif(not all(map(shutil.which, TOOLS)), reason="KWin is not installed")

BUS_CONFIG = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:path={path}</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*" eavesdrop="true"/>
<allow eavesdrop="true"/><allow own="*"/></policy></busconfig>"""
CONFIG = """[remoteplay]
dummy = Virtual-2
inhibit_idle = false
settle_timeout = 6
"""


def wait_for(path: Path, seconds: float = 10) -> None:
    deadline = time.monotonic() + seconds
    while not path.exists():
        assert time.monotonic() < deadline, f"{path} never appeared"
        time.sleep(0.05)


class Session:
    def __init__(self, env):
        self.env = env

    def run(self, *args, **extra):
        return subprocess.run(args, env={**self.env, **extra}, capture_output=True, text=True,
                              timeout=40, stdin=subprocess.DEVNULL)

    def rpd(self, *args, **extra):
        result = self.run(str(REPO / "remoteplay-display"), *args, **extra)
        assert result.returncode == 0, result.stderr
        return result

    def layout(self):
        outputs = json.loads(self.run("kscreen-doctor", "--json").stdout)["outputs"]
        layout = {}
        for output in outputs:
            mode = next(m for m in output["modes"] if m["id"] == output["currentModeId"])
            if output["enabled"]:
                layout[output["name"]] = (output["pos"], output["scale"], output["rotation"],
                                          output["priority"], mode["size"], mode["refreshRate"])
        return layout

    def desktops(self):
        return self.run("busctl", "--user", "get-property", "org.kde.KWin",
                        "/VirtualDesktopManager", "org.kde.KWin.VirtualDesktopManager",
                        "count").stdout.split()[-1]


@pytest.fixture(scope="module")
def session():
    with tempfile.TemporaryDirectory(prefix="rpd-") as tmp:
        root = Path(tmp)
        env = {k: v for k, v in os.environ.items()
               if k not in ("DISPLAY", "WAYLAND_DISPLAY") and not k.startswith("SUNSHINE_")}
        env.update(XDG_RUNTIME_DIR=tmp, XDG_CONFIG_HOME=f"{tmp}/config",
                   XDG_STATE_HOME=f"{tmp}/state", XDG_CACHE_HOME=f"{tmp}/cache",
                   DBUS_SESSION_BUS_ADDRESS=f"unix:path={tmp}/bus",
                   KSCREEN_BACKEND_INPROCESS="1", KWIN_WAYLAND_NO_PERMISSION_CHECKS="1", QT_QPA_PLATFORM="offscreen")
        config = root / "config/remoteplay-display/config.ini"
        config.parent.mkdir(parents=True)
        config.write_text(CONFIG)
        (root / "config/kwinrc").write_text("[NightColor]\nActive=true\n[Wayland]\nInputMethod=\n")
        (root / "bus.conf").write_text(BUS_CONFIG.format(path=root / "bus"))
        quiet = dict(env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        log = (root / "kwin.log").open("w")
        processes = [subprocess.Popen(["dbus-daemon", "--nofork", f"--config-file={root}/bus.conf"],
                                      stderr=log, **quiet)]
        try:
            wait_for(root / "bus")
            processes.append(subprocess.Popen(
                ["kwin_wayland", "--virtual", "--no-lockscreen", "--no-global-shortcuts",
                 "--output-count", "3", "--width", "1920", "--height", "1080",
                 "--socket", "rpdtest"], stderr=log, **quiet))
            wait_for(root / "rpdtest")
            env.update(WAYLAND_DISPLAY="rpdtest", QT_QPA_PLATFORM="wayland")
            live = Session(env)
            for mode in ("1280.800.90000", "1920.1200.120000"):
                live.run("kscreen-doctor", f"output.Virtual-2.addCustomMode.{mode}.reduced")
            live.run("kscreen-doctor", "output.Virtual-2.disable", "output.Virtual-0.scale.2",
                     "output.Virtual-1.rotation.right", "output.Virtual-1.position.960,0")
            yield live
        finally:
            for process in reversed(processes):
                process.kill()
                process.wait()
            log.close()


def test_a_sunshine_session_round_trips(session):
    before = session.layout()
    assert set(before) == {"Virtual-0", "Virtual-1"}
    session.rpd("on", "--owner", "sunshine", SUNSHINE_CLIENT_WIDTH="1920",
                SUNSHINE_CLIENT_HEIGHT="1200", SUNSHINE_CLIENT_FPS="120")
    streaming = session.layout()
    assert set(streaming) == {"Virtual-2"}
    assert streaming["Virtual-2"][4] == {"width": 1920, "height": 1200}
    assert session.desktops() == "2"
    session.rpd("on", "--owner", "sunshine", "--client", "1280x800@90")
    assert session.layout()["Virtual-2"][4]["width"] == 1280
    session.rpd("off", "--owner", "sunshine")
    assert session.layout() == before
    assert session.desktops() == "1"


def test_the_primary_and_an_upright_dummy_survive_a_session(session):
    session.run("kscreen-doctor", "output.Virtual-2.enable", "output.Virtual-2.rotation.left",
                "output.Virtual-1.priority.1")
    session.run("kscreen-doctor", "output.Virtual-2.disable")
    before = session.layout()
    assert before["Virtual-1"][3] == 1
    session.rpd("on")
    assert session.layout()["Virtual-2"][2] == 1
    session.rpd("off")
    assert session.layout() == before


def test_rescue_lights_every_monitor(session):
    session.rpd("on")
    session.rpd("rescue")
    assert set(session.layout()) == {"Virtual-0", "Virtual-1"}
    assert session.desktops() == "1"


@pytest.mark.skipif(not all(map(shutil.which, ("cc", "pkg-config", "wayland-scanner"))),
                    reason="the virtual output helper cannot be built")
def test_a_virtual_output_round_trips(session, tmp_path):
    subprocess.run([REPO / "build-virtual-output.sh", tmp_path / "rpd-virtual-output"], check=True)
    config = Path(session.env["XDG_CONFIG_HOME"]) / "remoteplay-display/config.ini"
    config.write_text(f"{CONFIG}virtual = true\n")
    log = Path(session.env["XDG_STATE_HOME"]) / "remoteplay-display/remoteplay-display.log"
    before = session.layout()
    try:
        for size, width in (("3840x2160@165", 3840), ("2316x1512@120", 2320)):
            switched = session.run(str(REPO / "remoteplay-display"), "on", "--client", size,
                                   XDG_BIN_HOME=str(tmp_path))
            if "Unsupported compositing type" in log.read_text():
                pytest.skip("KWin has no OpenGL here, which virtual outputs need")
            assert switched.returncode == 0, switched.stderr
            outputs = json.loads(session.run("kscreen-doctor", "--json").stdout)["outputs"]
            virtual = next(o for o in outputs if o["name"] == "Virtual-RPD")
            mode = next(m for m in virtual["modes"] if m["id"] == virtual["currentModeId"])
            assert mode["size"]["width"] == width
            assert abs(mode["refreshRate"] - float(size.split("@")[1])) < 0.02
            assert not any(o.get("enabled") for o in outputs)
        session.rpd("off", XDG_BIN_HOME=str(tmp_path))
        assert "Virtual-RPD" not in session.run("kscreen-doctor", "--json").stdout
        assert session.layout() == before
    finally:
        config.write_text(CONFIG)


@pytest.mark.parametrize("setting, paused", [("true", "true"), ("false", "false")])
def test_night_light_is_paused_for_the_session(session, setting, paused):
    pytest.importorskip("dbus")
    config = Path(session.env["XDG_CONFIG_HOME"]) / "remoteplay-display/config.ini"
    config.write_text(f"{CONFIG}pause_night_light = {setting}\n".replace("idle = false", "idle = true"))

    def inhibited():
        return session.run("busctl", "--user", "get-property", "org.kde.KWin.NightLight",
                           "/org/kde/KWin/NightLight", "org.kde.KWin.NightLight",
                           "inhibited").stdout.split()[-1]

    def settles_on(value):
        deadline = time.monotonic() + 5
        while inhibited() != value and time.monotonic() < deadline:
            time.sleep(0.1)
        return inhibited() == value

    session.rpd("on", DBUS_SYSTEM_BUS_ADDRESS="unix:path=/nonexistent")
    time.sleep(1)
    streaming = settles_on(paused)
    session.rpd("off")
    config.write_text(CONFIG)
    assert streaming
    assert settles_on("false")


PACTL = """#!/bin/sh
if [ "$1" = subscribe ]; then exec tail -n0 -F "{root}/events"; fi
cat "{root}/sinks"
"""


def test_the_daemon_follows_a_steam_session(session, tmp_path):
    """`watch` as the service runs it, with only PipeWire replaced."""
    events, sinks = tmp_path / "events", tmp_path / "sinks"
    events.write_text("")
    sinks.write_text("")
    pactl = tmp_path / "bin/pactl"
    pactl.parent.mkdir()
    pactl.write_text(PACTL.format(root=tmp_path))
    pactl.chmod(0o755)

    def set_sinks(text):
        sinks.write_text(text)
        with events.open("a") as handle:
            handle.write("Event 'new' on sink #5\n")

    def wait_for_outputs(expected):
        deadline = time.monotonic() + 10
        while set(session.layout()) != expected:
            assert time.monotonic() < deadline, f"never reached {expected}"
            time.sleep(0.2)

    before = session.layout()
    daemon = subprocess.Popen([str(REPO / "remoteplay-display"), "watch"], stderr=subprocess.DEVNULL,
                              env={**session.env, "PATH": f"{pactl.parent}:{os.environ['PATH']}"})
    try:
        time.sleep(1.5)
        set_sinks("5\tsteam-streaming-playback\tPipeWire\n")
        wait_for_outputs({"Virtual-2"})
        set_sinks("")
        wait_for_outputs(set(before))
        assert session.layout() == before
        set_sinks("5\tsteam-streaming-playback\tPipeWire\n")
        wait_for_outputs({"Virtual-2"})
        daemon.terminate()
        assert daemon.wait(timeout=20) == 0
        assert session.layout() == before, "stopping the service gives the desktop back"
    finally:
        daemon.kill()
        daemon.wait()
