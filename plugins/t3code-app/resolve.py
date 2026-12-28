#!/usr/bin/env python3
"""Resolve the latest official T3 Code Linux .deb release via github.com only."""
import json
import re
import sys
import urllib.request

REPO = "pingdotgg/t3code"
USER_AGENT = "t3code-app-resolver/0.1"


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

    assets_url = f"https://github.com/{REPO}/releases/expanded_assets/{tag}"
    req = urllib.request.Request(assets_url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        html = resp.read().decode("utf-8", errors="replace")

    pattern = re.compile(
        rf'href="(/{re.escape(REPO)}/releases/download/[^"]+[-_]{re.escape(arch)}\.deb)"'
    )
    match = pattern.search(html)
    if not match:
        raise SystemExit(f"no {arch} .deb asset found for {tag}")

    rel_path = match.group(1)
    # Limit digest search strictly to the current <li> asset row so we never mix digests.
    row_end = html.find("</li>", match.end())
    row_html = html[match.start() : row_end if row_end != -1 else match.end() + 2000]
    sha_match = re.search(r"sha256:([0-9a-fA-F]{64})", row_html)

    result = {
        "version": version,
        "url": f"https://github.com{rel_path}",
    }
    if sha_match:
        result["sha256"] = sha_match.group(1).lower()
    return result


def main() -> None:
    arch = sys.argv[1] if len(sys.argv) > 1 else "amd64"
    print(json.dumps(resolve(arch)))


if __name__ == "__main__":
    main()
