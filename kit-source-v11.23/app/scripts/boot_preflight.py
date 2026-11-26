"""Local V1 startup checks and Windows process ownership primitives.

A port or heartbeat is not a process identity. The owner holds a machine-wide
mutex, and creates each Python role directly inside a non-inheritable Windows
Job with KILL_ON_JOB_CLOSE. No PID, name, window title or saved JSON can select
anything to terminate. Requires Windows 10+; never fall back to detached spawn.
"""
from __future__ import annotations

import ctypes as C
from contextlib import contextmanager
from ctypes import wintypes as W
import os
from pathlib import Path
import socket
import subprocess
import time

PROCESS_MODEL = "khattri-windows-owned-job-v1"
NAMESPACE = r"Global\KhattriSupremeV1"
OWNER_MUTEX = NAMESPACE + ".Runner"
ROLE_NAMES = (
    "worker", "integrity", "rollback", "inventory", "KHATTRI-KEEP-AWAKE", "KHATTRI-DRIVE-MIRROR",
    "KHATTRI-NIGHTLY-STATUS", "KHATTRI-SCHEDULER", "KHATTRI-AUTO-UPDATER",
)
WAIT_OBJECT_0 = 0
WAIT_ABANDONED = 0x80
WAIT_TIMEOUT = 0x102
ERROR_ALREADY_EXISTS = 183
ERROR_INSUFFICIENT_BUFFER = 122
ERROR_FILE_NOT_FOUND = 2
JOB_OBJECT_QUERY = 0x4
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_BASIC_ACCOUNTING = 1
JOB_OBJECT_EXTENDED_LIMIT = 9
PROC_THREAD_ATTRIBUTE_JOB_LIST = 0x0002000D
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_NO_WINDOW = 0x08000000


class _BasicLimits(C.Structure):
    _fields_ = [("PerProcessUserTimeLimit", C.c_int64), ("PerJobUserTimeLimit", C.c_int64),
                ("LimitFlags", W.DWORD), ("MinimumWorkingSetSize", C.c_size_t),
                ("MaximumWorkingSetSize", C.c_size_t), ("ActiveProcessLimit", W.DWORD),
                ("Affinity", C.c_size_t), ("PriorityClass", W.DWORD), ("SchedulingClass", W.DWORD)]


class _ExtendedLimits(C.Structure):
    _fields_ = [("BasicLimitInformation", _BasicLimits), ("IoInfo", C.c_uint64 * 6),
                ("ProcessMemoryLimit", C.c_size_t), ("JobMemoryLimit", C.c_size_t),
                ("PeakProcessMemoryUsed", C.c_size_t), ("PeakJobMemoryUsed", C.c_size_t)]


class _Accounting(C.Structure):
    _fields_ = [("Times", C.c_int64 * 4), ("TotalPageFaultCount", W.DWORD),
                ("TotalProcesses", W.DWORD), ("ActiveProcesses", W.DWORD),
                ("TotalTerminatedProcesses", W.DWORD)]


class _StartupInfo(C.Structure):
    _fields_ = [("cb", W.DWORD), ("lpReserved", W.LPWSTR), ("lpDesktop", W.LPWSTR),
                ("lpTitle", W.LPWSTR), ("dwX", W.DWORD), ("dwY", W.DWORD),
                ("dwXSize", W.DWORD), ("dwYSize", W.DWORD), ("dwXCountChars", W.DWORD),
                ("dwYCountChars", W.DWORD), ("dwFillAttribute", W.DWORD), ("dwFlags", W.DWORD),
                ("wShowWindow", W.WORD), ("cbReserved2", W.WORD), ("lpReserved2", C.c_void_p),
                ("hStdInput", W.HANDLE), ("hStdOutput", W.HANDLE), ("hStdError", W.HANDLE)]


class _StartupInfoEx(C.Structure):
    _fields_ = [("StartupInfo", _StartupInfo), ("lpAttributeList", C.c_void_p)]


