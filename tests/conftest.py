"""Shared fixtures. Tests never touch real devices, settings or login items."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import razer_common  # noqa: E402
import razer_remap  # noqa: E402
import settings  # noqa: E402
from razer_protocol import calculate_crc  # noqa: E402

BASILISK, BLACKWIDOW = 0x00B9, 0x028D
CONTROL_DESCRIPTOR = [0x06, 0x00, 0xFF, 0x75, 0x08, 0x95, 0x5A, 0xB1, 0x01]  # 90-byte feature report
PLAIN_DESCRIPTOR = [0x05, 0x01, 0x75, 0x08, 0x95, 0x03, 0xB1, 0x01]


class FakeHid:
    """hidapi stand-in with a small Razer firmware behind it.

    `answers` maps (class, command) to response arguments; a write is stored
    under its matching read command. `statuses` forces status bytes, one per read.
    """

    def __init__(self):
        self.entries, self.answers, self.statuses = [], {}, []
        self.sent, self.opened = [], []
        self.open_errors, self.corrupt_crc, self.open_handles = [], False, 0
        self.descriptors = {}

    def add(self, pid, interfaces=(0, 1, 2), serial="S1"):
        for number in interfaces:
            for usage in (1, 2):  # hidapi repeats a path per usage page
                self.entries.append({"product_id": pid, "path": f"{pid:04X}-{number}".encode(),
                                     "interface_number": number, "serial_number": serial,
                                     "product_string": f"Product {pid:04X}", "usage": usage})

    def enumerate(self, vid, pid):
        return self.entries

    def device(self):
        return FakeHandle(self)


class FakeHandle:
    def __init__(self, bus):
        self.bus = bus

    def open_path(self, path):
        if self.bus.open_errors:
            raise self.bus.open_errors.pop(0)
        self.path = path
        self.bus.opened.append(path)
        self.bus.open_handles += 1

    def close(self):
        self.bus.open_handles -= 1

    def get_report_descriptor(self):
        return self.bus.descriptors.get(self.path, PLAIN_DESCRIPTOR)

    def send_feature_report(self, data):
        report = data[1:]
        self.bus.sent.append((self.path, report))
        self.request = report
        if report[7] < 0x80:
            self.bus.answers[(report[6], report[7] | 0x80)] = list(report[8:88])
        return len(data)

    def get_feature_report(self, report_id, length):
        response = bytearray(self.request)
        response[0] = self.bus.statuses.pop(0) if self.bus.statuses else 0x02
        if self.request[7] >= 0x80:
            args = self.bus.answers.get((self.request[6], self.request[7]))
            if args is None:
                response[0] = 0x05
            else:
                response[8:8 + len(args)] = bytes(args)
        response[88] = calculate_crc(response) ^ (0xFF if self.bus.corrupt_crc else 0)
        return [0] + list(response)


@pytest.fixture
def bus(monkeypatch):
    fake = FakeHid()
    monkeypatch.setattr(razer_common, "hid", fake)
    monkeypatch.setattr(razer_common, "_enable_shared_mode", lambda: None)
    monkeypatch.setattr(razer_common, "time", SimpleNamespace(sleep=lambda _: None))
    return fake


@pytest.fixture
def mouse(bus):
    """A connected Basilisk V3 X HyperSpeed at 35% battery."""
    bus.add(BASILISK)
    bus.answers.update({(0x07, 0x80): [0, 0x59], (0x04, 0x85): [0, 0x0C, 0x80, 0x0C, 0x80],
                        (0x04, 0x86): [1, 2, 2, 1, 3, 32, 3, 32, 0, 0, 2, 12, 128, 12, 128],
                        (0x00, 0x85): [1], (0x00, 0x81): [1, 0], (0x0F, 0x84): [1, 1, 0x54],
                        (0x0F, 0x82): [0, 1, 1, 0, 0, 1, 10, 20, 30]})
    return razer_common.scan_razer_devices()[0]


@pytest.fixture
def keyboard(bus):
    bus.add(BLACKWIDOW, interfaces=(0, 1, 2, 3, 4), serial="")
    bus.answers.update({(0x00, 0xC0): [0, 0x08]})
    return next(d for d in razer_common.scan_razer_devices() if d["pid"] == BLACKWIDOW)


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "CONFIG_FILE", str(tmp_path / "settings.json"))


@pytest.fixture(autouse=True)
def hidutil(monkeypatch):
    """Records key mappings instead of changing the keyboard of the developer."""
    calls = []
    monkeypatch.setattr(razer_remap, "subprocess", SimpleNamespace(
        run=lambda command, **_: calls.append(command), SubprocessError=subprocess.SubprocessError))
    return calls
