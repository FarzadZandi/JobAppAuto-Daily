"""Computer check: what this computer has and the one thing to do for each missing part.

Standard library only: "Check my computer (Mac).command" and "(Windows).bat" run it with the Python they found,
before the app's own packages exist. The same checks are lines of ``python -m jobfilter doctor`` and of the app's
"Check setup" (``doctor.doctor_checks``): one source of truth.

    python -m jobfilter.machine                 every check; asks before installing and before the Claude test
    python -m jobfilter.machine --json out/computer_check.json --yes-install --ping --no-ask

Nothing here prints a key or token: only "set" or "not set".
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import socket
import tempfile
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import osutil

ROOT = Path(__file__).resolve().parent.parent
PYTHON_RANGE = "3.11 to 3.14 (3.12 or 3.13 recommended)"
SUPPORTED = ((3, 11), (3, 14))
PORT = 8791
# Import names of the packages in pyproject.toml's dependencies.
REQUIRED_MODULES = ("requests", "bs4", "lxml", "openpyxl", "yaml", "countrystatecity_countries", "geopy", "pypdf",
                    "PIL", "docx", "simplemma", "rapidfuzz", "sklearn")
AA_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs?was=Analyst&size=1"
AA_KEY = "jobboerse-jobsuche"  # the public key of the Jobsuche website, not a secret
PAID_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    optional: bool = False
    data: dict = field(default_factory=dict)

    def line(self) -> str:
        return f"{'OK' if self.ok else 'MISSING'}  {self.name}: {self.detail}"


def _quick() -> bool:
    """Tests (and the app's quick refresh) skip the network and the test export."""
    return os.environ.get("JOBFILTER_CHECK_QUICK") == "1"


def _run(args: list[str], timeout: float = 30, **kwargs) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, **kwargs)
    except (OSError, subprocess.SubprocessError):
        return None


# 0. The system ----------------------------------------------------------------------------------------------------

def system_check() -> Check:
    machine = platform.machine()
    if osutil.is_mac():
        version = platform.mac_ver()[0] or "unknown"
        translated = _run(["sysctl", "-n", "sysctl.proc_translated"], timeout=5)
        rosetta = bool(translated and translated.stdout.strip() == "1")
        chip = "Apple Silicon" if machine == "arm64" or rosetta else "Intel"
        detail = f"macOS {version}, {chip}" + (" (this Python runs under Rosetta: works, but an arm64 Python is faster)" if rosetta else "")
        major = int(version.split(".")[0]) if version.split(".")[0].isdigit() else 0
        if major and major < 13:
            return Check("computer", False, f"{detail}; macOS 13 or newer is needed: update macOS in System Settings > General > Software Update")
        return Check("computer", True, detail, data={"os": "macOS", "version": version, "chip": chip})
    if osutil.is_windows():
        return Check("computer", True, f"Windows {platform.release()} ({platform.version()}), {machine}",
                     data={"os": "Windows"})
    return Check("computer", True, f"{platform.system()} {platform.release()}, {machine}", data={"os": platform.system()})


# 1. Python and 2. the app's packages ------------------------------------------------------------------------------

def venv_dir() -> Path:
    """The app's own environment, outside the project folder (OneDrive and iCloud would sync thousands of files and
    can remove them); the start files use the same place."""
    if osutil.is_windows():
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "JobAppAuto" / "venv"
    if osutil.is_mac():
        return Path.home() / "Library/Application Support/JobAppAuto/venv"
    return Path.home() / ".local/share/JobAppAuto/venv"


def venv_python(venv: Path | None = None) -> Path:
    venv = venv or venv_dir()
    return venv / ("Scripts/python.exe" if osutil.is_windows() else "bin/python")


