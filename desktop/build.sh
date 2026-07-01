#!/bin/bash
# Builds the native macOS desktop app and installs it to /Applications.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
BUILD="$HERE/build"
APP="/Applications/Robinhood Trading Engine.app"
BIN_NAME="RobinhoodTradingEngine"

rm -rf "$BUILD"
mkdir -p "$BUILD"

echo "==> Compiling Swift app…"
swiftc -O -o "$BUILD/$BIN_NAME" "$HERE/main.swift"

echo "==> Rendering app icon…"
swiftc -O -o "$BUILD/makeicon" "$HERE/makeicon.swift"
"$BUILD/makeicon" "$BUILD/icon_1024.png"

# Build .iconset from the 1024 master
ICONSET="$BUILD/AppIcon.iconset"
mkdir -p "$ICONSET"
for SZ in 16 32 64 128 256 512; do
  sips -z $SZ $SZ "$BUILD/icon_1024.png" --out "$ICONSET/icon_${SZ}x${SZ}.png" >/dev/null
  DBL=$((SZ*2))
  sips -z $DBL $DBL "$BUILD/icon_1024.png" --out "$ICONSET/icon_${SZ}x${SZ}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$BUILD/AppIcon.icns"

echo "==> Assembling app bundle…"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BUILD/$BIN_NAME" "$APP/Contents/MacOS/$BIN_NAME"
cp "$HERE/Info.plist" "$APP/Contents/Info.plist"
cp "$BUILD/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
chmod +x "$APP/Contents/MacOS/$BIN_NAME"

echo "==> Ad-hoc code signing…"
codesign --force --deep --sign - "$APP" || true

echo "==> Done. Installed: $APP"
