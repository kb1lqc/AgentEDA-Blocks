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
import math
import re
import sys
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


def parse_steps(src):
    """[{name, expr, node, words, unit}] for every `name = expr  # words [unit]` statement in the top level of the first
    function in src (dedented source), in order. A statement without a comment gets empty words."""
    tree = ast.parse(src)
    fn = tree.body[0]
    lines = src.splitlines()
    out = []
    for st in fn.body:
        if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            line = lines[st.end_lineno - 1]
            tail = line[st.end_col_offset:]
            m = _COMMENT.search(tail) if "#" in tail else None
            out.append({"name": st.targets[0].id, "expr": ast.unparse(st.value), "node": st.value,
                        "words": m.group(1) if m else "", "unit": (m.group(2) or "") if m else ""})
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
    result, loc = trace_locals(fn, args)
    steps, fdef = parse_steps(eq.src)
    values = {**args, **{k: v for k, v in loc.items() if isinstance(v, (int, float))}}
    values = {k: v for k, v in values.items() if isinstance(v, (int, float))}
    rows = [{"name": s["name"], "words": s["words"], "unit": s["unit"], "expr": s["expr"],
             "subst": substituted(s["node"], values), "value": loc.get(s["name"])} for s in steps]
    for r in rows:
        if not r["words"]:
            problems.append(f"step '{r['name']}' needs a `# words [unit]` comment")
        elif r["name"] not in loc:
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
            "steps": rows, "budget": budget, "result": result, "return_expr": return_expr(fdef),
            "result_unit": sym.get("result", {}).get("unit", ""), "result_meaning": sym.get("result", {}).get("meaning", ""),
            "sanity": sanity, "case": spec.get("case", "")}, problems


def _has_default(fn, p):
    import inspect
    return inspect.signature(fn).parameters[p].default is not inspect.Parameter.empty


# ---------------------------------------------------------------- rendering

def _row(cells, head=False):
    tag = "th" if head else "td"
    return "<tr>" + "".join(f"<{tag}>{html.escape(str(c))}</{tag}>" for c in cells) + "</tr>"


def worked_html(m):
    """HTML of the worked part of a card (purpose, case inputs, steps, sanity, what to compare)."""
    h = html.escape
    out = [f'<p class="purpose"><b>What it calculates.</b> {h(m["purpose"])}</p>']
    src = f" Recorded case: <code>{h(m['case'])}</code>." if m["case"] else ""
    out.append(f"<p><b>Case</b> (the reference instance; every value below comes from running the function).{src}</p>")
    out.append("<table>" + _row(["input", "meaning", "value", "unit", "source"], True) + "".join(
        _row([i["name"], i["meaning"], num(i["value"]), i["unit"], i["source"]]) for i in m["inputs"]) + "</table>")
    out.append("<p><b>Steps</b>, top to bottom:</p><table>" + _row(["step", "what it does", "with the numbers", "value", "unit"], True)
               + "".join(_row([r["name"], r["words"], r["subst"], num(r["value"]), r["unit"]]) for r in m["steps"])
               + _row(["result", m["result_meaning"], m["return_expr"], num(m["result"]), m["result_unit"]]) + "</table>")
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
    out += [f"| `{r['name']}` | {cell(r['words'])} | `{cell(r['subst'])}` | {num(r['value'])} | {cell(r['unit'])} |" for r in m["steps"]]
    out += [f"| **result** | {cell(m['result_meaning'])} | `{cell(m['return_expr'])}` | **{num(m['result'])}** | {cell(m['result_unit'])} |", ""]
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
