"""Tests for tools/bump_library.py: key parsing, latest-tag selection, refusals, dry-run. No network, no pcb."""

import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import bump_library as bl  # noqa: E402


def sh(cwd, *cmd):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, env=env)


def make_library(root, tags):
    lib = Path(root) / "lib-repo"
    (lib / "lib").mkdir(parents=True)
    (lib / "lib" / "__init__.py").write_text("")
    sh(lib, "git", "init", "-q")
    sh(lib, "git", "add", "-A")
    sh(lib, "git", "commit", "-qm", "a")
    for t in tags:
        sh(lib, "git", "tag", t)
    return lib


def make_repo(root, dep_lines):
    repo = Path(root) / "blocks-repo"
    (repo / "blocks" / "Foo").mkdir(parents=True)
    (repo / "analysis").mkdir()
    (repo / "benches").mkdir()
    (repo / "blocks" / "Foo" / "pcb.toml").write_text("[dependencies]\n" + dep_lines)
    (repo / "analysis" / "_zl.py").write_text('PARTS_VERSION = "v0.8.0"\n')
    sh(repo, "git", "init", "-q")
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "commit", "-qm", "a")
    return repo


TAGS = ["v0.9.0", "components/Murata/GCM188/v0.9.0", "components/Murata/GCM188/v0.10.0",
        "components/Murata/GCM188/v0.2.0", "components/Vishay/WSK2512/v0.6.0", "components/Vishay/WSK2512-LOW/v0.7.0",
        "components/Vishay/WSK2512/not-a-version"]
DEPS = ('"github.com/acme/renamed-lib/components/Murata/GCM188" = "0.6.0"\n'
        '"github.com/acme/renamed-lib/components/Vishay/WSK2512@0.6" = "0.6.0"\n'
        '"github.com/other/thing" = "1.0.0"\n')


class Parse(unittest.TestCase):
    def test_without_minor(self):
        self.assertEqual(bl.parse_dep_key("github.com/kb1lqc/AgentEDA-Parts/components/Murata/GCM188"),
                         ("github.com/kb1lqc/AgentEDA-Parts", "Murata", "GCM188", None))

    def test_with_minor_and_owner_repo_kept(self):
        self.assertEqual(bl.parse_dep_key("github.com/acme/new-name/components/Vishay/WSK2512-LOW@0.6"),
                         ("github.com/acme/new-name", "Vishay", "WSK2512-LOW", "0.6"))

    def test_non_component(self):
        self.assertIsNone(bl.parse_dep_key("github.com/kb1lqc/AgentEDA-Blocks/blocks/Foo"))


class Tags(unittest.TestCase):
    def test_version_sort_not_string_sort(self):
        with tempfile.TemporaryDirectory() as t:
            lib = make_library(t, TAGS)
            latest = bl.latest_tags(lib)
            self.assertEqual(latest[("Murata", "GCM188")], "0.10.0")
            self.assertEqual(latest[("Vishay", "WSK2512")], "0.6.0")
            self.assertEqual(latest[("Vishay", "WSK2512-LOW")], "0.7.0")

    def test_plan_uses_existing_prefix(self):
        with tempfile.TemporaryDirectory() as t:
            lib, repo = make_library(t, TAGS), make_repo(t, DEPS)
            items, prefixes = bl.plan(repo, lib)
            self.assertEqual(prefixes, {"github.com/acme/renamed-lib"})
            self.assertEqual([(u, n, o) for _b, u, n, o in items],
                             [("github.com/acme/renamed-lib/components/Murata/GCM188", "0.10.0", "0.6.0"),
                              ("github.com/acme/renamed-lib/components/Vishay/WSK2512", "0.6.0", "0.6.0")])

    def test_missing_component_tag(self):
        with tempfile.TemporaryDirectory() as t:
            lib = make_library(t, ["v0.9.0"])
            repo = make_repo(t, DEPS)
            with self.assertRaises(bl.Fail):
                bl.plan(repo, lib)


class Refusals(unittest.TestCase):
    def test_dirty_tree(self):
        with tempfile.TemporaryDirectory() as t:
            repo = make_repo(t, DEPS)
            self.assertEqual(bl.tree_errors(repo), [])
            (repo / "docs" / "briefs").mkdir(parents=True)
            (repo / "docs" / "briefs" / "x.md").write_text("x")
            self.assertEqual(bl.tree_errors(repo), [])
            (repo / "analysis" / "_zl.py").write_text("changed\n")
            self.assertIn("not clean", bl.tree_errors(repo)[0])

    def test_library_not_at_tag(self):
        with tempfile.TemporaryDirectory() as t:
            lib = make_library(t, ["v0.9.0"])
            (lib / "x").write_text("x")
            sh(lib, "git", "add", "-A")
            sh(lib, "git", "commit", "-qm", "b")
            errs = bl.library_errors(lib, "v0.9.0")
            self.assertEqual(len(errs), 1)
            self.assertIn("worktree add", errs[0])
            self.assertIn("export AGENTEDA_PARTS=", errs[0])

    def test_library_dirty_and_ok_and_missing_tag(self):
        with tempfile.TemporaryDirectory() as t:
            lib = make_library(t, ["v0.9.0"])
            self.assertEqual(bl.library_errors(lib, "v0.9.0"), [])
            self.assertIn("not found", bl.library_errors(lib, "v0.10.0")[0])
            (lib / "lib" / "__init__.py").write_text("changed")
            self.assertIn("not clean", bl.library_errors(lib, "v0.9.0")[0])

    def test_main_refuses_dirty_tree(self):
        with tempfile.TemporaryDirectory() as t:
            lib, repo = make_library(t, TAGS), make_repo(t, DEPS)
            (repo / "analysis" / "_zl.py").write_text("changed\n")
            buf = io.StringIO()
            rc = bl.main(["v0.9.0", "--library", str(lib), "--dry-run"], repo=repo, out=lambda s: buf.write(s + "\n"))
            self.assertEqual(rc, 1)
            self.assertIn("not clean", buf.getvalue())


class DryRun(unittest.TestCase):
    def test_dry_run_output_and_no_change(self):
        with tempfile.TemporaryDirectory() as t:
            lib, repo = make_library(t, TAGS), make_repo(t, DEPS)
            buf = io.StringIO()
            rc = bl.main(["v0.9.0", "--library", str(lib), "--dry-run"], repo=repo, out=lambda s: buf.write(s + "\n"))
            text = buf.getvalue()
            self.assertEqual(rc, 0)
            self.assertIn("(cd blocks/Foo && pcb add github.com/acme/renamed-lib/components/Murata/GCM188@0.10.0)", text)
            self.assertIn("PARTS_VERSION | v0.8.0 | v0.9.0", " ".join(text.split()))
            self.assertIn("Murata/GCM188", text)
            self.assertEqual(bl.tree_errors(repo), [])
            self.assertEqual(bl.read_zl_version(repo), "v0.8.0")

    def test_set_zl_version(self):
        with tempfile.TemporaryDirectory() as t:
            repo = make_repo(t, DEPS)
            self.assertEqual(bl.set_zl_version(repo, "v0.9.0"), "v0.8.0")
            self.assertEqual(bl.read_zl_version(repo), "v0.9.0")


if __name__ == "__main__":
    unittest.main()
