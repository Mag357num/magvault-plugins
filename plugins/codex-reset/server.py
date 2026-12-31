#!/usr/bin/env python3
"""Combine public bonus quota forecasts and history with optional local usage over MCP."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack
import base64
import gzip
from io import BytesIO
from email.utils import parsedate_to_datetime
import hashlib
import math
from tempfile import TemporaryDirectory
from threading import Lock, Semaphore
from urllib.error import HTTPError
import json
import os
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlsplit, unquote
from urllib.request import HTTPRedirectHandler, Request, build_opener, getproxies
from statistics import median

VERSION = "0.7.0"
CLIENT = {"name": "codex-reset", "version": VERSION}
TOOL = {
    "name": "codex_rate_limits",
    "description": "Read OpenAI, Anthropic and Google bonus reset forecasts, reset credits, temporary boosts, compensation history and recurring natural resets for local T3 and CLI accounts.",
    "inputSchema": {
        "type": "object", "additionalProperties": False,
        "properties": {"force": {"type": "boolean"},
                       "scope": {"type": "string", "enum": ["all", "public", "accounts"]}},
    },
    "annotations": {"readOnlyHint": True},
}
NOTIFY_TOOL = {
    "name": "codex_reset_notifications",
    "description": "Read structured alerts for newly announced future bonus quota resets without polling local CLI accounts.",
    "inputSchema": {
        "type": "object", "additionalProperties": False,
        "properties": {
            "force": {"type": "boolean"},
            "locale": {"type": "string", "maxLength": 32},
        },
    },
    "annotations": {"readOnlyHint": True},
    "_meta": {"ui": {"visibility": ["app"]}},
}
PLANS = set("""
    free go plus pro prolite promax team self_serve_business_prolite
    self_serve_business_usage_based business ent26 hc_consumption law finserv
    enterprise_cbp_automation enterprise_cbp_usage_based enterprise edu edu_plus
    edu_pro sci sci_plus unknown
""".split())
FEED_HOST = "cage-private-activation.liuweining930905.workers.dev"
FEED_URL = f"https://{FEED_HOST}/v1/quota-resets/feed"
AIHOT = {key: f"https://aihot.news/api/v1/{name}-resets" for key, name in
         (("openai", "codex"), ("google", "antigravity"), ("anthropic", "claude"))}
FETCH_HOSTS = {FEED_HOST, "aihot.news"}
LINK_HOSTS = frozenset({
    "aihot.news", "support.claude.com", "www.anthropic.com", "claude.com",
    "help.openai.com", "developers.openai.com", "openai.com", "ai.google.dev",
    "aistudio.google.com", "cloud.google.com", "support.google.com", "blog.google",
    "antigravity.google", "x.com", "twitter.com", "github.com",
})
RESERVED = re.compile(r"(?<![a-z0-9])(cage|guest|vm)(?![a-z0-9])|virtual machine|虚拟机|客机", re.I)
TIMEOUT = 5
PUBLIC_TTL = 600
CACHE_TTL = 600
AGY_LIMIT = Semaphore(2)
loaded_path = None
POOL = ThreadPoolExecutor(max_workers=3)
CACHE = {}


class UsageError(Exception):
    """Only a fixed error code may cross the protocol boundary."""


def messages(stream, deadline):
    # Read raw chunks so a partial line can't block past the common deadline.
    buffer = bytearray()
    while True:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([stream], [], [], left)[0]:
            raise UsageError("timeout")
        chunk = os.read(stream.fileno(), 65536)
        if not chunk:
            raise UsageError("invalid" if buffer else "unavailable")
        buffer.extend(chunk)
        if len(buffer) > 1 << 20:
            raise UsageError("invalid")
        *lines, buffer = buffer.split(b"\n")
        for line in lines:
            if time.monotonic() >= deadline:
                raise UsageError("timeout")
            if line.strip():
                yield json.loads(line)


def rpc_result(replies, request_id):
    for reply in replies:
        if not isinstance(reply, dict):
            raise UsageError("invalid")
        if reply.get("id") != request_id or "method" in reply:
            continue
        if "error" in reply:
            # Upstream diagnostics can contain personal information. Never relay them.
            error = reply["error"]
            if isinstance(error, dict) and (
                error.get("code") in (401, 403) or
                re.search(r"unauth|not authenticated|login|log(?:ged)? in|sign(?:ed)? in|"
                          r"requires? .*auth|authentication required|chatgpt account|401\b",
                          str(error.get("message", "")), re.I)
            ):
                raise UsageError("auth")
            raise UsageError("unavailable")
        if not isinstance(reply.get("result"), dict):
            raise UsageError("invalid")
        return reply["result"]
    raise UsageError("invalid")


def find_codex():
    binary = shutil.which("codex")
    if binary:
        return binary
    home = Path.home()
    dirs = [home / ".local/bin", home / ".npm-global/bin", Path("/usr/local/bin"),
            home / ".bun/bin", home / ".volta/bin"]
    dirs.extend(sorted(home.glob(".nvm/versions/node/*/bin"), reverse=True))
    return shutil.which("codex", path=os.pathsep.join(map(str, dirs)))


def read_usage(timeout=7, *, codex_home=None):
    binary = find_codex()
    if not binary:
        raise FileNotFoundError
    # Node-based launchers may also need a sibling executable.
    env = os.environ.copy()
    if codex_home is not None:
        env["CODEX_HOME"] = str(codex_home)
    env["PATH"] = os.path.dirname(os.path.abspath(binary)) + os.pathsep + env.get("PATH", os.defpath)
    deadline = time.monotonic() + timeout
    proc = subprocess.Popen(
        [binary, "app-server"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, start_new_session=True, bufsize=0,
    )
    try:
        def send(**frame):
            proc.stdin.write((json.dumps(frame) + "\n").encode())

        replies = messages(proc.stdout, deadline)
        send(id=1, method="initialize", params={"clientInfo": CLIENT})
        rpc_result(replies, 1)
        send(method="initialized")
        send(id=2, method="account/rateLimits/read", params={})
        return rpc_result(replies, 2)
    finally:
        # Give a responsive CLI a short chance to exit on EOF within the budget.
        proc.stdin.close()
        try:
            proc.wait(timeout=max(0, min(0.15, deadline - time.monotonic())))
        except subprocess.TimeoutExpired:
            # Some launchers wrap the executable, so terminate the process group.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
        finally:
            proc.stdout.close()


def count(value):
    if type(value) is int and 0 <= value <= 2**53 - 1:
        return value


def epoch(value):
    if type(value) is int and 0 <= value <= 253402300799:
        return value
    if isinstance(value, str) and len(value) <= 40:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                return epoch(int(dt.timestamp()))
        except (ValueError, OverflowError, OSError):
            pass


def window(value, now):
    if not isinstance(value, dict) or type(value.get("usedPercent")) is not int:
        return None
    used = value["usedPercent"]
    if not 0 <= used <= 100:
        return None
    reset = epoch(value.get("resetsAt"))
    return {
        "usedPercent": used, "remainingPercent": 100 - used,
        "windowDurationMins": count(value.get("windowDurationMins")) or None,
        "resetsAt": reset,
        "resetsAtIso": datetime.fromtimestamp(reset, timezone.utc).isoformat() if reset is not None else None,
        "secondsUntilReset": max(0, reset - now) if reset is not None else None,
    }


def credits(value):
    if not isinstance(value, dict):
        return None
    balance = value.get("balance")
    if not isinstance(balance, str) or not re.fullmatch(r"-?[0-9]{1,16}(\.[0-9]{1,12})?", balance):
        balance = None
    if balance is None and not any(type(value.get(k)) is bool for k in ("unlimited", "hasCredits")):
        return None
    return {
        "balance": balance,
        **{k: value[k] if type(value.get(k)) is bool else None for k in ("unlimited", "hasCredits")},
    }


def reset_credits(value, now):
    if not isinstance(value, dict):
        return None
    # Detail rows can be capped. Neither their length nor status implies historical totals.
    result = {key + "Count": count(value.get(key + "Count", value.get(key)))
              for key in ("available", "total", "consumed", "expired")}
    rows = value.get("credits")
    details = []
    stale = False
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            status = row.get("status")
            if status not in ("available", "redeeming", "redeemed", "expired", "consumed"):
                continue
            expires = epoch(row.get("expiresAt"))
            if status == "available" and row.get("expiresAt") is not None:
                if expires is None or expires <= now:
                    stale = True
                    status = "expired" if expires is not None else "unknown"
            if len(details) < 100:
                details.append({
                    "status": status,
                    "resetType": "codexRateLimits" if row.get("resetType") == "codexRateLimits" else "unknown",
                    "grantedAt": epoch(row.get("grantedAt")),
                    "expiresAt": expires,
                })
    if not any(v is not None for v in result.values()) and not details:
        return None
    if stale:
        result["availableCount"] = result["expiredCount"] = None
    return {**result, "credits": details, "stale": stale}


def bucket_id(value):
    # Only short model slugs, never display names, opaque IDs or free-form text.
    if (isinstance(value, str) and len(value) <= 64
            and re.match(r"^(codex|gpt|spark|o[0-9]|default|model|other)([._-]|$)", value)
            and re.fullmatch(r"[a-z][a-z0-9]{0,15}(?:[._-][a-z0-9]{1,16})*", value)
            and not RESERVED.search(value) and not PRIVATE.search(value)
            and not re.search(r"(^|[._-])(token|secret|key|sk|uid|acct|user)([._-]|$)", value)):
        return value


def snapshot(value, now):
    plan = value.get("planType")
    return {
        "limitId": bucket_id(value.get("limitId")),
        "planType": plan if isinstance(plan, str) and plan in PLANS else None,
        "primary": window(value.get("primary"), now),
        "secondary": window(value.get("secondary"), now),
        "credits": credits(value.get("credits")),
    }


def normalize(data, now):
    main = data.get("rateLimits", {}) if isinstance(data, dict) else None
    if not isinstance(main, dict):
        raise UsageError("invalid")
    buckets = {}
    raw = data.get("rateLimitsByLimitId")
    if isinstance(raw, dict):
        for key, value in raw.items():
            if not isinstance(value, dict):
                continue
            name = bucket_id(key) or f"bucket-{len(buckets) + 1}"
            buckets[name] = snapshot(value, now)
            if len(buckets) == 64:
                break
    fallback = main.get("rateLimitResetCredits", main.get("resetCredits"))
    resets = data.get("rateLimitResetCredits", data.get("resetCredits", fallback))
    summary = snapshot(main, now)
    resets = reset_credits(resets, now)
    if not resets and not any(s["primary"] or s["secondary"] or s["credits"]
                              for s in [summary, *buckets.values()]):
        raise UsageError("invalid")
    return {"rateLimits": summary, "rateLimitsByLimitId": buckets, "resetCredits": resets}


def read_forecast(now):
    """Accept only a fresh, schema-checked projection. Signature checks belong upstream."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        with ExitStack() as handles:
            path = Path(os.environ.get("CODEX_RESET_FORECAST_FILE") or
                        Path.home() / ".cache/magvault/codex-reset-forecast.json").expanduser()
            if not path.is_absolute() or ".." in path.parts:
                return None
            folder = None
            for part in path.parent.parts:
                folder = os.open(part, flags | os.O_DIRECTORY, dir_fd=folder)
                handles.callback(os.close, folder)
            fd = os.open(path.name, flags, dir_fd=folder)
            handles.callback(os.close, fd)
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_mode & 0o022 or info.st_size > 4096):
                return None
            raw = os.read(fd, 4097)
            if len(raw) > 4096:
                return None
            data = json.loads(raw)
        if not isinstance(data, dict) or set(data) != {"schemaVersion", "publishedAt", "predictedAt", "expiresAt"}:
            return None
        if count(data["schemaVersion"]) != 1:
            return None
        published, predicted, expires = (epoch(data[key]) for key in ("publishedAt", "predictedAt", "expiresAt"))
        if None not in (published, predicted, expires) and published <= now < predicted <= expires <= published + 86400:
            return {"publishedAt": published, "predictedAt": predicted, "expiresAt": expires}
    except (OSError, ValueError, RecursionError, RuntimeError):
        return None


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def allowed(url, hosts):
    if not isinstance(url, str) or len(url) > 1024 or re.search(r"[\s\\\x00-\x1f\x7f]", url):
        return False
    try:
        parsed = urlsplit(url)
        return parsed.scheme == "https" and parsed.netloc in hosts and not parsed.fragment
    except ValueError:
        return False


