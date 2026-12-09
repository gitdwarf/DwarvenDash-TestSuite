"""
What the installer does about SELinux, and the copy it keeps of nginx's original default site.

The regression: on an enforcing SELinux system (Fedora, RHEL) nginx may not connect to DwarvenDash's local ports,
so its sign-in check to 127.0.0.1:8091 fails with "Permission denied" and every page is a 500. The installer
now offers the one setting that fixes it (httpd_can_network_connect), and uninstall turns it off only if the
installer was the one that turned it on. Functions are cut out of install.sh and run with stand-ins for
getenforce, getsebool and setsebool, so nothing real is changed.
"""

import os
import shutil
import stat
import subprocess
import tempfile

import dd_harness as h
from test_installer import INSTALL, _function, _header, _terminal

BOOL = "httpd_can_network_connect"
FUNCTIONS = ("selinux_enforcing", "selinux_proxy_allowed", "allow_selinux_proxy", "uninstall_selinux", "save_original_default")


def _rig(mode="Enforcing", boolean="off", set_fails=False, allow=0, answers=None, body="allow_selinux_proxy\n", have_set=True):
    """Run body with the stand-ins. mode: getenforce's answer (None: no getenforce). -> (code, output, setsebool calls, marker exists, state dir)."""
    work = tempfile.mkdtemp(prefix="dd-se-")
    state = os.path.join(work, "state")
    calls = os.path.join(work, "calls.log")
    shims = {}
    if mode:
        shims["getenforce"] = f"echo {mode}\n"
    shims["getsebool"] = f'echo "{BOOL} --> {boolean}"\n'
    if have_set:
        shims["setsebool"] = f'echo "$@" >> {calls}\n' + ("exit 1\n" if set_fails else "exit 0\n")
    bindir = os.path.join(work, "bin")
    os.mkdir(bindir)
    for name, text in shims.items():
        path = os.path.join(bindir, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + text)
        os.chmod(path, stat.S_IRWXU)
    script = os.path.join(work, "run.sh")
    with open(script, "w") as f:
        f.write("set -eu\n" + _header() + f'ALLOW_SELINUX={allow}\nSTATE_DIR="{state}"\nSELINUX_BOOL={BOOL}\n'
                + "".join(_function(n) for n in FUNCTIONS) + body)
    env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"])
    if answers is None:
        done = subprocess.run(["sh", script], capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env, timeout=30)
        code, out = done.returncode, done.stdout + done.stderr
    else:
        code, out = _terminal(["sh", script], env, answers)
    made = open(calls).read().splitlines() if os.path.exists(calls) else []
    return code, out, made, os.path.exists(os.path.join(state, "selinux-proxy-enabled")), work


def _done(work):
    shutil.rmtree(work, ignore_errors=True)


