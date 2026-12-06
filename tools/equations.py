#!/usr/bin/env python3
"""Equation records of this repo and the library (docs/spec/equations.md). Thin wrapper over the library's lib/equations.py.

Usage (repo root; `--root R` and `--zl DIR` go before the command):
  python3 tools/equations.py check [--log FILE]          machine checks 1-6; one count line, or the first 5 failures
  python3 tools/equations.py find <terms...>             closest records of this repo and the library (run before writing one)
  python3 tools/equations.py index [--out FILE]          write docs/EQUATIONS.md (generated, never hand-edited)
  python3 tools/equations.py page [<Block> ...] --out-dir DIR   review page DIR/<Block>.html + .md (writes only those)
  python3 tools/equations.py review [<Block>] [--dry-run] [--no-browser]   local page with tick boxes and one button: stamp branch, verify, PR (a PERSON runs it)
  python3 tools/equations.py stamp [--who LOGIN] [--approved-in-claude-code] <id | prefix:fn> ...   a PERSON writes
                                                         stamps/<Block or equations>/<login>.toml (never an agent on its own;
                                                         in Claude Code only through the exact command the person approves
                                                         at the permission prompt). Records files hold no `verified` value.
  python3 tools/equations.py inline [<Block>] [--update]  inline-arithmetic count vs blocks/<Block>/inline-baseline.toml; lists the first 20 lines
  python3 tools/equations.py new-block <Block>           scaffold blocks/<Block>/{equations.py,equations.toml,worked.toml,inline-baseline.toml}
  python3 tools/equations.py new <id> [--home topic:<name>|block:<Block>]   TODO record for a function already written (needs a library release)
  python3 tools/equations.py lint [<Block> | <id>]       record quality lint (needs a library release)
  python3 tools/equations.py dossier [<Block> | <id>] [--out FILE]   per-equation reviewer dossier (needs a library release)
  python3 tools/equations.py probe <id> k=v ...          evaluate an equation at the given arguments (needs a library release)
Homes here: equations/<topic>.py + .toml (ids eq.<topic>.<fn>) and blocks/<Block>/equations.py + .toml (ids <Block>.<fn>).
Library equations (ids <Part>.<fn>) are read through the library's own loader and are never stamped here.
Cases: benches/<Block>/docs/design-analysis/equation-cases.json, written by analysis/_eq.py.
Exit 0 = ok, 1 = findings or refused, 2 = bad usage. Run on Python 3.12 (hashes and stamps are valid there only).
"""

import argparse
import ast
import builtins
import copy
import datetime
import html
import json
import os
import hashlib
import re
import subprocess
import textwrap
import sys
import tomllib
import types
from collections import namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import eq_worked  # noqa: E402  (worked-calculation cards: docs/spec/equations.md, "Worked cards")
import eqstamps  # noqa: E402  (formula stamps in per-login files: docs/spec/equations.md, "Stamps")

SHOWN = 5
MIN_NODES = 8        # a function body smaller than this many AST nodes is too small to call a copy
RTOL = 1e-9
CASES_REL = "docs/design-analysis/equation-cases.json"
INDEX_REL = "docs/EQUATIONS.md"
# Presentation helpers of the analysis scripts: arithmetic in their arguments is formatting or plotting, not a result
# (docs/spec/equations.md, "Inline arithmetic baseline"). One constant; `summ` is partial: only its text arguments
# (label, stat) are skipped, its numeric arguments count.
PRESENTATION_CALLS = frozenset({
    "mv", "pct", "mw", "mdtable", "fmt_ohm", "status", "est_status", "elem_status", "print", "savefig", "save",
    "style_axes", "plot", "annotate", "text", "set_title", "set_xlabel", "set_ylabel", "set_xlim", "set_ylim", "suptitle",
    "bar", "barh", "fill_between", "axhline", "axvline", "legend", "write_report", "write_text", "stack_md"})
PRESENTATION_TEXT_ARGS = {"summ": ({1, 6}, {"label", "stat"})}      # call name -> (positional indexes, keyword names)
INLINE_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.FloorDiv, ast.Mod)
INLINE_SHOWN = 20
BASELINE = "inline-baseline.toml"
BLOCK_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
KATEX = Path(__file__).resolve().parent / "vendor" / "katex" / "katex.min.js"   # KaTeX 0.16.9, inlined, MathML output
TEX_RUN = re.compile(r'(?:<pre class="tex">.*?</pre>\s*)+', re.S)
TEX_PRE = re.compile(r'<pre class="tex">(.*?)</pre>', re.S)
SYM_ROW = re.compile(r'<tr><td><code>(.*?)</code></td><td><code>(.*?)</code></td>.*?</tr>', re.S)
SYM_CELL = re.compile(r'<tr><td><code>(.*?)</code></td>(<td><code>)', re.S)
RENDER_CSS = (".eqgrp .math{overflow-x:auto}.eqgrp details{margin:.2rem 0;padding:.1rem .5rem}"
              ".eqgrp summary{cursor:pointer;color:var(--mut)}.sym code{font-size:13px}")
# Progressive enhancement: each equation line and symbol starts as visible monospace LaTeX; the script renders MathML
# in place of it (a failed or unavailable render leaves the source). The LaTeX source stays in one folded block per card.
RENDER_JS = """(function(){
if(typeof katex==='undefined')return;
function go(box,display){try{var src=box.textContent,tmp=document.createElement('span');
katex.render(src,tmp,{displayMode:display,output:'mathml',throwOnError:false});
if(tmp.querySelector('.katex-error'))return;
while(box.firstChild)box.removeChild(box.firstChild);while(tmp.firstChild)box.appendChild(tmp.firstChild);
box.classList.add('rendered')}catch(e){}}
[].slice.call(document.querySelectorAll('.eqgrp .math')).forEach(function(b){go(b,true)});
[].slice.call(document.querySelectorAll('.sym')).forEach(function(b){go(b,false)});
})();"""

Finding = namedtuple("Finding", "subject message")


class LibraryMissing(Exception):
    """The library checkout has no lib/equations.py (a release older than the equations module)."""


def default_zl(root):
    """The library checkout: $AGENTEDA_PARTS or ../AgentEDA-Parts (the same rule as analysis/_zl.py)."""
    return Path(os.environ.get("AGENTEDA_PARTS", Path(root).parent / "AgentEDA-Parts")).resolve()


_EQLIB = None


def get_eqlib():
    """The library's lib.equations module (library checkout put on sys.path as analysis/_zl.py does)."""
    global _EQLIB
    if _EQLIB is None:
        lib_dir = default_zl(ROOT)
        if "lib.equations" not in sys.modules and (lib_dir / "lib" / "equations.py").is_file() and str(lib_dir) not in sys.path:
            sys.path.insert(0, str(lib_dir))
        try:
            from lib import equations as mod
        except ImportError as e:
            raise LibraryMissing(f"library at {lib_dir} has no lib/equations.py ({e}); use a release with the equations "
                                 "module or set AGENTEDA_PARTS") from None
        _allow_not_equation(mod)
        _EQLIB = mod
    return _EQLIB


def _allow_not_equation(mod):
    """The library's record reader accepts only `equation` tables. This repo's block files may also hold `[[not_equation]]`
    (design-selection exemptions, docs/spec/equations.md check 4); the reader is wrapped so it skips them. Repo.load reads
    them itself. Open item: remove the wrapper when the library reader allows the table."""
    orig = mod.read_records

    def read_records(toml_path):
        toml_path = Path(toml_path)
        if not toml_path.exists():
            return {}
        try:
            data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError:
            return orig(toml_path)       # the library words the error
        if "not_equation" not in data:
            return orig(toml_path)
        data.pop("not_equation")
        if set(data) - {"equation"} or not isinstance(data.get("equation", {}), dict):
            raise mod.EquationsError(f"{toml_path.name}: only [equation.<fn>] and [[not_equation]] tables are allowed")
        return data.get("equation", {})
    mod.read_records = read_records


# ---------------------------------------------------------------- numbers and AST helpers

def plain(x):
    """JSON-ready value: tuples to lists, numeric types to float, anything else unchanged."""
    if isinstance(x, (list, tuple)):
        return [plain(i) for i in x]
    if x is None or isinstance(x, (bool, int, str, float)):
        return x
    try:
        return float(x)
    except (TypeError, ValueError):
        return x


