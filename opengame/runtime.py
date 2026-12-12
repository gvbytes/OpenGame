"""Wine gaming runtime installer, discovery, path translation, and environment builder."""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from opengame.models import BottleConfig, GraphicsBackend, RuntimeInfo, SyncMode
from opengame.progress import emit_log, emit_progress

ENGINE_CX24_URL = (
    "https://github.com/Sikarugir-App/Engines/releases/download/"
    "v1.0/WS12WineCX24.0.7_7.tar.xz"
)
ENGINE_CX24_ARCHIVE = "WS12WineCX24.0.7_7.tar.xz"
ENGINE_CX24_SHA256 = "203f9e9fd6c2cc77e6525d798a434ced326145db34a356355e05659d3445fd1c"

ENGINE_WINE11_URL = (
    "https://github.com/Sikarugir-App/Engines/releases/download/"
    "v1.0/WS12WineSikarugir11.0_1.tar.xz"
)
ENGINE_WINE11_ARCHIVE = "WS12WineSikarugir11.0_1.tar.xz"
ENGINE_WINE11_SHA256 = "67e29fb3d74f363af39c69ba11f9b13a79812c5db07cf4748672658e4a200a0e"

TEMPLATE_URL = (
    "https://github.com/Sikarugir-App/Template/releases/download/"
    "v1.0/Template-1.0.30.tar.xz"
)
TEMPLATE_ARCHIVE = "Template-1.0.30.tar.xz"
TEMPLATE_SHA256 = "addfb59e7eebf19a8a5cd119f968c73c6ab81ef0b3f6b47d4ebc74383e920eca"

DXMT_URL = (
    "https://github.com/3Shain/dxmt/releases/download/"
    "v0.80/dxmt-v0.80-builtin.tar.gz"
)
DXMT_ARCHIVE = "dxmt-v0.80-builtin.tar.gz"
DXMT_SHA256 = "8f260e36b5739e68f3bad613381441385c4dc7b85b78ba8de653d5a6a264529d"

OPENGAME_CX24_NAME = "opengame-winecx-24.0.7"
OPENGAME_WINE11_NAME = "opengame-wine-11.0"
OPENGAME_RUNTIME_NAME = OPENGAME_WINE11_NAME

_MACHO_MAGICS = (
    b"\xcf\xfa\xed\xfe",  # MH_MAGIC_64
    b"\xfe\xed\xfa\xcf",  # MH_CIGAM_64
    b"\xce\xfa\xed\xfe",  # MH_MAGIC
    b"\xfe\xed\xfa\xce",  # MH_CIGAM
    b"\xca\xfe\xba\xbe",  # FAT_MAGIC
    b"\xbe\xba\xfe\xca",  # FAT_CIGAM
)
_VERIFIED_SIGNED_RUNTIMES: set[str] = set()


