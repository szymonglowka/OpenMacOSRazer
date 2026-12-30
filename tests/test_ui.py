"""Settings window with real Qt widgets on the offscreen platform."""

import time

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtCore import QEvent, QModelIndex, QPoint, QSettings, Qt  # noqa: E402
from PyQt6.QtGui import QKeyEvent  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from open_razer import hardware as razer  # noqa: E402
from open_razer.ui import dialogs as razer_dialogs  # noqa: E402
from open_razer import history as razer_history  # noqa: E402
from open_razer import state as razer_state  # noqa: E402
from open_razer import claude_code, login, meetings, onboard, settings  # noqa: E402
from open_razer.settings import Settings  # noqa: E402
from open_razer.ui import assign, theme  # noqa: E402
from open_razer.ui import window as razer_ui  # noqa: E402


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
    for _ in range(20):  # the buttons of a keyboard arrive in small groups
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
    assert win.battery.text() == "Battery 35%"
    assert all(report[7] >= 0x80 for _, report in bus.sent)


def test_only_supported_controls_are_visible(window, keyboard):
    win = window()
    win.show_tab("performance")
    assert not win.dpi_spin.isVisible() and win.poll_combo.isVisible()
    win.show_tab("lighting")
    assert not win.zone_combo.isVisible()
    pick(win.effect_combo, "wave")
    assert win.reverse.isVisible() and not win.color_button.isVisible()
    pick(win.effect_combo, "breathing_dual")
    assert win.color2_button.isVisible() and not win.reverse.isVisible()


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


def test_dpi_steps(window, mouse):
    win = window()
    assert win.stages_edit.text() == "800, 3200"
    win.stages_edit.setText("400, 1600x800")
    win._apply_stages()
    settle(win)
    assert razer.get_dpi_stages(mouse) == (2, [(400, 400), (1600, 800)])
    win.stages_edit.setText("fast")
    win._apply_stages()
    assert "numbers" in win.status.text()


def test_key_colors_are_applied_and_remembered(window, keyboard):
    win = window()
    pick(win.effect_combo, "custom")
    settle(win)
    win.show_tab("lighting")
    assert win.btn_keys.isVisible()
    assert razer.get_effect(keyboard, "all") == {"effect": "custom"}
    win._apply_key_colors(keyboard, {(1, 2): (9, 8, 7)})
    settle(win)
    assert razer_state.key_colors(keyboard["pid"]) == {(1, 2): (9, 8, 7)}
    assert window().effect_combo.currentData() == "custom"


def test_key_grid_paints_with_mouse_and_keyboard(qt, keyboard):
    grid = razer_dialogs.KeyGrid(keyboard["spec"]["frame"], {})
    grid.brush = (1, 2, 3)
    grid.resize(23 * 36, 8 * 32)
    grid.show()
    QTest.mouseClick(grid, Qt.MouseButton.LeftButton, pos=QPoint(2 * 36 + 5, 32 + 5))
    QTest.keyClick(grid, Qt.Key.Key_Right)
    QTest.keyClick(grid, Qt.Key.Key_Space)
    assert grid.colors == {(1, 2): (1, 2, 3), (1, 3): (1, 2, 3)}
    assert razer_dialogs.key_label(2, 2, grid.frame) == "Q"


def test_remap_dialog_rejects_duplicate_keys(qt, keyboard):
    dialog = razer_dialogs.RemapDialog(None, keyboard, {"F1": "Mute"})
    dialog.add_row("F1", "Escape")
    dialog._save()
    assert dialog.error.text() and not dialog.result()
    dialog._remove()
    dialog._save()
    assert dialog.result() and dialog.mapping() == {"F1": "Mute"}


