"""Counter resets and errors cannot manufacture colour activity."""

import json
from copy import deepcopy

import pytest

from custom_components.epson_maintenance.counters import observe, parse_counters

BASE = {
    "counters": {"color": 10, "black": 2, "total": 12},
    "counter_observed_at": 1000,
    "last_color_print": 100,
}


def test_colour_and_black_separation():
    state = deepcopy(BASE)
    assert not observe(state, {"color": 10, "black": 3, "total": 13}, 1180)
    assert state["last_color_print"] == 100
    assert observe(state, {"color": 11, "black": 3, "total": 14}, 1360)
    assert state["last_color_print"] == 1360


def test_lone_corrupt_low_sample_does_not_create_increase():
    state = deepcopy(BASE)
    assert not observe(state, {"color": 0, "black": 0, "total": 0}, 1180)
    assert not observe(state, BASE["counters"], 1360)
    assert state["last_color_print"] == 100


def test_confirmed_reset_preserves_time():
    state = deepcopy(BASE)
    for now in (1180, 1360):
        assert not observe(state, {"color": 0, "black": 0, "total": 0}, now)
    assert state["last_color_print"] == 100
    assert observe(state, {"color": 1, "black": 0, "total": 1}, 1540)


@pytest.mark.parametrize(
    "sample",
    [
        None,
        {"color": "unknown", "black": 2, "total": 12},
        {"color": None, "black": 2, "total": 12},
        {"color": -1, "black": 2, "total": 1},
        {"color": 10, "black": 2, "total": 99},
    ],
)
def test_invalid_values_leave_baseline_untouched(sample):
    state = deepcopy(BASE)
    with pytest.raises(ValueError):
        observe(state, sample, 1180)
    assert state == BASE


def test_restore_and_outage_conservative_timestamp():
    state = json.loads(json.dumps(BASE))
    assert observe(state, {"color": 11, "black": 2, "total": 13}, 10000)
    assert state["last_color_print"] == 1000
    assert not observe(json.loads(json.dumps(state)), state["counters"], 10180)


def test_initial_sample_not_a_print_event():
    state = {}
    assert not observe(state, BASE["counters"], 1000)
    assert "last_color_print" not in state


def test_configured_hourly_poll_is_not_treated_as_an_outage():
    state = deepcopy(BASE)
    assert observe(state, {"color": 11, "black": 2, "total": 13}, 4600, expected_interval=3600)
    assert state["last_color_print"] == 4600


def test_html_exact_labels_and_invalid_html():
    html = "".join(
        f"<dt><span>{key}&nbsp;:</span></dt><dd><div>{value}</div></dd>"
        for key, value in [
            ("Total Number of Color Pages", "10"),
            ("Total Number of B&amp;W Pages", "2"),
            ("Total Number of Pages", "12"),
        ]
    )
    assert parse_counters(html) == BASE["counters"]
    with pytest.raises(ValueError):
        parse_counters("<html>unavailable</html>")
