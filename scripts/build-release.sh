#!/bin/bash
# Builds dist/Razer-Battery-v<version>-macOS-<architecture>.zip from a clean virtual environment.
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-python3}"
VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' setup.py)"
APP="dist/Razer Battery.app"
ZIP="dist/Razer-Battery-v${VERSION}-macOS-$(uname -m).zip"
VENV="build/venv"

# py2app copies the interpreter from a framework build (python.org or Homebrew)
if [ -z "$("$PYTHON" -c 'import sysconfig; print(sysconfig.get_config_var("PYTHONFRAMEWORK") or "")')" ]; then
    echo "$PYTHON is not a framework build. Use Python from python.org or Homebrew:" >&2
    echo "  PYTHON=/opt/homebrew/bin/python3 $0" >&2
    exit 1
fi

rm -rf build dist
"$PYTHON" -m venv "$VENV"
# The menu bar app does not use PyQt6, and py2app fails to analyse it
grep -v PyQt6 requirements.txt > build/requirements.txt
"$VENV/bin/pip" install --quiet setuptools "py2app>=0.28" -r build/requirements.txt
"$VENV/bin/python" setup.py --quiet py2app

codesign --force --deep --sign - "$APP"   # ad-hoc: required to run on Apple silicon
codesign --verify --deep "$APP"
ditto -c -k --keepParent "$APP" "$ZIP"    # unlike zip, keeps symlinks and signatures
shasum -a 256 "$ZIP"
