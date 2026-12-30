"""Offline protocol tests. Set CODEX_RESET_LIVE=1 for a read-only CLI smoke test."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import server

HERE = Path(__file__).resolve().parent
NOW = 1800000000
MARKER = "private@example.invalid"
MAIN = {
    "limitId": "codex", "planType": "plus", "limitName": MARKER,
    "primary": {"usedPercent": 28, "windowDurationMins": 300, "resetsAt": NOW + 30},
    "secondary": {"usedPercent": 100, "windowDurationMins": 10080, "resetsAt": NOW - 30},
    "credits": {"balance": "25.50", "unlimited": False, "hasCredits": True},
}
SUMMARY = {
    "availableCount": 3,
    "credits": [{"id": MARKER, "title": MARKER, "description": MARKER,
                 "grantedAt": NOW - 50, "expiresAt": NOW + 400,
                 "status": "available", "resetType": "codexRateLimits"}],
}
PAYLOAD = {
    "rateLimits": MAIN, "accountId": MARKER, "rateLimitResetCredits": SUMMARY,
    "rateLimitsByLimitId": {"codex": MAIN, "spark": {"primary": {"usedPercent": 5}}},
    "rateLimitUpsell": {"message": MARKER}, "future": MARKER,
}
FORECAST = {"schemaVersion": 1, "publishedAt": NOW - 1, "predictedAt": NOW + 30, "expiresAt": NOW + 500}

# A real pair of pipes catches ordering, missing flushes and partial-frame hangs.
FAKE_CLI = r'''
import json, os, sys, time
def read():
    return json.loads(sys.stdin.readline())
def send(**frame):
    print(json.dumps(frame), flush=True)
assert sys.argv[1:] == ["app-server"]
init = read()
assert init["method"] == "initialize"
assert init["params"]["clientInfo"]["name"] == "codex-reset"
assert init["params"]["clientInfo"]["version"]
send(method="account/updated", params={"email": "private@example.invalid"})
send(id=99, result={})
send(id=init["id"], result={"userAgent":"test"})
assert read() == {"method": "initialized"}
req = read()
assert req["method"] == "account/rateLimits/read" and req["params"] == {}
mode = os.environ["MODE"]
if mode == "timeout":
    print("{", end="", flush=True)
    time.sleep(30)
elif mode == "bad":
    print("private@example.invalid", flush=True)
elif mode == "eof":
    sys.exit(1)
elif mode in ("auth", "rpc"):
    msg = "Not logged in" if mode == "auth" else "Service unavailable"
    send(id=req["id"], error={"code":-32000,"message":msg+" private@example.invalid"})
else:
    send(id=req["id"], result=json.loads(os.environ["PAYLOAD"]))
sys.stdin.read()
'''


class StdioTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        cli = self.root / "codex"
        cli.write_text("#!" + sys.executable + "\n" + FAKE_CLI)
        cli.chmod(0o700)
        env = patch.dict(os.environ, HOME=str(self.root), PATH=str(self.root),
                         MODE="ok", PAYLOAD=json.dumps(PAYLOAD), CODEX_RESET_FORECAST_FILE="",
                         MAGVAULT_QUOTA_RESET_FEED_URL=server.FEED_URL)
        env.start()
        self.addCleanup(env.stop)
        cache = patch.object(server, "CACHE", {})
        cache.start()
        self.addCleanup(cache.stop)
        public = patch.object(server, "fetch_json", side_effect=OSError("offline"))
        self.fetch = public.start()
        self.addCleanup(public.stop)

    def test_handshake_and_cleanup(self):
        real = subprocess.Popen
        launched = []

        def spawn(*args, **kwargs):
            launched.append(real(*args, **kwargs))
            return launched[-1]

        with patch.object(server.subprocess, "Popen", spawn):
            self.assertEqual(server.read_usage(), PAYLOAD)
            os.environ["MODE"] = "timeout"
            start = time.monotonic()
            with self.assertRaisesRegex(server.UsageError, "timeout"):
                server.read_usage(timeout=0.18)
            self.assertLess(time.monotonic() - start, 2)
        for proc in launched:
            self.assertIsNotNone(proc.returncode)
            self.assertTrue(proc.stdin.closed and proc.stdout.closed)
            with self.assertRaises(ChildProcessError):
                os.waitpid(proc.pid, os.WNOHANG)

    def test_forecast_survives_timeout(self):
        path = self.root / ".cache/magvault/codex-reset-forecast.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(FORECAST))
        path.chmod(0o600)
        with patch.object(server, "read_usage", side_effect=server.UsageError("timeout")), \
                patch.object(server.time, "time", return_value=NOW):
            reply = server.answer({"method": "tools/call", "params": {"name": "codex_rate_limits"}})
        self.assertFalse(reply["isError"])
        report = reply["structuredContent"]
        self.assertEqual(report["localCodex"], {"available": False, "errorCode": "timeout"})
        self.assertEqual(report["forecast"]["predictedAt"], NOW + 30)
        self.assertIn("file", [item["origin"] for item in report["dailyForecast"]])

    def test_safe_errors(self):
        for mode, expected in [("bad", "invalid"), ("eof", "unavailable"),
                               ("auth", "auth"), ("rpc", "unavailable")]:
            with self.subTest(mode=mode):
                os.environ["MODE"] = mode
                report = server.fetch_all()
                self.assertEqual(report["localCodex"], {"available": False, "errorCode": expected})
                self.assertNotIn(MARKER, json.dumps(report))
        (self.root / "codex").unlink()
        with patch.object(server, "find_codex", return_value=None):
            self.assertEqual(server.fetch_all()["localCodex"]["errorCode"], "missing")

    def test_public_feed_and_refresh(self):
        sources = server.public_sources()
        event = {"provider": "openai", "kind": "promo_boost", "status": "active",
                 "title_en": "Double usage", "occurred_at": NOW - 60}
        data = {
            sources["feed"]: {"ok": True, "schema_version": 1,
                              "events": [event, {**event, "expires_at": NOW}]},
            sources["anthropic_summary"]: {"status": {"indicator": "minor"}},
            sources["openai_summary"]: {"status": {"indicator": "none"}},
            sources["google"]: [{"external_desc": "Gemini", "begin": NOW - 5, "severity": "high"}],
        }
        self.fetch.side_effect = data.get
        with patch.object(server.time, "time", return_value=NOW):
            report = server.fetch_all()
            self.assertTrue(report["cloudAvailable"])
            self.assertEqual({key: value["status"] for key, value in report["providers"].items()},
                             {"anthropic": "degraded", "openai": "operational", "google": "outage"})
            self.assertEqual([e["title"] for e in report["events"]], ["Gemini", "Double usage"])
            self.assertTrue(report["localCodex"]["available"])
            os.environ["MODE"] = "auth"
            self.assertEqual(server.fetch_all()["localCodex"]["errorCode"], "auth")
            self.assertEqual(self.fetch.call_count, len(sources))
            reply = server.answer({"method": "tools/call", "params": {
                "name": "codex_rate_limits", "arguments": {"force": True}}})
            self.assertFalse(reply["isError"])
            self.assertEqual(self.fetch.call_count, 2 * len(sources))

    def test_mcp_framing(self):
        def frame(i, method, **params):
            return json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params})

        name = "codex_rate_limits"
        lines = [
            "{", frame(1, "initialize", protocolVersion="2025-06-18"),
            '{"jsonrpc":"2.0","method":"notifications/initialized"}',
            frame(2, "tools/list"), frame(3, "tools/call", name=name, arguments={}),
            frame(4, "tools/call", name=name, arguments={"path": MARKER}),
            frame(5, "ping"), frame(6, "unknown"),
        ]
        # This subprocess uses the real clock, so keep its credit in the future.
        credit = {**SUMMARY["credits"][0], "expiresAt": int(time.time()) + 400}
        os.environ["PAYLOAD"] = json.dumps({
            **PAYLOAD, "rateLimitResetCredits": {**SUMMARY, "credits": [credit]},
        })
        # Exercise the real stdio loop without contacting public endpoints.
        start = "import server; server.fetch_json = lambda url: None; server.main()"
        proc = subprocess.run([sys.executable, "-B", "-c", start], cwd=HERE,
                              input="\n".join(lines) + "\n", text=True, capture_output=True,
                              check=True, timeout=3)
        self.assertEqual(proc.stderr, "")
        self.assertNotIn(MARKER, proc.stdout)
        out = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([item["id"] for item in out], [None, 1, 2, 3, 4, 5, 6])
        self.assertTrue(all(item["jsonrpc"] == "2.0" for item in out))
        self.assertEqual(out[0]["error"]["code"], -32700)
        self.assertEqual(out[1]["result"]["protocolVersion"], "2025-06-18")
        manifest = json.loads((HERE / "plugin.json").read_text())
        self.assertEqual(out[1]["result"]["serverInfo"]["version"], manifest["version"])
        self.assertEqual(out[2]["result"]["tools"][0]["name"], name)
        tool = out[3]["result"]
        self.assertFalse(tool["isError"])
        self.assertEqual(tool["structuredContent"], json.loads(tool["content"][0]["text"]))
        self.assertEqual(tool["structuredContent"]["resetCredits"]["availableCount"], 3)
        self.assertTrue(out[4]["result"]["isError"])
        self.assertEqual(out[5]["result"], {})
        self.assertEqual(out[6]["error"]["code"], -32601)

    def test_forecast(self):
        path = self.root / ".cache/magvault/codex-reset-forecast.json"
        self.assertIsNone(server.read_forecast(NOW))
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(FORECAST))
        path.chmod(0o600)
        self.assertEqual(server.read_forecast(NOW), {k: v for k, v in FORECAST.items() if k != "schemaVersion"})
        for changes in ({"schemaVersion": True}, {"verified": True}, {"body": MARKER},
                        {"predictedAt": NOW}, {"publishedAt": NOW + 1},
                        {"expiresAt": NOW + 90000}, {"expiresAt": None}, {"predictedAt": MARKER}):
            path.write_text(json.dumps({**FORECAST, **changes}))
            self.assertIsNone(server.read_forecast(NOW))
        for raw in (b"{", b"\xff", b" " * 4097 + json.dumps(FORECAST).encode()):
            path.write_bytes(raw)
            self.assertIsNone(server.read_forecast(NOW))
        path.write_text(json.dumps(FORECAST))
        path.chmod(0o666)
        self.assertIsNone(server.read_forecast(NOW))
        path.chmod(0o600)
        target = path.rename(self.root / "other")
        path.symlink_to(target)
        self.assertIsNone(server.read_forecast(NOW))
        path.unlink()
        os.mkfifo(path)
        self.assertIsNone(server.read_forecast(NOW))


class NormalizationTests(unittest.TestCase):
    def test_full_snapshot(self):
        report = server.normalize(PAYLOAD, NOW)
        self.assertNotIn(MARKER, json.dumps(report))
        main = report["rateLimits"]
        self.assertEqual(main["planType"], "plus")
        self.assertEqual(main["credits"], MAIN["credits"])
        self.assertEqual(main["primary"], {
            **MAIN["primary"], "remainingPercent": 72, "secondsUntilReset": 30,
            "resetsAtIso": "2027-01-15T08:00:30+00:00",
        })
        self.assertEqual(main["secondary"]["secondsUntilReset"], 0)
        self.assertEqual(main["secondary"]["remainingPercent"], 0)
        self.assertEqual(report["rateLimitsByLimitId"]["spark"]["primary"]["remainingPercent"], 95)
        summary = report["resetCredits"]
        self.assertEqual(summary["availableCount"], 3)
        self.assertIsNone(summary["totalCount"])
        self.assertEqual(summary["credits"], [{"grantedAt": NOW - 50, "expiresAt": NOW + 400,
                                              "status": "available", "resetType": "codexRateLimits"}])

    def test_optional_counts_and_missing_detail(self):
        for rows in (None, []):
            summary = {"availableCount": 0, "totalCount": 4, "consumedCount": 3,
                       "expiredCount": 1, "credits": rows}
            report = server.normalize({"rateLimits": {}, "resetCredits": summary}, NOW)
            self.assertEqual(report["resetCredits"], {**summary, "credits": [], "stale": False})
            self.assertIsNone(report["rateLimits"]["secondary"])

    def test_stale_available_credit_invalidates_counts(self):
        for expires, status in ((NOW - 1, "expired"), (NOW, "expired"), ("bad", "unknown")):
            with self.subTest(expires=expires):
                summary = {
                    "availableCount": 2, "expiredCount": 1, "consumedCount": 3, "totalCount": 6,
                    "credits": [{"status": "available", "expiresAt": expires},
                                {"status": "available", "expiresAt": NOW + 1}],
                }
                result = server.normalize({"resetCredits": summary}, NOW)["resetCredits"]
                self.assertTrue(result["stale"])
                self.assertIsNone(result["availableCount"])
                self.assertIsNone(result["expiredCount"])
                self.assertEqual(result["consumedCount"], 3)
                self.assertEqual(result["totalCount"], 6)
                self.assertEqual([row["status"] for row in result["credits"]], [status, "available"])

    def test_malformed_and_private_fields(self):
        with self.assertRaises(server.UsageError):
            server.normalize({"rateLimits": []}, NOW)
        report = server.normalize({
            "rateLimits": {"planType": MARKER, "limitId": MARKER,
                           "primary": {"usedPercent": True}, "secondary": {"usedPercent": 101, "resetsAt": 10**20},
                           "credits": {"balance": MARKER, "unlimited": True}},
            "rateLimitsByLimitId": {MARKER: {}, "sk-test": {}, "x": []},
            "rateLimitResetCredits": {"availableCount": -1, "credits": [None, {"status": MARKER}]}
        }, NOW)
        self.assertNotIn(MARKER, json.dumps(report))
        self.assertNotIn("sk-test", json.dumps(report))
        self.assertIsNone(report["rateLimits"]["primary"])
        self.assertIsNone(report["rateLimits"]["secondary"])
        self.assertIsNone(report["resetCredits"])
        self.assertIsNone(server.epoch(10**20))
        self.assertTrue(report["rateLimits"]["credits"]["unlimited"])
        self.assertEqual(server.epoch("2027-01-15T08:00:30Z"), NOW + 30)
        self.assertIsNone(server.epoch("2027-01-15T08:00:30"))


@unittest.skipUnless(os.environ.get("CODEX_RESET_LIVE") == "1" and shutil.which("codex"),
                     "opt in with CODEX_RESET_LIVE=1 and install Codex CLI")
class LiveTests(unittest.TestCase):
    def test_account_shape(self):
        report = server.fetch_all(fetcher=lambda url: None)
        if report["localCodex"].get("errorCode") == "auth":
            self.skipTest("Codex sign-in required")
        self.assertTrue(report["localCodex"]["available"], report["localCodex"].get("errorCode"))
        self.assertTrue(isinstance(report.get("rateLimits"), dict))
        self.assertTrue(isinstance(report.get("rateLimitsByLimitId"), dict))
        for key in ("primary", "secondary"):
            value = report["rateLimits"][key]
            if value is not None:
                self.assertTrue(0 <= value["remainingPercent"] <= 100)
        summary = report["resetCredits"]
        if summary is not None:
            self.assertIsInstance(summary["stale"], bool)
            if summary["stale"]:
                self.assertIsNone(summary["availableCount"])
                self.assertIsNone(summary["expiredCount"])
            elif summary["availableCount"] is not None:
                self.assertIsInstance(summary["availableCount"], int)


if __name__ == "__main__":
    unittest.main()
