import argparse
import re
import shutil
import sys
from email.parser import Parser
from pathlib import Path


def _canonicalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def _numeric_version(version: str) -> tuple[int, ...] | None:
    if not re.fullmatch(r"\d+(?:\.\d+)*", version):
        return None
    return tuple(int(part) for part in version.split("."))


def cleanup_stale_metadata(site_packages: Path, package_targets: list[str]) -> list[Path]:
    if not site_packages.is_dir():
        raise FileNotFoundError(f"site-packages directory not found: {site_packages}")

    expected_versions = {}
    for target in package_targets:
        name, separator, version = target.partition("==")
        if not separator or not name.strip() or not version.strip():
            raise ValueError(f"Invalid package target: {target!r}")
        expected_versions[_canonicalize(name)] = version.strip()

    distributions = {}
    for dist_info in site_packages.iterdir():
        if not dist_info.name.endswith(".dist-info") or dist_info.is_symlink() or not dist_info.is_dir():
            continue
        metadata_path = dist_info / "METADATA"
        if not metadata_path.is_file():
            continue
        metadata = Parser().parsestr(metadata_path.read_text(encoding="utf-8", errors="replace"))
        name = metadata.get("Name")
        version = metadata.get("Version")
        if name and version and _canonicalize(name) in expected_versions:
            distributions.setdefault(_canonicalize(name), []).append((dist_info, version))

    removed = []
    for name, expected_version in expected_versions.items():
        expected_numeric = _numeric_version(expected_version)
        entries = distributions.get(name, [])
        has_installed_target = any(
            version == expected_version and (dist_info / "RECORD").is_file()
            for dist_info, version in entries
        )
        if not has_installed_target:
            continue

        for dist_info, version in entries:
            if version == expected_version or (dist_info / "RECORD").exists():
                continue
            stale_numeric = _numeric_version(version)
            if expected_numeric is None or stale_numeric is None:
                continue
            width = max(len(expected_numeric), len(stale_numeric))
            if stale_numeric + (0,) * (width - len(stale_numeric)) >= (
                expected_numeric + (0,) * (width - len(expected_numeric))
            ):
                continue
            shutil.rmtree(dist_info)
            removed.append(dist_info)
            print(f"Removed stale metadata without RECORD: {dist_info}")

    if not removed:
        print("No stale duplicate distribution metadata found.")
    return removed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("site_packages", type=Path)
    parser.add_argument("package_targets", nargs="+")
    args = parser.parse_args()

    cleanup_stale_metadata(args.site_packages, args.package_targets)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Metadata cleanup failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
