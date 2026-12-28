"""Switching to the dummy and getting the desktop back, against the simulated KWin."""

import json
import subprocess
import sys
import time
from argparse import Namespace

import pytest

IPAD = (2316, 1512, 60.0)
DECK = (1280, 800, 90.0)


def state(rpd):
    return rpd.read_state()


def test_round_trip_restores_the_exact_layout(rpd, desktop, cfg):
    before = desktop.layout()
    assert rpd.activate(cfg, "sunshine", IPAD)
    assert desktop.enabled() == {"DP-2"}
    assert desktop.outputs["DP-2"]["current"] == IPAD
    assert desktop.current_desktop != "1" * 36
    assert desktop.inhibitors
    assert rpd.deactivate(cfg)
    assert desktop.layout() == before
    assert desktop.current_desktop == "1" * 36
    assert len(desktop.desktops) == 1
    assert not desktop.inhibitors
    assert state(rpd) == {}


def test_a_failed_restore_keeps_the_saved_layout_and_succeeds_later(rpd, desktop, cfg):
    before = desktop.layout()
    rpd.activate(cfg, "sunshine", IPAD)
    desktop.ignore_applies = 2
    assert not rpd.deactivate(cfg)
    assert desktop.enabled() == {"DP-2"}
    assert state(rpd)["restore_pending"]
    assert rpd.deactivate(cfg)
    assert desktop.layout() == before
    assert state(rpd) == {}


def test_kwin_not_answering_keeps_the_saved_layout(rpd, desktop, cfg):
    before = desktop.layout()
    rpd.activate(cfg, "sunshine", IPAD)
    desktop.kwin_up = False
    assert not rpd.deactivate(cfg)
    desktop.kwin_up = True
    assert rpd.deactivate(cfg)
    assert desktop.layout() == before


def test_monitors_powered_off_during_the_session_come_back_when_they_return(rpd, desktop, cfg):
    before = desktop.layout()
    rpd.activate(cfg, "sunshine", IPAD)
    monitors = ("DP-1", "DP-3", "DP-4")
    desktop.unplug(*monitors)
    assert not rpd.deactivate(cfg)
    assert desktop.enabled() == {"DP-2"}
    desktop.plug(*monitors, enabled=False)
    assert rpd.deactivate(cfg)
    assert desktop.layout() == before


def test_a_new_session_during_a_pending_restore_keeps_the_original_layout(rpd, desktop, cfg):
    before = desktop.layout()
    rpd.activate(cfg, "sunshine", IPAD)
    desktop.ignore_applies = 2
    rpd.deactivate(cfg)
    assert rpd.activate(cfg, "auto", DECK)
    assert "restore_pending" not in state(rpd)
    assert desktop.inhibitors
    assert rpd.deactivate(cfg, owner="auto")
    assert desktop.layout() == before


def test_a_second_client_changes_the_mode_and_not_the_snapshot(rpd, desktop, cfg):
    before = desktop.layout()
    rpd.activate(cfg, "sunshine", IPAD)
    assert rpd.activate(cfg, "sunshine", DECK)
    assert desktop.outputs["DP-2"]["current"] == (1920, 1200, 90.0)
    assert len(desktop.desktops) == 2
    rpd.deactivate(cfg)
    assert desktop.layout() == before


def test_another_owner_leaves_a_live_session_alone(rpd, desktop, cfg):
    rpd.activate(cfg, "auto", DECK)
    assert rpd.activate(cfg, "sunshine", IPAD)
    assert state(rpd)["owner"] == "auto"
    assert rpd.deactivate(cfg, owner="sunshine")
    assert desktop.enabled() == {"DP-2"}


def test_a_session_undone_by_hand_does_not_block_the_next_one(rpd, desktop, cfg):
    rpd.activate(cfg, "sunshine", IPAD)
    desktop.outputs["DP-2"]["enabled"] = False
    desktop.outputs["DP-1"]["enabled"] = True
    now = desktop.layout()
    assert rpd.activate(cfg, "auto", DECK)
    assert desktop.enabled() == {"DP-2"}
    rpd.deactivate(cfg)
    assert desktop.layout() == now


