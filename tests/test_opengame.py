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

        self.assertEqual(__version__, "1.1.0")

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

    def test_phase1_cloud_profiles_and_anticheat_scanner(self) -> None:
        from unittest import mock
        from opengame.compat import (
            anticheat_cache_path,
            check_game_anticheat,
            sync_anticheat_db,
            sync_cloud_profiles,
        )
        from opengame.game_profiles import resolve_game_profile

        # 1. Cloud profiles sync writes cloud_profiles.json & merges into resolve_game_profile
        app_sup = self.tmp / "AppSupport"
        cloud_payload = json.dumps(
            {
                "schema_version": 1,
                "profiles": [
                    {
                        "title": "CloudSyncDemo",
                        "exes": ["cloudsyncdemo.exe"],
                        "graphics_backend": "d3dmetal",
                        "enable_dlss": True,
                        "notes": "From cloud profile",
                    }
                ],
            }
        ).encode("utf-8")

        with mock.patch("opengame.compat._http_fetch_bytes", return_value=cloud_payload):
            sync_res = sync_cloud_profiles(app_support_dir=app_sup)
        self.assertTrue(sync_res["online"])
        self.assertTrue(sync_res["updated"])
        self.assertEqual(sync_res["profiles_count"], 1)

        cfg = self.manager.create_bottle("CompatTest", initialize_wine=False)
        bdir = self.bottles_root / "CompatTest"
        demo_exe = bdir / "drive_c" / "Games" / "CloudSyncDemo" / "CloudSyncDemo.exe"
        demo_exe.parent.mkdir(parents=True)
        demo_exe.write_bytes(b"MZ" + b"\x00" * 64)
        prof = resolve_game_profile(bdir, demo_exe, cfg, profiles_dir=app_sup / "profiles")
        self.assertEqual(prof.matched_title, "CloudSyncDemo")
        self.assertEqual(prof.effective_backend, GraphicsBackend.D3DMETAL)
        self.assertTrue(prof.enable_dlss)

        # 2. Built-in & static anti-cheat checks
        val = check_game_anticheat("Valorant", title="Valorant")
        self.assertEqual(val.status, "blocked")
        self.assertIn("Riot Vanguard", val.anti_cheats)
        self.assertIsNone(val.cloud_alternative)

        fn = check_game_anticheat("Fortnite", title="Fortnite")
        self.assertEqual(fn.status, "blocked")
        self.assertEqual(fn.cloud_alternative, "GeForce NOW")

        cs2 = check_game_anticheat("Counter-Strike 2", title="Counter-Strike 2")
        self.assertEqual(cs2.status, "supported")
        self.assertEqual(cs2.gameplay_status, "untested")
        self.assertEqual(cs2.mac_rating, "Untested (AC Supported)")

        er = check_game_anticheat("Elden Ring", title="Elden Ring")
        self.assertEqual(er.status, "warning")
        self.assertEqual(er.gameplay_status, "offline_only")

        among_us = check_game_anticheat("Among Us", title="Among Us")
        self.assertEqual(among_us.status, "clear")
        self.assertEqual(among_us.gameplay_status, "verified")
        self.assertEqual(among_us.mac_rating, "Verified")

        # Unknown / made-up title MUST report Untested (never Playable!)
        made_up = check_game_anticheat("TotallyFakeMadeUpGame9999", title="TotallyFakeMadeUpGame9999")
        self.assertEqual(made_up.status, "clear")
        self.assertEqual(made_up.gameplay_status, "untested")
        self.assertEqual(made_up.mac_rating, "Untested")

        # Static local folder scan catches BattlEye / EAC files on unknown game
        unknown_dir = bdir / "drive_c" / "Program Files" / "MysteryShooter"
        (unknown_dir / "BattlEye").mkdir(parents=True)
        (unknown_dir / "BattlEye" / "BEService_x64.exe").write_bytes(b"MZ")
        mystery_exe = unknown_dir / "MysteryShooter.exe"
        mystery_exe.write_bytes(b"MZ" + b"\x00" * 64)
        st_rep = check_game_anticheat(mystery_exe)
        self.assertEqual(st_rep.status, "blocked")
        self.assertIn("BattlEye", st_rep.anti_cheats)
        self.assertEqual(st_rep.badge_label(), "AC BLOCKED")

        # discover_bottle_apps propagates anti-cheat badge
        apps = discover_bottle_apps(self.manager, "CompatTest")
        mystery_apps = [a for a in apps if a.name == "MysteryShooter"]
        self.assertEqual(len(mystery_apps), 1)
        self.assertEqual(mystery_apps[0].anticheat_status, "blocked")
        self.assertEqual(mystery_apps[0].anticheat_badge, "AC BLOCKED")

        # 3. Community MacAnticheatData sync & lookup
        ac_cache = self.tmp / "Cache"
        ac_json = json.dumps(
            [
                {
                    "name": "The Finals",
                    "status": "Denied",
                    "anticheats": ["Easy Anti-Cheat"],
                    "storeIds": {"steam": "2073850"},
                }
            ]
        ).encode("utf-8")
        with mock.patch("opengame.compat._http_fetch_bytes", return_value=ac_json):
            ac_sync = sync_anticheat_db(cache_dir=ac_cache)
        self.assertTrue(ac_sync["online"])
        self.assertEqual(ac_sync["entries_count"], 1)
        self.assertTrue(anticheat_cache_path(ac_cache).is_file())
        finals = check_game_anticheat("The Finals", title="The Finals", cache_dir=ac_cache)
        self.assertEqual(finals.status, "blocked")
        self.assertEqual(finals.source, "community_db")

        # CLI anticheat-check exits cleanly
        rc = main(
            [
                "--bottles-dir",
                str(self.bottles_root),
                "--runtimes-dir",
                str(self.tmp / "Runtimes"),
                "anticheat-check",
                "Valorant",
            ]
        )
        self.assertEqual(rc, 0)

    def test_phase1_dynamic_engine_updater_and_dxmt_hotswap(self) -> None:
        import tarfile
        from unittest import mock
        from opengame.runtime import inspect_runtime_dir, verify_downloaded_artifact
        from opengame.updater import (
            check_engine_updates,
            rollback_dxmt_in_runtimes,
            update_dxmt_in_runtimes,
        )

        # Seed existing live DXMT files to prove backup + rollback preserves them
        live_unix = self.rt_root / "renderer" / "dxmt" / "wine" / "x86_64-unix"
        live_win = self.rt_root / "renderer" / "dxmt" / "wine" / "x86_64-windows"
        live_unix.mkdir(parents=True, exist_ok=True)
        live_win.mkdir(parents=True, exist_ok=True)
        (live_unix / "winemetal.so").write_bytes(b"OLD_DXMT_080")
        (live_win / "d3d11.dll").write_bytes(b"OLD_D3D11_080")

        # Create a real dummy DXMT v0.81 tarball
        dxmt_src_dir = self.tmp / "dxmt_build" / "dxmt-v0.81"
        (dxmt_src_dir / "x86_64-unix").mkdir(parents=True)
        (dxmt_src_dir / "x86_64-windows").mkdir(parents=True)
        (dxmt_src_dir / "x86_64-unix" / "winemetal.so").write_bytes(b"NEW_DXMT_081")
        (dxmt_src_dir / "x86_64-windows" / "d3d11.dll").write_bytes(b"NEW_D3D11_081")
        fake_tar = self.tmp / "dxmt-v0.81.tar.gz"
        with tarfile.open(fake_tar, "w:gz") as tf:
            tf.add(dxmt_src_dir, arcname="dxmt-v0.81")

        # Download artifact validator rejects HTML-as-EXE and corrupt tar.gz, accepts real tar.gz
        bad_exe = self.tmp / "fake_setup.exe"
        bad_exe.write_bytes(b"<html>404 Not Found</html>" * 80)
        self.assertFalse(verify_downloaded_artifact(bad_exe)[0])
        bad_tar = self.tmp / "broken.tar.gz"
        bad_tar.write_bytes(b"not-a-gzip-file" * 50)
        self.assertFalse(verify_downloaded_artifact(bad_tar)[0])
        self.assertTrue(verify_downloaded_artifact(fake_tar)[0])

        fake_resolved = {
            "online": True,
            "errors": [],
            "dxmt": {"version": "v0.81", "name": "dxmt-v0.81.tar.gz", "url": "https://example.invalid/dxmt-v0.81.tar.gz"},
            "wine11": {"version": "WS12WineSikarugir11.0_1.tar.xz", "name": "WS12WineSikarugir11.0_1.tar.xz", "url": "https://example.invalid/w11"},
            "cx24": {"version": "WS12WineCX24.0.7_7.tar.xz", "name": "WS12WineCX24.0.7_7.tar.xz", "url": "https://example.invalid/cx24"},
            "template": {"version": "Template-1.0.30.tar.xz", "name": "Template-1.0.30.tar.xz", "url": "https://example.invalid/tpl"},
        }

        chk = check_engine_updates(runtimes_dir=self.tmp / "Runtimes", resolved_assets=fake_resolved)
        self.assertTrue(chk["updates_available"])
        self.assertTrue(chk["dxmt_update_available"])
        self.assertEqual(chk["installed_dxmt"], "v0.80")
        self.assertEqual(chk["latest_dxmt"], "v0.81")

        # Invalid DXMT archive (missing DLLs) must fail cleanly & leave live v0.80 untouched!
        bad_dxmt_dir = self.tmp / "bad_dxmt" / "dxmt-v0.82"
        (bad_dxmt_dir / "x86_64-windows").mkdir(parents=True)
        (bad_dxmt_dir / "x86_64-windows" / "unrelated.txt").write_text("oops", encoding="utf-8")
        bad_dxmt_tar = self.tmp / "dxmt-v0.82.tar.gz"
        with tarfile.open(bad_dxmt_tar, "w:gz") as tf:
            tf.add(bad_dxmt_dir, arcname="dxmt-v0.82")
        with (
            mock.patch("opengame.updater.download_with_progress", return_value=bad_dxmt_tar),
            self.assertRaises(Exception),
        ):
            update_dxmt_in_runtimes(
                runtimes_dir=self.tmp / "Runtimes",
                cache_dir=self.tmp / "Cache",
                resolved_assets=fake_resolved,
            )
        self.assertEqual((live_unix / "winemetal.so").read_bytes(), b"OLD_DXMT_080")

        with mock.patch("opengame.updater.download_with_progress", return_value=fake_tar):
            upd = update_dxmt_in_runtimes(
                runtimes_dir=self.tmp / "Runtimes",
                cache_dir=self.tmp / "Cache",
                resolved_assets=fake_resolved,
            )
        self.assertEqual(upd["dxmt_version"], "v0.81")
        self.assertTrue(upd["rollback_available"])
        self.assertEqual(upd["updated_runtimes"], ["opengame-wine-11.0"])
        self.assertEqual(
            (self.rt_root / "renderer/dxmt/wine/x86_64-unix/winemetal.so").read_bytes(),
            b"NEW_DXMT_081",
        )
        self.assertEqual(
            (self.rt_root / "renderer/dxmt/wine.prev/x86_64-unix/winemetal.so").read_bytes(),
            b"OLD_DXMT_080",
        )
        rt_after = inspect_runtime_dir(self.rt_root)
        assert rt_after is not None
        self.assertEqual(rt_after.dxmt_version, "v0.81")

        # After hot-update, DXMT reports up to date & rollback available
        chk_after = check_engine_updates(runtimes_dir=self.tmp / "Runtimes", resolved_assets=fake_resolved)
        self.assertFalse(chk_after["dxmt_update_available"])
        self.assertTrue(chk_after["dxmt_rollback_available"])
        self.assertEqual(chk_after["installed_dxmt"], "v0.81")

        # Rollback restores v0.80 cleanly!
        rb = rollback_dxmt_in_runtimes(runtimes_dir=self.tmp / "Runtimes")
        self.assertEqual(rb["dxmt_version"], "v0.80")
        self.assertEqual(
            (self.rt_root / "renderer/dxmt/wine/x86_64-unix/winemetal.so").read_bytes(),
            b"OLD_DXMT_080",
        )

    def test_phase1_redistributables_manager(self) -> None:
        from unittest import mock
        from opengame.bottle import BottleError
        from opengame.redist import install_redist, list_bottle_redists

        self.manager.create_bottle("RedistTest", initialize_wine=False)
        bdir = self.bottles_root / "RedistTest"
        (bdir / ".vcrun2022_installed").write_text("ok\n", encoding="utf-8")

        items = list_bottle_redists(self.manager, "RedistTest")
        by_id = {x["id"]: x for x in items}
        self.assertTrue(by_id["vcrun2022"]["installed"])
        self.assertFalse(by_id["dxjun2010"]["installed"])
        self.assertFalse(by_id["gaming_essentials"]["installed"])

        # Failure case 1: .NET 8 installer returns non-zero exit code -> MUST raise & NOT mark installed!
        fake_dn = self.tmp / "windowsdesktop-runtime-8-win-x64.exe"
        fake_dn.write_bytes(b"MZ" + b"\x00" * 200)
        with (
            mock.patch("opengame.redist.download_with_progress", return_value=fake_dn),
            mock.patch("opengame.redist.run_in_bottle", return_value=1603),
            self.assertRaises(BottleError),
        ):
            install_redist(self.manager, "RedistTest", "dotnet8", cache_dir=self.tmp / "Cache")
        self.assertFalse({x["id"]: x for x in list_bottle_redists(self.manager, "RedistTest")}["dotnet8"]["installed"])

        # Failure case 2: .NET 8 returns 0, but dotnet.exe was never created -> MUST raise & NOT mark installed!
        with (
            mock.patch("opengame.redist.download_with_progress", return_value=fake_dn),
            mock.patch("opengame.redist.run_in_bottle", return_value=0),
            self.assertRaises(BottleError),
        ):
            install_redist(self.manager, "RedistTest", "dotnet8", cache_dir=self.tmp / "Cache")
        self.assertFalse({x["id"]: x for x in list_bottle_redists(self.manager, "RedistTest")}["dotnet8"]["installed"])

        # Failure case 3: regedit returns 1 on media_codecs -> MUST raise!
        with (
            mock.patch("opengame.redist.subprocess.run", return_value=type("R", (), {"returncode": 1})()),
            self.assertRaises(BottleError),
        ):
            install_redist(self.manager, "RedistTest", "media_codecs")

        # Success case: media_codecs & corefonts with real font file bridged
        def fake_bridge_fonts(target_bdir):
            fdir = target_bdir / "drive_c" / "windows" / "Fonts"
            fdir.mkdir(parents=True, exist_ok=True)
            (fdir / "Arial.ttf").write_bytes(b"TTF")
            return 1

        with (
            mock.patch("opengame.redist.subprocess.run", return_value=type("R", (), {"returncode": 0})()),
            mock.patch.object(self.manager, "bridge_macos_fonts", side_effect=fake_bridge_fonts),
            mock.patch.object(self.manager, "apply_bottle_registry"),
        ):
            res_media = install_redist(self.manager, "RedistTest", "media_codecs")
            self.assertEqual(res_media["status"], "installed")
            res_fonts = install_redist(self.manager, "RedistTest", "corefonts")
            self.assertEqual(res_fonts["status"], "installed")

        # Install dxjun2010 (mocked download + extraction + DXSETUP creating d3dx9_43.dll)
        fake_dx = self.tmp / "directx_Jun2010_redist.exe"
        fake_dx.write_bytes(b"MZ" + b"\x00" * 200)

        def fake_run_in_bottle(mgr, bname, target, args=None, wait=False):
            if str(target) == str(fake_dx):
                (bdir / "drive_c" / "dx2010_tmp" / "DXSETUP.exe").write_bytes(b"MZ")
            elif str(target).endswith("DXSETUP.exe"):
                sys32 = bdir / "drive_c" / "windows" / "system32"
                sys32.mkdir(parents=True, exist_ok=True)
                (sys32 / "d3dx9_43.dll").write_bytes(b"MZ")
            return 0

        with (
            mock.patch("opengame.redist.download_with_progress", return_value=fake_dx),
            mock.patch("opengame.redist.run_in_bottle", side_effect=fake_run_in_bottle),
        ):
            res_dx = install_redist(self.manager, "RedistTest", "dxjun2010", cache_dir=self.tmp / "Cache")
        self.assertEqual(res_dx["status"], "installed")
        self.assertTrue(res_dx["verified"])

        # Now all 4 bundle members are installed → gaming_essentials reports installed=True
        after = {x["id"]: x for x in list_bottle_redists(self.manager, "RedistTest")}
        self.assertTrue(after["dxjun2010"]["installed"])
        self.assertTrue(after["media_codecs"]["installed"])
        self.assertTrue(after["corefonts"]["installed"])
        self.assertTrue(after["gaming_essentials"]["installed"])

        # CLI redists returns 0
        rc = main(
            [
                "--bottles-dir",
                str(self.bottles_root),
                "--runtimes-dir",
                str(self.tmp / "Runtimes"),
                "redists",
                "RedistTest",
            ]
        )
        self.assertEqual(rc, 0)

    def test_phase1_epic_cloud_saves_verify_uninstall_import_move(self) -> None:
        from unittest import mock
        from opengame.epic import (
            epic_import_game,
            epic_list_games,
            epic_move_game,
            epic_sync_saves,
            epic_uninstall_game,
            epic_verify_game,
        )

        self.manager.create_bottle("EpicGames", initialize_wine=False)
        fake_lbin = self.tmp / "legendary"
        fake_lbin.write_text("#!/bin/sh\n", encoding="utf-8")
        fake_lbin.chmod(0o755)

        # 1. epic_list_games enriches with anti-cheat + cloud save flags
        avail_payload = json.dumps(
            [
                {
                    "app_name": "Fortnite",
                    "app_title": "Fortnite",
                    "app_version": "30.0",
                    "metadata": {"namespace": "fn", "customAttributes": {"CloudSaveFolder": {"value": "{AppData}/FN"}}},
                },
                {
                    "app_name": "HogwartsApp",
                    "app_title": "Hogwarts Legacy",
                    "app_version": "1.0",
                    "metadata": {"namespace": "hl", "customAttributes": {"CloudSaveFolder": {"value": "{AppData}/HL"}}},
                },
            ]
        )
        inst_payload = json.dumps(
            [{"app_name": "HogwartsApp", "install_path": "/tmp/HL", "install_size": 50 * 1024 * 1024}]
        )

        def fake_run_leg(args, check=True):
            if args[0] == "list":
                return type("R", (), {"returncode": 0, "stdout": avail_payload, "stderr": ""})()
            if args[0] == "list-installed":
                return type("R", (), {"returncode": 0, "stdout": inst_payload, "stderr": ""})()
            return type("R", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()

        with (
            mock.patch("opengame.epic.epic_status", return_value={"authenticated": True}),
            mock.patch("opengame.epic._run_legendary", side_effect=fake_run_leg),
        ):
            games = epic_list_games()
        by_app = {g["app_name"]: g for g in games}
        self.assertEqual(by_app["Fortnite"]["anticheat_status"], "blocked")
        self.assertEqual(by_app["Fortnite"]["cloud_alternative"], "GeForce NOW")
        self.assertTrue(by_app["HogwartsApp"]["supports_cloud_saves"])
        self.assertEqual(by_app["HogwartsApp"]["anticheat_status"], "clear")

        # 2. epic_sync_saves passes --skip-download / --skip-upload + WINEPREFIX
        seen_cmds: list[list[str]] = []

        def fake_sub_run(cmd, **kwargs):
            seen_cmds.append(cmd)
            self.assertEqual(kwargs["env"]["WINEPREFIX"], str(self.bottles_root / "EpicGames"))
            return type("R", (), {"returncode": 0, "stdout": "INFO: Uploading local savegame...\n", "stderr": ""})()

        with (
            mock.patch("opengame.epic.ensure_legendary", return_value=fake_lbin),
            mock.patch("opengame.epic.subprocess.run", side_effect=fake_sub_run),
        ):
            sres = epic_sync_saves(self.manager, "HogwartsApp", direction="upload")
        self.assertEqual(sres["status"], "uploaded")
        self.assertTrue(sres["transferred"])
        self.assertFalse(sres["skipped"])
        self.assertIn("--skip-download", seen_cmds[0])

        # 3. epic_verify_game MUST fail closed when Legendary exits 0 with corrupted/missing files!
        class _FakeProc:
            def __init__(self, lines, rc):
                self.stdout = iter(lines)
                self._rc = rc

            def wait(self):
                return self._rc

        # 3a: Verify-only returns verified=False even when Legendary exits 0 (real upstream behavior!)
        with (
            mock.patch("opengame.epic.ensure_legendary", return_value=fake_lbin),
            mock.patch(
                "opengame.epic.subprocess.Popen",
                return_value=_FakeProc(
                    [
                        "Verification progress: 1/3 (50.0%)\n",
                        'ERROR: File does not match hash: "pak0.pak"\n',
                        'ERROR: File is missing: "pak1.pak"\n',
                        "ERROR: Verification failed, 1 file(s) corrupted, 1 file(s) are missing.\n",
                    ],
                    0,  # Legendary exits 0 on verify failure!
                ),
            ),
        ):
            v_fail = epic_verify_game("HogwartsApp", repair=False)
        self.assertFalse(v_fail["verified"])
        self.assertEqual(v_fail["corrupted_files"], 1)
        self.assertEqual(v_fail["missing_files"], 1)

        # 3b: Verify + repair runs verify -> repair -> post-repair verify!
        popen_calls: list[list[str]] = []
        verify_idx = 0

        def fake_popen(cmd, **kwargs):
            nonlocal verify_idx
            popen_calls.append(cmd)
            if cmd[1] == "verify-game":
                verify_idx += 1
                if verify_idx == 1:
                    return _FakeProc(
                        [
                            "Verification progress: 50.0%\n",
                            "ERROR: Verification failed, 0 file(s) corrupted, 1 file(s) are missing.\n",
                        ],
                        0,
                    )
                return _FakeProc(
                    [
                        "Verification progress: 100.0%\n",
                        "INFO: Verification finished successfully.\n",
                    ],
                    0,
                )
            return _FakeProc(["Progress: 100.0%\n", "Repair complete\n"], 0)

        with (
            mock.patch("opengame.epic.ensure_legendary", return_value=fake_lbin),
            mock.patch("opengame.epic.subprocess.Popen", side_effect=fake_popen),
        ):
            vres = epic_verify_game("HogwartsApp", repair=True)
        self.assertTrue(vres["verified"])
        self.assertTrue(vres["repaired"])
        self.assertEqual([c[1] for c in popen_calls], ["verify-game", "repair", "verify-game"])

        # 4. epic_import_game verifies manifest registration & rejects error logs even on rc=0
        from opengame.bottle import BottleError

        existing_dir = self.tmp / "ExistingGame"
        existing_dir.mkdir()
        imp_manifest = self.tmp / "imp_installed.json"
        imp_manifest.write_text("{}", encoding="utf-8")

        with (
            mock.patch(
                "opengame.epic._run_legendary",
                return_value=type("R", (), {"returncode": 0, "stdout": "", "stderr": "ERROR: cannot import"})(),
            ),
            self.assertRaises(BottleError),
        ):
            epic_import_game("HogwartsApp", existing_dir, installed_json_path=imp_manifest)

        def fake_import_ok(args, check=True):
            if args[0] == "import":
                imp_manifest.write_text(json.dumps({"HogwartsApp": {"install_path": str(existing_dir)}}), encoding="utf-8")
            return type("R", (), {"returncode": 0, "stdout": "Imported successfully", "stderr": ""})()

        with mock.patch("opengame.epic._run_legendary", side_effect=fake_import_ok):
            imp = epic_import_game("HogwartsApp", existing_dir, installed_json_path=imp_manifest)
            self.assertTrue(imp["imported"])
            un = epic_uninstall_game("HogwartsApp", keep_files=True)
            self.assertTrue(un["uninstalled"])
            self.assertTrue(un["keep_files"])

        # 5. epic_move_game crash-safe cross-volume copy-verify-switch + failure recovery
        src_game = self.tmp / "OldDrive" / "CoolGame"
        src_game.mkdir(parents=True)
        (src_game / "game.pak").write_bytes(b"DATA" * 100)
        inst_json = self.tmp / "installed.json"
        inst_json.write_text(
            json.dumps({"CoolApp": {"install_path": str(src_game), "executable": "Cool.exe"}}),
            encoding="utf-8",
        )
        new_drive = self.tmp / "ExternalSSD"

        # Simulated interruption during copytree leaves original untouched and cleans staging
        with (
            mock.patch("opengame.epic.shutil.copytree", side_effect=OSError("disk unplugged")),
            self.assertRaises(OSError),
        ):
            epic_move_game("CoolApp", new_drive, installed_json_path=inst_json, force_copy_mode=True)
        self.assertTrue((src_game / "game.pak").is_file())
        self.assertEqual(json.loads(inst_json.read_text(encoding="utf-8"))["CoolApp"]["install_path"], str(src_game))

        # Full cross-volume copy-verify-switch succeeds cleanly
        mres = epic_move_game("CoolApp", new_drive, installed_json_path=inst_json, force_copy_mode=True)
        self.assertTrue(mres["moved"])
        self.assertEqual(mres["strategy"], "copy_verify_switch")
        self.assertEqual(mres["verified_files"], 1)
        self.assertFalse(src_game.exists())
        self.assertTrue((new_drive / "CoolGame" / "game.pak").is_file())
        updated_manifest = json.loads(inst_json.read_text(encoding="utf-8"))
        self.assertEqual(updated_manifest["CoolApp"]["install_path"], str((new_drive / "CoolGame").resolve()))

        # CLI all-games returns 0
        rc_all = main(
            [
                "--bottles-dir",
                str(self.bottles_root),
                "--runtimes-dir",
                str(self.tmp / "Runtimes"),
                "all-games",
            ]
        )
        self.assertEqual(rc_all, 0)

    def test_rc_audit_all_5_repro_defects(self) -> None:
        """Exact regression tests for every defect reproduced in the v1.1.0 RC audit."""
        import io
        import shutil
        from contextlib import redirect_stdout
        from unittest import mock

        from opengame.bottle import BottleError
        from opengame.epic import (
            epic_import_game,
            epic_list_games,
            epic_move_game,
            epic_sync_saves,
            recover_epic_move_journals,
        )
        from opengame.redist import install_redist, list_bottle_redists
        from opengame.runtime import inspect_runtime_dir

        # --- Defect 1: .NET 8 Desktop rejects host-only dotnet.exe AND handles Wine 194 (3010 % 256) safely ---
        self.manager.create_bottle("DotNetAudit", initialize_wine=False)
        bdir_dn = self.bottles_root / "DotNetAudit"
        fake_dn = self.tmp / "dotnet8_setup.exe"
        fake_dn.write_bytes(b"MZ" + b"\x00" * 200)
        dotnet_root = bdir_dn / "drive_c" / "Program Files" / "dotnet"
        dotnet_root.mkdir(parents=True)
        (dotnet_root / "dotnet.exe").write_bytes(b"MZ")

        # 1a. Host-only dotnet.exe (no shared/Microsoft.WindowsDesktop.App/8.*) with rc=0 MUST fail!
        with (
            mock.patch("opengame.redist.download_with_progress", return_value=fake_dn),
            mock.patch("opengame.redist.run_in_bottle", return_value=0),
            self.assertRaises(BottleError),
        ):
            install_redist(self.manager, "DotNetAudit", "dotnet8", cache_dir=self.tmp / "Cache")
        self.assertFalse({x["id"]: x for x in list_bottle_redists(self.manager, "DotNetAudit")}["dotnet8"]["installed"])

        # 1b. Wine rc=194 (3010 & 0xFF) WITHOUT shared desktop runtime MUST STILL fail (no blind 194 pass!)
        with (
            mock.patch("opengame.redist.download_with_progress", return_value=fake_dn),
            mock.patch("opengame.redist.run_in_bottle", return_value=194),
            self.assertRaises(BottleError),
        ):
            install_redist(self.manager, "DotNetAudit", "dotnet8", cache_dir=self.tmp / "Cache")

        # 1c. Wine rc=194 WITH real Microsoft.WindowsDesktop.App/8.0.34 payload MUST succeed!
        def fake_dotnet_install_194(mgr, bname, target, args=None, wait=False):
            v8 = dotnet_root / "shared" / "Microsoft.WindowsDesktop.App" / "8.0.34"
            v8.mkdir(parents=True, exist_ok=True)
            (v8 / "PresentationFramework.dll").write_bytes(b"MZ")
            return 194

        with (
            mock.patch("opengame.redist.download_with_progress", return_value=fake_dn),
            mock.patch("opengame.redist.run_in_bottle", side_effect=fake_dotnet_install_194),
        ):
            ok_dn = install_redist(self.manager, "DotNetAudit", "dotnet8", cache_dir=self.tmp / "Cache")
        self.assertTrue(ok_dn["verified"])
        self.assertTrue({x["id"]: x for x in list_bottle_redists(self.manager, "DotNetAudit")}["dotnet8"]["installed"])

        # --- Defect 2: All Games Demo vs Demo2 sibling path collision + manifest-only Fortnite AC lookup ---
        self.manager.create_bottle("SiblingTest", initialize_wine=False)
        sb = self.bottles_root / "SiblingTest"
        demo_dir = sb / "drive_c" / "Program Files" / "Demo"
        demo2_dir = sb / "drive_c" / "Program Files" / "Demo2"
        demo_dir.mkdir(parents=True)
        demo2_dir.mkdir(parents=True)
        (demo_dir / "Demo.exe").write_bytes(b"MZ" + b"\x00" * 64)
        (demo2_dir / "Demo2.exe").write_bytes(b"MZ" + b"\x00" * 64)

        leg_manifest = self.tmp / "legendary_siblings" / "installed.json"
        leg_manifest.parent.mkdir(parents=True)
        leg_manifest.write_text(
            json.dumps(
                {
                    "DemoEpicID": {
                        "title": "Demo",
                        "install_path": str(demo_dir),
                        "executable": "Demo.exe",
                    },
                    "Fortnite": {
                        "title": "Fortnite",
                        "install_path": str(self.tmp / "ExternalDrive" / "Fortnite"),
                        "executable": "FortniteGame/Binaries/Win64/FortniteClient-Win64-Shipping.exe",
                    },
                }
            ),
            encoding="utf-8",
        )

        buf = io.StringIO()
        with (
            mock.patch("opengame.epic._legendary_installed_json_path", return_value=leg_manifest),
            redirect_stdout(buf),
        ):
            rc = main(
                [
                    "--bottles-dir",
                    str(self.bottles_root),
                    "--runtimes-dir",
                    str(self.tmp / "Runtimes"),
                    "all-games",
                ]
            )
        self.assertEqual(rc, 0)
        rows = json.loads(buf.getvalue())
        by_name = {r["name"]: r for r in rows}
        self.assertEqual(by_name["Demo"]["epic_app_name"], "DemoEpicID")
        self.assertEqual(by_name["Demo"]["source"], "epic")
        self.assertIsNone(by_name["Demo2"]["epic_app_name"])
        self.assertEqual(by_name["Demo2"]["source"], "bottle")
        self.assertEqual(by_name["Fortnite"]["anticheat_status"], "blocked")
        self.assertEqual(by_name["Fortnite"]["anticheat_badge"], "AC BLOCKED")

        # --- Defect 3a: Interrupted same-volume Epic move auto-recovers on retry & startup ---
        moved_dest = self.tmp / "MovedDest" / "InterruptedGame"
        moved_dest.mkdir(parents=True)
        (moved_dest / "data.bin").write_bytes(b"OK")
        absent_old = self.tmp / "MovedSrc" / "InterruptedGame"
        mov_manifest = self.tmp / "leg_recover" / "installed.json"
        mov_manifest.parent.mkdir(parents=True)
        mov_manifest.write_text(
            json.dumps({"IntApp": {"install_path": str(absent_old), "executable": "Game.exe"}}),
            encoding="utf-8",
        )
        journal = mov_manifest.with_name(".move_journal_IntApp.json")
        journal.write_text(
            json.dumps(
                {
                    "app_name": "IntApp",
                    "old_path": str(absent_old),
                    "new_path": str(moved_dest),
                    "stage": "renaming",
                }
            ),
            encoding="utf-8",
        )
        # Retrying move (or calling recover_epic_move_journals) repairs manifest automatically!
        retry_res = epic_move_game("IntApp", moved_dest.parent, installed_json_path=mov_manifest)
        self.assertTrue(retry_res["recovered"])
        self.assertFalse(journal.exists())
        self.assertEqual(
            json.loads(mov_manifest.read_text(encoding="utf-8"))["IntApp"]["install_path"],
            str(moved_dest),
        )
        self.assertEqual(recover_epic_move_journals(installed_json_path=mov_manifest), [])

        # --- Defect 3b: Interrupted DXMT swap (live `wine/` missing, `wine.prev/` present) heals on inspect ---
        dxmt_base = self.rt_root / "renderer" / "dxmt"
        live_wine = dxmt_base / "wine"
        prev_wine = dxmt_base / "wine.prev"
        if live_wine.exists():
            shutil.rmtree(live_wine)
        if prev_wine.exists():
            shutil.rmtree(prev_wine)
        (prev_wine / "x86_64-windows").mkdir(parents=True)
        (prev_wine / "x86_64-unix").mkdir(parents=True)
        (prev_wine / "x86_64-windows" / "d3d11.dll").write_bytes(b"BACKUP_D3D11")
        (prev_wine / "x86_64-unix" / "winemetal.so").write_bytes(b"BACKUP_SO")
        self.assertFalse(live_wine.exists())

        healed_rt = inspect_runtime_dir(self.rt_root)
        assert healed_rt is not None
        self.assertIsNotNone(healed_rt.dxmt_wine_dir)
        self.assertTrue((live_wine / "x86_64-windows" / "d3d11.dll").is_file())
        self.assertEqual((live_wine / "x86_64-windows" / "d3d11.dll").read_bytes(), b"BACKUP_D3D11")

        # --- Defect 4: Cloud saves skip does NOT report "synced" ---
        fake_lbin = self.tmp / "legendary_stub"
        fake_lbin.write_text("#!/bin/sh\n", encoding="utf-8")
        fake_lbin.chmod(0o755)
        with (
            mock.patch("opengame.epic.ensure_legendary", return_value=fake_lbin),
            mock.patch(
                "opengame.epic.subprocess.run",
                return_value=type(
                    "R",
                    (),
                    {
                        "returncode": 0,
                        "stdout": "INFO: Save path for this title has not been set, skipping due to --yes\n",
                        "stderr": "",
                    },
                )(),
            ),
        ):
            skip_res = epic_sync_saves(self.manager, "DemoEpicID", bottle_name="SiblingTest")
        self.assertEqual(skip_res["status"], "needs_save_path")
        self.assertTrue(skip_res["skipped"])
        self.assertFalse(skip_res["transferred"])

        # --- Defect 5: Epic import fails when installed.json is absent + passes --platform Windows ---
        missing_manifest = self.tmp / "never_created" / "installed.json"
        import_src = self.tmp / "ImportFolder"
        import_src.mkdir()
        captured_leg_args: list[list[str]] = []

        def fake_leg_capture(args, check=True):
            captured_leg_args.append(list(args))
            return type("R", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()

        with (
            mock.patch("opengame.epic._run_legendary", side_effect=fake_leg_capture),
            self.assertRaises(BottleError),
        ):
            epic_import_game("GhostApp", import_src, installed_json_path=missing_manifest)
        self.assertIn("--platform", captured_leg_args[-1])
        self.assertIn("Windows", captured_leg_args[-1])

        # Verify epic_list_games passes --platform Windows too
        captured_leg_args.clear()
        with (
            mock.patch("opengame.epic.epic_status", return_value={"authenticated": True}),
            mock.patch(
                "opengame.epic._run_legendary",
                side_effect=lambda args, check=True: (
                    captured_leg_args.append(list(args))
                    or type("R", (), {"returncode": 0, "stdout": "[]", "stderr": ""})()
                ),
            ),
        ):
            epic_list_games()
        self.assertIn("--platform", captured_leg_args[0])
        self.assertIn("Windows", captured_leg_args[0])

    def test_rc3_concurrent_recovery_does_not_disrupt_active_move_or_dxmt_swap(self) -> None:
        """Overlapping All Games refresh / DXMT recovery MUST NOT delete active staging dirs."""
        import io
        import shutil
        import tarfile
        from contextlib import redirect_stdout
        from unittest import mock

        from opengame.bottle import BottleError
        from opengame.epic import epic_move_game, recover_epic_move_journals
        from opengame.runtime import RuntimeErrorOpenGame, inspect_runtime_dir
        from opengame.updater import (
            _validate_dxmt_payload,
            recover_dxmt_swap,
            rollback_dxmt_in_runtimes,
            update_dxmt_in_runtimes,
        )

        # --- 1. Active Epic move + concurrent All Games refresh right before verification ---
        src_game = self.tmp / "ActiveSrc" / "LiveGame"
        src_game.mkdir(parents=True)
        (src_game / "game.pak").write_bytes(b"PAYLOAD" * 200)
        inst_json = self.tmp / "concurrent_leg" / "installed.json"
        inst_json.parent.mkdir(parents=True)
        inst_json.write_text(
            json.dumps({"LiveApp": {"title": "LiveGame", "install_path": str(src_game), "executable": "Live.exe"}}),
            encoding="utf-8",
        )
        dst_parent = self.tmp / "ActiveDst"

        real_copytree = shutil.copytree
        concurrent_checks: list[object] = []

        def copytree_then_overlap(src, dst, **kwargs):
            res = real_copytree(src, dst, **kwargs)
            # Trigger recovery AND full CLI all-games refresh while move holds its lock!
            rec = recover_epic_move_journals(installed_json_path=inst_json)
            concurrent_checks.append(("recover_during_move", rec))
            buf = io.StringIO()
            with (
                mock.patch("opengame.epic._legendary_installed_json_path", return_value=inst_json),
                redirect_stdout(buf),
            ):
                rc = main(
                    [
                        "--bottles-dir",
                        str(self.bottles_root),
                        "--runtimes-dir",
                        str(self.tmp / "Runtimes"),
                        "all-games",
                    ]
                )
            concurrent_checks.append(("all_games_rc", rc))
            # A second concurrent move must be rejected cleanly rather than racing
            try:
                epic_move_game("LiveApp", dst_parent, installed_json_path=inst_json)
                concurrent_checks.append(("second_move", "UNEXPECTED_SUCCESS"))
            except BottleError:
                concurrent_checks.append(("second_move", "BLOCKED_BY_LOCK"))
            # Staging folder MUST still exist untouched!
            self.assertTrue(Path(dst).is_dir())
            return res

        with mock.patch("opengame.epic.shutil.copytree", side_effect=copytree_then_overlap):
            mres = epic_move_game("LiveApp", dst_parent, installed_json_path=inst_json, force_copy_mode=True)

        self.assertTrue(mres["moved"])
        self.assertEqual(mres["verified_files"], 1)
        self.assertIn(("recover_during_move", []), concurrent_checks)
        self.assertIn(("all_games_rc", 0), concurrent_checks)
        self.assertIn(("second_move", "BLOCKED_BY_LOCK"), concurrent_checks)
        self.assertTrue((dst_parent / "LiveGame" / "game.pak").is_file())
        self.assertFalse(src_game.exists())

        # --- 2. Active DXMT update + concurrent recover_dxmt_swap right after wine.new is staged ---
        live_unix = self.rt_root / "renderer" / "dxmt" / "wine" / "x86_64-unix"
        live_win = self.rt_root / "renderer" / "dxmt" / "wine" / "x86_64-windows"
        live_unix.mkdir(parents=True, exist_ok=True)
        live_win.mkdir(parents=True, exist_ok=True)
        (live_unix / "winemetal.so").write_bytes(b"LIVE_080")
        (live_win / "d3d11.dll").write_bytes(b"LIVE_080_DLL")

        dxmt_src = self.tmp / "dxmt_conc" / "dxmt-v0.81"
        (dxmt_src / "x86_64-unix").mkdir(parents=True)
        (dxmt_src / "x86_64-windows").mkdir(parents=True)
        (dxmt_src / "x86_64-unix" / "winemetal.so").write_bytes(b"LIVE_081")
        (dxmt_src / "x86_64-windows" / "d3d11.dll").write_bytes(b"LIVE_081_DLL")
        dxmt_tar = self.tmp / "dxmt-conc-v0.81.tar.gz"
        with tarfile.open(dxmt_tar, "w:gz") as tf:
            tf.add(dxmt_src, arcname="dxmt-v0.81")

        fake_resolved = {
            "online": True,
            "errors": [],
            "dxmt": {"version": "v0.81", "name": "dxmt-conc-v0.81.tar.gz", "url": "https://example.invalid/dxmt"},
            "wine11": {"version": "WS12WineSikarugir11.0_1.tar.xz", "name": "WS12WineSikarugir11.0_1.tar.xz", "url": "https://example.invalid/w11"},
            "cx24": {"version": "WS12WineCX24.0.7_7.tar.xz", "name": "WS12WineCX24.0.7_7.tar.xz", "url": "https://example.invalid/cx24"},
            "template": {"version": "Template-1.0.30.tar.xz", "name": "Template-1.0.30.tar.xz", "url": "https://example.invalid/tpl"},
        }

        dxmt_overlap_events: list[object] = []

        def validate_then_overlap(pdir: Path) -> None:
            _validate_dxmt_payload(pdir)
            if pdir.name == "wine.new":
                # Trigger recovery & runtime inspection right after wine.new is staged & validated!
                rec = recover_dxmt_swap(self.rt_root)
                dxmt_overlap_events.append(("recover_during_swap", rec))
                insp = inspect_runtime_dir(self.rt_root)
                dxmt_overlap_events.append(("inspect_during_swap", insp is not None))
                # Concurrent rollback must be rejected cleanly by lock
                try:
                    rollback_dxmt_in_runtimes(runtimes_dir=self.tmp / "Runtimes")
                    dxmt_overlap_events.append(("concurrent_rollback", "UNEXPECTED"))
                except RuntimeErrorOpenGame:
                    dxmt_overlap_events.append(("concurrent_rollback", "BLOCKED_BY_LOCK"))
                # wine.new MUST still exist intact!
                self.assertTrue(pdir.is_dir())

        with (
            mock.patch("opengame.updater.download_with_progress", return_value=dxmt_tar),
            mock.patch("opengame.updater._validate_dxmt_payload", side_effect=validate_then_overlap),
        ):
            ures = update_dxmt_in_runtimes(
                runtimes_dir=self.tmp / "Runtimes",
                cache_dir=self.tmp / "Cache",
                resolved_assets=fake_resolved,
            )

        self.assertEqual(ures["dxmt_version"], "v0.81")
        self.assertIn(("recover_during_swap", None), dxmt_overlap_events)
        self.assertIn(("inspect_during_swap", True), dxmt_overlap_events)
        self.assertIn(("concurrent_rollback", "BLOCKED_BY_LOCK"), dxmt_overlap_events)
        self.assertEqual((live_unix / "winemetal.so").read_bytes(), b"LIVE_081")
        self.assertEqual((self.rt_root / "renderer/dxmt/wine.prev/x86_64-unix/winemetal.so").read_bytes(), b"LIVE_080")


if __name__ == "__main__":
    unittest.main()
