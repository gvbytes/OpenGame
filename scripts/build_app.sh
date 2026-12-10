#!/bin/zsh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_NAME="OpenGame"
BUILD_DIR="$ROOT_DIR/build"
APP_DIR="$BUILD_DIR/${APP_NAME}.app"
CONTENTS="$APP_DIR/Contents"
MACOS="$CONTENTS/MacOS"
RESOURCES="$CONTENTS/Resources"

rm -rf "$APP_DIR"
mkdir -p "$MACOS" "$RESOURCES"

echo "Generating AppIcon.icns..."
ICON_PNG="$BUILD_DIR/icon_1024.png"
ICONSET="$BUILD_DIR/AppIcon.iconset"
rm -rf "$ICONSET" "$ICON_PNG"
mkdir -p "$ICONSET"
swift "$ROOT_DIR/scripts/make_icon.swift" "$ICON_PNG"
for sz in 16 32 128 256 512; do
  sips -z $sz $sz "$ICON_PNG" --out "$ICONSET/icon_${sz}x${sz}.png" >/dev/null
  sz2=$((sz * 2))
  sips -z $sz2 $sz2 "$ICON_PNG" --out "$ICONSET/icon_${sz}x${sz}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$RESOURCES/AppIcon.icns"
rm -rf "$ICONSET" "$ICON_PNG"

echo "Compiling $APP_NAME native macOS binary..."
swiftc \
  -O \
  -target arm64-apple-macosx14.0 \
  -framework SwiftUI \
  -framework AppKit \
  -framework UniformTypeIdentifiers \
  "$ROOT_DIR/macos/OpenGame/ModelsAndBridge.swift" \
  "$ROOT_DIR/macos/OpenGame/MainSidebarAndInstallViews.swift" \
  "$ROOT_DIR/macos/OpenGame/BottleWorkspaceViews.swift" \
  "$ROOT_DIR/macos/OpenGame/DialogsAndSheets.swift" \
  "$ROOT_DIR/macos/OpenGame/OpenGameApp.swift" \
  -o "$MACOS/$APP_NAME"

echo "Compiling universal App Nap guard (x86_64 + arm64)..."
clang \
  -O2 \
  -arch x86_64 \
  -arch arm64 \
  -mmacosx-version-min=14.0 \
  -dynamiclib \
  -fobjc-arc \
  -framework Foundation \
  "$ROOT_DIR/macos/Native/no_app_nap.m" \
  -o "$RESOURCES/libopengame_no_app_nap.dylib"

echo "Bundling OpenGame Python core and Platform Icons..."
cp -R "$ROOT_DIR/opengame" "$RESOURCES/opengame"
cp -R "$ROOT_DIR/macos/Resources/PlatformIcons" "$RESOURCES/PlatformIcons"
find "$RESOURCES/opengame" -name "__pycache__" -type d -exec rm -rf {} +

cat > "$CONTENTS/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleExecutable</key>
    <string>OpenGame</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>CFBundleIdentifier</key>
    <string>org.opengame.app</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>OpenGame</string>
    <key>CFBundleDisplayName</key>
    <string>OpenGame</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0.1</string>
    <key>CFBundleVersion</key>
    <string>101</string>
    <key>LSMinimumSystemVersion</key>
    <string>14.0</string>
    <key>LSApplicationCategoryType</key>
    <string>public.app-category.games</string>
    <key>GCSupportsGameMode</key>
    <true/>
    <key>LSSupportsGameMode</key>
    <true/>
    <key>NSHighResolutionCapable</key>
    <true/>
</dict>
</plist>
PLIST

xattr -cr "$APP_DIR"
codesign --force --sign - "$RESOURCES/libopengame_no_app_nap.dylib"
codesign --force --deep --sign - "$APP_DIR"
echo "Successfully built and signed: $APP_DIR"
