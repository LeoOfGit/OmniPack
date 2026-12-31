import os
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Optional

from core.network_proxy import urlopen, merge_env_for_command
from core.utils import find_system_pythons, get_python_version
from version import __version__


PYTHON_EOL_API = "https://endoflife.date/api/python.json"
NODE_EOL_API = "https://endoflife.date/api/nodejs.json"

_CACHE_TTL_SECONDS = 60 * 60
_api_cache_lock = threading.Lock()
_api_cache: dict[str, tuple[float, list[dict]]] = {}
_latest_cache_lock = threading.Lock()
_latest_cycle_cache: dict[str, tuple[float, str]] = {}


def _parse_numeric_version(raw: str) -> str:
    m = re.search(r"([0-9]+(?:\.[0-9]+){1,3})", str(raw or ""))
    return m.group(1) if m else ""


def parse_python_version(raw: str) -> str:
    m = re.search(r"Python\s+([0-9]+(?:\.[0-9]+){1,3})", str(raw or ""))
    if m:
        return m.group(1)
    return _parse_numeric_version(raw)


def parse_node_version(raw: str) -> str:
    m = re.search(r"v([0-9]+(?:\.[0-9]+){1,3})", str(raw or "").strip())
    if m:
        return m.group(1)
    return _parse_numeric_version(raw)


def parse_cycle(runtime_kind: str, version: str) -> str:
    parts = [p for p in str(version or "").split(".") if p.isdigit()]
    if runtime_kind == "python":
        if len(parts) >= 2:
            return f"{parts[0]}.{parts[1]}"
        return ""
    if runtime_kind == "node":
        if parts:
            return parts[0]
        return ""
    return ""


def compare_versions(left: str, right: str) -> int:
    def _parts(v: str) -> list[int]:
        nums = [int(x) for x in re.findall(r"\d+", str(v or ""))]
        return nums[:4]

    a = _parts(left)
    b = _parts(right)
    max_len = max(len(a), len(b), 1)
    a.extend([0] * (max_len - len(a)))
    b.extend([0] * (max_len - len(b)))
    if a < b:
        return -1
    if a > b:
        return 1
    return 0


def is_newer_version(candidate: str, current: str) -> bool:
    if not candidate or not current:
        return False
    return compare_versions(candidate, current) > 0


def extract_local_version(version: str) -> str:
    """Extract the local version suffix (+xxx) from a PEP 440 version string.

    Returns the suffix including '+' (e.g. '+cu132', '+cpu'), or empty string if none.
    """
    m = re.search(r'(\+[^\s]+)', str(version or ""))
    return m.group(1) if m else ""


def has_build_variant_mismatch(installed_version: str, latest_version: str) -> bool:
    """Check if updating would change the build variant (e.g. CUDA -> CPU).

    True when the installed version has a local suffix (+cu132) but the latest
    version has a different suffix or none at all — meaning they are different
    build variants of the same package.
    """
    inst_local = extract_local_version(installed_version)
    latest_local = extract_local_version(latest_version)
    if not inst_local:
        return False  # No local version tag on installed, so no mismatch concern
    return inst_local != latest_local


def is_prerelease_version(version: str) -> bool:
    """Return True when version looks like a pre-release candidate."""
    base = str(version or "").split("+", 1)[0].strip().lower()
    if not base:
        return False
    return bool(
        re.search(r"(?:^|[.\-_]|\d)(a|b|rc|alpha|beta|pre|preview|dev)\d*(?:$|[.\-_])", base)
    )


def _widen_version_for_tilde(version: str) -> str:
    """~=1.4.0 → >=1.4.0, <1.5.0; ~=1.4 → >=1.4, <2.0"""
    parts = [int(x) for x in re.findall(r"\d+", str(version or ""))]
    if not parts:
        return ""
    # Drop last segment, increment the new last
    if len(parts) >= 2:
        parts[-2] += 1
        parts[-1] = 0
        upper = ".".join(str(x) for x in parts)
        return upper
    else:
        # ~=1 → <2
        parts[0] += 1
        return str(parts[0])


