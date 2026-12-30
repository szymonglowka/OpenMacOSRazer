#!/bin/bash
# Builds dist/Razer-Battery-v<version>-macOS-<architecture>.zip from a clean virtual environment.
#
# Without further settings the app is signed ad hoc, and macOS warns about it once.
# To build an app that opens without a warning you need a paid Apple Developer account:
#   SIGN_IDENTITY   name of your "Developer ID Application" certificate
#   NOTARY_PROFILE  name you gave to: xcrun notarytool store-credentials <name>
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-python3}"
VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' open_razer/__init__.py)"
APP="dist/Razer Battery.app"
ZIP="dist/Razer-Battery-v${VERSION}-macOS-$(uname -m).zip"
VENV="build/venv"

rm -rf build dist
"$PYTHON" -m venv "$VENV"
"$VENV/bin/pip" install --quiet --require-hashes -r requirements.lock
"$VENV/bin/pyinstaller" --log-level WARN --noconfirm razer-battery.spec   # also signs the app ad hoc
rm -rf "dist/Razer Battery"               # intermediate folder

codesign --verify --deep --strict "$APP"
ditto -c -k --keepParent "$APP" "$ZIP"    # unlike zip, keeps symlinks and signatures
if [ -n "${NOTARY_PROFILE:-}" ]; then
    : "${SIGN_IDENTITY:?Notarization needs SIGN_IDENTITY}"
    xcrun notarytool submit "$ZIP" --keychain-profile "$NOTARY_PROFILE" --wait
    xcrun stapler staple "$APP"           # the app then opens even without internet
    rm "$ZIP"
    ditto -c -k --keepParent "$APP" "$ZIP"
    spctl --assess --type execute "$APP"
fi
shasum -a 256 "$ZIP"
