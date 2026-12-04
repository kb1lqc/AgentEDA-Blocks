"""Tests for tools/board_label.py with a temp git repo (no network, no pcb)."""

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import board_label as bl  # noqa: E402

BOARD = '''PinHeader = Module("@stdlib/generics/PinHeader.zen")
A = Module("github.com/kb1lqc/AgentEDA-Blocks/blocks/BlockA/BlockA.zen")
B = Module("github.com/kb1lqc/AgentEDA-Blocks/blocks/BlockB/BlockB.zen")
J1 = PinHeader(name="J1", pins=1)
J2 = PinHeader(
    name="J2",
    pins=2,
)
SA = A(name="SA")
SB = B(name="SB")
'''

BOARD_OK = '''A = Module("github.com/kb1lqc/AgentEDA-Blocks/blocks/BlockA/BlockA.zen")
B = Module("github.com/kb1lqc/AgentEDA-Blocks/blocks/BlockB/BlockB.zen")
SA = A(name="SA")
SB = B(name="SB")
'''


def write(p, text=""):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


def make_repo(tmp, label_b=None, board=BOARD, analysis=False):
    """A repo with BlockA pinned at v0.1.0 (labelled REVIEWED at the tag) and BlockB pinned at v0.2.0 (labelled
    label_b at its tag, or no label line when None). BlockA's working copy differs from its tag."""
    root = Path(tmp) / "repo"
    write(root / "pcb.toml", '[dependencies]\n'
          '"github.com/kb1lqc/AgentEDA-Blocks/blocks/BlockA" = "0.1.0"\n'
          '"github.com/kb1lqc/AgentEDA-Blocks/blocks/BlockB" = "0.2.0"\n')
    write(root / "benches/BlockA/docs/design-analysis.md", "# A\n\n- Results date: 2026-01-01\n- Label: **REVIEWED**\n")
    b_text = "# B\n" if label_b is None else f"# B\n\n- Label: **{label_b}**\n"
    write(root / "benches/BlockB/docs/design-analysis.md", b_text)
    write(root / "boards/Bd/Bd.zen", board)
    if analysis:
        write(root / "boards/Bd/analysis.py", "")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "release")
    git(root, "tag", "blocks/BlockA/v0.1.0")
    git(root, "tag", "blocks/BlockB/v0.2.0")
    write(root / "benches/BlockA/docs/design-analysis.md", "# A\n\n- Label: **DRAFT · fp 1 DIFF**\n")  # not committed
    return root


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = bl.main(list(argv))
    return rc, out.getvalue()


class TestLabel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_line_and_table(self):
        root = make_repo(self.tmp.name)
        self.assertEqual(bl.labels(root), {
            "Bd": "DRAFT · 1 blocks without a label at their pinned tag · 2 non-library parts · no board analysis"})
        text = bl.render(root, "Bd")
        self.assertIn("| BlockA | blocks/BlockA/v0.1.0 | REVIEWED | DRAFT · fp 1 DIFF |", text)
        self.assertIn("| BlockB | blocks/BlockB/v0.2.0 | none (release predates labels) | - |", text)
        self.assertIn("- J1, J2 (@stdlib/generics/PinHeader.zen)", text)
        self.assertIn("Board analysis: none", text)

    def test_write_then_check_passes_and_edit_fails(self):
        root = make_repo(self.tmp.name)
        self.assertEqual(run("--root", str(root))[0], 0)
        self.assertEqual(run("--root", str(root), "--check"), (0, "board_label: PASS (1 boards)\n"))
        label = root / "boards/Bd/docs/label.md"
        label.write_text(label.read_text() + "edited\n")
        rc, out = run("--root", str(root), "--check")
        self.assertEqual(rc, 1)
        self.assertEqual(out, "board_label: FAIL boards/Bd/docs/label.md stale\n")
        label.unlink()
        self.assertIn("missing", run("--root", str(root), "--check")[1])

    def test_call_names_finds_name_anywhere_in_args(self):
        t = 'J3 = X(pins=2, name="J3")\nJ4 = X(\n  name="J4", note="a (b)")\nY = X\nJ5 = X(pins=f(1), P1=N("n"), name="J5")\n'
        self.assertEqual(bl.call_names(t, "X"), ["J3", "J4", "J5"])

    def test_zero_boards_pass(self):
        root = Path(self.tmp.name) / "empty"
        root.mkdir()
        self.assertEqual(run("--root", str(root), "--check"), (0, "board_label: PASS (0 boards)\n"))

    def test_unknown_board_exit_2(self):
        root = make_repo(self.tmp.name)
        self.assertEqual(run("--root", str(root), "Nope")[0], 2)

    def test_all_reviewed_with_analysis(self):
        root = make_repo(self.tmp.name, label_b="REVIEWED", board=BOARD_OK, analysis=True)
        self.assertEqual(bl.labels(root), {"Bd": "REVIEWED · 2 blocks"})
        self.assertIn("Board analysis: boards/Bd/analysis.py", bl.render(root, "Bd"))


if __name__ == "__main__":
    unittest.main()
