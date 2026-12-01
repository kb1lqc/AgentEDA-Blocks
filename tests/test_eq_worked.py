"""Tests for tools/eq_worked.py (worked-calculation cards) and tools/eq_review.py (the stamp button flow)."""

import datetime
import importlib.util
import inspect
import math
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
    base = {"purpose": "p", "compare": "c", "relative_to": "i", "budget": ["gain_error", "offset_error"],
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


def _inner(x, k):
    """Scale x and add one."""
    y = x * k  # scaled value [A]
    return y + 1.0


def _mid(x, k):
    z = _inner(x, k)  # inner result [A]
    return z


def _deep(x, k):
    w = _mid(x, k)  # mid result [A]
    return w


def _outer(i, k):
    """Outer."""
    a = _inner(i, k) * 2.0  # twice the inner result [A]
    b = math.sqrt(4.0)  # a standard-library call is never opened [1]
    return a + b


OUTER_SRC = inspect.getsource(_outer)
OUTER_EQ = SimpleNamespace(src=OUTER_SRC, record={"symbols": {"result": {"meaning": "out", "unit": "A"}}})
OUTER_CASE = {"i": 6.0, "k": 2.0}


def outer_spec(**kw):
    base = {"purpose": "p", "compare": "c", "inputs": {k: {"source": f"design choice: {k}"} for k in OUTER_CASE},
            "sanity": {"set": {"i": 0.0}, "expect": "2.0 * 1.0 + 2.0", "text": "zero in, one-times-two plus two out"}}
    base.update(kw)
    return base


def _looped(i, k):
    """Calls one function from a loop."""
    acc = 0.0  # running total [A]
    for n in range(5):
        acc += _inner(i + n, k)
    return acc


LOOP_EQ = SimpleNamespace(src=inspect.getsource(_looped), record={"symbols": {"result": {"meaning": "out", "unit": "A"}}})


def _reassign(a):
    x = a * 2.0  # first value [A]
    x = x + 1.0  # second value [A]
    return x


def _iter(a):
    x = a  # start [A]
    for _ in range(4):
        x = x / 2.0  # halved on each pass [A]
    return x


def _branchy(a, flag):
    if flag:
        b = a + 1.0  # taken only when the flag is set [A]
    return a


def _shaped(i, k):
    a = i * k  # scaled [A]
    b = i  # copy [A]
    return a * 2.0 - b


_E = {"symbols": {"result": {"meaning": "out", "unit": "A"}}}
RE_EQ = SimpleNamespace(src=inspect.getsource(_reassign), record=_E)
IT_EQ = SimpleNamespace(src=inspect.getsource(_iter), record=_E)
BR_EQ = SimpleNamespace(src=inspect.getsource(_branchy), record=_E)


class OpenCalls(unittest.TestCase):
    def test_trace_records_the_callee_with_args_locals_and_result_but_not_stdlib(self):
        result, loc, calls, _ = W.trace_run(_outer, OUTER_CASE)
        self.assertEqual(result, 28.0)
        self.assertEqual([c["name"] for c in calls], ["_inner"])
        c = calls[0]
        self.assertEqual(c["args"], {"x": 6.0, "k": 2.0})
        self.assertEqual((c["locals"]["y"], c["result"]), (12.0, 13.0))
        self.assertEqual(loc["a"], 26.0)

    def test_callees_are_recorded_two_levels_deep_and_no_further(self):
        _, _, calls, _ = W.trace_run(_deep, {"x": 1.0, "k": 2.0})
        self.assertEqual([c["name"] for c in calls], ["_mid"])
        self.assertEqual([c["name"] for c in calls[0]["children"]], ["_inner"])
        self.assertEqual(calls[0]["children"][0]["children"], [])

    def test_trace_does_not_leave_a_tracer_behind(self):
        W.trace_run(_outer, OUTER_CASE)
        self.assertIsNone(sys.gettrace())

    def test_card_opens_the_call_under_its_step_in_order(self):
        m, probs = W.model(OUTER_EQ, _outer, outer_spec(), OUTER_CASE, lambda n: None)
        self.assertEqual(probs, [])
        got = [(r["depth"], r["kind"], r["name"]) for r in m["steps"]]
        self.assertEqual(got, [(0, "step", "a"), (1, "call", "_inner"), (1, "step", "y"), (1, "ret", "returns"),
                               (0, "step", "b")])
        y = m["steps"][2]
        self.assertEqual((y["subst"], y["value"], y["words"]), ("6 * 2", 12.0, "scaled value"))
        self.assertEqual(m["steps"][1]["words"], "Scale x and add one.")
        self.assertIn("x=6", m["steps"][1]["subst"])

    def test_rendered_page_shows_the_opened_call_indented(self):
        m, _ = W.model(OUTER_EQ, _outer, outer_spec(), OUTER_CASE, lambda n: None)
        self.assertIn("inside _inner", W.worked_html(m))
        self.assertIn("\u21b3 inside `_inner`", "\n".join(W.worked_markdown(m)))

    def test_a_loop_calling_one_function_is_opened_once_for_its_last_call_and_counted(self):
        _, _, calls, _ = W.trace_run(_looped, OUTER_CASE)
        self.assertEqual(len(calls), 1)
        self.assertEqual((calls[0]["count"], calls[0]["args"]["x"]), (5, 10.0))  # the LAST call (n = 4), five in all
        sp = outer_spec(sanity={"set": {"i": 0.0}, "expect": "25.0", "text": "k=2: 2 x (0+1+2+3+4) + 5"})
        m, probs = W.model(LOOP_EQ, _looped, sp, OUTER_CASE, lambda n: None)
        self.assertEqual(probs, [])
        calls_rows = [r for r in m["steps"] if r["kind"] == "call"]
        self.assertEqual(len(calls_rows), 1)
        self.assertIn("called 5 times", calls_rows[0]["words"])
        self.assertIn("last call", calls_rows[0]["words"])

    def test_a_callee_that_is_not_a_plain_def_is_shown_by_value_only(self):
        c = {"code": (lambda z: z).__code__, "name": "<lambda>", "args": {"z": 3.0}, "line": 1, "children": [],
             "locals": {"z": 3.0}, "result": 3.0}
        rows = W.callee_rows(c, 1)
        self.assertEqual([r["kind"] for r in rows], ["call"])
        self.assertEqual(rows[0]["value"], 3.0)


class Context(unittest.TestCase):
    def test_relative_to_gives_percent_of_an_input(self):
        m, probs = W.model(OUTER_EQ, _outer, outer_spec(relative_to="i"), OUTER_CASE, lambda n: None)
        self.assertEqual(probs, [])
        self.assertAlmostEqual(m["relative"]["pct"], 100.0 * 28.0 / 6.0)

    def test_relative_to_a_zero_or_missing_input_is_a_problem(self):
        _, probs = W.model(OUTER_EQ, _outer, outer_spec(relative_to="nope"), OUTER_CASE, lambda n: None)
        self.assertTrue(any("relative_to" in p for p in probs))
        _, probs = W.model(OUTER_EQ, _outer, outer_spec(relative_to="i"), {"i": 0.0, "k": 2.0}, lambda n: None)
        self.assertTrue(any("relative_to" in p for p in probs))

    def test_alone_runs_the_function_with_everything_else_perfect(self):
        al = {"base": {"i": 0.0, "k": 1.0}, "term": [{"label": "i only", "keep": ["i"]}, {"label": "k only", "keep": ["k"]}]}
        m, probs = W.model(OUTER_EQ, _outer, outer_spec(alone=al), OUTER_CASE, lambda n: None)
        self.assertEqual(probs, [])
        rows = m["alone"]["rows"]
        self.assertEqual([r["value"] for r in rows], [_outer(6.0, 1.0), _outer(0.0, 2.0)])
        self.assertEqual(m["alone"]["sum"], sum(r["value"] for r in rows))
        self.assertIn("difference", W.worked_html(m))

    def test_alone_naming_an_unknown_input_or_a_kept_input_outside_base_is_a_problem(self):
        _, probs = W.model(OUTER_EQ, _outer, outer_spec(alone={"base": {"zz": 0.0}, "term": []}), OUTER_CASE, lambda n: None)
        self.assertTrue(any("zz" in p for p in probs))
        al = {"base": {"i": 0.0}, "term": [{"label": "t", "keep": ["k"]}]}
        _, probs = W.model(OUTER_EQ, _outer, outer_spec(alone=al), OUTER_CASE, lambda n: None)
        self.assertTrue(any("keeps 'k'" in p for p in probs))


def _ret_call(i, k):
    """Calls a function only in its return line."""
    return _inner(i, k) + 1.0


RET_EQ = SimpleNamespace(src=inspect.getsource(_ret_call), record={"symbols": {"result": {"meaning": "out", "unit": "A"}}})


class Gates(unittest.TestCase):
    ERR_EQ = SimpleNamespace(src=OUTER_SRC, record={"symbols": {"result": {"meaning": "error, measured minus true", "unit": "A"}}})

    def test_an_error_result_needs_relative_to(self):
        _, probs = W.model(self.ERR_EQ, _outer, outer_spec(), OUTER_CASE, lambda n: None)
        self.assertTrue(any("relative_to" in p for p in probs))
        _, probs = W.model(self.ERR_EQ, _outer, outer_spec(relative_to="i"), OUTER_CASE, lambda n: None)
        self.assertEqual(probs, [])

    def test_a_fraction_valued_error_needs_no_relative_to(self):
        eq = SimpleNamespace(src=OUTER_SRC, record={"symbols": {"result": {"meaning": "fractional error", "unit": "1"}}})
        _, probs = W.model(eq, _outer, outer_spec(), OUTER_CASE, lambda n: None)
        self.assertEqual(probs, [])

    def test_a_call_in_the_return_line_is_still_opened(self):
        sp = outer_spec(sanity={"set": {"i": 0.0}, "expect": "2.0", "text": "one plus one"})
        m, probs = W.model(RET_EQ, _ret_call, sp, OUTER_CASE, lambda n: None)
        self.assertEqual(probs, [])
        self.assertEqual([(r["depth"], r["kind"]) for r in m["steps"]], [(1, "call"), (1, "step"), (1, "ret")])


class HiddenCalculation(unittest.TestCase):
    def test_result_row_shows_the_return_expression_with_the_numbers(self):
        m, probs = build(spec())
        self.assertEqual(probs, [])
        self.assertEqual(m["return_subst"], f"{W.num(m['steps'][2]['value'])} + {W.num(m['steps'][3]['value'])}")
        self.assertIn("gain_error + offset_error  =  ", W.worked_html(m))
        self.assertIn("gain_error + offset_error  =  ", "\n".join(W.worked_markdown(m)))

    def test_a_reassigned_name_shows_each_statements_own_numbers(self):
        sp = outer_spec(sanity={"set": {"a": 0.0}, "expect": "1.0", "text": "zero in, one out"})
        sp["inputs"] = {"a": {"source": "design choice: a"}}
        m, probs = W.model(RE_EQ, _reassign, sp, {"a": 6.0}, lambda n: None)
        self.assertEqual(probs, [])
        first, second = m["steps"][0], m["steps"][1]
        self.assertEqual((first["subst"], first["value"]), ("6 * 2.0", 12.0))
        self.assertEqual((second["subst"], second["value"]), ("12 + 1.0", 13.0))  # not the final x on both rows

    def test_a_loop_step_shows_the_last_pass_and_the_pass_count(self):
        sp = outer_spec(sanity={"set": {"a": 0.0}, "expect": "0.0", "text": "nothing halves to nothing"})
        sp["inputs"] = {"a": {"source": "design choice: a"}}
        m, probs = W.model(IT_EQ, _iter, sp, {"a": 6.0}, lambda n: None)
        self.assertEqual(probs, [])
        loop = next(r for r in m["steps"] if r["nest"] == "loop")
        self.assertEqual((loop["subst"], loop["value"], loop["runs"]), ("0.75 / 2.0", 0.375, 4))
        self.assertIn("last of 4 passes", W._label(loop))

    def test_a_branch_step_not_taken_is_shown_as_such_and_is_no_problem(self):
        sp = outer_spec(sanity={"set": {"flag": False}, "expect": "6.0", "text": "unchanged"})
        sp["inputs"] = {"a": {"source": "design choice: a"}, "flag": {"source": "design choice: flag"}}
        m, probs = W.model(BR_EQ, _branchy, sp, {"a": 6.0, "flag": False}, lambda n: None)
        self.assertEqual(probs, [])
        row = m["steps"][0]
        self.assertEqual((row["nest"], row["reached"], row["subst"]), ("branch", False, "(not reached in this case)"))

    def test_a_nested_step_without_a_comment_is_a_problem(self):
        src = "def f(a):\n    x = a  # s [A]\n    for i in range(2):\n        x = x + 1\n    return x\n"
        steps, _ = W.parse_steps(src)
        self.assertEqual([(s["name"], s["ctx"], bool(s["words"])) for s in steps], [("x", (), True), ("x", ("loop",), False)])

    def test_an_error_result_must_return_a_plain_difference(self):
        eq = SimpleNamespace(src=inspect.getsource(_shaped), record={"symbols": {"result": {"meaning": "error", "unit": "A"}}})
        sp = outer_spec(relative_to="i", sanity={"set": {"i": 0.0}, "expect": "0.0", "text": "zero"})
        _, probs = W.model(eq, _shaped, sp, OUTER_CASE, lambda n: None)
        self.assertTrue(any("plain difference" in p for p in probs))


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
            self.assertTrue(all(r["words"] for r in m["steps"] if r["depth"] == 0))  # own steps only; opened callees may be blank
        for block in sorted({repo.home[e.id][1] for e in own}):
            md = repo.page_markdown("t", block)
            mine = [e for e in own if repo.home[e.id][1] == block]
            for eq in mine:
                sec = md[md.index(f"`{eq.id}`"):]
                sec = sec[:sec.find("\n## ")] if "\n## " in sec else sec
                self.assertLess(sec.index("$$"), sec.index("Steps, top to bottom"), eq.id)  # the equation leads the card
                self.assertLess(sec.index("Steps, top to bottom"), sec.index("<details>"), eq.id)
            page = repo.page_html("t", block)
            self.assertEqual(page.count("Details: symbols, cite, source, calls, cases"), len(mine), block)
        self.assertEqual(repo.failures(), [])


if __name__ == "__main__":
    unittest.main()
