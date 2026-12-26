"""The synthetic EDID, and finding the plug it belongs on."""

import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import edid_named

GOLDEN = Path(__file__).parent / "golden"
PLUG = edid_named("LINDY32118_V0", b"\x56\x6d", serial=3)
MONITOR = edid_named("LG ULTRAGEAR+", serial=7)


@pytest.mark.parametrize("ceiling", [600, 340, 160])
def test_built_in_tables_are_byte_identical_to_the_shipped_edids(dummy_edid, ceiling):
    """KWin keys its saved settings on the EDID's hash, so an accidental change resets them."""
    blob = dummy_edid.build(dummy_edid.default_modes(ceiling), ceiling)
    assert blob == (GOLDEN / f"{ceiling}.edid").read_bytes()


def decoded_refresh(descriptor: bytes) -> float:
    clock = int.from_bytes(descriptor[:2], "little") * 10_000
    htotal = descriptor[2] + descriptor[3] + ((descriptor[4] >> 4) << 8) + ((descriptor[4] & 15) << 8)
    vtotal = descriptor[5] + descriptor[6] + ((descriptor[7] >> 4) << 8) + ((descriptor[7] & 15) << 8)
    return clock / (htotal * vtotal)


@pytest.mark.parametrize("size", [(1280, 720), (1280, 800), (1920, 1080), (1920, 1200),
                                  (2316, 1512), (2560, 1440), (2560, 1600), (3840, 2160)])
def test_every_rate_a_client_can_ask_for_scans_out_exactly(dummy_edid, size):
    """The encoded descriptor, read back, must divide to a whole number of hertz."""
    built = 0
    for refresh in range(24, 166):
        try:
            mode = dummy_edid.exact_mode(*size, refresh)
        except dummy_edid.EdidError:
            continue
        built += 1
        assert decoded_refresh(mode.encode()) == refresh
        assert mode.clock_mhz <= 600
        assert mode.htotal - size[0] >= 160
        assert (mode.vtotal - size[1]) / (mode.vtotal * refresh) >= 460e-6
    assert built >= 30


@pytest.mark.skipif(not shutil.which("edid-decode"), reason="edid-decode is not installed")
@pytest.mark.parametrize("options", [
    ["--max-clock", "600"], ["--max-clock", "340"], ["--max-clock", "160"],
    ["--mode", "1280x800@90"], ["--mode", "1280x800@90", "--mode", "1920x1080@200"],
    ["--ladder", "1920x1080:120-165"]])
