"""Tests for the jobs mode of check_immich."""
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import unittest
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
NOW = 1_800_000_000.0


def queue(name, paused=False, **counts):
    statistics = {"active": 0, "completed": 0, "failed": 0, "delayed": 0, "waiting": 0, "paused": 0}
    statistics.update(counts)
    return {"name": name, "isPaused": paused, "statistics": statistics}


def job(job_id, name="AssetGenerateThumbnails", data=None, created=NOW - 7200):
    return {"id": str(job_id), "name": name, "timestamp": int(created * 1000),
            "data": {"id": "87dd47ae"} if data is None else data}


class JobsTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.directory.name, "sub", "jobs.json")

    def tearDown(self):
        self.directory.cleanup()

    def run_check(self, queues, active=None, now=NOW, **options):
        active = active or {}
        answers = {"/queues": queues}
        for name, jobs in active.items():
            answers["/queues/%s/jobs?status=active" % name] = jobs
        args = SimpleNamespace(token="x", token_file=None, hostname="h", port=2283, state_file=self.state,
                               exclude=options.get("exclude"), max_failed=options.get("max_failed"),
                               warning=options.get("warning"), critical=options.get("critical"))
        with mock.patch.object(immich, "api_get", side_effect=lambda a, path, token=None: (answers[path], 0.0)), \
                mock.patch.object(immich.time, "time", return_value=now):
            return immich.check_jobs(args)

    def test_idle(self):
        state, message, perf = self.run_check([queue("thumbnailGeneration"), queue("library")])
        self.assertEqual(state, immich.OK)
        self.assertEqual(message, "0 active, 0 waiting, 0 delayed, 0 failed in 2 queues")
        self.assertIn("longest_running=0s;7200;21600;0", perf)

    def test_run_time_counts_from_first_sighting_not_creation(self):
        queues = [queue("thumbnailGeneration", active=1)]
        active = {"thumbnailGeneration": [job(6171, created=NOW - 86400)]}
        state, message, _ = self.run_check(queues, active)
        self.assertEqual(state, immich.OK)
        self.assertIn("thumbnailGeneration: AssetGenerateThumbnails (id 87dd47ae) for 0 min", message)
        with open(self.state) as handle:
            self.assertEqual(list(json.load(handle).values()), [NOW])

        self.assertEqual(self.run_check(queues, active, now=NOW + 3 * 3600)[0], immich.WARNING)
        state, message, perf = self.run_check(queues, active, now=NOW + 7 * 3600)
        self.assertEqual(state, immich.CRITICAL)
        self.assertTrue(message.startswith(
            "thumbnailGeneration: AssetGenerateThumbnails (id 87dd47ae) running for at least 7 h 00 min"))
        self.assertIn("longest_running=25200s;7200;21600;0", perf)

    def test_finished_jobs_are_forgotten(self):
        queues = [queue("thumbnailGeneration", active=1)]
        self.run_check(queues, {"thumbnailGeneration": [job(1)]})
        self.run_check([queue("thumbnailGeneration")], now=NOW + 600)
        with open(self.state) as handle:
            self.assertEqual(json.load(handle), {})
        state, _, _ = self.run_check(queues, {"thumbnailGeneration": [job(2)]}, now=NOW + 5 * 3600)
        self.assertEqual(state, immich.OK)

    def test_reused_job_id_is_a_new_job(self):
        queues = [queue("thumbnailGeneration", active=1)]
        self.run_check(queues, {"thumbnailGeneration": [job(1, created=NOW - 60)]})
        state, _, _ = self.run_check(queues, {"thumbnailGeneration": [job(1, created=NOW + 100)]},
                                     now=NOW + 5 * 3600)
        self.assertEqual(state, immich.OK)

    def test_thresholds_and_exclude(self):
        queues = [queue("facialRecognition", active=1)]
        active = {"facialRecognition": [job(9, "FacialRecognitionQueueAll", {"nightly": True})]}
        self.run_check(queues, active)
        warning = immich.Range.parse("30m", immich.parse_duration)
        critical = immich.Range.parse("1h", immich.parse_duration)
        state, message, _ = self.run_check(queues, active, now=NOW + 2400, warning=warning, critical=critical)
        self.assertEqual(state, immich.WARNING)
        self.assertIn("facialRecognition: FacialRecognitionQueueAll running for at least 40 min", message)
        state, _, _ = self.run_check(queues, active, now=NOW + 2400, warning=warning, critical=critical,
                                     exclude=["facialRecognition"])
        self.assertEqual(state, immich.OK)

    def test_unknown_excluded_queue_is_unknown(self):
        with self.assertRaises(immich.PluginError) as caught:
            self.run_check([queue("library")], exclude=["libary"])
        self.assertEqual(caught.exception.state, immich.UNKNOWN)
        self.assertIn("no such queue: libary", caught.exception.message)

    def test_paused_queue_warns(self):
        state, message, perf = self.run_check([queue("thumbnailGeneration", paused=True, waiting=3)])
        self.assertEqual(state, immich.WARNING)
        self.assertTrue(message.startswith("paused: thumbnailGeneration - "))
        self.assertIn("\nthumbnailGeneration (paused): 3 waiting", message)
        self.assertIn("paused_queues=1;;;0", perf)

    def test_failed_only_with_max_failed(self):
        queues = [queue("facialRecognition", failed=2)]
        self.assertEqual(self.run_check(queues)[0], immich.OK)
        self.assertEqual(self.run_check(queues, max_failed=2)[0], immich.OK)
        state, message, _ = self.run_check(queues, max_failed=1)
        self.assertEqual(state, immich.WARNING)
        self.assertIn("2 failed job(s)", message)

    def test_broken_state_file_is_replaced(self):
        os.makedirs(os.path.dirname(self.state))
        with open(self.state, "w") as handle:
            handle.write("not json")
        queues = [queue("library", active=1)]
        self.assertEqual(self.run_check(queues, {"library": [job(3, "LibrarySyncFiles")]})[0], immich.OK)
        with open(self.state) as handle:
            self.assertEqual(len(json.load(handle)), 1)

    def test_unwritable_state_file_is_reported(self):
        self.state = os.path.join(self.directory.name, "file")
        open(self.state, "w").close()
        self.state = os.path.join(self.state, "jobs.json")
        state, message, _ = self.run_check([queue("library")])
        self.assertEqual(state, immich.OK)
        self.assertIn("cannot write the state file", message)

    def test_parse_duration(self):
        self.assertEqual(immich.parse_duration("90"), 90)
        self.assertEqual(immich.parse_duration("30m"), 1800)
        self.assertEqual(immich.parse_duration("2h"), 7200)
        self.assertEqual(immich.parse_duration("1d"), 86400)
        with self.assertRaises(ValueError):
            immich.parse_duration("2x")


if __name__ == "__main__":
    unittest.main()
