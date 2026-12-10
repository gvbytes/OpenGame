"""Comprehensive unit tests for OpenGame core modules."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path

from opengame.bottle import BottleError, BottleManager
from opengame.cli import main
from opengame.launcher import _resolve_launch_target, create_app_wrapper
from opengame.models import BottleConfig, GraphicsBackend, RuntimeInfo, SyncMode, WindowsVersion
from opengame.runtime import build_wine_env, posix_to_win_path, win_to_posix_path
from opengame.shortcuts import discover_bottle_apps, parse_lnk_file


class OpenGameCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.bottles_root = self.tmp / "Bottles"
        self.rt_root = self.tmp / "Runtimes" / "opengame-wine-11.0"
        (self.rt_root / "bin").mkdir(parents=True)
        (self.rt_root / "lib" / "wine" / "x86_64-unix").mkdir(parents=True)
        (self.rt_root / "renderer" / "dxmt" / "wine").mkdir(parents=True)
        (self.rt_root / "renderer" / "d3dmetal" / "wine").mkdir(parents=True)
        (self.rt_root / "renderer" / "d3dmetal" / "external").mkdir(parents=True)
        (self.rt_root / "renderer" / "dxvk" / "wine").mkdir(parents=True)
        (self.rt_root / "renderer" / "d9vk" / "wine").mkdir(parents=True)

        wine_bin = self.rt_root / "bin" / "wine"
        wine_bin.write_text("#!/bin/sh\nexit 0\n")
        wine_bin.chmod(0o755)
        ws_bin = self.rt_root / "bin" / "wineserver"
        ws_bin.write_text("#!/bin/sh\nexit 0\n")
        ws_bin.chmod(0o755)
        (self.rt_root / "lib" / "wine" / "x86_64-unix" / "ntdll.so").write_bytes(
            b"WINEMSYNC\x00WINEDLLPATH_DXMT\x00"
        )
        (self.rt_root / "renderer" / "d3dmetal" / "external" / "libd3dshared.dylib").write_bytes(
            b"dylib"
        )
        self.manager = BottleManager(root=self.bottles_root, runtimes_dir=self.tmp / "Runtimes")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_posix_and_windows_path_roundtrip(self) -> None:
        bdir = self.bottles_root / "Test"
        (bdir / "drive_c" / "Games").mkdir(parents=True)
        exe = bdir / "drive_c" / "Games" / "play.exe"
        exe.write_bytes(b"MZ")
        self.assertEqual(posix_to_win_path(exe, bdir), r"C:\Games\play.exe")
        self.assertEqual(win_to_posix_path(r"c:\games\PLAY.EXE", bdir), exe)

        msi = self.tmp / "EpicGamesLauncherInstaller.msi"
        msi.write_bytes(b"MSI")
        win_msi = posix_to_win_path(msi, bdir)
        self.assertTrue(win_msi.startswith("Z:\\"))
        self.assertNotIn("/", win_msi)

    def test_msi_launch_target_uses_windows_z_path(self) -> None:
        bdir = self.bottles_root / "EpicGames"
        (bdir / "drive_c").mkdir(parents=True)
        msi = self.tmp / "EpicGamesLauncherInstaller.msi"
        msi.write_bytes(b"MSI")
        cmd_target, args, _ = _resolve_launch_target(bdir, str(msi), extra_args=["/qn"])
        self.assertEqual(cmd_target, "msiexec")
        self.assertEqual(args[0], "/i")
        self.assertTrue(args[1].startswith("Z:\\"))
        self.assertIn("/qn", args)

    def test_ntdll_backend_env_vars_dxmt_d3dmetal_dxvk(self) -> None:
        from opengame.runtime import inspect_runtime_dir

        rt = inspect_runtime_dir(self.rt_root)
        assert rt is not None
        self.assertTrue(rt.supports_msync)
        self.assertTrue(rt.supports_ntdll_backend_vars)

        bdir = self.bottles_root / "Game"
        cfg = BottleConfig(
            name="Game",
            graphics_backend=GraphicsBackend.DXMT,
            sync_mode=SyncMode.MSYNC,
            metal_hud=True,
        )
        env = build_wine_env(bdir, cfg, rt, base_env={"PYTHONPATH": "/leak"})
        self.assertNotIn("PYTHONPATH", env)
        self.assertEqual(env["WINEDLLPATH"], str(rt.root / "lib" / "wine"))
        self.assertEqual(env["WINEDLLPATH_DXMT"], str(rt.dxmt_wine_dir))
        self.assertEqual(env["WINEMSYNC"], "1")
        self.assertEqual(env["MTL_HUD_ENABLED"], "1")
        self.assertEqual(env["DOTNET_EnableWriteXorExecute"], "0")
        self.assertEqual(env["EOS_OVERLAY_ENABLE_D3D12_WIN64"], "0")
        self.assertEqual(env["EOS_OVERLAY_ENABLE_D3D11_WIN64"], "0")
        self.assertEqual(env["EOS_OVERLAY_ENABLE_VULKAN_WIN64"], "0")
        self.assertIn("gameoverlayrenderer64=d", env["WINEDLLOVERRIDES"])

        cfg.graphics_backend = GraphicsBackend.D3DMETAL
        cfg.advertise_avx = False
        env2 = build_wine_env(bdir, cfg, rt, base_env={"ROSETTA_ADVERTISE_AVX": "1"})
        self.assertEqual(env2["WINEDLLPATH"], str(rt.root / "lib" / "wine"))
        self.assertEqual(env2["WINEDLLPATH_D3DMETAL"], str(rt.d3dmetal_wine_dir))
        self.assertEqual(env2["D3DM_SUPPORT_DXR"], "0")
        self.assertIn("CX_APPLEGPTK_LIBD3DSHARED_PATH", env2)
        self.assertNotIn("ROSETTA_ADVERTISE_AVX", env2)

    def test_bottle_lifecycle_fonts_and_wrapper(self) -> None:
        cfg = self.manager.create_bottle("Steam", initialize_wine=True)
        self.assertEqual(cfg.name, "Steam")
        fonts_dir = self.bottles_root / "Steam" / "drive_c" / "windows" / "Fonts"
        self.assertTrue(fonts_dir.is_dir())

        steam_exe = (
            self.bottles_root / "Steam" / "drive_c" / "Program Files (x86)" / "Steam" / "steam.exe"
        )
        steam_exe.parent.mkdir(parents=True, exist_ok=True)
        steam_exe.write_bytes(b"MZ")

        apps = discover_bottle_apps(self.manager, "Steam")
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0].name, "Steam")
        self.assertIn("-no-cef-sandbox", apps[0].args)

        wrapper = create_app_wrapper(
            self.manager,
            "Steam",
            app_name="Steam",
            executable=str(steam_exe),
            output_dir=self.tmp / "Apps",
        )
        self.assertTrue((wrapper / "Contents" / "MacOS" / "launch").is_file())

    def test_parse_minimal_lnk(self) -> None:
        # Minimal valid MS-SHLLINK header with HasRelativePath + IsUnicode
        hdr = bytearray(0x4C)
        struct.pack_into("<II", hdr, 0, 0x4C, 0x00021401)
        struct.pack_into("<I", hdr, 0x14, 0x08 | 0x20 | 0x80)
        rel = r"C:\Games\Demo\game.exe".encode("utf-16-le")
        arg = "-windowed".encode("utf-16-le")
        blob = (
            bytes(hdr)
            + struct.pack("<H", len(rel) // 2)
            + rel
            + struct.pack("<H", len(arg) // 2)
            + arg
        )
        lnk = self.tmp / "Demo.lnk"
        lnk.write_bytes(blob)
        parsed = parse_lnk_file(lnk)
        assert parsed is not None
        self.assertEqual(parsed.target_win_path, r"C:\Games\Demo\game.exe")
        self.assertEqual(parsed.arguments, "-windowed")

    def test_cli_commands(self) -> None:
        base = [
            "--bottles-dir",
            str(self.bottles_root),
            "--runtimes-dir",
            str(self.tmp / "Runtimes"),
        ]
        self.assertEqual(main([*base, "init", "GOG", "--no-wineboot"]), 0)
        self.assertEqual(main([*base, "config", "GOG", "--backend", "d3dmetal", "--metal-hud", "on"]), 0)
        self.assertEqual(main([*base, "repair", "GOG"]), 0)
        self.assertEqual(main([*base, "delete", "GOG"]), 0)
        with self.assertRaises(BottleError):
            self.manager.load_config("GOG")

    def test_epic_auth_code_extraction(self) -> None:
        from opengame.epic import _sanitized_env, extract_auth_code

        self.assertEqual(extract_auth_code("abc123def"), "abc123def")
        self.assertEqual(
            extract_auth_code('{"redirectUrl":"...","authorizationCode":"xyz987"}'),
            "xyz987",
        )
        self.assertEqual(
            extract_auth_code("https://localhost/launcher/authorized?code=460f3394e4b1425e811698b2eec622f9"),
            "460f3394e4b1425e811698b2eec622f9",
        )
        self.assertEqual(
            extract_auth_code('{"redirectUrl": "https://localhost/launcher/authorized?code=code999", "authorizationCode": null}'),
            "code999",
        )

        dirty = {
            "PATH": "/usr/bin",
            "REQUESTS_CA_BUNDLE": "/tmp/does_not_exist/proxy_cert_123.pem",
            "SSL_CERT_FILE": "/tmp/does_not_exist/proxy_cert_123.pem",
            "HTTPS_PROXY": "http://127.0.0.1:57316",
            "HTTP_PROXY": "http://127.0.0.1:57316",
        }
        cleaned = _sanitized_env(dirty)
        self.assertNotIn("REQUESTS_CA_BUNDLE", cleaned)
        self.assertNotIn("SSL_CERT_FILE", cleaned)
        self.assertNotIn("HTTPS_PROXY", cleaned)
        self.assertNotIn("HTTP_PROXY", cleaned)
        self.assertEqual(cleaned["PATH"], "/usr/bin")

    def test_auto_backend_and_archive_rename(self) -> None:
        from opengame.catalog import STORE_CATALOG
        from opengame.runtime import inspect_runtime_dir

        ids = {s.id for s in STORE_CATALOG}
        self.assertTrue({"steam", "epic", "gog", "battlenet", "ea", "ubisoft", "rockstar", "vcrun2022"}.issubset(ids))

        rt = inspect_runtime_dir(self.rt_root)
        assert rt is not None
        bdir = self.bottles_root / "AutoGame"
        cfg = BottleConfig(name="AutoGame", graphics_backend=GraphicsBackend.AUTO, enable_dlss=True)
        env = build_wine_env(bdir, cfg, rt, base_env={})
        self.assertEqual(env["WINEDLLPATH_DXMT"], str(rt.dxmt_wine_dir))
        self.assertEqual(env["WINEDLLPATH_D3DMETAL"], str(rt.d3dmetal_wine_dir))
        self.assertEqual(env["D3DM_ENABLE_METALFX"], "1")
        self.assertEqual(env["DXMT_ENABLE_NVEXT"], "1")

        self.manager.create_bottle("Original", initialize_wine=False)
        renamed = self.manager.rename_bottle("Original", "RenamedBottle")
        self.assertEqual(renamed.name, "RenamedBottle")
        zip_path = self.manager.export_bottle_archive("RenamedBottle", self.tmp / "RenamedBottle.ogbottle.zip")
        self.assertTrue(zip_path.is_file())
        restored = self.manager.restore_bottle_archive(zip_path, target_name="RestoredBottle")
        self.assertEqual(restored.name, "RestoredBottle")
        self.assertTrue((self.bottles_root / "RestoredBottle" / "opengame.json").is_file())

    def test_epic_launcher_ini_and_compat_args(self) -> None:
        from opengame.launcher import _ensure_launcher_ini_tweaks
        from opengame.shortcuts import _default_compat_args

        args = _default_compat_args(Path("EpicGamesLauncher.exe"))
        self.assertIn("-SkipBuildPatchPrereq", args)
        self.assertIn("-DisableOverlayWindowPrimer", args)
        self.assertIn("-nocefaccelpaint", args)
        self.assertIn("-ini:Engine:[ConsoleVariables]:r.CEFGPUAcceleration=0", args)
        self.assertNotIn("--disable-gpu", args)

        bdir = self.bottles_root / "EpicTest"
        (bdir / "drive_c" / "users" / "tester").mkdir(parents=True)
        _ensure_launcher_ini_tweaks(bdir, r"C:\Program Files\Epic Games\EpicGamesLauncher.exe")
        ini = (
            bdir
            / "drive_c"
            / "users"
            / "tester"
            / "AppData"
            / "Local"
            / "EpicGamesLauncher"
            / "Saved"
            / "Config"
            / "WindowsEditor"
            / "Engine.ini"
        )
        self.assertTrue(ini.is_file())
        self.assertIn("r.CEFGPUAcceleration=0", ini.read_text(encoding="utf-8"))

    def test_virtual_desktop_wrapping_and_cli_config(self) -> None:
        from opengame.cli import main as cli_main
        from opengame.launcher import _wrap_virtual_desktop

        cmd, args = _wrap_virtual_desktop("Epic Games", True, "C:\\EpicGamesLauncher.exe", ["-SkipBuildPatchPrereq"])
        self.assertEqual(cmd, "explorer")
        self.assertEqual(
            args,
            ["/desktop=Epic_Games,1400x860", "C:\\EpicGamesLauncher.exe", "-SkipBuildPatchPrereq"],
        )
        cmd2, args2 = _wrap_virtual_desktop("Epic Games", False, "C:\\EpicGamesLauncher.exe", ["-SkipBuildPatchPrereq"])
        self.assertEqual(cmd2, "C:\\EpicGamesLauncher.exe")
        self.assertEqual(args2, ["-SkipBuildPatchPrereq"])

        self.manager.create_bottle("VDTest", initialize_wine=False)
        rc = cli_main(
            [
                "--bottles-dir",
                str(self.bottles_root),
                "--runtimes-dir",
                str(self.tmp / "Runtimes"),
                "config",
                "VDTest",
                "--virtual-desktop",
                "on",
            ]
        )
        self.assertEqual(rc, 0)
        self.assertTrue(self.manager.load_config("VDTest").virtual_desktop)
        rc = cli_main(
            [
                "--bottles-dir",
                str(self.bottles_root),
                "--runtimes-dir",
                str(self.tmp / "Runtimes"),
                "config",
                "VDTest",
                "--virtual-desktop",
                "off",
            ]
        )
        self.assertEqual(rc, 0)
        self.assertFalse(self.manager.load_config("VDTest").virtual_desktop)

    def test_steam_cef_compat_flags_and_webhelper_reg(self) -> None:
        from unittest.mock import patch
        from opengame.catalog import get_store_entry
        from opengame.shortcuts import _default_compat_args

        steam_entry = get_store_entry("steam")
        assert steam_entry is not None
        self.assertEqual(
            steam_entry.launch_args,
            ("-noverifyfiles", "-no-cef-sandbox", "-cef-disable-gpu", "-cef-disable-gpu-compositing"),
        )
        self.assertEqual(steam_entry.graphics_backend, GraphicsBackend.D3DMETAL)
        self.assertFalse(steam_entry.virtual_desktop)

        epic_entry = get_store_entry("epic")
        assert epic_entry is not None
        self.assertEqual(epic_entry.runtime_name, "opengame-wine-11.0")

        for path_str in ("steam.exe", r"C:\Program Files (x86)\Steam\steam.exe"):
            args = _default_compat_args(Path(path_str))
            self.assertEqual(
                args,
                ["-noverifyfiles", "-no-cef-sandbox", "-cef-disable-gpu", "-cef-disable-gpu-compositing"],
            )

        bdir = self.bottles_root / "SteamCompat"
        cef_dir = bdir / "drive_c" / "Program Files (x86)" / "Steam" / "bin" / "cef" / "cef.win64"
        cef_dir.mkdir(parents=True)
        (bdir / "drive_c" / "Program Files (x86)" / "Steam" / "steam.exe").write_bytes(b"MZ")

        # Verify generic PE32+ CEF in-process GPU shim installation & idempotency
        from opengame.cef_shim import SHIM_SIZE, get_cef_shim_bytes, install_cef_shim_in_bottle

        shim = get_cef_shim_bytes()
        self.assertEqual(len(shim), SHIM_SIZE)
        fake_pe64 = bytearray(100_000)
        fake_pe64[0:2] = b"MZ"
        fake_pe64[0x3C:0x40] = (0x80).to_bytes(4, "little")
        fake_pe64[0x80:0x86] = b"PE\x00\x00\x64\x86"
        swh = cef_dir / "steamwebhelper.exe"
        swh.write_bytes(fake_pe64)
        self.assertEqual(install_cef_shim_in_bottle(bdir), 1)
        self.assertEqual(swh.stat().st_size, SHIM_SIZE)
        self.assertEqual((cef_dir / "steamwebhelper_real.exe").stat().st_size, 100_000)
        # Idempotent on repeat run
        self.assertEqual(install_cef_shim_in_bottle(bdir), 0)

        _, resolved_args, _ = _resolve_launch_target(
            bdir,
            r"C:\Program Files (x86)\Steam\steam.exe",
            extra_args=["-no-cef-sandbox", "steam://open/main"],
        )
        self.assertEqual(
            resolved_args,
            ["-noverifyfiles", "-cef-disable-gpu", "-cef-disable-gpu-compositing", "-no-cef-sandbox", "steam://open/main"],
        )

        cfg = self.manager.create_bottle("SteamCompat", initialize_wine=False)
        captured_regs: list[str] = []

        def fake_run(cmd, **kwargs):
            reg_path = bdir / ".opengame_setup.reg"
            if reg_path.is_file():
                captured_regs.append(reg_path.read_text(encoding="utf-8"))
            return type("Res", (), {"returncode": 0})()

        with patch("opengame.bottle.subprocess.run", side_effect=fake_run):
            self.manager.apply_bottle_registry(cfg)
            self.assertTrue(captured_regs)
            self.assertIn(r"[-HKEY_CURRENT_USER\Software\Wine\AppDefaults\steamwebhelper.exe]", captured_regs[-1])

            captured_regs.clear()
            # No legacy Win7 override present -> no-op
            self.assertFalse(self.manager.ensure_steam_webhelper_compat(cfg))
            self.assertEqual(captured_regs, [])

            # Legacy Win7 override present -> automatically removed
            (bdir / "user.reg").write_text(
                '[Software\\\\Wine\\\\AppDefaults\\\\steamwebhelper.exe] 123\n"Version"="win7"\n',
                encoding="utf-8",
            )
            captured_regs.clear()
            self.assertTrue(self.manager.ensure_steam_webhelper_compat(cfg))
            self.assertEqual(len(captured_regs), 1)
            self.assertIn(r"[-HKEY_CURRENT_USER\Software\Wine\AppDefaults\steamwebhelper.exe]", captured_regs[-1])

    def test_steam_helper_filtering_and_registry_tweaks(self) -> None:
        from opengame.bottle import _windows_version_reg_lines

        win10_lines = "\n".join(_windows_version_reg_lines(WindowsVersion.WIN10))
        self.assertIn('"CSDVersion"=""', win10_lines)
        self.assertIn('"CSDVersion"=dword:00000000', win10_lines)
        self.assertIn('"UBR"=dword:000016a4', win10_lines)

        cfg = self.manager.create_bottle("SteamCleanUI", initialize_wine=False)
        bdir = self.bottles_root / "SteamCleanUI"
        steam_dir = bdir / "drive_c" / "Program Files (x86)" / "Steam"
        (steam_dir / "bin").mkdir(parents=True)
        for rel in (
            "steam.exe",
            "WriteMiniDump.exe",
            "gameoverlayui64.exe",
            "steamsysinfo.exe",
            "bin/gldriverquery.exe",
            "bin/fossilize-replay64.exe",
            "bin/drivers.exe",
        ):
            (steam_dir / rel).write_bytes(b"MZ")

        apps = discover_bottle_apps(self.manager, "SteamCleanUI")
        self.assertEqual([a.name for a in apps], ["Steam"])
        self.assertFalse(self.manager.is_bottle_running("SteamCleanUI"))

    def test_all_platforms_cef_shims_and_clean_discovery(self) -> None:
        from opengame.catalog import STORE_CATALOG
        from opengame.cef_shim import SHIM_SIZE, get_cef_shim_bytes, install_cef_shim_in_bottle

        # Verify both x64 (PE32+) and x86 (PE32) CEF shims decompress cleanly
        shim64 = get_cef_shim_bytes("x64")
        shim32 = get_cef_shim_bytes("x86")
        self.assertEqual(len(shim64), SHIM_SIZE)
        self.assertEqual(len(shim32), SHIM_SIZE)
        self.assertNotEqual(shim64, shim32)

        # Verify all 7 stores are present with expected backends
        store_ids = {s.id: s for s in STORE_CATALOG}
        for sid in ("steam", "epic", "gog", "battlenet", "ea", "ubisoft"):
            self.assertEqual(store_ids[sid].graphics_backend, GraphicsBackend.D3DMETAL)
        self.assertEqual(store_ids["rockstar"].graphics_backend, GraphicsBackend.WINED3D)

        # Verify split-DXVK isolation for EpicGamesLauncher.exe under D3DMetal
        epic_cfg = self.manager.create_bottle(
            "EpicSplitTest", graphics_backend=GraphicsBackend.D3DMETAL, initialize_wine=False
        )
        epic_bdir = self.bottles_root / "EpicSplitTest"
        portal_win64 = epic_bdir / "drive_c/Program Files/Epic Games/Launcher/Portal/Binaries/Win64"
        portal_win64.mkdir(parents=True, exist_ok=True)
        (portal_win64 / "EpicGamesLauncher.exe").write_bytes(b"MZ" + b"\x00" * 64)
        fake_rt_root = self.tmp / "fake-rt-epic"
        dxvk_x64 = fake_rt_root / "renderer/dxvk/wine/x86_64-windows"
        dxvk_x64.mkdir(parents=True, exist_ok=True)
        for dll in ("d3d11.dll", "dxgi.dll", "d3d10core.dll"):
            (dxvk_x64 / dll).write_bytes(b"MZ" + b"\x00" * 62 + b"Wine builtin DLL" + b"\x00" * 64)
        from types import SimpleNamespace

        fake_rt = SimpleNamespace(
            root=fake_rt_root,
            dxvk_wine_dir=fake_rt_root / "renderer/dxvk/wine",
            wine_bin=Path("/usr/bin/true"),
        )
        (epic_bdir / "user.reg").write_text(
            r"[Software\\Wine\\AppDefaults\\EpicGamesLauncher.exe\\DllOverrides]" + "\n",
            encoding="utf-8",
        )
        self.assertTrue(self.manager.ensure_epic_launcher_compat(epic_cfg, runtime=fake_rt, env={}))
        for dll in ("d3d11.dll", "dxgi.dll", "d3d10core.dll"):
            raw = (portal_win64 / dll).read_bytes()
            self.assertNotIn(b"Wine builtin DLL", raw)
        # Switching to DXMT cleans up the isolated launcher DLLs
        epic_cfg.graphics_backend = GraphicsBackend.DXMT
        (epic_bdir / "user.reg").write_text("", encoding="utf-8")
        self.assertTrue(self.manager.ensure_epic_launcher_compat(epic_cfg, runtime=fake_rt, env={}))
        for dll in ("d3d11.dll", "dxgi.dll", "d3d10core.dll"):
            self.assertFalse((portal_win64 / dll).exists())

        # Simulate multi-store bottle with 64-bit Rockstar/Epic helpers & 32-bit Ubisoft/Battle.net helpers
        self.manager.create_bottle("MultiStore", initialize_wine=False)
        bdir = self.bottles_root / "MultiStore"
        dc = bdir / "drive_c"

        pe64_stub = bytearray(90_000)
        pe64_stub[0:2] = b"MZ"
        pe64_stub[0x3C:0x40] = (0x80).to_bytes(4, "little")
        pe64_stub[0x80:0x86] = b"PE\x00\x00\x64\x86"

        pe32_stub = bytearray(85_000)
        pe32_stub[0:2] = b"MZ"
        pe32_stub[0x3C:0x40] = (0x80).to_bytes(4, "little")
        pe32_stub[0x80:0x86] = b"PE\x00\x00\x4c\x01"

        targets = [
            (dc / "Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UplayWebCore.exe", pe32_stub, shim32),
            (dc / "Program Files (x86)/Battle.net/Battle.net.15000/Battle.net Helper.exe", pe32_stub, shim32),
            (dc / "Program Files (x86)/GOG Galaxy/webcache/GalaxyClient Helper.exe", pe32_stub, shim32),
        ]
        for path, stub, _ in targets:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(stub)

        # Simulate previously shimmed EpicWebHelper.exe & SocialClubHelper.exe so install_cef_shim_in_bottle auto-restores them
        epic_wh = dc / "Program Files/Epic Games/Launcher/Engine/Binaries/Win64/EpicWebHelper.exe"
        epic_wh_real = epic_wh.with_name("EpicWebHelper_real.exe")
        epic_wh.parent.mkdir(parents=True, exist_ok=True)
        epic_wh.write_bytes(shim64)
        epic_wh_real.write_bytes(pe64_stub)

        sc_helper = dc / "Program Files/Rockstar Games/Social Club/SocialClubHelper.exe"
        sc_helper_real = sc_helper.with_name("SocialClubHelper_real.exe")
        sc_helper.parent.mkdir(parents=True, exist_ok=True)
        sc_helper.write_bytes(shim64)
        sc_helper_real.write_bytes(pe64_stub)

        # Also populate Epic & Rockstar launcher + junk binaries to verify clean app discovery
        for rel in (
            "Program Files/Epic Games/Launcher/Portal/Binaries/Win64/EpicGamesLauncher.exe",
            "Program Files/Epic Games/Launcher/Portal/Binaries/Win32/EpicGamesLauncher.exe",
            "Program Files/Epic Games/Launcher/Engine/Binaries/Win64/EpicGamesLauncher.exe",
            "Program Files/Epic Games/Launcher/Engine/Binaries/Win64/UnrealEngineLauncher.exe",
            "Program Files/Epic Games/Launcher/Engine/Binaries/Win64/UnrealVersionSelector.exe",
            "Program Files/Epic Games/AmongUs/Among Us.exe",
            "Program Files/Rockstar Games/Launcher/Launcher.exe",
            "Program Files/Rockstar Games/Launcher/LauncherPatcher.exe",
            "Program Files/Rockstar Games/Launcher/RockstarService.exe",
            "Program Files/Rockstar Games/Launcher/RockstarSteamHelper.exe",
        ):
            p = dc / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"MZ")

        self.assertEqual(install_cef_shim_in_bottle(bdir), 3)
        self.assertEqual(epic_wh.read_bytes(), bytes(pe64_stub))
        self.assertEqual(sc_helper.read_bytes(), bytes(pe64_stub))
        for path, _, expected_shim in targets:
            self.assertEqual(path.read_bytes(), expected_shim)
            self.assertTrue(path.with_name(f"{path.stem}_real{path.suffix}").is_file())
        self.assertEqual(install_cef_shim_in_bottle(bdir), 0)

        apps = discover_bottle_apps(self.manager, "MultiStore")
        self.assertEqual(
            [a.name for a in apps],
            ["Epic Games Store", "Rockstar Games Launcher", "Among Us"],
        )

    def test_three_layer_game_compatibility_engine(self) -> None:
        import json
        import struct
        from opengame.cli import main as cli_main
        from opengame.game_profiles import (
            apply_resolved_profile,
            fingerprint_executable,
            resolve_game_profile,
        )

        def build_mock_pe(*, is_64: bool, dll_names: list[str]) -> bytes:
            buf = bytearray(0x1000)
            buf[0:2] = b"MZ"
            pe_off = 0x80
            struct.pack_into("<I", buf, 0x3C, pe_off)
            machine = 0x8664 if is_64 else 0x014C
            opt_size = 0xF0 if is_64 else 0xE0
            buf[pe_off : pe_off + 4] = b"PE\x00\x00"
            struct.pack_into("<HHIIIHH", buf, pe_off + 4, machine, 1, 0, 0, 0, opt_size, 0x02)
            opt_off = pe_off + 24
            magic = 0x20B if is_64 else 0x10B
            struct.pack_into("<H", buf, opt_off, magic)
            num_rva_off = opt_off + (108 if is_64 else 92)
            dd_off = opt_off + (112 if is_64 else 96)
            struct.pack_into("<I", buf, num_rva_off, 16)
            # Single section at RVA 0x1000 mapped to file offset 0x400, size 0x800
            imp_rva = 0x1000
            imp_size = (len(dll_names) + 1) * 20
            struct.pack_into("<II", buf, dd_off + 8, imp_rva, imp_size)
            sec_off = opt_off + opt_size
            buf[sec_off : sec_off + 6] = b".rdata"
            struct.pack_into("<IIII", buf, sec_off + 8, 0x800, 0x1000, 0x800, 0x400)

            str_cursor = 0x400 + imp_size + 16
            for idx, dll in enumerate(dll_names):
                desc_off = 0x400 + idx * 20
                name_rva = 0x1000 + (str_cursor - 0x400)
                struct.pack_into("<IIIII", buf, desc_off, 0, 0, 0, name_rva, 0x1700)
                enc = dll.encode("ascii") + b"\x00"
                buf[str_cursor : str_cursor + len(enc)] = enc
                str_cursor += len(enc)
            return bytes(buf)

        cfg = self.manager.create_bottle(
            "GameEngineTest",
            graphics_backend=GraphicsBackend.D3DMETAL,
            initialize_wine=False,
        )
        bdir = self.bottles_root / "GameEngineTest"
        games_dir = bdir / "drive_c" / "Games"

        # Layer 1a: Unknown 64-bit DX12 game -> D3DMetal + dinput8 mod override
        dx12_dir = games_dir / "MysteryDX12"
        dx12_dir.mkdir(parents=True)
        dx12_exe = dx12_dir / "MysteryDX12.exe"
        dx12_exe.write_bytes(build_mock_pe(is_64=True, dll_names=["KERNEL32.dll", "d3d12.dll", "dxgi.dll"]))
        (dx12_dir / "dinput8.dll").write_bytes(b"MZ")
        fp12 = fingerprint_executable(dx12_exe)
        self.assertEqual(fp12.recommended_backend, GraphicsBackend.D3DMETAL)
        self.assertEqual(fp12.mod_dll_overrides.get("dinput8"), "n,b")

        # Layer 1b: Unknown 64-bit Unity game + BepInEx -> DXMT + winhttp=n,b (even inside D3DMetal bottle!)
        unity_dir = games_dir / "IndieUnity"
        (unity_dir / "BepInEx").mkdir(parents=True)
        unity_exe = unity_dir / "IndieUnity.exe"
        unity_exe.write_bytes(build_mock_pe(is_64=True, dll_names=["UnityPlayer.dll"]))
        (unity_dir / "UnityPlayer.dll").write_bytes(build_mock_pe(is_64=True, dll_names=["d3d11.dll", "dxgi.dll"]))
        (unity_dir / "winhttp.dll").write_bytes(b"MZ")
        prof_unity = resolve_game_profile(bdir, unity_exe, cfg)
        self.assertEqual(prof_unity.effective_backend, GraphicsBackend.DXMT)
        self.assertEqual(prof_unity.engine, "Unity")
        self.assertEqual(prof_unity.dll_overrides.get("winhttp"), "n,b")

        # Layer 1c: Unknown 32-bit DX9 classic -> DXVK
        dx9_dir = games_dir / "Classic2008"
        dx9_dir.mkdir(parents=True)
        dx9_exe = dx9_dir / "Classic2008.exe"
        dx9_exe.write_bytes(build_mock_pe(is_64=False, dll_names=["d3d9.dll", "KERNEL32.dll"]))
        prof_dx9 = resolve_game_profile(bdir, dx9_exe, cfg)
        self.assertEqual(prof_dx9.arch, "x86")
        self.assertEqual(prof_dx9.effective_backend, GraphicsBackend.DXVK)

        # Layer 2: Built-in AVX quirk profile + Community JSON drop-in profile + Store launcher guard
        prof_prey = resolve_game_profile(bdir, games_dir / "Prey" / "prey.exe", cfg)
        self.assertEqual(prof_prey.source, "profile")
        self.assertEqual(prof_prey.effective_backend, GraphicsBackend.DXMT)
        self.assertEqual(prof_prey.advertise_avx, False)

        prof_steam = resolve_game_profile(
            bdir, bdir / "drive_c" / "Program Files (x86)" / "Steam" / "steam.exe", cfg
        )
        self.assertTrue(prof_steam.is_store_or_system)
        self.assertEqual(prof_steam.source, "bottle")
        self.assertEqual(prof_steam.effective_backend, GraphicsBackend.D3DMETAL)

        community_dir = self.tmp / "community_profiles"
        community_dir.mkdir(parents=True)
        (community_dir / "custom_title.json").write_text(
            json.dumps(
                {
                    "title": "Community Tested Game",
                    "exes": ["commgame.exe"],
                    "graphics_backend": "d3dmetal",
                    "extra_args": ["-dx12", "-skipintro"],
                    "advertise_avx": False,
                    "env": {"CUSTOM_FIX": "1"},
                }
            ),
            encoding="utf-8",
        )
        prof_comm = resolve_game_profile(
            bdir,
            games_dir / "CommGame" / "commgame.exe",
            cfg,
            profiles_dir=community_dir,
        )
        self.assertEqual(prof_comm.matched_title, "Community Tested Game")
        self.assertEqual(prof_comm.effective_backend, GraphicsBackend.D3DMETAL)
        self.assertEqual(prof_comm.extra_args, ["-dx12", "-skipintro"])
        self.assertEqual(prof_comm.env.get("CUSTOM_FIX"), "1")

        # Layer 3: CLI set-game-profile & --reset without mutating bottle opengame.json
        rc = cli_main(
            [
                "--bottles-dir",
                str(self.bottles_root),
                "--runtimes-dir",
                str(self.tmp / "Runtimes"),
                "set-game-profile",
                "GameEngineTest",
                str(unity_exe),
                "--backend",
                "wined3d",
                "--arg=-windowed",
                "--avx",
                "off",
                "--metal-hud",
                "on",
                "--dll",
                "dxgi=n,b",
                "--env",
                "FPS_CAP=60",
            ]
        )
        self.assertEqual(rc, 0)
        prof_custom = resolve_game_profile(bdir, unity_exe, cfg)
        self.assertEqual(prof_custom.source, "custom")
        self.assertEqual(prof_custom.effective_backend, GraphicsBackend.WINED3D)
        self.assertEqual(prof_custom.badge_label(), "WineD3D • Custom")
        derived = apply_resolved_profile(cfg, prof_custom)
        self.assertEqual(derived.graphics_backend, GraphicsBackend.WINED3D)
        self.assertFalse(derived.advertise_avx)
        self.assertTrue(derived.metal_hud)
        self.assertEqual(derived.dll_overrides.get("dxgi"), "n,b")
        self.assertEqual(derived.env.get("FPS_CAP"), "60")
        # Bottle config on disk must remain untouched (D3DMETAL)
        self.assertEqual(self.manager.load_config("GameEngineTest").graphics_backend, GraphicsBackend.D3DMETAL)

        rc_reset = cli_main(
            [
                "--bottles-dir",
                str(self.bottles_root),
                "--runtimes-dir",
                str(self.tmp / "Runtimes"),
                "set-game-profile",
                "GameEngineTest",
                str(unity_exe),
                "--reset",
            ]
        )
        self.assertEqual(rc_reset, 0)
        self.assertEqual(resolve_game_profile(bdir, unity_exe, cfg).effective_backend, GraphicsBackend.DXMT)

    def test_rockstar_compat_wined3d_and_fonts(self) -> None:
        from unittest import mock

        cfg = self.manager.create_bottle(
            "Rockstar",
            graphics_backend=GraphicsBackend.WINED3D,
            initialize_wine=False,
        )
        bdir = self.bottles_root / "Rockstar"
        sys32 = bdir / "drive_c" / "windows" / "system32"
        sys32.mkdir(parents=True, exist_ok=True)
        (bdir / "drive_c" / "Program Files" / "Rockstar Games" / "Launcher").mkdir(parents=True, exist_ok=True)
        (bdir / "drive_c" / "Program Files" / "Rockstar Games" / "Launcher" / "Launcher.exe").write_bytes(b"MZ")

        wine_x64 = self.rt_root / "lib" / "wine" / "x86_64-windows"
        wine_x64.mkdir(parents=True, exist_ok=True)
        for dll in ("dxgi.dll", "d3d11.dll", "d3d10core.dll"):
            (wine_x64 / dll).write_bytes(b"MZ" + b"\x00" * 62 + b"Wine builtin DLL" + b"\x00" * 16)
            # Simulate stale native DXVK DLL in system32 that must be restored to Wine builtin
            (sys32 / dll).write_bytes(b"MZ" + b"\x00" * 94)

        (bdir / "system.reg").write_text("[Software\\\\Microsoft\\\\Windows NT\\\\CurrentVersion\\\\Fonts]\n", encoding="utf-8")
        (bdir / "user.reg").write_text(
            "[Software\\\\Wine\\\\AppDefaults\\\\Launcher.exe\\\\DllOverrides]\n",
            encoding="utf-8",
        )

        applied_regs: list[str] = []

        def fake_apply(_bdir, _rt, _env, lines):
            applied_regs.append("\n".join(lines))

        with mock.patch.object(self.manager, "_apply_reg_lines", side_effect=fake_apply):
            self.assertTrue(self.manager.ensure_rockstar_compat(cfg))
            self.assertEqual(len(applied_regs), 1)
            reg_blob = applied_regs[0]
            self.assertIn('"Tahoma (TrueType)"="Tahoma.ttf"', reg_blob)
            self.assertIn(r"[-HKEY_CURRENT_USER\Software\Wine\AppDefaults\Launcher.exe\DllOverrides]", reg_blob)

        for dll in ("dxgi.dll", "d3d11.dll", "d3d10core.dll"):
            self.assertIn(b"Wine builtin DLL", (sys32 / dll).read_bytes())
        self.assertTrue((bdir / "drive_c" / "users" / "Public" / "Downloads").is_dir())

        # Second call with External Fonts & Tahoma.ttf flushed and no legacy AppDefaults must be a no-op
        (bdir / "system.reg").write_text('"Tahoma (TrueType)"="Tahoma.ttf"\n', encoding="utf-8")
        (bdir / "user.reg").write_text(
            "[Software\\\\Wine\\\\Fonts\\\\External Fonts]\n",
            encoding="utf-8",
        )
        with mock.patch.object(self.manager, "_apply_reg_lines", side_effect=fake_apply):
            self.assertFalse(self.manager.ensure_rockstar_compat(cfg))
            self.assertEqual(len(applied_regs), 1)

    def test_dynamic_apple_silicon_perf_tuner(self) -> None:
        from opengame.perf_tuner import (
            AppleSiliconSpec,
            auto_tune_bottle_games,
            bottle_has_dlss_game,
            classify_apple_silicon_tier,
        )

        self.assertEqual(classify_apple_silicon_tier("Apple M5", 10, 24), "entry")
        self.assertEqual(classify_apple_silicon_tier("Apple M4 Pro", 20, 24), "pro")
        self.assertEqual(classify_apple_silicon_tier("Apple M4 Max", 40, 64), "max")

        self.manager.create_bottle("TuneTest", graphics_backend=GraphicsBackend.D3DMETAL, initialize_wine=False)
        bdir = self.bottles_root / "TuneTest"
        cfg_dir = bdir / "drive_c/users/gv/AppData/Local/HogwartsLegacy/Saved/Config/WindowsNoEditor"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        gus = cfg_dir / "GameUserSettings.ini"
        gus.write_text(
            "[/Script/Phoenix.PhoenixGameSettings]\r\n"
            "bEnableRaytracingShadows=True\r\n"
            "UpscaleMode=AMD_FSR2_Quality\r\n"
            "AntiAliasingMode=TAA_High\r\n"
            "GPUConfigPreset=3\r\n"
            "bUseHDRDisplayOutput=True\r\n"
            "\r\n"
            "[ScalabilityGroups]\r\n"
            "sg.ShadowQuality=3\r\n"
            "sg.VolumetricsQuality=3\r\n"
            "sg.TextureQuality=3\r\n"
            "sg.PopulationQuality=3\r\n",
            encoding="utf-8",
        )
        hl_exe = bdir / "drive_c/Program Files/Epic Games/HogwartsLegacy/HogwartsLegacy.exe"
        hl_exe.parent.mkdir(parents=True, exist_ok=True)
        hl_exe.write_bytes(b"MZ" + b"\x00" * 64)
        self.assertTrue(bottle_has_dlss_game(bdir))

        m5_entry = AppleSiliconSpec(chip="Apple M5", gpu_cores=10, ram_gb=24, tier="entry")
        tuned = auto_tune_bottle_games(bdir, spec=m5_entry)
        self.assertEqual(len(tuned), 1)
        self.assertEqual(tuned[0]["game"], "HogwartsLegacy")
        self.assertEqual(tuned[0]["texture_pool_mb"], 4096)
        self.assertTrue(gus.with_name("GameUserSettings.ini.opengame.bak").is_file())

        tuned_text = gus.read_text(encoding="utf-8")
        self.assertIn("sg.VolumetricsQuality=0", tuned_text)
        self.assertIn("sg.ShadowQuality=1", tuned_text)
        self.assertIn("sg.TextureQuality=2", tuned_text)
        self.assertIn("UpscaleMode=AMD_FSR2_Balanced", tuned_text)
        self.assertIn("bEnableRaytracingShadows=False", tuned_text)

        eng_text = (cfg_dir / "Engine.ini").read_text(encoding="utf-8")
        self.assertIn("r.Streaming.PoolSize=4096", eng_text)
        self.assertIn("D3D12.PSO.DiskCache=1", eng_text)

        # Idempotent: second run must NOT overwrite manual edits unless force=True
        gus.write_text(tuned_text.replace("sg.ShadowQuality=1", "sg.ShadowQuality=2"), encoding="utf-8")
        self.assertEqual(auto_tune_bottle_games(bdir, spec=m5_entry), [])
        self.assertIn("sg.ShadowQuality=2", gus.read_text(encoding="utf-8"))
        self.assertEqual(len(auto_tune_bottle_games(bdir, spec=m5_entry, force=True)), 1)
        self.assertIn("sg.ShadowQuality=1", gus.read_text(encoding="utf-8"))

        # UE5 Cinematic (=4) preset must also trigger auto-clamp
        from opengame.perf_tuner import _needs_auto_scalability_clamp

        self.assertTrue(_needs_auto_scalability_clamp("[ScalabilityGroups]\nsg.ShadowQuality=4\n", m5_entry))

    def test_embedded_cef_shim_does_not_crash_and_shims_helper(self) -> None:
        from opengame.cef_shim import SHIM_SIZE
        from opengame.game_profiles import ensure_embedded_cef_shims

        game_dir = self.tmp / "Genshin"
        sub = game_dir / "Plugins" / "Web"
        sub.mkdir(parents=True)
        game_exe = game_dir / "GenshinImpact.exe"
        game_exe.write_bytes(b"MZ" + b"\x00" * 64)

        pe64_stub = bytearray(90_000)
        pe64_stub[0:2] = b"MZ"
        pe64_stub[0x3C:0x40] = (0x80).to_bytes(4, "little")
        pe64_stub[0x80:0x86] = b"PE\x00\x00\x64\x86"
        helper = sub / "ZFGameBrowser.exe"
        helper.write_bytes(pe64_stub)

        shimmed = ensure_embedded_cef_shims(game_exe)
        self.assertEqual(shimmed, [str(helper)])
        self.assertEqual(helper.stat().st_size, SHIM_SIZE)
        self.assertTrue((sub / "ZFGameBrowser_real.exe").is_file())
        # Idempotent on repeat run
        self.assertEqual(ensure_embedded_cef_shims(game_exe), [])

    def test_restore_bottle_archive_blocks_zip_slip_and_symlink_escape(self) -> None:
        import zipfile

        evil_zip = self.tmp / "evil.ogbottle.zip"
        outside_target = self.tmp / "escaped_marker.txt"
        sibling_dir = self.bottles_root / "SafeBottleEvil"

        with zipfile.ZipFile(evil_zip, "w") as zf:
            zf.writestr("opengame.json", json.dumps(BottleConfig(name="SafeBottle").to_dict()))
            zf.writestr("drive_c/ok.txt", "safe")
            # Direct path traversal & sibling-prefix traversal
            zf.writestr("../SafeBottleEvil/pwn.txt", "sibling_escape")
            zf.writestr("../../escaped_marker.txt", "dotdot_escape")
            # Symlink pointing outside bottle + file written through symlink
            sym = zipfile.ZipInfo("escape_dir")
            sym.create_system = 3
            sym.external_attr = (0o120777 << 16)
            zf.writestr(sym, str(self.tmp))
            zf.writestr("escape_dir/escaped_marker.txt", "symlink_escape")
            # Legitimate Wine dosdevices symlink must still be preserved
            dos_c = zipfile.ZipInfo("dosdevices/c:")
            dos_c.create_system = 3
            dos_c.external_attr = (0o120777 << 16)
            zf.writestr(dos_c, "../drive_c")

        cfg = self.manager.restore_bottle_archive(evil_zip, target_name="SafeBottle")
        self.assertEqual(cfg.name, "SafeBottle")
        bdir = self.bottles_root / "SafeBottle"
        self.assertEqual((bdir / "drive_c" / "ok.txt").read_text(encoding="utf-8"), "safe")
        self.assertTrue((bdir / "dosdevices" / "c:").is_symlink())
        self.assertFalse(outside_target.exists())
        self.assertFalse(sibling_dir.exists())
        self.assertFalse((bdir / "escape_dir").is_symlink())

    def test_shell_quoting_case_rename_runtime_kill_order_and_vcrun_single_install(self) -> None:
        import subprocess
        from unittest import mock
        from opengame import __version__
        from opengame.catalog import install_store_into_bottle
        from opengame.launcher import open_bottle_shell

        self.assertEqual(__version__, "1.0.1")

        # Bottle name with apostrophe must produce valid zsh syntax in open_bottle_shell
        self.manager.create_bottle("Baldur's Gate 3", initialize_wine=False)
        with mock.patch("opengame.launcher.subprocess.Popen"):
            script = open_bottle_shell(self.manager, "Baldur's Gate 3")
        res = subprocess.run(["/bin/zsh", "-n", str(script)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, msg=res.stderr)

        # Case-only rename on APFS must succeed
        self.manager.create_bottle("steamcase", initialize_wine=False)
        renamed = self.manager.rename_bottle("steamcase", "SteamCase")
        self.assertEqual(renamed.name, "SteamCase")
        self.assertEqual(self.manager.load_config("SteamCase").name, "SteamCase")

        # update_bottle runtime switch must call kill_bottle while old runtime_name is still on disk
        self.manager.create_bottle("RtSwitch", runtime_name="old-rt", initialize_wine=False)
        seen_rt_during_kill: list[str | None] = []

        def spy_kill(name: str) -> None:
            seen_rt_during_kill.append(self.manager.load_config(name).runtime_name)

        with mock.patch.object(self.manager, "kill_bottle", side_effect=spy_kill):
            updated = self.manager.update_bottle("RtSwitch", runtime_name="opengame-wine-11.0")
        self.assertEqual(seen_rt_during_kill, ["old-rt"])
        self.assertEqual(updated.runtime_name, "opengame-wine-11.0")

        # Installing vcrun2022 from catalog must run install_vcrun2022 exactly once (not twice)
        self.manager.create_bottle("VcOnce", initialize_wine=False)
        with (
            mock.patch("opengame.catalog.install_vcrun2022") as mock_vc,
            mock.patch.object(self.manager, "apply_bottle_registry"),
        ):
            out = install_store_into_bottle(self.manager, "vcrun2022", bottle_name="VcOnce")
        self.assertEqual(out["status"], "vcrun_installed")
        self.assertEqual(mock_vc.call_count, 1)

        # CLI tune on nonexistent bottle must fail with exit code 1
        rc = main(
            [
                "--bottles-dir",
                str(self.bottles_root),
                "--runtimes-dir",
                str(self.tmp / "Runtimes"),
                "tune",
                "DoesNotExistBottle",
            ]
        )
        self.assertEqual(rc, 1)

    def test_malformed_lnk_args_epic_lnk_and_icon_negative_cache(self) -> None:
        from opengame.shortcuts import ensure_exe_icon_png

        self.manager.create_bottle("LnkTest", initialize_wine=False)
        bdir = self.bottles_root / "LnkTest"
        game_dir = bdir / "drive_c" / "Games" / "QuoteGame"
        game_dir.mkdir(parents=True)
        game_exe = game_dir / "QuoteGame.exe"
        game_exe.write_bytes(b"MZ" + b"\x00" * 300)

        # Malformed unbalanced quote in .lnk arguments must not crash discover_bottle_apps or _resolve_launch_target
        hdr = bytearray(0x4C)
        struct.pack_into("<II", hdr, 0, 0x4C, 0x00021401)
        struct.pack_into("<I", hdr, 0x14, 0x08 | 0x20 | 0x80)
        rel = r"C:\Games\QuoteGame\QuoteGame.exe".encode("utf-16-le")
        bad_arg = '-title "Unclosed Quote'.encode("utf-16-le")
        desk = bdir / "drive_c" / "users" / "Public" / "Desktop"
        desk.mkdir(parents=True)
        lnk = desk / "QuoteGame.lnk"
        lnk.write_bytes(
            bytes(hdr)
            + struct.pack("<H", len(rel) // 2)
            + rel
            + struct.pack("<H", len(bad_arg) // 2)
            + bad_arg
        )

        apps = discover_bottle_apps(self.manager, "LnkTest")
        self.assertEqual(len(apps), 1)
        self.assertTrue(apps[0].args)

        _, resolved_args, _ = _resolve_launch_target(bdir, str(lnk))
        self.assertTrue(resolved_args)

        # Negative icon cache marker created for iconless PE
        icons_dir = bdir / ".opengame_icons"
        self.assertIsNone(ensure_exe_icon_png(game_exe, icons_dir))
        self.assertTrue(any(p.suffix == ".noicon" for p in icons_dir.iterdir()))

        # Epic compat args are merged when caller supplies extra args
        _, epic_args, _ = _resolve_launch_target(
            bdir,
            r"C:\Program Files\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe",
            extra_args=["-epicportal"],
        )
        self.assertIn("-SkipBuildPatchPrereq", epic_args)
        self.assertIn("-epicportal", epic_args)

    def test_winedbg_override_app_nap_ps_controller_and_shader_cache(self) -> None:
        import plistlib
        from unittest import mock
        from opengame.runtime import (
            apply_app_nap_suppression,
            clear_d3dmetal_shader_cache,
            detect_d3dmetal_version,
            inspect_d3dmetal_shader_cache,
            inspect_runtime_dir,
        )

        # D3DMetal version detection from Info.plist
        plist_dir = self.rt_root / "renderer" / "d3dmetal" / "external" / "D3DMetal.framework" / "Versions" / "A" / "Resources"
        plist_dir.mkdir(parents=True, exist_ok=True)
        with (plist_dir / "Info.plist").open("wb") as fh:
            plistlib.dump({"CFBundleShortVersionString": "4.0b3"}, fh)
        rt = inspect_runtime_dir(self.rt_root)
        assert rt is not None
        self.assertEqual(rt.d3dmetal_version, "4.0b3")
        self.assertEqual(rt.to_dict()["d3dmetal_version"], "4.0b3")
        self.assertEqual(detect_d3dmetal_version(self.rt_root / "renderer" / "d3dmetal" / "external"), "4.0b3")

        # winedbg.exe=d in default WINEDLLOVERRIDES
        bdir = self.bottles_root / "Tier1Test"
        cfg = self.manager.create_bottle("Tier1Test", initialize_wine=False)
        env = build_wine_env(bdir, cfg, rt, base_env={})
        self.assertIn("winedbg.exe=d", env["WINEDLLOVERRIDES"])
        self.assertNotIn("OPENGAME_DISABLE_APP_NAP", env)

        # App Nap dylib injection preserves existing DYLD_INSERT_LIBRARIES & respects config toggle
        fake_dylib = self.tmp / "libopengame_no_app_nap.dylib"
        fake_dylib.write_bytes(b"\xca\xfe\xba\xbe")
        env["DYLD_INSERT_LIBRARIES"] = "/tmp/other.dylib"
        self.assertTrue(apply_app_nap_suppression(env, cfg, dylib_path=fake_dylib))
        self.assertEqual(env["OPENGAME_DISABLE_APP_NAP"], "1")
        self.assertEqual(env["DYLD_INSERT_LIBRARIES"], f"/tmp/other.dylib:{fake_dylib}")
        # Idempotent deduplication
        self.assertTrue(apply_app_nap_suppression(env, cfg, dylib_path=fake_dylib))
        self.assertEqual(env["DYLD_INSERT_LIBRARIES"], f"/tmp/other.dylib:{fake_dylib}")

        cfg.prevent_app_nap = False
        self.assertFalse(apply_app_nap_suppression(env, cfg, dylib_path=fake_dylib))
        self.assertNotIn("OPENGAME_DISABLE_APP_NAP", env)

        # CLI --app-nap and --ps-controller-fix + winebus registry generation
        base = [
            "--bottles-dir",
            str(self.bottles_root),
            "--runtimes-dir",
            str(self.tmp / "Runtimes"),
        ]
        captured_regs: list[str] = []

        def fake_apply(_bdir, _rt, _env, lines):
            captured_regs.append("\n".join(lines))

        with mock.patch.object(BottleManager, "_apply_reg_lines", side_effect=fake_apply):
            self.assertEqual(
                main([*base, "config", "Tier1Test", "--app-nap", "off", "--ps-controller-fix", "on"]),
                0,
            )
            loaded = self.manager.load_config("Tier1Test")
            self.assertFalse(loaded.prevent_app_nap)
            self.assertTrue(loaded.playstation_controller_fix)
            self.assertTrue(captured_regs)
            self.assertIn('"Enable SDL"=dword:00000001', captured_regs[-1])
            self.assertIn('"DisableHidraw"=dword:00000001', captured_regs[-1])

            captured_regs.clear()
            self.assertEqual(
                main([*base, "config", "Tier1Test", "--ps-controller-fix", "off"]),
                0,
            )
            self.assertFalse(self.manager.load_config("Tier1Test").playstation_controller_fix)
            self.assertIn('"DisableHidraw"=-', captured_regs[-1])

        # Isolated D3DMetal shader cache inspect & clear
        fake_d3dm = self.tmp / "d3dm"
        (fake_d3dm / "Game.exe").mkdir(parents=True)
        (fake_d3dm / "Game.exe" / "shaders.cache").write_bytes(b"0" * 4096)
        info = inspect_d3dmetal_shader_cache(fake_d3dm)
        self.assertTrue(info["exists"])
        self.assertEqual(info["entries"], 1)
        self.assertEqual(info["size_bytes"], 4096)
        cleared = clear_d3dmetal_shader_cache(fake_d3dm)
        self.assertEqual(cleared["removed_entries"], 1)
        self.assertEqual(cleared["freed_bytes"], 4096)
        self.assertEqual(inspect_d3dmetal_shader_cache(fake_d3dm)["entries"], 0)

    def test_gptk_dmg_importer_and_diagnostics_cli(self) -> None:
        import plistlib
        from unittest import mock
        from opengame.runtime import import_gptk_dmg, inspect_runtime_dir

        # Simulate a mounted Apple GPTK 4.0b5 DMG payload
        fake_dmg = self.tmp / "Game_Porting_Toolkit_4.0b5.dmg"
        fake_dmg.write_bytes(b"dmg-stub")

        def fake_hdiutil(cmd, **kwargs):
            if cmd[0] == "/usr/bin/hdiutil" and cmd[1] == "attach":
                mnt = Path(cmd[cmd.index("-mountpoint") + 1])
                fw_res = mnt / "redist/lib/external/D3DMetal.framework/Versions/A/Resources"
                fw_res.mkdir(parents=True, exist_ok=True)
                with (fw_res / "Info.plist").open("wb") as fh:
                    plistlib.dump({"CFBundleShortVersionString": "4.0b5"}, fh)
                (mnt / "redist/lib/external/libd3dshared.dylib").write_bytes(b"new-dylib")
                win64 = mnt / "redist/lib/wine/x86_64-windows"
                win64.mkdir(parents=True, exist_ok=True)
                (win64 / "d3d12.dll").write_bytes(b"MZ-new-d3d12")
                return type("Res", (), {"returncode": 0, "stdout": "", "stderr": ""})()
            return type("Res", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        with mock.patch("opengame.runtime.subprocess.run", side_effect=fake_hdiutil):
            res = import_gptk_dmg(fake_dmg, runtimes_dir=self.tmp / "Runtimes")
        self.assertEqual(res["d3dmetal_version"], "4.0b5")
        self.assertEqual(res["updated_runtimes"], ["opengame-wine-11.0"])
        self.assertTrue(res["has_wine_dlls"])
        rt = inspect_runtime_dir(self.rt_root)
        assert rt is not None
        self.assertEqual(rt.d3dmetal_version, "4.0b5")
        self.assertEqual(
            (self.rt_root / "renderer/d3dmetal/wine/x86_64-windows/d3d12.dll").read_bytes(),
            b"MZ-new-d3d12",
        )

        # CLI diagnostics runs cleanly and returns expected JSON shape
        rc = main(
            [
                "--bottles-dir",
                str(self.bottles_root),
                "--runtimes-dir",
                str(self.tmp / "Runtimes"),
                "diagnostics",
            ]
        )
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
