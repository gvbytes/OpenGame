"""Game store catalog and one-click redistributable installers (Steam, Epic, GOG, VC++)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from opengame.bottle import BottleError, BottleManager
from opengame.launcher import run_in_bottle
from opengame.models import GraphicsBackend, SyncMode, WindowsVersion
from opengame.progress import emit_progress
from opengame.runtime import (
    OPENGAME_CX24_NAME,
    OPENGAME_WINE11_NAME,
    default_cache_dir,
    download_with_progress,
    install_opengame_runtime,
    select_runtime,
)


@dataclass(frozen=True)
class StoreEntry:
    id: str
    name: str
    subtitle: str
    description: str
    installer_url: str
    installer_filename: str
    default_bottle: str
    category: str = "Game Store"
    rating: str = "Runs Great"
    notes: str = ""
    windows_version: WindowsVersion = WindowsVersion.WIN10
    graphics_backend: GraphicsBackend = GraphicsBackend.AUTO
    sync_mode: SyncMode = SyncMode.MSYNC
    virtual_desktop: bool = False
    runtime_name: str | None = OPENGAME_WINE11_NAME
    is_msi: bool = False
    installer_args: tuple[str, ...] = ()
    launch_args: tuple[str, ...] = ()
    executable_hints: tuple[str, ...] = ()
    install_vcrun: bool = True

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "subtitle": self.subtitle,
            "description": self.description,
            "category": self.category,
            "rating": self.rating,
            "notes": self.notes,
            "installer_url": self.installer_url,
            "installer_filename": self.installer_filename,
            "default_bottle": self.default_bottle,
            "windows_version": self.windows_version.value,
            "graphics_backend": self.graphics_backend.value,
            "sync_mode": self.sync_mode.value,
            "is_msi": self.is_msi,
            "executable_hints": list(self.executable_hints),
        }


STORE_CATALOG: list[StoreEntry] = [
    StoreEntry(
        id="steam",
        name="Steam",
        subtitle="Valve Corporation",
        description="Elden Ring, Cyberpunk 2077, Baldur's Gate 3, Counter-Strike & your full Steam library.",
        category="Game Store",
        rating="Verified",
        notes="Installed silently with OpenGame's in-process CEF shim (-noverifyfiles, -no-cef-sandbox) and per-game D3DMetal / DXMT switching.",
        installer_url="https://cdn.akamai.steamstatic.com/client/installer/SteamSetup.exe",
        installer_filename="SteamSetup.exe",
        default_bottle="Steam",
        graphics_backend=GraphicsBackend.D3DMETAL,
        installer_args=("/S",),
        launch_args=(
            "-noverifyfiles",
            "-no-cef-sandbox",
            "-cef-disable-gpu",
            "-cef-disable-gpu-compositing",
        ),
        executable_hints=(
            "drive_c/Program Files (x86)/Steam/steam.exe",
            "drive_c/Program Files/Steam/steam.exe",
        ),
    ),
    StoreEntry(
        id="epic",
        name="Epic Games Store",
        subtitle="Epic Games",
        description="Alan Wake 2, Rocket League, weekly free drops & Unreal Engine titles.",
        category="Game Store",
        rating="Verified",
        notes="Pre-configured with prereq-loop bypass, EpicWebHelper in-process GPU shim, and D3DMetal (DX11/DX12) acceleration.",
        installer_url=(
            "https://launcher-public-service-prod06.ol.epicgames.com"
            "/launcher/api/installer/download/EpicGamesLauncherInstaller.msi"
        ),
        installer_filename="EpicGamesLauncherInstaller.msi",
        default_bottle="EpicGames",
        graphics_backend=GraphicsBackend.D3DMETAL,
        virtual_desktop=True,
        runtime_name=OPENGAME_WINE11_NAME,
        is_msi=True,
        installer_args=("/qn", "/norestart"),
        launch_args=(
            "-SkipBuildPatchPrereq",
            "-DisableOverlayWindowPrimer",
            "-nocefaccelpaint",
            "-ini:Engine:[ConsoleVariables]:r.CEFGPUAcceleration=0",
        ),
        executable_hints=(
            "drive_c/Program Files/Epic Games/Launcher/Portal/Binaries/Win64/EpicGamesLauncher.exe",
            "drive_c/Program Files (x86)/Epic Games/Launcher/Portal/Binaries/Win64/EpicGamesLauncher.exe",
            "drive_c/Program Files (x86)/Epic Games/Launcher/Portal/Binaries/Win32/EpicGamesLauncher.exe",
        ),
    ),
    StoreEntry(
        id="gog",
        name="GOG Galaxy",
        subtitle="CD PROJEKT • DRM-Free",
        description="The Witcher 3, Cyberpunk 2077, classic PC RPGs & DRM-free offline installers.",
        category="Game Store",
        rating="Beta",
        notes="Beta (In Development): Includes GalaxyOverlay bypass and in-process CEF helper shim.",
        installer_url="https://webinstallers.gog-statics.com/download/GOG_Galaxy_2.0.exe",
        installer_filename="GOG_Galaxy_2.0.exe",
        default_bottle="GOG",
        graphics_backend=GraphicsBackend.D3DMETAL,
        executable_hints=(
            "drive_c/Program Files (x86)/GOG Galaxy/GalaxyClient.exe",
            "drive_c/Program Files/GOG Galaxy/GalaxyClient.exe",
        ),
    ),
    StoreEntry(
        id="battlenet",
        name="Battle.net",
        subtitle="Blizzard Entertainment",
        description="Diablo IV, Overwatch 2, World of Warcraft, StarCraft II & Hearthstone.",
        category="Game Store",
        rating="Beta",
        notes="Beta (In Development): Configured with Windows 10 64-bit, MSync, Battle.net Helper shim, and Apple D3DMetal.",
        installer_url="https://downloader.battle.net/download/getInstaller?os=win&installer=Battle.net-Setup.exe",
        installer_filename="Battle.net-Setup.exe",
        default_bottle="BattleNet",
        graphics_backend=GraphicsBackend.D3DMETAL,
        executable_hints=(
            "drive_c/Program Files (x86)/Battle.net/Battle.net Launcher.exe",
            "drive_c/Program Files (x86)/Battle.net/Battle.net.exe",
            "drive_c/Program Files/Battle.net/Battle.net Launcher.exe",
        ),
    ),
    StoreEntry(
        id="ea",
        name="EA app",
        subtitle="Electronic Arts",
        description="Star Wars Jedi, Mass Effect Legendary Edition, It Takes Two & EA Play.",
        category="Game Store",
        rating="Beta",
        notes="Beta (In Development): Includes QtWebEngine in-process rendering flags and VC++ 2022 runtime.",
        installer_url="https://origin-a.akamaihd.net/EA-Desktop-Client-Download/installer-releases/EAappInstaller.exe",
        installer_filename="EAappInstaller.exe",
        default_bottle="EAApp",
        graphics_backend=GraphicsBackend.D3DMETAL,
        executable_hints=(
            "drive_c/Program Files/Electronic Arts/EA Desktop/EA Desktop/EADesktop.exe",
            "drive_c/Program Files/Electronic Arts/EA Desktop/EA Desktop/EALauncher.exe",
        ),
    ),
    StoreEntry(
        id="ubisoft",
        name="Ubisoft Connect",
        subtitle="Ubisoft",
        description="Assassin's Creed, Far Cry, Anno 1800, Prince of Persia & Trackmania.",
        category="Game Store",
        rating="Beta",
        notes="Beta (In Development): Follow the setup wizard; UplayWebCore 32-bit CEF shim is applied automatically.",
        installer_url="https://static3.cdn.ubi.com/orbit/launcher_installer/UbisoftConnectInstaller.exe",
        installer_filename="UbisoftConnectInstaller.exe",
        default_bottle="UbisoftConnect",
        graphics_backend=GraphicsBackend.D3DMETAL,
        executable_hints=(
            "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe",
            "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/upc.exe",
        ),
    ),
    StoreEntry(
        id="rockstar",
        name="Rockstar Games Launcher",
        subtitle="Rockstar Games",
        description="Grand Theft Auto V, Red Dead Redemption 2, GTA IV & L.A. Noire.",
        category="Game Store",
        rating="Beta",
        notes="Beta (In Development): Launcher UI runs on WineD3D with MSync & Core Fonts while games auto-switch to DXMT / D3DMetal.",
        installer_url="https://gamedownloads.rockstargames.com/public/installer/Rockstar-Games-Launcher.exe",
        installer_filename="Rockstar-Games-Launcher.exe",
        default_bottle="Rockstar",
        graphics_backend=GraphicsBackend.WINED3D,
        executable_hints=(
            "drive_c/Program Files/Rockstar Games/Launcher/Launcher.exe",
            "drive_c/Program Files/Rockstar Games/Launcher/LauncherPatcher.exe",
        ),
    ),
    StoreEntry(
        id="vcrun2022",
        name="Visual C++ 2015–2022 Runtime",
        subtitle="Microsoft Redistributable (x64 + x86)",
        description="Installs both 64-bit and 32-bit MSVC C++ runtimes into any bottle to prevent missing DLL errors.",
        category="Dependency",
        rating="Essential",
        notes="Installs both x64 and x86 runtimes silently into the selected bottle.",
        installer_url="https://aka.ms/vs/17/release/vc_redist.x64.exe",
        installer_filename="vc_redist.x64.exe",
        default_bottle="Steam",
        install_vcrun=True,
    ),
]

VCREDIST_X64_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
VCREDIST_X86_URL = "https://aka.ms/vs/17/release/vc_redist.x86.exe"
ROCKSTAR_SOCIAL_CLUB_URL = "https://patches.rockstargames.com/prod/socialclub/Social-Club-Setup.exe"
# Windows installer success codes (plus POSIX/Wine 8-bit truncated forms: 3010&0xFF=194, 1638&0xFF=102)
VALID_WINDOWS_INSTALLER_RCS = frozenset({0, 3010, 194, 1638, 102})


def _flush_wineserver(manager: BottleManager, cfg) -> None:
    """Wait briefly for wineserver to flush registry edits made by GUI installers."""
    import subprocess
    from opengame.runtime import build_wine_env

    rt = select_runtime(cfg, runtimes_dir=manager.runtimes_dir)
    if rt is None:
        return
    bdir = manager.bottle_path(cfg.name)
    env = build_wine_env(bdir, cfg, rt)
    try:
        subprocess.run(
            [str(rt.wineserver_bin), "-w"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            check=False,
        )
    except subprocess.TimeoutExpired:
        pass


def get_store_entry(store_id: str) -> StoreEntry | None:
    for entry in STORE_CATALOG:
        if entry.id == store_id:
            return entry
    return None


def install_vcrun2022(
    manager: BottleManager,
    bottle_name: str,
    *,
    cache_dir: Path | None = None,
    pct_start: float = 10.0,
    pct_end: float = 90.0,
) -> None:
    """Download and silently install Microsoft Visual C++ 2015-2022 x64 & x86 runtimes."""
    cache = (cache_dir or default_cache_dir()).expanduser() / "redist"
    mid = (pct_start + pct_end) / 2.0

    vc64 = download_with_progress(
        VCREDIST_X64_URL,
        cache / "vc_redist.x64.exe",
        label="Visual C++ 2022 Redistributable (x64)",
        pct_start=pct_start,
        pct_end=pct_start + (mid - pct_start) * 0.6,
    )
    emit_progress(mid * 0.85, "Installing Visual C++ 2022 (x64)...")
    rc64 = run_in_bottle(
        manager,
        bottle_name,
        str(vc64),
        args=["/install", "/quiet", "/norestart"],
        wait=True,
    )
    if rc64 not in VALID_WINDOWS_INSTALLER_RCS:
        raise BottleError(f"Visual C++ 2022 (x64) installer failed with exit code {rc64}")

    vc86 = download_with_progress(
        VCREDIST_X86_URL,
        cache / "vc_redist.x86.exe",
        label="Visual C++ 2022 Redistributable (x86)",
        pct_start=mid,
        pct_end=mid + (pct_end - mid) * 0.6,
    )
    emit_progress(pct_end, "Installing Visual C++ 2022 (x86)...")
    rc86 = run_in_bottle(
        manager,
        bottle_name,
        str(vc86),
        args=["/install", "/quiet", "/norestart"],
        wait=True,
    )
    if rc86 not in VALID_WINDOWS_INSTALLER_RCS:
        raise BottleError(f"Visual C++ 2022 (x86) installer failed with exit code {rc86}")


def install_store_into_bottle(
    manager: BottleManager,
    store_id: str,
    *,
    bottle_name: str | None = None,
    cache_dir: Path | None = None,
    wait_for_installer: bool = True,
) -> dict[str, object]:
    """Ensure runtime + bottle + VC++ 2022 + Core Fonts exist, then download & run the store installer."""
    entry = get_store_entry(store_id)
    if entry is None:
        raise BottleError(f"Unknown store ID: {store_id!r}")

    if select_runtime(runtimes_dir=manager.runtimes_dir) is None:
        emit_progress(2.0, "Installing OpenGame Wine 11.0 + DXMT + MoltenVK runtime...")
        install_opengame_runtime(runtimes_dir=manager.runtimes_dir, cache_dir=cache_dir)

    target_bottle = bottle_name or entry.default_bottle
    bdir = manager.bottle_path(target_bottle)
    if not (bdir / "opengame.json").is_file():
        emit_progress(15.0, f"Creating bottle '{target_bottle}'...")
        cfg = manager.create_bottle(
            target_bottle,
            windows_version=entry.windows_version,
            graphics_backend=entry.graphics_backend,
            sync_mode=entry.sync_mode,
            virtual_desktop=entry.virtual_desktop,
            runtime_name=entry.runtime_name,
            description=entry.description,
            initialize_wine=True,
        )
    else:
        # Ensure fonts & registry fixes are up to date even on existing bottle
        cfg = manager.load_config(target_bottle)
        manager.bridge_macos_fonts(bdir)
        manager.apply_bottle_registry(cfg)

    cache = (cache_dir or default_cache_dir()).expanduser()
    vc_marker = bdir / ".vcrun2022_installed"
    if entry.id == "vcrun2022":
        install_vcrun2022(
            manager,
            target_bottle,
            cache_dir=cache,
            pct_start=20.0,
            pct_end=95.0,
        )
        vc_marker.write_text("ok\n", encoding="utf-8")
        emit_progress(100.0, f"Installed Visual C++ 2022 into '{target_bottle}'.")
        return {
            "store": entry.id,
            "bottle": target_bottle,
            "status": "vcrun_installed",
        }

    # Install VC++ 2022 once per bottle if not yet marked
    if entry.install_vcrun and not vc_marker.is_file():
        install_vcrun2022(
            manager,
            target_bottle,
            cache_dir=cache,
            pct_start=35.0,
            pct_end=60.0,
        )
        vc_marker.write_text("ok\n", encoding="utf-8")

    # Check if launcher is already installed in this bottle!
    for rel in entry.executable_hints:
        existing_exe = bdir / rel
        if existing_exe.is_file():
            emit_progress(100.0, f"{entry.name} is already installed — launching...")
            run_in_bottle(
                manager,
                target_bottle,
                str(existing_exe),
                args=list(entry.launch_args),
                wait=False,
            )
            return {
                "store": entry.id,
                "bottle": target_bottle,
                "status": "launched_existing",
                "executable": str(existing_exe),
            }

    if entry.id == "rockstar":
        (bdir / "drive_c" / "users" / "Public" / "Downloads").mkdir(parents=True, exist_ok=True)
        sc_dll = (
            bdir / "drive_c" / "Program Files" / "Rockstar Games" / "Social Club" / "socialclub.dll"
        )
        if not sc_dll.is_file():
            sc_setup = download_with_progress(
                ROCKSTAR_SOCIAL_CLUB_URL,
                cache / "installers" / "Social-Club-Setup.exe",
                label="Rockstar Social Club Runtime",
                pct_start=60.0,
                pct_end=68.0,
            )
            emit_progress(69.0, "Installing Rockstar Social Club Runtime...")
            run_in_bottle(
                manager,
                target_bottle,
                str(sc_setup),
                args=["/S"],
                wait=True,
            )
            _flush_wineserver(manager, cfg)
        manager.ensure_rockstar_compat(cfg)

    installer = download_with_progress(
        entry.installer_url,
        cache / "installers" / entry.installer_filename,
        label=f"{entry.name} Installer",
        pct_start=70.0 if entry.id == "rockstar" else 62.0,
        pct_end=90.0,
    )

    emit_progress(
        92.0,
        f"Installing {entry.name} into bottle '{target_bottle}'...",
    )
    rc = run_in_bottle(
        manager,
        target_bottle,
        str(installer),
        args=list(entry.installer_args),
        extra_env={
            "WINE_WAIT_CHILD_PIPE_IGNORE": (
                "steam.exe;Agent.exe;EABackgroundService.exe;"
                "Launcher.exe;RockstarService.exe;GalaxyCommunication.exe"
            )
        },
        wait=wait_for_installer,
    )

    if entry.id == "rockstar":
        _flush_wineserver(manager, cfg)
        manager.ensure_rockstar_compat(cfg)

    from opengame.cef_shim import install_cef_shim_in_bottle

    install_cef_shim_in_bottle(bdir)

    # Auto-launch once installed if executable now exists
    launched_exe: str | None = None
    for rel in entry.executable_hints:
        installed_exe = bdir / rel
        if installed_exe.is_file():
            launched_exe = str(installed_exe)
            emit_progress(98.0, f"Launching {entry.name}...")
            run_in_bottle(
                manager,
                target_bottle,
                launched_exe,
                args=list(entry.launch_args),
                wait=False,
            )
            break

    emit_progress(100.0, f"{entry.name} installed and launched.")
    return {
        "store": entry.id,
        "bottle": target_bottle,
        "installer": str(installer),
        "executable": launched_exe,
        "return_code": rc,
    }
