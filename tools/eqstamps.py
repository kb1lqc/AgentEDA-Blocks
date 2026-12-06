"""Formula stamps in per-login files (docs/spec/equations.md, "Stamps"; AgentEDA docs/workspace.md rule 3). Stdlib only.

  stamps/blocks/<Block>/<login>.toml   a block's equations (ids <Block>.<fn>)
  stamps/equations/<login>.toml        shared topic equations (ids eq.<topic>.<fn>)

  [stamp."<equation id>"]
  hash = "<12 hex: eq.hash[:12]>"
  date = "YYYY-MM-DD"

  [revoke."<equation id>"]
  target = "<login> <hash12>"
  reason = "<text>"

A stamp made in Claude Code carries MARK on the comment line directly above its [stamp] header. Any one current,
unrevoked stamp counts; anyone may revoke. A person edits only their own file, so stamp PRs never conflict.
Records files never hold a `verified` value: `apply` lays the lines in from these files (tools/equations.py Repo).
"""

import json
import os
import re
import subprocess
import tomllib
from pathlib import Path

BLOCKS = Path("stamps") / "blocks"
TOPICS = Path("stamps") / "equations"
LOGIN = r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}"  # same rule as lib.equations LOGIN
LOGIN_RE = re.compile(LOGIN)
HASH_RE = re.compile(r"[0-9a-f]{12}")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
TARGET_RE = re.compile(rf"({LOGIN}) ([0-9a-f]{{12}})")
HEADER_RE = re.compile(r'\[stamp\."([^"]+)"\]')
MARK = "# stamped via Claude Code, approved by the person at its permission prompt"
ENV = "AGENTEDA_EQ_STAMPS_AT"  # the stamp commit to read instead of the checkout's (check_reports, label reproduction)
DIRTY = "+dirty"
TABLES = {"stamp": ("hash", "date"), "revoke": ("target", "reason")}  # rendered in this field order


def files(root):
    """Sorted stamp files: stamps/blocks/<Block>/*.toml and stamps/equations/*.toml under root."""
    root = Path(root)
    return sorted((root / BLOCKS).glob("*/*.toml")) + sorted((root / TOPICS).glob("*.toml"))


def _load(path):
    """Parsed TOML of a file, or None when it cannot be read or parsed."""
    try:
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return None


def _table(doc, name):
    v = doc.get(name)
    return v if isinstance(v, dict) else {}


def _good_stamp(e):
    return (isinstance(e, dict) and set(e) == {"hash", "date"} and isinstance(e["hash"], str)
            and isinstance(e["date"], str) and HASH_RE.fullmatch(e["hash"]) and DATE_RE.fullmatch(e["date"]))


def _good_revoke(e):
    """(login, hash12) of a well-formed revoke with a reason, else None."""
    if not (isinstance(e, dict) and set(e) == {"target", "reason"} and isinstance(e["target"], str)
            and isinstance(e["reason"], str) and e["reason"].strip()):
        return None
    m = TARGET_RE.fullmatch(e["target"])
    return (m[1], m[2]) if m else None


def read(root):
    """(stamps, revokes): stamps {id: [(login, date, hash12)]} of well-formed entries; revokes {(id, login_casefold,
    hash12)}. Malformed files and entries are skipped here and reported by problems()."""
    stamps, revokes = {}, set()
    for f in files(root):
        doc = _load(f)
        if doc is None or not LOGIN_RE.fullmatch(f.stem):
            continue
        for key, e in _table(doc, "stamp").items():
            if _good_stamp(e) and _home_ok(key, f):  # a stamp filed in the wrong folder never counts
                stamps.setdefault(key, []).append((f.stem, e["date"], e["hash"]))
        for key, e in _table(doc, "revoke").items():
            m = _good_revoke(e)
            if m:
                revokes.add((key, m[0].casefold(), m[1]))
    return stamps, revokes


def lines(root, current=None):
    """{id: verified line} from the stamp files. Per id, of the unrevoked stamps: one whose hash12 is the current hash
    (current: {id: eq.hash}), the latest by date then login; else the latest (it then reads STALE)."""
    stamps, revokes = read(root)
    current = current or {}
    out = {}
    for key, found in stamps.items():
        live = [s for s in found if (key, s[0].casefold(), s[2]) not in revokes]
        if not live:
            continue
        h = str(current.get(key) or "")[:12]
        login, date, h12 = max([s for s in live if s[2] == h] or live, key=lambda s: (s[1], s[0]))
        out[key] = f"human:{login} {date} equation-review {key} hash {h12}"
    return out


def apply(root, eqs, eqlib):
    """Lay each own equation's `verified` (from lines()) into its record, drop any other, recompute its state.
    The hash excludes `verified`, so it does not change. Library equations are never passed here."""
    got = lines(root, {e.id: e.hash for e in eqs})
    for e in eqs:
        e.record.pop("verified", None)
        if e.id in got:
            e.record["verified"] = got[e.id]
        e.state = eqlib._state(e)
    return eqs


def _path(root, block, login):
    return Path(root) / (BLOCKS / block if block else TOPICS) / f"{login}.toml"


def _marked(text):
    """The ids whose [stamp] header has MARK on the line directly above it."""
    lines_ = text.split("\n")
    return {m[1] for i, x in enumerate(lines_[1:], 1) if lines_[i - 1] == MARK and (m := HEADER_RE.fullmatch(x))}


def _tstr(s):
    if not isinstance(s, str):
        raise ValueError(f"not a string: {s!r}")
    return json.dumps(s, ensure_ascii=False)