def run(browser, r):
    # Not SELinux, or not enforcing: nothing is asked and nothing changes.
    for label, mode in (("no SELinux at all", None), ("permissive", "Permissive"), ("disabled", "Disabled")):
        code, out, calls, marker, work = _rig(mode=mode)
        r.check(f"selinux: {label} changes nothing and says nothing", code == 0 and not calls and not marker and out.strip() == "", (code, out, calls))
        _done(work)

    # Enforcing and already allowed: left alone, and not marked as ours (uninstall must not turn it off).
    code, out, calls, marker, work = _rig(boolean="on")
    r.check("selinux: already allowed is left alone and not claimed as the installer's own",
            code == 0 and not calls and not marker and "already lets nginx connect" in out, (code, out, calls, marker))
    _done(work)

    # Enforcing, off, no terminal and no flag: not changed, with the exact command to run.
    code, out, calls, marker, work = _rig()
    r.check("selinux: with no terminal and no flag nothing is changed and the command is printed",
            code == 0 and not calls and not marker and f"setsebool -P {BOOL} on" in out and "--allow-selinux" in out, (code, out, calls))
    _done(work)

    # The flag goes ahead without asking, and leaves the marker.
    code, out, calls, marker, work = _rig(allow=1)
    r.check("selinux: --allow-selinux turns the setting on, permanently, without asking",
            code == 0 and calls == [f"-P {BOOL} on"], (code, out, calls))
    r.check("selinux: and the installer records that it was the one that did", marker)
    _done(work)

    # A failure is reported, with the command, and no marker is left.
    code, out, calls, marker, work = _rig(allow=1, set_fails=True)
    r.check("selinux: a refused setsebool is reported with the command and not recorded",
            code == 0 and not marker and f"Run this yourself: setsebool -P {BOOL} on" in out, (code, out, marker))
    _done(work)

    # With a terminal: Enter means yes, n means no.
    code, out, calls, marker, work = _rig(answers=[""])
    r.check("selinux: at a terminal, just pressing Enter turns it on", calls == [f"-P {BOOL} on"] and marker, (calls, marker, out[-300:]))
    _done(work)
    code, out, calls, marker, work = _rig(answers=["n"])
    r.check("selinux: at a terminal, n changes nothing and says nginx cannot reach DwarvenDash",
            not calls and not marker and "nginx cannot reach DwarvenDash" in out, (calls, marker, out[-300:]))
    _done(work)

    # Uninstall: off only when the installer turned it on.
    work = tempfile.mkdtemp(prefix="dd-se-")
    code, out, calls, marker, work2 = _rig(body='mkdir -p "$STATE_DIR"\n: > "$STATE_DIR/selinux-proxy-enabled"\nuninstall_selinux\n')
    r.check("selinux uninstall: turns it off when the installer had turned it on", code == 0 and calls == [f"-P {BOOL} off"], (code, out, calls))
    _done(work2)
    code, out, calls, marker, work2 = _rig(body="uninstall_selinux\n")
    r.check("selinux uninstall: leaves it alone when the installer did not turn it on", code == 0 and not calls, (code, out, calls))
    _done(work2)
    code, out, calls, marker, work2 = _rig(set_fails=True, body='mkdir -p "$STATE_DIR"\n: > "$STATE_DIR/selinux-proxy-enabled"\nuninstall_selinux\n')
    r.check("selinux uninstall: a refused setsebool is reported with the command", f"setsebool -P {BOOL} off" in out and code == 0, (code, out))
    _done(work2)
    _done(work)

    # The copy of nginx's original default site.
    def keep(target_text, existing_copy=None):
        work = tempfile.mkdtemp(prefix="dd-orig-")
        target = os.path.join(work, "default")
        state = os.path.join(work, "state")
        if target_text is not None:
            open(target, "w").write(target_text)
        if existing_copy is not None:
            os.makedirs(state)
            open(os.path.join(state, "original-default"), "w").write(existing_copy)
        script = os.path.join(work, "run.sh")
        with open(script, "w") as f:
            f.write("set -eu\n" + _header() + f'NGINX_TARGET="{target}"\nSTATE_DIR="{state}"\n' + _function("save_original_default") + "save_original_default\n")
        done = subprocess.run(["sh", script], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
        copy = os.path.join(state, "original-default")
        result = (done.returncode, open(copy).read() if os.path.exists(copy) else None)
        shutil.rmtree(work)
        return result

    code, copy = keep("server { listen 80; root /usr/share/fedora; }\n")
    r.check("original default: the file that was there is kept, exactly", code == 0 and copy == "server { listen 80; root /usr/share/fedora; }\n", (code, copy))
    code, copy = keep(None)
    r.check("original default: nothing there, nothing kept", code == 0 and copy is None, (code, copy))
    code, copy = keep("")
    r.check("original default: an empty file is not worth keeping", code == 0 and copy is None, (code, copy))
    code, copy = keep("# DwarvenDash nginx site config\nserver {}\n")
    r.check("original default: our own file is never kept as the original", code == 0 and copy is None, (code, copy))
    code, copy = keep("# DwarvenDash nginx site config\nserver {}\n", existing_copy="the real original\n")
    r.check("original default: a re-run does not replace the real original with ours", code == 0 and copy == "the real original\n", (code, copy))
    code, copy = keep("server { listen 80; custom; }\n", existing_copy="the first original\n")
    r.check("original default: an existing copy is kept even if the file has changed since", code == 0 and copy == "the first original\n", (code, copy))
