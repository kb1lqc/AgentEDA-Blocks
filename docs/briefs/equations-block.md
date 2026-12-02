# Brief: equations for a block (new block, or retrofit of an existing analysis)

Contract: `docs/spec/equations.md`. Library side: its `docs/briefs/equations.md` (in the library release that has it).
Rules: `CLAUDE.md`, skill `agent-roles`. Replaces the one-time `docs/briefs/equations-build.md` as the procedure.
Commands: `python3 tools/equations.py <cmd>`; `new`, `lint`, `dossier`, `probe` need a library release that has them (else
one line `needs a library release with lib.equations.<name> ...`, exit 2: continue by hand, log it as an open item).

## New block (equations first)
1. `new-block <Block>`: creates `equations.py`, `equations.toml`, `inline-baseline.toml` (count 0). Paste the loader lines
   from the `equations.py` docstring into `analysis.py` (unique module name, never a bare `import equations`).
2. For each calculation: `find <terms>` (reuse a topic or library equation; record the terms in `reuse_search`).
3. Write the pure function (plain floats, SI, degC, no globals or I/O; datasheet and design values are arguments). Private
   helpers (`_name`) only as plumbing for one public equation; the caller's hash covers them (library rule after the next
   release). A library part's relation is called, never copied.
4. `new <id>` appends a TODO record (`kind = "TODO"`: choose `datasheet` or `derived` yourself); fill title, kind, latex,
   symbols, cite, constants, reuse_search. List unit-conversion literals (1e3, 1e-6) in `unit_scale` instead of `constants`
   (after the next library release). `lint`, then `check`. `stamp` refuses an equation with lint findings.
5. In `analysis.py` call the function and record `_eq.case(<id>, args={...}, result=<value>, key="<values.json key>")` for
   every reported or judged number. A selection by search is a `[[not_equation]]` with key and reason, not a case.
6. Worked card for every equation in `worked.toml` (docs/spec/equations.md, "Worked cards"); `check` fails the function
   (no tick box) without it. The page puts the equation first, then the steps with every called function opened, so write
   each body as one named step per line with `# plain words [unit]`. An error result needs `relative_to = "<input>"` and a `return` of the form `measured - true` (name
   the measured quantity as a step); a step inside a loop or branch needs its comment too;
   add `[<fn>.alone]` terms when the error has separable sources. Look at the built card (`equations.py page --out-dir`,
   Python 3.12) and read it top to bottom as an engineer who has not seen the code: every number traceable, no `...`.
7. Run `analysis.py`, `equations.py check` (0 FIX_FIRST, inline at or below baseline), `tools/verify.py`.

## Retrofit (existing analysis; behaviour-preserving)
1. `inline <Block>` lists the first 20 inline arithmetic lines; `find` each; reuse before writing. Move a line into a pure
   function, call it, add the case; repeat. Keep the numbers exact: no rounding or order-of-operation change.
2. Gate after every batch: `values.json` and `design-analysis.md` byte-identical (`git diff --stat` empty for them), then
   `check`. Lower the baseline with `inline <Block> --update` once lines moved; never raise it without a PR justification.
3. Register and case; `not_equation` for selections; `check_reports.py` passes (equation-cases.json is generated).

## Gate sequence (one at a time, never concurrent)
`equations.py check` -> `lint` -> `analysis.py` -> `tools/check_reports.py` -> `tools/verify.py` -> tests
(`tests.test_equations tests.test_verify tests.test_check_reports tests.test_check_env tests.test_bump_library`).
Run on Python 3.12 (hashes are valid there only).

## Roles and token budget
- Author: Sonnet, one block at a time, writable files named in its brief (`blocks/<Block>/` equations files, `analysis.py`).
- Verifier: a fresh Haiku, read-only, given `dossier <Block>` output (not the analysis), checks each record against the
  function and its cite; findings go in the PR description, nothing from it is committed.
- Human: ticks and stamps (`stamp`), in a separate review PR of stamps only.
- Agents return at most 300 words and one table: paths, counts, the verbatim last 2 lines of each gate. Read narrowly (line
  ranges, `grep`); never print a whole analysis, report or log. Tools print one line or the first 5 failures plus `--log`.
  Scripts are deterministic; run each gate once and rerun only after a change.

## Agents never
- Write a `verified` value, run `stamp`, or edit generated files (`values.json`, `design-analysis.*`, `docs/EQUATIONS.md`,
  `equation-cases.json`).
- Raise an inline baseline or change a pinned Python or library version to make a gate pass.
- Guess a number: a value without a datasheet cite or a DESIGN CHOICE basis is an open item.
- Touch `../AgentEDA-Parts` or the library repo; library changes go through a library release and a `PARTS_VERSION` bump.
- Commit, push, or skip a failing gate.
