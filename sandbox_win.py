"""Run a program as the restricted Windows account (labrunner) inside a Job Object.

Windows only. Uses ctypes, so no extra packages are needed.

- CreateProcessWithLogonW starts the program as the restricted account, which
  setup_runner.ps1 has blocked from the project folder and the network.
- A Job Object enforces a memory cap, a cap on how many processes may exist
  (so the program cannot start other programs), and kills every process in
  the job when the job is closed.
"""
import ctypes
import os
from ctypes import wintypes

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

CREATE_SUSPENDED = 0x00000004
CREATE_NEW_CONSOLE = 0x00000010
CREATE_UNICODE_ENVIRONMENT = 0x00000400
STARTF_USESHOWWINDOW = 0x00000001
STARTF_USESTDHANDLES = 0x00000100
SW_HIDE = 0
HANDLE_FLAG_INHERIT = 0x00000001
STILL_ACTIVE = 259
WAIT_OBJECT_0 = 0

JobObjectBasicAccountingInformation = 1
JobObjectExtendedLimitInformation = 9
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_JOB_TIME = 0x00000004
JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE),
                ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                                  "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
    _fields_ = [("TotalUserTime", ctypes.c_longlong), ("TotalKernelTime", ctypes.c_longlong),
                ("ThisPeriodTotalUserTime", ctypes.c_longlong), ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
                ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]


advapi32.CreateProcessWithLogonW.argtypes = [
    wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPWSTR,
    wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(STARTUPINFOW),
    ctypes.POINTER(PROCESS_INFORMATION)]
advapi32.CreateProcessWithLogonW.restype = wintypes.BOOL
kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
kernel32.CreateJobObjectW.restype = wintypes.HANDLE
kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
kernel32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                               ctypes.c_void_p]
kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
kernel32.ResumeThread.restype = wintypes.DWORD
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]


def _check(ok, what):
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error(), f"{what} failed")


def _env_block(env):
    text = "".join(f"{k}={v}\0" for k, v in sorted(env.items(), key=lambda kv: kv[0].upper())) + "\0"
    return ctypes.create_unicode_buffer(text, len(text))


def _os_handle(file_obj):
    import msvcrt
    handle = msvcrt.get_osfhandle(file_obj.fileno())
    kernel32.SetHandleInformation(handle, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT)
    return handle


def _create_job(memory_bytes, max_processes, cpu_seconds):
    job = kernel32.CreateJobObjectW(None, None)
    _check(job, "CreateJobObject")
    info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    basic = info.BasicLimitInformation
    basic.LimitFlags = (JOB_OBJECT_LIMIT_ACTIVE_PROCESS | JOB_OBJECT_LIMIT_JOB_MEMORY |
                        JOB_OBJECT_LIMIT_JOB_TIME | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION |
                        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
    basic.ActiveProcessLimit = max_processes
    basic.PerJobUserTimeLimit = int(cpu_seconds * 10_000_000)   # 100 ns units
    info.JobMemoryLimit = memory_bytes
    if not kernel32.SetInformationJobObject(job, JobObjectExtendedLimitInformation,
                                            ctypes.byref(info), ctypes.sizeof(info)):
        err = ctypes.get_last_error()
        kernel32.CloseHandle(job)
        raise ctypes.WinError(err, "SetInformationJobObject failed")
    return job


class _JobBase:
    """Shared by both ways of starting a program: limits, polling, killing."""
    memory_bytes = 0
    job = process = thread = None

    def poll(self):
        """Exit code, or None while still running."""
        if kernel32.WaitForSingleObject(self.process, 0) != WAIT_OBJECT_0:
            return None
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(self.process, ctypes.byref(code))
        value = code.value
        return value - 2 ** 32 if value >= 2 ** 31 else value

    def kill(self):
        if self.job:
            kernel32.TerminateJobObject(self.job, 1)

    def peak_memory(self):
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        kernel32.QueryInformationJobObject(self.job, JobObjectExtendedLimitInformation,
                                           ctypes.byref(info), ctypes.sizeof(info), None)
        return info.PeakJobMemoryUsed

    def hit_memory_limit(self):
        return self.peak_memory() >= self.memory_bytes * 0.98

    def close(self):
        if self.thread:
            kernel32.CloseHandle(self.thread)
            self.thread = None
        if self.job:
            kernel32.CloseHandle(self.job)   # KILL_ON_JOB_CLOSE ends anything left
            self.job = None


class LocalJobProcess(_JobBase):
    """Fallback when no restricted account is set up: runs as the server's own
    user, but still inside a job with the same limits."""

    def __init__(self, cmd, cwd, env, stdin_file, stdout_file, stderr_file, *,
                 memory_bytes, max_processes, cpu_seconds):
        import subprocess
        self.memory_bytes = memory_bytes
        self.job = _create_job(memory_bytes, max_processes, cpu_seconds)
        try:
            self.popen = subprocess.Popen(
                cmd, cwd=cwd, env=env, stdin=stdin_file, stdout=stdout_file, stderr=stderr_file,
                creationflags=CREATE_SUSPENDED | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW)
        except Exception:
            self.close()
            raise
        self.process = int(self.popen._handle)
        try:
            _check(kernel32.AssignProcessToJobObject(self.job, self.process), "AssignProcessToJobObject")
        except OSError:
            self.popen.kill()
            self.close()
            raise
        ntdll.NtResumeProcess(self.process)


class JobProcess(_JobBase):
    """A program running as the restricted account inside its own job."""

    def __init__(self, cmd, cwd, env, stdin_file, stdout_file, stderr_file, *,
                 user, password, memory_bytes, max_processes, cpu_seconds):
        self.memory_bytes = memory_bytes
        self.job = _create_job(memory_bytes, max_processes, cpu_seconds)

        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(si)
        si.dwFlags = STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW
        si.wShowWindow = SW_HIDE        # console programs get a hidden console, not a window on the server
        si.hStdInput = _os_handle(stdin_file)
        si.hStdOutput = _os_handle(stdout_file)
        si.hStdError = _os_handle(stderr_file)
        pi = PROCESS_INFORMATION()

        command_line = ctypes.create_unicode_buffer(_quote(cmd))
        block = _env_block(env)
        ok = advapi32.CreateProcessWithLogonW(
            user, ".", password, 0, None, command_line,
            CREATE_SUSPENDED | CREATE_NEW_CONSOLE | CREATE_UNICODE_ENVIRONMENT,
            block, cwd, ctypes.byref(si), ctypes.byref(pi))
        if not ok:
            err = ctypes.get_last_error()
            self.close()
            raise ctypes.WinError(err, f"Starting the program as '{user}' failed")
        self.process, self.thread = pi.hProcess, pi.hThread
        try:
            _check(kernel32.AssignProcessToJobObject(self.job, self.process), "AssignProcessToJobObject")
        except OSError:
            kernel32.TerminateProcess(self.process, 1)
            self.close()
            raise
        kernel32.ResumeThread(self.thread)

    def close(self):
        process = self.process
        super().close()
        if process:
            kernel32.CloseHandle(process)
            self.process = None


kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]


def _quote(cmd):
    import subprocess
    return subprocess.list2cmdline(cmd)


def available():
    return os.name == "nt"
