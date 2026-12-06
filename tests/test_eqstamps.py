"""Formula stamps in per-login files (tools/eqstamps.py), the migration (tools/migrate_eq_stamps.py) and the stamp
source of reports. Stamp hashes are valid on Python 3.12 only."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
sys.path.insert(0, str(HERE))
import eqstamps as S  # noqa: E402
import migrate_eq_stamps as M  # noqa: E402
from tests import test_equations as te  # noqa: E402  (the fixture repo of the equations tests)

PINNED = sys.version_info[:2] == (3, 12)
H = "0123456789ab"
H2 = "fedcba987654"
EQ = SimpleNamespace(id="B.total", hash=H + "0" * 52)


def write(p, text):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


class Stamps(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.root = Path(self._t.name) / "repo"
        self.root.mkdir()

    def tearDown(self):
        self._t.cleanup()

    def put(self, eid, login, h12=H, date="2026-12-01", block="B", mark=False):
        return S.put(self.root, eid, block, login, h12, date, mark)

    def test_lines_pick_the_current_stamp_then_the_latest(self):
        self.put("B.total", "alice", H, "2026-12-01")
        self.put("B.total", "bob", H2, "2026-12-03")
        self.assertEqual(S.lines(self.root, {"B.total": H + "0" * 52}),
                         {"B.total": f"human:alice 2026-12-01 equation-review B.total hash {H}"})
        self.assertEqual(S.lines(self.root, {"B.total": "1" * 64}),
                         {"B.total": f"human:bob 2026-12-03 equation-review B.total hash {H2}"})

    def test_a_revoke_removes_a_stamp_and_anyone_may_revoke(self):
        self.put("B.total", "alice")
        write(self.root / "stamps/blocks/B/carol.toml",
              f'[revoke."B.total"]\ntarget = "Alice {H}"\nreason = "checked the wrong formula"\n')
        self.assertEqual(S.lines(self.root, {"B.total": H}), {})

    def test_a_revoke_without_a_reason_revokes_nothing_and_is_an_error(self):
        self.put("B.total", "alice")
        write(self.root / "stamps/blocks/B/carol.toml", f'[revoke."B.total"]\ntarget = "alice {H}"\nreason = ""\n')
        self.assertIn("alice", S.lines(self.root, {"B.total": H})["B.total"])
        self.assertTrue(any(lv == "ERROR" and "no reason" in m for lv, m in S.problems(self.root, {"B.total"})))

    def test_write_sorts_keeps_other_entries_and_marks_only_the_new_one(self):
        self.put("B.zeta", "alice", H2)
        self.put("B.total", "alice", H, mark=True)
        text = (self.root / "stamps/blocks/B/alice.toml").read_text()
        self.assertEqual(text, (
            f'{S.MARK}\n[stamp."B.total"]\nhash = "{H}"\ndate = "2026-12-01"\n\n'
            f'[stamp."B.zeta"]\nhash = "{H2}"\ndate = "2026-12-01"\n\n'))
        self.put("B.total", "alice", H2, date="2026-12-05")  # replace: the mark goes with the old stamp
        self.assertNotIn(S.MARK, (self.root / "stamps/blocks/B/alice.toml").read_text())
        self.assertEqual(tomllib.loads((self.root / "stamps/blocks/B/alice.toml").read_text())["stamp"]["B.total"],
                         {"hash": H2, "date": "2026-12-05"})

    def test_write_refuses_a_result_that_does_not_parse_back_and_writes_nothing(self):
        path = write(self.root / "stamps/blocks/B/alice.toml", '[stamp."B.old"]\nhash = 5\ndate = "2026-12-01"\n')
        before = path.read_text()
        with self.assertRaises(ValueError):
            self.put("B.total", "alice")
        self.assertEqual(path.read_text(), before)
        with self.assertRaises(ValueError):
            self.put("B.total", "alice", h12="XYZ")

    def test_topic_stamps_live_in_the_equations_folder(self):
        S.put(self.root, "eq.divider.ratio", None, "alice", H, "2026-12-01")
        self.assertTrue((self.root / "stamps/equations/alice.toml").is_file())
        self.assertEqual(S.problems(self.root, {"eq.divider.ratio"}), [])

    def test_problems_flag_each_malformed_case(self):
        write(self.root / "stamps/blocks/B/bad-.toml", "")  # bad login
        write(self.root / "stamps/blocks/B/broken.toml", "[stamp\n")  # invalid TOML
        write(self.root / "stamps/blocks/B/extra.toml", f'[other]\nx = 1\n[stamp."B.total"]\nhash = "{H}"\n')
        write(self.root / "stamps/blocks/B/wrongfolder.toml", f'[stamp."C.total"]\nhash = "{H}"\ndate = "2026-12-01"\n')
        write(self.root / "stamps/equations/topic.toml", f'[stamp."B.total"]\nhash = "{H}"\ndate = "2026-12-01"\n')
        write(self.root / "stamps/blocks/B/ghost.toml", f'[stamp."B.ghost"]\nhash = "{H}"\ndate = "2026-12-01"\n')
        write(self.root / "stamps/blocks/B/loose/x.toml", "")  # not in stamps/blocks/<Block>/
        out = S.problems(self.root, {"B.total"})
        text = "\n".join(f"{lv} {m}" for lv, m in out)
        for needle in ("bad-.toml", "broken.toml", "unknown table or key 'other'", "stamp B.total needs",
                       "wrongfolder.toml: stamp C.total is in the wrong folder", "topic.toml: stamp B.total is in the wrong folder",
                       "loose/x.toml", "WARN", "B.ghost"):
            self.assertIn(needle, text)
        self.assertFalse(any(lv == "WARN" for lv, _ in S.problems(self.root, None)))  # no unknown-id check without the set

    def test_read_skips_what_problems_reports(self):
        write(self.root / "stamps/blocks/B/bad-.toml", f'[stamp."B.total"]\nhash = "{H}"\ndate = "2026-12-01"\n')
        self.assertEqual(S.read(self.root), ({}, set()))

    def test_apply_lays_in_the_line_and_recomputes_the_state(self):
        class Lib:
            @staticmethod
            def _state(e):
                v = e.record.get("verified")
                return "NEW" if v is None else ("HUMAN_VERIFIED" if v.endswith(e.hash[:12]) else "STALE")
        a = SimpleNamespace(id="B.total", hash=H + "0" * 52, record={"verified": "stale junk"}, state="FIX_FIRST")
        b = SimpleNamespace(id="B.other", hash="f" * 64, record={}, state="NEW")
        self.put("B.total", "alice", H)
        S.apply(self.root, [a, b], Lib)
        self.assertEqual(a.record["verified"], f"human:alice 2026-12-01 equation-review B.total hash {H}")
        self.assertEqual(a.state, "HUMAN_VERIFIED")
        self.assertNotIn("verified", b.record)
        self.assertEqual(b.state, "NEW")

    def test_source_sha_env_git_dirty_and_unknown(self):
        with mock.patch.dict(os.environ, {S.ENV: "a" * 40}):
            self.assertEqual(S.source_sha(self.root), "a" * 40)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(S.ENV, None)
            self.assertEqual(S.source_sha(self.root), "unknown")  # not a git repo
            git = self.git
            git("init", "-q")
            self.assertEqual(S.source_sha(self.root), "unknown")  # no commit touches stamps/
            self.put("B.total", "alice")
            self.assertEqual(S.source_sha(self.root), "unknown+dirty")
            git("add", "stamps")
            git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "s")
            sha = git("rev-parse", "HEAD")
            self.assertEqual(S.source_sha(self.root), sha)
            self.put("B.total", "bob")
            self.assertEqual(S.source_sha(self.root), sha + "+dirty")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()


class Migrate(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.root = Path(self._t.name) / "repo"
        write(self.root / "equations/t.toml", "[equation.f]\ntitle = \"x\"\n"
              f'verified = "human:alice 2026-12-01 equation-review eq.t.f hash {H}"  {S.MARK}\nlatex = ["a"]\n')
        write(self.root / "blocks/B/equations.toml", "# head\n[equation.total]\ntitle = \"y\"\n"
              f'verified = "human:bob 2026-12-02 equation-review B.total hash {H2}"\n')

    def tearDown(self):
        self._t.cleanup()

    def run_migrate(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = M.main(["--root", str(self.root), *args])
        return rc, out.getvalue()

    def test_moves_each_stamp_keeps_the_other_bytes_and_is_idempotent(self):
        rc, out = self.run_migrate("--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("dry run: 2 stamp(s)", out)
        self.assertIn("verified", (self.root / "equations/t.toml").read_text())  # dry run writes nothing
        rc, _ = self.run_migrate()
        self.assertEqual(rc, 0)
        self.assertEqual((self.root / "equations/t.toml").read_text(), "[equation.f]\ntitle = \"x\"\nlatex = [\"a\"]\n")
        self.assertEqual((self.root / "blocks/B/equations.toml").read_text(), "# head\n[equation.total]\ntitle = \"y\"\n")
        self.assertEqual((self.root / "stamps/equations/alice.toml").read_text(),
                         f'{S.MARK}\n[stamp."eq.t.f"]\nhash = "{H}"\ndate = "2026-12-01"\n\n')
        self.assertEqual(tomllib.loads((self.root / "stamps/blocks/B/bob.toml").read_text())["stamp"],
                         {"B.total": {"hash": H2, "date": "2026-12-02"}})
        self.assertEqual(self.run_migrate()[0], 0)  # nothing left to move

    def test_a_machine_value_or_a_wrong_id_refuses_and_writes_nothing(self):
        write(self.root / "equations/t.toml", '[equation.f]\nverified = "sonnet-audit 2026-11-18 blind"\n')
        before = (self.root / "equations/t.toml").read_text()
        rc, out = self.run_migrate()
        self.assertEqual(rc, 1)
        self.assertIn("machine value", out)
        self.assertEqual((self.root / "equations/t.toml").read_text(), before)
        self.assertFalse((self.root / "stamps").exists())
        write(self.root / "equations/t.toml", f'[equation.f]\nverified = "human:alice 2026-12-01 equation-review eq.u.f hash {H}"\n')
        self.assertEqual(self.run_migrate()[0], 1)


@unittest.skipUnless(PINNED and te.LIB is not None, "stamp hashes need Python 3.12 and the library")
class MigrationKeepsStates(te.Fixture):
    def test_every_state_is_identical_before_and_after(self):
        e = self.repo().by_id["eq.divider.ratio"]
        write(self.root / "equations/divider.toml", (self.root / "equations/divider.toml").read_text().replace(
            "[equation.ratio]\n", f'[equation.ratio]\nverified = "human:kb1lqc 2026-11-30 equation-review eq.divider.ratio hash {e.hash[:12]}"  {S.MARK}\n'))
        old = {x.id: x.state for x in te.LIB.load(self.root / "equations/divider.toml", self.root / "equations/divider.py",
                                                  "eq.divider")}
        self.assertEqual(old["eq.divider.ratio"], "HUMAN_VERIFIED")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(M.main(["--root", str(self.root)]), 0)
        new = {x.id: x.state for x in self.repo().own}
        self.assertEqual(new["eq.divider.ratio"], old["eq.divider.ratio"])
        self.assertNotIn("verified", (self.root / "equations/divider.toml").read_text())


if __name__ == "__main__":
    unittest.main()
