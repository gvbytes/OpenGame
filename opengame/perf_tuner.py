"""Dynamic Apple Silicon Performance Auto-Tuner for OpenGame bottles.

Windows AAA games (especially Unreal Engine 4/5 titles like Hogwarts Legacy,
Palworld, Silent Hill 2, Black Myth: Wukong) inspect DXGI unified GPU memory
(16-36+ GB on Apple Silicon) and mistakenly auto-configure every graphics
setting to Ultra (3), crushing FPS on base M-series GPUs under DX12 -> Metal.

This module dynamically inspects the host Mac's Apple Silicon tier (chip model,
GPU core count, unified RAM) and applies a non-destructive, one-time optimal
preset to newly generated UE4/UE5 `GameUserSettings.ini` and `Engine.ini` files
inside a bottle — saving a `.opengame.bak` backup and never overwriting manual
user changes on subsequent launches unless `force=True`.
"""

from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SKIP_UE_CONFIG_DIRS = frozenset(
    {
        "epicgameslauncher",
        "crashreportclient",
        "unrealengine",
        "unrealenginelauncher",
        "unrealversionselector",
        "cef",
    }
)

# Known DX12 titles that benefit strongly from Apple MetalFX (DLSS translation)
DLSS_METALFX_EXE_HINTS = frozenset(
    {
        "hogwartslegacy.exe",
        "cyberpunk2077.exe",
        "alanwake2.exe",
        "b1-win64-shipping.exe",
        "ghostoftsushima.exe",
        "gow.exe",
        "gowr.exe",
        "spider-man.exe",
        "milesmorales.exe",
        "shproto-win64-shipping.exe",
        "witcher3.exe",
        "rdr2.exe",
    }
)

TUNED_MARKER_FILENAME = ".opengame_perf_tuned.json"


@dataclass(frozen=True)
class AppleSiliconSpec:
    chip: str
    gpu_cores: int
    ram_gb: int
    tier: str  # "entry" (<=12 GPU cores), "pro" (13..24), "max" (>=25)

    def to_dict(self) -> dict[str, Any]:
        return {
            "chip": self.chip,
            "gpu_cores": self.gpu_cores,
            "ram_gb": self.ram_gb,
            "tier": self.tier,
        }


def classify_apple_silicon_tier(chip: str, gpu_cores: int, ram_gb: int) -> str:
    low = chip.lower()
    if gpu_cores >= 25 or "max" in low or "ultra" in low:
        return "max"
    if gpu_cores >= 13 or "pro" in low:
        return "pro"
    if ram_gb <= 8:
        return "entry"
    return "entry"


@functools.lru_cache(maxsize=1)
def detect_apple_silicon() -> AppleSiliconSpec:
    """Detect host Apple Silicon chip, GPU core count, and unified RAM."""
    chip = "Apple Silicon"
    ram_gb = 16
    gpu_cores = 10

    try:
        chip = subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"],
            text=True,
            timeout=2.0,
        ).strip() or chip
    except (OSError, subprocess.SubprocessError):
        pass

    try:
        mem_bytes = int(
            subprocess.check_output(
                ["/usr/sbin/sysctl", "-n", "hw.memsize"],
                text=True,
                timeout=2.0,
            ).strip()
        )
        ram_gb = max(8, round(mem_bytes / (1024**3)))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass

    try:
        io_out = subprocess.check_output(
            ["/usr/sbin/ioreg", "-rc", "IOAccelerator"],
            text=True,
            timeout=2.0,
        )
        m = re.search(r'"gpu-core-count"\s*=\s*(\d+)', io_out)
        if m:
            gpu_cores = int(m.group(1))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass

    tier = classify_apple_silicon_tier(chip, gpu_cores, ram_gb)
    return AppleSiliconSpec(chip=chip, gpu_cores=gpu_cores, ram_gb=ram_gb, tier=tier)