def check_version_satisfies_constraint(version: str, constraint: str) -> bool:
    """Parse PEP 440-style constraint string and check if version satisfies it.

    Handles >=, <=, >, <, ==, !=, ~= with comma-separated AND logic.
    Returns True if ALL specifiers are satisfied (or constraint is empty).
    """
    if not constraint or not version:
        return True

    raw = str(constraint).strip()
    # Strip outer parentheses
    if raw.startswith("(") and raw.endswith(")"):
        raw = raw[1:-1].strip()

    # Split by comma for AND logic
    specifiers = [s.strip() for s in raw.split(",") if s.strip()]
    if not specifiers:
        return True

    for spec in specifiers:
        # Match operator and version
        m = re.match(r'(~=|>=|<=|!=|==|>|<)\s*([\d\w.]+)', spec)
        if not m:
            continue

        op = m.group(1)
        ver = m.group(2)

        if op == "~=":
            upper = _widen_version_for_tilde(ver)
            if not upper:
                continue
            # >= ver AND < upper
            if compare_versions(version, ver) < 0:
                return False
            if compare_versions(version, upper) >= 0:
                return False
        elif op == ">=":
            if compare_versions(version, ver) < 0:
                return False
        elif op == "<=":
            if compare_versions(version, ver) > 0:
                return False
        elif op == ">":
            if compare_versions(version, ver) <= 0:
                return False
        elif op == "<":
            if compare_versions(version, ver) >= 0:
                return False
        elif op == "==":
            if compare_versions(version, ver) != 0:
                return False
        elif op == "!=":
            if compare_versions(version, ver) == 0:
                return False

    return True


def _runtime_api_url(runtime_kind: str) -> Optional[str]:
    if runtime_kind == "python":
        return PYTHON_EOL_API
    if runtime_kind == "node":
        return NODE_EOL_API
    return None


def _fetch_runtime_index(runtime_kind: str, proxy_settings=None, timeout: int = 8) -> tuple[list[dict], str]:
    url = _runtime_api_url(runtime_kind)
    if not url:
        return [], "Unsupported runtime."

    with _api_cache_lock:
        now = time.time()
        cached = _api_cache.get(runtime_kind)
        if cached and (now - cached[0]) <= _CACHE_TTL_SECONDS:
            return list(cached[1]), ""

        try:
            import json
            
            payload = None
            last_exc = None
            
            for attempt in range(3):
                time.sleep(0.3) # Avoid aggressive concurrent hits
                try:
                    with urlopen(
                        url,
                        timeout=timeout,
                        headers={"User-Agent": f"OmniPack/{__version__}"},
                        proxy_settings=proxy_settings or {},
                        force_proxy=True,
                    ) as response:
                        payload = response.read().decode("utf-8", errors="replace")
                        break
                except Exception as e:
                    last_exc = e
                    time.sleep(1.0) # Backoff before retry
                    
            if payload is None:
                raise last_exc or Exception("Failed to fetch after retries")
                
            data = json.loads(payload)
            if not isinstance(data, list):
                return [], "Invalid API response format."
            
            _api_cache[runtime_kind] = (time.time(), list(data))
            return data, ""
        except Exception as exc:
            return [], str(exc)


def _extract_versions_for_cycle(runtime_kind: str, cycle: str, text: str) -> list[str]:
    raw_versions = re.findall(r"\b\d+\.\d+(?:\.\d+){0,2}\b", str(text or ""))
    keep: list[str] = []
    if runtime_kind == "python":
        prefix = f"{cycle}."
        for v in raw_versions:
            if v.startswith(prefix):
                keep.append(v)
    elif runtime_kind == "node":
        prefix = f"{cycle}."
        for v in raw_versions:
            if v.startswith(prefix):
                keep.append(v)

    uniq = sorted(set(keep), key=lambda item: [int(x) for x in re.findall(r"\d+", item)])
    return uniq


def _pick_latest(candidates: list[str]) -> str:
    best = ""
    for item in candidates:
        if not best or compare_versions(item, best) > 0:
            best = item
    return best


def _get_cached_latest(runtime_kind: str, cycle: str) -> str:
    key = f"{runtime_kind}:{cycle}"
    with _latest_cache_lock:
        cached = _latest_cycle_cache.get(key)
        if not cached:
            return ""
        if (time.time() - cached[0]) > _CACHE_TTL_SECONDS:
            return ""
        return str(cached[1] or "")


