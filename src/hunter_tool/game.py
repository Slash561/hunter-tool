"""Finds theHunter: Call of the Wild (Steam or Epic Games) and the saves."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import vdf

APP_ID = "518790"
GAME_EXE = "theHunterCotW_F.exe"
STEAM, EPIC = "Steam", "Epic Games"


@dataclass
class GameInstall:
    path: Path
    launcher: str  # STEAM or EPIC
    version: str  # Steam build or Epic version number
    last_updated: datetime | None = None  # when the launcher last updated the game


@dataclass
class SaveProfile:
    account_id: str  # Steam ID or Epic account (folder name)
    launcher: str
    path: Path
    last_modified: datetime | None
    population_files: int

    @property
    def folder_name(self) -> str:
        """Folder name for backups."""
        return f"{self.launcher} {self.account_id}"


@dataclass
class Status:
    game: GameInstall | None = None
    saves: list[SaveProfile] = field(default_factory=list)  # most recently saved first
    game_running: bool = False


# ---------------------------------------------------------------- Steam


def _read_registry(root_name: str, key: str, value: str) -> str | None:
    if sys.platform != "win32":
        return None
    import winreg

    root = getattr(winreg, root_name)
    try:
        with winreg.OpenKey(root, key) as k:
            data, _ = winreg.QueryValueEx(k, value)
            return os.path.expandvars(str(data))
    except OSError:
        return None


def find_steam_path() -> Path | None:
    for root, key, value in (
        ("HKEY_CURRENT_USER", r"Software\Valve\Steam", "SteamPath"),
        ("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
    ):
        raw = _read_registry(root, key, value)
        if raw and Path(raw).is_dir():
            return Path(raw)
    return None


def steam_libraries(steam: Path) -> list[Path]:
    libs = [steam]
    lf = steam / "steamapps" / "libraryfolders.vdf"
    if lf.is_file():
        data = vdf.get_ci(vdf.parse(lf.read_text(encoding="utf-8", errors="replace")), "libraryfolders") or {}
        for entry in data.values():
            p = vdf.get_ci(entry, "path") if isinstance(entry, dict) else None
            if p and Path(p) not in libs:
                libs.append(Path(p))
    return libs


def find_steam_game(steam: Path) -> GameInstall | None:
    for lib in steam_libraries(steam):
        manifest = lib / "steamapps" / f"appmanifest_{APP_ID}.acf"
        if not manifest.is_file():
            continue
        state = vdf.get_ci(vdf.parse(manifest.read_text(encoding="utf-8", errors="replace")), "AppState") or {}
        install_dir = vdf.get_ci(state, "installdir")
        if not install_dir:
            continue
        path = lib / "steamapps" / "common" / install_dir
        if path.is_dir():
            updated = int(vdf.get_ci(state, "LastUpdated") or 0)
            return GameInstall(
                path=path,
                launcher=STEAM,
                version=vdf.get_ci(state, "buildid") or "?",
                last_updated=datetime.fromtimestamp(updated) if updated else None,
            )
    return None


# ---------------------------------------------------------------- Epic Games


def epic_manifest_dir() -> Path:
    return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"


def find_epic_game(manifests: Path | None = None) -> GameInstall | None:
    """The Epic Games Launcher writes one JSON file (*.item) per game with its install folder."""
    folder = manifests or epic_manifest_dir()
    if not folder.is_dir():
        return None
    for item in sorted(folder.glob("*.item")):
        try:
            data = json.loads(item.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        name = str(data.get("DisplayName", "")).lower()
        exe = str(data.get("LaunchExecutable", "")).lower()
        if not (exe.endswith(GAME_EXE.lower()) or ("thehunter" in name and "call of the wild" in name)):
            continue
        path = Path(str(data.get("InstallLocation", "")))
        if path.is_dir():
            return GameInstall(
                path=path,
                launcher=EPIC,
                version=str(data.get("AppVersionString") or "?"),
                last_updated=datetime.fromtimestamp(item.stat().st_mtime),
            )
    return None


def find_game() -> GameInstall | None:
    steam = find_steam_path()
    return (find_steam_game(steam) if steam else None) or find_epic_game()


def _process_running(exe: str) -> bool:
    if sys.platform != "win32":
        return False
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {exe}", "/NH"],
        capture_output=True,
        encoding="oem",  # Windows output uses the OEM code page (umlauts on German Windows)
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW,
    ).stdout
    return exe.lower() in out.lower()


# ---------------------------------------------------------------- Saves


def documents_dir() -> Path:
    raw = _read_registry(
        "HKEY_CURRENT_USER",
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        "Personal",
    )
    return Path(raw) if raw else Path.home() / "Documents"


def save_roots() -> list[tuple[str, Path]]:
    base = documents_dir() / "Avalanche Studios"
    return [(STEAM, base / "COTW" / "Saves"), (EPIC, base / "Epic Games Store" / "COTW" / "Saves")]


def find_saves(roots: list[tuple[str, Path]] | None = None) -> list[SaveProfile]:
    """All save folders (one per account), most recently saved first."""
    profiles = []
    for launcher, root in roots or save_roots():
        if not root.is_dir():
            continue
        for d in sorted(root.iterdir()):
            if not (d.is_dir() and d.name.isalnum()):
                continue
            files = [f for f in d.iterdir() if f.is_file()]
            if not files:
                continue
            last = max(f.stat().st_mtime for f in files)
            profiles.append(SaveProfile(
                account_id=d.name,
                launcher=launcher,
                path=d,
                last_modified=datetime.fromtimestamp(last),
                population_files=sum(f.name.startswith("animal_population_") for f in files),
            ))
    return sorted(profiles, key=lambda s: s.last_modified, reverse=True)


# ---------------------------------------------------------------- Process


def is_game_running() -> bool:
    return _process_running(GAME_EXE)


def data_dir() -> Path:
    """The tool's own folder: Documents\\Hunter Tool (backups etc.)."""
    return documents_dir() / "Hunter Tool"


# ---------------------------------------------------------------- everything together


def collect_status() -> Status:
    return Status(game=find_game(), saves=find_saves(), game_running=is_game_running())