def _render(doc, marked):
    """TOML text of a stamp file's parsed doc: tables sorted by id, fields in TABLES order, MARK above marked stamps."""
    out = []
    for name, fields in TABLES.items():
        for key in sorted(_table(doc, name)):
            e = doc[name][key]
            if marked and name == "stamp" and key in marked:
                out.append(MARK)
            out.append(f'[{name}."{key}"]')
            out += [f"{f} = {_tstr(e[f])}" for f in fields if f in e]
            out += [f"{f} = {_tstr(e[f])}" for f in sorted(set(e) - set(fields))]
            out.append("")
    return "\n".join(out) + "\n" if out else ""


def put(root, eid, block, login, h12, date, mark=False):
    """Add or replace [stamp."<eid>"] in <login>'s own file; refuses (raises) unless the result parses back to it."""
    if not LOGIN_RE.fullmatch(login or "") or not HASH_RE.fullmatch(h12) or not DATE_RE.fullmatch(date):
        raise ValueError(f"bad stamp fields for {eid}: login {login!r}, hash {h12!r}, date {date!r}")
    path = _path(root, block, login)
    old = path.read_text(encoding="utf-8") if path.is_file() else ""
    doc = tomllib.loads(old) if old else {}
    stamp = {k: v for k, v in _table(doc, "stamp").items()}
    stamp[eid] = {"hash": h12, "date": date}
    marked = _marked(old) - {eid}
    if mark:
        marked.add(eid)
    new_doc = {"stamp": stamp, "revoke": _table(doc, "revoke")}
    text = _render(new_doc, marked)
    back = tomllib.loads(text) if text else {}
    if back.get("stamp") != stamp or back.get("revoke", {}) != new_doc["revoke"] or set(back) - {"stamp", "revoke"}:
        raise ValueError(f"{path.name}: the stamp for {eid} does not parse back; nothing written")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write(root, eq, block, login, date, mark=False):
    """Write <login>'s stamp of eq (block: its block name, None for a topic equation). mark: the Claude Code comment."""
    return put(root, eq.id, block, login, eq.hash[:12], date, mark)


def _home_ok(key, f):
    """True when a stamp id sits in the folder its id names: eq.* in stamps/equations/, <Block>.<fn> in stamps/blocks/<Block>/."""
    if f.parent.parent.name == "stamps" and f.parent.name == "equations":
        return key.startswith("eq.")
    return f.parent.parent.name == "blocks" and not key.startswith("eq.") and key.split(".", 1)[0] == f.parent.name \
        and "." in key


def problems(root, known=None):
    """[(level, message)]: ERROR for a bad login file name, invalid TOML, an unknown table, an entry without exactly the
    right keys, a revoke without a reason, a file or entry in the wrong folder; WARN for a stamp of an unknown id
    (known: the set of stampable ids, None skips it)."""
    root = Path(root)
    sroot = root / "stamps"
    out = []
    if not sroot.is_dir():
        return out
    expected = set(files(root))
    for f in sorted(sroot.rglob("*.toml")):
        rel = f.relative_to(root)
        if f not in expected:
            out.append(("ERROR", f"{rel}: a stamp file lives under stamps/blocks/<Block>/ or stamps/equations/ only"))
            continue
        if not LOGIN_RE.fullmatch(f.stem):
            out.append(("ERROR", f"{rel}: the file name must be one GitHub login"))
            continue
        doc = _load(f)
        if doc is None:
            out.append(("ERROR", f"{rel}: not valid TOML"))
            continue
        for name in doc:
            if name not in TABLES:
                out.append(("ERROR", f"{rel}: unknown table or key '{name}' (only [stamp] and [revoke])"))
        for name in TABLES:
            if name in doc and not isinstance(doc[name], dict):
                out.append(("ERROR", f"{rel}: '{name}' must be a table of entries"))
        for key, e in _table(doc, "stamp").items():
            if not _good_stamp(e):
                out.append(("ERROR", f"{rel}: stamp {key} needs exactly hash (12 hex) and date (YYYY-MM-DD)"))
            elif not _home_ok(key, f):
                out.append(("ERROR", f"{rel}: stamp {key} is in the wrong folder"))
            elif known is not None and key not in known:
                out.append(("WARN", f"{rel}: stamp of an unknown equation id {key}"))
        for key, e in _table(doc, "revoke").items():
            if not (isinstance(e, dict) and set(e) == {"target", "reason"}):
                out.append(("ERROR", f"{rel}: revoke {key} needs exactly target and reason"))
            elif not str(e.get("reason", "")).strip():
                out.append(("ERROR", f"{rel}: revoke {key} has no reason (a revoke without one revokes nothing)"))
            elif _good_revoke(e) is None:
                out.append(("ERROR", f"{rel}: revoke {key} target must be '<login> <hash12>'"))
            elif not _home_ok(key, f):
                out.append(("ERROR", f"{rel}: revoke {key} is in the wrong folder"))
    return out


def _git(root, *args):
    r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError(r.stderr.strip())
    return r.stdout.strip()


def source_sha(root):
    """The stamp source of a report: the last commit touching stamps/ ($AGENTEDA_EQ_STAMPS_AT when set, taken as is),
    plus +dirty when stamps/ has uncommitted changes; `unknown` when git cannot tell."""
    env = os.environ.get(ENV)
    if env:
        return env
    try:
        sha = _git(root, "log", "-1", "--format=%H", "--", "stamps/") or "unknown"
    except (OSError, subprocess.SubprocessError, RuntimeError):  # not a repo, or no commit yet
        sha = "unknown"
    try:
        dirty = bool(_git(root, "status", "--porcelain", "--", "stamps/"))
    except (OSError, subprocess.SubprocessError, RuntimeError):
        dirty = False
    return sha + (DIRTY if dirty else "")
