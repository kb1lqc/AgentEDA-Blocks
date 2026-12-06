"""Tests for tools/equations.py, analysis/_eq.py and the REP-CASES rule, on a temp fixture repo.

Needs the library's lib/equations.py ($AGENTEDA_PARTS) and Python 3.12 for the hash and state tests."""

import contextlib
import inspect
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
sys.path.insert(0, str(HERE))
import check_reports as cr  # noqa: E402
import eqstamps  # noqa: E402
import importlib.util  # noqa: E402

# Load the CLI by path under a unique name: `import equations` is ambiguous with the topic package equations/ when
# several test modules share one process (as in tools/preflight.py).
_spec = importlib.util.spec_from_file_location("equations_cli", HERE / "tools" / "equations.py")
eqt = importlib.util.module_from_spec(_spec)
sys.modules["equations_cli"] = eqt
_spec.loader.exec_module(eqt)
from analysis import _eq  # noqa: E402

try:
    LIB = eqt.get_eqlib()
except eqt.LibraryMissing:
    LIB = None
PINNED = sys.version_info[:2] == (3, 12)

TOPIC_PY = '''import math


def ratio(r_top, r_bot):
    """Divider ratio."""
    return r_bot / (r_top + r_bot)
'''
BLOCK_PY = '''def total(a, b, c):
    return (a * b + c) / (a + b + c) + (a - b) * c
'''
LIB_PY = '''def double(x):
    return 2 * x
'''


def rec(fn, title, latex, syms, search='terms x; none found'):
    s = "\n".join(f'{k} = {{ tex = "{k}", meaning = "{k} meaning", unit = "1" }}' for k in syms + ["result"])
    r = f'reuse_search = "{search}"\n' if search else ""
    return (f'[equation.{fn}]\ntitle = "{title}"\nkind = "derived"\nlatex = [\'{latex}\']\n'
            f'cite = "not a datasheet equation"\n{r}\n[equation.{fn}.symbols]\n{s}\n')


