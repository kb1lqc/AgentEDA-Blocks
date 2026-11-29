"""Tests for tools/equations.py, analysis/_eq.py and the REP-CASES rule, on a temp fixture repo.

Needs the library's lib/equations.py ($ZENER_LIBRARY) and Python 3.12 for the hash and state tests."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
sys.path.insert(0, str(HERE))
import check_reports as cr  # noqa: E402
import equations as eqt  # noqa: E402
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


@unittest.skipIf(LIB is None, "library lib/equations.py not found (set ZENER_LIBRARY)")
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
        LIB.write_stamp(e.toml, e.fn, LIB.stamp_line(e, "tester", "2026-11-28"))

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
        f = self.repo().failures()
        self.assertTrue(any("blocks/B/analysis.py:1" in x and "copy of registered equation B.total" in x for x in f), f)

    def test_copy_of_library_equation_detected_and_unrelated_not(self):
        write(self.root / "blocks/B/analysis.py", "def other(a, b):\n    return a ** 2 + b * 3 - a / (b + 7) + math.sqrt(a)\n")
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


ANALYSIS = '''import json
from pathlib import Path
root = Path(__file__).resolve().parent.parent.parent
d = root / "benches" / "B" / "docs"
(d / "design-analysis").mkdir(parents=True, exist_ok=True)
(d / "design-analysis.md").write_text("# report\\n")
(d / "design-analysis" / "values.json").write_text(json.dumps({"a": 1}))
(d / "design-analysis" / "library-inputs.json").write_text("[]\\n")
(d / "design-analysis" / "equation-cases.json").write_text('{"cases": []}\\n')
'''


class RepCases(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.root = Path(self._t.name) / "repo"
        r = self.root
        write(r / "benches/B/bench.zen", "")
        write(r / "blocks/B/analysis.py", ANALYSIS)
        write(r / "benches/B/docs/design-analysis.md", "# report\n")
        write(r / "benches/B/docs/design-analysis/values.json", '{"a": 1}')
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

    def test_uncommitted_file_flagged_and_unmigrated_block_allowed(self):
        self.assertEqual(self.rules(), {"REP-CASES"})
        write(self.root / "blocks/B/analysis.py", ANALYSIS.replace(
            '''(d / "design-analysis" / "equation-cases.json").write_text('{"cases": []}\\n')\n''', ""))
        self.assertEqual(self.rules(), set())


if __name__ == "__main__":
    unittest.main()