def python_check() -> Check:
    version = sys.version_info[:2]
    text = f"Python {platform.python_version()} at {sys.executable}"
    if version < SUPPORTED[0]:
        fix = ("install Python 3.12 from https://www.python.org/downloads/macos/ (the python3 that comes with macOS is "
               "too old)" if osutil.is_mac() else "install Python 3.12 from https://www.python.org/downloads/windows/ "
               "and tick \"Add python.exe to PATH\"" if osutil.is_windows() else "install Python 3.12")
        return Check("Python", False, f"{text} is too old; supported: {PYTHON_RANGE}. To do: {fix}, then double-click "
                                      "the check again")
    if version > SUPPORTED[1]:
        return Check("Python", True, f"{text}; newer than tested ({PYTHON_RANGE}): it should work")
    try:
        import ensurepip  # noqa: F401
        import venv  # noqa: F401
    except ImportError:
        return Check("Python", False, f"{text}, but it cannot create environments (venv or ensurepip missing). To do: "
                                      "install Python from python.org (it includes both)")
    pip = _run([str(venv_python()), "-m", "pip", "--version"]) if venv_python().exists() else _run(
        [sys.executable, "-m", "pip", "--version"])
    pip_text = (pip.stdout.split(" from ")[0] if pip and pip.returncode == 0 else "pip not found here; the app's "
                "environment brings its own")
    return Check("Python", True, f"{text}, supported: {PYTHON_RANGE}; {pip_text}",
                 data={"version": platform.python_version(), "path": sys.executable})


def _pyproject_hash() -> str:
    data = (ROOT / "pyproject.toml").read_bytes()
    return hashlib.sha256(data).hexdigest()


def requirements_check() -> Check:
    venv = venv_dir()
    python = venv_python(venv)
    where = f"the app's environment {venv}"
    if not python.exists():
        return Check("app packages", False, f"not installed yet ({where}). To do: answer y when this check offers to "
                                            "install them, or double-click the Start file once",
                     data={"venv": str(venv), "installed": False})
    probe = ("import importlib.util, json; print(json.dumps([m for m in %r if importlib.util.find_spec(m) is None]))"
             % (REQUIRED_MODULES,))
    done = _run([str(python), "-c", probe], timeout=60)
    if done is None or done.returncode:
        return Check("app packages", False, f"{where} does not start (its Python was moved or updated). To do: answer "
                                            "y when this check offers to install, it builds the environment again",
                     data={"venv": str(venv), "installed": False, "broken": True})
    try:
        missing = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        missing = list(REQUIRED_MODULES)
    if missing:
        return Check("app packages", False, f"missing in {where}: {', '.join(missing)}. To do: answer y when this "
                                            "check offers to install them", data={"venv": str(venv), "missing": missing})
    stale = _stored_hash(venv) not in ("", _pyproject_hash())
    return Check("app packages", True, f"all {len(REQUIRED_MODULES)} installed in {where}"
                 + ("; the package list changed since: the next start updates them" if stale else ""),
                 data={"venv": str(venv), "installed": True})


def _hash_file(venv: Path) -> Path:
    # The Windows and Mac start files keep the marker under different names; both are kept.
    return venv / ("jobfilter_pyproject.sha256" if osutil.is_windows() else ".jobfilter-hash")


def _stored_hash(venv: Path) -> str:
    try:
        return _hash_file(venv).read_text(encoding="utf-8").strip().lower()
    except OSError:
        return ""


