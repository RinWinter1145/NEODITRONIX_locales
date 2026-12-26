from __future__ import annotations
from dataclasses import dataclass
import os
from pathlib import Path
import plistlib
import re
import sys
from .common import ToolError

@dataclass(frozen=True)
class GameTarget:
    archive: Path
    root: Path
    executables: tuple[Path, ...]
    layout: str

def resolve_game(value) -> GameTarget:
    path = Path(value).expanduser().resolve()
    if path.is_file() and path.name.lower() == "app.asar":
        archive = path
    else:
        if path.is_file():
            path = path.parent
            if path.name == "MacOS" and path.parent.name == "Contents": path = path.parent.parent
        choices = [path / "resources/app.asar", path / "Contents/Resources/app.asar",
                   path / "Resources/app.asar", path / "app.asar"]
        choices.extend(sorted(path.glob("*.app/Contents/Resources/app.asar")))
        archive = next((candidate for candidate in choices if candidate.is_file()), None)
        if archive is None:
            raise ToolError(f"找不到 app.asar：{path}\n可选择游戏目录、可执行文件、macOS .app 或 app.asar。")
    if archive.parent.name == "Resources" and archive.parent.parent.name == "Contents":
        root = archive.parent.parent.parent
        executables = tuple(p for p in (root / "Contents/MacOS").glob("*") if p.is_file())
        layout = "macos-app"
    else:
        root = archive.parent.parent
        executables = tuple(p for p in root.iterdir() if p.is_file() and
                            (p.name.casefold() == "neoditronix" or p.name.casefold() == "neoditronix.exe"))
        layout = "windows" if any(p.suffix.casefold() == ".exe" for p in executables) else "linux"
    return GameTarget(archive.resolve(), root.resolve(), executables, layout)

def candidate_steam_roots(home: Path, platform: str, environ: dict) -> list[Path]:
    if platform == "win32":
        values = [Path(environ[key]) / "Steam" for key in ("PROGRAMFILES(X86)", "PROGRAMFILES") if environ.get(key)]
    elif platform == "darwin":
        values = [home / "Library/Application Support/Steam"]
    else:
        values = [home / ".local/share/Steam", home / ".steam/steam", home / ".steam/root",
                  home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"]
    return values

def discover_games(home=None, platform=None, environ=None):
    roots = candidate_steam_roots(Path.home() if home is None else Path(home), platform or sys.platform,
                                  dict(os.environ) if environ is None else environ)
    if sys.platform == "win32" and platform in (None, "win32") and home is None and environ is None:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                roots.append(Path(winreg.QueryValueEx(key, "SteamPath")[0]))
        except (ImportError, OSError):
            pass
    libraries = list(roots)
    for root in roots:
        manifest = root / "steamapps/libraryfolders.vdf"
        if manifest.is_file():
            content = manifest.read_text(encoding="utf-8-sig", errors="replace")
            for raw in re.findall(r'"path"\s*"((?:\\.|[^"\\])*)"', content):
                libraries.append(Path(raw.replace("\\\\", "\\").replace('\\"', '"')))
    found = []
    for library in libraries:
        candidate = library / "steamapps/common/NEODITRONIX"
        try:
            target = resolve_game(candidate)
        except (ToolError, OSError):
            continue
        if target.archive not in [item.archive for item in found]:
            found.append(target)
    return found

def ensure_stopped(target: GameTarget, process_iter=None):
    try:
        import psutil
    except ImportError as error:
        raise ToolError("进程检测需要 psutil。请先运行 python -m pip install -r requirements.txt") from error
    paths = {os.path.normcase(str(path.resolve())) for path in target.executables}
    names = {path.name.casefold() for path in target.executables}
    iterator = psutil.process_iter(["pid", "exe", "name"], ad_value=None) if process_iter is None else process_iter()
    for process in iterator:
        try:
            info = process.info
            executable = info.get("exe")
            if executable and os.path.normcase(str(Path(executable).resolve())) in paths:
                raise ToolError("请先退出游戏，再安装或还原本地化补丁。")
            if executable and (info.get("name") or Path(executable).name).casefold() in names:
                for candidate in target.executables:
                    try: same = os.path.samefile(executable,candidate)
                    except OSError: same = False
                    if same: raise ToolError("请先退出游戏，再安装或还原本地化补丁。")
            if not executable and (info.get("name") or "").casefold() in names:
                raise ToolError("检测到同名游戏进程，暂时无法读取其路径；请先退出游戏。")
        except (psutil.NoSuchProcess, psutil.AccessDenied, FileNotFoundError, ProcessLookupError):
            continue

def check_install_constraints(target: GameTarget):
    # Preserve application security metadata; never disable integrity checking.
    if target.layout == "macos-app":
        info = target.root / "Contents/Info.plist"
        if info.is_file():
            with info.open("rb") as stream:
                metadata = plistlib.load(stream)
            if metadata.get("ElectronAsarIntegrity"):
                raise ToolError("该 macOS 版本声明了内嵌 ASAR 完整性校验。可构建语言包，但此工具不会更改校验或签名配置；需要游戏支持的安装方式。")
