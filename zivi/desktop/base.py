"""Shared by the backends."""
import subprocess


class ActionError(Exception):
    pass


def run(*cmd, check=True, timeout=8, stdin=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=stdin)
    except FileNotFoundError:
        raise ActionError(f"{cmd[0]} is not installed") from None
    except subprocess.TimeoutExpired:
        raise ActionError(f"{cmd[0]} did not answer") from None
    if check and p.returncode:
        raise ActionError((p.stderr or p.stdout).strip()[:200] or f"{cmd[0]} failed")
    return p.stdout.strip()


def spawn(*cmd):
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, start_new_session=True)
    except FileNotFoundError:
        raise ActionError(f"{cmd[0]} is not installed") from None
