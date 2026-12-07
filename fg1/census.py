"""FG-1 harness — `census`: row FG-0.1, the environment AS OBSERVED, before anything is installed or changed.

Throwaway measurement code. Not product code; imports nothing of the product. Standard library only. It reads; the one
thing it starts is `unshare --user true` (can a bare unprivileged user namespace be created), `bwrap --version`,
`git --version`, `dpkg-query` (which packages that bear on the boundary are installed, and their versions) and
`sudo -n -l true`, which ASKS whether `true` could be run without a password and runs nothing as root (recorded,
never used here).
"""
import hashlib
import os
import platform
import shutil
import stat
import subprocess
import sys


def _read(path: str, limit: int = 4000):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(limit).strip()
    except OSError as e:
        return f"<{type(e).__name__}>"


def _run(argv: list[str], timeout: float = 15.0, limit: int = 400) -> dict:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return {"rc": r.returncode, "out": (r.stdout + r.stderr).strip()[:limit]}
    except FileNotFoundError:
        return {"rc": None, "out": "absent"}
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"rc": None, "out": type(e).__name__}


def _status() -> dict:
    keep = ("Uid", "Gid", "CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb", "NoNewPrivs", "Seccomp", "Seccomp_filters")
    out = {}
    for line in _read("/proc/self/status", 8000).splitlines():
        k, _, v = line.partition(":")
        if k in keep:
            out[k] = " ".join(v.split())
    return out


