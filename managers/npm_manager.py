"""
NpmManager — NPM backend for OmniPack using Environment-Centric architecture.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from typing import Optional

from PySide6.QtCore import Signal

from core.manager_base import PackageManager, Environment, Package
from core.network_proxy import merge_env_for_command
from core.npm_spec import extract_npm_package_name, has_explicit_tag
from core.utils import extract_json_from_output
from core.runtime_update import (
    build_node_runtime_update_command,
    build_node_runtime_update_command_nvm,
    check_runtime_major_update,
    check_runtime_patch_update,
    parse_cycle,
    parse_node_version,
)
from core.source_profiles import NPM_OFFICIAL_REGISTRY
from managers.base_worker import BaseCmdWorker

CHANNEL_PATTERNS = {
    "alpha":        re.compile(r"[-.@]alpha(?:[-.]?\d+)?(?!\w)", re.IGNORECASE),
    "beta":         re.compile(r"[-.@]beta(?:[-.]?\d+)?(?!\w)",  re.IGNORECASE),
    "rc":           re.compile(r"[-.@]rc(?:[-.]?\d+)?(?!\w)",    re.IGNORECASE),
    "canary":       re.compile(r"[-.@]canary(?:[-.]?\d+)?(?!\w)",re.IGNORECASE),
    "next":         re.compile(r"[-.@]next(?!\w)",               re.IGNORECASE),
    "nightly":      re.compile(r"[-.@]nightly(?:[-.]?\d+)?(?!\w)", re.IGNORECASE),
    "preview":      re.compile(r"[-.@]preview(?:[-.]?\d+)?(?!\w)", re.IGNORECASE),
    "dev":          re.compile(r"[-.@]dev(?:[-.]?\d+)?(?!\w)",   re.IGNORECASE),
    "insiders":     re.compile(r"[-.@]insiders(?:[-.]?\d+)?(?!\w)", re.IGNORECASE),
    "experimental": re.compile(r"[-.@]exp(?:erimental)?(?:[-.]?\d+)?(?!\w)", re.IGNORECASE),
}

def parse_semver(v: str) -> tuple[tuple[int, int, int], tuple]:
    """
    Parse a version string into ((major, minor, patch), prerelease_tuple).
    Follows SemVer 2.0.0 rules:
    - Normal versions: 1.2.3 -> ((1, 2, 3), (1,))
    - Prerelease: 1.2.3-alpha.1 -> ((1, 2, 3), (0, ...))
    - Normal version is greater than its prerelease (1.2.3 > 1.2.3-alpha.1)
    """
    if not v:
        return ((0, 0, 0), (0, ()))

    clean_v = str(v).strip().lstrip("vV")
    clean_v = clean_v.split("+", 1)[0]

    # Convert dot-separated prereleases like 0.164.0.alpha.11 -> 0.164.0-alpha.11
    m_dot = re.match(r"^(\d+\.\d+\.\d+)\.([a-zA-Z].*)$", clean_v)
    if m_dot:
        clean_v = f"{m_dot.group(1)}-{m_dot.group(2)}"

    parts = clean_v.split("-", 1)
    release_part = parts[0]
    prerelease_part = parts[1] if len(parts) > 1 else None

    rel_nums = [int(x) for x in re.findall(r"\d+", release_part)]
    while len(rel_nums) < 3:
        rel_nums.append(0)
    core = (rel_nums[0], rel_nums[1], rel_nums[2])

    if prerelease_part is None:
        # Final release ranks higher than any prerelease for the same core
        return (core, (1,))

    pre_tokens = re.split(r"[.-]", prerelease_part)
    parsed_pre = []
    for token in pre_tokens:
        if not token:
            continue
        if token.isdigit():
            parsed_pre.append((0, int(token)))
        else:
            m = re.match(r"^([a-zA-Z]+)(\d+)$", token)
            if m:
                parsed_pre.append((1, m.group(1).lower()))
                parsed_pre.append((0, int(m.group(2))))
            else:
                parsed_pre.append((1, token.lower()))

    return (core, (0, tuple(parsed_pre)))

def semver_compare(v1: str, v2: str) -> int:
    """
    Compare two version strings according to SemVer rules.
    Returns:
       1 if v1 > v2
      -1 if v1 < v2
       0 if v1 == v2
    """
    if v1 == v2:
        return 0
    t1 = parse_semver(v1)
    t2 = parse_semver(v2)
    if t1 < t2:
        return -1
    elif t1 > t2:
        return 1
    return 0

def is_newer_semver(candidate: str, current: str) -> bool:
    if not candidate or not current:
        return False
    return semver_compare(candidate, current) > 0

def detect_channel(version: str, dist_tags: Optional[dict[str, str]] = None) -> str:
    """
    Detect version channel (Tag) from version string and optional dist-tags.
    
    1. If dist_tags is provided, check if any tag exactly matches the version string.
    2. Match known prerelease keywords (alpha, beta, rc, next, canary, etc.).
    3. If none matched, attempt to parse generic SemVer prerelease identifier.
    4. If the candidate tag exists in dist_tags, prioritize that exact tag key.
    5. Fallback to 'latest' if no prerelease identifier is present.
    """
    if not version:
        return "latest"

    ver_str = str(version).strip()

    # 1. Exact match with dist_tags values
    if isinstance(dist_tags, dict) and dist_tags:
        exact_matches = [t for t, v in dist_tags.items() if str(v).strip() == ver_str]
        if len(exact_matches) == 1:
            return exact_matches[0]
        elif len(exact_matches) > 1:
            # If multiple tags point to the exact same version
            has_pre = bool(re.search(r"[-.](?:alpha|beta|rc|canary|next|dev|preview|insiders|nightly|exp)", ver_str, re.I))
            if has_pre:
                non_latest = [t for t in exact_matches if t != "latest"]
                if non_latest:
                    return non_latest[0]
            return "latest" if "latest" in exact_matches else exact_matches[0]

    # 2. Match known prerelease channel patterns
    for channel, pattern in CHANNEL_PATTERNS.items():
        if pattern.search(ver_str):
            if isinstance(dist_tags, dict) and dist_tags:
                # If dist_tags has a case-insensitive match for this tag
                for tag_key in dist_tags.keys():
                    if tag_key.lower() == channel.lower():
                        return tag_key
            return channel

    # 3. Generic SemVer prerelease extraction (e.g. 1.0.0-customtag.1 or 1.0.0.customtag.1)
    clean_v = ver_str.lstrip("vV").split("+", 1)[0]
    prerelease_part = ""
    if "-" in clean_v:
        prerelease_part = clean_v.split("-", 1)[1]
    else:
        m_dot = re.match(r"^\d+\.\d+\.\d+\.([a-zA-Z].*)$", clean_v)
        if m_dot:
            prerelease_part = m_dot.group(1)

    if prerelease_part:
        # Extract the leading alphabetic tag name
        m_tag = re.match(r"^([a-zA-Z][a-zA-Z0-9_-]*)", prerelease_part)
        if m_tag:
            cand = m_tag.group(1).lower()
            if isinstance(dist_tags, dict) and dist_tags:
                for tag_key in dist_tags.keys():
                    if tag_key.lower() == cand:
                        return tag_key
            return cand

    return "latest"

def resolve_npm_registry_url(config_mgr) -> Optional[str]:
    settings = getattr(config_mgr.config, "npm_settings", {}) or {}
    mode = str(settings.get("source_mode", "system")).strip().lower()
    if mode == "official":
        return NPM_OFFICIAL_REGISTRY
    if mode == "custom":
        url = str(settings.get("registry_url", "")).strip()
        if url:
            return url
    return None

def fetch_npm_dist_tags(pkg_name: str, registry_url: Optional[str] = None, proxy_settings=None) -> Optional[dict]:
    """
    Fetch npm dist-tags directly from registry HTTP API with proxy support.
    Returns dict of tags to versions or None if failed.
    """
    import urllib.request
    import urllib.parse
    import ssl

    registry = str(registry_url or "https://registry.npmjs.org").strip().rstrip("/")
    quoted_pkg = urllib.parse.quote(pkg_name, safe="@")
    urls = [
        f"{registry}/-/package/{quoted_pkg}/dist-tags",
        f"{registry}/{quoted_pkg}",
    ]

    handlers = []
    if proxy_settings and proxy_settings.get("enabled"):
        targets = proxy_settings.get("targets", {})
        if targets.get("npm", True):
            http_proxy = proxy_settings.get("http_proxy", "")
            https_proxy = proxy_settings.get("https_proxy", "") or http_proxy
            proxies = {}
            if http_proxy:
                proxies["http"] = http_proxy
            if https_proxy:
                proxies["https"] = https_proxy
            if proxies:
                handlers.append(urllib.request.ProxyHandler(proxies))

    ctx = ssl.create_default_context()
    if proxy_settings and proxy_settings.get("insecure"):
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

    handlers.append(urllib.request.HTTPSHandler(context=ctx))
    opener = urllib.request.build_opener(*handlers)
    headers = {
        "Accept": "application/json",
        "User-Agent": "OmniPack",
    }

    for url in urls:
        try:
            req = urllib.request.Request(url, headers=headers)
            with opener.open(req, timeout=5) as resp:
                if resp.status == 200:
                    raw = resp.read().decode("utf-8")
                    payload = json.loads(raw)
                    if isinstance(payload, dict):
                        if "dist-tags" in payload and isinstance(payload["dist-tags"], dict):
                            return payload["dist-tags"]
                        if payload and all(isinstance(v, str) for v in payload.values()):
                            return payload
        except Exception:
            continue
    return None

class NpmBaseHelper:
    @staticmethod
    def _norm_path(path: Optional[str]) -> str:
        if not path:
            return ""
        return os.path.normcase(os.path.normpath(path))

    @classmethod
    def get_global_prefix_and_root(cls) -> tuple[str, str]:
        npm_path = cls.find_npm()
        if not npm_path:
            return "", ""
        prefix_global = cls._probe_npm_output(npm_path, ["prefix", "-g"])
        global_root = cls._probe_npm_output(npm_path, ["root", "-g"])
        return prefix_global, global_root

    @classmethod
    def roaming_modules_path(cls) -> str:
        if os.name != "nt":
            return ""
        return os.path.normpath(os.path.join(os.path.expandvars(r"%APPDATA%"), "npm", "node_modules"))

    @classmethod
    def resolve_env_command_context(cls, env: Environment) -> tuple[bool, Optional[str], Optional[str]]:
        """
        Return (use_global_flag, cwd, prefix_override) for npm commands.

        `%APPDATA%\\npm\\node_modules` is a prefix-style global store on
        Windows. Treating it as a normal project folder can update package
        files without refreshing the sibling CLI shims in `%APPDATA%\\npm`.
        """
        is_global = (env.type == "global" or env.path == "global")
        if is_global:
            return True, None, None

        env_path = os.path.normpath(str(env.path or ""))
        env_key = cls._norm_path(env_path)
        roaming_key = cls._norm_path(cls.roaming_modules_path())

        if roaming_key and env_key == roaming_key:
            prefix_dir = os.path.dirname(env_path)
            return True, prefix_dir, prefix_dir

        if os.path.basename(env_path).lower() == "node_modules":
            parent_dir = os.path.dirname(env_path)
            if parent_dir:
                return False, parent_dir, parent_dir

        return False, env.path, None

    @classmethod
    def find_npm(cls) -> Optional[str]:
        cmd_names = ["npm.cmd", "npm"] if os.name == "nt" else ["npm"]
        for cmd in cmd_names:
            npm_path = shutil.which(cmd)
            if npm_path:
                return npm_path

        if os.name == "nt":
            system_paths = [
                os.path.expandvars(r"%ProgramFiles%\nodejs\npm.cmd"),
                os.path.expandvars(r"%ProgramFiles(x86)%\nodejs\npm.cmd"),
                os.path.expandvars(r"%APPDATA%\npm\npm.cmd"),
            ]
            for path in system_paths:
                if os.path.exists(path):
                    return path
        else:
            system_paths = [
                "/usr/local/bin/npm",
                "/opt/homebrew/bin/npm",
                "/usr/bin/npm"
            ]
            # Simple fallback expansions
            home = os.path.expanduser("~")
            nvm_path = os.path.join(home, ".nvm", "versions", "node")
            if os.path.exists(nvm_path):
                import glob
                matches = glob.glob(os.path.join(nvm_path, "*", "bin", "npm"))
                if matches:
                    return matches[0]

            for path in system_paths:
                if os.path.exists(path):
                    return path
                    
        return None

    @classmethod
    def find_node(cls, npm_path: Optional[str] = None) -> Optional[str]:
        cmd_names = ["node.exe", "node"] if os.name == "nt" else ["node"]
        for cmd in cmd_names:
            node_path = shutil.which(cmd)
            if node_path:
                return node_path

        # Fallback: try sibling to npm
        if npm_path:
            npm_dir = os.path.dirname(npm_path)
            candidate = os.path.join(npm_dir, "node.exe" if os.name == "nt" else "node")
            if os.path.exists(candidate):
                return candidate
        return None

    @classmethod
    def find_pnpm(cls, config_mgr=None) -> Optional[str]:
        from core.utils import get_pnpm_path
        path = get_pnpm_path(config_mgr)
        if path and (path != "pnpm" or shutil.which("pnpm") or shutil.which("pnpm.cmd") or shutil.which("pnpm.exe")):
            return path
        return None

    @classmethod
    def _probe_npm_output(cls, npm_path: str, args: list[str]) -> str:
        """Run a lightweight npm probe command and return stdout text."""
        try:
            cmd = [npm_path, *args]
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except Exception:
            pass
        return ""

    @classmethod
    def discover_user_node_modules(cls) -> list[str]:
        """
        Discover standalone user-level node_modules folders.
        Excludes npm global root (already represented by the Global card).
        """
        discovered = []
        seen = set()

        def _add_if_exists(path: str):
            if not path:
                return
            norm_path = os.path.normcase(os.path.normpath(path))
            if norm_path in seen:
                return
            if os.path.isdir(path):
                seen.add(norm_path)
                discovered.append(os.path.normpath(path))



        prefix_global, global_root = cls.get_global_prefix_and_root()
        if prefix_global:
            _add_if_exists(os.path.join(prefix_global, "node_modules"))

        if global_root:
            global_root_key = os.path.normcase(os.path.normpath(global_root))
            discovered = [p for p in discovered if os.path.normcase(os.path.normpath(p)) != global_root_key]
            seen = {os.path.normcase(os.path.normpath(p)) for p in discovered}

        return discovered

class NpmScanWorker(BaseCmdWorker):
    env_scanned = Signal(Environment) 

    def __init__(self, env: Environment, config_mgr):
        super().__init__()
        self.env = env
        self.config_mgr = config_mgr
        self.proxy_settings = getattr(config_mgr.config, "proxy_settings", {}) or {}
    
    def _scan_standalone_node_modules(self, node_modules_path: str) -> list:
        """Scan a standalone node_modules directory directly."""
        pkgs = []
        try:
            if not os.path.isdir(node_modules_path):
                return pkgs
            
            # List top-level packages in node_modules
            for entry in os.listdir(node_modules_path):
                entry_path = os.path.join(node_modules_path, entry)
                
                # Skip nested node_modules and non-directories
                if not os.path.isdir(entry_path) or entry == "node_modules":
                    continue
                
                # Handle scoped packages (@scope/package)
                if entry.startswith("@"):
                    # This is a scope directory, scan its contents
                    for scoped_pkg in os.listdir(entry_path):
                        scoped_pkg_path = os.path.join(entry_path, scoped_pkg)
                        if os.path.isdir(scoped_pkg_path):
                            pkg_name = f"{entry}/{scoped_pkg}"
                            pkg_json_path = os.path.join(scoped_pkg_path, "package.json")
                            version = self._read_package_version(pkg_json_path)
                            if version:
                                ch = detect_channel(version)
                                meta = {
                                    "channel": ch,
                                    "channels_available": ["latest"] if ch == "latest" else ["latest", ch],
                                    "display_name": pkg_name,
                                    "description": ""
                                }
                                pkgs.append(Package(
                                    name=pkg_name,
                                    version=version,
                                    description=meta["description"],
                                    metadata=meta
                                ))
                else:
                    # Regular package
                    pkg_json_path = os.path.join(entry_path, "package.json")
                    version = self._read_package_version(pkg_json_path)
                    if version:
                        ch = detect_channel(version)
                        meta = {
                            "channel": ch,
                            "channels_available": ["latest"] if ch == "latest" else ["latest", ch],
                            "display_name": entry,
                            "description": ""
                        }
                        pkgs.append(Package(
                            name=entry,
                            version=version,
                            description=meta["description"],
                            metadata=meta
                        ))
        except Exception as e:
            self._log(f"Error scanning node_modules: {e}", "error")
        
        return pkgs
    
    def _read_package_version(self, package_json_path: str) -> str:
        """Read version from package.json file."""
        try:
            if os.path.exists(package_json_path):
                with open(package_json_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    return data.get("version", "")
        except Exception:
            pass
        return ""
        
    def run(self):
        try:
            self._log(f"Scanning {self.env.name}...", "system")
            npm_path = NpmBaseHelper.find_npm()
            if not npm_path:
                self._log("Error: npm command not found. Please ensure Node.js is installed.", "error")
                self.env.is_broken = True
                self.env.broken_reason = "Node.js (npm) executable not found in PATH"
                self.env.is_scanned = True
                self.env_scanned.emit(self.env)
                self._flush_logs()
                return

            self.env.is_broken = False
            self.env.broken_reason = ""
            node_path = NpmBaseHelper.find_node(npm_path=npm_path)
            node_ver = ""
            if node_path:
                ver_cmd = [node_path, "--version"]
                ver_res = self._run_command(ver_cmd, capture_output=True)
                raw_node_ver = (ver_res.stdout or "").strip() or (ver_res.stderr or "").strip()
                node_ver = parse_node_version(raw_node_ver)
            else:
                self._log("Warning: Node executable not found in PATH.", "stderr")

            cycle, latest_ver, runtime_has_update, runtime_err = check_runtime_patch_update(
                "node",
                node_ver,
                proxy_settings=self.proxy_settings,
            )
            if runtime_has_update:
                self._log(
                    f"Node runtime update available: {node_ver} -> {latest_ver}",
                    "system",
                )
            elif runtime_err and node_ver:
                self._log(f"Node runtime update check skipped: {runtime_err}", "stderr")

            major_latest_ver, runtime_has_major_update, major_err = check_runtime_major_update(
                "node",
                node_ver,
                proxy_settings=self.proxy_settings,
            )
            if runtime_has_major_update:
                self._log(
                    f"Node major version upgrade available: {node_ver} -> {major_latest_ver}",
                    "system",
                )

            is_global, cmd_cwd, prefix_override = NpmBaseHelper.resolve_env_command_context(self.env)
            
            # Check if this is a standalone node_modules directory
            is_standalone_node_modules = False
            if not is_global:
                env_path_name = os.path.basename(os.path.normpath(self.env.path))
                is_standalone_node_modules = (
                    env_path_name.lower() == "node_modules" and 
                    not os.path.exists(os.path.join(self.env.path, "package.json"))
                )
            
            pkgs = []
            
            # Handle standalone node_modules directory (e.g., C:\Users\Leo\node_modules\)
            if is_standalone_node_modules:
                self._log(f"Scanning standalone node_modules directory: {self.env.path}", "system")
                pkgs = self._scan_standalone_node_modules(self.env.path)
                self._log(f"✓ Found {len(pkgs)} package(s)", "success")
            else:
                # Standard npm project or global packages
                cmd = [npm_path, "list", "--depth=0", "--json"]
                if is_global:
                    cmd.insert(2, "-g")
                    if prefix_override:
                        cmd.extend(["--prefix", prefix_override])
                else:
                    if not prefix_override and not os.path.exists(os.path.join(cmd_cwd, "package.json")):
                        self._log(f"Warning: No package.json found in {cmd_cwd}. Is this an NPM project directory?", "error")

                res = self._run_command(cmd, cwd=cmd_cwd, capture_output=True, stream_stdout=False)

                output = (res.stdout or "").strip()

                # npm list might return 1 if there are missing peer dependencies, but stdout still has valid JSON
                if output:
                    data = extract_json_from_output(output)
                    if data and isinstance(data, dict):
                        dependencies = data.get("dependencies", {})
                        for name, info in dependencies.items():
                            if isinstance(info, dict):
                                version = info.get("version", "")
                                if version:
                                    ch = detect_channel(version)
                                    meta = {}
                                    meta["channel"] = ch
                                    meta["channels_available"] = ["latest"] if ch == "latest" else ["latest", ch]
                                    meta["display_name"] = name
                                    meta["description"] = ""
                                    if is_global:
                                        meta["package_manager"] = "npm"

                                    # Restore saved display names / descriptions if any
                                    if is_global and hasattr(self.config_mgr.config, "npm_apps"):
                                        saved_app = self.config_mgr.config.npm_apps.get(name)
                                        if saved_app:
                                            meta["display_name"] = saved_app.get("display_name", name)
                                            meta["description"] = saved_app.get("description", "")
                                            saved_ch = saved_app.get("channel")
                                            # If saved_ch was mistakenly set to 'latest' while version is prerelease, retain detected prerelease tag
                                            if saved_ch and not (saved_ch == "latest" and ch != "latest"):
                                                meta["channel"] = saved_ch
                                            channels_saved = list(saved_app.get("channels_available", ["latest"]))
                                            if meta["channel"] not in channels_saved:
                                                channels_saved.append(meta["channel"])
                                            meta["channels_available"] = channels_saved
                                            if "channel_versions" in saved_app:
                                                meta["channel_versions"] = saved_app["channel_versions"]
                                                meta["channel_versions_loaded"] = True

                                    pkgs.append(Package(
                                        name=name,
                                        version=version,
                                        description=meta["description"],
                                        metadata=meta
                                    ))

                # If global environment, also scan packages installed via pnpm global
                if is_global:
                    pnpm_path = NpmBaseHelper.find_pnpm(self.config_mgr)
                    if pnpm_path:
                        try:
                            pnpm_cmd = [pnpm_path, "list", "--depth=0", "--json", "-g"]
                            pnpm_res = self._run_command(pnpm_cmd, cwd=cmd_cwd, capture_output=True, stream_stdout=False)
                            pnpm_out = (pnpm_res.stdout or "").strip()
                            pnpm_data = extract_json_from_output(pnpm_out)
                            if pnpm_data:
                                pnpm_entries = pnpm_data if isinstance(pnpm_data, list) else [pnpm_data]
                                for entry in pnpm_entries:
                                    if isinstance(entry, dict):
                                        deps = entry.get("dependencies", {})
                                        for name, info in deps.items():
                                            if isinstance(info, dict):
                                                version = info.get("version", "")
                                                if version:
                                                    existing = next((p for p in pkgs if p.name.lower() == name.lower()), None)
                                                    if existing:
                                                        existing.metadata["has_pnpm"] = True
                                                        if not existing.metadata.get("package_manager"):
                                                            existing.metadata["package_manager"] = "npm"
                                                    else:
                                                        ch = detect_channel(version)
                                                        meta = {
                                                            "channel": ch,
                                                            "channels_available": ["latest"] if ch == "latest" else ["latest", ch],
                                                            "display_name": name,
                                                            "description": "",
                                                            "package_manager": "pnpm",
                                                        }
                                                        if hasattr(self.config_mgr.config, "npm_apps"):
                                                            saved_app = self.config_mgr.config.npm_apps.get(name)
                                                            if saved_app:
                                                                meta["display_name"] = saved_app.get("display_name", name)
                                                                meta["description"] = saved_app.get("description", "")
                                                                saved_ch = saved_app.get("channel")
                                                                if saved_ch and not (saved_ch == "latest" and ch != "latest"):
                                                                    meta["channel"] = saved_ch
                                                                channels_saved = list(saved_app.get("channels_available", ["latest"]))
                                                                if meta["channel"] not in channels_saved:
                                                                    channels_saved.append(meta["channel"])
                                                                meta["channels_available"] = channels_saved
                                                                if "channel_versions" in saved_app:
                                                                    meta["channel_versions"] = saved_app["channel_versions"]
                                                                    meta["channel_versions_loaded"] = True

                                                        pkgs.append(Package(
                                                            name=name,
                                                            version=version,
                                                            description=meta["description"],
                                                            metadata=meta
                                                        ))
                        except Exception as pe:
                            self._log(f"pnpm global scan notice: {pe}", "system")

                self._log(f"✓ Found {len(pkgs)} package(s)", "success")
                     
            self.env.packages = pkgs
            self.env.runtime_name = "Node.js"
            self.env.runtime_version = node_ver or "?"
            self.env.runtime_cycle = cycle or parse_cycle("node", node_ver)
            self.env.runtime_latest_version = latest_ver
            self.env.runtime_has_update = runtime_has_update
            self.env.runtime_has_major_update = runtime_has_major_update
            self.env.runtime_major_latest_version = major_latest_ver
            self.env.runtime_update_error = runtime_err
            self.env.is_scanned = True
            self._log(f"✓ Found {len(pkgs)} package(s)", "success")
            
        except Exception as e:
            self._log(f"Scan Error for {self.env.path}: {e}", "error")
            self.env.is_scanned = True 
            
        finally:
            self.env_scanned.emit(self.env)
            self._flush_logs()

class NpmPartialScanWorker(BaseCmdWorker):
    packages_scanned = Signal(str, list, list)  # env_path, pkgs, requested_names

    def __init__(self, env: Environment, pkg_names: list[str], config_mgr):
        super().__init__()
        self.env = env
        self.pkg_names = pkg_names
        self.config_mgr = config_mgr

    def run(self):
        try:
            npm_path = NpmBaseHelper.find_npm()
            if not npm_path:
                return

            requested_names = [extract_npm_package_name(spec) for spec in self.pkg_names]
            requested_names = [name for name in requested_names if name]
            target_names = set(requested_names)

            is_global, cmd_cwd, prefix_override = NpmBaseHelper.resolve_env_command_context(self.env)
            cmd = [npm_path, "list", "--depth=0", "--json"] + self.pkg_names
            if is_global:
                cmd.insert(2, "-g")
            if prefix_override:
                cmd.extend(["--prefix", prefix_override])

            res = self._run_command(cmd, cwd=cmd_cwd, capture_output=True, stream_stdout=False)
            output = (res.stdout or "").strip()

            pkgs = []
            if output:
                try:
                    data = extract_json_from_output(output)
                    if data and isinstance(data, dict):
                        dependencies = data.get("dependencies", {})
                        for name, info in dependencies.items():
                            if isinstance(info, dict) and name.lower() in target_names:
                                version = info.get("version", "")
                                if version:
                                    meta = {
                                        "channel": detect_channel(version),
                                        "channels_available": ["latest"],
                                        "display_name": name,
                                        "description": "",
                                        "package_manager": "npm" if is_global else "",
                                    }
                                    pkgs.append(Package(name=name, version=version, description=meta["description"], metadata=meta))
                except Exception:
                    pass

            if is_global:
                found_names = {p.name.lower() for p in pkgs}
                missing_targets = target_names - found_names
                if missing_targets:
                    pnpm_path = NpmBaseHelper.find_pnpm(self.config_mgr)
                    if pnpm_path:
                        try:
                            pnpm_cmd = [pnpm_path, "list", "--depth=0", "--json", "-g"]
                            pnpm_res = self._run_command(pnpm_cmd, cwd=cmd_cwd, capture_output=True, stream_stdout=False)
                            pnpm_data = extract_json_from_output(pnpm_res.stdout)
                            if pnpm_data:
                                pnpm_entries = pnpm_data if isinstance(pnpm_data, list) else [pnpm_data]
                                for entry in pnpm_entries:
                                    if isinstance(entry, dict):
                                        deps = entry.get("dependencies", {})
                                        for name, info in deps.items():
                                            if isinstance(info, dict) and name.lower() in missing_targets:
                                                version = info.get("version", "")
                                                if version:
                                                    meta = {
                                                        "channel": detect_channel(version),
                                                        "channels_available": ["latest"],
                                                        "display_name": name,
                                                        "description": "",
                                                        "package_manager": "pnpm",
                                                    }
                                                    pkgs.append(Package(name=name, version=version, description=meta["description"], metadata=meta))
                        except Exception:
                            pass

            # Also try to check outdated for these specific packages to get latest_version
            outdated_cmd = [npm_path, "outdated", "--json"] + self.pkg_names
            if is_global:
                outdated_cmd.insert(2, "-g")
            if prefix_override:
                outdated_cmd.extend(["--prefix", prefix_override])
            
            outdated_res = self._run_command(outdated_cmd, cwd=cmd_cwd, capture_output=True, stream_stdout=False)
            out_output = (outdated_res.stdout or "").strip()
            if out_output:
                try:
                    out_data = json.loads(out_output)
                    for pkg in pkgs:
                        ch = pkg.metadata.get("channel", "latest")
                        info = out_data.get(pkg.name)
                        if info and isinstance(info, dict):
                            latest = str(info.get("latest") or "").strip()
                            # Only apply npm outdated's latest to packages in the 'latest' channel
                            if ch == "latest" and latest and is_newer_semver(latest, pkg.version):
                                pkg.latest_version = latest
                                pkg.has_update = True
                except json.JSONDecodeError:
                    pass

            self.packages_scanned.emit(self.env.path, pkgs, requested_names)
        except Exception as e:
            self._log(f"Partial Scan Error: {e}", "error")
        finally:
            self._flush_logs()

class NpmUpdateCheckWorker(BaseCmdWorker):
    updates_checked = Signal(Environment)

    def __init__(self, env: Environment, registry_url: Optional[str] = None, proxy_settings=None):
        super().__init__()
        self.env = env
        self.registry_url = registry_url
        self.proxy_settings = proxy_settings or {}
        
    def run(self):
        try:
            if not self.env.packages:
                return
            
            npm_path = NpmBaseHelper.find_npm()
            if not npm_path:
                return
                
            self._log(f"Checking updates for {self.env.name} from npm registry...", "system")
            is_global, cwd, prefix_override = NpmBaseHelper.resolve_env_command_context(self.env)

            outdated_cmd = [npm_path, "outdated", "--json"]
            if is_global:
                outdated_cmd.insert(2, "-g")
            if prefix_override:
                outdated_cmd.extend(["--prefix", prefix_override])
            if self.registry_url:
                outdated_cmd.extend(["--registry", self.registry_url])
            outdated_res = self._run_command(outdated_cmd, cwd=cwd, capture_output=True, stream_stdout=False)

            outdated_map = {}
            if outdated_res.stdout and outdated_res.stdout.strip():
                try:
                    parsed = json.loads(outdated_res.stdout)
                    if isinstance(parsed, dict):
                        outdated_map = parsed
                except json.JSONDecodeError:
                    self._log("Warning: failed to parse npm outdated JSON output.", "stderr")

            for pkg in self.env.packages:
                if pkg.metadata is None:
                    pkg.metadata = {}

                pkg.has_update = False
                pkg.latest_version = ""

                # 1. Fetch dist-tags: try fast HTTP first (same as config dialog), fallback to CLI
                data = fetch_npm_dist_tags(pkg.name, self.registry_url, self.proxy_settings)
                if not data and npm_path:
                    cmd = [npm_path, "view", pkg.name, "dist-tags", "--json"]
                    if self.registry_url:
                        cmd.extend(["--registry", self.registry_url])
                    res = self._run_command(cmd, capture_output=True, stream_stdout=False)
                    if res.returncode == 0 and res.stdout.strip():
                        try:
                            parsed_cli = json.loads(res.stdout)
                            if isinstance(parsed_cli, dict):
                                data = parsed_cli
                        except json.JSONDecodeError:
                            pass

                if isinstance(data, dict) and data:
                    pkg.metadata["channel_versions"] = data
                    pkg.metadata["channel_versions_loaded"] = True
                    discovered = list(data.keys())
                    others = sorted(c for c in discovered if c != "latest")
                    pkg.metadata["channels_available"] = (["latest"] if "latest" in discovered else []) + others

                    # Re-verify and correct current channel with real dist-tags
                    current_tag = detect_channel(pkg.version, dist_tags=data)
                    target_channel = pkg.metadata.get("channel", "latest")
                    if target_channel not in data:
                        target_channel = current_tag
                    elif target_channel == "latest" and current_tag != "latest":
                        target_channel = current_tag
                    pkg.metadata["channel"] = target_channel

                    # Strictly check updates ONLY within the target Tag
                    tag_target = data.get(target_channel)
                    if tag_target and is_newer_semver(tag_target, pkg.version):
                        pkg.latest_version = tag_target
                        pkg.has_update = True
                    else:
                        pkg.latest_version = ""
                        pkg.has_update = False
                else:
                    # Offline fallback: use npm outdated if package is on 'latest'
                    current_tag = detect_channel(pkg.version)
                    target_channel = pkg.metadata.get("channel") or current_tag
                    pkg.metadata["channel"] = target_channel
                    if target_channel == "latest":
                        outdated_info = outdated_map.get(pkg.name)
                        latest_candidate = ""
                        if isinstance(outdated_info, dict):
                            latest_candidate = str(outdated_info.get("latest") or outdated_info.get("wanted") or "").strip()
                        elif isinstance(outdated_info, str):
                            latest_candidate = outdated_info.strip()
                        if latest_candidate and is_newer_semver(latest_candidate, pkg.version):
                            pkg.latest_version = latest_candidate
                            pkg.has_update = True
                        
            updates_found = sum(1 for pkg in self.env.packages if pkg.has_update)
            if updates_found > 0:
                self._log(f"Found {updates_found} update(s) available in {self.env.name}.", "success")
            else:
                self._log(f"All packages in {self.env.name} are up to date.", "success")
                
        except Exception as e:
            self._log(f"Update Check Error: {e}", "error")
        finally:
            self.updates_checked.emit(self.env)
            self._flush_logs()


class NpmActionWorker(BaseCmdWorker):
    def __init__(self, env: Environment, action: str, pkg_name: str, channel: Optional[str] = None, registry_url: Optional[str] = None, proxy_settings=None):
        super().__init__()
        self.env = env
        self.action = action
        self.pkg_name = pkg_name
        self.channel = channel
        self.registry_url = registry_url
        self.proxy_settings = proxy_settings or {}

    def run(self):
        try:
            npm_path = NpmBaseHelper.find_npm()
            if not npm_path:
                self._log("npm not found", "error")
                return

            is_global, cwd, prefix_override = NpmBaseHelper.resolve_env_command_context(self.env)
            
            pkg_spec = self.pkg_name
            if self.channel and self.action in ["install", "update"]:
                if not has_explicit_tag(self.pkg_name):
                    pkg_spec = f"{self.pkg_name}@{self.channel}"

            if self.action == "uninstall":
                action_word = "Uninstalling"
                verb = "uninstall"
            else:
                action_word = "Installing" if self.action == "install" else "Updating"
                verb = "install"

            self._log(f"{action_word} {pkg_spec} in {self.env.name}...", "system")
            
            cmd = [npm_path, verb, pkg_spec, "--loglevel=http"]
            if is_global:
                cmd.insert(2, "-g")
            if prefix_override:
                cmd.extend(["--prefix", prefix_override])
            if self.registry_url and verb == "install":
                cmd.extend(["--registry", self.registry_url])

            self._run_command(cmd, cwd=cwd)
            
            if self.success:
                self._log(f"✓ {action_word} completed for {pkg_spec}", "success")
            else:
                self._log(f"✗ {action_word} failed for {pkg_spec}", "error")
                
        except Exception as e:
            self._log(f"Error during {self.action}: {e}", "error")
            self.success = False
        finally:
            self._flush_logs()


class NpmBatchUpdateWorker(BaseCmdWorker):
    """Worker to run `npm install pkg1@ch1 pkg2@ch2 ...` for multiple packages at once."""

    def __init__(self, env: Environment, pkg_specs: list, registry_url=None, proxy_settings=None):
        super().__init__()
        self.env = env
        self.pkg_specs = pkg_specs  # list of (name, channel)
        self.registry_url = registry_url
        self.proxy_settings = proxy_settings or {}

    def run(self):
        try:
            npm_path = NpmBaseHelper.find_npm()
            if not npm_path:
                self._log("npm not found", "error")
                self.success = False
                return

            is_global, cwd, prefix_override = NpmBaseHelper.resolve_env_command_context(self.env)

            install_specs = []
            names = []
            for name, channel in self.pkg_specs:
                names.append(name)
                if channel and channel != "latest" and not has_explicit_tag(name):
                    install_specs.append(f"{name}@{channel}")
                else:
                    install_specs.append(name)

            self._log(f"Batch updating {', '.join(names)} in {self.env.name}...", "system")

            cmd = [npm_path, "install"] + install_specs + ["--loglevel=http"]
            if is_global:
                cmd.insert(2, "-g")
            if prefix_override:
                cmd.extend(["--prefix", prefix_override])
            if self.registry_url:
                cmd.extend(["--registry", self.registry_url])

            self._run_command(cmd, cwd=cwd)

            if self.success:
                self._log(f"✓ Batch updated {len(self.pkg_specs)} packages in {self.env.name}", "success")
            else:
                self._log(f"✗ Batch update failed in {self.env.name}", "error")
        except Exception as e:
            self._log(f"Error during batch update: {e}", "error")
            self.success = False
        finally:
            self._flush_logs()


class NpmRuntimeUpdateWorker(BaseCmdWorker):
    """Worker to update Node.js runtime itself (not npm packages)."""

    progress_changed = Signal(int, int, int, float, float)  # step_idx, downloaded, total, speed, eta
    step_changed = Signal(int, str, int)  # step_idx, step_name, total_steps

    def __init__(self, env: Environment, use_nvm: bool = False):
        super().__init__()
        self.env = env
        self.use_nvm = use_nvm
        self.result_message = ""
        self.winget_failed = False
        self.target_version = ""

    def run(self):
        try:
            current_ver = self.env.runtime_version
            is_major = bool(getattr(self.env, "runtime_has_major_update", False))
            if is_major:
                cycle = parse_cycle("node", self.env.runtime_major_latest_version)
                target_ver = self.env.runtime_major_latest_version
            else:
                cycle = self.env.runtime_cycle or parse_cycle("node", current_ver)
                target_ver = self.env.runtime_latest_version
            self.target_version = target_ver or ""
            method = "nvm" if self.use_nvm else "winget"
            self._log(
                f"Updating Node.js runtime from {current_ver or 'unknown'}"
                + (f" to {target_ver}" if target_ver else "")
                + (f" (major upgrade)" if is_major else "")
                + f" via {method}"
                + f" (triggered by {self.env.name})...",
                "system",
            )

            if self.use_nvm:
                commands, reason = build_node_runtime_update_command_nvm(
                    cycle, target_version=target_ver
                )
            else:
                commands, reason = build_node_runtime_update_command(
                    cycle, is_major_upgrade=is_major
                )
            if not commands:
                self.success = False
                self.result_message = reason or "No runnable command for Node.js runtime update."
                self._log(self.result_message, "error")
                return

            total_steps = len(commands)
            for i, cmd in enumerate(commands):
                step_name = "Upgrade Node.js"
                if "nvm" in cmd:
                    if "install" in cmd:
                        step_name = "NVM Install"
                    elif "use" in cmd:
                        step_name = "NVM Use"
                elif "winget" in cmd:
                    step_name = "Winget Upgrade"
                
                self.step_changed.emit(i + 1, step_name, total_steps)
                self.progress_changed.emit(i + 1, 0, 0, 0.0, 0.0)

                result = self._run_command(cmd, capture_output=True)

                is_winget_cmd = os.path.basename(str(cmd[0])).lower() in {"winget", "winget.exe"}
                if is_winget_cmd and not self.success and "upgrade" in cmd:
                    combined_err = ((result.stdout or "") + "\n" + (result.stderr or "")).lower()
                    if "no installed package found" in combined_err:
                        self._log("No installed package tracked by winget. Retrying with winget install...", "system")
                        install_cmd = list(cmd)
                        install_cmd[install_cmd.index("upgrade")] = "install"
                        result = self._run_command(install_cmd, capture_output=True)

                if not self.success:
                    combined = ((result.stdout or "") + "\n" + (result.stderr or "")).lower()
                    if is_winget_cmd:
                        self.winget_failed = True
                        if "no installed package found" in combined:
                            reason = "No installed package found matching input criteria in winget"
                        elif "no package found" in combined:
                            reason = "Package not found in configured winget sources"
                        elif "failed when opening source" in combined or "0x8d15000f" in combined:
                            reason = "winget source unavailable"
                        else:
                            reason = "winget command failed"
                        self.result_message = f"winget update failed: {reason}."
                        self._log(f"✗ {self.result_message} — installer fallback available", "stderr")
                    else:
                        self.result_message = "Node.js runtime update command failed."
                        self._log(f"✗ {self.result_message}", "error")
                    return

            self.success = True
            self.result_message = "Node.js runtime update command completed."
            self._log(f"✓ {self.result_message}", "success")
        except Exception as exc:
            self.success = False
            self.result_message = f"Node.js runtime update error: {exc}"
            self._log(self.result_message, "error")
        finally:
            self._flush_logs()


class NpmManager(PackageManager):
    """
    Manages NPM global and project environments.
    """
    log_msg = Signal(str, str)          # text, tag
    log_batch = Signal(list)
    update_done = Signal(str, str, bool) # env_path, pkg_name, success
    batch_update_done = Signal(str, list, bool) # env_path, pkg_specs, success
    remove_done = Signal(str, str, bool) # env_path, pkg_name, success
    install_done = Signal(str, str, bool) # env_path, pkg_names, success
    updates_checked = Signal(Environment)
    specific_packages_scanned = Signal(str, list, list) # env_path, found_pkgs, requested_names
    runtime_update_done = Signal(str, bool, str, bool, str)
    # env_path, success, message, winget_failed, target_version

    def __init__(self, config_mgr):
        super().__init__()
        self.config_mgr = config_mgr
        self._active_workers = []
        self._load_envs()

    @staticmethod
    def _auto_env_identity_for_node_modules(path: str) -> tuple[str, str, list[str]]:
        """Build type/name/tags for auto-discovered standalone node_modules."""
        norm_path = os.path.normpath(path)
        norm_key = os.path.normcase(norm_path)
        appdata_modules = os.path.normcase(
            os.path.normpath(os.path.join(os.path.expandvars(r"%APPDATA%"), "npm", "node_modules"))
        ) if os.name == "nt" else ""

        tags = ["auto", "standalone-node_modules"]
        if appdata_modules and norm_key == appdata_modules:
            return "user_roaming_modules", "Roaming npm node_modules", tags + ["location:appdata"]

        parent_dir = os.path.dirname(norm_path)
        return "standalone_modules", f"node_modules @ {parent_dir}", tags + ["location:custom"]

    def _ensure_auto_npm_envs(self) -> bool:
        """Auto-register standalone user-level node_modules folders."""
        env_cfg = getattr(self.config_mgr.config, "npm_environments", None)
        if not isinstance(env_cfg, list):
            return False

        existing_keys = {
            os.path.normcase(os.path.normpath(str(e.get("path", ""))))
            for e in env_cfg
            if isinstance(e, dict)
        }
        changed = False

        for modules_path in NpmBaseHelper.discover_user_node_modules():
            key = os.path.normcase(os.path.normpath(modules_path))
            if key in existing_keys:
                continue

            env_type, env_name, tags = self._auto_env_identity_for_node_modules(modules_path)
            self.config_mgr.add_npm_env(
                path=modules_path,
                name=env_name,
                env_type=env_type,
                tags=tags,
                save=False,
            )
            existing_keys.add(key)
            changed = True

        return changed

    def _load_envs(self):
        old_envs = {os.path.normcase(os.path.normpath(e.path)): e for e in self.environments}
        self.environments.clear()
        
        # 1. auto-setup Global Environment ONCE on first run
        if not getattr(self.config_mgr.config, "npm_scanned_once", False):
            import shutil
            tags = []
            if shutil.which("npm") or shutil.which("npm.cmd"):
                tags.append("path")
            self.config_mgr.add_npm_env(path="global", name="Global Packages", env_type="global", tags=tags, save=False)
            self.config_mgr.config.npm_scanned_once = True
            self.config_mgr.save_config()

        auto_added = self._ensure_auto_npm_envs()
        if auto_added:
            self.config_mgr.save_config()
        
        # 2. loads from config
        if hasattr(self.config_mgr.config, "npm_environments"):
            for env_dict in self.config_mgr.config.npm_environments:
                path = os.path.normpath(env_dict.get("path"))
                name = env_dict.get("name", os.path.basename(path))
                
                key = os.path.normcase(path)
                
                env_type = env_dict.get("type", "project")
                tags = env_dict.get("tags", [])
                
                if key in old_envs:
                    env = old_envs[key]
                    env.path = path
                    env.name = name
                    env.type = env_type
                    env.tags = tags
                    self.environments.append(env)
                else:
                    self.environments.append(Environment(path=path, name=name, type=env_type, tags=tags))

    def reload_envs(self):
        self._load_envs()

    def scan_specific_packages(self, env: Environment, pkg_names: list[str]):
        """Runs a targeted background scan for specific packages."""
        if not env or not pkg_names:
            return
        worker = NpmPartialScanWorker(env, pkg_names, self.config_mgr)
        worker.packages_scanned.connect(self._on_partial_scan_done)
        worker.log_msg.connect(self.log_msg.emit)
        worker.log_batch.connect(self.log_batch.emit)
        self._active_workers.append(worker)
        worker.finished.connect(lambda: self._cleanup_worker(worker))
        worker.start()

    def _on_partial_scan_done(self, env_path: str, pkgs: list, requested_names: list):
        self.specific_packages_scanned.emit(env_path, pkgs, requested_names)

    def _cleanup_worker(self, worker):
        if worker in self._active_workers:
            self._active_workers.remove(worker)

    def _on_env_scanned(self, env: Environment):
        for i, e in enumerate(self.environments):
            if e.path == env.path:
                self.environments[i] = env
                break
        self.env_scanned.emit(env)

    def scan_environment(self, env: Environment):
        worker = NpmScanWorker(env, self.config_mgr)
        worker.env_scanned.connect(self._on_env_scanned)
        worker.log_msg.connect(self.log_msg)
        worker.log_batch.connect(self.log_batch)
        self._active_workers.append(worker)
        worker.finished.connect(lambda: self._active_workers.remove(worker) if worker in self._active_workers else None)
        worker.start()
        
    def check_updates(self, env: Environment):
        worker = NpmUpdateCheckWorker(
            env,
            registry_url=resolve_npm_registry_url(self.config_mgr),
            proxy_settings=getattr(self.config_mgr.config, "proxy_settings", {}) or {},
        )
        worker.updates_checked.connect(self._on_updates_checked)
        worker.log_msg.connect(self.log_msg)
        worker.log_batch.connect(self.log_batch)
        self._active_workers.append(worker)
        worker.finished.connect(lambda: self._active_workers.remove(worker) if worker in self._active_workers else None)
        worker.start()

    def _on_updates_checked(self, env: Environment):
        for i, e in enumerate(self.environments):
            if e.path == env.path:
                self.environments[i] = env
                break
        self.updates_checked.emit(env)

    def _should_use_pnpm(self) -> tuple[bool, str]:
        settings = getattr(self.config_mgr.config, "npm_settings", {}) or {}
        use_pnpm = bool(settings.get("use_pnpm", False))
        if not use_pnpm:
            return False, ""
        from core.utils import get_pnpm_path
        pnpm_path = get_pnpm_path(self.config_mgr)
        if pnpm_path and (pnpm_path != "pnpm" or shutil.which("pnpm") or shutil.which("pnpm.cmd") or shutil.which("pnpm.exe")):
            return True, pnpm_path
        return False, ""

    def build_update_command(self, env: Environment, pkg_names: list[str]) -> list[str]:
        use_pnpm, pnpm_path = self._should_use_pnpm()
        is_global, cwd, prefix_override = NpmBaseHelper.resolve_env_command_context(env)

        if not use_pnpm and is_global and env.packages:
            pnpm_count = 0
            for spec in pkg_names:
                clean = extract_npm_package_name(spec)
                matched = next((p for p in env.packages if p.name.lower() == clean.lower()), None)
                if matched and matched.metadata.get("package_manager") == "pnpm":
                    pnpm_count += 1
            if pnpm_count == len(pkg_names):
                candidate = NpmBaseHelper.find_pnpm(self.config_mgr)
                if candidate:
                    use_pnpm = True
                    pnpm_path = candidate

        if use_pnpm:
            cmd = [pnpm_path, "add"]
            if is_global:
                cmd.append("-g")
            if prefix_override:
                cmd.extend(["--dir", prefix_override])
            registry = resolve_npm_registry_url(self.config_mgr)
            if registry:
                cmd.extend(["--registry", registry])
            cmd.extend(pkg_names)
            return cmd

        npm_path = NpmBaseHelper.find_npm() or "npm"
        cmd = [npm_path, "install"]
        if is_global:
            cmd.insert(2, "-g")
        if prefix_override:
            cmd.extend(["--prefix", prefix_override])
        registry = resolve_npm_registry_url(self.config_mgr)
        if registry:
            cmd.extend(["--registry", registry])
        cmd.extend(pkg_names)
        return cmd

    def build_remove_command(self, env: Environment, pkg_names: list[str]) -> list[str]:
        use_pnpm, pnpm_path = self._should_use_pnpm()
        is_global, cwd, prefix_override = NpmBaseHelper.resolve_env_command_context(env)

        if not use_pnpm and is_global and env.packages:
            pnpm_count = 0
            for spec in pkg_names:
                clean = extract_npm_package_name(spec)
                matched = next((p for p in env.packages if p.name.lower() == clean.lower()), None)
                if matched and matched.metadata.get("package_manager") == "pnpm":
                    pnpm_count += 1
            if pnpm_count == len(pkg_names):
                candidate = NpmBaseHelper.find_pnpm(self.config_mgr)
                if candidate:
                    use_pnpm = True
                    pnpm_path = candidate

        if use_pnpm:
            cmd = [pnpm_path, "remove"]
            if is_global:
                cmd.append("-g")
            if prefix_override:
                cmd.extend(["--dir", prefix_override])
            cmd.extend(pkg_names)
            return cmd

        npm_path = NpmBaseHelper.find_npm() or "npm"
        cmd = [npm_path, "uninstall"]
        if is_global:
            cmd.insert(2, "-g")
        if prefix_override:
            cmd.extend(["--prefix", prefix_override])
        cmd.extend(pkg_names)
        return cmd

    def build_install_command(self, env: Environment, pkg_names: str, channel: str = "latest") -> list[str]:
        is_global, cwd, prefix_override = NpmBaseHelper.resolve_env_command_context(env)
        
        if not isinstance(channel, str):
            import logging
            logging.getLogger(__name__).warning(f"build_install_command received non-string channel: {channel}. Defaulting to 'latest'.")
            channel = "latest"

        specs = []
        if isinstance(pkg_names, list):
            names_to_process = pkg_names
        else:
            names_to_process = pkg_names.split()

        for p in names_to_process:
            if not has_explicit_tag(p):
                specs.append(f"{p}@{channel}")
            else:
                specs.append(p)

        use_pnpm, pnpm_path = self._should_use_pnpm()
        if use_pnpm:
            cmd = [pnpm_path, "add"]
            if is_global:
                cmd.append("-g")
            if prefix_override:
                cmd.extend(["--dir", prefix_override])
            registry = resolve_npm_registry_url(self.config_mgr)
            if registry:
                cmd.extend(["--registry", registry])
            cmd.extend(specs)
            return cmd

        npm_path = NpmBaseHelper.find_npm() or "npm"
        cmd = [npm_path, "install"]
        if is_global:
            cmd.insert(2, "-g")
        if prefix_override:
            cmd.extend(["--prefix", prefix_override])
        registry = resolve_npm_registry_url(self.config_mgr)
        if registry:
            cmd.extend(["--registry", registry])
        cmd.extend(specs)
        return cmd

    def update_runtime(self, env: Environment, use_nvm: bool = False) -> NpmRuntimeUpdateWorker:
        worker = NpmRuntimeUpdateWorker(env, use_nvm=use_nvm)
        worker.log_msg.connect(self.log_msg)
        worker.log_batch.connect(self.log_batch)
        self._active_workers.append(worker)
        def on_finished():
            if worker in self._active_workers:
                self._active_workers.remove(worker)
            self.runtime_update_done.emit(
                env.path, worker.success, worker.result_message,
                worker.winget_failed, worker.target_version,
            )

        worker.finished.connect(on_finished)
        worker.start()
        return worker
