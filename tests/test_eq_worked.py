"""Tests for tools/eq_worked.py (worked-calculation cards) and tools/eq_review.py (the stamp button flow)."""

import datetime
import importlib.util
import inspect
import os
import sys
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
sys.path.insert(0, str(HERE))
import eq_review  # noqa: E402
import eq_worked as W  # noqa: E402

SRC = textwrap.dedent('''\
    def err(i, r, tol, off):
        """Docstring."""
        r_act = r * (1 + tol)  # shunt resistance with tolerance [ohm]
        seen = i * r_act / r  # current the nominal calibration reports [A]
        gain_error = seen - i  # error from the shunt tolerance [A]
        offset_error = off / r  # offset of the amplifier [A]
        return gain_error + offset_error
    ''')
NS = {}
exec(SRC, NS)  # noqa: S102  (a fixture function)
FN = NS["err"]
EQ = SimpleNamespace(src=SRC, record={"symbols": {"i": {"meaning": "current", "unit": "A"}, "result": {"meaning": "error", "unit": "A"}}})
CASE = {"i": 6.0, "r": 0.01, "tol": 0.005, "off": 1e-6}


def spec(**kw):
    base = {"purpose": "p", "compare": "c", "budget": ["gain_error", "offset_error"],
            "inputs": {k: {"source": f"design choice: {k}"} for k in CASE},
            "sanity": {"set": {"tol": 0.0, "off": 0.0}, "expect": "0.0", "text": "perfect parts give nothing"}}
    base.update(kw)
    return base


def build(sp, case=CASE):
    return W.model(EQ, FN, sp, case, lambda name: None)


class Steps(unittest.TestCase):
    def test_steps_words_units_and_order(self):
        steps, fdef = W.parse_steps(SRC)
        self.assertEqual([s["name"] for s in steps], ["r_act", "seen", "gain_error", "offset_error"])
        self.assertEqual(steps[0]["words"], "shunt resistance with tolerance")
        self.assertEqual(steps[0]["unit"], "ohm")
        self.assertEqual(W.return_expr(fdef), "gain_error + offset_error")

    def test_trace_reads_the_locals_of_one_run(self):
        result, loc = W.trace_locals(FN, CASE)
        self.assertEqual(result, loc["gain_error"] + loc["offset_error"])
        self.assertAlmostEqual(loc["r_act"], 0.01005)
        self.assertEqual(loc["i"], 6.0)

    def test_substitution_puts_numbers_in_and_collapses_calls(self):
        steps, _ = W.parse_steps("def f(a, b):\n    x = a * g(b) + b  # words [A]\n    return x\n")
        self.assertEqual(W.substituted(steps[0]["node"], {"a": 2.0, "b": 3.0}), "2 * g(...) + 3")


class Model(unittest.TestCase):
    def test_a_good_card_is_built_from_the_run_not_typed(self):
        m, problems = build(spec())
        self.assertEqual(problems, [])
        self.assertEqual(m["result"], FN(**CASE))
        self.assertEqual([r["name"] for r in m["budget"]], ["gain_error", "offset_error"])
        self.assertIn("shunt resistance", W.worked_html(m))
        self.assertIn("| **total** |", "\n".join(W.worked_markdown(m)))

    def test_input_without_a_source_is_a_problem(self):
        sp = spec()
        del sp["inputs"]["off"]["source"]
        _, problems = build(sp)
        self.assertTrue(any("no source" in p for p in problems))

    def test_budget_that_does_not_add_up_is_a_problem(self):
        _, problems = build(spec(budget=["gain_error"]))
        self.assertTrue(any("does not add up" in p for p in problems))

    def test_wrong_sanity_expectation_is_a_problem(self):
        sp = spec()
        sp["sanity"]["expect"] = "1.0"
        _, problems = build(sp)
        self.assertTrue(any("sanity test" in p for p in problems))

    def test_missing_sanity_and_missing_case_argument(self):
        sp = spec()
        del sp["sanity"]
        self.assertTrue(any("missing [sanity]" in p for p in build(sp)[1]))
        self.assertTrue(any("no argument" in p for p in build(spec(), {"i": 1.0})[1]))

    def test_typed_value_and_renamed_case_argument(self):
        sp = spec()
        sp["inputs"]["tol"] = {"source": "design choice: typed", "value": 0.01}
        sp["inputs"]["off"] = {"source": "design choice: renamed", "from": "i"}
        m, problems = build(sp)
        self.assertEqual(problems, [])
        self.assertEqual({i["name"]: i["value"] for i in m["inputs"]}["tol"], 0.01)


