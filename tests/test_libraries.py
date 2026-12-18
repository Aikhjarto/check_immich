"""Tests for the libraries mode of check_immich."""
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


def scanned(hours):
    if hours is None:
        return None
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class Server:
    """Answers of a fake Immich: libraries as {id: (name, total, offline, hours since scan)}."""

    def __init__(self, libraries):
        self.libraries = libraries
        self.searches = []

    def __call__(self, args, path, token=None, body=None):
        if path == "/libraries":
            return [{"id": key, "name": name, "refreshedAt": scanned(hours)}
                    for key, (name, _, _, hours) in self.libraries.items()], 0.0
        if path.startswith("/libraries/") and path.endswith("/statistics"):
            return {"total": self.libraries[path.split("/")[2]][1]}, 0.0
        if path == "/search/metadata":
            self.searches.append(body)
            self.assertions(body)
            offline = self.libraries[body["filter"]["libraryId"]["eq"]][2]
            before = int(body.get("cursor", "c0")[1:])
            count = max(0, min(body["size"], offline - before))
            more = offline > before + body["size"]
            return {"assets": {"count": count, "items": [], "nextPage": None,
                               "nextCursor": "c%d" % (before + body["size"]) if more else None}}, 0.0
        raise AssertionError(path)

    @staticmethod
    def assertions(body):
        # Immich 4 rejects the deprecated flat fields together with a cursor
        assert not {"libraryId", "isOffline", "withDeleted", "page"} & set(body), body
        assert body["filter"]["isOffline"] == {"eq": True}, body
        assert "trashedAt" not in body["filter"], body
        assert body.get("cursor", "c") != "", body


def run(libraries, **options):
    server = Server(libraries)
    args = SimpleNamespace(token="x", token_file=None, warning=options.get("warning"),
                           critical=options.get("critical"), max_scan_age=options.get("max_scan_age"))
    with mock.patch.object(immich, "api_get", side_effect=server):
        return immich.check_libraries(args) + (server,)


class LibrariesTests(unittest.TestCase):
    def test_ok(self):
        state, message, perf, _ = run({"a": ("Fotos Thomas", 195237, 1, 1), "b": ("Family Fotos", 69918, 0, 1)})
        self.assertEqual(state, immich.OK)
        self.assertTrue(message.startswith("2 libraries, Family Fotos: 69918 assets, 0 offline, scanned 1 h 00 min"))
        self.assertIn("fotos_thomas_offline=1;10;100;0", perf)
        self.assertIn("family_fotos_assets=69918;;;0", perf)
        self.assertTrue(any(item.startswith("fotos_thomas_scan_age=") and item.endswith(";93600;;0")
                            for item in perf))

    def test_vanished_mount_is_critical(self):
        state, message, perf, server = run({"a": ("Fotos Thomas", 195237, 195237, 1)})
        self.assertEqual(state, immich.CRITICAL)
        self.assertTrue(message.startswith("Fotos Thomas: at least 10000 offline asset(s) - 1 libraries\n"))
        self.assertIn("fotos_thomas_offline=10000;10;100;0", perf)
        self.assertEqual(len(server.searches), immich.SEARCH_MAX_PAGES)

    def test_paging_counts_exactly(self):
        state, message, _, server = run({"a": ("L", 5000, 2500, 1)},
                                        critical=immich.Range.parse("5000"))
        self.assertEqual(state, immich.WARNING)
        self.assertIn("L: 2500 offline asset(s)", message)
        self.assertEqual([body.get("cursor") for body in server.searches], [None, "c1000", "c2000"])

    def test_thresholds(self):
        self.assertEqual(run({"a": ("L", 100, 11, 1)})[0], immich.WARNING)
        self.assertEqual(run({"a": ("L", 100, 10, 1)})[0], immich.OK)
        self.assertEqual(run({"a": ("L", 100, 1, 1)}, warning=immich.Range.parse("0"))[0], immich.WARNING)

    def test_old_scan_warns(self):
        state, message, _, _ = run({"a": ("L", 100, 0, 30)})
        self.assertEqual(state, immich.WARNING)
        self.assertIn("L: last scan 30 h 00 min ago", message)
        self.assertEqual(run({"a": ("L", 100, 0, 30)}, max_scan_age="2d")[0], immich.OK)

    def test_never_scanned_warns(self):
        state, message, perf, _ = run({"a": ("New library", 0, 0, None)})
        self.assertEqual(state, immich.WARNING)
        self.assertIn("New library: never scanned", message)
        self.assertFalse(any(item.startswith("new_library_scan_age") for item in perf))

    def test_no_libraries(self):
        self.assertEqual(run({})[:2], (immich.OK, "no libraries"))

    def test_perf_label(self):
        self.assertEqual(immich.perf_label("Fotos Thomas"), "fotos_thomas")
        self.assertEqual(immich.perf_label("  Ünïcode / Bilder 2024 "), "n_code_bilder_2024")
        self.assertEqual(immich.perf_label("***"), "library")


if __name__ == "__main__":
    unittest.main()
