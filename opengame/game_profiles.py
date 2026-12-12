"""3-Layer Open-Source Per-Game Compatibility Engine for OpenGame.

Layer 1 — Zero-config PE32/PE32+ & Engine Fingerprinting (< 5 ms via file seeks):
  - Inspects PE Machine architecture (x86 vs x64), PE Import & Delay-Import DLL tables
    (including companion UnityPlayer.dll or Unreal *-Win64-Shipping.exe), UE5 IoStore
    containers (.ucas/.utoc), D3D12Core/DirectStorage DLLs, and Unity boot.config to
    automatically pick the optimal translation backend (D3DMetal, DXMT, or DXVK).
  - Auto-detects popular mod loaders & proxy DLLs next to the executable (BepInEx
    winhttp.dll, MelonLoader version.dll, REFramework/Seamless Co-op dinput8.dll,
    xinput1_3.dll, dsound.dll) and injects the required WINEDLLOVERRIDES.
  - Auto-shims embedded Chromium/CEF helper binaries inside game directories.

Layer 2 — Curated Open-Source Game Profile Database + Community JSON Profiles:
  - Clean, 100% original open-source compatibility rules keyed by executable name,
    Epic AppName, or path keywords, plus user/community drop-in JSON profiles from
    `~/Library/Application Support/OpenGame/profiles/*.json`.

Layer 3 — Per-Game User Overrides (`<bottle>/game_overrides.json`):
  - Per-executable overrides editable via the macOS `Game Settings…` sheet or CLI
    without mutating the bottle's global `opengame.json`.
"""

from __future__ import annotations

import dataclasses
import json
import os
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opengame.models import BottleConfig, GraphicsBackend
from opengame.runtime import default_app_support_dir

GAME_OVERRIDES_FILENAME = "game_overrides.json"

STORE_AND_SYSTEM_EXES = frozenset(
    {
        "steam.exe",
        "steamservice.exe",
        "steamwebhelper.exe",
        "epicgameslauncher.exe",
        "epicwebhelper.exe",
        "unrealcefsubprocess.exe",
        "galaxyclient.exe",
        "galaxyclient helper.exe",
        "galaxycommunication.exe",
        "battle.net.exe",
        "battle.net launcher.exe",
        "agent.exe",
        "eadesktop.exe",
        "ealauncher.exe",
        "eabackgroundservice.exe",
        "link2ea.exe",
        "ubisoftconnect.exe",
        "upc.exe",
        "uplaywebcore.exe",
        "socialclubhelper.exe",
        "winecfg",
        "winecfg.exe",
        "regedit",
        "regedit.exe",
        "explorer",
        "explorer.exe",
        "cmd",
        "cmd.exe",
        "taskmgr",
        "taskmgr.exe",
        "msiexec",
        "msiexec.exe",
        "uninstaller",
        "uninstaller.exe",
        "wineboot",
        "wineboot.exe",
        "dxdiag",
        "dxdiag.exe",
        "control",
        "control.exe",
        "notepad",
        "notepad.exe",
    }
)

EMBEDDED_CEF_HELPER_NAMES = frozenset(
    {
        "cefprocess.exe",
        "cef_helper.exe",
        "cefsubprocess.exe",
        "unrealcefsubprocess.exe",
        "zfgamebrowser.exe",
        "browser_helper.exe",
    }
)


@dataclass
class GameProfileRule:
    """Static or community compatibility rule for a known PC title."""

    title: str
    exes: tuple[str, ...] = ()
    epic_app_names: tuple[str, ...] = ()
    path_keywords: tuple[str, ...] = ()
    graphics_backend: GraphicsBackend | None = None
    extra_args: tuple[str, ...] = ()
    advertise_avx: bool | None = None
    metal_hud: bool | None = None
    enable_dlss: bool | None = None
    dll_overrides: dict[str, str] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)
    notes: str = ""