class Review(unittest.TestCase):
    def run_publish(self, answers=None):
        lines, seen = [], []

        def run(cmd):
            seen.append(cmd)
            for key, ans in (answers or {}).items():
                if key in cmd:
                    return ans
            return 0, {"HEAD": "main\n", "api": "me\n", "create": "https://github.com/o/r/pull/1\n"}.get(
                next((k for k in ("HEAD", "api", "create") if k in cmd), ""), "")
        rc = eq_review.publish(HERE, ["B:f"], ["blocks/B/equations.toml"], "B", run, lines.append,
                               today=datetime.date(2026, 1, 2), python="py")
        return rc, lines, seen

    def test_branch_name_and_collision(self):
        d = datetime.date(2026, 1, 2)
        self.assertEqual(eq_review.branch_name("Blk", "Me", d, set()), "review/blk-eq-me-20260102")
        self.assertEqual(eq_review.branch_name("Blk", "Me", d, {"review/blk-eq-me-20260102"}), "review/blk-eq-me-20260102-2")

    def test_dirty_tree_changes_nothing(self):
        rc, lines, seen = self.run_publish({"--porcelain": (0, " M blocks/x.py\n")})
        self.assertEqual(rc, 1)
        self.assertIn("uncommitted changes", lines[-1])
        self.assertFalse(any("switch" in c for c in seen))

    def test_stamp_refusal_switches_back_and_deletes_the_branch(self):
        rc, lines, seen = self.run_publish({"stamp": (1, "refused\n")})
        self.assertEqual(rc, 1)
        self.assertIn(["git", "branch", "-D", "review/b-eq-me-20260102"], seen)
        self.assertIn("Nothing was stamped", lines[-1])

    def test_extra_changed_file_is_not_committed(self):
        calls = {"n": 0}

        def run(cmd):
            if cmd[:3] == ["git", "status", "--porcelain"]:
                calls["n"] += 1
                return 0, "" if calls["n"] == 1 else " M blocks/B/equations.toml\n M other.py\n"
            return 0, "me\n" if cmd[:2] == ["gh", "api"] else ("main\n" if "--abbrev-ref" in cmd else "")
        lines = []
        rc = eq_review.publish(HERE, ["B:f"], ["blocks/B/equations.toml"], "B", run, lines.append,
                               today=datetime.date(2026, 1, 2), python="py")
        self.assertEqual(rc, 1)
        self.assertIn("unexpected changes (other.py)", lines[-1])

    def test_full_flow_order(self):
        lines, seen = [], []
        inner = eq_review.dry_runner(["blocks/B/equations.toml"])

        def run(cmd):
            seen.append(cmd)
            return inner(cmd)
        rc = eq_review.publish(HERE, ["B:f"], ["blocks/B/equations.toml"], "B", run, lines.append,
                               today=datetime.date(2026, 1, 2), python="py")
        self.assertEqual(rc, 0)
        names = [c[1] if c[0] == "git" or c[1] != "tools/equations.py" else c[2] for c in seen]
        order = [n for n in names if n in ("fetch", "switch", "stamp", "tools/verify.py", "add", "commit", "push")]
        self.assertEqual(order, ["fetch", "switch", "stamp", "tools/verify.py", "add", "commit", "push"])
        self.assertEqual(lines[-1], "PR: https://github.com/OWNER/AgentEDA-Blocks/pull/0")

    def test_agent_is_refused_unless_dry_run(self):
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            self.assertEqual(eq_review.run_review(SimpleNamespace(), "B"), 1)


class Defaults(unittest.TestCase):
    def test_new_block_scaffolds_a_worked_sidecar_of_comments_only(self):
        import tempfile
        spec_ = importlib.util.spec_from_file_location("equations_cli_d", HERE / "tools" / "equations.py")
        eqt = importlib.util.module_from_spec(spec_)
        sys.modules["equations_cli_d"] = eqt
        spec_.loader.exec_module(eqt)
        with tempfile.TemporaryDirectory() as t:
            rc, msg = eqt.new_block(t, "Blk")
            text = (Path(t) / "blocks/Blk/worked.toml").read_text()
        self.assertEqual(rc, 0)
        self.assertIn("worked.toml", msg)
        self.assertTrue(all(ln.startswith("#") for ln in text.splitlines()))
        self.assertIn("requires one [<fn>] card for every public equation", text)

    def test_sequences_compare_elementwise_and_numbers_show_short(self):
        self.assertTrue(W.close((1.0, [2.0, None]), [1.0, (2.0, None)]))
        self.assertFalse(W.close((1.0, 2.0), (1.0, 2.1)))
        self.assertEqual(W.num([1.0, 2.0, 3.0, 4.0, 5.0]), "(1, 2, 3, 4, ... 5 items)")

    def test_shared_input_source_label_is_the_default(self):
        sp = spec()
        sp["inputs"] = {}
        args, problems = W.resolve_inputs(sp, ["i", "r"], CASE, None, {"i": {"source": "s1"}, "r": {"source": "s2"}})
        self.assertEqual((problems, args), ([], {"i": 6.0, "r": 0.01}))
        _, problems = W.resolve_inputs(sp, ["i"], CASE, None, {})
        self.assertTrue(any("no source" in p for p in problems))


class RealBlock(unittest.TestCase):
    def test_every_block_equation_has_a_reproducing_card(self):
        spec_ = importlib.util.spec_from_file_location("equations_cli_w", HERE / "tools" / "equations.py")
        eqt = importlib.util.module_from_spec(spec_)
        sys.modules["equations_cli_w"] = eqt
        spec_.loader.exec_module(eqt)
        try:
            eqt.get_eqlib()
            repo = eqt.Repo(HERE)
        except (eqt.LibraryMissing, SystemExit) as e:
            self.skipTest(str(e))
        own = [e for e in repo.own if repo.home[e.id][0] == "block"]
        self.assertGreaterEqual(len(own), 40)
        self.assertEqual(sorted(e.id for e in own if e.id not in repo.worked), [])
        for eq in own:
            self.assertNotIn("extends", eq.record)
            m = repo.worked[eq.id]
            self.assertTrue(all(r["words"] for r in m["steps"]))
        self.assertEqual(repo.failures(), [])


if __name__ == "__main__":
    unittest.main()
