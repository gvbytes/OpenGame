<p align="center">
  <img src="macos/Resources/OpenGameLogo.png" alt="OpenGame Logo" width="128" height="128" />
</p>

<h1 align="center">OpenGame</h1>

<p align="center">
  A free, open-source Windows gaming launcher and Wine bottle manager for Apple Silicon Macs.
</p>

---

OpenGame lets you install and run Windows PC game stores and standalone `.exe` / `.msi` games on macOS (Apple Silicon) without subscriptions, trial limits, or manual Wine configuration.

Download the app, click Install on Steam or Epic Games Store, sign in to your account, and start playing.

## Screenshots

### Launcher Shelf
![OpenGame Launcher Shelf](docs/screenshots/launcher-shelf.png)

### Bottle Workspaces (Epic Games & Steam)
| Epic Games Bottle | Steam Bottle |
| --- | --- |
| ![Epic Games Bottle](docs/screenshots/bottle-epic.png) | ![Steam Bottle](docs/screenshots/bottle-steam.png) |

### Running Steam and Epic Games Store on macOS
![Steam running on macOS](docs/screenshots/steam-store.png)

| Steam Store | Epic Games Store |
| --- | --- |
| ![Steam Store Browsing](docs/screenshots/steam-browse.png) | ![Epic Games Store on macOS](docs/screenshots/epic-store.png) |

## Platform Support

| Platform | Status | Default Backend |
| --- | --- | --- |
| Steam | Verified | D3DMetal + MSync |
| Epic Games Store | Verified | D3DMetal + MSync (isolated DXVK launcher shim) |
| GOG Galaxy | Beta (In Development) | D3DMetal + MSync |
| Battle.net | Beta (In Development) | D3DMetal + MSync |
| EA app | Beta (In Development) | D3DMetal + MSync |
| Ubisoft Connect | Beta (In Development) | D3DMetal + MSync |
| Rockstar Games Launcher | Beta (In Development) | WineD3D + MSync |

Standalone Windows `.exe` and `.msi` installers can also be dropped directly onto the Launcher Shelf to install into any bottle.

## How It Works

OpenGame is a native SwiftUI macOS front-end backed by a lightweight Python core (`opengame/`) that manages isolated Wine prefixes ("bottles") under `~/Library/Application Support/OpenGame/`.

Under the hood, OpenGame wires together several open-source and Apple translation layers automatically:

- **Wine 11.0 (WoW64 + MSync):** Runs 32-bit and 64-bit Windows binaries inside isolated per-store bottles using Mach-based `MSync` synchronization for lower overhead on macOS.
- **Graphics translation backends:** Supports per-bottle and per-game switching between:
  - **DXMT** (Direct3D 10/11 directly to Metal)
  - **D3DMetal** (Direct3D 11/12 to Metal, with MetalFX support)
  - **DXVK / MoltenVK** (Direct3D 9/10/11 to Vulkan to Metal)
  - **WineD3D** (stock Wine OpenGL fallback)
- **Automatic game profiling & Anti-Cheat pre-flight (GUI + CLI):** Inspects installed Windows executables in `<5 ms` to pick recommended settings (D3DMetal, DXMT, DXVK), syncs cloud profile overrides (`sync-profiles`), and separates **Anti-Cheat status**, **Gameplay status** (unknown titles report `Untested`), and **Recommended settings**.
- **Unified All Games Shelf (GUI + CLI `all-games`):** Lists installed Steam, Epic, and standalone bottle games with direct **Play**, **Settings**, **View Launch Log**, and (for Legendary-managed Epic titles) **Verify & Repair**, **Sync Cloud Saves**, and crash-safe **Move Game Folder**.
- **Dynamic Engine & DXMT updates + Rollback + Apple GPTK `.dmg` import (GUI + CLI):** Stages and validates DXMT updates with automatic `wine.prev` backup & rollback (`update-dxmt`, `rollback-dxmt`), verifies download archive/checksum integrity, imports Apple's Game Porting Toolkit `.dmg` cleanly, re-signs Wine Mach-O loaders so MetalFX temporal upscaling engages, and suppresses macOS App Nap via a universal (`x86_64` + `arm64`) guard dylib.
- **Verified Windows Redistributables Manager (GUI + CLI):** One-click Gaming Essentials bundle (VC++ 2015-2022, DirectX June 2010, Media/Cutscene Codecs, Core Fonts) plus `.NET 8 Desktop Runtime` — validates installer exit codes and confirms expected DLLs/runtimes exist before marking installed.
- **Dynamic Apple Silicon Performance Auto-Tuner (Automatic + CLI `tune`):** Detects your M-series chip, GPU core count, and unified RAM to clamp Unreal Engine 4/5 Ultra defaults non-destructively before launch.
- **Native Epic Games (`legendary`) CLI & GUI operations:**
  - *In OpenGame.app & CLI:* launch, verify & repair (`epic-verify --repair`), sync cloud saves (`epic-sync-saves`), crash-safe move (`epic-move`).
  - *CLI power tools:* authenticate (`epic-auth`), browse/install (`epic-list`, `epic-install`), import existing folders (`epic-import`), and uninstall (`epic-uninstall`).
