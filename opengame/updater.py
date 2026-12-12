"""Dynamic DXMT & Wine engine release resolver and hot-updater for OpenGame.

Queries GitHub Releases for `3Shain/dxmt`, `Sikarugir-App/Engines`, and
`Sikarugir-App/Template` with graceful offline fallback to pinned verified defaults.
Supports lightweight DXMT hot-updates across installed runtimes without re-downloading
hundreds of megabytes of Wine archives.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shutil
import subprocess
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterator

from opengame.progress import emit_progress
from opengame.runtime import (
    DXMT_ARCHIVE,
    DXMT_SHA256,
    DXMT_URL,
    ENGINE_CX24_ARCHIVE,
    ENGINE_CX24_SHA256,
    ENGINE_CX24_URL,
    ENGINE_WINE11_ARCHIVE,
    ENGINE_WINE11_SHA256,
    ENGINE_WINE11_URL,
    OPENGAME_CX24_NAME,
    OPENGAME_WINE11_NAME,
    TEMPLATE_ARCHIVE,
    TEMPLATE_SHA256,
    TEMPLATE_URL,
    RuntimeErrorOpenGame,
    _copy_tree_contents,
    default_cache_dir,
    default_runtimes_dir,
    discover_runtimes,
    download_with_progress,
    ensure_runtime_signed,
)

DXMT_RELEASES_API = "https://api.github.com/repos/3Shain/dxmt/releases/latest"
ENGINES_RELEASES_API = "https://api.github.com/repos/Sikarugir-App/Engines/releases"
TEMPLATE_RELEASES_API = "https://api.github.com/repos/Sikarugir-App/Template/releases"

MANIFEST_FILENAME = ".opengame_manifest.json"


def _version_tuple(text: str) -> tuple[int, ...]:
    """Extract numeric version segments for reliable semantic comparison."""
    nums = [int(m) for m in re.findall(r"\d+", text)]
    return tuple(nums) if nums else (0,)


def _extract_dxmt_version_from_name(name: str) -> str:
    m = re.search(r"v?(\d+\.\d+(?:\.\d+)?)", name)
    return f"v{m.group(1)}" if m else name


def _fetch_json(url: str, *, timeout: float = 10.0) -> Any:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "OpenGame/1.1 (macOS; arm64)",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def read_runtime_manifest(runtime_root: Path) -> dict[str, Any]:
    mpath = runtime_root / MANIFEST_FILENAME
    if not mpath.is_file():
        return {}
    try:
        data = json.loads(mpath.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def write_runtime_manifest(runtime_root: Path, updates: dict[str, Any]) -> dict[str, Any]:
    data = read_runtime_manifest(runtime_root)
    data.update({k: v for k, v in updates.items() if v is not None})
    data["updated_at"] = int(time.time())
    mpath = runtime_root / MANIFEST_FILENAME
    tmp = mpath.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(mpath)
    return data


def _extract_sha256_digest(asset: dict[str, Any]) -> str | None:
    raw = str(asset.get("digest") or "").strip()
    if raw.lower().startswith("sha256:"):
        cand = raw.split(":", 1)[1].strip().lower()
        if len(cand) == 64:
            return cand
    return None


def _pick_latest_asset(
    releases: list[dict[str, Any]],
    pattern: str,
) -> tuple[str, str, str | None] | None:
    rx = re.compile(pattern)
    best: tuple[tuple[int, ...], str, str, str | None] | None = None
    for rel in releases:
        for asset in rel.get("assets", []) or []:
            name = str(asset.get("name") or "")
            url = str(asset.get("browser_download_url") or "")
            if not name or not url:
                continue
            m = rx.match(name)
            if not m:
                continue
            ver = _version_tuple(m.group(1))
            if best is None or ver > best[0]:
                best = (ver, name, url, _extract_sha256_digest(asset))
    if best is None:
        return None
    return best[1], best[2], best[3]


def _pick_dxmt_asset(release: dict[str, Any]) -> tuple[str, str, str, str | None] | None:
    tag = str(release.get("tag_name") or "").strip()
    assets = release.get("assets", []) or []
    # Prefer `-builtin.tar.gz` if published, otherwise `dxmt-v*.tar.gz`
    builtin_cand: tuple[str, str, str | None] | None = None
    generic_cand: tuple[str, str, str | None] | None = None
    for asset in assets:
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if not name.endswith(".tar.gz") or not url:
            continue
        digest = _extract_sha256_digest(asset)
        if "builtin" in name.lower():
            builtin_cand = (name, url, digest)
            break
        if name.lower().startswith("dxmt-"):
            generic_cand = (name, url, digest)
    chosen = builtin_cand or generic_cand
    if chosen is None:
        return None
    version = tag if tag.startswith("v") else _extract_dxmt_version_from_name(chosen[0])
    return version, chosen[0], chosen[1], chosen[2]


def resolve_latest_runtime_assets(*, timeout: float = 10.0) -> dict[str, Any]:
    """Resolve latest upstream DXMT, Wine 11, CX24, and Template URLs + SHA-256 digests."""
    result: dict[str, Any] = {
        "online": False,
        "errors": [],
        "dxmt": {
            "version": _extract_dxmt_version_from_name(DXMT_ARCHIVE),
            "name": DXMT_ARCHIVE,
            "url": DXMT_URL,
            "sha256": DXMT_SHA256,
        },
        "wine11": {
            "version": ENGINE_WINE11_ARCHIVE,
            "name": ENGINE_WINE11_ARCHIVE,
            "url": ENGINE_WINE11_URL,
            "sha256": ENGINE_WINE11_SHA256,
        },
        "cx24": {
            "version": ENGINE_CX24_ARCHIVE,
            "name": ENGINE_CX24_ARCHIVE,
            "url": ENGINE_CX24_URL,
            "sha256": ENGINE_CX24_SHA256,
        },
        "template": {
            "version": TEMPLATE_ARCHIVE,
            "name": TEMPLATE_ARCHIVE,
            "url": TEMPLATE_URL,
            "sha256": TEMPLATE_SHA256,
        },
    }

    any_online = False

    try:
        dxmt_rel = _fetch_json(DXMT_RELEASES_API, timeout=timeout)
        if isinstance(dxmt_rel, dict):
            picked = _pick_dxmt_asset(dxmt_rel)
            if picked is not None:
                result["dxmt"] = {"version": picked[0], "name": picked[1], "url": picked[2], "sha256": picked[3]}
                any_online = True
    except (OSError, ValueError, urllib.error.URLError, json.JSONDecodeError) as exc:
        result["errors"].append(f"dxmt: {exc}")

    try:
        eng_rels = _fetch_json(ENGINES_RELEASES_API, timeout=timeout)
        if isinstance(eng_rels, list):
            any_online = True
            w11 = _pick_latest_asset(eng_rels, r"^WS12WineSikarugir(11(?:\.\d+)+(?:_\d+)?)\.tar\.xz$")
            if w11 is not None:
                result["wine11"] = {"version": w11[0], "name": w11[0], "url": w11[1], "sha256": w11[2]}
            cx24 = _pick_latest_asset(eng_rels, r"^WS12WineCX(24(?:\.\d+)+(?:_\d+)?)\.tar\.xz$")
            if cx24 is not None:
                result["cx24"] = {"version": cx24[0], "name": cx24[0], "url": cx24[1], "sha256": cx24[2]}
    except (OSError, ValueError, urllib.error.URLError, json.JSONDecodeError) as exc:
        result["errors"].append(f"engines: {exc}")

    try:
        tpl_rels = _fetch_json(TEMPLATE_RELEASES_API, timeout=timeout)
        if isinstance(tpl_rels, list):
            any_online = True
            tpl = _pick_latest_asset(tpl_rels, r"^Template-(\d+(?:\.\d+)+)\.tar\.xz$")
            if tpl is not None:
                result["template"] = {"version": tpl[0], "name": tpl[0], "url": tpl[1], "sha256": tpl[2]}
    except (OSError, ValueError, urllib.error.URLError, json.JSONDecodeError) as exc:
        result["errors"].append(f"template: {exc}")

    result["online"] = any_online
    return result


def check_engine_updates(
    *,
    runtimes_dir: Path | None = None,
    timeout: float = 10.0,
    resolved_assets: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare installed OpenGame runtimes against latest upstream DXMT/Wine/Template releases."""
    latest = resolved_assets if resolved_assets is not None else resolve_latest_runtime_assets(timeout=timeout)
    runtimes = [r for r in discover_runtimes(runtimes_dir=runtimes_dir) if r.source == "opengame"]

    latest_dxmt = str(latest["dxmt"]["version"])
    latest_tpl = str(latest["template"]["name"])
    latest_w11 = str(latest["wine11"]["name"])

    rt_reports: list[dict[str, Any]] = []
    any_dxmt_update = False
    any_engine_update = False

    for rt in runtimes:
        manifest = read_runtime_manifest(rt.root)
        inst_dxmt = str(manifest.get("dxmt_version") or rt.dxmt_version or "v0.80")
        inst_tpl = str(manifest.get("template_archive") or TEMPLATE_ARCHIVE)
        default_eng = ENGINE_WINE11_ARCHIVE if rt.name == OPENGAME_WINE11_NAME else ENGINE_CX24_ARCHIVE
        inst_eng = str(manifest.get("engine_archive") or default_eng)

        dxmt_outdated = _version_tuple(latest_dxmt) > _version_tuple(inst_dxmt)
        tpl_outdated = _version_tuple(latest_tpl) > _version_tuple(inst_tpl)
        target_eng = latest_w11 if rt.name == OPENGAME_WINE11_NAME else str(latest["cx24"]["name"])
        eng_outdated = _version_tuple(target_eng) > _version_tuple(inst_eng)

        if dxmt_outdated:
            any_dxmt_update = True
        if tpl_outdated or eng_outdated:
            any_engine_update = True

        rt_reports.append(
            {
                "name": rt.name,
                "installed_dxmt": inst_dxmt,
                "latest_dxmt": latest_dxmt,
                "dxmt_update_available": dxmt_outdated,
                "dxmt_rollback_available": (rt.root / "renderer" / "dxmt" / "wine.prev").is_dir(),
                "previous_dxmt": manifest.get("previous_dxmt_version"),
                "installed_engine": inst_eng,
                "latest_engine": target_eng,
                "engine_update_available": eng_outdated,
                "installed_template": inst_tpl,
                "latest_template": latest_tpl,
                "template_update_available": tpl_outdated,
            }
        )

    installed_dxmt_summary = rt_reports[0]["installed_dxmt"] if rt_reports else None
    any_rollback = any(r["dxmt_rollback_available"] for r in rt_reports)
    return {
        "online": bool(latest["online"]),
        "updates_available": any_dxmt_update or any_engine_update,
        "dxmt_update_available": any_dxmt_update,
        "dxmt_rollback_available": any_rollback,
        "engine_update_available": any_engine_update,
        "installed_dxmt": installed_dxmt_summary,
        "latest_dxmt": latest_dxmt,
        "latest_wine11": latest_w11,
        "latest_template": latest_tpl,
        "dxmt_url": latest["dxmt"]["url"],
        "runtimes": rt_reports,
        "errors": list(latest.get("errors", [])),
    }