def install_requirements(echo=print) -> bool:
    """Build the app's environment and install the packages, exactly as the start files do. Never system-wide and
    never with sudo."""
    if osutil.is_mac() and os.geteuid() == 0:
        echo("Not installed: this check runs as administrator (sudo). Close the window and double-click it again.")
        return False
    venv = venv_dir()
    python = venv_python(venv)
    alive = _run([str(python), "-c", "import sys"]) if python.exists() else None
    if python.exists() and (alive is None or alive.returncode):
        shutil.rmtree(venv, ignore_errors=True)  # its Python was removed or updated: it cannot be repaired
    if not python.exists():
        if sys.version_info < SUPPORTED[0]:
            echo(f"Not installed: Python {platform.python_version()} is too old.")
            return False
        echo(f"Creating the app's environment in {venv} ...")
        venv.parent.mkdir(parents=True, exist_ok=True)
        base = getattr(sys, "_base_executable", sys.executable)
        if subprocess.run([base, "-m", "venv", str(venv)], check=False).returncode:
            echo("Could not create the environment. Nothing in the project folder was changed.")
            return False
    echo("Installing the app's packages (a few minutes the first time) ...")
    target = ".[dev]" if osutil.is_windows() else "."
    done = subprocess.run([str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-e", target],
                          cwd=ROOT, check=False)
    if done.returncode:
        echo("Installing failed (see the lines above). Nothing in the project folder was deleted.")
        return False
    digest = _pyproject_hash()
    _hash_file(venv).write_text(digest.upper() if osutil.is_windows() else digest, encoding="utf-8")
    return True


# 3. Claude Code ---------------------------------------------------------------------------------------------------

def _plan_env() -> dict[str, str]:
    environment = {key: value for key, value in os.environ.items() if key not in PAID_KEYS}
    environment["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] = "1"
    return environment


def claude_install_hint() -> str:
    if osutil.is_windows():
        return ("open PowerShell (Start menu, type PowerShell), paste: irm https://claude.ai/install.ps1 | iex  then "
                "close and reopen PowerShell and run: claude auth login")
    return ("open Terminal (Spotlight, type Terminal), paste: curl -fsSL https://claude.ai/install.sh | bash  then run: "
            "~/.local/bin/claude auth login")


def claude_check(ping: bool = False) -> Check:
    candidates = osutil.claude_candidates()
    if osutil.is_windows():
        candidates = tuple(path for path in candidates if path.lower().endswith(".exe"))
    if not candidates:
        return Check("Claude Code", False, "Claude Code's command line was not found (the desktop app alone does not "
                                           f"count). To do: {claude_install_hint()}", data={"found": False})
    path = candidates[0]
    version_run = _run([path, "--version"], timeout=30, env=_plan_env())
    version = (version_run.stdout.strip().split()[0] if version_run and version_run.returncode == 0
               and version_run.stdout.strip() else "version unknown")
    on_path = path == (shutil.which("claude.exe" if osutil.is_windows() else "claude") or "")
    login = "claude auth login" if on_path else f'"{path}" auth login'
    status_run = _run([path, "auth", "status"], timeout=60, env=_plan_env())
    try:
        info = json.loads(status_run.stdout) if status_run else {}
    except ValueError:
        info = {}
    method = str(info.get("authMethod") or "") if isinstance(info, dict) else ""
    signed_in = bool(status_run and status_run.returncode == 0 and isinstance(info, dict)
                     and info.get("loggedIn") is not False and method not in ("", "none"))
    plan = signed_in and method in ("claude.ai", "oauth_token")
    where = f"{path} ({version})" + ("" if on_path else "; not on PATH, the app finds it anyway")
    data = {"found": True, "path": path, "version": version, "signed_in": signed_in, "plan": plan, "method": method}
    if not signed_in:
        return Check("Claude Code", False, f"{where}; not signed in. To do: in {'PowerShell' if osutil.is_windows() else 'Terminal'} "
                                           f"run: {login} and sign in with your Claude Pro or Max account", data=data)
    if not plan:
        return Check("Claude Code", False, f"{where}; signed in with '{method}', not with your Claude plan (that would "
                                           f"be billed per token). To do: run {login} and choose your Claude account",
                     data=data)
    detail = f"{where}; signed in with your Claude plan"
    keys = [key for key in PAID_KEYS if os.environ.get(key)]
    if keys:
        detail += f" ({', '.join(keys)} is set in this computer's settings; the app removes it from its requests)"
    if ping:
        ok, answer = claude_ping(path)
        data["ping"] = ok
        if not ok:
            return Check("Claude Code", False, f"{detail}; the one test request failed: {answer}", data=data)
        detail += f"; one test request answered ({answer})"
    else:
        detail += "; no test request sent"
    return Check("Claude Code", True, detail, data=data)


def claude_ping(path: str) -> tuple[bool, str]:
    """One tiny real request on the person's plan (Claude Haiku 4.5, a few tokens), only after they said yes."""
    started = time.monotonic()
    done = _run([path, "-p", "Antworte nur mit: OK", "--model", "claude-haiku-4-5", "--output-format", "json",
                 "--max-turns", "1"], timeout=120, env=_plan_env(), cwd=tempfile.gettempdir())
    if done is None:
        return False, "Claude did not answer within two minutes"
    try:
        reply = json.loads(done.stdout)
    except ValueError:
        return False, (done.stderr or done.stdout or "no answer")[-300:].strip()
    if done.returncode or reply.get("is_error"):
        return False, str(reply.get("result") or done.stderr or "error")[-300:]
    return True, f"{str(reply.get('result') or '').strip()[:20]!r} in {time.monotonic() - started:.0f} s"


# 4. Browser and extension -----------------------------------------------------------------------------------------

def _profile_roots() -> dict[str, list[Path]]:
    home = Path.home()
    if osutil.is_mac():
        base = home / "Library/Application Support"
        return {"Edge": [base / "Microsoft Edge"], "Chrome": [base / "Google/Chrome"]}
    if osutil.is_windows():
        local = Path(os.environ.get("LOCALAPPDATA", home))
        return {"Edge": [local / "Microsoft/Edge/User Data"], "Chrome": [local / "Google/Chrome/User Data"]}
    return {"Edge": [home / ".config/microsoft-edge"], "Chrome": [home / ".config/google-chrome"]}


def extension_loaded(folder: Path) -> list[str]:
    """Browsers whose profile lists this extension folder as unpacked (read only; nothing is changed)."""
    import unicodedata
    wanted = unicodedata.normalize("NFC", str(folder.resolve())).casefold()
    found = []
    for browser, roots in _profile_roots().items():
        for root in roots:
            for profile in [root / "Default", *sorted(root.glob("Profile *"))]:
                for name in ("Secure Preferences", "Preferences"):
                    try:
                        settings = json.loads((profile / name).read_text(encoding="utf-8"))["extensions"]["settings"]
                    except (OSError, ValueError, KeyError, TypeError):
                        continue
                    for item in settings.values() if isinstance(settings, dict) else ():
                        path = str((item or {}).get("path") or "") if isinstance(item, dict) else ""
                        if path and unicodedata.normalize("NFC", path).rstrip("/\\").casefold() == wanted.rstrip("/\\"):
                            found.append(browser if profile.name == "Default" else f"{browser} ({profile.name})")
    return sorted(set(found))


CLAUDE_IN_CHROME = "fcoeoabgfenejglbffodgkkbkcdhcgfn"   # the Claude extension in the Chrome Web Store


def _form_filler() -> str:
    """form_filler of this folder's config.yaml (read only): "claude" (Claude in Chrome) or "extension"."""
    try:
        import yaml
        return str((yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}).get("form_filler") or "extension")
    except (OSError, ValueError, ImportError, AttributeError):
        return "extension"


def claude_in_chrome() -> list[str]:
    """Chrome profiles where the Claude extension is installed (read only)."""
    found = []
    for root in _profile_roots()["Chrome"]:
        for profile in [root / "Default", *sorted(root.glob("Profile *"))]:
            for name in ("Secure Preferences", "Preferences"):
                try:
                    settings = json.loads((profile / name).read_text(encoding="utf-8"))["extensions"]["settings"]
                except (OSError, ValueError, KeyError, TypeError):
                    continue
                if isinstance(settings, dict) and CLAUDE_IN_CHROME in settings:
                    found.append("Chrome" if profile.name == "Default" else f"Chrome ({profile.name})")
    return sorted(set(found))


def chrome_check(folder: Path | None = None) -> Check:
    """Track B (form_filler: claude): Chrome with two extensions, Claude in Chrome (the text and the steps) and the
    app's own extension in uploads mode (the files)."""
    if not osutil.browser_path("chrome"):
        return Check("browser", False, "Google Chrome was not found. To do: install it (https://www.google.com/chrome/)")
    found = claude_in_chrome()
    folder = folder or ROOT / "extension"
    ours = [name for name in extension_loaded(folder) if name.startswith("Chrome")]
    load = (f"open chrome://extensions, switch on Developer mode (top right), click Load unpacked and choose the folder "
            f"{folder}, then pin the jobfilter icon")
    if found and ours:
        return Check("browser", True, f"Google Chrome found; the Claude extension is installed in {', '.join(found)}; "
                     f"the jobfilter extension (uploads) is loaded in {', '.join(ours)}", data={"loaded": found + ours})
    if found:
        return Check("browser", True, f"Google Chrome found; the Claude extension is installed; the jobfilter extension "
                     f"is not loaded yet. To do: {load}", data={"loaded": found, "how": load})
    how = ("open https://chromewebstore.google.com/detail/claude/" + CLAUDE_IN_CHROME + " in Chrome, click Add to "
           "Chrome, pin it and sign in with your Claude account; then in a terminal run: claude --chrome, type /chrome "
           "and choose Enabled by default")
    return Check("browser", True, f"Google Chrome found; the Claude extension is not installed yet. To do: {how}",
                 data={"loaded": [], "how": how})


def browser_check(extension_dir: Path | None = None, filler: str = "") -> Check:
    if (filler or ("" if extension_dir else _form_filler())) == "claude":
        return chrome_check(extension_dir)
    folder = extension_dir or ROOT / "extension"
    edge, chrome = osutil.browser_path("edge"), osutil.browser_path("chrome")
    names = [name for name, path in (("Microsoft Edge", edge), ("Google Chrome", chrome)) if path]
    if not names:
        link = "https://www.microsoft.com/edge" if osutil.is_windows() else "https://www.google.com/chrome/ or https://www.microsoft.com/edge"
        return Check("browser", False, f"neither Edge nor Chrome was found. To do: install one ({link})")
    if not (folder / "manifest.json").is_file():
        return Check("browser", False, f"{', '.join(names)} found, but the extension folder {folder} is missing. To do: "
                                       "copy the whole package folder again")
    loaded = extension_loaded(folder)
    first = "edge" if edge else "chrome"
    how = (f"open {first}://extensions, switch on Developer mode ("
           + ("left side, near the bottom" if first == "edge" else "top right")
           + f"), click Load unpacked and choose the folder {folder}, then pin the jobfilter icon")
    detail = f"{', '.join(names)} found; extension folder {folder}"
    if loaded:
        return Check("browser", True, f"{detail}; loaded in {', '.join(loaded)}", data={"loaded": loaded})
    return Check("browser", True, f"{detail}; not loaded yet. To do: {how}", data={"loaded": [], "how": how})


# 5. PDF export and 6. fonts ---------------------------------------------------------------------------------------

def pdf_check(test_export: bool = True, fresh: bool = True) -> Check:
    from .officepdf import auto_engine, soffice, trial_export
    word, office = osutil.word_path(), soffice()
    engine = auto_engine()
    if engine == "none":
        fix = ("install Microsoft Word, or LibreOffice (free): https://www.libreoffice.org/download/" if not osutil.is_mac()
               else "install Microsoft Word for Mac, or LibreOffice (free): https://www.libreoffice.org/download/")
        return Check("PDF engine", False, f"neither Word nor LibreOffice was found. To do: {fix}", data={"engine": "none"})
    label = {"word": f"Microsoft Word: {word}", "word-mac": f"Microsoft Word for Mac {osutil.word_version(word)}: {word}".replace("Mac : ", "Mac: "),
             "libreoffice": f"LibreOffice: {office}"}[engine]
    fallback = f"; fallback LibreOffice: {office}" if office and engine != "libreoffice" else ""
    data = {"engine": "word" if engine.startswith("word") else engine, "word": word or "", "libreoffice": office or ""}
    if not test_export or _quick():
        return Check("PDF engine", True, f"{label}{fallback}; no test export in this run", data=data)
    cache = osutil.app_data_dir() / "pdf_check.json"
    key = f"{engine}|{word or ''}|{office or ''}"
    if not fresh:
        # The app's "Check setup" reuses a passed test export of the last 12 hours: Word for Mac takes a while to start.
        try:
            stored = json.loads(cache.read_text(encoding="utf-8"))
            if stored.get("key") == key and stored.get("ok") and time.time() - float(stored.get("at", 0)) < 12 * 3600:
                data["test_export"] = True
                return Check("PDF engine", True, f"{label}{fallback}; test export passed {stored.get('when', '')}", data=data)
        except (OSError, ValueError, TypeError):
            pass
    ok, used, detail = trial_export()
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"key": key, "ok": ok, "at": time.time(),
                                     "when": datetime.now().strftime("%Y-%m-%d %H:%M")}), encoding="utf-8")
    except OSError:
        pass
    data["test_export"] = ok
    if not ok:
        return Check("PDF engine", False, f"{label}{fallback}; the test export failed: {detail}", data=data)
    used_label = "Word" if used == "word" else "LibreOffice"
    return Check("PDF engine", True, f"{label}{fallback}; test export with {used_label}: {detail}", data=data)