class _ProcessInfo(C.Structure):
    _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE),
                ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]


def _kernel():
    # Explicit HANDLE/SIZE_T signatures matter on both 32-bit and 64-bit Python.
    k = C.WinDLL("kernel32", use_last_error=True)
    h, d, p, b, sz = W.HANDLE, W.DWORD, C.c_void_p, W.BOOL, C.c_size_t
    specs = {
        "CreateMutexW": (h, p, b, W.LPCWSTR), "ReleaseMutex": (b, h),
        "CreateJobObjectW": (h, p, W.LPCWSTR), "OpenJobObjectW": (h, d, b, W.LPCWSTR),
        "SetInformationJobObject": (b, h, C.c_int, p, d),
        "QueryInformationJobObject": (b, h, C.c_int, p, d, p),
        "TerminateJobObject": (b, h, W.UINT), "IsProcessInJob": (b, h, h, C.POINTER(b)),
        "GetCurrentProcess": (h,), "OpenProcess": (h, d, b, d), "CloseHandle": (b, h),
        "WaitForSingleObject": (d, h, d), "GetExitCodeProcess": (b, h, C.POINTER(d)),
        "InitializeProcThreadAttributeList": (b, p, d, d, C.POINTER(sz)),
        "UpdateProcThreadAttribute": (b, p, d, sz, p, sz, p, p),
        "DeleteProcThreadAttributeList": (None, p),
        "CreateProcessW": (b, W.LPCWSTR, W.LPWSTR, p, p, b, d, p, W.LPCWSTR,
                           C.POINTER(_StartupInfoEx), C.POINTER(_ProcessInfo)),
        "GetSystemDirectoryW": (W.UINT, W.LPWSTR, W.UINT),
    }
    for name, (restype, *argtypes) in specs.items():
        func = getattr(k, name)
        func.restype, func.argtypes = restype, argtypes
    return k


def _checked(value):
    if not value:
        raise C.WinError(C.get_last_error())
    return value


@contextmanager
def owner_lease(*, kernel=None, name=OWNER_MUTEX):
    """Hold the mutex across boot, children, backoff, and drained shutdown."""
    k = kernel if kernel is not None else _kernel()
    handle = _checked(k.CreateMutexW(None, False, name))
    acquired = False
    try:
        state = k.WaitForSingleObject(handle, 0)
        acquired = state in (WAIT_OBJECT_0, WAIT_ABANDONED)
        if not acquired and state != WAIT_TIMEOUT:
            _checked(False)
        yield acquired
    finally:
        try:
            if acquired:
                _checked(k.ReleaseMutex(handle))
        finally:
            k.CloseHandle(handle)


def _job_name(role, namespace):
    return namespace + ".Job." + role


def prior_job_exists(*, kernel=None, namespace=NAMESPACE) -> bool:
    """Do not adopt or terminate a pre-existing named job we didn't create."""
    k = kernel if kernel is not None else _kernel()
    for role in ROLE_NAMES:
        handle = k.OpenJobObjectW(JOB_OBJECT_QUERY, False, _job_name(role, namespace))
        if handle:
            k.CloseHandle(handle)
            return True
        if C.get_last_error() != ERROR_FILE_NOT_FOUND:
            _checked(False)  # denied/unknown is not proof of absence
    return False


def in_owned_job(*roles: str) -> bool:
    """Entry gate for packaged Windows scripts, not an env var or PID test."""
    try:
        k = _kernel()
        for role in roles:
            if role not in ROLE_NAMES:
                continue
            handle = k.OpenJobObjectW(JOB_OBJECT_QUERY, False, _job_name(role, NAMESPACE))
            if handle:
                try:
                    member = W.BOOL()
                    if k.IsProcessInJob(k.GetCurrentProcess(), handle, C.byref(member)) and member.value:
                        return True
                finally:
                    k.CloseHandle(handle)
    except (AttributeError, OSError):
        pass
    print("V1_ROLE_HOLD reason=not_in_supervisor_job", flush=True)
    return False


