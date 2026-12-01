"""Worked-calculation cards for the equation review page (docs/spec/equations.md, "Worked cards").

A card answers "given these real inputs, is this result right, and would I trust the steps?". Every number on it is
produced by running the registered function: the inputs come from a recorded case (equation-cases.json), a library
row read through the library loader, or a value typed in the sidecar and labelled as a design choice. The steps are the
function's own named local variables, read by a tracer at its return, so a shown value is never typed.

The sidecar `blocks/<Block>/worked.toml` is display only (it is not hashed; the library record rejects unknown
fields). One table per function; `check` verifies what it can:

    [fs_error]
    purpose = "one sentence: what it calculates and why the design needs it"
    case    = "fs_uncal_error"     # recorded case (id <Block>.<case>) whose same-named arguments are the inputs
    compare = "units, sign, the one or two cited numbers that drive the result"
    omitted = "terms cut because they are zero or negligible for this block, one line"
    budget  = ["shunt_error", "ina229_error"]      # locals that add up to the result (checked)
    [fs_error.inputs.t_c]
    source = "design choice: ..." | "datasheet: <part> row <key>, p.N" | "equation <id>"
    from   = "t_amb"               # optional: take the value of this case argument (default: the same name)
    row    = "<Mfr>/<Value>:<key>.max"    # optional: library row value (SI), read through lib.load
    value  = 25.0                  # optional: a typed design value (only with a design-choice source)
    [fs_error.sanity]
    set    = { vos25 = 0.0 }       # overrides applied to the inputs
    pick   = [0, 2]                # optional: compare only these elements of a tuple result
    expect = "0.0"                 # Python expression over the (overridden) inputs and math; checked to 1e-9
    text   = "the sentence a person can verify by hand"

Step purposes are the trailing comments of the function body: `name = expr  # plain words [unit]`.
"""

import ast
import html
import inspect
import math
import re
import sys
import textwrap
import tomllib
from pathlib import Path

REL = 1e-9


def num(v):
    """Short, stable text of a number; a sequence or array is shown as its first elements and its length."""
    if hasattr(v, "tolist") and not isinstance(v, (int, float)):
        v = v.tolist()
    if isinstance(v, (list, tuple)):
        shown = ", ".join(num(x) for x in v[:4])
        return f"({shown}{', ... ' + str(len(v)) + ' items' if len(v) > 4 else ''})"
    if callable(v):
        return "(function)"
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return str(v)
    if v == 0:
        return "0"
    return f"{v:.6g}"


# ---------------------------------------------------------------- steps of a function body

_COMMENT = re.compile(r"#\s*(.*?)\s*(?:\[([^\]]*)\])?\s*$")


def _walk(body, ctx=()):
    """(statement, enclosing control-flow kinds) in source order, descending into loops, branches, with and try."""
    for st in body:
        yield st, ctx
        if isinstance(st, (ast.For, ast.AsyncFor, ast.While)):
            kind = "loop"
        elif isinstance(st, ast.If):
            kind = "branch"
        elif isinstance(st, (ast.With, ast.Try)):
            kind = "block"
        else:
            continue
        for field in ("body", "orelse", "finalbody"):
            yield from _walk(getattr(st, field, []), ctx + (kind,))
        for h in getattr(st, "handlers", []):
            yield from _walk(h.body, ctx + (kind,))


def parse_steps(src):
    """[{name, expr, node, words, unit, lineno, end_lineno, ctx}] for every `name = expr  # words [unit]` statement of
    the first function in src (dedented source), in source order: at the top level and inside loops and branches (ctx
    names the enclosing kinds; a lambda assigned inside one is a definition, not a step). A statement without a comment
    gets empty words."""
    tree = ast.parse(src)
    fn = tree.body[0]
    lines = src.splitlines()
    out = []
    for st, ctx in _walk(fn.body):
        if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            if ctx and isinstance(st.value, ast.Lambda):
                continue
            line = lines[st.end_lineno - 1]
            tail = line[st.end_col_offset:]
            m = _COMMENT.search(tail) if "#" in tail else None
            out.append({"name": st.targets[0].id, "expr": ast.unparse(st.value), "node": st.value,
                        "words": m.group(1) if m else "", "unit": (m.group(2) or "") if m else "",
                        "lineno": st.lineno, "end_lineno": st.end_lineno, "ctx": ctx})
    return out, fn