def _font_files() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {"calibri": [], "carlito": []}
    for folder in osutil.font_dirs():
        if not folder.is_dir():
            continue
        try:
            names = [path for path in folder.rglob("*") if path.suffix.lower() in (".ttf", ".otf", ".ttc")]
        except OSError:
            continue
        for path in names:
            stem = path.name.casefold()
            for family in found:
                if stem.startswith(family):
                    found[family].append(str(path))
    return found


def fonts_check(engine: str | None = None) -> Check:
    from .officepdf import auto_engine
    engine = engine or auto_engine()
    fonts = _font_files()
    in_word = [path for path in fonts["calibri"] if "/Microsoft Word.app/" in path]
    system_calibri = [path for path in fonts["calibri"] if path not in in_word]
    carlito = fonts["carlito"]
    data = {"calibri": bool(fonts["calibri"]), "carlito": bool(carlito), "in_word_only": bool(in_word and not system_calibri)}
    if engine in ("word", "word-mac") and fonts["calibri"]:
        where = "inside Word" if in_word and not system_calibri else "installed"
        return Check("fonts", True, f"Calibri {where}: Word's PDFs keep the CV layout"
                     + ("" if carlito or system_calibri else "; for the LibreOffice fallback also install Carlito "
                        "(see the line's fix when LibreOffice is used)"), data=data)
    if engine in ("word", "word-mac"):
        return Check("fonts", True, "Word brings Calibri with it", data=data)
    if system_calibri or carlito:
        return Check("fonts", True, ("Calibri" if system_calibri else "Carlito (same widths as Calibri)")
                     + " installed: LibreOffice's PDFs keep the CV layout", data=data)
    if osutil.is_mac():
        fix = ("download Carlito from https://fonts.google.com/specimen/Carlito, open the downloaded folder and double-click "
               "each Carlito file, then Install (or with Homebrew: brew install --cask font-carlito)")
    elif osutil.is_windows():
        fix = "Calibri comes with Windows and Office; download Carlito from https://fonts.google.com/specimen/Carlito"
    else:
        fix = "sudo apt install fonts-crosextra-carlito"
    return Check("fonts", False, f"neither Calibri nor Carlito is installed, so LibreOffice would change the CV layout "
                                 f"and page count. To do: {fix}", data=data)


