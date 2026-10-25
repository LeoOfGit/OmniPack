"""
OmniPack De-elevation Runner
Allows elevated Administrator processes to spawn child commands under
the standard user (Medium Integrity) security context.
"""
import ctypes
from ctypes import wintypes
import os
import subprocess
import sys

# Win32 Constants
TOKEN_QUERY = 0x0008
TOKEN_DUPLICATE = 0x0002
TOKEN_ASSIGN_PRIMARY = 0x0080
TokenLinkedToken = 19
SecurityImpersonation = 2
TokenPrimary = 1
STARTF_USESTDHANDLES = 0x00000100
STD_INPUT_HANDLE = -10
STD_OUTPUT_HANDLE = -11
STD_ERROR_HANDLE = -12
INFINITE = 0xFFFFFFFF
PROCESS_QUERY_INFORMATION = 0x0400


class TOKEN_LINKED_TOKEN(ctypes.Structure):
    _fields_ = [("LinkedToken", wintypes.HANDLE)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_char_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


def _init_win32():
    if os.name != "nt":
        return None, None
    k32 = ctypes.windll.kernel32
    adv = ctypes.windll.advapi32

    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.GetStdHandle.argtypes = [wintypes.DWORD]
    k32.GetStdHandle.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL

    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.OpenProcessToken.restype = wintypes.BOOL
    adv.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    adv.GetTokenInformation.restype = wintypes.BOOL
    adv.DuplicateTokenEx.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    adv.DuplicateTokenEx.restype = wintypes.BOOL
    adv.CreateProcessWithTokenW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.LPCWSTR,
        ctypes.POINTER(STARTUPINFOW),
        ctypes.POINTER(PROCESS_INFORMATION),
    ]
    adv.CreateProcessWithTokenW.restype = wintypes.BOOL
    return k32, adv


def get_unelevated_token():
    """Retrieve non-elevated (Medium Integrity) token for the current user session."""
    if os.name != "nt":
        return None
    k32, adv = _init_win32()

    # 1. Try TokenLinkedToken from current process token (standard UAC split token)
    h_proc = k32.GetCurrentProcess()
    h_token = wintypes.HANDLE()
    if adv.OpenProcessToken(h_proc, TOKEN_QUERY | TOKEN_DUPLICATE, ctypes.byref(h_token)):
        try:
            linked = TOKEN_LINKED_TOKEN()
            ret_len = wintypes.DWORD()
            if adv.GetTokenInformation(
                h_token,
                TokenLinkedToken,
                ctypes.byref(linked),
                ctypes.sizeof(linked),
                ctypes.byref(ret_len),
            ):
                if linked.LinkedToken:
                    h_primary = wintypes.HANDLE()
                    if adv.DuplicateTokenEx(
                        linked.LinkedToken,
                        0x02000000,  # MAXIMUM_ALLOWED
                        None,
                        SecurityImpersonation,
                        TokenPrimary,
                        ctypes.byref(h_primary),
                    ):
                        k32.CloseHandle(linked.LinkedToken)
                        return h_primary
                    return linked.LinkedToken
        finally:
            k32.CloseHandle(h_token)

    # 2. Fallback: Try explorer.exe shell token
    try:
        user32 = ctypes.windll.user32
        user32.GetShellWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        hwnd = user32.GetShellWindow()
        if hwnd:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                h_expl = k32.OpenProcess(PROCESS_QUERY_INFORMATION, False, pid.value)
                if h_expl:
                    expl_tok = wintypes.HANDLE()
                    try:
                        if adv.OpenProcessToken(
                            h_expl,
                            TOKEN_QUERY | TOKEN_DUPLICATE | TOKEN_ASSIGN_PRIMARY,
                            ctypes.byref(expl_tok),
                        ):
                            h_dup = wintypes.HANDLE()
                            if adv.DuplicateTokenEx(
                                expl_tok,
                                0x02000000,
                                None,
                                SecurityImpersonation,
                                TokenPrimary,
                                ctypes.byref(h_dup),
                            ):
                                return h_dup
                    finally:
                        if expl_tok:
                            k32.CloseHandle(expl_tok)
                        k32.CloseHandle(h_expl)
    except Exception:
        pass

    return None


def execute_unelevated(cmd_args: list[str]) -> int:
    """Run command with unelevated token, falling back to direct subprocess."""
    if not cmd_args:
        return 0
    if os.name != "nt":
        return subprocess.run(cmd_args).returncode

    token = get_unelevated_token()
    if token:
        k32, adv = _init_win32()
        cmd_str = subprocess.list2cmdline(cmd_args)
        buf = ctypes.create_unicode_buffer(cmd_str)
        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(STARTUPINFOW)
        si.dwFlags = STARTF_USESTDHANDLES
        si.hStdInput = k32.GetStdHandle(STD_INPUT_HANDLE)
        si.hStdOutput = k32.GetStdHandle(STD_OUTPUT_HANDLE)
        si.hStdError = k32.GetStdHandle(STD_ERROR_HANDLE)
        pi = PROCESS_INFORMATION()

        ok = adv.CreateProcessWithTokenW(
            token,
            0,
            None,
            buf,
            0,
            None,
            None,
            ctypes.byref(si),
            ctypes.byref(pi),
        )
        k32.CloseHandle(token)
        if ok:
            k32.WaitForSingleObject(pi.hProcess, INFINITE)
            code = wintypes.DWORD()
            k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
            k32.CloseHandle(pi.hThread)
            k32.CloseHandle(pi.hProcess)
            return code.value

    # Fallback to direct subprocess execution
    res = subprocess.run(cmd_args)
    return res.returncode


def get_de_elevate_command_prefix() -> list[str]:
    """Return prefix list to run a command unelevated through OmniPack."""
    if getattr(sys, "frozen", False):
        exe_path = sys.executable
        if sys.argv and sys.argv[0]:
            candidate = os.path.abspath(sys.argv[0])
            if os.path.isfile(candidate) and candidate.lower().endswith(".exe"):
                exe_path = candidate
        return [exe_path, "--de-elevate"]
    return [sys.executable, "-m", "core.de_elevate"]


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(execute_unelevated(sys.argv[1:]))
    else:
        print("Usage: python -m core.de_elevate <command> [args...]")