def _set_cached_latest(runtime_kind: str, cycle: str, latest: str):
    if not latest:
        return
    key = f"{runtime_kind}:{cycle}"
    with _latest_cache_lock:
        _latest_cycle_cache[key] = (time.time(), latest)


def _get_latest_from_endoflife(runtime_kind: str, cycle: str, proxy_settings=None) -> tuple[str, str]:
    rows, err = _fetch_runtime_index(runtime_kind, proxy_settings=proxy_settings)
    if err:
        return "", err

    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("cycle", "")).strip() != str(cycle).strip():
            continue
        latest = _parse_numeric_version(str(row.get("latest", "")).strip())
        if latest:
            return latest, ""
        return "", "Missing latest version in API row."

    return "", f"No API row for cycle {cycle}."


def _winget_package_ids(runtime_kind: str, cycle: str) -> list[str]:
    if runtime_kind == "python":
        return [f"Python.Python.{cycle}"]
    if runtime_kind == "node":
        if not str(cycle).isdigit():
            return ["OpenJS.NodeJS", "OpenJS.NodeJS.LTS"]
        major = int(cycle)
        if major % 2 == 0:
            return ["OpenJS.NodeJS.LTS", "OpenJS.NodeJS"]
        return ["OpenJS.NodeJS", "OpenJS.NodeJS.LTS"]
    return []


def _get_latest_from_winget(runtime_kind: str, cycle: str, proxy_settings=None, timeout: int = 25) -> tuple[str, str]:
    if os.name != "nt":
        return "", "winget fallback is available on Windows only."
    winget = shutil.which("winget")
    if not winget:
        return "", "winget not found."

    errors: list[str] = []
    versions: list[str] = []
    for package_id in _winget_package_ids(runtime_kind, cycle):
        cmd = [
            winget,
            "show",
            "--id",
            package_id,
            "--exact",
            "--accept-source-agreements",
        ]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                env=merge_env_for_command(cmd, proxy_settings=proxy_settings),
            )
            text = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
            found = _extract_versions_for_cycle(runtime_kind, cycle, text)
            if found:
                versions.extend(found)
            elif res.returncode != 0:
                errors.append(f"{package_id}: exit {res.returncode}")
        except Exception as exc:
            errors.append(f"{package_id}: {exc}")

    best = _pick_latest(versions)
    if best:
        return best, ""

    if errors:
        return "", "; ".join(errors)
    return "", "winget did not return a matching version."


def _get_latest_local_python_info(cycle: str) -> tuple[str, str, str]:
    version_map: dict[str, str] = {}
    try:
        for item in find_system_pythons():
            py_path = str(item.get("path", "")).strip()
            if not py_path:
                continue
            ver = _parse_numeric_version(get_python_version(py_path))
            if ver.startswith(f"{cycle}."):
                version_map[ver] = py_path
    except Exception as exc:
        return "", "", str(exc)

    best = _pick_latest(list(version_map.keys()))
    if best:
        return best, version_map[best], ""
    return "", "", "No local Python in target cycle."


def _get_latest_from_local_python(cycle: str) -> tuple[str, str]:
    ver, _, err = _get_latest_local_python_info(cycle)
    return ver, err


def get_latest_patch_for_cycle(runtime_kind: str, cycle: str, proxy_settings=None) -> tuple[str, str]:
    if not cycle:
        return "", "Version cycle is empty."

    cached = _get_cached_latest(runtime_kind, cycle)
    if cached:
        return cached, ""

    latest, err_api = _get_latest_from_endoflife(runtime_kind, cycle, proxy_settings=proxy_settings)
    if latest:
        _set_cached_latest(runtime_kind, cycle, latest)
        return latest, ""

    latest, err_winget = _get_latest_from_winget(runtime_kind, cycle, proxy_settings=proxy_settings)
    if latest:
        _set_cached_latest(runtime_kind, cycle, latest)
        return latest, ""

    if runtime_kind == "python":
        latest, err_local = _get_latest_from_local_python(cycle)
        if latest:
            _set_cached_latest(runtime_kind, cycle, latest)
            return latest, ""
        return "", f"{err_api}; {err_winget}; {err_local}"

    return "", f"{err_api}; {err_winget}"