# 7. Network -------------------------------------------------------------------------------------------------------

def _https_get(url: str, headers: dict[str, str], timeout: float = 15) -> tuple[int, str]:
    try:
        import requests  # in the app's environment: brings its own certificates (certifi)
        response = requests.get(url, headers=headers, timeout=timeout)
        return response.status_code, ""
    except ImportError:
        pass
    except Exception as error:  # noqa: BLE001 - any network error is reported as text
        return 0, f"{type(error).__name__}: {str(error)[-160:]}"
    import ssl
    import urllib.request
    try:
        try:
            import certifi
            context = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            context = ssl.create_default_context()
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:  # noqa: S310 - fixed URL
            return int(response.status), ""
    except urllib.error.HTTPError as error:
        return int(error.code), ""
    except Exception as error:  # noqa: BLE001
        return 0, str(getattr(error, "reason", error))[:300]


def network_check() -> Check:
    if _quick():
        return Check("job search", True, "not checked in this run", data={"checked": False})
    status, error = _https_get(AA_URL, {"X-API-Key": AA_KEY, "Accept": "application/json", "User-Agent": "jobfilter-check"})
    if status == 200:
        return Check("job search", True, "the Arbeitsagentur job search answers", data={"checked": True})
    if "CERTIFICATE_VERIFY_FAILED" in error and osutil.is_mac():
        return Check("job search", False, "this Python has no certificates yet. To do: open the folder Applications > "
                                          "Python 3.12 (or your version) and double-click \"Install Certificates.command\", "
                                          "then run this check again", data={"checked": True})
    if status:
        return Check("job search", False, f"the Arbeitsagentur job search answered with status {status}; it may be "
                                          "down for a moment. To do: try again later", data={"checked": True})
    return Check("job search", False, f"the Arbeitsagentur job search cannot be reached ({error}). To do: check the "
                                      "internet connection (a company or university network may block it)",
                 data={"checked": True})


