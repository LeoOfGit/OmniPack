import shlex
import subprocess
import os
import tempfile

class ShellCommandRenderer:
    @staticmethod
    def render(cmd_list: list[str], shell_name: str = "cmd.exe") -> str:
        """
        Renders a list of command arguments into a shell-safe string.
        """
        if not cmd_list:
            return ""

        shell_lower = os.path.basename(shell_name).lower()
        is_pwsh = "powershell" in shell_lower or "pwsh" in shell_lower
        is_posix = shell_lower in {"sh", "bash", "zsh", "fish", "dash"}

        if is_pwsh:
            return ShellCommandRenderer._render_pwsh(cmd_list)
        elif is_posix:
            return ShellCommandRenderer._render_posix(cmd_list)
        else:
            return ShellCommandRenderer._render_cmd(cmd_list)

    @staticmethod
    def _render_cmd(cmd_list: list[str]) -> str:
        if cmd_list and str(cmd_list[0]).lower() == "start":
            # cmd.exe internal 'start' syntax: start ["title"] [/wait] [options] <exe> [args...]
            # subprocess.list2cmdline escapes '""' to '\"\"' which breaks start's title parsing!
            # We preserve literal '""' as the empty title.
            parts = []
            for arg in cmd_list:
                s_arg = str(arg)
                if s_arg == '""':
                    parts.append('""')
                else:
                    parts.append(subprocess.list2cmdline([s_arg]))
            return " ".join(parts)
        return subprocess.list2cmdline(cmd_list)

    @staticmethod
    def _render_posix(cmd_list: list[str]) -> str:
        if cmd_list and str(cmd_list[0]).lower() == "start":
            # Strip Windows 'start "" /wait' wrapper on POSIX
            filtered = [
                str(a) for a in cmd_list[1:]
                if str(a).lower() not in {'""', '/wait', '-wait'}
            ]
            if filtered:
                return " ".join(shlex.quote(str(arg)) for arg in filtered)
        return " ".join(shlex.quote(str(arg)) for arg in cmd_list)

    @staticmethod
    def _render_pwsh(cmd_list: list[str]) -> str:
        if cmd_list and str(cmd_list[0]).lower() == "start":
            # Translate 'start "" /wait exe args...' to PowerShell 'Start-Process -FilePath exe -ArgumentList @(...) -Wait'
            sub_args = [
                str(a) for a in cmd_list[1:]
                if str(a).lower() not in {'""', '/wait', '-wait'}
            ]
            if sub_args:
                target_exe = sub_args[0]
                remaining_args = sub_args[1:]
                exe_quoted = ShellCommandRenderer._pwsh_quote(target_exe)
                if remaining_args:
                    arg_elements = ", ".join(ShellCommandRenderer._pwsh_quote(a) for a in remaining_args)
                    return f"Start-Process -FilePath {exe_quoted} -ArgumentList @({arg_elements}) -Wait"
                return f"Start-Process -FilePath {exe_quoted} -Wait"

        # PowerShell renderer should safely quote each argument instead of using --%
        exe = str(cmd_list[0])
        exe_quoted = ShellCommandRenderer._pwsh_quote(exe)
        
        if len(cmd_list) == 1:
            return f"& {exe_quoted}"
            
        args_str = " ".join(ShellCommandRenderer._pwsh_quote(str(arg)) for arg in cmd_list[1:])
        return f"& {exe_quoted} {args_str}"

    @staticmethod
    def _pwsh_quote(text: str) -> str:
        if not text:
            return "''"
        if "'" not in text:
            return f"'{text}'"
        
        # If it has single quotes, we use double quotes
        escaped = text.replace('`', '``').replace('"', '`"').replace('$', '`$')
        return f'"{escaped}"'

    @staticmethod
    def append_marker(cmd_str: str, marker: str, shell_name: str = "cmd.exe", include_exit_code: bool = True) -> str:
        shell_lower = os.path.basename(shell_name).lower()
        is_pwsh = "powershell" in shell_lower or "pwsh" in shell_lower
        is_posix = shell_lower in {"sh", "bash", "zsh", "fish", "dash"}
        
        temp_dir = tempfile.gettempdir()
        if is_pwsh or shell_name.lower() == "cmd.exe":
            marker_file = os.path.join(temp_dir, f"{marker}.done").replace('/', '\\')
        else:
            marker_file = os.path.join(temp_dir, f"{marker}.done").replace('\\', '/')

        if is_pwsh:
            if include_exit_code:
                return f"{cmd_str} ; $LASTEXITCODE | Out-File -FilePath '{marker_file}' -Encoding ascii"
            return f"{cmd_str} ; '0' | Out-File -FilePath '{marker_file}' -Encoding ascii"
        elif is_posix:
            if include_exit_code:
                return f"{cmd_str} ; echo $? > '{marker_file}'"
            return f"{cmd_str} ; echo 0 > '{marker_file}'"
        else:
            # cmd.exe
            if include_exit_code:
                return f"{cmd_str}\necho %ERRORLEVEL% > \"{marker_file}\""
            return f"{cmd_str}\necho 0 > \"{marker_file}\""

    @staticmethod
    def write_rendered_command(terminal, cmd_str: str) -> None:
        """Write a rendered command to a terminal handling multi-line sequences."""
        for part in cmd_str.splitlines():
            terminal.write(f"{part}\r")
