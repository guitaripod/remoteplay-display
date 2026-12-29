"""The daemon's decisions, one check at a time, and its cost when nothing happens."""

import os
import threading
import time

import pytest

IPAD = (2316, 1512, 60.0)
STEAM = "steam-streaming-playback"
SUNSHINE = "sink-sunshine-stereo"
MONITORS = {"DP-1", "DP-3", "DP-4"}


@pytest.fixture
def watcher(rpd, desktop, cfg):
    watcher = rpd.Watcher(cfg)
    watcher.check()
    return watcher


def test_steam_session_switches_and_restores(rpd, desktop, watcher):
    before = desktop.layout()
    desktop.sinks = [STEAM]
    watcher.check()
    assert desktop.enabled() == {"DP-2"}
    desktop.sinks = []
    watcher.check()
    assert desktop.layout() == before


def test_a_session_already_running_at_start_is_picked_up(rpd, desktop, cfg):
    desktop.sinks = [STEAM]
    rpd.Watcher(cfg).check()
    assert desktop.enabled() == {"DP-2"}


def test_pipewire_not_answering_is_not_the_end_of_a_session(rpd, desktop, watcher):
    desktop.sinks = [STEAM]
    watcher.check()
    desktop.pipewire_up = False
    watcher.check()
    assert desktop.enabled() == {"DP-2"}


def test_auto_off_only_watches(rpd, desktop, cfg):
    cfg["auto"] = "false"
    watcher = rpd.Watcher(cfg)
    desktop.sinks = [STEAM]
    watcher.check()
    assert desktop.enabled() == MONITORS


def test_sunshine_disconnect_restores_and_resume_switches_back(rpd, desktop, cfg, watcher):
    before = desktop.layout()
    rpd.activate(cfg, "sunshine", IPAD, client_hdr=True)
    watcher.check()
    assert desktop.enabled() == {"DP-2"}, "the stream has not started yet"
    desktop.sinks = [SUNSHINE]
    watcher.check()
    desktop.sinks = []
    watcher.check()
    assert desktop.layout() == before
    desktop.sinks = [SUNSHINE]
    watcher.check()
    assert desktop.enabled() == {"DP-2"}
    assert desktop.outputs["DP-2"]["current"] == IPAD
    assert desktop.outputs["DP-2"]["hdr"] is True
    desktop.sinks = []
    watcher.check()
    assert desktop.layout() == before


def test_quitting_the_app_forgets_the_paused_session(rpd, desktop, cfg, watcher):
    rpd.activate(cfg, "sunshine", IPAD)
    desktop.sinks = [SUNSHINE]
    watcher.check()
    desktop.sinks = []
    watcher.check()
    assert rpd.deactivate(cfg, force=True, owner="sunshine")
    assert rpd.read_state() == {}
    desktop.sinks = [SUNSHINE]
    watcher.check()
    assert desktop.enabled() == MONITORS


def test_launching_again_is_not_mistaken_for_the_old_stream_ending(rpd, desktop, cfg, watcher):
    rpd.activate(cfg, "sunshine", IPAD)
    desktop.sinks = [SUNSHINE]
    watcher.check()
    desktop.sinks = []
    rpd.activate(cfg, "sunshine", IPAD)
    watcher.check()
    assert desktop.enabled() == {"DP-2"}


def test_a_monitor_that_reconnects_mid_session_goes_dark_again(rpd, desktop, cfg, watcher):
    before = desktop.layout()
    rpd.activate(cfg, "manual", IPAD)
    desktop.unplug("DP-4")
    watcher.check()
    desktop.plug("DP-4")
    watcher.check()
    assert desktop.enabled() == {"DP-2"}
    rpd.deactivate(cfg)
    assert desktop.layout() == before


def test_kwin_replaying_the_desktop_mid_session_is_undone(rpd, desktop, cfg, watcher):
    before = desktop.layout()
    rpd.activate(cfg, "manual", IPAD)
    desktop.unplug("DP-4")
    watcher.check()
    desktop.plug("DP-4")
    desktop.outputs["DP-2"]["enabled"] = False
    watcher.check()
    assert desktop.enabled() == {"DP-2"}
    rpd.deactivate(cfg)
    assert desktop.layout() == before