def check_runtime_patch_update(runtime_kind: str, current_version: str, proxy_settings=None) -> tuple[str, str, bool, str]:
    current = _parse_numeric_version(current_version)
    if not current:
        return "", "", False, "Current version unavailable."

    cycle = parse_cycle(runtime_kind, current)
    if not cycle:
        return "", "", False, "Unable to infer version cycle."

    latest, err = get_latest_patch_for_cycle(runtime_kind, cycle, proxy_settings=proxy_settings)
    if err:
        return cycle, "", False, err

    return cycle, latest, is_newer_version(latest, current), ""


def check_runtime_major_update(runtime_kind: str, current_version: str, proxy_settings=None) -> tuple[str, bool, str]:
    """Check if a newer major version cycle is available.

    Only meaningful for Node.js (Python major upgrades require venv rebuilds).
    Returns (latest_major_version, has_update, error).
    """
    if runtime_kind != "node":
        return "", False, ""

    current = _parse_numeric_version(current_version)
    if not current:
        return "", False, "Current version unavailable."

    current_cycle = parse_cycle(runtime_kind, current)
    if not current_cycle or not current_cycle.isdigit():
        return "", False, "Unable to infer version cycle."

    rows, err = _fetch_runtime_index(runtime_kind, proxy_settings=proxy_settings)
    if err:
        return "", False, err

    current_major = int(current_cycle)
    best_version = ""
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_cycle = str(row.get("cycle", "")).strip()
        if not row_cycle.isdigit():
            continue
        if int(row_cycle) <= current_major:
            continue
        row_latest = _parse_numeric_version(str(row.get("latest", "")).strip())
        if not row_latest:
            continue
        if compare_versions(row_latest, best_version) > 0:
            best_version = row_latest

    if best_version and is_newer_version(best_version, current):
        return best_version, True, ""

    return "", False, ""


def resolve_venv_root(env_path: str) -> str:
    norm = os.path.normpath(str(env_path or ""))
    if not norm:
        return norm
    if os.path.isdir(norm):
        return norm
    parent = os.path.dirname(norm)
    if os.path.basename(parent).lower() in {"scripts", "bin"}:
        return os.path.dirname(parent)
    return parent


def _external_venv_python(
    py_cmd: Optional[str], venv_root: str, cycle: str
) -> tuple[Optional[str], str]:
    """Avoid using the target venv's interpreter to upgrade that same venv."""
    target_root = os.path.realpath(venv_root)
    if py_cmd:
        try:
            command_inside_venv = (
                os.path.commonpath((os.path.realpath(py_cmd), target_root)) == target_root
            )
        except ValueError:
            command_inside_venv = False
        if not command_inside_venv:
            return py_cmd, ""

    base_python = str(getattr(sys, "_base_executable", "") or "")
    if not base_python or not os.path.isfile(base_python):
        return None, f"An external Python {cycle} interpreter is required to upgrade this environment."

    base_path = os.path.realpath(base_python)
    try:
        if os.path.commonpath((base_path, target_root)) == target_root:
            return None, f"An external Python {cycle} interpreter is required to upgrade this environment."
    except ValueError:
        pass

    base_cycle = parse_cycle("python", get_python_version(base_python))
    if base_cycle != cycle:
        return None, f"An external Python {cycle} interpreter is required to upgrade this environment."
    return base_python, ""


