"""Looks for a newer release on GitHub. The only network access of the apps, off by default."""

import json
import re
import subprocess

from open_razer import VERSION
from open_razer.hardware import RazerError

API = "https://api.github.com/repos/szymonglowka/OpenMacOSRazer/releases/latest"
PAGE = "https://github.com/szymonglowka/OpenMacOSRazer/releases/latest"


def _numbers(version):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return tuple(map(int, match.groups())) if match else None


def newer_version():
    """The version number of a newer release, or None. Raises RazerError if GitHub does not answer."""
    try:  # curl uses the certificates of macOS; sends nothing but the request itself
        result = subprocess.run(["/usr/bin/curl", "--silent", "--fail", "--proto", "=https", "--max-time", "15",
                                 "--max-filesize", "1000000", "--user-agent", "OpenRazer", API],
                                capture_output=True, timeout=20, check=True)
        tag = json.loads(result.stdout)["tag_name"]
        latest = _numbers(tag)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e:
        raise RazerError("GitHub did not answer. Try again later.") from e
    return tag.lstrip("v") if latest and latest > _numbers(VERSION) else None
