"""Sessions on a KWin virtual output, against the simulated KWin."""

import subprocess

import pytest

IPAD = (2316, 1512, 60.0)
TV = (3840, 2160, 165.0)
LANDED = (3840, 2160, 164.985)
SUNSHINE = "sink-sunshine-stereo"
MONITORS = {"DP-1", "DP-3", "DP-4"}
VIRTUAL = "Virtual-RPD"


@pytest.fixture
def cfg(rpd, monkeypatch):
    monkeypatch.setattr(rpd, "custom_mode_request",
                        lambda _width, _height, fps: (round(fps * 1000) - 15, "reduced", fps - 0.015))
    cfg = rpd.load_config()
    cfg["virtual"] = "true"
    return cfg


def test_round_trip_creates_and_removes_the_output(rpd, desktop, cfg):
    before = desktop.layout()
    assert rpd.activate(cfg, "sunshine", TV)
    assert desktop.enabled() == {VIRTUAL}
    assert desktop.outputs[VIRTUAL]["current"] == LANDED
    assert rpd.deactivate(cfg, owner="sunshine")
    assert desktop.layout() == before
    assert VIRTUAL not in desktop.outputs
    assert rpd.read_state() == {}


def test_the_virtual_output_is_never_switched_off(rpd, desktop, cfg):
    rpd.activate(cfg, "sunshine", IPAD)
    rpd.deactivate(cfg)
    assert f"output.{VIRTUAL}.disable" not in [a for call in desktop.calls for a in call]


def test_a_second_client_gets_its_own_size_on_the_same_output(rpd, desktop, cfg):
    before = desktop.layout()
    rpd.activate(cfg, "sunshine", IPAD)
    assert rpd.activate(cfg, "sunshine", TV)
    assert desktop.outputs[VIRTUAL]["current"] == LANDED
    rpd.deactivate(cfg)
    assert desktop.layout() == before


def test_an_earlier_client_does_not_change_the_rate(rpd, desktop, cfg):
    rpd.activate(cfg, "sunshine", (1920, 1080, 120.0))
    assert rpd.activate(cfg, "sunshine", (1920, 1080, 60.0))
    assert desktop.outputs[VIRTUAL]["current"][2] == 60.0


def test_a_width_kwin_rounds_still_gets_its_mode(rpd, desktop, cfg):
    rpd.activate(cfg, "sunshine", TV)
    assert rpd.activate(cfg, "sunshine", (2316, 1512, 120.0))
    assert desktop.outputs[VIRTUAL]["current"] == (2320, 1512, 119.985)


def test_the_same_client_again_adds_no_second_mode(rpd, desktop, cfg):
    for _ in range(3):
        assert rpd.activate(cfg, "sunshine", TV)
    assert desktop.outputs[VIRTUAL]["modes"].count(LANDED) == 1


@pytest.mark.parametrize("tool", ["pkill", "addCustomMode"])
def test_a_tool_that_hangs_does_not_stop_the_daemon(rpd, desktop, cfg, monkeypatch, tool):
    before = desktop.layout()

    def run_tool(*args, **options):
        if any(tool in arg for arg in args):
            raise subprocess.TimeoutExpired(args, 10)
        return desktop.run_tool(*args, **options)

    monkeypatch.setattr(rpd, "run_tool", run_tool)
    assert rpd.activate(cfg, "sunshine", TV)
    assert desktop.enabled() == {VIRTUAL}
    assert rpd.deactivate(cfg)
    assert {n: o for n, o in desktop.layout().items() if n != VIRTUAL} == before


def test_a_helper_that_fails_leaves_the_desktop_alone(rpd, desktop, cfg):
    before = desktop.layout()
    desktop.helper_works = False
    assert not rpd.activate(cfg, "sunshine", IPAD)
    assert desktop.layout() == before
    assert rpd.read_state() == {}