def write(p, text):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def quiet(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = eqt.main(argv)
    return rc, out.getvalue()


@unittest.skipIf(LIB is None, "library lib/equations.py not found (set AGENTEDA_PARTS)")
class Fixture(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.tmp = Path(self._t.name)
        self.root, self.zl = self.tmp / "repo", self.tmp / "zl"
        r = self.root
        write(r / "equations/divider.py", TOPIC_PY)
        write(r / "equations/divider.toml", rec("ratio", "Divider ratio", "k = R_b/(R_t+R_b)", ["r_top", "r_bot"]))
        write(r / "blocks/B/equations.py", BLOCK_PY)
        write(r / "blocks/B/equations.toml", rec("total", "Total", "T = f(a,b,c)", ["a", "b", "c"]))
        write(self.zl / "components/Mfr/Part/calc.py", LIB_PY)
        write(self.zl / "components/Mfr/Part/equations.toml", rec("double", "Double", "y = 2x", ["x"]))
        d = r / "benches/B/docs/design-analysis"
        write(d / "values.json", json.dumps({"k_out": 0.5, "t_out": 2.0}))
        write(d / "account.json", json.dumps({"outputs": {"k_out": {"value": 0.5, "unit": "1", "basis": "b"}},
                                              "requirements": []}))
        self.cases = [{"id": "eq.divider.ratio", "args": {"r_top": 1.0, "r_bot": 1.0}, "result": 0.5, "key": "k_out"},
                      {"id": "Part.double", "args": {"x": 1.0}, "result": 2.0, "key": "t_out"}]
        self.write_cases()

    def tearDown(self):
        self._t.cleanup()

    def write_cases(self):
        write(self.root / "benches/B/docs/design-analysis/equation-cases.json", json.dumps({"cases": self.cases}))

    def repo(self):
        return eqt.Repo(self.root, self.zl)

    def eq(self, id_):
        return self.repo().by_id[id_]

    def stamp(self, id_):
        e = self.eq(id_)
        kind, name = self.repo().home[e.id]
        eqstamps.write(self.root, e, name if kind == "block" else None, "tester", "2026-11-28")

    def edit(self, rel, old, new):
        p = self.root / rel
        t = p.read_text()
        self.assertIn(old, t)
        p.write_text(t.replace(old, new))


class Checks(Fixture):
    def test_fixture_passes_and_counts(self):
        r = self.repo()
        self.assertEqual(r.failures(), [])
        self.assertEqual(r.count_line(), "equations: 0 of 2 checked (0 FIX_FIRST); library: 0 of 1")

    @unittest.skipUnless(PINNED, "hashes are valid on Python 3.12 only")
    def test_stale_after_equation_and_code_edit_unchanged_on_comment(self):
        self.stamp("eq.divider.ratio")
        self.assertEqual(self.eq("eq.divider.ratio").state, "HUMAN_VERIFIED")
        py = "equations/divider.py"
        self.edit(py, "    return r_bot", "    # a comment\n    return r_bot")
        self.edit(py, '"""Divider ratio."""', '"""Another docstring."""')
        self.assertEqual(self.eq("eq.divider.ratio").state, "HUMAN_VERIFIED")
        self.edit(py, "r_bot / (r_top + r_bot)", "r_bot / (r_bot + r_top)")
        self.assertEqual(self.eq("eq.divider.ratio").state, "STALE")
        self.stamp("eq.divider.ratio")
        self.edit("equations/divider.toml", "k = R_b/(R_t+R_b)", "k = R_b/(R_b+R_t)")
        self.assertEqual(self.eq("eq.divider.ratio").state, "STALE")

    def test_case_mismatch_is_fix_first(self):
        self.cases[0]["result"] = 0.6
        self.write_cases()
        r = self.repo()
        self.assertEqual(r.by_id["eq.divider.ratio"].state, "FIX_FIRST" if PINNED else "UNKNOWN")
        self.assertTrue(any("recomputed 0.5, recorded 0.6" in f for f in r.failures()))
        self.assertIn("(1 FIX_FIRST)", r.count_line())

    def test_case_disagreeing_with_values_json_fails(self):
        d = self.root / "benches/B/docs/design-analysis/values.json"
        d.write_text(json.dumps({"k_out": 0.7, "t_out": 2.0}))
        self.assertTrue(any("values.json['k_out']" in f for f in self.repo().failures()))

    def test_judged_key_without_case_is_flagged(self):
        del self.cases[0]
        self.write_cases()
        f = self.repo().failures()
        self.assertTrue(any("judged key 'k_out'" in x and x.startswith("B:") for x in f), f)

    def test_block_without_cases_is_not_migrated(self):
        (self.root / "benches/B/docs/design-analysis/equation-cases.json").unlink()
        r = self.repo()
        self.assertEqual(r.failures(), [])
        self.assertEqual(r.not_migrated, ["B"])

    def test_copy_detected_with_renamed_names(self):
        write(self.root / "blocks/B/analysis.py",
              "def mine(p, q, s):\n    return (p * q + s) / (p + q + s) + (p - q) * s\n")
        write(self.root / "blocks/B/inline-baseline.toml", "count = 99\n")
        f = self.repo().failures()
        self.assertTrue(any("blocks/B/analysis.py:1" in x and "copy of registered equation B.total" in x for x in f), f)

    def test_copy_of_library_equation_detected_and_unrelated_not(self):
        write(self.root / "blocks/B/analysis.py", "def other(a, b):\n    return a ** 2 + b * 3 - a / (b + 7) + math.sqrt(a)\n")
        write(self.root / "blocks/B/inline-baseline.toml", "count = 7\n")
        self.assertEqual(self.repo().failures(), [])

    def test_missing_reuse_search_flagged(self):
        write(self.root / "equations/divider.toml", rec("ratio", "Divider ratio", "k = R_b/(R_t+R_b)", ["r_top", "r_bot"], search=""))
        f = self.repo().failures()
        self.assertTrue(any("reuse_search" in x for x in f), f)

    def test_function_without_record_and_signature_drift(self):
        self.edit("equations/divider.py", "def ratio(r_top, r_bot)", "def ratio(r_top, r_bot, extra)")
        self.assertTrue(any("symbols lack parameter(s): extra" in x for x in self.repo().failures()))
        self.edit("equations/divider.py", "    return r_bot", "    return r_bot\n\n\ndef another(x):\n    return x")
        self.assertTrue(any("eq.divider.another" in x and "no [equation.another] record" in x for x in self.repo().failures()))

    def test_unknown_case_id(self):
        self.cases.append({"id": "eq.nope.fn", "args": {}, "result": 1.0, "key": None})
        self.write_cases()
        self.assertTrue(any("no equation with id 'eq.nope.fn'" in x for x in self.repo().failures()))

    def _selection_account(self):
        d = self.root / "benches/B/docs/design-analysis/account.json"
        d.write_text(json.dumps({"outputs": {"k_out": {"value": 0.5, "unit": "1", "basis": "b"},
                                             "sel": {"value": 3.0, "unit": "ohm", "basis": "chosen"}}, "requirements": []}))

    def _exempt(self, key="sel"):
        p = self.root / "blocks/B/equations.toml"
        p.write_text(p.read_text() + f'\n[[not_equation]]\nkey = "{key}"\nreason = "chosen by a selection procedure"\n')

    def test_exempt_key_is_not_fix_first_and_listed_on_the_page(self):
        self._selection_account()
        self.assertTrue(any("judged key 'sel'" in x for x in self.repo().failures()))
        self._exempt()
        r = self.repo()
        self.assertEqual(r.failures(), [])
        self.assertEqual(r.count_line(), "equations: 0 of 2 checked (0 FIX_FIRST, 1 exempt); library: 0 of 1")
        md, page = r.page_markdown("t", "B"), r.page_html("t", "B")
        self.assertIn("## Not equations (design selections)", md)
        self.assertIn("| `sel` | chosen by a selection procedure | 3.0 ohm |", md.replace("3 ohm", "3.0 ohm"))
        self.assertIn("Not equations (design selections)", page)

    def test_exemption_for_unknown_key_is_flagged(self):
        self._exempt("nope")
        self.assertTrue(any("not_equation key 'nope' is not a judged key" in x for x in self.repo().failures()))

    def test_key_both_cased_and_exempt_is_flagged(self):
        self._exempt("k_out")
        self.assertTrue(any("'k_out' is both cased and listed in not_equation" in x for x in self.repo().failures()))

    def test_range_output_case_compares_min_max(self):
        write(self.root / "blocks/B/equations.py", BLOCK_PY + "\n\ndef span(lo, hi):\n    return lo, hi\n")
        span = rec("span", "Span", "s = (lo, hi)", ["lo", "hi"]).replace(
            '[equation.span.symbols]', '[equation.span.symbols]').replace('result = {', '"result.lo" = {', 1)
        span += '"result.hi" = { tex = "hi", meaning = "hi meaning", unit = "1" }\n'
        write(self.root / "blocks/B/equations.toml", rec("total", "Total", "T = f(a,b,c)", ["a", "b", "c"]) + "\n" + span)
        d = self.root / "benches/B/docs/design-analysis/account.json"
        d.write_text(json.dumps({"outputs": {"k_out": {"value": 0.5, "unit": "1", "basis": "b"},
                                             "rng": {"min": 0.25, "max": 0.5, "unit": "1", "basis": "b"}}, "requirements": []}))
        self.cases.append({"id": "B.span", "args": {"lo": 0.25, "hi": 0.5}, "result": [0.25, 0.5], "key": "rng"})
        self.write_cases()
        self.assertEqual(self.repo().failures(), [])
        self.cases[-1]["args"]["hi"] = 0.6
        self.cases[-1]["result"] = [0.25, 0.6]
        self.write_cases()
        self.assertTrue(any("'rng'" in x for x in self.repo().failures()))

    def test_check_prints_one_line(self):
        rc, out = quiet(["--root", str(self.root), "--zl", str(self.zl), "check"])
        lines = [x for x in out.splitlines() if not x.startswith("WARN")]
        self.assertEqual((rc, lines), (0, ["PASS equations: 0 of 2 checked (0 FIX_FIRST); library: 0 of 1"]))

INL_PY = '''import math


def f(a, b):
    x = a * b + 1
    print(f"{a * 2}", a / 3)
    y = mv(a * 1e3)
    plt.text(0, a - b, "t" + str(a))
    summ("k", str(a * 5), a + b, a * 2, 3, 4, "stat")
    return "pre " + str(x), y
'''


class InlineRatchet(Fixture):
    """tools/equations.py inline and the inline check of `check`: count 4 in INL_PY (x line 2, summ numeric arguments 2)."""

    def setUp(self):
        super().setUp()
        self.py = write(self.root / "blocks/B/analysis.py", INL_PY)
        self.base = self.root / "blocks/B/inline-baseline.toml"
        write(self.base, "count = 4\n")

    def inline(self, *a):
        return quiet(["--root", str(self.root), "--zl", str(self.zl), "inline", *a])

    def test_scan_counts_and_excludes_presentation_arguments(self):
        count, lines = eqt.inline_scan(self.py)
        self.assertEqual((count, [n for n, _ in lines]), (4, [5, 9]))

    def test_passes_at_baseline_and_shows_both_numbers(self):
        r = self.repo()
        self.assertEqual(r.failures(), [])
        self.assertTrue(r.count_line().endswith("; inline: B 4/4"))

    def test_fails_above_baseline_and_below_passes(self):
        write(self.base, "count = 3\n")
        self.assertTrue(any("inline arithmetic count 4 > baseline 3" in f and "--update" in f for f in self.repo().failures()))
        write(self.base, "count = 9\n")
        self.assertEqual(self.repo().failures(), [])
        self.py.write_text(INL_PY + "    z = a ** 2\n")      # one more node than the baseline of 4
        write(self.base, "count = 4\n")
        self.assertEqual(eqt.inline_scan(self.py)[0], 5)
        self.assertTrue(any("count 5 > baseline 4" in f for f in self.repo().failures()))

    def test_missing_baseline_fails(self):
        self.base.unlink()
        self.assertTrue(any("inline-baseline.toml" in f for f in self.repo().failures()))

    def test_update_is_deterministic(self):
        write(self.base, "count = 99\n")
        rc, out = self.inline("B", "--update")
        first = self.base.read_bytes()
        rc2, out2 = self.inline("B", "--update")
        self.assertEqual((rc, rc2, first, self.base.read_bytes()), (0, 0, b"count = 4\n", b"count = 4\n"))
        self.assertEqual(out.replace("99", "4"), out2.replace("99", "4"))

    def test_listing_is_deterministic_and_capped(self):
        self.py.write_text("def g(a):\n" + "".join(f"    v{i} = a * {i + 2}\n" for i in range(25)))
        rc, out = self.inline("B")
        rc2, out2 = self.inline("B")
        lines = out.splitlines()
        self.assertEqual((rc, out), (0, out2))
        self.assertEqual(lines[0], "inline B: count 25, baseline 4")
        self.assertEqual(lines[1], "blocks/B/analysis.py:2:     v0 = a * 2".replace(":     ", ": "))
        self.assertEqual((len(lines), lines[-1]), (22, "... 5 more lines"))

    def test_unknown_block_is_usage_error(self):
        self.assertEqual(self.inline("Nope")[0], 2)


class PinGuard(Fixture):
    def workflow(self, version):
        write(self.root / ".github/workflows/ci.yml", f'jobs:\n  a:\n    steps:\n      - with:\n          python-version: "{version}"\n')

    def test_other_minor_version_fails_and_pinned_passes(self):
        pinned = getattr(LIB, "PINNED_PYTHON", None)
        if not pinned:
            self.skipTest("library has no PINNED_PYTHON")
        self.workflow(f"{pinned[0]}.{pinned[1]}")
        self.assertEqual(self.repo().failures(), [])
        self.workflow(f"{pinned[0]}.{pinned[1] - 1}")
        self.assertTrue(any("ci.yml" in f and "python-version" in f and "re-stamps every equation" in f for f in self.repo().failures()))

    def test_library_function_is_used_when_present(self):
        self.workflow("3.12")
        with mock.patch.object(LIB, "PINNED_PYTHON", (3, 12), create=True), \
                mock.patch.object(LIB, "pin_matches_ci", lambda root: [f"{Path(root).name}: lib says no"], create=True):
            self.assertIn(f"ci: {self.root.name}: lib says no", self.repo().failures())


class NewBlock(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.root = Path(self._t.name)

    def tearDown(self):
        self._t.cleanup()

    def run_nb(self, name="Blk"):
        return quiet(["--root", str(self.root), "new-block", name])

    def test_scaffold_shape(self):
        rc, _ = self.run_nb()
        d = self.root / "blocks/Blk"
        py = (d / "equations.py").read_text()
        self.assertEqual(rc, 0)
        compile(py, "equations.py", "exec")
        self.assertIn('spec_from_file_location("blk_equations"', py)
        self.assertNotIn("\nimport equations", py)
        self.assertTrue((d / "equations.toml").read_text().startswith("# Records of blocks/Blk/equations.py"))
        self.assertTrue(all(ln.startswith("#") for ln in (d / "equations.toml").read_text().splitlines()))
        self.assertEqual((d / "inline-baseline.toml").read_text(), "count = 0\n")

    def test_refuses_when_a_file_exists_and_writes_nothing(self):
        write(self.root / "blocks/Blk/equations.toml", "keep\n")
        rc, out = self.run_nb()
        self.assertEqual(rc, 1)
        self.assertIn("refused", out)
        self.assertEqual(sorted(p.name for p in (self.root / "blocks/Blk").iterdir()), ["equations.toml"])
        self.assertEqual((self.root / "blocks/Blk/equations.toml").read_text(), "keep\n")

    def test_bad_name(self):
        self.assertEqual(self.run_nb("../x")[0], 2)

    @unittest.skipIf(LIB is None, "library lib/equations.py not found (set AGENTEDA_PARTS)")
    def test_scaffolded_block_passes_check(self):
        t = Path(self._t.name)
        zl = t / "zl"
        write(zl / "components/Mfr/Part/calc.py", LIB_PY)
        write(zl / "components/Mfr/Part/equations.toml", rec("double", "Double", "y = 2x", ["x"]))
        self.run_nb()
        rc, out = quiet(["--root", str(self.root), "--zl", str(zl), "check"])
        self.assertEqual((rc, out.splitlines()[-1].split(";")[0]), (0, "PASS equations: 0 of 0 checked (0 FIX_FIRST)"))


@unittest.skipIf(LIB is None, "library lib/equations.py not found (set AGENTEDA_PARTS)")
class Delegation(Fixture):
    def run_cmd(self, *argv):
        return quiet(["--root", str(self.root), "--zl", str(self.zl), *argv])

    def test_one_line_refusal_when_library_lacks_the_function(self):
        for name, argv in (("scaffold_record", ["new", "B.total"]), ("lint_equation", ["lint"]), ("dossier", ["dossier"]),
                           ("probe", ["probe", "B.total", "a=1"])):
            with mock.patch.object(LIB, name, None, create=True):
                rc, out = self.run_cmd(*argv)
            self.assertEqual((rc, out), (2, f"needs a library release with lib.equations.{name} (pinned: unknown)\n"))

    def test_refusal_names_the_pinned_version(self):
        write(self.root / "analysis/_zl.py", 'PARTS_VERSION = "v9.9.9"\n')
        with mock.patch.object(LIB, "probe", None, create=True):
            self.assertEqual(self.run_cmd("probe", "B.total")[1],
                             "needs a library release with lib.equations.probe (pinned: v9.9.9)\n")

    def test_new_appends_the_library_skeleton_and_refuses_a_second_time(self):
        write(self.root / "blocks/B/equations.py", BLOCK_PY + "\n\ndef extra(x):\n    return 3 * x + 1\n")
        seen = []

        def scaffold(calc_module, fn, eqs=()):
            seen.append((Path(calc_module).name, fn, len(eqs)))
            return f"[equation.{fn}]\ntitle = \"TODO\"\n"
        with mock.patch.object(LIB, "scaffold_record", scaffold, create=True):
            rc, _ = self.run_cmd("new", "B.extra")
            rc2, out2 = self.run_cmd("new", "B.extra")
            rc3, _ = self.run_cmd("new", "nothere", "--home", "block:B")
        toml = (self.root / "blocks/B/equations.toml").read_text()
        self.assertEqual((rc, rc2, rc3, seen), (0, 1, 1, [("equations.py", "extra", 2 + 1)]))
        self.assertTrue(toml.endswith('[equation.extra]\ntitle = "TODO"\n'))
        self.assertEqual(toml.count("[equation.extra]"), 1)
        self.assertIn("refused", out2)

    def test_lint_dossier_probe_delegate(self):
        with mock.patch.object(LIB, "lint_equation", lambda e, by_id=None: ["B.total: title: bad"] if e.id == "B.total" else [], create=True), \
                mock.patch.object(LIB, "dossier", lambda eqs, by_id=None: "dossier of " + ",".join(e.id for e in eqs), create=True), \
                mock.patch.object(LIB, "probe", lambda eq, **kw: kw["a"] * 2, create=True):
            self.assertEqual(self.run_cmd("lint", "B")[0], 1)
            self.assertEqual(self.run_cmd("lint", "eq.divider.ratio")[0], 0)
            rc, out = self.run_cmd("lint")
            self.assertEqual((rc, out.splitlines()[0], out.splitlines()[1]), (1, "FAIL lint: 2 equations, 1 problems", "  B.total: title: bad"))
            self.assertEqual(self.run_cmd("dossier", "B"), (0, "dossier of B.total\n"))
            self.assertEqual(self.run_cmd("dossier"), (0, "dossier of eq.divider.ratio,B.total\n"))
            self.assertEqual(self.run_cmd("probe", "B.total", "a=4"), (0, "8\n"))
            self.assertEqual(self.run_cmd("lint", "Nope")[0], 2)

    @unittest.skipUnless(PINNED, "stamping needs Python 3.12")
    def test_stamp_refuses_an_equation_with_lint_findings(self):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(LIB, "lint_equation", lambda e, by_id=None: ["x: unit: bad"] if e.id == "B.total" else [], create=True):
            rc, out = self.run_cmd("stamp", "--who", "tester", "B.total")
            rc2, _ = self.run_cmd("stamp", "--who", "tester", "eq.divider.ratio")
        self.assertEqual((rc, rc2), (1, 0))
        self.assertIn("has lint findings", out)
        self.assertNotIn("verified", (self.root / "blocks/B/equations.toml").read_text())


# The library functions this repo calls, as called here; compared with the library in use (a bump that changes one fails).
LIB_SIGNATURES = {
    "scaffold_record": "(calc_module, fn, eqs=())",
    "lint_equation": "(eq, by_id=None)",
    "dossier": "(eqs, by_id=None)",
    "probe": "(eq, **kwargs)",
    "pin_matches_ci": "(root)",
}


@unittest.skipIf(LIB is None, "library lib/equations.py not found (set AGENTEDA_PARTS)")
class LibraryContract(unittest.TestCase):
    def test_called_signatures_match_the_library_in_use(self):
        present = {n: s for n, s in LIB_SIGNATURES.items() if callable(getattr(LIB, n, None))}
        if not present:
            self.skipTest("library has none of the delegated functions yet")
        for name, sig in present.items():
            self.assertEqual(str(inspect.signature(getattr(LIB, name))), sig, f"lib.equations.{name} changed: update tools/equations.py")
        if hasattr(LIB, "HASH_INCLUDES_PRIVATE"):
            self.assertIsInstance(LIB.HASH_INCLUDES_PRIVATE, bool)
        if hasattr(LIB, "PINNED_PYTHON"):
            self.assertEqual(len(LIB.PINNED_PYTHON), 2)


PRIV_PY = '''def _core(a, b):
    """Helper."""
    return a * b


def total(a, b, c):
    return _core(a, b) + c
'''


class Private(Fixture):
    def setUp(self):
        super().setUp()
        write(self.root / "blocks/B/equations.py", PRIV_PY)
        self.cases = [c for c in self.cases if c["key"] != "k_out"] + [
            {"id": "eq.divider.ratio", "args": {"r_top": 1.0, "r_bot": 1.0}, "result": 0.5, "key": "k_out"}]
        self.write_cases()

    def test_private_helper_needs_no_record_and_is_not_listed(self):
        r = self.repo()
        self.assertEqual(r.failures(), [])
        self.assertEqual(sorted(e.id for e in r.own), ["B.total", "eq.divider.ratio"])
        self.assertEqual(r.by_id["B.total"].calls, [])

    def test_private_hash_extension_only_when_the_library_does_not_include_it(self):
        lib_hash = {e.id: e.hash for e in LIB.load(self.root / "blocks/B/equations.toml", self.root / "blocks/B/equations.py", "B")}
        mine = {}
        for flag in (True, False):
            with mock.patch.object(LIB, "HASH_INCLUDES_PRIVATE", flag, create=True):
                mine[flag] = {e.id: e.hash for e in self.repo().own}
        self.assertEqual(mine[True]["B.total"], lib_hash["B.total"])          # library hash used as is
        self.assertNotEqual(mine[False]["B.total"], lib_hash["B.total"])      # extended with the helper's AST
        self.assertEqual(mine[True]["eq.divider.ratio"], mine[False]["eq.divider.ratio"])   # no helper: identical

    @unittest.skipUnless(PINNED, "hashes are valid on Python 3.12 only")
    def test_helper_edit_stales_the_caller_and_comment_does_not(self):
        self.stamp("B.total")
        h0 = self.eq("B.total").hash
        self.assertEqual(self.eq("B.total").state, "HUMAN_VERIFIED")
        self.edit("blocks/B/equations.py", "    return a * b", "    # a comment\n    return a * b")
        self.edit("blocks/B/equations.py", '"""Helper."""', '"""Another docstring."""')
        self.assertEqual((self.eq("B.total").state, self.eq("B.total").hash), ("HUMAN_VERIFIED", h0))
        self.edit("blocks/B/equations.py", "    return a * b", "    return b * a")
        e = self.eq("B.total")
        self.assertEqual(e.state, "STALE")
        self.assertNotEqual(e.hash, h0)

    def test_card_shows_private_helper_source(self):
        r = self.repo()
        page, md = r.page_html("t", "B"), r.page_markdown("t", "B")
        for text in (page, md):
            self.assertIn("Private helper", text)
            self.assertIn("_core", text)
            self.assertIn("return a * b", text)
        self.assertIn("equations.py:1-3", md)

    def test_private_helper_with_a_global_or_unregistered_call_is_flagged(self):
        write(self.root / "blocks/B/equations.py", '''GAIN = 2.0


def _load_topic(name, stem):
    return None


_T = _load_topic("t", "divider")


def _core(a, b):
    return a * b * GAIN


def _other(a):
    return _T.nothere(a) + _T.ratio(a, a)


def total(a, b, c):
    return _core(a, b) + _other(c)
''')
        f = self.repo().failures()
        self.assertTrue(any("B._core" in x and "uses 'GAIN'" in x for x in f), f)
        self.assertTrue(any("B._other" in x and "_T.nothere" in x for x in f), f)
        self.assertFalse(any("_T.ratio" in x for x in f), f)



class Outputs(Fixture):
    def test_library_equation_has_no_tick_box_own_has(self):
        r = self.repo()
        html = r.page_html("t", "B")
        self.assertIn("Part.double", html)
        self.assertIn("Library equations called", html)
        own, libs = html.split("Library equations called", 1)
        self.assertIn('class="tick"', own.split("<script>")[0])
        self.assertNotIn('<input type="checkbox"', libs.split("<script>")[0])
        md = r.page_markdown("t", "B")
        self.assertIn("$$", md)
        self.assertIn("Cases in this block", md)
        self.assertNotIn("stamp Part:double", md)

    def test_html_inlines_renderer_no_external_request_and_keeps_fallback(self):
        import re
        html = self.repo().page_html("t", "B")
        self.assertIn("katex.render(", html)
        self.assertIn("output:'mathml'", html)
        self.assertGreater(len(html), 200000)  # the renderer is inlined
        self.assertIsNone(re.search(r"""<(script|link|img|iframe)[^>]*\b(src|href)\s*=\s*["']?(https?:)?//""", html))
        self.assertIn('<div class="math"><pre class="tex">k = R_b/(R_t+R_b)</pre></div>', html)  # fallback text
        self.assertIn('<details><summary>LaTeX source</summary><pre class="src">k = R_b/(R_t+R_b)</pre></details>', html)
        self.assertIn('<span class="sym" title="r_top"><code>r_top</code></span>', html)
        self.assertEqual(html.count('<summary>LaTeX source</summary>'), html.count('class="eqgrp"'))

    def test_symbol_rows_follow_signature_order(self):
        write(self.root / "equations/divider.py", TOPIC_PY.replace("r_top, r_bot", "r_top, r_bot, a_gain").replace(
            "return r_bot", "return a_gain * r_bot"))
        write(self.root / "equations/divider.toml", rec("ratio", "Divider ratio", "k", ["r_top", "r_bot", "a_gain"]))
        r = self.repo()
        for text in (r.page_html("t", "B"), r.page_markdown("t", "B")):
            seg = text[text.index("eq.divider.ratio"):]
            pos = [seg.index(f"{n}</code>" if text.startswith("<") else f"`{n}`") for n in ("r_top", "r_bot", "a_gain", "result")]
            self.assertEqual(pos, sorted(pos))

    def test_page_and_index_are_deterministic_and_mark_library(self):
        out = self.tmp / "out"
        for _ in (1, 2):
            quiet(["--root", str(self.root), "--zl", str(self.zl), "page", "B", "--out-dir", str(out)])
        first = (out / "B.md").read_text()
        quiet(["--root", str(self.root), "--zl", str(self.zl), "page", "B", "--out-dir", str(out)])
        self.assertEqual(first, (out / "B.md").read_text())
        idx = self.repo().index_markdown()
        self.assertNotIn("| state", idx)
        row = next(x for x in idx.splitlines() if x.startswith("| Part.double"))
        cells = [c.strip() for c in row.split("|")]
        self.assertIn("library", cells)
        self.assertIn("B", cells)
        self.assertIn("topic", next(x for x in idx.splitlines() if x.startswith("| eq.divider.ratio")))

    def test_find_ranks_known_match(self):
        rc, out = quiet(["--root", str(self.root), "--zl", str(self.zl), "find", "divider", "ratio"])
        self.assertEqual(out.splitlines()[0].split()[1], "eq.divider.ratio")


class Closure(Fixture):
    """The page lists every record of the block, every equation its cases or analysis reach, and their callees."""

    def setUp(self):
        super().setUp()
        r = self.root
        write(r / "equations/chain.py", "def top(x, y):\n    return mid(x, y) + 1\n\n\ndef mid(x, y):\n    return leaf(x) * y\n\n\n"
              "def leaf(x):\n    return x ** 2\n\n\ndef lonely(z):\n    return z - 1\n")
        write(r / "equations/chain.toml", "".join(rec(f, f, f"{f}", p) for f, p in
                                                  (("top", ["x", "y"]), ("mid", ["x", "y"]), ("leaf", ["x"]), ("lonely", ["z"]))))
        # the block's analysis calls top (no case) and the topic divider through a module alias
        write(r / "blocks/B/analysis.py", "v = chain.top(1.0, 2.0)\n")

    def ids(self, html):
        return {i for i in ("eq.chain.top", "eq.chain.mid", "eq.chain.leaf", "eq.chain.lonely", "B.total",
                            "eq.divider.ratio", "Part.double") if f"<code>{i}</code>" in html}

    def test_uncased_callees_appear_and_unreached_does_not(self):
        h = self.repo().page_html("t", "B")
        self.assertEqual(self.ids(h), {"eq.chain.top", "eq.chain.mid", "eq.chain.leaf", "B.total", "eq.divider.ratio",
                                       "Part.double"})
        self.assertNotIn("eq.chain.lonely", h)

    def test_status_count_and_stamp_command_cover_the_full_set(self):
        r = self.repo()
        own, libs = r.selection("B")
        self.assertEqual(sorted(e.id for e in own), ["B.total", "eq.chain.leaf", "eq.chain.mid", "eq.chain.top", "eq.divider.ratio"])
        if PINNED:
            self.assertIn("0 of 5 checked; 5 to review", r.page_html("t", "B"))
        h = r.page_html("t", "B")
        for e in own:
            self.assertIn(f'data-ref="{e.ref}"', h)
        md = r.page_markdown("t", "B")
        cmd = next(x for x in md.splitlines() if x.startswith("python3 tools/equations.py stamp"))
        self.assertEqual(sorted(cmd.split()[3:]), sorted(e.ref for e in own))

    def test_callee_via_function_body_of_library_equation_reached(self):
        write(self.zl / "components/Mfr/Part/calc.py", "def double(x):\n    return half(x) * 4\n\n\ndef half(x):\n    return x / 2\n")
        write(self.zl / "components/Mfr/Part/equations.toml", rec("double", "Double", "y", ["x"]) + rec("half", "Half", "y", ["x"]))
        own, libs = self.repo().selection("B")
        self.assertEqual(sorted(e.id for e in libs), ["Part.double", "Part.half"])


class Stamp(Fixture):
    def test_stamp_refused_under_claudecode(self):
        before = (self.root / "equations/divider.toml").read_text()
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            rc, out = quiet(["--root", str(self.root), "--zl", str(self.zl), "stamp", "--who", "tester", "eq.divider:ratio"])
        self.assertEqual(rc, 1)
        self.assertIn("CLAUDECODE", out)
        self.assertEqual((self.root / "equations/divider.toml").read_text(), before)

    @unittest.skipUnless(PINNED, "stamping needs Python 3.12")
    def test_stamp_writes_only_own_and_refuses_library_and_fix_first(self):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
        argv = ["--root", str(self.root), "--zl", str(self.zl), "stamp", "--who", "tester"]
        with mock.patch.dict(os.environ, env, clear=True):
            rc, out = quiet(argv + ["Part:double"])
            self.assertEqual(rc, 1)
            self.assertIn("library repo", out)
            self.cases[0]["result"] = 0.6
            self.write_cases()
            rc, out = quiet(argv + ["eq.divider:ratio"])
            self.assertEqual((rc, "FIX_FIRST" in out), (1, True))
            self.cases[0]["result"] = 0.5
            self.write_cases()
            rc, out = quiet(argv + ["eq.divider:ratio", "B:total"])
            self.assertEqual(rc, 0, out)
            self.assertEqual(self.eq("eq.divider.ratio").state, "HUMAN_VERIFIED")
            rc, out = quiet(argv + ["B.total"])  # already HUMAN_VERIFIED
            self.assertEqual(rc, 1)
        self.assertNotIn("verified", (self.zl / "components/Mfr/Part/equations.toml").read_text())

    @unittest.skipUnless(PINNED, "stamping needs Python 3.12")
    def test_stamp_approved_in_claude_code_writes_and_marks(self):
        argv = ["--root", str(self.root), "--zl", str(self.zl), "stamp", "--who", "tester", "--approved-in-claude-code"]
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            rc, out = quiet(argv + ["eq.divider:ratio"])
        self.assertEqual(rc, 0, out)
        self.assertIn("approved in Claude Code", out)
        self.assertEqual(self.eq("eq.divider.ratio").state, "HUMAN_VERIFIED")
        self.assertNotIn("verified", (self.root / "equations/divider.toml").read_text())
        text = (self.root / "stamps/equations/tester.toml").read_text()
        self.assertIn(f'{eqt.MARK}\n[stamp."eq.divider.ratio"]', text)

    @unittest.skipUnless(PINNED, "stamping needs Python 3.12")
    def test_flag_outside_claude_code_adds_no_mark(self):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
        argv = ["--root", str(self.root), "--zl", str(self.zl), "stamp", "--who", "tester", "--approved-in-claude-code"]
        with mock.patch.dict(os.environ, env, clear=True):
            rc, out = quiet(argv + ["eq.divider:ratio"])
        self.assertEqual(rc, 0, out)
        self.assertNotIn(eqt.MARK, (self.root / "stamps/equations/tester.toml").read_text())


class Cases(unittest.TestCase):
    def test_write_cases_sorted_deterministic_and_returns_result(self):
        _eq.reset()
        self.assertEqual(_eq.case("b.f", {"y": 1, "x": (1, 2)}, (3.0, 4.0), key="k"), (3.0, 4.0))
        _eq.case("a.f", {"x": 1.5}, 2.5)
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "d" / "equation-cases.json"
            _eq.write_cases(p)
            first = p.read_bytes()
            _eq.write_cases(p)
            self.assertEqual(first, p.read_bytes())
            data = json.loads(first)["cases"]
        self.assertEqual([c["id"] for c in data], ["a.f", "b.f"])
        self.assertEqual(data[1]["args"]["x"], [1, 2])
        self.assertEqual(data[1]["result"], [3.0, 4.0])
        _eq.reset()


ANALYSIS = '''import json, os
from pathlib import Path
root = Path(__file__).resolve().parent.parent.parent
d = root / "benches" / "B" / "docs"
(d / "design-analysis").mkdir(parents=True, exist_ok=True)
(d / "design-analysis.md").write_text("# report\\n")
(d / "design-analysis" / "values.json").write_text(json.dumps({"a": 1, "formula_stamps_at": os.environ["AGENTEDA_EQ_STAMPS_AT"]}))
(d / "design-analysis" / "library-inputs.json").write_text("[]\\n")
(d / "design-analysis" / "equation-cases.json").write_text('{"cases": []}\\n')
'''


class RepCases(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.root = Path(self._t.name) / "repo"
        r = self.root
        r.mkdir(parents=True)
        subprocess.run(["git", "init", "-q"], cwd=r, check=True)  # the report's stamp source is a commit of stamps/
        write(r / "stamps/equations/tester.toml", '[stamp."eq.x.y"]\nhash = "0123456789ab"\ndate = "2026-12-01"\n')
        subprocess.run(["git", "add", "stamps"], cwd=r, check=True)
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-qm", "s"],
                       cwd=r, check=True, capture_output=True)
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=r, check=True, capture_output=True, text=True).stdout.strip()
        write(r / "benches/B/bench.zen", "")
        write(r / "blocks/B/analysis.py", ANALYSIS)
        write(r / "benches/B/docs/design-analysis.md", "# report\n")
        write(r / "benches/B/docs/design-analysis/values.json", json.dumps({"a": 1, "formula_stamps_at": sha}))
        write(r / "benches/B/docs/design-analysis/library-inputs.json", "[]\n")
        self.cases = r / "benches/B/docs/design-analysis/equation-cases.json"

    def tearDown(self):
        self._t.cleanup()

    def rules(self):
        return {f.rule for f in cr.run(self.root, self.root)[0]}

    def test_matching_file_passes(self):
        write(self.cases, '{"cases": []}\n')
        self.assertEqual(self.rules(), set())

    def test_differing_file_flagged(self):
        write(self.cases, '{"cases": [{"id": "x"}]}\n')
        self.assertEqual(self.rules(), {"REP-CASES"})

    def test_platform_float_noise_passes_but_a_real_change_is_flagged(self):
        self.assertTrue(cr._cases_equal(b'{"cases": [{"result": 0.1234567890123456}]}', b'{"cases": [{"result": 0.12345678901234562}]}'))
        self.assertFalse(cr._cases_equal(b'{"cases": [{"result": 0.1234567}]}', b'{"cases": [{"result": 0.1234568}]}'))
        self.assertFalse(cr._cases_equal(b'{"cases": [{"id": "x"}]}', b'{"cases": [{"id": "y"}]}'))
        self.assertTrue(cr._cases_equal(b'not json', b'not json'))

    def test_uncommitted_file_flagged_and_unmigrated_block_allowed(self):
        self.assertEqual(self.rules(), {"REP-CASES"})
        write(self.root / "blocks/B/analysis.py", ANALYSIS.replace(
            '''(d / "design-analysis" / "equation-cases.json").write_text('{"cases": []}\\n')\n''', ""))
        self.assertEqual(self.rules(), set())


if __name__ == "__main__":
    unittest.main()
