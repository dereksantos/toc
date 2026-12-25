"""Tests for the toc plugin script, both versions. No model calls.

  python3 -m unittest discover tests
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

PLUGINS = pathlib.Path(__file__).resolve().parent.parent / "plugin"


def record(role, content, **extra):
    return json.dumps({"type": role, "message": {"content": content}, **extra}) + "\n"


class Base:
    version = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name).resolve()
        self.transcript = self.dir / "session.jsonl"
        self.transcript.write_text(record("user", "The retry limit is 7 attempts")
                                   + record("assistant", [{"type": "text", "text": "Noted."}]))

    def toc(self, *args, stdin="", code=0, **env):
        p = subprocess.run([sys.executable, str(PLUGINS / self.version / "bin" / "toc.py"), *args], input=stdin,
                           cwd=self.dir, text=True, capture_output=True, env={**os.environ, **env})
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def hook(self, name="hook", transcript=None, **env):
        return self.toc(name, stdin=json.dumps({"cwd": str(self.dir),
                                                "transcript_path": str(transcript or self.transcript)}), **env)

    def context(self, **kw):
        return json.loads(self.hook(**kw))["hookSpecificOutput"]["additionalContext"]

    def append(self, *lines):
        with self.transcript.open("a") as f:
            f.writelines(lines)

    def test_sections_replay_only_their_own_messages(self):
        self.hook()
        self.toc("add", "Retry", "limit 7")
        self.append(record("user", "The timeout is 4500ms"))
        self.toc("add", "Timeout", "4500ms")
        first, second = self.toc("get", "1"), self.toc("get", "2")
        self.assertIn("7 attempts", first)
        self.assertNotIn("4500", first)
        self.assertIn("4500ms", second)
        self.assertNotIn("7 attempts", second)

    def test_new_session_sees_and_retrieves_earlier_sections(self):
        self.hook()
        self.toc("add", "Retry", "limit 7")
        other = self.dir / "second.jsonl"
        other.write_text(record("user", "A later session"))
        self.assertIn("§1 Retry", self.context(transcript=other))
        self.toc("add", "Later", "other session")
        self.assertIn("7 attempts", self.toc("get", "1"))
        self.assertIn("A later session", self.toc("get", "2"))

    def test_precompact_logs_the_unlogged_tail_once(self):
        self.hook()
        self.hook("precompact")
        self.hook("precompact")
        self.assertEqual(self.toc("list").count("§"), 1)
        self.assertIn("7 attempts", self.toc("get", "1"))

    def test_grep_finds_original_wording(self):
        self.hook()
        self.toc("add", "Retry", "gist without the number")
        self.assertIn("§1", self.toc("grep", "7 ATTEMPTS"))
        self.assertIn("no matches", self.toc("grep", "zebra"))

    def test_summaries_and_malformed_lines_are_skipped(self):
        self.append(record("user", "a lossy summary", isCompactSummary=True), "not json\n", record("user", "kept"))
        self.hook()
        out = self.toc("get", "tail")
        self.assertIn("kept", out)
        self.assertNotIn("lossy", out)

    def test_read_only_mode_writes_nothing(self):
        self.hook()
        before = (self.dir / ".toc" / "index.json").read_text()
        self.toc("add", "x", "y", code=1, TOC_READONLY="1")
        self.hook("precompact", TOC_READONLY="1")
        self.assertEqual((self.dir / ".toc" / "index.json").read_text(), before)

    def test_errors_are_reported(self):
        self.toc("list", code=1)  # toc not started in this project
        self.hook()
        self.toc("get", "99", code=1)

    def test_missing_transcript_does_not_crash(self):
        self.hook()
        self.toc("add", "Retry", "limit 7")
        self.transcript.unlink()
        self.assertIn("empty", self.toc("get", "1"))


class V1(Base, unittest.TestCase):
    version = "toc"


class V2(Base, unittest.TestCase):
    version = "toc-v2"

    def test_grep_terms_rank_sections_by_matches(self):
        self.hook()
        self.toc("add", "One", "a")
        self.append(record("user", "retry\nretry timeout"))
        self.toc("add", "Two", "b")
        out = self.toc("grep", "retry", "timeout")
        self.assertLess(out.index("§2"), out.index("§1"))


if __name__ == "__main__":
    unittest.main()