def test_an_output_that_never_lights_gives_the_desktop_back(rpd, desktop, cfg):
    before = desktop.layout()
    desktop.refused.update({(2320, 1512, 60.0), (2320, 1512, 59.985)})
    assert not rpd.activate(cfg, "sunshine", IPAD)
    assert desktop.layout() == before
    assert VIRTUAL not in desktop.outputs


def test_it_stays_until_a_monitor_is_back(rpd, desktop, cfg):
    before = desktop.layout()
    watcher = rpd.Watcher(cfg)
    rpd.activate(cfg, "sunshine", IPAD)
    watcher.check()
    desktop.unplug(*MONITORS)
    assert not rpd.deactivate(cfg)
    assert desktop.enabled() == {VIRTUAL}
    desktop.plug(*MONITORS, enabled=False)
    watcher.check()
    assert desktop.layout() == before
    assert VIRTUAL not in desktop.outputs


def test_disconnect_removes_it_and_resume_creates_it_again(rpd, desktop, cfg):
    before = desktop.layout()
    watcher = rpd.Watcher(cfg)
    rpd.activate(cfg, "sunshine", TV)
    desktop.sinks = [SUNSHINE]
    watcher.check()
    desktop.sinks = []
    watcher.check()
    assert desktop.layout() == before
    assert VIRTUAL not in desktop.outputs
    desktop.sinks = [SUNSHINE]
    watcher.check()
    assert desktop.enabled() == {VIRTUAL}
    assert desktop.outputs[VIRTUAL]["current"] == LANDED


def test_a_session_undone_by_hand_does_not_block_the_next_one(rpd, desktop, cfg):
    rpd.activate(cfg, "sunshine", IPAD)
    del desktop.outputs[VIRTUAL]
    desktop.outputs["DP-1"]["enabled"] = True
    now = desktop.layout()
    assert rpd.activate(cfg, "sunshine", TV)
    rpd.deactivate(cfg)
    assert desktop.layout() == now


def test_rescue_removes_the_output(rpd, desktop, cfg):
    rpd.activate(cfg, "sunshine", IPAD)
    cfg["virtual"] = "false"
    assert rpd.cmd_rescue(cfg, None) == 0
    assert desktop.enabled() >= MONITORS
    assert VIRTUAL not in desktop.outputs


@pytest.mark.parametrize("mode, hint, expected", [
    ("auto", TV, TV),
    ("auto", (2316, 1512, 120.0), (2320, 1512, 120.0)),
    ("auto", (1920, 1080, 0.0), (1920, 1080, 60.0)),
    ("auto", (1280, 800, 90.0), (1920, 1200, 90.0)),
    ("auto", None, (1920, 1080, 120.0)),
    ("2560x1440@120", TV, (2560, 1440, 120.0)),
    ("1280x720@60", TV, (1280, 720, 60.0))])
def test_the_size_follows_the_client(rpd, cfg, mode, hint, expected):
    cfg["mode"] = mode
    assert rpd.virtual_geometry(cfg, hint) == expected


def test_doctor_wants_kwin_capture(rpd, cfg, monkeypatch, tmp_path):
    monkeypatch.setattr(rpd, "CONFIG_HOME", tmp_path)
    conf = tmp_path / "sunshine/sunshine.conf"
    conf.parent.mkdir()
    conf.write_text("global_prep_cmd = remoteplay-display\n")
    assert "capture = kwin" in rpd.sunshine_integration_status(VIRTUAL, virtual=True)
    assert "WARNING" not in rpd.sunshine_integration_status("DP-2")
    conf.write_text("global_prep_cmd = remoteplay-display\ncapture=kwin\n")
    assert "WARNING" not in rpd.sunshine_integration_status(VIRTUAL, virtual=True)


def test_custom_modes_land_on_the_clients_rate(rpd):
    mhz, blanking, rate = rpd.custom_mode_request(3840, 2160, 165.0)
    assert mhz != 165000, "libxcvt was not used"
    assert blanking in ("reduced", "full")
    assert abs(rate - 165) < 0.01