def _find_dxmt_wine_payload(extract_dir: Path) -> Path:
    """Locate the directory containing `x86_64-unix` and `x86_64-windows` inside an extracted DXMT tarball."""
    unix_dirs = [p for p in extract_dir.rglob("x86_64-unix") if p.is_dir()]
    if unix_dirs:
        return unix_dirs[0].parent
    win_dirs = [p for p in extract_dir.rglob("x86_64-windows") if p.is_dir()]
    if win_dirs:
        return win_dirs[0].parent
    raise RuntimeErrorOpenGame("DXMT archive did not contain x86_64-unix or x86_64-windows directories.")


def _validate_dxmt_payload(payload_dir: Path) -> None:
    """Validate that a staged DXMT payload contains required Windows DLLs and Unix Wine modules."""
    win64 = payload_dir / "x86_64-windows"
    unix64 = payload_dir / "x86_64-unix"
    if not win64.is_dir():
        raise RuntimeErrorOpenGame(f"DXMT payload missing x86_64-windows in {payload_dir}")
    has_d3d11 = (win64 / "d3d11.dll").is_file()
    has_dxgi = (win64 / "dxgi.dll").is_file()
    if not (has_d3d11 or has_dxgi):
        raise RuntimeErrorOpenGame("DXMT payload x86_64-windows missing both d3d11.dll and dxgi.dll")
    if unix64.is_dir():
        so_files = list(unix64.glob("*.so"))
        if not so_files:
            raise RuntimeErrorOpenGame("DXMT payload x86_64-unix contains no .so modules")


