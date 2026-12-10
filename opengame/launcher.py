"""Windows executable / MSI / shortcut launcher and macOS .app bundle wrapper."""

from __future__ import annotations

import ntpath
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from opengame.bottle import BottleError, BottleManager
from opengame.runtime import (
    OPENGAME_WINE11_NAME,
    apply_app_nap_suppression,
    build_wine_env,
    discover_runtimes,
    ensure_runtime_signed,
    find_no_app_nap_dylib,
    posix_to_win_path,
    select_runtime,
    win_to_posix_path,
)
from opengame.shortcuts import _default_compat_args, ensure_exe_icon_png, parse_lnk_file


def _resolve_launch_target(
    bdir: Path,
    target: str,
    extra_args: list[str] | None = None,
    working_dir: str | Path | None = None,
) -> tuple[str, list[str], Path]:
    """Resolve .exe, .msi, .lnk, or builtin Wine command into (wine_cmd_target, args, cwd)."""
    args = list(extra_args or [])
    cwd = Path(working_dir) if working_dir else bdir

    # Handle .lnk shortcut files directly
    target_path = Path(target)
    if target.lower().endswith(".lnk") and target_path.is_file():
        parsed = parse_lnk_file(target_path)
        if parsed and parsed.target_win_path:
            resolved_exe = win_to_posix_path(parsed.target_win_path, bdir)
            if resolved_exe and resolved_exe.is_file():
                if not args and parsed.arguments:
                    try:
                        args = shlex.split(parsed.arguments, posix=False)
                    except ValueError:
                        args = parsed.arguments.split()
                if parsed.working_dir:
                    w_posix = win_to_posix_path(parsed.working_dir, bdir)
                    if w_posix and w_posix.is_dir():
                        cwd = w_posix
                    else:
                        cwd = resolved_exe.parent
                else:
                    cwd = resolved_exe.parent
                target = str(resolved_exe)
                target_path = resolved_exe

    # Attach automatic compatibility flags (e.g. Epic -SkipBuildPatchPrereq, Steam CEF flags)
    exe_name = ntpath.basename(target).lower()
    if exe_name.endswith(".exe"):
        compat = _default_compat_args(target_path)
        if not args:
            args = compat
        elif exe_name in ("steam.exe", "epicgameslauncher.exe"):
            existing = {a.lower() for a in args}
            missing = [flag for flag in compat if flag.lower() not in existing]
            if missing:
                args = [*missing, *args]

    # Set working directory to executable's parent directory if on host disk
    if working_dir is None and target_path.is_file():
        cwd = target_path.parent
    elif len(target) >= 3 and target[1] == ":":
        maybe_posix = win_to_posix_path(target, bdir)
        if maybe_posix and maybe_posix.is_file() and working_dir is None:
            cwd = maybe_posix.parent

    # CRITICAL FIX: msiexec requires a Windows path (Z:\... or C:\...), NEVER a leading '/' POSIX path!
    if target.lower().endswith(".msi"):
        win_msi = posix_to_win_path(target, bdir)
        return "msiexec", ["/i", win_msi, *args], cwd

    # Builtin commands (winecfg, regedit, cmd, control, taskmgr, explorer, msiexec)
    if "/" not in target and "\\" not in target and ":" not in target:
        return target, args, cwd

    win_exe = posix_to_win_path(target, bdir)
    return win_exe, args, cwd


