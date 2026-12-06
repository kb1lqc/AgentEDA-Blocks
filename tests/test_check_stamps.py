"""tools/check_stamps.py: the library's checker, pointed at this repo's equation records, in a temp git repo."""
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("blocks_check_stamps", HERE / "tools" / "check_stamps.py")
cs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cs)

REC = '[equation.ratio]\ntitle = "t"\n'


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@unittest.skipUnless((cs.ZL / "tools" / "check_stamps.py").is_file(), "library checkout missing")
class CheckStamps(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "t@example.invalid")
        git(self.root, "config", "user.name", "t")
        for p in ("blocks/B/equations.toml", "equations/topic.toml", "docs/other.toml"):
            (self.root / p).parent.mkdir(parents=True, exist_ok=True)
            (self.root / p).write_text(REC)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")

    def stamp(self, path, who):
        p = self.root / path
        p.write_text(REC + f'verified = "human:{who} 2026-12-05 equation-review x hash abc"  # comment\n')
        git(self.root, "commit", "-qam", "stamp")

    def check(self, author):
        return cs.library_checker().check(str(self.root), "main~1", "HEAD", author)

    def test_block_and_topic_stamps_must_name_the_author(self):
        self.stamp("blocks/B/equations.toml", "alice")
        self.assertEqual(self.check("alice")[0], [])
        msgs, n = self.check("bob")
        self.assertEqual(n, 1)
        self.assertIn("names alice, but the PR author is bob", msgs[0])

    def test_topic_file_is_covered_and_other_toml_is_not(self):
        self.stamp("equations/topic.toml", "alice")
        self.assertEqual(len(self.check("bob")[0]), 1)
        git(self.root, "reset", "-q", "--hard", "main~1")
        self.stamp("docs/other.toml", "alice")
        self.assertEqual(self.check("bob"), ([], 0))

    def stamp_file(self, path, text=None):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text or '[stamp."eq.x.y"]\nhash = "0123456789ab"\ndate = "2026-12-01"\n')
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "stamp file")

    def stamp_msgs(self, author, base="main~1"):
        return cs.stamp_findings(str(self.root), base, "HEAD", author)

    def test_stamp_files_must_be_the_authors_own(self):
        self.stamp_file("stamps/equations/alice.toml")
        self.assertEqual(self.stamp_msgs("Alice"), [])
        msgs = self.stamp_msgs("bob")
        self.assertEqual(len(msgs), 1)
        self.assertIn("names alice, but the PR author is bob", msgs[0])

    def test_stamp_file_in_the_wrong_place(self):
        self.stamp_file("stamps/alice.toml")
        self.assertIn("lives at stamps/blocks/<Block>/<login>.toml", self.stamp_msgs("alice")[0])

    def test_deleted_stamp_file_is_a_finding(self):
        self.stamp_file("stamps/blocks/B/alice.toml")
        base = subprocess.run(["git", "-C", str(self.root), "rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True).stdout.strip()
        git(self.root, "rm", "-q", "stamps/blocks/B/alice.toml")
        git(self.root, "commit", "-qm", "delete")
        self.assertTrue(any("deleted" in m for m in self.stamp_msgs("alice", base=base)))

    def test_stamp_file_with_an_error_is_a_finding(self):
        self.stamp_file("stamps/blocks/B/alice.toml", '[stamp."B.total"]\nhash = "short"\ndate = "2026-12-01"\n')
        msgs = self.stamp_msgs("alice")
        self.assertEqual(len(msgs), 1)
        self.assertIn("needs exactly hash (12 hex) and date", msgs[0])


if __name__ == "__main__":
    unittest.main()