# Clean, original open-source compatibility rules informed by public engine behavior on Apple Silicon.
BUILTIN_GAME_PROFILES: tuple[GameProfileRule, ...] = (
    # --- DirectX 12 / Apple D3DMetal flagship titles ---
    GameProfileRule("Elden Ring", exes=("eldenring.exe", "start_protected_game.exe"), path_keywords=("elden ring",), graphics_backend=GraphicsBackend.D3DMETAL, notes="DX12 title; D3DMetal delivers full shader & compute support"),
    GameProfileRule("Elden Ring Nightreign", exes=("nightreign.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="DX12 FromSoftware engine → D3DMetal"),
    GameProfileRule("Armored Core VI", exes=("armoredcore6.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="DX12 FromSoftware engine → D3DMetal"),
    GameProfileRule("Cyberpunk 2077", exes=("cyberpunk2077.exe",), graphics_backend=GraphicsBackend.D3DMETAL, enable_dlss=True, notes="REDengine 4 DX12 → D3DMetal + MetalFX upscaling"),
    GameProfileRule("Hogwarts Legacy", exes=("hogwartslegacy.exe",), graphics_backend=GraphicsBackend.D3DMETAL, enable_dlss=True, notes="UE4 DX12 → D3DMetal + MetalFX upscaling"),
    GameProfileRule("Black Myth: Wukong", exes=("b1-win64-shipping.exe",), graphics_backend=GraphicsBackend.D3DMETAL, enable_dlss=True, extra_args=("-nohmd",), notes="Unreal Engine 5 DX12 → D3DMetal + MetalFX"),
    GameProfileRule("Baldur's Gate 3 (DX11)", exes=("bg3_dx11.exe",), graphics_backend=GraphicsBackend.DXMT, notes="DirectX 11 binary → high-FPS DXMT Metal"),
    GameProfileRule("Baldur's Gate 3", exes=("bg3.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="Vulkan/DX12 launcher path → D3DMetal + MoltenVK"),
    GameProfileRule("Red Dead Redemption 2", exes=("rdr2.exe",), graphics_backend=GraphicsBackend.D3DMETAL, enable_dlss=True, notes="RAGE DX12/Vulkan → D3DMetal + MetalFX"),
    GameProfileRule("Grand Theft Auto V Enhanced", exes=("gta5_enhanced.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="RAGE DX12 Enhanced → D3DMetal"),
    GameProfileRule("Ghost of Tsushima", exes=("ghostoftsushima.exe",), graphics_backend=GraphicsBackend.D3DMETAL, advertise_avx=True, enable_dlss=True, notes="DX12 + F16C/AVX → D3DMetal + MetalFX"),
    GameProfileRule("God of War", exes=("gow.exe",), graphics_backend=GraphicsBackend.D3DMETAL, enable_dlss=True, notes="DX12 → D3DMetal + MetalFX"),
    GameProfileRule("God of War Ragnarök", exes=("gowr.exe",), graphics_backend=GraphicsBackend.D3DMETAL, advertise_avx=True, enable_dlss=True, notes="DX12 + AVX → D3DMetal + MetalFX"),
    GameProfileRule("Horizon Zero Dawn", exes=("horizonzerodawn.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="Decima DX12 → D3DMetal"),
    GameProfileRule("Horizon Forbidden West", exes=("horizonforbiddenwest.exe",), graphics_backend=GraphicsBackend.D3DMETAL, advertise_avx=True, notes="Decima DX12 → D3DMetal"),
    GameProfileRule("Marvel's Spider-Man Remastered", exes=("spider-man.exe",), graphics_backend=GraphicsBackend.D3DMETAL, enable_dlss=True, notes="Insomniac DX12 → D3DMetal + MetalFX"),
    GameProfileRule("Marvel's Spider-Man: Miles Morales", exes=("milesmorales.exe",), graphics_backend=GraphicsBackend.D3DMETAL, enable_dlss=True, notes="Insomniac DX12 → D3DMetal + MetalFX"),
    GameProfileRule("Ratchet & Clank: Rift Apart", exes=("riftapart.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="Insomniac DX12 → D3DMetal"),
    GameProfileRule("Death Stranding", exes=("ds.exe",), path_keywords=("death stranding",), graphics_backend=GraphicsBackend.D3DMETAL, notes="Decima DX12 → D3DMetal"),
    GameProfileRule("Alan Wake 2", exes=("alanwake2.exe",), graphics_backend=GraphicsBackend.D3DMETAL, advertise_avx=True, enable_dlss=True, notes="Northlight DX12 → D3DMetal + MetalFX"),
    GameProfileRule("Control (DX12)", exes=("control_dx12.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="Northlight DX12 → D3DMetal"),
    GameProfileRule("Control (DX11)", exes=("control_dx11.exe",), graphics_backend=GraphicsBackend.DXMT, notes="Northlight DX11 → DXMT"),
    GameProfileRule("Starfield", exes=("starfield.exe",), graphics_backend=GraphicsBackend.D3DMETAL, advertise_avx=True, notes="Creation Engine 2 DX12 → D3DMetal"),
    GameProfileRule("Silent Hill 2", exes=("shproto-win64-shipping.exe",), graphics_backend=GraphicsBackend.D3DMETAL, enable_dlss=True, extra_args=("-nohmd",), notes="UE5 DX12 → D3DMetal + MetalFX"),
    GameProfileRule("Palworld", exes=("palworld-win64-shipping.exe",), graphics_backend=GraphicsBackend.D3DMETAL, extra_args=("-nohmd",), notes="UE5 → D3DMetal"),
    GameProfileRule("Satisfactory", exes=("factorygame-win64-shipping.exe", "factorygamesteam-win64-shipping.exe", "factorygameegs-win64-shipping.exe"), graphics_backend=GraphicsBackend.D3DMETAL, extra_args=("-nohmd",), notes="UE5 DX12 → D3DMetal"),
    GameProfileRule("Marvel Rivals", exes=("marvel-win64-shipping.exe",), graphics_backend=GraphicsBackend.D3DMETAL, extra_args=("-nohmd",), notes="UE5 DX12 → D3DMetal"),
    GameProfileRule("Monster Hunter: World", exes=("monsterhunterworld.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="MT Framework DX12/DX11 → D3DMetal"),
    GameProfileRule("Monster Hunter Rise", exes=("monsterhunterrise.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="RE Engine DX12 → D3DMetal"),
    GameProfileRule("Resident Evil 4", exes=("re4.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="RE Engine DX12 → D3DMetal"),
    GameProfileRule("Resident Evil Village", exes=("re8.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="RE Engine DX12 → D3DMetal"),
    GameProfileRule("Resident Evil 2", exes=("re2.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="RE Engine DX12/DX11 → D3DMetal"),
    GameProfileRule("Resident Evil 3", exes=("re3.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="RE Engine DX12/DX11 → D3DMetal"),
    GameProfileRule("Devil May Cry 5", exes=("dmc5.exe", "devilmaycry5.exe"), graphics_backend=GraphicsBackend.DXMT, notes="RE Engine DX11 → DXMT"),
    GameProfileRule("Street Fighter 6", exes=("streetfighter6.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="RE Engine DX12 → D3DMetal"),
    GameProfileRule("Tekken 8", exes=("polar-win64-shipping.exe",), graphics_backend=GraphicsBackend.D3DMETAL, extra_args=("-nohmd",), notes="UE5 DX12 → D3DMetal"),
    GameProfileRule("HITMAN World of Assassination", exes=("hitman3.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="Glacier 2 DX12 → D3DMetal"),
    GameProfileRule("Diablo IV", exes=("diablo iv.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="DX12 → D3DMetal"),
    GameProfileRule("Overwatch 2", exes=("overwatch.exe",), graphics_backend=GraphicsBackend.DXMT, notes="DX11 low-latency → DXMT Metal"),

    # --- DirectX 11 / DXMT Native Metal high-FPS titles ---
    GameProfileRule("Grand Theft Auto V", exes=("gta5.exe",), graphics_backend=GraphicsBackend.DXMT, notes="RAGE DX11 → high-FPS DXMT Metal"),
    GameProfileRule("The Witcher 3: Wild Hunt", exes=("witcher3.exe",), graphics_backend=GraphicsBackend.D3DMETAL, notes="REDengine DX12/DX11 Next-Gen → D3DMetal"),
    GameProfileRule("Sekiro: Shadows Die Twice", exes=("sekiro.exe",), graphics_backend=GraphicsBackend.DXMT, notes="DX11 FromSoftware engine → DXMT Metal"),
    GameProfileRule("Dark Souls III", exes=("darksoulsiii.exe",), graphics_backend=GraphicsBackend.DXMT, notes="DX11 FromSoftware engine → DXMT Metal"),
    GameProfileRule("Dark Souls: Remastered", exes=("darksoulsremastered.exe",), graphics_backend=GraphicsBackend.DXMT, notes="DX11 → DXMT Metal"),
    GameProfileRule("Skyrim Special Edition", exes=("skyrimse.exe", "skse64_loader.exe"), graphics_backend=GraphicsBackend.DXMT, notes="Creation Engine DX11 → DXMT Metal"),
    GameProfileRule("Fallout 4", exes=("fallout4.exe", "f4se_loader.exe"), graphics_backend=GraphicsBackend.DXMT, notes="Creation Engine DX11 → DXMT Metal"),
    GameProfileRule("Rocket League", exes=("rocketleague.exe",), graphics_backend=GraphicsBackend.DXMT, notes="DX11 competitive low-latency → DXMT Metal"),
    GameProfileRule("Among Us", exes=("among us.exe",), epic_app_names=("963137e4c29d4c79a81323b8fab03a40",), graphics_backend=GraphicsBackend.DXMT, notes="Unity 64-bit DX11 → DXMT Metal"),
    GameProfileRule("Hollow Knight", exes=("hollow_knight.exe",), graphics_backend=GraphicsBackend.DXMT, notes="Unity DX11 → DXMT Metal"),
    GameProfileRule("Hades", exes=("hades.exe",), graphics_backend=GraphicsBackend.DXMT, notes="DX11/Vulkan → DXMT Metal"),
    GameProfileRule("Hades II", exes=("hades2.exe",), graphics_backend=GraphicsBackend.DXMT, notes="DX11/Vulkan → DXMT Metal"),
    GameProfileRule("Valheim", exes=("valheim.exe",), graphics_backend=GraphicsBackend.DXMT, notes="Unity DX11 → DXMT Metal"),
    GameProfileRule("Subnautica", exes=("subnautica.exe",), graphics_backend=GraphicsBackend.DXMT, notes="Unity DX11 → DXMT Metal"),
    GameProfileRule("Lethal Company", exes=("lethal company.exe",), graphics_backend=GraphicsBackend.DXMT, notes="Unity HDRP DX11 → DXMT Metal"),
    GameProfileRule("NieR:Automata", exes=("nierautomata.exe",), graphics_backend=GraphicsBackend.DXMT, notes="PlatinumEngine DX11 → DXMT Metal"),
    GameProfileRule("Stray", exes=("stray-win64-shipping.exe",), graphics_backend=GraphicsBackend.DXMT, extra_args=("-nohmd",), notes="UE4 DX11 → DXMT Metal"),
    GameProfileRule("It Takes Two", exes=("ittakestwo.exe",), graphics_backend=GraphicsBackend.DXMT, extra_args=("-nohmd",), notes="UE4 DX11 → DXMT Metal"),
    GameProfileRule("Persona 5 Royal", exes=("p5r.exe",), graphics_backend=GraphicsBackend.DXMT, notes="DX11 → DXMT Metal"),

    # --- AVX-quirk titles (crash under Rosetta AVX unless ROSETTA_ADVERTISE_AVX=0) ---
    GameProfileRule("Prey (2017)", exes=("prey.exe",), graphics_backend=GraphicsBackend.DXMT, advertise_avx=False, notes="CryEngine 5 requires ROSETTA_ADVERTISE_AVX=0 on Apple Silicon"),
    GameProfileRule("Kingdom Come: Deliverance", exes=("kingdomcome.exe",), graphics_backend=GraphicsBackend.DXMT, advertise_avx=False, notes="CryEngine requires ROSETTA_ADVERTISE_AVX=0"),

    # --- DirectX 9 / 32-bit titles (best served by DXVK / D9VK on MoltenVK) ---
    GameProfileRule("Grand Theft Auto IV", exes=("gtaiv.exe",), graphics_backend=GraphicsBackend.DXVK, notes="32-bit DX9 RAGE engine → DXVK"),
    GameProfileRule("Portal 2", exes=("portal2.exe",), graphics_backend=GraphicsBackend.DXVK, notes="Source DX9 → DXVK"),
    GameProfileRule("Left 4 Dead 2", exes=("left4dead2.exe",), graphics_backend=GraphicsBackend.DXVK, notes="Source DX9 → DXVK"),
    GameProfileRule("Half-Life 2", exes=("hl2.exe",), graphics_backend=GraphicsBackend.DXVK, notes="Source DX9 → DXVK"),
    GameProfileRule("Batman: Arkham City", exes=("batmanac.exe",), graphics_backend=GraphicsBackend.DXVK, notes="32-bit UE3 DX9/DX11 → DXVK"),
    GameProfileRule("BioShock Infinite", exes=("bioshockinfinite.exe",), graphics_backend=GraphicsBackend.DXVK, notes="32-bit UE3 → DXVK"),
    GameProfileRule("Dishonored", exes=("dishonored.exe",), graphics_backend=GraphicsBackend.DXVK, notes="32-bit UE3 DX9 → DXVK"),
    GameProfileRule("Fallout: New Vegas", exes=("falloutnv.exe", "nvse_loader.exe"), graphics_backend=GraphicsBackend.DXVK, notes="32-bit Gamebryo DX9 → DXVK"),
)


@dataclass
class PEFingerprint:
    """Fast static analysis result for a Windows game executable and its folder."""

    is_pe: bool = False
    arch: str = "x64"  # "x86" or "x64"
    engine: str = "Windows Native"
    imported_dlls: set[str] = field(default_factory=set)
    recommended_backend: GraphicsBackend = GraphicsBackend.DXMT
    reason: str = "64-bit game default → DXMT Metal"
    mod_dll_overrides: dict[str, str] = field(default_factory=dict)


@dataclass
class ResolvedGameProfile:
    """Merged launch configuration combining Layer 1 + Layer 2 + Layer 3."""

    exe_key: str
    exe_name: str
    is_store_or_system: bool
    source: str  # "custom" | "profile" | "auto" | "bottle"
    matched_title: str | None
    engine: str
    arch: str
    auto_backend: GraphicsBackend
    auto_reason: str
    effective_backend: GraphicsBackend
    extra_args: list[str] = field(default_factory=list)
    advertise_avx: bool | None = None
    metal_hud: bool | None = None
    enable_dlss: bool | None = None
    dll_overrides: dict[str, str] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)
    user_override: dict[str, Any] | None = None
    anticheat_status: str = "clear"
    anticheat_badge: str = ""
    anticheat_engines: list[str] = field(default_factory=list)
    anticheat_summary: str = ""
    gameplay_status: str = "untested"
    mac_rating: str = "Untested"
    cloud_alternative: str | None = None

    def badge_label(self) -> str:
        if self.is_store_or_system and self.source == "bottle":
            return ""
        names = {
            GraphicsBackend.D3DMETAL: "D3DMetal",
            GraphicsBackend.DXMT: "DXMT",
            GraphicsBackend.DXVK: "DXVK",
            GraphicsBackend.WINED3D: "WineD3D",
            GraphicsBackend.AUTO: "Auto",
        }
        b = names.get(self.effective_backend, self.effective_backend.value.upper())
        if self.source == "custom":
            return f"{b} • Custom"
        return b

    def to_dict(self) -> dict[str, Any]:
        return {
            "exe_key": self.exe_key,
            "exe_name": self.exe_name,
            "is_store_or_system": self.is_store_or_system,
            "source": self.source,
            "matched_title": self.matched_title,
            "engine": self.engine,
            "arch": self.arch,
            "auto_backend": self.auto_backend.value,
            "auto_reason": self.auto_reason,
            "effective_backend": self.effective_backend.value,
            "badge": self.badge_label(),
            "extra_args": list(self.extra_args),
            "advertise_avx": self.advertise_avx,
            "metal_hud": self.metal_hud,
            "enable_dlss": self.enable_dlss,
            "dll_overrides": dict(self.dll_overrides),
            "env": dict(self.env),
            "user_override": self.user_override,
            "anticheat_status": self.anticheat_status,
            "anticheat_badge": self.anticheat_badge,
            "anticheat_engines": list(self.anticheat_engines),
            "anticheat_summary": self.anticheat_summary,
            "gameplay_status": self.gameplay_status,
            "mac_rating": self.mac_rating,
            "cloud_alternative": self.cloud_alternative,
        }


def community_profiles_dir(app_support_dir: Path | None = None) -> Path:
    base = app_support_dir or default_app_support_dir()
    return base / "profiles"


def is_store_or_system_exe(exe_path: Path | str) -> bool:
    raw = str(exe_path).replace("\\", "/")
    low_name = os.path.basename(raw).lower()
    if low_name in STORE_AND_SYSTEM_EXES:
        return True
    low_path = raw.lower()
    if "/rockstar games/launcher/" in low_path or "/rockstar games/social club/" in low_path:
        return True
    return False


def _rva_to_file_offset(sections: list[tuple[int, int, int, int]], rva: int) -> int | None:
    if rva <= 0:
        return None
    for virt_addr, virt_size, raw_ptr, raw_size in sections:
        span = max(virt_size, raw_size)
        if span > 0 and virt_addr <= rva < virt_addr + span:
            off = raw_ptr + (rva - virt_addr)
            if off >= 0:
                return off
    return None


def _read_cstring_at(fh: Any, offset: int, max_len: int = 96) -> str | None:
    try:
        fh.seek(offset)
        chunk = fh.read(max_len)
    except OSError:
        return None
    if not chunk:
        return None
    nul = chunk.find(b"\x00")
    raw = chunk[:nul] if nul != -1 else chunk
    if not raw:
        return None
    try:
        text = raw.decode("ascii", errors="ignore").strip()
    except Exception:
        return None
    return text.lower() if text else None


def parse_pe_info(pe_path: Path) -> tuple[str | None, set[str]]:
    """Read PE architecture ('x86'/'x64') and imported DLL names in < 1 ms via seeks."""
    imports: set[str] = set()
    try:
        with pe_path.open("rb") as fh:
            dos = fh.read(0x40)
            if len(dos) < 0x40 or dos[:2] != b"MZ":
                return None, imports
            pe_off = struct.unpack_from("<I", dos, 0x3C)[0]
            fh.seek(pe_off)
            coff = fh.read(24)
            if len(coff) < 24 or coff[:4] != b"PE\x00\x00":
                return None, imports

            machine = struct.unpack_from("<H", coff, 4)[0]
            num_sections = struct.unpack_from("<H", coff, 6)[0]
            opt_hdr_size = struct.unpack_from("<H", coff, 20)[0]
            arch = "x86" if machine == 0x014C else "x64"

            opt = fh.read(opt_hdr_size)
            if len(opt) < 2:
                return arch, imports
            magic = struct.unpack_from("<H", opt, 0)[0]
            dd_base = 112 if magic == 0x20B else 96
            num_rva_off = 108 if magic == 0x20B else 92
            num_dd = (
                struct.unpack_from("<I", opt, num_rva_off)[0]
                if len(opt) >= num_rva_off + 4
                else 0
            )

            sec_raw = fh.read(min(num_sections, 96) * 40)
            sections: list[tuple[int, int, int, int]] = []
            for i in range(min(num_sections, 96)):
                base = i * 40
                if base + 40 > len(sec_raw):
                    break
                virt_size, virt_addr, raw_size, raw_ptr = struct.unpack_from(
                    "<IIII", sec_raw, base + 8
                )
                sections.append((virt_addr, virt_size, raw_ptr, raw_size))

            # Standard Import Directory (index 1, 20-byte descriptors, Name RVA at +12)
            if num_dd >= 2 and len(opt) >= dd_base + 16:
                imp_rva, imp_size = struct.unpack_from("<II", opt, dd_base + 8)
                imp_off = _rva_to_file_offset(sections, imp_rva)
                if imp_off is not None and imp_size >= 20:
                    fh.seek(imp_off)
                    desc_bytes = fh.read(min(imp_size, 256 * 20))
                    name_rvas: list[int] = []
                    for pos in range(0, len(desc_bytes) - 19, 20):
                        oft, tds, fc, name_rva, ft = struct.unpack_from("<IIIII", desc_bytes, pos)
                        if oft == 0 and name_rva == 0 and ft == 0:
                            break
                        if name_rva:
                            name_rvas.append(name_rva)
                    for nrva in name_rvas[:128]:
                        noff = _rva_to_file_offset(sections, nrva)
                        if noff is not None:
                            dll = _read_cstring_at(fh, noff)
                            if dll and dll.endswith(".dll"):
                                imports.add(dll)

            # Delay-Load Import Directory (index 13, 32-byte descriptors, DllNameRVA at +4)
            if num_dd >= 14 and len(opt) >= dd_base + 14 * 8:
                dimp_rva, dimp_size = struct.unpack_from("<II", opt, dd_base + 13 * 8)
                dimp_off = _rva_to_file_offset(sections, dimp_rva)
                if dimp_off is not None and dimp_size >= 32:
                    fh.seek(dimp_off)
                    ddesc = fh.read(min(dimp_size, 128 * 32))
                    dname_rvas: list[int] = []
                    for pos in range(0, len(ddesc) - 31, 32):
                        attrs, dll_rva, mod_h, iat_rva = struct.unpack_from("<IIII", ddesc, pos)
                        if dll_rva == 0 and iat_rva == 0:
                            break
                        if dll_rva:
                            dname_rvas.append(dll_rva)
                    for nrva in dname_rvas[:64]:
                        noff = _rva_to_file_offset(sections, nrva)
                        if noff is not None:
                            dll = _read_cstring_at(fh, noff)
                            if dll and dll.endswith(".dll"):
                                imports.add(dll)

            return arch, imports
    except OSError:
        return None, imports


def _find_unreal_shipping_exe(exe_path: Path) -> Path | None:
    """If `exe_path` is a small Unreal root bootstrapper, locate its *-Shipping.exe."""
    parent = exe_path.parent
    if exe_path.name.lower().endswith("-shipping.exe"):
        return None
    if not (parent / "Engine").is_dir():
        return None
    for sub in sorted(parent.iterdir()):
        if not sub.is_dir() or sub.name.lower() == "engine":
            continue
        win64 = sub / "Binaries" / "Win64"
        if win64.is_dir():
            for cand in sorted(win64.glob("*-Shipping.exe")):
                return cand
    return None


def _has_ue5_iostore_or_d3d12_files(game_dir: Path) -> tuple[bool, bool]:
    """Return `(has_ue5_iostore, has_d3d12_sidecar)` by quick shallow checks."""
    has_ue5 = False
    has_d3d12 = False
    d3d12_markers = {
        "d3d12core.dll",
        "dstorage.dll",
        "dstoragecore.dll",
        "amd_fidelityfx_dx12.dll",
        "sl.interposer.dll",
    }
    try:
        for entry in game_dir.iterdir():
            low = entry.name.lower()
            if low in d3d12_markers:
                has_d3d12 = True
            elif low == "d3d12" and entry.is_dir():
                if (entry / "D3D12Core.dll").is_file() or (entry / "d3d12core.dll").is_file():
                    has_d3d12 = True
    except OSError:
        pass

    # Check Unreal Paks folder up to 2 levels up if inside Binaries/Win64
    roots = [game_dir]
    if game_dir.name.lower() in ("win64", "x64") and game_dir.parent.name.lower() == "binaries":
        roots.append(game_dir.parent.parent)
        if game_dir.parent.parent.parent != game_dir.parent.parent:
            roots.append(game_dir.parent.parent.parent)

    for root in roots:
        paks = root / "Content" / "Paks"
        if paks.is_dir():
            try:
                for f in paks.iterdir():
                    if f.suffix.lower() in (".ucas", ".utoc"):
                        has_ue5 = True
                        break
            except OSError:
                pass
        d3d12_sub = root / "D3D12"
        if d3d12_sub.is_dir() and (
            (d3d12_sub / "D3D12Core.dll").is_file() or (d3d12_sub / "d3d12core.dll").is_file()
        ):
            has_d3d12 = True
    return has_ue5, has_d3d12


def fingerprint_executable(exe_path: Path) -> PEFingerprint:
    """Layer 1: Inspect PE headers, imports, engine files, and mod-loader DLLs (< 5 ms)."""
    fp = PEFingerprint()
    if not exe_path.is_file():
        return fp

    arch, imports = parse_pe_info(exe_path)
    if arch is None:
        return fp

    fp.is_pe = True
    fp.arch = arch
    parent = exe_path.parent

    # Inspect Unity companion runtime if present
    unity_dll = parent / "UnityPlayer.dll"
    data_dir = parent / f"{exe_path.stem}_Data"
    is_unity = unity_dll.is_file() or data_dir.is_dir() or "unityplayer.dll" in imports
    if unity_dll.is_file():
        _, u_imports = parse_pe_info(unity_dll)
        imports |= u_imports

    # Inspect Unreal Engine Shipping binary if `exe_path` is a root launcher stub
    shipping_exe = _find_unreal_shipping_exe(exe_path)
    if shipping_exe is not None:
        s_arch, s_imports = parse_pe_info(shipping_exe)
        if s_arch:
            fp.arch = s_arch
        imports |= s_imports

    fp.imported_dlls = imports
    check_dir = shipping_exe.parent if shipping_exe is not None else parent
    has_ue5_iostore, has_d3d12_files = _has_ue5_iostore_or_d3d12_files(check_dir)

    is_unreal = (
        shipping_exe is not None
        or exe_path.name.lower().endswith("-shipping.exe")
        or (parent / "Engine").is_dir()
        or (
            parent.name.lower() == "win64"
            and parent.parent.name.lower() == "binaries"
        )
    )

    if is_unity:
        fp.engine = "Unity"
    elif has_ue5_iostore:
        fp.engine = "Unreal Engine 5"
    elif is_unreal:
        fp.engine = "Unreal Engine 4"
    elif (parent / "godot.pck").is_file() or any(p.suffix.lower() == ".pck" for p in parent.glob("*.pck")):
        fp.engine = "Godot"

    # Mod-loader & proxy DLL auto-detection next to target .exe
    for check_folder in ({parent, check_dir}):
        if (check_folder / "BepInEx").is_dir() and (check_folder / "winhttp.dll").is_file():
            fp.mod_dll_overrides["winhttp"] = "n,b"
        if (check_folder / "MelonLoader").is_dir() and (check_folder / "version.dll").is_file():
            fp.mod_dll_overrides["version"] = "n,b"
        if (check_folder / "dinput8.dll").is_file():
            fp.mod_dll_overrides["dinput8"] = "n,b"
        if (check_folder / "xinput1_3.dll").is_file():
            fp.mod_dll_overrides["xinput1_3"] = "n,b"
        if (check_folder / "dsound.dll").is_file():
            fp.mod_dll_overrides["dsound"] = "n,b"

    # Recommend optimal translation backend
    has_dx12 = (
        any(d in imports for d in ("d3d12.dll", "d3d12core.dll", "dstorage.dll"))
        or has_d3d12_files
        or has_ue5_iostore
    )
    has_dx11 = any(d in imports for d in ("d3d11.dll", "d3d10.dll", "d3d10_1.dll", "dxgi.dll"))
    has_dx9 = any(
        d == "d3d9.dll" or d == "d3d8.dll" or d.startswith("d3dx9")
        for d in imports
    )

    if fp.arch == "x86":
        fp.recommended_backend = GraphicsBackend.DXVK
        fp.reason = f"32-bit ({fp.engine}) executable → DXVK (Vulkan-on-Metal)"
    elif is_unity:
        # Unity Windows builds default to Direct3D 11 unless explicitly forced to D3D12 in boot.config
        unity_forced_dx12 = False
        boot_cfg = data_dir / "boot.config"
        if boot_cfg.is_file():
            try:
                btxt = boot_cfg.read_text(encoding="utf-8", errors="ignore").lower()
                if "d3d12" in btxt and "d3d11" not in btxt:
                    unity_forced_dx12 = True
            except OSError:
                pass
        if unity_forced_dx12 or (has_dx12 and not has_dx11 and "d3d11.dll" not in imports):
            fp.recommended_backend = GraphicsBackend.D3DMETAL
            fp.reason = "64-bit Unity (DirectX 12) → Apple D3DMetal"
        else:
            fp.recommended_backend = GraphicsBackend.DXMT
            fp.reason = "64-bit Unity (DirectX 11) → DXMT Metal"
    elif has_dx12:
        fp.recommended_backend = GraphicsBackend.D3DMETAL
        fp.reason = f"64-bit {fp.engine} (DirectX 12) → Apple D3DMetal"
    elif has_dx9 and not has_dx11:
        fp.recommended_backend = GraphicsBackend.DXVK
        fp.reason = f"64-bit {fp.engine} (DirectX 9) → DXVK"
    elif "vulkan-1.dll" in imports and not has_dx11:
        fp.recommended_backend = GraphicsBackend.DXMT
        fp.reason = f"64-bit {fp.engine} (Vulkan via MoltenVK + DXMT)"
    else:
        fp.recommended_backend = GraphicsBackend.DXMT
        fp.reason = f"64-bit {fp.engine} (DirectX 11) → DXMT Metal"

    return fp


def ensure_embedded_cef_shims(exe_path: Path) -> list[str]:
    """Scan up to 2 directory levels around `exe_path` for embedded CEF helpers and shim them."""
    if not exe_path.is_file() or is_store_or_system_exe(exe_path):
        return []
    parent = exe_path.parent
    candidates: list[Path] = []
    seen: set[Path] = set()
    try:
        for entry in parent.iterdir():
            if entry.is_file() and entry.name.lower() in EMBEDDED_CEF_HELPER_NAMES:
                resolved = entry.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    candidates.append(entry)
            elif entry.is_dir() and not entry.is_symlink():
                for sub in entry.iterdir():
                    if sub.is_file() and sub.name.lower() in EMBEDDED_CEF_HELPER_NAMES:
                        resolved = sub.resolve()
                        if resolved not in seen:
                            seen.add(resolved)
                            candidates.append(sub)
                    elif sub.is_dir() and not sub.is_symlink():
                        for sub2 in sub.iterdir():
                            if sub2.is_file() and sub2.name.lower() in EMBEDDED_CEF_HELPER_NAMES:
                                resolved = sub2.resolve()
                                if resolved not in seen:
                                    seen.add(resolved)
                                    candidates.append(sub2)
    except OSError:
        return []

    if not candidates:
        return []

    from opengame.cef_shim import install_shim_for_helper

    shimmed: list[str] = []
    for helper in candidates:
        if install_shim_for_helper(helper):
            shimmed.append(str(helper))
    return shimmed


def _parse_rule_dict(item: dict[str, Any]) -> GameProfileRule | None:
    title = str(item.get("title") or item.get("name") or "").strip()
    if not title:
        return None
    raw_exes = item.get("exes") or item.get("exe") or []
    if isinstance(raw_exes, str):
        raw_exes = [raw_exes]
    exes = tuple(str(e).strip().lower() for e in raw_exes if str(e).strip())

    raw_epic = item.get("epic_app_names") or item.get("epic_app_name") or []
    if isinstance(raw_epic, str):
        raw_epic = [raw_epic]
    epic_names = tuple(str(e).strip() for e in raw_epic if str(e).strip())

    raw_kw = item.get("path_keywords") or []
    if isinstance(raw_kw, str):
        raw_kw = [raw_kw]
    keywords = tuple(str(k).strip().lower() for k in raw_kw if str(k).strip())

    backend_str = str(item.get("graphics_backend") or item.get("backend") or "").strip().lower()
    backend: GraphicsBackend | None = None
    if backend_str in {b.value for b in GraphicsBackend} and backend_str != "auto":
        backend = GraphicsBackend(backend_str)

    raw_args = item.get("extra_args") or item.get("args") or []
    if isinstance(raw_args, str):
        raw_args = raw_args.split()
    extra_args = tuple(str(a) for a in raw_args if str(a))

    avx = item.get("advertise_avx") if isinstance(item.get("advertise_avx"), bool) else None
    hud = item.get("metal_hud") if isinstance(item.get("metal_hud"), bool) else None
    dlss = item.get("enable_dlss") if isinstance(item.get("enable_dlss"), bool) else None

    dll_ov = {
        str(k).strip(): str(v).strip()
        for k, v in dict(item.get("dll_overrides") or {}).items()
        if str(k).strip()
    }
    env_map = {
        str(k).strip(): str(v)
        for k, v in dict(item.get("env") or {}).items()
        if str(k).strip()
    }
    notes = str(item.get("notes") or "").strip()
    return GameProfileRule(
        title=title,
        exes=exes,
        epic_app_names=epic_names,
        path_keywords=keywords,
        graphics_backend=backend,
        extra_args=extra_args,
        advertise_avx=avx,
        metal_hud=hud,
        enable_dlss=dlss,
        dll_overrides=dll_ov,
        env=env_map,
        notes=notes,
    )


def load_community_profiles(profiles_dir: Path | None = None) -> list[GameProfileRule]:
    """Load user drop-in and cloud-synced JSON profiles (user files take priority over cloud)."""
    pdir = profiles_dir or community_profiles_dir()
    candidate_files: list[Path] = []
    if pdir.is_dir():
        user_files = sorted(j for j in pdir.glob("*.json") if j.name != "cloud_profiles.json")
        candidate_files.extend(user_files)
        cloud_file = pdir / "cloud_profiles.json"
        if cloud_file.is_file():
            candidate_files.append(cloud_file)
    # Bundled repository community seed acts as offline fallback when no explicit profiles_dir passed
    if profiles_dir is None:
        repo_seed = Path(__file__).resolve().parent.parent / "profiles" / "community_profiles.json"
        if repo_seed.is_file() and repo_seed not in candidate_files:
            candidate_files.append(repo_seed)

    rules: list[GameProfileRule] = []
    for jpath in candidate_files:
        try:
            payload = json.loads(jpath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        items: list[dict[str, Any]] = []
        if isinstance(payload, list):
            items = [x for x in payload if isinstance(x, dict)]
        elif isinstance(payload, dict):
            if isinstance(payload.get("profiles"), list):
                items = [x for x in payload["profiles"] if isinstance(x, dict)]
            else:
                items = [payload]
        for raw in items:
            parsed = _parse_rule_dict(raw)
            if parsed is not None:
                rules.append(parsed)
    return rules


def match_known_profile(
    exe_path: Path | str | None,
    *,
    epic_app_name: str | None = None,
    profiles_dir: Path | None = None,
) -> GameProfileRule | None:
    """Match community JSON profiles first (so community files can override built-ins), then built-ins."""
    raw_str = str(exe_path or "").replace("\\", "/")
    exe_low = os.path.basename(raw_str).lower()
    path_low = raw_str.lower()

    all_rules = [*load_community_profiles(profiles_dir), *BUILTIN_GAME_PROFILES]
    for rule in all_rules:
        if epic_app_name and epic_app_name in rule.epic_app_names:
            return rule
        if exe_low and exe_low in rule.exes:
            if rule.path_keywords and not any(kw in path_low for kw in rule.path_keywords):
                continue
            return rule
    return None


def normalize_exe_key(bottle_dir: Path, exe_path: Path | str) -> str:
    """Canonical per-bottle key for an executable path."""
    raw = str(exe_path).strip()
    p = Path(raw)
    try:
        rel = p.resolve().relative_to(bottle_dir.resolve())
        return str(rel).replace("\\", "/").lower()
    except Exception:
        return raw.replace("\\", "/").lower()


def load_game_overrides(bottle_dir: Path) -> dict[str, dict[str, Any]]:
    ov_file = bottle_dir / GAME_OVERRIDES_FILENAME
    if not ov_file.is_file():
        return {}
    try:
        data = json.loads(ov_file.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): dict(v) for k, v in data.items() if isinstance(v, dict)}
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def get_game_override(bottle_dir: Path, exe_path: Path | str) -> dict[str, Any] | None:
    overrides = load_game_overrides(bottle_dir)
    if not overrides:
        return None
    key = normalize_exe_key(bottle_dir, exe_path)
    if key in overrides:
        return overrides[key]
    base_low = os.path.basename(str(exe_path).replace("\\", "/")).lower()
    if base_low in overrides:
        return overrides[base_low]
    for k, v in overrides.items():
        if os.path.basename(k) == base_low and base_low:
            return v
    return None


def set_game_override(
    bottle_dir: Path,
    exe_path: Path | str,
    *,
    graphics_backend: str | None = None,
    extra_args: list[str] | None = None,
    advertise_avx: bool | None = None,
    metal_hud: bool | None = None,
    enable_dlss: bool | None = None,
    dll_overrides: dict[str, str] | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Persist a per-game override in `<bottle>/game_overrides.json`."""
    overrides = load_game_overrides(bottle_dir)
    key = normalize_exe_key(bottle_dir, exe_path)
    entry: dict[str, Any] = {}
    if graphics_backend and graphics_backend != "auto":
        GraphicsBackend(graphics_backend)  # validate
        entry["graphics_backend"] = graphics_backend
    if extra_args:
        entry["extra_args"] = [str(a) for a in extra_args if str(a)]
    if advertise_avx is not None:
        entry["advertise_avx"] = bool(advertise_avx)
    if metal_hud is not None:
        entry["metal_hud"] = bool(metal_hud)
    if enable_dlss is not None:
        entry["enable_dlss"] = bool(enable_dlss)
    if dll_overrides:
        entry["dll_overrides"] = {str(k): str(v) for k, v in dll_overrides.items() if str(k).strip()}
    if env:
        entry["env"] = {str(k): str(v) for k, v in env.items() if str(k).strip()}

    ov_file = bottle_dir / GAME_OVERRIDES_FILENAME
    if entry:
        overrides[key] = entry
    else:
        overrides.pop(key, None)

    if overrides:
        ov_file.write_text(json.dumps(overrides, indent=2) + "\n", encoding="utf-8")
    elif ov_file.exists():
        ov_file.unlink()
    return entry


def delete_game_override(bottle_dir: Path, exe_path: Path | str) -> bool:
    overrides = load_game_overrides(bottle_dir)
    if not overrides:
        return False
    key = normalize_exe_key(bottle_dir, exe_path)
    base_low = os.path.basename(str(exe_path).replace("\\", "/")).lower()
    removed = False
    for k in list(overrides.keys()):
        if k == key or k == base_low or (base_low and os.path.basename(k) == base_low):
            overrides.pop(k, None)
            removed = True
    ov_file = bottle_dir / GAME_OVERRIDES_FILENAME
    if overrides:
        ov_file.write_text(json.dumps(overrides, indent=2) + "\n", encoding="utf-8")
    elif ov_file.exists():
        ov_file.unlink()
    return removed


def resolve_game_profile(
    bottle_dir: Path,
    exe_path: Path | str,
    base_config: BottleConfig,
    *,
    epic_app_name: str | None = None,
    profiles_dir: Path | None = None,
) -> ResolvedGameProfile:
    """Merge Layer 1 (PE fingerprint) → Layer 2 (DB + community JSON) → Layer 3 (user override)."""
    raw_str = str(exe_path)
    exe_name = os.path.basename(raw_str.replace("\\", "/"))
    exe_key = normalize_exe_key(bottle_dir, exe_path)
    p = Path(raw_str)
    store_or_sys = is_store_or_system_exe(exe_path)

    user_ov = get_game_override(bottle_dir, exe_path)

    # Store launchers & Wine utilities keep their bottle settings unless user explicitly overrides
    if store_or_sys:
        bottle_backend = (
            GraphicsBackend.DXMT
            if base_config.graphics_backend == GraphicsBackend.AUTO
            else base_config.graphics_backend
        )
        res = ResolvedGameProfile(
            exe_key=exe_key,
            exe_name=exe_name,
            is_store_or_system=True,
            source="bottle",
            matched_title=None,
            engine="Platform Launcher / Utility",
            arch="x64",
            auto_backend=bottle_backend,
            auto_reason=f"Store / system binary uses bottle backend ({bottle_backend.value})",
            effective_backend=base_config.graphics_backend,
            user_override=user_ov,
        )
        if user_ov:
            _apply_user_override_to_resolved(res, user_ov)
        return res

    # Layer 1: PE & Engine Fingerprinting
    fp = fingerprint_executable(p) if p.is_file() else PEFingerprint()
    auto_backend = fp.recommended_backend
    auto_reason = fp.reason
    source = "auto"
    matched_title: str | None = None
    extra_args: list[str] = []
    advertise_avx: bool | None = None
    metal_hud: bool | None = None
    enable_dlss: bool | None = None
    dll_overrides: dict[str, str] = dict(fp.mod_dll_overrides)
    env_map: dict[str, str] = {}

    # Layer 2: Curated + Community JSON Game Profiles
    rule = match_known_profile(
        p if p.is_file() else exe_path,
        epic_app_name=epic_app_name,
        profiles_dir=profiles_dir,
    )
    if rule is not None:
        source = "profile"
        matched_title = rule.title
        if rule.graphics_backend is not None:
            auto_backend = rule.graphics_backend
        auto_reason = f"{rule.title}: {rule.notes}" if rule.notes else f"Matched profile: {rule.title}"
        extra_args.extend(rule.extra_args)
        if rule.advertise_avx is not None:
            advertise_avx = rule.advertise_avx
        if rule.metal_hud is not None:
            metal_hud = rule.metal_hud
        if rule.enable_dlss is not None:
            enable_dlss = rule.enable_dlss
        dll_overrides.update(rule.dll_overrides)
        env_map.update(rule.env)

    # Respect explicit manual bottle backend ONLY if user switched bottle away from default?
    # No: bottles like Steam default to D3DMETAL for Steam while games inside Steam (e.g. Unity DX11
    # or 32-bit Source DX9) need per-game D3DMetal/DXMT/DXVK automatically! Users can override any
    # individual game via Layer 3 (`Game Settings…`).
    effective_backend = auto_backend

    from opengame.compat import check_game_anticheat

    ac = check_game_anticheat(
        p if p.is_file() else exe_path,
        title=matched_title,
        epic_app_name=epic_app_name,
    )

    res = ResolvedGameProfile(
        exe_key=exe_key,
        exe_name=exe_name,
        is_store_or_system=False,
        source=source,
        matched_title=matched_title,
        engine=fp.engine,
        arch=fp.arch,
        auto_backend=auto_backend,
        auto_reason=auto_reason,
        effective_backend=effective_backend,
        extra_args=extra_args,
        advertise_avx=advertise_avx,
        metal_hud=metal_hud,
        enable_dlss=enable_dlss,
        dll_overrides=dll_overrides,
        env=env_map,
        user_override=user_ov,
        anticheat_status=ac.status,
        anticheat_badge=ac.badge_label(),
        anticheat_engines=list(ac.anti_cheats),
        anticheat_summary=ac.summary if ac.status != "clear" else "",
        gameplay_status=ac.gameplay_status,
        mac_rating=ac.mac_rating,
        cloud_alternative=ac.cloud_alternative,
    )
    if user_ov:
        _apply_user_override_to_resolved(res, user_ov)
    return res


def _apply_user_override_to_resolved(res: ResolvedGameProfile, user_ov: dict[str, Any]) -> None:
    res.source = "custom"
    ub = str(user_ov.get("graphics_backend") or "").strip().lower()
    if ub in {b.value for b in GraphicsBackend} and ub != "auto":
        res.effective_backend = GraphicsBackend(ub)
    if "extra_args" in user_ov and isinstance(user_ov["extra_args"], list):
        res.extra_args = [str(a) for a in user_ov["extra_args"] if str(a)]
    if isinstance(user_ov.get("advertise_avx"), bool):
        res.advertise_avx = user_ov["advertise_avx"]
    if isinstance(user_ov.get("metal_hud"), bool):
        res.metal_hud = user_ov["metal_hud"]
    if isinstance(user_ov.get("enable_dlss"), bool):
        res.enable_dlss = user_ov["enable_dlss"]
    if isinstance(user_ov.get("dll_overrides"), dict):
        res.dll_overrides.update(
            {str(k): str(v) for k, v in user_ov["dll_overrides"].items() if str(k).strip()}
        )
    if isinstance(user_ov.get("env"), dict):
        res.env.update({str(k): str(v) for k, v in user_ov["env"].items() if str(k).strip()})


def apply_resolved_profile(base_config: BottleConfig, resolved: ResolvedGameProfile) -> BottleConfig:
    """Return an in-memory cloned `BottleConfig` with `resolved` applied (never mutates disk)."""
    derived = dataclasses.replace(
        base_config,
        dll_overrides=dict(base_config.dll_overrides),
        env=dict(base_config.env),
    )
    if not resolved.is_store_or_system or resolved.source == "custom":
        derived.graphics_backend = resolved.effective_backend
    if resolved.advertise_avx is not None:
        derived.advertise_avx = resolved.advertise_avx
    if resolved.metal_hud is not None:
        derived.metal_hud = resolved.metal_hud
    if resolved.enable_dlss is not None:
        derived.enable_dlss = resolved.enable_dlss
    if resolved.dll_overrides:
        derived.dll_overrides.update(resolved.dll_overrides)
    if resolved.env:
        derived.env.update(resolved.env)
    return derived
