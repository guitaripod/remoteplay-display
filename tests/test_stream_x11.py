"""What a game's launch wrapper puts in its environment, by who holds the dummy."""

import json
import os
import subprocess

import pytest

from conftest import REPO

GAME = {"PROTON_ENABLE_WAYLAND": "1", "PROTON_ENABLE_HDR": "1", "DXVK_HDR": "1"}
KEYS = ("SDL_VIDEODRIVER", *GAME)


def launched_with(tmp_path, state):
    folder = tmp_path / "remoteplay-display"
    folder.mkdir()
    (folder / "state.json").write_text(json.dumps(state))
    env = {k: v for k, v in os.environ.items() if k != "SDL_VIDEODRIVER"}
    result = subprocess.run([REPO / "rpd-stream-x11", "env"], capture_output=True, text=True, check=True,
                            env={**env, **GAME, "XDG_STATE_HOME": str(tmp_path)})
    seen = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    return {k: seen[k] for k in KEYS if k in seen}


@pytest.mark.parametrize("state", [{}, {"active": False, "owner": "sunshine"},
                                   {"active": True, "owner": "auto", "hdr": False}])
def test_nothing_changes_outside_a_sunshine_session(tmp_path, state):
    assert launched_with(tmp_path, state) == GAME


def test_an_hdr_stream_keeps_the_games_hdr(tmp_path):
    state = {"active": True, "owner": "sunshine", "hdr": True}
    assert launched_with(tmp_path, state) == {**GAME, "SDL_VIDEODRIVER": "x11"}


def test_an_sdr_stream_turns_protons_wayland_and_hdr_off(tmp_path):
    state = {"active": True, "owner": "sunshine", "hdr": False}
    assert launched_with(tmp_path, state) == {
        "SDL_VIDEODRIVER": "x11", "PROTON_ENABLE_WAYLAND": "0", "PROTON_ENABLE_HDR": "0"}
