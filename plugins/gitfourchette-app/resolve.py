#!/usr/bin/env python3
"""Resolve the latest official GitFourchette source release tarball via github.com."""
import json
import re
import sys
import urllib.request

REPO = "jorio/gitfourchette"
USER_AGENT = "gitfourchette-app-resolver/0.1"


def fetch_latest_tag() -> str:
    url = f"https://github.com/{REPO}/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        final_url = resp.geturl()
    match = re.search(r"/releases/tag/([^/?#]+)$", final_url)
    if not match:
        raise SystemExit(f"could not determine latest release tag from {final_url}")
    return match.group(1)


def resolve(arch: str) -> dict[str, str]:
    if arch not in ("amd64", "arm64"):
        raise SystemExit(f"unsupported architecture: {arch}")

    tag = fetch_latest_tag()
    version = tag.lstrip("vV")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+_~-]{0,63}", version):
        raise SystemExit(f"unexpected release version: {version}")

    return {
        "version": version,
        "url": f"https://github.com/{REPO}/archive/refs/tags/{tag}.tar.gz",
    }


def main() -> None:
    arch = sys.argv[1] if len(sys.argv) > 1 else "amd64"
    print(json.dumps(resolve(arch)))


if __name__ == "__main__":
    main()
