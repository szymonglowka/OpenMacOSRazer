import json

import pytest

from open_razer import settings
from open_razer.settings import DEFAULTS, Settings


def write(data):
    with open(settings.CONFIG_FILE, "w") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def test_defaults():
    assert Settings()._data == DEFAULTS


@pytest.mark.parametrize("content", ["{broken", [1, 2], "null", ""])
def test_unusable_file_falls_back_to_defaults(content):
    write(content)
    assert Settings()._data == DEFAULTS


def test_invalid_values_are_dropped_one_by_one():
    write({"poll_interval": 0, "low_battery_notify": 1, "display_mode": "x",
           "lights_off_on_sleep": 1, "low_battery_threshold": 15, "zzz": 1})
    assert Settings()._data == {**DEFAULTS, "low_battery_threshold": 15}


def test_round_trip_leaves_no_temp_files(tmp_path):
    Settings().set("poll_interval", 600)
    assert Settings().get("poll_interval") == 600
    assert sorted(p.name for p in tmp_path.iterdir()) == ["settings.json", "settings.json.lock"]


@pytest.mark.parametrize("key,value,error", [
    ("nope", 1, ValueError), ("poll_interval", "5", TypeError), ("poll_interval", True, TypeError),
    ("low_battery_notify", 1, TypeError), ("display_mode", "x", ValueError), ("poll_interval", 1, ValueError),
])
def test_set_rejects(key, value, error):
    with pytest.raises(error):
        Settings().set(key, value)


def test_two_programs_share_the_file():
    first, second = Settings(), Settings()
    first.set("lights_off_idle", 5)
    second.set("poll_interval", 600)
    assert first.reload_if_changed() and not first.reload_if_changed()
    assert (first.get("lights_off_idle"), first.get("poll_interval")) == (5, 600)
    assert Settings().get("lights_off_idle") == 5