def close(a, b):
    """Equal within 1e-9 relative (lists elementwise); non-numbers must be equal."""
    if isinstance(a, list) or isinstance(b, list):
        return isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and all(close(x, y) for x, y in zip(a, b))
    num = (int, float)
    if isinstance(a, num) and isinstance(b, num) and not isinstance(a, bool) and not isinstance(b, bool):
        if a == b or (a != a and b != b):
            return True
        return abs(a - b) <= RTOL * max(abs(a), abs(b))
    return a == b


def fmt(v):
    if isinstance(v, list):
        return "(" + ", ".join(fmt(i) for i in v) + ")"
    if isinstance(v, float):
        return f"{v:.9g}"
    return str(v)


def fmt_args(args):
    return ", ".join(f"{k}={fmt(v)}" for k, v in sorted(args.items()))


def normalised(node):
    """ast.dump of a function with its name, docstring, annotations and every argument and local name made positional,
    so two functions that differ only in naming and formatting dump equal."""
    node = copy.deepcopy(node)
    node.name, node.decorator_list, node.returns = "f", [], None
    a = node.args
    for arg in a.posonlyargs + a.args + a.kwonlyargs + [x for x in (a.vararg, a.kwarg) if x]:
        arg.annotation = None
    bound = {x.arg for x in ast.walk(node.args) if isinstance(x, ast.arg)}
    bound |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    names = {}

    class Rename(ast.NodeTransformer):
        def _name(self, old):
            return names.setdefault(old, f"_v{len(names)}")

        def visit_arg(self, n):
            n.arg = self._name(n.arg)
            return n

        def visit_Name(self, n):
            if n.id in bound:
                n.id = self._name(n.id)
            return n

    if node.body and isinstance(node.body[0], ast.Expr) and isinstance(getattr(node.body[0], "value", None), ast.Constant) \
            and isinstance(node.body[0].value.value, str):
        node.body = node.body[1:] or [ast.Pass()]
    return ast.dump(Rename().visit(node))


def node_count(node):
    return sum(1 for _ in ast.walk(node))


def _exec_module(path):
    """Import a source file without writing bytecode and without registering it under its file name."""
    mod = types.ModuleType("_eqmod_" + re.sub(r"\W", "_", str(path)))
    mod.__file__ = str(path)
    exec(compile(Path(path).read_text(encoding="utf-8"), str(path), "exec"), mod.__dict__)
    return mod


# ---------------------------------------------------------------- inline arithmetic ratchet, block scaffold, pin guard

class _Inline(ast.NodeVisitor):
    """Arithmetic BinOp nodes outside f-strings and outside the arguments of presentation-helper calls."""

    def __init__(self):
        self.lines = []

    def visit_JoinedStr(self, node):
        pass

    def visit_Call(self, node):
        f = node.func
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
        self.visit(f)
        if name in PRESENTATION_CALLS:
            return
        idx, kws = PRESENTATION_TEXT_ARGS.get(name, (set(), set()))
        for i, a in enumerate(node.args):
            if i not in idx:
                self.visit(a)
        for kw in node.keywords:
            if kw.arg not in kws:
                self.visit(kw.value)

    @staticmethod
    def _text(n):
        return isinstance(n, ast.JoinedStr) or (isinstance(n, ast.Constant) and isinstance(n.value, str))

    def visit_BinOp(self, node):
        # an operand that is a string literal makes it text or path building (`"| " + x`, `REPO / "benches"`), not arithmetic
        if isinstance(node.op, INLINE_OPS) and not (self._text(node.left) or self._text(node.right)):
            self.lines.append(node.lineno)
        self.generic_visit(node)


def inline_scan(py):
    """(count, [(line, source)] one entry per line in line order) of the inline arithmetic in an analysis file."""
    text = Path(py).read_text(encoding="utf-8")
    v = _Inline()
    v.visit(ast.parse(text))
    src = text.splitlines()
    return len(v.lines), [(n, src[n - 1].strip()) for n in sorted(set(v.lines))]


def read_baseline(path):
    """The `count` of an inline-baseline.toml, or None when the file is missing or malformed."""
    try:
        c = tomllib.loads(Path(path).read_text(encoding="utf-8")).get("count")
    except (OSError, tomllib.TOMLDecodeError):
        return None
    return c if isinstance(c, int) and not isinstance(c, bool) and c >= 0 else None


def pinned_python_findings(root, pinned):
    """Messages for each .github/workflows/*.yml `python-version` that is not the pinned minor version."""
    out = []
    wf = Path(root) / ".github" / "workflows"
    for f in sorted(list(wf.glob("*.yml")) + list(wf.glob("*.yaml"))):
        for m in re.finditer(r"python-version:\s*['\"]?(\d+)\.(\d+)", f.read_text(encoding="utf-8")):
            if (int(m.group(1)), int(m.group(2))) != tuple(pinned):
                out.append(f"{f.relative_to(root).as_posix()}: python-version {m.group(1)}.{m.group(2)} is not the pinned "
                           f"{pinned[0]}.{pinned[1]}: moving CI Python re-stamps every equation")
    return out


def zl_version(root):
    """PARTS_VERSION as written in analysis/_zl.py (read, not imported)."""
    try:
        m = re.search(r'^PARTS_VERSION\s*=\s*"([^"]*)"', (Path(root) / "analysis" / "_zl.py").read_text(encoding="utf-8"), re.M)
    except OSError:
        m = None
    return m.group(1) if m else "unknown"


NEW_BLOCK_PY = '''"""Equations unique to the {block} block (docs/spec/equations.md, block home; records in equations.toml beside this file).

Contract: pure functions, plain floats in SI units (temperatures in degC), no globals, no I/O, no module constants except
`math`; datasheet values, design values and assumptions arrive as arguments. Names starting `_` are private helpers of a
public equation of this module and need no record. One result per function. Run `python3 tools/equations.py find <terms>`
before writing a function; add its record with `python3 tools/equations.py new {block}.<fn>`. Library part equations are
loaded by path from the library's calc.py and called, never copied.

Write each body the way an engineer writes it on paper: the physical relation first, then the small corrections in the
order they happen; one named step per line, `name = expr  # plain words [unit]` (the comment is the step's purpose on the
review card); no `extends` chains; cut zero or negligible terms and say so in worked.toml. Add its card to worked.toml.

Load this module from blocks/{block}/analysis.py by path under a unique module name; a bare `import equations` resolves to
another block's module:

    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("{mod}_equations", REPO / "blocks" / "{block}" / "equations.py")
    {mod}_eq = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module({mod}_eq)
"""

import math  # noqa: F401
'''
NEW_BLOCK_WORKED = (
    "# Worked-calculation cards of blocks/{block} (docs/spec/equations.md, \"Worked cards\"). Display only, not hashed. Once this\n"
    "# file exists, `check` requires one [<fn>] card for every public equation of the block. Write each function body as\n"
    "# one named step per line, `name = expr  # plain words [unit]`, the physical relation first.\n"
    "#\n"
    "# [_inputs.<arg>]            block-wide source label of an argument name, used by every card that has the argument\n"
    "# source = \"design choice: ... | datasheet: <part> row <key>, p.N | equation <id>\"\n"
    "#\n"
    "# [<fn>]\n"
    "# purpose = \"one sentence: what it calculates and why the design needs it\"\n"
    "# case    = \"<name of a recorded case: id {block}.<name>>\"     # its same-named arguments are the inputs\n"
    "# compare = \"units, sign, the one or two cited numbers that drive the result\"\n"
    "# omitted = \"terms cut because they are zero or negligible here\"\n"
    "# budget  = [\"step\", ...]                                      # optional: steps that add up to the result\n"
    "# relative_to = \"<arg>\"                                       # the result as a % of this input; REQUIRED when the result is an error\n"
    "# [<fn>.alone] base = {{...}}, [[<fn>.alone.term]] label, keep   # optional: each error term run alone (spec: In context)\n"
    "# [<fn>.inputs.<arg>]        only to override: source, from (case arg), row (library row), value (typed, labelled)\n"
    "# [<fn>.sanity]\n"
    "# set = {{ arg = 0.0 }}  ;  expect = \"python expression over the inputs\"  ;  text = \"what a person can verify by hand\"\n")
NEW_BLOCK_TOML = (
    "# Records of blocks/{block}/equations.py (docs/spec/equations.md). One [equation.<fn>] per public function; add each\n"
    "# with `python3 tools/equations.py new {block}.<fn>`. Stamps are not written here: `tools/equations.py stamp`, run by a\n"
    "# person, writes stamps/blocks/{block}/<login>.toml (docs/spec/equations.md, \"Stamps\").\n"
    "# Design selections judged without a formula: [[not_equation]] with key and reason.\n")


