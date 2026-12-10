"""Bottle lifecycle, Windows font bridging, registry configuration, and process control."""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

from opengame.models import BottleConfig, GraphicsBackend, SyncMode, WindowsVersion
from opengame.progress import emit_progress
from opengame.runtime import (
    build_wine_env,
    default_app_support_dir,
    select_runtime,
)

CONFIG_FILENAME = "opengame.json"

MACOS_CORE_FONTS = (
    "Arial.ttf",
    "Arial Bold.ttf",
    "Arial Italic.ttf",
    "Arial Bold Italic.ttf",
    "Arial Black.ttf",
    "Courier New.ttf",
    "Courier New Bold.ttf",
    "Georgia.ttf",
    "Georgia Bold.ttf",
    "Impact.ttf",
    "Microsoft Sans Serif.ttf",
    "Tahoma.ttf",
    "Tahoma Bold.ttf",
    "Times New Roman.ttf",
    "Times New Roman Bold.ttf",
    "Trebuchet MS.ttf",
    "Trebuchet MS Bold.ttf",
    "Verdana.ttf",
    "Verdana Bold.ttf",
    "Comic Sans MS.ttf",
)

_WINDOWS_FONT_REG_LINES = (
    *(f'"{fname.removesuffix(".ttf")} (TrueType)"="{fname}"' for fname in MACOS_CORE_FONTS),
    '"Segoe UI (TrueType)"="Tahoma.ttf"',
    '"Segoe UI Bold (TrueType)"="Tahoma Bold.ttf"',
)

_ROCKSTAR_SPLIT_DXVK_DLLS = ("dxgi.dll", "d3d11.dll", "d3d10core.dll")
_WINE_BUILTIN_SIG = b"Wine builtin DLL"


class BottleError(RuntimeError):
    """Raised when a bottle operation fails."""


def default_bottles_root() -> Path:
    return default_app_support_dir() / "Bottles"


def _windows_version_reg_lines(winver: WindowsVersion) -> list[str]:
    if winver == WindowsVersion.WIN11:
        return [
            r"[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion]",
            '"ProductName"="Microsoft Windows 11 Pro"',
            '"CurrentBuild"="22631"',
            '"CurrentBuildNumber"="22631"',
            '"CurrentMajorVersionNumber"=dword:0000000a',
            '"CurrentMinorVersionNumber"=dword:00000000',
            '"CurrentVersion"="6.3"',
            '"CSDVersion"=""',
            '"UBR"=dword:0000024c',
            "",
            r"[HKEY_LOCAL_MACHINE\System\CurrentControlSet\Control\Windows]",
            '"CSDVersion"=dword:00000000',
        ]
    if winver == WindowsVersion.WIN7:
        return [
            r"[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion]",
            '"ProductName"="Microsoft Windows 7 Ultimate"',
            '"CurrentBuild"="7601"',
            '"CurrentBuildNumber"="7601"',
            '"CSDVersion"="Service Pack 1"',
            '"CurrentVersion"="6.1"',
            "",
            r"[HKEY_LOCAL_MACHINE\System\CurrentControlSet\Control\Windows]",
            '"CSDVersion"=dword:00000100',
        ]
    return [
        r"[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion]",
        '"ProductName"="Microsoft Windows 10 Pro"',
        '"CurrentBuild"="19045"',
        '"CurrentBuildNumber"="19045"',
        '"CurrentMajorVersionNumber"=dword:0000000a',
        '"CurrentMinorVersionNumber"=dword:00000000',
        '"CurrentVersion"="6.3"',
        '"CSDVersion"=""',
        '"UBR"=dword:000016a4',
        "",
        r"[HKEY_LOCAL_MACHINE\System\CurrentControlSet\Control\Windows]",
        '"CSDVersion"=dword:00000000',
    ]


def _steam_webhelper_reg_lines() -> list[str]:
    """Remove any legacy steamwebhelper.exe Win7 override so Chromium runs natively as Win10."""
    return [
        r"[-HKEY_CURRENT_USER\Software\Wine\AppDefaults\steamwebhelper.exe]",
        "",
    ]


