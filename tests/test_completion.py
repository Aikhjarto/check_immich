"""Tests for the bash completion in completions/check_immich."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PLUGIN = os.path.join(ROOT, "check_immich")
COMPLETION = os.path.join(ROOT, "completions", "check_immich")
MODES = ("health", "jobs", "libraries", "stats", "storage", "update", "rotate")


def complete(*words, command="check_immich", cwd=None):
    """The candidates bash offers for the last of words, which may be empty."""
    words = (command,) + words
    script = 'source "$1"; shift; COMP_WORDS=("$@"); COMP_CWORD=$(($# - 1)); ' \
             '$(complete -p "$1" | sed -E "s/.*-F ([^ ]+) .*/\\1/"); printf "%s\\n" "${COMPREPLY[@]}"'
    result = subprocess.run(["bash", "-c", script, "bash", COMPLETION] + list(words),
                            capture_output=True, text=True, check=True, cwd=cwd)
    return [line for line in result.stdout.split("\n") if line]


def help_words(*args):
    """The option strings and modes --help lists.

    Before Python 3.13 argparse repeats the metavar after every option string
    ("-H HOST, --host HOST"), since then only after the last ("-H, --host HOST").
    An option line starts with the invocation, followed by the description after
    two or more spaces or, if the invocation is long, on the next line.
    """
    text = subprocess.run([sys.executable, PLUGIN] + list(args) + ["--help"], capture_output=True,
                          text=True, check=True).stdout
    words = set()
    for line in text.split("\n"):
        match = re.match(r"  (-\S.*?)(?:\s{2,}|$)", line)
        if match:
            words.update(re.findall(r"(?:^|, )(-{1,2}[^\s,=\[]+)", match.group(1)))
        match = re.match(r"\s{4}([a-z]+)\s", line)
        if match:
            words.add(match.group(1))
    return words


@unittest.skipUnless(shutil.which("bash"), "bash is not installed")
class CompletionTests(unittest.TestCase):
    def test_syntax(self):
        subprocess.run(["bash", "-n", COMPLETION], check=True)

    def test_offers_exactly_the_modes_and_options_of_help(self):
        self.assertEqual(set(complete("")), help_words())
        self.assertTrue(set(MODES) <= help_words())

    def test_offers_exactly_the_options_of_the_mode_help(self):
        for mode in MODES:
            self.assertEqual(set(complete(mode, "")), help_words(mode), mode)

    def test_mode_prefix(self):
        self.assertEqual(complete("st"), ["stats", "storage"])
        self.assertEqual(complete("-V", "r"), ["rotate"])

    def test_option_prefix(self):
        self.assertEqual(complete("storage", "--ins"), ["--insecure"])
        self.assertEqual(complete("rotate", "--to"), ["--token-file"])

    def test_files(self):
        with tempfile.TemporaryDirectory() as directory:
            open(os.path.join(directory, "immich.token"), "w").close()
            self.assertEqual(complete("health", "-f", "imm", cwd=directory), ["immich.token"])
            self.assertEqual(complete("rotate", "--token-file", "=", "imm", cwd=directory),
                             ["immich.token"])

    def test_queues(self):
        self.assertEqual(complete("jobs", "-x", "fac"), ["faceDetection", "facialRecognition"])
        self.assertEqual(complete("jobs", "--exclude", "=", "thumb"), ["thumbnailGeneration"])

    def test_state_file(self):
        with tempfile.TemporaryDirectory() as directory:
            open(os.path.join(directory, "jobs.json"), "w").close()
            self.assertEqual(complete("jobs", "--state-file", "jo", cwd=directory), ["jobs.json"])

    def test_no_candidates_for_values(self):
        for option in ("-w", "--critical", "-T", "--port", "--timeout"):
            self.assertEqual(complete("stats", option, ""), [], option)
            self.assertEqual(complete("stats", option, "=", ""), [], option)
        self.assertEqual(complete("jobs", "--max-failed", ""), [])
        self.assertEqual(complete("libraries", "--max-scan-age", ""), [])

    def test_unknown_mode(self):
        self.assertEqual(complete("bogus", ""), [])


if __name__ == "__main__":
    unittest.main()
