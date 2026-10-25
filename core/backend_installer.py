"""
core.backend_installer — Automatic installer and updater for uv and pnpm backends.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Callable, Optional, Tuple

from PySide6.QtCore import QThread, Signal

from core.network_proxy import merge_env_for_command, normalize_proxy_settings, urlopen
from core.utils import (
    get_app_root,
    get_persistent_root,
    get_pnpm_path,
    get_uv_path,
    is_pnpm_installed,
    is_uv_installed,
)


def install_uv_backend(
    config_mgr=None,
    proxy_settings: Optional[dict] = None,
    log_cb: Optional[Callable[[str, str], None]] = None,
) -> Tuple[bool, str]:
    """
    Download and install the uv binary on the current machine.
    Returns (success, message_or_path).
    """
    def _log(msg: str, level: str = "system"):
        if log_cb:
            log_cb(msg, level)

    _log("Checking for uv installation...", "system")
    if is_uv_installed(config_mgr):
        current_path = get_uv_path(config_mgr)
        _log(f"uv is already installed at: {current_path}", "system")
        return True, current_path

    _log("Starting uv automated installation...", "system")
    norm_proxy = normalize_proxy_settings(proxy_settings or {})
    env = merge_env_for_command(["powershell.exe"], proxy_settings=norm_proxy)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

    # 1. Primary method on Windows: official Astral PowerShell installer
    if sys.platform == "win32":
        _log("Running official uv Windows installer script...", "system")
        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            "[System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12; "
            "irm https://astral.sh/uv/install.ps1 | iex"
        ]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=180,
                creationflags=flags,
                env=env,
            )
            if res.returncode == 0:
                _log("Official uv installer completed successfully.", "success")
                detected = _detect_installed_uv()
                if detected:
                    _apply_uv_path(config_mgr, detected)
                    return True, detected
            else:
                _log(f"Official uv script exited with code {res.returncode}: {res.stderr.strip()}", "warning")
        except Exception as e:
            _log(f"PowerShell installer error: {e}", "warning")

    # 2. Fallback method: Direct binary download from GitHub Releases
    _log("Attempting fallback direct download from GitHub Releases...", "system")
    try:
        api_url = "https://api.github.com/repos/astral-sh/uv/releases/latest"
        headers = {"User-Agent": "OmniPack"}
        with urlopen(api_url, headers=headers, proxy_settings=norm_proxy, timeout=15) as resp:
            rel_data = json.loads(resp.read().decode("utf-8"))

        asset_url = None
        target_name = "x86_64-pc-windows-msvc.zip" if sys.platform == "win32" else "x86_64-unknown-linux-gnu.tar.gz"
        for asset in rel_data.get("assets", []):
            if target_name in asset.get("name", ""):
                asset_url = asset.get("browser_download_url")
                break

        if asset_url:
            _log(f"Downloading uv package from {asset_url}...", "system")
            with urlopen(asset_url, headers=headers, proxy_settings=norm_proxy, timeout=60) as resp:
                data = resp.read()

            bin_dir = get_persistent_root() / "bin"
            bin_dir.mkdir(parents=True, exist_ok=True)
            target_exe = bin_dir / ("uv.exe" if sys.platform == "win32" else "uv")

            if target_name.endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(data)) as zf:
                    for name in zf.namelist():
                        if name.endswith("uv.exe") or name.endswith("/uv.exe"):
                            with zf.open(name) as src, open(target_exe, "wb") as dst:
                                dst.write(src.read())
                            break

            if target_exe.exists():
                path_str = str(target_exe.resolve())
                _apply_uv_path(config_mgr, path_str)
                _log(f"Successfully installed uv to {path_str}", "success")
                return True, path_str
    except Exception as e:
        _log(f"Direct download fallback failed: {e}", "error")

    # Check one last time in standard paths
    final_detected = _detect_installed_uv()
    if final_detected:
        _apply_uv_path(config_mgr, final_detected)
        return True, final_detected

    return False, "Failed to automatically install uv."


def _detect_installed_uv() -> Optional[str]:
    sys_which = shutil.which("uv")
    if sys_which:
        return sys_which
    if sys.platform == "win32":
        candidates = [
            os.path.join(os.environ.get("USERPROFILE", ""), ".cargo", "bin", "uv.exe"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "uv", "uv.exe"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "uv", "uv.exe"),
            str(get_persistent_root() / "bin" / "uv.exe"),
        ]
        for c in candidates:
            if os.path.exists(c):
                return c
    return None


def _apply_uv_path(config_mgr, path: str):
    if config_mgr and hasattr(config_mgr, "config") and hasattr(config_mgr.config, "pip_settings"):
        config_mgr.config.pip_settings["uv_path"] = path
        try:
            config_mgr.save_config()
        except Exception:
            pass


def install_pnpm_backend(
    config_mgr=None,
    proxy_settings: Optional[dict] = None,
    log_cb: Optional[Callable[[str, str], None]] = None,
) -> Tuple[bool, str]:
    """
    Download and install the pnpm package manager on the current machine.
    Returns (success, message_or_path).
    """
    def _log(msg: str, level: str = "system"):
        if log_cb:
            log_cb(msg, level)

    _log("Checking for pnpm installation...", "system")
    if is_pnpm_installed(config_mgr):
        current_path = get_pnpm_path(config_mgr)
        _log(f"pnpm is already installed at: {current_path}", "system")
        _apply_pnpm_settings(config_mgr, current_path)
        return True, current_path

    _log("Starting pnpm automated installation...", "system")
    norm_proxy = normalize_proxy_settings(proxy_settings or {})
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

    # 1. Try global npm install if npm is available
    npm_path = shutil.which("npm.cmd") or shutil.which("npm")
    if npm_path:
        _log(f"Found npm at {npm_path}. Installing pnpm via npm...", "system")
        cmd = [npm_path, "install", "-g", "pnpm"]
        env = merge_env_for_command(cmd, proxy_settings=norm_proxy)
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=180,
                creationflags=flags,
                env=env,
            )
            if res.returncode == 0:
                _log("pnpm installed via npm successfully.", "success")
                detected = _detect_installed_pnpm()
                if detected:
                    _apply_pnpm_settings(config_mgr, detected)
                    return True, detected
            else:
                _log(f"npm install -g pnpm exited with code {res.returncode}: {res.stderr.strip()}", "warning")
        except Exception as e:
            _log(f"npm install pnpm failed: {e}", "warning")

    # 2. Try official standalone script on Windows
    if sys.platform == "win32":
        _log("Running official pnpm standalone installation script...", "system")
        ps_env = merge_env_for_command(["powershell.exe"], proxy_settings=norm_proxy)
        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            "[System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12; "
            "irm https://get.pnpm.io/install.ps1 | iex"
        ]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=180,
                creationflags=flags,
                env=ps_env,
            )
            if res.returncode == 0:
                _log("Official pnpm standalone script completed successfully.", "success")
                detected = _detect_installed_pnpm()
                if detected:
                    _apply_pnpm_settings(config_mgr, detected)
                    return True, detected
            else:
                _log(f"pnpm script exited with code {res.returncode}: {res.stderr.strip()}", "warning")
        except Exception as e:
            _log(f"PowerShell pnpm installer error: {e}", "warning")

    final_detected = _detect_installed_pnpm()
    if final_detected:
        _apply_pnpm_settings(config_mgr, final_detected)
        return True, final_detected

    return False, "Failed to automatically install pnpm."


def _detect_installed_pnpm() -> Optional[str]:
    for name in ["pnpm.exe", "pnpm.cmd", "pnpm"]:
        sys_which = shutil.which(name)
        if sys_which:
            return sys_which

    if sys.platform == "win32":
        candidates = [
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "pnpm", "pnpm.exe"),
            os.path.join(os.environ.get("APPDATA", ""), "npm", "pnpm.cmd"),
            os.path.join(os.environ.get("ProgramFiles", ""), "nodejs", "pnpm.cmd"),
            str(get_persistent_root() / "bin" / "pnpm.exe"),
        ]
        for c in candidates:
            if os.path.exists(c):
                return c
    return None


def _apply_pnpm_settings(config_mgr, path: str):
    if config_mgr and hasattr(config_mgr, "config") and hasattr(config_mgr.config, "npm_settings"):
        config_mgr.config.npm_settings["pnpm_path"] = path
        config_mgr.config.npm_settings["use_pnpm"] = True
        try:
            config_mgr.save_config()
        except Exception:
            pass


class BackendAutoInstallerWorker(QThread):
    """
    Background worker that verifies backend dependencies (uv, pnpm)
    and automatically downloads/installs them if missing.
    """
    log_msg = Signal(str, str)  # msg, level
    backend_installed = Signal(str, bool, str)  # name, success, path
    all_completed = Signal(dict)  # {"uv": (success, path), "pnpm": (success, path)}

    def __init__(self, config_mgr, parent=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self._results = {}

    def run(self):
        proxy_settings = getattr(self.config_mgr.config, "proxy_settings", {}) or {}

        # 1. uv
        if not is_uv_installed(self.config_mgr):
            self.log_msg.emit("[OmniPack] uv not found. Commencing automated setup...", "system")
            success, res = install_uv_backend(self.config_mgr, proxy_settings, log_cb=self.log_msg.emit)
            self._results["uv"] = (success, res)
            self.backend_installed.emit("uv", success, res)
            if success:
                self.log_msg.emit(f"[✓] uv installed and ready at {res}", "success")
            else:
                self.log_msg.emit(f"[!] uv installation failed: {res}", "warning")
        else:
            self._results["uv"] = (True, get_uv_path(self.config_mgr))

        # 2. pnpm
        if not is_pnpm_installed(self.config_mgr):
            self.log_msg.emit("[OmniPack] pnpm not found. Commencing automated setup...", "system")
            success, res = install_pnpm_backend(self.config_mgr, proxy_settings, log_cb=self.log_msg.emit)
            self._results["pnpm"] = (success, res)
            self.backend_installed.emit("pnpm", success, res)
            if success:
                self.log_msg.emit(f"[✓] pnpm installed and enabled at {res}", "success")
            else:
                self.log_msg.emit(f"[!] pnpm installation failed: {res}", "warning")
        else:
            pnpm_p = get_pnpm_path(self.config_mgr)
            _apply_pnpm_settings(self.config_mgr, pnpm_p)
            self._results["pnpm"] = (True, pnpm_p)

        self.all_completed.emit(self._results)