def fetch_json(url, etag="", metadata=None):
    if not allowed(url, FETCH_HOSTS) or "@" in getproxies().get("https", ""):
        raise ValueError("Invalid public endpoint or proxy")
    headers = {"Accept": "application/json", "Accept-Encoding": "gzip", "User-Agent": "aihot-api/2.0.0"}
    if etag:
        headers["If-None-Match"] = etag
    with build_opener(NoRedirects()).open(Request(url, headers=headers), timeout=TIMEOUT) as response:
        if metadata is not None:
            metadata.update({k.lower(): v for k, v in response.headers.items()})
        raw = response.read((4 << 20) + 1)
        if len(raw) > 4 << 20:
            raise ValueError("Response too large")
        if response.headers.get("Content-Encoding", "").lower() == "gzip":
            with gzip.GzipFile(fileobj=BytesIO(raw)) as stream:
                raw = stream.read((8 << 20) + 1)
            if len(raw) > 8 << 20:
                raise ValueError("Response too large")
        return json.loads(raw)


def retry_deadline(value, now):
    try:
        seconds = int(value) if value.isdigit() else int(parsedate_to_datetime(value).timestamp()) - now
        return now + max(PUBLIC_TTL, seconds)
    except (TypeError, ValueError, OverflowError, AttributeError, OSError):
        return now + PUBLIC_TTL


def safe_etag(value):
    if (isinstance(value, str) and re.fullmatch(r'(?:W/)?"[a-zA-Z0-9._:-]{1,160}"', value)
            and clean_public_text(value)):
        return value
    return ""


def read_provider(key, force, fetcher):
    now = int(time.time())
    saved = CACHE.get(key, {})
    body = saved.get("body")
    if now < saved.get("retryAfter", 0) or (not force and body is not None and
            0 <= now - saved["fetchedAt"] < saved["maxAge"]):
        return saved
    headers = {}
    try:
        url = AIHOT[key]
        try:
            data = fetcher(url) if fetcher else fetch_json(url, saved.get("etag", ""), headers)
            body = project_feed(data)
        except HTTPError as exc:
            if exc.code == 429:
                return {**saved, "retryAfter": retry_deadline((exc.headers or {}).get("Retry-After", ""), now)}
            if exc.code != 304 or body is None:
                raise
            headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
            headers.setdefault("etag", saved.get("etag"))
        control = headers.get("cache-control", "")
        match = re.search(r"(?:^|,)\s*max-age\s*=\s*(\d+)", control, re.I)
        ttl = max(PUBLIC_TTL, int(match[1]) if match else saved.get("maxAge", 0))
        return {"body": body, "etag": safe_etag(headers.get("etag")), "fetchedAt": int(time.time()),
                "maxAge": ttl, "retryAfter": 0, "noStore": "no-store" in control.lower()}
    except Exception:
        return {**saved, "retryAfter": now + PUBLIC_TTL}


