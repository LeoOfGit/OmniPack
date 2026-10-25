import os
import shutil
import platform
import subprocess
import sys
import re
import tempfile
import json
from pathlib import Path

_ANSI_ESCAPE_PATTERN = re.compile(
    r'\x1B'
    r'(?:'
    r'[@-Z\\-_]'              # C0 control (e.g. \x1bM)
    r'|\[[0-?]*[ -/]*[@-~]'  # CSI sequences (e.g. \x1b[31m)
    r'|\][^\x07\x1b]*(?:\x07|\x1b\\)'  # OSC sequences (e.g. \x1b]0;title\x07)
    r')'
)
_PARTIAL_ANSI_TAIL_RE = re.compile(
    r'\x1b'
    r'(?:'
    r'\[[0-?]*[ -/]*'         # Incomplete CSI
    r'|\][^\x07\x1b]*'        # Incomplete OSC (no terminator yet)
    r')?$'
)

def strip_ansi_codes(text: str) -> str:
    """Remove all ANSI escape sequences from a string."""
    if not text:
        return text
    return _ANSI_ESCAPE_PATTERN.sub('', text)

class StreamingAnsiStripper:
    def __init__(self):
        self._pending = ""

    def feed(self, text: str) -> str:
        data = self._pending + text
        self._pending = ""

        match = _PARTIAL_ANSI_TAIL_RE.search(data)
        if match:
            self._pending = data[match.start():]
            data = data[:match.start()]

        return _ANSI_ESCAPE_PATTERN.sub("", data)

    def reset(self):
        self._pending = ""


def _get_real_exe_path():
    """Return the real path of the running executable.

    For Nuitka onefile builds, sys.executable points to the temp extraction
    directory, NOT the original .exe on disk.  The Nuitka-recommended way to
    find the original executable is sys.argv[0].

    We also try GetModuleFileNameW as a secondary check on Windows, but note
    that in Nuitka onefile mode it may also return a temp path, so we prefer
    sys.argv[0] when it resolves to an existing file.
    """
    # 1. Nuitka onefile: sys.argv[0] reliably points to the original .exe
    if sys.argv and sys.argv[0]:
        candidate = os.path.abspath(sys.argv[0])
        if os.path.isfile(candidate):
            return candidate

    # 2. Windows: GetModuleFileNameW (with a properly-sized buffer)
    if sys.platform == "win32":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(32768)
            n = ctypes.windll.kernel32.GetModuleFileNameW(None, buf, 32768)
            if n > 0:
                return os.path.abspath(buf.value)
        except Exception:
            pass

    return os.path.abspath(sys.executable)


def _is_frozen():
    """Returns True when running as a compiled executable (PyInstaller or Nuitka)."""
    if getattr(sys, "frozen", False):  # PyInstaller
        return True
    # Nuitka: the __compiled__ variable is injected into every compiled module.
    if "__compiled__" in globals():
        return True
    # Nuitka onefile fallback: __file__ is extracted to a temp directory
    file_dir = os.path.abspath(os.path.dirname(__file__))
    temp_dir = os.path.abspath(tempfile.gettempdir())
    return file_dir.lower().startswith(temp_dir.lower())


def is_self_hosting_env(env_path: str) -> bool:
    """Check if the given environment path is the one currently hosting this running OmniPack instance.

    When running from source, the Python interpreter and active packages (like PySide6)
    are locked by the OS on Windows. Modifying or upgrading this environment while
    OmniPack is running will lead to file access conflicts (WinError 32 / WinError 5).
    """
    if not env_path:
        return False

    # In compiled/frozen builds (e.g. standalone exe), OmniPack runs from an
    # independent runtime/temp bundle and does not lock user project environments.
    if _is_frozen():
        return False

    try:
        norm_target = os.path.normcase(os.path.realpath(os.path.abspath(env_path)))

        # 1. Match against active sys.prefix
        if sys.prefix:
            norm_prefix = os.path.normcase(os.path.realpath(os.path.abspath(sys.prefix)))
            if norm_target == norm_prefix:
                return True
            scripts_dir = os.path.normcase(os.path.join(norm_prefix, "scripts"))
            bin_dir = os.path.normcase(os.path.join(norm_prefix, "bin"))
            if norm_target in {scripts_dir, bin_dir}:
                return True

        # 2. Match against active sys.executable
        if sys.executable:
            norm_exe = os.path.normcase(os.path.realpath(os.path.abspath(sys.executable)))
            if norm_target == norm_exe:
                return True
            exe_dir = os.path.dirname(norm_exe)
            if norm_target == exe_dir:
                return True
            # If executable is inside Scripts or bin (typical venv layout)
            if os.path.basename(exe_dir).lower() in {"scripts", "bin"}:
                exe_parent = os.path.dirname(exe_dir)
                if norm_target == exe_parent:
                    return True
    except Exception:
        pass

    return False


