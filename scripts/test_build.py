#!/usr/bin/env python3
"""Unit tests for scripts/build.py validation, packing, dual authors, and safety checks."""

from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build  # noqa: E402


def _make_full_i18n(name: str = "Demo", desc: str = "Demo plugin description.") -> dict[str, dict[str, str]]:
    return {code: {"displayName": name, "description": desc} for code in build.REQUIRED_LOCALES}


def _seed_plugin(root: pathlib.Path, name: str = "demo-tool", version: str = "0.1.0", author: object = "Mag357num") -> pathlib.Path:
    plugin_dir = root / "plugins" / name
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "plugin.json").write_text(
        json.dumps(
            {
                "name": name,
                "displayName": "Demo Tool",
                "version": version,
                "description": "Demonstrates a clean workspace plugin.",
                "engines": {"cage": ">=0.2.1"},
                "kind": "guest",
                "permissions": [],
                "categories": ["example"],
                "contributes": {
                    "mcpServers": [{"id": "demo", "command": ["python3", "server.py"]}],
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (plugin_dir / "i18n.json").write_text(json.dumps(_make_full_i18n()), encoding="utf-8")
    (plugin_dir / "server.py").write_text("print('ready')\n", encoding="utf-8")
    (root / "authors.json").write_text(json.dumps({name: author}, indent=2), encoding="utf-8")
    return plugin_dir


class BuildScriptTests(unittest.TestCase):
    def test_build_and_check_official_and_community_authors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            _seed_plugin(root, "alpha-tool", "0.1.0", "Mag357num")
            _seed_plugin(root, "beta-tool", "0.2.0", {"name": "XiaoMing", "kind": "community"})
            (root / "authors.json").write_text(
                json.dumps(
                    {
                        "alpha-tool": "Mag357num",
                        "beta-tool": {"name": "XiaoMing", "kind": "community"},
                    }
                ),
                encoding="utf-8",
            )
            entries = build.build_repo(root, build.BASE, check=False)
            self.assertEqual(len(entries), 2)
            by_name = {e["name"]: e for e in entries}
            self.assertEqual(by_name["alpha-tool"]["author"], {"name": "Mag357num", "official": True})
            self.assertEqual(by_name["beta-tool"]["author"], {"name": "XiaoMing"})
            self.assertNotIn("official", by_name["beta-tool"]["author"])
            # --check pass
            build.build_repo(root, build.BASE, check=True)

    def test_rejects_missing_locales(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            plugin_dir = _seed_plugin(root)
            (plugin_dir / "i18n.json").write_text(json.dumps({"zh-CN": {"description": "仅中文"}}), encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                build.build_repo(root, build.BASE, check=False)
            self.assertIn("missing required locales", str(ctx.exception))

    def test_rejects_reserved_word_in_manifest_or_i18n(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            plugin_dir = _seed_plugin(root)
            bad_i18n = _make_full_i18n("Demo", "Reads VM metrics directly.")
            (plugin_dir / "i18n.json").write_text(json.dumps(bad_i18n), encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                build.build_repo(root, build.BASE, check=False)
            self.assertIn("reserved term", str(ctx.exception))

    def test_rejects_non_neutral_wording(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            plugin_dir = _seed_plugin(root)
            (plugin_dir / "README.md").write_text("Helper with \u9632\u5c01 note.\n", encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                build.build_repo(root, build.BASE, check=False)
            self.assertIn("non-neutral wording", str(ctx.exception))

    def test_rejects_accidental_secret_or_local_path_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            plugin_dir = _seed_plugin(root)
            fake_key = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
            (plugin_dir / "server.py").write_text(f"TOKEN = '{fake_key}'\n", encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                build.build_repo(root, build.BASE, check=False)
            self.assertIn("github-pat", str(ctx.exception))

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            plugin_dir = _seed_plugin(root)
            (plugin_dir / "README.md").write_text("Tested at C:\\Users\\Alice\\Desktop\\demo\n", encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                build.build_repo(root, build.BASE, check=False)
            self.assertIn("windows-user-path", str(ctx.exception))

    def test_rejects_mutating_published_archive_without_version_bump(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            plugin_dir = _seed_plugin(root)
            build.build_repo(root, build.BASE, check=False)
            (plugin_dir / "server.py").write_text("print('modified')\n", encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                build.build_repo(root, build.BASE, check=False)
            self.assertIn("raise the version", str(ctx.exception))

    def test_rejects_community_author_self_declaring_official(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            _seed_plugin(root, "gamma-tool", "0.1.0", {"name": "Someone", "kind": "community", "official": True})
            with self.assertRaises(SystemExit) as ctx:
                build.build_repo(root, build.BASE, check=False)
            self.assertIn("fields drawn from", str(ctx.exception))

    def test_background_checks_validation_positive_and_negative(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            plugin_dir = _seed_plugin(root, "bg-tool", "0.2.0")
            (plugin_dir / "view").mkdir()
            (plugin_dir / "view" / "index.html").write_text("<html></html>\n", encoding="utf-8")
            manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
            manifest["engines"] = {"cage": ">=0.2.6"}
            manifest["contributes"]["views"] = [
                {"id": "main", "title": "Main", "entry": "view/index.html", "server": "demo"}
            ]
            manifest["contributes"]["backgroundChecks"] = [
                {
                    "id": "poll-feed",
                    "title": "New updates",
                    "description": "Checks public feed periodically.",
                    "server": "demo",
                    "tool": "poll_updates",
                    "intervalSeconds": 1800,
                    "defaultView": "main",
                }
            ]
            (plugin_dir / "plugin.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            entries = build.build_repo(root, build.BASE, check=False)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["contributes"]["backgroundChecks"][0]["id"], "poll-feed")
            self.assertEqual(entries[0]["permissions"], [])
            self.assertEqual(entries[0]["kind"], "guest")

            # Interval below 600s must fail closed.
            manifest["version"] = "0.2.1"
            manifest["contributes"]["backgroundChecks"][0]["intervalSeconds"] = 30
            (plugin_dir / "plugin.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                build.build_repo(root, build.BASE, check=False)
            self.assertIn("intervalSeconds", str(ctx.exception))

            # Engine version below 0.2.6 must fail closed.
            manifest["engines"] = {"cage": ">=0.2.1"}
            manifest["contributes"]["backgroundChecks"][0]["intervalSeconds"] = 1800
            (plugin_dir / "plugin.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                build.build_repo(root, build.BASE, check=False)
            self.assertIn("0.2.6", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