def _ensure_launcher_ini_tweaks(bdir: Path, target: str) -> None:
    """Apply Unreal/CEF Wine stability INI settings before launching EpicGamesLauncher."""
    if "epicgameslauncher.exe" not in target.lower():
        return
    # Patch Portal/Config/DefaultEngine.ini (preserved across -ForcedRestart)
    for def_rel in (
        Path("drive_c/Program Files/Epic Games/Launcher/Portal/Config/DefaultEngine.ini"),
        Path("drive_c/Program Files (x86)/Epic Games/Launcher/Portal/Config/DefaultEngine.ini"),
    ):
        def_ini = bdir / def_rel
        if def_ini.is_file():
            try:
                existing = def_ini.read_text(encoding="utf-8", errors="ignore")
                if "r.CEFGPUAcceleration=0" not in existing:
                    block = "[ConsoleVariables]\nr.CEFGPUAcceleration=0\n"
                    if "[ConsoleVariables]" in existing:
                        updated = existing.replace(
                            "[ConsoleVariables]",
                            "[ConsoleVariables]\nr.CEFGPUAcceleration=0",
                            1,
                        )
                    else:
                        updated = (existing.rstrip() + "\n\n" + block) if existing.strip() else block
                    def_ini.write_text(updated, encoding="utf-8")
            except OSError:
                pass

    users_dir = bdir / "drive_c" / "users"
    candidates = [users_dir / (os.environ.get("USER") or "opengame")]
    if users_dir.is_dir():
        for u in users_dir.iterdir():
            if u.is_dir() and u.name.lower() != "public" and u not in candidates:
                candidates.append(u)
    for udir in candidates:
        cfg_dir = udir / "AppData" / "Local" / "EpicGamesLauncher" / "Saved" / "Config" / "WindowsEditor"
        ini_path = cfg_dir / "Engine.ini"
        try:
            existing = ini_path.read_text(encoding="utf-8", errors="ignore") if ini_path.is_file() else ""
            if "r.CEFGPUAcceleration=0" in existing:
                continue
            cfg_dir.mkdir(parents=True, exist_ok=True)
            block = "[ConsoleVariables]\nr.CEFGPUAcceleration=0\n"
            if "[ConsoleVariables]" in existing:
                updated = existing.replace("[ConsoleVariables]", "[ConsoleVariables]\nr.CEFGPUAcceleration=0", 1)
            else:
                updated = (existing.rstrip() + "\n\n" + block) if existing.strip() else block
            ini_path.write_text(updated, encoding="utf-8")
        except OSError:
            pass


def _wrap_virtual_desktop(
    bottle_name: str,
    virtual_desktop: bool,
    wine_target: str,
    final_args: list[str],
) -> tuple[str, list[str]]:
    if not virtual_desktop:
        return wine_target, final_args
    skip = {"explorer", "explorer.exe", "wineboot", "wineboot.exe", "msiexec", "msiexec.exe", "regedit", "regedit.exe", "cmd", "cmd.exe"}
    if wine_target.lower() in skip:
        return wine_target, final_args
    desk_name = "".join(c if c.isalnum() else "_" for c in bottle_name).strip("_") or "OpenGame"
    return "explorer", [f"/desktop={desk_name},1400x860", wine_target, *final_args]


def _posix_exe_for_target(bottle_dir: Path, raw_target: str, resolved_target: str) -> Path | None:
    for cand_str in (resolved_target, raw_target):
        p = Path(cand_str)
        if p.is_file():
            return p
        maybe = win_to_posix_path(cand_str, bottle_dir)
        if maybe and maybe.is_file():
            return maybe
    return None


def _merge_unique_args(existing: list[str], profile_args: list[str]) -> list[str]:
    merged = list(existing)
    seen_low = {a.lower() for a in merged}
    for arg in profile_args:
        if arg.lower() not in seen_low:
            merged.append(arg)
            seen_low.add(arg.lower())
    return merged


def _needs_steam_cef_watcher(bottle_dir: Path) -> bool:
    """Return True if Steam's 64-bit CEF helper isn't shimmed yet (e.g. fresh bootstrapper install)."""
    from opengame.cef_shim import SHIM_SIZE

    drive_c = bottle_dir / "drive_c"
    for rel in (
        "Program Files (x86)/Steam/bin/cef/cef.win64/steamwebhelper.exe",
        "Program Files/Steam/bin/cef/cef.win64/steamwebhelper.exe",
    ):
        p = drive_c / rel
        if p.is_file() and p.stat().st_size == SHIM_SIZE:
            return False
    return True


