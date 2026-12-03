#!/bin/zsh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BUILD_DIR="$ROOT_DIR/build"
APP_DIR="$BUILD_DIR/OpenGame.app"
DMG_STAGING="$BUILD_DIR/dmg_staging"
DMG_OUT="$BUILD_DIR/OpenGame-macOS-arm64.dmg"

bash "$ROOT_DIR/scripts/build_app.sh"

rm -rf "$DMG_STAGING" "$DMG_OUT"
mkdir -p "$DMG_STAGING"
cp -R "$APP_DIR" "$DMG_STAGING/OpenGame.app"
ln -s /Applications "$DMG_STAGING/Applications"

echo "Creating drag-to-Applications DMG..."
hdiutil create \
  -volname "OpenGame" \
  -srcfolder "$DMG_STAGING" \
  -ov \
  -format UDZO \
  "$DMG_OUT" >/dev/null

rm -rf "$DMG_STAGING"
ls -lh "$DMG_OUT"
echo "Release DMG ready: $DMG_OUT"