def test_a_wrong_refresh_rate_is_not_accepted_as_lit(rpd, desktop, cfg):
    desktop.wrong_rate[(1920, 1200, 120.0)] = (1920, 1200, 90.0)
    assert rpd.activate(cfg, "sunshine", (1920, 1200, 120.0))
    assert desktop.outputs["DP-2"]["current"] == (1280, 800, 120.0)


def test_a_refused_mode_falls_through_to_the_next(rpd, desktop, cfg):
    desktop.refused.add(IPAD)
    assert rpd.activate(cfg, "sunshine", IPAD)
    assert desktop.outputs["DP-2"]["current"] != IPAD
    assert desktop.enabled() == {"DP-2"}


def test_a_dummy_that_never_lights_gives_the_desktop_back(rpd, desktop, cfg):
    before = desktop.layout()
    desktop.refused.update(desktop.outputs["DP-2"]["modes"])
    assert not rpd.activate(cfg, "sunshine", IPAD)
    assert desktop.layout() == before
    assert state(rpd) == {}


@pytest.mark.parametrize("client_hdr, setting, expected", [
    (True, "auto", True), (False, "auto", False), (True, "false", False), (False, "true", True)])
def test_hdr_follows_the_client_unless_configured(rpd, desktop, cfg, client_hdr, setting, expected):
    cfg["hdr"] = setting
    rpd.activate(cfg, "sunshine", IPAD, client_hdr=client_hdr)
    assert desktop.outputs["DP-2"]["hdr"] is expected


def test_hdr_and_wide_colour_come_back_as_they_were(rpd, desktop, cfg):
    desktop.outputs["DP-1"].update(hdr=True, wcg=True)
    desktop.outputs["DP-3"].update(hdr=False, wcg=True)
    rpd.activate(cfg, "sunshine", IPAD, client_hdr=False)
    desktop.outputs["DP-1"].update(hdr=False, wcg=False)
    desktop.outputs["DP-3"].update(hdr=True, wcg=False)
    assert rpd.deactivate(cfg, owner="sunshine")
    colours = {n: (o["hdr"], o["wcg"]) for n, o in desktop.outputs.items() if n != "DP-2"}
    assert colours == {"DP-1": (True, True), "DP-3": (False, True), "DP-4": (None, None)}


def test_the_dummy_is_found_after_the_ports_are_renumbered(rpd, desktop, cfg):
    desktop.swap_ports("DP-2", "DP-3")
    assert rpd.activate(cfg, "sunshine", IPAD)
    assert desktop.enabled() == {"DP-3"}
    assert desktop.outputs["DP-3"]["edid"][8:10] == b"\x4a\x04"


def test_monitors_are_restored_by_edid_after_a_renumbering(rpd, desktop, cfg):
    ark = desktop.outputs["DP-4"]
    rpd.activate(cfg, "sunshine", IPAD)
    desktop.swap_ports("DP-1", "DP-4")
    ark.update(rotation=1, pos=(9, 9), current=(3840, 2160, 60.0))
    assert rpd.deactivate(cfg)
    assert desktop.outputs["DP-1"] is ark
    assert ark["enabled"]
    assert ark["rotation"] == 8 and ark["pos"] == (0, 0) and ark["current"][2] == 165.0


@pytest.mark.parametrize("dummy", ["edid:LG ULTRAGEAR+", "DP-3"])
def test_the_dummy_can_be_named_by_edid_or_connector(rpd, desktop, cfg, dummy):
    cfg["dummy"] = dummy
    assert rpd.activate(cfg, "manual")
    assert desktop.enabled() == {"DP-3"}


@pytest.mark.parametrize("ignore", ["DP-4", "edid:Odyssey Ark", "HDMI-A-9, edid: Odyssey Ark"])
def test_an_ignored_output_is_never_touched(rpd, desktop, ignore):
    rpd.CONFIG_PATH.write_text(f"[remoteplay]\nignore = {ignore}\n")
    cfg = rpd.load_config()
    before = desktop.layout()
    assert rpd.activate(cfg, "sunshine", IPAD)
    assert desktop.enabled() == {"DP-2", "DP-4"}
    assert "DP-4" not in {e["name"] for e in state(rpd)["snapshot"]}
    assert rpd.deactivate(cfg, owner="sunshine")
    assert desktop.layout() == before
    assert rpd.cmd_rescue(cfg, None) == 0
    assert not [a for call in desktop.calls for a in call if a.startswith("output.DP-4.")]


