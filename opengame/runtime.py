"""Wine gaming runtime installer, discovery, path translation, and environment builder."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tarfile
import time
import urllib.request
from pathlib import Path

from opengame.models import BottleConfig, GraphicsBackend, RuntimeInfo, SyncMode
from opengame.progress import emit_log, emit_progress

ENGINE_CX24_URL = (
    "https://github.com/Sikarugir-App/Engines/releases/download/"
    "v1.0/WS12WineCX24.0.7_7.tar.xz"
)
ENGINE_CX24_ARCHIVE = "WS12WineCX24.0.7_7.tar.xz"

ENGINE_WINE11_URL = (
    "https://github.com/Sikarugir-App/Engines/releases/download/"
    "v1.0/WS12WineSikarugir11.0_1.tar.xz"
)
ENGINE_WINE11_ARCHIVE = "WS12WineSikarugir11.0_1.tar.xz"

TEMPLATE_URL = (
    "https://github.com/Sikarugir-App/Template/releases/download/"
    "v1.0/Template-1.0.27.tar.xz"
)
TEMPLATE_ARCHIVE = "Template-1.0.27.tar.xz"

DXMT_URL = (
    "https://github.com/3Shain/dxmt/releases/download/"
    "v0.80/dxmt-v0.80-builtin.tar.gz"
)
DXMT_ARCHIVE = "dxmt-v0.80-builtin.tar.gz"

OPENGAME_CX24_NAME = "opengame-winecx-24.0.7"
OPENGAME_WINE11_NAME = "opengame-wine-11.0"
OPENGAME_RUNTIME_NAME = OPENGAME_WINE11_NAME


class RuntimeErrorOpenGame(RuntimeError):
    """Raised when runtime installation or lookup fails."""


def default_app_support_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "OpenGame"


def default_runtimes_dir() -> Path:
    return default_app_support_dir() / "Runtimes"


def default_cache_dir() -> Path:
    return Path.home() / "Library" / "Caches" / "OpenGame"


def download_with_progress(
    url: str,
    dest: Path,
    *,
    label: str,
    pct_start: float = 0.0,
    pct_end: float = 100.0,
) -> Path:
    """Download ``url`` to ``dest`` while emitting structured byte-level progress."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 1024:
        emit_progress(pct_end, f"Using cached {label}")
        return dest

    # Reuse prior OpenBottle cache if available on the user's machine
    legacy = Path.home() / "Library" / "Caches" / "OpenBottle" / dest.name
    if legacy.is_file() and legacy.stat().st_size > 1024:
        shutil.copy2(legacy, dest)
        emit_progress(pct_end, f"Copied cached {label}")
        return dest
    legacy_inst = Path.home() / "Library" / "Caches" / "OpenBottle" / "installers" / dest.name
    if legacy_inst.is_file() and legacy_inst.stat().st_size > 1024:
        shutil.copy2(legacy_inst, dest)
        emit_progress(pct_end, f"Copied cached {label}")
        return dest

    req = urllib.request.Request(url, headers={"User-Agent": "OpenGame/1.0 (macOS; arm64)"})
    tmp = dest.with_suffix(dest.suffix + ".part")
    emit_progress(pct_start, f"Connecting to download {label}...")

    with urllib.request.urlopen(req, timeout=180) as resp, tmp.open("wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        downloaded = 0
        last_emit = 0.0
        chunk_size = 256 * 1024
        while True:
            chunk = resp.read(chunk_size)
            if not chunk:
                break
            out.write(chunk)
            downloaded += len(chunk)
            now = time.monotonic()
            if now - last_emit >= 0.25:
                last_emit = now
                mb_done = downloaded / (1024 * 1024)
                if total > 0:
                    mb_total = total / (1024 * 1024)
                    frac = min(1.0, downloaded / total)
                    pct = pct_start + frac * (pct_end - pct_start)
                    emit_progress(pct, f"Downloading {label}: {mb_done:.1f} / {mb_total:.1f} MB")
                else:
                    emit_progress(pct_start, f"Downloading {label}: {mb_done:.1f} MB")

    tmp.replace(dest)
    emit_progress(pct_end, f"Downloaded {label}")
    return dest


def _copy_tree_contents(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if target.exists() or target.is_symlink():
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            else:
                target.unlink()
        if item.is_symlink():
            target.symlink_to(os.readlink(item))
        elif item.is_dir():
            shutil.copytree(item, target, symlinks=True)
        else:
            shutil.copy2(item, target)


def _assemble_single_runtime(
    *,
    runtime_name: str,
    engine_tar: Path,
    tpl_contents: Path,
    dxmt_src: Path | None,
    rt_root: Path,
    stage: Path,
) -> RuntimeInfo:
    target = rt_root / runtime_name
    eng_extract = stage / f"eng-{runtime_name}"
    eng_extract.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar", "-xf", str(engine_tar), "-C", str(eng_extract)], check=True)
    bundle_dir = eng_extract / "wswine.bundle"
    if not bundle_dir.is_dir():
        candidates = [p.parent for p in eng_extract.rglob("bin") if (p / "wine").is_file()]
        if not candidates:
            raise RuntimeErrorOpenGame(f"Engine archive {engine_tar.name} missing bin/wine")
        bundle_dir = candidates[0]

    assembled = stage / runtime_name
    assembled.mkdir(parents=True, exist_ok=True)
    _copy_tree_contents(bundle_dir, assembled)

    if (tpl_contents / "Frameworks").is_dir():
        _copy_tree_contents(tpl_contents / "Frameworks", assembled / "Frameworks")
    if (tpl_contents / "SharedSupport" / "renderer").is_dir():
        _copy_tree_contents(tpl_contents / "SharedSupport" / "renderer", assembled / "renderer")
    if dxmt_src is not None:
        _copy_tree_contents(dxmt_src, assembled / "renderer" / "dxmt" / "wine")

    icd_dir = assembled / "vulkan" / "icd.d"
    icd_dir.mkdir(parents=True, exist_ok=True)
    molten_icd = {
        "file_format_version": "1.0.0",
        "ICD": {
            "library_path": str(target / "Frameworks" / "libMVK.dylib"),
            "api_version": "1.4.0",
            "is_portability_driver": False,
        },
    }
    (icd_dir / "MoltenVK_icd.json").write_text(
        json.dumps(molten_icd, indent=2) + "\n", encoding="utf-8"
    )

    bin_dir = assembled / "bin"
    for tool in ("wine64", "wineboot", "winecfg", "msiexec", "regedit", "regsvr32", "winepath"):
        link = bin_dir / tool
        if not link.exists() and not link.is_symlink():
            link.symlink_to("wine")

    # Embed rpaths so wine & wineserver always resolve bundled dylibs even without DYLD_FALLBACK_LIBRARY_PATH
    for bin_name in ("wine", "wineserver"):
        bpath = bin_dir / bin_name
        if bpath.is_file() and not bpath.is_symlink():
            for rp in ("@loader_path/../Frameworks", "@loader_path/../lib"):
                subprocess.run(
                    ["install_name_tool", "-add_rpath", rp, str(bpath)],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )

    (assembled / ".assembled_v1").write_text("1.0\n", encoding="utf-8")

    if target.exists():
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(assembled), str(target))
    subprocess.run(["xattr", "-cr", str(target)], check=False)

    inspected = inspect_runtime_dir(target)
    if inspected is None:
        raise RuntimeErrorOpenGame(f"Failed to validate assembled runtime at {target}")
    return inspected


def install_opengame_runtime(
    *,
    runtimes_dir: Path | None = None,
    cache_dir: Path | None = None,
    force: bool = False,
) -> RuntimeInfo:
    """Download and assemble Wine 11.0 (primary) + Compatibility Core + DXMT + D3DMetal + DXVK."""
    rt_root = (runtimes_dir or default_runtimes_dir()).expanduser()
    cache = (cache_dir or default_cache_dir()).expanduser()
    cx24_target = rt_root / OPENGAME_CX24_NAME
    w11_target = rt_root / OPENGAME_WINE11_NAME

    if (
        not force
        and (w11_target / ".assembled_v1").is_file()
        and (cx24_target / ".assembled_v1").is_file()
    ):
        inspected = inspect_runtime_dir(w11_target) or inspect_runtime_dir(cx24_target)
        if inspected is not None:
            emit_progress(100.0, f"Runtime {inspected.name} is ready.")
            return inspected

    cx24_tar = download_with_progress(
        ENGINE_CX24_URL,
        cache / ENGINE_CX24_ARCHIVE,
        label="Wine 24.0.7 Compatibility Core",
        pct_start=2.0,
        pct_end=35.0,
    )
    w11_tar = download_with_progress(
        ENGINE_WINE11_URL,
        cache / ENGINE_WINE11_ARCHIVE,
        label="Wine 11.0 Gaming Engine",
        pct_start=35.0,
        pct_end=60.0,
    )
    template_tar = download_with_progress(
        TEMPLATE_URL,
        cache / TEMPLATE_ARCHIVE,
        label="Graphics Frameworks (MoltenVK, D3DMetal, DXVK, GStreamer)",
        pct_start=60.0,
        pct_end=82.0,
    )
    dxmt_tar = download_with_progress(
        DXMT_URL,
        cache / DXMT_ARCHIVE,
        label="DXMT v0.80 Metal Backend",
        pct_start=82.0,
        pct_end=88.0,
    )

    stage = cache / "assemble-runtime"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)

    emit_progress(90.0, "Extracting graphics layers (MoltenVK, D3DMetal, DXVK, DXMT)...")
    tpl_extract = stage / "template"
    tpl_extract.mkdir()
    subprocess.run(["tar", "-xf", str(template_tar), "-C", str(tpl_extract)], check=True)
    tpl_apps = list(tpl_extract.glob("*.app"))
    if not tpl_apps:
        raise RuntimeErrorOpenGame("Template archive missing .app bundle")
    tpl_contents = tpl_apps[0] / "Contents"

    dxmt_extract = stage / "dxmt"
    dxmt_extract.mkdir()
    with tarfile.open(dxmt_tar, "r:gz") as tf:
        if hasattr(tarfile, "data_filter"):
            tf.extractall(dxmt_extract, filter="data")
        else:
            tf.extractall(dxmt_extract)
    dxmt_v_dirs = [p for p in dxmt_extract.rglob("x86_64-unix") if p.is_dir()]
    dxmt_src = dxmt_v_dirs[0].parent if dxmt_v_dirs else None

    emit_progress(94.0, "Assembling Wine 24.0.7 Compatibility Core...")
    compat_rt = _assemble_single_runtime(
        runtime_name=OPENGAME_CX24_NAME,
        engine_tar=cx24_tar,
        tpl_contents=tpl_contents,
        dxmt_src=dxmt_src,
        rt_root=rt_root,
        stage=stage,
    )

    primary = compat_rt
    if force or not (w11_target / ".assembled_v1").is_file():
        emit_progress(97.0, "Assembling Wine 11.0 Engine...")
        primary = _assemble_single_runtime(
            runtime_name=OPENGAME_WINE11_NAME,
            engine_tar=w11_tar,
            tpl_contents=tpl_contents,
            dxmt_src=dxmt_src,
            rt_root=rt_root,
            stage=stage,
        )
    else:
        existing_w11 = inspect_runtime_dir(w11_target)
        if existing_w11 is not None:
            primary = existing_w11

    shutil.rmtree(stage, ignore_errors=True)
    emit_progress(100.0, f"Installed {primary.name} ({primary.version})")
    return primary


