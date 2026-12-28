#!/usr/bin/env python3
"""Resolve the latest official Orca desktop .deb via github.com only."""
from html.parser import HTMLParser
import json
import re
import sys
import urllib.request

REPO = "stablyai/orca"
RELEASES = f"https://github.com/{REPO}/releases"
USER_AGENT = "orca-app-resolver/0.1"
TAG_URL = re.compile(re.escape(RELEASES) + r"/tag/([^/?#]+)")
DESKTOP = re.compile(r"v([0-9]+\.[0-9]+\.[0-9]+)")
TAG_PATH = f"/{REPO}/releases/tag/"


class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Check each hop before urllib sends a request to the new destination.
        if req.full_url != RELEASES + "/latest" or not TAG_URL.fullmatch(newurl):
            raise SystemExit(f"unexpected release redirect: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(ReleaseRedirect())


def fetch(path: str) -> str:
    url = RELEASES + path
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with OPENER.open(req, timeout=30) as resp:
        final_url = resp.geturl()
        if path == "/latest":
            match = TAG_URL.fullmatch(final_url)
            if not match:
                raise SystemExit(f"could not determine latest release tag from {final_url}")
            return match.group(1)
        if final_url != url:
            raise SystemExit(f"unexpected release URL: {final_url}")
        return resp.read().decode("utf-8", errors="replace")


class ReleaseLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        if tag == "a" and len(self.tags) < 5:
            href = dict(attrs).get("href") or ""
            path = href.removeprefix("https://github.com")
            if path.startswith(TAG_PATH):
                candidate = path[len(TAG_PATH):]
                if DESKTOP.fullmatch(candidate) and candidate not in self.tags:
                    self.tags.append(candidate)


class AssetRows(HTMLParser):
    """Bind one exact download link to the digest in its own complete list item."""

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.in_row = False
        self.sha256 = None

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            if self.in_row:
                raise SystemExit("nested or unclosed release asset row")
            self.in_row = True
            self.links = []
            self.digests = set()
        if tag == "a":
            href = (dict(attrs).get("href") or "").removeprefix("https://github.com")
            if href == self.path and not self.in_row:
                raise SystemExit(f"missing asset row for {self.path}")
            if self.in_row and "/releases/download/" in href:
                self.links.append(href)
        if self.in_row:
            for _, value in attrs:
                if value:
                    self.handle_data(value)

    def handle_data(self, data):
        if self.in_row:
            # GitHub repeats the same digest in the text and clipboard attributes.
            self.digests.update(re.findall(r"\bsha256:(\S*)", data))

    def handle_endtag(self, tag):
        if tag != "li" or not self.in_row:
            return
        self.in_row = False
        if self.path not in self.links:
            return
        if self.sha256 or self.links != [self.path]:
            raise SystemExit(f"ambiguous asset row for {self.path}")
        if len(self.digests) != 1:
            raise SystemExit(f"missing or ambiguous SHA-256 for {self.path}")
        self.sha256 = self.digests.pop()
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise SystemExit(f"invalid SHA-256 for {self.path}")


def candidates():
    latest = fetch("/latest")
    if DESKTOP.fullmatch(latest):
        yield latest
    # Mobile releases can be newer than the most recent desktop build.
    links = ReleaseLinks()
    links.feed(fetch(""))
    links.close()
    for tag in links.tags:
        if tag != latest:
            yield tag


def resolve(arch: str) -> dict[str, str]:
    if arch not in ("amd64", "arm64"):
        raise SystemExit(f"unsupported architecture: {arch}")

    for tag in candidates():
        version = tag[1:]
        path = f"/{REPO}/releases/download/{tag}/orca-ide_{version}_{arch}.deb"
        rows = AssetRows(path)
        rows.feed(fetch(f"/expanded_assets/{tag}"))
        rows.close()
        if rows.in_row:
            raise SystemExit(f"unclosed release asset row for {tag}")
        if rows.sha256:
            return {"version": version, "url": f"https://github.com{path}", "sha256": rows.sha256}
    raise SystemExit(f"no Orca desktop {arch} .deb with SHA-256 found")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: resolve.py amd64|arm64")
    try:
        print(json.dumps(resolve(sys.argv[1])))
    except OSError as exc:
        raise SystemExit(f"could not fetch Orca releases: {exc}") from exc


if __name__ == "__main__":
    main()