@pytest.mark.parametrize("edid_source", [None, "DP-2"])
def test_no_dummy_or_two_of_them_is_refused(rpd, desktop, cfg, edid_source):
    before = desktop.layout()
    if edid_source:
        desktop.outputs["DP-3"]["edid"] = desktop.outputs["DP-2"]["edid"]
        desktop._write_sysfs("DP-3")
    else:
        desktop.unplug("DP-2")
    assert not rpd.activate(cfg, "sunshine", IPAD)
    assert desktop.layout() == before


def test_best_effort_never_fails_a_sunshine_launch(rpd, desktop, cfg):
    desktop.kwin_up = False
    args = Namespace(owner="sunshine", client="1280x800@90", best_effort=True)
    assert rpd.cmd_on(cfg, args) == 0
    args.best_effort = False
    assert rpd.cmd_on(cfg, args) == 1


def test_rescue_ends_the_whole_session(rpd, desktop, cfg):
    rpd.activate(cfg, "sunshine", IPAD)
    assert rpd.cmd_rescue(cfg, None) == 0
    assert desktop.enabled() == {"DP-1", "DP-3", "DP-4"}
    assert not desktop.inhibitors
    assert len(desktop.desktops) == 1
    assert state(rpd) == {}


@pytest.mark.parametrize("limit, ark", [("0", 165.0), ("60", 60.0), ("30", 165.0)])
def test_rescue_can_be_kept_below_a_refresh_rate(rpd, desktop, cfg, limit, ark):
    cfg["rescue_max_refresh"] = limit
    rpd.activate(cfg, "sunshine", IPAD)
    assert rpd.cmd_rescue(cfg, None) == 0
    assert desktop.outputs["DP-4"]["current"] == (3840, 2160, ark)
    assert desktop.outputs["DP-3"]["current"] == (3840, 2160, 144.05)


def test_a_reused_pid_is_never_killed(rpd, monkeypatch, tmp_path):
    process = tmp_path / "77"
    process.mkdir()
    (process / "cmdline").write_bytes(b"/usr/bin/firefox\0")
    monkeypatch.setattr(rpd, "PROC_ROOT", tmp_path)
    killed = []
    monkeypatch.setattr(rpd.os, "kill", lambda *a: killed.append(a))
    rpd.stop_inhibitor(77)
    assert killed == []


def test_an_inhibitor_that_ignores_sigterm_is_still_stopped(rpd, monkeypatch):
    monkeypatch.setattr(rpd, "time", time)
    monkeypatch.setattr(rpd, "INHIBITOR_EXIT_SECONDS", 0.2)
    script = ("import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
              "print(1, flush=True); time.sleep(60)")
    child = subprocess.Popen([sys.executable, "-c", script, "_inhibit"], stdout=subprocess.PIPE)
    child.stdout.readline()
    rpd.stop_inhibitor(child.pid)
    child.stdout.close()
    assert not (rpd.PROC_ROOT / str(child.pid)).exists()
    child.returncode = 0


def test_a_missing_systemd_inhibit_does_not_end_the_night_light_pause(rpd, monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "dbus", None)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert rpd.inhibit_idle() == []
    assert "could not keep the computer awake" in rpd.LOG_PATH.read_text()


def test_state_from_the_previous_version_still_restores(rpd, desktop, cfg):
    before = desktop.layout()
    rpd.activate(cfg, "sunshine", IPAD)
    old = state(rpd)
    for key in ("boot", "hint", "client_hdr"):
        old.pop(key)
    for entry in old["snapshot"]:
        entry.pop("edid")
    rpd.STATE_PATH.write_text(json.dumps(old))
    assert rpd.deactivate(cfg, owner="sunshine")
    assert desktop.layout() == before
