#!/usr/bin/env python3
"""Combine public bonus quota forecasts and history with optional local usage over MCP."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack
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
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, getproxies
from statistics import median

VERSION = "0.3.0"
CLIENT = {"name": "codex-reset", "version": VERSION}
TOOL = {
    "name": "codex_rate_limits",
    "description": "Read OpenAI, Anthropic and Google bonus reset forecasts, reset credits, temporary boosts, compensation history and optional local Codex usage.",
    "inputSchema": {"type": "object", "properties": {"force": {"type": "boolean"}}, "additionalProperties": False},
    "annotations": {"readOnlyHint": True},
}
PLANS = set("""
    free go plus pro prolite promax team self_serve_business_prolite
    self_serve_business_usage_based business ent26 hc_consumption law finserv
    enterprise_cbp_automation enterprise_cbp_usage_based enterprise edu edu_plus
    edu_pro sci sci_plus unknown
""".split())
FEED_HOST = "cage-private-activation.liuweining930905.workers.dev"
FEED_URL = f"https://{FEED_HOST}/v1/quota-resets/feed"
HOSTS = {"anthropic": "status.claude.com", "openai": "status.openai.com",
         "google": "status.cloud.google.com"}
FETCH_HOSTS = {FEED_HOST, *HOSTS.values()}
VIEW = json.loads(Path(__file__).with_name("plugin.json").read_text())["contributes"]["views"][0]
LINK_HOSTS = {urlsplit(pattern).netloc for pattern in VIEW["openUrls"]}
RESERVED = re.compile(r"(?<![a-z0-9])(cage|guest|vm)(?![a-z0-9])|virtual machine|虚拟机|客机", re.I)
TIMEOUT = 5
CACHE_TTL = 180
POOL = ThreadPoolExecutor(max_workers=7)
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


def read_usage(timeout=7):
    binary = find_codex()
    if not binary:
        raise FileNotFoundError
    # Node-based launchers may also need a sibling executable.
    env = os.environ.copy()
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
            and not RESERVED.search(value)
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


def fetch_json(url):
    if not allowed(url, FETCH_HOSTS):
        raise ValueError("Invalid public endpoint")
    # urllib would automatically attach credentials embedded in a proxy address.
    if "@" in getproxies().get("https", ""):
        raise ValueError("Authenticated proxy unavailable for public reads")
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "MagVault-Quota/0.3"})
    with build_opener(NoRedirects()).open(request, timeout=TIMEOUT) as response:
        raw = response.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            raise ValueError("Response too large")
        return json.loads(raw)


def public_sources():
    urls = {"feed": os.environ.get("MAGVAULT_QUOTA_RESET_FEED_URL", FEED_URL),
            "google": f"https://{HOSTS['google']}/incidents.json"}
    for vendor in ("anthropic", "openai"):
        for page in ("summary", "incidents"):
            urls[f"{vendor}_{page}"] = f"https://{HOSTS[vendor]}/api/v2/{page}.json"
    return urls


def collect_sources(force, fetcher, reader):
    # Cache public data only. A sign-out must take effect on the next request.
    local = POOL.submit(reader)
    started = time.monotonic()
    results, jobs = {}, {}
    for key, url in public_sources().items():
        if not allowed(url, FETCH_HOSTS):
            continue
        saved = CACHE.get(key)
        if not force and saved and saved[0] == url and started - saved[1] < CACHE_TTL:
            results[key] = saved[2]
        else:
            jobs[key] = (url, POOL.submit(fetcher, url))
    if jobs:
        done, _ = wait([job for _, job in jobs.values()], timeout=TIMEOUT)
        for key, (url, job) in jobs.items():
            if job in done and not job.exception():
                results[key] = job.result()
            else:
                job.cancel()
            CACHE[key] = (url, started, results.get(key))
    try:
        data = local.result(timeout=max(0, started + 7 - time.monotonic()))
        return results, normalize(data, int(time.time())), None
    except FileNotFoundError:
        code = "missing"
    except UsageError as exc:
        code = str(exc) if str(exc) in ("auth", "invalid", "timeout") else "unavailable"
    except TimeoutError:
        code = "timeout"
    except (ValueError, RecursionError):
        code = "invalid"
    except Exception:
        code = "unavailable"
    return results, {}, code


def clean(value, length=220):
    if not isinstance(value, str):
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
NAMES = {"openai": "OpenAI", "anthropic": "Anthropic", "google": "Google"}


def cloud_items(values, now, forecast=False):
    for item in rows(values)[:100]:
        provider, kind, status = (clean(item.get(k)) for k in ("provider", "kind", "status"))
        if provider not in HOSTS or kind not in ("global_reset", *TYPES):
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
            "authorHandle": author if re.fullmatch(r"@[A-Za-z0-9_.-]{1,40}", author) else "",
            "receiptNote": clean(item.get("receipt_note_en"), 800), "receiptNoteZh": clean(item.get("receipt_note_zh"), 800),
            "sourceLabel": clean(item.get("source_label"), 120),
            "sourceUrl": url if allowed(url, LINK_HOSTS) else None,
            "confidence": clean(item.get("confidence"), 32),
        }


def statistics(events, now, full=None):
    past = [e for e in events if e["phase"] == "confirmed" and e["occurredAt"] <= now]
    latest = max((e["occurredAt"] for e in past), default=None)
    confirmed = sorted((e for e in past if e["occurredAt"] >= now - 90 * 86400), key=lambda e: e["occurredAt"])
    times = [e["occurredAt"] for e in confirmed]
    counts = dict(zip(TYPES, ("directReset", "resetCredit", "promoBoost", "incidentCompensation")))
    result = {"days": 90, "total": len(times), "daysSinceLast": (now - latest) // 86400 if latest is not None else None,
              "medianIntervalDays": median((b - a) / 86400 for a, b in zip(times, times[1:])) if len(times) >= 3 else None,
              **{name: sum(e["resetType"] == key for e in confirmed) for key, name in counts.items()}}
    # Only prefer server totals when history may actually have been truncated.
    if len(events) >= 100 and isinstance(full, dict) and full.get("days") == 90:
        totals = {name: count(full.get(key)) for key, name in counts.items()}
        total, days, gap = count(full.get("total")), count(full.get("days_since_last")), full.get("median_interval_days")
        if total == 0 and not past and days is not None and 90 <= days <= now // 86400:
            result["daysSinceLast"] = days
        if (None not in totals.values() and total == sum(totals.values()) and total > len(times)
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
        day = datetime.fromtimestamp(event_time(item), timezone.utc).date().isoformat()
        days.setdefault(day, []).append(item["resetType"])
    return days


QUOTA_INCIDENT = re.compile(r"\b(?:quotas?|rate[ -]?limit\w*|usage limits?|capacity|billing|429|throttl\w*|resource exhausted)\b", re.I)
GOOGLE_AI = re.compile(r"gemini|vertex\s*ai|generative\s*ai|ai\s*studio|antigravity", re.I)


def official(provider, sources):
    root = f"https://{HOSTS[provider]}/"
    status, events = "offline", []
    if provider == "google":
        incidents = sources.get("google")
        if isinstance(incidents, list) and (not incidents or any(
                item.get("external_desc") or item.get("service_name") for item in rows(incidents))):
            status = "operational"
        for item in rows(incidents):
            title = clean(item.get("external_desc"))
            products = [clean(p.get("title")) for p in rows(item.get("affected_products"))]
            if not GOOGLE_AI.search(" ".join([title, clean(item.get("service_name")), *products])):
                continue
            updates = rows(item.get("updates"))
            update = item.get("most_recent_update")
            if not isinstance(update, dict):
                update = updates[0] if updates else {}
            impact = update.get("status") or item.get("status") or item.get("status_impact")
            resolved = bool(item.get("end")) or impact == "AVAILABLE"
            if not resolved:
                if item.get("severity") == "high" or impact == "SERVICE_OUTAGE":
                    status = "outage"
                elif status != "outage":
                    status = "degraded"
            events.append((item, title, clean(update.get("text"), 360),
                           epoch(item.get("modified")) or epoch(item.get("end")) or epoch(item.get("begin")),
                           "resolved" if resolved else "active"))
    else:
        summary = sources.get(provider + "_summary")
        summary = summary if isinstance(summary, dict) else {}
        indicator = summary.get("status")
        if isinstance(indicator, dict):
            status = {"none": "operational", "minor": "degraded", "maintenance": "degraded",
                      "major": "outage", "critical": "outage"}.get(clean(indicator.get("indicator")), "offline")
        history = sources.get(provider + "_incidents")
        incidents = rows(history.get("incidents")) if isinstance(history, dict) else []
        for item in rows(summary.get("incidents")) + incidents:
            updates = rows(item.get("incident_updates"))
            text = clean(updates[0].get("body"), 360) if updates else ""
            events.append((item, clean(item.get("name")), text,
                           epoch(item.get("updated_at")) or epoch(item.get("created_at")),
                           clean(item.get("status"), 32)))
    unique = {}
    for item, title, text, at, state in events:
        if not title or at is None or not QUOTA_INCIDENT.search(title + " " + text):
            continue
        key = clean(item.get("id"), 80)
        url = root + "incidents/" + key if re.fullmatch(r"[a-zA-Z0-9_-]+", key) else root
        unique.setdefault(key or title, {"provider": provider, "kind": "official_status", "origin": "official",
                                         "title": title, "summary": text, "status": state,
                                         "occurredAt": at, "sourceUrl": url})
    return status, sorted(unique.values(), key=lambda e: e["occurredAt"], reverse=True)[:12]


def fetch_all(force=False, *, fetcher=None, reader=None):
    sources, personal, error = collect_sources(force, fetcher or fetch_json, reader or read_usage)
    now = int(time.time())
    feed = sources.get("feed")
    if not isinstance(feed, dict) or feed.get("ok") is not True or count(feed.get("schema_version")) != 1:
        feed = {}
    events = list(cloud_items(feed.get("events"), now))
    forecasts = []
    for item in cloud_items(feed.get("forecasts"), now, forecast=True):
        (events if item["phase"] in ("expired", "confirmed") else forecasts).append(item)
    providers, incidents = {}, []
    for vendor, name in NAMES.items():
        status, recent = official(vendor, sources)
        incidents.extend(recent)
        providers[vendor] = {"name": name, "status": status, "statusUrl": f"https://{HOSTS[vendor]}/"}
    forecast = read_forecast(now)
    if forecast:
        forecasts.append({"provider": "openai", "kind": "global_reset", "origin": "file",
                          "resetType": "direct_reset", "phase": "announced", "scopeKnown": False,
                          "estimateBasis": "historical_estimate", "expired": False,
                          "occurredAt": forecast["publishedAt"], "expectedAt": forecast["predictedAt"],
                          "expiresAt": forecast["expiresAt"]})
    if error:
        local = {"available": False, "errorCode": error}
    else:
        local = {"available": True, **personal["rateLimits"], "rateLimitResetCredits": personal["resetCredits"]}
    events.sort(key=event_time, reverse=True)
    forecasts.sort(key=event_time)
    return {"ok": True, "checkedAt": now, "cloudAvailable": bool(feed), "providers": providers,
            "events": events, "incidents": sorted(incidents, key=lambda e: e["occurredAt"], reverse=True),
            "stats": statistics(events, now, feed.get("stats")), "calendarDays": calendar_days(events + forecasts),
            "forecasts": forecasts, "dailyForecast": forecasts, "localCodex": local, "forecast": forecast, **personal}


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
        return {"tools": [TOOL]}
    if method == "tools/call" and params.get("name") == TOOL["name"]:
        args = params.get("arguments", {})
        if not isinstance(args, dict) or set(args) - {"force"} or type(args.get("force", False)) is not bool:
            return {"isError": True, "content": [{"type": "text", "text": "Only an optional boolean force is accepted."}]}
        report = fetch_all(force=args.get("force", False))
        return {"content": [{"type": "text", "text": json.dumps(report, ensure_ascii=False, separators=(",", ":"))}],
                "structuredContent": report, "isError": False}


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