def get_app_root():
    """
    Returns the root directory of the application source/resources.
    In both development and frozen (Nuitka/PyInstaller) environments, 
    this reliably points to the directory containing 'resources', 'ui', etc.
    by calculating it relative to this source file.
    """
    return Path(__file__).parent.parent.absolute()

def is_admin():
    """Check if the current process has administrator privileges."""
    try:
        if os.name == "nt":
            import ctypes
            return ctypes.windll.shell32.IsUserAnAdmin() != 0
        else:
            return os.getuid() == 0
    except Exception:
        return False

def get_persistent_root():
    """
    Returns the directory where persistent data (config) should be stored.
    Windows:
      - Portable frozen builds default to the executable directory.
      - Installed builds under Program Files use `AppData\\Roaming`.
      - Can be overridden by OMNIPACK_PORTABLE_CONFIG=1/0.
    Linux/macOS:
      - Use standard application data folders.
      - Linux respects XDG_CONFIG_HOME when provided.
    """
    app_name = "OmniPack"
    if sys.platform == "win32":
        if not _is_frozen():
            # Development mode: always use the root project folder directly.
            return get_app_root()

        exe_dir = os.path.dirname(_get_real_exe_path())

        override = os.environ.get("OMNIPACK_PORTABLE_CONFIG", "").strip().lower()
        if override in {"1", "true", "yes", "on"}:
            return Path(exe_dir)
        if override in {"0", "false", "no", "off"}:
            root = os.environ.get("APPDATA", os.path.expanduser("~\\AppData\\Roaming"))
            return Path(root) / app_name

        exe_key = os.path.normcase(os.path.normpath(exe_dir))
        program_roots = [
            os.environ.get("ProgramFiles", "C:\\Program Files"),
            os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)"),
        ]
        under_program_files = False
        for root in program_roots:
            if not root:
                continue
            root_key = os.path.normcase(os.path.normpath(str(root))).rstrip("\\/")
            if exe_key == root_key or exe_key.startswith(root_key + os.sep):
                under_program_files = True
                break
        if not under_program_files:
            return Path(exe_dir)

        root = os.environ.get("APPDATA", os.path.expanduser("~\\AppData\\Roaming"))
        return Path(root) / app_name
    elif sys.platform == "darwin":
        return Path(os.path.expanduser("~/Library/Application Support")) / app_name
    else:
        xdg_root = os.environ.get("XDG_CONFIG_HOME", "").strip()
        if xdg_root:
            return Path(xdg_root) / app_name
        return Path(os.path.expanduser("~/.config")) / app_name

_system_paths = None
_user_paths = None
_has_registry_paths = False

def get_windows_registry_paths():
    global _system_paths, _user_paths, _has_registry_paths
    if _system_paths is not None:
        return _system_paths, _user_paths, _has_registry_paths
        
    _system_paths = set()
    _user_paths = set()
    _has_registry_paths = False
    
    if sys.platform == "win32":
        try:
            import winreg
            # Read System PATH
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"System\CurrentControlSet\Control\Session Manager\Environment", 0, winreg.KEY_READ) as key:
                    val, _ = winreg.QueryValueEx(key, "Path")
                    expanded_val = os.path.expandvars(val)
                    for p in expanded_val.split(os.pathsep):
                        if p.strip():
                            _system_paths.add(os.path.normcase(os.path.normpath(p.strip())))
            except Exception:
                pass

            # Read User PATH
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_READ) as key:
                    val, _ = winreg.QueryValueEx(key, "Path")
                    expanded_val = os.path.expandvars(val)
                    for p in expanded_val.split(os.pathsep):
                        if p.strip():
                            _user_paths.add(os.path.normcase(os.path.normpath(p.strip())))
            except Exception:
                pass
            _has_registry_paths = True
        except Exception:
            pass
            
    return _system_paths, _user_paths, _has_registry_paths

