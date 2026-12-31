"""Shell detection helpers for the built-in terminal."""

import shutil


def detect_windows_shell() -> str:
    """Return the best available Windows shell: pwsh > powershell > cmd."""
    for name in ("pwsh", "powershell"):
        found = shutil.which(name)
        if found:
            return found
    return "cmd.exe"