def owned_jobs_running(pids: dict[str, int], *, kernel=None, namespace=NAMESPACE) -> bool:
    """Query only the reported processes and exact named Jobs; never adopt or stop them."""
    if (not pids or any(role not in ROLE_NAMES or type(pid) is not int or not 0 < pid <= 0xffffffff
                        for role, pid in pids.items()) or len(set(pids.values())) != len(pids)):
        return False
    try:
        k = kernel if kernel is not None else _kernel()
        for role, pid in pids.items():
            process = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
            if not process:
                return False
            try:
                if k.WaitForSingleObject(process, 0) != WAIT_TIMEOUT:
                    return False
                job = k.OpenJobObjectW(JOB_OBJECT_QUERY, False, _job_name(role, namespace))
                if not job:
                    return False
                try:
                    member = W.BOOL()
                    if not k.IsProcessInJob(process, job, C.byref(member)) or not member.value:
                        return False
                finally:
                    k.CloseHandle(job)
                # An exit during the query, even after a positive membership
                # result, is not a live process. Release the Job before rechecking.
                if k.WaitForSingleObject(process, 0) != WAIT_TIMEOUT:
                    return False
            finally:
                k.CloseHandle(process)
        return True
    except (AttributeError, OSError):
        return False


class OwnedJob:
    """Create one role; hold the exact job and process handles until drained."""

    def __init__(self, role, argv, cwd, *, kernel=None, namespace=NAMESPACE):
        if role not in ROLE_NAMES:
            raise ValueError("unknown_v1_role")
        self.k = k = kernel if kernel is not None else _kernel()
        C.set_last_error(0)
        self.job = _checked(k.CreateJobObjectW(None, _job_name(role, namespace)))
        self.process = None
        try:
            if C.get_last_error() == ERROR_ALREADY_EXISTS:
                raise OSError("prior_job_still_open")
            limits = _ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            _checked(k.SetInformationJobObject(self.job, JOB_OBJECT_EXTENDED_LIMIT,
                                               C.byref(limits), C.sizeof(limits)))
            self._launch(argv, cwd)
        except BaseException:
            self.close()
            raise

    def _launch(self, argv, cwd):
        k = self.k
        size = C.c_size_t()
        if (k.InitializeProcThreadAttributeList(None, 1, 0, C.byref(size))
                or C.get_last_error() != ERROR_INSUFFICIENT_BUFFER or not size.value):
            raise OSError("startup_attributes_unavailable")
        storage = C.create_string_buffer(size.value)
        _checked(k.InitializeProcThreadAttributeList(storage, 1, 0, C.byref(size)))
        try:
            jobs = (W.HANDLE * 1)(self.job)
            _checked(k.UpdateProcThreadAttribute(storage, 0, PROC_THREAD_ATTRIBUTE_JOB_LIST,
                                                jobs, C.sizeof(jobs), None, None))
            startup = _StartupInfoEx()
            startup.StartupInfo.cb = C.sizeof(startup)
            startup.lpAttributeList = C.cast(storage, C.c_void_p).value
            info = _ProcessInfo()
            command = C.create_unicode_buffer(subprocess.list2cmdline(argv))
            # The kernel assigns the job BEFORE any code runs. Creating then
            # attaching (even suspended) can leave a child if the owner dies.
            _checked(k.CreateProcessW(argv[0], command, None, None, False,
                                     EXTENDED_STARTUPINFO_PRESENT | CREATE_NO_WINDOW, None,
                                     str(cwd), C.byref(startup), C.byref(info)))
            self.process, self.pid = info.hProcess, int(info.dwProcessId)
            k.CloseHandle(info.hThread)
        finally:
            k.DeleteProcThreadAttributeList(storage)

    def poll(self):
        state = self.k.WaitForSingleObject(self.process, 0)
        if state == WAIT_TIMEOUT:
            return None
        if state != WAIT_OBJECT_0:
            _checked(False)
        code = W.DWORD()
        _checked(self.k.GetExitCodeProcess(self.process, C.byref(code)))
        return code.value

    def active_count(self) -> int:
        data = _Accounting()
        _checked(self.k.QueryInformationJobObject(self.job, JOB_OBJECT_BASIC_ACCOUNTING,
                                                  C.byref(data), C.sizeof(data), None))
        return data.ActiveProcesses

    def drain(self, *, timeout=15):
        """Terminate only this Job; do not replace until its entire tree exits."""
        if self.active_count():
            _checked(self.k.TerminateJobObject(self.job, 2))
            deadline = time.monotonic() + timeout
            while self.active_count():
                if time.monotonic() >= deadline:
                    raise OSError("owned_job_not_drained")
                time.sleep(0.05)

    def close(self):
        # Only the owner retains an enduring job handle. Last handle close
        # is also the backstop if Python dies without running any finally.
        if self.job:
            self.k.CloseHandle(self.job)
            self.job = None
        if self.process:
            self.k.CloseHandle(self.process)
            self.process = None