def determine_path_tooltip(env_path_str: str) -> str:
    """Helper to dynamically determine if a path belongs to system or user variables."""
    if not env_path_str:
        return ""
        
    if os.path.isdir(env_path_str):
        parent_dir = os.path.normcase(os.path.normpath(env_path_str))
    else:
        parent_dir = os.path.normcase(os.path.dirname(os.path.normpath(env_path_str)))
        
    parent_dir_scripts = os.path.normcase(os.path.join(parent_dir, "scripts"))
    tooltip = ""
    
    if sys.platform == "win32":
        sys_paths, user_paths, has_reg = get_windows_registry_paths()
        if has_reg:
            if parent_dir in sys_paths or parent_dir_scripts in sys_paths:
                tooltip = "In the System Variables"
            elif parent_dir in user_paths or parent_dir_scripts in user_paths:
                tooltip = "In the User Variables"
                
        if not tooltip:
            path_env = os.environ.get("PATH", "")
            in_path = False
            for p in path_env.split(os.pathsep):
                if p:
                    norm_p = os.path.normcase(os.path.normpath(p))
                    if norm_p == parent_dir or norm_p == parent_dir_scripts:
                        in_path = True
                        break
            if in_path:
                user_profile = os.environ.get("USERPROFILE")
                user_profile_dir = os.path.normcase(os.path.normpath(user_profile)) if user_profile else "c:\\users"
                if parent_dir.startswith(user_profile_dir) or "c:\\users\\" in parent_dir:
                    tooltip = "In the User Variables"
                else:
                    tooltip = "In the System Variables"
    else:
        path_env = os.environ.get("PATH", "")
        in_path = False
        for p in path_env.split(os.pathsep):
            if p:
                norm_p = os.path.normcase(os.path.normpath(p))
                if norm_p == parent_dir or norm_p == parent_dir_scripts:
                    in_path = True
                    break
        if in_path:
            tooltip = "In the System Variables"
            
    return tooltip