def _is_macho_file(path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    try:
        with path.open("rb") as fh:
            return fh.read(4) in _MACHO_MAGICS
    except OSError:
        return False


def _runtime_loader_binaries(runtime_root: Path) -> list[Path]:
    candidates = [
        runtime_root / "bin" / "wine",
        runtime_root / "bin" / "wineserver",
        runtime_root / "lib" / "wine" / "x86_64-unix" / "wine",
    ]
    found: list[Path] = []
    seen: set[Path] = set()
    for p in candidates:
        if not p.exists():
            continue
        resolved = p.resolve()
        if resolved not in seen and _is_macho_file(resolved):
            seen.add(resolved)
            found.append(resolved)
    return found


def runtime_signature_status(runtime_root: Path) -> dict[str, Any]:
    """Verify ad-hoc / Apple code signatures on Wine loader Mach-O binaries."""
    binaries: list[dict[str, Any]] = []
    all_valid = True
    for bpath in _runtime_loader_binaries(runtime_root):
        res = subprocess.run(
            ["/usr/bin/codesign", "--verify", str(bpath)],
            capture_output=True,
            text=True,
            check=False,
        )
        ok = res.returncode == 0
        if not ok:
            all_valid = False
        detail = (res.stderr or res.stdout).strip()
        binaries.append({"path": str(bpath), "valid": ok, "detail": detail})
    return {"runtime": runtime_root.name, "valid": all_valid, "binaries": binaries}


def ensure_runtime_signed(runtime_root: Path, *, force: bool = False) -> list[str]:
    """Ensure Wine loader Mach-O binaries have valid code signatures (required for MetalFX/ANE)."""
    cache_key = str(runtime_root.resolve()) if runtime_root.exists() else str(runtime_root)
    if not force and cache_key in _VERIFIED_SIGNED_RUNTIMES:
        return []
    resigned: list[str] = []
    all_ok = True
    for bpath in _runtime_loader_binaries(runtime_root):
        needs_sign = force
        if not needs_sign:
            chk = subprocess.run(
                ["/usr/bin/codesign", "--verify", str(bpath)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            needs_sign = chk.returncode != 0
        if needs_sign:
            sign = subprocess.run(
                ["/usr/bin/codesign", "--force", "--sign", "-", str(bpath)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if sign.returncode == 0:
                resigned.append(str(bpath))
            else:
                all_ok = False
    if all_ok:
        _VERIFIED_SIGNED_RUNTIMES.add(cache_key)
    return resigned


def detect_d3dmetal_version(d3dmetal_ext_dir: Path | None) -> str | None:
    """Read D3DMetal.framework version (e.g. '4.0b3') from its Info.plist."""
    if d3dmetal_ext_dir is None:
        return None
    for rel in (
        Path("D3DMetal.framework/Versions/A/Resources/Info.plist"),
        Path("D3DMetal.framework/Resources/Info.plist"),
    ):
        plist_path = d3dmetal_ext_dir / rel
        if plist_path.is_file():
            try:
                with plist_path.open("rb") as fh:
                    info = plistlib.load(fh)
                ver = info.get("CFBundleShortVersionString") or info.get("CFBundleVersion")
                if ver:
                    return str(ver).strip()
            except (OSError, plistlib.InvalidFileException):
                pass
    return None


def find_no_app_nap_dylib() -> Path | None:
    """Locate the bundled universal libopengame_no_app_nap.dylib helper."""
    pkg_parent = Path(__file__).resolve().parent.parent
    candidates = (
        pkg_parent / "libopengame_no_app_nap.dylib",
        pkg_parent / "build" / "OpenGame.app" / "Contents" / "Resources" / "libopengame_no_app_nap.dylib",
        default_app_support_dir() / "lib" / "libopengame_no_app_nap.dylib",
    )
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def apply_app_nap_suppression(
    env: dict[str, str],
    config: BottleConfig,
    *,
    dylib_path: Path | None = None,
) -> bool:
    """Inject OpenGame's per-process App Nap guard into Wine game launches."""
    if not config.prevent_app_nap:
        env.pop("OPENGAME_DISABLE_APP_NAP", None)
        return False
    dylib = dylib_path if dylib_path is not None else find_no_app_nap_dylib()
    if dylib is None or not dylib.is_file():
        return False
    dylib_str = str(dylib)
    existing = [p for p in env.get("DYLD_INSERT_LIBRARIES", "").split(":") if p]
    if dylib_str not in existing:
        existing.append(dylib_str)
    env["DYLD_INSERT_LIBRARIES"] = ":".join(existing)
    env["OPENGAME_DISABLE_APP_NAP"] = "1"
    return True


def d3dmetal_shader_cache_dir() -> Path | None:
    """Return macOS's per-user D3DMetal compiled shader cache directory (`.../C/d3dm`)."""
    base: str | None = None
    try:
        base = os.confstr("CS_DARWIN_USER_CACHE_DIR")
    except (AttributeError, OSError, ValueError):
        base = None
    if not base:
        try:
            out = subprocess.check_output(
                ["/usr/bin/getconf", "DARWIN_USER_CACHE_DIR"],
                text=True,
                timeout=2.0,
            ).strip()
            if out:
                base = out
        except (OSError, subprocess.SubprocessError):
            return None
    return Path(base) / "d3dm"


def inspect_d3dmetal_shader_cache(cache_dir: Path | None = None) -> dict[str, Any]:
    """Summarize the D3DMetal compiled shader cache size and entry count."""
    d3dm_dir = cache_dir if cache_dir is not None else d3dmetal_shader_cache_dir()
    if d3dm_dir is None or not d3dm_dir.is_dir():
        return {
            "path": str(d3dm_dir) if d3dm_dir else None,
            "exists": False,
            "entries": 0,
            "size_bytes": 0,
        }
    entries = 0
    total_bytes = 0
    try:
        for child in d3dm_dir.iterdir():
            entries += 1
            if child.is_file():
                total_bytes += child.stat().st_size
            elif child.is_dir():
                for root, _, files in os.walk(child):
                    for f in files:
                        try:
                            total_bytes += (Path(root) / f).stat().st_size
                        except OSError:
                            pass
    except OSError:
        pass
    return {
        "path": str(d3dm_dir),
        "exists": True,
        "entries": entries,
        "size_bytes": total_bytes,
    }


def clear_d3dmetal_shader_cache(cache_dir: Path | None = None) -> dict[str, Any]:
    """Delete cached D3DMetal compiled shaders to resolve post-update corruption or stutters."""
    d3dm_dir = cache_dir if cache_dir is not None else d3dmetal_shader_cache_dir()
    before = inspect_d3dmetal_shader_cache(d3dm_dir)
    removed = 0
    if d3dm_dir is not None and d3dm_dir.is_dir():
        for child in list(d3dm_dir.iterdir()):
            try:
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
                else:
                    child.unlink()
                removed += 1
            except OSError:
                pass
    return {
        "path": before["path"],
        "removed_entries": removed,
        "freed_bytes": before["size_bytes"] if removed else 0,
    }


def _find_gptk_payload(root: Path) -> tuple[Path, Path | None, Path | None]:
    """Locate D3DMetal.framework, libd3dshared.dylib, and optional wine/ dir inside a mounted GPTK volume."""
    fw_candidates = [p for p in root.rglob("D3DMetal.framework") if p.is_dir()]
    if not fw_candidates:
        raise RuntimeErrorOpenGame(
            "D3DMetal.framework was not found inside this DMG. Select an Apple Game Porting Toolkit .dmg."
        )
    fw = fw_candidates[0]
    ext_dir = fw.parent
    libd3d = ext_dir / "libd3dshared.dylib"
    if not libd3d.is_file():
        found_lib = [p for p in root.rglob("libd3dshared.dylib") if p.is_file()]
        libd3d = found_lib[0] if found_lib else None

    wine_dir: Path | None = None
    for cand in (
        ext_dir.parent / "wine",
        root / "redist" / "lib" / "wine",
        root / "lib" / "wine",
    ):
        if cand.is_dir() and ((cand / "x86_64-windows").is_dir() or (cand / "x86_64-unix").is_dir()):
            wine_dir = cand
            break
    if wine_dir is None:
        win_dirs = [p.parent for p in root.rglob("x86_64-windows") if p.is_dir() and (p / "d3d12.dll").is_file()]
        if win_dirs:
            wine_dir = win_dirs[0]
    return fw, libd3d, wine_dir


def import_gptk_dmg(
    dmg_path: Path,
    *,
    runtimes_dir: Path | None = None,
) -> dict[str, Any]:
    """Upgrade D3DMetal inside installed OpenGame runtimes from a user-supplied Apple GPTK .dmg."""
    src_dmg = dmg_path.expanduser().resolve()
    if not src_dmg.is_file():
        raise RuntimeErrorOpenGame(f"GPTK disk image not found: {src_dmg}")

    runtimes = discover_runtimes(runtimes_dir=runtimes_dir)
    if not runtimes:
        raise RuntimeErrorOpenGame("No OpenGame Wine runtimes installed yet. Install the gaming engine first.")

    emit_progress(10.0, f"Mounting {src_dmg.name}...")
    mount_point = Path(tempfile.mkdtemp(prefix="opengame-gptk-"))
    attached = False
    try:
        res = subprocess.run(
            [
                "/usr/bin/hdiutil",
                "attach",
                "-nobrowse",
                "-readonly",
                "-mountpoint",
                str(mount_point),
                str(src_dmg),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            err = (res.stderr or res.stdout).strip()
            raise RuntimeErrorOpenGame(f"Failed to mount GPTK DMG: {err or 'hdiutil attach failed'}")
        attached = True

        emit_progress(35.0, "Inspecting Apple D3DMetal payload...")
        fw_src, libd3d_src, wine_src = _find_gptk_payload(mount_point)
        new_version = detect_d3dmetal_version(fw_src.parent) or "unknown"

        updated_names: list[str] = []
        total = max(len(runtimes), 1)
        for idx, rt in enumerate(runtimes, start=1):
            pct = 45.0 + 50.0 * (idx / total)
            emit_progress(pct, f"Updating D3DMetal ({new_version}) in {rt.name}...")
            ext_dst = rt.root / "renderer" / "d3dmetal" / "external"
            ext_dst.mkdir(parents=True, exist_ok=True)
            fw_dst = ext_dst / "D3DMetal.framework"
            if fw_dst.exists() or fw_dst.is_symlink():
                shutil.rmtree(fw_dst) if fw_dst.is_dir() and not fw_dst.is_symlink() else fw_dst.unlink()
            shutil.copytree(fw_src, fw_dst, symlinks=True)
            if libd3d_src is not None and libd3d_src.is_file():
                shutil.copy2(libd3d_src, ext_dst / "libd3dshared.dylib")

            if wine_src is not None:
                wine_dst = rt.root / "renderer" / "d3dmetal" / "wine"
                _copy_tree_contents(wine_src, wine_dst)

            subprocess.run(["/usr/bin/xattr", "-cr", str(rt.root / "renderer" / "d3dmetal")], check=False)
            ensure_runtime_signed(rt.root)
            updated_names.append(rt.name)

        emit_progress(100.0, f"Updated D3DMetal to {new_version} across {len(updated_names)} runtime(s).")
        return {
            "d3dmetal_version": new_version,
            "updated_runtimes": updated_names,
            "has_wine_dlls": wine_src is not None,
        }
    finally:
        if attached:
            subprocess.run(
                ["/usr/bin/hdiutil", "detach", str(mount_point), "-force"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        shutil.rmtree(mount_point, ignore_errors=True)


def _count_macos_log_matches(predicate: str, needle: str, *, minutes: int = 30) -> int | None:
    """Count matching lines in macOS unified logs over the last `minutes` (best-effort)."""
    if not Path("/usr/bin/log").is_file():
        return None
    try:
        res = subprocess.run(
            ["/usr/bin/log", "show", "--last", f"{minutes}m", "--predicate", predicate],
            capture_output=True,
            text=True,
            timeout=6.0,
            check=False,
        )
        if res.returncode != 0:
            return None
        return sum(1 for ln in res.stdout.splitlines() if needle in ln)
    except (OSError, subprocess.SubprocessError):
        return None


def run_system_diagnostics(
    *,
    runtimes_dir: Path | None = None,
    fix_signatures: bool = False,
) -> dict[str, Any]:
    """Inspect Rosetta, Wine signatures, D3DMetal, App Nap guard, shader cache, and macOS throttle logs."""
    from opengame.perf_tuner import detect_apple_silicon

    hw = detect_apple_silicon()
    rosetta_ok = Path("/Library/Apple/usr/share/rosetta/rosetta").exists()
    runtimes = discover_runtimes(runtimes_dir=runtimes_dir)

    resigned: list[str] = []
    runtime_checks: list[dict[str, Any]] = []
    for rt in runtimes:
        if fix_signatures:
            resigned.extend(ensure_runtime_signed(rt.root, force=False))
        sig = runtime_signature_status(rt.root)
        runtime_checks.append(
            {
                "name": rt.name,
                "version": rt.version,
                "d3dmetal_version": rt.d3dmetal_version,
                "signatures_valid": sig["valid"],
                "binaries": sig["binaries"],
            }
        )

    dylib = find_no_app_nap_dylib()
    shader_cache = inspect_d3dmetal_shader_cache()
    app_nap_events = _count_macos_log_matches(
        'process == "runningboardd" AND eventMessage CONTAINS "Set AppNap state" AND eventMessage CONTAINS "wine"',
        "cpu:Y",
    )
    gpu_evict_events = _count_macos_log_matches(
        'process == "kernel" AND eventMessage CONTAINS "FAILED To Free"',
        "FAILED To Free",
    )

    return {
        "hardware": hw.to_dict(),
        "rosetta_installed": rosetta_ok,
        "app_nap_guard_available": dylib is not None,
        "app_nap_guard_path": str(dylib) if dylib else None,
        "runtimes": runtime_checks,
        "resigned_binaries": resigned,
        "d3dmetal_shader_cache": shader_cache,
        "recent_app_nap_throttle_events": app_nap_events,
        "recent_gpu_memory_eviction_events": gpu_evict_events,
    }


class RuntimeErrorOpenGame(RuntimeError):
    """Raised when runtime installation or lookup fails."""


def default_app_support_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "OpenGame"


def default_runtimes_dir() -> Path:
    return default_app_support_dir() / "Runtimes"


def default_cache_dir() -> Path:
    return Path.home() / "Library" / "Caches" / "OpenGame"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(512 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_downloaded_artifact(
    path: Path,
    *,
    expected_sha256: str | None = None,
) -> tuple[bool, str]:
    """Verify integrity of a downloaded/cached archive or executable (not just file size)."""
    if not path.is_file() or path.stat().st_size <= 128:
        return False, "file missing or empty"

    if expected_sha256:
        actual = file_sha256(path)
        if actual.lower() != expected_sha256.strip().lower():
            return False, f"SHA-256 mismatch (expected {expected_sha256[:12]}…, got {actual[:12]}…)"

    # Also verify cached sidecar SHA-256 if one was recorded when downloaded
    sha_sidecar = path.with_name(path.name + ".sha256")
    if sha_sidecar.is_file() and not expected_sha256:
        try:
            recorded = sha_sidecar.read_text(encoding="utf-8").strip().split()[0].lower()
            if len(recorded) == 64:
                actual = file_sha256(path)
                if actual != recorded:
                    return False, "cached file failed recorded SHA-256 check"
        except OSError:
            pass

    low = path.name.lower()
    if low.endswith(".exe"):
        try:
            with path.open("rb") as fh:
                if fh.read(2) != b"MZ":
                    return False, "executable missing MZ PE header (possibly HTML error page)"
        except OSError as exc:
            return False, str(exc)
    elif low.endswith(".msi"):
        try:
            with path.open("rb") as fh:
                if fh.read(4) != b"\xd0\xcf\x11\xe0":
                    return False, "MSI missing OLE compound file header"
        except OSError as exc:
            return False, str(exc)
    elif low.endswith((".tar.gz", ".tgz")):
        try:
            with tarfile.open(path, "r:gz") as tf:
                tf.getmembers()
        except (tarfile.TarError, EOFError, OSError) as exc:
            return False, f"corrupt gzip tar archive: {exc}"
    elif low.endswith(".tar.xz"):
        res = subprocess.run(
            ["/usr/bin/tar", "-tJf", str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            return False, f"corrupt xz tar archive: {(res.stderr or '').strip()[:120]}"
    elif low.endswith(".zip"):
        try:
            with zipfile.ZipFile(path, "r") as zf:
                bad = zf.testzip()
                if bad is not None:
                    return False, f"corrupt zip member: {bad}"
        except (zipfile.BadZipFile, OSError) as exc:
            return False, f"corrupt zip archive: {exc}"

    return True, "ok"


def download_with_progress(
    url: str,
    dest: Path,
    *,
    label: str,
    pct_start: float = 0.0,
    pct_end: float = 100.0,
    expected_sha256: str | None = None,
) -> Path:
    """Download ``url`` to ``dest`` with progress reporting and integrity/SHA-256 verification."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        ok, reason = verify_downloaded_artifact(dest, expected_sha256=expected_sha256)
        if ok:
            emit_progress(pct_end, f"Using verified cached {label}")
            return dest
        emit_progress(pct_start, f"Cached {label} invalid ({reason}); re-downloading...")
        dest.unlink(missing_ok=True)
        dest.with_name(dest.name + ".sha256").unlink(missing_ok=True)

    # Reuse prior OpenBottle cache only if it passes integrity validation
    for legacy in (
        Path.home() / "Library" / "Caches" / "OpenBottle" / dest.name,
        Path.home() / "Library" / "Caches" / "OpenBottle" / "installers" / dest.name,
    ):
        if legacy.is_file():
            ok, _ = verify_downloaded_artifact(legacy, expected_sha256=expected_sha256)
            if ok:
                shutil.copy2(legacy, dest)
                dest.with_name(dest.name + ".sha256").write_text(
                    file_sha256(dest) + "\n", encoding="utf-8"
                )
                emit_progress(pct_end, f"Copied verified cached {label}")
                return dest

    req = urllib.request.Request(url, headers={"User-Agent": "OpenGame/1.1 (macOS; arm64)"})
    tmp = dest.with_suffix(dest.suffix + ".part")
    emit_progress(pct_start, f"Connecting to download {label}...")

    try:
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
            if total > 0 and downloaded != total:
                raise RuntimeErrorOpenGame(
                    f"Truncated download for {label}: received {downloaded} of {total} bytes."
                )

        # Validate temp file using the target's extension rules before moving into place
        probe_path = tmp.with_name(f".verify_{dest.name}")
        tmp.replace(probe_path)
        ok, reason = verify_downloaded_artifact(probe_path, expected_sha256=expected_sha256)
        if not ok:
            probe_path.unlink(missing_ok=True)
            raise RuntimeErrorOpenGame(f"Downloaded {label} failed integrity verification: {reason}")
        digest = file_sha256(probe_path)
        probe_path.replace(dest)
        dest.with_name(dest.name + ".sha256").write_text(digest + "\n", encoding="utf-8")
    except Exception:
        tmp.unlink(missing_ok=True)
        raise

    emit_progress(pct_end, f"Downloaded and verified {label}")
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
    # Re-sign Wine binaries ad-hoc after install_name_tool so macOS Neural Engine / MetalFX temporal works
    ensure_runtime_signed(target, force=True)

    inspected = inspect_runtime_dir(target)
    if inspected is None:
        raise RuntimeErrorOpenGame(f"Failed to validate assembled runtime at {target}")
    return inspected


def install_opengame_runtime(
    *,
    runtimes_dir: Path | None = None,
    cache_dir: Path | None = None,
    force: bool = False,
    use_latest: bool = True,
) -> RuntimeInfo:
    """Download and assemble Wine 11.0 (primary) + Compatibility Core + DXMT + D3DMetal + DXVK."""
    from opengame.updater import resolve_latest_runtime_assets, write_runtime_manifest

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

    cx24_url, cx24_arch, cx24_sha = ENGINE_CX24_URL, ENGINE_CX24_ARCHIVE, ENGINE_CX24_SHA256
    w11_url, w11_arch, w11_sha = ENGINE_WINE11_URL, ENGINE_WINE11_ARCHIVE, ENGINE_WINE11_SHA256
    tpl_url, tpl_arch, tpl_sha = TEMPLATE_URL, TEMPLATE_ARCHIVE, TEMPLATE_SHA256
    dxmt_url, dxmt_arch, dxmt_ver, dxmt_sha = DXMT_URL, DXMT_ARCHIVE, "v0.80", DXMT_SHA256

    if use_latest:
        emit_progress(1.0, "Checking latest Wine, Template, and DXMT releases...")
        resolved = resolve_latest_runtime_assets()
        cx24_url, cx24_arch, cx24_sha = resolved["cx24"]["url"], resolved["cx24"]["name"], resolved["cx24"].get("sha256")
        w11_url, w11_arch, w11_sha = resolved["wine11"]["url"], resolved["wine11"]["name"], resolved["wine11"].get("sha256")
        tpl_url, tpl_arch, tpl_sha = resolved["template"]["url"], resolved["template"]["name"], resolved["template"].get("sha256")
        dxmt_url, dxmt_arch = resolved["dxmt"]["url"], resolved["dxmt"]["name"]
        dxmt_ver = resolved["dxmt"]["version"]
        dxmt_sha = resolved["dxmt"].get("sha256")

    cx24_tar = download_with_progress(
        cx24_url,
        cache / cx24_arch,
        label="Wine 24.0.7 Compatibility Core",
        pct_start=2.0,
        pct_end=35.0,
        expected_sha256=cx24_sha,
    )
    w11_tar = download_with_progress(
        w11_url,
        cache / w11_arch,
        label="Wine 11.0 Gaming Engine",
        pct_start=35.0,
        pct_end=60.0,
        expected_sha256=w11_sha,
    )
    template_tar = download_with_progress(
        tpl_url,
        cache / tpl_arch,
        label="Graphics Frameworks (MoltenVK, D3DMetal, DXVK, GStreamer)",
        pct_start=60.0,
        pct_end=82.0,
        expected_sha256=tpl_sha,
    )
    dxmt_tar = download_with_progress(
        dxmt_url,
        cache / dxmt_arch,
        label=f"DXMT {dxmt_ver} Metal Backend",
        pct_start=82.0,
        pct_end=88.0,
        expected_sha256=dxmt_sha,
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
    if not dxmt_v_dirs:
        dxmt_v_dirs = [p for p in dxmt_extract.rglob("x86_64-windows") if p.is_dir()]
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
    write_runtime_manifest(
        compat_rt.root,
        {"dxmt_version": dxmt_ver, "dxmt_archive": dxmt_arch, "engine_archive": cx24_arch, "template_archive": tpl_arch},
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
        write_runtime_manifest(
            primary.root,
            {"dxmt_version": dxmt_ver, "dxmt_archive": dxmt_arch, "engine_archive": w11_arch, "template_archive": tpl_arch},
        )
        primary = inspect_runtime_dir(primary.root) or primary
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
    # Auto-recover any DXMT swap interrupted mid-rename (e.g. SIGKILL between wine -> wine.prev and wine.new -> wine)
    if (root / "renderer" / "dxmt").is_dir() and not (root / "renderer" / "dxmt" / "wine").is_dir():
        try:
            from opengame.updater import recover_dxmt_swap

            recover_dxmt_swap(root)
        except Exception:
            pass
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

    manifest_dxmt: str | None = None
    manifest_file = root / ".opengame_manifest.json"
    if manifest_file.is_file():
        try:
            mdata = json.loads(manifest_file.read_text(encoding="utf-8"))
            if isinstance(mdata, dict) and mdata.get("dxmt_version"):
                manifest_dxmt = str(mdata["dxmt_version"])
        except (OSError, json.JSONDecodeError):
            pass
    if manifest_dxmt is None and dxmt_wine and dxmt_wine.is_dir():
        manifest_dxmt = "v0.80"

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
        d3dmetal_version=detect_d3dmetal_version(d3dm_ext if d3dm_ext.is_dir() else None),
        dxmt_version=manifest_dxmt,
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
        "OPENGAME_DISABLE_APP_NAP",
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
    # Prevent Wine from hijacking macOS file associations, spawning winedbg, or loading Steam DX overlay
    overrides.setdefault("winemenubuilder.exe", "b")
    overrides.setdefault("winedbg.exe", "d")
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