def inspect_runtime_dir(root: Path, source: str = "opengame") -> RuntimeInfo | None:
    """Inspect a candidate runtime directory and detect its exact capabilities."""
    bin_dir = root / "bin"
    wine_bin = bin_dir / "wine"
    if not (wine_bin.is_file() and os.access(wine_bin, os.X_OK)):
        wine_bin = bin_dir / "wine64"
        if not (wine_bin.is_file() and os.access(wine_bin, os.X_OK)):
            return None

    wineserver_bin = bin_dir / "wineserver"
    if not wineserver_bin.is_file():
        return None

    version_file = root / "version"
    version = (
        version_file.read_text(encoding="utf-8").strip()
        if version_file.is_file()
        else root.name
    )

    ntdll_so = root / "lib" / "wine" / "x86_64-unix" / "ntdll.so"
    supports_msync = False
    supports_ntdll_vars = False
    if ntdll_so.is_file():
        raw = ntdll_so.read_bytes()
        supports_msync = b"WINEMSYNC" in raw
        supports_ntdll_vars = b"WINEDLLPATH_DXMT" in raw

    fw_dir = root / "Frameworks" if (root / "Frameworks").is_dir() else (
        root / "lib" if (root / "lib").is_dir() else None
    )
    dxmt_wine = root / "renderer" / "dxmt" / "wine"
    if not dxmt_wine.is_dir():
        alt = root / "lib" / "dxmt" / "v0.80"
        dxmt_wine = alt if alt.is_dir() else None

    d3dm_wine = root / "renderer" / "d3dmetal" / "wine"
    d3dm_ext = root / "renderer" / "d3dmetal" / "external"
    dxvk_wine = root / "renderer" / "dxvk" / "wine"
    d9vk_wine = root / "renderer" / "d9vk" / "wine"
    mvk_icd = root / "vulkan" / "icd.d" / "MoltenVK_icd.json"
    gst_plugins = (
        root / "Frameworks" / "GStreamer.framework" / "Versions" / "1.0" / "lib" / "gstreamer-1.0"
    )
    if not gst_plugins.is_dir():
        alt_gst = root / "lib" / "GStreamer.framework" / "Versions" / "1.0" / "lib" / "gstreamer-1.0"
        gst_plugins = alt_gst if alt_gst.is_dir() else None

    return RuntimeInfo(
        name=root.name,
        version=version,
        root=root,
        wine_bin=wine_bin,
        wineserver_bin=wineserver_bin,
        frameworks_dir=fw_dir,
        dxmt_wine_dir=dxmt_wine if dxmt_wine and dxmt_wine.is_dir() else None,
        d3dmetal_wine_dir=d3dm_wine if d3dm_wine.is_dir() else None,
        d3dmetal_ext_dir=d3dm_ext if d3dm_ext.is_dir() else None,
        dxvk_wine_dir=dxvk_wine if dxvk_wine.is_dir() else None,
        d9vk_wine_dir=d9vk_wine if d9vk_wine.is_dir() else None,
        moltenvk_icd=mvk_icd if mvk_icd.is_file() else None,
        gstreamer_plugins=gst_plugins,
        supports_msync=supports_msync,
        supports_ntdll_backend_vars=supports_ntdll_vars,
        source=source,
    )


