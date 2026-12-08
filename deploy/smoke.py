"""Probe a loopback candidate or the live TLS vhost without following redirects."""

import argparse
from pathlib import Path
import re
import subprocess
import sys
import time


def get(host, path, *, port, deadline, expected=None, no_store=False):
    # Disable curl configuration, proxies, and DNS lookup for the public vhost.
    # --resolve preserves both TLS SNI and certificate hostname verification.
    command = ["curl", "-q", "--silent", "--noproxy", "*", "--connect-timeout", "2",
               "--max-time", str(min(7, max(0.01, deadline - time.monotonic()))),
               "--header", "Cache-Control: no-cache", "--header", "Pragma: no-cache",
               "--write-out", "\n%{http_code}\n%header{cache-control}"]
    if port:
        command += ["--header", f"Host: {host}", "--header", "X-Forwarded-Proto: https",
                    f"http://127.0.0.1:{port}{path}"]
    else:
        command += ["--resolve", f"{host}:443:127.0.0.1", f"https://{host}{path}"]
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode:
        return False
    parts = result.stdout.rsplit(b"\n", 2)
    if len(parts) != 3:
        return False
    body, status, cache_control = parts
    return (status == b"200" and bool(body) and (expected is None or body == expected)
            and (not no_store or b"no-store" in cache_control.lower()))


def get_static(url, *, deadline, expected):
    command = ["curl", "-q", "--silent", "--noproxy", "*", "--connect-timeout", "2",
               "--max-time", str(min(7, max(0.01, deadline - time.monotonic()))),
               "--write-out", "\n%{http_code}", url]
    result = subprocess.run(command, capture_output=True, check=False)
    return result.returncode == 0 and result.stdout == expected + b"\n200"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--sha", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--port", type=int)
    mode.add_argument("--static-file", type=Path)
    parser.add_argument("--static-url")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", args.host):
        parser.error("expected a DNS hostname")
    if not re.fullmatch(r"[0-9a-f]{40}", args.sha):
        parser.error("expected a full SHA")
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("invalid port")
    if args.static_url and (not args.static_file or not re.fullmatch(
        r"https://storage\.yandexcloud\.net/[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]/static/[0-9a-f]{40}/css/style\.css",
        args.static_url,
    ) or f"/static/{args.sha}/css/style.css" not in args.static_url):
        parser.error("invalid static URL")
    checks = [("/_ops/ready/", args.sha.encode("ascii"), True), ("/", None, False)]
    if args.static_file:
        checks.append(("/static/css/style.css", args.static_file.read_bytes(), False))
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        for path, expected, no_store in checks:
            if not get(args.host, path, port=args.port, deadline=deadline,
                       expected=expected, no_store=no_store):
                break
        else:
            if args.static_url and not get_static(args.static_url, deadline=deadline, expected=args.static_file.read_bytes()):
                path = "cloud static asset"
                time.sleep(min(1, max(0, deadline - time.monotonic())))
                continue
            print(f"Smoke checks passed for {args.sha}")
            return 0
        time.sleep(min(1, max(0, deadline - time.monotonic())))
    print(f"Smoke checks failed for {args.sha}: {path}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
