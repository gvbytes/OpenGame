# OpenGame Competitive Roadmap

This document tracks OpenGame's architectural evolution based on analyzing the broader macOS gaming ecosystem (CrossOver, Heroic Games Launcher, Mythic, Sikarugir/Kegworks, and Whisky).

---

## Shipped in v1.1.0 (Phase 1)

1. **Cloud-Synced Game Profiles & Mac Anti-Cheat Pre-Flight Scanner (`opengame/compat.py`)**
   - Live sync of `profiles/community_profiles.json` into `~/Library/Application Support/OpenGame/profiles/cloud_profiles.json` with SHA-256 caching and offline seed fallback.
   - Two-layer macOS anti-cheat detector combining fast static file/folder inspection (`vgk.sys`, `EasyAntiCheat`, `BattlEye`, `EA Anti-Cheat`, `RICOCHET`, `GameGuard`, `XIGNCODE3`, `FACEIT`) with a curated macOS table + optional sync of `MacAnticheatData`.
   - Distinguishes online-only blocks (Valorant, Fortnite, Apex Legends — surfacing GeForce NOW where available) from offline-playable titles (Elden Ring, GTA V Story Mode, Armored Core VI).
   - Surfaces anti-cheat badges directly on game tiles, `Game Settings…`, and Epic library listings.

2. **Dynamic DXMT & Wine Engine Release Updater (`opengame/updater.py`)**
   - Queries GitHub Releases dynamically for `3Shain/dxmt`, `Sikarugir-App/Engines`, and `Sikarugir-App/Template` with verified pinned fallbacks offline.
   - Lightweight **Hot-Update DXMT** upgrades `renderer/dxmt/wine` across every installed OpenGame runtime without re-downloading full Wine archives.
   - Tracks installed component versions in `<runtime>/.opengame_manifest.json` and surfaces live DXMT versions in Engine Manager.

3. **Clean-Room Windows Redistributables Manager (`opengame/redist.py`)**
   - Built-in dependency installer requiring no external `winetricks`:
     - `gaming_essentials` (1-click bundle)
     - `vcrun2022` (Visual C++ 2015-2022 x64 & x86)
     - `dxjun2010` (DirectX June 2010: `d3dx9/10/11`, `xaudio2`, `xact`, `d3dcompiler_43`)
     - `dotnet8` (.NET 8 Desktop Runtime x64)
     - `media_codecs` (Media Foundation & GStreamer cutscene registry setup)
     - `corefonts` (macOS TrueType font bridge + Windows Core Font aliases)
   - Tracked per bottle in `<bottle>/.opengame_redists.json` with a dedicated **Dependencies & Redistributables…** SwiftUI sheet.

4. **Full Native Epic Games (`legendary`) Operations (`opengame/epic.py`)**
   - Cloud save synchronization (`epic-sync-saves` with `both` / `upload` / `download` modes)
   - Integrity verification & automated repair (`epic-verify --repair`)
   - Clean uninstallation (`epic-uninstall [--keep-files]`)
   - Zero-redownload import of existing Epic folders (`epic-import`)
   - Atomic game relocation across drives/external SSDs (`epic-move`)

---

## Planned — Phase 2 (v1.2 — Library & UX Leap)

- **Unified "All Games" Library Shelf:** Single shelf combining Steam, Epic, GOG (`gogdl`), Amazon (`nile`), sideloaded EXEs, and native macOS games with SteamGridDB artwork and play-time tracking.
- **1-Click Migrator:** Import existing bottles and game installs from Whisky, Heroic, or CrossOver without re-downloading.
- **In-App Auto-Updater & First-Run Onboarding:** Sparkle update checker + guided Apple Silicon setup checklist.

## Planned — Phase 3 (v2.0 — Engine Moat)

- **OpenGame Custom Patched Wine Engine (GitHub Actions CI):** Prebuilt Wine 11+ with CoreAudio live output/AirPods hot-switching, `wineserver` memory-view scaling, and `ntdll` virtual-mutex improvements.
- **Apple Developer ID Signing & Notarization:** Eliminate macOS Gatekeeper quarantine warnings for direct DMG downloads.
