"""Tests for .github/scripts/release.py: which GitHub Releases a release creates, and that a dry run creates none."""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SPEC = importlib.util.spec_from_file_location("release", Path(__file__).resolve().parent.parent / ".github/scripts/release.py")
R = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(R)


class ReleasePlan(unittest.TestCase):
    def test_repo_version_only(self):
        tags = [("components/A/B/v1.0.0", "B v1.0.0"), ("v0.12.0", "AgentEDA-Parts v0.12.0")]
        self.assertEqual(R.release_plan(tags, "v0.12.0"), [("v0.12.0", "AgentEDA-Parts v0.12.0", True)])

    def test_blocks_each_last_latest(self):
        tags = [("blocks/A/v0.4.0", "A v0.4.0"), ("blocks/B/v0.4.0", "B v0.4.0")]
        self.assertEqual(R.release_plan(tags, ""), [("blocks/A/v0.4.0", "A v0.4.0", False), ("blocks/B/v0.4.0", "B v0.4.0", True)])

    def test_components_alone_get_none(self):
        self.assertEqual(R.release_plan([("components/A/B/v1.0.0", "B v1.0.0")], ""), [])


class Main(unittest.TestCase):
    def run_main(self, args, plan):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "plan.json"
            p.write_text(json.dumps({"packages": plan}))
            out = io.StringIO()
            with mock.patch.object(R, "git", side_effect=lambda *a: "" if a[0] in ("tag", "push") else "abc1234"), \
                    mock.patch.object(R, "gh_release") as gh, contextlib.redirect_stdout(out):
                rc = R.main([str(p), *args])
            return rc, out.getvalue(), gh

    PLAN = [{"path": "components/A/B", "tag": "components/A/B/v1.0.0", "message": "B v1.0.0"}]

    def test_dry_run_creates_no_release(self):
        rc, out, gh = self.run_main(["--version", "v0.12.0", "--label", "AgentEDA-Parts"], self.PLAN)
        self.assertEqual(rc, 0)
        self.assertIn("GitHub Release(s): `v0.12.0` (Latest)", out)
        gh.assert_not_called()

    def test_push_creates_the_release(self):
        rc, _, gh = self.run_main(["--version", "v0.12.0", "--label", "AgentEDA-Parts", "--push"], self.PLAN)
        self.assertEqual(rc, 0)
        gh.assert_called_once_with("v0.12.0", "AgentEDA-Parts v0.12.0", True)


if __name__ == "__main__":
    unittest.main()
