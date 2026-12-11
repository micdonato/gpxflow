#!/usr/bin/env bash
# Build the gpxflow Mac app with Briefcase. Run it on a Mac, from anywhere in the repo.
#
#   packaging/macos/build-mac.sh run   # build and open it, unsigned: try it before shipping
#   packaging/macos/build-mac.sh       # build, sign, notarize: dist/gpxflow-<version>.dmg
#
# Needs: Xcode Command Line Tools (xcode-select --install), uv (https://docs.astral.sh/uv/),
# and for the .dmg a "Developer ID Application" certificate in the keychain, with its team ID
# in GPXFLOW_TEAM (export GPXFLOW_TEAM=XXXXXXXXXX in ~/.zshrc).
# The first notarization asks for your Apple ID and an app-specific password
# (appleid.apple.com → Sign-In and Security → App-Specific Passwords); Briefcase keeps them
# in the keychain for next time.
set -euo pipefail

PYTHON=3.12  # the app ships this Python: Briefcase bundles the one it runs on
mode=${1:-package}

[[ $(uname) == Darwin ]] || { echo "Run this on a Mac." >&2; exit 1; }
xcode-select -p >/dev/null 2>&1 || { echo "Install the Command Line Tools: xcode-select --install" >&2; exit 1; }
command -v uv >/dev/null || { echo "Install uv: curl -LsSf https://astral.sh/uv/install.sh | sh" >&2; exit 1; }
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"

# The icon: Briefcase wants an .icns, made here from the 1024 px PNG.
here=packaging/macos
set_=$here/build/gpxflow.iconset
rm -rf "$set_" && mkdir -p "$set_"
for size in 16 32 128 256 512; do
  sips -z $size $size "$here/icon-1024.png" --out "$set_/icon_${size}x${size}.png" >/dev/null
  sips -z $((size * 2)) $((size * 2)) "$here/icon-1024.png" --out "$set_/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$set_" -o "$here/build/gpxflow.icns"

briefcase() { uv tool run --python "$PYTHON" briefcase "$@"; }

# pywebview needs proxy_tools, which is published only as source, and Briefcase installs only
# wheels on macOS: build that one (pure Python) for it. pyproject points Briefcase here.
uv tool run --python "$PYTHON" --from pip pip wheel -q --no-deps proxy_tools -w "$here/build/wheels"

# Creates the app on the first run; later runs refresh the code, requirements and icon.
briefcase build macOS --update --update-requirements --update-resources

if [[ $mode == run ]]; then
  briefcase run macOS
  exit
fi

TEAM=${GPXFLOW_TEAM:?Set GPXFLOW_TEAM to your Apple team ID (export GPXFLOW_TEAM=XXXXXXXXXX in ~/.zshrc)}
identity=$(security find-identity -v -p codesigning | grep "Developer ID Application" | grep "($TEAM)" | head -1 | sed -E 's/.*"(.*)"/\1/' || true)
if [[ -z $identity ]]; then
  cat >&2 <<EOF
No "Developer ID Application" certificate for team $TEAM in the keychain.
Make one: Xcode → Settings → Accounts → your Apple ID → Manage Certificates → + →
Developer ID Application. Then run this again.
EOF
  exit 1
fi
echo "Signing as: $identity"
briefcase package macOS --identity "$identity"
ls -lh dist/*.dmg