def test_profiles(window, mouse, monkeypatch):
    monkeypatch.setattr(razer_ui.QInputDialog, "getText", lambda *a, **k: (" Game ", True))
    win = window()
    win._save_profile()
    settle(win)
    razer.set_dpi(mouse, 800)
    razer.set_brightness(mouse, "scroll", 90)
    win._apply_profile("Game")
    settle(win)
    assert "applied" in win.status.text()
    assert (razer.get_dpi(mouse), razer.get_brightness(mouse, "scroll")) == ((3200, 3200), 33)
    monkeypatch.setattr(razer_ui.QMessageBox, "question", lambda *a: razer_ui.QMessageBox.StandardButton.Yes)
    assert "Game" in [a.text() for a in win.profile_menu.actions()]
    win._delete_profile("Game")
    assert razer_state.profile_names() == []
    assert not {"Game", "Delete"} & {a.text() for a in win.profile_menu.actions()}


def show(win, name):
    index = next(i for i in range(win.device_combo.count()) if name in win.device_combo.itemText(i))
    win.device_combo.setCurrentIndex(index)
    win.device_combo.activated.emit(index)
    settle(win)


def click(drawing, button):
    drawing.grab()  # places the buttons
    QTest.mouseClick(drawing, Qt.MouseButton.LeftButton, pos=drawing._areas[button][0].center().toPoint())


def press(widget, key, code, modifiers=Qt.KeyboardModifier.NoModifier, release=True):
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease)[:1 + release]:
        QApplication.sendEvent(widget, QKeyEvent(kind, key, modifiers, 0, code, 0))


def test_mouse_button_gets_a_shortcut(window, mouse):
    win = window()
    click(win.buttons_drawing, 0x04)
    assert win.assign.title.text() == "Back button" and "Back" in win.assign.now.text()
    pick_kind(win, "Keyboard shortcut")
    win.assign.shortcut.listen.setChecked(True)
    press(win.assign.shortcut.listen, Qt.Key.Key_C, 8, Qt.KeyboardModifier.ControlModifier)
    assert not win.assign.shortcut.listen.isChecked()
    win.assign.btn_save.click()
    settle(win)
    assert onboard.describe(onboard.read(mouse, 0x04)) == "⌘C" and "⌘C" in win.assign.now.text()
    win.assign.btn_reset.click()
    settle(win)
    assert onboard.read(mouse, 0x04) == onboard.factory(mouse, 0x04)


def pick_kind(win, text):
    win.assign.kind.setCurrentText(text)
    win.assign.kind.activated.emit(win.assign.kind.currentIndex())


def test_mouse_offers_no_macros(window, mouse):
    win = window()
    click(win.buttons_drawing, 0x05)
    assert win.assign.editors.currentWidget().choice.currentText() == "Forward"
    click(win.buttons_drawing, 0x60)
    assert win.assign.kind.currentText() == "DPI" and win.assign.kind.findText("Macro") < 0


def test_macro_is_recorded_and_shown_again(window, keyboard):
    win = window()
    win.buttons_drawing.select(0xA0)
    pick_kind(win, "Macro")
    macro = win.assign.macro
    macro.record.setChecked(True)
    press(macro.record, Qt.Key.Key_A, 0)
    press(macro.record, Qt.Key.Key_Tab, 48, release=False)  # Tab must not move the focus, and is released at the end
    macro.record.setChecked(False)
    a, tab = onboard.USAGES["A"], onboard.USAGES["Tab"]
    assert [s for s in macro.steps if s[0] != "wait"] == [("down", a), ("up", a), ("down", tab), ("up", tab)]
    macro.times.setValue(2)
    win.assign.btn_save.click()
    settle(win)
    assert "saved" in win.status.text()
    win.assign.macro.set_steps([])
    win.buttons_drawing.select(0xA0)
    settle(win)
    assert win.assign.macro.steps[0] == ("down", a) and win.assign.macro.times.value() == 2


def test_empty_macro_is_explained(window, keyboard):
    win = window()
    win.buttons_drawing.select(0xA1)
    pick_kind(win, "Macro")
    win.assign.btn_save.click()
    settle(win)
    assert "empty" in win.status.text()


