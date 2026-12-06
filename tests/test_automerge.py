"""tools/automerge.py: which PRs CI may merge by itself (stamp-only) on a temp git repo with real equations.

Needs the library's lib/equations.py ($AGENTEDA_PARTS) and Python 3.12 for the hashes."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tests import test_equations as te  # noqa: E402  (the fixture equations of the equations tests)

_spec = importlib.util.spec_from_file_location("automerge_cli", HERE / "tools" / "automerge.py")
A = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(A)

G = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
ZL = A.eqt.default_zl(HERE)
DATE = "2026-12-01"
RATIO, TOTAL = "eq.divider.ratio", "B.total"
ALICE_EQ, ALICE_B = "stamps/equations/alice.toml", "stamps/blocks/B/alice.toml"
README = "# Blocks\n\nProse.\n"


def stamp(key, h12, date=DATE):
    return f'[stamp."{key}"]\nhash = "{h12}"\ndate = "{date}"\n'


@unittest.skipUnless(te.LIB is not None and te.PINNED, "needs the library's lib/equations.py and Python 3.12")
class Automerge(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.root = Path(self._t.name) / "repo"
        self.root.mkdir()
        env = mock.patch.dict(os.environ, {"AGENTEDA_PARTS": str(ZL)})
        env.start()
        self.addCleanup(env.stop)
        files = {"equations/divider.py": te.TOPIC_PY,
                 "equations/divider.toml": te.rec("ratio", "Divider ratio", "k = R_b/(R_t+R_b)", ["r_top", "r_bot"]),
                 "blocks/B/equations.py": te.BLOCK_PY,
                 "blocks/B/equations.toml": te.rec("total", "Total", "T = f(a,b,c)", ["a", "b", "c"]),
                 "README.md": README,
                 ALICE_EQ: stamp(RATIO, "0" * 12, "2026-12-01")}
        self.write(files)
        h = A.eqt.Repo(self.root, ZL).by_id
        self.h = {RATIO: h[RATIO].hash[:12], TOTAL: h[TOTAL].hash[:12]}
        files[ALICE_EQ] = stamp(RATIO, self.h[RATIO])
        self.write(files)
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("checkout", "-q", "-b", "pr")

    def git(self, *args):
        subprocess.run(G + list(args), cwd=self.root, check=True, capture_output=True)

    def write(self, files):
        for p, t in files.items():
            f = self.root / p
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(t, encoding="utf-8")

    def verdict(self, files=None, rm=(), author="alice"):
        self.write(files or {})
        for p in rm:
            self.git("rm", "-q", p)
        self.git("add", "-A")
        self.git("commit", "-qm", "pr", "--allow-empty")
        return A.classify(self.root, "main", "pr", author)

    def assertVerdict(self, v, cls, merge, reason=None):
        self.assertEqual((v["class"], v["merge"]), (cls, merge), v["reasons"])
        if reason:
            self.assertTrue(any(reason in r for r in v["reasons"]), v["reasons"])


class StampOnly(Automerge):
    def test_new_own_block_stamp_matching_head_merges(self):
        self.assertVerdict(self.verdict({ALICE_B: stamp(TOTAL, self.h[TOTAL])}), "stamp-only", True)

    def test_login_compared_case_insensitively(self):
        self.assertVerdict(self.verdict({ALICE_B: stamp(TOTAL, self.h[TOTAL])}, author="Alice"), "stamp-only", True)

    def test_someone_elses_file_is_manual(self):
        v = self.verdict({"stamps/equations/bob.toml": stamp(RATIO, self.h[RATIO])})
        self.assertVerdict(v, "manual", False, "not the author's")

    def test_removed_entry_is_manual(self):
        v = self.verdict({ALICE_EQ: ""})
        self.assertVerdict(v, "manual", False, "removed or changed")

    def test_changed_entry_is_manual(self):
        v = self.verdict({ALICE_EQ: stamp(RATIO, self.h[RATIO], "2026-12-06")})
        self.assertVerdict(v, "manual", False, "removed or changed")

    def test_wrong_hash_is_manual(self):
        v = self.verdict({ALICE_B: stamp(TOTAL, "0" * 12)})
        self.assertVerdict(v, "manual", False, "not the current hash")

    def test_unknown_equation_is_manual(self):
        v = self.verdict({ALICE_EQ: stamp(RATIO, self.h[RATIO]) + stamp("eq.nope.fn", "1" * 12)})
        self.assertVerdict(v, "manual", False, "no equation eq.nope.fn")

    def test_stamp_file_plus_another_file_is_manual(self):
        v = self.verdict({ALICE_B: stamp(TOTAL, self.h[TOTAL]), "README.md": README + "More.\n"})
        self.assertVerdict(v, "manual", False, "not a stamp file")

    def test_deleted_stamp_file_is_manual(self):
        self.assertVerdict(self.verdict({}, rm=[ALICE_EQ]), "manual", False, "deleted")

    def test_no_changes_is_manual(self):
        self.assertVerdict(self.verdict({}), "manual", False, "no changes")

    def test_mode_change_is_manual(self):
        (self.root / ALICE_EQ).chmod(0o755)
        self.assertVerdict(self.verdict({}), "manual", False, "mode 100755")

    def test_head_code_is_never_run(self):
        """Repo runs the records' code: it must come from the merge base. A PR head whose equations.py would run is
        refused as a non-stamp file before any code runs; here the stamp-only head is hashed on the base tree."""
        calls = []
        real = A.eqt.Repo

        def spy(root, *a, **k):
            calls.append(Path(root))
            return real(root, *a, **k)
        with mock.patch.object(A.eqt, "Repo", spy):
            self.assertVerdict(self.verdict({ALICE_B: stamp(TOTAL, self.h[TOTAL])}), "stamp-only", True)
            self.assertVerdict(self.verdict({"blocks/B/equations.py": te.BLOCK_PY + "\nimport os\n"}), "manual", False,
                               "not a stamp file")
        self.assertEqual(len(calls), 1)  # only the stamp-only verdict built a Repo

    def test_wrong_folder_stamp_does_not_count(self):
        import eqstamps
        (self.root / "stamps/blocks/C").mkdir(parents=True)
        (self.root / "stamps/blocks/C/alice.toml").write_text(stamp(TOTAL, self.h[TOTAL]), encoding="utf-8")
        self.assertNotIn(TOTAL, eqstamps.read(self.root)[0])


if __name__ == "__main__":
    unittest.main()
