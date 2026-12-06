"""Forced SSH command: submit a systemd deployment and wait for its result."""

import os
import re
import subprocess
import sys


def main():
    args = os.environ.get("SSH_ORIGINAL_COMMAND", "").split()
    if len(args) != 2 or args[0] != "deploy" or not re.fullmatch(r"[0-9a-f]{40}", args[1]):
        print("Rejected deployment command", file=sys.stderr)
        return 64
    try:
        # systemd owns the queued job. Terminating this client does not cancel it.
        subprocess.run(["/usr/bin/sudo", "-n", "/usr/local/sbin/fiplhub-control", *args],
                       check=True, timeout=23 * 60)
    except subprocess.TimeoutExpired:
        print("Status wait expired; inspect the independently managed systemd job", file=sys.stderr)
        return 1
    except (OSError, subprocess.SubprocessError):
        print("Deployment job failed; inspect its journal", file=sys.stderr)
        return 1
    print(f"Deployment succeeded: {args[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
