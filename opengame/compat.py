"""Cloud-synced game profiles & Apple Silicon Anti-Cheat pre-flight compatibility scanner.

Clean-room MIT module providing:
  1. Cloud-synced community compatibility profiles (`cloud_profiles.json`) with SHA-256
     caching and graceful offline fallback.
  2. Two-layer macOS Anti-Cheat & compatibility pre-flight scanner:
     - Layer A: Instant local filesystem / executable static scan (< 10 ms, zero network)
       detecting Riot Vanguard, Easy Anti-Cheat, BattlEye, EA Anti-Cheat (Javelin),
       Call of Duty Ricochet, nProtect GameGuard, XIGNCODE3, and FACEIT.
     - Layer B: Curated built-in macOS anti-cheat table + optional live sync of the public
       community `MacAnticheatData` feed (`games.json`), distinguishing online-only blocks
       (e.g. Valorant, Fortnite, Apex Legends) from single-player offline-playable titles
       (e.g. Elden Ring, GTA V Story Mode, Armored Core VI).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opengame.runtime import default_app_support_dir, default_cache_dir

DEFAULT_CLOUD_PROFILES_URL = (
    "https://raw.githubusercontent.com/gvbytes/OpenGame/main/profiles/community_profiles.json"
)
DEFAULT_MAC_ANTICHEAT_URL = (
    "https://raw.githubusercontent.com/Heroic-Games-Launcher/MacAnticheatData/main/games.json"
)

# Local file/folder fingerprints for anti-cheat engines inside a game directory
ANTICHEAT_FILE_SIGNATURES: tuple[tuple[str, str, str, str | None], ...] = (
    # (filename_lower_or_substr, engine_name, severity, cloud_alternative)
    ("vgk.sys", "Riot Vanguard", "blocked", None),
    ("vgtray.exe", "Riot Vanguard", "blocked", None),
    ("vgc.exe", "Riot Vanguard", "blocked", None),
    ("randgrid.sys", "RICOCHET Anti-Cheat", "blocked", "GeForce NOW"),
    ("eaanticheat.gameservicelauncher.exe", "EA Anti-Cheat (Javelin)", "blocked", "GeForce NOW"),
    ("eaanticheat.gameservice.exe", "EA Anti-Cheat (Javelin)", "blocked", "GeForce NOW"),
    ("eaanticheat.installer.exe", "EA Anti-Cheat (Javelin)", "blocked", "GeForce NOW"),
    ("faceit.sys", "FACEIT Anti-Cheat", "blocked", None),
    ("faceitclient.exe", "FACEIT Anti-Cheat", "blocked", None),
    ("bedaisy.sys", "BattlEye", "blocked", "GeForce NOW"),
    ("beservice.exe", "BattlEye", "blocked", "GeForce NOW"),
    ("beservice_x64.exe", "BattlEye", "blocked", "GeForce NOW"),
    ("beclient_x64.dll", "BattlEye", "blocked", "GeForce NOW"),
    ("beclient.dll", "BattlEye", "blocked", "GeForce NOW"),
    ("easyanticheat_eos.exe", "Easy Anti-Cheat", "blocked", "GeForce NOW"),
    ("easyanticheat_eos_setup.exe", "Easy Anti-Cheat", "blocked", "GeForce NOW"),
    ("easyanticheat.exe", "Easy Anti-Cheat", "blocked", "GeForce NOW"),
    ("easyanticheat_setup.exe", "Easy Anti-Cheat", "blocked", "GeForce NOW"),
    ("easyanticheat_x64.dll", "Easy Anti-Cheat", "blocked", "GeForce NOW"),
    ("easyanticheat_x86.dll", "Easy Anti-Cheat", "blocked", "GeForce NOW"),
    ("start_protected_game.exe", "Easy Anti-Cheat", "warning", "GeForce NOW"),
    ("gamemon.des", "nProtect GameGuard", "blocked", "GeForce NOW"),
    ("gamemon64.des", "nProtect GameGuard", "blocked", "GeForce NOW"),
    ("xigncode", "XIGNCODE3", "blocked", None),
    ("mhyprot2.sys", "HoYoverse Anti-Cheat", "blocked", "GeForce NOW"),
    ("hoYOKProtect.sys".lower(), "HoYoverse Anti-Cheat", "blocked", "GeForce NOW"),
)

# Titles that bundle EAC/BattlEye for online multiplayer, yet run great offline on Apple Silicon
OFFLINE_PLAYABLE_AC_HINTS: dict[str, str] = {
    "elden ring": "Online multiplayer is blocked by Easy Anti-Cheat on macOS, but offline single-player runs great via eldenring.exe.",
    "eldenring": "Online multiplayer is blocked by Easy Anti-Cheat on macOS, but offline single-player runs great via eldenring.exe.",
    "armored core": "Online PvP is blocked by Easy Anti-Cheat on macOS; offline campaign runs great locally.",
    "grand theft auto v": "GTA Online is blocked by BattlEye on macOS, but Story Mode works locally (disable BattlEye in Rockstar Launcher).",
    "gta v": "GTA Online is blocked by BattlEye on macOS, but Story Mode works locally (disable BattlEye in Rockstar Launcher).",
    "gta5": "GTA Online is blocked by BattlEye on macOS, but Story Mode works locally (disable BattlEye in Rockstar Launcher).",
    "halo: the master chief collection": "Multiplayer matchmaking is blocked by EAC on macOS, but campaigns work in Anti-Cheat Disabled mode.",
    "master chief collection": "Multiplayer matchmaking is blocked by EAC on macOS, but campaigns work in Anti-Cheat Disabled mode.",
    "watch dogs": "Online invasions are blocked by EAC; offline Story Mode works with -eac_launcher.",
    "dragon ball": "Online ranked play is blocked by EAC; offline play works locally.",
}

# Built-in baseline macOS anti-cheat & compatibility catalog (always available offline)
BUILTIN_ANTICHEAT_TITLES: tuple[dict[str, Any], ...] = (
    {
        "title": "Valorant",
        "aliases": ("valorant",),
        "epic_namespaces": ("cbd5b3d310a54b12bf3fe8c41994174f",),
        "epic_app_names": ("valorant",),
        "status": "blocked",
        "anti_cheats": ["Riot Vanguard"],
        "mac_rating": "Unsupported",
        "cloud_alternative": None,
        "summary": "Riot Vanguard requires a Windows kernel boot driver + TPM 2.0 and blocks macOS, Wine, VMs, and cloud streaming.",
    },
    {
        "title": "Fortnite",
        "aliases": ("fortnite",),
        "epic_namespaces": ("fn",),
        "epic_app_names": ("fortnite",),
        "status": "blocked",
        "anti_cheats": ["Easy Anti-Cheat"],
        "mac_rating": "Cloud Only",
        "cloud_alternative": "GeForce NOW",
        "summary": "Easy Anti-Cheat blocks Windows translation layers on macOS. Play the current season on Mac via GeForce NOW or Xbox Cloud Gaming.",
    },
    {
        "title": "Apex Legends",
        "aliases": ("apex legends", "r5apex"),
        "epic_namespaces": (),
        "epic_app_names": (),
        "status": "blocked",
        "anti_cheats": ["Easy Anti-Cheat"],
        "mac_rating": "Cloud Only",
        "cloud_alternative": "GeForce NOW",
        "summary": "Easy Anti-Cheat blocks Wine/macOS execution. Play on Mac via GeForce NOW.",
    },
    {
        "title": "Call of Duty",
        "aliases": ("call of duty", "warzone", "modern warfare", "black ops 6"),
        "epic_namespaces": (),
        "epic_app_names": (),
        "status": "blocked",
        "anti_cheats": ["RICOCHET Anti-Cheat"],
        "mac_rating": "Cloud Only",
        "cloud_alternative": "GeForce NOW",
        "summary": "RICOCHET kernel anti-cheat blocks local macOS execution. Available via GeForce NOW.",
    },
    {
        "title": "Tom Clancy's Rainbow Six Siege",
        "aliases": ("rainbow six siege", "rainbowsix"),
        "epic_namespaces": (),
        "epic_app_names": (),
        "status": "blocked",
        "anti_cheats": ["BattlEye"],
        "mac_rating": "Cloud Only",
        "cloud_alternative": "GeForce NOW",
        "summary": "BattlEye kernel anti-cheat blocks local macOS execution. Available via GeForce NOW.",
    },
    {
        "title": "PUBG: BATTLEGROUNDS",
        "aliases": ("pubg", "battlegrounds", "tslgame"),
        "epic_namespaces": (),
        "epic_app_names": (),
        "status": "blocked",
        "anti_cheats": ["BattlEye", "Wellbia"],
        "mac_rating": "Unsupported",
        "cloud_alternative": None,
        "summary": "Kernel anti-cheats block local macOS execution.",
    },
    {
        "title": "Destiny 2",
        "aliases": ("destiny 2", "destiny2"),
        "epic_namespaces": (),
        "epic_app_names": (),
        "status": "blocked",
        "anti_cheats": ["BattlEye"],
        "mac_rating": "Cloud Only",
        "cloud_alternative": "GeForce NOW",
        "summary": "BattlEye blocks local Wine/macOS execution. Play on Mac via GeForce NOW.",
    },
    {
        "title": "Battlefield 2042",
        "aliases": ("battlefield 2042", "bf2042"),
        "epic_namespaces": ("52f57f57120c440fad9bfa0e6c279317",),
        "epic_app_names": (),
        "status": "blocked",
        "anti_cheats": ["EA Anti-Cheat (Javelin)"],
        "mac_rating": "Cloud Only",
        "cloud_alternative": "GeForce NOW",
        "summary": "EA kernel anti-cheat blocks local macOS execution. Play on Mac via GeForce NOW.",
    },
    {
        "title": "EA SPORTS FC",
        "aliases": ("ea sports fc", "fc 24", "fc 25", "fc 26", "fifa 23"),
        "epic_namespaces": (),
        "epic_app_names": (),
        "status": "blocked",
        "anti_cheats": ["EA Anti-Cheat (Javelin)"],
        "mac_rating": "Unsupported",
        "cloud_alternative": None,
        "summary": "EA kernel anti-cheat blocks local macOS execution.",
    },
    {
        "title": "Fall Guys",
        "aliases": ("fall guys", "fallguys"),
        "epic_namespaces": ("50118b7f954e450f8823df1614b24e80",),
        "epic_app_names": ("0a2d9f6403244d12969e11da6713137b",),
        "status": "blocked",
        "anti_cheats": ["Easy Anti-Cheat"],
        "mac_rating": "Unsupported",
        "cloud_alternative": None,
        "summary": "Easy Anti-Cheat blocks online play on macOS.",
    },
    {
        "title": "Among Us",
        "aliases": ("among us", "amongus"),
        "epic_namespaces": ("963137e4c29d4c79a81323b8fab03a40",),
        "epic_app_names": ("963137e4c29d4c79a81323b8fab03a40",),
        "status": "clear",
        "gameplay_status": "verified",
        "anti_cheats": [],
        "mac_rating": "Verified",
        "cloud_alternative": None,
        "summary": "Verified playable on Apple Silicon via DXMT.",
    },
    {
        "title": "Counter-Strike 2",
        "aliases": ("counter-strike 2", "cs2"),
        "epic_namespaces": (),
        "epic_app_names": (),
        "status": "supported",
        "gameplay_status": "untested",
        "anti_cheats": ["VAC"],
        "mac_rating": "Untested (AC Supported)",
        "cloud_alternative": "GeForce NOW",
        "summary": "User-space VAC is compatible with Wine/DXMT (Valve matchmaking only; FACEIT kernel AC is blocked). Gameplay not yet verified in OpenGame beta.",
    },
    {
        "title": "Overwatch 2",
        "aliases": ("overwatch 2", "overwatch"),
        "epic_namespaces": (),
        "epic_app_names": (),
        "status": "supported",
        "gameplay_status": "untested",
        "anti_cheats": ["Blizzard Defense Matrix"],
        "mac_rating": "Untested (AC Supported)",
        "cloud_alternative": "GeForce NOW",
        "summary": "User-space anti-cheat does not require a Windows kernel driver. Gameplay not yet verified in OpenGame beta.",
    },
    {
        "title": "Elden Ring",
        "aliases": ("elden ring", "eldenring"),
        "epic_namespaces": (),
        "epic_app_names": (),
        "status": "warning",
        "gameplay_status": "offline_only",
        "anti_cheats": ["Easy Anti-Cheat"],
        "mac_rating": "Offline Only",
        "cloud_alternative": None,
        "summary": OFFLINE_PLAYABLE_AC_HINTS["elden ring"],
    },
    {
        "title": "Grand Theft Auto V",
        "aliases": ("grand theft auto v", "gta v", "gta5"),
        "epic_namespaces": ("9d2d0eb64d5c44529cece33fe2a46482",),
        "epic_app_names": ("9d2d0eb64d5c44529cece33fe2a46482",),
        "status": "warning",
        "gameplay_status": "offline_only",
        "anti_cheats": ["BattlEye"],
        "mac_rating": "Offline Only",
        "cloud_alternative": None,
        "summary": OFFLINE_PLAYABLE_AC_HINTS["grand theft auto v"],
    },
)


@dataclass
class AntiCheatReport:
    """Result of an Apple Silicon anti-cheat & compatibility pre-flight check.

    Explicitly separates three independent dimensions:
      - `status`: anti-cheat status ("clear" | "supported" | "warning" | "blocked")
      - `gameplay_status`: verified gameplay evidence ("verified" | "untested" | "offline_only" | "cloud_only" | "unsupported")
      - `mac_rating`: concise user-facing label (defaults to "Untested" for unknown titles)
    """

    target: str
    status: str = "clear"  # "clear" | "supported" | "warning" | "blocked"
    gameplay_status: str = "untested"  # "verified" | "untested" | "offline_only" | "cloud_only" | "unsupported"
    anti_cheats: list[str] = field(default_factory=list)
    mac_rating: str = "Untested"
    summary: str = "No blocking Windows kernel anti-cheat detected; macOS gameplay is untested."
    cloud_alternative: str | None = None
    detected_files: list[str] = field(default_factory=list)
    source: str = "static"  # "static" | "builtin_db" | "community_db" | "combined"

    def badge_label(self) -> str:
        if self.status == "blocked":
            return "AC BLOCKED"
        if self.status == "warning":
            return "AC OFFLINE ONLY"
        if self.status == "supported":
            return "VAC / AC OK"
        return ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "status": self.status,
            "gameplay_status": self.gameplay_status,
            "badge": self.badge_label(),
            "anti_cheats": list(self.anti_cheats),
            "mac_rating": self.mac_rating,
            "summary": self.summary,
            "cloud_alternative": self.cloud_alternative,
            "detected_files": list(self.detected_files),
            "source": self.source,
        }


def cloud_profiles_path(app_support_dir: Path | None = None) -> Path:
    base = app_support_dir or default_app_support_dir()
    return base / "profiles" / "cloud_profiles.json"


def anticheat_cache_path(cache_dir: Path | None = None) -> Path:
    base = cache_dir or default_cache_dir()
    return base / "compat" / "mac_anticheat.json"


def _normalize_title(text: str) -> str:
    cleaned = re.sub(r"[™®©:'’\-_]+", " ", text.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _http_fetch_bytes(url: str, *, timeout: float = 15.0) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "OpenGame/1.1 (macOS; arm64)",
            "Accept": "application/json, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def sync_cloud_profiles(
    *,
    url: str | None = None,
    app_support_dir: Path | None = None,
    timeout: float = 12.0,
) -> dict[str, Any]:
    """Download & cache OpenGame's cloud-synced community compatibility profiles."""
    target_url = (
        url
        or os.environ.get("OPENGAME_PROFILES_URL")
        or DEFAULT_CLOUD_PROFILES_URL
    )
    dest = cloud_profiles_path(app_support_dir)
    dest.parent.mkdir(parents=True, exist_ok=True)

    # Also locate bundled repo profiles as offline seed if dest does not exist yet
    repo_seed = Path(__file__).resolve().parent.parent / "profiles" / "community_profiles.json"

    old_sha = hashlib.sha256(dest.read_bytes()).hexdigest() if dest.is_file() else ""
    online = False
    updated = False
    error_msg: str | None = None

    try:
        raw = _http_fetch_bytes(target_url, timeout=timeout)
        parsed = json.loads(raw.decode("utf-8"))
        profiles = parsed.get("profiles", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
        if not isinstance(profiles, list):
            raise ValueError("Invalid cloud profiles JSON payload")
        new_sha = hashlib.sha256(raw).hexdigest()
        online = True
        if new_sha != old_sha:
            tmp = dest.with_suffix(".json.tmp")
            tmp.write_bytes(raw)
            tmp.replace(dest)
            updated = True
    except (OSError, ValueError, urllib.error.URLError, json.JSONDecodeError) as exc:
        error_msg = str(exc)
        if not dest.is_file() and repo_seed.is_file():
            dest.write_bytes(repo_seed.read_bytes())

    count = 0
    if dest.is_file():
        try:
            payload = json.loads(dest.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and isinstance(payload.get("profiles"), list):
                count = len(payload["profiles"])
            elif isinstance(payload, list):
                count = len(payload)
        except (OSError, json.JSONDecodeError):
            count = 0

    return {
        "online": online,
        "updated": updated,
        "profiles_count": count,
        "path": str(dest),
        "source_url": target_url,
        "error": error_msg,
    }


def sync_anticheat_db(
    *,
    url: str | None = None,
    cache_dir: Path | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Download & cache the public community MacAnticheatData JSON feed."""
    target_url = (
        url
        or os.environ.get("OPENGAME_ANTICHEAT_URL")
        or DEFAULT_MAC_ANTICHEAT_URL
    )
    dest = anticheat_cache_path(cache_dir)
    dest.parent.mkdir(parents=True, exist_ok=True)
    old_sha = hashlib.sha256(dest.read_bytes()).hexdigest() if dest.is_file() else ""
    online = False
    updated = False
    error_msg: str | None = None

    try:
        raw = _http_fetch_bytes(target_url, timeout=timeout)
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, list):
            raise ValueError("Invalid MacAnticheatData payload (expected JSON list)")
        new_sha = hashlib.sha256(raw).hexdigest()
        online = True
        if new_sha != old_sha:
            tmp = dest.with_suffix(".json.tmp")
            tmp.write_bytes(raw)
            tmp.replace(dest)
            updated = True
    except (OSError, ValueError, urllib.error.URLError, json.JSONDecodeError) as exc:
        error_msg = str(exc)

    entries = 0
    if dest.is_file():
        try:
            loaded = json.loads(dest.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                entries = len(loaded)
        except (OSError, json.JSONDecodeError):
            entries = 0

    return {
        "online": online,
        "updated": updated,
        "entries_count": entries,
        "path": str(dest),
        "source_url": target_url,
        "error": error_msg,
    }


def sync_all_compat_feeds(
    *,
    app_support_dir: Path | None = None,
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Sync both cloud compatibility profiles and the Mac anti-cheat database."""
    prof = sync_cloud_profiles(app_support_dir=app_support_dir)
    ac = sync_anticheat_db(cache_dir=cache_dir)
    return {
        "synced_at": int(time.time()),
        "cloud_profiles": prof,
        "anticheat_db": ac,
    }


_ANTICHEAT_CACHE_MEM: tuple[float, list[dict[str, Any]]] | None = None


def _load_cached_anticheat_db(cache_dir: Path | None = None) -> list[dict[str, Any]]:
    global _ANTICHEAT_CACHE_MEM
    cpath = anticheat_cache_path(cache_dir)
    if not cpath.is_file():
        return []
    try:
        mtime = cpath.stat().st_mtime
        if cache_dir is None and _ANTICHEAT_CACHE_MEM is not None and _ANTICHEAT_CACHE_MEM[0] == mtime:
            return _ANTICHEAT_CACHE_MEM[1]
        data = json.loads(cpath.read_text(encoding="utf-8"))
        if isinstance(data, list):
            items = [x for x in data if isinstance(x, dict)]
            if cache_dir is None:
                _ANTICHEAT_CACHE_MEM = (mtime, items)
            return items
    except (OSError, json.JSONDecodeError):
        pass
    return []


def _scan_directory_anticheat(game_dir: Path, *, max_depth: int = 3, max_files: int = 800) -> tuple[list[str], list[str], str, str | None]:
    """Fast bounded directory scan for anti-cheat binaries/drivers."""
    found_engines: list[str] = []
    found_files: list[str] = []
    worst_sev = "clear"
    cloud_alt: str | None = None
    sev_rank = {"clear": 0, "supported": 1, "warning": 2, "blocked": 3}

    if not game_dir.is_dir():
        return found_engines, found_files, worst_sev, cloud_alt

    base_depth = len(game_dir.parts)
    seen_files = 0
    for root, dirs, files in os.walk(game_dir):
        cur = Path(root)
        depth = len(cur.parts) - base_depth
        if depth >= max_depth:
            dirs[:] = []
        else:
            dirs[:] = [
                d for d in dirs
                if d.lower() not in {"content", "movies", "audio", "textures", "paks", "saves", "logs"}
            ]
        # Directory-name checks (e.g. EasyAntiCheat/, BattlEye/)
        for d in list(dirs):
            dlow = d.lower()
            if dlow == "easyanticheat" and "Easy Anti-Cheat" not in found_engines:
                found_engines.append("Easy Anti-Cheat")
                found_files.append(str(cur / d))
                if sev_rank["blocked"] > sev_rank[worst_sev]:
                    worst_sev = "blocked"
                    cloud_alt = "GeForce NOW"
            elif dlow == "battleye" and "BattlEye" not in found_engines:
                found_engines.append("BattlEye")
                found_files.append(str(cur / d))
                if sev_rank["blocked"] > sev_rank[worst_sev]:
                    worst_sev = "blocked"
                    cloud_alt = "GeForce NOW"

        for fname in files:
            seen_files += 1
            if seen_files > max_files:
                return found_engines, found_files, worst_sev, cloud_alt
            flow = fname.lower()
            for sig, eng_name, sev, alt in ANTICHEAT_FILE_SIGNATURES:
                if flow == sig or (sig == "xigncode" and sig in flow):
                    if eng_name not in found_engines:
                        found_engines.append(eng_name)
                    found_files.append(str(cur / fname))
                    if sev_rank[sev] > sev_rank[worst_sev]:
                        worst_sev = sev
                        cloud_alt = alt
                    break

    return found_engines, found_files, worst_sev, cloud_alt


def _lookup_offline_hint(text: str) -> str | None:
    low = _normalize_title(text)
    for key, hint in OFFLINE_PLAYABLE_AC_HINTS.items():
        if _normalize_title(key) in low:
            return hint
    return None


def check_game_anticheat(
    target: Path | str | None = None,
    *,
    title: str | None = None,
    epic_app_name: str | None = None,
    epic_namespace: str | None = None,
    steam_app_id: str | None = None,
    cache_dir: Path | None = None,
) -> AntiCheatReport:
    """Run two-layer macOS anti-cheat pre-flight detection for an executable, folder, or title."""
    raw_target = str(target or title or epic_app_name or "")
    p = Path(str(target)) if target else None

    # Determine directory to inspect if target exists on disk
    scan_dir: Path | None = None
    if p is not None and p.exists():
        if p.is_dir():
            scan_dir = p
        elif p.is_file():
            scan_dir = p.parent
            # UE games often live in <Game>/Binaries/Win64/*.exe while EasyAntiCheat/ is at <Game>/
            if scan_dir.name.lower() in {"win64", "win32", "x64", "x86"} and scan_dir.parent.name.lower() == "binaries":
                scan_dir = scan_dir.parent.parent

    # 1. Built-in curated macOS anti-cheat table (exact, high-precision)
    search_blob = _normalize_title(" ".join(x for x in (title, raw_target, epic_app_name) if x))
    app_low = (epic_app_name or "").lower()
    ns_low = (epic_namespace or "").lower()

    builtin_match: dict[str, Any] | None = None
    for row in BUILTIN_ANTICHEAT_TITLES:
        if ns_low and ns_low in row["epic_namespaces"]:
            builtin_match = row
            break
        if app_low and app_low in row["epic_app_names"]:
            builtin_match = row
            break
        if search_blob and any(_normalize_title(alias) in search_blob for alias in row["aliases"]):
            builtin_match = row
            break

    # 2. Cached community MacAnticheatData lookup
    community_match: dict[str, Any] | None = None
    if builtin_match is None:
        db = _load_cached_anticheat_db(cache_dir)
        title_norm = _normalize_title(title or "")
        for item in db:
            store_ids = item.get("storeIds") or {}
            epic_info = store_ids.get("epic") if isinstance(store_ids, dict) else None
            if ns_low and isinstance(epic_info, dict) and str(epic_info.get("namespace") or "").lower() == ns_low:
                community_match = item
                break
            if steam_app_id and isinstance(store_ids, dict) and str(store_ids.get("steam") or "") == str(steam_app_id):
                community_match = item
                break
            if title_norm and len(title_norm) >= 4:
                item_norm = _normalize_title(str(item.get("name") or ""))
                if item_norm and item_norm == title_norm:
                    community_match = item
                    break

    # 3. Static local folder/file scan
    static_engines: list[str] = []
    static_files: list[str] = []
    static_sev = "clear"
    static_cloud: str | None = None
    if scan_dir is not None:
        static_engines, static_files, static_sev, static_cloud = _scan_directory_anticheat(scan_dir)

    # Combine results cleanly
    if builtin_match is not None:
        engines = list(dict.fromkeys([*builtin_match["anti_cheats"], *static_engines]))
        b_status = str(builtin_match["status"])
        b_cloud = builtin_match.get("cloud_alternative")
        g_status = str(
            builtin_match.get("gameplay_status")
            or ("cloud_only" if (b_status == "blocked" and b_cloud) else ("unsupported" if b_status == "blocked" else "untested"))
        )
        return AntiCheatReport(
            target=raw_target,
            status=b_status,
            gameplay_status=g_status,
            anti_cheats=engines,
            mac_rating=str(builtin_match["mac_rating"]),
            summary=str(builtin_match["summary"]),
            cloud_alternative=b_cloud,
            detected_files=static_files,
            source="combined" if static_files else "builtin_db",
        )

    if community_match is not None:
        raw_status = str(community_match.get("status") or "Unknown").lower()
        acs = [str(x) for x in (community_match.get("anticheats") or []) if x]
        engines = list(dict.fromkeys([*acs, *static_engines]))
        offline_hint = _lookup_offline_hint(f"{community_match.get('name', '')} {raw_target}")

        if raw_status in {"supported", "running"}:
            status = "supported"
            g_status = "untested"
            rating = "Untested (AC Supported)"
            summary = f"{', '.join(engines) or 'Anti-cheat'} is reported compatible on macOS; gameplay not yet verified in OpenGame."
            cloud = None
        elif raw_status in {"denied", "broken"}:
            if offline_hint:
                status = "warning"
                g_status = "offline_only"
                rating = "Offline Only"
                summary = offline_hint
                cloud = None
            else:
                status = "blocked"
                is_vanguard = any("vanguard" in e.lower() for e in engines)
                g_status = "unsupported" if is_vanguard else "cloud_only"
                rating = "Unsupported" if is_vanguard else "Cloud Only"
                cloud = None if is_vanguard else "GeForce NOW"
                summary = (
                    f"{', '.join(engines) or 'Kernel anti-cheat'} blocks local macOS/Wine execution."
                    + (" Try GeForce NOW on Mac." if cloud else "")
                )
        elif static_sev != "clear":
            status = static_sev
            g_status = "offline_only" if static_sev == "warning" else ("cloud_only" if static_cloud else "unsupported")
            rating = "Offline Only" if static_sev == "warning" else ("Cloud Only" if static_cloud else "Unsupported")
            summary = f"Detected {', '.join(engines)} in game directory."
            cloud = static_cloud
        else:
            status = "clear"
            g_status = "untested"
            rating = "Untested"
            summary = "No confirmed macOS anti-cheat block; gameplay is untested on macOS."
            cloud = None

        return AntiCheatReport(
            target=raw_target,
            status=status,
            gameplay_status=g_status,
            anti_cheats=engines,
            mac_rating=rating,
            summary=summary,
            cloud_alternative=cloud,
            detected_files=static_files,
            source="combined" if static_files else "community_db",
        )

    if static_sev != "clear":
        offline_hint = _lookup_offline_hint(f"{title or ''} {raw_target}")
        if offline_hint:
            return AntiCheatReport(
                target=raw_target,
                status="warning",
                gameplay_status="offline_only",
                anti_cheats=static_engines,
                mac_rating="Offline Only",
                summary=offline_hint,
                cloud_alternative=None,
                detected_files=static_files,
                source="static",
            )
        return AntiCheatReport(
            target=raw_target,
            status=static_sev,
            gameplay_status="cloud_only" if static_cloud else "unsupported",
            anti_cheats=static_engines,
            mac_rating="Cloud Only" if static_cloud else "Unsupported",
            summary=(
                f"Detected {', '.join(static_engines)} inside the game folder; Windows kernel anti-cheat "
                f"typically prevents online play under macOS/Wine."
                + (f" Consider {static_cloud}." if static_cloud else "")
            ),
            cloud_alternative=static_cloud,
            detected_files=static_files,
            source="static",
        )

    return AntiCheatReport(target=raw_target)
