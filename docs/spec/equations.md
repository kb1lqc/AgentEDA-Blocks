# Equations: one source, reused, reviewed

Status: implemented (`tools/equations.py`, `tools/eq_worked.py`, `tools/eq_review.py`); `new`, `lint`, `dossier` and `probe` need a library release with them. Replaces the earlier `calc-review.md` draft. Spans two repos: the library
(`AgentEDA-Parts`, pinned here at `PARTS_VERSION`) and this one. The "Parts side" section is to move into the library's
`docs/spec/` first (its rule: spec, then data, then `lib/` with tests).

An equation exists **once**, as a pure function with a record, in the lowest place that owns all its inputs. Every
analysis calls it; none retypes it. A person reviews each equation once, and the stamp follows it to every use. Agents
never stamp.

Out of scope here: equation input review (rows and boxes), how worst case is formed (corners, sampling, Monte Carlo),
design assumptions. The page states this.

## Homes (lowest one that owns all the inputs)
| Home | Holds | Where | Stamp lives in |
|---|---|---|---|
| part | datasheet equations and single-part derived relations (Ohm's law, rated power, `resistance_worst`) | library `components/<Mfr>/<Value>/calc.py` + `[equation.<fn>]` in `equations.toml` beside it (not in `component.toml`, whose hash is pinned in the datasheet ledger) | the library |
| topic | equations spanning several parts or a topology (shunt self-heating, divider tolerance, FET turn-on SOA, sense-chain error stack-up; later, board rail budgets) | this repo `equations/<topic>.py` + `equations/<topic>.toml` | this repo |
| block | an equation unique to one block | `blocks/<Block>/equations.py` + `equations.toml` | this repo |

Promotion: the second block that needs a block equation moves it to a topic (one PR: function and record move; the id
changes, so it needs re-review once). If an equation needs only one part's arguments, it belongs to the part.
Id: `<Part>.<fn>` (part), `eq.<topic>.<fn>` (topic), `<Block>.<fn>` (block). Renaming changes the id and stales the stamp.
A library change reaches a block only through a library release and `PARTS_VERSION` bump (accepted cost of a single
source).

## Function contract
Pure function: plain floats in SI units (the library's convention: "arguments and return values are plain floats in SI
units"), temperatures in degC, no globals, no I/O, no module constants except `math`. Datasheet values, design values
and assumptions arrive as arguments. Names starting `_` are private helpers and need no record. A private helper is plumbing for a public equation of the
same module (looping over corners, packing a tuple, a thin wrapper over a registered equation); an equation with its own
model arithmetic or its own cased key stays public. A public equation's hash covers every private helper it calls,
transitively within its module (see Hash), and its card shows their source under "Private helpers", so the tick covers all
code the equation runs. A private helper obeys the purity rule: it uses no module global except imports, functions of its
module and the library or topic module bindings, and calls through a topic binding only registered equations (otherwise
`tools/equations.py check` flags it). A helper nobody public calls is reviewed by nobody: keep such a function public. Returns a float or a
tuple. Iterative equations (fixed point) keep the loop inside, with named constants listed in the record's `constants`.
Non-trivial numeric literals (anything but small integers and 0.5) are listed on the page as warnings, not failures.

## Record `[equation.<fn>]`
- `title`; `kind` = `datasheet` | `derived` (not a datasheet equation: physical relation, composition, estimate).
- `latex`: list, display math, no `$`, one line per derivation step, units on constants (`\,\mathrm{unit}`).
- `symbols`: `name = { tex, meaning, unit }`. Keys must equal the function's parameter names plus `result` (or
  `result.<name>` per tuple element). Machine-checked, so the record cannot drift from the signature. A tuple element key is quoted in TOML (`"result.p"`); an unquoted `result.p` reads as a nested table and is reported as that slip.
- `cite`: datasheet page and equation or figure (`datasheet`); `"not a datasheet equation"`, optionally `; <where the inputs come from>` (`derived`); `extends =
  "<id>"` when a derived equation modifies another (then the page shows both with changed terms highlighted).
- `constants`: optional `name = { value, unit, basis }` for fixed named constants inside the function.
- `unit_scale`: optional list of the numeric literals in the function that are unit conversions (1e3, 1e-6, 100); they need no `constants` entry. Valid after the next library release (the library reader and `lint` know it).
- `reuse_search`: required on a new record: the terms searched and the ids considered (`"none found"` allowed with the
  terms). `note`: display only (⚠ when it says "estimate", "assumed", "read as"). No `verified` key: a stamp lives in the stamp files (below).
The docstring stays prose for humans and does not restate the record's numbers.

## Hash, stamp, state
Hash: SHA-256 of `json.dumps(record without verified, sort_keys=True, separators=(",", ":"))`, `\n`, `ast.dump` of
the dedented function without its docstring (comments, formatting and docstring edits do not stale it). `ast.dump` differs between Python versions, so hashes and stamps are valid only on the pinned minor version (3.12, the CI version); on another version states read UNKNOWN and `stamp` refuses. When the function calls private helpers (names starting `_`, transitively, same module) the hash is SHA-256 of the hash above
(hex), then for each helper in name order a `\n`, the helper's name, a `\n` and the `ast.dump` of its dedented body without
its docstring (rule of the library once its release sets `HASH_INCLUDES_PRIVATE = True`: the library hash already includes the helpers and this tool adds nothing; with an older library this tool computes the extension itself; the hash of an equation without helpers is the same either way). Other callees are not hashed; the page lists `calls` with
their states. Stamp (docs/workspace.md rule 3): one file per person, `stamps/blocks/<Block>/<login>.toml` for a block's equations
(ids `<Block>.<fn>`) and `stamps/equations/<login>.toml` for topic equations (ids `eq.<topic>.<fn>`). Each holds
`[stamp."<id>"]` with `hash` (`eq.hash[:12]`) and `date`, and `[revoke."<id>"]` with `target = "<login> <hash12>"` and a
`reason` (a revoke without one revokes nothing). Any one current, unrevoked stamp counts; anyone may revoke. A stamp
made in Claude Code has the comment `# stamped via Claude Code, approved by the person at its permission prompt` on
the line above its header. `python3 tools/equations.py stamp <id> ...` writes the person's own file only, run by the
person; refused when `CLAUDECODE` is set (unless `--approved-in-claude-code`), when the state is `FIX_FIRST` or already
`HUMAN_VERIFIED` (NEW, STALE and MACHINE_ONLY may be stamped). `check` fails on a `verified` left in a records file
and on any ERROR in the stamp files; `python3 tools/migrate_eq_stamps.py` moved the old inline values (once). A stamp PR
changes stamp files only, so committed reports stay fresh (rule 8): each report records `formula_stamps_at`, the last
commit of `stamps/` it was made with (`+dirty` or `unknown` is a REP-STALE finding), and `check_reports` regenerates it
from those stamps. CI's `tools/check_stamps.py` ("human equation stamps name the PR author") also checks each stamp file a PR
changes: it is the author's own, never deleted, and parses with no ERROR. `tools/automerge.py` (workflow `automerge`)
merges a PR only when it changes the author's own stamp files and nothing else, removes or changes no entry, and every
added hash equals the equation's hash at head. States: `HUMAN_VERIFIED` · `STALE` · `NEW` · `MACHINE_ONLY` · `FIX_FIRST`.
This repo's page lists library equations with the library's state and no tick box (stamp them in the library repo).

## Use sites (automated)
`analysis.py` imports and calls equations. Where it computes a reported or judged number it records the case:
`case(<id>, args={...}, result=<value>, key="<values.json key>")` (`analysis/_eq.py`; the case is the one that sets the
reported number, as the report's worst-case row). `case` writes `benches/<Block>/docs/design-analysis/equation-cases.json`,
byte-checked by `tools/check_reports.py` (rule `REP-CASES`). The page recomputes `<id>(**args)` itself, so the shown
number is the function's, not the analysis script's claim.

## Machine checks (`tools/equations.py check`, run by `tools/verify.py`, fail closed)
1. Records parse; every record's function exists with matching signature (symbols = parameters + result); every public
   function in an equations module has a record; ids unique repo-wide.
2. Each new record has non-empty `reuse_search`.
3. Cases: `<id>(**args)` equals `result` and, when `key` is given, `values.json[key]` (1e-9 relative); every id exists.
4. Coverage: every key in `account.json` (judged results) has at least one case. A judged key with no case is listed as
   `FIX_FIRST` for the block: it was computed inline, outside any reviewed equation.
   A range output (`min` and `max` in `account.json` `outputs`) is cased with `result=(min, max)` and compared with
   both ends (1e-9 relative). A design SELECTION (a value chosen by a search, not computed by a formula) is declared in
   `blocks/<Block>/equations.toml` as `[[not_equation]]` with `key` and `reason`; the key then counts as covered by
   exemption, not `FIX_FIRST`. The count line adds `, <n> exempt`, and the review page lists them under "Not equations
   (design selections)" with key, reason and the `account.json` value, no tick box. An exemption for a key that is not
   judged, or for a key that also has a case, is flagged. The reason names what judges the selection's effect.
5. Copy detection: no function in `analysis.py` or a block module whose body is AST-identical (names normalised) to a
   registered equation, in this repo or the pinned library (warning on a near copy is a later option).
6. Stamps: syntax, id, recomputable hash, author rule in CI.
Count line: `equations: k of n checked (m FIX_FIRST); library: k of n; inline: <Block> <count>/<baseline>, ...` (the inline part appears for each block with an `analysis.py`; an inline or pin failure counts in `m`). The verdict does not require human stamps (as the library).

## Commands (`python3 tools/equations.py`)
| Command | Does | Needs |
|---|---|---|
| `new-block <Block>` | scaffold `blocks/<Block>/equations.py` (contract docstring and the by-path loader for `analysis.py`: unique module name `<block>_equations`, never a bare `import equations`), `equations.toml` (header comment only) and `inline-baseline.toml` (`count = 0`); refuses and writes nothing when any exists | this repo |
| `inline [<Block>] [--update]` | print the inline arithmetic count, the baseline and the first 20 lines (`file:line: source`, in line order); `--update` rewrites the baseline | this repo |
| `check [--log FILE]` | machine checks 1-6, the inline ratchet and the pin guard; one count line or the first 5 failures | this repo |
| `find`, `index`, `page`, `stamp` | as above and below | this repo |
| `review [<Block>] [--dry-run] [--no-browser]` | the local review page with one stamp button ("Run it" below); refused when `CLAUDECODE` is set | this repo |
| `new <id> [--home topic:<name>\|block:<Block>]` | append a TODO skeleton record for a function already written in the matching `.py` (`lib.equations.scaffold_record(calc_module, fn, eqs)`, given the `.py` path); the skeleton writes `kind = "TODO"` and never defaults to `datasheet`, so `check` and `lint` flag it until filled; refuses an existing record | next library release |
| `lint [<Block>\|<topic>\|<id>]` | record quality (`lib.equations.lint_equation(eq, by_id)`); `stamp` refuses an equation that has lint findings | next library release |
| `dossier [<Block>\|<topic>\|<id>] [--out FILE]` | per-equation reviewer dossier (`lib.equations.dossier(eqs, by_id)`, one call over the selection) | next library release |
| `probe <id> k=v ...` | evaluate an equation at the given arguments (`lib.equations.probe(eq, **kwargs)`) | next library release |

`new`, `lint`, `dossier` and `probe` delegate to the library function named above when the pinned library has it; otherwise
they print exactly `needs a library release with lib.equations.<name> (pinned: <PARTS_VERSION>)` and exit 2. This repo does
not reimplement them. `pin_matches_ci(root)` is used by the pin guard when present. `tests/test_equations.py` records the called signatures and fails when a library bump changes one. NOT implemented anywhere yet: a `basis`
source-class field on records (datasheet, design choice, derived input).

## Inline arithmetic baseline
`blocks/<Block>/inline-baseline.toml` holds `count = N` (no timestamps). The count is the number of arithmetic `BinOp`
nodes (`+ - * / ** // %`) in `blocks/<Block>/analysis.py`, not counting: any node inside an f-string; any node with a
string literal operand (text or path building: `"| " + x`, `REPO / "benches"`); any node inside the arguments of a call
to a presentation helper (`PRESENTATION_CALLS` in `tools/equations.py`: formatting, tables, printing, plotting; for `summ`
only its text arguments). `check` fails when the count exceeds the baseline and prints `inline: <Block> <count>/<baseline>`
on its summary line; a lower count passes (lower the baseline with `inline <Block> --update`). A new block
starts at 0. Raising a baseline (`--update` above the old count) needs a justification in the PR. The ratchet bounds new
inline arithmetic; it does not prove the existing arithmetic is outside an equation (check 4 and review do).

## Pin guard
`check` fails when a `python-version` in `.github/workflows/*.yml` is not the library's `PINNED_PYTHON` (3.12):
`<file>: python-version X.Y is not the pinned 3.12: moving CI Python re-stamps every equation`. The library's
`pin_matches_ci` replaces the local comparison when the pinned library has it.

## Reuse
- `python3 tools/equations.py index` writes `docs/EQUATIONS.md` (generated, never hand-edited): id, title, kind, result
  unit, symbols, state, used-by. This repo's index also lists the pinned library's equations, marked `library`.
- `python3 tools/equations.py find <terms...>`: searches ids, titles, symbols, meanings, LaTeX and units across this repo
  and the pinned library; prints the closest records. An author (human or agent) runs it before writing any equation and
  records the outcome in `reuse_search`.
- Promotion (above) and copy detection (check 5) catch what search misses.

## Review page (`python3 tools/equations.py page [<Block> ...] --out-dir DIR`)
One self-contained HTML plus Markdown per block; library equations the block calls are included. Order: NEW and STALE
first; `datasheet` before `derived`; checked folded; progress count first. Card: title, id, kind, state; rendered
equation (one line per step) and symbol table; cite, and the `extends` base beside it; `constants` with basis; source
(line numbers); for `datasheet`, the library `EXAMPLES` (inputs, library result, the datasheet's printed result) where the
library provides them; `calls` with states; this block's cases (args, recomputed result, judged key, Summary row result,
limit, margin) and, for each, the same id used in other blocks; tick box (kept in `localStorage`); one copyable
`stamp` command. The page writes nothing. `FIX_FIRST` shows the failed check and no tick box. A tick means: **this
equation is right and cites what it says, the code implements it as written (units, signs, terms), the symbols are the
right quantities.**

## Worked cards (`blocks/<Block>/worked.toml`)
A card is read top to bottom without LaTeX: one sentence on what it calculates and why the design needs it; the case
(every input with its value, unit and source: a datasheet row, a design choice or another equation); the steps with the
numbers substituted, ending in the result; an error budget where the result is a sum; what was left out; a hand-checkable
sanity test; "What to compare". Formula, symbol table, cite, source, `calls` and cases are folded under "Details".

- **Numbers come from running the function.** The case is a recorded case of the block (`case = "<name>"` names the id
  `<Block>.<name>`; same-named arguments are the inputs, `from = "<case arg>"` renames one), a library row read through
  `lib.load` (`row = "<Mfr>/<Value>:<key>.<min|typ|max>"`, SI) or a typed design value that carries a design-choice
  source. The steps are the function's own named local variables, read by a tracer at its return (`tools/eq_worked.py`).
- **Write the body the way an engineer writes it on paper.** The physical relation first, then the small corrections in
  the order they happen in the circuit; one named step per line, `name = expr  # plain words [unit]`; the trailing comment
  is the step's purpose and unit on the card (comments are not hashed). No `extends` chains: an equation that reuses
  another (`meas_i` inside `fs_cal_error`) is a step with that equation's value. Cut a term that is zero or negligible here
  and say so under `omitted`. Operation order stays as the analysis had it, so results are bit-identical.
- **Every card, every block, the same layout.** Title, then the rendered equation (the record's `latex`), then the worked
  part, then the tick box, then Details (symbols, cite, source, calls, cases). This is built by the page code from the
  record and the run, so a new block gets it without a setting. `check` enforces what a person cannot see being
  missing: a card for every public equation, a source for every input, a comment on every own step, a result that is an
  error (result meaning contains "error", unit not `1`) names `relative_to`, and a run that called other functions has
  them opened on the card. Any miss is `FIX_FIRST`: no tick box.
- **Calls open inline (display only).** A step that calls another function (`meas_i` inside `fs_cal_error`, a library
  `calc.py` function inside `meas_i`) is followed by that callee's own steps, indented, with the callee's numbers, two
  levels of callees deep (`fs_cal_error` > `meas_i` > library function); a function called again from the same line (a
  loop) is opened once, for its LAST call (the converged one), and the row says how many calls there were, so a card
  stays readable; a callee with only a `return` shows that return expression with its numbers. The records stay
  unchained: nothing is merged, hashed or re-stated, the tracer only reads what the run already did. A callee step with
  no `# words [unit]` comment shows blank words (no finding): the comment rule binds the block's own functions only.
- **Every statement shows its own numbers.** The tracer records the locals just before and just after each line of the
  function in its last pass, so a name assigned more than once (`i = i_start`, then `i = i_new` in a loop) shows on
  each row the value that statement produced, never the end-of-function value. `name = expr  # words [unit]` inside a
  loop or branch is a step like any other (comment required): it is marked "(last of N passes)" or "(in a branch)", and a
  branch not taken in the recorded case reads "(not reached in this case)", which is no failure. Tuple targets and a
  lambda assigned inside a loop or branch are not steps. An opened callee lists its top-level steps only; its own loops
  and branches are on its own card, and a name it assigns twice is marked "final value".
- **The result row has the numbers.** The result row reads `expression  =  the same with the numbers in`.
- **An error result names what it is an error of.** When the result meaning contains "error", the `return` must be a
  plain difference or sum of two named quantities (`corrected - i_true`), never an expression that computes the
  measured quantity inside the return line; otherwise the card never shows that quantity (`FIX_FIRST`).
- **The result in context.** `relative_to = "<arg>"` in a card shows the result as a percent of that input (for
  example `i_true`). `[<fn>.alone]` lists terms for an "error with only this term" table: `base` sets every
  imperfection to its perfect value (the overrides of a sanity test), each `[[<fn>.alone.term]]` gives a `label` and the
  inputs it `keep`s at their case values. Every number is the function run with those inputs; the rows do not sum to
  the result (terms interact), and the table says so and shows the difference.
- **The sidecar is display only** (not hashed; the library record rejects unknown fields, so it cannot live in the
  record yet). Per function: `purpose`, `case`, `compare`, `omitted`, optional `budget` (locals that must add up to the
  result), `[inputs.<arg>]` (a `source` for every parameter) and `[sanity]` (`set` overrides, `expect` expression over
  the inputs, `text`). `check` builds every card and marks a function `FIX_FIRST` (no tick box) when an input has no
  source, a step has no comment, the budget does not add up, or the sanity test does not give its expected value.
- `[_inputs.<arg>]` gives a block-wide `source` for an argument name, so a card needs a per-input table only to
  override it (`from`, `row`, `value`). `pick = [0, 2]` in `[sanity]` compares only those elements of a tuple result;
  sequences and arrays compare element by element.
- **Default for every block.** `new-block` writes a `worked.toml` header; once the file exists, `check` requires a card
  for every public equation of the block (`FIX_FIRST`, no tick box, otherwise). A block with no `worked.toml` keeps the
  plain card; do not leave a block there.

## Run it (`python3 tools/equations.py review [<Block>]`)
A person runs it in their own terminal (Python 3.12, `gh` logged in); it is refused when `CLAUDECODE` is set (agents
never stamp). It serves the page on 127.0.0.1, random port, random token in the URL, with a tick box only for NEW, STALE
and MACHINE_ONLY equations without a failed check, and the button **Stamp N equations and open PR**. With the tree clean
(untracked files allowed) it runs, showing each command: `git fetch origin`; `git switch -c
review/<block>-eq-<login>-<YYYYMMDD>[-n] origin/main`; `tools/equations.py stamp --who <login> <refs>` (a refusal switches
back and deletes the branch); `tools/verify.py` (a failure leaves the branch, uncommitted, for you); `git add` and
`commit` of the stamped records files only (anything else changed stops it); `git push -u origin <branch>`; `gh pr
create`. Then the server exits. `--dry-run` shows these commands and runs none. `page` stays for CI artifacts and
Markdown. Page and flow are those of the library's `tools/review.py` (`docs/spec/review-view.md`).

## Math rendering
LaTeX in the record is the source and is hashed. The Markdown output renders it with GitHub `$$ ... $$` blocks (also
VS Code preview); that is where math is read rendered. The HTML page loads no external script: it shows each equation as
readable monospace LaTeX with the symbol table, tick box and stamp command. Embedding a math renderer in the HTML is a
later option.

## Parts side (library; to move into its `docs/spec/`)
`[equation.<fn>]` tables in `equations.toml` for every function in `calc.py` that a block or example calls (others
later); `lib/equations.py` implements the shared schema, hash, state, search, index and page code, imported by both
repos (their `tools/equations.py` are thin wrappers). Equation stamps are written by `tools/equations.py stamp
<Value>:<fn>`, separate from the PDF-row ledger and `tools/stamp.py`; `tools/check_stamps.py` also scans `equations.toml`
for the PR-author rule. `lib.check` verifies signature = symbols. `python3 -m lib.readme` generates the library's
`docs/EQUATIONS.md`. The existing "Not a DS equation" docstrings map to `kind = "derived"`.

## Migration and first reuse targets
Behaviour-preserving: move a block's calculations into functions, then check `values.json` and `design-analysis.md` are
byte-identical (the gate that makes the refactor safe). First targets, where two blocks hold the same math: shunt
self-heating (INA229 `rise`/`t_band`, `analysis.py:256-281`; TPS48000 inline THETA fixed point, `:262-284`) as
`eq.shunt_selfheating.*`, and the resistance-with-reference-temperature wrappers (`rworst`, `erj_r_worst`). Pilot
order: library records for `WSK2512` first, then INA229 (top-level helpers), then TPS48000 (single nested `analyze()`,
which must be flattened into functions). No cap on the number of equations; one equation family and one result per
function.

## Limits (stated on the page)
A stamp is an accountability record, not proof. A tick covers the equation and its implementation, not datasheet row
values, min and max boxes, the worst-case method, or assumptions. Inline arithmetic that bypasses a registered equation
is invisible except where a judged key has no case (check 4); a person reading `analysis.py` is still the backstop.