def return_expr(fn):
    for st in fn.body:
        if isinstance(st, ast.Return):
            return ast.unparse(st.value)
    return ""


class _Substitute(ast.NodeTransformer):
    """Replace names by their numeric values; a call shows as `callee(...)` (its result is a step of its own)."""

    def __init__(self, values):
        self.values = values

    def visit_Name(self, node):
        v = self.values.get(node.id)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return ast.copy_location(ast.Name(id=num(v), ctx=ast.Load()), node)
        return node

    def visit_Call(self, node):
        return ast.copy_location(ast.Call(func=node.func, args=[ast.Name(id="...", ctx=ast.Load())], keywords=[]), node)


def substituted(node, values):
    """The expression with numbers in place of names, as text (calls collapsed to `f(...)`)."""
    tree = ast.fix_missing_locations(_Substitute(values).visit(ast.parse(ast.unparse(node), mode="eval")))
    return ast.unparse(tree.body)


def trace_locals(fn, kwargs):
    """(result, locals at the return of fn) from one run of fn(**kwargs); the locals include the arguments."""
    code, got = fn.__code__, {}
    outer = sys.gettrace()

    def local(frame, event, arg):
        if event == "return":
            got["locals"] = dict(frame.f_locals)
        return local

    def glob(frame, event, arg):
        return local if frame.f_code is code and "locals" not in got else None

    sys.settrace(glob)
    try:
        result = fn(**kwargs)
    finally:
        sys.settrace(outer)
    return result, got.get("locals", {})


MAX_OPEN = 3  # levels of callees shown under a step (fs_cal_error -> meas_i -> library function)


def _own_code(code):
    """A function of this project or the library (not the standard library or an installed package)."""
    f = code.co_filename
    return f.endswith(".py") and "site-packages" not in f and not f.startswith(sys.base_prefix) and "<" not in f


def trace_run(fn, kwargs):
    """(result, locals of fn at its return, [call node], states) from one run of fn(**kwargs).
    A call node is {code, name, args, line, locals, result, children, count}: a Python function of this project or the
    library that fn called (and, inside it, the ones it called, MAX_OPEN levels), with its arguments, its locals at
    return and its result. A function called again from the same line (a loop) is recorded once, for its LAST call,
    with `count` the number of calls.
    states = {"arrive": {line: locals just before that line last ran}, "after": {line: locals just after it last ran},
    "hits": {line: times it ran}}, for the lines of fn itself: the numbers of a statement as it was in its last pass."""
    top, got, stack, calls, seen = fn.__code__, {}, [], [], {}
    arrive, after, hits, prev, topf = {}, {}, {}, [None], [None]
    outer = sys.gettrace()

    def local(frame, event, arg):
        if frame is topf[0]:
            if event == "line":
                snap = dict(frame.f_locals)
                if prev[0] is not None:
                    after[prev[0]] = snap
                arrive[frame.f_lineno] = snap
                hits[frame.f_lineno] = hits.get(frame.f_lineno, 0) + 1
                prev[0] = frame.f_lineno
            elif event == "return":
                snap = dict(frame.f_locals)
                if prev[0] is not None:
                    after[prev[0]] = snap
                got["locals"], got["result"] = snap, arg
        elif event == "return" and stack and stack[-1]["frame"] is frame:
            node = stack.pop()
            node["locals"], node["result"] = dict(frame.f_locals), arg
            del node["frame"]
        return local

    def glob(frame, event, arg):
        if frame.f_code is top and "locals" not in got and not stack and topf[0] is None:
            topf[0] = frame
            return local
        back = frame.f_back
        if len(stack) >= MAX_OPEN - 1 or not _own_code(frame.f_code) or back is None:
            return None
        if back is topf[0] and not stack:
            parent = calls
        elif stack and back is stack[-1]["frame"]:
            parent = stack[-1]["children"]
        else:
            return None
        key = (id(parent), back.f_lineno, frame.f_code)
        old = seen.get(key)
        if old is not None:  # the same call site again (a loop): this call replaces the earlier one
            parent[:] = [x for x in parent if x is not old]
        node = {"frame": frame, "code": frame.f_code, "name": frame.f_code.co_name, "args": dict(frame.f_locals),
                "line": back.f_lineno, "children": [], "locals": {}, "result": None,
                "count": (old["count"] if old is not None else 0) + 1}
        frame.f_trace_lines = False  # a callee needs its return event only
        seen[key] = node
        parent.append(node)
        stack.append(node)
        return local

    sys.settrace(glob)
    try:
        result = fn(**kwargs)
    finally:
        sys.settrace(outer)
    return result, got.get("locals", {}), calls, {"arrive": arrive, "after": after, "hits": hits}


