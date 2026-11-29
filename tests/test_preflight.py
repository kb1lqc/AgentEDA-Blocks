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


if __name__ == "__main__":
    unittest.main()
