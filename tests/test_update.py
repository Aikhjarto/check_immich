"""Tests for the update mode of check_immich."""
import importlib.machinery
import importlib.util
import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(os.path.dirname(HERE), "check_immich")


def load():
    loader = importlib.machinery.SourceFileLoader("check_immich_module", PLUGIN)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


immich = load()


def run(running, release, age_days=0.1, checked=None):
    when = checked or (datetime.now(timezone.utc) - timedelta(days=age_days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    answers = {
        "/server/version": ({"major": running[0], "minor": running[1], "patch": running[2],
                             "prerelease": None}, 0.0),
        "/server/version-check": ({"checkedAt": when, "releaseVersion": release}, 0.0),
    }
    args = SimpleNamespace(token="x", token_file=None)
    with mock.patch.object(immich, "api_get", side_effect=lambda a, path, token=None: answers[path]):
        return immich.check_update(args)


class UpdateTests(unittest.TestCase):
    def test_current(self):
        state, message, perf = run((3, 4, 2), "v3.4.2")
        self.assertEqual(state, immich.OK)
        self.assertIn("running 3.4.2, latest release 3.4.2", message)
        self.assertEqual(perf, [])

    def test_newer_patch_minor_major(self):
        for running, release in (((3, 4, 1), "v3.4.2"), ((3, 2, 2), "v3.4.2"), ((2, 9, 9), "v3.0.0")):
            state, message, _ = run(running, release)
            self.assertEqual(state, immich.WARNING, release)
            self.assertIn("update available", message)

    def test_running_is_newer_than_release(self):
        self.assertEqual(run((3, 5, 0), "v3.4.2")[0], immich.OK)

    def test_numeric_not_textual_comparison(self):
        self.assertEqual(run((3, 9, 0), "v3.10.0")[0], immich.WARNING)

    def test_release_candidate_suffix(self):
        self.assertEqual(run((3, 4, 2), "v3.4.2-rc.1")[0], immich.OK)

    def test_stale_release_check_is_unknown(self):
        state, message, _ = run((3, 2, 2), "v3.4.2", age_days=4)
        self.assertEqual(state, immich.UNKNOWN)
        self.assertIn("days old", message)

    def test_bad_answer_is_unknown(self):
        with self.assertRaises(immich.PluginError) as caught:
            run((3, 2, 2), "latest")
        self.assertEqual(caught.exception.state, immich.UNKNOWN)


if __name__ == "__main__":
    unittest.main()
