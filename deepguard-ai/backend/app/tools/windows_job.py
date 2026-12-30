"""Windows limits for a tool process, through a job object.

The job ends the process when the backend ends, allows only one process, and limits
its memory. It does not limit which files or servers are reachable.
"""

import ctypes
import logging
import subprocess
import time
from ctypes import wintypes
from typing import ClassVar

from app.tools.contract import ToolSpec

_ACTIVE_PROCESS = 0x0008
_PROCESS_MEMORY = 0x0100
_DIE_ON_UNHANDLED_EXCEPTION = 0x0400
_KILL_ON_JOB_CLOSE = 0x2000
_EXTENDED_LIMITS = 9
_NO_WINDOW = 0x08000000
_PROCESS_IDS = 3
_SYNCHRONIZE = 0x00100000
_END_SECONDS = 10

logger = logging.getLogger(__name__)


class _Basic(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
    ]


class _Extended(ctypes.Structure):
    _fields_ = [
        ("Basic", _Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _ProcessIds(ctypes.Structure):
    _fields_ = [("Assigned", wintypes.DWORD), ("Listed", wintypes.DWORD), ("Ids", ctypes.c_size_t * 64)]


def _load_kernel32():
    """Only when it is used, so that the module can be imported on every system."""
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    dll.CreateJobObjectW.restype = wintypes.HANDLE
    dll.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    dll.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    dll.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    dll.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    dll.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    dll.OpenProcess.restype = wintypes.HANDLE
    dll.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    dll.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    dll.CloseHandle.argtypes = [wintypes.HANDLE]
    return dll


class WindowsJob:
    popen_options: ClassVar[dict] = {"creationflags": _NO_WINDOW}

    def __init__(self, process: subprocess.Popen, spec: ToolSpec) -> None:
        self._api = _load_kernel32()
        self._job = self._api.CreateJobObjectW(None, None)
        if not self._job:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = _Extended()
        limits.Basic.LimitFlags = (_ACTIVE_PROCESS | _PROCESS_MEMORY | _DIE_ON_UNHANDLED_EXCEPTION
                                   | _KILL_ON_JOB_CLOSE)
        limits.Basic.ActiveProcessLimit = 1
        limits.ProcessMemoryLimit = spec.memory_mb * 1024 * 1024
        if not (
            self._api.SetInformationJobObject(self._job, _EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits))
            and self._api.AssignProcessToJobObject(self._job, int(process._handle))
        ):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error  # without limits the tool must not run

    def _open_members(self) -> list[int]:
        """Handles of all processes in the job. A handle stays valid when its process ends."""
        ids = _ProcessIds()
        self._api.QueryInformationJobObject(self._job, _PROCESS_IDS, ctypes.byref(ids), ctypes.sizeof(ids), None)
        handles = (self._api.OpenProcess(_SYNCHRONIZE, False, pid) for pid in ids.Ids[:ids.Listed])
        return [h for h in handles if h]

    def close(self) -> None:
        """End every process in the job, and wait until they have ended.

        TerminateJobObject only starts that: a process can live on for a moment, with
        its files still open.
        """
        if not self._job:
            return
        members = self._open_members()
        self._api.TerminateJobObject(self._job, 1)
        members += self._open_members()  # any that was started in between
        self._api.CloseHandle(self._job)
        self._job = None
        deadline = time.monotonic() + _END_SECONDS
        for handle in members:
            left = max(0, int((deadline - time.monotonic()) * 1000))
            if self._api.WaitForSingleObject(handle, left) != 0:
                logger.error("A process of a tool could not be ended")
            self._api.CloseHandle(handle)