def new_block(root, block):
    """Scaffold blocks/<Block>/equations.py, equations.toml, worked.toml and inline-baseline.toml; (rc, message). Writes nothing when a file exists."""
    if not BLOCK_NAME.match(block):
        return 2, f"bad block name '{block}'"
    d = Path(root) / "blocks" / block
    files = {"equations.py": NEW_BLOCK_PY.format(block=block, mod=block.lower()),
             "equations.toml": NEW_BLOCK_TOML.format(block=block),
             "worked.toml": NEW_BLOCK_WORKED.format(block=block),
             BASELINE: "count = 0\n"}
    exist = [n for n in files if (d / n).exists()]
    if exist:
        return 1, "refused: exists: " + ", ".join(f"blocks/{block}/{n}" for n in exist)
    d.mkdir(parents=True, exist_ok=True)
    for n, text in files.items():
        (d / n).write_text(text, encoding="utf-8")
    return 0, f"wrote blocks/{block}/: " + ", ".join(files)


# ---------------------------------------------------------------- the repo

class Repo:
    """Equations of this repo (topic and block homes) and of the library, with every machine check applied."""

    def __init__(self, root=ROOT, zl=None):
        self.root = Path(root).resolve()
        self.zl = Path(zl).resolve() if zl else default_zl(self.root)
        self.eqlib = None
        self.lib_note = ""
        self.own, self.lib = [], []
        self.home = {}                 # id -> ("topic", stem) | ("block", name) | ("library", part)
        self.findings = []             # Finding(subject, message) not tied to one equation
        self.case_eval = {}            # block -> [evaluated case dict]
        self.worked = {}               # equation id -> worked-card model (eq_worked.model), from blocks/<Block>/worked.toml
        self.account, self.values = {}, {}
        self.not_migrated = []
        self.exempt = {}               # block -> [{"key", "reason"}] declared `[[not_equation]]` exemptions
        self.inline = {}               # block -> (count, baseline) of blocks with an analysis.py
        self._mods = {}
        self.by_id = {}
        self.load()

    # ---- loading
    def own_modules(self):
        """[(kind, name, prefix, toml, py)] for equations/<topic> and blocks/<Block>/equations."""
        out = []
        d = self.root / "equations"
        stems = sorted({p.stem for p in list(d.glob("*.toml")) + list(d.glob("*.py")) if not p.name.startswith("_")})
        out += [("topic", s, f"eq.{s}", d / f"{s}.toml", d / f"{s}.py") for s in stems]
        for b in sorted((self.root / "blocks").glob("*/")):
            if (b / "equations.toml").exists() or (b / "equations.py").exists():
                out.append(("block", b.name, b.name, b / "equations.toml", b / "equations.py"))
        return out

    def bench_dirs(self):
        return sorted(p for p in (self.root / "benches").glob("*/") if p.is_dir())

    def load(self):
        mods, benches = self.own_modules(), self.bench_dirs()
        needs_lib = bool(mods) or any((b / CASES_REL).is_file() for b in benches)
        try:
            self.eqlib = get_eqlib()
        except LibraryMissing as e:
            if needs_lib:
                self.findings.append(Finding("library", str(e)))
            else:
                self.lib_note = "library has no equations module"
            return
        for kind, name, prefix, toml, py in mods:
            try:
                eqs = self.eqlib.load(toml, py, prefix)
                missing = self.eqlib.missing_records(py, toml) if py.exists() else []
            except (self.eqlib.EquationsError, SyntaxError) as e:
                self.findings.append(Finding(prefix, str(e)))
                continue
            if py.exists():
                self.apply_private(prefix, py, eqs)
            if kind == "block":
                self.read_exempt(name, toml)
            for fn in missing:
                self.findings.append(Finding(f"{prefix}.{fn}", f"public function in {py.name} has no [equation.{fn}] record"))
            for eq in eqs:
                self.home[eq.id] = (kind, name)
            self.own += eqs
        eqstamps.apply(self.root, self.own, self.eqlib)  # every state comes from the stamp files
        if self.zl.is_dir():
            for d in self.eqlib.library_files(self.zl):
                try:
                    eqs = self.eqlib.load_folder(d)
                except self.eqlib.EquationsError as e:
                    self.lib_note = f"library {d.name}: {e}"
                    continue
                for eq in eqs:
                    self.home[eq.id] = ("library", d.name)
                self.lib += eqs
        seen = {}
        for eq in self.own + self.lib:
            if eq.id in seen:
                self.findings.append(Finding(eq.id, f"id is not unique (also {seen[eq.id]})"))
            seen[eq.id] = eq.toml.name
        self.by_id = {e.id: e for e in self.own + self.lib}
        self.check_cases(benches)
        self.check_worked()
        self.check_copies()
        self.check_inline()
        self.check_pin()

    # ---- private helpers (docs/spec/equations.md, Function contract)
    def apply_private(self, prefix, py, eqs):
        """Private helpers (names starting `_`, no record): check their purity, hash their normalized AST into every public
        equation that calls them (transitively, same module) and keep their source for the card. The combined hash is
        sha256(library hash, then for each helper in name order: newline, name, newline, ast.dump without docstring)."""
        lib = self.eqlib
        try:
            funcs = lib._functions(py.read_text(encoding="utf-8"))
            tree = ast.parse(py.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            return
        privs = {n for n in funcs if n.startswith("_")}
        called = {n: {c.func.id for c in ast.walk(node) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)} & set(funcs)
                  for n, (node, _, _) in funcs.items()}
        used = set()
        for eq in eqs:
            seen, todo = set(), [eq.fn]
            while todo:
                for c in called.get(todo.pop(), ()):
                    if c in privs and c not in seen:
                        seen.add(c)
                        todo.append(c)
            eq.private_src = [(n, funcs[n][1], textwrap.dedent(funcs[n][2])) for n in sorted(seen)]
            used |= seen
            if seen and not getattr(lib, "HASH_INCLUDES_PRIVATE", False):    # the library hash already covers helpers
                text = eq.hash + "".join(f"\n{n}\n{lib.function_dump(src)}" for n, _, src in eq.private_src)
                eq.hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
                eq.state = lib._state(eq)
            if seen:
                eq.calls = [c for c in eq.calls if not c.startswith("_")]
        for n in sorted(used):      # helpers no public equation calls (loaders) are not part of any tick
            for msg in self.private_problems(prefix, tree, funcs[n][0]):
                self.findings.append(Finding(f"{prefix}.{n}", msg))

    def private_problems(self, prefix, tree, node):
        """Messages for a private helper that breaks the purity rule: a module global other than an import, a function of
        this module or a library or topic binding; or a call through a topic binding to a function without a record."""
        bound, kinds = set(), {}
        for n in tree.body:
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                bound |= {(a.asname or a.name).split(".")[0] for a in n.names}
            elif isinstance(n, (ast.FunctionDef, ast.ClassDef)):
                bound.add(n.name)
            elif isinstance(n, ast.Assign) and isinstance(n.value, ast.Call):
                fn = n.value.func.id if isinstance(n.value.func, ast.Name) else ""
                for t in n.targets:
                    if isinstance(t, ast.Name):
                        bound.add(t.id)
                        stem = n.value.args[1].value if len(n.value.args) > 1 and isinstance(n.value.args[1], ast.Constant) else None
                        kinds[t.id] = ("library", None) if "load_calc" in fn else ("repo", stem)
        out = []
        names = {x.id for x in ast.walk(node) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)}
        local = {a.arg for a in ast.walk(node) if isinstance(a, ast.arg)} | {
            x.id for x in ast.walk(node) if isinstance(x, ast.Name) and isinstance(x.ctx, (ast.Store, ast.Del))}
        for n in sorted(names - local - bound - set(dir(builtins))):
            out.append(f"private helper uses '{n}', which is not a parameter, local, import, function or load binding of its module")
        for x in ast.walk(node):
            if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and isinstance(x.func.value, ast.Name):
                kind, stem = kinds.get(x.func.value.id, (None, None))
                if kind == "repo":
                    reg = f"eq.{stem}.{x.func.attr}" if stem else None
                    if reg is None or reg not in {e.id for e in self.own}:
                        out.append(f"private helper calls {x.func.value.id}.{x.func.attr}, which is not a registered equation")
        return out

    def read_exempt(self, block, toml):
        """`[[not_equation]]` entries (key, reason) of a block's equations.toml: design selections judged without a case."""
        try:
            raw = tomllib.loads(Path(toml).read_text(encoding="utf-8")).get("not_equation", [])
        except (OSError, tomllib.TOMLDecodeError):
            return
        if not isinstance(raw, list):
            self.findings.append(Finding(block, "not_equation must be an array of tables ([[not_equation]])"))
            return
        for i, e in enumerate(raw):
            ok = isinstance(e, dict) and set(e) == {"key", "reason"} and all(isinstance(e[k], str) and e[k].strip() for k in e)
            if not ok:
                self.findings.append(Finding(block, f"not_equation entry {i}: needs exactly a non-empty `key` and `reason`"))
                continue
            self.exempt.setdefault(block, []).append({"key": e["key"], "reason": e["reason"]})

    # ---- machine check 3 and 4: cases
    def _fn(self, eq):
        path = eq.py
        if path not in self._mods:
            self._mods[path] = _exec_module(path)
        return getattr(self._mods[path], eq.fn)

    def check_worked(self):
        """blocks/<Block>/worked.toml (display only): build each worked card by running the function on its case, so a card
        whose inputs, steps, budget or sanity test do not reproduce is FIX_FIRST and has no tick box."""
        def load_part(name):
            self.get_eqlib_path()
            from lib import load
            return load(name)
        for kind, block, prefix, toml, py in self.own_modules():
            if kind != "block":
                continue
            specs, problems = eq_worked.load_sidecar(self.root / "blocks" / block / "worked.toml")
            self.findings += [Finding(block, p) for p in problems]
            by_fn = {e.fn: e for e in self.own if self.home.get(e.id) == ("block", block)}
            defaults = specs.pop("_inputs", {})
            for fn in sorted(set(specs) - set(by_fn)):
                self.findings.append(Finding(block, f"worked.toml: [{fn}] is not an equation of this block"))
            has_sidecar = (self.root / "blocks" / block / "worked.toml").is_file()
            for fn, eq in sorted(by_fn.items()):  # a block with a worked.toml needs a card for every equation
                if has_sidecar and fn not in specs and eq.state != "UNKNOWN":
                    self._fail(eq, "worked.toml: no [" + fn + "] card (purpose, case, compare, inputs, sanity)")
            for fn, spec in sorted(specs.items()):
                eq = by_fn.get(fn)
                if eq is None or not eq.src or eq.state == "UNKNOWN":
                    continue
                case = next((c for c in self.case_eval.get(block, []) if c["id"] == f"{block}.{spec.get('case')}"), None)
                if spec.get("case") and case is None:
                    self._fail(eq, f"worked.toml: no recorded case '{block}.{spec['case']}'")
                    continue
                try:
                    m, probs = eq_worked.model(eq, self._fn(eq), spec, case["args"] if case else None, load_part, defaults)
                except Exception as e:  # a card that cannot be built is a finding, never a crash
                    m, probs = None, [f"{type(e).__name__}: {e}"]
                for pr in probs:
                    self._fail(eq, f"worked.toml: {pr}")
                if m is not None and not probs:
                    self.worked[eq.id] = m

    @staticmethod
    def get_eqlib_path():
        get_eqlib()  # puts the library checkout on sys.path

    def _fail(self, eq, msg):
        eq.errors.append(msg)
        if eq.state != "UNKNOWN":
            eq.state = "FIX_FIRST"

    def check_cases(self, benches):
        for b in benches:
            block = b.name
            cases_path = b / CASES_REL
            account = self._json(b / "docs/design-analysis/account.json", block, required=False)
            values = self._json(b / "docs/design-analysis/values.json", block, required=False)
            self.account[block], self.values[block] = account or {}, values or {}
            if not cases_path.is_file():
                if account is not None:
                    self.not_migrated.append(block)
                continue
            data = self._json(cases_path, block, required=True)
            raw = data.get("cases") if isinstance(data, dict) else None
            if not isinstance(raw, list):
                self.findings.append(Finding(block, f"{CASES_REL}: expected an object with a 'cases' list"))
                continue
            evals = []
            for i, c in enumerate(raw):
                evals.append(self._eval_case(block, i, c))
            self.case_eval[block] = evals
            covered = {c["key"] for c in evals if c["key"]}
            exempt = {e["key"] for e in self.exempt.get(block, [])}
            for key in sorted(exempt):
                if key not in self.judged_keys(block):
                    self.findings.append(Finding(block, f"not_equation key '{key}' is not a judged key in account.json"))
                elif key in covered:
                    self.findings.append(Finding(block, f"judged key '{key}' is both cased and listed in not_equation"))
            for key in self.judged_keys(block):
                if key not in covered and key not in exempt:
                    self.findings.append(Finding(block, f"judged key '{key}' (account.json) has no case: it was computed "
                                                        "inline, outside any reviewed equation"))

    def _json(self, path, block, required):
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError as e:
            if required:
                self.findings.append(Finding(block, f"{path.name}: not valid JSON ({e})"))
            return None

    def judged_keys(self, block):
        acc = self.account.get(block) or {}
        keys = set(acc.get("outputs", {}) if isinstance(acc.get("outputs"), dict) else {})
        keys |= {r["key"] for r in acc.get("requirements", []) if isinstance(r, dict) and r.get("key")}
        return sorted(keys)

    def key_value(self, block, key):
        """(found, value): values.json first, then the value of an account.json output of that name."""
        if key in self.values.get(block, {}):
            return True, self.values[block][key]
        out = (self.account.get(block) or {}).get("outputs", {})
        if isinstance(out, dict) and isinstance(out.get(key), dict):
            if "value" in out[key]:
                return True, out[key]["value"]
            if "min" in out[key] and "max" in out[key]:      # a range output: the case records result=(min, max)
                return True, [out[key]["min"], out[key]["max"]]
        return False, None

    def _eval_case(self, block, i, c):
        ev = {"id": "", "args": {}, "recorded": None, "key": None, "recomputed": None, "error": "", "match": False,
              "values_v": None, "judged": False}
        if not (isinstance(c, dict) and isinstance(c.get("id"), str) and isinstance(c.get("args"), dict) and "result" in c):
            self.findings.append(Finding(block, f"case {i}: needs id, args and result"))
            ev["error"] = "malformed case"
            return ev
        ev.update(id=c["id"], args=c["args"], recorded=c["result"], key=c.get("key"))
        ev["judged"] = bool(ev["key"]) and ev["key"] in self.judged_keys(block)
        eq = self.by_id.get(c["id"])
        if eq is None:
            self.findings.append(Finding(block, f"case {i}: no equation with id '{c['id']}'"))
            ev["error"] = "unknown equation id"
            return ev
        try:
            ev["recomputed"] = plain(self._fn(eq)(**c["args"]))
        except Exception as e:  # shown as a finding, never raised: a check must finish
            ev["error"] = f"{type(e).__name__}: {e}"
            self._fail_case(eq, block, f"case '{c.get('key') or c['id']}' in {block}: call failed: {ev['error']}")
            return ev
        ev["match"] = close(ev["recomputed"], plain(c["result"]))
        problems = []
        if not ev["match"]:
            problems.append(f"recomputed {fmt(ev['recomputed'])}, recorded {fmt(plain(c['result']))}")
        if ev["key"]:
            found, v = self.key_value(block, ev["key"])
            ev["values_v"] = v if found else None
            if not found:
                problems.append(f"key '{ev['key']}' is in neither values.json nor account.json outputs")
            elif not close(ev["recomputed"], plain(v)):
                ev["match"] = False
                problems.append(f"recomputed {fmt(ev['recomputed'])}, values.json['{ev['key']}'] = {fmt(plain(v))}")
        for p in problems:
            self._fail_case(eq, block, f"case '{ev['key'] or ev['id']}' in {block}: {p}")
        return ev

    def _fail_case(self, eq, block, msg):
        if self.home.get(eq.id, ("",))[0] == "library":
            self.findings.append(Finding(eq.id, msg))   # a library equation is the library's to fix; the case is here
        else:
            self._fail(eq, msg)

    # ---- machine check 5: copies
    def check_copies(self):
        reg = {}
        for eq in self.own + self.lib:
            if not eq.src:
                continue
            try:
                node = ast.parse(eq.src).body[0]
            except SyntaxError:
                continue
            if node_count(node) >= MIN_NODES:
                reg.setdefault(normalised(node), []).append(eq)
        files = sorted((self.root / "blocks").glob("*/*.py")) + sorted((self.root / "equations").glob("*.py"))
        for path in files:
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                continue
            rel = path.relative_to(self.root).as_posix()
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node_count(node) < MIN_NODES:
                    continue
                hit = [e for e in reg.get(normalised(node), []) if not (e.py == path and e.fn == node.name)]
                if hit:
                    self.findings.append(Finding(f"{rel}:{node.lineno}", f"function '{node.name}' is a copy of registered "
                                                 f"equation {hit[0].id}; call it instead of retyping it"))

    # ---- inline arithmetic baseline and CI Python pin (docs/spec/equations.md)
    def check_inline(self):
        for py in sorted((self.root / "blocks").glob("*/analysis.py")):
            block = py.parent.name
            rel = f"blocks/{block}/analysis.py"
            try:
                count, _ = inline_scan(py)
            except (OSError, SyntaxError) as e:
                self.findings.append(Finding(rel, f"cannot count inline arithmetic: {e}"))
                continue
            base = read_baseline(py.parent / BASELINE)
            if base is None:
                self.findings.append(Finding(rel, f"no valid blocks/{block}/{BASELINE}; run python3 tools/equations.py inline {block} --update"))
                continue
            self.inline[block] = (count, base)
            if count > base:
                self.findings.append(Finding(rel, f"inline arithmetic count {count} > baseline {base}: move the arithmetic into a registered "
                                             f"equation (python3 tools/equations.py inline {block} lists it) or run `inline {block} --update` "
                                             "and justify it in the PR"))

    def check_pin(self):
        pinned = getattr(self.eqlib, "PINNED_PYTHON", None)
        if not pinned:
            return
        fn = getattr(self.eqlib, "pin_matches_ci", None)
        msgs = list(fn(self.root)) if fn else pinned_python_findings(self.root, pinned)
        self.findings += [Finding("ci", m) for m in msgs]

    # ---- results
    def failures(self):
        """Every finding as a printable line, in a stable order."""
        out = [f"{e.id}: {m}" for e in self.own for m in e.errors]
        return out + [f"{f.subject}: {f.message}" for f in self.findings] + self.stamp_findings()

    def stamp_findings(self):
        """A `verified` still in a records file, and every ERROR of the stamp files (eqstamps.problems)."""
        out = []
        for kind, name, prefix, toml, py in self.own_modules():
            data = eqstamps._load(toml) if toml.is_file() else None
            for fn, rec in ((data or {}).get("equation") or {}).items():
                if isinstance(rec, dict) and "verified" in rec:
                    out.append(f"{toml.relative_to(self.root)}: [equation.{fn}] still has a verified value: move it "
                               "(python3 tools/migrate_eq_stamps.py)")
        known = {e.id for e in self.own}
        out += [msg for level, msg in eqstamps.problems(self.root, known) if level == "ERROR"]
        return out

    def counts(self):
        k = sum(e.state == "HUMAN_VERIFIED" for e in self.own)
        m = len({e.id for e in self.own if e.errors}) + len(self.findings)
        kl = sum(e.state == "HUMAN_VERIFIED" for e in self.lib)
        return k, len(self.own), m, kl, len(self.lib)

    def count_line(self):
        k, n, m, kl, nl = self.counts()
        lib = f"{kl} of {nl}" if self.eqlib else "n/a (no equations module)"
        e = self.exempt_count()
        ex = f", {e} exempt" if e else ""
        inl = "".join(f"{', ' if i else '; inline: '}{b} {c}/{base}" for i, (b, (c, base)) in enumerate(sorted(self.inline.items())))
        return f"equations: {k} of {n} checked ({m} FIX_FIRST{ex}); library: {lib}{inl}"

    def exempt_count(self):
        """Declared exemptions that are valid: a judged key with no case."""
        n = 0
        for block, es in self.exempt.items():
            covered = {c["key"] for c in self.case_eval.get(block, []) if c["key"]}
            n += sum(1 for e in es if e["key"] in self.judged_keys(block) and e["key"] not in covered)
        return n

    def exempt_rows(self, block):
        """[(key, reason, value text)] of a block's exemptions; the value is read from account.json outputs."""
        out = []
        for e in self.exempt.get(block, []):
            o = ((self.account.get(block) or {}).get("outputs") or {}).get(e["key"])
            if isinstance(o, dict):
                val = o.get("text") or (fmt(o["value"]) if "value" in o else f"{fmt(o.get('min'))} to {fmt(o.get('max'))}")
                val += f" {o['unit']}" if o.get("unit") else ""
            else:
                val = "not in account.json"
            out.append((e["key"], e["reason"], val))
        return out

    def used_by(self):
        out = {}
        for block, cs in sorted(self.case_eval.items()):
            for c in cs:
                out.setdefault(c["id"], set()).add(block)
        return {k: ", ".join(sorted(v)) for k, v in out.items()}

    # ---- index
    def index_markdown(self):
        used = self.used_by()
        head = ["id", "title", "kind", "result unit", "symbols", "home", "used by"]
        cell = lambda x: str(x).replace("|", "\\|").replace("\n", " ")  # noqa: E731
        out = ["# Equations", "",
               "Generated by `python3 tools/equations.py index`; never hand-edited. Spec: `docs/spec/equations.md`. "
               "States are not listed: they are computed (this repo's on the review page, the library's in its repo).", ""]
        rows = self.eqlib.index_rows(self.own + self.lib, used) if self.eqlib else []
        if rows:
            out += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
            for r in rows:
                kind, name = self.home[r["id"]]
                out.append("| " + " | ".join(cell(x) for x in (r["id"], r["title"], r["kind"], r["unit"], r["symbols"],
                                                              kind, r["used_by"])) + " |")
        else:
            out.append("No equations visible.")
        return "\n".join(out) + "\n"

    # ---- page
    @staticmethod
    def _call_names(tree):
        """[(name, via_attribute)] for every call in an AST: `f(...)` and `mod.f(...)`."""
        out = []
        for n in ast.walk(tree):
            if isinstance(n, ast.Call):
                if isinstance(n.func, ast.Name):
                    out.append((n.func.id, False))
                elif isinstance(n.func, ast.Attribute):
                    out.append((n.func.attr, True))
        return out

    def _reach(self, eq_or_tree, block, same_py=None):
        """Registered equations called in an AST (a function body or a whole analysis.py). A plain call resolves to the same
        module first; `mod.f(...)` resolves by function name to any equation of a topic, this block or the library
        (another block's own equations are not candidates)."""
        pool = [e for e in self.own + self.lib if (self.home[e.id][0] != "block" or self.home[e.id][1] == block)]
        found = set()
        for name, attr in self._call_names(eq_or_tree):
            same = [e for e in pool if e.fn == name and same_py is not None and e.py == same_py and not attr]
            found |= {e.id for e in (same or [e for e in pool if e.fn == name])}
        return found

    def selection(self, block):
        """(own equations, library equations) a page for `block` shows: every record in its equations.toml, every equation
        its cases call, every equation its analysis.py calls, the transitive closure over calls between registered
        functions, and the `extends` bases of all of them."""
        ids = {e.id for e in self.own if self.home[e.id] == ("block", block)} | {c["id"] for c in self.case_eval.get(block, [])}
        ids &= set(self.by_id)
        an = self.root / "blocks" / block / "analysis.py"
        if an.is_file():
            try:
                ids |= self._reach(ast.parse(an.read_text(encoding="utf-8")), block)
            except (SyntaxError, UnicodeDecodeError):
                pass
        todo = list(ids)
        while todo:
            eq = self.by_id.get(todo.pop())
            if eq is None:
                continue
            more = {eq.record.get("extends")} if eq.record.get("extends") else set()
            if eq.src:
                try:
                    more |= self._reach(ast.parse(eq.src), block, eq.py)
                except SyntaxError:
                    pass
            for m in more - ids:
                if m in self.by_id:
                    ids.add(m)
                    todo.append(m)
        own = [e for e in self.own if e.id in ids]
        return own, [e for e in self.lib if e.id in ids]

    def case_rows(self, eq, block):
        return [c for c in self.case_eval.get(block, []) if c["id"] == eq.id]

    def other_blocks(self, eq, block):
        return sorted(b for b, cs in self.case_eval.items() if b != block and any(c["id"] == eq.id for c in cs))

    def summary_row(self, block, key):
        """account.json requirement row whose `key` is this case's key (rows carry no key today: then empty)."""
        for r in (self.account.get(block) or {}).get("requirements", []):
            if isinstance(r, dict) and key and r.get("key") == key:
                return r
        return None

    def _case_cells(self, c, block):
        sr = self.summary_row(block, c["key"])
        mark = "ok" if c["match"] else ("ERROR " + c["error"] if c["error"] else "MISMATCH")
        return [c["key"] or "", fmt_args(c["args"]), fmt(c["recomputed"]) if c["recomputed"] is not None else "",
                fmt(plain(c["recorded"])), fmt(plain(c["values_v"])) if c["values_v"] is not None else "",
                "judged" if c["judged"] else "", (sr or {}).get("result", ""), (sr or {}).get("limit", ""),
                (sr or {}).get("margin", ""), mark]

    CASE_HEAD = ["key", "args", "recomputed", "recorded", "values.json", "judged", "Summary row", "limit", "margin", "check"]

    def cases_html(self, eq, block):
        rows, others = self.case_rows(eq, block), self.other_blocks(eq, block)
        if not rows and not others:
            return ""
        h = html.escape
        out = ["<p><b>Cases in this block</b> (recomputed by calling the function, not taken from the analysis)</p>"] if rows else []
        if rows:
            out.append("<table><tr>" + "".join(f"<th>{h(x)}</th>" for x in self.CASE_HEAD) + "</tr>" + "".join(
                "<tr>" + "".join(f"<td>{h(x)}</td>" for x in self._case_cells(c, block)) + "</tr>" for c in rows) + "</table>")
        if others:
            out.append(f"<p>Also used in: {h(', '.join(others))}</p>")
        return "\n".join(out)

    def cases_markdown(self, eq, block):
        rows, others = self.case_rows(eq, block), self.other_blocks(eq, block)
        cell = lambda x: str(x).replace("|", "\\|").replace("\n", " ")  # noqa: E731
        out = []
        if rows:
            out += ["Cases in this block (recomputed by calling the function):", "", "| " + " | ".join(self.CASE_HEAD) + " |",
                    "|" + "---|" * len(self.CASE_HEAD)]
            out += ["| " + " | ".join(cell(x) for x in self._case_cells(c, block)) + " |" for c in rows] + [""]
        if others:
            out += ["Also used in: " + ", ".join(others), ""]
        return out

    @staticmethod
    def signature_order(eq):
        """Symbol keys in signature order: parameters in order, then result / result.<name>."""
        try:
            params = [x for x in get_eqlib().params_of(ast.parse(eq.src).body[0]) if not x.startswith("*")]
        except (SyntaxError, IndexError):
            params = []
        return {k: i for i, k in enumerate(params)}

    def decorate(self, eq, card):
        """Card HTML for the page: equation lines as render targets with one folded LaTeX source per run, symbol cells as
        inline render targets (raw tex in the title attribute), symbol rows in signature order."""
        def run(m):
            lines = [x.group(1) for x in TEX_PRE.finditer(m.group(0))]
            math = "".join(f'<div class="math"><pre class="tex">{x}</pre></div>' for x in lines)
            return (f'<div class="eqgrp">{math}<details><summary>LaTeX source</summary>'
                    f'<pre class="src">{chr(10).join(lines)}</pre></details></div>')
        card = TEX_RUN.sub(run, card)
        priv = getattr(eq, "private_src", [])
        if priv:
            h = html.escape
            box = "<p><b>Private helpers</b> (hashed into this equation; the tick covers them)</p>" + "".join(
                f"<details><summary>Private helper <code>{h(n)}</code> <code>{h(eq.py.name)}:{st}-{st + len(src.splitlines()) - 1}</code></summary>"
                f"<pre>{h(chr(10).join(f'{st + i:>4}  {ln}' for i, ln in enumerate(src.splitlines())))}</pre></details>"
                for n, st, src in priv)
            at = card.find("<label><input type=\"checkbox\"")
            card = card + box if at < 0 else card[:at] + box + card[at:]
        rows = list(SYM_ROW.finditer(card))
        if rows:
            order = self.signature_order(eq)
            key = lambda m: (order.get(html.unescape(m.group(2)), len(order)), html.unescape(m.group(2)))  # noqa: E731
            new = "".join(m.group(0) for m in sorted(rows, key=key))
            card = card[:rows[0].start()] + new + card[rows[-1].end():]
        return SYM_CELL.sub(lambda m: f'<tr><td><span class="sym" title="{m.group(1)}"><code>{m.group(1)}</code></span></td>{m.group(2)}', card)

    TICK_LABEL = re.compile(r'<label><input type="checkbox" class="tick".*?</label>', re.S)
    HEAD = re.compile(r'\A(<h2>.*?</h2>\s*<div class="mut">.*?</div>)', re.S)

    def card_with_worked(self, eq, card, cases):
        """A card with a worked calculation: title, worked part, tick box, then everything else folded under Details."""
        m = self.worked.get(eq.id)
        head = self.HEAD.match(card)
        if m is None or head is None:
            return card + cases
        tick = self.TICK_LABEL.search(card)
        rest = self.TICK_LABEL.sub("", card[head.end():])
        formulas = [self.eqlib._tex(x, True) for x in eq.record.get("latex", []) if isinstance(x, str)]
        for f in formulas:  # the equation itself leads the card; the symbol table, cite and source stay under Details
            rest = rest.replace(f, "", 1)
        return (head.group(1) + "\n" + "".join(formulas) + "\n" + eq_worked.worked_html(m) + "\n" + (tick.group(0) if tick else "")
                + "\n<details><summary>Details: symbols, cite, source, calls, cases</summary>\n" + rest + cases + "</details>")

    def page_html(self, title, block):
        e = self.eqlib
        own, libs = self.selection(block) if block else (self.own, [x for x in self.lib if x.id in self.used_by()])
        by_id = {x.id: x for x in own + libs}
        h = html.escape
        body = []
        for eq in e.order_cards(own):
            card = self.card_with_worked(eq, self.decorate(eq, e.card_html(eq, by_id=by_id)), self.cases_html(eq, block))
            if eq.state == "HUMAN_VERIFIED":
                body.append(f"<details><summary>{h(eq.record.get('title', eq.fn))} <code>{h(eq.id)}</code> HUMAN_VERIFIED"
                            f"</summary>{card}</details>")
            else:
                body.append(f"<article>{card}</article>")
        if libs:
            body.append("<h2>Library equations called (state from the library; no tick box: stamp them in the library repo)</h2>")
            for eq in e.order_cards(libs):
                card = self.decorate(eq, e.card_html(eq, tick=False, by_id=by_id))
                body.append(f"<details><summary>{h(eq.record.get('title', eq.fn))} <code>{h(eq.id)}</code> library "
                            f"{h(eq.state)}</summary>{card}{self.cases_html(eq, block)}</details>")
        rows = self.exempt_rows(block) if block else []
        if rows:
            body.append("<h2>Not equations (design selections)</h2><p class=\"mut\">Judged without a case; no tick box.</p><table><tr><th>key</th>"
                        "<th>reason</th><th>value (account.json)</th></tr>" + "".join(
                            f"<tr><td><code>{h(k)}</code></td><td>{h(r)}</td><td>{h(v)}</td></tr>" for k, r, v in rows) + "</table>")
        katex = KATEX.read_text(encoding="utf-8")
        assert "</script" not in katex
        note = ""
        if block and block in self.not_migrated:
            note = '<p class="warn">Not migrated: this block has no equation-cases.json yet.</p>'
        ver = e.version_warning()
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{h(title)}</title>
<style>{e.CSS}{RENDER_CSS}</style></head><body>
<h1>{h(title)}</h1>
<p><b>{h(e.status_line(own))}</b>; {len(libs)} library equation(s) called</p>
{note}{('<p class="warn">' + h(ver) + '</p>') if ver else ''}
<p class="mut">Out of scope: datasheet row values and boxes, the worst-case method, design assumptions. {h(e.LIMITS)}</p>
<p><b>Stamp command</b> <span id="ticked" class="mut"></span><br><textarea id="stamp-cmd" rows="3" readonly></textarea></p>
{chr(10).join(body)}
<script>{katex}</script>
<script>{RENDER_JS}</script>
<script>{e.JS}</script>
</body></html>
"""

    @staticmethod
    def _sections(text):
        """(head lines, [(first line, lines)]) split at top-level `## ` headings (fenced code is skipped)."""
        head, secs, fence = [], [], False
        for ln in text.split("\n"):
            if ln.startswith("```"):
                fence = not fence
            elif not fence and ln.startswith("## "):
                secs.append([ln, []])
                continue
            (secs[-1][1] if secs else head).append(ln)
        return head, secs

    def _sym_order(self, eq, lines):
        """Reorder the Markdown symbol table rows of a section into signature order."""
        idx = [i for i, ln in enumerate(lines) if re.match(r"^\| .* \| `[^`]+` \| ", ln)]
        if not idx or idx != list(range(idx[0], idx[0] + len(idx))):
            return lines
        order = self.signature_order(eq)
        name = lambda ln: re.match(r"^\| .* \| `([^`]+)` \| ", ln).group(1)  # noqa: E731
        rows = sorted(lines[idx[0]:idx[-1] + 1], key=lambda ln: (order.get(name(ln), len(order)), name(ln)))
        return lines[:idx[0]] + rows + lines[idx[-1] + 1:]

    def _with_cases(self, text, block, demote=False):
        head, secs = self._sections(text)
        out = [] if demote else list(head)
        for first, lines in secs:
            m = re.match(r"^`([^`]+)` ", next((x for x in lines if x.strip()), ""))
            eq = self.by_id.get(m.group(1)) if m else None
            body = self._sym_order(eq, list(lines)) if eq else list(lines)
            while body and not body[-1].strip():
                body.pop()
            m = self.worked.get(eq.id) if eq else None
            if m:  # the equation, then the worked part; symbols, cite and source folded under Details
                at = next((i for i, x in enumerate(body) if x.strip()), 0) + 1
                math, i = [], at
                while i < len(body):  # the `$$ ... $$` blocks that follow the id line
                    if not body[i].strip():
                        i += 1
                    elif body[i].strip() == "$$" and "$$" in [x.strip() for x in body[i + 1:]]:
                        j = next(k for k in range(i + 1, len(body)) if body[k].strip() == "$$")
                        math += body[i:j + 1] + [""]
                        i = j + 1
                    else:
                        break
                body = (body[:at] + [""] + math + eq_worked.worked_markdown(m)
                        + ["<details><summary>Details: symbols, cite, source, calls, cases</summary>", ""] + body[i:] + [""])
            out += [("#" + first) if demote else first] + body + [""]
            for n, st, src in (getattr(eq, "private_src", []) if eq else []):
                out += [f"Private helper `{n}` (`{eq.py.name}:{st}-{st + len(src.splitlines()) - 1}`, hashed into this equation):", "",
                        "```python", src, "```", ""]
            if eq:
                out += self.cases_markdown(eq, block)
            if m:
                out += ["</details>", ""]
        return out

    def page_markdown(self, title, block):
        e = self.eqlib
        own, libs = self.selection(block) if block else (self.own, [x for x in self.lib if x.id in self.used_by()])
        out = self._with_cases(e.page_markdown(own, title), block) if own else [f"# {title}", "", "No equations of its own.", ""]
        if block and block in self.not_migrated:
            out += ["Not migrated: this block has no equation-cases.json yet.", ""]
        rows = self.exempt_rows(block) if block else []
        if rows:
            out += ["## Not equations (design selections)", "", "Judged without a case; no tick box.", "",
                    "| key | reason | value (account.json) |", "|---|---|---|"]
            out += [f"| `{k}` | {r.replace('|', chr(92) + '|')} | {v} |" for k, r, v in rows] + [""]
        if libs:
            out += ["## Library equations called", "", "State from the library; stamp them in the library repo "
                    "(no tick, no stamp command here).", ""]
            out += self._with_cases(e.page_markdown(libs, title), block, demote=True)
        return "\n".join(out).rstrip("\n") + "\n"


# ---------------------------------------------------------------- commands

def run_check(root=ROOT, zl=None, shown=SHOWN):
    """(ok, count line, [failure lines], [notes]) for tools/verify.py and `check`."""
    repo = Repo(root, zl)
    notes = []
    if repo.not_migrated:
        notes.append("not migrated: " + ", ".join(sorted(repo.not_migrated)))
    if repo.lib_note:
        notes.append(repo.lib_note)
    fails = repo.failures()
    index = repo.root / INDEX_REL
    if repo.eqlib and not fails and index.is_file() and index.read_text(encoding="utf-8") != repo.index_markdown():
        fails.append(f"{INDEX_REL}: stale; run python3 tools/equations.py index")
    return not fails, repo.count_line(), fails, notes, repo


def cmd_check(a):
    ok, line, fails, notes, repo = run_check(a.root, a.zl)
    w = repo.eqlib.version_warning() if repo.eqlib else None
    if w:
        print(w)
    if a.log:
        Path(a.log).write_text("\n".join(fails) + "\n", encoding="utf-8")
    print(("PASS " if ok else "FAIL ") + line)
    for f in fails[:SHOWN]:
        print("  " + f)
    if len(fails) > SHOWN:
        print(f"  ... {len(fails) - SHOWN} more" + (f" (full list: {a.log})" if a.log else " (use --log FILE)"))
    for n in notes:
        print("  note: " + n)
    return 0 if ok else 1


def cmd_find(a):
    repo = Repo(a.root, a.zl)
    if not repo.eqlib:
        print("FAIL " + "; ".join(f.message for f in repo.findings))
        return 1
    print("\n".join(repo.eqlib.find_lines(a.terms, repo.own + repo.lib)))
    return 0


def cmd_index(a):
    repo = Repo(a.root, a.zl)
    if not repo.eqlib:
        print("FAIL " + "; ".join(f.message for f in repo.findings))
        return 1
    out = Path(a.out) if a.out else repo.root / INDEX_REL
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(repo.index_markdown(), encoding="utf-8")
    print(f"wrote {out}")
    return 0


def cmd_page(a):
    repo = Repo(a.root, a.zl)
    if not repo.eqlib:
        print("FAIL " + "; ".join(f.message for f in repo.findings))
        return 1
    w = repo.eqlib.version_warning()
    if w:
        print(w)
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for block in a.blocks or [None]:
        name = block or "equations"
        title = f"Equations review: {block or repo.root.name}"
        (out_dir / f"{name}.html").write_text(repo.page_html(title, block), encoding="utf-8")
        (out_dir / f"{name}.md").write_text(repo.page_markdown(title, block), encoding="utf-8")
        print(f"wrote {out_dir / (name + '.html')} and {name}.md")
    return 0


NEEDS = "needs a library release with lib.equations.{name} (pinned: {zl})"


def library_fn(a, name):
    """(function, None) of the pinned library's lib.equations, or (None, 2) after printing the one-line refusal."""
    try:
        fn = getattr(get_eqlib(), name, None)
    except LibraryMissing:
        fn = None
    if fn is None:
        print(NEEDS.format(name=name, zl=zl_version(a.root)))
        return None, 2
    return fn, None