def test_a_monitor_turned_on_by_choice_is_left_alone(rpd, desktop, cfg, watcher):
    rpd.activate(cfg, "manual", IPAD)
    watcher.check()
    desktop.outputs["DP-1"]["enabled"] = True
    watcher.check()
    assert desktop.enabled() == {"DP-1", "DP-2"}


def test_a_monitor_first_switched_on_mid_session_survives_the_restore(rpd, desktop, cfg, watcher):
    desktop.unplug("DP-4")
    watcher.check()
    rpd.activate(cfg, "manual", IPAD)
    desktop.plug("DP-4")
    watcher.check()
    assert desktop.enabled() == {"DP-2"}
    rpd.deactivate(cfg)
    assert desktop.enabled() == MONITORS


def test_the_desktop_returns_as_soon_as_a_monitor_does(rpd, desktop, cfg, watcher):
    before = desktop.layout()
    desktop.sinks = [STEAM]
    watcher.check()
    desktop.unplug(*MONITORS)
    desktop.sinks = []
    watcher.check()
    assert desktop.enabled() == {"DP-2"}
    desktop.plug(*MONITORS, enabled=False)
    watcher.check()
    assert desktop.layout() == before


def test_another_monitor_does_not_strand_the_plug(rpd, desktop, cfg, watcher):
    before = desktop.layout()
    rpd.activate(cfg, "sunshine", IPAD)
    watcher.check()
    desktop.unplug("DP-1", "DP-3", "DP-4")
    assert not rpd.deactivate(cfg)
    desktop.add("DP-9", [(1920, 1080, 60.0)], b"")
    watcher.check()
    assert rpd.read_state()["restore_pending"]
    desktop.plug("DP-1", "DP-3", "DP-4", enabled=False)
    watcher.check()
    assert {n: o for n, o in desktop.layout().items() if n != "DP-9"} == before


def test_a_pending_restore_ends_when_the_desktop_is_fixed_by_hand(rpd, desktop, cfg, watcher):
    rpd.activate(cfg, "manual", IPAD)
    desktop.ignore_applies = 2
    rpd.deactivate(cfg)
    desktop.outputs["DP-2"]["enabled"] = False
    desktop.outputs["DP-1"]["enabled"] = True
    watcher.check()
    assert rpd.read_state() == {}
    assert desktop.enabled() == {"DP-1"}


def test_a_session_from_before_a_reboot_is_undone_at_start(rpd, desktop, cfg, monkeypatch):
    before = desktop.layout()
    rpd.activate(cfg, "sunshine", IPAD)
    monkeypatch.setattr(rpd, "boot_id", lambda: "another boot")
    rpd._drop_state_from_another_boot(cfg)
    assert desktop.layout() == before


def follow(rpd, cfg, monkeypatch, seconds, events=()):
    """Run the real event loop for a while on a pipe and count its checks."""
    monkeypatch.setattr(rpd, "time", time)
    watcher = rpd.Watcher(cfg)
    checks = []
    monkeypatch.setattr(watcher, "check", lambda: checks.append(time.monotonic()))
    read_end, write_end = os.pipe()
    loop = threading.Thread(target=watcher._follow, args=(read_end,))
    loop.start()
    time.sleep(0.3)
    for event in events:
        os.write(write_end, event)
    time.sleep(seconds)
    os.close(write_end)
    loop.join(timeout=5)
    os.close(read_end)
    assert not loop.is_alive()
    return checks


def test_idle_runs_one_check_and_then_sleeps(rpd, cfg, monkeypatch):
    monkeypatch.setattr(rpd, "EVENT_DEBOUNCE", 0.1)
    assert len(follow(rpd, cfg, monkeypatch, 1.5)) == 1


def test_playback_costs_nothing_and_a_burst_of_sinks_costs_one_check(rpd, cfg, monkeypatch):
    monkeypatch.setattr(rpd, "EVENT_DEBOUNCE", 0.1)
    noise = [b"Event 'new' on sink-input #9\n", b"Event 'change' on sink #3\n"] * 50
    assert len(follow(rpd, cfg, monkeypatch, 0.5, noise)) == 1
    burst = [b"Event 'remove' on si", b"nk #3\nEvent 'new' on sink #4\n"] * 20
    assert len(follow(rpd, cfg, monkeypatch, 0.5, burst)) == 2