def ue_scalability_for_spec(spec: AppleSiliconSpec) -> dict[str, str]:
    """Return optimal UE4/UE5 [ScalabilityGroups] values for an Apple Silicon tier."""
    if spec.tier == "max":
        tex = "3" if spec.ram_gb >= 32 else "2"
        return {
            "sg.ResolutionQuality": "100.000000",
            "sg.ViewDistanceQuality": "2",
            "sg.AntiAliasingQuality": "2",
            "sg.ShadowQuality": "2",
            "sg.PostProcessQuality": "2",
            "sg.TextureQuality": tex,
            "sg.EffectsQuality": "2",
            "sg.FoliageQuality": "2",
            "sg.ShadingQuality": "2",
            "sg.VolumetricsQuality": "1",
            "sg.SkyQuality": "2",
            "sg.PopulationQuality": "2",
            "sg.RaytracingQuality": "0",
            "sg.RaytracingReflectionsQuality": "0",
            "sg.RaytracingShadowsQuality": "0",
        }
    if spec.tier == "pro":
        tex = "3" if spec.ram_gb >= 32 else "2"
        return {
            "sg.ResolutionQuality": "100.000000",
            "sg.ViewDistanceQuality": "2",
            "sg.AntiAliasingQuality": "2",
            "sg.ShadowQuality": "1",
            "sg.PostProcessQuality": "2",
            "sg.TextureQuality": tex,
            "sg.EffectsQuality": "2",
            "sg.FoliageQuality": "1",
            "sg.ShadingQuality": "2",
            "sg.VolumetricsQuality": "1",
            "sg.SkyQuality": "2",
            "sg.PopulationQuality": "1",
            "sg.RaytracingQuality": "0",
            "sg.RaytracingReflectionsQuality": "0",
            "sg.RaytracingShadowsQuality": "0",
        }
    # Base Apple M1/M2/M3/M4/M5 (<= 12 GPU cores): balanced 45-60 FPS target
    tex = "2" if spec.ram_gb >= 24 else "1"
    return {
        "sg.ResolutionQuality": "100.000000",
        "sg.ViewDistanceQuality": "1",
        "sg.AntiAliasingQuality": "1",
        "sg.ShadowQuality": "1",
        "sg.PostProcessQuality": "1",
        "sg.TextureQuality": tex,
        "sg.EffectsQuality": "1",
        "sg.FoliageQuality": "1",
        "sg.ShadingQuality": "1",
        "sg.VolumetricsQuality": "0",
        "sg.SkyQuality": "1",
        "sg.PopulationQuality": "1",
        "sg.RaytracingQuality": "0",
        "sg.RaytracingReflectionsQuality": "0",
        "sg.RaytracingShadowsQuality": "0",
    }


def texture_pool_mb_for_spec(spec: AppleSiliconSpec) -> int:
    if spec.ram_gb >= 36:
        return 6144
    if spec.ram_gb >= 24:
        return 4096
    if spec.ram_gb >= 16:
        return 3072
    return 1536


def _set_ini_keys(text: str, section: str, updates: dict[str, str], *, only_if_present: bool = False) -> tuple[str, int]:
    """Update or insert key=value pairs inside an INI section, preserving formatting."""
    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    sec_header = f"[{section}]"
    sec_start = -1
    sec_end = len(lines)

    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.lower() == sec_header.lower():
            sec_start = idx
            continue
        if sec_start != -1 and stripped.startswith("[") and stripped.endswith("]"):
            sec_end = idx
            break

    changes = 0
    remaining = dict(updates)

    if sec_start != -1:
        for idx in range(sec_start + 1, sec_end):
            stripped = lines[idx].strip()
            if "=" not in stripped or stripped.startswith((";", "#")):
                continue
            key, cur_val = stripped.split("=", 1)
            key_s = key.strip()
            for target_k in list(remaining.keys()):
                if key_s.lower() == target_k.lower():
                    new_val = remaining.pop(target_k)
                    if cur_val.strip() != new_val:
                        lines[idx] = f"{key_s}={new_val}"
                        changes += 1
                    break

        if remaining and not only_if_present:
            insert_at = sec_end
            while insert_at > sec_start + 1 and not lines[insert_at - 1].strip():
                insert_at -= 1
            for k, v in remaining.items():
                lines.insert(insert_at, f"{k}={v}")
                insert_at += 1
                changes += 1
    elif not only_if_present and remaining:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(sec_header)
        for k, v in remaining.items():
            lines.append(f"{k}={v}")
            changes += 1

    return eol.join(lines) + (eol if lines else ""), changes


def _needs_auto_scalability_clamp(text: str, spec: AppleSiliconSpec) -> bool:
    """Return True if a UE GameUserSettings.ini looks over-allocated for this Mac tier."""
    if spec.tier == "max":
        return "bEnableRaytracingShadows=True" in text or "bEnableRaytracingReflections=True" in text
    # Detect auto-benchmarked Ultra (3) or UE5 Cinematic (4) settings on entry/pro Macs
    if re.search(
        r"sg\.(VolumetricsQuality|ShadowQuality|FoliageQuality|PopulationQuality)=[34]\b",
        text,
        flags=re.IGNORECASE,
    ):
        return True
    if "bEnableRaytracingShadows=True" in text or "bEnableRaytracingReflections=True" in text:
        return True
    return False


