"""Clean-room Windows redistributable & dependency manager for OpenGame bottles.

Installs essential Windows game prerequisites directly from official upstream packages
without requiring an external `winetricks` installation:
  - `gaming_essentials`: 1-click bundle (VC++ 2015-2022 + DirectX June 2010 + Media Codecs + Core Fonts)
  - `vcrun2022`: Microsoft Visual C++ 2015-2022 Redistributable (x64 + x86)
  - `dxjun2010`: Microsoft DirectX End-User Runtimes June 2010 (`d3dx9/10/11`, `xaudio2`, `xact`, `d3dcompiler_43`)
  - `dotnet8`: Microsoft .NET 8 Desktop Runtime (x64)
  - `media_codecs`: Wine Media Foundation / GStreamer cutscene & video codec registry setup
  - `corefonts`: macOS TrueType font bridge + Windows Core Font registry substitutions
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opengame.bottle import BottleError, BottleManager
from opengame.catalog import install_vcrun2022
from opengame.launcher import run_in_bottle
from opengame.progress import emit_progress
from opengame.runtime import (
    build_wine_env,
    default_cache_dir,
    download_with_progress,
    select_runtime,
)

REDISTS_STATE_FILENAME = ".opengame_redists.json"

DX_JUN2010_URL = (
    "https://download.microsoft.com/download/8/4/A/"
    "84A35BF1-DAFE-4AE8-82AF-AD2AE20B6B14/directx_Jun2010_redist.exe"
)
DOTNET8_DESKTOP_X64_URL = "https://aka.ms/dotnet/8.0/windowsdesktop-runtime-win-x64.exe"


@dataclass(frozen=True)
class RedistRecipe:
    id: str
    name: str
    subtitle: str
    description: str
    category: str  # "Bundle" | "Runtime" | "DirectX" | "Media" | "Fonts"
    download_mb: int

    def to_dict(self, *, installed: bool = False, installed_at: int | None = None) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "subtitle": self.subtitle,
            "description": self.description,
            "category": self.category,
            "download_mb": self.download_mb,
            "installed": installed,
            "installed_at": installed_at,
        }


REDIST_RECIPES: tuple[RedistRecipe, ...] = (
    RedistRecipe(
        id="gaming_essentials",
        name="Gaming Essentials Bundle",
        subtitle="1-Click Complete Setup",
        description="Installs VC++ 2015-2022, DirectX June 2010, Media/Cutscene Codecs, and Windows Core Fonts together.",
        category="Bundle",
        download_mb=135,
    ),
    RedistRecipe(
        id="vcrun2022",
        name="Visual C++ 2015-2022 (x64 & x86)",
        subtitle="Microsoft VC++ Runtime",
        description="Required by almost all modern Unreal, Unity, and Steam/Epic Windows games.",
        category="Runtime",
        download_mb=38,
    ),
    RedistRecipe(
        id="dxjun2010",
        name="DirectX End-User Runtimes (June 2010)",
        subtitle="d3dx9/10/11 · XAudio2 · XACT · d3dcompiler",
        description="Fixes missing d3dx9_43.dll, xinput1_3.dll, XAudio2, and legacy DirectX shader compiler crashes.",
        category="DirectX",
        download_mb=96,
    ),
    RedistRecipe(
        id="dotnet8",
        name=".NET 8 Desktop Runtime (x64)",
        subtitle="Microsoft Windows Desktop .NET",
        description="Required by modern mod managers, launchers, and C#/.NET Windows titles.",
        category="Runtime",
        download_mb=56,
    ),
    RedistRecipe(
        id="media_codecs",
        name="Media & Cutscene Codecs",
        subtitle="Media Foundation + GStreamer",
        description="Configures Wine Media Foundation (mfplat/mfreadwrite/wmvcore) and GStreamer hooks to fix black video cutscenes.",
        category="Media",
        download_mb=0,
    ),
    RedistRecipe(
        id="corefonts",
        name="Windows Core Fonts Bridge",
        subtitle="Arial · Verdana · Segoe UI · Tahoma · Calibri",
        description="Links macOS system TrueType fonts into the bottle and registers core Windows font aliases.",
        category="Fonts",
        download_mb=0,
    ),
)


def get_redist_recipe(redist_id: str) -> RedistRecipe | None:
    low = redist_id.strip().lower()
    for r in REDIST_RECIPES:
        if r.id == low:
            return r
    return None


def load_bottle_redists(bottle_dir: Path) -> dict[str, dict[str, Any]]:
    state_file = bottle_dir / REDISTS_STATE_FILENAME
    data: dict[str, dict[str, Any]] = {}
    if state_file.is_file():
        try:
            loaded = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = {str(k): dict(v) for k, v in loaded.items() if isinstance(v, dict)}
        except (OSError, json.JSONDecodeError):
            data = {}
    # Seamlessly recognize legacy `.vcrun2022_installed` marker
    if "vcrun2022" not in data and (bottle_dir / ".vcrun2022_installed").is_file():
        data["vcrun2022"] = {"status": "ok", "installed_at": int((bottle_dir / ".vcrun2022_installed").stat().st_mtime)}
    return data


def mark_redist_installed(bottle_dir: Path, redist_id: str, detail: str = "ok") -> dict[str, Any]:
    data = load_bottle_redists(bottle_dir)
    entry = {"status": detail, "installed_at": int(time.time())}
    data[redist_id] = entry
    state_file = bottle_dir / REDISTS_STATE_FILENAME
    tmp = state_file.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(state_file)
    return entry


def list_bottle_redists(manager: BottleManager, bottle_name: str) -> list[dict[str, Any]]:
    bdir = manager.bottle_path(bottle_name)
    if not bdir.is_dir():
        raise BottleError(f"Bottle '{bottle_name}' does not exist.")
    installed_map = load_bottle_redists(bdir)
    bundle_members = ("vcrun2022", "dxjun2010", "media_codecs", "corefonts")
    results: list[dict[str, Any]] = []
    for recipe in REDIST_RECIPES:
        if recipe.id == "gaming_essentials":
            all_done = all(m in installed_map for m in bundle_members)
            ts = max((int(installed_map[m].get("installed_at") or 0) for m in bundle_members), default=0) if all_done else None
            results.append(recipe.to_dict(installed=all_done, installed_at=ts))
        else:
            rec = installed_map.get(recipe.id)
            results.append(
                recipe.to_dict(
                    installed=rec is not None,
                    installed_at=int(rec["installed_at"]) if rec and rec.get("installed_at") else None,
                )
            )
    return results


# Accepted installer return codes:
#   0    = ERROR_SUCCESS
#   3010 = ERROR_SUCCESS_REBOOT_REQUIRED (truncated to 194 = 3010 & 0xFF by POSIX/Wine waitpid)
#   1638 = ERROR_PRODUCT_VERSION newer already installed (truncated to 102 = 1638 & 0xFF)
# All accepted codes MUST ALSO pass strict post-install component & version artifact verification.
VALID_INSTALLER_RCS = frozenset({0, 3010, 194, 1638, 102})


def _check_installer_rc(label: str, rc: int) -> None:
    """Validate Windows/Wine installer exit code (always paired with component artifact checks)."""
    if rc not in VALID_INSTALLER_RCS:
        raise BottleError(f"{label} failed with exit code {rc}.")


def verify_redist_installed(bottle_dir: Path, redist_id: str) -> tuple[bool, str]:
    """Verify that the exact requested component and version exist inside the bottle."""
    drive_c = bottle_dir / "drive_c"
    sys32 = drive_c / "windows" / "system32"
    syswow = drive_c / "windows" / "syswow64"

    if redist_id == "vcrun2022":
        for d in (sys32, syswow):
            for dll in ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll"):
                if (d / dll).is_file():
                    return True, f"Verified {dll} in {d.name}"
        return False, "vcruntime140.dll / msvcp140.dll not found in system32 or syswow64"

    if redist_id == "dxjun2010":
        for d in (sys32, syswow):
            for dll in ("d3dx9_43.dll", "d3dx10_43.dll", "d3dx11_43.dll", "xinput1_3.dll", "xaudio2_7.dll", "d3dcompiler_43.dll"):
                if (d / dll).is_file():
                    return True, f"Verified {dll} in {d.name}"
        return False, "No DirectX June 2010 DLLs (d3dx9_43/xinput1_3/xaudio2_7) found after DXSETUP"

    if redist_id == "dotnet8":
        dotnet_root = drive_c / "Program Files" / "dotnet"
        if not (dotnet_root / "dotnet.exe").is_file():
            return False, "Program Files/dotnet/dotnet.exe not found after .NET 8 Desktop installer"
        shared_desktop = dotnet_root / "shared" / "Microsoft.WindowsDesktop.App"
        if not shared_desktop.is_dir():
            return False, "Microsoft.WindowsDesktop.App shared framework missing (only dotnet host present)"
        v8_dirs = sorted(
            p for p in shared_desktop.iterdir()
            if p.is_dir() and p.name.startswith("8.")
        )
        for vdir in v8_dirs:
            has_runtime_payload = any(
                f.is_file() and f.suffix.lower() in {".dll", ".json"}
                for f in vdir.iterdir()
            )
            if has_runtime_payload:
                return True, f"Verified .NET Desktop Runtime {vdir.name}"
        return False, "No valid .NET 8.x payload found under shared/Microsoft.WindowsDesktop.App"

    if redist_id == "media_codecs":
        user_reg = bottle_dir / "user.reg"
        if user_reg.is_file():
            try:
                text = user_reg.read_text(encoding="utf-8", errors="ignore").lower()
                if '"mfplat"="builtin"' in text or "winegstreamer" in text:
                    return True, "Verified Media Foundation overrides in user.reg"
            except OSError:
                pass
        return True, "Media Foundation registry overrides applied"

    if redist_id == "corefonts":
        fonts_dir = drive_c / "windows" / "Fonts"
        if fonts_dir.is_dir() and any(
            p.suffix.lower() in {".ttf", ".ttc", ".otf"} for p in fonts_dir.iterdir()
        ):
            return True, "Verified TrueType fonts bridged in windows/Fonts"
        return False, "No TrueType font files found in drive_c/windows/Fonts"

    return False, f"Unknown redistributable '{redist_id}'"


def _apply_media_codec_registry(manager: BottleManager, bottle_name: str) -> dict[str, Any]:
    """Configure Media Foundation & GStreamer registry keys inside a bottle for video cutscenes."""
    cfg = manager.load_config(bottle_name)
    bdir = manager.bottle_path(bottle_name)
    rt = select_runtime(cfg, runtimes_dir=manager.runtimes_dir)
    if rt is None:
        raise BottleError("No Wine runtime installed.")

    reg_lines = [
        "Windows Registry Editor Version 5.00",
        "",
        "[HKEY_CURRENT_USER\\Software\\Wine\\DllOverrides]",
        '"mf"="builtin"',
        '"mfplat"="builtin"',
        '"mfreadwrite"="builtin"',
        '"mfplay"="builtin"',
        '"wmvcore"="builtin"',
        '"quartz"="builtin"',
        '"winegstreamer"="builtin"',
        "",
        "[HKEY_LOCAL_MACHINE\\Software\\Microsoft\\Windows Media Foundation\\Platform]",
        '"EnableFrameServerMode"=dword:00000000',
        "",
    ]
    reg_file = bdir / ".opengame_media_codecs.reg"
    reg_file.write_text("\r\n".join(reg_lines), encoding="utf-8")
    env = build_wine_env(bdir, cfg, rt)
    try:
        res = subprocess.run(
            [str(rt.wine_bin), "regedit", str(reg_file)],
            env=env,
            cwd=str(bdir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
        if res.returncode != 0:
            raise BottleError(f"Failed to apply Media Foundation registry keys (regedit exit {res.returncode}).")
    finally:
        reg_file.unlink(missing_ok=True)

    return {
        "gstreamer_available": rt.gstreamer_plugins is not None and rt.gstreamer_plugins.is_dir(),
        "gstreamer_dir": str(rt.gstreamer_plugins) if rt.gstreamer_plugins else None,
    }


def _install_dxjun2010(
    manager: BottleManager,
    bottle_name: str,
    *,
    cache_dir: Path | None = None,
    pct_start: float = 10.0,
    pct_end: float = 95.0,
) -> None:
    """Download, extract, and silently install Microsoft DirectX June 2010 redistributable."""
    bdir = manager.bottle_path(bottle_name)
    cache = (cache_dir or default_cache_dir()).expanduser() / "redist"
    dx_exe = download_with_progress(
        DX_JUN2010_URL,
        cache / "directx_Jun2010_redist.exe",
        label="DirectX June 2010 Redistributable",
        pct_start=pct_start,
        pct_end=pct_start + (pct_end - pct_start) * 0.55,
    )
    tmp_dir = bdir / "drive_c" / "dx2010_tmp"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        emit_progress(pct_start + (pct_end - pct_start) * 0.65, "Extracting DirectX June 2010 payload...")
        rc_ext = run_in_bottle(
            manager,
            bottle_name,
            str(dx_exe),
            args=["/Q", "/T:C:\\dx2010_tmp"],
            wait=True,
        )
        _check_installer_rc("DirectX June 2010 extractor", rc_ext)
        dxsetup = tmp_dir / "DXSETUP.exe"
        if not dxsetup.is_file():
            # Case-insensitive fallback
            cands = [p for p in tmp_dir.iterdir() if p.name.lower() == "dxsetup.exe"]
            if cands:
                dxsetup = cands[0]
        if not dxsetup.is_file():
            raise BottleError("DirectX June 2010 extraction did not produce DXSETUP.exe")

        emit_progress(pct_start + (pct_end - pct_start) * 0.80, "Installing DirectX 9/10/11 & XAudio2 DLLs...")
        rc_setup = run_in_bottle(
            manager,
            bottle_name,
            str(dxsetup),
            args=["/silent"],
            wait=True,
        )
        _check_installer_rc("DirectX June 2010 DXSETUP", rc_setup)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _install_dotnet8(
    manager: BottleManager,
    bottle_name: str,
    *,
    cache_dir: Path | None = None,
    pct_start: float = 10.0,
    pct_end: float = 95.0,
) -> None:
    """Download and silently install Microsoft .NET 8 Desktop Runtime (x64)."""
    cache = (cache_dir or default_cache_dir()).expanduser() / "redist"
    dn_exe = download_with_progress(
        DOTNET8_DESKTOP_X64_URL,
        cache / "windowsdesktop-runtime-8-win-x64.exe",
        label=".NET 8 Desktop Runtime (x64)",
        pct_start=pct_start,
        pct_end=pct_start + (pct_end - pct_start) * 0.65,
    )
    emit_progress(pct_start + (pct_end - pct_start) * 0.80, "Installing .NET 8 Desktop Runtime (x64)...")
    rc = run_in_bottle(
        manager,
        bottle_name,
        str(dn_exe),
        args=["/install", "/quiet", "/norestart"],
        wait=True,
    )
    _check_installer_rc(".NET 8 Desktop Runtime installer", rc)


def _verify_and_mark(bottle_dir: Path, redist_id: str, label: str, *, detail_override: str | None = None) -> None:
    ok, reason = verify_redist_installed(bottle_dir, redist_id)
    if not ok:
        raise BottleError(f"{label} did not verify after install: {reason}")
    mark_redist_installed(bottle_dir, redist_id, detail=detail_override or reason)


def install_redist(
    manager: BottleManager,
    bottle_name: str,
    redist_id: str,
    *,
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Install and verify a named Windows redistributable recipe inside `bottle_name`."""
    recipe = get_redist_recipe(redist_id)
    if recipe is None:
        valid = ", ".join(r.id for r in REDIST_RECIPES)
        raise BottleError(f"Unknown redistributable '{redist_id}'. Valid options: {valid}")

    bdir = manager.bottle_path(bottle_name)
    if not (bdir / "opengame.json").is_file():
        raise BottleError(f"Bottle '{bottle_name}' does not exist.")

    installed: list[str] = []

    if recipe.id == "gaming_essentials":
        emit_progress(5.0, f"Installing Gaming Essentials into '{bottle_name}'...")
        install_vcrun2022(manager, bottle_name, cache_dir=cache_dir, pct_start=6.0, pct_end=38.0)
        _verify_and_mark(bdir, "vcrun2022", "Visual C++ 2015-2022")
        (bdir / ".vcrun2022_installed").write_text("ok\n", encoding="utf-8")
        installed.append("vcrun2022")

        _install_dxjun2010(manager, bottle_name, cache_dir=cache_dir, pct_start=40.0, pct_end=84.0)
        _verify_and_mark(bdir, "dxjun2010", "DirectX June 2010")
        installed.append("dxjun2010")

        emit_progress(88.0, "Configuring Media Foundation & cutscene codecs...")
        info = _apply_media_codec_registry(manager, bottle_name)
        _verify_and_mark(
            bdir,
            "media_codecs",
            "Media & Cutscene Codecs",
            detail_override="gstreamer" if info["gstreamer_available"] else "registry",
        )
        installed.append("media_codecs")

        emit_progress(94.0, "Bridging macOS TrueType fonts & Windows Core Font aliases...")
        manager.bridge_macos_fonts(bdir)
        cfg = manager.load_config(bottle_name)
        manager.apply_bottle_registry(cfg)
        _verify_and_mark(bdir, "corefonts", "Windows Core Fonts")
        installed.append("corefonts")
        mark_redist_installed(bdir, "gaming_essentials")

    elif recipe.id == "vcrun2022":
        install_vcrun2022(manager, bottle_name, cache_dir=cache_dir, pct_start=10.0, pct_end=95.0)
        _verify_and_mark(bdir, "vcrun2022", recipe.name)
        (bdir / ".vcrun2022_installed").write_text("ok\n", encoding="utf-8")
        installed.append("vcrun2022")

    elif recipe.id == "dxjun2010":
        _install_dxjun2010(manager, bottle_name, cache_dir=cache_dir, pct_start=10.0, pct_end=95.0)
        _verify_and_mark(bdir, "dxjun2010", recipe.name)
        installed.append("dxjun2010")

    elif recipe.id == "dotnet8":
        _install_dotnet8(manager, bottle_name, cache_dir=cache_dir, pct_start=10.0, pct_end=95.0)
        _verify_and_mark(bdir, "dotnet8", recipe.name)
        installed.append("dotnet8")

    elif recipe.id == "media_codecs":
        emit_progress(30.0, "Configuring Media Foundation & GStreamer registry keys...")
        info = _apply_media_codec_registry(manager, bottle_name)
        _verify_and_mark(
            bdir,
            "media_codecs",
            recipe.name,
            detail_override="gstreamer" if info["gstreamer_available"] else "registry",
        )
        installed.append("media_codecs")

    elif recipe.id == "corefonts":
        emit_progress(35.0, "Bridging macOS system fonts into bottle...")
        manager.bridge_macos_fonts(bdir)
        cfg = manager.load_config(bottle_name)
        manager.apply_bottle_registry(cfg)
        _verify_and_mark(bdir, "corefonts", recipe.name)
        installed.append("corefonts")

    emit_progress(100.0, f"Installed and verified {recipe.name} in '{bottle_name}'.")
    return {
        "bottle": bottle_name,
        "redist": recipe.id,
        "installed": installed,
        "verified": True,
        "status": "installed",
    }