def test_reset_all_buttons(window, mouse, monkeypatch):
    onboard.assign(mouse, 0x05, onboard.off())
    win = window()
    monkeypatch.setattr(assign.QMessageBox, "question", lambda *a: assign.QMessageBox.StandardButton.Yes)
    win.buttons_drawing.select(0x05)
    win.assign.btn_reset_all.click()
    settle(win)
    assert onboard.read(mouse, 0x05) == onboard.factory(mouse, 0x05)


def test_buttons_can_be_reached_with_the_keyboard(window, mouse):
    win = window()
    win.buttons_drawing.grab()
    QTest.keyClick(win.buttons_drawing, Qt.Key.Key_Right)
    assert win.assign.button in onboard.layout(mouse)["factory"]
    assert win.assign.title.text() in win.buttons_drawing.accessibleName()


def test_other_keyboards_use_macos_remapping(window, bus):
    bus.add(0x0221)
    win = window()
    win.show_tab("buttons")
    assert win.btn_remap.isVisible() and not win.assign.isVisible()


def test_switching_devices_with_buttons(window, mouse, keyboard):
    win = window()
    for name, button in (("Basilisk", 0x60), ("BlackWidow", 0xA0), ("Basilisk", 0x60)):
        show(win, name)
        win.show_tab("buttons")
        click(win.buttons_drawing, button)
        assert win.assign.button == button


def test_lights_off_settings_are_saved(window, mouse):
    win = window()
    pick(win.idle_combo, 5)
    win.sleep_switch.click()
    saved = Settings()
    assert (saved.get("lights_off_idle"), saved.get("lights_off_on_sleep")) == (5, True)


def test_both_themes_have_readable_text():
    def light(color):
        parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    def contrast(a, b):
        high, low = sorted((light(a), light(b)), reverse=True)
        return (high + 0.05) / (low + 0.05)

    assert contrast(theme.INK, theme.LIME) >= 4.5
    for t in (theme.DARK, theme.LIGHT):
        for text in (t.text, t.muted, t.mark, t.danger):
            assert contrast(text, t.card) >= 4.5 and contrast(text, t.page) >= 4.5


def test_untested_device_offers_a_report(window, bus):
    bus.add(0x0046)
    text = window().info.text()
    assert "Tell us how it works" in text and "template=device_report.yml" in text and "0046" in text


def test_battery_chart(window, mouse):
    now = int(time.time())
    for hours, level in ((30, 60), (20, 50), (0, 40)):
        razer_history.record(mouse["pid"], level, False, now - hours * 3600)
    win = window()
    win.show_tab("device")
    assert win.chart.isVisible() and not win.chart.grab().isNull()
    assert "About 2 days left" in win.info.text()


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
        win.show_tab("performance")
        assert win.dpi_spin.isVisible() == ("dpi" in win.get_selected_device()["spec"])


def test_every_known_device_can_be_shown(window, bus):
    win = window()
    for pid, spec in razer.DEVICES.items():
        bus.entries.clear()
        bus.add(pid, interfaces=(spec.get("interface") or 0,))
        win.refresh_devices()
        settle(win)
        assert win.get_selected_device()["pid"] == pid


# --- Found in the 1.4.0 audit ---

def test_brightness_set_by_the_user_wins_over_the_idle_restore(window, bus, mouse):
    razer_state.lights_off([mouse])
    win = window()
    win.brightness.setValue(80)
    win._apply_brightness()
    settle(win)
    razer_state.lights_on([mouse])
    assert razer.get_brightness(mouse, "scroll") == 80


def test_a_modifier_key_is_not_turned_into_the_previous_shortcut(window, keyboard):
    win = window()
    win.buttons_drawing.select(0x1F)  # A
    win.buttons_drawing.select(0x2C)  # left Shift
    assert win.assign.shortcut.function() == onboard.key(0, onboard.MODIFIERS["⇧"])
    win.buttons_drawing.select(0xA0)  # M1 does nothing that a shortcut could describe
    win.assign.btn_save.click()
    settle(win)
    assert "Choose a key" in win.assign.now.text()
    assert onboard.read(keyboard, 0xA0) == onboard.factory(keyboard, 0xA0)


