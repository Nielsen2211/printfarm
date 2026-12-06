#!/usr/bin/env bash
# Build the Mac installer on a Mac: dist/PrintFarm-<version>.pkg (Apple chip and Intel in one file).
#   packaging/macos/build.sh
# Bundles its own Python, so the Mac needs nothing installed. Intel's Python is set up under Rosetta.
# Optional signing: set MAC_INSTALLER_IDENTITY="Developer ID Installer: Name (TEAMID)" (then notarize the .pkg).
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT="$(pwd)"
HERE="$ROOT/packaging/macos"
VERSION="$(python3 -c 'import re; print(re.search(r"__version__ = \"(.+?)\"", open("app/__init__.py").read()).group(1))')"
WORK="$ROOT/build/macos"
STAGE="$WORK/root"
rm -rf "${WORK:?}"
mkdir -p "$STAGE/Library/PrintFarm" "$ROOT/dist"
B="$STAGE/Library/PrintFarm"

AUTH=()
if [ -n "${GITHUB_TOKEN:-}" ]; then AUTH=(-H "Authorization: Bearer $GITHUB_TOKEN"); fi
REL="$(curl -fsSL ${AUTH[@]+"${AUTH[@]}"} https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest)"
for arch in aarch64 x86_64; do
  url="$(printf '%s' "$REL" | python3 -c "
import json, re, sys
for a in json.load(sys.stdin)['assets']:
    if re.match(r'^cpython-3\.12\.\d+\+\d+-$arch-apple-darwin-install_only\.tar\.gz$', a['name']):
        print(a['browser_download_url']); break")"
  [ -n "$url" ] || { echo "No $arch Python found"; exit 1; }
  echo "Python ($arch): $(basename "$url")"
  if [ "$arch" = aarch64 ]; then dir="$B/python-arm64"; else dir="$B/python-x86_64"; fi
  mkdir -p "$WORK/$arch"
  curl -fsSL "$url" | tar -xz -C "$WORK/$arch"
  mv "$WORK/$arch/python" "$dir"
  if [ "$arch" = x86_64 ] && [ "$(uname -m)" = arm64 ]; then
    arch -x86_64 "$dir/bin/python3" -m pip install --quiet --disable-pip-version-check --no-warn-script-location -r requirements.txt
  else
    "$dir/bin/python3" -m pip install --quiet --disable-pip-version-check --no-warn-script-location -r requirements.txt
  fi
done

mkdir -p "$B/printfarm"
cp -R app run.py requirements.txt "$B/printfarm/"
find "$B" -name __pycache__ -type d -prune -exec rm -rf {} +
install -m 755 "$HERE/start.sh" "$B/start.sh"
install -m 755 "$HERE/uninstall.sh" "$B/uninstall.sh"

# PrintFarm.app: a small app in Applications that opens PrintFarm in the browser
APP="$STAGE/Applications/PrintFarm.app/Contents"
mkdir -p "$APP/MacOS" "$APP/Resources"
install -m 755 "$HERE/open.sh" "$APP/MacOS/PrintFarm"
ICONSET="$WORK/printfarm.iconset"
mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s app/static/pwa/icon-512.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  d=$((s * 2))
  if [ $d -le 512 ]; then sips -z $d $d app/static/pwa/icon-512.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null; fi
done
iconutil -c icns "$ICONSET" -o "$APP/Resources/printfarm.icns"
cat > "$APP/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>PrintFarm</string>
  <key>CFBundleDisplayName</key><string>PrintFarm</string>
  <key>CFBundleIdentifier</key><string>dk.printfarm.open</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleExecutable</key><string>PrintFarm</string>
  <key>CFBundleIconFile</key><string>printfarm</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PL

# PrintFarm.app must land in /Applications: macOS would otherwise "relocate" it to any copy with the same id it finds
pkgbuild --analyze --root "$STAGE" "$WORK/component.plist" >/dev/null
plutil -replace 0.BundleIsRelocatable -bool NO "$WORK/component.plist"
pkgbuild --quiet --root "$STAGE" --component-plist "$WORK/component.plist" --scripts "$HERE/scripts" \
  --identifier dk.printfarm.pkg --version "$VERSION" --install-location / "$WORK/printfarm-component.pkg"
sed "s/__VERSION__/$VERSION/" "$HERE/distribution.xml" > "$WORK/distribution.xml"
SIGN=()
if [ -n "${MAC_INSTALLER_IDENTITY:-}" ]; then SIGN=(--sign "$MAC_INSTALLER_IDENTITY"); fi
productbuild --quiet --distribution "$WORK/distribution.xml" --resources "$HERE/resources" --package-path "$WORK" \
  ${SIGN[@]+"${SIGN[@]}"} "$ROOT/dist/PrintFarm-$VERSION.pkg"
echo "Built dist/PrintFarm-$VERSION.pkg"
rm -rf "${STAGE:?}"   # no second copy of PrintFarm.app lying around