def port_check(port: int = PORT) -> Check:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
            return Check("app port", True, f"port {port} is free", data={"free": True})
        except OSError:
            pass
    status, _ = _local_hello(port)
    if status:
        return Check("app port", True, f"port {port} is used by jobfilter itself: the app is running", data={"free": False, "app": True})
    return Check("app port", False, f"another program uses port {port}. To do: quit that program or restart the computer, "
                                    "then start jobfilter", data={"free": False, "app": False})


def _local_hello(port: int) -> tuple[bool, str]:
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/hello", timeout=2) as response:  # noqa: S310 - local
            return json.loads(response.read()).get("app") == "jobfilter", ""
    except Exception as error:  # noqa: BLE001
        return False, str(error)


# 8. Keys ----------------------------------------------------------------------------------------------------------

KEYS = (
    ("Claude plan sign-in", None, "required: Claude Code signed in with your Claude Pro or Max account (no key; checked above)"),
    ("Arbeitsagentur job search", None, "built in: the public key of the Jobsuche website, nothing to set"),
    ("Company job boards (Greenhouse, Lever, Ashby, SmartRecruiters)", None, "no key: only the public board name in companies.yaml"),
    ("GitHub projects", None, "no key: public profile only"),
    ("OPENAI_API_KEY", "OPENAI_API_KEY", "optional, only with letter_writer: openai (not the standard path)"),
    ("ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "not used: the app removes it from its requests so your plan is used"),
    ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_AUTH_TOKEN", "not used: removed from the app's requests"),
    ("CLAUDE_CODE_USE_BEDROCK or _VERTEX", "CLAUDE_CODE_USE_BEDROCK", "not used: removed from the app's requests"),
)


def keys_check() -> Check:
    rows = []
    for name, variable, role in KEYS:
        state = ("set" if os.environ.get(variable) else "not set") if variable else ""
        rows.append({"name": name, "role": role, "state": state})
    set_names = [row["name"] for row in rows if row["state"] == "set"]
    detail = "no key is needed for the standard path; " + (
        f"set on this computer: {', '.join(set_names)} (values never shown)" if set_names else "none is set")
    return Check("keys", True, detail, optional=True, data={"keys": rows})


# All ---------------------------------------------------------------------------------------------------------------

def checks(*, test_export: bool = True, ping: bool = False, extension_dir: Path | None = None,
           include_packages: bool = True) -> list[Check]:
    found = [system_check(), python_check()]
    if include_packages:
        found.append(requirements_check())
    pdf = pdf_check(test_export)
    found += [claude_check(ping), browser_check(extension_dir), pdf]
    found += [fonts_check("word" if pdf.data.get("engine") == "word" else None), network_check(), port_check(), keys_check()]
    return found


def doctor_lines(config, fresh: bool = False) -> list[tuple[str, bool, str]]:
    """The computer lines of ``doctor``: run inside the app's environment, so Python and its packages are given.
    ``fresh`` False (the app's Check setup) reuses a passed PDF test export of the last 12 hours."""
    extension = getattr(config, "autofill_extension_dir", None)
    pdf = pdf_check(fresh=fresh)
    lines = [system_check(), browser_check(Path(extension) if extension else None,
                                           str(getattr(config, "form_filler", "extension") or "extension")), pdf,
             fonts_check("word" if pdf.data.get("engine") == "word" else None), network_check(), port_check(), keys_check()]
    return [(check.name, check.ok, check.detail) for check in lines]


def _ask(question: str) -> bool:
    try:
        return input(f"{question} [y/n] ").strip().casefold() in ("y", "yes", "j", "ja")
    except EOFError:
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check this computer for jobfilter.")
    parser.add_argument("--json", type=Path, dest="json_path")
    parser.add_argument("--yes-install", action="store_true", help="install the app's packages without asking")
    parser.add_argument("--ping", action="store_true", help="send one tiny test request to Claude without asking")
    parser.add_argument("--no-ask", action="store_true", help="ask nothing (no install, no test request)")
    parser.add_argument("--no-export", action="store_true", help="skip the real PDF test export")
    parser.add_argument("--continued", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    interactive = not args.no_ask and sys.stdin.isatty()
    if not args.continued:
        print("Checking this computer for jobfilter. Nothing is changed without your yes.\n")
        packages = requirements_check()
        if not packages.ok:
            print(packages.line())
            if args.yes_install or (interactive and _ask("Install the app's packages now (into the app's own folder, "
                                                           "not system-wide)?")):
                install_requirements()
            print()
        # Go on inside the app's own environment when it works: its Python has the certificates (certifi) and the
        # packages the app really uses, so the network line tells what the app will see.
        python = venv_python()
        inside = Path(sys.prefix).resolve() == venv_dir().resolve() if venv_dir().exists() else False
        if not inside and python.exists() and requirements_check().ok:
            rest = [*(argv if argv is not None else sys.argv[1:]), "--continued"]
            return subprocess.call([str(python), "-m", "jobfilter.machine", *rest], cwd=ROOT)
    ping = args.ping
    if not ping and interactive and any(path for path in osutil.claude_candidates()):
        ping = _ask("Send one tiny test request to Claude to prove the sign-in works (uses a few tokens of your plan)?")
        print()
    results = checks(test_export=not args.no_export, ping=ping)
    for check in results:
        print(check.line())
    missing = [check for check in results if not check.ok and not check.optional]
    todo = [check for check in results if check.ok and "To do:" in check.detail]
    print()
    if not missing and not todo:
        print("Everything this computer needs is ready.")
    elif not missing:
        print(f"Ready, with {len(todo)} step(s) to do: {todo[0].name}: {todo[0].detail.split('To do: ', 1)[1]}")
    else:
        first = missing[0]
        print(f"{len(missing)} thing(s) missing. Do this first: {first.name}: "
              + (first.detail.split("To do: ", 1)[1] if "To do: " in first.detail else first.detail))
    if args.json_path:
        report = {"checked_at": datetime.now(timezone.utc).isoformat(), "ready": not missing,
                  "checks": [asdict(check) for check in results]}
        args.json_path.parent.mkdir(parents=True, exist_ok=True)
        args.json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