def build_python_runtime_update_command(env_type: str, env_path: str, cycle: str, target_version: str = "") -> tuple[Optional[list[list[str]]], str]:
    """Build command(s) to update the Python runtime.

    Returns a tuple of (commands, error_reason).
    Each command in the list is run sequentially.

    System Python:   single winget command
    Venv (Windows):  two commands — winget update system Python first,
                     then py -X.Y -m venv --upgrade
    Venv (other):    single external pythonX.Y -m venv --upgrade command
    """
    cycle = str(cycle or "").strip()
    if not cycle:
        return None, "Cannot update Python: missing major.minor cycle."

    if str(env_type or "").lower() == "system":
        if os.name != "nt":
            return None, "System Python auto-update is currently supported on Windows only."
        if not shutil.which("winget"):
            return None, "winget is required to update system Python."
        package_id = f"Python.Python.{cycle}"
        return [[
            "winget",
            "upgrade",
            "--id",
            package_id,
            "--exact",
            "--silent",
            "--accept-package-agreements",
            "--accept-source-agreements",
        ]], ""

    venv_root = resolve_venv_root(env_path)
    if not venv_root:
        return None, "Cannot locate virtual environment root."

    if os.name == "nt":
        py_launcher = shutil.which("py")
        local_ver, local_sys_py, _ = _get_latest_local_python_info(cycle)

        if not py_launcher and not local_sys_py:
            return None, f"Python launcher 'py' or system Python for cycle {cycle} is required to upgrade venv interpreter."

        commands: list[list[str]] = []

        # Step 1: Update the system Python for this cycle via winget.
        # This ensures py -X.Y or local system Python has the latest patch to upgrade the venv against.
        skip_winget = False
        if target_version:
            if local_ver and compare_versions(local_ver, target_version) >= 0:
                skip_winget = True

        if shutil.which("winget") and not skip_winget:
            package_id = f"Python.Python.{cycle}"
            commands.append([
                "winget",
                "upgrade",
                "--id",
                package_id,
                "--exact",
                "--silent",
                "--accept-package-agreements",
                "--accept-source-agreements",
            ])
        else:
            # winget not available or skipped — log a warning but still try venv upgrade.
            pass

        # Step 2: Upgrade the venv to relink against the (now current) system Python.
        if local_sys_py:
            commands.append([local_sys_py, "-m", "venv", "--upgrade", venv_root])
        elif py_launcher:
            commands.append([py_launcher, f"-{cycle}", "-m", "venv", "--upgrade", venv_root])
        return commands, ""

    py_cmd = shutil.which(f"python{cycle}")
    py_cmd, external_python_error = _external_venv_python(py_cmd, venv_root, cycle)
    if not py_cmd:
        return None, external_python_error
    return [[py_cmd, "-m", "venv", "--upgrade", venv_root]], ""


def build_node_runtime_update_command(cycle: str, is_major_upgrade: bool = False) -> tuple[Optional[list[list[str]]], str]:
    if os.name != "nt":
        return None, "Node runtime auto-update is currently supported on Windows only."
    if not shutil.which("winget"):
        return None, "winget is required to update Node.js runtime."

    major_text = str(cycle or "").strip()
    if not major_text.isdigit():
        return None, "Cannot update Node.js: missing major version."

    major = int(major_text)
    if is_major_upgrade:
        # Always use Current channel for major upgrades — new majors appear
        # in Current first and may not be promoted to LTS yet (e.g. v26).
        package_id = "OpenJS.NodeJS"
    else:
        expected_id = "OpenJS.NodeJS.LTS" if major % 2 == 0 else "OpenJS.NodeJS"
        alternative_id = "OpenJS.NodeJS" if major % 2 == 0 else "OpenJS.NodeJS.LTS"
        package_id = expected_id

        winget = shutil.which("winget")
        if winget:
            try:
                cmd = [winget, "list", "--id", expected_id, "--exact", "--accept-source-agreements"]
                res = subprocess.run(
                    cmd,
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                    timeout=10,
                )
                if res.returncode != 0:
                    cmd_alt = [winget, "list", "--id", alternative_id, "--exact", "--accept-source-agreements"]
                    res_alt = subprocess.run(
                        cmd_alt,
                        capture_output=True,
                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                        timeout=10,
                    )
                    if res_alt.returncode == 0:
                        package_id = alternative_id
            except Exception:
                pass

    action = "install" if is_major_upgrade else "upgrade"
    return [[
        "winget",
        action,
        "--id",
        package_id,
        "--exact",
        "--silent",
        "--accept-package-agreements",
        "--accept-source-agreements",
    ]], ""


def detect_nvm() -> tuple[bool, str]:
    """Check if nvm-windows is available.

    Returns (is_available, nvm_path).
    """
    nvm = shutil.which("nvm")
    if nvm:
        return True, nvm
    # nvm-windows default install path
    default_path = r"C:\Program Files\nvm\nvm.exe"
    if os.path.isfile(default_path):
        return True, default_path
    return False, ""


