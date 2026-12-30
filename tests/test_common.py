"""Transport and high-level operations against a simulated device."""

import subprocess
import sys
import threading
from pathlib import Path

import pytest

from open_razer import hardware as razer
from .conftest import BASILISK, CONTROL_DESCRIPTOR


class TestScan:
    def test_groups_interfaces_and_drops_duplicate_paths(self, mouse):
        assert mouse["name"] == "Razer Basilisk V3 X HyperSpeed"
        assert [i["interface_number"] for i in mouse["interfaces"]] == [0, 1, 2]

    def test_unknown_devices_are_reported_separately(self, bus):
        bus.add(0xFFF0)
        assert razer.scan_razer_devices() == []
        assert razer.scan_unknown_devices() == [(0xFFF0, "Product FFF0")]

    def test_malformed_entry_does_not_hide_others(self, bus):
        bus.entries.append({"product_id": BASILISK})
        bus.add(BASILISK)
        assert len(razer.scan_razer_devices()) == 1

    def test_enumeration_error(self, bus, monkeypatch):
        monkeypatch.setattr(bus, "enumerate", lambda *a: 1 / 0)
        assert razer.scan_razer_devices() == []


class TestControlInterface:
    def test_reports_only_reach_the_control_interface(self, bus, mouse, keyboard):
        razer.set_effect(mouse, "scroll", "static", (1, 2, 3))
        razer.set_effect(keyboard, "all", "static", (1, 2, 3))
        assert {path for path, _ in bus.sent} == {b"00B9-0", b"028D-3"}

    def test_falls_back_to_the_report_descriptor(self, bus, mouse):
        for iface in mouse["interfaces"]:
            iface["interface_number"] = -1
        bus.descriptors[b"00B9-2"] = CONTROL_DESCRIPTOR
        assert razer.control_interface(mouse)["path"] == b"00B9-2"

    def test_sends_nothing_when_no_interface_qualifies(self, bus, mouse):
        for iface in mouse["interfaces"]:
            iface["interface_number"] = -1
        assert razer.get_battery_level(mouse) == -1
        assert bus.sent == []

    @pytest.mark.parametrize("descriptor", [[], [0xFE], [0xFE, 1, 0], [0x95], [0x77, 1]])
    def test_truncated_descriptors_are_harmless(self, descriptor):
        assert razer._has_control_report(descriptor) is False