def test_a_key_pressed_with_command_is_released_at_once(window, keyboard):
    win = window()
    win.buttons_drawing.select(0xA0)
    macro = win.assign.macro
    macro.record.setChecked(True)
    press(macro.record, Qt.Key.Key_Control, 55, release=False)
    press(macro.record, Qt.Key.Key_V, 9, Qt.KeyboardModifier.ControlModifier, release=False)
    QApplication.sendEvent(macro.record, QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_Control,
                                                   Qt.KeyboardModifier.NoModifier, 0, 55, 0))
    macro.record.setChecked(False)
    command, v = onboard.USAGES["Left Command (Win)"], onboard.USAGES["V"]
    assert [s for s in macro.steps if s[0] != "wait"] == [("down", command), ("down", v), ("up", v), ("up", command)]


def test_stored_macro_does_not_replace_a_new_recording(window, keyboard):
    a, b = onboard.USAGES["A"], onboard.USAGES["B"]
    onboard.assign_macro(keyboard, 0xA0, [("down", a), ("up", a)])
    win = window()
    win.buttons_drawing.select(0xA0)  # starts loading the stored steps
    win.assign.macro.record.setChecked(True)
    press(win.assign.macro.record, Qt.Key.Key_B, 11)
    settle(win)
    assert [s for s in win.assign.macro.steps if s[0] != "wait"] == [("down", b), ("up", b)]


def test_change_during_the_first_read_keeps_the_rest(window, mouse):
    win = window()
    win._load_state()
    win.brightness.setValue(60)
    win._flush()
    settle(win)
    assert win.battery.text() == "Battery 35%" and win.brightness.value() == 60


def test_change_right_before_refresh_is_applied(window, mouse):
    win = window()
    win.dpi_spin.setValue(1600)
    win.refresh_devices()
    settle(win)
    assert razer.get_dpi(mouse) == (1600, 1600) and win.dpi_spin.value() == 1600


def test_unplugging_during_a_read(window, bus, mouse):
    win = window()
    win._load_state()
    win._apply_profile("missing")
    bus.entries.clear()
    win.refresh_devices()
    settle(win)
    assert win.pages.currentIndex() == 0 and win.battery.text() == ""


def test_left_arrow_starts_at_the_last_button(window, mouse):
    win = window()
    win.buttons_drawing.grab()
    QTest.keyClick(win.buttons_drawing, Qt.Key.Key_Left)
    assert win.buttons_drawing.current == list(win.buttons_drawing._areas)[-1]


def test_settings_changed_in_the_menu_appear_in_the_window(window, mouse):
    win = window()
    Settings().set("lights_off_idle", 30)
    QApplication.sendEvent(win, QEvent(QEvent.Type.ActivationChange))
    assert win.idle_combo.currentData() == 30


def test_window_follows_the_system_appearance(window, monkeypatch, mouse):
    win = window()
    for expected in (theme.DARK, theme.LIGHT):
        monkeypatch.setattr(theme, "current", lambda t=expected: t)
        QApplication.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Unknown)
        assert win.styleSheet() == theme.style_sheet(expected)


# --- 1.5.0 ---

def test_second_layer(window, mouse):
    win = window()
    win.show_tab("buttons")
    win.buttons_drawing.select(4)
    win.layer_buttons[onboard.SHIFT].click()
    assert win.assign.button == 4 | onboard.SHIFT and not win.layer_hint.isVisible()
    win.assign.kind.setCurrentText("Keyboard shortcut")
    win.assign._kind_changed()
    win.assign.shortcut.show_function(onboard.key(onboard.USAGES["A"]))
    win.assign.btn_save.click()
    settle(win)
    assert onboard.describe(onboard.read(mouse, 4 | onboard.SHIFT)) == "A"
    assert onboard.read(mouse, 4) == onboard.factory(mouse, 4)
    onboard.assign(mouse, 0x39, onboard.off())  # the button that turns the layer on
    win._load_buttons()
    settle(win)
    assert win.layer_hint.isVisible()