def build_node_runtime_update_command_nvm(
    cycle: str, target_version: str = ""
) -> tuple[Optional[list[list[str]]], str]:
    """Build an nvm-based Node.js update command.

    Uses nvm-windows to install the target version. If target_version is empty,
    installs the latest release in the given major cycle.
    """
    ok, nvm_path = detect_nvm()
    if not ok:
        return None, "nvm-windows not found."

    version_arg = str(target_version or "").strip() or str(cycle).strip()
    if not version_arg:
        return None, "Cannot update Node.js: missing target version."

    return [[nvm_path, "install", version_arg]], ""


# ── Installer fallback (when winget fails) ──────────────────────────────────────


def get_python_installer_url(version: str) -> str:
    """Build the download URL for the official Python Windows installer (64-bit)."""
    import sys
    ver = _parse_numeric_version(version)
    if sys.platform == "darwin":
        return f"https://www.python.org/ftp/python/{ver}/python-{ver}-macos11.pkg"
    return f"https://www.python.org/ftp/python/{ver}/python-{ver}-amd64.exe"


def get_node_installer_url(version: str) -> str:
    """Build the download URL for the official Node.js Windows MSI installer (x64)."""
    import sys
    ver = _parse_numeric_version(version)
    if sys.platform == "darwin":
        return f"https://nodejs.org/dist/v{ver}/node-v{ver}.pkg"
    return f"https://nodejs.org/dist/v{ver}/node-v{ver}-x64.msi"


def _resolve_installer_dest(runtime_kind: str, version: str) -> str:
    """Return the full path where the installer should be saved."""
    import tempfile
    import sys
    ver = _parse_numeric_version(version)
    if runtime_kind == "python":
        suffix = ".pkg" if sys.platform == "darwin" else ".exe"
        filename = f"python-{ver}-installer{suffix}"
    else:
        suffix = ".pkg" if sys.platform == "darwin" else ".msi"
        filename = f"node-v{ver}-installer{suffix}"
    return os.path.join(tempfile.gettempdir(), "OmniPack", filename)