def collect_sources(force, fetcher):
    override = os.environ.get("MAGVAULT_QUOTA_RESET_FEED_URL")
    sources = {}
    if not override:
        jobs = {key: POOL.submit(read_provider, key, force, fetcher) for key in AIHOT}
        for key, job in jobs.items():
            saved = job.result()
            if saved.get("noStore"):
                CACHE.pop(key, None)
            else:
                CACHE[key] = saved
            if saved.get("body") is not None:
                sources[key] = saved["body"]
        if sources:
            return sources
    url = override or FEED_URL
    if not allowed(url, {FEED_HOST}):
        return {}
    now = time.monotonic()
    cached = CACHE.get("feed")
    if cached and cached[0] == url and not force and now - cached[1] < PUBLIC_TTL:
        return {"feed": cached[2]}
    try:
        feed = (fetcher or fetch_json)(url)
    except Exception:
        feed = None
    CACHE["feed"] = (url, now, feed)
    return {"feed": feed}


ACCOUNT_POOL = ThreadPoolExecutor(max_workers=12)
ACCOUNT_CACHE = {}
CACHE_LOCK = Lock()
PROVIDERS = {"codex": "Codex", "claudeAgent": "Claude", "antigravity": "Antigravity"}
AGY_TOKEN = "antigravity-oauth-token"
PRIVATE = re.compile(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}|[a-f0-9]{16,}|"
                     r"\b(?:sk-|eyJ|ya29\.|ghp_|Bearer |user[_-]|acct[_-]|oauth|token|secret)|"
                     r"[/\\](?:home|Users)[/\\]|[A-Za-z0-9_-]{25,}", re.I)


def mapping(value):
    return value if isinstance(value, dict) else {}


def safe_home(value):
    if not isinstance(value, (str, Path)) or re.match(r"~[^/]", str(value)):
        return None
    try:
        path = Path(value).expanduser()
        if path.is_absolute() and ".." not in path.parts and not any(p.is_symlink() for p in (path, *path.parents)):
            return path
    except (OSError, RuntimeError, ValueError):
        pass


def read_private(path, limit=512 * 1024):
    """Open each component without following links. Return a snapshot and its change key."""
    if not path or not path.is_absolute() or ".." in path.parts:
        return None, None
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        with ExitStack() as stack:
            folder = None
            for part in path.parent.parts:
                folder = os.open(part, flags | os.O_DIRECTORY, dir_fd=folder)
                stack.callback(os.close, folder)
            fd = os.open(path.name, flags, dir_fd=folder)
            with os.fdopen(fd, "rb") as file:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size > limit or info.st_nlink != 1:
                    return None, None
                raw = file.read(limit + 1)
                if len(raw) != info.st_size:
                    return None, None
                digest = hashlib.sha256(f"{info.st_mtime_ns}:{info.st_size}:".encode() + raw).digest()
                return raw, digest
    except (ValueError, OSError):
        return None, None


def decode_object(raw):
    try:
        return mapping(json.loads(raw)) if raw else {}
    except (ValueError, RecursionError):
        return {}


def account_label(value, fallback):
    if isinstance(value, str) and not re.search(r"[^\w .()+#-]", value):
        value = value.strip()
        if 0 < len(value) <= 32 and not RESERVED.search(value) and not PRIVATE.search(value):
            return value
    return fallback


def discover_accounts():
    home = Path.home()
    root = safe_home(os.environ.get("T3CODE_HOME") or home / ".t3")
    userdata = root / "userdata" if root else None
    settings = userdata / "settings.json" if userdata else None
    instances = decode_object(read_private(settings, 2 << 20)[0]).get("providerInstances")
    codex = safe_home(os.environ.get("CODEX_HOME") or home / ".codex")
    claude = safe_home(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
    agy = home / ".gemini/antigravity-cli"
    source = "t3"
    if not isinstance(instances, dict):
        if not settings or os.path.lexists(settings):
            return "none", [], []
        source, instances = "local", {}
        if codex and (find_codex() or (codex / "auth.json").is_file()):
            instances["codex"] = {"driver": "codex"}
        if claude and ((claude / ".credentials.json").is_file() or (claude / ".claude.json").is_file()
                       or claude == home / ".claude" and (home / ".claude.json").is_file()):
            instances["claudeAgent"] = {"driver": "claudeAgent"}
        if find_agy() and (agy / AGY_TOKEN).is_file():
            instances["antigravity"] = {"driver": "antigravity"}

    accounts, others, labels, suffixes = [], [], set(), {}
    for name, cfg in instances.items():
        if not isinstance(cfg, dict) or cfg.get("enabled", True) is False:
            continue
        driver = cfg.get("driver")
        if not isinstance(driver, str) or not re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,31}", driver):
            continue
        if RESERVED.search(driver) or PRIVATE.search(driver) or re.search(r"[\ud800-\udfff]", name):
            continue
        key = hashlib.sha256(f"{source}:{driver}:{name}".encode()).hexdigest()[:16]
        if driver not in PROVIDERS and len(others) >= 32:
            continue
        base = account_label(cfg.get("displayName"), PROVIDERS.get(driver, driver))
        label, index = base, suffixes.get(base, 1)
        while label in labels:
            index += 1
            label = f"{base[:26]} #{index}"
        suffixes[base] = index
        labels.add(label)
        identity = {"accountKey": key, "driver": driver, "label": label}
        config = mapping(cfg.get("config"))
        custom = config.get("homePath")
        if driver == "codex":
            custom = custom or config.get("shadowHomePath") or cfg.get("shadowHomePath")
            if custom:
                folder = safe_home(custom)
            elif name == "codex":
                folder = codex
            elif name not in (".", "..") and re.fullmatch(r"[A-Za-z0-9._-]{1,80}", name):
                folder = safe_home(userdata / "providers/codex" / name / "shadow")
            else:
                folder = None
        elif driver == "claudeAgent":
            folder = safe_home(custom) if custom else claude
        elif driver == "antigravity":
            profile = hashlib.sha256(name.encode()).hexdigest()
            folder = safe_home(agy if source == "local" else
                               userdata / "providers/antigravity" / profile / "antigravity-acp")
        else:
            others.append(identity)
            continue
        accounts.append((identity, folder, driver == "codex" and name == "codex"))
    return source if accounts or others or source == "t3" else "none", accounts, others