def find_system_pythons():
    """
    Robustly find installed Python interpreters.
    Matches paths on Windows, Linux, and MacOS.
    """
    pythons = []
    seen_paths = set()

    system_paths, user_paths, has_registry_paths = get_windows_registry_paths()

    def _python_name_ok(name: str) -> bool:
        # Keep interpreters only, skip helper binaries such as python3-config.
        return re.match(r"^python(\d+(\.\d+)*)?(\.exe)?$", name, re.IGNORECASE) is not None

    def add_python(path, tags=None):
        path = os.path.normpath(path)
        key = os.path.normcase(path)
        
        # Filter out WindowsApps stub executables (always 0 bytes or trigger Store) and 0-byte stubs
        if "windowsapps" in key:
            return
            
        if key not in seen_paths and os.path.exists(path):
            try:
                if os.path.getsize(path) == 0:
                    return
            except Exception:
                return
            from core.env_detector import generate_smart_env_name
            name = generate_smart_env_name(path, "system")
            actual_tags = list(tags) if tags else []
            
            # Dynamically check if this python's folder is in PATH
            parent_dir = os.path.normcase(os.path.dirname(path))
            if sys.platform == "win32" and has_registry_paths:
                if parent_dir in system_paths:
                    if "path_system" not in actual_tags:
                        actual_tags.append("path_system")
                elif parent_dir in user_paths:
                    if "path_user" not in actual_tags:
                        actual_tags.append("path_user")
            else:
                path_env = os.environ.get("PATH", "")
                for p in path_env.split(os.pathsep):
                    if p and os.path.normcase(os.path.normpath(p)) == parent_dir:
                        if "path_system" not in actual_tags:
                            actual_tags.append("path_system")
                        break

            pythons.append({"path": path, "name": name, "tags": actual_tags})
            seen_paths.add(key)

    # 1. Check ALL entries in PATH
    path_env = os.environ.get("PATH", "")
    exe_name = "python.exe" if sys.platform == "win32" else "python3"
    fallback_exe_name = "python" if sys.platform != "win32" else None
    
    for p in path_env.split(os.pathsep):
        if not p:
            continue
            
        p_path = Path(p)
        if not p_path.exists() or not p_path.is_dir():
            continue
            
        exe = p_path / exe_name
        if exe.exists() and (exe.is_file() or exe.is_symlink()):
            add_python(str(exe))
        elif fallback_exe_name:
            fallback_exe = p_path / fallback_exe_name
            if fallback_exe.exists() and (fallback_exe.is_file() or fallback_exe.is_symlink()):
                add_python(str(fallback_exe))

    if sys.platform == "win32":
        # 2. Check Program Files and C:\
        prog_roots = [
            os.environ.get("ProgramFiles", "C:\\Program Files"),
            os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)"),
            "C:\\"
        ]
        for root in prog_roots:
            p = Path(root)
            if p.exists():
                # Look for Python311, Python312, etc.
                for d in p.glob("Python*"):
                    exe = d / "python.exe"
                    if exe.exists():
                        add_python(str(exe))

        # 3. Check LocalAppData (User installs)
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            p = Path(local_app_data) / "Programs" / "Python"
            if p.exists():
                for d in p.glob("Python*"):
                    exe = d / "python.exe"
                    if exe.exists():
                        add_python(str(exe))
    else:
        # Check common Mac/Linux paths
        search_paths = [
            Path("/usr/local/bin"),
            Path("/opt/homebrew/bin"),
            Path("/usr/bin"),
        ]
        for root in search_paths:
            if root.exists():
                for d in root.glob("python*"):
                    if (d.is_file() or d.is_symlink()) and _python_name_ok(d.name):
                        add_python(str(d))

        # pyenv layout: ~/.pyenv/versions/<version>/bin/python
        pyenv_root = Path(os.path.expanduser("~/.pyenv/versions"))
        if pyenv_root.exists():
            for ver_dir in pyenv_root.iterdir():
                if not ver_dir.is_dir():
                    continue
                for candidate in (ver_dir / "bin" / "python", ver_dir / "bin" / "python3"):
                    if candidate.exists() and (candidate.is_file() or candidate.is_symlink()):
                        add_python(str(candidate))

        # Official Python.org macOS installer layout:
        # /Library/Frameworks/Python.framework/Versions/X.Y/bin/python3
        frameworks_root = Path("/Library/Frameworks/Python.framework/Versions")
        if frameworks_root.exists():
            for ver_dir in frameworks_root.iterdir():
                if not ver_dir.is_dir():
                    continue
                candidate = ver_dir / "bin" / "python3"
                if candidate.exists() and (candidate.is_file() or candidate.is_symlink()):
                    add_python(str(candidate))
            
    return pythons

def get_python_version(py_path):
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        res = subprocess.run([py_path, "--version"], capture_output=True, text=True, creationflags=flags)
        if res.returncode == 0:
            raw = (res.stdout or "").strip() or (res.stderr or "").strip()
            m = re.search(r"Python\s+([0-9]+(?:\.[0-9]+){1,3})", raw)
            if m:
                return m.group(1)
    except:
        pass
    return "Unknown"

def get_uv_path(config_mgr=None):
    """
    Returns the path to the 'uv' executable following a priority list:
    1. User specified in config (if config_mgr provided).
    2. Built-in (bundled with OmniPack in the bin directory).
    3. System PATH.
    """
    # 1. User specified
    if config_mgr and hasattr(config_mgr, "config") and hasattr(config_mgr.config, "pip_settings"):
        uv_custom = str(config_mgr.config.pip_settings.get("uv_path", "")).strip()
        if uv_custom and os.path.exists(uv_custom):
            return uv_custom

    # 2. Built-in
    exe_name = "uv.exe" if sys.platform == "win32" else "uv"
    built_in = get_app_root() / "bin" / exe_name
    if built_in.exists():
        return str(built_in)

    # 3. System
    sys_uv = shutil.which("uv")
    if sys_uv:
        return sys_uv

    # 4. Common fallback locations
    if sys.platform == "win32":
        user_home = os.environ.get("USERPROFILE", "")
        cargo_uv = os.path.join(user_home, ".cargo", "bin", "uv.exe")
        if os.path.exists(cargo_uv):
            return cargo_uv
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            prog_uv = os.path.join(local_app, "Programs", "uv", "uv.exe")
            if os.path.exists(prog_uv):
                return prog_uv

    return "uv"


