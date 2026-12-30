"""razer_protocol must match OpenRazer byte for byte.

data/openrazer_vectors.json was produced by compiling upstream's
razerchromacommon.c and printing its reports (transaction id 0x1F, LED 5,
colours 010203 and 040506, reactive speed 3, wave direction 1).
"""

import json
from pathlib import Path

import pytest

from open_razer import protocol as p
from open_razer.devices import DEVICES

VECTORS = json.loads((Path(__file__).parent / "data" / "openrazer_vectors.json").read_text())
TID, LED, C1, C2 = 0x1F, 5, (1, 2, 3), (4, 5, 6)


def effect(family, name):
    return [r.hex() for r in p.effect_reports([family, TID, LED], name, C1, C2, speed=3, direction=1)]


@pytest.mark.parametrize("key", [k for k in VECTORS if k.split("/")[0] in ("ext", "mext", "std")])
def test_matrix_effects(key):
    assert effect(*key.split("/")) == [VECTORS[key]]


@pytest.mark.parametrize("name,steps", [
    ("static", ["state_on", "rgb", "static"]),
    ("breathing", ["state_on", "rgb", "breathing"]),
    ("spectrum", ["state_on", "spectrum"]),
    ("none", ["state_off"]),
])
def test_led_effects(name, steps):
    assert effect("led", name) == [VECTORS[f"led/{s}"] for s in steps]


@pytest.mark.parametrize("family", ["ext", "std", "blade"])
def test_brightness(family):
    op = [family, TID, LED]
    assert p.brightness_report(op).hex() == VECTORS[f"brightness/{family}/get"]
    assert p.brightness_report(op, 200).hex() == VECTORS[f"brightness/{family}/set"]


def test_queries():
    assert p.firmware_report(TID).hex() == VECTORS["firmware"]
    assert p.battery_report(TID).hex() == VECTORS["battery"]
    assert p.charging_report(TID).hex() == VECTORS["charging"]
    assert p.get_dpi_report(TID).hex() == VECTORS["dpi/get"]
    assert p.set_dpi_report(TID, 1800, 3200).hex() == VECTORS["dpi/set"]


def test_dpi_stages():
    assert p.get_dpi_stages_report(TID).hex() == VECTORS["stages/get"]
    report = p.set_dpi_stages_report(TID, 2, [(400, 400), (1600, 1800)])
    assert report.hex() == VECTORS["stages/set"]
    assert p.parse_dpi_stages(report[8:88]) == (2, [(400, 400), (1600, 1800)])
    assert p.parse_dpi_stages(bytes(80)) is None


@pytest.mark.parametrize("family", ["ext", "std"])
def test_key_colors(family):
    frame = {"family": family, "tid": TID, "show_tid": TID, "rows": 3, "cols": 2}
    reports = p.frame_reports(frame, {(2, 0): (1, 2, 3), (2, 1): (4, 5, 6)})
    assert [r.hex() for r in reports[2:]] == [VECTORS[f"frame/{family}"], VECTORS[f"frame/{family}/show"]]


@pytest.mark.parametrize("version", [1, 2])
def test_poll_rate(version):
    assert p.get_poll_rate_report(TID, version).hex() == VECTORS[f"poll{version}/get"]
    for rate, code in p.POLL_CODES[version].items():
        reports = p.set_poll_rate_reports({"version": version, "tid": TID}, rate)
        assert [r.hex() for r in reports] == [VECTORS[f"poll{version}/{rate}"]]
        assert p.parse_poll_rate([code] if version == 1 else [0, code], version) == rate


def test_poll_rate_second_report_uses_own_transaction_id():
    reports = p.set_poll_rate_reports({"version": 2, "tid": 0x1F, "tid2": 0xFF}, 4000)
    assert [(r[1], r[8]) for r in reports] == [(0x1F, 0), (0xFF, 1)]


def test_wave_direction_can_be_flipped():
    normal = p.effect_reports(["ext", TID, LED], "wave", direction=1)[0]
    flipped = p.effect_reports(["ext", TID, LED, "flip"], "wave", direction=1)[0]
    assert (normal[11], flipped[11]) == (1, 2)


@pytest.mark.parametrize("pid", DEVICES, ids=lambda pid: f"{pid:04X}")
def test_every_table_entry_builds(pid):
    """No device may reference an effect, rate or family we cannot encode."""
    dev = DEVICES[pid]
    assert dev["name"].startswith("Razer ")
    for zone in dev.get("zones", {}).values():
        for name, op in zone["effects"].items():
            for direction in dev["wave_dirs"]:
                assert p.effect_reports(op, name, C1, C2, direction=direction)
        if "brightness" in zone:
            assert p.brightness_report(zone["brightness"], 1)
    for rate in dev.get("poll", {}).get("rates", []):
        assert p.set_poll_rate_reports(dev["poll"], rate)
    if "battery" in dev:
        assert dev["battery"]