def system_directory() -> Path:
    buf = C.create_unicode_buffer(32768)
    length = _kernel().GetSystemDirectoryW(buf, len(buf))
    path = Path(buf.value)
    if not 0 < length < len(buf) or not path.is_absolute() or path.drive.startswith("\\\\"):
        raise OSError("system_directory_unavailable")
    return path


def port_available(port: int) -> bool:
    """An exclusive bind probe. No connect, traffic, or process action."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("0.0.0.0", port))
        return True
    except (OSError, AttributeError):
        return False


def _inventory_filter(paths, owner_pid):
    names = "Name='python.exe' OR Name='pythonw.exe' OR Name='py.exe'"
    escape = {"\\": "\\\\", "'": "\\'", "%": "[%]", "_": "[_]", "[": "[[]", "]": "[]]"}
    clauses = ["CommandLine LIKE '%" + "".join(escape.get(c, c) for c in str(path)) + "%'" for path in paths]
    return f"({names}) AND ProcessId!={owner_pid} AND (" + " OR ".join(clauses) + ")"


def legacy_python_conflict(paths: tuple[Path, ...]) -> str | None:
    """Conservative, read-only startup guard for known V1 script paths.

    A local WQL predicate checks for those literal paths. Only ProcessId is
    projected by CIM, and the caller gets a fixed code, never raw command lines
    or identities. A match is grounds to HOLD, never to terminate. An empty
    result is not an inventory of other paths, sessions, launchers or PM2.
    """
    try:
        system = system_directory()
        # Paths are fixed by the owner, not read from a provider or a PID file.
        predicate = _inventory_filter(paths, os.getpid()).replace("'", "''")
        command = (
            "$ErrorActionPreference='Stop'; try { "
            "$rows=Get-CimInstance -ClassName Win32_Process "
            f"-Filter '{predicate}' -Property ProcessId -OperationTimeoutSec 8; "
            "if($rows) {exit 11}; exit 0 } catch { exit 12 }"
        )
        job = OwnedJob("inventory", [str(system / "WindowsPowerShell" / "v1.0" / "powershell.exe"),
                                     "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command], system)
        try:
            deadline = time.monotonic() + 12
            while (code := job.poll()) is None:
                if time.monotonic() >= deadline:
                    return "process_inventory_unavailable"
                time.sleep(0.1)
            return {0: None, 11: "legacy_v1_python_present"}.get(code, "process_inventory_unavailable")
        finally:
            try:
                job.drain()
            finally:
                job.close()
    except OSError:
        return "process_inventory_unavailable"


if __name__ == "__main__":
    print("V1_BOOT_PREFLIGHT_HOLD reason=run_inside_existing_supervisor", flush=True)
    raise SystemExit(2)
