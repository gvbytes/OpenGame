"""Command-line interface for OpenGame."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Ensure relocatable/standalone Python builds on macOS always find Apple's system CA bundle
if not os.environ.get("SSL_CERT_FILE") and os.path.isfile("/etc/ssl/cert.pem"):
    os.environ["SSL_CERT_FILE"] = "/etc/ssl/cert.pem"

from opengame import __version__
from opengame.bottle import BottleError, BottleManager
from opengame.catalog import STORE_CATALOG, install_store_into_bottle, install_vcrun2022
from opengame.compat import check_game_anticheat, sync_all_compat_feeds
from opengame.epic import (
    epic_auth,
    epic_import_game,
    epic_install_game,
    epic_launch_game,
    epic_list_games,
    epic_logout,
    epic_move_game,
    epic_status,
    epic_sync_saves,
    epic_uninstall_game,
    epic_verify_game,
)
from opengame.launcher import create_app_wrapper, open_bottle_shell, run_in_bottle
from opengame.models import GraphicsBackend, SyncMode, WindowsVersion
from opengame.redist import install_redist, list_bottle_redists
from opengame.runtime import (
    RuntimeErrorOpenGame,
    clear_d3dmetal_shader_cache,
    discover_runtimes,
    ensure_runtime_signed,
    import_gptk_dmg,
    install_opengame_runtime,
    run_system_diagnostics,
    select_runtime,
)
from opengame.shortcuts import discover_bottle_apps
from opengame.updater import check_engine_updates, rollback_dxmt_in_runtimes, update_dxmt_in_runtimes


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="opengame",
        description="Open-source macOS Windows gaming compatibility layer & bottle manager.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--bottles-dir", type=Path, default=None)
    parser.add_argument("--runtimes-dir", type=Path, default=None)

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="List bottles as JSON.")
    sub.add_parser("runtimes", help="List discovered Wine gaming runtimes as JSON.")
    sub.add_parser("catalog", help="List game store catalog as JSON.")

    p_rt = sub.add_parser("install-runtime", help="Download & assemble OpenGame Wine 11.0 + DXMT + D3DMetal + DXVK.")
    p_rt.add_argument("--force", action="store_true")

    p_init = sub.add_parser("init", help="Create and initialize a new bottle.")
    p_init.add_argument("name")
    p_init.add_argument("--winver", choices=[v.value for v in WindowsVersion], default="win10")
    p_init.add_argument("--backend", choices=[b.value for b in GraphicsBackend], default="auto")
    p_init.add_argument("--sync", choices=[s.value for s in SyncMode], default="msync")
    p_init.add_argument("--runtime", default=None)
    p_init.add_argument("--description", default="")
    p_init.add_argument("--virtual-desktop", choices=["on", "off"], default="off")
    p_init.add_argument("--no-wineboot", action="store_true")

    p_info = sub.add_parser("info", help="Show JSON configuration for a bottle.")
    p_info.add_argument("name")

    p_cfg = sub.add_parser("config", help="Update settings on a bottle.")
    p_cfg.add_argument("name")
    p_cfg.add_argument("--backend", choices=[b.value for b in GraphicsBackend])
    p_cfg.add_argument("--sync", choices=[s.value for s in SyncMode])
    p_cfg.add_argument("--winver", choices=[v.value for v in WindowsVersion])
    p_cfg.add_argument("--runtime", default=None)
    p_cfg.add_argument("--metal-hud", choices=["on", "off"])
    p_cfg.add_argument("--retina", choices=["on", "off"])
    p_cfg.add_argument("--avx", choices=["on", "off"])
    p_cfg.add_argument("--dlss", choices=["on", "off"])
    p_cfg.add_argument("--debug", choices=["on", "off"])
    p_cfg.add_argument("--virtual-desktop", choices=["on", "off"])
    p_cfg.add_argument("--app-nap", choices=["on", "off"], help="Prevent macOS App Nap throttling for games.")
    p_cfg.add_argument(
        "--ps-controller-fix",
        choices=["on", "off"],
        help="Route PlayStation DualShock 4/DualSense through SDL to XInput (DisableHidraw).",
    )
    p_cfg.add_argument("--description", default=None)

    p_store = sub.add_parser("install-store", help="Install or launch a game store.")
    p_store.add_argument("store_id")
    p_store.add_argument("--bottle", default=None)
    p_store.add_argument("--no-wait", action="store_true")

    p_vc = sub.add_parser("install-vcrun", help="Install Visual C++ 2022 x86 & x64 into a bottle.")
    p_vc.add_argument("name")

    p_repair = sub.add_parser("repair", help="Re-apply Core Fonts, Registry fixes, and clear CEF webcache.")
    p_repair.add_argument("name")

    p_kill = sub.add_parser("kill", help="Force-quit all Wine processes in a bottle.")
    p_kill.add_argument("name")

    p_reboot = sub.add_parser("reboot", help="Reboot a bottle.")
    p_reboot.add_argument("name")

    p_scan = sub.add_parser("scan-apps", help="Discover installed launchers, shortcuts, and games.")
    p_scan.add_argument("name")

    p_run = sub.add_parser("run", help="Run a Windows .exe, .msi, .lnk, or Wine tool.")
    p_run.add_argument("name")
    p_run.add_argument("target")
    p_run.add_argument("--workdir", default=None)
    p_run.add_argument("--wait", action="store_true")
    p_run.add_argument("--env", action="append", default=[])
    p_run.add_argument("--metal-hud", action="store_true")
    p_run.add_argument("--no-avx", action="store_true")
    p_run.add_argument("--save-launcher", default=None)
    p_run.add_argument("args", nargs=argparse.REMAINDER)

    p_wrap = sub.add_parser("wrap", help="Create a standalone macOS .app wrapper.")
    p_wrap.add_argument("name")
    p_wrap.add_argument("--app-name", required=True)
    p_wrap.add_argument("--exe", required=True)
    p_wrap.add_argument("--out", type=Path, default=None)
    p_wrap.add_argument("args", nargs=argparse.REMAINDER)

    p_clone = sub.add_parser("clone", help="Clone an existing bottle.")
    p_clone.add_argument("source")
    p_clone.add_argument("target")

    p_rename = sub.add_parser("rename", help="Rename an existing bottle.")
    p_rename.add_argument("source")
    p_rename.add_argument("target")

    p_exp = sub.add_parser("export", help="Export a bottle to a zip archive.")
    p_exp.add_argument("name")
    p_exp.add_argument("dest", type=Path)

    p_rest = sub.add_parser("restore", help="Restore a bottle from a zip archive.")
    p_rest.add_argument("archive", type=Path)
    p_rest.add_argument("--name", default=None)

    p_shell = sub.add_parser("open-shell", help="Open Terminal preconfigured for a bottle.")
    p_shell.add_argument("name")

    p_del = sub.add_parser("delete", help="Delete a bottle.")
    p_del.add_argument("name")

    p_gp = sub.add_parser("game-profile", help="Inspect resolved compatibility profile for a game.")
    p_gp.add_argument("name")
    p_gp.add_argument("target")

    p_sgp = sub.add_parser("set-game-profile", help="Save or reset per-game compatibility overrides.")
    p_sgp.add_argument("name")
    p_sgp.add_argument("target")
    p_sgp.add_argument("--backend", choices=[b.value for b in GraphicsBackend], default="auto")
    p_sgp.add_argument("--arg", action="append", default=[])
    p_sgp.add_argument("--avx", choices=["default", "on", "off"], default="default")
    p_sgp.add_argument("--metal-hud", choices=["default", "on", "off"], default="default")
    p_sgp.add_argument("--dlss", choices=["default", "on", "off"], default="default")
    p_sgp.add_argument("--dll", action="append", default=[])
    p_sgp.add_argument("--env", action="append", default=[])
    p_sgp.add_argument("--reset", action="store_true")

    # Epic Games native integration
    sub.add_parser("epic-status", help="Show Epic Games login status.")
    p_ea = sub.add_parser("epic-auth", help="Authenticate Epic Games with an authorization code.")
    p_ea.add_argument("code")
    sub.add_parser("epic-logout", help="Log out of Epic Games.")
    sub.add_parser("epic-list", help="List owned Epic Games titles.")
    p_ei = sub.add_parser("epic-install", help="Install an Epic game into EpicGames bottle.")
    p_ei.add_argument("app_name")
    p_ei.add_argument("--bottle", default="EpicGames")
    p_el = sub.add_parser("epic-launch", help="Launch an installed Epic game.")
    p_el.add_argument("app_name")
    p_el.add_argument("--bottle", default="EpicGames")
    p_esync = sub.add_parser("epic-sync-saves", help="Sync Epic Games cloud saves for a title.")
    p_esync.add_argument("app_name")
    p_esync.add_argument("--bottle", default="EpicGames")
    p_esync.add_argument("--direction", choices=["both", "upload", "download"], default="both")
    p_esync.add_argument("--save-path", type=Path, default=None, help="Explicit local save folder path")
    p_esync.add_argument("--accept-path", action="store_true", help="Accept Legendary's computed default save path")
    p_ever = sub.add_parser("epic-verify", help="Verify (and optionally repair) an installed Epic game.")
    p_ever.add_argument("app_name")
    p_ever.add_argument("--repair", action="store_true")
    p_eun = sub.add_parser("epic-uninstall", help="Uninstall an Epic game.")
    p_eun.add_argument("app_name")
    p_eun.add_argument("--keep-files", action="store_true")
    p_eimp = sub.add_parser("epic-import", help="Import an existing Epic game folder without re-downloading.")
    p_eimp.add_argument("app_name")
    p_eimp.add_argument("path", type=Path)
    p_eimp.add_argument("--disable-check", action="store_true")
    p_emov = sub.add_parser("epic-move", help="Move an installed Epic game folder to a new destination.")
    p_emov.add_argument("app_name")
    p_emov.add_argument("dest", type=Path)

    # Phase 1: Cloud Profiles, Anti-Cheat Pre-Flight, Dynamic Engine Updates, Redistributables
    sub.add_parser("sync-profiles", help="Sync cloud compatibility profiles and Mac anti-cheat database.")

    p_ac = sub.add_parser("anticheat-check", help="Check a game path, exe, or title for macOS anti-cheat compatibility.")
    p_ac.add_argument("target", help="Executable path, game directory, or game title")
    p_ac.add_argument("--title", default=None)
    p_ac.add_argument("--epic-app", default=None)
    p_ac.add_argument("--epic-namespace", default=None)
    p_ac.add_argument("--steam-id", default=None)

    sub.add_parser("check-updates", help="Check GitHub for newer DXMT, Wine, and Template engine releases.")
    sub.add_parser("update-dxmt", help="Hot-update DXMT to the latest release across installed OpenGame runtimes.")
    sub.add_parser("rollback-dxmt", help="Roll back DXMT to the previous backed-up version (wine.prev).")
    sub.add_parser("all-games", help="List all installed Steam, Epic, and standalone games across all bottles.")

    p_rlist = sub.add_parser("redists", help="List available and installed Windows redistributables for a bottle.")
    p_rlist.add_argument("name", help="Bottle name")

    p_rinst = sub.add_parser("install-redist", help="Install a Windows redistributable recipe into a bottle.")
    p_rinst.add_argument("name", help="Bottle name")
    p_rinst.add_argument(
        "redist_id",
        help="Recipe ID (gaming_essentials, vcrun2022, dxjun2010, dotnet8, media_codecs, corefonts)",
    )

    p_tune = sub.add_parser("tune", help="Dynamically optimize UE4/UE5 game configs in a bottle for this Mac.")
    p_tune.add_argument("name", help="Bottle name")
    p_tune.add_argument("--force", action="store_true", help="Re-apply tuning even if already tuned once")

    p_diag = sub.add_parser("diagnostics", help="Check Rosetta, Wine signatures, D3DMetal, App Nap, and caches.")
    p_diag.add_argument("--fix", action="store_true", help="Re-sign any Wine binaries with invalid signatures.")

    sub.add_parser("clear-shader-cache", help="Clear macOS D3DMetal compiled shader caches.")

    p_gptk = sub.add_parser("import-gptk", help="Upgrade D3DMetal in installed runtimes from an Apple GPTK .dmg.")
    p_gptk.add_argument("dmg", type=Path, help="Path to Apple Game Porting Toolkit .dmg")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    manager = BottleManager(root=args.bottles_dir, runtimes_dir=args.runtimes_dir)

    try:
        if args.command == "list":
            bottles = []
            for b in manager.list_bottles():
                d = b.to_dict()
                d["path"] = str(manager.bottle_path(b.name))
                d["running"] = manager.is_bottle_running(b.name)
                bottles.append(d)
            print(json.dumps(bottles, indent=2))
            return 0

        if args.command == "runtimes":
            rts = [r.to_dict() for r in discover_runtimes(runtimes_dir=args.runtimes_dir)]
            print(json.dumps(rts, indent=2))
            return 0

        if args.command == "catalog":
            print(json.dumps([s.to_dict() for s in STORE_CATALOG], indent=2))
            return 0

        if args.command == "install-runtime":
            rt = install_opengame_runtime(runtimes_dir=args.runtimes_dir, force=args.force)
            print(json.dumps(rt.to_dict(), indent=2))
            return 0

        if args.command == "init":
            cfg = manager.create_bottle(
                args.name,
                windows_version=WindowsVersion(args.winver),
                graphics_backend=GraphicsBackend(args.backend),
                sync_mode=SyncMode(args.sync),
                runtime_name=args.runtime,
                description=args.description,
                virtual_desktop=(args.virtual_desktop == "on"),
                initialize_wine=not args.no_wineboot,
            )
            d = cfg.to_dict()
            d["path"] = str(manager.bottle_path(cfg.name))
            print(json.dumps(d, indent=2))
            return 0

        if args.command == "info":
            cfg = manager.load_config(args.name)
            d = cfg.to_dict()
            d["path"] = str(manager.bottle_path(cfg.name))
            d["running"] = manager.is_bottle_running(cfg.name)
            print(json.dumps(d, indent=2))
            return 0

        if args.command == "config":
            cfg = manager.update_bottle(
                args.name,
                graphics_backend=GraphicsBackend(args.backend) if args.backend else None,
                sync_mode=SyncMode(args.sync) if args.sync else None,
                windows_version=WindowsVersion(args.winver) if args.winver else None,
                runtime_name=args.runtime,
                metal_hud=(args.metal_hud == "on") if args.metal_hud else None,
                retina_mode=(args.retina == "on") if args.retina else None,
                advertise_avx=(args.avx == "on") if args.avx else None,
                enable_dlss=(args.dlss == "on") if args.dlss else None,
                debug_logging=(args.debug == "on") if args.debug else None,
                virtual_desktop=(args.virtual_desktop == "on") if args.virtual_desktop else None,
                prevent_app_nap=(args.app_nap == "on") if args.app_nap else None,
                playstation_controller_fix=(args.ps_controller_fix == "on") if args.ps_controller_fix else None,
                description=args.description,
            )
            print(json.dumps(cfg.to_dict(), indent=2))
            return 0

        if args.command == "install-store":
            res = install_store_into_bottle(
                manager,
                args.store_id,
                bottle_name=args.bottle,
                wait_for_installer=not args.no_wait,
            )
            print(json.dumps(res, indent=2))
            return 0

        if args.command == "install-vcrun":
            install_vcrun2022(manager, args.name)
            (manager.bottle_path(args.name) / ".vcrun2022_installed").write_text("ok\n")
            print(json.dumps({"bottle": args.name, "vcrun2022": "installed"}, indent=2))
            return 0

        if args.command == "repair":
            cfg = manager.load_config(args.name)
            bdir = manager.bottle_path(args.name)
            fonts = manager.bridge_macos_fonts(bdir)
            cleared = manager.clear_webcache(args.name)
            rt = select_runtime(cfg, runtimes_dir=args.runtimes_dir)
            resigned = ensure_runtime_signed(rt.root) if rt is not None else []
            manager.apply_bottle_registry(cfg)
            print(
                json.dumps(
                    {
                        "fonts_added": fonts,
                        "caches_cleared": cleared,
                        "resigned_binaries": len(resigned),
                    },
                    indent=2,
                )
            )
            return 0

        if args.command == "kill":
            manager.kill_bottle(args.name)
            print(json.dumps({"killed": args.name}))
            return 0

        if args.command == "reboot":
            manager.reboot_bottle(args.name)
            print(json.dumps({"rebooted": args.name}))
            return 0

        if args.command == "scan-apps":
            apps = [a.to_dict() for a in discover_bottle_apps(manager, args.name)]
            print(json.dumps(apps, indent=2))
            return 0

        if args.command == "run":
            wait_flag = args.wait
            workdir_val = args.workdir
            hud_override = True if args.metal_hud else None
            avx_override = False if args.no_avx else None
            extra_env: dict[str, str] = {}
            for item in args.env:
                if "=" in item:
                    k, v = item.split("=", 1)
                    if k.strip():
                        extra_env[k.strip()] = v

            extra: list[str] = []
            it = iter(args.args)
            after_dashdash = False
            for tok in it:
                if not after_dashdash and tok == "--":
                    after_dashdash = True
                    continue
                if not after_dashdash and tok == "--wait":
                    wait_flag = True
                    continue
                if not after_dashdash and tok == "--workdir":
                    workdir_val = next(it, workdir_val)
                    continue
                extra.append(tok)

            if args.save_launcher:
                create_app_wrapper(
                    manager,
                    args.name,
                    app_name=args.save_launcher,
                    executable=args.target,
                    extra_args=extra,
                )

            rc = run_in_bottle(
                manager,
                args.name,
                args.target,
                extra,
                working_dir=workdir_val,
                wait=wait_flag,
                extra_env=extra_env or None,
                metal_hud=hud_override,
                advertise_avx=avx_override,
            )
            print(json.dumps({"launched": args.target, "return_code": rc}))
            return 0

        if args.command == "wrap":
            extra = [a for a in args.args if a != "--"]
            bundle = create_app_wrapper(
                manager,
                args.name,
                app_name=args.app_name,
                executable=args.exe,
                extra_args=extra,
                output_dir=args.out,
            )
            print(json.dumps({"wrapper": str(bundle)}))
            return 0

        if args.command == "clone":
            cfg = manager.clone_bottle(args.source, args.target)
            print(json.dumps(cfg.to_dict(), indent=2))
            return 0

        if args.command == "rename":
            cfg = manager.rename_bottle(args.source, args.target)
            print(json.dumps(cfg.to_dict(), indent=2))
            return 0

        if args.command == "export":
            out_zip = manager.export_bottle_archive(args.name, args.dest)
            print(json.dumps({"exported": str(out_zip)}))
            return 0

        if args.command == "restore":
            cfg = manager.restore_bottle_archive(args.archive, target_name=args.name)
            print(json.dumps(cfg.to_dict(), indent=2))
            return 0

        if args.command == "open-shell":
            script = open_bottle_shell(manager, args.name)
            print(json.dumps({"shell_script": str(script)}))
            return 0

        if args.command == "delete":
            manager.delete_bottle(args.name)
            print(json.dumps({"deleted": args.name}))
            return 0

        if args.command == "game-profile":
            from opengame.game_profiles import resolve_game_profile

            cfg = manager.load_config(args.name)
            bdir = manager.bottle_path(args.name)
            prof = resolve_game_profile(bdir, args.target, cfg)
            print(json.dumps(prof.to_dict(), indent=2))
            return 0

        if args.command == "set-game-profile":
            from opengame.game_profiles import (
                delete_game_override,
                resolve_game_profile,
                set_game_override,
            )

            cfg = manager.load_config(args.name)
            bdir = manager.bottle_path(args.name)
            if args.reset:
                delete_game_override(bdir, args.target)
            else:
                dll_map: dict[str, str] = {}
                for item in args.dll:
                    if "=" in item:
                        k, v = item.split("=", 1)
                        if k.strip():
                            dll_map[k.strip()] = v.strip()
                env_map: dict[str, str] = {}
                for item in args.env:
                    if "=" in item:
                        k, v = item.split("=", 1)
                        if k.strip():
                            env_map[k.strip()] = v
                avx_val = None if args.avx == "default" else (args.avx == "on")
                hud_val = None if args.metal_hud == "default" else (args.metal_hud == "on")
                dlss_val = None if args.dlss == "default" else (args.dlss == "on")
                set_game_override(
                    bdir,
                    args.target,
                    graphics_backend=args.backend,
                    extra_args=list(args.arg),
                    advertise_avx=avx_val,
                    metal_hud=hud_val,
                    enable_dlss=dlss_val,
                    dll_overrides=dll_map or None,
                    env=env_map or None,
                )
            prof = resolve_game_profile(bdir, args.target, cfg)
            print(json.dumps(prof.to_dict(), indent=2))
            return 0

        if args.command == "epic-status":
            print(json.dumps(epic_status(), indent=2))
            return 0

        if args.command == "epic-auth":
            print(json.dumps(epic_auth(args.code), indent=2))
            return 0

        if args.command == "epic-logout":
            print(json.dumps(epic_logout(), indent=2))
            return 0

        if args.command == "epic-list":
            print(json.dumps(epic_list_games(), indent=2))
            return 0

        if args.command == "epic-install":
            print(json.dumps(epic_install_game(manager, args.app_name, bottle_name=args.bottle), indent=2))
            return 0

        if args.command == "epic-launch":
            print(json.dumps(epic_launch_game(manager, args.app_name, bottle_name=args.bottle), indent=2))
            return 0

        if args.command == "epic-sync-saves":
            print(
                json.dumps(
                    epic_sync_saves(
                        manager,
                        args.app_name,
                        bottle_name=args.bottle,
                        direction=args.direction,
                        save_path=args.save_path,
                        accept_path=args.accept_path,
                    ),
                    indent=2,
                )
            )
            return 0

        if args.command == "epic-verify":
            print(json.dumps(epic_verify_game(args.app_name, repair=args.repair), indent=2))
            return 0

        if args.command == "epic-uninstall":
            print(json.dumps(epic_uninstall_game(args.app_name, keep_files=args.keep_files), indent=2))
            return 0

        if args.command == "epic-import":
            print(
                json.dumps(
                    epic_import_game(args.app_name, args.path, disable_check=args.disable_check),
                    indent=2,
                )
            )
            return 0

        if args.command == "epic-move":
            print(json.dumps(epic_move_game(args.app_name, args.dest), indent=2))
            return 0

        if args.command == "sync-profiles":
            print(json.dumps(sync_all_compat_feeds(), indent=2))
            return 0

        if args.command == "anticheat-check":
            rep = check_game_anticheat(
                args.target,
                title=args.title or (None if Path(args.target).exists() else args.target),
                epic_app_name=args.epic_app,
                epic_namespace=args.epic_namespace,
                steam_app_id=args.steam_id,
            )
            print(json.dumps(rep.to_dict(), indent=2))
            return 0

        if args.command == "check-updates":
            print(json.dumps(check_engine_updates(runtimes_dir=args.runtimes_dir), indent=2))
            return 0

        if args.command == "update-dxmt":
            print(json.dumps(update_dxmt_in_runtimes(runtimes_dir=args.runtimes_dir), indent=2))
            return 0

        if args.command == "rollback-dxmt":
            print(json.dumps(rollback_dxmt_in_runtimes(runtimes_dir=args.runtimes_dir), indent=2))
            return 0

        if args.command == "all-games":
            from opengame.epic import _legendary_installed_json_path, recover_epic_move_journals
            from opengame.game_profiles import resolve_game_profile

            # Recover any interrupted move journals before indexing
            recover_epic_move_journals()

            # Index installed Epic games using real Path containment + registered executable
            epic_entries: list[dict[str, object]] = []
            inst_file = _legendary_installed_json_path()
            if inst_file.is_file():
                try:
                    raw_epic = json.loads(inst_file.read_text(encoding="utf-8"))
                    if isinstance(raw_epic, dict):
                        for app_id, entry in raw_epic.items():
                            if isinstance(entry, dict) and entry.get("install_path"):
                                idir = Path(str(entry["install_path"])).expanduser().resolve()
                                exe_rel = str(entry.get("executable") or "").replace("\\", "/")
                                reg_exe = (idir / exe_rel).resolve() if exe_rel else None
                                epic_entries.append(
                                    {
                                        "app_name": str(app_id),
                                        "title": str(entry.get("title") or app_id),
                                        "install_dir": idir,
                                        "install_path": str(entry["install_path"]),
                                        "executable": exe_rel,
                                        "registered_exe": reg_exe,
                                        "supports_cloud_saves": bool(entry.get("save_path")),
                                    }
                                )
                except (OSError, json.JSONDecodeError):
                    pass

            def _match_epic_entry(candidate_exe: Path) -> dict[str, object] | None:
                resolved_exe = candidate_exe.resolve()
                # 1. Exact registered executable match wins unconditionally
                for einfo in epic_entries:
                    reg = einfo["registered_exe"]
                    if isinstance(reg, Path) and resolved_exe == reg:
                        return einfo
                # 2. Strict Path containment (is_relative_to prevents Demo vs Demo2 collisions!)
                contained: list[dict[str, object]] = []
                for einfo in epic_entries:
                    idir = einfo["install_dir"]
                    if isinstance(idir, Path):
                        try:
                            if resolved_exe.is_relative_to(idir):
                                contained.append(einfo)
                        except ValueError:
                            pass
                if not contained:
                    return None
                # Deepest install directory wins if directories are nested
                contained.sort(key=lambda e: len(e["install_dir"].parts), reverse=True)  # type: ignore[union-attr]
                return contained[0]

            unified: list[dict[str, object]] = []
            seen_epic_ids: set[str] = set()
            for b in manager.list_bottles():
                bdir = manager.bottle_path(b.name)
                log_file = bdir / "Logs" / "wine.log"
                for app in discover_bottle_apps(manager, b.name):
                    if app.kind == "store":
                        continue
                    exe_path_obj = Path(app.exe_path)
                    matched_epic = _match_epic_entry(exe_path_obj)
                    matched_epic_id = str(matched_epic["app_name"]) if matched_epic else None
                    epic_cloud = bool(matched_epic["supports_cloud_saves"]) if matched_epic else False
                    if matched_epic_id:
                        seen_epic_ids.add(matched_epic_id)
                    exe_low = str(exe_path_obj.resolve()).lower()
                    source_kind = "epic" if matched_epic_id else ("steam" if "steamapps" in exe_low else "bottle")
                    game_log = (bdir / "Logs" / f"epic_{matched_epic_id}.log") if matched_epic_id else log_file
                    unified.append(
                        {
                            "id": f"{b.name}::{app.id}",
                            "name": app.name,
                            "bottle": b.name,
                            "source": source_kind,
                            "exe_path": app.exe_path,
                            "args": app.args,
                            "working_dir": app.working_dir,
                            "icon_png": app.icon_png,
                            "profile_badge": app.profile_badge,
                            "anticheat_status": app.anticheat_status,
                            "anticheat_badge": app.anticheat_badge,
                            "anticheat_summary": app.anticheat_summary,
                            "epic_app_name": matched_epic_id,
                            "supports_cloud_saves": epic_cloud,
                            "log_path": str(game_log if game_log.is_file() else log_file),
                        }
                    )

            # Include installed Epic games whose folders live outside bottles (e.g. external SSD)
            for einfo in epic_entries:
                aid = str(einfo["app_name"])
                if aid in seen_epic_ids:
                    continue
                title = str(einfo["title"])
                exe_rel = str(einfo.get("executable") or "")
                install_dir = Path(str(einfo["install_path"]))
                exe_full = (install_dir / exe_rel) if exe_rel else install_dir
                bdir = manager.bottle_path("EpicGames")
                glog = bdir / "Logs" / f"epic_{aid}.log"
                ac = check_game_anticheat(
                    exe_full if exe_full.exists() else title,
                    title=title,
                    epic_app_name=aid,
                )
                badge = "D3DMetal"
                if (bdir / "opengame.json").is_file():
                    try:
                        epic_cfg = manager.load_config("EpicGames")
                        prof = resolve_game_profile(
                            bdir,
                            exe_full if exe_full.is_file() else title,
                            epic_cfg,
                            epic_app_name=aid,
                        )
                        badge = prof.badge_label() or badge
                    except Exception:
                        pass
                unified.append(
                    {
                        "id": f"EpicGames::epic::{aid}",
                        "name": title,
                        "bottle": "EpicGames",
                        "source": "epic",
                        "exe_path": str(exe_full),
                        "args": [],
                        "working_dir": str(einfo["install_path"]),
                        "icon_png": None,
                        "profile_badge": badge,
                        "anticheat_status": ac.status,
                        "anticheat_badge": ac.badge_label(),
                        "anticheat_summary": ac.summary if ac.status != "clear" else "",
                        "epic_app_name": aid,
                        "supports_cloud_saves": bool(einfo["supports_cloud_saves"]),
                        "log_path": str(glog),
                    }
                )

            unified.sort(key=lambda g: str(g["name"]).lower())
            print(json.dumps(unified, indent=2))
            return 0

        if args.command == "redists":
            print(json.dumps(list_bottle_redists(manager, args.name), indent=2))
            return 0

        if args.command == "install-redist":
            print(json.dumps(install_redist(manager, args.name, args.redist_id), indent=2))
            return 0

        if args.command == "tune":
            from opengame.perf_tuner import (
                auto_tune_bottle_games,
                bottle_has_dlss_game,
                detect_apple_silicon,
            )

            cfg = manager.load_config(args.name)
            bdir = manager.bottle_path(args.name)
            spec = detect_apple_silicon()
            tuned = auto_tune_bottle_games(bdir, spec=spec, force=args.force)
            has_dlss = bottle_has_dlss_game(bdir)
            if has_dlss and not cfg.enable_dlss:
                cfg.enable_dlss = True
                manager.save_config(cfg)
            print(
                json.dumps(
                    {
                        "bottle": args.name,
                        "hardware": spec.to_dict(),
                        "metalfx_dlss_enabled": has_dlss,
                        "tuned_games": tuned,
                    },
                    indent=2,
                )
            )
            return 0

        if args.command == "diagnostics":
            report = run_system_diagnostics(
                runtimes_dir=args.runtimes_dir,
                fix_signatures=args.fix,
            )
            print(json.dumps(report, indent=2))
            return 0

        if args.command == "clear-shader-cache":
            print(json.dumps(clear_d3dmetal_shader_cache(), indent=2))
            return 0

        if args.command == "import-gptk":
            res = import_gptk_dmg(args.dmg, runtimes_dir=args.runtimes_dir)
            print(json.dumps(res, indent=2))
            return 0

    except (BottleError, RuntimeErrorOpenGame) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