def codex_subscription(raw):
    tokens = mapping(decode_object(raw).get("tokens"))
    claims = {}
    token = tokens.get("id_token")
    if isinstance(token, str) and token.count(".") == 2:
        payload = token.split(".")[1]
        try:
            claims = mapping(decode_object(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
                             .get("https://api.openai.com/auth"))
        except ValueError:
            pass
    plan = claims.get("chatgpt_plan_type")
    until = epoch(claims.get("chatgpt_subscription_active_until"))
    sub = {"status": "unavailable", "startedAt": epoch(claims.get("chatgpt_subscription_active_start")),
           "planType": plan if isinstance(plan, str) and plan in PLANS else None}
    if until is not None:
        sub.update(status="official", expiresAt=until)
    return sub, epoch(claims.get("chatgpt_subscription_last_checked"))


def quota_window(key, group, kind, label, data):
    return {"id": key, "group": group, "kind": kind, "label": label, **data,
            "idle": data["resetsAt"] is None and data["remainingPercent"] == 100}


def measurement(used, at, minutes, now):
    return window({"usedPercent": max(0, min(100, round(used))), "resetsAt": at,
                   "windowDurationMins": minutes}, now)


def find_agy():
    dirs = [Path.home() / ".local/bin", Path.home() / ".antigravity/bin",
            "/usr/local/bin", "/opt/homebrew/bin", "/usr/bin"]
    return shutil.which("agy") or shutil.which("agy", path=os.pathsep.join(map(str, dirs)))


def run_agy(name, raw):
    binary = find_agy()
    if not binary:
        raise FileNotFoundError
    with TemporaryDirectory() as temp:
        target = Path(temp) / ".gemini/antigravity-cli" / name
        target.parent.mkdir(parents=True, mode=0o700)
        with open(target, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
            file.write(raw)
        if name.endswith("-unified"):
            target.with_name(name + "-session").touch(mode=0o600)
        env = dict(os.environ, HOME=temp, XDG_CONFIG_HOME=temp + "/.config", XDG_CACHE_HOME=temp + "/.cache")
        proc = subprocess.Popen([binary, "usage", "--json"], cwd=temp, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True)
        try:
            output, diagnostics = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            raise UsageError("timeout") from None
        if b"contact your administrator for usage details" in (output + diagnostics).lower():
            raise UsageError("unsupported")
        return decode_object(output)


def agy_windows(result, now):
    if "contact your administrator for usage details" in str(result).lower():
        raise UsageError("unsupported")
    data = mapping(mapping(mapping(result).get("command")).get("data"))
    windows = []
    for group in rows(data.get("groups")):
        for row in rows(group.get("buckets")):
            key = row.get("id", row.get("bucket_id"))
            fraction = row.get("remaining_fraction")
            if (not isinstance(key, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", key)
                    or PRIVATE.search(key) or RESERVED.search(key)
                    or type(fraction) not in (int, float) or not 0 <= fraction <= 1):
                continue
            family = key.split("-")[0]
            kind, minutes = ("weekly", 10080) if key.endswith("-weekly") else (
                ("session", 300) if key.endswith("-5h") else ("other", None))
            value = measurement(100 - round(fraction * 100), row.get("reset_time"), minutes, now)
            windows.append(quota_window(key, family if family in ("gemini", "3p") else "other",
                                        kind, key, value))
    return windows[:64]


def fetch_claude_oauth_usage(access_token):
    if "@" in getproxies().get("https", ""):
        raise UsageError("unavailable")
    request = Request("https://api.anthropic.com/api/oauth/usage", headers={
        "Authorization": "Bearer " + access_token, "anthropic-beta": "oauth-2025-04-20",
        "User-Agent": "claude-code/2.1.273", "Accept": "application/json"})
    with build_opener(NoRedirects()).open(request, timeout=6) as response:
        raw = response.read((1 << 20) + 1)
        if len(raw) > 1 << 20:
            raise UsageError("invalid")
        return decode_object(raw)


def claude_windows(result, now):
    data = mapping(result)
    windows = {}

    def append(key, row, label):
        used = row.get("utilization")
        if row.get("active") is False or type(used) not in (float, int) or not math.isfinite(used):
            return
        short = key == "five_hour"
        value = measurement(used, row.get("resets_at", row.get("resetsAt")), 300 if short else 10080, now)
        windows[key] = quota_window(key, "claude", "session" if short else "weekly", label, value)

    for key, label in (("five_hour", "5h"), ("seven_day", "7d"),
                       ("seven_day_sonnet", "Sonnet"), ("seven_day_opus", "Opus")):
        append(key, mapping(data.get(key)), label)
    for row in rows(data.get("limits")):
        if row.get("kind") != "weekly_scoped" or row.get("active") is False:
            continue
        name = (row.get("model_display_name") or row.get("modelDisplayName") or row.get("display_name")
                or row.get("displayName") or row.get("model"))
        if isinstance(name, str) and re.fullmatch(r"(?:Claude )?(?:Sonnet|Opus|Haiku)(?:[ .-]\d{1,2})*", name, re.I):
            append("seven_day_" + name.lower().removeprefix("claude ").replace(" ", "_"), row, name)
    return list(windows.values())[:64]


def claude_subscription(folder, oauth):
    raw = read_private(folder / ".claude.json", 2 << 20)[0]
    if raw is None and folder == Path.home() / ".claude":
        raw = read_private(Path.home() / ".claude.json", 2 << 20)[0]
    meta = mapping(decode_object(raw).get("oauthAccount"))

    def slug(value):
        if (isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", value)
                and not RESERVED.search(value) and not PRIVATE.search(value)):
            return value
    sub = {"status": "unavailable", "planType": slug(oauth.get("subscriptionType")),
           "billingType": slug(meta.get("billingType"))}
    created, trial = epoch(meta.get("subscriptionCreatedAt")), epoch(meta.get("claudeCodeTrialEndsAt"))
    if trial is not None:
        sub.update(status="official_trial", expiresAt=trial, startedAt=created)
    elif created is not None:
        sub.update(status="created_only", startedAt=created)
    return sub, slug(meta.get("organizationType"))


def cache_path():
    return safe_home(os.environ.get("CODEX_RESET_CACHE_FILE") or Path.home() / ".cache/magvault/codex-reset-cache.json")


def restore_windows(values, now):
    result = []
    for row in rows(values)[:130]:
        fields = [row.get(k) for k in ("id", "group", "kind", "label")]
        if not all(isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_. -]{1,80}", v)
                   and not PRIVATE.search(v) and not RESERVED.search(v) for v in fields):
            continue
        value = window(row, now)
        if value:
            result.append(quota_window(*fields, value))
    return result


def load_cache(path):
    global loaded_path
    if loaded_path == path and (CACHE or ACCOUNT_CACHE):
        return
    CACHE.clear()
    ACCOUNT_CACHE.clear()
    loaded_path = path
    data = decode_object(read_private(path, 32 << 20)[0])
    now = int(time.time())
    for key in AIHOT:
        row = mapping(mapping(data.get("public")).get(key))
        if not row:
            continue
        entry = {"retryAfter": epoch(row.get("retryAfter")) or 0}
        if row.get("body") and type(row.get("fetchedAt")) is int and epoch(row["fetchedAt"]) is not None:
            try:
                body = project_feed(row["body"])
            except (ValueError, OverflowError):
                continue
            entry.update(body=body, fetchedAt=row["fetchedAt"], etag=safe_etag(row.get("etag")),
                         maxAge=max(PUBLIC_TTL, count(row.get("maxAge")) or 0))
        CACHE[key] = entry
    for key, row in mapping(data.get("accounts")).items():
        digest = mapping(row).get("credentialDigest")
        fetched = epoch(mapping(row).get("fetchedAt"))
        if (not re.fullmatch("[a-f0-9]{16}", key) or not isinstance(digest, str)
                or not re.fullmatch("[a-f0-9]{64}", digest) or fetched is None or not 0 <= now - fetched < CACHE_TTL):
            continue
        windows = restore_windows(row.get("windows"), now)
        if windows:
            ACCOUNT_CACHE[key] = (digest, fetched, windows)


def save_cache(path):
    """Pin the parent directory for creation, cleanup and atomic replacement."""
    if not path or not path.name:
        return
    with CACHE_LOCK:
        data = {"public": {key: CACHE[key] for key in AIHOT if key in CACHE},
                "accounts": {key: {"credentialDigest": digest, "fetchedAt": fetched, "windows": windows}
                             for key, (digest, fetched, windows) in ACCOUNT_CACHE.items()}}
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    try:
        with ExitStack() as stack:
            parent = None
            for part in path.parent.parts:
                try:
                    folder = os.open(part, flags, dir_fd=parent)
                except FileNotFoundError:
                    os.mkdir(part, 0o700, dir_fd=parent)
                    folder = os.open(part, flags, dir_fd=parent)
                parent = folder
                stack.callback(os.close, folder)
            try:
                info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                    return
            except FileNotFoundError:
                pass
            name = ".reset-" + os.urandom(12).hex()
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
                os.replace(name, path.name, src_dir_fd=parent, dst_dir_fd=parent)
            finally:
                try:
                    os.unlink(name, dir_fd=parent)
                except FileNotFoundError:
                    pass
    except (OSError, ValueError):
        pass


def cached_windows(key, digest, force, probe, public):
    with CACHE_LOCK:
        cached = ACCOUNT_CACHE.pop(key, None)
        if not digest:
            raise UsageError("auth")
        digest = digest.hex()
        if cached and (not force or public) and cached[0] == digest and 0 <= time.time() - cached[1] < CACHE_TTL:
            ACCOUNT_CACHE[key] = cached
            return cached[2]
    if public:
        raise UsageError("pending")
    windows = probe()
    if not windows:
        raise UsageError("invalid")
    if key:
        with CACHE_LOCK:
            ACCOUNT_CACHE[key] = (digest, int(time.time()), windows)
    return windows


def limited_agy(runner, name, raw):
    with AGY_LIMIT:
        return agy_windows(runner(name, raw), int(time.time()))


def failure(account, code):
    status = {"auth": "unauthenticated", "unsupported": "unsupported"}.get(code, "error")
    return {**account, "status": status, "errorCode": code}, {}


def empty_account(identity):
    return {**identity, "status": "ok", "windows": [], "subscription": {"status": "unavailable"}}


def probe_account(spec, force, reader, claude_fetcher, agy_runner, scope):
    identity, folder, primary = spec
    account = empty_account(identity)
    key, driver = identity["accountKey"], identity["driver"]
    now = int(time.time())
    try:
        if folder is None:
            return failure(account, "invalid")
        if driver == "codex":
            path = folder / "auth.json"
            raw, digest = read_private(path)
            if raw is None and os.path.lexists(path):
                with CACHE_LOCK:
                    ACCOUNT_CACHE.pop(key, None)
                return failure(account, "invalid")
            sub, checked = codex_subscription(raw)
            account.update(subscription=sub, subscriptionLastChecked=checked)
            personal = {}

            def codex_windows():
                data = reader() if primary and reader else read_usage(codex_home=folder)
                personal.update(normalize(data, int(time.time())))
                main = personal["rateLimits"]
                sub["planType"] = sub["planType"] or main["planType"]
                account.update(credits=main["credits"], resetCredits=personal["resetCredits"])
                main_id = main["limitId"] or "codex"
                buckets = personal["rateLimitsByLimitId"]
                windows = []
                for name, kind, label in (("primary", "session", "5h"), ("secondary", "weekly", "7d")):
                    value = main[name] or buckets.get(main_id, {}).get(name)
                    if value:
                        windows.append(quota_window(name, "codex", kind, label, value))
                    for model, bucket in buckets.items():
                        if model != main_id and bucket[name]:
                            windows.append(quota_window(f"{model}-{name}", "model", kind, model, bucket[name]))
                return windows

            # The legacy full call also supplies balances and credit details, which never go to disk.
            if scope == "all" or not digest:
                with CACHE_LOCK:
                    ACCOUNT_CACHE.pop(key, None)
                if scope == "public":
                    raise UsageError("pending")
                account["windows"] = codex_windows()
                if digest and key and account["windows"]:
                    with CACHE_LOCK:
                        ACCOUNT_CACHE[key] = (digest.hex(), int(time.time()), account["windows"])
            else:
                account["windows"] = cached_windows(key, digest, force, codex_windows, scope == "public")
            return account, personal
        if driver == "antigravity":
            name = AGY_TOKEN
            if os.environ.get("AGY_UNIFIED_LOGIN", "").strip().lower() in ("", "1", "true", "on"):
                if (read_private(folder / (name + "-unified-session"))[0] is not None
                        and (folder / (name + "-unified")).is_file()):
                    name += "-unified"
            raw, digest = read_private(folder / name)
            account["windows"] = cached_windows(key, digest if raw else None, force,
                lambda: limited_agy(agy_runner, name, raw), scope == "public")
        else:
            raw, digest = read_private(folder / ".credentials.json")
            oauth = mapping(decode_object(raw).get("claudeAiOauth"))
            sub, org = claude_subscription(folder, oauth)
            account.update(subscription=sub, organizationType=org)
            token, expires = oauth.get("accessToken"), oauth.get("expiresAt")
            if type(expires) in (int, float) and expires >= 10**12:
                expires = int(expires / 1000)
            if (not isinstance(token, str) or not token.strip()
                    or expires is not None and (epoch(expires) or 0) <= now):
                digest = None
            account["windows"] = cached_windows(key, digest, force,
                lambda: claude_windows(claude_fetcher(token), now), scope == "public")
        return account, {}
    except FileNotFoundError:
        code = "missing"
    except HTTPError as exc:
        code = "auth" if exc.code in (401, 403) else "unavailable"
    except UsageError as exc:
        if str(exc) == "pending":
            return {**account, "status": "pending"}, {}
        code = str(exc) if str(exc) in ("auth", "invalid", "timeout", "unsupported") else "unavailable"
    except TimeoutError:
        code = "timeout"
    except (ValueError, RecursionError):
        code = "invalid"
    except Exception:
        code = "unavailable"
    return failure(account, code)


# Public notices may include official handles. Reject private contact details,
# credential formats and local paths before truncation can obscure a match.
PUBLIC_HANDLE = (r"@(?:thsottiaux|ajambrosino|_mohansolo|claudedevs|lydiahallie|"
                 r"AnthropicAI|claudeai|OpenAIDevs|GoogleAI)")
SENSITIVE_TEXT = re.compile(
    rf"[\w.+-]@|(?!{PUBLIC_HANDLE}(?![\w-]|\.\w))@|"
    r"[/\\](?:home|Users|root|tmp|private|etc|var|opt)[/\\]|[a-z]:\\|~[/\\]|"
    r"\b(?:sk-[\w-]{8,}|ya29\.|eyJ[\w-]+\.|Bearer\s+\S+|gh[pousr]_\w+|"
    r"(?:access[_-]?token|token|api[_-]?key|secret)\s*[:=]\s*\S+)|"
    r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", re.I)


def clean(value, length=220):
    if not isinstance(value, str):
        return ""
    if SENSITIVE_TEXT.search(value):
        return ""
    text = " ".join(value.split())[:length]
    if RESERVED.search(text) or re.search(r"[\ud800-\udfff\u202a-\u202e\u2066-\u2069]", text):
        return ""
    return text


def rows(values):
    return [v for v in values if isinstance(v, dict)] if isinstance(values, list) else []


TYPES = ("direct_reset", "reset_credit", "promo_boost", "incident_compensation")
PHASES = ("announced", "rolling_out", "confirmed", "expired")
BASES = ("official_exact", "official_window", "historical_estimate")
NAMES = {"openai": "Codex", "anthropic": "Claude", "google": "Antigravity"}


PUBLIC_PRIVATE = re.compile(
    r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[a-z]{2,}|\b(?:sk-|ya29\.|eyJ|Bearer\s|gh[pousr]_)|"
    r"(?:token|secret|api[_-]?key)\s*[:=]|[/\\](?:home|Users|root|tmp|private|etc|var|opt)[/\\]|[a-z]:\\|~[/\\]|"
    r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}|"
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]", re.I)
DISPLAY_NAMES = {"thsottiaux": "Tibo", "ajambrosino": "Andrew", "_mohansolo": "Varun",
                 "claudedevs": "ClaudeDevs", "lydiahallie": "Lydia", "openaidevs": "OpenAI Developers",
                 "anthropicai": "Anthropic", "claudeai": "Claude", "googleai": "Google AI"}
BEIJING = timezone(timedelta(hours=8))


def clean_public_text(value, max_len=2400):
    if not isinstance(value, str) or len(value) > 65536 or RESERVED.search(value) or PUBLIC_PRIVATE.search(value):
        return ""
    text = value.strip().replace("\r\n", "\n").replace("\r", "\n")[:max_len]
    return "" if RESERVED.search(text) else text


def public_url(value):
    if (allowed(value, LINK_HOSTS) and not urlsplit(value).query and clean_public_text(value, 1024)
            and clean_public_text(unquote(value), 1024)):
        return value


def project_post(post, nested=False):
    handle = clean_public_text(post.get("author"), 64).lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{1,32}", handle):
        handle = ""
    item = {"id": clean_public_text(post.get("id"), 80), "author": handle,
            "displayName": DISPLAY_NAMES.get(handle.lower(), handle),
            "text": clean_public_text(post.get("fullText") or post.get("text")),
            "originalText": clean_public_text(post.get("fullOriginalText") or post.get("originalText")),
            "url": public_url(post.get("url"))}
    if nested:
        item["relation"] = "quote" if post.get("relation") == "quote" else "reply"
    else:
        item.update(publishedAt=epoch(post.get("publishedAt")), stage=clean_public_text(post.get("stage"), 60),
                    context=[project_post(c, True) for c in rows(post.get("context"))[:5]])
    return item


def date_string(value):
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return datetime.fromisoformat(value).date().isoformat()
        except ValueError:
            pass


def project_feed(data):
    """Keep only public fields. Reapply the same projection to untrusted disk snapshots."""
    if not isinstance(data, dict) or count(data.get("schemaVersion")) != 1 or not isinstance(data.get("events"), list):
        raise ValueError("Invalid public feed")
    events = []
    for event in rows(data["events"]):
        if event.get("type") not in TYPES or event.get("status") not in ("confirmed", "announced"):
            continue
        p = mapping(event.get("presentation"))
        view = {k: clean_public_text(p.get(k), 600) for k in
                ("phase", "scopeLabel", "audienceZh", "productsZh", "exceptionsZh", "roundId")}
        view.update(formUnclear=p.get("formUnclear") is True, expired=p.get("expired") is True,
                    scopeKnown=p.get("scopeKnown") is True, startedAt=epoch(p.get("startedAt")),
                    reportedAt=epoch(p.get("reportedAt")))
        if isinstance(p.get("receipt"), dict):
            receipt = p["receipt"]
            observed = mapping(receipt.get("observed"))
            view["receipt"] = {"day": date_string(receipt.get("day")), "verifiedAt": epoch(receipt.get("verifiedAt")),
                               "observed": {k: epoch(observed.get(k)) for k in ("from", "through")}}
        item = {k: clean_public_text(event.get(k), 256) for k in ("id", "title", "scope", "status", "type")}
        item.update(presentation=view, occurredOn=date_string(event.get("occurredOn")),
                    confirmedAt=epoch(event.get("confirmedAt")), createdAt=epoch(event.get("createdAt")),
                    url=public_url(event.get("url")), posts=[project_post(post) for post in rows(event.get("posts"))[:10]])
        for name in ("schedule", "estimate"):
            period = mapping(event.get(name))
            item[name] = {"label": clean_public_text(period.get("label"), 256),
                          "from": epoch(period.get("from")), "through": epoch(period.get("through"))}
        events.append(item)
    return {"schemaVersion": 1, "checkedAt": epoch(data.get("checkedAt")), "events": events}


def public_items(provider, body):
    for event in body["events"]:
        p = event["presentation"]
        receipt = p.get("receipt")
        confirmed = (event["status"] == "confirmed" or receipt is not None or
                     p["phase"] in ("completed", "received", "mostly", "in_progress"))
        if not confirmed and (p["phase"] != "announced" or p["expired"]):
            continue
        observed = (receipt or {}).get("observed", {})
        schedule = event["schedule"]
        day = None
        if confirmed:
            day = event["occurredOn"] or (receipt or {}).get("day")
            at = next((v for v in (event["confirmedAt"], p["startedAt"], event["createdAt"]) if v is not None), None)
        else:
            at = schedule["from"] if schedule["from"] is not None else event["createdAt"]
        if not day and at is None:
            continue
        if day:
            midnight = int(datetime.fromisoformat(day).replace(tzinfo=BEIJING).timestamp())
            at = next((v for v in (observed.get("through"), event["confirmedAt"], p["reportedAt"],
                       p["startedAt"], at) if v is not None and midnight <= v < midnight + 86400), midnight)
        else:
            try:
                day = datetime.fromtimestamp(at, BEIJING).date().isoformat()
            except (ValueError, OverflowError, OSError):
                continue
        note = ""
        if observed.get("from") and observed.get("through"):
            note = "实测到账 " + "–".join(datetime.fromtimestamp(observed[k], BEIJING).strftime("%H:%M")
                                     for k in ("from", "through"))
        yield {"provider": provider, "origin": "aihot", "id": event["id"], "roundId": p["roundId"] or event["id"],
               "day": day, "occurredAt": at, "formUnclear": p["formUnclear"], "resetType": event["type"], "title": event["title"],
               "phase": "confirmed" if confirmed else "announced", "sourceUrl": event["url"], "url": event["url"],
               "windowStartAt": schedule["from"], "windowEndAt": schedule["through"],
               "scheduleLabel": schedule["label"], "estimateLabel": event["estimate"]["label"],
               "receiptNoteZh": note, "scopeKnown": p["scopeKnown"], "scope": p["scopeLabel"] or event["scope"],
               "audienceZh": p["audienceZh"], "productsZh": p["productsZh"], "exceptionsZh": p["exceptionsZh"],
               "posts": event["posts"]}


def cloud_items(values, now, forecast=False):
    for item in rows(values)[:100]:
        provider, kind, status = (clean(item.get(k)) for k in ("provider", "kind", "status"))
        if provider not in AIHOT or kind not in ("global_reset", *TYPES):
            continue
        reset_type = item.get("reset_type", "direct_reset" if kind == "global_reset" else kind)
        if reset_type not in TYPES or status not in ("active", "upcoming", "completed"):
            continue
        fields = ("occurred_at", "expected_at", "expires_at", "window_start_at", "window_end_at")
        times = [epoch(item.get(k)) for k in fields]
        if any(item.get(k) is not None and v is None for k, v in zip(fields, times)):
            continue
        at, expected, expires, start, end = times
        expected = expected or start
        if at is None or (end is not None and (start or expected or 0) > end):
            continue
        phase = item.get("phase", "announced" if status == "upcoming" else "rolling_out")
        if phase not in PHASES:
            continue
        if status == "completed":
            phase = "confirmed"
        elif phase != "confirmed" and ((expires is not None and expires <= now)
                or (end is not None and end <= now) or ((forecast or phase == "announced" or item.get("is_forecast"))
                and expected is not None and (end or expected) <= now)):
            phase = "expired"
        if forecast and phase in ("announced", "rolling_out") and (not expected or not item.get("is_forecast", 1)):
            continue
        title, zh = clean(item.get("title_en")), clean(item.get("title_zh"))
        if not (title or zh):
            continue
        url = clean(item.get("source_url"), 1024)
        author = clean(item.get("author_handle"))
        basis = item.get("estimate_basis")
        if basis not in BASES:
            basis = ("historical_estimate" if item.get("confidence") in ("estimated", "high", "medium", "low")
                     else "official_window" if end else "official_exact")
        yield {
            "id": clean(item.get("id"), 64), "provider": provider, "kind": kind, "status": status, "origin": "cloud",
            "title": title or zh, "titleZh": zh or title, "summary": clean(item.get("summary_en"), 800),
            "summaryZh": clean(item.get("summary_zh"), 800), "occurredAt": at,
            "expectedAt": expected, "expiresAt": expires, "resetType": reset_type,
            "windowStartAt": start, "windowEndAt": end, "estimateBasis": basis,
            "phase": phase, "expired": phase == "expired",
            "scope": clean(item.get("scope_en"), 240), "scopeZh": clean(item.get("scope_zh"), 240),
            "scopeKnown": item.get("scope_known", 1) in (True, 1),
            "authorHandle": author if re.fullmatch(PUBLIC_HANDLE, author, re.I) else "",
            "receiptNote": clean(item.get("receipt_note_en"), 800), "receiptNoteZh": clean(item.get("receipt_note_zh"), 800),
            "sourceLabel": clean(item.get("source_label"), 120),
            "sourceUrl": url if allowed(url, LINK_HOSTS) else None,
            "confidence": clean(item.get("confidence"), 32),
        }


def statistics(events, now, full=None):
    # AIHOT keeps corrections and receipts of uncertain type on the calendar.
    # Count each identified round just once, and only when its form is known.
    seen = set()
    past = []
    for e in sorted(events, key=lambda item: item["occurredAt"]):
        if e["phase"] != "confirmed" or e["occurredAt"] > now or e.get("formUnclear"):
            continue
        if e.get("roundId"):
            key = (e["provider"], e["resetType"], e["roundId"])
            if key in seen:
                continue
            seen.add(key)
        past.append(e)
    latest = max((e["occurredAt"] for e in past), default=None)
    cutoff = (datetime.fromtimestamp(now, BEIJING).date() - timedelta(days=89)).isoformat()
    confirmed = [e for e in past if (e["day"] >= cutoff if e.get("day") else e["occurredAt"] >= now - 90 * 86400)]
    times = [e["occurredAt"] for e in confirmed if e["resetType"] == "direct_reset"]
    counts = dict(zip(TYPES, ("directReset", "resetCredit", "promoBoost", "incidentCompensation")))
    result = {"days": 90, "total": len(confirmed), "daysSinceLast": (now - latest) // 86400 if latest is not None else None,
              "medianIntervalDays": median((b - a) / 86400 for a, b in zip(times, times[1:])) if len(times) >= 2 else None,
              **{name: sum(e["resetType"] == key for e in confirmed) for key, name in counts.items()}}
    # Only prefer server totals when history may actually have been truncated.
    if len(events) >= 100 and isinstance(full, dict) and full.get("days") == 90:
        totals = {name: count(full.get(key)) for key, name in counts.items()}
        total, days, gap = count(full.get("total")), count(full.get("days_since_last")), full.get("median_interval_days")
        if total == 0 and not past and days is not None and 90 <= days <= now // 86400:
            result["daysSinceLast"] = days
        if (None not in totals.values() and total == sum(totals.values()) and total > len(confirmed)
                and days is not None and days <= 90 and (total < 3 or type(gap) in (float, int) and 0 <= gap <= 90)):
            result.update(totals, total=total, daysSinceLast=days, medianIntervalDays=gap if total >= 3 else None)
    return result


def event_time(event):
    if event["phase"] == "confirmed":
        return event["occurredAt"]
    return event.get("windowStartAt") or event.get("expectedAt") or event["occurredAt"]


def calendar_days(items):
    days = {}
    for item in items:
        day = item.get("day") or datetime.fromtimestamp(event_time(item), BEIJING).date().isoformat()
        days.setdefault(day, []).append(item["resetType"])
    return days


def fetch_all(force=False, *, scope="all", fetcher=None, reader=None, claude_fetcher=None, agy_runner=None):
    deadline = time.monotonic() + (35 if scope == "accounts" else 12)
    path = cache_path()
    load_cache(path)
    before = (dict(CACHE), dict(ACCOUNT_CACHE))
    source, specs, others = discover_accounts()
    with CACHE_LOCK:
        active = {identity["accountKey"] for identity, folder, _ in specs if folder}
        for key in ACCOUNT_CACHE.keys() - active:
            del ACCOUNT_CACHE[key]
    # Retain the original default read even when discovery finds no installed CLI.
    visible = len(specs)
    if scope == "all" and source != "t3" and not any(primary for _, _, primary in specs):
        folder = safe_home(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        specs.append(({"driver": "codex", "accountKey": ""}, folder, True))
    jobs = [ACCOUNT_POOL.submit(probe_account, spec, force, reader, claude_fetcher or fetch_claude_oauth_usage,
                                agy_runner or run_agy, scope) for spec in specs]
    sources = {} if scope == "accounts" else collect_sources(force, fetcher)
    accounts, personal, error = [], {}, "missing"
    done, _ = wait(jobs, timeout=max(0, deadline - time.monotonic()))
    for i, (job, (identity, _, primary)) in enumerate(zip(jobs, specs)):
        if job in done and not job.exception():
            account, result = job.result()
        else:
            job.cancel()
            account, result = failure(empty_account(identity), "timeout")
        if primary:
            personal, error = result, account.get("errorCode")
            if identity["accountKey"]:
                account["primaryAccount"] = True
        if i < visible:
            accounts.append(account)
    now = int(time.time())
    # Align countdowns to checkedAt even when another provider finished later.
    for account in accounts:
        account["windows"] = [dict(w, secondsUntilReset=max(0, w["resetsAt"] - now))
                              if w["resetsAt"] is not None else w for w in account["windows"]]
    if before != (CACHE, ACCOUNT_CACHE):
        save_cache(path)
    report = {"ok": True, "checkedAt": now, "accountsSource": source, "accounts": accounts, "otherInstances": others,
              "accountsPending": any(a["status"] == "pending" for a in accounts)}
    if scope == "accounts":
        return report
    feed = sources.get("feed")
    if not isinstance(feed, dict) or feed.get("ok") is not True or count(feed.get("schema_version")) != 1:
        feed = {}
    events = list(cloud_items(feed.get("events"), now))
    forecasts = []
    for item in cloud_items(feed.get("forecasts"), now, forecast=True):
        (events if item["phase"] in ("expired", "confirmed") else forecasts).append(item)
    providers = {key: {"name": name, "status": "available" if key in sources else "offline"}
                 for key, name in NAMES.items()}
    for key in AIHOT:
        if key in sources:
            for item in public_items(key, sources[key]):
                (events if item["phase"] == "confirmed" else forecasts).append(item)
    forecast = read_forecast(now) if scope == "all" else None
    if forecast:
        forecasts.append({"provider": "openai", "kind": "global_reset", "origin": "file",
                          "resetType": "direct_reset", "phase": "announced", "scopeKnown": False,
                          "estimateBasis": "historical_estimate", "expired": False,
                          "occurredAt": forecast["publishedAt"], "expectedAt": forecast["predictedAt"],
                          "expiresAt": forecast["expiresAt"]})
    if error or not personal:
        local = {"available": False, "errorCode": error or "pending"}
    else:
        local = {"available": True, **personal["rateLimits"], "rateLimitResetCredits": personal["resetCredits"]}
    events.sort(key=event_time, reverse=True)
    forecasts.sort(key=event_time)
    return {**report, "cloudAvailable": bool(feed or any(key in sources for key in AIHOT)),
            "providers": providers, "events": events,
            "stats": statistics(events, now, feed.get("stats")), "calendarDays": calendar_days(events + forecasts),
            "forecasts": forecasts, "dailyForecast": forecasts, "localCodex": local, "forecast": forecast, **personal}


RESET_TYPE_LABELS_ZH = {
    "direct_reset": "额外额度重置",
    "reset_credit": "重置卡",
    "promo_boost": "限时加赠",
    "incident_compensation": "故障补偿",
}
RESET_TYPE_LABELS_EN = {
    "direct_reset": "bonus quota reset",
    "reset_credit": "reset credit",
    "promo_boost": "temporary boost",
    "incident_compensation": "outage compensation",
}


def _is_future_forecast(item, now):
    if not isinstance(item, dict) or item.get("expired") is True:
        return False
    if item.get("phase") not in ("announced", "rolling_out"):
        return False
    end_at = epoch(item.get("windowEndAt"))
    if end_at is not None:
        return end_at > now
    expected_at = epoch(item.get("expectedAt"))
    if expected_at is not None:
        return expected_at > now
    start_at = epoch(item.get("windowStartAt"))
    if start_at is not None:
        return start_at > now
    day = date_string(item.get("day"))
    if day:
        try:
            day_end = int((datetime.fromisoformat(day).replace(tzinfo=BEIJING) + timedelta(days=1)).timestamp())
            return day_end > now
        except ValueError:
            return False
    return False


def _format_forecast_time(item, is_zh):
    if is_zh:
        for field in ("scheduleLabel", "estimateLabel"):
            label = clean(item.get(field), 80)
            if label:
                return label
    ts = epoch(item.get("windowStartAt")) or epoch(item.get("expectedAt"))
    if ts is not None:
        try:
            dt = datetime.fromtimestamp(ts, BEIJING if is_zh else timezone.utc)
            return dt.strftime("%m-%d %H:%M") + (" (北京时间)" if is_zh else " UTC")
        except (ValueError, OverflowError, OSError):
            pass
    day = date_string(item.get("day"))
    return day or ""


def future_reset_notifications(report, now=None, locale="zh-CN"):
    """Build structured, sanitized alerts for newly announced future resets."""
    now = int(time.time()) if now is None else int(now)
    is_zh = isinstance(locale, str) and locale.lower().startswith("zh")
    forecasts = list(rows(mapping(report).get("forecasts")))
    local_forecast = read_forecast(now)
    if local_forecast and not any(item.get("origin") == "file" for item in forecasts):
        forecasts.append({
            "provider": "openai",
            "kind": "global_reset",
            "origin": "file",
            "resetType": "direct_reset",
            "phase": "announced",
            "scopeKnown": False,
            "estimateBasis": "historical_estimate",
            "expired": False,
            "occurredAt": local_forecast["publishedAt"],
            "expectedAt": local_forecast["predictedAt"],
            "expiresAt": local_forecast["expiresAt"],
        })
    alerts = []
    seen_keys = set()
    for item in forecasts:
        if not _is_future_forecast(item, now):
            continue
        provider = item.get("provider")
        if provider not in NAMES:
            continue
        reset_type = item.get("resetType") if item.get("resetType") in TYPES else "direct_reset"
        ident = clean(item.get("roundId") or item.get("id") or "", 80)
        if ident:
            dedupe_key = f"{provider}:{reset_type}:{ident}"
        else:
            anchor = (
                epoch(item.get("expectedAt"))
                or epoch(item.get("windowStartAt"))
                or epoch(item.get("windowEndAt"))
                or date_string(item.get("day"))
                or epoch(item.get("occurredAt"))
                or 0
            )
            origin = clean(item.get("origin") or "forecast", 24) or "forecast"
            dedupe_key = f"{provider}:{reset_type}:{origin}:{anchor}"
        if dedupe_key in seen_keys:
            continue
        seen_keys.add(dedupe_key)

        provider_name = NAMES[provider]
        if is_zh:
            kind_label = RESET_TYPE_LABELS_ZH.get(reset_type, "额外额度重置")
            title = clean(f"{provider_name} 新{kind_label}预告", 100)
            parts = []
            when = _format_forecast_time(item, True)
            if when:
                parts.append(when)
            raw_summary = clean(item.get("titleZh") or item.get("title") or item.get("audienceZh") or "", 120)
            if raw_summary and raw_summary not in parts:
                parts.append(raw_summary)
            body = clean(" · ".join(parts), 240) if parts else f"发现新的 {provider_name} {kind_label}预告，点击打开重置预告查看详情。"
        else:
            kind_label = RESET_TYPE_LABELS_EN.get(reset_type, "bonus quota reset")
            title = clean(f"{provider_name}: upcoming {kind_label}", 100)
            parts = []
            when = _format_forecast_time(item, False)
            if when:
                parts.append(when)
            raw_summary = clean(item.get("title") or "", 120)
            if raw_summary and raw_summary not in parts:
                parts.append(raw_summary)
            body = clean(" · ".join(parts), 240) if parts else f"New upcoming {provider_name} {kind_label}. Click to open Reset Forecast."
        if not title:
            continue
        alerts.append({
            "dedupeKey": dedupe_key,
            "title": title,
            "body": body,
            "viewId": "dashboard",
        })
        if len(alerts) >= 10:
            break
    return alerts


def answer(request):
    method = request.get("method")
    params = request.get("params")
    if not isinstance(params, dict):
        params = {}
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}}, "serverInfo": CLIENT}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL, NOTIFY_TOOL]}
    if method == "tools/call" and params.get("name") == TOOL["name"]:
        args = params.get("arguments", {})
        if (not isinstance(args, dict) or set(args) - {"force", "scope"} or type(args.get("force", False)) is not bool
                or args.get("scope", "all") not in ("all", "public", "accounts")):
            return {"isError": True, "content": [{"type": "text", "text": "Invalid refresh options."}]}
        report = fetch_all(**args)
        return {"content": [{"type": "text", "text": json.dumps(report, ensure_ascii=False, separators=(",", ":"))}],
                "structuredContent": report, "isError": False}
    if method == "tools/call" and params.get("name") == NOTIFY_TOOL["name"]:
        args = params.get("arguments", {})
        if (not isinstance(args, dict) or set(args) - {"force", "locale"}
                or type(args.get("force", False)) is not bool
                or not isinstance(args.get("locale", "zh-CN"), str)
                or len(args.get("locale", "zh-CN")) > 32):
            return {"isError": True, "content": [{"type": "text", "text": "Invalid notification check options."}]}
        report = fetch_all(force=args.get("force", False), scope="public")
        payload = {"notifications": future_reset_notifications(report, report.get("checkedAt"), args.get("locale", "zh-CN"))}
        return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}],
                "structuredContent": payload, "isError": False}


def main():
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or "id" not in request:
                continue
            reply["id"] = request["id"]
            result = answer(request)
            if result is None:
                reply["error"] = {"code": -32601, "message": "Method not found"}
            else:
                reply["result"] = result
        except (ValueError, RecursionError):
            reply["error"] = {"code": -32700, "message": "Parse error"}
        except Exception:
            reply["error"] = {"code": -32603, "message": "Internal error"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
