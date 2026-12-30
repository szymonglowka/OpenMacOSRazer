"""Settings window with real Qt widgets on the offscreen platform."""

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtCore import QSettings  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import razer_common as razer  # noqa: E402
import razer_ui  # noqa: E402


# Kept alive on purpose: if the garbage collector destroys one QSettings while
# another is syncing, Qt deadlocks on its global lock. The app only ever has one.
STORES = []


@pytest.fixture(scope="session")
def qt():
    return QApplication.instance() or QApplication(["test"])


@pytest.fixture
def window(qt, tmp_path):
    windows = []

    def make():
        store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
        STORES.append(store)
        win = razer_ui.MainWindow(store)
        win.show()
        windows.append(win)
        settle(win)
        return win

    yield make
    for win in windows:
        win.close()


def settle(win):
    for _ in range(5):
        win.worker.wait()
        QApplication.processEvents()


def pick(combo, data):
    combo.setCurrentIndex(combo.findData(data))
    combo.activated.emit(combo.currentIndex())


def test_no_device(window, bus):
    win = window()
    assert "No Razer device found" in win.empty.text()
    assert win.pages.currentIndex() == 0


def test_unknown_device_shows_its_id(window, bus):
    bus.add(0xFFF0)
    assert "1532:FFF0" in window().empty.text()


def test_loads_state_without_writing(window, bus, mouse):
    win = window()
    assert win.effect_combo.currentData() == "static"
    assert win.color_button.color() == (10, 20, 30)
    assert (win.brightness.value(), win.dpi_spin.value(), win.poll_combo.currentData()) == (33, 3200, 1000)
    assert "Battery 35%" in win.info.text()
    assert all(report[7] >= 0x80 for _, report in bus.sent)


def test_only_supported_controls_are_visible(window, keyboard):
    win = window()
    assert not win.dpi_spin.isVisible()
    assert not win.zone_combo.isVisible()
    assert win.poll_combo.isVisible()
    pick(win.effect_combo, "wave")
    assert win.direction_row.isVisible() and not win.color_button.isVisible()
    pick(win.effect_combo, "breathing_dual")
    assert win.color2_button.isVisible() and not win.direction_row.isVisible()


def test_changes_reach_the_device(window, mouse):
    win = window()
    win.color_button.set_color((1, 2, 3))
    pick(win.effect_combo, "reactive")
    pick(win.poll_combo, 500)
    win.brightness.setValue(50)
    win._apply_brightness()
    win.dpi_spin.setValue(1600)
    win._apply_dpi()
    settle(win)
    state = razer.read_state(mouse, "scroll")
    assert state["effect"] == {"effect": "reactive", "color": (1, 2, 3), "speed": 1}
    assert (state["poll_rate"], state["brightness"], state["dpi"]) == (500, 50, (1600, 1600))


def test_change_made_right_before_closing_is_applied(window, mouse):
    win = window()
    win.brightness.setValue(70)
    win.close()
    assert razer.get_brightness(mouse, "scroll") == 70


def test_errors_are_shown_in_the_window(window, bus, mouse):
    win = window()
    bus.open_errors = [OSError("open failed")] * 2
    pick(win.poll_combo, 500)
    settle(win)
    assert "Input Monitoring" in win.status.text()


def test_unreachable_device_is_explained(window, bus, mouse):
    bus.open_errors = [OSError("open failed")] * 100
    assert "Input Monitoring" in window().status.text()


def test_silent_device_is_explained(window, bus, mouse):
    bus.statuses = [0x04] * 1000
    assert "did not answer" in window().status.text()


def test_effect_is_remembered_when_the_device_cannot_report_it(window, bus):
    bus.add(0x0046)  # Mamba Tournament Edition: older protocol without read-back
    win = window()
    win.color_button.set_color((9, 8, 7))
    pick(win.effect_combo, "breathing")
    settle(win)
    again = window()
    assert again.effect_combo.currentData() == "breathing"
    assert again.color_button.color() == (9, 8, 7)


def test_switching_devices(window, mouse, keyboard):
    win = window()
    for i in range(win.device_combo.count()):
        win.device_combo.setCurrentIndex(i)
        win.device_combo.activated.emit(i)
        settle(win)
        assert win.dpi_spin.isVisible() == ("dpi" in win.get_selected_device()["spec"])


def test_every_known_device_can_be_shown(window, bus):
    win = window()
    for pid, spec in razer.DEVICES.items():
        bus.entries.clear()
        bus.add(pid, interfaces=(spec.get("interface") or 0,))
        win.refresh_devices()
        settle(win)
        assert win.get_selected_device()["pid"] == pid
