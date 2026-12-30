#!/bin/bash
# Builds dist/Razer-Battery-v<version>-macOS-<architecture>.zip from a clean virtual environment.
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-python3}"
VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' razer-battery.spec)"
APP="dist/Razer Battery.app"
ZIP="dist/Razer-Battery-v${VERSION}-macOS-$(uname -m).zip"
VENV="build/venv"

rm -rf build dist
"$PYTHON" -m venv "$VENV"
"$VENV/bin/pip" install --quiet -r requirements-dev.txt
"$VENV/bin/pyinstaller" --log-level WARN --noconfirm razer-battery.spec   # also signs the app ad hoc
rm -rf "dist/Razer Battery"               # intermediate folder

codesign --verify --deep --strict "$APP"
ditto -c -k --keepParent "$APP" "$ZIP"    # unlike zip, keeps symlinks and signatures
shasum -a 256 "$ZIP"