def is_uv_installed(config_mgr=None) -> bool:
    """Check whether a working uv binary is available on the machine."""
    path = get_uv_path(config_mgr)
    if path and path != "uv" and os.path.exists(path):
        return True
    return bool(shutil.which("uv"))


def get_pnpm_path(config_mgr=None) -> str:
    """
    Returns the path to the 'pnpm' executable following a priority list:
    1. User specified in config (if config_mgr provided).
    2. Built-in (bundled with OmniPack in the bin directory or persistent root bin).
    3. System PATH.
    4. Common default Windows installation locations (e.g. %LOCALAPPDATA%\\pnpm\\pnpm.exe, %APPDATA%\\npm\\pnpm.cmd).
    """
    # 1. User specified
    if config_mgr and hasattr(config_mgr, "config") and hasattr(config_mgr.config, "npm_settings"):
        pnpm_custom = str(config_mgr.config.npm_settings.get("pnpm_path", "")).strip()
        if pnpm_custom and os.path.exists(pnpm_custom):
            return pnpm_custom

    # 2. Built-in / Persistent bin
    exe_name = "pnpm.exe" if sys.platform == "win32" else "pnpm"
    cmd_name = "pnpm.cmd" if sys.platform == "win32" else "pnpm"
    for cand in [get_app_root() / "bin" / exe_name, get_app_root() / "bin" / cmd_name, get_persistent_root() / "bin" / exe_name, get_persistent_root() / "bin" / cmd_name]:
        if cand.exists():
            return str(cand)

    # 3. System PATH
    for name in ["pnpm.exe", "pnpm.cmd", "pnpm"]:
        sys_pnpm = shutil.which(name)
        if sys_pnpm:
            return sys_pnpm

    # 4. Common Windows fallback locations
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            p = os.path.join(local_app, "pnpm", "pnpm.exe")
            if os.path.exists(p):
                return p
        app_data = os.environ.get("APPDATA", "")
        if app_data:
            p = os.path.join(app_data, "npm", "pnpm.cmd")
            if os.path.exists(p):
                return p

    return "pnpm"


def is_pnpm_installed(config_mgr=None) -> bool:
    """Check whether a working pnpm binary is available on the machine."""
    path = get_pnpm_path(config_mgr)
    if path and path != "pnpm" and os.path.exists(path):
        return True
    return bool(shutil.which("pnpm") or shutil.which("pnpm.cmd") or shutil.which("pnpm.exe"))


def get_user_site_packages(py_exe: str) -> str:
    """
    Get the user-site packages directory for the given Python interpreter.
    Returns the path if it exists and is a directory, or empty string on failure.
    """
    import subprocess
    import os
    if not py_exe:
        return ""
    
    # Resolve if py_exe is actually a directory (similar to resolve_python_executable)
    if os.path.isdir(py_exe):
        exe_name = "python.exe" if os.name == "nt" else "python"
        scripts_dir = "Scripts" if os.name == "nt" else "bin"
        candidate = os.path.join(py_exe, scripts_dir, exe_name)
        if not os.path.exists(candidate):
            candidate = os.path.join(py_exe, "bin", "python")
        if os.path.exists(candidate):
            py_exe = candidate
        else:
            return ""

    if not os.path.isfile(py_exe):
        return ""

    try:
        result = subprocess.run(
            [py_exe, "-c", "import site; print(site.getusersitepackages())"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        if result.returncode == 0:
            path = result.stdout.strip()
            if path and os.path.isdir(path):
                return os.path.normpath(path)
    except Exception:
        pass
    return ""


def extract_json_from_output(text: str):
    """
    Robustly extract and parse a JSON object or array from a command output string
    that might be surrounded by warnings, banners, or log messages (e.g. from pnpm/npm).
    Uses Python's json.JSONDecoder.raw_decode to find valid JSON starting at any bracket.
    """
    if not text:
        return None
    cleaned = text.strip()
    try:
        return json.loads(cleaned)
    except Exception:
        pass

    decoder = json.JSONDecoder()
    for i, ch in enumerate(cleaned):
        if ch in ('[', '{'):
            try:
                obj, _ = decoder.raw_decode(cleaned, i)
                if isinstance(obj, (dict, list)):
                    return obj
            except Exception:
                continue
    return None