def discover_runtimes(runtimes_dir: Path | None = None) -> list[RuntimeInfo]:
    """Discover installed Wine gaming runtimes, preferring ``opengame-wine-11.0``."""
    rt_root = (runtimes_dir or default_runtimes_dir()).expanduser()
    found: list[RuntimeInfo] = []
    seen: set[Path] = set()

    if rt_root.is_dir():
        # Prefer opengame-wine-11.0 first
        preferred = rt_root / OPENGAME_RUNTIME_NAME
        if preferred.is_dir():
            info = inspect_runtime_dir(preferred, source="opengame")
            if info:
                found.append(info)
                seen.add(info.wine_bin.resolve())
        for child in sorted(rt_root.iterdir()):
            if child.is_dir() and child != preferred:
                info = inspect_runtime_dir(child, source="opengame")
                if info and info.wine_bin.resolve() not in seen:
                    found.append(info)
                    seen.add(info.wine_bin.resolve())

    return found


def select_runtime(
    config: BottleConfig | None = None,
    runtimes_dir: Path | None = None,
) -> RuntimeInfo | None:
    runtimes = discover_runtimes(runtimes_dir=runtimes_dir)
    if not runtimes:
        return None
    if config and config.runtime_name:
        for rt in runtimes:
            if rt.name == config.runtime_name:
                return rt
    return runtimes[0]


