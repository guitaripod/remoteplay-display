"""Shared fixtures: the two scripts as modules, and a desktop that behaves like KWin."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True


def load_script(name: str):
    loader = SourceFileLoader(name.replace("-", "_"), str(REPO / name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


def edid_named(name: str, vendor: bytes = b"\x1e\x6d", serial: int = 1) -> bytes:
    block = bytearray(128)
    block[0:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    block[8:10] = vendor
    block[12:16] = serial.to_bytes(4, "little")
    block[108:126] = b"\x00\x00\x00\xfc\x00" + (name + "\n").encode().ljust(13)[:13]
    return bytes(block)


class Desktop:
    """An in-memory KWin, PipeWire and sysfs that answers the tools the script calls.

    It keeps the behaviour that has caused real faults: mode ids are renumbered on every change,
    a refused mode leaves the output dark, and a monitor without a link has no EDID.
    """

    def __init__(self, drm_root: Path) -> None:
        self.drm_root = drm_root
        self.outputs: dict[str, dict] = {}
        self.sinks: list[str] = []
        self.refused: set[tuple] = set()
        self.wrong_rate: dict[tuple, tuple] = {}
        self.ignore_applies = 0
        self.pipewire_up = True
        self.kwin_up = True
        self.calls: list[tuple] = []
        self.desktops = [("1" * 36, "Desktop 1")]
        self.current_desktop = "1" * 36
        self.generation = 0
        self.inhibitors: set[int] = set()
        self.helper_works = True

    def add(self, name, modes, edid, enabled=True, pos=(0, 0), scale=1, rotation=1, hdr=None,
            wcg=None):
        self.outputs[name] = dict(modes=list(modes), current=modes[0], enabled=enabled, pos=pos,
                                  scale=scale, rotation=rotation, priority=len(self.outputs) + 1,
                                  connected=True, edid=edid, hdr=hdr,
                                  wcg=hdr if wcg is None else wcg)
        self._write_sysfs(name)

    def _write_sysfs(self, name):
        output = self.outputs[name]
        port = self.drm_root / f"card1-{name}"
        port.mkdir(parents=True, exist_ok=True)
        (port / "status").write_text("connected" if output["connected"] else "disconnected")
        (port / "edid").write_bytes(output["edid"] if output["connected"] else b"")

    def unplug(self, *names):
        for name in names:
            self.outputs[name].update(connected=False, enabled=False)
            self._write_sysfs(name)

    def plug(self, *names, enabled=True):
        for name in names:
            self.outputs[name].update(connected=True, enabled=enabled)
            self._write_sysfs(name)

    def swap_ports(self, a, b):
        self.outputs[a], self.outputs[b] = self.outputs[b], self.outputs[a]
        self._write_sysfs(a)
        self._write_sysfs(b)

    def enabled(self) -> set[str]:
        return {n for n, o in self.outputs.items() if o["enabled"]}

    def layout(self) -> dict:
        keys = ("current", "enabled", "pos", "scale", "rotation", "priority")
        return {n: {k: o[k] for k in keys} for n, o in self.outputs.items() if o["enabled"]}

    def _mode_ids(self) -> dict[str, tuple[str, tuple]]:
        ids, number = {}, self.generation * 100
        for name, output in self.outputs.items():
            for mode in output["modes"] if output["connected"] else []:
                number += 1
                ids[str(number)] = (name, mode)
        return ids

    def run_tool(self, *args, timeout=10):
        self.calls.append(args)
        handler = {"kscreen-doctor": self._kscreen, "pactl": self._pactl,
                   "busctl": self._busctl, "pkill": self._pkill}.get(args[0])
        code, out = handler(args[1:]) if handler else (0, "")
        return subprocess.CompletedProcess(args, code, out, "" if code == 0 else "failed")

    def start_virtual_helper(self, width, height):
        """KWin adds the output at 60 Hz, with no EDID, and shuffles the priorities of the others."""
        if not self.helper_works:
            return SimpleNamespace(poll=lambda: 1)
        for output in self.outputs.values():
            output["priority"] += 1
        self.outputs["Virtual-RPD"] = dict(modes=[(width, height, 60.0)],
                                           current=(width, height, 60.0),
                                           enabled=True, pos=(0, 0), scale=1, rotation=1,
                                           priority=1, connected=True, edid=b"", hdr=None,
                                           wcg=None)
        return SimpleNamespace(poll=lambda: None)

    def _pkill(self, args):
        """The virtual output goes with its helper; KWin must have a monitor lit by then."""
        assert args[0] == "-KILL", "a helper that inherited a blocked SIGTERM would stay"
        if self.outputs.pop("Virtual-RPD", None):
            assert self.enabled(), "the last lit output was removed"
        return 0, ""

    def _pactl(self, _args):
        if not self.pipewire_up:
            return 1, ""
        return 0, "".join(f"{i}\t{name}\tPipeWire\n" for i, name in enumerate(self.sinks))

    def _kscreen(self, args):
        if not self.kwin_up:
            return 1, ""
        if args == ("--json",):
            return 0, json.dumps({"outputs": [self._describe(n) for n, o in self.outputs.items()
                                                     if o["connected"]]})
        if self.ignore_applies:
            self.ignore_applies -= 1
            return 0, ""
        ids = self._mode_ids()
        for arg in args:
            _, name, key, *value = arg.split(".", 3)
            if key == "addCustomMode":
                width, height, mhz, _blanking = value[0].split(".")
                self.outputs[name]["modes"].append((int(width) // 8 * 8, int(height), int(mhz) / 1000))
                continue
            self._set(self.outputs[name], name, key, value[0] if value else "", ids)
        self.generation += 1
        return 0, ""

    def _set(self, output, name, key, value, ids):
        if key in ("enable", "disable"):
            output["enabled"] = key == "enable" and output["connected"] \
                and output["current"] not in self.refused
        elif key == "mode":
            owner, mode = ids[value]
            assert owner == name, f"mode id {value} belongs to {owner}, not {name}"
            output["current"] = self.wrong_rate.get(mode, mode)
        elif key == "position":
            output["pos"] = tuple(map(int, value.split(",")))
        elif key == "scale":
            output["scale"] = float(value)
        elif key == "priority":
            output["priority"] = int(value)
        elif key == "rotation":
            output["rotation"] = {"none": 1, "left": 2, "inverted": 4, "right": 8}[value]
        else:
            assert key in ("hdr", "wcg"), f"unknown setting {key}"
            assert output[key] is not None, f"{name} has no {key}"
            output[key] = value == "enable"

    def _describe(self, name):
        output = self.outputs[name]
        modes = {mode: i for i, (owner, mode) in self._mode_ids().items() if owner == name}
        described = dict(
            name=name, connected=output["connected"], enabled=output["enabled"],
            priority=output["priority"], pos=dict(zip("xy", output["pos"])),
            scale=output["scale"], rotation=output["rotation"],
            currentModeId=modes.get(output["current"], ""),
            modes=[dict(id=i, size=dict(width=m[0], height=m[1]), refreshRate=m[2])
                   for m, i in modes.items()])
        if name == "Virtual-RPD" and output["enabled"]:
            del described["enabled"]
        for key in ("hdr", "wcg"):
            if output[key] is not None:
                described[key] = output[key]
        return described

    def _busctl(self, args):
        if "createDesktop" in args:
            self.desktops.append((f"{len(self.calls):036d}", args[-1]))
        elif "removeDesktop" in args:
            self.desktops = [d for d in self.desktops if d[0] != args[-1]]
        elif "set-property" in args:
            self.current_desktop = args[-1]
        elif args[-1] == "current":
            return 0, f's "{self.current_desktop}"'
        elif args[-1] == "count":
            return 0, f"u {len(self.desktops)}"
        elif args[-1] == "desktops":
            return 0, "a(uss) " + " ".join(f'{i} "{d}" "{n}"'
                                           for i, (d, n) in enumerate(self.desktops))
        return 0, ""


DUMMY_MODES = [(1920, 1200, 90.0), (2316, 1512, 60.0), (1920, 1200, 120.0), (1280, 800, 90.0),
               (1280, 800, 120.0), (640, 480, 59.94)]


@pytest.fixture
def rpd(tmp_path, monkeypatch):
    """The script with its state in a temp dir, a virtual clock and no real processes."""
    module = load_script("remoteplay-display")
    for name in ("STATE_DIR", "STATE_PATH", "LOCK_PATH", "LOG_PATH", "CONFIG_PATH"):
        monkeypatch.setattr(module, name, tmp_path / name.lower())
    module.STATE_DIR.mkdir()
    monkeypatch.setattr(module, "DRM_ROOT", tmp_path / "drm")
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(module, "time", SimpleNamespace(
        monotonic=lambda: clock.now,
        sleep=lambda seconds: setattr(clock, "now", clock.now + seconds)))
    module.clock = clock
    for name in ("WIDTH", "HEIGHT", "FPS", "HDR"):
        monkeypatch.delenv(f"SUNSHINE_CLIENT_{name}", raising=False)
    return module


@pytest.fixture
def desktop(rpd, tmp_path, monkeypatch):
    """Three real monitors and a dummy that carries the synthetic EDID."""
    desk = Desktop(tmp_path / "drm")
    desk.add("DP-1", [(3840, 2160, 143.99), (3840, 2160, 60.0)], edid_named("LG TV"),
             pos=(2160, 1837))
    desk.add("DP-2", DUMMY_MODES, edid_named("RPD Dummy", b"\x4a\x04"), enabled=False, hdr=False)
    desk.add("DP-3", [(3840, 2160, 144.05)], edid_named("LG ULTRAGEAR+", serial=7),
             pos=(6000, 2760), scale=2)
    desk.add("DP-4", [(3840, 2160, 165.0), (3840, 2160, 60.0)], edid_named("Odyssey Ark"),
             rotation=8)
    monkeypatch.setattr(rpd, "run_tool", desk.run_tool)
    monkeypatch.setattr(rpd, "start_virtual_helper", desk.start_virtual_helper)
    monkeypatch.setattr(rpd, "start_inhibitor", lambda _cfg: desk.inhibitors.add(4242) or 4242)
    monkeypatch.setattr(rpd, "stop_inhibitor", desk.inhibitors.discard)
    monkeypatch.setattr(rpd, "_is_inhibitor", lambda pid: pid in desk.inhibitors)
    return desk


@pytest.fixture
def cfg(rpd):
    return rpd.load_config()


@pytest.fixture
def dummy_edid():
    return load_script("dummy-edid")