def bwrap_facts() -> dict:
    path = shutil.which("bwrap")
    if not path:
        return {"present": False}
    real = os.path.realpath(path)
    st = os.stat(real)
    with open(real, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    return {"present": True, "path": path, "realpath": real, "sha256": digest, "setuid": bool(st.st_mode & stat.S_ISUID),
            "owner_uid": st.st_uid, "mode": oct(st.st_mode & 0o7777), "version": _run([path, "--version"])["out"]}


#: the packages that bear on the boundary: the sandbox tool, AppArmor and its profiles, the tools the harness starts
PACKAGES = ("bubblewrap", "apparmor", "apparmor-profiles", "apparmor-utils", "uidmap", "util-linux", "libcap2-bin",
            "libseccomp2", "sudo", "python3", "python3-minimal", "git", "procps", "findutils", "coreutils", "tar")


def packages() -> dict:
    """{package: version} of those of PACKAGES that are installed (a package that is not installed has no entry);
    {"dpkg-query": why} where the image has no dpkg. Read, never changed."""
    r = _run(["dpkg-query", "-W", "-f", "${Package} ${Version} ${db:Status-Abbrev}\n", *PACKAGES], limit=4000)
    if r["rc"] is None:
        return {"dpkg-query": r["out"]}
    out = {}
    for line in r["out"].splitlines():
        f = line.split()
        if len(f) == 3 and f[0] in PACKAGES and f[2].startswith("ii"):
            out[f[0]] = f[1]
    return out


#: The host-security state that the ONE authorized host change (HC-1, the distribution's bubblewrap package) must
#: not alter: AppArmor's own configuration, the sysctls that govern unprivileged user namespaces and ptrace, and the
#: apparmor* packages. Read only. Everything else the installation brings (its ordinary dependencies) is outside
#: this state on purpose: an ordinary dependency is not a change of the host's security configuration. An apparmor*
#: package is inside it whether it arrives as the named package or as a dependency of it, and stops the run.
SECURITY_SYSCTLS = ("/proc/sys/kernel/apparmor_restrict_unprivileged_userns",
                    "/proc/sys/kernel/apparmor_restrict_unprivileged_unconfined",
                    "/proc/sys/kernel/unprivileged_userns_clone",
                    "/proc/sys/user/max_user_namespaces",
                    "/proc/sys/kernel/yama/ptrace_scope")


def security_state() -> tuple[dict | None, str]:
    """The host-security state, to be read once before the HC-1 installation and once after it.
    ({"apparmor", "sysctls", "apparmor_packages"}, "") — or (None, why it could not be read), and then the caller
    FAILS CLOSED: a state that cannot be compared is treated as a state that may have changed (Owner, G17 point 1).
    A file that is absent reads as a stable marker, so an absent AppArmor is compared, not unreadable. A file whose
    read is REFUSED or that breaks reads as a marker too, and that is NOT an observation: the comparison names such
    a field instead of counting it (`rows._not_a_read_value`), because the value behind it could move without the
    field moving. Only a state that could not be read AT ALL returns None here."""
    try:
        aa = apparmor_facts()
        sysctls = {p: _read(p, 200) for p in SECURITY_SYSCTLS}
        pk = packages()
    except Exception as e:                                      # noqa: BLE001 - any failure must fail closed
        return None, f"reading the host-security state raised {type(e).__name__}: {str(e)[:200]}"
    if not (isinstance(aa, dict) and aa and isinstance(pk, dict)):
        return None, "the AppArmor configuration or the installed packages could not be read"
    if "dpkg-query" in pk:
        return None, f"the installed packages could not be read: {str(pk['dpkg-query'])[:160]}"
    # An empty answer is not an observation: no Debian-family image lacks EVERY one of PACKAGES (coreutils, tar and
    # python3 are in it), so a dpkg-query that exits 0 and names nothing has not read the packages. Fail closed.
    if not pk:
        return None, ("the installed packages could not be read: dpkg-query answered, but not one of the packages "
                      "this harness asks about is installed, which no Debian-family image can be")
    return {"apparmor": aa, "sysctls": sysctls,
            "apparmor_packages": {k: v for k, v in pk.items() if "apparmor" in k}}, ""


def apparmor_facts() -> dict:
    """The host's AppArmor configuration as observed. Read only. Compared before and after the HC-1 installation, so
    that a change the PACKAGE makes by itself — which would be HC-2's subject matter — cannot pass unreported."""
    try:
        profiles = sorted(n for n in os.listdir("/etc/apparmor.d")
                          if any(x in n.lower() for x in ("bwrap", "bubblewrap", "userns")))
    except OSError as e:
        profiles = f"<{type(e).__name__}>"
    return {
        "module_enabled": _read("/sys/module/apparmor/parameters/enabled"),
        "mode": _read("/sys/module/apparmor/parameters/mode"),
        "this_process": _read("/proc/self/attr/current"),
        "restrict_unprivileged_userns": _read("/proc/sys/kernel/apparmor_restrict_unprivileged_userns"),
        "restrict_unprivileged_unconfined": _read("/proc/sys/kernel/apparmor_restrict_unprivileged_unconfined"),
        "bwrap_profiles_in_etc": profiles,      # by file name: bwrap, bubblewrap, userns
        "profiles_loaded": _run(["sh", "-c", "wc -l < /sys/kernel/security/apparmor/profiles"])["out"][:40],
    }


def take(env_name: str) -> dict:
    u = os.uname()
    return {
        "env": env_name,
        "image": {k: os.environ.get(k) for k in ("ImageOS", "ImageVersion", "RUNNER_OS", "RUNNER_ARCH",
                                                 "RUNNER_ENVIRONMENT", "GITHUB_WORKFLOW", "GITHUB_SHA", "GITHUB_RUN_ID",
                                                 "GITHUB_RUN_ATTEMPT", "GITHUB_JOB")},
        "os_release": _read("/etc/os-release"),
        "kernel": {"sysname": u.sysname, "release": u.release, "version": u.version, "machine": u.machine},
        "apparmor": apparmor_facts(),
        "packages": packages(),
        "sandbox": {
            "bwrap": bwrap_facts(),
            "unprivileged_userns_clone": _read("/proc/sys/kernel/unprivileged_userns_clone"),
            "max_user_namespaces": _read("/proc/sys/user/max_user_namespaces"),
            "bare_user_namespace": _run(["unshare", "--user", "true"]),
            "status": _status(),
            "yama_ptrace_scope": _read("/proc/sys/kernel/yama/ptrace_scope"),
            "cgroup_v2": os.path.exists("/sys/fs/cgroup/cgroup.controllers"),
            "in_container": {"dockerenv": os.path.exists("/.dockerenv"), "containerenv": os.path.exists("/run/.containerenv"),
                             "cgroup_of_1": _read("/proc/1/cgroup", 300)},
            "sudo_without_password": _run(["sudo", "-n", "-l", "true"]),     # a question; nothing is run as root
        },
        "uid": os.getuid(),
        "python": {"executable": sys.executable, "realpath": os.path.realpath(sys.executable),
                   "version": platform.python_version()},
        "git": _run(["git", "--version"]),
        "cpus": os.cpu_count(),
        "cpus_this_process_may_use": len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
    }
