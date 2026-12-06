#!/usr/bin/python3.12 -I
"""Root-owned, narrow systemd action wrapper for the forced SSH command."""

import os
import re
import sys


SHA_RE = re.compile(r"[0-9a-f]{40}")
CONTROLLED_ENV = {
    "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
    "LANG": "C.UTF-8",
    "SYSTEMD_COLORS": "0",
    "SYSTEMD_PAGER": "cat",
}


def main(argv: list[str]) -> int:
    operation = "start"
    if len(argv) == 2 and argv[1] in {"restart-app", "stop-app"}:
        unit = "fiplhub.service"
        operation = "restart" if argv[1] == "restart-app" else "stop"
    elif len(argv) == 2 and argv[1] == "recover":
        unit = "fiplhub-recover-live.service"
    elif len(argv) == 3 and argv[1] == "deploy" and SHA_RE.fullmatch(argv[2]):
        unit = f"fiplhub-deploy@{argv[2]}.service"
    elif len(argv) == 2 and argv[1] == "rollback":
        unit = "fiplhub-rollback.service"
    elif (
        len(argv) == 4 and argv[1:3] == ["status", "deploy"]
        and SHA_RE.fullmatch(argv[3])
    ) or (len(argv) == 3 and argv[1] == "status" and argv[2] in {"rollback", "recover"}):
        if argv[2] == "deploy":
            unit = f"fiplhub-deploy@{argv[3]}.service"
        elif argv[2] == "rollback":
            unit = "fiplhub-rollback.service"
        else:
            unit = "fiplhub-recover-live.service"
        os.execve(
            "/usr/bin/systemctl",
            ["systemctl", "show", "--no-pager",
             "--property=LoadState,ActiveState,SubState,Result,ExecMainStatus,ExecMainStartTimestampMonotonic", unit],
            CONTROLLED_ENV,
        )
    else:
        return 64

    os.execve(
        "/usr/bin/systemctl",
        ["systemctl", operation, unit],
        CONTROLLED_ENV,
    )
    return 70


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
