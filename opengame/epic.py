"""Native Epic Games Store integration powered by open-source legendary + OpenGame Wine bottles."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterator

from opengame.bottle import BottleError, BottleManager
from opengame.catalog import install_vcrun2022
from opengame.models import GraphicsBackend, SyncMode, WindowsVersion
from opengame.progress import emit_progress
from opengame.runtime import (
    OPENGAME_WINE11_NAME,
    apply_app_nap_suppression,
    build_wine_env,
    default_app_support_dir,
    ensure_runtime_signed,
    install_opengame_runtime,
    select_runtime,
)

EPIC_AUTH_URL = (
    "https://www.epicgames.com/id/login?redirectUrl="
    "https%3A%2F%2Fwww.epicgames.com%2Fid%2Fapi%2Fredirect"
    "%3FclientId%3D34a02cf8f4414e29b15921876da36f9a%26responseType%3Dcode"
)
DEFAULT_EPIC_BOTTLE = "EpicGames"


def default_legendary_bin() -> Path:
    return default_app_support_dir() / "Tools" / "legendary-venv" / "bin" / "legendary"


def _sanitized_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """Drop broken or ephemeral proxy CA paths so TLS verification uses real certs."""
    env = dict(os.environ if base is None else base)
    stale_proxy = False
    for key in ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "SSL_CERT_FILE", "PIP_CERT", "AWS_CA_BUNDLE"):
        val = env.get(key)
        if val and (not os.path.exists(val) or os.path.basename(val).startswith("proxy_cert_")):
            env.pop(key, None)
            stale_proxy = True
    if stale_proxy:
        for pkey in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            pval = env.get(pkey, "")
            if "127.0.0.1" in pval or "localhost" in pval:
                env.pop(pkey, None)
    return env


def ensure_legendary() -> Path:
    """Return path to `legendary` CLI, installing it into an isolated venv if missing."""
    lbin = default_legendary_bin()
    if lbin.is_file() and os.access(lbin, os.X_OK):
        return lbin

    venv_dir = lbin.parent.parent
    emit_progress(15.0, "Setting up Epic Games backend (legendary)...")
    env = _sanitized_env()
    subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True, env=env)
    pip_bin = venv_dir / "bin" / "pip"
    subprocess.run(
        [str(pip_bin), "install", "--no-cache-dir", "-q", "legendary-gl"],
        check=True,
        env=env,
    )
    if not lbin.is_file():
        raise BottleError("Failed to install legendary-gl into OpenGame Tools")
    emit_progress(100.0, "Epic Games backend ready.")
    return lbin


def _run_legendary(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    lbin = ensure_legendary()
    res = subprocess.run([str(lbin), *args], text=True, capture_output=True, env=_sanitized_env())
    if check and res.returncode != 0:
        msg = (res.stderr or res.stdout or "").strip()
        raise BottleError(f"Epic Games command failed: {msg[-400:]}")
    return res


def extract_auth_code(raw: str) -> str:
    """Extract the Epic authorization code from JSON, redirectUrl, URL query, or bare code."""
    text = raw.strip()
    if text.startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                if obj.get("authorizationCode"):
                    return str(obj["authorizationCode"]).strip()
                if obj.get("redirectUrl"):
                    text = str(obj["redirectUrl"]).strip()
        except json.JSONDecodeError:
            pass
    m = re.search(r'"authorizationCode"\s*:\s*"([^"]+)"', text)
    if m:
        return m.group(1).strip()
    m_url = re.search(r'[?&]code=([A-Za-z0-9_-]+)', text)
    if m_url:
        return m_url.group(1).strip()
    return text.strip('"').strip()


def epic_status() -> dict[str, Any]:
    """Return Epic Games authentication status."""
    res = _run_legendary(["status", "--json"], check=False)
    if res.returncode == 0 and res.stdout.strip():
        try:
            data = json.loads(res.stdout)
            account = data.get("account")
            is_authed = bool(account) and account != "<not logged in>"
            return {
                "authenticated": is_authed,
                "account": account if is_authed else None,
                "auth_url": EPIC_AUTH_URL,
                "games_installed": data.get("games_installed", 0),
                "games_available": data.get("games_available", 0),
            }
        except json.JSONDecodeError:
            pass
    return {
        "authenticated": False,
        "account": None,
        "auth_url": EPIC_AUTH_URL,
        "games_installed": 0,
        "games_available": 0,
    }


def epic_auth(raw_code: str) -> dict[str, Any]:
    """Authenticate with Epic Games using an authorization code from browser login."""
    code = extract_auth_code(raw_code)
    if not code:
        raise BottleError("Authorization code is empty.")
    _run_legendary(["auth", "--code", code], check=True)
    return epic_status()


def epic_logout() -> dict[str, Any]:
    _run_legendary(["auth", "--delete"], check=False)
    return epic_status()


def epic_list_games() -> list[dict[str, Any]]:
    """List owned Epic Games titles and whether they are currently installed."""
    st = epic_status()
    if not st.get("authenticated"):
        return []

    recover_epic_move_journals()
    avail_res = _run_legendary(["list", "--platform", "Windows", "--json"], check=True)
    inst_res = _run_legendary(["list-installed", "--json"], check=False)

    installed_map: dict[str, dict[str, Any]] = {}
    if inst_res.returncode == 0 and inst_res.stdout.strip():
        try:
            for item in json.loads(inst_res.stdout):
                installed_map[item["app_name"]] = item
        except (json.JSONDecodeError, KeyError, TypeError):
            pass

    games: list[dict[str, Any]] = []
    try:
        raw_list = json.loads(avail_res.stdout)
    except json.JSONDecodeError:
        return []

    from opengame.compat import check_game_anticheat

    for item in raw_list:
        app_id = item.get("app_name")
        if not app_id:
            continue
        title = item.get("app_title") or app_id
        meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        namespace = meta.get("namespace") if isinstance(meta, dict) else None
        custom_attrs = meta.get("customAttributes") if isinstance(meta.get("customAttributes"), dict) else {}
        supports_cloud = bool(
            custom_attrs.get("CloudSaveFolder") or custom_attrs.get("CloudSaveFolder_MAC")
        )
        inst = installed_map.get(app_id)
        install_path = inst.get("install_path") if inst else None
        ac = check_game_anticheat(
            install_path or title,
            title=title,
            epic_app_name=app_id,
            epic_namespace=str(namespace) if namespace else None,
        )
        games.append(
            {
                "app_name": app_id,
                "title": title,
                "namespace": namespace,
                "version": (inst or item).get("app_version") or "",
                "is_installed": inst is not None,
                "install_path": install_path,
                "install_size_mb": round((inst.get("install_size", 0) or 0) / (1024 * 1024), 1)
                if inst
                else None,
                "supports_cloud_saves": supports_cloud or bool(inst and inst.get("save_path")),
                "anticheat_status": ac.status,
                "anticheat_badge": ac.badge_label(),
                "anticheat_summary": ac.summary if ac.status != "clear" else "",
                "mac_rating": ac.mac_rating,
                "cloud_alternative": ac.cloud_alternative,
            }
        )

    games.sort(key=lambda g: (not g["is_installed"], g["title"].lower()))
    return games


def _ensure_epic_bottle(manager: BottleManager, bottle_name: str = DEFAULT_EPIC_BOTTLE) -> Path:
    if select_runtime(runtimes_dir=manager.runtimes_dir) is None:
        emit_progress(5.0, "Installing OpenGame Wine runtime...")
        install_opengame_runtime(runtimes_dir=manager.runtimes_dir)

    bdir = manager.bottle_path(bottle_name)
    if not (bdir / "opengame.json").is_file():
        manager.create_bottle(
            bottle_name,
            windows_version=WindowsVersion.WIN10,
            graphics_backend=GraphicsBackend.D3DMETAL,
            sync_mode=SyncMode.MSYNC,
            runtime_name=OPENGAME_WINE11_NAME,
            description="Epic Games bottle (OpenGame Wine 11.0 + D3DMetal + MSync)",
            initialize_wine=True,
        )
    vc_marker = bdir / ".vcrun2022_installed"
    if not vc_marker.is_file():
        install_vcrun2022(manager, bottle_name, pct_start=10.0, pct_end=25.0)
        vc_marker.write_text("ok\n", encoding="utf-8")
    return bdir


def epic_install_game(
    manager: BottleManager,
    app_name: str,
    *,
    bottle_name: str = DEFAULT_EPIC_BOTTLE,
) -> dict[str, Any]:
    """Download and install an Epic game directly into the bottle's drive_c/Games."""
    recover_epic_move_journals()
    lbin = ensure_legendary()
    bdir = _ensure_epic_bottle(manager, bottle_name)
    games_dir = bdir / "drive_c" / "Games"
    games_dir.mkdir(parents=True, exist_ok=True)

    emit_progress(28.0, f"Starting download for Epic game '{app_name}' (Windows)...")
    proc = subprocess.Popen(
        [str(lbin), "install", app_name, "--platform", "Windows", "--yes", "--base-path", str(games_dir)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=_sanitized_env(),
    )
    assert proc.stdout is not None
    pct_re = re.compile(r"Progress:\s*([0-9]+(?:\.[0-9]+)?)%")
    for line in proc.stdout:
        clean = line.strip()
        if not clean:
            continue
        m = pct_re.search(clean)
        if m:
            raw_pct = float(m.group(1))
            emit_progress(28.0 + raw_pct * 0.70, clean)
        else:
            emit_progress(None, clean)

    rc = proc.wait()
    if rc != 0:
        raise BottleError(f"Failed to install Epic game '{app_name}' (exit {rc})")

    emit_progress(100.0, f"Installed Epic game '{app_name}' into '{bottle_name}'.")
    return {"app_name": app_name, "bottle": bottle_name, "games_dir": str(games_dir)}


def _find_installed_epic_exe(app_name: str) -> Path | None:
    inst_file = Path.home() / ".config" / "legendary" / "installed.json"
    if not inst_file.is_file():
        return None
    try:
        installed = json.loads(inst_file.read_text(encoding="utf-8"))
        entry = installed.get(app_name) if isinstance(installed, dict) else None
        if isinstance(entry, dict):
            ipath = entry.get("install_path")
            exe_rel = entry.get("executable")
            if ipath and exe_rel:
                cand = Path(str(ipath)) / str(exe_rel).replace("\\", "/")
                if cand.is_file():
                    return cand
    except (OSError, json.JSONDecodeError):
        pass
    return None


def epic_launch_game(
    manager: BottleManager,
    app_name: str,
    *,
    bottle_name: str = DEFAULT_EPIC_BOTTLE,
) -> dict[str, Any]:
    """Launch an installed Epic game through OpenGame's Wine + smart game profile engine."""
    from opengame.game_profiles import (
        apply_resolved_profile,
        ensure_embedded_cef_shims,
        resolve_game_profile,
    )

    recover_epic_move_journals()
    lbin = ensure_legendary()
    bdir = _ensure_epic_bottle(manager, bottle_name)
    base_cfg = manager.load_config(bottle_name)
    runtime = select_runtime(base_cfg, runtimes_dir=manager.runtimes_dir)
    if runtime is None:
        raise BottleError("No Wine runtime installed.")

    exe_posix = _find_installed_epic_exe(app_name)
    profile = resolve_game_profile(
        bdir,
        exe_posix or app_name,
        base_cfg,
        epic_app_name=app_name,
    )
    cfg = apply_resolved_profile(base_cfg, profile)
    from opengame.perf_tuner import auto_tune_bottle_games

    auto_tune_bottle_games(bdir)
    if exe_posix is not None:
        ensure_embedded_cef_shims(exe_posix)

    ensure_runtime_signed(runtime.root)
    env = build_wine_env(bdir, cfg, runtime)
    manager.ensure_core_fonts_registered(cfg, runtime=runtime, env=env)
    apply_app_nap_suppression(env, cfg)
    logs_dir = bdir / "Logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / f"epic_{app_name}.log"

    cmd = [
        str(lbin),
        "launch",
        app_name,
        "--wine",
        str(runtime.wine_bin),
        "--wine-prefix",
        str(bdir),
    ]
    if profile.extra_args:
        cmd.extend(["--", *profile.extra_args])

    with log_path.open("ab") as log_fh:
        subprocess.Popen(
            cmd,
            env=env,
            cwd=str(bdir),
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=log_fh,
            close_fds=True,
            start_new_session=True,
        )
    return {
        "launched": app_name,
        "bottle": bottle_name,
        "backend": cfg.graphics_backend.value,
        "profile_source": profile.source,
    }


def _legendary_installed_json_path(override: Path | None = None) -> Path:
    return override if override is not None else (Path.home() / ".config" / "legendary" / "installed.json")


@contextlib.contextmanager
def _epic_move_lock(inst_file: Path, *, blocking: bool = False) -> Iterator[bool]:
    """Advisory OS file lock (`fcntl.flock`) protecting Epic game move journals & staging."""
    inst_file.parent.mkdir(parents=True, exist_ok=True)
    lock_path = inst_file.parent / ".epic_move.lock"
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


def _recover_epic_move_journals_locked(inst_file: Path) -> list[dict[str, Any]]:
    """Internal recovery helper — MUST be called while holding `_epic_move_lock`."""
    if not inst_file.parent.is_dir():
        return []
    recovered: list[dict[str, Any]] = []
    for journal_path in sorted(inst_file.parent.glob(".move_journal_*.json")):
        try:
            jdata = json.loads(journal_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            journal_path.unlink(missing_ok=True)
            continue
        if not isinstance(jdata, dict) or not jdata.get("app_name"):
            journal_path.unlink(missing_ok=True)
            continue

        app_name = str(jdata["app_name"])
        old_path = Path(str(jdata.get("old_path") or ""))
        new_path = Path(str(jdata.get("new_path") or ""))
        staging_raw = jdata.get("staging_path")
        staging_path = Path(str(staging_raw)) if staging_raw else None

        installed: dict[str, Any] = {}
        if inst_file.is_file():
            try:
                loaded = json.loads(inst_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    installed = loaded
            except (OSError, json.JSONDecodeError):
                pass

        action = "cleaned_stale"
        if new_path.is_dir() and not old_path.is_dir():
            # Interrupted after rename (or after deleting old_path) before manifest update/cleanup
            if app_name in installed and isinstance(installed[app_name], dict):
                installed[app_name]["install_path"] = str(new_path)
                _write_json_atomic(inst_file, installed)
                action = "completed_manifest_update"
        elif staging_path is not None and staging_path.exists() and old_path.is_dir():
            # Interrupted during cross-volume copy; original is intact
            shutil.rmtree(staging_path, ignore_errors=True)
            action = "cleaned_partial_copy"
        elif new_path.is_dir() and old_path.is_dir():
            cur_path = str((installed.get(app_name) or {}).get("install_path") or "")
            if cur_path and Path(cur_path).expanduser().resolve() == new_path.resolve():
                # Manifest already switched to new_path; finish deleting old_path
                shutil.rmtree(old_path, ignore_errors=True)
                action = "finished_old_cleanup"
            else:
                # Manifest still points to old_path; discard duplicate new_path
                shutil.rmtree(new_path, ignore_errors=True)
                action = "discarded_uncommitted_copy"

        if staging_path is not None and staging_path.exists():
            shutil.rmtree(staging_path, ignore_errors=True)
        journal_path.unlink(missing_ok=True)
        recovered.append({"app_name": app_name, "action": action, "new_path": str(new_path)})
    return recovered


def recover_epic_move_journals(*, installed_json_path: Path | None = None) -> list[dict[str, Any]]:
    """Recover interrupted Epic game moves only when no active move holds the lock."""
    inst_file = _legendary_installed_json_path(installed_json_path)
    if not inst_file.parent.is_dir():
        return []
    # Fast path: skip lock file creation if no move journals exist on disk
    if not any(inst_file.parent.glob(".move_journal_*.json")):
        return []
    with _epic_move_lock(inst_file, blocking=False) as locked:
        if not locked:
            # Another move operation is actively running — do NOT touch its staging/journal!
            return []
        return _recover_epic_move_journals_locked(inst_file)


def epic_sync_saves(
    manager: BottleManager,
    app_name: str,
    *,
    bottle_name: str = DEFAULT_EPIC_BOTTLE,
    direction: str = "both",
    save_path: Path | str | None = None,
    accept_path: bool = False,
) -> dict[str, Any]:
    """Sync Epic Games cloud saves and report actual outcome (never report skipped as synced)."""
    if direction not in {"both", "upload", "download"}:
        raise BottleError(f"Invalid sync direction '{direction}' (use both, upload, or download).")

    lbin = ensure_legendary()
    bdir = manager.bottle_path(bottle_name)
    env = _sanitized_env()
    if bdir.is_dir():
        env["WINEPREFIX"] = str(bdir)

    cmd = [str(lbin), "sync-saves", app_name, "--yes"]
    if save_path is not None:
        cmd.extend(["--save-path", str(Path(save_path).expanduser())])
    elif accept_path:
        cmd.append("--accept-path")
    if direction == "upload":
        cmd.append("--skip-download")
    elif direction == "download":
        cmd.append("--skip-upload")

    emit_progress(25.0, f"Syncing Epic cloud saves for '{app_name}' ({direction})...")
    res = subprocess.run(cmd, text=True, capture_output=True, env=env)
    combined = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    if res.returncode != 0:
        raise BottleError(f"Epic cloud save sync failed: {combined[-400:]}")

    low = combined.lower()
    if "downloading remote savegame" in low:
        status = "downloaded"
        transferred = True
        skipped = False
        reason = "Downloaded newer cloud save."
    elif "uploading local savegame" in low:
        status = "uploaded"
        transferred = True
        skipped = False
        reason = "Uploaded newer local save."
    elif "is up to date, skipping" in low:
        status = "up_to_date"
        transferred = False
        skipped = False
        reason = "Local and cloud saves are already up to date."
    elif (
        "save path for this title has not been set" in low
        or "path contains unprocessed variables" in low
        or "empty input, skipping" in low
    ):
        status = "needs_save_path"
        transferred = False
        skipped = True
        reason = "Save folder path is not set for this game; specify --save-path or --accept-path."
    elif "no cloud or local savegame found" in low:
        status = "no_saves"
        transferred = False
        skipped = True
        reason = "No local or cloud saves found for this title."
    elif (
        "does not support cloud saves" in low
        or "save game downloading is disabled, skipping" in low
        or "save game uploading is disabled, skipping" in low
        or "not downloading" in low
        or "not uploading" in low
        or "skipping" in low
    ):
        status = "skipped"
        transferred = False
        skipped = True
        reason = "Cloud save sync was skipped (no files transferred)."
    else:
        status = "skipped"
        transferred = False
        skipped = True
        reason = "No save transfer reported by Legendary."

    emit_progress(100.0, f"Cloud save check for '{app_name}': {status}.")
    return {
        "app_name": app_name,
        "bottle": bottle_name,
        "direction": direction,
        "status": status,
        "transferred": transferred,
        "skipped": skipped,
        "reason": reason,
        "output": combined[-500:],
    }


def _run_verify_pass(lbin: Path, app_name: str, *, pct_base: float, pct_span: float) -> dict[str, Any]:
    """Run `legendary verify-game` and fail-closed on output (Legendary exits 0 even on errors)."""
    proc = subprocess.Popen(
        [str(lbin), "verify-game", app_name],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=_sanitized_env(),
    )
    assert proc.stdout is not None
    pct_re = re.compile(r"([0-9]+(?:\.[0-9]+)?)%")
    fail_summary_re = re.compile(
        r"Verification failed,\s*(\d+)\s*file\(s\)\s*corrupted,\s*(\d+)\s*file\(s\)\s*are missing",
        re.IGNORECASE,
    )
    tail_lines: list[str] = []
    saw_success = False
    saw_failure = False
    fatal_error: str | None = None
    corrupted_count = 0
    missing_count = 0
    hash_mismatch_lines = 0
    missing_file_lines = 0

    for line in proc.stdout:
        clean = line.strip()
        if not clean:
            continue
        tail_lines.append(clean)
        if len(tail_lines) > 40:
            tail_lines.pop(0)

        low = clean.lower()
        if "verification finished successfully" in low:
            saw_success = True
        elif "is not installed" in low or "does not exist" in low or "manifest appears to be missing" in low or "unable to decrypt the manifest" in low:
            fatal_error = clean
            saw_failure = True
        elif "file does not match hash" in low:
            hash_mismatch_lines += 1
            saw_failure = True
        elif "file is missing" in low:
            missing_file_lines += 1
            saw_failure = True

        fm = fail_summary_re.search(clean)
        if fm:
            corrupted_count = int(fm.group(1))
            missing_count = int(fm.group(2))
            saw_failure = True

        m = pct_re.search(clean)
        if m:
            raw_pct = min(100.0, float(m.group(1)))
            emit_progress(pct_base + raw_pct * (pct_span / 100.0), clean)
        else:
            emit_progress(None, clean)

    rc = proc.wait()
    corrupted_total = max(corrupted_count, hash_mismatch_lines)
    missing_total = max(missing_count, missing_file_lines)
    # Fail closed: Legendary verify-game returns exit code 0 even when files are missing/corrupt!
    verified_ok = (
        rc == 0
        and saw_success
        and not saw_failure
        and fatal_error is None
        and corrupted_total == 0
        and missing_total == 0
    )
    return {
        "rc": rc,
        "verified": verified_ok,
        "corrupted_files": corrupted_total,
        "missing_files": missing_total,
        "fatal_error": fatal_error,
        "tail_lines": tail_lines,
    }


def epic_verify_game(app_name: str, *, repair: bool = False) -> dict[str, Any]:
    """Verify integrity of an installed Epic game and optionally repair + re-verify."""
    lbin = ensure_legendary()
    emit_progress(5.0, f"Verifying files for Epic game '{app_name}'...")
    first = _run_verify_pass(lbin, app_name, pct_base=5.0, pct_span=45.0 if repair else 90.0)
    if first["fatal_error"] and not repair:
        raise BottleError(f"Epic verification failed for '{app_name}': {first['fatal_error']}")

    verified_ok = bool(first["verified"])
    repaired = False
    tail_lines = list(first["tail_lines"])
    corrupted = int(first["corrupted_files"])
    missing = int(first["missing_files"])

    if not verified_ok and repair:
        if first["fatal_error"] and "is not installed" in first["fatal_error"].lower():
            raise BottleError(f"Cannot repair '{app_name}': {first['fatal_error']}")
        emit_progress(52.0, f"Repairing {corrupted} corrupted / {missing} missing file(s) for '{app_name}'...")
        pct_re = re.compile(r"([0-9]+(?:\.[0-9]+)?)%")
        rproc = subprocess.Popen(
            [str(lbin), "repair", app_name, "--yes"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=_sanitized_env(),
        )
        assert rproc.stdout is not None
        for line in rproc.stdout:
            clean = line.strip()
            if not clean:
                continue
            tail_lines.append(clean)
            if len(tail_lines) > 40:
                tail_lines.pop(0)
            m = pct_re.search(clean)
            if m:
                raw_pct = min(100.0, float(m.group(1)))
                emit_progress(52.0 + raw_pct * 0.28, clean)
            else:
                emit_progress(None, clean)
        rrc = rproc.wait()
        if rrc != 0:
            raise BottleError(f"Failed to repair Epic game '{app_name}' (exit {rrc})")

        # Re-verify after repair to prove files are genuinely intact
        emit_progress(82.0, f"Re-verifying '{app_name}' after repair...")
        second = _run_verify_pass(lbin, app_name, pct_base=82.0, pct_span=16.0)
        tail_lines.extend(second["tail_lines"][-6:])
        verified_ok = bool(second["verified"])
        corrupted = int(second["corrupted_files"])
        missing = int(second["missing_files"])
        repaired = verified_ok
        if not verified_ok:
            raise BottleError(
                f"Post-repair verification still failed for '{app_name}' "
                f"({corrupted} corrupted, {missing} missing)."
            )

    emit_progress(
        100.0,
        f"Verified '{app_name}' ({'repaired & verified' if repaired else ('OK' if verified_ok else f'{corrupted} corrupted, {missing} missing')}).",
    )
    return {
        "app_name": app_name,
        "verified": verified_ok,
        "repaired": repaired,
        "corrupted_files": corrupted,
        "missing_files": missing,
        "summary": "\n".join(tail_lines[-8:]),
    }


def epic_uninstall_game(app_name: str, *, keep_files: bool = False) -> dict[str, Any]:
    """Uninstall an Epic game via `legendary uninstall`."""
    args = ["uninstall", app_name, "--yes"]
    if keep_files:
        args.append("--keep-files")
    emit_progress(30.0, f"Uninstalling Epic game '{app_name}'...")
    _run_legendary(args, check=True)
    emit_progress(100.0, f"Uninstalled Epic game '{app_name}'.")
    return {
        "app_name": app_name,
        "uninstalled": True,
        "keep_files": keep_files,
    }


def epic_import_game(
    app_name: str,
    install_path: Path | str,
    *,
    disable_check: bool = False,
    installed_json_path: Path | None = None,
) -> dict[str, Any]:
    """Import an already-downloaded Windows Epic game folder and require manifest registration."""
    src = Path(install_path).expanduser().resolve()
    if not src.is_dir():
        raise BottleError(f"Game folder does not exist: {src}")
    args = ["import", app_name, str(src), "--platform", "Windows"]
    if disable_check:
        args.append("--disable-check")
    emit_progress(25.0, f"Importing existing Epic game '{app_name}' from {src.name}...")
    res = _run_legendary(args, check=True)
    combined = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    low = combined.lower()
    for err_tok in ("failed to acquire", "does not exist", "cannot import", "already installed", "error:", "fatal:"):
        if err_tok in low:
            raise BottleError(f"Epic import failed for '{app_name}': {combined[-300:]}")

    inst_file = _legendary_installed_json_path(installed_json_path)
    if not inst_file.is_file():
        raise BottleError(
            f"Legendary import completed but manifest {inst_file} does not exist — game was not registered."
        )
    try:
        installed = json.loads(inst_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BottleError(f"Could not validate Legendary manifest after import: {exc}") from exc

    entry = installed.get(app_name) if isinstance(installed, dict) else None
    if not isinstance(entry, dict) or not entry.get("install_path"):
        raise BottleError(
            f"Legendary import exited cleanly but '{app_name}' was not added to {inst_file}."
        )
    registered_dir = Path(str(entry["install_path"])).expanduser().resolve()
    if registered_dir != src:
        raise BottleError(
            f"Legendary registered '{app_name}' at {registered_dir}, expected {src}."
        )

    emit_progress(100.0, f"Imported '{app_name}' from {src}.")
    return {
        "app_name": app_name,
        "install_path": str(src),
        "imported": True,
    }


def _dir_inventory(root: Path) -> tuple[int, int]:
    """Return (file_count, total_bytes) for verifying cross-volume directory copies."""
    files = 0
    total_bytes = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.is_symlink():
                files += 1
            else:
                st = p.stat()
                files += 1
                total_bytes += st.st_size
    return files, total_bytes


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def epic_move_game(
    app_name: str,
    dest_parent_dir: Path | str,
    *,
    installed_json_path: Path | None = None,
    force_copy_mode: bool = False,
) -> dict[str, Any]:
    """Crash-safe, lock-protected move of an installed Epic game folder."""
    inst_file = _legendary_installed_json_path(installed_json_path)
    if not inst_file.is_file():
        raise BottleError(f"Legendary installed manifest not found at {inst_file}")

    with _epic_move_lock(inst_file, blocking=False) as locked:
        if not locked:
            raise BottleError("Another Epic game move is already in progress. Wait for it to finish.")
        return _epic_move_game_locked(
            app_name,
            dest_parent_dir,
            inst_file=inst_file,
            force_copy_mode=force_copy_mode,
        )


def _epic_move_game_locked(
    app_name: str,
    dest_parent_dir: Path | str,
    *,
    inst_file: Path,
    force_copy_mode: bool = False,
) -> dict[str, Any]:
    """Internal move body executed while holding `_epic_move_lock` for the full duration."""
    recovered = _recover_epic_move_journals_locked(inst_file)
    try:
        installed = json.loads(inst_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BottleError(f"Could not read Legendary manifest: {exc}") from exc

    if not isinstance(installed, dict) or app_name not in installed:
        raise BottleError(f"Epic game '{app_name}' is not installed in Legendary.")

    entry = installed[app_name]
    old_path = Path(str(entry.get("install_path") or "")).expanduser()
    if not old_path.is_dir():
        raise BottleError(f"Current install directory does not exist: {old_path}")

    dest_parent = Path(dest_parent_dir).expanduser().resolve()
    dest_parent.mkdir(parents=True, exist_ok=True)
    new_path = dest_parent / old_path.name
    if new_path.resolve() == old_path.resolve():
        return {
            "app_name": app_name,
            "old_path": str(old_path),
            "new_path": str(new_path),
            "moved": False,
            "recovered": bool(recovered),
        }
    if new_path.exists():
        raise BottleError(f"Destination already exists: {new_path}")

    journal_path = inst_file.with_name(f".move_journal_{app_name}.json")
    same_fs = (not force_copy_mode) and (old_path.stat().st_dev == dest_parent.stat().st_dev)

    if same_fs:
        # Same filesystem: atomic rename + automatic rollback if manifest update fails
        _write_json_atomic(
            journal_path,
            {"app_name": app_name, "old_path": str(old_path), "new_path": str(new_path), "stage": "renaming"},
        )
        emit_progress(35.0, f"Relocating '{app_name}' on same volume...")
        os.rename(old_path, new_path)
        try:
            entry["install_path"] = str(new_path)
            installed[app_name] = entry
            _write_json_atomic(inst_file, installed)
        except Exception:
            if new_path.exists() and not old_path.exists():
                os.rename(new_path, old_path)
            journal_path.unlink(missing_ok=True)
            raise
        journal_path.unlink(missing_ok=True)
        emit_progress(100.0, f"Moved '{app_name}' to {new_path}.")
        return {
            "app_name": app_name,
            "old_path": str(old_path),
            "new_path": str(new_path),
            "moved": True,
            "strategy": "atomic_rename",
        }

    # Cross-volume move: copy into staging -> verify file count & bytes -> rename staging ->
    # atomically switch manifest -> only THEN delete old directory!
    staging_path = dest_parent / f".moving_{old_path.name}"
    if staging_path.exists():
        shutil.rmtree(staging_path)

    try:
        _write_json_atomic(
            journal_path,
            {
                "app_name": app_name,
                "old_path": str(old_path),
                "staging_path": str(staging_path),
                "new_path": str(new_path),
                "stage": "copying",
            },
        )
        emit_progress(15.0, f"Copying '{app_name}' to {dest_parent}...")
        src_files, src_bytes = _dir_inventory(old_path)
        shutil.copytree(old_path, staging_path, symlinks=True)

        emit_progress(70.0, f"Verifying copied files for '{app_name}'...")
        dst_files, dst_bytes = _dir_inventory(staging_path)
        if dst_files != src_files or dst_bytes != src_bytes:
            raise BottleError(
                f"Copy verification mismatch for '{app_name}': "
                f"expected {src_files} files ({src_bytes} bytes), got {dst_files} files ({dst_bytes} bytes)."
            )

        os.rename(staging_path, new_path)
        _write_json_atomic(
            journal_path,
            {"app_name": app_name, "old_path": str(old_path), "new_path": str(new_path), "stage": "switching_manifest"},
        )
        emit_progress(85.0, "Updating Legendary manifest...")
        entry["install_path"] = str(new_path)
        installed[app_name] = entry
        _write_json_atomic(inst_file, installed)

        _write_json_atomic(
            journal_path,
            {"app_name": app_name, "old_path": str(old_path), "new_path": str(new_path), "stage": "cleaning_old"},
        )
        emit_progress(92.0, "Cleaning up old game copy...")
        shutil.rmtree(old_path, ignore_errors=True)
        journal_path.unlink(missing_ok=True)
    except Exception:
        # Clean up partial staging directory; original old_path remains intact!
        if staging_path.exists():
            shutil.rmtree(staging_path, ignore_errors=True)
        # If new_path was renamed before manifest was updated, restore clean state
        try:
            current = json.loads(inst_file.read_text(encoding="utf-8"))
            if str(current.get(app_name, {}).get("install_path") or "") != str(new_path):
                if new_path.exists() and old_path.is_dir():
                    shutil.rmtree(new_path, ignore_errors=True)
                journal_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    emit_progress(100.0, f"Moved '{app_name}' to {new_path} (verified {dst_files} files).")
    return {
        "app_name": app_name,
        "old_path": str(old_path),
        "new_path": str(new_path),
        "moved": True,
        "verified_files": dst_files,
        "verified_bytes": dst_bytes,
        "strategy": "copy_verify_switch",
    }