def _is_valid_dxmt_dir(path: Path) -> bool:
    if not path.is_dir():
        return False
    try:
        _validate_dxmt_payload(path)
        return True
    except RuntimeErrorOpenGame:
        return False


@contextlib.contextmanager
def _dxmt_swap_lock(runtime_root: Path, *, blocking: bool = False) -> Iterator[bool]:
    """Advisory OS file lock (`fcntl.flock`) protecting `renderer/dxmt/` during staging/swap/rollback."""
    dxmt_base = runtime_root / "renderer" / "dxmt"
    dxmt_base.mkdir(parents=True, exist_ok=True)
    lock_path = dxmt_base / ".dxmt.lock"
    fh = lock_path.open("a+", encoding="utf-8")
    acquired = False
    try:
        flags = fcntl.LOCK_EX if blocking else (fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            fcntl.flock(fh.fileno(), flags)
            acquired = True
        except BlockingIOError:
            acquired = False
        yield acquired
    finally:
        if acquired:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()


def _recover_dxmt_swap_locked(runtime_root: Path) -> str | None:
    """Internal DXMT recovery helper — MUST be called while holding `_dxmt_swap_lock`."""
    dxmt_base = runtime_root / "renderer" / "dxmt"
    if not dxmt_base.is_dir():
        return None
    live_dir = dxmt_base / "wine"
    staged_dir = dxmt_base / "wine.new"
    prev_dir = dxmt_base / "wine.prev"
    stale_prev = dxmt_base / "wine.prev.old"
    rollback_tmp = dxmt_base / "wine.rollback_tmp"

    action: str | None = None
    if not live_dir.is_dir():
        if _is_valid_dxmt_dir(staged_dir):
            os.rename(staged_dir, live_dir)
            action = "completed_swap"
        elif _is_valid_dxmt_dir(prev_dir):
            os.rename(prev_dir, live_dir)
            if _is_valid_dxmt_dir(stale_prev):
                os.rename(stale_prev, prev_dir)
            action = "restored_backup"
        elif _is_valid_dxmt_dir(rollback_tmp):
            os.rename(rollback_tmp, live_dir)
            action = "restored_rollback_tmp"

    if live_dir.is_dir():
        if not prev_dir.is_dir() and _is_valid_dxmt_dir(stale_prev):
            os.rename(stale_prev, prev_dir)
        for junk in (staged_dir, stale_prev, rollback_tmp):
            if junk.exists():
                shutil.rmtree(junk, ignore_errors=True)
    return action


def recover_dxmt_swap(runtime_root: Path) -> str | None:
    """Recover from a SIGKILL/interrupted DXMT swap only when no update/rollback holds the lock."""
    dxmt_base = runtime_root / "renderer" / "dxmt"
    if not dxmt_base.is_dir():
        return None
    with _dxmt_swap_lock(runtime_root, blocking=False) as locked:
        if not locked:
            # An active DXMT update or rollback is currently running — never touch its staging dir!
            return None
        return _recover_dxmt_swap_locked(runtime_root)


def _atomic_swap_dxmt_dir_locked(runtime_root: Path, payload_dir: Path) -> bool:
    """Internal DXMT stage/validate/swap helper — MUST be called while holding `_dxmt_swap_lock`."""
    _recover_dxmt_swap_locked(runtime_root)
    dxmt_base = runtime_root / "renderer" / "dxmt"
    dxmt_base.mkdir(parents=True, exist_ok=True)
    live_dir = dxmt_base / "wine"
    staged_dir = dxmt_base / "wine.new"
    prev_dir = dxmt_base / "wine.prev"
    stale_prev = dxmt_base / "wine.prev.old"

    for cleanup in (staged_dir, stale_prev):
        if cleanup.exists():
            shutil.rmtree(cleanup)

    _copy_tree_contents(payload_dir, staged_dir)
    _validate_dxmt_payload(staged_dir)
    subprocess.run(["xattr", "-cr", str(staged_dir)], check=False)

    had_prev = False
    moved_live_to_prev = False
    try:
        if prev_dir.exists():
            os.rename(prev_dir, stale_prev)
            had_prev = True
        if live_dir.exists():
            os.rename(live_dir, prev_dir)
            moved_live_to_prev = True
        os.rename(staged_dir, live_dir)
    except Exception:
        # Automatic rollback if swap failed mid-way
        if moved_live_to_prev and prev_dir.exists() and not live_dir.exists():
            os.rename(prev_dir, live_dir)
        if had_prev and stale_prev.exists() and not prev_dir.exists():
            os.rename(stale_prev, prev_dir)
        if staged_dir.exists():
            shutil.rmtree(staged_dir, ignore_errors=True)
        raise
    else:
        if stale_prev.exists():
            shutil.rmtree(stale_prev, ignore_errors=True)
    return moved_live_to_prev


def _atomic_swap_dxmt_dir(runtime_root: Path, payload_dir: Path) -> bool:
    """Stage, validate, backup previous renderer to `wine.prev`, and atomically swap under lock."""
    with _dxmt_swap_lock(runtime_root, blocking=False) as locked:
        if not locked:
            raise RuntimeErrorOpenGame(
                f"Another DXMT update or rollback is already in progress for {runtime_root.name}."
            )
        return _atomic_swap_dxmt_dir_locked(runtime_root, payload_dir)


def update_dxmt_in_runtimes(
    *,
    runtimes_dir: Path | None = None,
    cache_dir: Path | None = None,
    resolved_assets: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stage, validate, and atomically swap latest DXMT into installed runtimes with `.prev` rollback."""
    rt_root = (runtimes_dir or default_runtimes_dir()).expanduser()
    runtimes = [r for r in discover_runtimes(runtimes_dir=rt_root) if r.source == "opengame"]
    if not runtimes:
        raise RuntimeErrorOpenGame("No OpenGame Wine runtimes installed yet. Install the engine first.")

    emit_progress(5.0, "Checking latest DXMT release on GitHub...")
    latest = resolved_assets if resolved_assets is not None else resolve_latest_runtime_assets()
    dxmt_info = latest["dxmt"]
    dxmt_ver = str(dxmt_info["version"])
    dxmt_name = str(dxmt_info["name"])
    dxmt_url = str(dxmt_info["url"])
    dxmt_sha = dxmt_info.get("sha256")

    cache = (cache_dir or default_cache_dir()).expanduser()
    tar_path = download_with_progress(
        dxmt_url,
        cache / dxmt_name,
        label=f"DXMT {dxmt_ver}",
        pct_start=12.0,
        pct_end=68.0,
        expected_sha256=str(dxmt_sha) if dxmt_sha else None,
    )

    stage = cache / "dxmt-update-stage"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)

    try:
        emit_progress(72.0, f"Extracting and validating DXMT {dxmt_ver}...")
        with tarfile.open(tar_path, "r:gz") as tf:
            if hasattr(tarfile, "data_filter"):
                tf.extractall(stage, filter="data")
            else:
                tf.extractall(stage)

        dxmt_payload = _find_dxmt_wine_payload(stage)
        _validate_dxmt_payload(dxmt_payload)
        updated: list[str] = []

        for idx, rt in enumerate(runtimes):
            pct = 78.0 + (idx / max(1, len(runtimes))) * 18.0
            emit_progress(pct, f"Staging & swapping DXMT {dxmt_ver} in {rt.name}...")
            with _dxmt_swap_lock(rt.root, blocking=False) as locked:
                if not locked:
                    raise RuntimeErrorOpenGame(
                        f"Another DXMT update or rollback is already in progress for {rt.name}."
                    )
                old_manifest = read_runtime_manifest(rt.root)
                prev_ver = str(old_manifest.get("dxmt_version") or rt.dxmt_version or "v0.80")
                backed_up = _atomic_swap_dxmt_dir_locked(rt.root, dxmt_payload)
                write_runtime_manifest(
                    rt.root,
                    {
                        "dxmt_version": dxmt_ver,
                        "dxmt_archive": dxmt_name,
                        "previous_dxmt_version": prev_ver if backed_up else old_manifest.get("previous_dxmt_version"),
                    },
                )
                ensure_runtime_signed(rt.root)
            updated.append(rt.name)

        emit_progress(100.0, f"Updated DXMT to {dxmt_ver} across {len(updated)} runtime(s) (previous backed up).")
        return {
            "dxmt_version": dxmt_ver,
            "dxmt_archive": dxmt_name,
            "updated_runtimes": updated,
            "rollback_available": True,
            "online": bool(latest.get("online", False)),
        }
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def rollback_dxmt_in_runtimes(*, runtimes_dir: Path | None = None) -> dict[str, Any]:
    """Atomically roll back DXMT from `renderer/dxmt/wine.prev` in installed OpenGame runtimes."""
    rt_root = (runtimes_dir or default_runtimes_dir()).expanduser()
    runtimes = [r for r in discover_runtimes(runtimes_dir=rt_root) if r.source == "opengame"]
    rolled_back: list[str] = []
    restored_version: str | None = None

    for rt in runtimes:
        with _dxmt_swap_lock(rt.root, blocking=False) as locked:
            if not locked:
                raise RuntimeErrorOpenGame(
                    f"Another DXMT update or rollback is already in progress for {rt.name}."
                )
            _recover_dxmt_swap_locked(rt.root)
            dxmt_base = rt.root / "renderer" / "dxmt"
            live_dir = dxmt_base / "wine"
            prev_dir = dxmt_base / "wine.prev"
            if not prev_dir.is_dir():
                continue
            _validate_dxmt_payload(prev_dir)
            tmp_dir = dxmt_base / "wine.rollback_tmp"
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir)
            if live_dir.exists():
                os.rename(live_dir, tmp_dir)
            try:
                os.rename(prev_dir, live_dir)
                if tmp_dir.exists():
                    os.rename(tmp_dir, prev_dir)
            except Exception:
                if not live_dir.exists() and tmp_dir.exists():
                    os.rename(tmp_dir, live_dir)
                raise

            manifest = read_runtime_manifest(rt.root)
            cur_ver = str(manifest.get("dxmt_version") or rt.dxmt_version or "unknown")
            prev_ver = str(manifest.get("previous_dxmt_version") or "v0.80")
            write_runtime_manifest(
                rt.root,
                {"dxmt_version": prev_ver, "previous_dxmt_version": cur_ver},
            )
            ensure_runtime_signed(rt.root)
            rolled_back.append(rt.name)
            restored_version = prev_ver

    if not rolled_back:
        raise RuntimeErrorOpenGame("No previous DXMT backup (wine.prev) available to roll back.")

    return {
        "rolled_back_runtimes": rolled_back,
        "dxmt_version": restored_version,
    }
