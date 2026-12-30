"""Trusted Linux supervisor and namespace setup. Never import bot code before seal()."""
import ctypes as c
import errno
import os
from pathlib import Path
import resource
import runpy
import select
import shutil
import subprocess
import sys
import tempfile

WALL_TIMEOUT_MS = 630_000
CPU_LIMIT_SEC = 180


def supervise(bot, keep_stderr=False):
    # The outer process retains the wall clock and lifetime controls. Killing
    # unshare kills the PID namespace init via --kill-child.
    if os.geteuid() == 0:
        raise RuntimeError("run the arena as a normal user")
    with tempfile.TemporaryDirectory(dir="/tmp") as root:
        command = ["/usr/bin/unshare", "-Urnmiup", "--kill-child", "/usr/bin/python3",
                   "-ISBu", __file__, *(["--keep-stderr"] if keep_stderr else []), bot, root]
        with subprocess.Popen(command) as child:
            try:
                poll = select.poll()
                poll.register(0, select.POLLRDHUP)
                pidfd = os.pidfd_open(child.pid)
                try:
                    poll.register(pidfd, select.POLLIN)
                    poll.poll(WALL_TIMEOUT_MS)
                finally:
                    os.close(pidfd)
            finally:
                if child.poll() is None:
                    child.kill()


def filesystem(bot, root):
    def mount(*args):
        subprocess.run(["/usr/bin/mount", "-n", *args], check=True)

    def require_readonly(path):
        if not os.statvfs(path).f_flag & os.ST_RDONLY:
            raise RuntimeError("read-only mount required")

    mount("-t", "tmpfs", "-o", "size=16m,nr_inodes=4096,nodev,nosuid,noexec", "tmpfs", root)
    for runtime in [Path(os.__file__).parent, Path("/usr/lib") / sys.implementation._multiarch]:
        target = root / runtime.relative_to("/")
        target.mkdir(parents=True)
        mount("--bind", runtime, target)
        mount("-o", "remount,bind,ro,nodev,nosuid", target)
        require_readonly(target)
    (root / "lib").symlink_to("usr/lib")
    # Copy only regular staged files, keeping the Windows drive outside.
    dest = root / "bot"
    dest.mkdir()
    for path in bot.rglob("*"):
        if path.is_symlink():
            raise ValueError("unexpected symlink")
        target = dest / path.relative_to(bot)
        if path.is_dir():
            target.mkdir(exist_ok=True, parents=True)
        elif path.is_file():
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(path, target)
        else:
            raise ValueError("expected regular file")
    mount("-o", "remount,bind,ro,nodev,nosuid,noexec", "tmpfs", root)
    require_readonly(root)
    os.chroot(root)
    os.chdir("/bot")


def seal():
    # Clear effective, permitted and inheritable capabilities in this user namespace.
    libc = c.CDLL(None)
    header = (c.c_uint32 * 2)(0x20080522, 0)
    if libc.capset(header, (c.c_uint32 * 6)()) or libc.prctl(38, 1, 0, 0, 0):
        raise RuntimeError("capability drop or no_new_privs failed")
    for kind, value in [(resource.RLIMIT_CPU, CPU_LIMIT_SEC), (resource.RLIMIT_AS, 256 << 20),
                        (resource.RLIMIT_NOFILE, 32), (resource.RLIMIT_NPROC, 1),
                        (resource.RLIMIT_FSIZE, 0), (resource.RLIMIT_CORE, 0)]:
        resource.setrlimit(kind, (value, value))

    # Default EPERM. No networking, process creation, execution, mount, IPC
    # or namespace operations. All paths are confined to read-only mounts.
    sec = c.CDLL("libseccomp.so.2")
    sec.seccomp_init.restype = c.c_void_p
    ctx = c.c_void_p(sec.seccomp_init(0x00050000 | errno.EPERM))
    if not ctx:
        raise RuntimeError("seccomp initialization failed")
    calls = """
        read write readv writev close lseek pread64 openat access faccessat
        fstat newfstatat statx getdents64 readlink readlinkat getcwd chdir
        mmap mremap mprotect munmap brk madvise futex getrandom
        clock_gettime clock_nanosleep nanosleep gettimeofday times getrusage
        getpid getppid gettid getuid geteuid getgid getegid
        rt_sigaction rt_sigprocmask rt_sigreturn sigaltstack restart_syscall
        poll ppoll select pselect6 dup2 exit exit_group
    """
    for name in calls.split():
        number = sec.seccomp_syscall_resolve_name(name.encode())
        if number < 0 or sec.seccomp_rule_add(ctx, 0x7fff0000, number, 0):
            raise RuntimeError(f"cannot allow {name}")
    if sec.seccomp_load(ctx):
        raise RuntimeError("seccomp filter failed")
    sec.seccomp_release(ctx)


def launch(bot, root, keep_stderr=False):
    if os.getpid() != 1:
        raise RuntimeError("PID namespace required")
    null = None if keep_stderr else os.open("/dev/null", os.O_WRONLY)
    filesystem(Path(bot), Path(root))
    seal()
    if null is not None:
        os.dup2(null, 2)
        os.close(null)
    sys.argv = ["main.py"]
    print("arena-ready-v1", flush=True)
    runpy.run_path("main.py", run_name="__main__")


if __name__ == "__main__":
    args = sys.argv[1:]
    keep_stderr = False
    if args and args[0] == "--keep-stderr":
        keep_stderr = True
        args = args[1:]
    if len(args) == 1:
        supervise(args[0], keep_stderr=keep_stderr)
    elif len(args) == 2:
        launch(args[0], args[1], keep_stderr=keep_stderr)
    else:
        raise SystemExit("usage: runner.py [--keep-stderr] BOT [ROOT]")