def posix_to_win_path(path: str | Path, bottle_dir: Path) -> str:
    """Convert a macOS POSIX path into a clean Windows ``C:\\...`` or ``Z:\\...`` path."""
    raw = str(path)
    # Already a Windows path or bare command name (e.g. winecfg, msiexec, cmd)
    if (len(raw) >= 2 and raw[1] == ":") or ("/" not in raw and "\\" not in raw):
        return raw

    p = Path(raw).expanduser().resolve()
    drive_c = (bottle_dir / "drive_c").resolve()
    try:
        rel = p.relative_to(drive_c)
        return "C:\\" + "\\".join(rel.parts)
    except ValueError:
        return "Z:" + str(p).replace("/", "\\")


def win_to_posix_path(win_path: str, bottle_dir: Path) -> Path | None:
    """Resolve a ``C:\\...`` or ``Z:\\...`` path to its host POSIX ``Path``."""
    norm = win_path.strip().strip('"').replace("\\", "/")
    if len(norm) >= 2 and norm[1] == ":":
        drive = norm[0].upper()
        rest = norm[2:].lstrip("/")
        if drive == "C":
            # Case-insensitive segment walk inside drive_c (canonicalizes case on APFS too)
            cur = bottle_dir / "drive_c"
            for part in Path(rest).parts:
                if cur.is_dir():
                    matches = [c for c in cur.iterdir() if c.name.lower() == part.lower()]
                    if matches:
                        cur = matches[0]
                        continue
                cur = cur / part
            return cur
        if drive == "Z":
            return Path("/" + rest)
    return None


