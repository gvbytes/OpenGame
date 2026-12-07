"""Native Win32 (PE32) & Win64 (PE32+) CEF in-process GPU shims for all PC game launchers.

Under Wine on macOS, Chromium 126+ embedded web helpers (Steam, Epic Games, GOG Galaxy,
Battle.net, Ubisoft Connect, Rockstar Games Launcher) render solid black windows unless
Chromium runs its compositor/GPU work inside the browser process (``--in-process-gpu``).

This module installs a tiny (8,704-byte), zero-CRT GUI executable (auto-matched to 32-bit
``0x014c`` or 64-bit ``0x8664``) in place of known CEF helper binaries, backing up
``<name>.exe`` to ``<name>_real.exe``. When invoked for the main browser process
(no ``--type=`` argument), the shim appends ``--in-process-gpu --disable-gpu --no-sandbox``
(overridable via ``OPENGAME_CEF_FLAGS``), assigns ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE``,
and mirrors the exit code.
"""

from __future__ import annotations

import base64
import shutil
import zlib
from functools import lru_cache
from pathlib import Path

_CEF_SHIM64_ZLIB_B64 = (
    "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"
)

_CEF_SHIM32_ZLIB_B64 = (
    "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"
)

SHIM_SIZE = 8704
MIN_REAL_HELPER_SIZE = 65536


@lru_cache(maxsize=2)
def get_cef_shim_bytes(arch: str = "x64") -> bytes:
    """Decompress and return the 8,704-byte Win64 ('x64') or Win32 ('x86') CEF shim."""
    payload = _CEF_SHIM32_ZLIB_B64 if arch == "x86" else _CEF_SHIM64_ZLIB_B64
    data = zlib.decompress(base64.b64decode(payload))
    assert len(data) == SHIM_SIZE and data[:2] == b"MZ"
    return data


_STATIC_CEF_HELPERS = (
    # Steam (64-bit & legacy Win7x64)
    "Program Files (x86)/Steam/bin/cef/cef.win64/steamwebhelper.exe",
    "Program Files/Steam/bin/cef/cef.win64/steamwebhelper.exe",
    "Program Files (x86)/Steam/bin/cef/cef.win7x64/steamwebhelper.exe",
    # Ubisoft Connect (32-bit / 64-bit)
    "Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UplayWebCore.exe",
    "Program Files/Ubisoft/Ubisoft Game Launcher/UplayWebCore.exe",
)

# Helpers that work natively without CEF shim wrapping (wrapping breaks subprocess
# Mojo/IPC checks, VersionInfo queries, or ntdll per-executable renderer rules).
_RESTORE_UNSHIM_HELPERS = (
    "Program Files/Epic Games/Launcher/Engine/Binaries/Win64/EpicWebHelper.exe",
    "Program Files (x86)/Epic Games/Launcher/Engine/Binaries/Win64/EpicWebHelper.exe",
    "Program Files (x86)/Epic Games/Launcher/Engine/Binaries/Win32/EpicWebHelper.exe",
    "Program Files/Rockstar Games/Social Club/SocialClubHelper.exe",
    "Program Files (x86)/Rockstar Games/Social Club/SocialClubHelper.exe",
)


def _iter_candidate_helpers(drive_c: Path) -> list[Path]:
    found: list[Path] = []
    for rel in _STATIC_CEF_HELPERS:
        p = drive_c / rel
        if p.is_file():
            found.append(p)

    # GOG Galaxy & Battle.net versioned helper subfolders
    for pattern in (
        "Program Files (x86)/GOG Galaxy/**/GalaxyClient Helper.exe",
        "Program Files/GOG Galaxy/**/GalaxyClient Helper.exe",
        "Program Files (x86)/Battle.net/Battle.net.*/Battle.net Helper.exe",
        "Program Files/Battle.net/Battle.net.*/Battle.net Helper.exe",
    ):
        for p in drive_c.glob(pattern):
            if p.is_file():
                found.append(p)
    return found


def _pe_arch(path: Path) -> str | None:
    """Return ``'x64'`` for PE32+ (0x8664), ``'x86'`` for PE32 (0x014c), else ``None``."""
    try:
        with path.open("rb") as fh:
            hdr = fh.read(512)
        if len(hdr) < 0x100 or hdr[:2] != b"MZ":
            return None
        pe_off = int.from_bytes(hdr[0x3C:0x40], "little")
        if pe_off + 6 > len(hdr) or hdr[pe_off : pe_off + 4] != b"PE\x00\x00":
            return None
        machine = int.from_bytes(hdr[pe_off + 4 : pe_off + 6], "little")
        if machine == 0x8664:
            return "x64"
        if machine == 0x014C:
            return "x86"
        return None
    except OSError:
        return None


def install_shim_for_helper(helper: Path) -> bool:
    """Idempotently install the ``--in-process-gpu`` shim for a single CEF helper executable."""
    try:
        st = helper.stat()
    except OSError:
        return False
    real_backup = helper.with_name(f"{helper.stem}_real{helper.suffix}")
    if st.st_size == SHIM_SIZE and real_backup.is_file():
        return False
    if st.st_size < MIN_REAL_HELPER_SIZE:
        return False
    arch = _pe_arch(helper)
    if arch is None:
        return False
    try:
        shutil.copy2(helper, real_backup)
        helper.write_bytes(get_cef_shim_bytes(arch))
        return True
    except OSError:
        return False


def install_cef_shim_in_bottle(bottle_dir: Path) -> int:
    """Idempotently install the ``--in-process-gpu`` shim for 32-bit & 64-bit CEF helpers."""
    drive_c = bottle_dir / "drive_c"
    if not drive_c.is_dir():
        return 0

    for rel in _RESTORE_UNSHIM_HELPERS:
        helper = drive_c / rel
        real_backup = helper.with_name(f"{helper.stem}_real{helper.suffix}")
        try:
            if helper.is_file() and helper.stat().st_size == SHIM_SIZE and real_backup.is_file():
                shutil.copy2(real_backup, helper)
        except OSError:
            pass

    patched = 0
    for helper in _iter_candidate_helpers(drive_c):
        if install_shim_for_helper(helper):
            patched += 1
    return patched