def test_mac_action(window, mouse):
    from open_razer import actions
    win = window()
    win.show_tab("buttons")
    win.buttons_drawing.select(4)
    win.assign.kind.setCurrentText("On this Mac")
    win.assign._kind_changed()
    win.assign.mac.set_app("com.apple.Notes", "Notes")
    win.assign.btn_save.click()
    settle(win)
    assert "Open Notes" in win.assign.now.text() and actions.load()[0]["value"] == "com.apple.Notes"
    win.assign.btn_reset.click()
    settle(win)
    assert actions.load() == {} and onboard.read(mouse, 4) == onboard.factory(mouse, 4)


def test_macro_editor_library_and_order(window, keyboard, monkeypatch):
    win = window()
    editor = win.assign.macro
    a = onboard.USAGES["A"]
    editor.set_steps([("down", a), ("wait", 100), ("up", a)])
    monkeypatch.setattr(assign.QInputDialog, "getInt", lambda *args: (250, True))
    editor.list.setCurrentRow(1)
    editor._edit()
    assert editor.steps[1] == ("wait", 250)
    monkeypatch.setattr(assign.QInputDialog, "getText", lambda *args: ("Hello", True))
    editor._save_to_library()
    editor.set_steps([])
    editor._fill_library()
    editor.library_menu.actions()[0].trigger()
    assert editor.steps == [("down", a), ("wait", 250), ("up", a)]
    editor.list.model().moveRow(QModelIndex(), 1, QModelIndex(), 0)
    assert editor.steps[0] == ("wait", 250)


def test_app_profiles_dialog(window, mouse):
    win = window()
    dialog = razer_dialogs.AppProfilesDialog(win, {"a": {"name": "A", "profile": "Work"}}, ["Game", "Work"])
    dialog.add_app("b", "B")
    dialog.add_app("b", "B")
    assert dialog.rules() == {"a": {"name": "A", "profile": "Work", "wheel": ""},
                              "b": {"name": "B", "profile": "", "wheel": ""}}
    gone = razer_dialogs.AppProfilesDialog(win, {"a": {"name": "A", "profile": "Deleted", "wheel": "tabs"}}, ["Game"])
    assert gone.rules()["a"] == {"name": "A", "profile": "", "wheel": "tabs"}
    dialog.table.setCurrentCell(0, 0)
    dialog._remove()
    assert list(dialog.rules()) == ["b"]


def test_backup_through_the_window(window, mouse, tmp_path, monkeypatch):
    win, path = window(), str(tmp_path / "b.json")
    onboard.assign(mouse, 4, onboard.key(onboard.USAGES["A"]))
    monkeypatch.setattr(razer_ui.QFileDialog, "getSaveFileName", lambda *a: (path, ""))
    monkeypatch.setattr(razer_ui.QFileDialog, "getOpenFileName", lambda *a: (path, ""))
    monkeypatch.setattr(razer_ui.QMessageBox, "question", lambda *a: razer_ui.QMessageBox.StandardButton.Yes)
    win._save_backup()
    settle(win)
    assert win.status.text() == "Backup saved"
    onboard.reset(mouse, 4)
    win._restore_backup()
    settle(win)
    assert onboard.describe(onboard.read(mouse, 4)) == "A"
    with open(path, "w") as f:
        f.write("no backup")
    win._restore_backup()
    assert "not a backup" in win.status.text()


def test_window_shows_normal_settings_after_a_game(window, mouse):
    razer.set_dpi(mouse, 800)
    razer_state.save_profile("Game", [mouse])
    razer.set_dpi(mouse, 3200)
    razer_state.use_app_profile("Game", [mouse])
    win = window()
    assert win.dpi_spin.value() == 800
    razer_state.end_app_profile([mouse])  # the menu bar app does this
    QTest.qWait(600)
    settle(win)
    assert win.dpi_spin.value() == 3200