# ---------------------------------------------------------------- sidecar

def load_sidecar(path):
    """({fn: spec}, [problem text]); a missing file is no sidecar."""
    path = Path(path)
    if not path.is_file():
        return {}, []
    try:
        return tomllib.loads(path.read_text(encoding="utf-8")), []
    except (tomllib.TOMLDecodeError, OSError) as e:
        return {}, [f"{path.name}: {e}"]


def library_row(ref, load_part):
    """Value of 'Mfr/Value:key.field' (SI) through load_part(name) -> Part."""
    part, _, rest = ref.partition(":")
    key, _, field = rest.rpartition(".")
    return getattr(load_part(part).param(key), field)


def resolve_inputs(spec, params, case_args, load_part, defaults=None):
    """(args dict, [problem]) of a worked example: every function parameter needs a value from the case, a library row
    or a typed value, and a `source` label."""
    args, problems = {}, []
    inputs = spec.get("inputs", {})
    defaults = defaults or {}
    for p in params:
        e = inputs.get(p)
        if p not in inputs and isinstance(defaults.get(p), dict):
            e = defaults[p]  # the block-wide source label of this argument name ([_inputs.<arg>])
        if not isinstance(e, dict) or not str(e.get("source", "")).strip():
            problems.append(f"input '{p}' has no source label")
            continue
        try:
            if "row" in e:
                args[p] = float(library_row(e["row"], load_part))
            elif "value" in e:
                args[p] = e["value"] if isinstance(e["value"], (list, str)) else float(e["value"])
            else:
                key = e.get("from", p)
                if case_args is None or key not in case_args:
                    problems.append(f"input '{p}': case has no argument '{key}'")
                    continue
                args[p] = case_args[key]
        except Exception as ex:  # a library row that does not load is a finding, not a crash
            problems.append(f"input '{p}': {type(ex).__name__}: {ex}")
    extra = sorted(set(inputs) - set(params))
    if extra:
        problems.append("inputs not in the signature: " + ", ".join(extra))
    return args, problems


def close(a, b):
    """Equal to 1e-9 relative (1e-15 absolute); sequences, arrays and None compare element by element."""
    if a is None or b is None:
        return a is b
    if hasattr(a, "tolist"):
        a = a.tolist()
    if hasattr(b, "tolist"):
        b = b.tolist()
    if isinstance(a, (list, tuple)) or isinstance(b, (list, tuple)):
        return (isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b)
                and all(close(x, y) for x, y in zip(a, b)))
    if isinstance(a, (str, bool)) or isinstance(b, (str, bool)):
        return a == b
    return abs(a - b) <= REL * max(abs(a), abs(b), 1e-300) or abs(a - b) <= 1e-15


def _return_node(fdef):
    return next((st.value for st in fdef.body if isinstance(st, ast.Return) and st.value is not None), None)


def _args_text(args):
    return ", ".join(f"{k}={num(v)}" for k, v in args.items() if isinstance(v, (int, float)) and not isinstance(v, bool))


def open_calls(node_list, steps_span, depth):
    """Rows for the callees in node_list that sit on the lines of one step (steps_span = (first, last) file lines)."""
    out = []
    for c in node_list:
        if steps_span[0] <= c["line"] <= steps_span[1]:
            out += callee_rows(c, depth)
    return out


