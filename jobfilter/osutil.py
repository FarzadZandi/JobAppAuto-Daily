from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def is_windows() -> bool:
    return sys.platform.startswith("win")


def is_mac() -> bool:
    return sys.platform == "darwin"


def open_path(path: str | Path) -> None:
    if is_windows():
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["open" if is_mac() else "xdg-open", str(path)])


def browser_path(preferred: str = "auto") -> str | None:
    names = [preferred] if preferred != "auto" else ["edge", "chrome"]
    candidates: dict[str, list[str]] = {
        "edge": ["msedge", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"],
        "chrome": ["chrome", "google-chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"],
    }
    if is_mac():
        # A browser dragged into the person's own Applications folder (no administrator rights) lives here.
        candidates["edge"].append(str(Path.home() / "Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"))
        candidates["chrome"].append(str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
    if is_windows():
        roots = [os.environ.get("PROGRAMFILES", ""), os.environ.get("PROGRAMFILES(X86)", ""), os.environ.get("LOCALAPPDATA", "")]
        candidates["edge"] += [str(Path(r) / "Microsoft/Edge/Application/msedge.exe") for r in roots if r]
        candidates["chrome"] += [str(Path(r) / "Google/Chrome/Application/chrome.exe") for r in roots if r]
    for name in names:
        for value in candidates.get(name, []):
            found = shutil.which(value) or (value if Path(value).exists() else None)
            if found:
                return found
    return None


def notify(title: str, text: str) -> None:
    if is_mac():
        subprocess.run(["osascript", "-e", f"display notification {_osa(text)} with title {_osa(title)}"], check=False)


def _osa(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def alert(title: str, text: str) -> None:
    if is_windows():
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, title, 0)
    elif is_mac():
        subprocess.run(["osascript", "-e", f"display alert {_osa(title)} message {_osa(text)}"], check=False)
    else:
        print(f"{title}: {text}", file=sys.stderr)


def ask(title: str, text: str, *, default: bool = True) -> bool:
    """A yes/no question in a small window (no console needed). Without a window system: the default."""
    try:
        if is_windows():
            import ctypes
            return ctypes.windll.user32.MessageBoxW(0, text, title, 0x24 | 0x40000) == 6   # Yes/No, question, on top
        if is_mac():
            done = subprocess.run(["osascript", "-e", f"display dialog {_osa(text)} with title {_osa(title)} "
                                   'buttons {"No", "Yes"} default button "Yes" with icon note'],
                                  capture_output=True, text=True, check=False)
            return done.returncode == 0 and "Yes" in done.stdout
    except OSError:
        pass
    print(f"{title}: {text} -> {'yes' if default else 'no'}", file=sys.stderr)
    return default


def listening_pid(port: int) -> int | None:
    """The process that listens on 127.0.0.1:<port> (Windows netstat, macOS and Linux lsof)."""
    try:
        if is_windows():
            out = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, check=False,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[1].endswith(f":{port}") and parts[3].upper() in {"LISTENING", "ABHÖREN"}:
                    return int(parts[4])
            return None
        out = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], capture_output=True, text=True,
                             check=False).stdout.split()
        return int(out[0]) if out else None
    except (OSError, ValueError):
        return None


