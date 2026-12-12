"""Windows .lnk binary parser, PE .exe icon extractor, and bottle app discovery."""

from __future__ import annotations

import hashlib
import os
import shlex
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path

from opengame.bottle import BottleManager
from opengame.models import DiscoveredApp
from opengame.runtime import win_to_posix_path


@dataclass
class ParsedShortcut:
    target_win_path: str | None = None
    arguments: str = ""
    working_dir: str | None = None
    icon_location: str | None = None


def parse_lnk_file(path: Path) -> ParsedShortcut | None:
    """Parse a Windows Shell Link (.lnk) binary file per [MS-SHLLINK]."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) < 0x4C:
        return None
    hdr_size, clsid_low = struct.unpack_from("<II", data, 0)
    if hdr_size != 0x4C or clsid_low != 0x00021401:
        return None

    flags = struct.unpack_from("<I", data, 0x14)[0]
    has_idlist = bool(flags & 0x01)
    has_link_info = bool(flags & 0x02)
    has_name = bool(flags & 0x04)
    has_rel_path = bool(flags & 0x08)
    has_working_dir = bool(flags & 0x10)
    has_args = bool(flags & 0x20)
    has_icon_loc = bool(flags & 0x40)
    is_unicode = bool(flags & 0x80)

    pos = 0x4C
    if has_idlist:
        if pos + 2 > len(data):
            return None
        idlist_size = struct.unpack_from("<H", data, pos)[0]
        pos += 2 + idlist_size

    target_win: str | None = None
    if has_link_info and pos + 4 <= len(data):
        li_start = pos
        li_size = struct.unpack_from("<I", data, li_start)[0]
        if li_size >= 0x1C and li_start + li_size <= len(data):
            li_hdr_size, li_flags, _, _, local_base_off, _, common_off = struct.unpack_from(
                "<IIIIIII", data, li_start + 4
            )
            if (li_flags & 0x01) and local_base_off:
                if li_hdr_size >= 0x24 and li_start + 0x20 <= len(data):
                    uni_base_off = struct.unpack_from("<I", data, li_start + 0x1C)[0]
                    if uni_base_off and li_start + uni_base_off < li_start + li_size:
                        end = li_start + uni_base_off
                        while end + 1 < li_start + li_size and data[end : end + 2] != b"\x00\x00":
                            end += 2
                        target_win = data[li_start + uni_base_off : end].decode(
                            "utf-16-le", errors="ignore"
                        )
                if not target_win and li_start + local_base_off < li_start + li_size:
                    end = data.find(b"\x00", li_start + local_base_off, li_start + li_size)
                    if end != -1:
                        base_str = data[li_start + local_base_off : end].decode(
                            "cp1252", errors="ignore"
                        )
                        suffix = ""
                        if common_off and li_start + common_off < li_start + li_size:
                            cend = data.find(b"\x00", li_start + common_off, li_start + li_size)
                            if cend != -1:
                                suffix = data[li_start + common_off : cend].decode(
                                    "cp1252", errors="ignore"
                                )
                        target_win = f"{base_str}{suffix}"
        pos = li_start + li_size

    def read_string_data(offset: int) -> tuple[str, int]:
        if offset + 2 > len(data):
            return "", len(data)
        char_count = struct.unpack_from("<H", data, offset)[0]
        offset += 2
        byte_len = char_count * 2 if is_unicode else char_count
        raw = data[offset : offset + byte_len]
        text = (
            raw.decode("utf-16-le", errors="ignore")
            if is_unicode
            else raw.decode("cp1252", errors="ignore")
        )
        return text, offset + byte_len

    if has_name:
        _, pos = read_string_data(pos)
    rel_path = ""
    if has_rel_path:
        rel_path, pos = read_string_data(pos)
    working_dir = None
    if has_working_dir:
        working_dir, pos = read_string_data(pos)
    args = ""
    if has_args:
        args, pos = read_string_data(pos)
    icon_loc = None
    if has_icon_loc:
        icon_loc, pos = read_string_data(pos)

    if not target_win and rel_path:
        target_win = rel_path

    return ParsedShortcut(
        target_win_path=target_win,
        arguments=args,
        working_dir=working_dir,
        icon_location=icon_loc,
    )


def _rva_to_offset(sections: list[tuple[int, int, int, int]], rva: int) -> int | None:
    for virt_addr, virt_size, raw_ptr, raw_size in sections:
        span = max(virt_size, raw_size)
        if virt_addr <= rva < virt_addr + span:
            return raw_ptr + (rva - virt_addr)
    return None


def extract_pe_best_icon_bytes(exe_path: Path) -> tuple[bytes, str] | None:
    """Extract the highest-resolution RT_ICON from a Windows PE32/PE32+ executable using seek-based I/O."""
    try:
        file_size = exe_path.stat().st_size
        if file_size < 0x100:
            return None
        with exe_path.open("rb") as fh:
            dos = fh.read(0x40)
            if len(dos) < 0x40 or dos[:2] != b"MZ":
                return None
            pe_off = struct.unpack_from("<I", dos, 0x3C)[0]
            if pe_off + 24 > file_size:
                return None
            fh.seek(pe_off)
            coff = fh.read(24)
            if len(coff) < 24 or coff[:4] != b"PE\x00\x00":
                return None

            num_sections = struct.unpack_from("<H", coff, 6)[0]
            opt_hdr_size = struct.unpack_from("<H", coff, 20)[0]
            opt_off = pe_off + 24
            if opt_off + opt_hdr_size > file_size or opt_hdr_size < 2:
                return None

            opt = fh.read(opt_hdr_size)
            if len(opt) < opt_hdr_size:
                return None
            magic = struct.unpack_from("<H", opt, 0)[0]
            dd_rel = 112 if magic == 0x20B else 96
            if dd_rel + 24 > opt_hdr_size:
                return None
            rsrc_rva, rsrc_size = struct.unpack_from("<II", opt, dd_rel + 16)
            if rsrc_rva == 0 or rsrc_size == 0:
                return None

            capped_sections = min(num_sections, 96)
            sec_raw = fh.read(capped_sections * 40)
            sections: list[tuple[int, int, int, int]] = []
            for i in range(capped_sections):
                s = i * 40
                if s + 40 > len(sec_raw):
                    break
                virt_size, virt_addr, raw_size, raw_ptr = struct.unpack_from("<IIII", sec_raw, s + 8)
                sections.append((virt_addr, virt_size, raw_ptr, raw_size))

            rsrc_base = _rva_to_offset(sections, rsrc_rva)
            if rsrc_base is None or rsrc_base >= file_size:
                return None

            def iter_dir(dir_off: int) -> list[tuple[int | None, int]]:
                if dir_off < 0 or dir_off + 16 > file_size:
                    return []
                fh.seek(dir_off)
                hdr = fh.read(16)
                if len(hdr) < 16:
                    return []
                named_cnt, id_cnt = struct.unpack_from("<HH", hdr, 12)
                total_cnt = min(named_cnt + id_cnt, 512)
                raw_entries = fh.read(total_cnt * 8)
                entries: list[tuple[int | None, int]] = []
                for pos in range(0, len(raw_entries) - 7, 8):
                    name_or_id, offset_to_data = struct.unpack_from("<II", raw_entries, pos)
                    ident = None if (name_or_id & 0x80000000) else name_or_id
                    entries.append((ident, offset_to_data))
                return entries

            # Collect RT_ICON (type == 3) locations without reading payloads until we find the largest
            best_loc: tuple[int, int] | None = None
            for res_type, lvl2_rel in iter_dir(rsrc_base):
                if res_type != 3 or not (lvl2_rel & 0x80000000):
                    continue
                lvl2_off = rsrc_base + (lvl2_rel & 0x7FFFFFFF)
                for icon_id, lvl3_rel in iter_dir(lvl2_off):
                    if icon_id is None or not (lvl3_rel & 0x80000000):
                        continue
                    lvl3_off = rsrc_base + (lvl3_rel & 0x7FFFFFFF)
                    for _, data_rel in iter_dir(lvl3_off):
                        if data_rel & 0x80000000:
                            continue
                        entry_off = rsrc_base + data_rel
                        if 0 <= entry_off and entry_off + 16 <= file_size:
                            fh.seek(entry_off)
                            entry_raw = fh.read(16)
                            if len(entry_raw) == 16:
                                data_rva, data_sz = struct.unpack_from("<II", entry_raw, 0)
                                file_off = _rva_to_offset(sections, data_rva)
                                # Cap single icon resource to 16 MB to protect against corrupt headers
                                if (
                                    file_off is not None
                                    and 0 <= file_off
                                    and 0 < data_sz <= 16 * 1024 * 1024
                                    and file_off + data_sz <= file_size
                                ):
                                    if best_loc is None or data_sz > best_loc[1]:
                                        best_loc = (file_off, data_sz)
                        break

            if best_loc is None:
                return None

            fh.seek(best_loc[0])
            best_blob = fh.read(best_loc[1])
            if len(best_blob) != best_loc[1]:
                return None
    except OSError:
        return None

    if best_blob.startswith(b"\x89PNG\r\n\x1a\n"):
        return best_blob, "png"

    # Wrap DIB bitmap resource into a standalone 1-entry .ico file
    if len(best_blob) >= 40:
        hdr_size, width, height2, planes, bpp = struct.unpack_from("<IiiHH", best_blob, 0)
        if hdr_size == 40:
            abs_w = abs(width)
            w_byte = 0 if abs_w >= 256 else max(1, abs_w)
            real_h = abs(height2) // 2
            h_byte = 0 if real_h >= 256 else max(1, real_h)
            ico_hdr = struct.pack("<HHH", 0, 1, 1)
            ico_dir = struct.pack(
                "<BBBBHHII", w_byte, h_byte, 0, 0, planes or 1, bpp or 32, len(best_blob), 22
            )
            return ico_hdr + ico_dir + best_blob, "ico"
    return None


def ensure_exe_icon_png(exe_path: Path, icons_cache_dir: Path) -> Path | None:
    """Extract and convert an executable's icon to a cached macOS PNG file."""
    if not exe_path.is_file():
        return None
    icons_cache_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(str(exe_path).encode("utf-8")).hexdigest()[:16]
    out_png = icons_cache_dir / f"{digest}.png"
    if out_png.is_file():
        return out_png

    noicon_marker = icons_cache_dir / f"{digest}.noicon"
    try:
        exe_mtime_ns = exe_path.stat().st_mtime_ns
        if noicon_marker.is_file() and noicon_marker.read_text(encoding="utf-8").strip() == str(exe_mtime_ns):
            return None
    except OSError:
        exe_mtime_ns = 0

    extracted = extract_pe_best_icon_bytes(exe_path)
    if extracted is None:
        try:
            noicon_marker.write_text(f"{exe_mtime_ns}\n", encoding="utf-8")
        except OSError:
            pass
        return None
    blob, fmt = extracted
    if fmt == "png":
        out_png.write_bytes(blob)
        noicon_marker.unlink(missing_ok=True)
        return out_png

    tmp_ico = icons_cache_dir / f"{digest}.ico"
    tmp_ico.write_bytes(blob)
    subprocess.run(
        ["/usr/bin/sips", "-s", "format", "png", str(tmp_ico), "--out", str(out_png)],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    tmp_ico.unlink(missing_ok=True)
    if out_png.is_file():
        noicon_marker.unlink(missing_ok=True)
        return out_png
    return None


def _default_compat_args(exe_path: Path) -> list[str]:
    import ntpath

    low = ntpath.basename(str(exe_path)).lower()
    if low == "epicgameslauncher.exe":
        return [
            "-SkipBuildPatchPrereq",
            "-DisableOverlayWindowPrimer",
            "-nocefaccelpaint",
            "-ini:Engine:[ConsoleVariables]:r.CEFGPUAcceleration=0",
        ]
    if low == "steam.exe":
        return [
            "-noverifyfiles",
            "-no-cef-sandbox",
            "-cef-disable-gpu",
            "-cef-disable-gpu-compositing",
        ]
    return []


SKIP_EXE_PATTERNS = (
    "unins",
    "crash",
    "helper",
    "redist",
    "vcredist",
    "dxsetup",
    "dxwebsetup",
    "updater",
    "prereq",
    "unitycrash",
    "ue4prereq",
    "steamerrorreporter",
    "steamservice",
    "steamsysinfo",
    "steam_monitor",
    "steamxboxutil",
    "streaming_client",
    "gameoverlayui",
    "writeminidump",
    "fossilize",
    "gldriverquery",
    "vulkandriverquery",
    "secure_desktop_capture",
    "x64launcher",
    "x86launcher",
    "drivers.exe",
    "epicwebhelper",
    "unrealcefsubprocess",
    "cefsubprocess",
    "buildpatchtool",
    "launcherprereq",
    "installchainer",
    "eosoverlay",
    "easyanticheat",
    "agent.exe",
    "blizzardbrowser",
    "blizzarderror",
    "galaxycommunication",
    "galaxyupdater",
    "notifications renderer",
    "eabackgroundservice",
    "ealaunchhelper",
    "easteamproxy",
    "link2ea",
    "igoproxy",
    "qtwebengineprocess",
    "uplaywebcore",
    "upcelevationservice",
    "socialclubhelper",
    "rockstarservice",
    "rockstarerrorhandler",
    "launcherpatcher",
    "webview2",
    "edgewebview",
    "vc_redist",
    "_real.exe",
    "rockstarsteamhelper",
    "social-club-setup",
    "unrealenginelauncher",
    "unrealversionselector",
    "epicgameslauncher",
)


def discover_bottle_apps(manager: BottleManager, bottle_name: str) -> list[DiscoveredApp]:
    """Discover installed launchers, Windows shortcuts (.lnk), and games in a bottle."""
    from opengame.catalog import STORE_CATALOG

    bdir = manager.bottle_path(bottle_name)
    drive_c = bdir / "drive_c"
    if not drive_c.is_dir():
        return []

    from opengame.game_profiles import resolve_game_profile

    cfg = manager.load_config(bottle_name)
    icons_dir = bdir / ".opengame_icons"
    apps: list[DiscoveredApp] = []
    seen_exes: set[str] = set()

    def register_app(
        name: str,
        exe: Path,
        *,
        args: list[str] | None = None,
        working_dir: Path | None = None,
        kind: str = "app",
    ) -> None:
        resolved = exe.resolve()
        key = str(resolved).lower()
        if key in seen_exes or not exe.is_file():
            return
        seen_exes.add(key)
        final_args = list(args) if args else _default_compat_args(exe)
        icon_png = ensure_exe_icon_png(exe, icons_dir)
        resolved_prof = resolve_game_profile(bdir, exe, cfg)
        app_id = hashlib.sha1(f"{name}:{resolved}".encode("utf-8")).hexdigest()[:12]
        apps.append(
            DiscoveredApp(
                id=app_id,
                name=name,
                exe_path=str(exe),
                args=final_args,
                working_dir=str(working_dir or exe.parent),
                icon_png=str(icon_png) if icon_png else None,
                kind=kind,
                profile_badge=resolved_prof.badge_label(),
                anticheat_status=resolved_prof.anticheat_status,
                anticheat_badge=resolved_prof.anticheat_badge,
                anticheat_summary=resolved_prof.anticheat_summary,
            )
        )

    # 1. Known Store Launchers (register first matching hint per store)
    for store in STORE_CATALOG:
        for rel in store.executable_hints:
            cand = bdir / rel
            if cand.is_file():
                register_app(store.name, cand, args=list(store.launch_args), kind="store")
                break

    # 2. Windows Start Menu & Desktop .lnk Shortcuts
    lnk_roots = [
        drive_c / "ProgramData" / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        drive_c / "users" / "Public" / "Desktop",
    ]
    users_dir = drive_c / "users"
    if users_dir.is_dir():
        for u in users_dir.iterdir():
            if u.is_dir() and u.name.lower() != "public":
                lnk_roots.append(u / "Desktop")
                lnk_roots.append(
                    u / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs"
                )

    for root in lnk_roots:
        if not root.is_dir():
            continue
        for lnk in sorted(root.rglob("*.lnk")):
            low_stem = lnk.stem.lower()
            if any(k in low_stem for k in ("uninstall", "readme", "website", "manual", "help")):
                continue
            parsed = parse_lnk_file(lnk)
            if not parsed or not parsed.target_win_path:
                continue
            target_posix = win_to_posix_path(parsed.target_win_path, bdir)
            if target_posix and target_posix.suffix.lower() == ".exe" and target_posix.is_file():
                if any(tok in target_posix.name.lower() for tok in SKIP_EXE_PATTERNS):
                    continue
                wdir = (
                    win_to_posix_path(parsed.working_dir, bdir)
                    if parsed.working_dir
                    else target_posix.parent
                )
                if parsed.arguments:
                    try:
                        parsed_args = shlex.split(parsed.arguments, posix=False)
                    except ValueError:
                        parsed_args = parsed.arguments.split()
                else:
                    parsed_args = []
                if not parsed_args:
                    parsed_args = _default_compat_args(target_posix)
                register_app(
                    lnk.stem,
                    target_posix,
                    args=parsed_args,
                    working_dir=wdir if (wdir and wdir.is_dir()) else target_posix.parent,
                    kind="shortcut",
                )

    # 3. Direct scan of game store libraries & Program Files for standalone games
    scan_roots = [
        drive_c / "Program Files (x86)" / "Steam" / "steamapps" / "common",
        drive_c / "Program Files" / "Epic Games",
        drive_c / "Program Files (x86)" / "GOG Galaxy" / "Games",
        drive_c / "Program Files (x86)" / "Ubisoft" / "Ubisoft Game Launcher" / "games",
        drive_c / "Program Files" / "EA Games",
        drive_c / "Program Files" / "Rockstar Games",
        drive_c / "Program Files",
        drive_c / "Program Files (x86)",
    ]
    skip_dirs = {
        "common files",
        "internet explorer",
        "windows media player",
        "windows nt",
        "windows mail",
        "windows photo viewer",
        "windows powershell",
    }
    prune_asset_dirs = {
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
    for sroot in scan_roots:
        if not sroot.is_dir():
            continue
        for top in sorted(sroot.iterdir()):
            if not top.is_dir() or top.name.lower() in skip_dirs:
                continue
            if sroot.name.lower() == "epic games" and top.name.lower() in ("launcher", "epic online services"):
                continue
            if sroot.name.lower() == "rockstar games" and top.name.lower() in ("launcher", "social club"):
                continue
            top_low = top.name.lower()
            base_depth = len(top.parts)
            for dirpath, dirnames, filenames in os.walk(top):
                cur_dir = Path(dirpath)
                depth = len(cur_dir.parts) - base_depth
                dirnames.sort()
                if depth >= 3:
                    dirnames.clear()
                else:
                    pruned: list[str] = []
                    for d in dirnames:
                        d_low = d.lower()
                        if d_low in prune_asset_dirs:
                            continue
                        if top_low == "steam" and depth == 0 and d_low in ("bin", "package", "tenfoot"):
                            continue
                        if top_low == "epic games" and d_low in ("engine", "portal", "epic online services"):
                            continue
                        pruned.append(d)
                    dirnames[:] = pruned
                for fname in sorted(filenames):
                    low = fname.lower()
                    if not low.endswith(".exe"):
                        continue
                    if any(tok in low for tok in SKIP_EXE_PATTERNS):
                        continue
                    exe = cur_dir / fname
                    register_app(exe.stem, exe, kind="app")
                    if len(apps) >= 50:
                        return apps

    return apps
