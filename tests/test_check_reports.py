"""Tests for tools/check_reports.py with fixture repos (a fake analysis.py writes the bench report)."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import check_reports as cr  # noqa: E402

ANALYSIS = '''import json, os, sys
from pathlib import Path
root = Path(__file__).resolve().parent.parent.parent
d = root / "benches" / "B" / "docs"
(d / "design-analysis").mkdir(parents=True, exist_ok=True)
(d / "design-analysis.md").write_text("# report\\nvalue 1\\n")
(d / "design-analysis" / "values.json").write_text(json.dumps({"a": 1, "formula_stamps_at": os.environ["AGENTEDA_EQ_STAMPS_AT"]}))
(d / "design-analysis" / "library-inputs.json").write_text("[]\\n")
'''


def write(p, text):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def git_with_stamps(root):
    """A git repo at root whose stamps/ is committed; returns the commit (the report's formula_stamps_at)."""
    def git(*args):
        return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()
    root.mkdir(parents=True, exist_ok=True)
    git("init", "-q")
    write(root / "stamps/equations/tester.toml", '[stamp."eq.x.y"]\nhash = "0123456789ab"\ndate = "2026-12-01"\n')
    git("add", "stamps")
    git("-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-qm", "stamps")
    return git("rev-parse", "HEAD")


class Reports(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.root = Path(self._t.name) / "repo"
        r = self.root
        self.sha = git_with_stamps(r)
        write(r / "benches/B/bench.zen", "")
        write(r / "blocks/B/analysis.py", ANALYSIS)
        write(r / "benches/B/docs/design-analysis.md", "# report\nvalue 1\n")
        write(r / "benches/B/docs/design-analysis/values.json", json.dumps({"a": 1, "formula_stamps_at": self.sha}))
        write(r / "benches/B/docs/design-analysis/library-inputs.json", "[]\n")

    def tearDown(self):
        self._t.cleanup()

    def rules(self):
        fs, n = cr.run(self.root, self.root)
        return {f.rule for f in fs}, n

    def test_fresh_passes(self):
        self.assertEqual(self.rules(), (set(), 1))

    def test_stamp_only_commit_keeps_the_report_fresh(self):
        write(self.root / "stamps/equations/other.toml", '[stamp."eq.x.y"]\nhash = "fedcba987654"\ndate = "2026-12-02"\n')
        self.assertEqual(self.rules(), (set(), 1))  # uncommitted stamps: the report's own commit is read
        subprocess.run(["git", "add", "stamps"], cwd=self.root, check=True)
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-qm", "more"],
                       cwd=self.root, check=True, capture_output=True)
        self.assertEqual(self.rules(), (set(), 1))

    def test_dirty_or_unknown_stamp_source_is_stale(self):
        for value in ("unknown", self.sha + "+dirty", None):
            d = {"a": 1} if value is None else {"a": 1, "formula_stamps_at": value}
            write(self.root / "benches/B/docs/design-analysis/values.json", json.dumps(d))
            self.assertEqual(self.rules()[0], {"REP-STALE"}, value)

    def test_stale_md_fails(self):
        write(self.root / "benches/B/docs/design-analysis.md", "# report\nvalue 2\n")
        self.assertEqual(self.rules()[0], {"REP-STALE"})

    def test_results_date_only_difference_passes(self):
        write(self.root / "blocks/B/analysis.py", ANALYSIS.replace("# report\\n", "# report\\n- Results date: 2026-11-18.\\n"))
        write(self.root / "benches/B/docs/design-analysis.md", "# report\n- Results date: 2026-11-17.\nvalue 1\n")
        self.assertEqual(self.rules(), (set(), 1))

    def test_results_date_plus_value_difference_fails(self):
        write(self.root / "blocks/B/analysis.py", ANALYSIS.replace("# report\\n", "# report\\n- Results date: 2026-11-18.\\n"))
        write(self.root / "benches/B/docs/design-analysis.md", "# report\n- Results date: 2026-11-17.\nvalue 2\n")
        self.assertEqual(self.rules()[0], {"REP-STALE"})

    def test_stale_values_fails(self):
        write(self.root / "benches/B/docs/design-analysis/values.json", '{"a": 2}')
        self.assertEqual(self.rules()[0], {"REP-STALE"})

    def test_stale_or_missing_library_inputs_fails(self):
        p = self.root / "benches/B/docs/design-analysis/library-inputs.json"
        write(p, '[{"value": "X", "key": "k", "input": "X:k"}]\n')
        self.assertEqual(self.rules()[0], {"REP-STALE"})
        p.unlink()
        self.assertEqual(self.rules()[0], {"REP-STALE"})

    def test_check_never_writes_into_repo(self):
        write(self.root / "benches/B/docs/design-analysis.md", "old\n")
        self.rules()
        self.assertEqual((self.root / "benches/B/docs/design-analysis.md").read_text(), "old\n")

    def test_zero_benches_fails(self):
        (self.root / "benches/B/bench.zen").unlink()
        self.assertEqual(self.rules(), ({"REP-NO-BENCHES"}, 0))

    def test_missing_values_fails(self):
        (self.root / "benches/B/docs/design-analysis/values.json").unlink()
        self.assertIn("REP-VALUES", self.rules()[0])

    def test_empty_values_fails(self):
        write(self.root / "benches/B/docs/design-analysis/values.json", "{}")
        self.assertIn("REP-VALUES", self.rules()[0])

    def test_invalid_values_fails(self):
        write(self.root / "benches/B/docs/design-analysis/values.json", "")
        self.assertIn("REP-VALUES", self.rules()[0])

    def test_missing_analysis_script_fails(self):
        (self.root / "blocks/B/analysis.py").unlink()
        self.assertIn("REP-GENERATE", self.rules()[0])

    def test_failing_script_fails(self):
        write(self.root / "blocks/B/analysis.py", "raise SystemExit(3)\n")
        self.assertIn("REP-GENERATE", self.rules()[0])

    def test_script_writing_nothing_cannot_pass(self):
        write(self.root / "blocks/B/analysis.py", "pass\n")
        self.assertIn("REP-STALE", self.rules()[0])


if __name__ == "__main__":
    unittest.main()