- **Zero-config store setup:** Automatically handles Apple Rosetta 2 detection, downloads the Wine runtime once, bridges macOS Core Fonts, installs Visual C++ 2015-2022 runtimes, and patches embedded CEF web helpers so Steam and Epic don't freeze on black screens.
- **Native Windows icon & shortcut parsing:** Parses Windows `.lnk` shortcuts and extracts `RT_ICON` bitmaps directly from `.exe` PE headers so installed games appear in OpenGame with their real icons, and can be exported as standalone macOS `.app` wrappers.

See [ROADMAP.md](ROADMAP.md) for the full v1.1–v2.0 feature roadmap.

## Installation

### Install via Homebrew (Recommended, no Gatekeeper popup)
```bash
brew tap gvbytes/opengame https://github.com/gvbytes/OpenGame.git
brew install --cask gvbytes/opengame/opengame
```

### Or Download the DMG Manually
1. Download `OpenGame-macOS-arm64.dmg` from the [Releases](https://github.com/gvbytes/OpenGame/releases) page.
2. Open the DMG and drag **OpenGame.app** into your **Applications** folder.
3. Because the app is ad-hoc signed, macOS Gatekeeper may block the first launch when downloaded through a browser. Clear the quarantine flag once:
   ```bash
   xattr -cr /Applications/OpenGame.app
   ```
   Or go to **System Settings > Privacy & Security** and click **Open Anyway**.
4. Launch OpenGame. If Apple Rosetta 2 is not installed yet, OpenGame will show a one-click button to install it. Click **Install** on Steam or Epic Games Store and OpenGame will handle the rest.

### Requirements
- Apple Silicon Mac (M1 / M2 / M3 / M4 / M5)
- macOS 14.0 (Sonoma) or newer
- No Homebrew or Xcode Command Line Tools required (`OpenGame.app` bundles a standalone `arm64` Python 3.12 runtime)

## Building from Source

```bash
git clone https://github.com/gvbytes/OpenGame.git
cd OpenGame

# Run the test suite
python3 -m unittest discover -s tests -v

# Build OpenGame.app
./scripts/build_app.sh
open build/OpenGame.app

# Build a distributable DMG
./scripts/make_dmg.sh
```

## Contributing

OpenGame is still early, and there is a lot we can make better together. Right now Steam and Epic Games work well, while GOG Galaxy, Battle.net, EA app, Ubisoft Connect, and Rockstar Games Launcher are still in Beta.

If you want to help out, pull requests and issue reports are very welcome:
- Testing and fixing any of the Beta storefronts
- Testing games on different Apple Silicon chips and adding rules to `opengame/game_profiles.py`
- Improving the SwiftUI interface, bottle management, or installer reliability
- Reporting bugs with your macOS version, chip, and bottle `Logs/wine.log`

Fork the repo, make your changes on a branch, run `python3 -m unittest discover -s tests -v`, and open a PR.

## Credits

OpenGame builds on the work of the open-source macOS/Wine gaming community, including [Wine](https://www.winehq.org/), [DXMT](https://github.com/3Shain/dxmt), [DXVK](https://github.com/doitsujin/dxvk), [MoltenVK](https://github.com/KhronosGroup/MoltenVK), [GStreamer](https://gstreamer.freedesktop.org/), [Sikarugir](https://github.com/Sikarugir-App/Sikarugir), and Apple's D3DMetal / Game Porting Toolkit.

## License

MIT License. See [LICENSE](LICENSE) for details.