def download_runtime_installer(
    runtime_kind: str,
    version: str,
    proxy_settings=None,
    timeout: int = 600,
    progress_callback=None,
) -> tuple[str, str]:
    """Download the official runtime installer to a temporary directory.

    Args:
        progress_callback: Optional callable(downloaded_bytes, total_bytes).
                           Called at most once per second and once per 5 MiB.

    Returns (installer_path, error).
    On success, error is an empty string.
    """
    import time as _time
    import sys
    import platform
    import stat
    import tempfile
    
    ver = _parse_numeric_version(version)

    if sys.platform == "linux":
        if runtime_kind == "python":
            script = f"""#!/bin/bash
echo "Installing Python {ver} using uv..."
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
uv python install {ver}
"""
            dest = os.path.join(tempfile.gettempdir(), f"install_python_{ver}.sh")
            with open(dest, "w") as f:
                f.write(script)
            os.chmod(dest, os.stat(dest).st_mode | stat.S_IEXEC)
            return dest, ""
        elif runtime_kind == "node":
            arch = "arm64" if platform.machine() == "aarch64" else "x64"
            url = f"https://nodejs.org/dist/v{ver}/node-v{ver}-linux-{arch}.tar.xz"
            script = f"""#!/bin/bash
echo "Downloading Node.js {ver}..."
cd /tmp
curl -LO {url}
echo "Extracting to ~/.local/node-{ver}..."
mkdir -p ~/.local/node-{ver}
tar -xf node-v{ver}-linux-{arch}.tar.xz -C ~/.local/node-{ver} --strip-components=1
rm node-v{ver}-linux-{arch}.tar.xz
echo "Symlinking to ~/.local/bin..."
mkdir -p ~/.local/bin
ln -sf ~/.local/node-{ver}/bin/node ~/.local/bin/node
ln -sf ~/.local/node-{ver}/bin/npm ~/.local/bin/npm
ln -sf ~/.local/node-{ver}/bin/npx ~/.local/bin/npx
echo "Node.js {ver} installed successfully to ~/.local/bin!"
"""
            dest = os.path.join(tempfile.gettempdir(), f"install_node_{ver}.sh")
            with open(dest, "w") as f:
                f.write(script)
            os.chmod(dest, os.stat(dest).st_mode | stat.S_IEXEC)
            return dest, ""

    if runtime_kind == "python":
        url = get_python_installer_url(version)
    elif runtime_kind == "node":
        url = get_node_installer_url(version)
    else:
        return "", f"Unsupported runtime kind: {runtime_kind}"

    dest = _resolve_installer_dest(runtime_kind, version)
    os.makedirs(os.path.dirname(dest), exist_ok=True)

    try:
        with urlopen(
            url,
            timeout=timeout,
            headers={"User-Agent": f"OmniPack/{__version__}"},
            proxy_settings=proxy_settings or {},
            force_proxy=True,
        ) as response:
            total = int(response.headers.get("Content-Length", 0))
            downloaded = 0
            last_cb_bytes = 0
            last_cb_time = _time.monotonic()
            cb_interval_bytes = 5_242_880  # 5 MiB
            cb_interval_secs = 0.8
            with open(dest, "wb") as f:
                while True:
                    chunk = response.read(1_048_576)  # 1 MiB
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    if progress_callback and (
                        downloaded - last_cb_bytes >= cb_interval_bytes
                        or _time.monotonic() - last_cb_time >= cb_interval_secs
                    ):
                        progress_callback(downloaded, total)
                        last_cb_bytes = downloaded
                        last_cb_time = _time.monotonic()
            if total and downloaded < total:
                os.remove(dest)
                return "", f"Incomplete download: {downloaded}/{total} bytes"

        # Verify Authenticode Signature on Windows
        if os.name == "nt":
            import subprocess
            import hashlib

            # Show hash
            with open(dest, "rb") as f:
                file_hash = hashlib.sha256(f.read()).hexdigest()
            print(f"Downloaded {dest} (SHA256: {file_hash})")

            from core.terminal.command_renderer import ShellCommandRenderer
            quoted_dest = ShellCommandRenderer._pwsh_quote(dest)

            # Fetch the signature subject
            pwsh_script = f"$sig = Get-AuthenticodeSignature -LiteralPath {quoted_dest}; if ($sig.Status -eq 'Valid') {{ Write-Output $sig.SignerCertificate.Subject }}"
            res = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", pwsh_script],
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            subject = res.stdout.strip()
            if not subject:
                os.remove(dest)
                return "", f"Security Error: Downloaded installer has an invalid or missing Authenticode signature (SHA256: {file_hash})."

            # Check publisher constraints
            if runtime_kind == "python":
                if "Python Software Foundation" not in subject:
                    os.remove(dest)
                    return "", f"Security Error: Installer signed by unknown publisher. Expected Python Software Foundation, got: {subject}"
            elif runtime_kind == "node":
                if "Node.js Foundation" not in subject and "OpenJS Foundation" not in subject:
                    os.remove(dest)
                    return "", f"Security Error: Installer signed by unknown publisher. Expected Node.js Foundation or OpenJS Foundation, got: {subject}"

        return dest, ""
    except Exception as exc:
        if os.path.exists(dest):
            try:
                os.remove(dest)
            except Exception:
                pass
        return "", str(exc)


def build_installer_run_command(
    installer_path: str, runtime_kind: str
) -> tuple[list[str], str]:
    """Build the command to run the downloaded installer silently.

    Returns (command_list, error). On success, error is an empty string.
    """
    import sys
    if not os.path.isfile(installer_path):
        return [], f"Installer not found: {installer_path}"

    if installer_path.endswith(".sh"):
        return ["bash", installer_path], ""

    if sys.platform == "darwin":
        if installer_path.endswith(".pkg"):
            # open -W wait for the GUI installer to finish
            return ["open", "-W", installer_path], ""

    if runtime_kind == "python":
        return [
            installer_path,
            "/quiet",
            "InstallAllUsers=1",
            "PrependPath=1",
            "Include_test=0",
        ], ""
    elif runtime_kind == "node":
        return [
            "msiexec",
            "/i",
            installer_path,
            "/quiet",
            "/norestart",
        ], ""
    return [], f"Unsupported runtime kind: {runtime_kind}"


