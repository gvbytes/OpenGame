"""Native Epic Games Store integration powered by open-source legendary + OpenGame Wine bottles."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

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

    avail_res = _run_legendary(["list", "--json"], check=True)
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

    for item in raw_list:
        app_id = item.get("app_name")
        if not app_id:
            continue
        title = item.get("app_title") or app_id
        # Skip UE engine/tool assets unless user wants games
        inst = installed_map.get(app_id)
        games.append(
            {
                "app_name": app_id,
                "title": title,
                "version": (inst or item).get("app_version") or "",
                "is_installed": inst is not None,
                "install_path": inst.get("install_path") if inst else None,
                "install_size_mb": round((inst.get("install_size", 0) or 0) / (1024 * 1024), 1)
                if inst
                else None,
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
    lbin = ensure_legendary()
    bdir = _ensure_epic_bottle(manager, bottle_name)
    games_dir = bdir / "drive_c" / "Games"
    games_dir.mkdir(parents=True, exist_ok=True)

    emit_progress(28.0, f"Starting download for Epic game '{app_name}'...")
    proc = subprocess.Popen(
        [str(lbin), "install", app_name, "--yes", "--base-path", str(games_dir)],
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
