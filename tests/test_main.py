import builtins
import logging

import pytest

from open_razer import cli as main


@pytest.fixture(autouse=True)
def log_to_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "LOG_PATH", str(tmp_path / "app.log"))
    yield
    for handler in logging.getLogger().handlers[:]:
        if isinstance(handler, logging.FileHandler):
            logging.getLogger().removeHandler(handler)
            handler.close()


def test_list(capsys, bus, mouse):
    bus.add(0xFFF0)
    assert main.main(["--list"]) == 0
    out = capsys.readouterr().out
    assert "[1532:00B9] type=mouse interface=0 firmware=1.0 verified" in out
    assert "[1532:FFF0] NOT SUPPORTED YET" in out


def test_list_without_devices(capsys, bus):
    main.main(["--list"])
    assert "No Razer devices found." in capsys.readouterr().out


def test_missing_dependency_is_explained(monkeypatch):
    real_import = builtins.__import__

    def fail(name, *args, **kwargs):
        if name.startswith("PyQt6"):
            raise ImportError("No module named 'PyQt6'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fail)
    with pytest.raises(SystemExit, match="requirements.txt"):
        main.main([])