def cmd_new_block(a):
    rc, msg = new_block(a.root, a.block)
    print(msg)
    return rc


def cmd_inline(a):
    root = Path(a.root)
    blocks = [a.block] if a.block else sorted(p.parent.name for p in (root / "blocks").glob("*/analysis.py"))
    for b in blocks:
        py = root / "blocks" / b / "analysis.py"
        if not py.is_file():
            print(f"no blocks/{b}/analysis.py")
            return 2
    for b in blocks:
        py = root / "blocks" / b / "analysis.py"
        count, lines = inline_scan(py)
        base = read_baseline(py.parent / BASELINE)
        if a.update:
            (py.parent / BASELINE).write_text(f"count = {count}\n", encoding="utf-8")
            print(f"inline {b}: count {count}, baseline {base if base is not None else 'none'} -> {count} (wrote {BASELINE})")
            continue
        print(f"inline {b}: count {count}, baseline {base if base is not None else 'none'}")
        for n, src in lines[:INLINE_SHOWN]:
            print(f"blocks/{b}/analysis.py:{n}: {src}")
        if len(lines) > INLINE_SHOWN:
            print(f"... {len(lines) - INLINE_SHOWN} more lines")
    return 0


def split_home(a):
    """(kind, name, fn) from `new <id> [--home topic:<name>|block:<Block>]`, or None after printing why."""
    if a.home:
        kind, _, name = a.home.partition(":")
        if kind not in ("topic", "block") or not name:
            print("bad --home: use topic:<name> or block:<Block>")
            return None
        return kind, name, a.id.rsplit(".", 1)[-1]
    if a.id.startswith("eq.") and a.id.count(".") >= 2:
        _, topic, fn = a.id.split(".", 2)
        return "topic", topic, fn
    block, _, fn = a.id.partition(".")
    if fn and (Path(a.root) / "blocks" / block).is_dir():
        return "block", block, fn
    print(f"cannot place '{a.id}': use eq.<topic>.<fn>, <Block>.<fn>, or --home")
    return None