def test_edids_conform(dummy_edid, tmp_path, options):
    out = tmp_path / "test.edid"
    assert dummy_edid.main(["write", "--out", str(out), *options]) == 0
    result = subprocess.run(["edid-decode", "--check", str(out)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize("options", [
    ["--mode", "3840x2160@60", "--max-clock", "340"], ["--mode", "1280x800"],
    ["--ladder", "1920x1080:165-120"], ["--mode", "1280x800@60"] * 8])
def test_impossible_requests_write_nothing(dummy_edid, tmp_path, options):
    out = tmp_path / "test.edid"
    assert dummy_edid.main(["write", "--out", str(out), *options]) == 1
    assert not out.exists()


class Ports:
    """A fake /sys/class/drm and debugfs where writing an override changes the served EDID."""

    def __init__(self, module, root, monkeypatch):
        self.drm, self.debug = root / "drm", root / "dri"
        monkeypatch.setattr(module, "SYSFS_DRM", self.drm)
        monkeypatch.setattr(module, "DEBUGFS_DRI", self.debug)
        monkeypatch.setattr(module, "reprobe", self.reprobe)
        self.hardware = {}

    def add(self, name, hardware, served=None):
        port = self.drm / f"card1-{name}"
        port.mkdir(parents=True)
        (port / "status").write_text("connected")
        (port / "edid").write_bytes(served or hardware)
        override = self.debug / "1" / name
        override.mkdir(parents=True)
        (override / "edid_override").write_bytes(b"")
        self.hardware[name] = hardware

    def override(self, name):
        return (self.debug / "1" / name / "edid_override").read_bytes()

    def reprobe(self, name):
        written = self.override(name)
        served = self.hardware[name] if written == b"reset" else written
        (self.drm / f"card1-{name}" / "edid").write_bytes(served)


@pytest.fixture
def ports(dummy_edid, tmp_path, monkeypatch):
    return Ports(dummy_edid, tmp_path, monkeypatch)


@pytest.fixture
def apply(dummy_edid, tmp_path):
    (tmp_path / "plug").write_bytes(PLUG)
    synthetic = (GOLDEN / "340.edid").read_bytes()
    (tmp_path / "blob").write_bytes(synthetic)
    return lambda: dummy_edid.main(["apply", "--plug", str(tmp_path / "plug"),
                                    "--source", str(tmp_path / "blob")])


SYNTHETIC = (GOLDEN / "340.edid").read_bytes()


@pytest.mark.parametrize("plug_port, monitor_port", [("DP-2", "DP-3"), ("DP-3", "DP-2")])
def test_apply_follows_the_plug_to_any_port(ports, apply, plug_port, monitor_port):
    ports.add(plug_port, PLUG)
    ports.add(monitor_port, MONITOR)
    assert apply() == 0
    assert ports.override(plug_port) == SYNTHETIC
    assert ports.override(monitor_port) == b""


def test_apply_takes_the_edid_off_a_real_monitor(ports, apply):
    ports.add("DP-2", PLUG)
    ports.add("DP-3", MONITOR, served=SYNTHETIC)
    assert apply() == 0
    assert ports.override("DP-2") == SYNTHETIC
    assert ports.override("DP-3") == b"reset"
    assert (ports.drm / "card1-DP-3" / "edid").read_bytes() == MONITOR


def test_apply_without_the_plug_touches_no_monitor(ports, apply, capsys):
    ports.add("DP-3", MONITOR)
    assert apply() == 1
    assert ports.override("DP-3") == b""
    assert "LINDY32118_V0" in capsys.readouterr().err


def test_record_reads_the_plug_through_an_active_override(ports, dummy_edid, tmp_path, monkeypatch):
    ports.add("DP-2", PLUG, served=SYNTHETIC)
    ports.add("DP-3", MONITOR)
    monkeypatch.setattr(dummy_edid, "hardware_edids", lambda: [MONITOR, PLUG])
    out = tmp_path / "recorded"
    assert dummy_edid.main(["record", "--plug", str(out)]) == 0
    assert out.read_bytes() == PLUG


def test_record_refuses_to_guess(ports, dummy_edid, tmp_path, monkeypatch):
    ports.add("DP-2", PLUG, served=SYNTHETIC)
    ports.add("DP-3", MONITOR)
    monkeypatch.setattr(dummy_edid, "hardware_edids", lambda: [])
    assert dummy_edid.main(["record", "--plug", str(tmp_path / "recorded")]) == 1
    assert not (tmp_path / "recorded").exists()


def test_only_gpu_i2c_buses_are_read(dummy_edid, tmp_path, monkeypatch):
    """0x50 on a motherboard bus is a memory module."""
    gpu, board = tmp_path / "pci/gpu", tmp_path / "pci/smbus"
    (gpu / "drm/card1").mkdir(parents=True)
    (gpu / "i2c-6").mkdir()
    (board / "i2c-12").mkdir(parents=True)
    drm, i2c = tmp_path / "drm", tmp_path / "i2c"
    (drm / "card1").mkdir(parents=True)
    (drm / "card1/device").symlink_to(gpu)
    i2c.mkdir()
    (i2c / "i2c-6").symlink_to(gpu / "i2c-6")
    (i2c / "i2c-12").symlink_to(board / "i2c-12")
    monkeypatch.setattr(dummy_edid, "SYSFS_DRM", drm)
    monkeypatch.setattr(dummy_edid, "SYSFS_I2C", i2c)
    assert [bus.name for bus in dummy_edid.gpu_i2c_buses()] == ["i2c-6"]