def find_safe_update_version(
    pkg,
    dep_graph: dict,
    all_versions: list[str],
) -> str:
    """
    Find the highest version in all_versions that satisfies all constraints
    and is newer than pkg.version.
    
    Returns: version string, or "" if none found.
    """
    constraints = []
    for parent_norm in pkg.required_by:
        parent = dep_graph.get(parent_norm)
        if not parent:
            continue
        for dep_req in parent.requires:
            if dep_req.norm_name == pkg.norm_name and dep_req.constraint:
                constraints.append((parent.name, dep_req.constraint))

    if not constraints:
        return ""

    for version in all_versions:
        if is_prerelease_version(version):
            continue
        if compare_versions(version, pkg.version) <= 0:
            break
        
        if all(
            check_version_satisfies_constraint(version, constraint)
            for _, constraint in constraints
        ):
            return version

    return ""


def install_winget(proxy_settings=None, log_callback=None) -> tuple[bool, str]:
    """Download and install the latest WinGet using PowerShell."""
    import subprocess
    import tempfile
    import os
    
    if log_callback:
        log_callback("Fetching latest WinGet release from GitHub...")
        
    script = """
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    try {
        $releases = Invoke-RestMethod -Uri "https://api.github.com/repos/microsoft/winget-cli/releases/latest" -ErrorAction Stop
        $msixUrl = ($releases.assets | Where-Object { $_.name -like "*.msixbundle" }).browser_download_url
        if (-not $msixUrl) { throw "Could not find .msixbundle in the latest release." }
        
        $vclibsUrl = "https://aka.ms/Microsoft.VCLibs.x64.14.00.Desktop.appx"
        $uiXamlUrl = "https://github.com/microsoft/microsoft-ui-xaml/releases/download/v2.8.6/Microsoft.UI.Xaml.2.8.x64.appx"
        
        $tempDir = Join-Path $env:TEMP "OmniPack_WinGet"
        if (!(Test-Path $tempDir)) { New-Item -ItemType Directory -Path $tempDir | Out-Null }
        
        $vclibsPath = Join-Path $tempDir "vclibs.appx"
        $uiXamlPath = Join-Path $tempDir "uixaml.appx"
        $msixPath = Join-Path $tempDir "winget.msixbundle"
        
        Write-Output "Downloading VCLibs..."
        Invoke-WebRequest -Uri $vclibsUrl -OutFile $vclibsPath -ErrorAction Stop
        
        Write-Output "Downloading UI.Xaml..."
        Invoke-WebRequest -Uri $uiXamlUrl -OutFile $uiXamlPath -ErrorAction Stop
        
        Write-Output "Downloading WinGet..."
        Invoke-WebRequest -Uri $msixUrl -OutFile $msixPath -ErrorAction Stop
        
        Write-Output "Installing VCLibs..."
        Add-AppxPackage -Path $vclibsPath -ErrorAction Stop
        
        Write-Output "Installing UI.Xaml..."
        Add-AppxPackage -Path $uiXamlPath -ErrorAction Stop
        
        Write-Output "Installing WinGet..."
        Add-AppxPackage -Path $msixPath -ErrorAction Stop
        
        Write-Output "WinGet installed successfully."
    } catch {
        Write-Error $_.Exception.Message
        exit 1
    }
    """
    
    script_path = os.path.join(tempfile.gettempdir(), "install_winget_omnipack.ps1")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(script)
        
    try:
        from core.network_proxy import merge_env_for_command
        env = merge_env_for_command(["powershell.exe"], proxy_settings=proxy_settings)
        
        process = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            env=env
        )
        
        output_lines = []
        for line in process.stdout:
            clean_line = line.strip()
            if clean_line:
                output_lines.append(clean_line)
                if log_callback:
                    log_callback(clean_line)
                
        process.wait()
        if process.returncode == 0:
            return True, ""
        else:
            return False, "\\n".join(output_lines)
    except Exception as e:
        return False, str(e)
    finally:
        try:
            os.remove(script_path)
        except OSError:
            pass