def _spawn_steam_cef_shim_watcher(bottle_dir: Path, timeout_seconds: float = 180.0) -> None:
    """Spawn a short-lived detached watcher that shims steamwebhelper.exe right after Steam self-updates.

    On a fresh Steam install, SteamSetup.exe only installs the bootstrapper (`steam.exe`).
    During first launch (or after a Steam client update), Steam downloads and extracts
    `bin/cef/cef.win64/steamwebhelper.exe` and launches it immediately. This watcher
    detects the newly extracted binary, applies the `--in-process-gpu` shim, and terminates
    any unshimmed `steamwebhelper.exe` so Steam auto-restarts it through the shim.
    """
    pkg_root = str(Path(__file__).resolve().parent.parent)
    watcher_code = (
        "import os, signal, subprocess, sys, time\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from opengame.cef_shim import SHIM_SIZE, install_cef_shim_in_bottle\n"
        "bdir = Path(sys.argv[2])\n"
        "deadline = time.monotonic() + float(sys.argv[3])\n"
        "while time.monotonic() < deadline:\n"
        "    time.sleep(1.0)\n"
        "    n = install_cef_shim_in_bottle(bdir)\n"
        "    if n > 0:\n"
        "        # If Steam already spawned the unshimmed steamwebhelper.exe, terminate it\n"
        "        # so Steam immediately respawns it through our newly installed shim.\n"
        "        try:\n"
        "            out = subprocess.check_output(['ps', '-eo', 'pid=,args='], text=True)\n"
        "            for line in out.splitlines():\n"
        "                low = line.lower()\n"
        "                if 'steamwebhelper.exe' in low and 'steamwebhelper_real.exe' not in low:\n"
        "                    pid_str = line.strip().split(None, 1)[0]\n"
        "                    if pid_str.isdigit():\n"
        "                        os.kill(int(pid_str), signal.SIGTERM)\n"
        "        except Exception:\n"
        "            pass\n"
        "        if any(\n"
        "            (bdir / rel).is_file() and (bdir / rel).stat().st_size == SHIM_SIZE\n"
        "            for rel in (\n"
        "                'drive_c/Program Files (x86)/Steam/bin/cef/cef.win64/steamwebhelper.exe',\n"
        "                'drive_c/Program Files/Steam/bin/cef/cef.win64/steamwebhelper.exe',\n"
        "            )\n"
        "        ):\n"
        "            break\n"
    )
    watcher_env = dict(os.environ)
    watcher_env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        subprocess.Popen(
            [sys.executable, "-c", watcher_code, pkg_root, str(bottle_dir), str(timeout_seconds)],
            env=watcher_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
        )
    except OSError:
        pass