def callee_rows(c, depth):
    """Indented rows of one called function: a header (what it is, what it was given), its own steps with the numbers
    it ran with, and its return expression; callees of its own follow the step that calls them."""
    code = c["code"]
    try:
        src = textwrap.dedent("".join(inspect.getsourcelines(code)[0]))
        if not isinstance(ast.parse(src).body[0], ast.FunctionDef):
            raise ValueError("not a plain def (a lambda or an assignment)")
        steps, fdef = parse_steps(src)
    except (OSError, SyntaxError, IndexError, ValueError):
        return [{"kind": "call", "depth": depth, "name": c["name"], "words": "(not opened: no plain function source)", "unit": "",
                 "subst": _args_text(c["args"]), "value": c["result"]}]
    doc = (ast.get_docstring(fdef) or "").strip().splitlines()
    values = {k: v for k, v in c["locals"].items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    base = code.co_firstlineno - 1  # file line of a source line n is base + n
    again = f" [called {c['count']} times from this line; the last call is shown]" if c.get("count", 1) > 1 else ""
    rows = [{"kind": "call", "depth": depth, "name": c["name"], "words": (doc[0] if doc else "") + again,
             "unit": "", "subst": _args_text(c["args"]), "value": c["result"]}]
    used = set()
    assigned = {}
    for st in steps:
        assigned[st["name"]] = assigned.get(st["name"], 0) + 1
    for st in steps:
        if st["ctx"]:  # a loop or branch inside a callee: the callee's own card shows it
            continue
        span = (base + st["node"].lineno, base + st["node"].end_lineno)
        words = st["words"] + (" [name assigned again later: final value]" if assigned[st["name"]] > 1 else "")
        rows.append({"kind": "step", "depth": depth, "name": st["name"], "words": words, "unit": st["unit"],
                     "expr": st["expr"], "subst": substituted(st["node"], values), "value": c["locals"].get(st["name"])})
        rows += open_calls(c["children"], span, depth + 1)
        used |= {id(k) for k in c["children"] if span[0] <= k["line"] <= span[1]}
    rn = _return_node(fdef)
    if rn is not None:
        rows.append({"kind": "ret", "depth": depth, "name": "returns", "words": "", "unit": "", "expr": ast.unparse(rn),
                     "subst": substituted(rn, values), "value": c["result"]})
    for k in c["children"]:  # a call in the return line (or a line that is no named step)
        if id(k) not in used:
            rows += callee_rows(k, depth + 1)
    return rows


def alone_rows(fn, args, spec_alone, result):
    """([row], [problem]) for the 'error with only this term' table: fn run with every input named in `base` at its
    perfect value except the ones a term keeps. Rows: label, kept inputs, value."""
    problems, rows = [], []
    base, terms = spec_alone.get("base", {}), spec_alone.get("term", [])
    for k in base:
        if k not in args:
            problems.append(f"alone: base names '{k}', which is not an input")
    for t in terms:
        for k in t.get("keep", []):
            if k not in base:
                problems.append(f"alone: term '{t.get('label', '?')}' keeps '{k}', which base does not set")
    if problems:
        return [], problems
    for t in terms:
        a2 = {**args, **{k: v for k, v in base.items() if k not in t.get("keep", [])}}
        try:
            v = fn(**a2)
        except Exception as ex:
            problems.append(f"alone: term '{t.get('label', '?')}': {type(ex).__name__}: {ex}")
            continue
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            problems.append(f"alone: term '{t.get('label', '?')}' gives a non-number")
            continue
        rows.append({"label": t.get("label", ""), "keep": list(t.get("keep", [])), "value": v})
    return rows, problems


def model(eq, fn, spec, case_args, load_part, defaults=None):
    """The data of one worked card, or (None, [problems]). Everything numeric comes from running fn."""
    import inspect
    params = list(inspect.signature(fn).parameters)
    problems = []
    for k in ("purpose", "compare"):
        if not str(spec.get(k, "")).strip():
            problems.append(f"worked.toml: missing '{k}'")
    args, p2 = resolve_inputs(spec, [p for p in params if not _has_default(fn, p) or p in spec.get("inputs", {})],
                              case_args, load_part, defaults)
    problems += p2
    if problems:
        return None, problems
    sym0 = eq.record.get("symbols", {}).get("result", {})
    result, loc, calls, states = trace_run(fn, args)
    steps, fdef = parse_steps(eq.src)
    base_line = fn.__code__.co_firstlineno - 1
    numeric = lambda d: {k: v for k, v in d.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}  # noqa: E731
    values = numeric(loc)  # the locals at the return: what the return expression is evaluated with
    rows, spans = [], []
    for s in steps:
        a, b = base_line + s["lineno"], base_line + s["end_lineno"]
        spans.append((a, b))
        pre = states["arrive"].get(a)  # the locals just before this statement last ran
        post = next((states["after"][k] for k in range(b, a - 1, -1) if k in states["after"]), None)  # and just after
        reached = pre is not None and post is not None and s["name"] in post
        nest = s["ctx"][-1] if s["ctx"] else ""
        runs = states["hits"].get(a, 0)
        again = f" (last of {runs} passes)" if nest == "loop" and runs > 1 else (
            " (in a loop)" if nest == "loop" else (" (in a branch)" if nest == "branch" else ""))
        rows.append({"kind": "step", "depth": 0, "name": s["name"], "words": s["words"], "unit": s["unit"],
                     "expr": s["expr"], "nest": nest, "reached": reached, "runs": runs,
                     "subst": substituted(s["node"], numeric(pre)) if reached else "(not reached in this case)",
                     "value": post.get(s["name"]) if reached else None, "note": again})
    flat = []  # the steps with the called functions opened under the step that calls them
    placed = set()
    for r, (a, b) in zip(rows, spans):
        flat.append(r)
        flat += open_calls(calls, (a, b), 1)
        placed |= {id(c) for c in calls if a <= c["line"] <= b}
    for c in calls:  # a call in the return line or in a statement that is no named step: shown after the steps
        if id(c) not in placed:
            flat += callee_rows(c, 1)
    for r in rows:
        if not r["words"]:
            problems.append(f"step '{r['name']}' needs a `# words [unit]` comment")
        elif not r["reached"] and not r["nest"]:
            problems.append(f"step '{r['name']}' was not reached in the case")
    budget = []
    for name in spec.get("budget", []):
        row = next((r for r in rows if r["name"] == name), None)
        if row is None:
            problems.append(f"budget names '{name}', which is not a step")
        else:
            budget.append(row)
    if budget and not close(sum(r["value"] for r in budget), result):
        problems.append(f"budget {num(sum(r['value'] for r in budget))} does not add up to the result {num(result)}")
    if "error" in str(sym0.get("meaning", "")).lower():
        rn = _return_node(fdef)
        plain = (ast.Name, ast.Constant, ast.Subscript)
        ok_shape = isinstance(rn, ast.Name) or (isinstance(rn, ast.BinOp) and isinstance(rn.op, (ast.Add, ast.Sub))
                                                and isinstance(rn.left, plain) and isinstance(rn.right, plain))
        if not ok_shape:
            problems.append("the result is an error, so the return must be a plain difference or sum of two named quantities "
                            f"(`measured - true`), not `{ast.unparse(rn) if rn is not None else ''}`: name the "
                            "quantity being compared as a step so the card shows it")
    is_error = "error" in str(sym0.get("meaning", "")).lower() and sym0.get("unit", "") not in ("1", "")
    if is_error and not spec.get("relative_to"):
        problems.append("worked.toml: the result is an error, so the card needs relative_to = \"<input>\" "
                        "(the result as a percent of that input; spec: Worked cards, The result in context)")
    if calls and not any(r.get("depth", 0) > 0 for r in flat):
        problems.append("the run called other functions but none is opened on the card")
    relative = None
    if spec.get("relative_to"):
        ref = args.get(spec["relative_to"])
        if not isinstance(ref, (int, float)) or isinstance(ref, bool) or ref == 0 or not isinstance(result, (int, float)):
            problems.append(f"relative_to '{spec['relative_to']}' is not a non-zero number input of a numeric result")
        else:
            relative = {"of": spec["relative_to"], "of_value": ref, "pct": 100.0 * result / ref}
    alone = None
    if spec.get("alone"):
        a_rows, a_probs = alone_rows(fn, args, spec["alone"], result)
        problems += a_probs
        if not a_probs:
            alone = {"rows": a_rows, "sum": sum(r["value"] for r in a_rows), "text": spec["alone"].get("text", "")}
    sanity = None
    s = spec.get("sanity")
    if s is not None:
        a2 = {**args, **s.get("set", {})}
        try:
            got = fn(**a2)
            want = eval(str(s["expect"]), {"__builtins__": {}}, {**a2, "math": math})
            if s.get("pick"):  # compare only these elements of a tuple result
                got, want = [got[i] for i in s["pick"]], list(want)
            if not close(got, want):
                problems.append(f"sanity test: function gives {num(got)}, expected {num(want)}")
            sanity = {"set": s.get("set", {}), "expect": s["expect"], "text": s.get("text", ""), "got": got, "want": want,
                      "pick": s.get("pick")}
        except Exception as ex:
            problems.append(f"sanity test: {type(ex).__name__}: {ex}")
    else:
        problems.append("worked.toml: missing [sanity] test")
    sym = eq.record.get("symbols", {})
    srcs = {**{k: v for k, v in (defaults or {}).items() if isinstance(v, dict)}, **spec.get("inputs", {})}
    inputs = [{"name": p, "meaning": sym.get(p, {}).get("meaning", ""), "unit": sym.get(p, {}).get("unit", ""),
               "value": args[p], "source": srcs[p]["source"]} for p in params if p in args]
    return {"purpose": spec["purpose"], "compare": spec["compare"], "omitted": spec.get("omitted", ""), "inputs": inputs,
            "steps": flat, "budget": budget, "relative": relative, "alone": alone,
            "return_subst": (substituted(_return_node(fdef), values) if _return_node(fdef) is not None else ""), "result": result, "return_expr": return_expr(fdef),
            "result_unit": sym.get("result", {}).get("unit", ""), "result_meaning": sym.get("result", {}).get("meaning", ""),
            "sanity": sanity, "case": spec.get("case", "")}, problems


def _has_default(fn, p):
    import inspect
    return inspect.signature(fn).parameters[p].default is not inspect.Parameter.empty


# ---------------------------------------------------------------- rendering

def _row(cells, head=False):
    tag = "th" if head else "td"
    return "<tr>" + "".join(f"<{tag}>{html.escape(str(c))}</{tag}>" for c in cells) + "</tr>"


def _ret_text(m):
    """The return expression, then the same with the numbers in, when they differ."""
    a, b = m["return_expr"], m.get("return_subst", "")
    return f"{a}  =  {b}" if b and b != a else a


def _label(r, md=False):
    """Name cell of a step row: indented with arrows by depth; a called function reads 'inside <name>'."""
    pad = "\u2003" * max(r.get("depth", 0) - 1, 0) + ("\u21b3 " if r.get("depth", 0) else "")
    if r.get("kind") == "call":
        return pad + ("inside `" + r["name"] + "`" if md else "inside " + r["name"])
    if r.get("kind") == "ret":
        return pad + "returns"
    return pad + (f"`{r['name']}`" if md else r["name"]) + r.get("note", "")


def _context_html(m):
    h = html.escape
    out = []
    rel = m.get("relative")
    if rel:
        out.append(f"<p><b>In context.</b> The result is <b>{rel['pct']:.4g} %</b> of {h(rel['of'])} "
                   f"({h(num(rel['of_value']))}).</p>")
    al = m.get("alone")
    if al:
        out.append("<p><b>Each term alone</b> (the function run with every other imperfection at its perfect value):</p><table>"
                   + _row(["term", "inputs kept", "error alone", "unit"], True)
                   + "".join(_row([r["label"], ", ".join(r["keep"]), num(r["value"]), m["result_unit"]]) for r in al["rows"])
                   + _row(["sum of the rows", "", num(al["sum"]), m["result_unit"]])
                   + _row(["all together (the result)", "", num(m["result"]), m["result_unit"]])
                   + _row(["difference (terms interacting)", "", num(m["result"] - al["sum"]), m["result_unit"]]) + "</table>")
        if al["text"]:
            out.append(f'<p class="mut">{h(al["text"])}</p>')
    return out


def _context_markdown(m):
    out = []
    rel = m.get("relative")
    if rel:
        out += [f"In context. The result is **{rel['pct']:.4g} %** of {rel['of']} ({num(rel['of_value'])}).", ""]
    al = m.get("alone")
    if al:
        out += ["Each term alone (the function run with every other imperfection at its perfect value):", "",
                "| term | inputs kept | error alone | unit |", "|---|---|---|---|"]
        out += [f"| {r['label']} | {', '.join(r['keep'])} | {num(r['value'])} | {m['result_unit']} |" for r in al["rows"]]
        out += [f"| sum of the rows | | {num(al['sum'])} | {m['result_unit']} |",
                f"| all together (the result) | | {num(m['result'])} | {m['result_unit']} |",
                f"| difference (terms interacting) | | {num(m['result'] - al['sum'])} | {m['result_unit']} |", ""]
        if al["text"]:
            out += [al["text"], ""]
    return out


def worked_html(m):
    """HTML of the worked part of a card (purpose, case inputs, steps, sanity, what to compare)."""
    h = html.escape
    out = [f'<p class="purpose"><b>What it calculates.</b> {h(m["purpose"])}</p>']
    src = f" Recorded case: <code>{h(m['case'])}</code>." if m["case"] else ""
    out.append(f"<p><b>Case</b> (the reference instance; every value below comes from running the function).{src}</p>")
    out.append("<table>" + _row(["input", "meaning", "value", "unit", "source"], True) + "".join(
        _row([i["name"], i["meaning"], num(i["value"]), i["unit"], i["source"]]) for i in m["inputs"]) + "</table>")
    out.append("<p><b>Steps</b>, top to bottom (a called function is opened, indented, under the step that calls it):</p><table>"
               + _row(["step", "what it does", "with the numbers", "value", "unit"], True)
               + "".join(_row([_label(r), r["words"], r["subst"], num(r["value"]), r["unit"]]) for r in m["steps"])
               + _row(["result", m["result_meaning"], _ret_text(m), num(m["result"]), m["result_unit"]]) + "</table>")
    out += _context_html(m)
    if m["budget"]:
        out.append("<p><b>Error budget</b> (add it up by hand):</p><table>" + _row(["source", "value", "unit"], True)
                   + "".join(_row([r["words"], num(r["value"]), r["unit"]]) for r in m["budget"])
                   + _row(["total", num(m["result"]), m["result_unit"]]) + "</table>")
    if m["omitted"]:
        out.append(f'<p class="mut"><b>Left out:</b> {h(m["omitted"])}</p>')
    s = m["sanity"]
    if s:
        sets = ", ".join(f"{k} = {num(v)}" for k, v in s["set"].items()) or "no change"
        out.append(f"<p><b>Sanity test.</b> {h(s['text'])} With {h(sets)} the function gives <b>{h(num(s['got']))}</b>; "
                   f"expected <code>{h(s['expect'])}</code> = {h(num(s['want']))} (checked by the machine).</p>")
    out.append(f"<p><b>What to compare.</b> {h(m['compare'])} Result unit: {h(m['result_unit'])}; "
               f"{h(m['result_meaning'])}.</p>")
    return "\n".join(out)


def worked_markdown(m):
    cell = lambda x: str(x).replace("|", "\\|").replace("\n", " ")  # noqa: E731
    out = [f"**What it calculates.** {m['purpose']}", "",
           "Case (the reference instance; every value comes from running the function)" + (f", recorded case `{m['case']}`" if m["case"] else "") + ":", "",
           "| input | meaning | value | unit | source |", "|---|---|---|---|---|"]
    out += [f"| `{i['name']}` | {cell(i['meaning'])} | {num(i['value'])} | {cell(i['unit'])} | {cell(i['source'])} |" for i in m["inputs"]]
    out += ["", "Steps, top to bottom:", "", "| step | what it does | with the numbers | value | unit |", "|---|---|---|---|---|"]
    out += [f"| {cell(_label(r, md=True))} | {cell(r['words'])} | `{cell(r['subst'])}` | {num(r['value'])} | {cell(r['unit'])} |" for r in m["steps"]]
    out += [f"| **result** | {cell(m['result_meaning'])} | `{cell(_ret_text(m))}` | **{num(m['result'])}** | {cell(m['result_unit'])} |", ""]
    out += _context_markdown(m)
    if m["budget"]:
        out += ["Error budget:", "", "| source | value | unit |", "|---|---|---|"]
        out += [f"| {cell(r['words'])} | {num(r['value'])} | {cell(r['unit'])} |" for r in m["budget"]]
        out += [f"| **total** | **{num(m['result'])}** | {cell(m['result_unit'])} |", ""]
    if m["omitted"]:
        out += [f"Left out: {m['omitted']}", ""]
    s = m["sanity"]
    if s:
        sets = ", ".join(f"{k} = {num(v)}" for k, v in s["set"].items()) or "no change"
        out += [f"Sanity test. {s['text']} With {sets} the function gives {num(s['got'])}; expected `{s['expect']}` = {num(s['want'])}.", ""]
    out += [f"What to compare. {m['compare']} Result unit: {m['result_unit']}; {m['result_meaning']}.", ""]
    return out
