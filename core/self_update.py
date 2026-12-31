import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import uuid


def _start_windows_update(
    commands: list[dict], relaunch_command: list[str], working_directory: str
) -> str:
    script_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "scripts", "self_update.ps1")
    )
    if not os.path.isfile(script_path):
        raise FileNotFoundError(f"Self-update script not found: {script_path}")

    powershell = os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"),
        "System32",
        "WindowsPowerShell",
        "v1.0",
        "powershell.exe",
    )
    if not os.path.isfile(powershell):
        raise FileNotFoundError(f"Windows PowerShell not found: {powershell}")

    task = {
        "parent_pid": os.getpid(),
        "commands": commands,
        "relaunch_command": relaunch_command,
        "working_directory": os.path.abspath(working_directory),
    }

    fd, task_path = tempfile.mkstemp(prefix="omnipack-self-update-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as task_file:
            json.dump(task, task_file, ensure_ascii=True)
        subprocess.Popen(
            [
                powershell,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-WindowStyle",
                "Hidden",
                "-File",
                script_path,
                "-TaskPath",
                task_path,
            ],
            cwd=working_directory,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        try:
            os.unlink(task_path)
        except OSError:
            pass
        raise

    return task_path


def render_posix_update_script(
    commands: list[dict],
    relaunch_command: list[str],
    parent_pid: int,
    log_path: str,
) -> str:
    """Render a shell script with every task argument quoted as a literal."""
    template_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "scripts", "self_update.sh")
    )
    with open(template_path, encoding="utf-8") as template_file:
        template = template_file.read()

    command_lines = []
    for step in commands:
        argv = [str(arg) for arg in step.get("argv", [])]
        if not argv or not argv[0]:
            raise ValueError("An update command is empty.")
        command = " ".join(shlex.quote(arg) for arg in argv)
        if step.get("continue_on_error", False):
            command_lines.append(
                f"if {command}; then\n"
                "    printf '%s\\n' 'Update command completed.'\n"
                "else\n"
                "    status=$?\n"
                "    printf 'Optional update command failed with exit code %s; continuing.\\n' \"$status\"\n"
                "fi"
            )
        else:
            command_lines.append(
                f"if {command}; then\n"
                "    printf '%s\\n' 'Update command completed.'\n"
                "else\n"
                "    status=$?\n"
                "    printf 'Update command failed with exit code %s.\\n' \"$status\"\n"
                "    if command -v open >/dev/null 2>&1; then\n"
                "        open \"$log_path\" >/dev/null 2>&1 || true\n"
                "    elif command -v xdg-open >/dev/null 2>&1; then\n"
                "        xdg-open \"$log_path\" >/dev/null 2>&1 || true\n"
                "    fi\n"
                "    exit \"$status\"\n"
                "fi"
            )

    if not relaunch_command or not relaunch_command[0]:
        raise ValueError("The OmniPack restart command is empty.")
    restart = " ".join(shlex.quote(str(arg)) for arg in relaunch_command)

    replacements = {
        "PARENT_PID": str(int(parent_pid)),
        "LOG_PATH": shlex.quote(log_path),
        "UPDATE_COMMANDS": "\n".join(command_lines),
        "RESTART_EXECUTABLE": shlex.quote(str(relaunch_command[0])),
        "RESTART_COMMAND": restart,
    }
    return re.sub(
        r"__OMNIPACK_([A-Z_]+)__",
        lambda match: replacements[match.group(1)],
        template,
    )


def _start_posix_update(
    commands: list[dict], relaunch_command: list[str], working_directory: str
) -> str:
    log_path = os.path.join(
        tempfile.gettempdir(),
        f"OmniPack-self-update-{uuid.uuid4().hex}.log",
    )
    script = render_posix_update_script(commands, relaunch_command, os.getpid(), log_path)
    fd, task_path = tempfile.mkstemp(prefix="omnipack-self-update-", suffix=".sh")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as task_file:
            task_file.write(script)
        subprocess.Popen(
            ["/bin/sh", task_path],
            cwd=working_directory,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        try:
            os.unlink(task_path)
        except OSError:
            pass
        raise

    return task_path


def start_self_update(
    commands: list[dict], relaunch_command: list[str], working_directory: str
) -> str:
    """Start a platform-native updater and return its task file path."""
    if os.name == "nt":
        return _start_windows_update(commands, relaunch_command, working_directory)
    if os.name == "posix":
        return _start_posix_update(commands, relaunch_command, working_directory)
    raise OSError(f"Deferred self-updates are not supported on {os.name}.")


def build_relaunch_command() -> list[str]:
    """Return the current source-run invocation for restarting OmniPack."""
    if not sys.argv or not sys.argv[0]:
        raise RuntimeError("Cannot determine the OmniPack entry point for restart.")

    entry_point = os.path.abspath(sys.argv[0])
    if not os.path.isfile(entry_point):
        raise FileNotFoundError(f"OmniPack entry point not found: {entry_point}")
    return [sys.executable, entry_point, *sys.argv[1:]]
