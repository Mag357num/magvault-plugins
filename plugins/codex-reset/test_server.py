"""Offline protocol tests. Set CODEX_RESET_LIVE=1 for a read-only CLI smoke test."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import server as reset

ROOT = Path(__file__).resolve().parent


class ResetTests(unittest.TestCase):
    def setUp(self):
        reset.CACHE.clear()
        self.addCleanup(reset.CACHE.clear)
        env = patch.dict(os.environ, {"MAGVAULT_QUOTA_RESET_FEED_URL": reset.FEED_URL,
                                      "CODEX_RESET_FORECAST_FILE": ""})
        env.start()
        self.addCleanup(env.stop)


    def test_recognized_measurements_required(self):
        for data in (None, {}, {"rateLimits": {}}, {"rateLimits": {"primary": {"usedPercent": True}}},
                     {"rateLimits": {"credits": {"balance": "NaN"}}}, {"resetCredits": {"credits": [{}]}}):
            with self.subTest(data=data), self.assertRaisesRegex(reset.UsageError, "invalid"):
                reset.normalize(data, 1)
        for data in ({"rateLimits": {"primary": {"usedPercent": 0}}},
                     {"rateLimits": {"credits": {"hasCredits": False}}}, {"resetCredits": {"totalCount": 0}},
                     {"rateLimitsByLimitId": {"codex": {"secondary": {"usedPercent": 25}}}}):
            self.assertIn("rateLimits", reset.normalize(data, 1))

    def test_capped_details_and_expiry(self):
        row = {"status": "available", "expiresAt": "1970-01-01T01:01:40+01:00"}
        data = {"availableCount": 125, "credits": [row] * 120}
        before = reset.reset_credits(data, 99)
        self.assertEqual(before["availableCount"], 125)
        self.assertEqual(len(before["credits"]), 100)
        for now in (100, 150):
            result = reset.reset_credits(data, now)
            self.assertTrue(result["stale"])
            self.assertIsNone(result["availableCount"])
            self.assertEqual(result["credits"][0]["status"], "expired")
        self.assertIsNone(reset.epoch("2024-01-01T00:00:00"))

    def test_fragmented_cli_and_early_eof(self):
        proc = Mock()
        proc.stdin, proc.stdout = Mock(), Mock()
        chunks = [b'{"id":1,"re', b'sult":{}}\n{"method":"notice"}\n{"id":2,',
                  b'"result":{"rateLimits":{"credits":{"balance":"1"}}}}\n']
        with patch.object(reset, "find_codex", return_value="/test/bin/codex"), \
                patch.object(reset.subprocess, "Popen", return_value=proc), \
                patch.object(reset.select, "select", return_value=([proc.stdout], [], [])), \
                patch.object(reset.os, "read", side_effect=chunks):
            self.assertEqual(reset.read_usage()["rateLimits"]["credits"]["balance"], "1")
            proc.stdin.close.assert_called_once()
            proc.stdout.close.assert_called_once()
        with self.assertRaisesRegex(reset.UsageError, "invalid"):
            reset.rpc_result([{"id": 2, "result": []}], 2)
        with self.assertRaisesRegex(reset.UsageError, "invalid"):
            reset.rpc_result([], 1)

    def test_timeout_and_sanitized_errors(self):
        with patch.object(reset.time, "monotonic", return_value=10), self.assertRaisesRegex(reset.UsageError, "timeout"):
            next(reset.messages(Mock(), 10))
        with self.assertRaisesRegex(reset.UsageError, "^auth$"):
            reset.rpc_result([{"id": 1, "error": {"code": 401, "message": "private"}}], 1)
        with patch.object(reset, "read_forecast", return_value=None):
            for error, code in [(OSError("private"), "unavailable"), (ValueError("private"), "invalid"),
                                (reset.UsageError("timeout"), "timeout")]:
                with patch.object(reset, "read_usage", side_effect=error):
                    result = reset.fetch_all(fetcher=lambda url: None)
                    self.assertEqual(result["localCodex"]["errorCode"], code)
                    self.assertNotIn("error", result)
                    self.assertNotIn("private", str(result))

    def test_private_forecast_expires(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(reset.Path, "home", return_value=Path(tmp)):
            path = Path(tmp) / ".cache/magvault/codex-reset-forecast.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(schemaVersion=1, publishedAt=5, predictedAt=20, expiresAt=25)))
            self.assertIsNotNone(reset.read_forecast(10))
            self.assertIsNone(reset.read_forecast(20))
            self.assertIsNone(reset.read_forecast(25))
            path.chmod(0o666)
            self.assertIsNone(reset.read_forecast(10))

    def test_three_providers_and_announcements(self):
        event = dict(provider="openai", kind="promo_boost", status="active", occurred_at=90,
                     title_en="Double usage", title_zh="双倍额度", summary_en="Two days",
                     source_url="https://openai.com/news/", expires_at=300)
        forecast = dict(event, status="upcoming", expected_at=200, kind="global_reset")
        feed = dict(ok=True, schema_version=1, events=[event, dict(event, expires_at=99)],
                    forecasts=[dict(forecast, provider=p) for p in reset.HOSTS] +
                    [dict(forecast, expected_at=99), dict(forecast, status="completed"), dict(forecast, kind="scheduled_reset")])
        incident = dict(id="a", name="Claude Code rate limits", status="resolved", updated_at=80,
                        incident_updates=[{"body": "Recovered"}])
        data = {
            "feed": feed,
            "anthropic_summary": {"status": {"indicator": "none"}, "incidents": [incident]},
            "anthropic_incidents": {"incidents": [incident]},
            "openai_summary": {"status": {"indicator": "minor"}},
            "openai_incidents": {"incidents": [dict(incident, name="API outage", updated_at=95)]},
            "google": [{"external_desc": "Storage", "begin": 89},
                       {"external_desc": "Regional errors", "begin": 83, "severity": "high",
                        "affected_products": [{"title": "Vertex AI"}]}],
        }
        urls = {url: data[name] for name, url in reset.public_sources().items()}
        usage = {"rateLimits": {"planType": "pro", "primary": {"usedPercent": 33, "resetsAt": 110},
                                "secondary": {"usedPercent": 80, "resetsAt": 210}},
                 "rateLimitResetCredits": {"availableCount": 1, "credits": [
                     {"status": "available", "expiresAt": 99, "secret": "private"}]}}
        with patch.object(reset.time, "time", return_value=100), patch.object(reset, "read_forecast", return_value=None):
            result = reset.fetch_all(fetcher=urls.__getitem__, reader=lambda: usage)
        self.assertTrue(result["cloudAvailable"])
        self.assertEqual({k: p["status"] for k, p in result["providers"].items()},
                         dict(anthropic="operational", openai="degraded", google="outage"))
        self.assertEqual([e["occurredAt"] for e in result["incidents"]], [80])
        self.assertEqual(result["incidents"][0]["summary"], "Recovered")
        self.assertEqual([e["phase"] for e in result["events"]], ["expired", "rolling_out", "expired", "confirmed"])
        self.assertEqual(result["events"][1]["sourceUrl"], event["source_url"])
        self.assertEqual(result["forecasts"], result["dailyForecast"])
        self.assertEqual([f["origin"] for f in result["forecasts"]], ["cloud"] * 3)
        self.assertEqual(result["stats"]["total"], 1)
        self.assertEqual(result["localCodex"]["primary"]["remainingPercent"], 67)
        self.assertEqual(result["rateLimits"]["planType"], "pro")
        self.assertTrue(result["localCodex"]["rateLimitResetCredits"]["stale"])
        self.assertNotIn("private", str(result))

    def test_discovery_without_path(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"HOME": tmp, "PATH": "/nonexistent"}):
            binary = Path(tmp) / ".local/bin/codex"
            binary.parent.mkdir(parents=True)
            binary.touch(mode=0o600)
            self.assertNotEqual(reset.find_codex(), str(binary))
            binary.chmod(0o700)
            self.assertEqual(reset.find_codex(), str(binary))

    def test_bonus_cadence_windows_and_calendar(self):
        now = 1800000000
        def entry(days, kind="direct_reset"):
            return dict(provider="openai", title_en="Bonus", kind="global_reset", status="completed",
                        occurred_at=now-days*86400, reset_type=kind, author_handle="@thsottiaux",
                        receipt_note_zh="已发放", receipt_note_en="Delivered", scope_known=0,
                        source_url="https://x.com/thsottiaux/status/1")
        upcoming = dict(entry(1), phase="rolling_out", status="active", window_start_at=now-50,
                        window_end_at=now+60, estimate_basis="official_window", is_forecast=1)
        feed = dict(ok=True, schema_version=1, forecasts=[upcoming, dict(upcoming, window_end_at=now),
                    dict(upcoming, kind="scheduled_reset"), dict(upcoming, author_handle="invalid", window_end_at=now-100)],
                    events=[entry(91), entry(2), entry(4, "reset_credit"), dict(entry(1), kind="scheduled_reset")])
        with patch.object(reset.time, "time", return_value=now), patch.object(reset, "read_forecast", return_value=None):
            def fetch():
                return reset.fetch_all(True, fetcher=lambda url: feed if url == reset.FEED_URL else None, reader=lambda: {})
            result = fetch()
            self.assertEqual(len(result["forecasts"]), 1)
            row = result["forecasts"][0]
            self.assertFalse(row["scopeKnown"])
            self.assertEqual([row[k] for k in ("phase","estimateBasis","windowStartAt","windowEndAt","authorHandle",
                                               "receiptNote","receiptNoteZh","sourceUrl")],
                             ["rolling_out","official_window",now-50,now+60,"@thsottiaux","Delivered","已发放",upcoming["source_url"]])
            self.assertEqual(result["stats"]["total"], 2)
            self.assertIsNone(result["stats"]["medianIntervalDays"])
            self.assertTrue(result["events"][0]["expired"])
            feed["events"].append(entry(10, "promo_boost"))
            result = fetch()
            self.assertEqual(result["stats"], dict(days=90, total=3, directReset=1, resetCredit=1, promoBoost=1,
                                                   incidentCompensation=0, daysSinceLast=2, medianIntervalDays=4))
            self.assertIn(["reset_credit"], result["calendarDays"].values())
            previous = reset.statistics([dict(phase="confirmed", occurredAt=now-91*86400)], now)
            self.assertEqual((previous["total"], previous["daysSinceLast"]), (0, 91))
            feed["forecasts"] = [dict(upcoming, author_handle="@guest", receipt_note_en="cage",
                                      source_url="https://github.com.bad/test")]
            safe = fetch()["forecasts"][0]
            self.assertEqual((safe["authorHandle"], safe["receiptNote"], safe["sourceUrl"]), ("", "", None))

    def test_local_projection_is_optional_and_never_counted(self):
        usage = {"rateLimits": {"primary": {"usedPercent": 75, "resetsAt": 200}},
                 "rateLimitResetCredits": {"availableCount": 2}}
        with patch.object(reset.time, "time", return_value=100), patch.object(reset, "read_forecast",
                return_value=dict(publishedAt=80, predictedAt=150, expiresAt=180)):
            result = reset.fetch_all(fetcher=lambda url: {}, reader=lambda: usage)
        self.assertEqual(result["localCodex"]["rateLimitResetCredits"]["availableCount"], 2)
        self.assertEqual([f["origin"] for f in result["forecasts"]], ["file"])
        self.assertEqual(result["forecasts"][0]["estimateBasis"], "historical_estimate")
        self.assertEqual(result["stats"]["total"], 0)

    def test_google_latest_recovery_and_unrelated_incidents(self):
        incident = dict(external_desc="Gemini capacity issues", begin=80, status_impact="SERVICE_OUTAGE",
                        most_recent_update={"status": "AVAILABLE", "text": "Restored"})
        status, events = reset.official("google", {"google": [incident, {"external_desc": "Storage quota", "begin": 88}, {"external_desc":"Gemini timeout", "begin": 90, "end": 91}]})
        self.assertEqual(status, "operational")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["status"], "resolved")
        self.assertEqual(events[0]["summary"], "Restored")
        self.assertEqual(reset.official("google", {"google": [{}]})[0], "offline")

    def test_mcp_offline_optional_personal_usage(self):
        params = {"name": "codex_rate_limits", "arguments": {}}
        request = {"method": "tools/call", "params": params}
        with patch.object(reset, "fetch_json", side_effect=OSError("private")), \
                patch.object(reset, "read_forecast", return_value=None):
            for code, error in [("missing", FileNotFoundError()), ("auth", reset.UsageError("auth"))]:
                with patch.object(reset, "read_usage", side_effect=error):
                    reply = reset.answer(request)
                report = json.loads(reply["content"][0]["text"])
                self.assertFalse(reply["isError"])
                self.assertEqual(reply["structuredContent"], report)
                self.assertTrue(report["ok"])
                self.assertNotIn("error", report)
                self.assertEqual(report["localCodex"], {"available": False, "errorCode": code})
                self.assertEqual(set(report["providers"]), {"anthropic", "openai", "google"})
                self.assertTrue(all(p["status"] == "offline" for p in report["providers"].values()))
                self.assertEqual(report["dailyForecast"], [])
                self.assertEqual(report["forecasts"], [])
                self.assertNotIn("private", str(report))
        for bad in [{"force": 1}, {"url": "invalid"}, []]:
            params["arguments"] = bad
            self.assertTrue(reset.answer(request)["isError"])

    def test_cache_and_manual_refresh(self):
        fetch = Mock(return_value={})
        reader = Mock(side_effect=FileNotFoundError())
        with patch.object(reset, "read_forecast", return_value=None):
            for force, expected in [(False, 6), (False, 6), (True, 12)]:
                reset.fetch_all(force, fetcher=fetch, reader=reader)
                self.assertEqual(fetch.call_count, expected)
            with patch.object(reset.time, "monotonic", return_value=reset.time.monotonic() + 181):
                reset.fetch_all(fetcher=fetch, reader=reader)
                self.assertEqual(fetch.call_count, 18)
        self.assertEqual(reader.call_count, 4)

    def test_https_allowlist_and_malformed_response(self):
        with patch.object(reset, "build_opener") as opener, patch.object(reset, "getproxies", return_value={}):
            for url in ["http://status.openai.com/", "https://status.openai.com.bad/", "https://bad@status.openai.com/",
                        "https://status.openai.com:444/", "https://127.0.0.1/", "file:///etc/passwd",
                        "https://status.openai.com\\@bad/", "https://[bad"]:
                with self.subTest(url=url), self.assertRaises(ValueError):
                    reset.fetch_json(url)
            with patch.object(reset, "getproxies", return_value={"https": "http://u:p@localhost/"}):
                with self.assertRaises(ValueError):
                    reset.fetch_json(reset.FEED_URL)
            opener.assert_not_called()
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = b"{broken"
            with self.assertRaises(ValueError):
                reset.fetch_json(reset.FEED_URL)
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(opener.return_value.open.call_args.kwargs["timeout"], 5)
            self.assertEqual(set(k.lower() for k, _ in request.header_items()), {"user-agent", "accept"})
            self.assertIsNone(reset.NoRedirects().redirect_request(None))
        bad = {"status": {"indicator": []}, "incidents": [None, {"name": {}, "id": []}],
               "ok": True, "schema_version": 1, "events": [{"provider": []}], "forecasts": 1}
        with patch.dict(os.environ, {"MAGVAULT_QUOTA_RESET_FEED_URL": "http://localhost/"}):
            fetch = Mock(return_value=bad)
            report = reset.fetch_all(fetcher=fetch, reader=lambda: {})
            self.assertEqual(fetch.call_count, 5)
            self.assertFalse(report["cloudAvailable"])
        result = reset.fetch_all(fetcher=lambda url: bad, reader=lambda: {})
        self.assertEqual(result["events"], [])
        self.assertEqual(result["dailyForecast"], [])

    def test_forecast_override_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "forecast.json"
            path.write_text(json.dumps(dict(schemaVersion=1, publishedAt=5, predictedAt=20, expiresAt=25)))
            with patch.dict(os.environ, {"CODEX_RESET_FORECAST_FILE": str(path)}):
                self.assertEqual(reset.read_forecast(10)["predictedAt"], 20)
                path.rename(path.with_suffix(".backup"))
                path.symlink_to(path.with_suffix(".backup"))
                self.assertIsNone(reset.read_forecast(10))


@unittest.skipUnless(os.environ.get("CODEX_RESET_LIVE") == "1" and shutil.which("codex"),
                     "opt in with CODEX_RESET_LIVE=1 and install Codex CLI")
class LiveTests(unittest.TestCase):
    def test_account_shape(self):
        report = reset.fetch_all(fetcher=lambda url: None)
        if report["localCodex"].get("errorCode") == "auth":
            self.skipTest("Codex sign-in required")
        self.assertTrue(report["localCodex"]["available"], report["localCodex"].get("errorCode"))
        self.assertTrue(isinstance(report.get("rateLimits"), dict))
        self.assertTrue(isinstance(report.get("rateLimitsByLimitId"), dict))


if __name__ == "__main__":
    unittest.main()