def repo_eqs(a):
    repo = Repo(a.root, a.zl)
    return repo.own + repo.lib


def cmd_new(a):
    scaffold, rc = library_fn(a, "scaffold_record")
    if rc:
        return rc
    where = split_home(a)
    if where is None:
        return 2
    kind, name, fn = where
    base = Path(a.root) / ("equations" if kind == "topic" else f"blocks/{name}")
    py, toml = (base / f"{name}.py", base / f"{name}.toml") if kind == "topic" else (base / "equations.py", base / "equations.toml")
    if not py.is_file():
        print(f"no {py.relative_to(a.root).as_posix()}: write the function first (new-block scaffolds a block)")
        return 1
    public = {n.name for n in ast.parse(py.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")}
    if fn not in public:
        print(f"no public function {fn} in {py.relative_to(a.root).as_posix()}")
        return 1
    old = toml.read_text(encoding="utf-8") if toml.is_file() else ""
    if f"[equation.{fn}]" in old:
        print(f"refused: [equation.{fn}] exists in {toml.relative_to(a.root).as_posix()}")
        return 1
    text = scaffold(py, fn, eqs=repo_eqs(a))
    sep = "" if not old else ("\n" if old.endswith("\n") else "\n\n")
    toml.write_text(old + sep + text.rstrip("\n") + "\n", encoding="utf-8")
    print(f"appended TODO record [equation.{fn}] to {toml.relative_to(a.root).as_posix()}")
    return 0


def selected(repo, target):
    """Own equations named by a block name, topic name, id or (no target) all; None when nothing matches."""
    if not target:
        return list(repo.own)
    out = [e for e in repo.own if e.id == target or repo.home[e.id] in (("block", target), ("topic", target))]
    return out or None


def cmd_lint(a):
    lint, rc = library_fn(a, "lint_equation")
    if rc:
        return rc
    repo = Repo(a.root, a.zl)
    eqs = selected(repo, a.target)
    if eqs is None:
        print(f"no block, topic or equation '{a.target}'")
        return 2
    fails = [m if m.startswith(e.id + ":") else f"{e.id}: {m}" for e in eqs for m in lint(e, by_id=repo.by_id)]
    if a.log:
        Path(a.log).write_text("\n".join(fails) + "\n", encoding="utf-8")
    print(f"{'FAIL' if fails else 'PASS'} lint: {len(eqs)} equations, {len(fails)} problems")
    for f in fails[:SHOWN]:
        print("  " + f)
    if len(fails) > SHOWN:
        print(f"  ... {len(fails) - SHOWN} more" + (f" (full list: {a.log})" if a.log else " (use --log FILE)"))
    return 1 if fails else 0


def cmd_dossier(a):
    dossier, rc = library_fn(a, "dossier")
    if rc:
        return rc
    repo = Repo(a.root, a.zl)
    eqs = selected(repo, a.target)
    if eqs is None:
        print(f"no block, topic or equation '{a.target}'")
        return 2
    text = dossier(eqs, by_id=repo.by_id).rstrip("\n") + "\n"
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"wrote {a.out} ({len(eqs)} equations)")
    else:
        print(text, end="")
    return 0


def cmd_probe(a):
    probe, rc = library_fn(a, "probe")
    if rc:
        return rc
    repo = Repo(a.root, a.zl)
    eq = repo.by_id.get(a.id)
    if eq is None:
        print(f"no such equation: {a.id}")
        return 2
    try:
        kwargs = {k: float(v) for k, _, v in (kv.partition("=") for kv in a.args)}
    except ValueError:
        print("arguments are k=v with numeric v")
        return 2
    print(fmt(plain(probe(eq, **kwargs))))
    return 0


def github_login():
    try:
        r = subprocess.run(["gh", "api", "user", "--jq", ".login"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


MARK = eqstamps.MARK  # the comment line above a stamp made in Claude Code (the library's row-stamp text)


def cmd_stamp(a):
    """A person's stamp. Under CLAUDECODE (an agent's shell) only with --approved-in-claude-code: the person approved
    this exact command at Claude Code's permission prompt, and each stamp line then carries MARK."""
    via = bool(os.environ.get("CLAUDECODE"))
    if via and not a.approved_in_claude_code:
        print("refused: running inside Claude Code (CLAUDECODE is set); a person runs the stamp in their own shell, or "
              "approves the exact command with --approved-in-claude-code at Claude Code's permission prompt")
        return 1
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}  # the agent case is settled above
    repo = Repo(a.root, a.zl)
    if not repo.eqlib:
        print("FAIL " + "; ".join(f.message for f in repo.findings))
        return 1
    who = a.who or github_login()
    if not who:
        print("refused: no GitHub login: run `gh auth login`, or pass --who <github-login>")
        return 1
    day = datetime.date.today().isoformat()
    chosen, problems = [], []
    for ref in a.refs:
        eq_id = ref.replace(":", ".", 1)
        eq = repo.by_id.get(eq_id)
        if eq is None:
            problems.append(f"{ref}: no such equation")
        elif repo.home[eq.id][0] == "library":
            problems.append(f"{ref}: a library equation; stamp it in the library repo")
        else:
            why = repo.eqlib.stamp_refusal(eq, who, env=env)
            lint = getattr(repo.eqlib, "lint_equation", None)
            if not why and lint and lint(eq, by_id=repo.by_id):
                why = f"{eq.id} has lint findings; run `lint {eq.id}` and fix them first"
            if why:
                problems.append(f"{ref}: {why}")
            chosen.append(eq)
    if problems:
        print("refused (nothing written):")
        for p in problems[:SHOWN]:
            print("  " + p)
        return 1
    for eq in chosen:
        kind, name = repo.home[eq.id]
        try:
            eqstamps.write(repo.root, eq, name if kind == "block" else None, who, day, mark=via)
        except ValueError as e:
            print(f"refused: {e}")
            return 1
    print(f"stamped {len(chosen)}" + (" (approved in Claude Code)" if via else "") + ": " + ", ".join(e.id for e in chosen))
    return 0


def cmd_review(a):
    """Serve the review page on 127.0.0.1 with the one stamp button (tools/eq_review.py); a person runs it."""
    import eq_review
    if os.environ.get("CLAUDECODE") and not a.dry_run:
        print(eq_review.AGENT)
        return 1
    repo = Repo(a.root, a.zl)
    if not repo.eqlib:
        print("FAIL " + "; ".join(f.message for f in repo.findings))
        return 1
    if a.block and a.block not in {n for k, n, *_ in repo.own_modules() if k == "block"}:
        print(f"refused: no block named {a.block}")
        return 1
    return eq_review.run_review(repo, a.block, a.dry_run, a.no_browser)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--root", type=Path, default=ROOT)
    p.add_argument("--zl", type=Path, default=None, help="library checkout whose components/ are read (default $AGENTEDA_PARTS)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("check")
    s.add_argument("--log")
    s = sub.add_parser("find")
    s.add_argument("terms", nargs="+")
    s = sub.add_parser("index")
    s.add_argument("--out")
    s = sub.add_parser("page")
    s.add_argument("blocks", nargs="*")
    s.add_argument("--out-dir", required=True)
    s = sub.add_parser("review")
    s.add_argument("block", nargs="?")
    s.add_argument("--dry-run", action="store_true", help="show the git, gh and stamp commands, run none")
    s.add_argument("--no-browser", action="store_true", help="print the page URL instead of opening a browser")
    s = sub.add_parser("stamp")
    s.add_argument("--who")
    s.add_argument("--approved-in-claude-code", action="store_true",
                   help="inside Claude Code only: set by the command the person approved at the permission prompt")
    s.add_argument("refs", nargs="+")
    s = sub.add_parser("inline")
    s.add_argument("block", nargs="?")
    s.add_argument("--update", action="store_true")
    s = sub.add_parser("new-block")
    s.add_argument("block")
    s = sub.add_parser("new")
    s.add_argument("id")
    s.add_argument("--home")
    s = sub.add_parser("lint")
    s.add_argument("target", nargs="?")
    s.add_argument("--log")
    s = sub.add_parser("dossier")
    s.add_argument("target", nargs="?")
    s.add_argument("--out")
    s = sub.add_parser("probe")
    s.add_argument("id")
    s.add_argument("args", nargs="*")
    a = p.parse_args(argv)
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    sys.dont_write_bytecode = True
    try:
        return {"check": cmd_check, "find": cmd_find, "index": cmd_index, "page": cmd_page, "stamp": cmd_stamp,
                "inline": cmd_inline, "review": cmd_review, "new-block": cmd_new_block, "new": cmd_new, "lint": cmd_lint, "dossier": cmd_dossier,
                "probe": cmd_probe}[a.cmd](a)
    except (LibraryMissing, ImportError) as e:
        print(f"FAIL equations: {e}")
        return 1
    except Exception as e:  # fail closed, one line
        if a.cmd != "check" and not isinstance(e, OSError):
            raise
        print(f"FAIL equations: {type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
