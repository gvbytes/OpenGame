"""Typed data models for OpenGame bottles, runtimes, stores, and shortcuts."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class WindowsVersion(str, Enum):
    WIN7 = "win7"
    WIN10 = "win10"
    WIN11 = "win11"


class GraphicsBackend(str, Enum):
    AUTO = "auto"
    DXMT = "dxmt"
    D3DMETAL = "d3dmetal"
    DXVK = "dxvk"
    WINED3D = "wined3d"


class SyncMode(str, Enum):
    MSYNC = "msync"
    ESYNC = "esync"
    NONE = "none"


@dataclass
class BottleConfig:
    """Configuration stored in `<bottle>/opengame.json`."""

    name: str
    windows_version: WindowsVersion = WindowsVersion.WIN10
    arch: str = "win64"
    graphics_backend: GraphicsBackend = GraphicsBackend.AUTO
    sync_mode: SyncMode = SyncMode.MSYNC
    metal_hud: bool = False
    retina_mode: bool = False
    virtual_desktop: bool = False
    advertise_avx: bool = True
    enable_dlss: bool = False
    debug_logging: bool = False
    prevent_app_nap: bool = True
    playstation_controller_fix: bool = False
    runtime_name: str | None = None
    dll_overrides: dict[str, str] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["windows_version"] = self.windows_version.value
        data["graphics_backend"] = self.graphics_backend.value
        data["sync_mode"] = self.sync_mode.value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BottleConfig:
        return cls(
            name=data["name"],
            windows_version=WindowsVersion(data.get("windows_version", "win10")),
            arch=data.get("arch", "win64"),
            graphics_backend=GraphicsBackend(data.get("graphics_backend", "auto")),
            sync_mode=SyncMode(data.get("sync_mode", "msync")),
            metal_hud=bool(data.get("metal_hud", False)),
            retina_mode=bool(data.get("retina_mode", False)),
            virtual_desktop=bool(data.get("virtual_desktop", False)),
            advertise_avx=bool(data.get("advertise_avx", True)),
            enable_dlss=bool(data.get("enable_dlss", False)),
            debug_logging=bool(data.get("debug_logging", False)),
            prevent_app_nap=bool(data.get("prevent_app_nap", True)),
            playstation_controller_fix=bool(data.get("playstation_controller_fix", False)),
            runtime_name=data.get("runtime_name"),
            dll_overrides=dict(data.get("dll_overrides", {})),
            env=dict(data.get("env", {})),
            description=str(data.get("description", "")),
        )


@dataclass(frozen=True)
class RuntimeInfo:
    """Discovered Wine gaming runtime and its supported translation layers."""

    name: str
    version: str
    root: Path
    wine_bin: Path
    wineserver_bin: Path
    frameworks_dir: Path | None = None
    dxmt_wine_dir: Path | None = None
    d3dmetal_wine_dir: Path | None = None
    d3dmetal_ext_dir: Path | None = None
    dxvk_wine_dir: Path | None = None
    d9vk_wine_dir: Path | None = None
    moltenvk_icd: Path | None = None
    gstreamer_plugins: Path | None = None
    supports_msync: bool = False
    supports_ntdll_backend_vars: bool = False
    d3dmetal_version: str | None = None
    dxmt_version: str | None = None
    source: str = "opengame"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "root": str(self.root),
            "wine_bin": str(self.wine_bin),
            "wineserver_bin": str(self.wineserver_bin),
            "supports_dxmt": self.dxmt_wine_dir is not None,
            "dxmt_version": self.dxmt_version,
            "supports_d3dmetal": self.d3dmetal_wine_dir is not None,
            "d3dmetal_version": self.d3dmetal_version,
            "supports_dxvk": self.dxvk_wine_dir is not None,
            "supports_msync": self.supports_msync,
            "source": self.source,
        }


@dataclass
class DiscoveredApp:
    """A playable launcher, shortcut, or game inside a bottle."""

    id: str
    name: str
    exe_path: str
    args: list[str] = field(default_factory=list)
    working_dir: str | None = None
    icon_png: str | None = None
    kind: str = "app"
    profile_badge: str = ""
    anticheat_status: str = "clear"
    anticheat_badge: str = ""
    anticheat_summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