def test_macros_to_and_from_a_file(window, keyboard, tmp_path, monkeypatch):
    editor, path, a = window().assign.macro, str(tmp_path / "m.json"), onboard.USAGES["A"]
    monkeypatch.setattr(assign.QFileDialog, "getSaveFileName", lambda *args: (path, ""))
    monkeypatch.setattr(assign.QFileDialog, "getOpenFileName", lambda *args: (path, ""))
    warnings = []
    monkeypatch.setattr(assign.QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    razer_state.save_macro("Hi", [("down", a)])
    editor._export()
    razer_state.save_macro("Hi", [("down", a), ("wait", 9)])
    editor._import()
    editor._import()  # nothing twice
    assert sorted(razer_state.macros()) == ["Hi", "Hi 2"] and not warnings
    with open(path, "w") as f:
        f.write('{"format": "open-razer-macros", "macros": {"x": [["run", 1]]}}')
    editor._import()
    assert warnings == ["This file has no macros of this app."]


def test_recipe_becomes_a_profile(window, mouse, keyboard, monkeypatch):
    from open_razer import recipes
    win = window()
    with open("gallery/recipes.json") as f:
        found = recipes.parse_gallery(f.read())
    monkeypatch.setattr(razer_ui.RecipesDialog, "exec", lambda self: self.list.setCurrentRow(1) or True)
    win._choose_recipe("Gallery", found, "")
    settle(win)
    win._choose_recipe("Gallery", found, "")
    settle(win)
    assert razer_state.profile_names() == ["WASD", "WASD 2"] and "WASD 2" in win.status.text()
    win._apply_profile("WASD")
    settle(win)
    assert razer.get_dpi(mouse) == (800, 800)
    assert razer_state.key_colors(keyboard["pid"])[2, 3] == (0xB8, 0xFF, 0x3D)
    win._choose_recipe("Gallery", [], "No network")
    assert win.status.text() == "No network"


# --- App tab ---

def test_app_settings_reach_the_menu_bar_app(window, mouse):
    win, other = window(), settings.Settings()
    win.show_tab("app")
    assert win.alert_combo.currentData() == 20 and not win.login_switch.isChecked()
    pick(win.poll_every_combo, 60)
    pick(win.display_combo, "icon_only")
    pick(win.key_battery_combo, "low")
    pick(win.alert_combo, 0)
    win.login_switch.click()
    win.dpi_switch.click()
    assert other.reload_if_changed() and other.alert_at() == 0 and login.enabled()
    assert [other.get(k) for k in ("poll_interval", "display_mode", "key_battery", "dpi_popup")] \
        == [60, "icon_only", "low", False]
    win.login_switch.click()
    assert not login.enabled()


def test_connect_claude_in_the_window(window, mouse):
    win = window()
    pick(win.claude_combo, "asks")
    assert "claude_status.sh" in open(claude_code.config_path()).read() and "connected" in win.status.text()
    pick(win.claude_combo, "off")
    assert "claude_status.sh" not in open(claude_code.config_path()).read()
    with open(claude_code.config_path(), "w") as f:
        f.write("{broken")
    pick(win.claude_combo, "all")
    assert win.claude_combo.currentData() == "off" and "Nothing was changed" in win.status.text()


@pytest.mark.parametrize("granted", [True, False])
def test_meetings_need_the_calendar(window, monkeypatch, mouse, granted):
    monkeypatch.setattr(meetings, "ask", lambda answered: answered(granted))
    win = window()
    win.meetings_switch.click()
    assert win.meetings_switch.isChecked() == win.settings.get("meetings") == granted
    assert ("System Settings" in win.status.text()) != granted


def test_window_shows_what_the_menu_changed(window, mouse):
    win = window()
    settings.Settings().set("claude_keys", "asks")
    login.set_enabled(True)
    win.changeEvent(QEvent(QEvent.Type.ActivationChange))
    assert win.claude_combo.currentData() == "asks" and win.login_switch.isChecked()
