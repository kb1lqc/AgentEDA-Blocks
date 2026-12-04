#!/bin/zsh
# Verify every bench's KiCad schematic matches the Zener source of truth, without modifying the repo.
# Usage (repo root): tools/schematic/check_sync.sh [benches/<Block>/bench.zen ...]   exit 0 = in sync, 1 = drift
# With no arguments, checks every benches/*/bench.zen.
#
# Per bench:
# 1. `pcb build -Dwarnings`: the linked schematic must be netlist-equivalent to the .zen design
#    (catches rewiring, shorts and split nets made in KiCad).
# 2. `pcb apply` on a throwaway copy must report "schematic unchanged" (catches part values, MPNs and
#    other fields edited in KiCad, which the build does not check).
# 3. benches/<Block>/docs/<bench name>.pdf must equal a fresh reproducible export (tools/schematic/export_pdf.sh).
# 4. Each committed sheet's title-block hash is its own last-change commit (tools/schematic/stamp_hash.py --check).
# Run after any human review in KiCad, and before committing (the pre-commit hook runs it).
setopt nullglob
# Sheets in $1 and $2 are the same design when they differ at most in the (generator_version ...) line, which records
# the pcb release that wrote them and changes with any pcb upgrade (fp-lib-table must match exactly).
_same_but_generator() {
  local a=$1 b=$2 f n
  for f in $a/*.kicad_sch; do
    n=${f:t}
    [[ -f $b/$n ]] || return 1
    diff -q <(grep -v '(generator_version ' $f) <(grep -v '(generator_version ' $b/$n) >/dev/null || return 1
  done
  [[ ! -f $a/fp-lib-table && ! -f $b/fp-lib-table ]] || diff -q $a/fp-lib-table $b/fp-lib-table >/dev/null
}
repo=$PWD
zens=("$@")
(( ${#zens} )) || zens=(benches/*/bench.zen)
(( ${#zens} )) || { echo "no benches/*/bench.zen found (run from the repo root)"; exit 1; }
fail=0
if pgrep eeschema > /dev/null 2>&1; then echo "WARN: KiCad eeschema is running; close it so the files on disk are final"; fi
tmp=$(mktemp -d)
rsync -a --exclude .git --exclude '*.lck' $repo/ $tmp/
for zen in $zens; do
  eda=${zen:h}/eda
  echo "== $zen"
  echo "[1/2] connectivity: pcb build -Dwarnings"
  if pcb build -Dwarnings $zen >$tmp/build.log 2>&1 || pcb build -Dwarnings $zen >$tmp/build.log 2>&1; then
    echo "      OK: schematic is netlist-equivalent to the .zen"
  else
    echo "      DRIFT: build failed; see diagnostics:"; grep -E 'Warning|Error' $tmp/build.log | sed 's/^/        /'; fail=1
  fi
  echo "[2/2] fields: pcb apply on a throwaway copy"
  out=$(cd $tmp && pcb apply schematic --no-open $zen 2>&1 | grep -E 'schematic (unchanged|updated|created)' | tail -1)
  if [[ $out == *unchanged* ]]; then
    echo "      OK: applying the .zen changes nothing in the schematic"
  elif _same_but_generator $repo/$eda $tmp/$eda; then
    echo "      OK: applying the .zen changes only the generator_version field (the pcb that wrote the sheets differs from this one; not a design change)"
  else
    echo "      DRIFT: applying the .zen would change the schematic ($out)"
    for f in $repo/$eda/*.kicad_sch; do
      n=${f:t}; diff -q $f $tmp/$eda/$n >/dev/null || { echo "        differs: $eda/$n"; diff $f $tmp/$eda/$n | grep -E '^[<>].*"(Value|MPN|Manufacturer_Part_Number|Footprint)"' | head -10 | sed 's/^/          /'; }
    done
    fail=1
  fi
done
rm -rf $tmp
echo "== passive text stacks (benches/*/arrange_sheet.py --check, where supported)"
for zen in $zens; do
  arr=${zen:h}/arrange_sheet.py
  if [[ -f $arr ]] && grep -q -- '--check' $arr; then
    if python3 $arr --check 2>&1 | sed 's/^/      /'; [[ ${pipestatus[1]} == 0 ]]; then :; else fail=1; fi
  else
    echo "      ${zen:h}: no arrange_sheet.py --check, skipped"
  fi
done
echo "== sheet title-block hashes (tools/schematic/stamp_hash.py --check)"
if python3 tools/schematic/stamp_hash.py --check 2>&1 | sed 's/^/      /'; [[ ${pipestatus[1]} == 0 ]]; then :; else fail=1; fi
echo "== schematic PDFs (benches/*/docs/<bench name>.pdf)"
benches=(${zens:h})
# PDF bytes depend on the KiCad version: strict only on CI's (KICAD_IMAGE_TAG in verify.yml); elsewhere a warning, and
# the PDFs to commit are CI's (artifact schematic-pdfs).
pin=$(sed -n -E 's/^ *KICAD_IMAGE_TAG: *([0-9.]+).*/\1/p' .github/workflows/verify.yml | head -1)
have=$(${KICAD_CLI:-/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli} --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1)
if tools/schematic/export_pdf.sh --check $benches 2>&1 | sed 's/^/      /'; [[ ${pipestatus[1]} == 0 ]]; then :
elif [[ -n $pin && $have != $pin ]]; then echo "      WARN: KiCad ${have:-not found} here, CI uses $pin: PDF bytes are enforced in CI only; commit CI's PDFs (artifact schematic-pdfs)"
else fail=1; fi
echo "== design-analysis PDFs (benches/*/docs/design-analysis.pdf vs its .md; python3 -m analysis.md_pdf --check)"
if python3 -m analysis.md_pdf --check benches/*/docs/design-analysis.md 2>&1 | sed 's/^/      /'; [[ ${pipestatus[1]} == 0 ]]; then :; else fail=1; fi
echo "== merge conflict markers (tracked text files)"
if git grep -n -I -E '^(<<<<<<<|>>>>>>>) ' -- ':!*.pdf' | sed 's/^/      /' | grep .; then echo "      conflict markers found"; fail=1; else echo "      none"; fi
if (( fail )); then echo "RESULT: DRIFT - run 'python3 tools/schematic/stamp_hash.py' after committing sheet changes (then export_pdf.sh, commit 'Stamp sheet hashes'), run 'pcb apply schematic --no-open <bench.zen>' to restore the .zen values (and tools/schematic/export_pdf.sh for a stale PDF; python3 blocks/<Block>/analysis.py for a stale design-analysis PDF), then review"; exit 1; fi
echo "RESULT: IN SYNC - every checked KiCad schematic matches the Zener source of truth"
