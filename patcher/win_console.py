"""Give explicit CLI calls a console without opening one for the GUI."""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes


class ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", wintypes.WPARAM),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * wintypes.MAX_PATH),
    ]


def parent_of(kernel, pid: int) -> int | None:
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    first, next_entry = kernel.Process32FirstW, kernel.Process32NextW
    for read in (first, next_entry):
        read.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
        read.restype = wintypes.BOOL

    snapshot = kernel.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if snapshot == ctypes.c_void_p(-1).value:
        return None
    try:
        entry = ProcessEntry(dwSize=ctypes.sizeof(ProcessEntry))
        found = first(snapshot, ctypes.byref(entry))
        while found:
            if entry.th32ProcessID == pid:
                return entry.th32ParentProcessID or None
            found = next_entry(snapshot, ctypes.byref(entry))
        return None
    finally:
        kernel.CloseHandle(snapshot)


def open_console(*, allocate: bool = False) -> None:
    # Preserve stdout/stderr supplied by a parent through pipes or files.
    if sys.stdout is not None and sys.stderr is not None:
        return

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.AttachConsole.argtypes = [wintypes.DWORD]
    kernel.AttachConsole.restype = wintypes.BOOL

    def attach(pid: int) -> bool:
        return bool(kernel.AttachConsole(pid)) or ctypes.get_last_error() == 5  # Already attached.

    attached = attach(-1)  # ATTACH_PARENT_PROCESS
    if not attached:
        # PyInstaller's one-file parent may be the unattached bootloader.
        launcher_parent = parent_of(kernel, os.getppid())
        attached = bool(launcher_parent and attach(launcher_parent))
    if not attached and allocate:
        attached = kernel.AllocConsole()
    if not attached:
        return

    if sys.stdin is None:
        sys.stdin = open("CONIN$", "r", encoding="utf-8", errors="replace")
    if sys.stdout is None:
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
    if sys.stderr is None:
        sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