def _neutral_renderer_path(runtime: RuntimeInfo, slot: str, target: Path) -> Path:
    """Return a symlink to ``target`` whose path omits backend keywords (dxmt/d3dmetal/dxvk).

    WineCX 24.0.7's ntdll skips WINEDLLPATH_PREPEND entries containing those
    substrings for certain launcher executables (e.g. EpicGamesLauncher.exe),
    falling back to WineD3D which fails D3D11 feature-level selection on Apple
    Silicon. A neutral symlink path lets those launchers use the selected
    Metal/Vulkan translation layer cleanly.
    """
    link = runtime.root / "renderer" / f"active_{slot}"
    try:
        if link.is_symlink():
            if link.resolve() == target.resolve():
                return link
            link.unlink()
        elif link.exists():
            return target
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)
        return link
    except OSError:
        return target


def build_wine_env(
    bottle_dir: Path,
    config: BottleConfig,
    runtime: RuntimeInfo,
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Construct the isolated OpenGame Wine execution environment."""
    env = dict(base_env if base_env is not None else os.environ)

    # Never leak host Python or ephemeral proxy/CA variables into Wine processes
    for py_var in ("PYTHONPATH", "PYTHONHOME", "__PYVENV_LAUNCHER__", "VIRTUAL_ENV"):
        env.pop(py_var, None)
    stale_proxy = False
    for ca_var in (
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "SSL_CERT_FILE",
        "PIP_CERT",
        "AWS_CA_BUNDLE",
        "GIT_SSL_CAINFO",
        "NODE_EXTRA_CA_CERTS",
        "GRPC_DEFAULT_SSL_ROOTS_FILE_PATH",
        "npm_config_cafile",
    ):
        val = env.get(ca_var)
        if val and (not os.path.exists(val) or os.path.basename(val).startswith("proxy_cert_")):
            env.pop(ca_var, None)
            stale_proxy = True
    if stale_proxy:
        for pkey in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            pval = env.get(pkey, "")
            if "127.0.0.1" in pval or "localhost" in pval:
                env.pop(pkey, None)

    # Clear backend vars before setting active ones
    for key in (
        "WINEDLLPATH_DXMT",
        "WINEDLLPATH_D3DMETAL",
        "WINEDLLPATH_DXVK",
        "WINEDLLPATH_D9VK",
        "WINEDLLPATH_CNCD",
        "WINEDLLPATH_PREPEND",
        "CX_APPLEGPTK_LIBD3DSHARED_PATH",
        "D3DM_ENABLE_METALFX",
        "DXMT_ENABLE_NVEXT",
        "WINEMSYNC",
        "WINEESYNC",
        "MTL_HUD_ENABLED",
        "ROSETTA_ADVERTISE_AVX",
    ):
        env.pop(key, None)

    env["WINEPREFIX"] = str(bottle_dir)
    env["WINEARCH"] = config.arch
    env["WINELOADER"] = str(runtime.wine_bin)
    env["WINESERVER"] = str(runtime.wineserver_bin)
    env["WINEDLLPATH"] = str(runtime.root / "lib" / "wine")
    env["PATH"] = f"{runtime.root / 'bin'}:/usr/bin:/bin:/usr/sbin:/sbin"

    # Essential macOS / Rosetta / Launcher stability variables
    env["SikarugirAppWine11"] = "1"
    env["DOTNET_EnableWriteXorExecute"] = "0"
    env["WINEBOOT_HIDE_DIALOG"] = "1"
    env["QMLSCENE_DEVICE"] = "softwarecontext"
    # Keep QtWebEngine (EA app) & Edge WebView2 compositors in-process under Wine macdrv
    env.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--in-process-gpu --disable-gpu --no-sandbox")
    env.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--in-process-gpu --disable-gpu --no-sandbox")
    # Disable Epic Online Services DirectX/Vulkan overlay hooks for higher FPS & lower stutter
    env.setdefault("EOS_OVERLAY_ENABLE_D3D11_WIN64", "0")
    env.setdefault("EOS_OVERLAY_ENABLE_D3D12_WIN64", "0")
    env.setdefault("EOS_OVERLAY_ENABLE_VULKAN_WIN64", "0")
    env.setdefault("EOS_OVERLAY_ENABLE_OPENGL_WIN64", "0")
    env["MVK_CONFIG_FAST_MATH_ENABLED"] = "1"
    env["MVK_CONFIG_RESUME_LOST_DEVICE"] = "1"
    env["WINEDEBUG"] = "+err,+warn" if config.debug_logging else "-all"

    if config.advertise_avx:
        env["ROSETTA_ADVERTISE_AVX"] = "1"

    if config.metal_hud:
        env["MTL_HUD_ENABLED"] = "1"

    # Dynamic library search path (D3DMetal + runtime lib + Frameworks + GStreamer + macOS system)
    dyld_parts: list[str] = []
    if config.graphics_backend in (GraphicsBackend.D3DMETAL, GraphicsBackend.AUTO) and runtime.d3dmetal_ext_dir:
        dyld_parts.append(str(runtime.d3dmetal_ext_dir))
    if (runtime.root / "lib").is_dir():
        dyld_parts.append(str(runtime.root / "lib"))
    if runtime.frameworks_dir and runtime.frameworks_dir != (runtime.root / "lib"):
        dyld_parts.append(str(runtime.frameworks_dir))
    if runtime.gstreamer_plugins:
        dyld_parts.append(str(runtime.gstreamer_plugins.parent))
        env["GST_PLUGIN_SYSTEM_PATH"] = str(runtime.gstreamer_plugins)
        env["GST_REGISTRY"] = str(
            default_app_support_dir() / "gstreamer-1.0-registry.x86_64.bin"
        )
    dyld_parts.extend(["/usr/lib", "/usr/libexec", "/usr/lib/system"])
    env["DYLD_FALLBACK_LIBRARY_PATH"] = ":".join(dyld_parts)

    if runtime.moltenvk_icd:
        # Ensure MoltenVK ICD points to current runtime path even if moved
        env["VK_DRIVER_FILES"] = str(runtime.moltenvk_icd)
        env["VK_ICD_FILENAMES"] = str(runtime.moltenvk_icd)

    # Synchronization mode (respect runtime support)
    if config.sync_mode == SyncMode.MSYNC:
        if runtime.supports_msync:
            env["WINEMSYNC"] = "1"
        else:
            env["WINEESYNC"] = "1"
    elif config.sync_mode == SyncMode.ESYNC:
        env["WINEESYNC"] = "1"

    # Graphics translation backend
    overrides = dict(config.dll_overrides)
    # Prevent Wine from hijacking macOS file associations & disable Steam DX overlay hook for higher FPS
    overrides.setdefault("winemenubuilder.exe", "b")
    overrides.setdefault("gameoverlayrenderer64", "d")
    overrides.setdefault("gameoverlayrenderer", "d")

    if config.graphics_backend == GraphicsBackend.AUTO:
        # Auto Metal: DX10/11 via DXMT + DX12 via D3DMetal
        if runtime.supports_ntdll_backend_vars:
            if runtime.dxmt_wine_dir:
                env["WINEDLLPATH_DXMT"] = str(runtime.dxmt_wine_dir)
            if runtime.d3dmetal_wine_dir:
                env["WINEDLLPATH_D3DMETAL"] = str(runtime.d3dmetal_wine_dir)
        else:
            prepend_dirs: list[str] = []
            if runtime.dxmt_wine_dir:
                prepend_dirs.append(str(_neutral_renderer_path(runtime, "m11", runtime.dxmt_wine_dir)))
            if runtime.d3dmetal_wine_dir:
                prepend_dirs.append(str(_neutral_renderer_path(runtime, "m12", runtime.d3dmetal_wine_dir)))
            if prepend_dirs:
                joined = ":".join(prepend_dirs)
                env["WINEDLLPATH_PREPEND"] = joined
                env["WINEDLLPATH"] = f"{joined}:{env['WINEDLLPATH']}"
        if runtime.dxmt_wine_dir:
            if config.enable_dlss:
                env["DXMT_ENABLE_NVEXT"] = "1"
        if runtime.d3dmetal_ext_dir:
            libd3d = runtime.d3dmetal_ext_dir / "libd3dshared.dylib"
            if libd3d.is_file():
                # Wine ntdll.so ABI hook for locating Apple GPTK libd3dshared.dylib
                env["CX_APPLEGPTK_LIBD3DSHARED_PATH"] = str(libd3d)
        env["D3DM_ENABLE_METALFX"] = "1" if config.enable_dlss else "0"
        env.setdefault("D3DM_SUPPORT_DXR", "0")

    elif config.graphics_backend == GraphicsBackend.DXMT and runtime.dxmt_wine_dir:
        if runtime.supports_ntdll_backend_vars:
            env["WINEDLLPATH_DXMT"] = str(runtime.dxmt_wine_dir)
        else:
            neutral = str(_neutral_renderer_path(runtime, "m11", runtime.dxmt_wine_dir))
            env["WINEDLLPATH_PREPEND"] = neutral
            env["WINEDLLPATH"] = f"{neutral}:{env['WINEDLLPATH']}"
        env["DXMT_ENABLE_NVEXT"] = "1" if config.enable_dlss else "0"

    elif config.graphics_backend == GraphicsBackend.D3DMETAL and runtime.d3dmetal_wine_dir:
        if runtime.supports_ntdll_backend_vars:
            env["WINEDLLPATH_D3DMETAL"] = str(runtime.d3dmetal_wine_dir)
        else:
            neutral = str(_neutral_renderer_path(runtime, "m12", runtime.d3dmetal_wine_dir))
            env["WINEDLLPATH_PREPEND"] = neutral
            env["WINEDLLPATH"] = f"{neutral}:{env['WINEDLLPATH']}"
        if runtime.d3dmetal_ext_dir:
            libd3d = runtime.d3dmetal_ext_dir / "libd3dshared.dylib"
            if libd3d.is_file():
                env["CX_APPLEGPTK_LIBD3DSHARED_PATH"] = str(libd3d)
        env["D3DM_ENABLE_METALFX"] = "1" if config.enable_dlss else "0"
        env.setdefault("D3DM_SUPPORT_DXR", "0")

    elif config.graphics_backend == GraphicsBackend.DXVK and runtime.dxvk_wine_dir:
        if runtime.supports_ntdll_backend_vars:
            env["WINEDLLPATH_DXVK"] = str(runtime.dxvk_wine_dir)
        else:
            neutral = str(_neutral_renderer_path(runtime, "vk", runtime.dxvk_wine_dir))
            env["WINEDLLPATH_PREPEND"] = neutral
            env["WINEDLLPATH"] = f"{neutral}:{env['WINEDLLPATH']}"
        cache_dir = bottle_dir / ".cache" / "dxvk"
        cache_dir.mkdir(parents=True, exist_ok=True)
        env["DXVK_STATE_CACHE_PATH"] = str(cache_dir)
        env["DXVK_ASYNC"] = "1"

    elif config.graphics_backend == GraphicsBackend.WINED3D:
        pass

    if overrides:
        formatted = ";".join(f"{k}={v}" for k, v in sorted(overrides.items()))
        existing = env.get("WINEDLLOVERRIDES", "").strip(";")
        env["WINEDLLOVERRIDES"] = f"{existing};{formatted}" if existing else formatted

    env.update(config.env)
    emit_log(
        f"Prepared env for bottle={config.name} backend={config.graphics_backend.value} "
        f"sync={config.sync_mode.value}"
    )
    return env