def _ensure_epic_online_services(bdir: Path, runtime, env: dict[str, str]) -> None:
    """Install Epic Online Services if bundled in the bottle and not yet installed.

    Epic Games Launcher requires EpicOnlineServicesHost.exe (>= 5.7.0) to install,
    update, or uninstall games (otherwise it blocks with Error Code II-E1007).
    EpicOnlineServicesInstaller.exe requires ADVAPI32.TreeSetNamedSecurityInfoW,
    which is implemented in opengame-wine-11.0.
    """
    eos_host_candidates = (
        bdir / "drive_c/Program Files (x86)/Epic Games/Epic Online Services/service/EpicOnlineServicesHost.exe",
        bdir / "drive_c/Program Files/Epic Games/Epic Online Services/service/EpicOnlineServicesHost.exe",
    )
    if any(p.is_file() for p in eos_host_candidates):
        return
    eos_installer = None
    for rel in (
        "drive_c/Program Files/Epic Games/Launcher/Portal/Extras/EOS/EpicOnlineServicesInstaller.exe",
        "drive_c/Program Files (x86)/Epic Games/Launcher/Portal/Extras/EOS/EpicOnlineServicesInstaller.exe",
    ):
        cand = bdir / rel
        if cand.is_file():
            eos_installer = cand
            break
    if eos_installer is None:
        return
    try:
        subprocess.run(
            [str(runtime.wine_bin), posix_to_win_path(eos_installer, bdir)],
            env=env,
            cwd=str(eos_installer.parent),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            timeout=90,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def run_in_bottle(
    manager: BottleManager,
    bottle_name: str,
    target: str,
    args: list[str] | None = None,
    *,
    working_dir: str | Path | None = None,
    wait: bool = False,
    extra_env: dict[str, str] | None = None,
    metal_hud: bool | None = None,
    advertise_avx: bool | None = None,
) -> int:
    """Launch a Windows executable, MSI installer, .lnk, or Wine tool inside a bottle.

    All Wine processes redirect stdin/stdout/stderr to `<bottle>/Logs/wine.log` with
    `close_fds=True` so daemonized `wineserver`/`winedevice.exe` processes never hold
    caller pipes open.
    """
    base_config = manager.load_config(bottle_name)
    bdir = manager.bottle_path(bottle_name)
    runtime = select_runtime(base_config, runtimes_dir=manager.runtimes_dir)
    if runtime is None:
        raise BottleError(
            "No Wine gaming runtime installed. Click 'Install Gaming Runtime' first."
        )

    from opengame.cef_shim import install_cef_shim_in_bottle
    from opengame.game_profiles import (
        apply_resolved_profile,
        ensure_embedded_cef_shims,
        resolve_game_profile,
    )

    wine_target, final_args, cwd = _resolve_launch_target(
        bdir, target, extra_args=args, working_dir=working_dir
    )
    is_epic = (
        "epicgameslauncher.exe" in target.lower()
        or "epicgameslauncher.exe" in wine_target.lower()
    )

    # EpicGamesLauncher + Epic Online Services require ADVAPI32.TreeSetNamedSecurityInfoW
    # (implemented in opengame-wine-11.0) so game installs don't fail with II-E1007.
    if is_epic and runtime.name != OPENGAME_WINE11_NAME:
        for cand in discover_runtimes(runtimes_dir=manager.runtimes_dir):
            if cand.name == OPENGAME_WINE11_NAME:
                runtime = cand
                base_config.runtime_name = OPENGAME_WINE11_NAME
                manager.save_config(base_config)
                break

    if is_epic:
        _ensure_launcher_ini_tweaks(bdir, wine_target)
    install_cef_shim_in_bottle(bdir)

    exe_posix = _posix_exe_for_target(bdir, target, wine_target)
    if not wait:
        profile = resolve_game_profile(bdir, exe_posix or wine_target, base_config)
        config = apply_resolved_profile(base_config, profile)
        final_args = _merge_unique_args(final_args, profile.extra_args)
        if exe_posix is not None:
            ensure_embedded_cef_shims(exe_posix)
    else:
        profile = None
        config = base_config

    if not wait:
        from opengame.models import GraphicsBackend
        from opengame.perf_tuner import auto_tune_bottle_games, bottle_has_dlss_game

        auto_tune_bottle_games(bdir)
        exe_low = ntpath.basename(wine_target).lower()
        if (
            exe_low in ("epicgameslauncher.exe", "steam.exe")
            and config.graphics_backend in (GraphicsBackend.D3DMETAL, GraphicsBackend.AUTO)
            and not config.enable_dlss
            and bottle_has_dlss_game(bdir)
        ):
            config.enable_dlss = True

    if metal_hud is not None:
        config.metal_hud = metal_hud
    if advertise_avx is not None:
        config.advertise_avx = advertise_avx

    env = build_wine_env(bdir, config, runtime)
    if extra_env:
        env.update(extra_env)

    if not wait:
        ensure_runtime_signed(runtime.root)
        manager.ensure_core_fonts_registered(config, runtime=runtime, env=env)
        if is_epic:
            _ensure_epic_online_services(bdir, runtime, env)
        apply_app_nap_suppression(env, config)
    if ntpath.basename(wine_target).lower() == "steam.exe" or ntpath.basename(target).lower() == "steam.exe":
        manager.ensure_steam_webhelper_compat(config, runtime=runtime, env=env)
        env.setdefault(
            "OPENGAME_CEF_FLAGS",
            "--in-process-gpu --disable-gpu --disable-gpu-compositing --disable-accelerated-video-decode --no-sandbox",
        )
        if not wait:
            _spawn_steam_cef_shim_watcher(
                bdir, timeout_seconds=180.0 if _needs_steam_cef_watcher(bdir) else 45.0
            )
    manager.ensure_epic_launcher_compat(config, runtime=runtime, env=env)
    manager.ensure_rockstar_compat(config, runtime=runtime, env=env)
    use_virtual_desktop = (
        config.virtual_desktop
        and not wait
        and (profile is None or profile.is_store_or_system)
    )
    wine_target, final_args = _wrap_virtual_desktop(
        bottle_name, use_virtual_desktop, wine_target, final_args
    )
    if not cwd.is_dir():
        cwd = bdir

    logs_dir = bdir / "Logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "wine.log"

    cmd = [str(runtime.wine_bin), wine_target, *final_args]
    with log_path.open("ab") as log_fh:
        if profile is not None and not profile.is_store_or_system:
            banner = (
                f"[OpenGame Profile] exe={profile.exe_name} source={profile.source} "
                f"backend={config.graphics_backend.value} avx={int(config.advertise_avx)} "
                f"reason={profile.auto_reason}\n"
            )
            log_fh.write(banner.encode("utf-8", errors="ignore"))
            log_fh.flush()
        if wait:
            res = subprocess.run(
                cmd,
                env=env,
                cwd=str(cwd),
                stdin=subprocess.DEVNULL,
                stdout=log_fh,
                stderr=log_fh,
                close_fds=True,
                check=False,
            )
            return res.returncode

        subprocess.Popen(
            cmd,
            env=env,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=log_fh,
            close_fds=True,
            start_new_session=True,
        )
        return 0


def open_bottle_shell(manager: BottleManager, bottle_name: str) -> Path:
    """Open macOS Terminal pre-configured with the bottle's Wine environment."""
    config = manager.load_config(bottle_name)
    bdir = manager.bottle_path(bottle_name)
    runtime = select_runtime(config, runtimes_dir=manager.runtimes_dir)
    if runtime is None:
        raise BottleError("No Wine gaming runtime installed.")
    env = build_wine_env(bdir, config, runtime, base_env={})
    shell_script = bdir / ".opengame_shell.command"
    exports = "\n".join(f"export {k}={shlex.quote(v)}" for k, v in sorted(env.items()))
    banner_msg = f"OpenGame Bottle Shell: {bottle_name} ({runtime.name} / {config.graphics_backend.value})"
    shell_script.write_text(
        "#!/bin/zsh\n"
        f"{exports}\n"
        f"cd {shlex.quote(str(bdir / 'drive_c'))}\n"
        f"echo {shlex.quote(banner_msg)}\n"
        "exec /bin/zsh -l\n",
        encoding="utf-8",
    )
    shell_script.chmod(0o755)
    subprocess.Popen(
        ["/usr/bin/open", "-a", "Terminal", str(shell_script)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    return shell_script


def _png_to_icns(png_path: Path, icns_dest: Path) -> bool:
    """Convert a PNG image into a native macOS .icns file using sips + iconutil."""
    iconset = icns_dest.parent / (icns_dest.stem + ".iconset")
    if iconset.exists():
        shutil.rmtree(iconset)
    iconset.mkdir(parents=True, exist_ok=True)
    sizes = [16, 32, 128, 256, 512]
    for sz in sizes:
        subprocess.run(
            [
                "/usr/bin/sips",
                "-z",
                str(sz),
                str(sz),
                str(png_path),
                "--out",
                str(iconset / f"icon_{sz}x{sz}.png"),
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        sz2 = sz * 2
        subprocess.run(
            [
                "/usr/bin/sips",
                "-z",
                str(sz2),
                str(sz2),
                str(png_path),
                "--out",
                str(iconset / f"icon_{sz}x{sz}@2x.png"),
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    rc = subprocess.run(
        ["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", str(icns_dest)],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ).returncode
    shutil.rmtree(iconset, ignore_errors=True)
    return rc == 0 and icns_dest.is_file()


def create_app_wrapper(
    manager: BottleManager,
    bottle_name: str,
    *,
    app_name: str,
    executable: str,
    extra_args: list[str] | None = None,
    output_dir: Path | None = None,
) -> Path:
    """Generate a native macOS `.app` bundle (with real extracted game icon) in ~/Applications/OpenGame."""
    config = manager.load_config(bottle_name)
    bdir = manager.bottle_path(bottle_name)
    runtime = select_runtime(config, runtimes_dir=manager.runtimes_dir)
    if runtime is None:
        raise BottleError("Cannot create .app wrapper before installing a Wine runtime.")

    dest_root = (output_dir or (Path.home() / "Applications" / "OpenGame")).expanduser()
    dest_root.mkdir(parents=True, exist_ok=True)

    safe_name = "".join(c for c in app_name.removesuffix(".app") if c not in "/:").strip() or "Game"
    app_bundle = dest_root / f"{safe_name}.app"
    contents = app_bundle / "Contents"
    macos_dir = contents / "MacOS"
    resources_dir = contents / "Resources"
    macos_dir.mkdir(parents=True, exist_ok=True)
    resources_dir.mkdir(parents=True, exist_ok=True)

    # Extract icon if possible
    exe_posix = Path(executable)
    if not exe_posix.is_file():
        maybe = win_to_posix_path(executable, bdir)
        if maybe:
            exe_posix = maybe
    has_icns = False
    if exe_posix.is_file():
        png = ensure_exe_icon_png(exe_posix, bdir / ".opengame_icons")
        if png:
            has_icns = _png_to_icns(png, resources_dir / "AppIcon.icns")

    bundle_slug = "".join(c.lower() if c.isalnum() else "-" for c in safe_name).strip("-")
    info_plist: dict[str, object] = {
        "CFBundleDevelopmentRegion": "en",
        "CFBundleExecutable": "launch",
        "CFBundleIdentifier": f"org.opengame.shortcut.{bundle_slug or 'app'}",
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": safe_name,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "1.0",
        "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "14.0",
        "LSApplicationCategoryType": "public.app-category.games",
        "GCSupportsGameMode": True,
        "LSSupportsGameMode": True,
        "NSHighResolutionCapable": config.retina_mode,
    }
    if has_icns:
        info_plist["CFBundleIconFile"] = "AppIcon"

    with (contents / "Info.plist").open("wb") as fh:
        plistlib.dump(info_plist, fh)

    from opengame.cef_shim import install_cef_shim_in_bottle
    from opengame.game_profiles import (
        apply_resolved_profile,
        ensure_embedded_cef_shims,
        resolve_game_profile,
    )
    from opengame.models import GraphicsBackend
    from opengame.perf_tuner import auto_tune_bottle_games, bottle_has_dlss_game

    wine_target, final_args, cwd = _resolve_launch_target(bdir, executable, extra_args=extra_args)
    is_epic = (
        "epicgameslauncher.exe" in executable.lower()
        or "epicgameslauncher.exe" in wine_target.lower()
    )
    if is_epic and runtime.name != OPENGAME_WINE11_NAME:
        for cand in discover_runtimes(runtimes_dir=manager.runtimes_dir):
            if cand.name == OPENGAME_WINE11_NAME:
                runtime = cand
                config.runtime_name = OPENGAME_WINE11_NAME
                manager.save_config(config)
                break
    if is_epic:
        _ensure_launcher_ini_tweaks(bdir, wine_target)

    install_cef_shim_in_bottle(bdir)
    target_posix = _posix_exe_for_target(bdir, executable, wine_target)
    profile = resolve_game_profile(bdir, target_posix or wine_target, config)
    effective_config = apply_resolved_profile(config, profile)
    final_args = _merge_unique_args(final_args, profile.extra_args)
    if target_posix is not None:
        ensure_embedded_cef_shims(target_posix)

    auto_tune_bottle_games(bdir)
    exe_low = ntpath.basename(wine_target).lower()
    if (
        exe_low in ("epicgameslauncher.exe", "steam.exe")
        and effective_config.graphics_backend in (GraphicsBackend.D3DMETAL, GraphicsBackend.AUTO)
        and not effective_config.enable_dlss
        and bottle_has_dlss_game(bdir)
    ):
        effective_config.enable_dlss = True

    ensure_runtime_signed(runtime.root)
    env = build_wine_env(bdir, effective_config, runtime, base_env={})
    manager.ensure_core_fonts_registered(effective_config, runtime=runtime, env=env)
    if is_epic:
        _ensure_epic_online_services(bdir, runtime, env)
    if ntpath.basename(wine_target).lower() == "steam.exe" or ntpath.basename(executable).lower() == "steam.exe":
        manager.ensure_steam_webhelper_compat(effective_config, runtime=runtime, env=env)
        env.setdefault(
            "OPENGAME_CEF_FLAGS",
            "--in-process-gpu --disable-gpu --disable-gpu-compositing --disable-accelerated-video-decode --no-sandbox",
        )
    manager.ensure_epic_launcher_compat(effective_config, runtime=runtime, env=env)
    manager.ensure_rockstar_compat(effective_config, runtime=runtime, env=env)
    if effective_config.prevent_app_nap:
        src_dylib = find_no_app_nap_dylib()
        if src_dylib is not None:
            bundled_dylib = resources_dir / src_dylib.name
            try:
                shutil.copy2(src_dylib, bundled_dylib)
                apply_app_nap_suppression(env, effective_config, dylib_path=bundled_dylib)
            except OSError:
                apply_app_nap_suppression(env, effective_config, dylib_path=src_dylib)
    use_virtual_desktop = effective_config.virtual_desktop and profile.is_store_or_system
    wine_target, final_args = _wrap_virtual_desktop(
        bottle_name, use_virtual_desktop, wine_target, final_args
    )

    export_lines = "\n".join(f"export {k}={shlex.quote(v)}" for k, v in sorted(env.items()))
    quoted_args = " ".join(shlex.quote(a) for a in final_args)
    script = (
        "#!/bin/zsh\n"
        "set -euo pipefail\n"
        f"cd {shlex.quote(str(cwd))} || true\n"
        f"{export_lines}\n"
        f"exec {shlex.quote(str(runtime.wine_bin))} {shlex.quote(wine_target)} {quoted_args} \"$@\"\n"
    )
    launch_bin = macos_dir / "launch"
    launch_bin.write_text(script, encoding="utf-8")
    launch_bin.chmod(0o755)
    bundled_nap = resources_dir / "libopengame_no_app_nap.dylib"
    if bundled_nap.is_file():
        subprocess.run(["codesign", "--force", "--sign", "-", str(bundled_nap)], check=False)
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app_bundle)], check=False)
    return app_bundle
