#!/usr/bin/env python3
"""Unit tests for plugin download stats aggregation and package release sync planning."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import stats  # noqa: E402


class StatsAndSyncPlanTests(unittest.TestCase):
    def test_plan_sync_handles_healthy_starter_empty_and_missing_archives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist_dir = pathlib.Path(tmp) / "dist"
            dist_dir.mkdir()

            (dist_dir / "perf-hud-0.2.3.tar.gz").write_bytes(b"A" * 120)
            (dist_dir / "ip-quality-3.0.0.tar.gz").write_bytes(b"B" * 240)
            (dist_dir / "orca-app-0.1.0.tar.gz").write_bytes(b"D" * 450)

            assets = [
                {"id": 1001, "name": "perf-hud-0.2.3.tar.gz", "state": "uploaded", "size": 120, "download_count": 42},
                {"id": 1002, "name": "ip-quality-3.0.0.tar.gz", "state": "starter", "size": 0, "download_count": 0},
                {"id": 1004, "name": "perf-hud-0.2.2.tar.gz", "state": "uploaded", "size": 99, "download_count": 15},
                {"id": 1005, "name": "stats.json", "state": "uploaded", "size": 500, "download_count": 99},
            ]

            plan = stats.plan_package_sync(assets, dist_dir)
            self.assertEqual(plan["keep"], ["perf-hud-0.2.3.tar.gz"])
            self.assertEqual(plan["mismatch"], [])
            self.assertEqual(
                [(item["id"], item["name"], item["state"], item["size"]) for item in plan["delete"]],
                [(1002, "ip-quality-3.0.0.tar.gz", "starter", 0)],
            )
            self.assertEqual(
                [pathlib.Path(p).name for p in plan["upload"]],
                ["ip-quality-3.0.0.tar.gz", "orca-app-0.1.0.tar.gz"],
            )

    def test_plan_sync_preserves_uploaded_size_mismatch_and_only_deletes_empty_starter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist_dir = pathlib.Path(tmp) / "dist"
            dist_dir.mkdir()
            (dist_dir / "perf-hud-0.2.3.tar.gz").write_bytes(b"C" * 120)
            (dist_dir / "t3code-app-0.1.0.tar.gz").write_bytes(b"K" * 200)

            assets = [
                {"id": 3001, "name": "perf-hud-0.2.3.tar.gz", "state": "uploaded", "size": 118, "download_count": 42},
                {"id": 3002, "name": "t3code-app-0.1.0.tar.gz", "state": "starter", "size": 64, "download_count": 0},
                {"id": 3003, "name": "t3code-app-0.1.0.tar.gz", "state": "starter", "size": 0, "download_count": 0},
            ]

            plan = stats.plan_package_sync(assets, dist_dir)
            self.assertEqual(plan["keep"], [])
            self.assertEqual([item["id"] for item in plan["delete"]], [3003])
            self.assertEqual(plan["upload"], [])
            self.assertEqual(len(plan["mismatch"]), 2)
            self.assertEqual(
                stats.aggregate_downloads(assets, ["perf-hud", "t3code-app"]),
                {"perf-hud": 42},
            )

    def test_load_assets_payload_parses_concatenated_paginated_arrays(self) -> None:
        raw = (
            json.dumps([{"id": 1, "name": "perf-hud-0.2.3.tar.gz", "state": "uploaded", "size": 10}])
            + "\n"
            + json.dumps([{"id": 2, "name": "ip-quality-3.0.0.tar.gz", "state": "starter", "size": 0}])
        )
        loaded = stats.load_assets_payload(raw)
        self.assertEqual([item["id"] for item in loaded], [1, 2])

    def test_cli_plan_sync_lines_with_real_repo_dist(self) -> None:
        repo_root = pathlib.Path(__file__).resolve().parent.parent
        dist_dir = repo_root / "dist"
        real_archives = sorted(dist_dir.glob("*.tar.gz"))
        self.assertGreaterEqual(len(real_archives), 4)
        healthy, starter, mismatch, missing = real_archives[0], real_archives[1], real_archives[2], real_archives[3]
        mismatch_size = mismatch.stat().st_size - 2
        fixture = [
            {"id": 10, "name": healthy.name, "state": "uploaded", "size": healthy.stat().st_size, "download_count": 7},
            {"id": 11, "name": starter.name, "state": "starter", "size": 0, "download_count": 0},
            {"id": 12, "name": mismatch.name, "state": "uploaded", "size": mismatch_size, "download_count": 42},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            fixture_path = pathlib.Path(tmp) / "assets.json"
            fixture_path.write_text(json.dumps(fixture), encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(repo_root / "scripts" / "stats.py"),
                    "--plan-sync",
                    "--assets-json",
                    str(fixture_path),
                    "--dist-dir",
                    str(dist_dir),
                    "--format",
                    "lines",
                ],
                capture_output=True, text=True, check=True,
            )
            lines = proc.stdout.splitlines()
            self.assertIn("KEEP_COUNT\t1", lines)
            self.assertIn(f"DELETE\t11\t{starter.name}\tstarter\t0\t{starter.stat().st_size}", lines)
            self.assertIn(
                f"MISMATCH\t12\t{mismatch.name}\tuploaded\t{mismatch_size}\t{mismatch.stat().st_size}\t42\tuploaded-size-mismatch",
                lines,
            )
            uploads = {pathlib.Path(line.split("\t", 1)[1]).name for line in lines if line.startswith("UPLOAD\t")}
            self.assertIn(starter.name, uploads)
            self.assertIn(missing.name, uploads)
            self.assertNotIn(healthy.name, uploads)
            self.assertNotIn(mismatch.name, uploads)


if __name__ == "__main__":
    unittest.main()
