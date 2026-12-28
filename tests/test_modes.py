"""Which dummy mode each client gets."""

import pytest

from conftest import DUMMY_MODES

TV_MODES = [(1920, 1080, 60.0), (1920, 1080, 119.88), (2560, 1080, 119.88), (3840, 2160, 60.0),
            (1920, 1080, 89.93)]


def dummy(rpd, modes=DUMMY_MODES):
    listed = tuple(rpd.Mode(str(i), *m) for i, m in enumerate(modes))
    return rpd.Output("DP-2", True, False, 1, (0, 0), 1.0, 1, listed, "0")


@pytest.mark.parametrize("modes, client, expected", [
    (DUMMY_MODES, (1280, 800, 89.0), (1920, 1200, 90.0)),
    (DUMMY_MODES, (1280, 800, 90.0), (1920, 1200, 90.0)),
    (DUMMY_MODES, (1280, 800, 60.0), (1920, 1200, 120.0)),
    (DUMMY_MODES, (2316, 1512, 60.0), (2316, 1512, 60.0)),
    (DUMMY_MODES, (1920, 1200, 120.0), (1920, 1200, 120.0)),
    (TV_MODES, (3840, 2160, 60.0), (3840, 2160, 60.0)),
    (TV_MODES, (1920, 1080, 45.0), (1920, 1080, 89.93)),
    (TV_MODES, (1920, 1080, 120.0), (1920, 1080, 119.88)),
])
def test_client_gets_the_mode_that_feeds_it(rpd, cfg, modes, client, expected):
    mode, _ = rpd.choose_dummy_mode(dummy(rpd, modes), cfg, client)
    assert (mode.width, mode.height, mode.refresh) == expected


def test_a_pinned_mode_leads_and_the_rest_stay_as_fallbacks(rpd, cfg):
    cfg["mode"] = "1280x800@120"
    ranked = [m for m, _ in rpd.rank_dummy_modes(dummy(rpd), cfg, (2316, 1512, 60.0))]
    assert str(ranked[0]) == "1280x800@120.00"
    assert str(ranked[1]) == "2316x1512@60.00"
    assert len(ranked) == len(DUMMY_MODES)


def test_without_a_client_the_fallback_mode_leads(rpd, cfg):
    cfg["fallback_mode"] = "1920x1200@90"
    assert str(rpd.choose_dummy_mode(dummy(rpd), cfg)[0]) == "1920x1200@90.00"


@pytest.mark.parametrize("capture, expected", [
    ("Maximum capture: 1280x800 89.00 FPS", (1280, 800, 89.0)),
    ("Client resolution: 2732x2048, maximum capture: 2560x1440 60.00 FPS", (2560, 1440, 60.0)),
])
def test_steam_hint_is_read_from_the_log_and_expires(rpd, cfg, tmp_path, capture, expected):
    from datetime import datetime, timedelta
    log = tmp_path / "streaming_log.txt"
    cfg["steam_log"] = str(log)
    line = "[{:%Y-%m-%d %H:%M:%S}][12.3] " + capture + "\n"
    log.write_text(line.format(datetime.now()))
    assert rpd.latest_capture_hint(cfg) == expected
    log.write_text(line.format(datetime.now() - timedelta(minutes=5)))
    assert rpd.latest_capture_hint(cfg) is None
