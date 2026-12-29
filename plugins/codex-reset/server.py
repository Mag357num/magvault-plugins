#!/usr/bin/env python3
"""Read Codex usage via a bounded local stdio session and serve it over MCP."""
from contextlib import ExitStack
import json
import os
import re
import select
import signal
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

VERSION = "0.1.1"
CLIENT = {"name": "codex-reset", "version": VERSION}
TOOL = {
    "name": "codex_rate_limits",
    "description": "Read remaining Codex usage, reset windows, credits and an optional daily forecast.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {"readOnlyHint": True},
}
PLANS = set("""
    free go plus pro prolite promax team self_serve_business_prolite
    self_serve_business_usage_based business ent26 hc_consumption law finserv
    enterprise_cbp_automation enterprise_cbp_usage_based enterprise edu edu_plus
    edu_pro sci sci_plus unknown
""".split())
ERRORS = {
    "missing": "Codex CLI was not found. Install it and check PATH.",
    "auth": "Sign in to Codex with a supported account, then refresh.",
    "timeout": "Codex did not respond in time. Try refreshing.",
    "invalid": "Codex returned an unreadable usage response.",
    "unavailable": "Codex usage is unavailable. Try refreshing later.",
}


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


def read_usage(timeout=7):
    deadline = time.monotonic() + timeout
    proc = subprocess.Popen(
        ["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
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
            and not re.search(r"(^|[._-])(cage|guest|vm|token|secret|key|sk|uid|acct|user)([._-]|$)", value)):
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
    resets = data.get("rateLimitResetCredits", data.get("resetCredits", main.get("resetCredits")))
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
            folder = None
            for part in (Path.home() / ".cache", "magvault"):
                folder = os.open(part, flags | os.O_DIRECTORY, dir_fd=folder)
                handles.callback(os.close, folder)
            fd = os.open("codex-reset-forecast.json", flags, dir_fd=folder)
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


def collect():
    try:
        data = read_usage()
        report = normalize(data, int(time.time()))
    except FileNotFoundError:
        report = {"error": "missing"}
    except UsageError as exc:
        report = {"error": exc.args[0]}
    except (ValueError, RecursionError):
        report = {"error": "invalid"}
    except OSError:
        report = {"error": "unavailable"}
    if "error" in report:
        report["message"] = ERRORS[report["error"]]
    now = int(time.time())
    return {**report, "checkedAt": now, "forecast": read_forecast(now)}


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
        if params.get("arguments", {}) != {}:
            return {"isError": True, "content": [{"type": "text", "text": "No arguments expected."}]}
        report = collect()
        return {"content": [{"type": "text", "text": json.dumps(report)}],
                "structuredContent": report, "isError": "error" in report}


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