class BottleManager:
    """Manages isolated OpenGame Wine bottles on macOS."""

    def __init__(self, root: Path | None = None, runtimes_dir: Path | None = None) -> None:
        self.root = (root or default_bottles_root()).expanduser()
        self.runtimes_dir = runtimes_dir

    def bottle_path(self, name: str) -> Path:
        clean = name.strip()
        if not clean or "/" in clean or "\\" in clean or clean in {".", ".."}:
            raise BottleError(f"Invalid bottle name: {name!r}")
        return self.root / clean

    def list_bottles(self) -> list[BottleConfig]:
        if not self.root.is_dir():
            return []
        configs: list[BottleConfig] = []
        for entry in sorted(self.root.iterdir()):
            if entry.is_dir() and (entry / CONFIG_FILENAME).is_file():
                configs.append(self.load_config(entry.name))
        return configs

    def load_config(self, name: str) -> BottleConfig:
        bdir = self.bottle_path(name)
        cfg_path = bdir / CONFIG_FILENAME
        if not cfg_path.is_file():
            raise BottleError(f"Bottle '{name}' does not exist at {bdir}")
        return BottleConfig.from_dict(json.loads(cfg_path.read_text(encoding="utf-8")))

    def save_config(self, config: BottleConfig) -> Path:
        bdir = self.bottle_path(config.name)
        bdir.mkdir(parents=True, exist_ok=True)
        cfg_path = bdir / CONFIG_FILENAME
        cfg_path.write_text(json.dumps(config.to_dict(), indent=2) + "\n", encoding="utf-8")
        return cfg_path

    def bridge_macos_fonts(self, bdir: Path) -> int:
        """Install Microsoft Core Fonts from macOS Supplemental Fonts into drive_c/windows/Fonts."""
        win_fonts = bdir / "drive_c" / "windows" / "Fonts"
        win_fonts.mkdir(parents=True, exist_ok=True)
        mac_supp = Path("/System/Library/Fonts/Supplemental")
        if not mac_supp.is_dir():
            return 0
        count = 0
        for fname in MACOS_CORE_FONTS:
            src = mac_supp / fname
            dst = win_fonts / fname
            if src.is_file() and not dst.exists():
                shutil.copyfile(src, dst)
                count += 1
        return count

    def apply_bottle_registry(self, config: BottleConfig) -> None:
        """Apply Windows version, FontSubstitutes, Retina DPI, and crash-dialog suppression."""
        runtime = select_runtime(config, runtimes_dir=self.runtimes_dir)
        if runtime is None:
            return
        bdir = self.bottle_path(config.name)
        env = build_wine_env(bdir, config, runtime)

        retina_val = "y" if config.retina_mode else "n"
        dpi_hex = "000000c0" if config.retina_mode else "00000060"

        lines = [
            "Windows Registry Editor Version 5.00",
            "",
            *_windows_version_reg_lines(config.windows_version),
            "",
            r"[HKEY_CURRENT_USER\Software\Wine\Mac Driver]",
            f'"RetinaMode"="{retina_val}"',
            '"AllowVerticalSync"="y"',
            '"CaptureDisplaysForFullscreen"="n"',
            "",
            r"[HKEY_CURRENT_USER\Control Panel\Desktop]",
            f'"LogPixels"=dword:{dpi_hex}',
            '"FontSmoothing"="2"',
            '"FontSmoothingType"=dword:00000002',
            "",
            r"[HKEY_CURRENT_USER\Software\Wine\WineDbg]",
            '"ShowCrashDialog"=dword:00000000',
            "",
            r"[HKEY_CURRENT_USER\Software\Wine\Direct3D]",
            '"cb_access_map_w"=dword:00000001',
            "",
            r"[HKEY_CURRENT_USER\Software\Wine\Systray]",
            '"Hidden"=dword:00000000',
            "",
            r"[HKEY_CURRENT_USER\Software\Wine\DllOverrides]",
            '"GalaxyOverlay.exe"=""',
            '"msvcp140"="native,builtin"',
            '"vcruntime140"="native,builtin"',
            '"vcruntime140_1"="native,builtin"',
            '"vcomp140"="native,builtin"',
            '"concrt140"="native,builtin"',
            '"ucrtbase"="native,builtin"',
            "",
            r"[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion\FontSubstitutes]",
            '"Segoe UI"="Tahoma"',
            '"Segoe UI Semibold"="Tahoma Bold"',
            '"Segoe UI Bold"="Tahoma Bold"',
            '"MS Shell Dlg"="Tahoma"',
            '"MS Shell Dlg 2"="Tahoma"',
            "",
            r"[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion\Fonts]",
            *_WINDOWS_FONT_REG_LINES,
            "",
            r"[HKEY_LOCAL_MACHINE\System\CurrentControlSet\Services\winebus]",
            '"Enable SDL"=dword:00000001',
            '"Map Controllers"=dword:00000001',
            '"DisableHidraw"=dword:00000001' if config.playstation_controller_fix else '"DisableHidraw"=-',
            "",
            *_steam_webhelper_reg_lines(),
        ]
        self._apply_reg_lines(bdir, runtime, env, lines)

    def _apply_reg_lines(
        self, bdir: Path, runtime, env: dict[str, str], lines: list[str]
    ) -> None:
        reg_file = bdir / ".opengame_setup.reg"
        reg_file.write_text("\r\n".join(lines), encoding="utf-8")
        subprocess.run(
            [str(runtime.wine_bin), "regedit", f"Z:{str(reg_file.resolve()).replace('/', chr(92))}"],
            env=env,
            cwd=str(bdir),
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        reg_file.unlink(missing_ok=True)

    def ensure_steam_webhelper_compat(
        self, config: BottleConfig, runtime=None, env: dict[str, str] | None = None
    ) -> bool:
        """Remove any legacy steamwebhelper.exe Win7 override in existing bottles so CEF uses Win10."""
        bdir = self.bottle_path(config.name)
        user_reg = bdir / "user.reg"
        if not user_reg.is_file():
            return False
        text = user_reg.read_text(encoding="utf-8", errors="ignore")
        section = "[Software\\\\Wine\\\\AppDefaults\\\\steamwebhelper.exe]"
        if section not in text:
            return False
        rt = runtime or select_runtime(config, runtimes_dir=self.runtimes_dir)
        if rt is None:
            return False
        reg_env = env if env is not None else build_wine_env(bdir, config, rt)
        self._apply_reg_lines(
            bdir,
            rt,
            reg_env,
            ["Windows Registry Editor Version 5.00", "", *_steam_webhelper_reg_lines()],
        )
        return True

    def ensure_core_fonts_registered(
        self, config: BottleConfig, runtime=None, env: dict[str, str] | None = None
    ) -> bool:
        """Ensure DirectWrite Core Fonts (especially Tahoma) remain registered in system.reg.

        Wine's macOS driver can overwrite HKLM\\...\\CurrentVersion\\Fonts on the first GUI
        run after bottle creation, causing Chromium/CEF DirectWrite font lookup to return
        NULL for Tahoma and crash libcef.dll (0x0000000000000010).
        """
        bdir = self.bottle_path(config.name)
        sys_reg = bdir / "system.reg"
        if not sys_reg.is_file():
            return False
        if "Tahoma.ttf" in sys_reg.read_text(encoding="utf-8", errors="ignore"):
            return False
        rt = runtime or select_runtime(config, runtimes_dir=self.runtimes_dir)
        if rt is None:
            return False
        self.bridge_macos_fonts(bdir)
        reg_env = env if env is not None else build_wine_env(bdir, config, rt)
        self._apply_reg_lines(
            bdir,
            rt,
            reg_env,
            [
                "Windows Registry Editor Version 5.00",
                "",
                r"[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion\FontSubstitutes]",
                '"Segoe UI"="Tahoma"',
                '"Segoe UI Semibold"="Tahoma Bold"',
                '"Segoe UI Bold"="Tahoma Bold"',
                '"MS Shell Dlg"="Tahoma"',
                '"MS Shell Dlg 2"="Tahoma"',
                "",
                r"[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion\Fonts]",
                *_WINDOWS_FONT_REG_LINES,
                "",
            ],
        )
        return True

    @staticmethod
    def _has_rockstar_launcher(bdir: Path, config: BottleConfig) -> bool:
        if config.name.strip().lower() == "rockstar":
            return True
        for pf in ("Program Files", "Program Files (x86)"):
            rdir = bdir / "drive_c" / pf / "Rockstar Games" / "Launcher"
            if (rdir / "Launcher.exe").is_file() or (rdir / "LauncherPatcher.exe").is_file():
                return True
        return False

    @staticmethod
    def _restore_builtin_d3d_system32(bdir: Path, runtime) -> bool:
        """Restore Wine builtin dxgi/d3d11/d3d10core in system32 if previously replaced by DXVK."""
        if runtime is None:
            return False
        wine_x64 = runtime.root / "lib" / "wine" / "x86_64-windows"
        sys32 = bdir / "drive_c" / "windows" / "system32"
        if not wine_x64.is_dir() or not sys32.is_dir():
            return False
        updated = False
        for dll_name in _ROCKSTAR_SPLIT_DXVK_DLLS:
            src = wine_x64 / dll_name
            dst = sys32 / dll_name
            if not src.is_file() or not dst.is_file():
                continue
            if _WINE_BUILTIN_SIG not in dst.read_bytes()[:512]:
                shutil.copy2(src, dst)
                updated = True
        return updated

    def ensure_rockstar_compat(
        self, config: BottleConfig, runtime=None, env: dict[str, str] | None = None
    ) -> bool:
        """Ensure Rockstar Launcher gets Tahoma DirectWrite fonts and clean WineD3D builtins."""
        bdir = self.bottle_path(config.name)
        if not self._has_rockstar_launcher(bdir, config):
            return False

        rt = runtime or select_runtime(config, runtimes_dir=self.runtimes_dir)
        self.bridge_macos_fonts(bdir)
        (bdir / "drive_c" / "users" / "Public" / "Downloads").mkdir(parents=True, exist_ok=True)

        reg_blocks: list[str] = []
        sys_reg = bdir / "system.reg"
        sys_text = sys_reg.read_text(encoding="utf-8", errors="ignore") if sys_reg.is_file() else ""
        user_reg = bdir / "user.reg"
        user_text = user_reg.read_text(encoding="utf-8", errors="ignore") if user_reg.is_file() else ""
        fonts_need_sync = (
            "Tahoma.ttf" not in sys_text
            or r"[Software\\Wine\\Fonts\\External Fonts]" not in user_text
            or self.is_bottle_running(config.name)
        )
        if fonts_need_sync:
            reg_blocks.extend(
                [
                    r"[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion\FontSubstitutes]",
                    '"Segoe UI"="Tahoma"',
                    '"Segoe UI Semibold"="Tahoma Bold"',
                    '"Segoe UI Bold"="Tahoma Bold"',
                    '"MS Shell Dlg"="Tahoma"',
                    '"MS Shell Dlg 2"="Tahoma"',
                    "",
                    r"[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion\Fonts]",
                    *_WINDOWS_FONT_REG_LINES,
                    "",
                ]
            )

        changed = False
        if rt is not None and self._restore_builtin_d3d_system32(bdir, rt):
            changed = True

        # Clean up any legacy Split-DXVK AppDefaults overrides so Launcher & SocialClubHelper share WineD3D
        if (
            r"[Software\\Wine\\AppDefaults\\Launcher.exe\\DllOverrides]" in user_text
            or r"[Software\\Wine\\AppDefaults\\SocialClubHelper.exe\\DllOverrides]" in user_text
        ):
            reg_blocks.extend(
                [
                    r"[-HKEY_CURRENT_USER\Software\Wine\AppDefaults\Launcher.exe\DllOverrides]",
                    r"[-HKEY_CURRENT_USER\Software\Wine\AppDefaults\SocialClubHelper.exe\DllOverrides]",
                    r"[-HKEY_CURRENT_USER\Software\Wine\AppDefaults\SocialClubHelper_real.exe\DllOverrides]",
                    "",
                ]
            )

        if reg_blocks and rt is not None:
            reg_env = env if env is not None else build_wine_env(bdir, config, rt)
            self._apply_reg_lines(
                bdir, rt, reg_env, ["Windows Registry Editor Version 5.00", "", *reg_blocks]
            )
            changed = True
        return changed

    @staticmethod
    def _epic_portal_win64_dirs(bdir: Path) -> list[Path]:
        dirs: list[Path] = []
        for pf in ("Program Files", "Program Files (x86)"):
            p = bdir / "drive_c" / pf / "Epic Games" / "Launcher" / "Portal" / "Binaries" / "Win64"
            if (p / "EpicGamesLauncher.exe").is_file():
                dirs.append(p)
        return dirs

    def ensure_epic_launcher_compat(
        self, config: BottleConfig, runtime=None, env: dict[str, str] | None = None
    ) -> bool:
        """Isolate DXVK for EpicGamesLauncher.exe when running a D3DMetal/Auto bottle.

        UE5.5 EpicGamesLauncher.exe fails D3D11CreateDevice (0x80004005) under Apple
        D3DMetal's d3d11.dll, while DX12 games launched from Epic (e.g. Hogwarts Legacy,
        Alan Wake 2) require D3DMetal's d3d12.dll. Placing native-tagged DXVK DLLs only
        inside Portal/Binaries/Win64/ with an AppDefaults override scoped exclusively to
        EpicGamesLauncher.exe keeps the launcher UI crash-free while every child game
        inherits full Apple D3DMetal (DX11 + DX12).
        """
        bdir = self.bottle_path(config.name)
        portal_dirs = self._epic_portal_win64_dirs(bdir)
        if not portal_dirs:
            return False

        rt = runtime or select_runtime(config, runtimes_dir=self.runtimes_dir)
        needs_split = (
            config.graphics_backend in (GraphicsBackend.D3DMETAL, GraphicsBackend.AUTO)
            and rt is not None
            and rt.dxvk_wine_dir is not None
            and (rt.dxvk_wine_dir / "x86_64-windows").is_dir()
        )
        user_reg = bdir / "user.reg"
        user_text = user_reg.read_text(encoding="utf-8", errors="ignore") if user_reg.is_file() else ""
        has_override = r"[Software\\Wine\\AppDefaults\\EpicGamesLauncher.exe\\DllOverrides]" in user_text
        changed = False

        if needs_split:
            dxvk_x64 = rt.dxvk_wine_dir / "x86_64-windows"
            for portal_dir in portal_dirs:
                for dll_name in _ROCKSTAR_SPLIT_DXVK_DLLS:
                    src = dxvk_x64 / dll_name
                    dst = portal_dir / dll_name
                    if not src.is_file():
                        continue
                    src_size = src.stat().st_size
                    if (
                        dst.is_file()
                        and dst.stat().st_size == src_size
                        and _WINE_BUILTIN_SIG not in dst.read_bytes()[:512]
                    ):
                        continue
                    raw = bytearray(src.read_bytes())
                    idx = raw.find(_WINE_BUILTIN_SIG)
                    if idx != -1:
                        raw[idx : idx + len(_WINE_BUILTIN_SIG)] = b"\x00" * len(_WINE_BUILTIN_SIG)
                    try:
                        dst.write_bytes(raw)
                        changed = True
                    except OSError:
                        pass

            if not has_override and rt is not None:
                reg_env = env if env is not None else build_wine_env(bdir, config, rt)
                self._apply_reg_lines(
                    bdir,
                    rt,
                    reg_env,
                    [
                        "Windows Registry Editor Version 5.00",
                        "",
                        r"[HKEY_CURRENT_USER\Software\Wine\AppDefaults\EpicGamesLauncher.exe\DllOverrides]",
                        '"d3d11"="native,builtin"',
                        '"dxgi"="native,builtin"',
                        '"d3d10core"="native,builtin"',
                        "",
                    ],
                )
                changed = True
            return changed

        # Clean up isolated launcher DXVK DLLs if bottle is switched to DXMT/DXVK/WineD3D
        for portal_dir in portal_dirs:
            for dll_name in _ROCKSTAR_SPLIT_DXVK_DLLS:
                dst = portal_dir / dll_name
                if dst.is_file():
                    try:
                        dst.unlink()
                        changed = True
                    except OSError:
                        pass
        if has_override and rt is not None:
            reg_env = env if env is not None else build_wine_env(bdir, config, rt)
            self._apply_reg_lines(
                bdir,
                rt,
                reg_env,
                [
                    "Windows Registry Editor Version 5.00",
                    "",
                    r"[-HKEY_CURRENT_USER\Software\Wine\AppDefaults\EpicGamesLauncher.exe\DllOverrides]",
                    "",
                ],
            )
            changed = True
        return changed

    def create_bottle(
        self,
        name: str,
        *,
        windows_version: WindowsVersion = WindowsVersion.WIN10,
        graphics_backend: GraphicsBackend = GraphicsBackend.AUTO,
        sync_mode: SyncMode = SyncMode.MSYNC,
        virtual_desktop: bool = False,
        runtime_name: str | None = None,
        description: str = "",
        initialize_wine: bool = True,
    ) -> BottleConfig:
        bdir = self.bottle_path(name)
        if (bdir / CONFIG_FILENAME).is_file():
            raise BottleError(f"Bottle '{name}' already exists")

        config = BottleConfig(
            name=name,
            windows_version=windows_version,
            graphics_backend=graphics_backend,
            sync_mode=sync_mode,
            virtual_desktop=virtual_desktop,
            runtime_name=runtime_name,
            description=description,
        )
        (bdir / "drive_c").mkdir(parents=True, exist_ok=True)
        self.save_config(config)

        if initialize_wine:
            runtime = select_runtime(config, runtimes_dir=self.runtimes_dir)
            if runtime is not None:
                emit_progress(25.0, f"Initializing Wine bottle '{name}'...")
                env = build_wine_env(bdir, config, runtime)
                boot_env = dict(env)
                # Disable Mono/Gecko interactive prompts during initial wineboot
                existing_ovr = boot_env.get("WINEDLLOVERRIDES", "").strip(";")
                boot_ovr = "mscoree=d;mshtml=d"
                boot_env["WINEDLLOVERRIDES"] = (
                    f"{existing_ovr};{boot_ovr}" if existing_ovr else boot_ovr
                )
                subprocess.run(
                    [str(runtime.wine_bin), "wineboot", "-u"],
                    env=boot_env,
                    cwd=str(bdir),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    check=True,
                )
                # Ensure y: points to user's macOS Home directory
                dos_y = bdir / "dosdevices" / "y:"
                if dos_y.parent.is_dir() and not dos_y.exists():
                    try:
                        os.symlink(str(Path.home()), str(dos_y))
                    except OSError:
                        pass

                emit_progress(65.0, f"Installing macOS Core Fonts into '{name}'...")
                self.bridge_macos_fonts(bdir)

                emit_progress(85.0, f"Applying Windows & graphics registry to '{name}'...")
                self.apply_bottle_registry(config)

                subprocess.run(
                    [str(runtime.wineserver_bin), "-w"],
                    env=env,
                    cwd=str(bdir),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    check=False,
                )
                emit_progress(100.0, f"Bottle '{name}' is ready.")
        else:
            self.bridge_macos_fonts(bdir)

        return config

    def update_bottle(
        self,
        name: str,
        *,
        graphics_backend: GraphicsBackend | None = None,
        sync_mode: SyncMode | None = None,
        windows_version: WindowsVersion | None = None,
        runtime_name: str | None = None,
        metal_hud: bool | None = None,
        retina_mode: bool | None = None,
        virtual_desktop: bool | None = None,
        advertise_avx: bool | None = None,
        enable_dlss: bool | None = None,
        debug_logging: bool | None = None,
        prevent_app_nap: bool | None = None,
        playstation_controller_fix: bool | None = None,
        description: str | None = None,
    ) -> BottleConfig:
        cfg = self.load_config(name)
        restart_server = False
        update_reg = False

        if runtime_name is not None:
            normalized_rt = runtime_name or None
            if normalized_rt != cfg.runtime_name:
                cfg.runtime_name = normalized_rt
                restart_server = True

        if graphics_backend and graphics_backend != cfg.graphics_backend:
            cfg.graphics_backend = graphics_backend
            restart_server = True
        if sync_mode and sync_mode != cfg.sync_mode:
            cfg.sync_mode = sync_mode
            restart_server = True
        if windows_version and windows_version != cfg.windows_version:
            cfg.windows_version = windows_version
            update_reg = True
        if metal_hud is not None:
            cfg.metal_hud = metal_hud
        if retina_mode is not None and retina_mode != cfg.retina_mode:
            cfg.retina_mode = retina_mode
            update_reg = True
            restart_server = True
        if virtual_desktop is not None:
            cfg.virtual_desktop = virtual_desktop
        if advertise_avx is not None:
            cfg.advertise_avx = advertise_avx
        if enable_dlss is not None:
            cfg.enable_dlss = enable_dlss
        if debug_logging is not None:
            cfg.debug_logging = debug_logging
        if prevent_app_nap is not None:
            cfg.prevent_app_nap = prevent_app_nap
        if playstation_controller_fix is not None and playstation_controller_fix != cfg.playstation_controller_fix:
            cfg.playstation_controller_fix = playstation_controller_fix
            update_reg = True
            restart_server = True
        if description is not None:
            cfg.description = description

        if restart_server:
            self.kill_bottle(name)
        self.save_config(cfg)
        if update_reg:
            self.apply_bottle_registry(cfg)
        return cfg

    def is_bottle_running(self, name: str) -> bool:
        """Return True if a live wineserver holds the lock for this bottle."""
        try:
            bdir = self.bottle_path(name)
            st = os.stat(bdir)
        except (BottleError, OSError):
            return False
        lock_path = Path(f"/tmp/.wine-{os.getuid()}/server-{st.st_dev:x}-{st.st_ino:x}/lock")
        if not lock_path.is_file():
            return False
        try:
            with lock_path.open("r+b") as fh:
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return True
                else:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                    return False
        except OSError:
            return False

    def kill_bottle(self, name: str) -> None:
        """Force-stop all running Wine processes and wineserver for a bottle."""
        cfg = self.load_config(name)
        runtime = select_runtime(cfg, runtimes_dir=self.runtimes_dir)
        if runtime is None:
            return
        bdir = self.bottle_path(name)
        env = build_wine_env(bdir, cfg, runtime)
        subprocess.run(
            [str(runtime.wineserver_bin), "-k"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            check=False,
        )

    def reboot_bottle(self, name: str) -> None:
        """Kill any hung processes and cleanly reboot the bottle."""
        self.kill_bottle(name)
        cfg = self.load_config(name)
        runtime = select_runtime(cfg, runtimes_dir=self.runtimes_dir)
        if runtime is None:
            return
        bdir = self.bottle_path(name)
        env = build_wine_env(bdir, cfg, runtime)
        subprocess.run(
            [str(runtime.wine_bin), "wineboot", "-r"],
            env=env,
            cwd=str(bdir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            check=False,
        )

    def clear_webcache(self, name: str) -> int:
        """Clear corrupted CEF web caches (Epic Games & Steam black-screen fix)."""
        bdir = self.bottle_path(name)
        users_dir = bdir / "drive_c" / "users"
        removed = 0
        if not users_dir.is_dir():
            return 0
        for user in users_dir.iterdir():
            if not user.is_dir():
                continue
            epic_saved = user / "AppData" / "Local" / "EpicGamesLauncher" / "Saved"
            if epic_saved.is_dir():
                for child in epic_saved.glob("webcache*"):
                    if child.is_dir():
                        shutil.rmtree(child, ignore_errors=True)
                        removed += 1
            steam_html = user / "AppData" / "Local" / "Steam" / "htmlcache"
            if steam_html.is_dir():
                shutil.rmtree(steam_html, ignore_errors=True)
                removed += 1
        return removed

    def clone_bottle(self, source_name: str, target_name: str) -> BottleConfig:
        src_dir = self.bottle_path(source_name)
        dst_dir = self.bottle_path(target_name)
        if not (src_dir / CONFIG_FILENAME).is_file():
            raise BottleError(f"Source bottle '{source_name}' not found")
        if dst_dir.exists():
            raise BottleError(f"Target bottle '{target_name}' already exists")
        self.kill_bottle(source_name)
        shutil.copytree(src_dir, dst_dir, symlinks=True)
        cfg = self.load_config(source_name)
        cfg.name = target_name
        self.save_config(cfg)
        return cfg

    def rename_bottle(self, old_name: str, new_name: str) -> BottleConfig:
        cleaned = new_name.strip()
        if not cleaned or "/" in cleaned or cleaned in (".", ".."):
            raise BottleError(f"Invalid bottle name: {new_name!r}")
        src_dir = self.bottle_path(old_name)
        dst_dir = self.bottle_path(cleaned)
        if not (src_dir / CONFIG_FILENAME).is_file():
            raise BottleError(f"Bottle '{old_name}' does not exist")
        is_same_entry = dst_dir.exists() and os.path.samefile(src_dir, dst_dir)
        if dst_dir.exists() and not is_same_entry:
            raise BottleError(f"Bottle '{cleaned}' already exists")
        self.kill_bottle(old_name)
        cfg = self.load_config(old_name)
        cfg.name = cleaned
        if src_dir != dst_dir:
            src_dir.rename(dst_dir)
        self.save_config(cfg)
        return cfg

    def export_bottle_archive(self, name: str, dest_zip: Path) -> Path:
        src_dir = self.bottle_path(name)
        if not (src_dir / CONFIG_FILENAME).is_file():
            raise BottleError(f"Bottle '{name}' does not exist")
        self.kill_bottle(name)
        dest = Path(dest_zip).expanduser()
        dest.parent.mkdir(parents=True, exist_ok=True)
        emit_progress(15.0, f"Exporting bottle '{name}' to archive...")
        files = [p for p in src_dir.rglob("*") if p.is_file() or p.is_symlink()]
        total = max(len(files), 1)
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for idx, item in enumerate(files, start=1):
                rel = item.relative_to(src_dir)
                if item.is_symlink():
                    zi = zipfile.ZipInfo(str(rel))
                    zi.create_system = 3
                    zi.external_attr = (0o120777 << 16)
                    zf.writestr(zi, os.readlink(item))
                else:
                    zf.write(item, arcname=str(rel))
                if idx % 200 == 0 or idx == total:
                    pct = 15.0 + 80.0 * (idx / total)
                    emit_progress(pct, f"Archiving '{name}' ({idx}/{total} files)...")
        emit_progress(100.0, f"Exported '{name}' to {dest.name}.")
        return dest

    def restore_bottle_archive(self, archive_path: Path, target_name: str | None = None) -> BottleConfig:
        src = Path(archive_path).expanduser()
        if not src.is_file():
            raise BottleError(f"Archive not found: {src}")
        inferred = target_name.strip() if target_name else src.stem.removesuffix(".ogbottle")
        if not inferred or "/" in inferred:
            raise BottleError(f"Invalid target bottle name: {inferred!r}")
        dst_dir = self.bottle_path(inferred)
        if dst_dir.exists():
            raise BottleError(f"Bottle '{inferred}' already exists")
        emit_progress(20.0, f"Restoring bottle '{inferred}' from archive...")
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst_root = dst_dir.resolve()
        try:
            with zipfile.ZipFile(src, "r") as zf:
                members = zf.infolist()
                total = max(len(members), 1)
                symlinks_to_create: list[tuple[Path, tuple[str, ...], str]] = []

                def _safe_rel_parts(filename: str) -> tuple[str, ...] | None:
                    norm = filename.replace("\\", "/")
                    if not norm or norm.startswith("/"):
                        return None
                    parts = [p for p in norm.split("/") if p not in ("", ".")]
                    if not parts or any(p == ".." for p in parts):
                        return None
                    if len(parts[0]) >= 2 and parts[0][1] == ":":
                        return None
                    return tuple(parts)

                def _has_symlink_ancestor(path: Path) -> bool:
                    cur = dst_root
                    for part in path.relative_to(dst_root).parts[:-1]:
                        cur = cur / part
                        if cur.is_symlink():
                            return True
                    return False

                for idx, member in enumerate(members, start=1):
                    rel_parts = _safe_rel_parts(member.filename)
                    if rel_parts is None:
                        continue
                    target = dst_root.joinpath(*rel_parts)
                    if not target.is_relative_to(dst_root):
                        continue
                    mode = member.external_attr >> 16
                    if (mode & 0o170000) == 0o120000:
                        link_target = zf.read(member).decode("utf-8", errors="replace")
                        symlinks_to_create.append((target, rel_parts, link_target))
                    elif member.is_dir():
                        if not _has_symlink_ancestor(target) and not target.is_symlink():
                            target.mkdir(parents=True, exist_ok=True)
                    else:
                        if _has_symlink_ancestor(target):
                            continue
                        target.parent.mkdir(parents=True, exist_ok=True)
                        if not target.parent.resolve().is_relative_to(dst_root):
                            continue
                        if target.is_symlink():
                            target.unlink()
                        with zf.open(member, "r") as src_fh, target.open("wb") as dst_fh:
                            shutil.copyfileobj(src_fh, dst_fh)
                        perm = mode & 0o777
                        if perm:
                            try:
                                os.chmod(target, perm)
                            except OSError:
                                pass
                    if idx % 200 == 0 or idx == total:
                        emit_progress(20.0 + 75.0 * (idx / total), f"Restoring '{inferred}'...")

                for target, rel_parts, link_target in symlinks_to_create:
                    if _has_symlink_ancestor(target):
                        continue
                    # Allow standard Wine dosdevices drive links (c:, y:, z:) or symlinks resolving inside dst_root
                    is_wine_dosdevice = len(rel_parts) == 2 and rel_parts[0] == "dosdevices"
                    if not is_wine_dosdevice:
                        link_path = Path(link_target)
                        if link_path.is_absolute():
                            continue
                        resolved_dest = (target.parent / link_path).resolve()
                        if not resolved_dest.is_relative_to(dst_root):
                            continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.exists() or target.is_symlink():
                        if target.is_dir() and not target.is_symlink():
                            shutil.rmtree(target)
                        else:
                            target.unlink()
                    target.symlink_to(link_target)
            if (dst_dir / CONFIG_FILENAME).is_file():
                cfg = self.load_config(inferred)
                cfg.name = inferred
            else:
                cfg = BottleConfig(name=inferred)
            self.save_config(cfg)
            emit_progress(100.0, f"Restored bottle '{inferred}'.")
            return cfg
        except Exception:
            shutil.rmtree(dst_dir, ignore_errors=True)
            raise

    def delete_bottle(self, name: str) -> None:
        bdir = self.bottle_path(name)
        if not bdir.exists():
            raise BottleError(f"Bottle '{name}' does not exist")
        try:
            self.kill_bottle(name)
        except Exception:
            pass
        shutil.rmtree(bdir)
