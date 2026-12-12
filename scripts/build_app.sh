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
  -warnings-as-errors \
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

echo "Bundling OpenGame Python core, Profiles, and Platform Icons..."
cp -R "$ROOT_DIR/opengame" "$RESOURCES/opengame"
if [ -d "$ROOT_DIR/profiles" ]; then
  cp -R "$ROOT_DIR/profiles" "$RESOURCES/profiles"
fi
cp -R "$ROOT_DIR/macos/Resources/PlatformIcons" "$RESOURCES/PlatformIcons"
find "$RESOURCES/opengame" -name "__pycache__" -type d -exec rm -rf {} +

if [ "${OPENGAME_SKIP_BUNDLE_PYTHON:-0}" != "1" ]; then
  PY_ARCHIVE="cpython-3.12.16+20261211-aarch64-apple-darwin-install_only_stripped.tar.gz"
  PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20261211/cpython-3.12.16%2B20261211-aarch64-apple-darwin-install_only_stripped.tar.gz"
  PY_SHA256="3bd0bed8be496ce15ab7cd4e6d0426a43d72c238c3e101a618f078b8204ce937"
  PY_CACHE_DIR="$HOME/Library/Caches/OpenGame/build-deps"
  PY_TAR="$PY_CACHE_DIR/$PY_ARCHIVE"
  mkdir -p "$PY_CACHE_DIR"

  if [ -f "$PY_TAR" ]; then
    ACTUAL_SHA="$(shasum -a 256 "$PY_TAR" | awk '{print $1}')"
    if [ "$ACTUAL_SHA" != "$PY_SHA256" ]; then
      echo "Cached standalone Python SHA256 mismatch; re-downloading..."
      rm -f "$PY_TAR"
    fi
  fi
  if [ ! -f "$PY_TAR" ]; then
    echo "Downloading standalone relocatable Python 3.12 (arm64)..."
    curl -fsSL --retry 3 -o "${PY_TAR}.part" "$PY_URL"
    ACTUAL_SHA="$(shasum -a 256 "${PY_TAR}.part" | awk '{print $1}')"
    if [ "$ACTUAL_SHA" != "$PY_SHA256" ]; then
      rm -f "${PY_TAR}.part"
      echo "error: standalone Python SHA256 verification failed ($ACTUAL_SHA != $PY_SHA256)" >&2
      exit 1
    fi
    mv "${PY_TAR}.part" "$PY_TAR"
  fi

  echo "Bundling standalone Python 3.12 into OpenGame.app..."
  tar -xzf "$PY_TAR" -C "$RESOURCES"
  # Prune unused stdlib tests, Tcl/Tk, headers, and static libs to keep DMG lean while keeping venv/ensurepip/ssl
  setopt local_options null_glob 2>/dev/null || setopt NULL_GLOB
  rm -rf \
    "$RESOURCES/python/include" \
    "$RESOURCES/python/share" \
    "$RESOURCES/python/lib/python3.12/test" \
    "$RESOURCES/python/lib/python3.12/idlelib" \
    "$RESOURCES/python/lib/python3.12/tkinter" \
    "$RESOURCES/python/lib/python3.12/turtledemo" \
    "$RESOURCES/python/lib/python3.12/turtle.py" \
    "$RESOURCES/python/lib/libtcl"*(N) \
    "$RESOURCES/python/lib/libtk"*(N) \
    "$RESOURCES/python/lib/tcl"*(N) \
    "$RESOURCES/python/lib/tk"*(N) \
    "$RESOURCES/python/lib/pkgconfig" \
    "$RESOURCES/python/lib/itcl"*(N) \
    "$RESOURCES/python/lib/thread"*(N)
  find "$RESOURCES/python" -name "__pycache__" -type d -exec rm -rf {} +
  find "$RESOURCES/python" -name "*.a" -type f -delete
  # Prevent bundled Python from ever writing .pyc files into the sealed .app bundle
  cat > "$RESOURCES/python/lib/python3.12/site-packages/sitecustomize.py" <<'PY'
import sys

sys.dont_write_bytecode = True
PY
fi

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
    <string>1.1.0</string>
    <key>CFBundleVersion</key>
    <string>110</string>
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
if [ -d "$RESOURCES/python" ]; then
  echo "Signing bundled standalone Python binaries & modules..."
  find "$RESOURCES/python" -type f \( -name "*.dylib" -o -name "*.so" -o -perm -111 \) -print0 | while IFS= read -r -d '' bin; do
    if file -b "$bin" | grep -q "Mach-O"; then
      codesign --force --sign - "$bin" >/dev/null 2>&1 || true
    fi
  done
fi
codesign --force --sign - "$RESOURCES/libopengame_no_app_nap.dylib"
codesign --force --deep --sign - "$APP_DIR"
echo "Successfully built and signed: $APP_DIR"
