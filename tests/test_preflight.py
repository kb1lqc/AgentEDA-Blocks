import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import preflight as pf  # noqa: E402

WF = '''env:
  PCB_VERSION: v0.4.105
steps:
  - uses: actions/setup-python@v5
    with:
      python-version: "3.12"
'''


class Preflight(unittest.TestCase):
    def test_workflow_pins_are_read(self):
        self.assertEqual(pf.workflow_pins(WF), ("v0.4.105", "3.12"))
        self.assertEqual(pf.workflow_pins("nothing"), (None, None))

    def test_matching_toolchain_has_no_mismatch(self):
        self.assertEqual(pf.parity("pcbc 0.4.105\n", WF, "3.12"), [])

    def test_other_pcb_or_python_is_reported(self):
        self.assertIn("CI pins v0.4.105", pf.parity("pcbc 0.4.102\n", WF, "3.12")[0])
        self.assertIn("python 3.13 here", pf.parity("pcbc 0.4.105\n", WF, "3.13")[0])
        self.assertIn("not found", pf.parity("", WF, "3.12")[0])

    def test_other_kicad_is_reported(self):
        wf = WF.replace("steps:", "env:\n  KICAD_IMAGE_TAG: 10.0.8\nsteps:")
        self.assertEqual(pf.parity("pcbc 0.4.105\n", wf, "3.12", kicad_out="10.0.8\n"), [])
        self.assertIn("KiCad 10.0.1 here, CI uses 10.0.8", pf.parity("pcbc 0.4.105\n", wf, "3.12", kicad_out="10.0.1\n")[0])
        self.assertEqual(pf.parity("pcbc 0.4.105\n", wf, "3.12"), [])  # not compared when not given


    def test_unit_test_modules_are_named_and_test_bind_is_excluded(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for n in ("test_b.py", "test_a.py", "test_bind.py", "helper.py"):
                (Path(d) / n).write_text("")
            self.assertEqual(pf.unit_test_modules(d), ["tests.test_a", "tests.test_b"])


if __name__ == "__main__":
    unittest.main()