def tune_ue_game_config(
    gus_ini: Path,
    spec: AppleSiliconSpec,
    *,
    force: bool = False,
) -> dict[str, Any] | None:
    """Dynamically tune a single UE4/UE5 GameUserSettings.ini + sibling Engine.ini."""
    if not gus_ini.is_file():
        return None

    cfg_dir = gus_ini.parent
    marker = cfg_dir / TUNED_MARKER_FILENAME
    if marker.is_file() and not force:
        return None

    raw = gus_ini.read_text(encoding="utf-8", errors="ignore")
    if "[ScalabilityGroups]" not in raw:
        return None

    if not force and not _needs_auto_scalability_clamp(raw, spec):
        return None

    backup = gus_ini.with_name(gus_ini.name + ".opengame.bak")
    if not backup.is_file():
        shutil.copy2(gus_ini, backup)

    total_changes = 0
    updated, n = _set_ini_keys(raw, "ScalabilityGroups", ue_scalability_for_spec(spec))
    total_changes += n

    # Tune PhoenixGameSettings (Hogwarts Legacy) or generic UE settings only where keys exist
    target_upscale = "AMD_FSR2_Balanced" if spec.tier == "entry" else "AMD_FSR2_Quality"
    phoenix_updates: dict[str, str] = {
        "bEnableRaytracingShadows": "False",
        "bEnableRaytracingReflections": "False",
        "bEnableRaytracingAO": "False",
        "GPUConfigPreset": "1" if spec.tier == "entry" else "2",
    }
    if spec.tier == "entry":
        phoenix_updates["bUseHDRDisplayOutput"] = "False"
        if "UpscaleMode=AMD_FSR2_Quality" in updated or "UpscaleMode=None" in updated:
            phoenix_updates["UpscaleMode"] = target_upscale
        if "AntiAliasingMode=TAA_High" in updated:
            phoenix_updates["AntiAliasingMode"] = "TAA_Low"

    if "[/Script/Phoenix.PhoenixGameSettings]" in updated:
        updated, n2 = _set_ini_keys(
            updated,
            "/Script/Phoenix.PhoenixGameSettings",
            phoenix_updates,
            only_if_present=True,
        )
        total_changes += n2

    if total_changes > 0:
        gus_ini.write_text(updated, encoding="utf-8")

    # Add shader-stutter and VRAM pool optimizations to sibling Engine.ini
    engine_ini = cfg_dir / "Engine.ini"
    engine_raw = engine_ini.read_text(encoding="utf-8", errors="ignore") if engine_ini.is_file() else ""
    pool_mb = texture_pool_mb_for_spec(spec)
    engine_updates = {
        "r.CreateShadersOnLoad": "1",
        "r.Shaders.Optimize": "1",
        "D3D12.PSO.DiskCache": "1",
        "r.Streaming.PoolSize": str(pool_mb),
    }
    engine_updated, n3 = _set_ini_keys(engine_raw, "SystemSettings", engine_updates)
    if n3 > 0:
        engine_ini.write_text(engine_updated, encoding="utf-8")
        total_changes += n3

    game_folder = cfg_dir.parent.parent.parent.name
    record = {
        "game": game_folder,
        "config": str(gus_ini),
        "spec": spec.to_dict(),
        "changes": total_changes,
        "texture_pool_mb": pool_mb,
    }
    marker.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def auto_tune_bottle_games(
    bottle_dir: Path,
    *,
    spec: AppleSiliconSpec | None = None,
    force: bool = False,
) -> list[dict[str, Any]]:
    """Scan a bottle for UE4/UE5 game configs and apply dynamic Apple Silicon tuning."""
    hw = spec or detect_apple_silicon()
    users_dir = bottle_dir / "drive_c" / "users"
    if not users_dir.is_dir():
        return []

    tuned: list[dict[str, Any]] = []
    for udir in users_dir.iterdir():
        if not udir.is_dir() or udir.name.lower() == "public":
            continue
        local_app = udir / "AppData" / "Local"
        if not local_app.is_dir():
            continue
        for game_dir in local_app.iterdir():
            if not game_dir.is_dir() or game_dir.name.lower() in SKIP_UE_CONFIG_DIRS:
                continue
            for cfg_sub in ("WindowsNoEditor", "Windows"):
                gus = game_dir / "Saved" / "Config" / cfg_sub / "GameUserSettings.ini"
                if gus.is_file():
                    try:
                        res = tune_ue_game_config(gus, hw, force=force)
                        if res is not None:
                            tuned.append(res)
                    except OSError:
                        continue
    return tuned


_SKIP_EXE_SCAN_DIRS = frozenset(
    {
        "content",
        "paks",
        "assets",
        "movies",
        "audio",
        "sound",
        "saved",
        "logs",
        "cache",
        "shaders",
        "redist",
        "_commonredist",
        ".egstore",
    }
)


def bottle_has_dlss_game(bottle_dir: Path, *, max_depth: int = 4) -> bool:
    """Return True if a known DLSS/MetalFX-capable DX12 game is installed in ``bottle_dir``."""
    drive_c = bottle_dir / "drive_c"
    if not drive_c.is_dir():
        return False
    search_roots = [
        drive_c / "Program Files" / "Epic Games",
        drive_c / "Program Files (x86)" / "Epic Games",
        drive_c / "Program Files (x86)" / "Steam" / "steamapps" / "common",
        drive_c / "Program Files" / "Steam" / "steamapps" / "common",
        drive_c / "Games",
    ]
    for root in search_roots:
        if not root.is_dir():
            continue
        base_depth = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root):
            depth = len(Path(dirpath).parts) - base_depth
            for fname in filenames:
                if fname.lower() in DLSS_METALFX_EXE_HINTS:
                    return True
            if depth >= max_depth:
                dirnames.clear()
            else:
                dirnames[:] = [d for d in dirnames if d.lower() not in _SKIP_EXE_SCAN_DIRS]
    return False