class TestExchange:
    def test_waits_while_device_is_busy_or_silent(self, bus, mouse):
        bus.statuses = [0x00, 0x01, 0x02]
        assert razer.get_battery_level(mouse) == 35
        assert len(bus.sent) == 1

    def test_silence_is_not_zero_percent(self, bus, mouse):
        """Regression: status 0x00 was accepted and shown as an empty battery."""
        bus.statuses = [0x00] * 100
        assert razer.get_battery_level(mouse) == -1

    def test_retries_after_failure_status(self, bus, mouse):
        bus.statuses = [0x04, 0x02]
        assert razer.get_battery_level(mouse) == 35
        assert len(bus.sent) == 2

    def test_not_supported_is_final(self, bus, mouse):
        bus.statuses = [0x05]
        assert razer.get_battery_level(mouse) == -1
        assert len(bus.sent) == 1
        assert "does not support" in razer.failure_reason(mouse)

    def test_corrupt_response_is_rejected(self, bus, mouse):
        bus.corrupt_crc = True
        assert razer.get_battery_level(mouse) == -1

    def test_answer_to_another_command_is_rejected(self):
        request = razer.construct_razer_report(0x1F, 7, 0x80, 2, [])
        other = razer.construct_razer_report(0x1F, 7, 0x84, 2, [])
        assert not razer.validate_response(b"\0\x02" + other[1:], "", request)
        assert not razer.validate_response(None)
        assert not razer.validate_response([0] * 20)

    def test_busy_write_counts_as_accepted(self, bus, mouse):
        bus.statuses = [0x01] * 100
        razer.set_dpi(mouse, 800)

    def test_reopens_once_after_io_error(self, bus, mouse):
        bus.open_errors = [OSError("open failed")]
        assert razer.get_battery_level(mouse) == 35

    def test_permission_problem_is_explained(self, bus, mouse):
        bus.open_errors = [OSError("open failed")] * 2
        with pytest.raises(razer.RazerError, match="Input Monitoring"):
            razer.set_dpi(mouse, 800)

    def test_handles_are_always_closed(self, bus, mouse):
        bus.statuses = [0x05]
        razer.get_battery_level(mouse)
        razer.get_dpi(mouse)
        assert bus.open_handles == 0

    def test_hid_is_used_from_one_thread(self, bus, mouse, monkeypatch):
        seen = set()
        monkeypatch.setattr(bus, "enumerate", lambda *a: seen.add(threading.get_ident()) or [])
        threads = [threading.Thread(target=razer.scan_razer_devices) for _ in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert seen == {razer._hid_thread}


class TestOperations:
    def test_read_state(self, mouse):
        assert razer.read_state(mouse, "scroll") == {
            "firmware": "1.0", "battery": 35, "charging": False, "dpi": (3200, 3200),
            "stages": (2, [(800, 800), (3200, 3200)]), "poll_rate": 1000,
            "brightness": 33, "effect": {"effect": "static", "color": (10, 20, 30)}}

    def test_settings_survive_a_round_trip(self, mouse, keyboard):
        razer.set_dpi(mouse, 1600, 800)
        assert razer.get_dpi(mouse) == (1600, 800)
        razer.set_brightness(mouse, "scroll", 50)
        assert razer.get_brightness(mouse, "scroll") == 50
        razer.set_poll_rate(mouse, 500)
        assert razer.get_poll_rate(mouse) == 500
        razer.set_poll_rate(keyboard, 8000)
        assert razer.get_poll_rate(keyboard) == 8000

    @pytest.mark.parametrize("state", [
        {"effect": "none"}, {"effect": "spectrum"}, {"effect": "breathing_random"},
        {"effect": "static", "color": (1, 2, 3)}, {"effect": "breathing", "color": (1, 2, 3)},
        {"effect": "breathing_dual", "color": (1, 2, 3), "color2": (4, 5, 6)},
        {"effect": "reactive", "color": (1, 2, 3), "speed": 3},
        {"effect": "wave", "reverse": True}, {"effect": "wave", "reverse": False},
    ], ids=lambda s: "-".join(str(v) for v in s.values()))
    def test_effects_survive_a_round_trip(self, mouse, keyboard, state):
        for device, zone in ((mouse, "scroll"), (keyboard, "all")):
            razer.set_effect(device, zone, **state)
            assert razer.get_effect(device, zone) == state

    def test_dpi_stages_survive_a_round_trip(self, mouse):
        razer.set_dpi_stages(mouse, 1, [(400, 400), (1600, 800)])
        assert razer.get_dpi_stages(mouse) == (1, [(400, 400), (1600, 800)])

    def test_invalid_dpi_stages_never_reach_the_device(self, bus, mouse, keyboard):
        for device, active, stages in ((mouse, 1, []), (mouse, 3, [(400, 400)] * 2), (mouse, 1, [(400, 400)] * 6),
                                       (mouse, 1, [(50, 400)]), (keyboard, 1, [(400, 400)])):
            with pytest.raises(razer.RazerError):
                razer.set_dpi_stages(device, active, stages)
        assert bus.sent == []

    def test_key_colors(self, bus, keyboard, mouse):
        razer.set_key_colors(keyboard, {(1, 2): (9, 8, 7)})
        rows = [r for _, r in bus.sent if (r[6], r[7]) == (0x0F, 0x03)]
        assert len(rows) == 8
        assert rows[1][8:13] == bytes([0, 0, 1, 0, 22]) and rows[1][19:22] == bytes([9, 8, 7])
        assert razer.get_effect(keyboard, "all") == {"effect": "custom"}
        with pytest.raises(razer.RazerError):
            razer.set_key_colors(mouse, {})

    def test_charging(self, bus):
        bus.add(0x00AB)  # Basilisk V3 Pro (Wireless)
        bus.answers[(0x07, 0x84)] = [0, 1]
        assert razer.get_charging_status(razer.scan_razer_devices()[0]) is True

    def test_aa_powered_mouse_is_never_asked_about_charging(self, bus, mouse):
        assert razer.get_charging_status(mouse) is False
        assert bus.sent == []

    def test_unsupported_requests_never_reach_the_device(self, bus, mouse, keyboard):
        for call in (lambda: razer.set_effect(mouse, "logo", "static"),
                     lambda: razer.set_effect(mouse, "scroll", "nope"),
                     lambda: razer.set_brightness(mouse, "logo", 10),
                     lambda: razer.set_dpi(mouse, 99), lambda: razer.set_dpi(mouse, 18001),
                     lambda: razer.set_dpi(keyboard, 800), lambda: razer.set_poll_rate(mouse, 8000)):
            with pytest.raises(razer.RazerError):
                call()
        assert bus.sent == []
        assert razer.get_dpi(keyboard) is None
        assert razer.get_brightness(mouse, "logo") is None

    def test_active_profile_is_used_where_needed(self, bus):
        bus.add(0x02A7, interfaces=(3,))  # Huntsman V3 Pro TKL
        bus.answers[(0x05, 0x84)] = [3]
        razer.set_effect(razer.scan_razer_devices()[0], "all", "static", (1, 2, 3))
        assert bus.sent[-1][1][8] == 3


def test_shared_mode_is_available_in_the_installed_hidapi():
    """Without this function every device fails with "open failed" on macOS."""
    razer._hid_executor.submit(razer._enable_shared_mode).result()
    assert razer._hid_library


@pytest.mark.parametrize("busy", [False, True])
def test_process_exits_cleanly(busy):
    """Regression: hidapi's exit handler crashed once the HID thread was gone.

    Uses the real hidapi, but only lists devices; nothing is sent to them.
    """
    code = "import threading, open_razer.hardware as r\nr.scan_razer_devices()\n"
    if busy:
        code += "threading.Thread(target=lambda: [r.scan_razer_devices() for _ in range(10**6)], daemon=True).start()"
    result = subprocess.run([sys.executable, "-c", code], cwd=Path(razer.__file__).parent.parent,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_state_after_a_recovered_connection_error(bus, mouse):
    bus.open_errors = [OSError("open failed")]
    assert razer.read_state(mouse, "scroll")["battery"] == 35


def test_silent_device_is_given_up_after_two_questions(bus, mouse):
    bus.statuses = [0x04] * 1000
    with pytest.raises(razer.RazerError, match="did not answer"):
        razer.read_state(mouse, "scroll")
    assert len({report[6:8] for _, report in bus.sent}) == 2
