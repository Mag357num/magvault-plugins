"""Offline snapshots, deadlines, credential sanitation and expiry."""
import base64
import hashlib
from urllib.error import HTTPError
import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import shutil
ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("reset", ROOT / "server.py")
reset = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reset)


class ResetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.real_home = os.environ.get("HOME", "")
        reset.ACCOUNT_CACHE.clear()
        self.addCleanup(reset.ACCOUNT_CACHE.clear)
        reset.CACHE.clear()
        self.addCleanup(reset.CACHE.clear)
        env = patch.dict(os.environ, {"MAGVAULT_QUOTA_RESET_FEED_URL": reset.FEED_URL,
                                      "HOME": str(self.home), "CODEX_RESET_FORECAST_FILE": "", "T3CODE_HOME": "", "CODEX_HOME": "",
                                      "AGY_UNIFIED_LOGIN": "", "CLAUDE_CONFIG_DIR": ""})
        env.start()
        self.addCleanup(env.stop)


    def settings(self, instances):
        folder = self.home / ".t3/userdata"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "settings.json").write_text(json.dumps({"providerInstances": instances}))
        return folder

    def report(self, **kwargs):
        return reset.fetch_all(fetcher=lambda _: {}, **kwargs)

    def test_multi_account_identity_and_codex_projection(self):
        root = self.settings({
            "codex": {"driver": "codex", "displayName": "private@example.invalid"},
            "second": {"driver": "codex", "displayName": "VM"},
            "third": {"driver": "codex", "displayName": " MP ", "config": {"homePath": "~/other"}},
            "one": {"driver": "antigravity"}, "two": {"driver": "claudeAgent"},
            "thirdParty": {"driver": "acpRegistry", "displayName": "deepseek"},
            "disabled": {"driver": "codex", "enabled": False},
        })
        folder = self.home / ".codex"
        folder.mkdir()
        payload = {"https://api.openai.com/auth": {"chatgpt_plan_type": "prolite",
            "chatgpt_subscription_active_start": 123, "chatgpt_subscription_active_until": 456,
            "chatgpt_subscription_last_checked": 150, "chatgpt_account_id": "private"},
            "sub": "private", "email": "private@example.invalid"}
        jwt = "header." + base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=") + ".sig"
        (folder / "auth.json").write_text(json.dumps({"tokens": {"id_token": jwt}}))
        reader = Mock(return_value={"rateLimits": {"primary": {"usedPercent": 20, "resetsAt": 300},
                      "secondary": {"usedPercent": 0}}, "resetCredits": {"availableCount": 3}})
        with patch.object(reset, "read_usage", return_value=reader.return_value) as extra:
            result = self.report(reader=reader)
        self.assertEqual(reader.call_count, 1)
        self.assertEqual({c.kwargs["codex_home"] for c in extra.call_args_list},
                         {root / "providers/codex/second/shadow", self.home / "other"})
        self.assertEqual(result["accountsSource"], "t3")
        first, second, third, agy, claude = result["accounts"]
        self.assertEqual([a["label"] for a in (first, second, third)], ["Codex", "Codex #2", "MP"])
        self.assertEqual(first["accountKey"], hashlib.sha256(b"t3:codex:codex").hexdigest()[:16])
        self.assertEqual(first["subscription"], dict(status="official", startedAt=123, expiresAt=456, planType="prolite"))
        self.assertEqual(first["subscriptionLastChecked"], 150)
        self.assertTrue(first["primaryAccount"])
        self.assertNotIn("primaryAccount", second)
        self.assertEqual(first["resetCredits"]["availableCount"], 3)
        self.assertTrue(first["windows"][1]["idle"])
        self.assertEqual(first["windows"][0]["remainingPercent"], 80)
        self.assertEqual([agy["status"], claude["status"]], ["unauthenticated"] * 2)
        self.assertEqual([a["label"] for a in result["otherInstances"]], ["deepseek"])
        self.assertFalse(any(v in str(result) for v in (jwt, "private", str(self.home), "chatgpt_account_id")))

    def test_local_discovery_and_unsafe_paths(self):
        with patch.object(reset, "find_agy", return_value=None), patch.object(reset, "find_codex", return_value=None):
            self.assertEqual(reset.discover_accounts(), ("none", [], []))
            for file in (".codex/auth.json", ".claude.json", ".gemini/antigravity-cli/" + reset.AGY_TOKEN):
                path = self.home / file
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}")
            with patch.object(reset, "find_agy", return_value="agy"):
                source, specs, _ = reset.discover_accounts()
                self.assertEqual((source, len(specs)), ("local", 3))
        root = self.settings({"..": {"driver": "codex"}, "a": {"driver": "codex", "config": {"homePath": "~/../a"}},
                              **{str(i): {"driver": "cursor"} for i in range(35)}})
        _, specs, others = reset.discover_accounts()
        self.assertEqual(len(others), 32)
        self.assertTrue(all(folder is None for _, folder, _ in specs))
        p = root / "settings.json"
        p.rename(root / "backup")
        p.symlink_to(root / "backup")
        self.assertEqual(reset.discover_accounts(), ("none", [], []))
        self.assertEqual(reset.read_private(root / "backup", 3), (None, None))
        for label in ("x\u202ey", "x\ny", "http://test", "a" * 33, "1234567890abcdef", "guest", "a/b"):
            self.assertEqual(reset.account_label(label, "Safe"), "Safe")

    def test_unsafe_auth_and_credential_links_are_never_probed(self):
        self.settings({"codex": {"driver": "codex"}, "claude": {"driver": "claudeAgent"}})
        outside = self.home / "outside"
        outside.write_text("{}")
        for file in (".codex/auth.json", ".claude/.credentials.json"):
            path = self.home / file
            path.parent.mkdir()
            path.symlink_to(outside)
        reader, fetch = Mock(), Mock()
        result = self.report(reader=reader, claude_fetcher=fetch)
        reader.assert_not_called()
        fetch.assert_not_called()
        self.assertEqual([a["errorCode"] for a in result["accounts"]], ["invalid", "auth"])
        self.assertEqual(reset.clean("private@example.invalid"), "")
        self.assertEqual(reset.clean("@ajambrosino"), "@ajambrosino")

    def test_parallel_probes_keep_public_data_on_one_failure(self):
        from threading import Barrier
        self.settings({"codex": {"driver": "codex"}, "c": {"driver": "claudeAgent"}})
        path = self.home / ".claude/.credentials.json"
        path.parent.mkdir()
        path.write_text(json.dumps({"claudeAiOauth": {"accessToken": "sample"}}))
        barrier = Barrier(2, timeout=1)
        def reader():
            barrier.wait()
            return {"rateLimits": {"primary": {"usedPercent": 21}}}
        def claude(_):
            barrier.wait()
            raise TimeoutError("private")
        result = reset.fetch_all(reader=reader, claude_fetcher=claude, fetcher=lambda _: {"ok": True, "schema_version": 1})
        self.assertTrue(result["cloudAvailable"])
        self.assertTrue(result["localCodex"]["available"])
        self.assertEqual(result["accounts"][1]["errorCode"], "timeout")
        self.assertFalse("private" in str(result))

    def test_agy_unified_cache_and_signout(self):
        root = self.settings({"a": {"driver": "antigravity"}})
        folder = root / "providers/antigravity" / hashlib.sha256(b"a").hexdigest() / "antigravity-acp"
        folder.mkdir(parents=True)
        legacy = folder / reset.AGY_TOKEN
        unified = folder / (reset.AGY_TOKEN + "-unified")
        marker = folder / (unified.name + "-session")
        legacy.write_text("old")
        unified.write_text("private")
        marker.touch()
        buckets = [{"id": "gemini-weekly", "remaining_fraction": .55, "reset_time": "2030-01-01T00:00:00Z"},
                   {"id": "3p-5h", "remaining_fraction": 1}, {"id": "bad@private", "remaining_fraction": .4}]
        runner = Mock(return_value={"command": {"data": {"groups": [{"buckets": buckets}]}}})
        def get(force=False):
            return self.report(agy_runner=runner, force=force)["accounts"][0]
        windows = get()["windows"]
        self.assertEqual([w["group"] for w in windows], ["gemini", "3p"])
        self.assertEqual(windows[0]["remainingPercent"], 55)
        self.assertTrue(windows[1]["idle"])
        self.assertEqual(runner.call_args.args[0], unified.name)
        get()
        self.assertEqual(runner.call_count, 1)
        unified.write_text("changed")
        get()
        self.assertEqual(runner.call_count, 2)
        get(True)
        self.assertEqual(runner.call_count, 3)
        with patch.object(reset.time, "monotonic", return_value=reset.time.monotonic() + reset.CACHE_TTL + 1):
            get()
        self.assertEqual(runner.call_count, 4)
        with patch.dict(os.environ, AGY_UNIFIED_LOGIN="0"):
            get()
        self.assertEqual(runner.call_args.args[0], legacy.name)
        runner.return_value = {"message": "Contact your administrator for usage details"}
        self.assertEqual(get(True)["status"], "unsupported")
        legacy.unlink()
        marker.unlink()
        self.assertEqual(get()["status"], "unauthenticated")
        self.assertFalse(reset.ACCOUNT_CACHE)

    def test_agy_temporary_profile_and_timeout(self):
        name = reset.AGY_TOKEN + "-unified"
        proc = Mock()
        proc.communicate.side_effect = [subprocess.TimeoutExpired("agy", 10), (b"", None)]
        def launch(cmd, **kwargs):
            folder = Path(kwargs["env"]["HOME"])
            token = folder / ".gemini/antigravity-cli" / name
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            self.assertEqual(token.stat().st_mode & 0o777, 0o600)
            self.assertTrue(token.with_name(name + "-session").is_file())
            self.assertTrue(kwargs["start_new_session"])
            self.assertEqual(cmd[1:], ["usage", "--json"])
            proc.folder, proc.pid = folder, 99
            return proc
        with patch.object(reset, "find_agy", return_value="agy"), patch.object(reset.subprocess, "Popen", launch), \
                patch.object(reset.os, "killpg") as kill, self.assertRaisesRegex(reset.UsageError, "timeout"):
            reset.run_agy(name, b"sample")
        kill.assert_called_once_with(99, reset.signal.SIGKILL)
        self.assertFalse(proc.folder.exists())

    def test_claude_usage_cache_auth_and_projection(self):
        self.settings({"c": {"driver": "claudeAgent"}})
        folder = self.home / ".claude"
        folder.mkdir()
        metadata = self.home / ".claude.json"
        account = dict(subscriptionCreatedAt="2025-01-01T00:00:00Z", billingType="stripe_subscription",
                       accountUuid="private", organizationUuid="private", email="private@example.invalid")
        metadata.write_text(json.dumps({"oauthAccount": account}))
        credentials = folder / ".credentials.json"
        def login(token, expires):
            credentials.write_text(json.dumps({"claudeAiOauth": dict(subscriptionType="max", accessToken=token,
                                                                     expiresAt=expires, refreshToken="private")}))
        login("private", 4102444800000)
        fetch = Mock(return_value={"five_hour": {"utilization": 31.7, "resets_at": 300},
                                   "seven_day": {"utilization": 120}, "seven_day_sonnet": {"utilization": 1},
                                   "limits": [{"kind": "weekly_scoped", "model_display_name": "Opus", "utilization": 10},
                                              {"kind": "weekly_scoped", "model": "private", "utilization": 90}]})
        def get(force=False):
            return self.report(claude_fetcher=fetch, force=force)["accounts"][0]
        data = get()
        self.assertEqual([w["usedPercent"] for w in data["windows"]], [32, 100, 1, 10])
        self.assertEqual(data["subscription"], {"status": "created_only", "planType": "max",
                         "startedAt": 1735689600, "billingType": "stripe_subscription"})
        self.assertFalse("private" in str(data) + str(reset.ACCOUNT_CACHE))
        account["claudeCodeTrialEndsAt"] = 1800000000
        metadata.write_text(json.dumps({"oauthAccount": account}))
        self.assertEqual(get()["subscription"]["status"], "official_trial")
        self.assertEqual(fetch.call_count, 1)
        login("changed", 4102444800000)
        get()
        self.assertEqual(fetch.call_count, 2)
        login("changed", 10)
        self.assertEqual(get()["errorCode"], "auth")
        self.assertEqual(fetch.call_count, 2)
        login("private", 4102444800000)
        for status in (401, 403):
            fetch.side_effect = HTTPError("", status, "private", {}, None)
            data = get(True)
            self.assertEqual(data["errorCode"], "auth")
            self.assertFalse("private" in str(data))
        credentials.unlink()
        self.assertEqual(get()["status"], "unauthenticated")
        self.assertFalse(reset.ACCOUNT_CACHE)

    def test_claude_endpoint_isolation(self):
        url = "https://api.anthropic.com/api/oauth/usage"
        self.assertNotIn("api.anthropic.com", reset.FETCH_HOSTS)
        with self.assertRaises(ValueError):
            reset.fetch_json(url)
        with patch.object(reset, "build_opener") as opener, patch.object(reset, "getproxies", return_value={}):
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = b"{}"
            reset.fetch_claude_oauth_usage("sample")
            call = opener.return_value.open.call_args
            self.assertEqual(call.args[0].full_url, url)
            self.assertEqual(call.kwargs["timeout"], 6)
            self.assertIsInstance(opener.call_args.args[0], reset.NoRedirects)
            self.assertEqual({k.lower() for k, _ in call.args[0].header_items()},
                             {"authorization", "anthropic-beta", "user-agent", "accept"})
            response.read.assert_called_once_with((1 << 20) + 1)
            with patch.object(reset, "getproxies", return_value={"https": "http://x:y@localhost"}), \
                    self.assertRaises(reset.UsageError):
                reset.fetch_claude_oauth_usage("sample")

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

    def test_public_handles_are_exact_and_do_not_exempt_private_content(self):
        self.assertEqual(reset.FETCH_HOSTS, {reset.FEED_HOST, "status.openai.com", "status.claude.com",
                                             "status.cloud.google.com"})
        for handle in ("@thsottiaux", "@ajambrosino", "@_mohansolo", "@claudedevs", "@lydiahallie",
                       "@AnthropicAI", "@claudeai", "@OpenAIDevs", "@GoogleAI"):
            notice = dict(provider="google", title_en="Reset", kind="global_reset", status="completed",
                          occurred_at=99, author_handle=handle, summary_en=f"From {handle}.")
            row, = reset.cloud_items([notice], 100)
            self.assertEqual((row["authorHandle"], row["summary"]), (handle, notice["summary_en"]))
        for private in ("@unknown", "@GoogleAI_x", "@claudeai.fake", "@claudeai-private",
                        "mail@GoogleAI.com", "a@b.test", "Bearer secret", "token=abc", "sk-abcdefgh",
                        "/home/example", r"C:\Users\example", "/tmp/name", "guest",
                        "12345678-1234-1234-1234-123456789012"):
            with self.subTest(private=private):
                self.assertEqual(reset.clean("@OpenAIDevs " + private), "")
        self.assertEqual(reset.clean("@OpenAIDevs " + "x" * 300 + " @private"), "")

    def test_codex_model_buckets_are_in_each_account_once_and_sanitized(self):
        self.settings({"codex": {"driver": "codex"}, "extra": {"driver": "codex"}})
        window = {"usedPercent": 20, "resetsAt": 200}
        data = {"rateLimits": {"primary": window}, "rateLimitsByLimitId": {
            "codex": {"primary": window, "secondary": window}, "gpt-5": {"primary": window},
            "private@example.test": {"secondary": window}}}
        with patch.object(reset, "read_usage", return_value=data):
            accounts = self.report(reader=lambda: data)["accounts"]
        self.assertEqual(len(accounts), 2)
        for account in accounts:
            self.assertCountEqual([w["id"] for w in account["windows"]],
                                  ["primary", "secondary", "gpt-5-primary", "bucket-3-secondary"])
            self.assertNotIn("private", str(account))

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

    def test_initialize_without_manifest_in_runtime_dir(self):
        manifest = json.loads((ROOT / "plugin.json").read_text())
        self.assertEqual(manifest["version"], reset.VERSION)
        self.assertCountEqual(
            manifest["contributes"]["views"][0]["openUrls"],
            [f"https://{host}/*" for host in reset.LINK_HOSTS],
        )
        with tempfile.TemporaryDirectory() as tmp:
            runtime_script = Path(tmp) / "server.py"
            shutil.copy2(ROOT / "server.py", runtime_script)
            req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"
            proc = subprocess.run(
                ["python3", "-B", str(runtime_script)],
                input=req, capture_output=True, text=True, timeout=5, check=True,
                env={**os.environ, "HOME": tmp},
            )
            reply = json.loads(proc.stdout.splitlines()[0])
            self.assertEqual(reply["id"], 1)
            self.assertEqual(reply["result"]["serverInfo"]["version"], reset.VERSION)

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
