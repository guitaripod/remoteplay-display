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


def test_without_monitors_a_screen_waits_for_sunshine(rpd, desktop, cfg):
    watcher = rpd.Watcher(cfg)
    watcher.check()
    assert VIRTUAL not in desktop.outputs
    desktop.unplug("DP-2", *MONITORS)
    watcher.check()
    assert desktop.enabled() == {VIRTUAL}
    assert rpd.read_state() == {}
    desktop.plug(*MONITORS)
    watcher.check()
    assert desktop.enabled() == MONITORS
    assert VIRTUAL not in desktop.outputs


def test_that_screen_outlives_disconnect_and_quit(rpd, desktop, cfg):
    watcher = rpd.Watcher(cfg)
    desktop.unplug("DP-2", *MONITORS)
    watcher.check()
    rpd.activate(cfg, "sunshine", TV)
    for desktop.sinks in ([SUNSHINE], [], [SUNSHINE]):
        watcher.check()
        assert desktop.enabled() == {VIRTUAL}
    assert desktop.outputs[VIRTUAL]["current"] == LANDED
    assert rpd.deactivate(cfg, owner="sunshine")
    assert desktop.enabled() == {VIRTUAL}
    assert rpd.read_state() == {}


def test_a_monitor_that_returns_switched_off_is_lit_first(rpd, desktop, cfg):
    watcher = rpd.Watcher(cfg)
    desktop.unplug("DP-2", *MONITORS)
    watcher.check()
    desktop.plug(*MONITORS, enabled=False)
    watcher.check()
    assert desktop.enabled() >= MONITORS
    assert VIRTUAL not in desktop.outputs


def test_a_monitor_kwin_lists_late_is_noticed_on_the_next_tick(rpd, desktop, cfg):
    watcher = rpd.Watcher(cfg)
    desktop.unplug("DP-2", *MONITORS)
    watcher.check()
    desktop.plug(*MONITORS)
    desktop.kwin_up = False
    watcher.check()
    desktop.kwin_up = True
    rpd.clock.now += rpd.SESSION_TICK
    watcher.check()
    assert VIRTUAL not in desktop.outputs


def test_monitors_that_flap_leave_no_long_gap(rpd, desktop, cfg):
    watcher = rpd.Watcher(cfg)
    watcher.check()
    assert watcher.tick() == rpd.IDLE_TICK
    for _ in range(3):
        desktop.unplug("DP-2", *MONITORS)
        watcher.check()
        assert desktop.enabled() == {VIRTUAL}
        desktop.plug(*MONITORS)
        rpd.clock.now += watcher.tick()
        watcher.check()
        assert VIRTUAL not in desktop.outputs
        assert watcher.tick() == rpd.SESSION_TICK
        rpd.clock.now += rpd.SESSION_TICK
    rpd.clock.now += rpd.IDLE_TICK
    assert watcher.tick() == rpd.IDLE_TICK


def test_a_long_wait_still_notices_a_monitor_quickly(rpd, desktop, cfg):
    watcher = rpd.Watcher(cfg)
    desktop.unplug("DP-2", *MONITORS)
    for _ in range(40):
        watcher.check()
        assert watcher.tick() == rpd.SESSION_TICK
        rpd.clock.now += watcher.tick()


def test_a_crash_without_monitors_still_leaves_a_screen(rpd, desktop, cfg):
    before = desktop.enabled()
    rpd.activate(cfg, "sunshine", TV)
    del desktop.outputs[VIRTUAL]
    desktop.unplug("DP-2", *MONITORS)
    assert not rpd.deactivate(cfg)
    watcher = rpd.Watcher(cfg)
    watcher.check()
    assert desktop.enabled() == {VIRTUAL}
    assert rpd.activate(cfg, "sunshine", TV)
    assert not rpd.deactivate(cfg)
    desktop.plug("DP-2", *MONITORS, enabled=False)
    watcher.check()
    assert desktop.enabled() == before
    assert VIRTUAL not in desktop.outputs
    assert rpd.read_state() == {}


def test_an_ignored_monitor_is_a_screen_too(rpd, desktop, cfg, monkeypatch):
    monkeypatch.setattr(rpd, "ignored_specs", ["DP-1"])
    watcher = rpd.Watcher(cfg)
    desktop.unplug("DP-2", *MONITORS)
    watcher.check()
    assert VIRTUAL in desktop.outputs
    desktop.plug("DP-1")
    watcher.check()
    assert desktop.enabled() == {"DP-1"}


def test_a_session_that_just_started_is_left_alone(rpd, desktop, cfg):
    rpd.activate(cfg, "sunshine", TV)
    assert not rpd.keep_a_screen(cfg)
    assert desktop.enabled() == {VIRTUAL}


def test_the_screen_stays_when_no_monitor_lights(rpd, desktop, cfg):
    desktop.unplug("DP-2", *MONITORS)
    assert rpd.keep_a_screen(cfg)
    desktop.refused.update(mode for output in desktop.outputs.values() for mode in output["modes"])
    desktop.plug(*MONITORS, enabled=False)
    assert rpd.keep_a_screen(cfg)
    assert VIRTUAL in desktop.outputs


def test_a_failed_first_look_is_repeated_soon(rpd, desktop, cfg):
    watcher = rpd.Watcher(cfg)
    watcher.check()
    desktop.unplug("DP-2", *MONITORS)
    desktop.kwin_up = False
    watcher.check()
    assert watcher.tick() == rpd.SESSION_TICK


def test_a_failed_restore_is_tried_again_at_once(rpd, desktop, cfg):
    before = desktop.enabled()
    watcher = rpd.Watcher(cfg)
    watcher.check()
    rpd.activate(cfg, "sunshine", TV)
    watcher.check()
    desktop.ignore_applies = 2
    assert not rpd.deactivate(cfg)
    assert watcher.retry_at == 0
    watcher.check()
    assert desktop.enabled() == before


def test_another_monitor_after_a_crash_takes_over(rpd, desktop, cfg):
    desktop.unplug("DP-1")
    rpd.activate(cfg, "sunshine", TV)
    desktop.unplug("DP-2", "DP-3", "DP-4")
    del desktop.outputs["DP-1"]
    assert not rpd.deactivate(cfg)
    desktop.add("DP-9", [(1920, 1080, 60.0)], b"")
    watcher = rpd.Watcher(cfg)
    watcher.check()
    assert desktop.enabled() == {"DP-9"}
    assert rpd.read_state() == {}


def test_a_retry_leaves_a_session_that_just_started(rpd, desktop, cfg):
    rpd.activate(cfg, "sunshine", TV)
    rpd.Watcher(cfg)._retry_restore()
    assert desktop.enabled() == {VIRTUAL}
    assert "restore_pending" not in rpd.read_state()


def test_a_dead_helper_is_noticed_at_once(rpd, desktop, cfg):
    desktop.unplug("DP-2", *MONITORS)
    desktop.helper_works = False
    started = rpd.clock.now
    with pytest.raises(rpd.KScreenError):
        rpd.keep_a_screen(cfg)
    assert rpd.clock.now - started < 1


def test_a_plug_user_gets_no_virtual_output(rpd, desktop, cfg):
    cfg["virtual"] = "false"
    desktop.unplug("DP-2", *MONITORS)
    rpd.Watcher(cfg).check()
    assert VIRTUAL not in desktop.outputs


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