def process_alive(pid: int) -> bool:
    """Whether a process with this id still runs (read only)."""
    if pid <= 0:
        return False
    if is_windows():
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == 259    # STILL_ACTIVE
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def end_process(pid: int) -> bool:
    """Stop one process of the person's own (an older jobfilter that cannot be asked to quit)."""
    try:
        if is_windows():
            return subprocess.run(["taskkill", "/PID", str(int(pid)), "/F"], capture_output=True, check=False,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0
        import os
        import signal
        os.kill(int(pid), signal.SIGTERM)
        return True
    except (OSError, ValueError):
        return False


def nfc_name(name: str) -> str:
    """A file name in composed form (NFC). macOS often returns umlauts decomposed (NFD: "a" plus a combining mark),
    while names typed in YAML, by Claude or in a form are composed: compared as text they differ."""
    import unicodedata
    return unicodedata.normalize("NFC", str(name))


def nfc_path(path: Path) -> Path:
    """The path with an NFC file name when the file opens under that name (always on a Mac: APFS finds a file under
    either form). On a system where only the stored form opens (Linux), the path stays as it is."""
    name = nfc_name(path.name)
    if name == path.name:
        return path
    candidate = path.with_name(name)
    return candidate if candidate.exists() else path


def app_data_dir() -> Path:
    if is_windows():
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "jobfilter"
    if is_mac():
        return Path.home() / "Library/Application Support/jobfilter"
    return Path.home() / ".local/share/jobfilter"


def soffice_path() -> str | None:
    for value in ("soffice", "libreoffice", "/Applications/LibreOffice.app/Contents/MacOS/soffice", r"C:\Program Files\LibreOffice\program\soffice.exe"):
        found = shutil.which(value) or (value if Path(value).exists() else None)
        if found:
            return found
    return None


def claude_candidates() -> tuple[str, ...]:
    """Every place Claude Code's command line is usually installed, also when it is not on PATH.

    A program started by double-click (Finder, Explorer) does not read the shell profile, so Homebrew's and npm's
    folders may be missing from its PATH. Order: PATH, the native installer, Homebrew (Apple Silicon, then Intel),
    npm's global folders, the older "local" install. On Windows only claude.exe counts (see claude_writer.find_claude).
    """
    home = Path.home()
    if is_windows():
        values = [shutil.which("claude.exe"), str(home / ".local/bin/claude.exe")]
    else:
        values = [shutil.which("claude"), str(home / ".local/bin/claude")]
        if is_mac():
            values += ["/opt/homebrew/bin/claude", "/usr/local/bin/claude"]
        values += [str(home / ".claude/local/claude"), str(home / ".npm-global/bin/claude"), str(home / ".volta/bin/claude"),
                   str(home / ".bun/bin/claude"), str(home / "Library/pnpm/claude")]
        values += sorted((str(path) for path in home.glob(".nvm/versions/node/*/bin/claude")), reverse=True)
    seen: list[str] = []
    for value in values:
        if value and value not in seen and (shutil.which(value) or Path(value).exists()):
            seen.append(value)
    return tuple(seen)


def word_path() -> str | None:
    """Microsoft Word: WINWORD.EXE on Windows, the Word app bundle on a Mac; None elsewhere or when missing."""
    if is_windows():
        found = shutil.which("WINWORD.EXE")
        if found:
            return found
        for root in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            if not root:
                continue
            for version in ("root/Office16", "Office16", "root/Office15", "Office15"):
                candidate = Path(root) / "Microsoft Office" / version / "WINWORD.EXE"
                if candidate.exists():
                    return str(candidate)
        return None
    if is_mac():
        for candidate in (Path("/Applications/Microsoft Word.app"), Path.home() / "Applications/Microsoft Word.app"):
            if candidate.exists():
                return str(candidate)
    return None


def word_version(app: str | None = None) -> str:
    """The version of Word for Mac from its Info.plist ("16.92"); "" when unknown (also on Windows)."""
    app = app or word_path()
    if not app or not is_mac():
        return ""
    try:
        import plistlib
        with open(Path(app) / "Contents/Info.plist", "rb") as handle:
            return str(plistlib.load(handle).get("CFBundleShortVersionString") or "")
    except (OSError, ValueError):
        return ""


def font_dirs() -> list[Path]:
    """Folders where the system and Office keep fonts. On a Mac, Word brings Calibri inside its own bundle: it
    counts for Word's PDF export only, not for LibreOffice."""
    home = Path.home()
    if is_windows():
        windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        return [windir / "Fonts", Path(os.environ.get("LOCALAPPDATA", home)) / "Microsoft/Windows/Fonts"]
    if is_mac():
        dirs = [home / "Library/Fonts", Path("/Library/Fonts"), Path("/System/Library/Fonts"),
                Path("/System/Library/Fonts/Supplemental")]
        word = word_path()
        if word:
            dirs.append(Path(word) / "Contents/Resources/DFonts")
        return dirs
    return [home / ".fonts", home / ".local/share/fonts", Path("/usr/share/fonts"), Path("/usr/local/share/fonts")]
